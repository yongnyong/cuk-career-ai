"""Resolve screen IDs and evaluate notice conditions before consulting the model."""
import re
from datetime import datetime, timedelta, timezone

from .contracts import AssessedOpportunity, Condition, ConditionResult, Conversation, Fact, Opportunity, Screen, Turn
from .errors import ModelUnavailable
from .memory import identity
from .model import generate_for
from .privacy import catalog_text
from .prompts import TEXT, object_schema
from .repository import CareerData

SEOUL = timezone(timedelta(hours=9))
_VERDICTS = {"pass": "충족", "fail": "미충족", "check": "확인 필요"}
_OPPORTUNITY = re.compile(r"공고|인턴십|지원\s*(?:할|자격|조건|서류|마감|방법)|모집|채용|(?:취업|인턴)\s*추천|창업\s*(?:지원|사업)")
_FOLLOW_UP = re.compile(r"마감|서류|조건|자격|신청|원문|근거|상세|어떻게\s*준비|그\s*(?:공고|회사|인턴십|사업)|이\s*공고")
_SCREEN_REFERENCE = re.compile(r"이거|이건|여기|이걸|혜택|지원금|뭘\s*하|내용|어떻게\s*해")
_SEARCH_REQUEST = re.compile(
    r"다른\s*공고|전체.*공고|공고.*(?:추천|찾아|검색)|공고(?:를|가|도)?\s*(?:있|없|보여|알려)|"
    r"(?:추천|검색).*공고|(?:채용|취업|인턴)\s*추천|"
    r"(?:접수\s*중인|지원\s*(?:가능한|할\s*수\s*있는)).*공고"
)
_THIS_NOTICE = re.compile(r"(?:이|그|해당|지금\s*보는|현재\s*보는|[1-3]번|첫\s*번째|두\s*번째|세\s*번째)\s*공고")
_RECOMMENDATION_REASON = re.compile(r"추천\s*(?:한\s*)?이유|왜.{0,20}추천|추천.{0,12}근거")
_PRIOR_RESULTS = re.compile(r"그\s*중|이\s*중|(?:앞서|앞에서|아까|이전에|방금|위에서).{0,24}(?:공고|회사|추천)|"
                            r"(?:첫\s*번째|두\s*번째|세\s*번째|첫째|둘째|셋째|[1-9]\s*번)(?:\s*(?:공고|회사|추천|것|거|은|는|이|가|을|를)|\s*$)")
