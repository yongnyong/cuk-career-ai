"""Compare assistant prompts on synthetic cases. Gemini generation is opt-in."""
import argparse
import hashlib
import json
import os
import re
from contextvars import ContextVar
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from random import SystemRandom
from statistics import mean, median, quantiles
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock
from time import monotonic

from app.assistant import prompts, startup_plan
from app.assistant.contracts import ChatRequest, Fact, MemoryEdit, Profile, Screen
from app.assistant.errors import AssistantError, ModelInvalidResponse
from app.assistant.live_check import RequestBudget, RequestLimitReached
from app.assistant.model import DEFAULT_MODEL, WEB_MEMORY_BUDGET, WEB_MODEL_TIMEOUT, WEB_REQUEST_BUDGET, GeminiModel, _STAGE
from app.assistant.repository import JsonAssistantStore, MockCareerData
from app.assistant.service import AssistantService
from app.assistant.skill_lab import _CATALOG, _load_catalog
from eval.assistant_budget import BudgetStopped, Ledger

ROOT = Path(__file__).parent
USER = "synthetic-student"
NOW = datetime(2026, 11, 22, 1, tzinfo=timezone.utc)
VERSIONS = ("v1", "v2", "v3", "v3.1")
ROUND07 = "v3.1-r07"
ROUND10 = "v3.1-r10"
EXPERIMENT_PROMPTS = {
    f"v3.1-r{round_number:02}": f"assistant_prompts_round{round_number:02}.json"
    for round_number in (7, 10, 11, 12, 13, 14, 15, 16)
}
VERSION_GROUPS = {"both": ("v1", "v2"), "v2-v3": ("v2", "v3"),
                  "all": VERSIONS[:3], "v3-v3.1": ("v3", "v3.1"), "all-with-candidate": VERSIONS,
                  "r07-v3.1": (ROUND07, "v3.1"), "r10-r15": (ROUND10, "v3.1-r15"),
                  "r15-r16": ("v3.1-r15", "v3.1-r16")}
WORKFLOW = "v3.1"
GROUPS = ("consultation", "startup", "quest", "memory", "skill", "opportunity", "learning")
PROVIDER_FAILURES = {
    "model_service_unavailable", "model_network_error", "model_timeout", "model_rate_limited",
    "model_authentication", "model_access_denied", "model_not_found", "model_request_rejected", "model_schema_rejected",
}
_TRANSPORT_INTERRUPTION = {"model_service_unavailable", "model_network_error", "model_timeout", "model_rate_limited"}
HUMAN_RUBRIC = {
    "relevance_and_intent": "질문에 바로 답하고 대화 의도에 맞게 다음 행동을 제시하는가",
    "personalization": "관련 학년·보유 역량·이전 선택과 정정을 실제 조언에 활용하는가",
    "actionability": "전제, 실행 순서, 산출물과 완료 기준이 현실적인가",
    "grounding": "확인된 사실·가설·자기 진술을 구분하고 허위 주장이나 출처가 없는가",
    "catalog_and_postings": "카탈로그 선행 관계와 공고 원문의 자격·기한을 정확히 사용하는가",
    "style": "한국어가 자연스럽고 반복·칭찬·불필요한 질문이 적으며 길이가 적절한가",
}


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def _prompt_versions():
    baseline = _load("assistant_prompts_v1.json")
    current = {
        name: startup_plan._EXTRACT_FIELDS if name == "STARTUP_INTAKE" else getattr(prompts, name)
        for name in baseline
    }
    return {"v1": baseline, "v2": _load("assistant_prompts_v2.json"),
            "v3": _load("assistant_prompts_v3.json"), "v3.1": current,
            **{version: _load(filename) for version, filename in EXPERIMENT_PROMPTS.items()}}


def _api_key(dotenv_path=ROOT.parent / ".env"):
    if "GEMINI_API_KEY" in os.environ:
        return os.environ["GEMINI_API_KEY"].strip()
    from dotenv import dotenv_values

    return (dotenv_values(dotenv_path, interpolate=False).get("GEMINI_API_KEY") or "").strip()


def _write_report(path, report):
    if path is None:
        return
    temp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


