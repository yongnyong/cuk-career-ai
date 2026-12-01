from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
import os
import tempfile
import io
import json
from pathlib import Path

# Configure isolated stores before importing modules that create the default engines.
for key, name in (("DATABASE_URL", "accounts.db"), ("CAREER_DATABASE_URL", "career.db")):
    os.environ.setdefault(key, "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="rag-test-"), name).replace("\\", "/"))

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.career_db import CareerBase, SearchSection
from app.career.opportunity_search import OpportunitySearch, posting_sections
from app.career.opportunity_rag import explain
from app.career.opportunity_search import tokens


def test_startup_item_relevance_rejects_boilerplate_even_with_high_vector_scores(index):
    search, rows, _ = index
    rows.extend([
        posting("biolab", "바이오 연구실 입주기업 모집", "온라인 신청, 사무실 제공 및 상담 서비스 제공", kind="startup"),
        posting("legal-aid", "스타트업 법률지원사업", "대상: 전체 창업기업. 법률 상담 및 계약 자문 지원", kind="startup"),
        posting("legaltech", "리걸테크 스타트업 실증 지원", "지원대상: 법률 플랫폼을 개발하는 리걸테크 기업", kind="startup"),
    ])
    class HighScores:
        default_retrieval = "semantic"
        def scores(self, ids, query):
            return dict.fromkeys(ids, .99)
    search.embeddings = HighScores()
    found = search.search("온라인 법률 커뮤니티 및 법률 상담 제공", "startup")
    assert [hit["postingId"] for hit in found["hits"]] == ["legaltech"]
    assert all("법률" in evidence["quote"] or "리걸테크" in evidence["quote"]
               for hit in found["hits"] for evidence in hit["evidence"])
    requested_aid = search.search("온라인 법률 서비스 법률 자문", "startup", focus="법률 자문 필요")
    assert "legal-aid" in {hit["postingId"] for hit in requested_aid["hits"]}


def test_startup_shared_ai_term_does_not_override_unrelated_specialization(index):
    search, rows, _ = index
    rows.extend([
        posting("video", "AI 숏폼 워크숍", "AI 창업자를 위한 영상 제작 실습", kind="startup"),
        posting("factory", "ICT 제조창업 제품화 지원", "대상: AI 기반 시제품을 제작하는 제조기업", kind="startup"),
        posting("robot", "K-ROBOTICS STARTUP CUP", "대상: AI 로봇을 개발하는 창업팀", kind="startup"),
        posting("ai-hub", "AI 스타트업 실증 지원", "대상: AI 서비스 개발 기업", kind="startup"),
    ])
    ids = {hit["postingId"] for hit in search.search("취업 준비 AI 서비스", "startup")["hits"]}
    assert "ai-hub" in ids and "video" not in ids
    assert not {"factory", "robot"} & ids
    ids = {hit["postingId"] for hit in search.search("AI 숏폼 영상 제작 서비스", "startup")["hits"]}
    assert "video" in ids


def test_korean_particles_never_connect_counseling_to_restaurant_or_generic_lab(index):
    search, rows, _ = index
    rows.extend([
        posting("restaurant", "목석정에서 홀 근무자를 모집합니다", "홀 근무와 서빙"),
        posting("lab", "공공기관 기업부설연구소 연구원", "문서작성 우대"),
        posting("counsel", "심리상담 인턴", "내담자를 만나 상담면접과 심리검사를 보조합니다."),
    ])
    result = search.search("상담심리 상담기관 학교에서 내담자를 만난다", "employment")
    assert "counsel" in [hit["postingId"] for hit in result["hits"]]
    assert not {"restaurant", "lab"} & {hit["postingId"] for hit in result["hits"]}
    assert not {"에서", "자를"} & set(tokens("학교에서 내담자를 만난다"))


def test_exact_credentials_are_not_expanded_to_a_different_qualification(index):
    search, rows, _ = index
    rows.append(posting("sqld", "SQLD 자격증 우대", "SQLD 자격증 소지자를 우대합니다."))
    ids = [hit["postingId"] for hit in search.search("SQLD", "employment")["hits"]]
    assert ids == ["sqld"]


def test_main_scope_and_no_embedding_option_with_qwen(index):
    search, rows, _ = index
    rows.append(posting("sqld", "SQLD 자격증 우대", "SQLD 자격증 소지자를 우대합니다."))
    class NeverEncode:
        default_retrieval = "semantic"
        def scores(self, *args, **kwargs):
            pytest.fail("allow_embeddings=False must not encode")
    search.embeddings = NeverEncode()
    result = search.search("SQLD", "employment", allow_embeddings=False, posting_ids={"sqld"})
    assert result["mode"] == "keyword"
    assert [h["postingId"] for h in result["hits"]] == ["sqld"]
    assert search.search("SQLD", "employment", allow_embeddings=False,
                         posting_ids={"sales"})["hits"] == []


def test_explicit_source_reading_is_not_a_recommendation_claim(index, monkeypatch):
    search, _, _ = index
    def no_search(*args, **kwargs):
        pytest.fail("Explicit source reading should not run a new recommendation search")
    monkeypatch.setattr(search, "search", no_search)
    result = explain(search, None, "원문 확인", ["evaluation"], source_only=True, include_evidence_ids=True)
    item = result["items"][0]
    assert item["related"] == []
    assert item["checks"] and all(s["evidenceId"] for s in item["checks"])


def test_local_cache_index_resumes_and_preserves_gemini_vectors(index, tmp_path):
    from app.career.qwen_embeddings import QwenEmbeddings
    search, _, sessions = index
    class FakeQwen(QwenEmbeddings):
        def embed(self, texts):
            return [[1., 0.] for _ in texts]
        def query(self, text):
            return [1., 0.]
    search.embeddings = FakeQwen(tmp_path / "cache.db")
    sections, _ = search.refresh()
    with sessions() as db, db.begin():
        row = db.get(SearchSection, sections[0].id)
        row.embedding, row.embedding_model, row.embedding_dimensions = [0., 1.], "gemini-test", 2
    assert search.index_embeddings(2) == len(sections)
    assert search.index_embeddings(2) == 0
    with sessions() as db:
        assert db.get(SearchSection, sections[0].id).embedding_model == "gemini-test"
    hits = search.search("unseen semantic intent", "employment", retrieval="semantic")["hits"]
    assert hits and all(h["postingId"] in {"evaluation", "sales"} for h in hits)


def posting(pid, title, body, kind="employment", version=1):
    return dict(id=pid, title=title, type="창업지원" if kind == "startup" else "채용",
        source=dict(url=f"https://example.edu/{pid}"), applyUrl=f"https://example.edu/{pid}",
        org="테스트 기관", isVirtual=False, required=[], preferred=[], jobs=[], documents=[],
        sections=[dict(id="duties", title="업무", text=body)],
        versions=[dict(version=version, checkedAt="2026-11-24", deadline="2026-12-31T23:59:00+09:00")])


@pytest.fixture
def index(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "career.db"))
    CareerBase.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    rows = [
        posting("evaluation", "응답 품질 검수 담당", "LLM 답변을 비교하고 품질 기준에 따라 평가합니다. SQL 활용 우대."),
        posting("sales", "온라인 상품 영업", "온라인 상품 판매와 고객 응대를 담당합니다."),
        posting("prototype", "AI 시제품 제작비 지원", "학원 상담 요약 AI의 시제품 제작비와 개발비를 지원합니다.", "startup"),
        posting("channel", "창업기업 판로 상담", "학원 상담 요약 AI의 판로 상담과 구매처 연결을 지원합니다.", "startup"),
    ]
    search = OpportunitySearch(sessions, lambda: deepcopy(rows))
    try:
        yield search, rows, sessions
    finally:
        engine.dispose()