_NEW_RESULTS = re.compile(r"(?:다른|새로운)\s*공고|다시\s*(?:검색|찾아)|말고|검색\s*범위")
_BEST_ONE = re.compile(r"(?:가장\s*(?:적합|잘\s*맞|괜찮)|제일\s*(?:적합|잘\s*맞|괜찮)|최적).{0,24}(?:하나|한\s*개|1\s*개)")
_ONE_OF_PRIOR = re.compile(r"(?:그|이)\s*중(?:에서)?\s*(?:공고\s*)?(?:하나|한\s*(?:개|곳)|1\s*개)(?:의|를|만|에|(?=\s|[?.!]|$))")
_QUALIFIED_ONLY = re.compile(r"(?:지원|신청)\s*가능한\s*(?:것|거|공고)\s*만|(?:충족|되는)\s*(?:것|거|공고)\s*만")
_DETAIL_REQUEST = re.compile(r"부족한\s*역량|준비해야\s*할\s*서류|필요한\s*서류|필수\s*서류|^\s*(?:그|저|해당)\s*공고")
_OPPORTUNITY_ANALYSIS = re.compile(
    r"(?:부족한|보완할)\s*(?:역량|경험)|준비\s*(?:우선순위|전략|계획|순서)|"
    r"어느\s*(?:공고|쪽).{0,18}(?:먼저|유리|적합|낫)|(?:공고|지원\s*조건|직무|서류).{0,30}(?:비교|장단점)|"
    r"비교.{0,25}(?:먼저|준비|지원)|(?:심층|종합)\s*분석"
)
_PERSONAL_SEARCH = re.compile(r"내\s*(?:상황|조건|전공|학년|프로필)|나한테|나에게|저한테|제\s*(?:상황|조건|전공|학년)")
_STUDENT_OPPORTUNITY = re.compile(r"대학생|재학생|현장\s*실습|직무\s*체험|인턴십|부트캠프|공모전|서포터즈|봉사활동")
_QUERY_TERMS_SCHEMA = object_schema(terms={"type": "ARRAY", "items": TEXT})
_GENERIC_QUERY_TERMS = re.compile(r"(?:공고|일자리|직무|채용|인턴(?:십)?|취업|창업|지원|모집|프로그램|대학생|재학생)")
_LIST_SCOPE = re.compile(
    r"(?:이\s*목록|(?:이\s*)?화면(?:의?\s*공고)?|추천(?:된\s*공고|\s*목록)|검색\s*결과)"
    r"(?:\s*안)?\s*(?:중에서만?|중에만?|에서만|내에서만?|만)"
)
_LEAVE_LIST = re.compile(r"\s*(?:말고|아니라|아니고)")
_PROSPECTIVE_NOTICE = re.compile(r"예비\s*창업자\s*(?:용|대상|에게|도|가\s*(?:지원|신청|참여))")
_QUERY_FILLER = re.compile(
    r"(?:이|그)\s*공고\s*(?:말고|대신)|"
    r"(?:추천|검색|알려|보여|찾아|골라|소개)(?:해)?\s*(?:주세요|주실래|줄래|줘)?|"
    r"(?:공고|모집|취업|채용|창업\s*지원|지원\s*사업|창업|인턴십|인턴)(?:에서|으로|를|을|가|는|도)?(?=\s|$|[?.!])|"
    r"나한테|나에게|저한테|내게|(?:내가|제가|좀)(?=\s)|(?:내\s*)?(?:진로|프로필|조건|전공|학년|목표)(?:에|과|와)?\s*(?=맞는|맞춰|학년)|"
    r"(?:지원|접수)\s*(?:가능한|할\s*수\s*있는|중인)|"
    r"예비\s*창업자(?:에게|대상|용|가|도|인)?|맞는|맞춤형?|관련(?:된)?|위주로|중에서|중에|전체(?:에서)?|"
    r"다른|지금|현재|있을까(?:요)?|있어(?:요)?|주세요|해\s*줘"
)


def _within_list(message):
    scope = _LIST_SCOPE.search(message)
    return bool(scope and not _LEAVE_LIST.match(message, scope.end()))


def is_opportunity_search(message: str) -> bool:
    if (_PRIOR_RESULTS.search(message) or _BEST_ONE.search(message)) and not _NEW_RESULTS.search(message):
        return False
    return _within_list(message) or bool(_SEARCH_REQUEST.search(message) and (
        not _THIS_NOTICE.search(message) or re.search("다른|전체|말고|대신", message))) or bool(
            _OPPORTUNITY.search(message) and _PERSONAL_SEARCH.search(message) and re.search(r"찾아|볼\s*만|추천", message))


def mentions_opportunity(message: str) -> bool:
    return bool(_OPPORTUNITY.search(message) or _THIS_NOTICE.search(message))


def needs_opportunity_analysis(message: str) -> bool:
    return bool(_OPPORTUNITY_ANALYSIS.search(message))


def _stage_condition(condition, facts):
    stages = {fact.value for fact in facts if fact.source in ("official", "system")}
    if len(stages) != 1:
        return ConditionResult(label=condition.label, verdict="check", reason="등록된 창업 단계를 확인해야 해요.")
    stage = stages.pop()
    verdict = _stage_verdict(stage, set(condition.values))
    return ConditionResult(label=condition.label, verdict=verdict, reason=f"프로필에 등록된 단계는 {stage}예요.")


def _stage_verdict(stage, values):
    verdict = "check"
    if stage == "예비창업자":
        if "예비창업자" in values:
            verdict = "pass"
        elif values and all(v in {"초기창업자", "기창업자"} or re.fullmatch(r"\d+년미만", v) for v in values):
            verdict = "fail"
    elif match := re.fullmatch(r"창업 (1|3|7|10)년 미만", stage):
        upper = int(match[1])
        if "기창업자" in values:
            verdict = "pass"
        elif values == {"예비창업자"}:
            verdict = "fail"
        elif values and all(v == "예비창업자" or re.fullmatch(r"\d+년미만", v) for v in values):
            limit = max((int(v.split("년")[0]) for v in values if v != "예비창업자"), default=0)
            lower = {1: 0, 3: 1, 7: 3, 10: 7}[upper]
            verdict = "pass" if upper <= limit else "fail" if lower >= limit else "check"
    return verdict


