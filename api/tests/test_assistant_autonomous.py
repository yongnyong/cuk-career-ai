"""Regression checks against saved failure patterns and isolated evaluation tooling."""
import json
from urllib.error import HTTPError

import pytest

from app.assistant import model, startup_plan
from app.assistant.test_chat import make_assistant
from app.assistant.test_documents import client_for
from app.assistant.test_gemini_diagnostics import candidate, response
from eval import assistant_quality
from eval.assistant_budget import BudgetStopped, Ledger
from eval.assistant_web import _client_url


class Extract:
    def __init__(self, **fields):
        self.fields = fields

    def generate(self, instruction, data, schema):
        return self.fields


@pytest.mark.parametrize(("message", "fields", "verified"), [
    ("반려용품 예약 서비스를 만들고 있어요. 고객은 반려견 보호자예요.",
     {"idea": "반려용품 예약 서비스", "customer": "반려견 보호자", "support": "반려견 보호자"}, "customer"),
    ("디자인 경험이 있고 시제품은 아직 없어요.",
     {"strengths": "디자인 경험", "artifacts": "시제품은 아직 없어요", "support": "시제품은 아직 없어요"}, "artifacts"),
    ("판매 채널을 담당해요. 자금 지원은 필요 없어요.", {"support": "자금 지원"}, None),
])
def test_grounded_words_do_not_become_unrequested_support(message, fields, verified):
    trace = startup_plan.IntakeTrace()
    if verified is None:
        assert not startup_plan.generate_startup_fields(
            Extract(**fields), message, startup_plan.StartupPlan(), trace=trace,
        )
    else:
        result = startup_plan.generate_startup_fields(
            Extract(**fields), message, startup_plan.StartupPlan(), trace=trace,
        )
        assert verified in result and "support" not in result
    assert trace.rejected["support"] == "support_request_missing"


@pytest.mark.parametrize("message", ["가격 책정 멘토링이 필요해요.", "필요한 지원은 가격 책정 멘토링이에요."])
def test_explicit_support_request_survives(message):
    fields = startup_plan.generate_startup_fields(
        Extract(support="가격 책정 멘토링"), message, startup_plan.StartupPlan(),
    )
    assert fields["support"] == "가격 책정 멘토링"


def test_startup_advice_uses_consultation_without_changing_plan(tmp_path):
    service = make_assistant(tmp_path)
    client = client_for(service)
    client.cookies.set("cuk_session", "alice-session")
    plan = service.store.get_state("alice")
    plan.startup_plan = startup_plan.update_plan(startup_plan.StartupPlan(), {"idea": "지역 교통 예약 도구"})
    service.store.save_state("alice", plan)
    question = "예약 변경을 검증하려면 어떤 방식으로 시작하는 게 현실적일까요?"
    assert startup_plan.is_intake_advice(question)
    assert not startup_plan.is_intake_advice("핵심 기능은 예약 변경이에요. 뭐부터 확인할까요?")
    request = {"message": question, "context": {"page": "onboarding"}, "mode": "startup_intake", "requestId": "advice-1"}
    first = client.post("/api/assistant/chat", json=request)
    assert first.status_code == 200
    assert client.post("/api/assistant/chat", json=request).json() == first.json()
    assert service.store.get_state("alice").startup_plan == plan.startup_plan
    assert len(service.model.calls) == 1
    assert service.model.calls[0][1]["startupPlan"]["idea"] == plan.startup_plan.idea


def test_startup_questions_use_advice_even_without_a_saved_idea(tmp_path):
    service = make_assistant(tmp_path)
    client = client_for(service)
    client.cookies.set("cuk_session", "alice-session")
    message = "아이템이 없어요. 학과 행사 준비를 도왔어요. 이번 주에 두 시간만 써서 뭘 해 보면 좋을까요?"
    response = client.post("/api/assistant/chat", json={
        "message": message, "mode": "startup_intake", "context": {"page": "onboarding"},
    })
    assert response.status_code == 200
    [(prompt, context, _)] = service.model.calls
    assert "결과를 좌우하는 가정" in prompt and context["startupPlan"] == {}
    assert service.store.get_state("alice").startup_plan is None
    assert startup_plan.is_intake_advice("작동하는 시제품은 있어요. 한 곳에서만 써볼 수 있는데, 첫 테스트에서 뭘 봐야 할까요?")
    assert startup_plan.is_intake_advice("어떤 행동을 보면 다시 쓸지 알 수 있을까요? 금요일에 30분만 있어요.")
    assert startup_plan.is_intake_advice("5점으로 물어보는 게 믿을 만할까요? 실제로 볼 행동 하나를 골라 주세요.")
    assert startup_plan.is_intake_advice("이제 고객에게 시제품을 보여도 될까요")
    assert startup_plan.is_intake_advice("금요일에 들고 갈 체크리스트만 정리해 주세요. 확인할 것 하나면 돼요.")
    assert not startup_plan.is_intake_advice("가까운 목표는 학교 축제 시연이에요. 뭘 먼저 해야 할까요?")


def test_startup_comparison_ignores_a_previous_skill_tree_reference(tmp_path):
    service = make_assistant(tmp_path)
    client = client_for(service)
    client.cookies.set("cuk_session", "alice-session")
    response = client.post("/api/assistant/chat", json={
        "message": "스킬트리보다 지금 비교가 필요해요. 종이 기록과 시제품을 어떻게 비교할까요?",
        "mode": "startup_intake", "context": {"page": "onboarding"},
    })
    assert response.status_code == 200
    [(_, context, _)] = service.model.calls
    assert "skillTreeComparison" not in context and context["startupPlan"] == {}


