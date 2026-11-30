"""Reproduce consultation risks using synthetic transports and local state."""
import pytest

from app.assistant.advice import learning_context
from app.assistant.contracts import ChatRequest, Fact
from app.assistant.privacy import consultation_limits, protect_consultation_advice
from app.assistant.startup_plan import IntakeTrace, StartupPlan, generate_startup_fields, update_plan
from app.assistant.test_chat import make_assistant
from eval import assistant_quality
from eval.assistant_budget import Ledger


def test_rebuttal_does_not_replace_customer_problem_but_explicit_goal_is_kept():
    class Extract:
        def generate(self, instruction, data, schema):
            return {"problem": "참가자가 저한테 맞춰 답할 수 있어요", "goal": "금요일에 처리 시간을 비교"}

    previous = update_plan(StartupPlan(), {
        "idea": "물품 대여표", "customer": "동아리 담당자", "problem": "반납 물품을 찾기 어려워요",
    })
    trace = IntakeTrace()
    fields = generate_startup_fields(
        Extract(), "참가자가 저한테 맞춰 답할 수 있어요. 가까운 목표는 금요일에 처리 시간을 비교하는 거예요.",
        previous, trace=trace,
    )
    updated = update_plan(previous, fields)
    assert trace.rejected["problem"] == "field_assertion_missing"
    assert updated.problem == previous.problem
    assert "금요일에 처리 시간을 비교" in updated.goal


def test_tentative_idea_does_not_set_goal_and_does_not_erase_existing_plan():
    class Extract:
        def generate(self, instruction, data, schema):
            return {"goal": "시연을 할지 고민 중", "strengths": "Python"}

    previous = StartupPlan(goal="취소 기록 비교")
    fields = generate_startup_fields(
        Extract(), "다음 주에 시연을 할지 고민 중이에요. Python을 쓸 줄 알아요.", previous,
    )
    assert fields == {"strengths": "Python"}
    assert update_plan(previous, fields).goal == previous.goal


def test_old_source_limit_reaches_consultation_and_blocks_capture_advice(tmp_path):
    service = make_assistant(tmp_path)
    service.model.answer = {"answer": "응답 수로 비교해 보세요."}
    service.chat("alice", ChatRequest(message="회사 원본은 외부에 공개할 수 없어요. 집계 방법만 알려 주세요."))
    for _ in range(7):
        service.chat("alice", ChatRequest(message="응답 수는 무엇인가요?"))
    service.model.calls.clear()
    service.model.answer = {
        "answer": "표의 한계를 한 줄로 설명해요. 지금 엑셀 표 하나를 캡처하고 지원서에 붙여 보세요."
    }
    result = service.chat("alice", ChatRequest(message="앞서 말한 포트폴리오 자료는 뭘 넣을까요?"))
    [(_, payload, _)] = service.model.calls
    assert payload["activeLimits"] == ["공개할 수 없는 원본과 캡처는 결과물에서 빼요."]
    assert len(payload["conversation"]["recent"]) <= 6
    assert "원본은 외부에 공개할 수 없어요" not in repr(payload["conversation"]["recent"])
    assert "표의 한계를 한 줄로 설명해요" in result.answer
    assert "가상 예시" in result.answer and "캡처하고" not in result.answer


def test_source_permission_is_scoped_and_cannot_be_hypothetical():
    prior = ["회사 원본은 공개할 수 없어요. 고객 연락처는 수집하면 안 돼요."]
    assert "source" in consultation_limits("그 원본의 공개 허가를 받았다고 가정하면 제출할까요?", prior)
    assert consultation_limits("그 원본의 공개 허가를 받았어요. 자료를 제출할까요?", prior) == {}
    assert consultation_limits("첫 고객 테스트 체크리스트를 짜 주세요.", prior) == {"contact": "연락처를 수집하지 않아요."}