def assess_condition(condition: Condition, facts: list[Fact]) -> ConditionResult:
    relevant = [fact for fact in facts if fact.kind == condition.kind]
    if condition.kind == "startup_stage":
        return _stage_condition(condition, relevant)
    if condition.kind == "other" or not relevant:
        return ConditionResult(label=condition.label, verdict="check", reason="확인할 학생 정보 또는 판정 기준이 부족해요.")

    if condition.kind == "certification":
        eligible = [fact for fact in relevant if fact.source == "official" and fact.progress not in ("preparing", "not_held")]
    else:
        eligible = [fact for fact in relevant if fact.source in ("system", "official")
                    and fact.progress not in ("preparing", "not_held")]

    if condition.kind == "grade" and condition.minimum is not None:
        grades = [int(fact.value) for fact in eligible if re.fullmatch(r"[1-9][0-9]?", fact.value)]
        if len(set(grades)) == 1:
            passed = grades[0] >= condition.minimum
            return ConditionResult(label=condition.label, verdict="pass" if passed else "fail", reason=f"등록된 학년은 {grades[0]}학년이에요.")
    elif condition.values:
        expected = {identity(value) for value in condition.values}
        actual = {identity(fact.value) for fact in eligible}
        if len(actual) > 1 and condition.kind in ("department", "status", "grade"):
            return ConditionResult(label=condition.label, verdict="check", reason="등록된 값이 서로 달라 확인이 필요해요.")
        if expected & actual:
            return ConditionResult(label=condition.label, verdict="pass", reason="등록 또는 공식 확인된 정보가 조건과 일치해요.")
        if eligible and condition.kind in ("department", "status", "grade"):
            return ConditionResult(label=condition.label, verdict="fail", reason="등록된 정보가 명시된 조건과 일치하지 않아요.")
        if any(identity(fact.value) in expected for fact in relevant):
            return ConditionResult(label=condition.label, verdict="check", reason="사용자 진술 또는 미검증 기록의 공식 확인이 필요해요.")
    return ConditionResult(label=condition.label, verdict="check", reason="충족 여부를 확인할 수 있는 기록이 부족해요.")


def assess(opportunity: Opportunity, facts: list[Fact], now: datetime, fixture_ids: set[str] = frozenset(),
           *, conditions=None) -> AssessedOpportunity:
    if conditions is None:
        applicable = facts if opportunity.mock else [fact for fact in facts if fact.id not in fixture_ids]
        conditions = [assess_condition(condition, applicable) for condition in opportunity.conditions]
    for condition in conditions:
        condition.label = catalog_text(condition.label)
    if opportunity.mock and fixture_ids:
        for condition in conditions:
            if condition.verdict != "check":
                condition.reason = "가상 학생 데이터 기준 · " + condition.reason
    return AssessedOpportunity(
        id=opportunity.id, type=opportunity.type, title=catalog_text(opportunity.title),
        organization=catalog_text(opportunity.organization), description=catalog_text(opportunity.description),
        deadline=opportunity.deadline, date_only=opportunity.date_only,
        open=not opportunity.closed and opportunity.deadline > now and not (opportunity.opens_at and now < opportunity.opens_at),
        upcoming=bool(not opportunity.closed and opportunity.opens_at and now < opportunity.opens_at),
        closed_early=opportunity.closed and opportunity.deadline > now,
        warnings=[catalog_text(w) for w in opportunity.warnings], mock=opportunity.mock,
        documents=[catalog_text(value) for value in opportunity.documents],
        preferences=[catalog_text(value) for value in opportunity.preferences],
        source_url=opportunity.source_url, version=opportunity.version,
        conditions=conditions,
    )


def _ranked_evidence(search, candidates, topic, query, allow_embeddings):
    ranks, evidence = {}, {}
    if search and query:
        for kind in sorted({item.type for item in candidates}):
            ids = {item.id for item in candidates if item.type == kind}
            hits = search.search(query, kind, focus=topic, limit=len(ids), posting_ids=ids,
                                 allow_embeddings=allow_embeddings)["hits"]
            for rank, hit in enumerate(hits):
                ranks[hit["postingId"]] = rank
                evidence[hit["postingId"]] = hit["evidence"]
    return ranks, evidence