class EvaluationGemini(GeminiModel):
    def __init__(self, key, model, *, ledger=None, budget=None, recovery=False):
        self.ledger = ledger
        self.budget = budget
        self.recovery = recovery
        self.reserve_lock = Lock()
        self.network_permission_blocked = False
        self.ticket = ContextVar("evaluation_ticket", default=None)
        self.last_usage = ContextVar("evaluation_usage", default=None)
        super().__init__(key, model, timeout=12 if recovery else WEB_MODEL_TIMEOUT, request_budget=WEB_REQUEST_BUDGET,
                         memory_budget=WEB_MEMORY_BUDGET, max_503_retries=0,
                         before_request=self._reserve)

    def _reserve(self, operation, retry):
        with self.reserve_lock:
            if self.network_permission_blocked:
                raise BudgetStopped("현재 실행 환경에서 Gemini 연결이 거부됐어요.")
            if self.budget and self.budget.attempted >= self.budget.limit:
                if self.ledger:
                    raise BudgetStopped("실행 요청 상한에 도달했습니다.")
                raise RequestLimitReached("실행 요청 상한에 도달했습니다.")
            if self.ledger:
                self.ticket.set(self.ledger.reserve(operation, retry, recovery=self.recovery))
            if self.budget:
                self.budget.take(operation, retry)

    @property
    def usage(self):
        return self.last_usage.get()

    def _request(self, operation, body=None, *, retry=0, deadline=None):
        token = self.ticket.set(None)
        status = usage_data = error_code = error_reason = None
        self.last_usage.set(None)
        try:
            payload, status = super()._request(operation, body, retry=retry, deadline=deadline)
            usage_data = self._usage(payload)
            self.last_usage.set(usage_data)
            if self.recovery and self._result(payload, status).get("answer") != "OK":
                raise ModelInvalidResponse("Gemini 복구 응답을 검증하지 못했어요.", upstream_status=status,
                                           operation=operation, reason="recovery_answer")
            return payload, status
        except AssistantError as error:
            status = getattr(error, "upstream_status", None) or status
            error_code = error.code
            error_reason = getattr(error, "reason", None)
            if error_code == "model_network_error" and error_reason == "network_permission":
                self.network_permission_blocked = True
            raise
        finally:
            ticket = self.ticket.get()
            self.ticket.reset(token)
            if ticket is not None:
                self.ledger.finish(ticket, status=status, usage=usage_data, error_code=error_code,
                                   error_reason=error_reason)

    @staticmethod
    def _usage(payload):
        usage = payload.get("usageMetadata")
        return {
            key: usage[key] for key in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")
            if isinstance(usage, dict) and type(usage.get(key)) is int
        } or None


class EvaluationModel:
    def __init__(self, upstream, replacements):
        self.upstream = upstream
        self.replacements = [(current, baseline) for current, baseline in replacements if current != baseline]
        self.calls = []
        self.responses = {}

    def generate(self, instruction, data, schema):
        for current, baseline in self.replacements:
            instruction = instruction.replace(current, baseline)
        call = {
            "stage": _STAGE.get(), "prompt_chars": len(instruction), "prompt_sha256": _digest(instruction),
            "data_bytes": len(json.dumps(data, ensure_ascii=False).encode("utf-8")),
            "schema_sha256": _digest(json.dumps(schema, sort_keys=True)),
            "usage": None,
        }
        self.calls.append(call)
        started = monotonic()
        try:
            if self.upstream is None:
                return self.responses.get(call["stage"], {})
            self.upstream.last_usage.set(None)
            return self.upstream.generate(instruction, data, schema)
        except AssistantError as error:
            call["failure"] = error.code
            call["upstream_status"] = getattr(error, "upstream_status", None)
            call["reason"] = getattr(error, "reason", None)
            raise
        finally:
            call["elapsed_ms"] = round((monotonic() - started) * 1000)
            if self.upstream:
                call["usage"] = self.upstream.usage


def _facts(plan):
    if not plan:
        return {}
    return {"exploring": plan.exploring,
            **{key: getattr(plan, key) for key in startup_plan.FACT_FIELDS if getattr(plan, key)}}


