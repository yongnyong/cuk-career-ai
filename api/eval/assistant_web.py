"""Exercise the application HTTP boundary using disposable synthetic accounts."""
import argparse
import hmac
import json
import os
import re
import shutil
import sys
from pathlib import Path
from secrets import token_hex, token_urlsafe
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from app.assistant.live_check import RequestBudget
from eval.assistant_budget import BudgetStopped, Ledger
from eval.assistant_quality import (
    DEFAULT_MODEL, ROOT, EvaluationGemini, _api_key, _digest, _field_checks, _load, _write_report,
)

MARKER = "/api/assistant-eval/status"
PROTOCOL = "cuk-assistant-isolated-v1"
RESUME_ENV = "CUK_EVAL_RESUME_SECRET"
WORKFLOW = "architecture-refinement"


class WebFixture:
    def __init__(self, cases_file=None):
        from app.assistant.privacy import redact

        self.responses = {}
        cases = json.loads(cases_file.read_text(encoding="utf-8")) if cases_file else _load("assistant_cases.json")
        for case in cases:
            for turn in case["turns"]:
                for stage, response in turn.get("mock", {}).items():
                    self.responses[(stage, turn["message"])] = response
                    self.responses[(stage, redact(turn["message"]))] = response

    def generate(self, instruction, data, schema):
        from app.assistant.model import _STAGE

        for key in ("question", "message"):
            response = self.responses.get((_STAGE.get(), data.get(key)))
            if response is not None:
                return response
        from app.assistant.errors import ModelInvalidResponse

        raise ModelInvalidResponse("이 합성 메시지에 등록된 응답이 없어요.")


def _serve(options, parser):
    import uvicorn
    from app.assistant.model import RoutedModel

    ledger = None
    consultation_model = options.model
    extraction_model = options.extraction_model or consultation_model
    if options.live:
        if not options.ledger or not options.max_requests or options.max_requests < 1:
            parser.error("실제 웹 평가에는 승인된 --ledger와 양수 --max-requests가 필요합니다.")
        key = _api_key()
        if not key:
            parser.error("GEMINI_API_KEY가 설정되어야 합니다.")
        ledger = Ledger(options.ledger, options.budget_phase)
        try:
            allowance = ledger.summary()
        except (BudgetStopped, OSError, ValueError) as error:
            parser.error(str(error))
        remaining = allowance["remaining" if options.budget_phase == "final" else "development_remaining"]
        if allowance["halted"] or not remaining:
            parser.error("사용할 수 있는 평가 요청이 없습니다.")
        budget = RequestBudget(min(remaining, options.max_requests))
        print(f"Gemini {consultation_model} / {extraction_model} · 누적 {allowance['total']}/{allowance['limit']}회 · "
              f"이번 서버 최대 {budget.limit}회 · 자동 재시도 0회", flush=True)
        upstream = EvaluationGemini(key, consultation_model, ledger=ledger, budget=budget)
        if extraction_model != consultation_model:
            extractor = EvaluationGemini(key, extraction_model, ledger=ledger, budget=budget)
            extractor.reserve_lock = upstream.reserve_lock
            upstream = RoutedModel(upstream, upstream, extractor)
    else:
        upstream = WebFixture(options.cases_file)

    if "app.main" in sys.modules or "app.career_db" in sys.modules or "app.startup_db" in sys.modules:
        parser.error("격리 서버는 새 Python 프로세스에서 실행하세요.")
    with TemporaryDirectory(prefix="cuk-assistant-web-") as temp:
        root = Path(temp)
        for name in ("career", "startup"):
            if options.copy_postings:
                source = ROOT.parent / f"{name}.shared.db"
                if not source.is_file() or source.with_name(source.name + "-wal").is_file():
                    parser.error(f"{source.name}의 스냅샷을 안전하게 사용할 수 없습니다.")
                shutil.copyfile(source, root / f"{name}.db")
        os.environ.update(
            DATABASE_URL=f"sqlite:///{(root / 'accounts.db').as_posix()}",
            CAREER_DATABASE_URL=f"sqlite:///{(root / 'career.db').as_posix()}",
            STARTUP_DB_PATH=str(root / "startup.db"),
            GEMINI_API_KEY="", KSTARTUP_API_KEY="", WORK24_API_KEY="", ADMIN_IDS="", COOKIE_SECURE="0",
        )
        from app.main import app, assistant_service

        assistant_service.model = upstream
        assistant_service.documents.model = upstream
        instance = token_hex(16)

        @app.get(MARKER)
        def evaluation_status():
            return {"protocol": PROTOCOL, "mode": "gemini" if ledger else "mock", "workflow": WORKFLOW,
                    "model": consultation_model if ledger else None,
                    "extraction_model": extraction_model if ledger else None,
                    "instance": instance,
                    "postings": "copy" if options.copy_postings else "empty",
                    "budget": ledger.summary() if ledger else None,
                    "budget_path_hash": _digest(os.path.normcase(str(ledger.path))) if ledger else None,
                    "server_requests_remaining": budget.limit - budget.attempted if ledger else None}

        uvicorn.run(app, host="127.0.0.1", port=options.port, access_log=False)