def test_keyword_retrieval_searches_full_domain_and_retains_exact_sources(index):
    search, rows, _ = index
    hit = search.search("LLM 답변 비교 평가 SQL", "employment")
    assert hit["hits"][0]["postingId"] == "evaluation"
    assert all(item["postingId"] not in {"prototype", "channel"} for item in hit["hits"])
    for source in hit["hits"][0]["evidence"]:
        raw = next(row for row in rows if row["id"] == source["postingId"])
        assert source["version"] == raw["versions"][-1]["version"]
        assert any(source["quote"] in text for text in [raw["title"], *[s["text"] for s in raw["sections"]]])
    assert search.search("완전히무관한외계행성zzzz", "employment")["hits"] == []


def test_service_classification_notes_are_never_indexed_as_original_evidence(index):
    search, rows, _ = index
    rows[0]["sections"].extend([
        dict(id="review", title="확인 범위·주의사항", text="서비스가 분류한 마케팅 업무"),
        dict(id="mapping", title="직무 연결", text="서비스가 분류한 마케팅 업무"),
        dict(id="placeholder", title="지원 조건", text="지원 조건은 원문 링크에서 확인해 주세요."),
    ])
    sections, _ = search.refresh()
    assert not any("서비스가 분류한" in section.quote for section in sections)
    assert not any("지원 조건은 원문" in section.quote for section in sections)