def test_safe_synthetic_advice_is_preserved_and_contact_collection_is_not():
    safe = "원본은 빼고 가상 표를 캡처하세요. 표 아래에는 비교 기준을 적어요."
    assert protect_consultation_advice(safe, {"source": "제한"}) == safe
    assert protect_consultation_advice("가상 주문을 만든 뒤 연락처를 받아서 정리하세요. 처리 시간을 재요.",
                                      {"contact": "제한"}) == (
        "연락처 없이 참가자별 임의 번호로 관찰 결과만 기록해요. 처리 시간을 재요."
    )
    no_contact = "연락처 없이 참가자별 기록만 수집하세요."
    assert protect_consultation_advice(no_contact, {"contact": "제한"}) == no_contact


def test_agreed_name_lookup_after_many_turns_stays_local(tmp_path):
    service = make_assistant(tmp_path)
    service.model.answer = {"answer": "그렇게 써 볼게요."}
    service.chat("alice", ChatRequest(message="예시 이름을 연습표라고 정해 주세요."))
    for _ in range(7):
        service.chat("alice", ChatRequest(message="표의 행이 무엇인가요?"))
    service.model.calls.clear()
    answer = service.chat("alice", ChatRequest(message="앞서 정한 예시 이름은 무엇이었나요?"))
    assert answer.answer == "앞서 정한 예시 이름은 ‘연습표’예요."
    assert service.model.calls == []


def test_learning_uses_current_budget_and_only_topic_relevant_skill_evidence():
    facts = [
        Fact(id="py", kind="skill", value="Python", progress="beginner", source="user_claim"),
        Fact(id="sql", kind="skill", value="SQL", progress="intermediate", source="user_claim"),
        Fact(id="time", kind="study_time", value="주 1시간 30분", source="user_claim"),
    ]
    context = learning_context("오늘은 25분만 쓸 수 있어요. Python 실습 방법은요?", facts, None, None, set())
    assert context["weeklyMinutes"] == 90 and context["currentTimeLimitMinutes"] == 25
    assert [entry["skill"] for entry in context["skillEvidence"]] == ["Python"]
    assert context["skillEvidence"][0]["records"][0]["progress"] == "beginner"


def test_validation_quest_checks_an_observable_outcome_and_preserves_completed_work():
    plan = update_plan(StartupPlan(), {
        "idea": "물품 대여표", "customer": "동아리 담당자", "artifacts": "작동하는 시제품",
        "goal": "금요일에 누락 확인 시간을 줄이는 시연",
    })
    quest = next(node for node in plan.nodes if node.action == "demo")
    assert "동아리 담당자가" in quest.completion and "가상 입력" in quest.completion and "누락 수" in quest.completion
    quest.completed = True
    revised = update_plan(plan, {"strengths": "엑셀"})
    completed = next(node for node in revised.nodes if node.id == quest.id)
    assert completed.completed and completed.completion == quest.completion


def test_live_replay_leaves_halted_ledger_and_previous_output_untouched(tmp_path, monkeypatch):
    path = tmp_path / "budget.json"
    ledger = Ledger(path, "development")
    ledger.initialize(10, 3)
    for _ in range(2):
        ledger.finish(ledger.reserve("generateContent", 0), status=503)
    original = path.read_bytes()
    output = tmp_path / "previous.json"
    output.write_text("previous result", encoding="utf-8")
    monkeypatch.setattr(assistant_quality, "_api_key", lambda: pytest.fail("read key behind a halted ledger"))
    with pytest.raises(SystemExit, match="2"):
        assistant_quality.main(["--live", "--case", "undecided", "--version", "r10-r15",
                                "--max-requests", "4", "--ledger", str(path), "--output", str(output)])
    assert path.read_bytes() == original
    assert output.read_text(encoding="utf-8") == "previous result"


def test_startup_advice_with_project_background_uses_a_single_consultation(tmp_path):
    service = make_assistant(tmp_path)
    service.model.answer = {"answer": "같은 순서의 가상 주문으로 두 방식을 비교해요."}
    result = service.chat("alice", ChatRequest(
        mode="startup_intake", context={"page": "onboarding"},
        message="종이 모형을 만들었어요. 실제 고객과 만나기 전에 어떻게 비교하면 좋을까요?",
    ))
    [(_, context, _)] = service.model.calls
    assert "startupPlan" in context and not result.memory_updated
    assert service.memory("alice") == []