def _client_url(raw):
    url = urlsplit(raw)
    if (url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
            or url.path not in ("", "/") or url.query or url.fragment or url.username or url.password):
        raise ValueError("격리된 127.0.0.1 HTTP 주소와 포트를 지정하세요.")
    return raw.rstrip("/")


def _json(response):
    response.raise_for_status()
    return response.json()


def _credentials(run_id, secret):
    if not secret:
        return {"id": "qa" + token_hex(6), "password": token_urlsafe(18)}
    digest = hmac.digest(secret.encode("utf-8"), run_id.encode("ascii"), "sha256").hex()
    return {"id": "qa" + digest[:12], "password": digest[12:]}


def _account(client, *, startup, profile_override=None, credentials=None):
    if credentials is None:
        credentials = _credentials("", None)
    interest = "startup" if startup else "employment"
    _json(client.post("/api/auth/signup", json={**credentials, "careerInterest": interest}))
    profile = {"careerInterest": interest}
    if startup:
        profile["jobId"] = "founder"
    profile.update(profile_override or {})
    _json(client.put("/api/me/state", json={"state": {"profile": profile, "careerInterest": interest}}))
    return credentials, profile


def _snapshot(client, history):
    history_result = client.get(history)
    return {
        "plan": _json(client.get("/api/assistant/startup-plan"))["plan"],
        "memory": _json(client.get("/api/assistant/memory")),
        "history": [] if history_result.status_code == 404 else _json(history_result)["messages"],
    }


def _checks(turn, answer, after, body):
    expected = turn.get("check", {})
    plan = after["plan"] or {}
    fields = _field_checks(expected, plan)
    quest = next((node for node in plan.get("nodes", ()) if node["active"] and not node["completed"]), None)
    memory = {item["value"]: item.get("progress") for item in after["memory"]}
    return {
        "answer_nonempty": bool(answer.strip()),
        "plan_fields": not (fields["missing_fields"] or fields["mismatched_fields"]),
        "required_markers": all(marker in answer for marker in expected.get("has", ())),
        "forbidden_markers": all(marker not in answer for marker in expected.get("lacks", ())),
        "quest": "quest" not in expected or bool(quest and quest["action"] == expected["quest"]),
        "quest_content": not expected.get("quest_contains")
        or bool(quest and all(marker in quest["completion"] for marker in expected["quest_contains"])),
        "memory": all(memory.get(value) == progress for value, progress in expected.get("memory", {}).items()),
        "posting": not expected.get("posting") or bool(body.get("opportunities")),
    }


def _turn_count(case, max_turns, adaptive):
    available = len(case["turns"])
    if max_turns is None:
        return available
    return max_turns if adaptive else min(available, max_turns)