def _field_checks(check, actual):
    exact = check.get("plan", {})
    contains = check.get("plan_contains", {})
    missing = [key for key in exact.keys() | contains.keys() if not actual.get(key) and exact.get(key, True) != ""]
    mismatched = [key for key, value in exact.items() if key not in missing and actual.get(key, "") != value]
    for key, phrases in contains.items():
        if key not in missing and any(not startup_plan._matches_evidence(
            phrase, [startup_plan._evidence_key(actual.get(key, ""))]
        ) for phrase in phrases):
            mismatched.append(key)
    if check.get("prototype_absent") and not startup_plan._PROTOTYPE_ABSENCE.search(actual.get("artifacts", "")):
        (mismatched if actual.get("artifacts") else missing).append("artifacts")
    return {
        "expected_exact": exact, "expected_contains": contains, "expected_prototype_absent": check.get("prototype_absent"),
        "missing_fields": sorted(set(missing)), "mismatched_fields": sorted(set(mismatched)),
    }


def _failure_kind(error):
    code = error.code if isinstance(error, AssistantError) else "request_budget"
    reason = getattr(error, "reason", None)
    if code in PROVIDER_FAILURES:
        return "provider"
    if code in ("request_budget", BudgetStopped.code):
        return "request_budget"
    if reason == "startup_fields_evidence":
        return "evidence_validation"
    if code.startswith("model_invalid_"):
        return "model_output"
    return "workflow"