def test_startup_goal_changes_ranking_with_same_idea_and_customer(index):
    search, _, _ = index
    assert search.search("학원 상담 요약 AI 시제품 제작비", "startup")["hits"][0]["postingId"] == "prototype"
    assert search.search("학원 상담 요약 AI 판로 상담 구매처", "startup")["hits"][0]["postingId"] == "channel"
    assert [hit["postingId"] for hit in search.search("학원 상담 요약 AI 판로 상담", "startup",
        focus="판로 상담")["hits"]] == ["channel"]
    search.source = lambda: [row for row in index[1] if row["id"] != "channel"]
    assert search.search("학원 상담 요약 AI 판로 상담", "startup", focus="판로 상담")["hits"] == []


def test_reindex_is_idempotent_and_removes_deleted_and_superseded_chunks(index):
    search, rows, sessions = index
    first, _ = search.refresh()
    assert [section.id for section in search.refresh()[0]] == [section.id for section in first]
    rows[0]["versions"][-1]["version"] = 2
    rows[0]["sections"][0]["text"] = "새로운 업무 원문"
    rows.pop(1)
    sections, _ = search.refresh()
    assert all(section.version == 2 for section in sections if section.posting_id == "evaluation")
    assert not any(section.posting_id == "sales" for section in sections)
    with sessions() as db:
        stored = db.scalars(select(SearchSection)).all()
    assert {row.id for row in stored} == {section.id for section in sections}


class Embeddings:
    model = "fixture-embeddings-v1"
    dimensions = 2
    calls = 0

    def embed(self, texts, **kwargs):
        self.calls += 1
        return [[1., 0.] if "LLM" in text else [0., 1.] for text in texts]

    def query(self, text):
        assert "student@example.com" not in text
        return [1., 0.]


def test_semantic_rank_is_combined_and_cached_document_vectors_are_reused(index):
    search, _, _ = index
    embeddings = Embeddings()
    search.embeddings = embeddings
    search.index_embeddings()
    count = embeddings.calls
    assert search.index_embeddings() == 0
    assert embeddings.calls == count
    result = search.search("모델의 출력물을 심사한 경험 student@example.com", "employment")
    assert result["mode"] == "hybrid"
    assert result["hits"][0]["postingId"] == "evaluation"
    assert embeddings.calls == count


def test_invalid_embedding_configuration_never_uses_old_vectors(index):
    search, _, _ = index
    search.embeddings = Embeddings()
    search.index_embeddings()
    search.embeddings.model = "fixture-embeddings-v2"
    assert search.search("SQL", "employment")["mode"] == "keyword"


