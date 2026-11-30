"""Regression cases reconstructed from the live report and its missing evidence."""
import json
from urllib.error import HTTPError

from app.assistant import model, startup_plan
from app.assistant.test_chat import make_assistant
from app.assistant.test_documents import client_for
from app.assistant.test_gemini_diagnostics import candidate, response
from eval import assistant_quality


class Extract:
    def __init__(self, **fields):
        self.fields = fields

    def generate(self, instruction, data, schema):
        return self.fields


def unavailable():
    return HTTPError("https://example.invalid", 503, "", {}, response({"error": {"status": "UNAVAILABLE"}}))


def test_explicit_customer_survives_partial_schema_errors_and_other_fields_are_recovered():
    trace = startup_plan.IntakeTrace()
    fields = startup_plan.generate_startup_fields(
        Extract(idea="동네 방문 수리 서비스", artifacts=None),
        "동네 방문 수리 서비스를 만들고 있어요. 고객은 자전거 통학생이에요.",
        startup_plan.StartupPlan(), trace=trace,
    )
    assert fields == {"idea": "동네 방문 수리 서비스", "customer": "자전거 통학생"}
    assert trace.recovered == ["customer"] and trace.rejected["artifacts"] == "invalid_type_length_or_enum"


def test_feature_quote_cannot_replace_project_identity_or_extend_with_false_experience():
    plan = startup_plan.StartupPlan(idea="교육 예약 플랫폼", customer="복학생", strengths="Python", format="웹 서비스")
    updated = startup_plan.generate_startup_fields(
        Extract(idea="수업 시간 알림을 핵심 기능으로 만들 거예요", strengths="강의 운영 경험", customer="기업"),
        "수업 시간 알림을 핵심 기능으로 만들 거예요. 강의 운영 경험이 있어요.",
        plan,
    )
    assert "idea" not in updated and "customer" not in updated
    assert updated["format"] == "웹 서비스 · 수업 시간 알림"
    assert updated["strengths"] == "Python · 강의 운영 경험"


def test_explicit_revision_preserves_other_skills_and_product_identity():
    plan = startup_plan.StartupPlan(idea="지역 수리 예약", strengths="Python · SQL")
    fields = startup_plan.generate_startup_fields(
        Extract(idea="작업 시간표", format="작업 시간표", strengths="R"),
        "아이템의 핵심 기능을 작업 시간표로 바꿨어요. 보유 역량은 Python이 아니라 R이에요.",
        plan,
    )
    assert not startup_plan._OWN_PROJECT_CHANGE.search("아이템의 핵심 기능을 작업 시간표로 바꿨어요.")
    assert "idea" not in fields and fields["format"] == "작업 시간표"
    assert fields["strengths"] == "SQL · R"


def test_explicit_goal_and_current_preparation_stay_separate_and_create_provisional_quest():
    trace = startup_plan.IntakeTrace()
    original = startup_plan.StartupPlan(idea="수선 상품 예약 앱")
    fields = startup_plan.generate_startup_fields(
        Extract(artifacts="수선 예약 시제품", strengths="Java", goal="시제품 개발"),
        "Java를 배울 계획이에요. 시제품은 아직 없어요. 한 달 이내 수선 예약 시제품을 개발할 계획이에요.",
        original, trace=trace,
    )
    plan = startup_plan.update_plan(original, fields)
    assert not plan.customer and not plan.problem and not plan.strengths
    assert "한 달 이내" in plan.goal and "시제품은 아직 없어요" == plan.artifacts
    assert trace.rejected["strengths"] == "not_grounded_in_asserted_clause"
    assert trace.rejected["artifacts"] == "future_goal_is_not_owned_work"
    [quest] = plan.nodes
    assert quest.action == "prototype" and not quest.requires