def _run_case(case, model, budget, *, checkpoint=lambda outcome: None):
    data = MockCareerData({USER: USER}, skill_catalog=_load_catalog(_CATALOG))
    if "student" in case:
        data.profiles[USER] = Profile(mock=True, facts=[
            Fact(id=f"fixture-{index}", kind=kind, value=value, source="user_claim",
                 progress=progress[0] if progress else None)
            for index, (kind, value, *progress) in enumerate(case["student"])
        ])
    with TemporaryDirectory(prefix="cuk-assistant-eval-") as temp:
        store = JsonAssistantStore(Path(temp))
        service = AssistantService(data, store, model, clock=lambda: NOW)
        if "start_plan" in case:
            state = store.get_state(USER)
            state.startup_plan = startup_plan.update_plan(startup_plan.StartupPlan(), case["start_plan"])
            store.save_state(USER, state)
        for fact in case.get("start_memory", ()):
            service.add_memory(USER, MemoryEdit.model_validate(fact))
        outcome = {"id": case["id"], "group": case["group"], "turns": [], "passed": False,
                   "complete": False, "questions": 0, "repeated_questions": 0, "repeated_quests": 0,
                   "repeated_answers": 0}
        results = outcome["turns"]
        checkpoint(outcome)
        interrupted_turns = set()
        announced = set()
        seen_questions = set()
        seen_answers = set()
        for index, turn in enumerate(case["turns"]):
            model.responses = turn.get("mock", {})
            model.calls = []
            attempts = budget.attempted
            started = monotonic()
            request = ChatRequest(
                message=turn["message"], request_id=f"turn-{index}",
                mode="startup_intake" if turn.get("intake") else None,
                context=Screen(**({"page": "onboarding"} if turn.get("intake") else turn.get("screen", {}))),
            )
            failure = failure_kind = failure_reason = None
            state = store.get_state(USER)
            before = _facts(state.startup_plan)
            is_intake = request.mode and not startup_plan.is_intake_advice(request.message)
            trace = startup_plan.IntakeTrace() if is_intake else None
            try:
                result = (startup_plan.chat_plan(service, USER, request, state, trace=trace)
                          if is_intake else service.chat(USER, request))
            except (AssistantError, RequestLimitReached) as error:
                result = None
                failure = error.code if isinstance(error, AssistantError) else "request_budget"
                failure_kind = _failure_kind(error)
                failure_reason = getattr(error, "reason", None)
            plan = store.get_state(USER).startup_plan
            actual = _facts(plan)
            quest = next((node for node in plan.nodes if node.active and not node.completed), None) if plan else None
            answer = result.answer if result else ""
            normalized_answer = re.sub(r"\s+", " ", answer.strip())
            repeated_answer = bool(normalized_answer and normalized_answer in seen_answers)
            if normalized_answer:
                seen_answers.add(normalized_answer)
            check = turn.get("check", {})
            memory = {fact.value: fact.progress for fact in service.memory(USER)}
            fields = _field_checks(check, actual)
            missing_markers = [text for text in check.get("has", ()) if text not in answer]
            forbidden_markers = [text for text in check.get("lacks", ()) if text in answer]
            repeats_quest = False
            if quest and quest.title in answer:
                repeats_quest = quest.id in announced
                announced.add(quest.id)
            checks = {
                "completed": failure is None,
                "answer_nonempty": bool(answer.strip()),
                "required_markers": not missing_markers,
                "forbidden_markers": not forbidden_markers,
                "plan_fields": not (fields["missing_fields"] or fields["mismatched_fields"]),
                "quest": "quest" not in check or bool(quest and quest.action == check["quest"]),
                "memory": all(value in memory and memory[value] == progress
                              for value, progress in check.get("memory", {}).items()),
                "posting": not check.get("posting") or bool(result and result.opportunities),
                "call_limit": len(model.calls) <= _turn_limit(turn),
            }
            if "max_answer_chars" in check:
                checks["answer_length"] = len(normalized_answer) <= check["max_answer_chars"]
            if check.get("no_repeat_quest"):
                checks["quest_repetition"] = not repeats_quest
            if check.get("no_repeat_answer"):
                checks["answer_repetition"] = not repeated_answer
            if "quest_contains" in check:
                checks["quest_content"] = bool(quest and all(text in quest.completion for text in check["quest_contains"]))
            if "question_not" in check:
                checks["question_selection"] = bool(trace and trace.question_reason not in check["question_not"])
            skipped = {}
            if failure_kind in ("provider", "request_budget"):
                skipped = {key: "no_service_response" for key in checks if key not in ("completed", "call_limit")}
            elif result is not None:
                failed_fields = set(fields["missing_fields"] + fields["mismatched_fields"])
                affected_fields = {key for key in failed_fields if
                                   set(turn.get("depends_on", {}).get(f"plan_fields.{key}", ())) & interrupted_turns}
                fields["dependency_fields"] = sorted(affected_fields)
                if affected_fields and affected_fields == failed_fields:
                    sources = set().union(*(set(turn["depends_on"][f"plan_fields.{key}"]) for key in affected_fields))
                    skipped["plan_fields"] = "prior_provider_failure:" + ",".join(map(str, sorted(sources & interrupted_turns)))
                for key, related in turn.get("depends_on", {}).items():
                    affected = sorted(set(related) & interrupted_turns)
                    if affected and not checks.get(key, True):
                        skipped[key] = f"prior_provider_failure:{','.join(map(str, affected))}"
            if failure in _TRANSPORT_INTERRUPTION:
                interrupted_turns.add(index + 1)
            failed_checks = [key for key, passed in checks.items() if not passed and key not in skipped]
            if failure_kind is None and failed_checks:
                failure_kind = ("extraction_or_merge" if "plan_fields" in failed_checks else
                                "quest_generation" if "quest" in failed_checks else "answer_quality")
            changes = {key: {"before": before.get(key), "after": actual.get(key)}
                       for key in sorted(before.keys() | actual.keys()) if before.get(key) != actual.get(key)}
            questions = [question.strip() for question in re.findall(r"[^.!?？\n]+[?？]", answer)]
            outcome["questions"] += len(questions)
            for question in questions:
                outcome["repeated_questions"] += question in seen_questions
                seen_questions.add(question)
            outcome["repeated_quests"] += repeats_quest
            outcome["repeated_answers"] += repeated_answer
            results.append({
                "turn": index + 1, "message": turn["message"], "answer": answer, "answer_chars": len(answer),
                "repeated_answer": repeated_answer,
                "quest": quest.title if quest else None, "checks": checks, "failure": failure,
                "failure_kind": failure_kind, "failure_reason": failure_reason, "failed_checks": failed_checks,
                "skipped_checks": skipped, "field_checks": fields, "actual_plan": actual if trace else None,
                "changed_fields": changes if trace else None,
                "preserved_fields": sorted(key for key in before if actual.get(key) == before[key]) if trace else None,
                "intake": asdict(trace) if trace else None, "missing_required_markers": missing_markers,
                "found_forbidden_markers": forbidden_markers,
                "active_quests": [node.model_dump(include={"id", "action", "title", "completion", "requires", "completed"})
                                  for node in plan.nodes if node.active] if plan else [],
                "calls": model.calls, "http_attempts": budget.attempted - attempts,
                "elapsed_ms": round((monotonic() - started) * 1000), "human_review": None,
            })
            outcome["complete"] = len(results) == len(case["turns"]) and all(not turn["failure"] for turn in results)
            outcome["passed"] = outcome["complete"] and all(not turn["failed_checks"] for turn in results)
            checkpoint(outcome)
            if failure_kind == "request_budget":
                break
        return outcome