def test_qwen_default_avoids_lexical_homonym_and_retains_exact_evidence(index):
    search, rows, _ = index
    rows.append(posting('restaurant', '홀 서빙', '음식 서빙 업무'))
    sections, _ = search.refresh()
    class Local:
        default_retrieval = 'semantic'
        def scores(self, ids, query):
            return {s.id: .7 for s in sections if s.posting_id == 'evaluation'}
    search.embeddings = Local()
    result = search.search('모델 서빙', 'employment')
    assert result['mode'] == 'semantic'
    assert [h['postingId'] for h in result['hits']] == ['evaluation']
    assert result['hits'][0]['evidence'][0]['quote'] in str(rows[0])


def test_qwen_default_outage_recomputes_keyword_fallback(index):
    from app.career.embeddings import EmbeddingUnavailable
    search, _, _ = index
    class Local:
        default_retrieval = 'semantic'
        def scores(self, ids, query):
            raise EmbeddingUnavailable('offline')
    search.embeddings = Local()
    result = search.search('SQL', 'employment')
    assert result['mode'] == 'keyword_fallback'
    assert result['hits'][0]['postingId'] == 'evaluation'


def test_exact_credential_evidence_precedes_semantic_near_miss(index):
    search, rows, _ = index
    rows.append(posting('sqld', '데이터 운영', 'SQLD 자격증 소지자 우대'))
    sections, _ = search.refresh()
    class Local:
        default_retrieval = 'semantic'
        def scores(self, ids, query):
            return {s.id: .9 for s in sections if s.posting_id == 'sales'}
    search.embeddings = Local()
    result = search.search('SQLD 자격증 우대 데이터 업무', 'employment')
    assert result['hits'][0]['postingId'] == 'sqld'
    assert 'SQLD' in result['hits'][0]['evidence'][0]['quote']
    assert [hit['postingId'] for hit in result['hits']] == ['sqld']


def test_explicit_credential_without_original_match_has_no_semantic_substitute(index):
    search, _, _ = index
    sections, _ = search.refresh()
    search.embeddings = SimpleNamespace(default_retrieval='semantic',
        scores=lambda ids, query: {s.id: .9 for s in sections})
    assert search.search('SQLD 우대 공고', 'employment')['hits'] == []


def test_embedding_outage_retains_keyword_evidence(index):
    from app.career.embeddings import EmbeddingUnavailable
    search, _, _ = index
    search.embeddings = Embeddings()
    search.index_embeddings()
    def unavailable(query):
        raise EmbeddingUnavailable("offline")
    search.embeddings.query = unavailable
    response = search.search("SQL", "employment")
    assert response["mode"] == "keyword_fallback"
    assert response["hits"][0]["postingId"] == "evaluation"


@pytest.mark.parametrize("model", ["gemini-embedding-001", "gemini-embedding-2"])
def test_embedding_http_contract_dimension_normalization_and_query_cache(monkeypatch, model):
    from app.career import embeddings
    requests = []
    def open_request(request, timeout):
        requests.append(json.loads(request.data))
        return io.BytesIO(json.dumps({"embeddings": [{"values": [1.] * 128}]}).encode())
    monkeypatch.setattr(embeddings, "urlopen", open_request)
    client = embeddings.GeminiEmbeddings("synthetic-key", model, dimensions=128)
    first = client.query("LLM evaluation")
    assert client.query("LLM evaluation") == first and len(requests) == 1
    assert len(first) == 128 and sum(v * v for v in first) == pytest.approx(1.)
    sent = requests[0]["requests"][0]
    assert sent["outputDimensionality"] == 128
    if model.endswith("001"):
        assert sent["taskType"] == "RETRIEVAL_QUERY"
    else:
        assert "taskType" not in sent
        assert sent["content"]["parts"][0]["text"].startswith("task: search result")


def test_rag_model_cannot_invent_quotes_conditions_or_other_posting_evidence(index):
    search, _, _ = index
    def generate(instruction, data, schema):
        assert "SQL 활용 우대" in str(data)
        return dict(items=[dict(postingId="evaluation", relevantEvidenceIds=["forged"],
            checkEvidenceIds=["foreign-posting"], unsupported="SQLD 필수")])
    result = explain(search, SimpleNamespace(generate=generate), "SQL 분석", ["evaluation"])
    assert result["items"]
    assert "SQLD 필수" not in str(result)
    assert result["items"][0]["related"] == []
    assert result["items"][0]["checks"] == []


