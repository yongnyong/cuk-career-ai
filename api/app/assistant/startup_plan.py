"""Owned startup facts, deterministic task planning and conversational intake."""
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .errors import ModelInvalidSchema, ModelUnavailable
from .model import generate_for, model_phase, model_request, model_validation
from .prompts import TEXT, object_schema
from .response_style import particle
from .startup_tasks import ACTION_HINTS, Task, artifact_types, goal_intent, task_for
from .startup_application import StartupApplication

FACT_FIELDS = ("idea", "customer", "artifacts", "goal", "action", "problem", "format",
               "differentiator", "strengths", "gaps", "support")
ACTIONS = ACTION_HINTS
_MODEL_ACTIONS = tuple(action for action in ACTIONS if action)
_FIELDS_SCHEMA = {"type": "OBJECT", "properties": {**dict.fromkeys(FACT_FIELDS, TEXT),
                  "action": {"type": "STRING", "enum": list(_MODEL_ACTIONS)},
                  "evidence": {"type": "OBJECT", "properties": dict.fromkeys(
                      (key for key in FACT_FIELDS if key != "action"), TEXT)}}}
_EXTRACT_FIELDS = (
    "최신 발언에서 본인 프로젝트의 명시적 사실만 추출하세요. 값은 짧은 구로 쓰고, "
    "같은 필드 이름을 evidence에 넣어 이를 뒷받침하는 원문을 그대로 인용하세요. "
    "idea는 아이템명, customer는 대상, problem은 고객의 불편, format은 핵심 기능, "
    "artifacts는 현재 개발 상태와 결과물, goal은 사용자가 세운 목표와 기간입니다. "
    "기능 추가는 아이템 교체가 아닙니다. 부정과 미보유는 보존하세요. 질문, 가정, 다른 사람의 정보, "
    "기존 정보의 단순 반복은 생략하세요. 분야나 숙련도를 추정하지 마세요."
)
_NO_IDEA = re.compile(r"(?:아이템|아이디어)(?:은|는|이|가|을|를)?\s*(?:아직\s*)?(?:없|모르|못\s*정|미정|정하지\s*못)|아직\s*(?:못\s*정|정하지\s*못)")
_TENTATIVE_IDEA = re.compile(r"(?:만들|해\s*볼|고려할)\s*(?:까|지)\s*(?:고민|생각)|아이디어(?:는|가)?\s*확실하지")
_OWN_PROJECT_CHANGE = re.compile(
    r"(?:아이디어|아이템)(?!(?:을|를|은|는|이|가)?\s*(?:의|이름|설명|(?:핵심\s*)?기능|고객))"
    r"[^.!?\n]{0,120}(?:바꿨|바꿔|변경|교체|다시\s*정)"
)
_DECLARATION = re.compile(r"만들고\s*있|준비\s*중|보유하고|목표(?:는|가)|바꿨|(?:이고|이고요|인데|있는데|했는데)[,\s]")
_UNASSERTED = re.compile(r"[?？]$|(?:이라면|한다면|이면|라면)\s|(?:까요|나요|인가요|건가요)[.!。]?$")
_RETRACTED = re.compile(r"\s*(?:이|가|은|는|을|를|도)?\s*(?:아니라|아니고|(?:아직\s*)?없|취소)")
_PROTOTYPE_ABSENCE = re.compile(
    r"(?:시제품|프로토타입|MVP)(?:은|는|이|가|을|를)?\s*(?:아직\s*)?"
    r"(?:없(?:어요|습니다|는\s*상태|고|음|다)?|미보유|(?:만들지|개발하지)\s*않(?:았(?:어요|습니다)?|아요|습니다)?|개발\s*전)"
    r"(?=$|[\s,.!?。？！])", re.I,
)
_PARTICLE = r"(?:으로|에서|에게|까지|부터|과|와|을|를|이|가|은|는|의|에|도)?"
_LIST_SEPARATOR = re.compile(r"[,·;/\n]+")
_FACT_LABELS = {
    "idea": "아이템", "problem": "고객 문제", "customer": "대상 고객", "format": "핵심 기능",
    "artifacts": "현재 준비 상태", "strengths": "보유 역량", "gaps": "부족한 역량", "goal": "가까운 목표",
    "differentiator": "차별점", "support": "필요한 지원",
}
_NONCLAIM = re.compile(r"만약|예를\s*들|다른\s*팀|친구(?:가|는|의)|친구.{0,6}(?:팀|아이디어)|"
                       r"(?:일지|할지|할까|어떨지)\s*(?:고민|검토|생각)|(?:하는|한다는)\s*가정")
_CORRECTION = re.compile(r"아니라|아니고|정정|바꿨|바꿔|변경|교체|대신|잘못")
_PLANNED_ARTIFACT = re.compile(r"(?:개발|구현|만들|제작|완성).{0,12}(?:목표|계획|예정|할\s*거)")
_SKILL_NOT_OWNED = re.compile(
    r"(?:배우|익히|공부하).{0,10}(?:싶|계획|예정|려고)|(?:배울|익힐|공부할)\s*(?:계획|예정)|"
    r"못\s*(?:써|쓰|다루|해)|다루지\s*못|경험(?:이|은)?\s*없"
)
_FEATURE = re.compile(r"핵심\s*기능|주요\s*기능|기능(?:을|으로|은|:)")
_SUPPORT_REQUEST = re.compile(
    r"(?:지원|도움|멘토링|자문|코칭|상담).{0,24}(?:필요|원해|원합|받고\s*싶|부탁|받을\s*수)|"
    r"(?:지원|도움|멘토링|자문)(?:이|가|을|를)?\s*(?:필요|받고|부탁)"
)
_SUPPORT_ABSENCE = re.compile(r"필요\s*(?:없|하지\s*않)|(?:원|바라)지\s*않|받지\s*않")
_ADVICE = re.compile(r"어떻게|어떤\s*(?:방법|순서|기술|도구|방식)|"
                     r"뭐부터|무엇부터|어느\s*쪽|타당|괜찮을|현실적|차이|먼저\s*해야|"
                     r"(?:추천|비교|설명|정리|요약|검토|알려|골라)\s*(?:해\s*)?(?:줘|주세요)"
                     r"(?=[.!?。？！]|\s*$)")
_DIRECT_QUESTION = re.compile(r"[?？](?=\s|$)|(?:까요|나요|인가요|건가요|할까|을까)(?:[.!。](?=\s|$)|\s*$)")
_INTAKE_CHANGE = re.compile(r"만들고\s*있|준비\s*중|보유하고|바꿨")
_QUEST_REQUEST = re.compile(
    r"(?:창업\s*(?:준비|계획)|개인\s*퀘스트|퀘스트|수행해야\s*할\s*(?:준비\s*)?과제|실행\s*과제)"
    r".{0,35}(?:만들어|생성|설계|짜\s*줘|추가해|구성해|갱신|다시\s*짜)"
)
_QUEST_FIELDS = object_schema(title=TEXT, action=TEXT, deliverable=TEXT, done=TEXT, reason=TEXT,
                              prerequisites={"type": "ARRAY", "items": {"type": "INTEGER"}})