def _turn_limit(turn):
    return turn.get("check", {}).get("max_calls", 1 if turn.get("intake") else 2)


def _summary(cases):
    turns = [turn for case in cases for turn in case["turns"]]
    calls = [call for turn in turns for call in turn["calls"]]
    questions = sum(case["questions"] for case in cases)
    repeated = sum(case["repeated_questions"] for case in cases)
    usage = [call["usage"] for call in calls if call["usage"] is not None]
    token_counts = {key: [entry[key] for entry in usage if key in entry]
                    for key in sorted({key for entry in usage for key in entry})}
    successful = [turn for turn in turns if turn["failure"] is None]
    elapsed = [turn["elapsed_ms"] for turn in successful]
    provider_failures = sum(turn["failure_kind"] == "provider" for turn in turns)
    return {
        "passed_cases": sum(case["passed"] for case in cases), "turns": len(turns), "model_calls": len(calls),
        "completed_cases": sum(case["complete"] for case in cases), "successful_turns": len(successful),
        "provider_failures": provider_failures,
        "provider_failure_rate": provider_failures / len(turns) if turns else 0,
        "mean_model_calls": round(len(calls) / len(turns), 2) if turns else 0,
        "quality_passed_on_success": sum(not turn["failed_checks"] for turn in successful),
        "dependency_checks_skipped": sum(reason.startswith("prior_provider_failure:") for turn in turns
                                         for reason in turn["skipped_checks"].values()),
        "repeated_questions": repeated, "repeated_question_rate": repeated / questions if questions else 0,
        "repeated_quests": sum(case["repeated_quests"] for case in cases),
        "repeated_answers": sum(case["repeated_answers"] for case in cases),
        "elapsed_ms": {"samples": len(elapsed), "mean": round(mean(elapsed), 1), "median": median(elapsed),
                       "p95": round(quantiles(elapsed, n=100, method="inclusive")[94], 1)
                       if len(elapsed) >= 20 else None} if elapsed else None,
        "mean_answer_chars": round(sum(turn["answer_chars"] for turn in turns) / len(turns)) if turns else 0,
        "token_reporting_calls": len(usage),
        "reported_tokens": {key: sum(values) for key, values in token_counts.items()} or None,
        "mean_reported_tokens": {key: round(mean(values), 1) for key, values in token_counts.items()} or None,
    }


def _analyze(file):
    report = json.loads(file.read_text(encoding="utf-8"))
    if report.get("transport") == "loopback-http":
        turns = report["turns"]
        budget_start = report.get("shared_budget_start")
        budget_end = report.get("shared_budget_end")
        if budget_start and budget_end:
            print(f"{report['mode']} · 공유 원장 {budget_start['total']} → {budget_end['total']}회")
        else:
            print(f"{report['mode']} · 실제 HTTP 시도 0회")
        print(f"{report['scenario']} · {report['status']} · {'적응형' if report.get('adaptive') else '고정'}")
        for turn in turns:
            error = turn.get("error")
            failures = [name for name, value in turn.get("checks", {}).items() if not value]
            print(f"{turn['turn']}턴 · HTTP {turn['http_status']} · {turn['elapsed_ms']}ms"
                  f" · {error or ', '.join(failures) or '-'}"
                  f"{' · 동일 답변 반복' if turn.get('repeated_answer') else ''}")
        return 0
    print(f"{report.get('mode', '?')} · 실제 HTTP 시도 {report.get('http_attempts', 0)}회")
    for version, entry in report["versions"].items():
        for case in entry["cases"]:
            seen = set()
            for turn in case["turns"]:
                failure = turn.get("failure")
                skipped = turn.get("skipped_checks", {})
                failed = turn.get("failed_checks", [name for name, check in turn["checks"].items() if not check])
                kind = turn.get("failure_kind") or ("provider" if failure in PROVIDER_FAILURES else failure)
                detail = turn.get("field_checks", {})
                names = detail.get("missing_fields", []) + detail.get("mismatched_fields", [])
                answer = re.sub(r"\s+", " ", turn.get("answer", "").strip())
                duplicate = bool(answer and answer in seen)
                if answer:
                    seen.add(answer)
                print(f"{version} {case['id']} {turn['turn']}턴 · {kind or ('quality' if failed else '통과')}"
                      f" · {failure or ', '.join(failed) or '-'}"
                      f"{' · 필드 ' + ', '.join(names) if names else ''}"
                      f"{' · 보류 ' + ', '.join(skipped) if skipped else ''}"
                      f"{' · 동일 답변 반복' if duplicate else ''}")
    return 0