def test_unrelated_multirole_posting_never_becomes_goal_evidence(index):
    search, rows, _ = index
    rows.append(posting("multirole", "신입 및 경력 수시채용",
        "설비 전기: 전기기능사 우대\n생산관리: 공정관리\n해외영업: 어학능력 우대"))
    assert search.evidence(["multirole"], "심리검사 내담자 상담") == []
    result = explain(search, None, "심리검사 내담자 상담", ["multirole"])
    assert not any(item["related"] for item in result["items"])


def test_empty_model_selection_must_not_be_replaced_by_default_quotes(index):
    search, _, _ = index
    model = SimpleNamespace(generate=lambda *args: {"items": []})
    result = explain(search, model, "SQL", ["evaluation"])
    assert not any(item["related"] for item in result["items"])


def test_actual_husteel_source_does_not_support_counseling_goal(index):
    fixture = json.loads((Path(__file__).parent / "fixtures/husteel_explanation.json").read_text(encoding="utf-8"))
    search, rows, _ = index
    rows.append(fixture["posting"])
    result = explain(search, None, fixture["query"], [fixture["posting"]["id"]])
    assert result["items"][0]["status"] == "insufficient"
    assert result["items"][0]["related"] == []


def test_selected_quote_is_current_owned_source(index):
    search, _, _ = index
    def generate(instruction, data, schema):
        evidence = next(row for row in data["evidence"] if row["basis"] == "source")
        return {"items": [{"postingId": "evaluation", "relevantEvidenceIds": [evidence["evidenceId"]],
                           "checkEvidenceIds": []}]}
    result = explain(search, SimpleNamespace(generate=generate), "SQL", ["evaluation"])
    item = result["items"][0]
    assert item["status"] == "supported"
    assert item["related"][0]["quote"].endswith("SQL 활용 우대.")


def test_old_search_index_is_rejected_before_model_call(index):
    search, rows, _ = index
    result = search.search("SQL", "employment")
    rows[0]["versions"][-1]["version"] += 1
    def generate(*args):
        pytest.fail("stale request must not spend model calls")
    response = explain(search, SimpleNamespace(generate=generate), "SQL", ["evaluation"],
                       index_version=result["indexVersion"])
    assert response["items"][0]["status"] == "stale"
    assert response["items"][0]["related"] == []


def test_startup_focus_is_forwarded_to_actual_ranking(index):
    search, _, _ = index
    calls = []
    original = search.search
    def ranked(query, kind, **kwargs):
        calls.append(kwargs.get("focus"))
        return original(query, kind, **kwargs)
    search.search = ranked
    explain(search, None, "AI", ["prototype"], focus="시제품 제작비")
    assert calls == ["시제품 제작비"]


def test_corrected_posting_during_generation_cannot_return_old_evidence(index):
    search, rows, _ = index
    def generate(instruction, data, schema):
        row = rows[0]
        row["versions"][-1]["version"] += 1
        row["sections"][0]["text"] = "변경된 업무"
        return dict(items=[dict(postingId="evaluation",
            relevantEvidenceIds=[data["evidence"][0]["evidenceId"]], checkEvidenceIds=[])])
    result = explain(search, SimpleNamespace(generate=generate), "SQL", ["evaluation"])
    assert result["items"][0]["status"] == "stale"
    assert result["items"][0]["related"] == []


def test_duplicate_reposts_do_not_multiply_results(index):
    search, rows, _ = index
    clone = deepcopy(rows[0])
    clone["id"] = "duplicate"
    clone["source"]["url"] += "?utm_source=repost"
    rows.append(clone)
    assert len(search.search("SQL", "employment")["hits"]) == 1


def test_request_pagination_covers_all_candidates_before_eligibility_filter(index):
    search, rows, _ = index
    for number in range(14):
        rows.append(posting(f"sql-{number}", "SQL 업무", "SQL 활용 우대"))
    pages = []
    offset = 0
    while True:
        page = search.search("SQL", "employment", offset=offset, limit=3)
        pages.extend(page["hits"])
        if page["nextOffset"] is None:
            break
        offset = page["nextOffset"]
    assert len(pages) == len({hit["postingId"] for hit in pages}) == 15