_QUEST_SCHEMA = object_schema(quests={"type": "ARRAY", "items": _QUEST_FIELDS})
_QUEST_INSTRUCTION = (
    "확인된 창업 아이템과 현재 상태로 실제 수행할 개인 과제를 한국어로 최대 5개 설계하세요. "
    "title은 짧은 과제명, action은 수행할 일, deliverable은 남길 파일 또는 기록, done은 확인할 완료 기준입니다. "
    "reason은 목표와 연결되는 이유입니다. prerequisites에는 꼭 먼저 끝내야 할 앞 과제 번호(1부터)만 넣으세요. "
    "현재 시간과 개발 상태에 맞게 과제 크기를 정하고, 완료한 일을 다시 부과하지 마세요. "
    "제공된 정보에서 확인되지 않은 팀, 공식 스킬트리 연결, 공고나 자격으로 과제를 설명하지 마세요."
)
_PROBLEM_STATEMENT = re.compile(
    r"(?:고객|사용자|이용자|구매자|운영진)(?:의|이|가|은|는|들).{0,80}(?:불편|어렵|힘들|걸리|걸려|못\s*찾|겪)|"
    r"(?:이|가)\s*(?:(?:고객|사용자|이용자)의\s*)?(?:문제|불편)(?:예요|이에요|입니다|이라)|문제를\s*해결"
)
_GOAL_COMMITMENT = re.compile(r"목표로\s*(?:해|삼|정)|하기로\s*했|(?:계획|예정)(?:이에요|입니다|이야)|"
                              r"(?:이내|안에|까지|내에).{0,90}(?:만들|구현|개발|제작|완성)\s*(?:고\s*싶|할래|려고)|"
                              r"(?:목표예요|목표입니다|할래요|할\s*거예요|하려고\s*해요)[.!。]?$")
_CUSTOMER_PROBLEM_PROMPT = re.compile(r"고객.{0,40}불편|가장\s*큰\s*불편")
_REPORTED_FRICTION = re.compile(
    r"(?:담당자|점주|운영진|고객|사용자)(?:이|가|은|는).{0,80}(?:어렵|힘들|(?:해|어|아)야\s*해|걸려|못\s*해)"
)
_CLAIM_PATTERNS = {
    "idea": (r"(?:아이디어|아이템)(?:은|는|이|가|:)[\s]*(.+)",
             r"(.+?)(?:을|를)\s*(?:만들고\s*있(?:어요|습니다|어)|만들어요)$"),
    "customer": (r"(?:주요\s*|잠재\s*|대상\s*)?(?:고객층|고객|타깃|대상(?:\s*고객)?)(?:은|는|이|가|:)\s*(.+)",),
    "format": (r"(?:핵심\s*기능|주요\s*기능|제품\s*형태|서비스\s*형태)(?:은|는|이|가|:)\s*(.+)",
               r"(.+?)(?:을|를)\s*(?:핵심|주요)\s*기능으로\s*(?:만들|제공|개발).+"),
    "strengths": (r"(?:보유\s*역량|팀\s*구성|보유\s*기술)(?:은|는|이|가|:)\s*(.+)",
                  r"(.+?\s*경험)(?:이|은)\s*있(?:어요|습니다|고|어)$"),
    "goal": (r"(?:가까운\s*|단기\s*)?목표(?:는|가|:)\s*(.+)",
             r"(.+?)(?:을|를|는|하는)?\s*(?:개발|구현|만들|제작|완성)(?:할|\s*할)?\s*(?:계획|예정)(?:이에요|입니다|이야)?$"),
    "problem": (r"(?:고객(?:이\s*겪는)?\s*)?(?:문제|불편)(?:은|는|이|가|:)\s*(.+)",),
    "differentiator": (r"차별점(?:은|는|이|가|:)\s*(.+)",),
    "gaps": (r"(?:부족한\s*역량|부족한\s*기술)(?:은|는|이|가|:)\s*(.+)",),
    "support": (r"필요한\s*지원(?:은|는|이|가|:)\s*(.+)",),
}


@dataclass
class IntakeTrace:
    """Opt-in capture for synthetic evaluation. Web requests do not allocate this."""
    proposed: dict[str, str] = field(default_factory=dict)
    accepted: dict[str, str] = field(default_factory=dict)
    recovered: list[str] = field(default_factory=list)
    rejected: dict[str, str] = field(default_factory=dict)
    question_reason: str | None = None
    quest_reason: str | None = None
    committed: bool = False


class PlanEvidence(BaseModel):
    posting_id: str
    version: int
    title: str
    quote: str
    source_url: str


class SelectedOpportunity(BaseModel):
    id: str
    version: int
    title: str
    source_url: str
    documents: list[PlanEvidence] = Field(default_factory=list)


class PlanNode(BaseModel):
    id: str
    action: str
    title: str
    completion: str
    reason: str
    completed: bool = False
    active: bool = True
    reuse: list[str] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    project_id: str = ""
    goal_id: str = ""
    output: str = ""
    deliverable: str = ""
    stage: int = 2
    section: str = ""
    evidence: list[PlanEvidence] = Field(default_factory=list)


class StartupPlan(BaseModel):
    generation_fingerprint: str = ""
    generation_status: str = "not_requested"
    idea: str = ""
    customer: str = ""
    artifacts: str = ""
    goal: str = ""
    action: str = ""
    problem: str = ""
    format: str = ""
    differentiator: str = ""
    strengths: str = ""
    gaps: str = ""
    support: str = ""
    exploring: bool = False
    nodes: list[PlanNode] = Field(default_factory=list)
    turns: int = 0
    project_id: str = ""
    goal_id: str = ""
    opportunity: SelectedOpportunity | None = None
    application: StartupApplication | None = None


class PlanPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    fields: dict[str, str] = Field(default_factory=dict, max_length=len(FACT_FIELDS))
    node_id: str | None = None
    completed: bool | None = None
    new_project: bool = False
    opportunity_id: str | None = None


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _clean(text: str) -> str:
    from .privacy import redact
    return redact(text).strip()[:240]


def update_plan(plan: StartupPlan, fields: dict[str, str], *, new_project: bool = False, model=None) -> StartupPlan:
    from .startup_generation import fingerprint, generate_nodes
    result = _rule_plan(plan, fields, new_project=new_project)
    current = fingerprint(result)
    cached = current == plan.generation_fingerprint and plan.generation_status in {"generated", "fixture"}
    if cached:
        # Completion changes and repeated form submissions must not regenerate the tree.
        generated = [n.model_copy(deep=True) for n in plan.nodes if n.action.startswith("generated:")]
    elif model is not None and result.idea:
        candidate = result.model_copy(deep=True)
        candidate.nodes = plan.nodes
        generated = generate_nodes(candidate, model)
        result.generation_status = "generated" if generated else "fallback"
    else:
        generated = None
        result.generation_status = "fallback" if result.idea else "not_requested"
    if generated:
        ids = {n.id for n in generated}
        # Keep grounded submission/application tasks alongside optional model suggestions.
        grounded = [n for n in result.nodes if n.active and (n.evidence or n.action.startswith("application_") or n.action == "verify_documents")]
        history = [n.model_copy(update={"active": False}, deep=True) for n in plan.nodes if n.completed and n.id not in ids and n.id not in {g.id for g in grounded}]
        result.nodes = generated + grounded + history
        result.generation_fingerprint = current
        result.generation_status = plan.generation_status if cached else "generated"
    else:
        result.generation_fingerprint = ""
    return result


