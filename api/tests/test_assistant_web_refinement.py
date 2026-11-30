"""Reproduce reported website requests through the same authenticated chat route."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.assistant.errors import ModelTimeout
from app.assistant.model import GeminiModel, RoutedModel, _STAGE, generate_for
from app.assistant.repository import JsonAssistantStore
from app.assistant.router import make_router
from app.assistant.service import AssistantService
from app.assistant.service_data import ServiceCareerData
from app.assistant.prompts import ANSWER_SCHEMA

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)
DEMO_PROFILE = {
    "departmentId": "social-welfare", "grade": 2, "careerInterest": "employment",
    "status": "재학", "jobId": "sw-social", "interests": ["sw-youth"],
    "skills": {"SW-SOCIAL": "self"}, "weeklyHours": 5,
}


class ObservedModel:
    def __init__(self):
        self.calls = []
        self.fields = {}
        self.quests = []

    def generate(self, prompt, context, schema):
        stage = _STAGE.get()
        self.calls.append((stage, prompt, context))
        if stage == "startup_fields":
            return self.fields
        if stage == "startup_quests":
            return {"quests": self.quests}
        if stage == "memory":
            if "일주일에 6시간" in context["message"]:
                return {"updates": [{"kind": "study_time", "action": "set", "value": "일주일에 6시간",
                                     "quote": "일주일에 6시간 정도 가능해."}]}
            raise ModelTimeout("simulated extraction timeout")
        return {"answer": "현재 질문에 맞는 판단을 설명해요.\n\n다음으로 시도할 방법을 살펴보세요.", "updates": []}


def posting(pid, title, text, required=(), documents=()):
    url = f"https://example.test/notices/{pid}"
    return {
        "id": pid, "type": "인턴십", "title": title, "org": "합성 기관", "source": {"url": url},
        "versions": [{"version": 1, "deadline": "2026-12-15"}],
        "sections": [{"id": "body", "title": "모집 요강", "text": text, "src": url}],
        "required": list(required), "documents": list(documents),
    }


@pytest.fixture
def setup(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'postings.db').as_posix()}"
    monkeypatch.setenv("CAREER_DATABASE_URL", url)
    from app.career.opportunity_search import OpportunitySearch, SearchSection

    engine = create_engine(url)
    SearchSection.__table__.create(engine, checkfirst=True)
    data = ServiceCareerData(None, None, lambda user: DEMO_PROFILE if user == "demo" else {})
    rows = [
        posting("welfare", "사회복지기관 대학생 현장실습", "사회복지 실습은 재학생을 대상으로 하며 담당자와 프로그램을 운영합니다.",
                ({"key": "grade", "label": "2학년 재학생", "grades": [2]},), ("현장실습 신청서",)),
        posting("youth", "청소년 비영리기관 인턴십", "청소년 상담을 지원하며 사전 교육을 이수해야 합니다.",
                ({"key": "other", "label": "사전 교육 이수"},)),
        posting("bakery", "제과제빵 생산직", "제빵 공정의 반죽과 포장을 담당하며 경력자를 모집합니다."),
        posting("ship", "조선소 교통안전요원", "대형 장비 출입을 통제하고 안전 지침을 점검합니다."),
    ]
    data.search = OpportunitySearch(sessionmaker(engine), lambda: rows, version=lambda: len(rows))
    model = ObservedModel()
    store = JsonAssistantStore(tmp_path / "accounts")
    service = AssistantService(data, store, model, lambda: NOW)
    app = FastAPI()

    def account(request: Request):
        return SimpleNamespace(id=request.cookies.get("session", "student"))

    app.include_router(make_router(account, service))
    with TestClient(app) as client:
        yield client, service, model, rows
    engine.dispose()


def turn(client, message, conversation="main", *, request_id=None, **body):
    response = client.post("/api/assistant/chat", json={
        "message": message, "conversationId": conversation, "requestId": request_id, **body,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_employment_synthesis_keeps_current_direction_and_latest_availability(setup):
    client, service, model, _ = setup
    assert client.patch("/api/assistant/startup-plan", json={"revision": 0, "fields": {
        "idea": "음악 작곡·편곡 AI", "goal": "한 달 이내 시제품 개발",
    }}).status_code == 200
    for name in ("작곡 모델", "음악 제작", "가상 프로젝트"):
        assert client.post("/api/assistant/memory", json={"kind": "project", "value": name}).status_code == 201
    messages = [
        "나는 인공지능학과 4학년인데 아직 어떤 직무로 취업할지 결정하지 못했어.",
        "Python과 머신러닝을 공부하기는 했는데 혼자 프로젝트를 완성할 정도로 잘하지는 못해.",
        "AI 개발자랑 백엔드 개발자 중에서 현실적으로 어떤 쪽을 준비하는 게 좋을까?",
        "그런데 AI 개발자는 전망이 좋으니까 무조건 AI 쪽으로 가는 게 낫지 않아?",
        "졸업까지 3개월 정도 남았고 하루에 2시간 정도 공부할 수 있어.",
        "그럼 당장 내일부터 뭘 하면 좋을까?",
        "포트폴리오용 프로젝트를 하나 만든다면 어떤 프로젝트가 좋을까?",
        "생각해 보니까 모델 개발보다는 AI를 활용한 서비스 개발에 더 관심이 있는 것 같아.",
        "그리고 하루 2시간은 어려울 것 같아. 일주일에 6시간 정도 가능해.",
        "지금까지 내가 말한 내용을 바탕으로 최종적인 취업 준비 방향을 정리해 줘.",
    ]
    for index, message in enumerate(messages):
        reply = turn(client, message, request_id=f"employment-{index}")
        assert "새 기억을 저장할 수 없었어요" not in reply["answer"]
    stage, prompt, context = model.calls[-1]
    assert stage.startswith("consultation") and "startupPlan" not in context
    assert "아이템의 기능" not in prompt and "selectedSkill" not in context
    history = [item["user"] for item in context["conversation"]["recent"]]
    assert messages[0] in history and messages[8] in history
    assert any("6시간" in item["value"] for item in context["facts"])
    assert "음악 작곡" not in str(context)
    assert reply == turn(client, messages[-1], request_id="employment-9")
    assert service.store.get_state("student").startup_plan.goal == "한 달 이내 시제품 개발"


def test_mixed_goal_history_recovers_only_attributable_older_user_evidence(setup):
    from app.assistant.contracts import ChatResult, Conversation, Screen, Turn

    client, service, model, _ = setup
    def prior(scope, message, **kwargs):
        return Turn(timestamp=NOW, consultation_scope=scope, message=message, context=Screen(),
                    result=ChatResult(conversation_id="main", answer="과거 비서의 추측"), **kwargs)

    state = service.store.get_state("student")
    state.conversations["main"] = Conversation(summary="다른 목적의 누적 요약", turns=[
        prior("startup", "공연 대관 창업 구상"),
        prior("employment", "편집 취업을 위해 교정 원고 두 편을 모아 뒀어."),
        prior("employment", "저장 전용 발언", memory_evidence=True),
        prior(None, "주제가 불명확한 초기 발언"),
        *[prior("employment", "상담을 이어가자.") for _ in range(5)],
        prior("employment", "이번 주는 금요일 45분만 가능해."),
    ])
    service.store.save_state("student", state)
    turn(client, "그럼 이번 주엔 어디부터 시작할까?")
    history = model.calls[-1][2]["conversation"]
    assert "교정 원고 두 편" in history["summary"]
    assert history["recent"][-1]["user"] == "이번 주는 금요일 45분만 가능해."
    for excluded in ("창업", "누적 요약", "저장 전용", "불명확", "비서의 추측"):
        assert excluded not in history["summary"]


@pytest.mark.parametrize(("interest", "message", "uses_plan"), [
    ("startup", "알림을 자동화할까, 수동으로 먼저 시험해 볼까?", True),
    ("startup", "취업 지원용 포트폴리오를 먼저 만들어야 할까?", False),
    ("startup", "사회복지사의 역할을 설명해 줘.", False),
    ("startup", "발표 자료부터 만들까, 팀원들하고 내용을 먼저 정할까?", False),
    ("employment", "알림을 자동화할까, 수동으로 먼저 시험해 볼까?", False),
])
def test_home_project_choice_after_intake(setup, monkeypatch, interest, message, uses_plan):
    from app.assistant.contracts import ChatResult, Conversation, Screen, Turn, UserState
    from app.assistant.startup_plan import StartupPlan

    client, service, model, _ = setup
    client.cookies.set("session", "demo")
    monkeypatch.setitem(DEMO_PROFILE, "careerInterest", interest)
    plan = StartupPlan(idea="변경 공지 도구", artifacts="종이 양식 한 장")
    prior = Turn(timestamp=NOW, message="종이 양식 한 장을 정리했어.",
                 consultation_scope="startup", context=Screen(page="onboarding"),
                 result=ChatResult(answer="양식이 있군요.", conversation_id="main"))
    service.store.save_state("demo", UserState(startup_plan=plan, conversations={"main": Conversation(turns=[prior])}))
    turn(client, message, context={"page": "home"})
    stage, _, data = model.calls[-1]
    assert stage == "consultation"
    assert ("startupPlan" in data) == uses_plan
    assert (prior.message in [entry["user"] for entry in data["conversation"]["recent"]]) == uses_plan


def test_startup_intake_repeats_technical_advice_and_saves_designed_quests(setup):
    client, service, model, _ = setup
    def intake(text, **kwargs):
        return turn(client, text, conversation="startup", mode="startup_intake", context={"page": "onboarding"}, **kwargs)

    model.fields = {"idea": "근거 없는 아이템명"}
    intake("AI를 활용해서 인디 뮤지션들의 작곡과 편곡을 도와주는 서비스를 만들고 싶어. 아직 개발은 시작하지 않았어.")
    model.fields = {"customer": "작곡 경험이 부족하거나 혼자 음악을 제작하는 싱어송라이터야"}
    intake("주요 고객은 작곡 경험이 부족하거나 혼자 음악을 제작하는 싱어송라이터야.")
    model.fields = {"format": "멜로디 분석 및 코드 진행·편곡 방향 추천"}
    feature = "음악을 대신 만들어주는 것보다는 사용자가 만든 멜로디를 분석해서 어울리는 코드 진행과 편곡 방향을 추천하는 서비스야."
    intake(feature)
    previous = service.store.get_state("student").startup_plan
    intake(feature)
    assert service.store.get_state("student").startup_plan.format == previous.format
    model.fields = {"strengths": "Python · 머신러닝 · 음악 제작 경험", "artifacts": "시제품 없음"}
    intake("Python과 머신러닝을 공부했고 음악 제작 경험도 있어. 아직 팀원이나 시제품은 없어.")
    for _ in range(2):
        before = len(model.calls)
        intake("이 서비스를 만들려면 생성형 AI 모델을 직접 학습시켜야 할까?")
        assert [call[0] for call in model.calls[before:]] == ["consultation"]
    model.fields = {"goal": "한 달 이내 코드 진행 추천 MVP 개발"}
    intake("한 달 안에 코드 진행 추천 기능을 가진 시제품을 만들고 싶어.")
    intake("시장조사나 고객 인터뷰보다 일단 제품부터 만드는 게 낫지 않을까?")
    model.quests = [
        {"title": "멜로디 입력 구현", "action": "음표 입력 세 종류를 준비해요.", "deliverable": "입력 예제 파일",
         "done": "세 가지 예제에서 음표 값을 읽어요.", "reason": "추천 로직을 검증할 입력이 필요해요.", "prerequisites": []},
        {"title": "코드 후보 검증", "action": "코드 후보를 동일한 입력으로 비교해요.", "deliverable": "비교 결과표",
         "done": "실패 사례와 이유를 한 건 기록해요.", "reason": "시제품 성능의 기준을 잡아요.", "prerequisites": [1]},
    ]
    ask = "지금까지 이야기한 내용을 기반으로 내가 실제로 수행해야 할 창업 준비 과제를 만들어 줘."
    assert "멜로디 입력 구현" in intake(ask, request_id="quests")["answer"]
    plan = service.store.get_state("student").startup_plan
    assert plan.customer.endswith("싱어송라이터") and "한 달" in plan.goal
    assert plan.format and plan.nodes[1].requires == [plan.nodes[0].id]
    assert "팀이 이미 보유한" not in str(plan.nodes)
    assert [call[0] for call in model.calls].count("startup_quests") == 1
    intake(ask, request_id="quests")
    assert [call[0] for call in model.calls].count("startup_quests") == 1


def test_program_context_and_catalog_graph_use_demo_provenance(setup):
    client, service, model, _ = setup
    client.cookies.set("session", "demo")
    program = {"page": "tree", "jobId": "sw-social", "programId": "ACT-cuk-bootcamp-277842"}
    questions = [
        "해당 노드는 어떻게 준비하면 돼?", "지금 내가 보고 있는 스킬트리 노드가 왜 필요한 거야?",
        "이전에 공부한 내용도 있는데 처음부터 전부 학습해야 해?",
        "이 역량을 확보했다는 걸 보여줄 수 있는 실습 과제를 추천해 줘.",
        "이걸 완료하면 다음으로 어떤 역량을 준비하는 게 좋아?",
    ]
    for question in questions:
        turn(client, question, context=program)
        context = model.calls[-1][2]
        node = context["selectedProgram"]
        assert "부트캠프" in node["title"] and "OT" in node["requirements"]
        assert node["graphRelationships"] == "unverified" and node["completion"] == "unrecorded"
        assert {"사회복지학과", "2"} <= {item["value"] for item in context["facts"]}
        assert "skillGraph" not in context and "사회적경제" not in node["description"]
    selected = {"page": "tree", "jobId": "sw-social", "skillId": "SW-SOCIAL"}
    turn(client, "이 노드의 활용법을 예시로 설명해 줘.", context=selected)
    graph = model.calls[-1][2]["skillGraph"]
    assert graph["nodes"][0]["completion"] == "self_reported"
    tree = service.data.get_skill_tree("sw-social")
    assert all(edge["from"] in tree.prerequisites[edge["to"]] for edge in graph["edges"])


def test_personalized_search_and_references_read_latest_versions_without_search(setup, monkeypatch):
    client, service, _, rows = setup
    client.cookies.set("session", "demo")
    request = "지금 내 상황에서 지원할 만한 공고를 찾아 줘."
    first = turn(client, request, conversation="notices", retrieval={"scope": "suggested", "query": "", "postingIds": ["ship"]})
    assert [item["id"] for item in first["opportunities"]] == ["welfare", "youth"]
    def unexpected(*args, **kwargs):
        pytest.fail("A posting follow-up started a new search")

    monkeypatch.setattr(service.data.search, "search", unexpected)
    eligibility = turn(client, "그중에서 내가 실제로 지원 자격을 충족하는 공고는 뭐야?", conversation="notices")
    assert [item["conditions"][0]["verdict"] for item in eligibility["opportunities"]] == ["pass", "check"]
    updated = posting("welfare", rows[0]["title"], "사회복지 현장실습 진행을 돕습니다.", rows[0]["required"], ("새 실습 신청서",))
    updated["versions"][0]["version"] = 2
    rows.append(updated)
    best = turn(client, "가장 적합한 공고 하나를 골라서 부족한 역량과 준비해야 할 서류를 알려 줘.", conversation="notices")
    assert [item["id"] for item in best["opportunities"]] == ["welfare"]
    assert "새 실습 신청서" in best["answer"] and "부족한 역량" in best["answer"]
    referenced = turn(client, "아까 추천한 2번 공고 원문도 보여 줘.", conversation="notices")
    assert [item["id"] for item in referenced["opportunities"]] == ["youth"]
    assert not turn(client, "앞에서 추천한 공고를 보여 줘.", conversation="separate")["opportunities"]


@pytest.mark.parametrize("message", ["그중 하나의 지원자격과 필요서류를 알려줘", "그중 하나의 지원 자격과 필요 서류를 알려줘"])
@pytest.mark.parametrize("page", ["opportunities", "tree"])
def test_one_of_previous_postings_looks_up_only_the_first_recommendation(setup, message, page):
    client, service, _, _ = setup
    client.cookies.set("session", "demo")
    first = turn(client, "지금 내 상황에서 지원할 만한 공고를 찾아 줘.", context={"page": "opportunities"})
    assert [o["id"] for o in first["opportunities"]] == ["welfare", "youth"]
    screen = {"page": page, **({"jobId": "sw-social"} if page == "tree" else {})}
    with patch.object(service.data, "get_opportunity", wraps=service.data.get_opportunity) as lookup:
        reply = turn(client, message, context=screen)
        assert [o["id"] for o in reply["opportunities"]] == ["welfare"]
        lookup.assert_called_once_with("welfare")
        lookup.reset_mock()
        empty = turn(client, message, conversation="separate", context=screen)
        assert not empty["opportunities"] and "missing_prior_opportunities" in empty["contextIssues"]
        lookup.assert_not_called()


@pytest.mark.parametrize("expansion", ["matching", "single-term", "duplicated-terms", "timeout"])
def test_free_text_search_can_expand_once_using_the_lightweight_model(setup, monkeypatch, expansion):
    client, service, default, rows = setup
    rows.extend([
        posting("receipt", "회계 인턴십", "회계 실무에서 전표 처리 과정과 증빙 검토를 배웁니다."),
        posting("unrelated", "회계 시스템 판매 담당", "신규 고객에게 결제 제품을 시연합니다."),
    ])
    expired = posting("past", "회계 인턴십 안내", "회계 실무에서 전표 처리 과정을 배웁니다.")
    expired["versions"][0]["deadline"] = "2026-11-01"
    rows.append(expired)
    client.cookies.set("session", "demo")
    calls = []
    searches = []

    class QueryModel:
        def generate(self, instruction, data, schema):
            calls.append(_STAGE.get())
            assert set(data) == {"topic", "opportunityType"}
            assert "어디에 썼는지" in data["topic"]
            if expansion == "timeout":
                raise ModelTimeout("simulated query timeout")
            terms = {
                "matching": ["회계", "전표 처리"],
                "single-term": ["회계", "지원 프로그램"],
                "duplicated-terms": ["회계", "회계 업무"],
            }
            return {"terms": terms[expansion]}

    search = service.data.search.search

    def observe_search(*args, **kwargs):
        searches.append(kwargs["allow_embeddings"])
        return search(*args, **kwargs)

    monkeypatch.setattr(service.data.search, "search", observe_search)
    service.model = RoutedModel(default, default, QueryModel())
    result = turn(client, "돈을 어디에 썼는지 남기는 일부터 배워 볼 수 있는 공고를 찾아 줘.")
    assert calls == ["search_query"] and not default.calls
    assert searches == ([False, False] if expansion == "matching" else [False])
    assert [item["id"] for item in result["opportunities"]] == (["receipt"] if expansion == "matching" else [])
    if expansion == "matching":
        selected = turn(client, "첫 번째 공고 마감일은 언제야?")
        assert [item["id"] for item in selected["opportunities"]] == ["receipt"]
        assert calls == ["search_query"] and searches == [False, False]


@pytest.mark.parametrize("provider_result", ["grounded", "unknown-reference", "timeout"])
def test_complex_posting_advice_routes_once_and_keeps_server_facts(setup, monkeypatch, provider_result):
    client, service, default, _ = setup
    client.cookies.set("session", "demo")
    extraction = ObservedModel()
    calls = []

    class ConsultationModel:
        def generate(self, instruction, data, schema):
            calls.append(_STAGE.get())
            assert {item["id"] for item in data["opportunities"]} == {"welfare", "youth"}
            assert {item["value"] for item in data["applicant"] if item["kind"] == "grade"} == {"2"}
            if provider_result == "timeout":
                raise ModelTimeout("simulated analysis timeout")
            citations = [source["evidenceId"] for source in data["evidence"]]
            if provider_result == "unknown-reference":
                citations += ["missing-current-source"]
            return {"answer": "현장실습 신청 양식부터 확인하고, 인턴십의 사전 교육 일정을 문의하세요.",
                    "evidenceIds": citations}

    service.model = RoutedModel(default, ConsultationModel(), extraction)
    first = turn(client, "지금 내 상황에서 지원할 만한 공고를 찾아 줘.", conversation="analysis")
    assert [item["id"] for item in first["opportunities"]] == ["welfare", "youth"]

    def unexpected(*args, **kwargs):
        pytest.fail("A comparison started a new search")

    monkeypatch.setattr(service.data.search, "search", unexpected)
    turn(client, "두 번째 공고 마감일이 언제야?", conversation="analysis")
    assert not calls and not default.calls and not extraction.calls
    reply = turn(client, "앞에서 추천한 공고를 비교하고 준비 순서를 정해 줘.", conversation="analysis")
    assert calls == ["opportunity_analysis"] and not default.calls and not extraction.calls
    assert ("**지원 준비 의견**" in reply["answer"]) == (provider_result == "grounded")
    assert [item["conditions"][0]["verdict"] for item in reply["opportunities"]] == ["pass", "check"]
    assert "현장실습 신청서" in reply["answer"]


def test_model_overrides_select_one_operation_and_use_supported_38_settings(monkeypatch):
    default = ObservedModel()
    extraction = ObservedModel()
    consultation = GeminiModel("synthetic-key", "gemini-3.8-flash")
    sent = []

    def transport(body):
        sent.append(body)
        return {"candidates": [{"content": {"parts": [{"text": '{"answer":"상담 답변"}'}]}}]}, 200

    monkeypatch.setattr(consultation, "_generate", transport)
    routed = RoutedModel(default, consultation, extraction)
    answer = generate_for(routed, "consultation_with_memory", "상담", {"message": "질문"}, ANSWER_SCHEMA)
    assert answer == {"answer": "상담 답변"}
    assert len(sent) == 1 and not extraction.calls and not default.calls
    config = sent[0]["generationConfig"]
    assert config["thinkingConfig"] == {"thinkingLevel": "low"}
    assert config["responseSchema"] == ANSWER_SCHEMA and "temperature" not in config
    generate_for(routed, "startup_fields", "추출", {"message": "진술"}, {})
    assert [call[0] for call in extraction.calls] == ["startup_fields"]
    assert len(sent) == 1 and not default.calls


def test_flash_lite_candidate_preserves_structured_extraction(monkeypatch):
    from app.assistant.memory import SCHEMA

    extraction = GeminiModel("synthetic-key", "gemini-3.5-flash-lite")
    consultation = ObservedModel()
    sent = []

    def transport(body):
        sent.append(body["generationConfig"])
        return {"candidates": [{"content": {"parts": [{"text": '{"updates":[]}'}]}}]}, 200

    monkeypatch.setattr(extraction, "_generate", transport)
    routed = RoutedModel(consultation, consultation, extraction)
    assert generate_for(routed, "memory", "추출", {"message": "진술"}, SCHEMA) == {"updates": []}
    assert sent == [{"responseMimeType": "application/json", "responseSchema": SCHEMA, "maxOutputTokens": 2048}]
    assert not consultation.calls