def _brief_evidence(sources, query, item):
    from ..career.opportunity_search import tokens
    terms = set(tokens(query))
    for source in sources:
        if source["basis"] != "source" or source["sourceUrl"] != item.source_url:
            continue
        for sentence in re.split(r"\n|(?<=[.!?])\s+", source["quote"]):
            sentence = sentence.strip()
            if (12 <= len(sentence) <= 120 and len(sentence.split()) >= 4
                    and not re.match(r"^[※•*]|^[을를이가은는]\s", sentence)
                    and len(terms.intersection(tokens(sentence))) >= 2
                    and not any(sentence in c.label for c in item.conditions)):
                return "검색 주제와 연결되는 원문 · " + catalog_text(sentence)
    return ""


def _prior_opportunity_results(data, screen, message, facts, previous, conversation, now, fixture_ids):
    if _NEW_RESULTS.search(message):
        return None
    if not (_PRIOR_RESULTS.search(message) or _BEST_ONE.search(message) or _QUALIFIED_ONLY.search(message)
            or (_DETAIL_REQUEST.search(message) or needs_opportunity_analysis(message))
            and previous and previous.result.opportunities):
        return None
    if not mentions_opportunity(message) and not re.search(r"회사|추천한", message) and not (
        screen.opportunity_id or previous and previous.result.opportunities
    ):
        return None
    turns = conversation.turns if conversation else [previous] if previous else []
    earlier = [turn.result.opportunities for turn in reversed(turns) if turn.result.opportunities]
    if not earlier:
        return ([], "missing_prior_opportunities")
    # Prefer the original recommendation order over a narrowed follow-up result.
    reference_list = bool(_PRIOR_RESULTS.search(message) or _BEST_ONE.search(message))
    prior = earlier[0]
    if re.search(r"(?:앞서|앞에서|아까|이전에|방금).{0,24}(?:추천|검색)", message):
        prior = next((batch for batch in earlier if any(item.recommendation_reason for item in batch)), prior)
    if screen.opportunity_id and not reference_list:
        ids = [screen.opportunity_id]
    else:
        ids = [item.id for item in prior]
    ordinal = next((i for i, pattern in enumerate((r"첫\s*번째|첫째",
                   r"두\s*번째|둘째", r"세\s*번째|셋째"))
                    if re.search(pattern, message)), None)
    if number := re.search(r"(?<!\d)([1-9])\s*번", message):
        ordinal = int(number[1]) - 1
    if ordinal is not None:
        ids = ids[ordinal:ordinal + 1]
    elif _ONE_OF_PRIOR.search(message) and not (_BEST_ONE.search(message) or _QUALIFIED_ONLY.search(message)):
        ids = ids[:1]
    results = [assess(item, facts, now, fixture_ids) for pid in ids if (item := data.get_opportunity(pid))]
    if not results:
        return ([], "unknown_opportunity")
    if _QUALIFIED_ONLY.search(message):
        results = [item for item in results if item.open and item.conditions and
                   all(condition.verdict == "pass" for condition in item.conditions)]
        return (results, None if results else "unconfirmed_prior_eligibility")
    if _BEST_ONE.search(message):
        results.sort(key=lambda item: (not item.open, any(c.verdict == "fail" for c in item.conditions),
                                       -sum(c.verdict == "pass" for c in item.conditions)))
        results = results[:1]
    return results, None


def _profile_search_terms(data, facts):
    interests = [fact.value for fact in facts if fact.kind == "interest"]
    departments = [fact.value for fact in facts if fact.kind == "department" and fact.source in ("system", "official")]
    roles = [part for fact in facts if fact.kind == "goal" and fact.value.startswith("취업 · ")
             for part in fact.value.split(" · ") if part != "취업"]
    related = getattr(data, "opportunity_topics", lambda _: [])(departments)
    subjects = [part.strip() for text in (*roles, *interests) for part in re.split(r"[·/]", text)
                if len(identity(part)) >= 2]
    specializations = [re.sub(r"(?<=.{3})(?:복지|지도|교육|연구|개발|기획)$", "", term) for term in subjects]
    majors = [re.sub(r"(?:학과|전공)$", "", department) for department in departments]
    return list(dict.fromkeys([*subjects, *specializations, *majors, *related]))[:24]