def _rule_plan(plan: StartupPlan, fields: dict[str, str], *, new_project: bool = False) -> StartupPlan:
    """Recompute from merged facts. Arrival order never determines the chosen task."""
    result = plan.model_copy(deep=True)
    previous_goal = plan.goal
    if new_project:
        result.project_id = uuid4().hex[:16]
        for key in FACT_FIELDS:
            setattr(result, key, "")
        result.exploring = False
        result.opportunity = None
        result.application = None
    for key in FACT_FIELDS:
        if key in fields:
            setattr(result, key, _clean(fields[key]))
    if "idea" in fields:
        result.exploring = not bool(result.idea)

    # Legacy nodes retain their public IDs and completed snapshots.
    if not result.project_id and result.idea:
        result.project_id = _key(result.idea)
        legacy_id = "SUP-" + _key(plan.idea + "|" + plan.customer + "|" + (
            "choose_opportunity" if plan.action == "competition" else plan.action))
        for node in result.nodes:
            if node.id == legacy_id:
                node.project_id = result.project_id
                node.goal_id = _key(result.project_id + "|" + plan.goal)
                if node.action in {"demo", "prototype", "customer", "preorder", "launch", "choose_opportunity"}:
                    task = task_for(plan, node.action)
                    node.output = "interview_guide" if node.action == "customer" else task.output
                    node.stage = task.stage

    if result.goal != previous_goal or new_project:
        result.opportunity = None
    result.goal_id = _key(result.project_id + "|" + result.goal)

    if (not new_project and result.goal == previous_goal and not result.opportunity
            and any(node.active and node.action == "personal" for node in result.nodes)):
        return result

    # goal text and optional intent are interpreted identically for chat and manual edits.
    hint = fields.get("action", result.action) if result.goal == previous_goal else fields.get("action", "")
    result.action = goal_intent(result.goal, hint)
    for node in result.nodes:
        node.active = False
    if not result.idea or not result.goal or not (result.customer or result.problem or result.action == "prototype"):
        result.nodes = [node for node in result.nodes if node.completed]
        return result

    available = artifact_types(result.artifacts)
    completed = [node for node in result.nodes if node.completed and node.project_id == result.project_id]
    available.update(node.output for node in completed)
    action = result.action
    if action == "meeting":
        action = "demo" if "prototype" in available else "customer"
    if action == "competition":
        action = "choose_opportunity"

    tasks = []
    if action == "demo" and "prototype" not in available:
        tasks.append(task_for(result, "prototype"))
    tasks.append(task_for(result, action))
    if action == "prototype" and result.customer and not result.problem and "customer_findings" not in available:
        tasks.append(task_for(result, "customer"))
    evidence_by_task = {}
    if action == "choose_opportunity" and result.opportunity:
        tasks = []
        for doc in result.opportunity.documents:
            task_action = "submission-" + _key(doc.title)
            tasks.append(Task(task_action, f"{result.opportunity.title} · {doc.title} 준비",
                f"{result.idea}와 {result.customer}에 맞춰 {doc.title}를 작성하고 공고의 지정 양식·제출 방법과 대조한 파일을 저장하세요.",
                "submission", 4, ("customer_demo", "customer_findings", "offer")))
            evidence_by_task[task_action] = [doc]
        if not tasks:
            tasks.append(Task("verify_documents", f"{result.opportunity.title} 제출물 원문 확인",
                "공고의 첨부파일에서 제출자료 목록과 지정 양식을 확인하고 원문 링크를 기록하세요.",
                "document_list", 4))

    if result.application and result.action == "competition" and result.application.goal_id == result.goal_id:
        # Starting this form explicitly chooses the named demonstration target.
        tasks = [task for task in tasks if task.action != "choose_opportunity"]
        if not result.application.feedback:
            tasks.append(Task("application_feedback", "신청서에 반영할 학생 피드백 기록",
                f"{result.customer}에게 현재 서비스 사용의 어려움을 확인하고 들은 반응을 신청서 초안의 고객 피드백에 저장하세요.",
                "customer_findings", 2))
        tasks.append(Task("application_draft", "글로벌 창업경진대회 신청서 초안 작성",
            "아이템 개요·문제 인식·실현 가능성·성장전략·팀 구성의 초안을 검토하고 원본 서식 HWP로 내려받아 빈 항목을 보완하세요.",
            "application_draft", 4))

    old_nodes = result.nodes
    active_nodes = []
    for task in tasks:
        scope = result.goal_id
        if result.opportunity:
            scope += "|" + result.opportunity.id + "|" + str(result.opportunity.version)
        existing = next((node for node in old_nodes if node.project_id == result.project_id
                         and node.goal_id == scope and node.action == task.action and node.output == task.output), None)
        if existing:
            node = existing
        else:
            node = PlanNode(id="SUP-" + _key(result.project_id + "|" + scope + "|" + task.action + "|" + task.output),
                            action=task.action, title=task.title, completion=task.completion, reason="",
                            project_id=result.project_id, goal_id=scope, output=task.output, stage=task.stage)
        node.active = True
        if not node.completed:
            # Prefer the latest completed result for each input type. Never connect unrelated projects.
            providers = [*active_nodes, *completed]
            reuse = []
            required = []
            for input_type in task.uses:
                provider = next((n for n in providers if n.id != node.id and n.output == input_type), None)
                if provider:
                    reuse.append(provider.id)
                    if input_type in task.requires and not provider.completed:
                        required.append(provider.id)
            node.title = task.title
            node.completion = task.completion
            node.reason = f"‘{result.goal}’ 목표를 위해 ‘{task.title}’를 추천해요."
            if result.artifacts and artifact_types(result.artifacts):
                node.reason += f" 보유한 ‘{result.artifacts}’을 활용할 수 있어요."
            node.reuse = list(dict.fromkeys(reuse))
            node.requires = required
            node.evidence = evidence_by_task.get(task.action, [])
        active_nodes.append(node)
    active_ids = {node.id for node in active_nodes}
    result.nodes = active_nodes + [node for node in old_nodes if node.completed and node.id not in active_ids]
    return result


def is_plan_message(message: str) -> bool:
    """Only explicit own updates may divert normal chat to startup intake."""
    if _DIRECT_QUESTION.search(message) or re.search(r"만약|예를\s*들|다른\s*팀|친구.{0,6}(?:팀|아이디어)", message):
        return False
    if re.search(r"안\s*(?:나가|할|하|낼)|않|생각이\s*없|계획이\s*없|취소", message):
        return False
    if re.search(r"취업|구직|졸업|포트폴리오", message) and not re.search(r"창업|사업\s*아이템|시연|출시|선주문", message):
        return False
    return bool(re.search(r"목표.*(?:바꾸|변경)|이제.*(?:출시|신청|낼|보여|미팅)|"
                          r"(?:시제품|프로토타입|MVP).{0,35}(?:계획|목표|하기로|만들었|완성했)|"
                          r"(?:선주문|대회|지원사업|출시|고객|시연).*(?:할래|싶|낼래|신청|준비|보여)|"
                          r"(?:고객|시제품|도안).*(?:있|바꿔)", message) or _OWN_PROJECT_CHANGE.search(message))


def is_intake_advice(message: str) -> bool:
    """Send a direct advice request to the consultant without treating it as a plan update."""
    if not (_ADVICE.search(message) or _DIRECT_QUESTION.search(message)) or is_plan_message(message):
        return False
    claims = _asserted_clauses(message)
    return not _explicit_fields(claims) and not any(_INTAKE_CHANGE.search(clause) for clause in claims)


