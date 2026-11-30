"""Regression checks for assistant quality, always using synthetic transport."""
import json
from datetime import timedelta

from app.assistant import model, startup_plan
from app.assistant.context import describe_opportunity, select_opportunities
from app.assistant.contracts import ChatRequest, ChatResult, Conversation, MemoryEdit, Screen, Turn
from app.assistant.history import model_history
from app.assistant.memory import needs_extraction
from app.assistant.repository import MockCareerData
from app.assistant.response_style import concise_consultation
from app.assistant.startup_tasks import ACTION_HINTS, artifact_types, goal_intent
from app.assistant.test_gemini_diagnostics import candidate
from app.assistant.test_chat import make_assistant
from eval import assistant_quality


def test_synthetic_quality_suite_compares_prompts_on_shared_schemas(tmp_path):
    path = tmp_path / "quality.json"
    assert assistant_quality.main(["--version", "both", "--output", str(path)]) == 0
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["mode"] == "mock" and report["http_attempts"] == 0
    v1, v2 = (report["versions"][version] for version in ("v1", "v2"))
    assert len(v1["cases"]) == len(v2["cases"]) >= 20
    assert v1["prompts"]["CONSULTATION"]["sha256"] != v2["prompts"]["CONSULTATION"]["sha256"]
    for before, after in zip(v1["cases"], v2["cases"], strict=True):
        assert before["id"] == after["id"] and before["passed"] and after["passed"]
        for old, new in zip(before["turns"], after["turns"], strict=True):
            assert [call["schema_sha256"] for call in old["calls"]] == [call["schema_sha256"] for call in new["calls"]]
    music = next(case for case in v2["cases"] if case["id"] == "music-assistant")
    assert music["repeated_questions"] == music["repeated_quests"] == 0
    assert all(len(turn["calls"]) == 1 for turn in music["turns"])


def test_gemini_quality_dry_run_never_loads_a_model(monkeypatch, capsys):
    def unexpected(*args, **kwargs):
        raise AssertionError("dry run attempted to initialize Gemini")

    monkeypatch.setattr(assistant_quality, "EvaluationGemini", unexpected)
    assert assistant_quality.main(["--live", "--dry-run", "--version", "both", "--case", "music-assistant"]) == 0
    assert "계획상 최대 10회" in capsys.readouterr().out


def test_name_recall_flags_a_long_answer_even_when_it_contains_the_name():
    case = next(case for case in assistant_quality._load("assistant_cases.json")
                if case["id"] == "history-follow-up")
    case["turns"][0]["message"] = "가상 학습 예시에 이름을 하나 붙여 줄래요?"
    case["turns"][1]["mock"]["consultation"]["answer"] = (
        "별빛노트 프로젝트에서 개인정보 삭제는 민감한 식별 정보를 없애는 과정이에요. "
        "데이터 형식을 확인하고 공개 전에 제거할 필드 목록을 만든 뒤 각 필드의 처리 기준을 기록해 보세요."
    )
    model = assistant_quality.EvaluationModel(None, ())
    result = assistant_quality._run_case(case, model, assistant_quality.RequestBudget(0))
    assert result["complete"] and not result["passed"]
    assert result["turns"][1]["failed_checks"] == ["answer_length"]


def test_name_recall_uses_the_explicit_previous_name_without_generation():
    case = next(case for case in assistant_quality._load("assistant_cases.json")
                if case["id"] == "history-follow-up")
    case["turns"][1]["mock"] = {}
    model = assistant_quality.EvaluationModel(None, ())
    result = assistant_quality._run_case(case, model, assistant_quality.RequestBudget(0))
    assert result["passed"]
    assert result["turns"][1]["answer"] == "앞서 정한 예시 이름은 ‘별빛노트’예요."
    assert result["turns"][1]["calls"] == []


def test_name_recall_asks_for_context_when_the_conversation_is_empty(tmp_path):
    service = make_assistant(tmp_path)
    reply = service.chat("alice", ChatRequest(message="앞서 정한 이름이 뭐였죠?"))
    assert reply.answer == "어느 예시의 이름을 말씀하시는지 알려 주세요."
    assert service.model.calls == []


def test_live_evaluation_enforces_one_cumulative_http_request(monkeypatch, tmp_path):
    calls = []

    def transport(request, timeout):
        calls.append(request.method)
        return candidate({"idea": "AI 작곡 보조 서비스", "customer": "인디 뮤지션"})

    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-audit-key")
    monkeypatch.setattr(model, "urlopen", transport)
    path = tmp_path / "limited.json"
    assert assistant_quality.main(["--live", "--case", "music-assistant", "--version", "both",
                                   "--max-requests", "1", "--output", str(path)]) == 1
    report = json.loads(path.read_text(encoding="utf-8"))
    assert calls == ["POST"] and report["http_attempts"] == 1
    assert report["versions"]["v1"]["cases"][0]["turns"][-1]["failure"] == "request_budget"
    assert "synthetic-audit-key" not in path.read_text(encoding="utf-8")