def _profile_term_matches(term: str, text: str) -> bool:
    parts = re.findall(r"[\w+#]+", term)
    if not parts:
        return False
    phrase = r"[\s·/\-]*".join(map(re.escape, parts))
    return re.search(r"(?<![\w])" + phrase, text, re.I) is not None


def _alternative_search_terms(model, topic, focus_type):
    from ..career.opportunity_search import tokens

    try:
        result = generate_for(
            model, "search_query",
            "공고 DB에서 첫 검색에 결과가 없었어요. 사용자가 요청한 실제 일이 공고에 어떻게 적힐지 생각해 "
            "직무와 과업이 드러나는 검색 구를 2~4개 제안하세요. 같은 검색 의도에 속하는 구를 고르고, "
            "분야나 조건을 임의로 바꾸지 마세요. 지원·모집 같은 범용 단어만 반환하지 마세요.",
            {"topic": topic[:240], "opportunityType": focus_type}, _QUERY_TERMS_SCHEMA,
        )
    except ModelUnavailable:
        return []
    proposed = result.get("terms") if isinstance(result, dict) else None
    if not isinstance(proposed, list) or not 2 <= len(proposed) <= 4:
        return []
    terms = {}
    for value in proposed:
        if not isinstance(value, str):
            continue
        term = value.strip()
        if not re.fullmatch(r"[A-Za-z가-힣][A-Za-z가-힣0-9+# .-]{1,47}", term) or catalog_text(term) != term:
            continue
        keywords = frozenset(token for token in tokens(term) if not _GENERIC_QUERY_TERMS.fullmatch(token))
        if keywords:
            terms.setdefault(keywords, term)
    return list(terms.values()) if len(terms) >= 2 else []