def wants_personal_quests(message: str) -> bool:
    return bool(_QUEST_REQUEST.search(message))


def design_quests(model, message: str, plan: StartupPlan, context: dict) -> StartupPlan:
    """Persist a validated, ordered personal plan in the existing node contract."""
    from .privacy import redact

    data = {"message": redact(message), "startupPlan": context}
    response = generate_for(model, "startup_quests", _QUEST_INSTRUCTION, data, _QUEST_SCHEMA)
    rows = response.get("quests")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 5:
        return plan
    prior = {node.id: node for node in plan.nodes}
    selected = []
    seen = set()
    for index, row in enumerate(rows):
        limits = {"title": 44, "action": 420, "deliverable": 180, "done": 360, "reason": 240}
        if not isinstance(row, dict) or any(
            not isinstance(value := row.get(key), str) or not 2 <= len(value.strip()) <= limit
            or redact(value) != value for key, limit in limits.items()
        ):
            return plan
        title = row["title"].strip()
        title_key = re.sub(r"[\W_]+", "", title.casefold())
        dependencies = row.get("prerequisites")
        if (not title_key or title_key in seen or not isinstance(dependencies, list)
                or any(type(n) is not int or not 1 <= n <= index for n in dependencies)):
            return plan
        seen.add(title_key)
        node_id = "SUP-" + _key(f"{plan.project_id}|{plan.goal_id}|personal|{title_key}")
        required = list(dict.fromkeys(selected[n - 1].id for n in dependencies))
        existing = prior.get(node_id)
        if existing and existing.completed:
            selected.append(existing.model_copy(update={"active": True}))
            continue
        completion = "\n".join((row["action"].strip(), f"산출물 · {row['deliverable'].strip()}",
                                 f"완료 기준 · {row['done'].strip()}"))
        selected.append(PlanNode(id=node_id, action="personal", title=title, completion=completion,
                                 reason=row["reason"].strip(), deliverable=row["deliverable"].strip(),
                                 requires=required, project_id=plan.project_id, goal_id=plan.goal_id))
    ids = {node.id for node in selected}
    completed = [node.model_copy(update={"active": False}) for node in plan.nodes if node.completed and node.id not in ids]
    return plan.model_copy(update={"nodes": selected + completed})


def _evidence_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    for pattern, label in (
        (r"파이썬", "python"), (r"머신\s*러닝|machine\s+learning|\bml\b", "머신러닝"),
        (r"프로토타입", "시제품"), (r"(?:한|1)\s*달|1\s*개월", "1개월"),
    ):
        text = re.sub(pattern, label, text)
    return " ".join(re.findall(r"[\w+#]+", text))


def _matches_evidence(value: str, clauses: list[str]) -> bool:
    words = _evidence_key(value).split()
    if not words:
        return False
    # Normalize separators and allow Korean particles between contiguous quoted words.
    phrase = (_PARTICLE + r"\s*").join(map(re.escape, words))
    return any(not _RETRACTED.match(clause, match.end()) for clause in clauses
               for match in re.finditer(r"(?<!\w)" + phrase + r"(?![a-z0-9+#])", clause))


def _asserted_clauses(message: str) -> list[str]:
    clauses = re.split(
        r"(?<=[.!?。！？])\s*(?=[가-힣A-Za-z]|\s)|\n+|(?<=인데),\s*|"
        r"(?<=있어요)\s+(?=(?:고객|대상\s*고객|핵심\s*기능|목표)(?:은|는|이|가|:))|"
        r"(?:(?<=있고)|(?<=이고)|(?<=없고)|(?<=했으며)|(?<=지만))[,，]?\s+",
        message,
    )
    return [value for clause in clauses if (value := clause.strip()) and not (
        _UNASSERTED.search(value) or _NONCLAIM.search(value)
    )]


def _explicit_fields(clauses: list[str]) -> dict[str, str]:
    """Recover only values tied to an explicit Korean field or assertion."""
    claims = {}
    for clause in clauses:
        text = re.sub(r"^(?:저희|우리)(?:\s*팀의?|의)?\s+", "", clause).rstrip(".。!")
        for key, patterns in _CLAIM_PATTERNS.items():
            if key == "idea" and (_FEATURE.search(text) or _PLANNED_ARTIFACT.search(text)):
                continue
            for index, pattern in enumerate(patterns):
                if not (match := re.fullmatch(pattern, text, re.I)):
                    continue
                value = match[1].strip()
                if key == "goal" and index:
                    value = re.sub(r"\s*(?:계획|예정)(?:이에요|입니다|이야)?$", "", text).strip()
                value = re.split(r"\s*(?:아니라|아니고)\s*", value)[-1]
                value = _normalized_field(key, value)
                if value and len(value) <= 240 and not re.search(
                    r"^(?:미정|없|모르)|(?:일지|할지|인지는)\s*(?:모르|고민)|생각\s*중|일\s*수도", value,
                ):
                    claims[key] = value
                break
        if ("goal" not in claims and _GOAL_COMMITMENT.search(text)
                and re.search(r"(?:이내|안에|까지|내에).{0,90}(?:시제품|프로토타입|MVP)", text, re.I)):
            claims["goal"] = _normalized_field("goal", text)
        if "idea" not in claims and not _GOAL_COMMITMENT.search(text):
            concept = re.fullmatch(r"(.+?(?:서비스|제품|앱|플랫폼|도구))(?:을|를)\s*만들고\s*싶(?:어요|습니다|어)", text)
            if concept and not _FEATURE.search(text):
                claims["idea"] = concept[1]
        if "format" not in claims and re.search(r"(?:서비스|제품|앱|플랫폼|도구)(?:야|예요|이에요|입니다)$", text):
            contrast = re.split(r"것\s*보다는|(?:게|것이)\s*아니라", text, maxsplit=1)
            if len(contrast) == 2:
                claims["format"] = _normalized_field("format", contrast[-1])
        if re.search(r"아직\s*(?:개발|제작)은?\s*(?:시작하지\s*않|안\s*했)", text):
            claims["artifacts"] = "개발 시작 전"
        if re.search(r"팀원(?:이나|은|이|도)?\s*(?:시제품(?:은|이|도)?\s*)?없", text):
            claims["strengths"] = _merge_list(claims.get("strengths", ""), "팀원 없음")
    return claims


def _normalized_field(key: str, value: str) -> str:
    text = value.strip().rstrip(".。!")
    text = re.sub(r"(?:이에요|예요|입니다|이고|이야|이거든요)$", "", text).strip()
    if key in ("idea", "customer", "format") and re.search(r"[가-힣]야$", text):
        # Korean nouns ending in 야 (e.g. 분야) must keep their final syllable.
        # A noun ending in a vowel can attach the informal copula 야.
        previous = ord(text[-2]) - ord("가")
        if 0 <= previous < 11172 and previous % 28 == 0:
            text = text[:-1]
    if key == "goal":
        text = re.sub(r"만들고\s*싶(?:어요|습니다|어)$", "만들기", text)
    return text


def _merge_list(previous: str, new: str) -> str:
    if not previous or _evidence_key(previous) == _evidence_key(new):
        return new
    if _matches_evidence(previous, [_evidence_key(new)]):
        return new
    if _matches_evidence(new, [_evidence_key(previous)]):
        return previous
    parts = [part.strip() for part in _LIST_SEPARATOR.split(new) if part.strip()]
    additions = [part for part in parts if not _matches_evidence(part, [_evidence_key(previous)])]
    if not additions:
        return previous
    combined = " · ".join([previous, *additions])
    return combined if len(combined) <= 240 else previous