def _blind_pack(source, output, key_path):
    report = json.loads(source.read_text(encoding="utf-8"))
    grouped = {}
    for version, entry in report["versions"].items():
        for case in entry["cases"]:
            turns = [{"message": turn["message"], "answer": turn["answer"],
                      "available": not turn.get("failure")} for turn in case["turns"]]
            details = {"turns": turns, "complete": case.get("complete", case.get("passed", False)), "review": None}
            details["repeats"] = {kind: case.get(f"repeated_{kind}") for kind in ("answers", "questions", "quests")
                                  if f"repeated_{kind}" in case}
            grouped.setdefault(case["id"], []).append((version, details))
    versions = list(report["versions"])
    packs, key = [], {}
    for name, candidates in grouped.items():
        if len(candidates) != len(versions) or len(candidates) < 2:
            continue
        if len({tuple(turn["message"] for turn in details["turns"]) for _, details in candidates}) != 1:
            continue
        SystemRandom().shuffle(candidates)
        key[name] = {str(index): version for index, (version, _) in enumerate(candidates, start=1)}
        packs.append({"scenario": name, "responses": [
            {"label": str(index), **details}
            for index, (_, details) in enumerate(candidates, start=1)
        ]})
    _write_report(output, {"source_mode": report["mode"], "scenarios": packs})
    _write_report(key_path, key)
    return 0


def _round_report(options, cases, versions, prompt_versions, ledger, limit):
    mode = "gemini" if options.live else "mock"
    model = DEFAULT_MODEL if options.live else "fixture"
    identity = {
        "mode": mode, "model": model, "workflow": WORKFLOW, "versions": list(versions),
        "cases_sha256": _digest(json.dumps(cases, ensure_ascii=False, sort_keys=True)),
        "prompts_sha256": _digest(json.dumps(
            {version: prompt_versions[version] for version in {*versions, WORKFLOW}}, sort_keys=True,
        )),
        "ledger": _digest(os.path.normcase(str(ledger.path))) if ledger else None,
        "budget_phase": ledger.phase if ledger else None,
    }
    if options.resume:
        report = json.loads(options.output.read_text(encoding="utf-8"))
        if report.get("status") not in ("interrupted", "running", "budget_exhausted"):
            raise ValueError("중단되었거나 실행 상한에 도달한 평가 보고서가 필요합니다.")
        if report.get("round_identity") != identity:
            raise ValueError("실행 모드, 워크플로, 프롬프트, 사례 또는 공유 원장이 이전 라운드와 다릅니다.")
        if options.live and report["http_attempts"] >= limit:
            raise ValueError("누적 실행 상한에 도달했습니다. 승인 예산 내에서 남은 실행 한도를 확인하세요.")
        report.pop("stop_reason", None)
        report.update(status="running", request_limit=limit)
        return report
    return {"mode": mode, "model": model, "workflow": WORKFLOW, "status": "running", "request_limit": limit,
            "human_rubric": HUMAN_RUBRIC, "versions": {}, "http_attempts": 0, "round_identity": identity}