def test_empty_shared_selection_stays_empty_and_order_is_preserved():
    from app.assistant.context import select_opportunities
    from app.assistant.contracts import Screen
    from app.assistant.service_data import FOCUS, ServiceCareerData
    rows = [posting("first", "첫 공고", "SQL"), posting("second", "둘째 공고", "SQL")]
    data = object.__new__(ServiceCareerData)
    data.public_postings = lambda: rows
    for focus, expected in [((), []), (("second", "first"), ["second", "first"])]:
        token = FOCUS.set(focus)
        try:
            selected, _ = select_opportunities(data, Screen(), "취업 공고 추천", [], None,
                datetime(2026, 11, 24, tzinfo=timezone.utc))
            assert [item.id for item in selected] == expected
        finally:
            FOCUS.reset(token)


def test_date_only_closing_date_matches_web_end_of_korean_day():
    from app.assistant.service_data import to_opportunity
    row = posting("closing", "접수 마감일 공고", "SQL")
    row["deadlineStatus"] = "date_only"
    row["versions"][-1]["deadline"] = "2026-11-24"
    item = to_opportunity(row)
    assert item.deadline.isoformat() == "2026-11-24T23:59:59.999999+09:00"
    from app.assistant.context import assess, describe_opportunity
    answer = describe_opportunity(assess(item, [], datetime(2026, 11, 24, 15, tzinfo=timezone.utc)))
    assert "시각 미공개" in answer and "23:59" not in answer and "마감 지남" in answer


@pytest.fixture
def startup_chat(index):
    from app.assistant.service import AssistantService
    from app.assistant.service_data import MemoryAssistantStore, ServiceCareerData
    from app.assistant.test_chat import FakeModel

    search, rows, sessions = index
    rows.clear()
    body = "마케팅 실습 교육은 온라인으로 진행합니다. " + "참여 과정의 상세한 설명입니다. " * 80
    for pid, title, stages, target in (
        ("fair", "의료기업 전시회", "10년미만", "서울 소재 바이오·의료 분야 창업기업"),
        ("class", "마케팅 실습 교육", "예비창업자, 3년미만", "추가 서류 심사 대상"),
        ("export", "해외 진출 교육", "예비창업자", "신청 가능한 팀 구성 확인"),
    ):
        row = posting(pid, title, body if pid == "class" else title, "startup")
        # Published records created before stage conditions existed.
        row.update(startup={"eligibility": f"창업업력: {stages}\n신청대상: {target}",
                            "reviewNotes": ["첨부의 추가 요건 확인"],
                            "requirements": [{"stage": "application", "necessity": "conditional",
                                              "document_type": "사업자등록증"}]},
                   documents=["참가신청서"])
        rows.append(row)
    data = ServiceCareerData(sessions, None, lambda uid: {"careerInterest": "startup", "grade": 4,
                             "departmentId": "business", "startup": {"stage": "pre"}})
    data.search = search
    model = FakeModel()
    now = datetime(2026, 11, 26, tzinfo=timezone.utc)
    return AssistantService(data, MemoryAssistantStore(), model, lambda: now), model, body


def test_suggested_empty_scope_and_current_question_override_the_screen(startup_chat):
    from app.assistant.contracts import ChatRequest
    service, model, body = startup_chat
    for hints in ([], ["fair", "export"]):
        result = service.chat("student", ChatRequest(message="마케팅 창업 공고 추천해줘",
            context={"opportunityId": "fair"}, retrieval={"scope": "suggested", "query": "해외 진출", "postingIds": hints}))
        assert [o.id for o in result.opportunities] == ["class"]
        assert all(s in result.answer for s in ("마케팅 실습 교육", "프로필", "참가신청서", "첨부의 추가 요건 확인",
                                                  "해당 시 제출 · 사업자등록증",
                                                  "지원 자격 확인 필요", "https://example.edu/class"))
        assert body not in result.answer and "상세한 설명입니다" not in result.answer
    assert not model.calls
    detail = service.chat("student", ChatRequest(message="원문 근거를 인용해줘"))
    assert "마케팅 실습 교육은 온라인으로 진행합니다." in detail.answer
    assert "공고 버전 1" in detail.answer and "공고 설명" not in detail.answer
    assert not model.calls
    current = service.chat("student", ChatRequest(message="이 공고의 지원 조건은?", context={"opportunityId": "fair"}))
    assert current.opportunities[0].id == "fair" and "미충족" in current.answer