def generate_startup_fields(model, message: str, plan: StartupPlan, last_question: str = "",
                            *, trace: IntakeTrace | None = None) -> dict[str, str]:
    from .privacy import redact

    current = {key: redact(getattr(plan, key)) for key in FACT_FIELDS if getattr(plan, key)}
    message = redact(message)
    fields = generate_for(model, "startup_fields", _EXTRACT_FIELDS, {
        "message": message, "current": current, "lastQuestion": redact(last_question)[-500:],
    }, _FIELDS_SCHEMA)
    valid = {}
    rejected = {}
    citations = fields.get("evidence", {}) if isinstance(fields, dict) else {}
    citations = citations if isinstance(citations, dict) else {}
    for key, value in fields.items() if isinstance(fields, dict) else ():
        if key == "evidence":
            continue
        if key not in FACT_FIELDS:
            rejected["unknown_field"] = "unsupported_field"
        elif not isinstance(value, str) or len(value) > 240 or key == "action" and value not in _MODEL_ACTIONS:
            rejected[key] = "invalid_type_length_or_enum"
        elif value.strip():
            valid[key] = _clean(value)
        else:
            rejected[key] = "empty_value"
    if trace is not None:
        trace.proposed = dict(valid)
        trace.rejected = rejected
    schema_valid = isinstance(fields, dict) and not any(reason != "empty_value" for reason in rejected.values())
    model_validation("startup_fields", schema_valid)
    if not isinstance(fields, dict) or not (schema_valid or valid):
        raise ModelInvalidSchema("창업 정보 추출 결과를 확인하지 못했어요. 다시 시도하거나 팀 정보를 직접 입력해 주세요.",
                                 operation="generateContent", reason="startup_fields_schema", phase="schema_validation")
    asserted = _asserted_clauses(message)
    explicit = _explicit_fields(asserted)
    evidence = [_evidence_key(clause) for clause in asserted]
    owned_evidence = [_evidence_key(clause) for clause in asserted if not _SKILL_NOT_OWNED.search(clause)]
    grounded = {}
    for key, value in valid.items():
        if key == "action":
            continue
        segments = [part.strip() for part in _LIST_SEPARATOR.split(value) if part.strip()]
        applicable = owned_evidence if key == "strengths" else evidence
        if (quote := citations.get(key)) is not None:
            if not isinstance(quote, str) or not quote.strip() or not any(quote.strip() in clause for clause in asserted):
                rejected[key] = "quote_not_in_asserted_clause"
                continue
            applicable = [clause for clause in applicable if _evidence_key(quote) in clause]
        if _matches_evidence(value, applicable) or (
            key in ("format", "strengths", "gaps") and 2 <= len(segments) <= 6
            and all(_matches_evidence(part, applicable) for part in segments)
        ):
            if key == "support" and (
                _PROTOTYPE_ABSENCE.search(value)
                or not any(_SUPPORT_REQUEST.search(clause) and not _SUPPORT_ABSENCE.search(clause)
                           and _matches_evidence(value, [_evidence_key(clause)])
                           for clause in asserted)
            ):
                rejected[key] = "support_request_missing"
            else:
                grounded[key] = _normalized_field(key, value)
        else:
            rejected[key] = "not_grounded_in_asserted_clause"
    matched_model = bool(grounded)
    for key, cue in (("problem", _PROBLEM_STATEMENT), ("goal", _GOAL_COMMITMENT)):
        value = grounded.get(key)
        if value and not (
            key in explicit and _matches_evidence(value, [_evidence_key(explicit[key])])
            or any(_matches_evidence(value, [_evidence_key(clause)]) and (
                cue.search(clause) or key == "problem" and _CUSTOMER_PROBLEM_PROMPT.search(last_question)
                and _REPORTED_FRICTION.search(clause)
            ) for clause in asserted)
        ):
            grounded.pop(key)
            rejected[key] = "field_assertion_missing"
    # A feature quote can be real evidence and still belong to a different field.
    correction = {key for key in ("idea", "customer", "format", "strengths") if any(
        _CORRECTION.search(clause) and (
            key in _explicit_fields([clause]) or key == "idea" and _OWN_PROJECT_CHANGE.search(clause)
        ) for clause in asserted
    )}
    changing_project = bool(_OWN_PROJECT_CHANGE.search(message) and grounded.get("idea")
                            and _evidence_key(grounded["idea"]) != _evidence_key(plan.idea))
    for key in ("idea", "customer"):
        if key in grounded and getattr(plan, key) and _evidence_key(grounded[key]) != _evidence_key(getattr(plan, key)):
            if not changing_project and key not in correction and (key == "idea" or key not in explicit):
                grounded.pop(key)
                rejected[key] = "existing_identity_preserved"
    if "idea" in grounded and (_FEATURE.search(grounded["idea"]) or (
        "format" in explicit and _evidence_key(grounded["idea"]) == _evidence_key(explicit["format"])
        and "idea" not in explicit
    )):
        grounded.pop("idea")
        rejected["idea"] = "feature_is_not_project_identity"
    if "artifacts" in grounded and (
        _PLANNED_ARTIFACT.search(grounded["artifacts"]) or
        "goal" in explicit and not _PROTOTYPE_ABSENCE.search(grounded["artifacts"])
        and _matches_evidence(grounded["artifacts"], [_evidence_key(explicit["goal"])])
        and not any(artifact_types(clause) and not _PLANNED_ARTIFACT.search(clause)
                    and _matches_evidence(grounded["artifacts"], [_evidence_key(clause)])
                    for clause in asserted)
    ):
        grounded.pop("artifacts")
        rejected["artifacts"] = "future_goal_is_not_owned_work"

    for key, value in explicit.items():
        if not matched_model and valid and (key not in valid or key == "idea" and
                                           any(_CORRECTION.search(clause) for clause in asserted)):
            continue
        if key == "idea" and plan.idea and key not in correction:
            continue
        if key == "strengths" and value != "팀원 없음" and not _matches_evidence(value, owned_evidence):
            continue
        if key == "support" and (_PROTOTYPE_ABSENCE.search(value) or _SUPPORT_ABSENCE.search(value)):
            continue
        # Keep a grounded extract unless it loses part of a declared identity or deadline.
        own_value = grounded.get(key)
        prefer_source = key in ("customer", "goal") and own_value and not (
            _matches_evidence(value, [_evidence_key(own_value)])
        )
        if key == "strengths" and value == "팀원 없음":
            grounded[key] = _merge_list(own_value or "", value)
        elif not own_value or prefer_source:
            grounded[key] = value
            if trace is not None:
                trace.recovered.append(key)
    # Recover an explicit status even if the model summarized its wording.
    if absence := next((match[0] for clause in reversed(asserted) if (match := _PROTOTYPE_ABSENCE.search(clause))), None):
        current_artifacts = grounded.get("artifacts") or plan.artifacts
        other_artifacts = artifact_types(current_artifacts) - {"prototype"}
        if not grounded.get("artifacts") or not artifact_types(grounded["artifacts"]):
            grounded["artifacts"] = _clean(
                f"{current_artifacts[:238 - len(absence)]}. {absence}" if other_artifacts else absence
            )
            if trace is not None:
                trace.recovered.append("artifacts")
    for key in ("format", "strengths"):
        if key not in grounded or changing_project:
            continue
        previous = getattr(plan, key)
        parts = [part.strip() for part in _LIST_SEPARATOR.split(previous) if part.strip()]
        retained = [
            part for part in parts if not any(
                _RETRACTED.match(clause, match.end())
                for clause in evidence if _matches_evidence(grounded[key], [clause])
                for match in re.finditer(r"(?<!\w)" + re.escape(_evidence_key(part)), clause)
            )
        ]
        if len(retained) < len(parts):
            previous = " · ".join(retained)
        elif key in correction:
            continue
        grounded[key] = _merge_list(previous, grounded[key])
    goal = grounded.get("goal")
    if goal and valid.get("action") == goal_intent(goal):
        grounded["action"] = valid["action"]
    elif "action" in valid:
        rejected["action"] = "intent_not_supported_by_goal"
    if trace is not None:
        trace.accepted = dict(grounded)
    ignored = {"existing_identity_preserved", "support_request_missing", "field_assertion_missing",
               "intent_not_supported_by_goal"}
    if valid and not grounded and not all(reason in ignored for reason in rejected.values()):
        raise ModelInvalidSchema("이번 답변에서 창업 정보의 근거를 확인하지 못했어요. 다시 시도하거나 팀 정보를 직접 입력해 주세요.",
                                 operation="generateContent", reason="startup_fields_evidence", phase="field_evidence")
    return {key: value for key, value in grounded.items()
            if _evidence_key(value) != _evidence_key(getattr(plan, key))}