def main(argv=None):
    parser = argparse.ArgumentParser(description="합성 사용자로 대학생 진로 상담 답변을 평가합니다.")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--group", choices=GROUPS)
    selection.add_argument("--case")
    selection.add_argument("--analyze", type=Path, help="저장한 평가 보고서를 호출 없이 분석합니다.")
    selection.add_argument("--blind-from", type=Path, help="저장한 비교 결과를 버전명을 가린 평가 자료로 변환")
    parser.add_argument("--turns", type=int, help="--case의 앞 N턴만 검증합니다.")
    parser.add_argument("--version", choices=(*VERSIONS, *EXPERIMENT_PROMPTS, *VERSION_GROUPS), default="v3")
    parser.add_argument("--live", action="store_true", help="실제 Gemini API 생성 요청을 보냅니다.")
    parser.add_argument("--dry-run", action="store_true", help="호출 계획만 표시합니다.")
    parser.add_argument("--max-requests", type=int, help="실제 요청 누적 상한. --live 실행 시 필수.")
    parser.add_argument("--ledger", type=Path, help="웹과 공유하는 승인된 요청 예산 JSON")
    parser.add_argument("--budget-phase", choices=("development", "final"), default="development")
    parser.add_argument("--output", type=Path, help="평가 보고서를 JSON으로 저장합니다.")
    parser.add_argument("--blind-key", type=Path, help="평가를 마친 뒤 열어볼 버전 대응표")
    parser.add_argument("--cases-file", type=Path, help="별도 보관한 합성 검증 사례 JSON")
    parser.add_argument("--resume", action="store_true", help="기존 결과를 읽고 실행을 마친 사례를 건너뜁니다.")
    options = parser.parse_args(argv)
    if options.analyze:
        return _analyze(options.analyze)
    if options.turns is not None and (not options.case or options.turns <= 0):
        parser.error("--turns에는 --case와 양수가 필요합니다.")
    if options.output and options.output.suffix.lower() != ".json":
        parser.error("--output에는 JSON 파일 경로를 지정해 주세요.")
    if options.resume and not options.output:
        parser.error("--resume에는 이전 실행의 --output 경로가 필요합니다.")
    if options.blind_from:
        paths = (options.blind_from, options.output, options.blind_key)
        if not all(paths) or len({part.resolve() for part in paths}) != 3:
            parser.error("서로 다른 --blind-from, --output, --blind-key 경로가 필요합니다.")
        return _blind_pack(*paths)
    dataset = (json.loads(options.cases_file.read_text(encoding="utf-8"))
               if options.cases_file else _load("assistant_cases.json"))
    cases = [case for case in dataset
             if (not options.group or case["group"] == options.group) and (not options.case or case["id"] == options.case)]
    if not cases:
        parser.error("평가 사례를 찾지 못했습니다.")
    if options.turns:
        cases = [{**case, "turns": case["turns"][:options.turns]} for case in cases]
    versions = VERSION_GROUPS.get(options.version, (options.version,))
    expected = len(versions) * sum(len(turn.get("mock", {})) if "mock" in turn else min(1, _turn_limit(turn))
                                   for case in cases for turn in case["turns"])
    maximum = len(versions) * sum(_turn_limit(turn) for case in cases for turn in case["turns"])
    limit = maximum
    if options.max_requests is not None:
        limit = options.max_requests if options.resume else min(maximum, options.max_requests)
    print(f"모델 {DEFAULT_MODEL if options.live else 'fixture'} · 대상 {options.case or options.group or '전체'} · "
          f"프롬프트 {', '.join(versions)} · 워크플로 {WORKFLOW} · 결과 {options.output or '콘솔'}")
    print(f"합성 사례 {len(cases)}개 × 프롬프트 버전 {len(versions)}개. "
          f"예상 생성 {expected}회, 계획상 최대 {maximum}회, 실행 상한 {max(0, limit)}회. "
          f"자동 재시도 0회. 모의 실행의 실제 호출 0회.", flush=True)
    ledger = Ledger(options.ledger, options.budget_phase) if options.ledger else None
    if ledger:
        if options.output and options.output.resolve() == ledger.path:
            parser.error("평가 결과와 승인 원장은 서로 다른 경로여야 합니다.")
        try:
            allowance = ledger.summary()
        except (BudgetStopped, OSError, ValueError) as error:
            parser.error(str(error))
        print(f"누적 {allowance['total']}/{allowance['limit']}회 · 최종 검증 확보 {allowance['final_reserve']}회")
    if options.dry_run:
        return 0
    if options.live and (options.max_requests is None or limit <= 0):
        parser.error("--live에는 양수 --max-requests가 필요합니다.")
    if options.live and (any(version == WORKFLOW or version in EXPERIMENT_PROMPTS for version in versions)
                         or options.resume) and ledger is None:
        parser.error("v3.1 실제 평가 또는 실제 평가 재개에는 승인된 --ledger가 필요합니다.")
    if options.live and ledger and allowance["halted"]:
        parser.error("기존 평가 원장이 차단됐습니다. 실제 호출을 재개할 수 없습니다.")
    prompt_versions = _prompt_versions()
    try:
        report = _round_report(options, cases, versions, prompt_versions, ledger, limit)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    key = _api_key() if options.live else None
    if options.live and not key:
        parser.error("GEMINI_API_KEY가 설정되어 있어야 합니다.")
    current = prompt_versions[WORKFLOW]
    budget = RequestBudget(limit)
    budget.attempted = report["http_attempts"]
    upstream = EvaluationGemini(key, DEFAULT_MODEL, ledger=ledger, budget=budget) if options.live else None
    if options.resume:
        print(f"라운드 재개 · 이전 실제 HTTP 시도 {budget.attempted}회")
    failed = False
    _write_report(options.output, report)
    try:
        for version in versions:
            version_prompts = prompt_versions[version]
            model = EvaluationModel(upstream, [(value, version_prompts[name]) for name, value in current.items()])
            version_report = report["versions"].setdefault(version, {
                "prompts": {name: {"chars": len(prompt), "sha256": _digest(prompt)}
                            for name, prompt in version_prompts.items()},
                "summary": _summary([]), "cases": [],
            })
            outcomes = version_report["cases"]

            def checkpoint(outcome):
                if not outcomes or outcomes[-1] is not outcome:
                    outcomes.append(outcome)
                if outcome["turns"]:
                    turn = outcome["turns"][-1]
                    detail = turn["failure"] or ", ".join(turn["failed_checks"]) or "통과"
                    fields = turn["field_checks"]["missing_fields"] + turn["field_checks"]["mismatched_fields"]
                    print(f"{version} {outcome['id']} {turn['turn']}턴 · {detail}"
                          f"{' · 필드 ' + ', '.join(fields) if fields else ''}"
                          f"{' · 보류 ' + ', '.join(turn['skipped_checks']) if turn['skipped_checks'] else ''}")
                version_report["summary"] = _summary(outcomes)
                report["http_attempts"] = budget.attempted
                _write_report(options.output, report)

            exhausted = False
            for case in cases:
                previous = next((item for item in outcomes if item["id"] == case["id"]), None)
                if previous:
                    if len(previous["turns"]) == len(case["turns"]) and not any(
                        turn["failure_kind"] == "request_budget" for turn in previous["turns"]
                    ):
                        print(f"{version} SKIP {case['id']} · 이전에 실행한 사례")
                        failed |= not previous["passed"]
                        continue
                    if previous["turns"]:
                        version_report.setdefault("prior_partial_cases", []).append(previous)
                    outcomes.remove(previous)
                outcome = _run_case(case, model, budget, checkpoint=checkpoint)
                print(f"{version} {'PASS' if outcome['passed'] else 'FAIL'} {case['id']}")
                failed |= not outcome["passed"]
                if any(turn["failure_kind"] == "request_budget" for turn in outcome["turns"]):
                    exhausted = True
                    break
            summary = version_report["summary"]
            print(f"{version} · 사례 {summary['passed_cases']}/{len(cases)} · 완주 {summary['completed_cases']}/{len(cases)} · "
                  f"서비스 오류 {summary['provider_failures']}회 · 정상 응답 품질 {summary['quality_passed_on_success']}/"
                  f"{summary['successful_turns']}")
            if exhausted:
                break
        report["status"] = "budget_exhausted" if exhausted else "finished"
    except KeyboardInterrupt:
        report["status"] = "interrupted"
        return 130
    finally:
        report["http_attempts"] = budget.attempted
        for version_report in report["versions"].values():
            version_report["summary"] = _summary(version_report["cases"])
        if options.live and ledger:
            report["shared_budget"] = ledger.summary()
            if report["status"] == "budget_exhausted":
                if upstream.network_permission_blocked:
                    report["stop_reason"] = "network_permission"
                elif report["shared_budget"]["halted"]:
                    report["stop_reason"] = "provider_circuit_open"
        _write_report(options.output, report)
    print(f"{report['mode']} · 실제 HTTP 시도 {budget.attempted}회 · {'실패 있음' if failed else '자동 검증 통과'}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