def select_opportunities(data: CareerData, screen: Screen, message: str, facts: list[Fact],
                         previous: Turn | None, now: datetime, fixture_ids: set[str] = frozenset(),
                         retrieval=None, *, startup_query: str = "", consultation_scope=None,
                         conversation: Conversation | None = None,
                         query_model=None) -> tuple[list[AssessedOpportunity], str | None]:
    list_request = _within_list(message)
    restricted = bool(list_request or retrieval and retrieval.scope == "restricted")
    opportunity_question = _OPPORTUNITY.search(message) or list_request
    skill_selected = screen.page == "tree" and bool(screen.job_id or screen.skill_id)
    if skill_selected and not opportunity_question:
        return [], None
    if not list_request and (prior := _prior_opportunity_results(data, screen, message, facts, previous,
                                                                 conversation, now, fixture_ids)) is not None:
        return prior
    new_search = is_opportunity_search(message)
    selected = None if new_search else screen.opportunity_id
    prospective_only = bool(_PROSPECTIVE_NOTICE.search(message))
    upcoming_only = bool(re.search(r"접수\s*(?:예정|전인)|모집\s*예정|곧\s*열릴", message))
    focus_type = "startup" if "창업" in message else "employment" if re.search("채용|취업|인턴", message) else None
    follow_up = _FOLLOW_UP.search(message) or _RECOMMENDATION_REASON.search(message) or _THIS_NOTICE.search(message)
    if not selected and not new_search and previous and not skill_selected and follow_up:
        selected = previous.topic_opportunity_id
        if not selected and previous.result.opportunities:
            index = next((i for i, marker in enumerate(("첫|1번", "두 번째|둘째|2번", "세 번째|셋째|3번"))
                          if re.search(marker, message)), None)
            if index is not None and index < len(previous.result.opportunities):
                selected = previous.result.opportunities[index].id
            elif index is None and (re.search(r"원문|근거|각각|각\s*공고", message) or _RECOMMENDATION_REASON.search(message)):
                items = [assess(item, facts, now, fixture_ids) for prior in previous.result.opportunities
                         if (item := data.get_opportunity(prior.id))]
                return items, None if items else "unknown_opportunity"
    if selected:
        opportunity = data.get_opportunity(selected)
        if not opportunity:
            return [], "unknown_opportunity"
        if focus_type or follow_up or _OPPORTUNITY.search(message) or _SCREEN_REFERENCE.search(message):
            return [assess(opportunity, facts, now, fixture_ids)], None
        return [], None
    if not opportunity_question:
        return [], None
    if not new_search and follow_up:
        return [], None

    if not focus_type and "전체" not in message:
        goals = [fact.value for fact in facts if fact.kind == "goal"]
        if startup_query or consultation_scope == "startup":
            focus_type = "startup"
        elif consultation_scope == "employment" or _PERSONAL_SEARCH.search(message):
            focus_type = "employment"
        elif goals:
            active_goal = goals[-1]
            focus_type = "startup" if "창업" in active_goal else "employment" if re.search("취업|개발|인턴", active_goal) else None

    focused = getattr(data, "focused_ids", lambda: None)()
    ids = retrieval.posting_ids if retrieval else focused or ()
    if list_request and not retrieval and focused is None and previous:
        ids = [item.id for item in previous.result.opportunities]
    hints = {pid: i for i, pid in enumerate(ids)}
    candidates = [item for item in data.list_opportunities() if (not restricted or item.id in hints)
                  and item.deadline > now and not item.closed
                  and bool(item.opens_at and now < item.opens_at) == upcoming_only
                  and (not focus_type or focus_type == item.type)]
    search = getattr(data, "search", None)
    query_text = _LIST_SCOPE.sub(" ", message)
    scope = _LIST_SCOPE.search(message)
    if scope and (negation := _LEAVE_LIST.match(message, scope.end())):
        query_text = message[:scope.start()] + " " + message[negation.end():]
    if upcoming_only:
        query_text = re.sub(r"접수\s*(?:예정|전인)|모집\s*예정|곧\s*열릴", " ", query_text)
    topic = " ".join(re.findall(r"[\w+#]+", _QUERY_FILLER.sub(" ", query_text)))
    topic = re.sub(r"(?:내|제)\s*(?:상황|조건|전공|학년|프로필)(?:에서|에|으로)?|지원할\s*만한|\b상황에서\b", " ", topic)
    topic = " ".join(topic.split())
    personalized = bool(search and focus_type == "employment" and not topic and not restricted
                        and (retrieval and retrieval.scope == "suggested" or
                             re.search(r"(?:내|제)\s*(?:상황|조건|전공|학년|프로필)", message)))
    profile_terms = _profile_search_terms(data, facts) if personalized else []
    owned_query = startup_query if focus_type == "startup" and not topic else ""
    profile_query = " ".join(profile_terms)
    query = topic or owned_query or profile_query or (retrieval.query if retrieval else "")
    # A free-form chat may contain personal details. Only reuse the existing
    # web search query for external embeddings.
    ranks, evidence = _ranked_evidence(search, candidates, topic, query,
                                       bool(not owned_query and not personalized and retrieval and query == retrieval.query))
    expanded_terms = []
    if (query_model is not None and search and candidates and not ranks and new_search and not restricted
            and focused is None and len(topic.split()) >= 4 and catalog_text(message) == message
            and not re.search(r"말고|빼고|제외|아닌|없이", message)):
        expanded_terms = _alternative_search_terms(query_model, topic, focus_type)
        if expanded_terms:
            # Ask for two distinct matches in the actual posting before treating an expansion as relevant.
            expanded_candidates = [
                item for item in candidates
                if sum(_profile_term_matches(term, f"{item.title} {item.description}") for term in expanded_terms) >= 2
            ]
            query = " ".join(expanded_terms)
            ranks, evidence = _ranked_evidence(search, expanded_candidates, topic, query, False)
    if search and (topic or owned_query or profile_query):
        candidates = [item for item in candidates if item.id in ranks]

    ordered = []
    real_facts = [fact for fact in facts if fact.id not in fixture_ids]
    for index, item in enumerate(candidates):
        if prospective_only and any(c.kind == "startup_stage" and _stage_verdict("예비창업자", set(c.values)) == "fail"
                                    for c in item.conditions):
            continue
        applicable = facts if item.mock else real_facts
        conditions = [assess_condition(c, applicable) for c in item.conditions]
        if any(c.verdict == "fail" for c in conditions):
            continue
        text = identity(item.title + " " + item.description)
        matches = [term for f in applicable if f.kind in {"department", "interest", "skill", "goal"}
                   and f.progress not in {"preparing", "not_held"} for term in f.value.split(" · ")
                   if term not in {"취업", "창업"} and len(identity(term)) >= 2 and identity(term) in text]
        passed = [c for c in conditions if c.verdict == "pass"]
        student = bool(_STUDENT_OPPORTUNITY.search(item.title) or
                       any(c.kind in ("status", "grade") for c in item.conditions))
        matching_text = f"{item.title} {item.organization}" + (f" {item.description}" if student else "")
        subject_matches = [term for term in profile_terms if _profile_term_matches(term, matching_text)]
        if personalized and not subject_matches:
            continue
        stage = next((r for c, r in zip(item.conditions, conditions)
                      if c.kind == "startup_stage" and r.verdict == "pass"), None)
        reason = ""
        if expanded_terms:
            detail = " / ".join(term for term in expanded_terms
                                if _profile_term_matches(term, f"{item.title} {item.description}"))
            reason = f"확장한 검색어 ‘{detail}’와 연결되는 내용이 공고에 있어요."
        elif matches:
            reason = f"관심·프로필 정보 ‘{matches[0]}’와 공고 내용이 연결돼요."
        elif stage:
            reason = stage.reason
        elif subject_matches:
            reason = f"공고에서 ‘{subject_matches[0]}’ 관련 내용을 확인할 수 있어요."
        elif passed:
            reason = passed[0].reason
        elif topic and identity(topic) in identity(item.title):
            reason = f"요청한 ‘{topic}’이 공고명에 명시돼 있어요."
        elif focus_type:
            reason = f"{'창업' if focus_type == 'startup' else '취업'} 목표로 살펴볼 수 있는 공고예요."
        tie = index if focused is not None else len(candidates)
        key = (not student if personalized else False, not bool(passed) if personalized else False,
               ranks.get(item.id, len(candidates)) if topic or owned_query or profile_query else 0, not bool(passed or matches),
               -len(passed), -len(matches), hints.get(item.id, len(hints)), ranks.get(item.id, len(candidates)),
               sum(c.verdict == "check" for c in conditions),
               tie, item.deadline, item.id)
        ordered.append((key, item, conditions, reason, bool(matches or passed)))
    ordered.sort(key=lambda pair: pair[0])
    selected = []
    count = re.search(r"(?:공고\s*)?(?:([1-9])\s*개|(하나|한\s*곳|두\s*곳))", message)
    limit = (int(count[1]) if count[1] else 2 if count[2].startswith("두") else 1) if count else 3
    for _, item, conditions, reason, personal_match in ordered[:limit]:
        assessed = assess(item, facts, now, fixture_ids, conditions=conditions)
        if item.id in evidence and (owned_query or not personal_match):
            reason = _brief_evidence(evidence[item.id], query, assessed) or reason
        assessed.recommendation_reason = catalog_text(reason) or (
            "접수 시작 예정인 공고예요." if assessed.upcoming else "현재 접수 중인 공고예요."
        )
        selected.append(assessed)
    return selected, None if selected else "no_matching_opportunity"