def test_restricted_scope_never_backfills_or_hides_unknown_conditions(startup_chat):
    from app.assistant.contracts import ChatRequest
    service, model, _ = startup_chat
    for ids, expected in (([], []), (["fair"], []), (["fair", "export"], ["export"])):
        result = service.chat("student", ChatRequest(message="창업 공고 추천해줘",
            retrieval={"query": "", "postingIds": ids}))
        assert [o.id for o in result.opportunities] == expected
        if expected:
            assert any(c.verdict == "check" and "팀 구성" in c.label for c in result.opportunities[0].conditions)
        else:
            assert "no_matching_opportunity" in result.context_issues
    assert not model.calls


def test_explicit_screen_list_language_limits_even_suggested_ids(startup_chat):
    from app.assistant.contracts import ChatRequest
    service, _, _ = startup_chat
    reply = service.chat("student", ChatRequest(message="이 목록에서만 창업 공고 추천해줘",
        retrieval={"scope": "suggested", "query": "", "postingIds": ["export", "fair"]}))
    assert [o.id for o in reply.opportunities] == ["export"]
    from_all = service.chat("student", ChatRequest(message="이 목록에서만 말고 전체에서 마케팅 공고 추천해줘",
        retrieval={"scope": "suggested", "query": "", "postingIds": ["export"]}))
    assert [o.id for o in from_all.opportunities] == ["class"]


def test_target_text_does_not_certify_industry_or_treat_preference_as_exclusive():
    from app.assistant.context import assess
    from app.assistant.service_data import profile_facts, to_opportunity
    row = posting("fair", "참가자 모집", "전시 안내", "startup")
    facts = profile_facts({"careerInterest": "startup", "startup": {"stage": "pre"}}).facts
    for target, expected in (("기존 바이오·의료 창업기업만 신청 가능", "fail"),
                             ("기존 창업기업 우대 또는 예비창업자", "check")):
        row["startup"] = {"eligibility": "신청대상: " + target}
        result = assess(to_opportunity(row), facts, datetime(2026, 11, 26, tzinfo=timezone.utc))
        assert expected in {c.verdict for c in result.conditions}
        assert any(c.verdict == "check" and target in c.label for c in result.conditions)


def test_prospective_notice_search_filters_company_only_offers_without_registered_stage(startup_chat, monkeypatch):
    from app.assistant.contracts import ChatRequest, Profile
    service, _, _ = startup_chat
    monkeypatch.setattr(service.data, "get_profile", lambda uid: Profile())
    reply = service.chat("student", ChatRequest(message="예비창업자도 지원할 수 있는 공고 추천해줘"))
    assert {o.id for o in reply.opportunities} == {"class", "export"}
    assert all(any(c.verdict == "check" for c in o.conditions) for o in reply.opportunities)


def test_failed_memory_extraction_can_still_answer_verified_notice(startup_chat):
    from app.assistant.contracts import ChatRequest
    from app.assistant.errors import ModelTimeout
    from app.assistant.prompts import MEMORY
    service, model, _ = startup_chat
    model.failures[MEMORY] = ModelTimeout("fixture")
    result = service.chat("student", ChatRequest(message="나는 행사 운영을 담당했어. 마케팅 창업 공고 추천해줘"))
    assert [o.id for o in result.opportunities] == ["class"]
    assert not result.memory_updated and "새 기억을 저장할 수 없었어요" in result.answer
    assert len(model.calls) == 1