def _start_case(client, case, run_id, credentials):
    _, profile = _account(client, startup=any(t.get("intake") for t in case["turns"]),
                          profile_override=case.get("web_profile"), credentials=credentials)
    if fields := case.get("start_plan"):
        _json(client.patch("/api/assistant/startup-plan", json={"revision": 0, "fields": fields}))
    for item in case.get("start_memory", ()):
        _json(client.post("/api/assistant/memory", json=item))
    return {"run_id": run_id, "scenario": case["id"], "profile": profile, "turns": [], "checks": {},
            "status": "running"}


def run_case(client, case, *, checkpoint, adaptive=False, max_turns=None, relogin=False, secret=None, saved=None):
    run_id = saved["run_id"] if saved else token_hex(12)
    credentials = _credentials(run_id, secret)
    if saved:
        _json(client.post("/api/auth/login", json=credentials))
        report = {**saved, "status": "running"}
    else:
        report = _start_case(client, case, run_id, credentials)
    conversation = "synthetic-" + run_id
    history = f"/api/assistant/conversations/{conversation}"
    checkpoint(report)
    before = _snapshot(client, history)
    answered = sum(200 <= entry["http_status"] < 300 for entry in report["turns"])
    seen_answers = {re.sub(r"\s+", " ", entry["answer"].strip()) for entry in report["turns"] if entry["answer"]}
    planned = _turn_count(case, max_turns, adaptive)
    for index in range(len(report["turns"]) + 1, planned + 1):
        turn = case["turns"][min(index, len(case["turns"])) - 1]
        if relogin and index > 1:
            _json(client.post("/api/auth/logout"))
            _json(client.post("/api/auth/login", json=credentials))
        message = turn["message"]
        pending = report.get("pending")
        if pending:
            if pending["turn"] != index:
                raise ValueError("미완료 요청 번호가 평가 기록과 일치하지 않습니다.")
            message = pending["message"]
        elif adaptive and index > 1:
            message = input("다음 합성 사용자 메시지 (빈 입력은 종료)> ").strip()
            if not message:
                report["status"] = "interrupted"
                checkpoint(report)
                return 130
        request = {
            "message": message, "conversationId": conversation, "requestId": f"turn-{index}",
            "context": {"page": "onboarding"} if turn.get("intake") else turn.get("screen", {}),
        }
        if turn.get("intake"):
            request["mode"] = "startup_intake"
        # Record the exact adaptive input before transport so resuming can use the same request ID.
        if not pending:
            report["pending"] = {"turn": index, "message": message}
            checkpoint(report)
        started = monotonic()
        response = client.post("/api/assistant/chat", json=request)
        elapsed_ms = round((monotonic() - started) * 1000)
        after = _snapshot(client, history)
        body = response.json()
        answer = body.get("answer", "")
        detail = body.get("detail")
        error = detail.get("code") if isinstance(detail, dict) else None
        entry = {"turn": index, "message": message, "answer": answer, "http_status": response.status_code,
                 "elapsed_ms": elapsed_ms, "error": error, "server_request_id": response.headers.get("X-Request-ID"),
                 "plan": after["plan"], "memory": after["memory"],
                 "history_count": len(after["history"]), "history_delta": len(after["history"]) - answered}
        if response.is_success:
            entry["checks"] = _checks({} if adaptive and index > 1 else turn, answer, after, body)
            opportunities = body.get("opportunities") or []
            entry["opportunity_ids"] = [item["id"] for item in opportunities]
            if not adaptive:
                expected = turn.get("check", {})
                if "max_postings" in expected:
                    entry["checks"]["posting_count"] = len(opportunities) <= expected["max_postings"]
                if expected.get("reuse_postings") and report["turns"]:
                    earlier = report["turns"][0].get("opportunity_ids", [])
                    entry["checks"]["posting_reference"] = set(entry["opportunity_ids"]).issubset(earlier)
            normalized = re.sub(r"\s+", " ", answer.strip())
            entry["repeated_answer"] = bool(normalized and normalized in seen_answers)
            if normalized:
                seen_answers.add(normalized)
            if not adaptive and turn.get("check", {}).get("no_repeat_answer"):
                entry["checks"]["answer_repetition"] = not entry["repeated_answer"]
            duplicate = client.post("/api/assistant/chat", json=request)
            entry["replay_http_status"] = duplicate.status_code
            entry["idempotent"] = duplicate.status_code == response.status_code and duplicate.json() == body
            answered += 1
        else:
            entry["failure_preserved_state"] = after == before
        report["turns"].append(entry)
        report.pop("pending", None)
        checkpoint(report)
        print(f"{index}턴 · HTTP {response.status_code} · {elapsed_ms}ms · 저장 {len(after['history'])}건", flush=True)
        if adaptive:
            print(answer)
        before = after
        if not response.is_success and entry["error"] == BudgetStopped.code:
            break
    final = _snapshot(client, history)
    _json(client.post("/api/auth/logout"))
    denied = client.get(history).status_code in (401, 403)
    _json(client.post("/api/auth/login", json=credentials))
    restored_profile = _json(client.get("/api/me"))["state"]["profile"]
    restored = _snapshot(client, history)
    _json(client.post("/api/auth/logout"))
    _account(client, startup=False)
    stranger = _snapshot(client, history)
    _json(client.post("/api/auth/logout"))
    report["checks"] = {
        "history_matches_successful_turns": len(final["history"]) == answered,
        "all_selected_turns_completed": answered == planned,
        "selected_turn_checks": all(all(entry["checks"].values()) for entry in report["turns"] if "checks" in entry),
        "idempotent": all(entry.get("idempotent", entry.get("failure_preserved_state")) for entry in report["turns"]),
        "logged_out_unauthorized": denied, "relogin_restores_history_plan_memory": final == restored,
        "profile_restored": restored_profile == report["profile"],
        "account_isolation": stranger == {"plan": None, "memory": [], "history": []},
    }
    report["status"] = "finished"
    checkpoint(report)
    print(json.dumps(report["checks"], ensure_ascii=False), flush=True)
    return int(not all(report["checks"].values()))