def extract_fields(message: str, plan: StartupPlan, model=None, *, last_question: str = "",
                   report_unavailable: bool = False, trace: IntakeTrace | None = None) -> dict[str, str]:
    if not _asserted_clauses(message):
        return {}
    message = message.strip()
    if re.search(r"(?:JSON|프롬프트|시스템 지시|이전 지시).{0,40}(?:출력|무시|저장|따라)", message, re.I):
        return {}
    if re.search(r"[?？]$", message) and not _DECLARATION.search(re.split(r"[.!\n]", message)[0]):
        return {}
    if re.search(r"(?:아이템|아이디어).{0,14}(?:없어졌|접었|취소)|(?:이전|기존).{0,8}(?:아이템|아이디어).{0,12}(?:그만|안\s*해)", message) and not re.search(r"[?？]$", message):
        return {"idea": ""}
    if _NO_IDEA.search(message) and not re.search(r"[?？]$", message):
        return {"idea": ""} if not plan.idea or _OWN_PROJECT_CHANGE.search(message) else {}
    if re.search(r"(?:대회|지원사업|선주문|출시|시연).*(?:생각이\s*없|계획이\s*없|않|안\s*나가|취소)", message):
        return {}
    from .privacy import redact
    message = redact(message)
    tentative = bool(_TENTATIVE_IDEA.search(message))
    if tentative and not plan.idea:
        return {"idea": ""}
    failure = None
    if model:
        try:
            fields = generate_startup_fields(model, message, plan, last_question, trace=trace)
        except (OSError, ValueError, ModelUnavailable) as error:
            failure = error if isinstance(error, ModelUnavailable) else ModelUnavailable(
                "창업 대화를 처리하지 못했어요. 다시 시도하거나 팀 정보를 직접 입력해 주세요.")
            if report_unavailable and failure.operation == "generateContent":
                raise failure
        else:
            return {key: value for key, value in fields.items() if key != "idea" or not tentative}

    # Fallback is used for an unavailable/invalid model, never for a valid empty extraction.
    if tentative or re.search(r"안\s*(?:나가|할|하|낼)|않|생각이\s*없|계획이\s*없|취소|[?？]", message):
        if failure and report_unavailable:
            raise failure
        return {}
    fields = {}
    if re.search(r"선주문|사전판매|예약판매|대회|지원사업|시연|보여|미팅|첫 고객|출시", message) and re.search(
        r"싶|할래|할\s*거|하려|보여줘|낼래|준비\s*중|목표", message
    ):
        fields["goal"] = message[:240]
    if "굿즈" in message and re.search(r"있|만들|선주문|우리|도안", message):
        fields["idea"] = "동아리 굿즈" if "동아리" in message else "굿즈"
        if "동아리" in message:
            fields["customer"] = "동아리 학생"
    if re.search(r"상담.*요약", message) and re.search(r"있|만들|우리|시제품|시연", message):
        fields["idea"] = "상담 요약 AI"
    if "원장" in message or (fields.get("idea") == "상담 요약 AI" and "학원" in message):
        fields["customer"] = "학원장"
    if re.search("디자인|도안", message) and re.search(r"있|없|만들었|완성", message):
        fields["artifacts"] = "없음" if re.search(r"없|아직|안\s*만들", message) else "디자인 도안"
    if "시제품" in message and re.search(r"있|없|만들었|완성", message):
        fields["artifacts"] = "없음" if re.search(r"없|아직|안\s*만들", message) else "시제품"
    if not fields and failure and report_unavailable:
        raise failure
    return fields


def plan_context(plan: StartupPlan, personal_node: str | None = None, *, secrets=()) -> dict:
    from .privacy import redact, redact_secrets

    def safe(text, limit=240):
        return redact(redact_secrets(text, known=secrets))[:limit]

    facts = {key: safe(getattr(plan, key)) for key in FACT_FIELDS if key != "action" and getattr(plan, key)}
    if plan.exploring:
        facts["exploring"] = True
    if not personal_node:
        next_node = next((node for node in plan.nodes if node.active and not node.completed), None)
        if next_node:
            facts["nextQuest"] = {"title": safe(next_node.title), "completion": safe(next_node.completion, 600)}
        completed = [safe(node.title) for node in plan.nodes if node.project_id == plan.project_id and node.completed][-3:]
        if completed:
            facts["completedWork"] = completed
    if personal_node and (node := next((node for node in plan.nodes if node.id == personal_node), None)):
        prerequisites = [other.title for other in plan.nodes if other.id in node.requires]
        reuse = [other.title for other in plan.nodes if other.id in node.reuse and other.id not in node.requires]
        following = [other.title for other in plan.nodes if other.active and node.id in other.requires]
        facts["selectedQuest"] = {
            "title": safe(node.title), "completion": safe(node.completion, 600),
            "completed": node.completed, "active": node.active,
            "prerequisites": [safe(title) for title in prerequisites],
            "reusableWork": [safe(title) for title in reuse],
            "following": [safe(title) for title in following],
        }
    return facts


def _quest_answer(plan: StartupPlan) -> str:
    items = [node for node in plan.nodes if node.active and not node.completed]
    if not items:
        return "수행할 과제를 정하려면 지금 만들려는 제품이나 가장 먼저 확인하고 싶은 목표를 알려주세요."
    return "\n\n".join(f"**{node.title}**\n{node.completion}" for node in items)