def test_startup_retains_validated_wire_schema_and_distinguishes_stage_from_intent():
    schema = startup_plan._FIELDS_SCHEMA
    assert set(schema) == {"type", "properties"} and schema["type"] == "OBJECT"
    assert set(schema["properties"]) == {*startup_plan.FACT_FIELDS, "evidence"}
    assert schema["properties"]["evidence"] == {
        "type": "OBJECT", "properties": {key: {"type": "STRING"} for key in startup_plan.FACT_FIELDS if key != "action"},
    }
    for key in startup_plan.FACT_FIELDS:
        assert schema["properties"][key] == ({"type": "STRING", "enum": [action for action in ACTION_HINTS if action]}
                         if key == "action" else {"type": "STRING"})
    assert goal_intent("한 달 이내 시제품을 개발하기") == "prototype"
    assert goal_intent("한 달 이내 시제품을 시연하기") == "demo"
    assert artifact_types("시제품은 없고 디자인 도안은 있어요.") == {"design"}
    assert artifact_types("작동하는 시제품이 있었어요. 시제품은 개발 전이에요.") == set()
    assert artifact_types("시제품은 아직 개발 중이에요.") == set()


def test_consultation_limits_generic_questions_and_retains_explicit_claims_for_memory():
    answer = "좋은 아이디어네요! 먼저 표 하나를 만들어 보세요. 시간이 있나요? 어떤 자료가 있나요?"
    result = concise_consultation(answer, "무엇부터 해볼까요?")
    assert "아이디어네요" not in result and "표 하나" in result and result.count("?") == 1
    assert not needs_extraction("데이터 분석가와 데이터 엔지니어의 업무 차이를 설명해 줘.")
    assert not needs_extraction("진로를 아직 못 정했어요. 무엇부터 살펴볼까요?")
    assert needs_extraction("저는 Python을 배웠어요. 다음 실습을 추천해 줘.")


def test_consultation_polishes_informal_sentence_endings_without_touching_quotes():
    answer = '우선 표를 정리하면 돼. 이 방법이 쉬울 것 같아. "이렇게 해 봐."라는 문장도 적어 보세요.'
    result = concise_consultation(answer, "어디서 시작할까요?")
    assert result == '우선 표를 정리하면 돼요. 이 방법이 쉬울 것 같아요. "이렇게 해 봐."라는 문장도 적어 보세요.'


def test_explicit_callback_keeps_one_matching_older_public_turn():
    def turn(text, memory=False):
        return Turn(timestamp=assistant_quality.NOW, message=text, memory_evidence=memory, context=Screen(),
                    result=ChatResult(answer="가상 답변", conversation_id="default"))

    history = Conversation(turns=[turn("별빛기록 예시를 정했어요."),
                                  turn("별빛기록 기억 설정", memory=True),
                                  *[turn(f"그다음 예시 {i}") for i in range(6)]])
    selected = model_history(history, topic="아까 별빛기록 예시를 다시 알려 줘")
    assert len(selected["recent"]) == 6
    assert selected["recent"][0]["user"] == "별빛기록 예시를 정했어요."
    assert "기억 설정" not in json.dumps(selected, ensure_ascii=False)

    opening = model_history(history, topic="처음에 말씀드린 제약을 기억하나요?")
    assert len(opening["recent"]) == 6
    assert opening["recent"][0]["user"] == "별빛기록 예시를 정했어요."


def test_future_postings_are_only_selected_for_explicit_future_search():
    data = MockCareerData({})
    item = data.opportunities["mock-job-001"]
    item.opens_at = assistant_quality.NOW + timedelta(days=4)
    args = ([], None, assistant_quality.NOW)
    ordinary, _ = select_opportunities(data, Screen(), "취업 공고 추천해 줘.", *args)
    future, issue = select_opportunities(data, Screen(), "접수 예정 취업 공고를 추천해 줘.", *args)
    assert not ordinary and issue is None
    [selected] = future
    assert selected.upcoming and not selected.open and "접수 시작 전" in describe_opportunity(selected)


def test_document_evidence_selector_receives_requirements_from_selected_posting(tmp_path):
    service = make_assistant(tmp_path)
    fact = service.add_memory("alice", MemoryEdit(kind="project", value="Python 기초 프로젝트", detail="주문 데이터를 집계했어요."))
    service.model.fact_ids = [fact.id]
    reply = service.chat("alice", ChatRequest(message="이 공고에 낼 지원동기를 작성해 줘.",
                                             context=Screen(opportunity_id="mock-job-001")))
    posting = service.model.calls[-1][1]["targetPosting"]
    assert posting["mock"] and "Python 기초" in posting["requirements"]
    assert "Python 기초 프로젝트" in reply.answer