@pytest.mark.parametrize("stage,source,values,expected", [
    ("예비창업자", "system", ["10년미만"], "fail"),
    ("예비창업자", "conversation", ["예비창업자"], "check"),
    ("창업 1년 미만", "system", ["3년미만"], "pass"),
    ("창업 3년 미만", "system", ["2년미만"], "check"),
    ("창업 7년 미만", "system", ["3년미만"], "fail"),
])
def test_startup_stage_uses_registered_information_and_preserves_uncertainty(stage, source, values, expected):
    from app.assistant.context import assess_condition
    from app.assistant.contracts import Condition, Fact
    result = assess_condition(Condition(kind="startup_stage", label="원문 업력 기준", values=values),
        [Fact(id="stage", kind="startup_stage", value=stage, source=source)])
    assert result.verdict == expected and result.reason


def test_same_verified_quote_in_two_rag_roles_is_printed_once(index):
    from app.career.opportunity_rag import format_explanation
    search, _, _ = index
    def both_roles(instruction, data, schema):
        key = data["evidence"][0]["evidenceId"]
        return {"items": [{"postingId": "evaluation", "relevantEvidenceIds": [key], "checkEvidenceIds": [key]}]}
    result = explain(search, SimpleNamespace(generate=both_roles), "SQL", ["evaluation"])
    assert format_explanation(result).count("SQL 활용 우대") == 1


def test_saved_startup_idea_ranks_generic_chat_and_specific_query_overrides_it(startup_chat, index):
    from app.assistant.contracts import ChatRequest
    from app.assistant.startup_plan import StartupPlan

    service, model, _ = startup_chat
    _, rows, _ = index
    for key, topic in [("software", "재고 예측 소프트웨어"), ("research", "바이오 의료")]:
        row = posting(key, f"{topic} 예비창업 교육", f"{topic} 팀을 위한 교육", "startup")
        row["startup"] = {"eligibility": "창업업력: 예비창업자"}
        rows.append(row)
    for user, title, pid in [("one", "재고 예측 소프트웨어", "software"), ("two", "바이오 의료", "research")]:
        owned = service.store.get_state(user)
        owned.startup_plan = StartupPlan(idea=title)
        service.store.save_state(user, owned)
        response = service.chat(user, ChatRequest(message="나한테 맞는 공고 있어?",
            retrieval={"scope": "suggested", "query": "", "postingIds": []}))
        assert response.opportunities[0].id == pid
        assert "fair" not in {item.id for item in response.opportunities}
    response = service.chat("one", ChatRequest(message="해외 진출 창업지원 공고 찾아줘", context={"opportunityId": "software"}))
    assert [item.id for item in response.opportunities] == ["export"]
    assert not model.calls


@pytest.mark.parametrize("period,expected", [
    ("접수기간: 2026-11-23 ~ 2026-11-27 14:00", "2026-11-27 14:00 KST"),
    ("접수기간: 2026-11-23 ~ 2026-11-27 15:00", "2026-11-27 15:00 KST"),
    ("접수기간: 2026-11-23 ~ 2026-11-27", "2026-11-27 (시각 미공개)"),
    ("접수기간: 2026-11-23 ~ 2026-11-27 14:00\n신청 마감: 2026-11-27 15:00", "2026-11-27 (시각 미공개)"),
])
def test_legacy_published_startup_deadline_recovers_only_confirmed_clock(period, expected):
    from app.assistant.context import assess, describe_opportunity
    from app.assistant.service_data import to_opportunity

    row = posting("legacy", "창업 교육", period, "startup")
    row.update(deadlineStatus="date_only", startup={"status": "within_announced_period"})
    row["versions"][-1]["deadline"] = "2026-11-27"
    row["sections"] = [{"id": "startup-body", "title": "공고 본문", "text": period}]
    notice = to_opportunity(row)
    answer = describe_opportunity(assess(notice, [], datetime.fromisoformat("2026-11-27T14:30:00+09:00")))
    assert expected in answer and "23:59" not in answer
    if "14:00 KST" in expected:
        assert "마감 지남" in answer