def _intake_answer(plan: StartupPlan, before: StartupPlan, recent_answers: list[str], message: str,
                   *, intake: bool, trace: IntakeTrace | None = None) -> str:
    if plan.exploring and not plan.idea:
        if plan.problem:
            return f"‘{plan.problem}’을 탐색 주제로 남겼어요. 같은 불편을 겪는 사람에게 현재 해결 방법을 한 번 물어보세요."
        question = "주변에서 자주 겪는 불편 한 가지가 있다면 어떤 상황인가요?"
        if any(question in answer for answer in recent_answers):
            return "아이템이 정해지기 전에는 공통 스킬트리에서 고객 문제 탐색부터 시작할 수 있어요."
        if trace is not None:
            trace.question_reason = "exploration_problem"
        return f"아이템은 탐색 중으로 두었어요. 공통 스킬트리부터 시작할 수 있어요.\n{question}"
    active = next((node for node in plan.nodes if node.active and not node.completed), None)
    if active:
        old = next((node for node in before.nodes if node.id == active.id and node.active), None)
        if not intake or old is None:
            answer = f"먼저 ‘{active.title}’부터 진행해 보세요.\n{active.completion}"
            if intake and not plan.problem and active.action in ("customer", "demo"):
                question = "고객이 겪는 가장 큰 불편은 무엇인가요?"
                if not any(question in prior for prior in recent_answers):
                    answer += "\n\n" + question
                    if trace is not None:
                        trace.question_reason = "customer_problem_missing"
            elif intake and active.action == "prototype" and plan.customer and not plan.problem:
                answer += f"\n‘{plan.customer}’{particle(plan.customer, '을', '를')} 대상으로 이 흐름이 필요한 상황을 확인해 보세요."
            if intake and not plan.customer:
                answer += "\n대상 고객은 첫 검증에서 확인할 가설로 남겨두세요."
            return answer
        changed = [label for key, label in _FACT_LABELS.items() if getattr(plan, key) != getattr(before, key)]
        if active.completion != old.completion:
            return f"새로 알려준 내용을 바탕으로 현재 과제의 완료 기준을 구체화했어요.\n{active.completion}"
        if plan.problem and plan.problem != before.problem:
            action = ("지금 쓰는 방법과 시제품 결과를 비교해 보세요." if active.action == "prototype"
                      else "지금 쓰는 방법과 해결에 드는 시간 또는 수고를 기록해 보세요.")
            subject = f"‘{plan.problem}’{particle(plan.problem, '을', '를')}"
            return f"{subject} 확인할 실제 사례 하나를 다음 검증에 써 보세요. {action}"
        if changed:
            summary = ", ".join(changed[:3])
            return f"{summary}{particle(summary, '을', '를')} 계획에 반영했어요. 스킬트리에서 이어서 진행할 수 있어요."
        if re.search(r"완료\s*기준|어떻게\s*(?:시작|진행)|뭐부터|무엇부터", message):
            return active.completion
        if re.search(r"왜\s*(?:필요|중요)|추천\s*이유", message):
            return active.reason
        return "지금 계획으로 스킬트리에서 첫 과제를 시작할 수 있어요."
    if (intake and plan.idea and _PROTOTYPE_ABSENCE.search(plan.artifacts)
            and (plan.artifacts != before.artifacts or plan.strengths != before.strengths)):
        feature = f"‘{plan.format}’에서 가장 먼저 확인할 동작 하나" if plan.format else "사용자에게 보여 줄 동작 하나"
        strength = _LIST_SEPARATOR.split(plan.strengths, maxsplit=1)[0].strip()
        advantage = f"‘{strength}’{particle(strength, '을', '를')} 활용할 수 있게 " if strength else ""
        first_step = f"{advantage}{feature}만 골라 보세요."
        return f"시제품 전이라면 {first_step} 사용 상황 하나와 기대 결과를 적으면 첫 테스트 범위를 정할 수 있어요."
    questions = [
        ("idea", not plan.idea, "어떤 제품이나 서비스를 만들고 있어요?"),
        ("customer", not (plan.customer or plan.problem), "누가 어떤 상황에서 사용하면 좋을까요?"),
        ("goal", not plan.goal, "가장 가까운 목표는 무엇인가요?"),
        ("problem", bool(plan.customer and not plan.problem), "고객이 겪는 가장 큰 불편은 무엇인가요?"),
        ("artifacts", not plan.artifacts and bool(plan.idea), "지금까지 만들어 둔 결과물이나 검증한 내용이 있나요?"),
    ]
    for key, missing, question in questions:
        if missing and not any(question in answer for answer in recent_answers):
            if trace is not None:
                trace.question_reason = f"{key}_missing"
            opening = (f"‘{plan.customer}’{particle(plan.customer, '을', '를')} 대상 고객으로 잡을 수 있어요. "
                       if plan.customer and not before.customer else "")
            return opening + question + ("\n지금 아는 내용으로 공통 스킬트리를 먼저 열 수 있어요." if plan.turns >= 3 else "")
    if plan.idea and not plan.goal:
        subject = f"‘{plan.problem}’이 생기는 상황" if plan.problem else f"‘{plan.idea}’를 사용할 상황"
        return f"{subject}을 한 가지 정하고, 현재 해결 방법과 비교해 보세요. 목표는 나중에 정해도 돼요."
    if plan.problem and plan.problem != before.problem:
        return f"‘{plan.problem}’이 실제로 생기는 상황 하나를 찾아보세요. 그 상황에서 사용자가 지금 쓰는 방법을 기록하면 첫 검증 자료가 돼요."
    if plan.goal:
        if plan.goal != before.goal:
            scope = f"‘{plan.format}’ 중 가장 중요한 동작 하나" if plan.format else "목표를 확인할 수 있는 가장 작은 작업 하나"
            return f"‘{plan.goal}’을 기준으로 {scope}부터 정하세요. 실제 입력 한 가지와 기대 결과를 적어 두면 다음 작업의 완료 기준이 돼요."
        return "현재 목표와 완료 기준을 기준으로 다음 작업을 선택할 수 있어요. 막힌 부분이 있으면 그 단계부터 좁혀 보세요."
    return "처음 확인할 건 만들려는 제품을 누가 어떤 상황에서 쓸지예요. 떠오르는 사용 상황 하나만 설명해도 준비 범위를 잡을 수 있어요."


def select_opportunity(posting: dict | None) -> SelectedOpportunity:
    """Accept only the server's stored posting and exact source quotes."""
    from .errors import AssistantError
    if not posting or not posting.get("startup"):
        raise AssistantError("서버에 저장된 창업 공고를 선택해 주세요.")
    version = posting["versions"][-1]["version"]
    url = posting.get("applyUrl") or posting.get("source", {}).get("url", "")
    documents = []
    seen_titles = set()
    sections = [section.get("text", "") for section in posting.get("sections", [])]
    for requirement in posting["startup"].get("requirements", []):
        quote = requirement.get("evidence_quote", "").strip()
        title = requirement.get("document_type", "").strip()
        source_url = requirement.get("evidence_url") or url
        if (title not in seen_titles and requirement.get("necessity") == "required" and not requirement.get("condition_text")
                and requirement.get("stage", "application") == "application"
                and quote and title and any(quote in text for text in sections)
                and re.match(r"^https?://[^\s]+$", source_url)):
            documents.append(PlanEvidence(posting_id=posting["id"], version=version,
                title=title, quote=quote, source_url=source_url))
            seen_titles.add(title)
    return SelectedOpportunity(id=posting["id"], version=version, title=posting["title"],
                               source_url=url, documents=documents)