def test_missing_first_turn_preserves_partial_state_and_changes_advice(monkeypatch, tmp_path):
    prompts = assistant_quality._prompt_versions()
    assert prompts["v3"]["STARTUP_INTAKE"] != prompts["v3.1"]["STARTUP_INTAKE"]
    scripted = iter([
        HTTPError("https://example.invalid", 503, "", {}, response({"error": {"status": "UNAVAILABLE"}})),
        candidate({"format": "사용자 멜로디 분석과 코드 진행 추천"}),
        candidate({"strengths": "Python, 머신러닝, 음악 제작 경험", "artifacts": "시제품은 아직 없어요",
                   "support": "시제품은 아직 없어요"}),
        candidate({"goal": "한 달 이내 코드 진행 추천 시제품을 개발"}),
        candidate({"problem": "코드 진행 초안을 만들기 어렵다는 점"}),
    ])

    def fetch(*args, **kwargs):
        reply = next(scripted)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(model, "urlopen", fetch)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-secret")
    output = tmp_path / "test.json"
    ledger = Ledger(tmp_path / "ledger.json", "development")
    ledger.initialize(5, 0)
    assert assistant_quality.main(["--case", "music-assistant", "--version", "v3.1", "--live", "--max-requests", "5",
                                   "--ledger", str(ledger.path), "--output", str(output)]) == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    case = report["versions"]["v3.1"]["cases"][0]
    first, _, third, fourth, fifth = case["turns"]
    assert first["failure_kind"] == "provider" and not case["complete"]
    assert third["intake"]["rejected"]["support"] == "support_request_missing"
    assert "support" not in third["actual_plan"]
    assert fourth["actual_plan"]["goal"] == fifth["actual_plan"]["goal"]
    assert not fifth["repeated_answer"] and fourth["answer"] != fifth["answer"]
    assert report["http_attempts"] == 5 and "fixture-secret" not in output.read_text(encoding="utf-8")


def test_budget_is_shared_across_restart_and_preserves_final_reserve(tmp_path):
    path = tmp_path / "ledger.json"
    Ledger(path, "development").initialize(3, 1)
    assert Ledger(path, "development").reserve("generateContent", 0) == 0
    # A process exit before response bookkeeping still consumes a slot.
    restarted = Ledger(path, "development")
    assert restarted.reserve("generateContent", 1) == 1
    assert restarted.summary()["pending"] == 2
    with pytest.raises(BudgetStopped):
        restarted.reserve("generateContent", 0)
    final = Ledger(path, "final")
    final.finish(final.reserve("generateContent", 0), status=200, usage={"promptTokenCount": 25})
    assert final.summary()["remaining"] == 0 and final.summary()["tokens"]["promptTokenCount"] == 25
    with pytest.raises(ValueError):
        final.initialize(3, 1)


def test_shared_budget_halts_transport_after_two_503_responses(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "ledger.json", "development")
    ledger.initialize(5, 1)
    requests = []

    def fetch(request, timeout):
        requests.append(request.method)
        raise HTTPError("https://example.invalid", 503, "", {}, response({"error": {"status": "UNAVAILABLE"}}))

    monkeypatch.setattr(model, "urlopen", fetch)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-secret")
    path = tmp_path / "result.json"
    assert assistant_quality.main([
        "--live", "--case", "music-assistant", "--version", "v3.1", "--max-requests", "5", "--ledger",
        str(ledger.path), "--output", str(path),
    ]) == 1
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["status"] == "budget_exhausted" and report["stop_reason"] == "provider_circuit_open"
    assert report["shared_budget"]["halted"]
    assert requests == ["POST", "POST"] and report["http_attempts"] == 2
    assert report["versions"]["v3.1"]["cases"][0]["turns"][-1]["failure"] == "evaluation_budget"


def test_candidate_live_evaluation_requires_persistent_budget(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unapproved evaluation checked the API key")

    monkeypatch.setattr(assistant_quality, "_api_key", forbidden)
    with pytest.raises(SystemExit) as error:
        assistant_quality.main(["--live", "--max-requests", "1", "--version", "v3.1"])
    assert error.value.code == 2


def test_blind_report_withholds_version_names_and_scores(tmp_path):
    source, pack, key = (tmp_path / name for name in ("source.json", "pack.json", "key.json"))
    assert assistant_quality.main(["--case", "music-assistant", "--version", "v3-v3.1", "--output", str(source)]) == 0
    assert assistant_quality.main(["--blind-from", str(source), "--output", str(pack), "--blind-key", str(key)]) == 0
    review = json.loads(pack.read_text(encoding="utf-8"))
    mapping = json.loads(key.read_text(encoding="utf-8"))
    assert review["source_mode"] == "mock"
    assert set(mapping["music-assistant"].values()) == {"v3", "v3.1"}
    assert all(response["review"] is None for response in review["scenarios"][0]["responses"])
    assert "v3.1" not in pack.read_text(encoding="utf-8")


@pytest.mark.parametrize("url", ["https://example.com:8298", "http://127.0.0.1:8298/admin", "http://127.0.0.1"])
def test_web_runner_refuses_nonisolated_url_shapes(url):
    with pytest.raises(ValueError):
        _client_url(url)