def test_report_separates_service_failure_and_defers_only_dependent_checks(monkeypatch, tmp_path):
    case = next(case for case in assistant_quality._load("assistant_cases.json") if case["id"] == "music-assistant")
    replies = iter([unavailable() if index == 1 else candidate(turn["mock"]["startup_fields"])
                    for index, turn in enumerate(case["turns"])])

    def fetch(*args, **kwargs):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.setattr(model, "urlopen", fetch)
    path = tmp_path / "report.json"
    assert assistant_quality.main(["--version", "v3", "--live", "--case", "music-assistant", "--max-requests", "5",
                                   "--output", str(path)]) == 1
    report = json.loads(path.read_text(encoding="utf-8"))
    entry = report["versions"]["v3"]
    turns = entry["cases"][0]["turns"]
    assert report["http_attempts"] == 5 and not entry["cases"][0]["complete"]
    assert entry["summary"]["provider_failures"] == 1 and entry["summary"]["quality_passed_on_success"] == 4
    assert turns[1]["failure_kind"] == "provider" and turns[1]["calls"][0]["upstream_status"] == 503
    assert turns[1]["actual_plan"] == turns[0]["actual_plan"] and not turns[1]["intake"]["committed"]
    assert turns[3]["checks"]["quest"] and turns[3]["skipped_checks"] == {"quest_content": "prior_provider_failure:2"}
    assert not turns[4]["failed_checks"] and turns[4]["actual_plan"]["customer"] == "인디 뮤지션"


def test_v3_keeps_prior_versions_and_env_precedence(monkeypatch, tmp_path, capsys):
    versions = assistant_quality._prompt_versions()
    assert all(versions[v]["STARTUP_INTAKE"] != versions["v3"]["STARTUP_INTAKE"] for v in ("v1", "v2"))
    assert assistant_quality.main(["--live", "--dry-run", "--version", "v2-v3", "--case", "music-assistant",
                                   "--turns", "1", "--max-requests", "2"]) == 0
    output = capsys.readouterr().out
    assert "프롬프트 v2, v3" in output and "실행 상한 2회" in output
    dotenv = tmp_path / "evaluation.env"
    dotenv.write_text("GEMINI_API_KEY=synthetic-file-key\n", encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert assistant_quality._api_key(dotenv) == "synthetic-file-key"
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-process-key")
    assert assistant_quality._api_key(dotenv) == "synthetic-process-key"
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert assistant_quality._api_key(dotenv) == ""


def test_interrupted_run_keeps_completed_turns(monkeypatch, tmp_path):
    calls = 0

    def fetch(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt
        return candidate({"idea": "AI 작곡 보조 서비스"})

    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.setattr(model, "urlopen", fetch)
    path = tmp_path / "interrupted.json"
    assert assistant_quality.main(["--live", "--case", "music-assistant", "--max-requests", "5",
                                   "--output", str(path)]) == 130
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["status"] == "interrupted" and report["http_attempts"] == 2
    [saved] = report["versions"]["v3"]["cases"][0]["turns"]
    assert saved["intake"]["committed"] and "synthetic-key" not in path.read_text(encoding="utf-8")


def test_same_request_id_after_unavailable_retries_once_without_duplicate_save(monkeypatch, tmp_path):
    replies = iter([unavailable(), candidate({"format": "수업 시간 알림"})])
    calls = []

    def fetch(*args, **kwargs):
        calls.append(1)
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(model, "urlopen", fetch)
    service = make_assistant(tmp_path, model.GeminiModel("fixture-key", model.DEFAULT_MODEL, max_503_retries=0))
    state = service.store.get_state("alice")
    state.startup_plan = startup_plan.StartupPlan(idea="교육 예약 플랫폼", customer="복학생")
    service.store.save_state("alice", state)
    with client_for(service) as client:
        client.cookies.set("cuk_session", "alice-session")
        body = {"message": "핵심 기능은 수업 시간 알림이에요.", "mode": "startup_intake", "requestId": "same-request"}
        assert client.post("/api/assistant/chat", json=body).status_code == 503
        assert service.store.get_state("alice").startup_plan == state.startup_plan
        saved = client.post("/api/assistant/chat", json=body)
        assert saved.status_code == 200 and client.post("/api/assistant/chat", json=body).json() == saved.json()
    latest = service.store.get_state("alice")
    assert latest.startup_plan.idea == "교육 예약 플랫폼" and latest.startup_plan.format == "수업 시간 알림"
    assert len(latest.conversations["default"].turns) == 1 and len(calls) == 2