def describe_opportunity(item: AssessedOpportunity, include_description: bool = False) -> str:
    heading = f"{'[가상 공고] ' if item.mock else ''}{item.title} · {item.organization}"
    if item.recommendation_reason and (not item.conditions or any(c.verdict == "check" for c in item.conditions)):
        heading = "[지원 자격 확인 필요] " + heading
    deadline = item.deadline.astimezone(SEOUL).strftime("%Y-%m-%d (시각 미공개)" if item.date_only else "%Y-%m-%d %H:%M KST")
    status = "접수 가능 기간" if item.open else "접수 시작 전" if item.upcoming else "접수 종료" if item.closed_early else "마감 지남"
    lines = [heading, f"마감 {deadline} · {status}"]
    if item.recommendation_reason:
        lines.append("추천 이유 · " + item.recommendation_reason)
    if include_description:
        lines.append("공고 설명 " + (item.description[:420] + "…" if len(item.description) > 420 else item.description))
    for verdict in ("fail", "pass", "check"):
        labels = dict.fromkeys(c.label for c in item.conditions if c.verdict == verdict)
        if labels:
            lines.append(_VERDICTS[verdict] + " · " + " / ".join(labels))
    if not item.conditions:
        lines.append("지원 자격 · 공개된 필수 조건을 확인할 수 없어요.")
    if item.preferences:
        lines.append("우대 역량 · " + ", ".join(item.preferences))
    lines.extend(dict.fromkeys(item.warnings))
    lines.append("필요 서류 " + (", ".join(item.documents) if item.documents else "공고 원문에서 확인 필요"))
    if item.source_url:
        lines.append("원문 " + item.source_url)
    return "\n".join(lines)