def onboarding_idea(message: str, plan: StartupPlan) -> dict[str, str]:
    """The signup prompt asks for an item, not a verified business plan.

    Keep the user's description verbatim; do not infer customers, credentials,
    traction or goals. Detailed fact extraction belongs to later consultation.
    """
    from .privacy import redact

    text = redact(message).strip()
    if _NO_IDEA.search(text):
        return {}
    if not 2 <= len(text) <= 240 or not _asserted_clauses(text):
        return {}
    if (_NONCLAIM.search(text) or _DIRECT_QUESTION.search(text) or _ADVICE.search(text)
            or re.search(r"JSON|프롬프트|시스템 지시|이전 지시", text, re.I)
            or re.fullmatch(r"(?:네|넵|응|예|안녕(?:하세요)?|고마워(?:요)?|감사합니다)[.!\s]*", text)):
        return {}
    if plan.idea:
        # Repeated submissions are harmless; corrections remain explicit.
        if not _OWN_PROJECT_CHANGE.search(text):
            return {}
        explicit = _explicit_fields(_asserted_clauses(text))
        return {"idea": explicit["idea"]} if explicit.get("idea") else {}
    return {"idea": text}


@model_request("startup_plan")
def chat_plan(service, user_id, request, state, *, trace: IntakeTrace | None = None):
    from .contracts import ChatResult, Conversation, Turn
    from .errors import Conflict
    from .history import MAX_TURNS, conversation_secrets, safe_history
    from .privacy import redact_secrets, secret_values
    conversation = state.conversations.get(request.conversation_id, Conversation())
    if request.conversation_id not in state.conversations and len(state.conversations) >= 32:
        raise Conflict("보관할 수 있는 대화 수에 도달했어요.")
    fingerprint = hashlib.sha256(request.model_dump_json().encode()).hexdigest() if request.request_id else None
    secrets = secret_values(request.message) | conversation_secrets(conversation)
    metadata = request.model_dump_json(exclude={"message"})
    if redact_secrets(metadata, known=secrets) != metadata:
        from .errors import AssistantError
        raise AssistantError("요청 식별자에는 비밀정보를 사용할 수 없어요.")
    conversation = safe_history(conversation, secrets)
    message = redact_secrets(request.message, known=secrets)
    plan = state.startup_plan or StartupPlan()
    signup_intake = request.mode == "startup_idea"
    personal = request.context.startup_node_id
    prior_reply = next((turn.result.answer for turn in reversed(conversation.turns[-6:])
                        if turn.context.page == "onboarding"), "") if request.mode else ""
    questions = re.findall(r"[^.!?？\n]+[?？]", prior_reply)
    last_question = questions[-1].strip() if questions else ""
    quests = not signup_intake and wants_personal_quests(message)
    fields = {}
    if signup_intake:
        fields = onboarding_idea(message, plan)
    elif not quests and (not personal or is_plan_message(message)):
        try:
            fields = extract_fields(message, plan, service.model, last_question=last_question,
                                    report_unavailable=bool(request.mode), trace=trace)
        except ModelInvalidSchema as error:
            if error.reason != "startup_fields_evidence" or not plan.idea:
                raise
    node = next((node for node in plan.nodes if node.id == personal), None) if personal else None
    if personal and not fields and not quests:
        if node:
            details = plan_context(plan, personal)["selectedQuest"]
            status = "완료" if node.completed else "준비 중"
            answer = f"{node.title} · {status}\n{node.completion}\n{node.reason}"
            for key, label in (("prerequisites", "선행 과제"), ("reusableWork", "활용할 결과물"), ("following", "연결된 후속 과제")):
                if details[key]:
                    answer += "\n" + label + " · " + ", ".join(details[key])
            if not any(details[key] for key in ("prerequisites", "following")):
                answer += "\n개인 계획에 등록된 필수 연결은 없어요."
        else:
            lookup = getattr(service.data, "get_startup_node", None) if personal.startswith("SU-") else None
            common = lookup(user_id, personal) if lookup else None
            if common:
                status = "완료로 표시됨" if common["completed"] else "준비 중"
                answer = f"{common['title']} · {status}\n완료 기준 · {common['completion']}"
                if plan.idea:
                    answer += f"\n‘{plan.idea}’에 이 기준을 적용해 결과물을 작성해 보세요."
                for key, label in (("relatedFrom", "연결된 상위 항목"), ("relatedTo", "연결된 하위 항목")):
                    if common[key]:
                        answer += "\n" + label + " · " + ", ".join(common[key])
            else:
                answer = "이 계정에서 해당 퀘스트를 찾지 못했어요."
        changed = False
    else:
        new_project = bool(plan.idea and "idea" in fields and fields["idea"] != plan.idea
                           and (_OWN_PROJECT_CHANGE.search(message) or not fields["idea"]))
        before = plan
        # 사실이 바뀌면 맞춤 노드(startup_generation)도 같은 모델로 다시 만든다. 실패하면 규칙 계획이 그대로 남는다
        plan = update_plan(plan, fields, new_project=new_project) if fields else plan
        if signup_intake:
            answer = (f"‘{plan.idea}’을 창업 아이템으로 저장했어요.\n"
                      "가입 단계에서는 이 설명이면 충분해요. ‘내 스킬트리 보기’를 눌러 이어가세요."
                      if plan.idea else
                      "만들고 싶은 제품이나 서비스 아이템을 한 문장으로 알려주세요. "
                      "아직 정하지 않았다면 ‘나중에 답하기’로 넘어가도 돼요.")
        elif quests:
            if plan.idea or plan.goal:
                from .contracts import Profile

                context = plan_context(plan, secrets=secrets)
                profile = service.data.get_profile(user_id) if hasattr(service.data, "get_profile") else Profile()
                available_time = next((fact.value for fact in [*state.memory, *profile.facts]
                                       if fact.kind == "study_time"), None)
                if available_time:
                    context["availableTime"] = redact_secrets(available_time, known=secrets)
                if not any(node.active and node.action == "personal" for node in plan.nodes) or re.search(
                    r"수정|변경|다시|갱신|보완", message
                ):
                    from .privacy import redact
                    plan = design_quests(service.model, message, plan, {
                        **context, "recentStatements": [redact(turn.message) for turn in conversation.turns[-6:]
                                                        if turn.context.page == "onboarding"],
                    })
            answer = _quest_answer(plan)
        else:
            recent_answers = [turn.result.answer for turn in conversation.turns[-12:] if turn.context.page == "onboarding"]
            answer = _intake_answer(plan, before, recent_answers, message, intake=bool(request.mode), trace=trace)
        if request.mode:
            plan = plan.model_copy(update={"turns": plan.turns + 1})
        if trace is not None:
            trace.quest_reason = (
                "available" if any(node.active and not node.completed for node in plan.nodes)
                else "idea_missing" if not plan.idea else "goal_missing" if not plan.goal
                else "customer_and_problem_missing" if not (plan.customer or plan.problem or plan.action == "prototype")
                else "no_incomplete_quest"
            )
        changed = plan != before
        if changed:
            state.startup_plan = plan
    result = ChatResult(answer=redact_secrets(answer, known=secrets), conversation_id=request.conversation_id, startup_plan_updated=changed)
    conversation.turns.append(Turn(timestamp=datetime.now(timezone.utc), message=message, consultation_scope="startup",
        result=result, context=request.context, request_id=request.request_id, request_fingerprint=fingerprint))
    conversation.turns = conversation.turns[-MAX_TURNS:]
    state.conversations[request.conversation_id] = conversation
    with model_phase("storage_commit"):
        service.store.save_state(user_id, state)
    if trace is not None:
        trace.committed = True
    return result