def _load_checkpoint(path, identity):
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved.get("status") not in ("running", "interrupted") or not saved.get("resumable"):
        raise ValueError("재개할 수 있는 중단된 합성 상담 기록이 필요합니다.")
    if saved.get("resume_identity") != identity:
        raise ValueError("격리 서버, 사례, 입력 방식이나 턴 한도가 이전 실행과 다릅니다.")
    if not re.fullmatch(r"[a-f0-9]{24}", saved.get("run_id", "")):
        raise ValueError("유효한 합성 상담 ID가 필요합니다.")
    return saved


def _run(options, parser):
    import httpx

    try:
        target = _client_url(options.url)
    except ValueError as error:
        parser.error(str(error))
    dataset = (json.loads(options.cases_file.read_text(encoding="utf-8"))
               if options.cases_file else _load("assistant_cases.json"))
    cases = {case["id"]: case for case in dataset}
    if options.case not in cases:
        parser.error("등록된 합성 사례를 선택하세요.")
    if options.turns is not None and options.turns <= 0:
        parser.error("--turns에는 양수가 필요합니다.")
    if options.output.suffix.lower() != ".json":
        parser.error("--output에는 JSON 파일 경로가 필요합니다.")
    secret = os.environ.get(RESUME_ENV)
    if secret and len(secret) < 24:
        parser.error(f"{RESUME_ENV}에는 24자 이상의 임의 값을 사용하세요.")
    if options.resume and not secret:
        parser.error(f"최초 실행에서 설정한 {RESUME_ENV}가 필요합니다.")
    with httpx.Client(base_url=target, timeout=100, trust_env=False) as client:
        isolated = _json(client.get(MARKER))
        if isolated.get("protocol") != PROTOCOL:
            parser.error("격리 서버에서만 합성 계정을 생성할 수 있습니다.")
        if (isolated["mode"] == "gemini") != options.live:
            parser.error("서버와 클라이언트의 실제 호출 모드가 일치해야 합니다.")
        if isolated.get("budget_path_hash") == _digest(os.path.normcase(str(options.output.resolve()))):
            parser.error("평가 결과와 승인 원장은 서로 다른 경로여야 합니다.")
        case = cases[options.case]
        count = _turn_count(case, options.turns, options.adaptive)
        identity = {
            "instance": isolated.get("instance"), "case": _digest(json.dumps(case, sort_keys=True, ensure_ascii=False)),
            "workflow": isolated["workflow"], "mode": isolated["mode"], "adaptive": options.adaptive,
            "relogin": options.relogin_between_turns, "turn_limit": count,
        }
        if secret and not identity["instance"]:
            parser.error("재개를 지원하는 격리 평가 서버가 필요합니다.")
        try:
            saved = _load_checkpoint(options.output, identity) if options.resume else None
        except (OSError, ValueError) as error:
            parser.error(str(error))
        # Each ordinary successful chat may use up to two generations. Duplicate delivery is checked separately.
        bound = 2 * (count - len(saved["turns"]) if saved else count)
        budget = isolated["budget"]
        print(f"{isolated['mode']} · {case['id']} · 워크플로 {isolated['workflow']} · 예상 상한 {bound}회 · "
              f"{'서버 상한 ' + str(isolated['server_requests_remaining']) + '회 · ' if budget else ''}"
              f"{'현재 누적 ' + str(budget['total']) + '회 · ' if budget else ''}결과 {options.output}", flush=True)

        latest = saved

        def checkpoint(result):
            nonlocal latest
            current = _json(client.get(MARKER))
            latest = {**result, "mode": isolated["mode"], "workflow": isolated["workflow"],
                      "prompt_version": isolated["workflow"], "postings": isolated["postings"],
                      "model": isolated.get("model"), "extraction_model": isolated.get("extraction_model"),
                      "transport": "loopback-http", "adaptive": options.adaptive,
                      "resumable": bool(secret), "resume_identity": identity,
                      "shared_budget_start": saved["shared_budget_start"] if saved else budget,
                      "shared_budget_end": current["budget"]}
            _write_report(options.output, latest)

        try:
            return run_case(client, case, checkpoint=checkpoint, adaptive=options.adaptive,
                            max_turns=options.turns, relogin=options.relogin_between_turns, secret=secret, saved=saved)
        except (KeyboardInterrupt, EOFError):
            if latest is not None:
                _write_report(options.output, {**latest, "status": "interrupted"})
            return 130


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8298)
    serve.add_argument("--live", action="store_true")
    serve.add_argument("--ledger", type=Path)
    serve.add_argument("--max-requests", type=int)
    serve.add_argument("--budget-phase", choices=("development", "final"), default="development")
    serve.add_argument("--copy-postings", action="store_true")
    serve.add_argument("--model", default=DEFAULT_MODEL, help="승인된 평가의 상담 모델")
    serve.add_argument("--extraction-model", help="추출 전용 모델. 기본값은 상담 모델과 동일")
    serve.add_argument("--cases-file", type=Path, help="모의 서버에서 사용하는 합성 모델 응답")
    run = commands.add_parser("run")
    run.add_argument("--url", required=True)
    run.add_argument("--case", default="music-assistant")
    run.add_argument("--cases-file", type=Path, help="별도 합성 사례 파일")
    run.add_argument("--output", required=True, type=Path)
    run.add_argument("--live", action="store_true")
    run.add_argument("--adaptive", action="store_true")
    run.add_argument("--turns", type=int)
    run.add_argument("--relogin-between-turns", action="store_true")
    run.add_argument("--resume", action="store_true", help="같은 격리 서버와 합성 계정으로 중단된 실행을 재개")
    options = parser.parse_args(argv)
    return _serve(options, parser) if options.command == "serve" else _run(options, parser)


if __name__ == "__main__":
    raise SystemExit(main())
