"""개인 진로 비서를 실제 서비스 자료에 연결한다.

- 학생 정보: 계정에 저장된 프로필(User.state.profile)에서 학과·학년·학적·목표·완료한 노드만 꺼낸다.
  아이디·입학년도·지역·출생연도·점수는 넘기지 않는다. 시연 계정은 브라우저가 보낸 시연 프로필을 쓴다.
- 공고: 공고 DB(Posting)의 웹 공고 형식을 비서 형식으로 바꾼다. 마감일이 확인되지 않은 공고는 판정할 수 없어 뺀다.
- 스킬트리: 웹과 같은 career/web_catalog.json.
- 저장: 로그인 계정은 Postgres(assistant_states·assistant_originals), 시연 계정은 서버 메모리(최근 사용자만, 재시작 시 삭제).
"""
import json
import re
import sqlite3
import time
from collections import OrderedDict
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Integer, JSON, LargeBinary, String, delete, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column

from .contracts import Condition, DocumentRecord, Draft, Fact, Opportunity, Profile, UserState
from .errors import Conflict, NotFound, StorageUnavailable
from .repository import MAX_DOCUMENTS
from .skill_context import CatalogSkillData

KST = timezone(timedelta(hours=9))
CATALOG = json.loads((Path(__file__).resolve().parent.parent / "career/web_catalog.json").read_text(encoding="utf-8"))
_EVIDENCE_FILE = Path(__file__).resolve().parent.parent / "career/evidence.json"
DEPT = {d["id"]: d["name"] for d in CATALOG["departments"]}
FIELD_DEPTS: dict[str, list[str]] = {}
for _d in CATALOG["departments"]:
    FIELD_DEPTS.setdefault(_d.get("field", ""), []).append(_d["name"])
JOB = {j["id"]: j["name"] for j in CATALOG["jobs"]}
SKILL = {s["id"]: s["name"] for s in CATALOG["skills"]}
STAGE = {"pre": "예비창업자", "1": "창업 1년 미만", "3": "창업 3년 미만", "7": "창업 7년 미만", "10": "창업 10년 미만"}
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
URL = re.compile(r"^https?://[^\s]+$")
# 이번 요청에서 웹 규칙 엔진이 이 학생에게 고른 공고 ID(직무·역량·전공 기준). 있으면 비서는 이 안에서만 공고를 고른다
FOCUS: ContextVar[tuple[str, ...] | None] = ContextVar("assistant_focus", default=None)


@lru_cache(maxsize=1)
def _career_evidence():
    return json.loads(_EVIDENCE_FILE.read_text(encoding="utf-8")) if _EVIDENCE_FILE.is_file() else {}


def _fact_id(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", text)[:80]


def profile_facts(p: dict | None) -> Profile:
    """Convert profile entries and self-reported skill progress for the assistant."""
    if not isinstance(p, dict) or not p:
        return Profile()
    facts: list[Fact] = []

    def add(fid: str, kind: str, value: Any, source: str = "system") -> None:
        text = str(value or "").strip()[:240]
        if text:
            facts.append(Fact(id=_fact_id(fid), kind=kind, value=text, source=source))

    department = p.get("departmentId")
    add("profile-department", "department", DEPT.get(department) if isinstance(department, str) else None)
    if type(p.get("grade")) is int and 1 <= p["grade"] <= 9:
        add("profile-grade", "grade", p["grade"])
    if p.get("status") in ("재학", "휴학", "졸업예정"):
        add("profile-status", "status", p["status"])
    job_id = p.get("jobId")
    job = JOB.get(job_id) if isinstance(job_id, str) else None
    startup = p.get("startup")
    stage = STAGE.get(str(startup.get("stage", ""))) if isinstance(startup, dict) else None
    if p.get("careerInterest") == "startup":
        add("profile-startup-stage", "startup_stage", stage)
        add("profile-goal", "goal", " · ".join(x for x in ("창업", stage, job) if x))
    else:
        add("profile-goal", "goal", f"취업 · {job}" if job else "취업")
    interests = p.get("interests")
    for jid in interests if isinstance(interests, list) else []:
        if isinstance(jid, str) and jid in JOB:
            add(f"profile-interest-{jid}", "interest", JOB[jid])
    skills = p.get("skills")
    for sid, state in skills.items() if isinstance(skills, dict) else []:
        if state in ("self", "verified") and sid in SKILL:
            add(f"profile-skill-{sid}", "skill", SKILL[sid], "system" if state == "verified" else "user_claim")
    weekly = p.get("weeklyHours")
    if type(weekly) is int and 1 <= weekly <= 20:
        add("profile-study-time", "study_time", f"주 {weekly}시간")
    return Profile(facts=facts[:60])


def _condition(c: dict) -> Condition:
    label = str(c.get("label") or "").strip() or "조건"
    if len(label) > 240:
        label = label[:225] + "… (전체 조건은 원문 확인)"
    key = c.get("key")
    if key == "status" and c.get("status"):
        return Condition(kind="status", label=label, values=c["status"][:20])
    if key == "grade" and c.get("grades"):
        return Condition(kind="grade", label=label, values=[str(g) for g in c["grades"]][:20])
    if key in {"major", "department"} and c.get("scope") != "posting" and not c.get("related"):
        names = [n for f in c.get("majors", []) for n in FIELD_DEPTS.get(f, [])]
        names.extend(DEPT[d] for d in c.get("departmentIds", []) if d in DEPT)
        if 0 < len(names) <= 20:
            return Condition(kind="department", label=label, values=names)
    if key == "skill" and c.get("skill") in SKILL and not c.get("min"):
        return Condition(kind="skill", label=label, values=[SKILL[c["skill"]]])
    if key == "startup" and c.get("stages"):
        return Condition(kind="startup_stage", label=label, values=c["stages"])
    return Condition(kind="other", label=label)


def _startup_target(conditions):
    # Only an unambiguous applicant clause can establish a stage without structured metadata.
    targets = [c.label.split(":", 1)[-1].strip() for c in conditions if
               re.match(r"(?:신청|지원)\s*(?:대상|자격)\s*:", c.label) or
               c.kind == "other" and ":" not in c.label and re.search(r"전용|만\s*(?:지원|신청|참여)\s*가능", c.label)]
    if len(targets) != 1:
        return
    target = targets[0]
    if re.search(r"또는|혹은|및|포함|우대|제외|예외|아닌|않은|[()/,]", target):
        return
    target = re.sub(r"(?:만\s*)?(?:신청|지원|참여)\s*가능[.。]?$", "", target).strip()
    if re.fullmatch(r"예비\s*창업자(?:만|\s*전용)?", target):
        values = ["예비창업자"]
    elif re.fullmatch(r"초기\s*창업(?:자|기업)(?:만|\s*전용)?", target):
        values = ["초기창업자"]
    elif "예비" not in target and re.fullmatch(
        r".{0,100}(?:창업기업|기창업자|등록\s*사업자|법인사업자|사업자\s*등록을\s*완료한\s*기업)(?:만|\s*전용)?", target
    ):
        values = ["기창업자"]
    else:
        return
    conditions.append(Condition(kind="startup_stage", label="신청대상에 명시된 창업 단계 · " + values[0], values=values))


def to_opportunity(o: dict) -> Opportunity | None:
    try:
        if not ID.match(str(o.get("id", ""))):
            return None
        v = (o.get("versions") or [{}])[-1]
        if o.get("deadlineStatus") == "unknown" or not v.get("deadline"):
            return None
        def stamp(value):
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=KST)
        deadline = stamp(v["deadline"])
        opens = stamp(o["opensAt"]) if o.get("opensAt") else None
        date_only = o.get("deadlineStatus") == "date_only" or len(str(v["deadline"])) == 10
        if date_only:
            deadline = deadline.astimezone(KST).replace(hour=23, minute=59, second=59, microsecond=999999)
        body = "\n".join(f"{s.get('title', '')}: {s.get('text', '')}" for s in o.get("sections") or [])
        url = (o.get("source") or {}).get("url") or o.get("applyUrl") or ""
        startup = o.get("startup") or {}
        if startup and date_only:
            # Older published copies retained the application period in the original body.
            from ..startup_extract import application_period
            end_day = str(v["deadline"])[:10]
            original_body = next((section.get("text", "") for section in o.get("sections") or []
                                  if section.get("id") == "startup-body"), "")
            if original_body:
                _, original_open, original_end, _ = application_period(original_body, int(end_day[:4]))
                if original_end and original_end[:10] == end_day:
                    if "T" in original_end:
                        deadline, date_only = stamp(original_end), False
                    if original_open and (opens is None or original_open[:10] == opens.date().isoformat()):
                        opens = stamp(original_open)
        required = o.get("required") or []
        if startup.get("eligibility") and not any(c.get("key") == "startup" for c in required):
            from ..startup_catalog import eligibility_conditions
            required = [*required, *(c for c in eligibility_conditions(startup["eligibility"]) if c not in required)]
        conditions = [_condition(c) for c in required[:30]]
        if startup and len(conditions) < 30 and not any(c.kind == "startup_stage" for c in conditions):
            _startup_target(conditions)
        warnings = list(startup.get("reviewNotes") or [])
        conditional_documents = dict.fromkeys(
            r["document_type"] for r in startup.get("requirements", [])
            if r.get("stage") == "application" and r.get("necessity") == "conditional" and r.get("document_type")
        )
        if conditional_documents:
            warnings.append("해당 시 제출 · " + ", ".join(conditional_documents) + " (제출 조건은 원문 확인)")
        if len(required) > 30:
            warnings.append("나머지 세부 지원 조건은 원문에서 확인해 주세요.")
        return Opportunity(
            id=o["id"],
            type="startup" if o.get("type") == "창업지원" else "employment",
            title=str(o.get("title") or o["id"])[:240],
            organization=(str(o.get("org") or "").strip() or "기관 미상")[:240],
            description=(body.strip() or str(o.get("title") or o["id"]))[:2000],
            deadline=deadline,
            opens_at=opens, date_only=date_only,
            closed=startup.get("status") == "closed", warnings=warnings,
            conditions=conditions,
            documents=[str(x)[:240] for x in (o.get("documents") or []) if str(x).strip()][:30],
            preferences=list(dict.fromkeys(SKILL[sid] for sid in (o.get("preferred") or [])
                                           if isinstance(sid, str) and sid in SKILL))[:20],
            mock=bool(o.get("isVirtual")),
            source_url=url if URL.match(url) and len(url) <= 2000 else None,
            version=v["version"] if isinstance(v.get("version"), int) and v["version"] >= 1 else None,
        )
    except (ValidationError, ValueError, TypeError, KeyError, AttributeError):
        return None


class ServiceCareerData:
    def __init__(self, career_session: Callable, Posting, profile_of: Callable[[str], dict | None], ttl: float = 300):
        self.career_session, self.Posting, self.profile_of, self.ttl = career_session, Posting, profile_of, ttl
        self.skills = CatalogSkillData(CATALOG)
        self._cache = (None, {})
        self._lock = Lock()
        self._startup_nodes = (None, {}, {})
        self._startup_lock = Lock()

    def public_postings(self) -> list[dict]:
        with self.career_session() as db:
            rows = [row for row in db.scalars(select(self.Posting.data)).all() if row]
        from ..startup_catalog import catalog
        from ..startup_db import DEFAULT_DB, connect
        if Path(DEFAULT_DB).is_file():
            with connect(DEFAULT_DB, readonly=True) as db:
                # At equal version/fetch time current_postings keeps the first record.
                rows = catalog(db)["opportunities"] + rows
        from ..career.opportunity_search import current_postings
        return current_postings(rows)

    def get_profile(self, user_id: str) -> Profile:
        return profile_facts(self.profile_of(user_id))

    def _all(self) -> dict[str, Opportunity]:
        with self._lock:
            cached, items = self._cache
            search = getattr(self, "search", None)
            version = search.version() if search and search.version else None
            stale = cached != version if version is not None else not cached or time.monotonic() - cached > self.ttl
            if stale:
                rows = self._posting_rows().values()
                items = {o.id: o for o in (to_opportunity(r) for r in rows if r) if o}
                self._cache = (version if version is not None else time.monotonic(), items)
            return items

    def get_opportunity(self, opportunity_id: str) -> Opportunity | None:
        row = self._posting_rows().get(opportunity_id)
        return to_opportunity(row) if row else None

    def _posting_rows(self):
        if search := getattr(self, "search", None):
            return search.refresh()[1]
        return {row["id"]: row for row in self.public_postings()}

    def get_startup_posting(self, opportunity_id: str) -> dict | None:
        if getattr(self, "search", None):
            row = self._posting_rows().get(opportunity_id)
            if row and row.get("startup"):
                return row
        with self.career_session() as db:
            row = db.get(self.Posting, opportunity_id)
            if row and row.data and row.data.get("startup"):
                return row.data
        # The public startup catalog has its own database and publish path.
        # Read the same source as GET /api/startup/catalog when no career copy exists.
        from ..startup_catalog import catalog
        from ..startup_db import DEFAULT_DB, connect
        if Path(DEFAULT_DB).is_file():
            with connect(DEFAULT_DB, readonly=True) as db:
                return next((item for item in catalog(db)["opportunities"] if item["id"] == opportunity_id), None)
        return None

    def get_startup_node(self, user_id: str, node_id: str) -> dict | None:
        from ..startup_db import DEFAULT_DB, connect
        from ..startup_nodes import load_graph
        try:
            path = Path(DEFAULT_DB)
            version = path, path.stat().st_mtime_ns
            with self._startup_lock:
                cached, nodes, edges = self._startup_nodes
                if version != cached:
                    with connect(path, readonly=True) as db:
                        graph = load_graph(db)
                    nodes = {node["id"]: node for node in graph["nodes"] if node["kind"] in {"artifact", "preparation"}}
                    edges = [(edge["parent_id"], edge["child_id"]) for edge in graph["edges"]
                             if edge["parent_id"] in nodes and edge["child_id"] in nodes]
                    self._startup_nodes = version, nodes, edges
        except (OSError, sqlite3.DatabaseError):
            return None
        if not (node := nodes.get(node_id)):
            return None

        def title(item):
            return item["title"].replace("발표자료·피치덱 제작", "아이템 소개 발표자료 제작")

        profile = self.profile_of(user_id)
        value = profile.get("skills") if isinstance(profile, dict) else None
        skills = value if isinstance(value, dict) else {}
        state = skills.get(node_id, skills.get(node.get("related_skill_id")))
        return {
            "title": title(node), "completion": node["completion"], "completed": state in ("self", "verified"),
            "relatedFrom": list(dict.fromkeys(title(nodes[parent]) for parent, child in edges if child == node_id)),
            "relatedTo": list(dict.fromkeys(title(nodes[child]) for parent, child in edges if parent == node_id)),
        }

    def list_opportunities(self) -> list[Opportunity]:
        focus = FOCUS.get()
        if focus is not None:
            rows = self._posting_rows()
            return [item for pid in dict.fromkeys(focus) if pid in rows and (item := to_opportunity(rows[pid]))]
        return [item.model_copy(deep=True) for item in self._all().values()]

    def focused_ids(self):
        return FOCUS.get()

    def get_skill_node(self, job_id, skill_id):
        return self.skills.get_skill_node(job_id, skill_id)

    def get_skill_tree(self, job_id):
        return self.skills.get_skill_tree(job_id)

    def opportunity_topics(self, departments: list[str]) -> list[str]:
        department_ids = {key for key, name in DEPT.items() if name in departments}
        evidence = _career_evidence().get("departments", {})
        return [*(term for name in departments for term in evidence.get(name, ())),
                *(job["name"] for job in CATALOG["jobs"] if department_ids.intersection(job.get("departments", ())))]

    def get_program_node(self, user_id: str, node_id: str) -> dict | None:
        from .privacy import catalog_text

        skill = next((item for item in CATALOG["skills"] if item["id"] == node_id and item.get("officialUrl")), None)
        if not skill or not node_id.startswith("ACT-") or not _EVIDENCE_FILE.is_file():
            return None
        record = next((row for row in _career_evidence().get("activities", ())
                       if row.get("id") == node_id.removeprefix("ACT-")
                       and row.get("source_url") == skill["officialUrl"]), None)
        if not record:
            return None
        return {
            "id": node_id, "title": catalog_text(skill["name"]), "kind": catalog_text(record["kind"]),
            "description": catalog_text(record.get("evidence_summary") or ""),
            "audience": catalog_text(record.get("audience") or ""),
            "requirements": catalog_text(record.get("prereq_text") or ""),
            "outcome": catalog_text(record.get("outcome") or ""),
            "sourceUrl": skill["officialUrl"], "deadlineDate": record.get("closes_on"),
            "completion": self.skill_completion(user_id).get(node_id, "unrecorded"),
            "graphRelationships": "unverified",
        }

    def skill_completion(self, user_id: str) -> dict[str, str]:
        profile = self.profile_of(user_id) or {}
        skills = profile.get("skills")
        if not isinstance(skills, dict):
            return {}
        return {key: ("verified" if value == "verified" else "self_reported")
                for key, value in skills.items() if key in SKILL and value in ("self", "verified")}

    def list_career_roles(self):
        return self.skills.list_career_roles()


class _DocumentMixin:
    """문서 메서드는 get_state·save_state 위에서 같은 규칙으로 동작한다."""

    def get_document(self, user_id: str, document_id: str) -> DocumentRecord:
        record = self.get_state(user_id).documents.get(document_id)
        if not record:
            raise NotFound("문서를 찾을 수 없어요.")
        return record

    def save_draft(self, user_id: str, document_id: str, draft: Draft) -> None:
        state = self.get_state(user_id)
        document = state.documents.get(document_id)
        if not document:
            raise NotFound("문서를 찾을 수 없어요.")
        if (document.draft.revision if document.draft else 0) + 1 != draft.revision:
            raise Conflict("문서 초안이 변경됐어요. 새로 조회한 뒤 다시 시도해 주세요.")
        document.draft = draft
        self.save_state(user_id, state)

    def clear_conversation(self, user_id: str, conversation_id: str) -> None:
        state = self.get_state(user_id)
        if state.conversations.pop(conversation_id, None) is not None:
            self.save_state(user_id, state)


def make_pg_store(Base, SessionLocal):
    class AssistantStateRow(Base):
        __tablename__ = "assistant_states"
        user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
        revision: Mapped[int] = mapped_column(Integer)
        data: Mapped[dict] = mapped_column(JSON)

    class AssistantOriginal(Base):
        __tablename__ = "assistant_originals"
        user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
        document_id: Mapped[str] = mapped_column(String(80), primary_key=True)
        content: Mapped[bytes] = mapped_column(LargeBinary)

    class PgAssistantStore(_DocumentMixin):
        """사용자 ID로 범위를 제한하고, 읽은 revision과 같을 때만 저장한다(낙관적 잠금)."""

        def get_state(self, user_id: str) -> UserState:
            try:
                with SessionLocal() as db:
                    row = db.get(AssistantStateRow, user_id)
                    if not row:
                        return UserState()
                    return UserState.model_validate({**row.data, "revision": row.revision})
            except (SQLAlchemyError, ValidationError):
                raise StorageUnavailable("저장된 데이터를 읽을 수 없어요.") from None

        @staticmethod
        def _write(db, user_id: str, state: UserState) -> None:
            data = json.loads(state.model_dump_json())
            if state.revision == 0:
                db.add(AssistantStateRow(user_id=user_id, revision=1, data=data))
                db.flush()
            else:
                done = db.execute(
                    update(AssistantStateRow)
                    .where(AssistantStateRow.user_id == user_id, AssistantStateRow.revision == state.revision)
                    .values(revision=state.revision + 1, data=data)
                ).rowcount
                if not done:
                    raise Conflict("다른 요청이 정보를 변경했어요. 최신 상태에서 다시 시도해 주세요.")

        def save_state(self, user_id: str, state: UserState) -> None:
            try:
                with SessionLocal() as db:
                    self._write(db, user_id, state)
                    db.commit()
            except IntegrityError:
                raise Conflict("다른 요청이 정보를 변경했어요. 최신 상태에서 다시 시도해 주세요.") from None
            except SQLAlchemyError:
                raise StorageUnavailable("대화 상태를 저장할 수 없어요.") from None

        def create_document(self, user_id: str, record: DocumentRecord, original: bytes) -> None:
            state = self.get_state(user_id)
            if record.id in state.documents or len(state.documents) >= MAX_DOCUMENTS:
                raise Conflict("이미 존재하는 문서이거나 최대 보관 문서 수에 도달했어요.")
            state.documents[record.id] = record
            try:
                with SessionLocal() as db:  # 원본과 문서 정보를 한 트랜잭션으로 저장
                    db.add(AssistantOriginal(user_id=user_id, document_id=record.id, content=original))
                    self._write(db, user_id, state)
                    db.commit()
            except IntegrityError:
                raise Conflict("이미 존재하는 문서예요.") from None
            except SQLAlchemyError:
                raise StorageUnavailable("문서를 저장할 수 없어요.") from None

        def get_original(self, user_id: str, document_id: str) -> bytes:
            self.get_document(user_id, document_id)
            with SessionLocal() as db:
                row = db.get(AssistantOriginal, (user_id, document_id))
            if not row:
                raise StorageUnavailable("문서 원본을 읽을 수 없어요.")
            return row.content

        def delete_user(self, db, user_id: str) -> None:
            """회원 탈퇴: 호출한 쪽의 트랜잭션에서 기억·대화·문서를 함께 지운다."""
            db.execute(delete(AssistantOriginal).where(AssistantOriginal.user_id == user_id))
            db.execute(delete(AssistantStateRow).where(AssistantStateRow.user_id == user_id))

    return PgAssistantStore()


class MemoryAssistantStore(_DocumentMixin):
    """시연 계정용. 최근 max_users명만 서버 메모리에 두고, 재시작하면 사라진다.
    업로드 원본은 사용자당 1건, 전체 max_bytes까지만 두고 넘으면 오래된 사용자부터 지운다."""

    def __init__(self, max_users: int = 300, max_bytes: int = 20 * 1024 * 1024, max_documents: int = 1):
        self.max_users, self.max_bytes, self.max_documents = max_users, max_bytes, max_documents
        self.states: OrderedDict[str, UserState] = OrderedDict()
        self.originals: dict[tuple[str, str], bytes] = {}
        self.total = 0  # originals에 든 바이트 합계
        self.lock = Lock()

    def get_state(self, user_id: str) -> UserState:
        with self.lock:
            state = self.states.get(user_id)
            result = state.model_copy(deep=True) if state else UserState()
            if result.startup_plan is None and user_id.startswith("demo:demo-seojun:"):
                from .startup_demo import seojun_plan
                result.startup_plan = seojun_plan()
            elif user_id.startswith("demo:demo-seojun:") and result.startup_plan.generation_status == "fixture":
                from .startup_demo import seojun_plan
                template = seojun_plan()
                if result.startup_plan.project_id == template.project_id:
                    links = {n.id: n for n in template.nodes}
                    for node in result.startup_plan.nodes:
                        if node.id in links:
                            node.reuse = list(links[node.id].reuse)
                            node.requires = list(links[node.id].requires)
            return result

    def _drop(self, user_id: str) -> None:
        self.states.pop(user_id, None)
        for key in [k for k in self.originals if k[0] == user_id]:
            self.total -= len(self.originals.pop(key))

    def _save_locked(self, user_id: str, state: UserState) -> None:
        current = self.states.get(user_id)
        if (current.revision if current else 0) != state.revision:
            raise Conflict("다른 요청이 정보를 변경했어요. 최신 상태에서 다시 시도해 주세요.")
        self.states[user_id] = state.model_copy(deep=True, update={"revision": state.revision + 1})
        self.states.move_to_end(user_id)
        while len(self.states) > self.max_users or (self.total > self.max_bytes and len(self.states) > 1):
            self._drop(next(iter(self.states)))

    def save_state(self, user_id: str, state: UserState) -> None:
        with self.lock:
            self._save_locked(user_id, state)

    def create_document(self, user_id: str, record: DocumentRecord, original: bytes) -> None:
        if len(original) > self.max_bytes:
            raise Conflict("시연 계정에서는 이 크기의 문서를 보관할 수 없어요.")
        with self.lock:  # 원본과 문서 정보를 같은 잠금 안에서 저장
            current = self.states.get(user_id)
            state = current.model_copy(deep=True) if current else UserState()
            if record.id in state.documents or len(state.documents) >= min(MAX_DOCUMENTS, self.max_documents):
                raise Conflict("시연 계정은 문서를 1건까지 보관해요. 로그인하면 더 올릴 수 있어요.")
            state.documents[record.id] = record
            self.originals[(user_id, record.id)] = original
            self.total += len(original)
            self._save_locked(user_id, state)

    def get_original(self, user_id: str, document_id: str) -> bytes:
        self.get_document(user_id, document_id)
        with self.lock:
            if (user_id, document_id) not in self.originals:
                raise StorageUnavailable("문서 원본을 읽을 수 없어요.")
            return self.originals[(user_id, document_id)]


class RoutingStore:
    """시연 사용자(demo:)는 메모리 저장소, 로그인 계정은 Postgres 저장소."""

    def __init__(self, accounts, demo: MemoryAssistantStore):
        self.accounts, self.demo = accounts, demo

    def _pick(self, user_id: str):
        return self.demo if user_id.startswith("demo:") else self.accounts

    def get_state(self, user_id: str) -> UserState:
        return self._pick(user_id).get_state(user_id)

    def save_state(self, user_id: str, state: UserState) -> None:
        self._pick(user_id).save_state(user_id, state)

    def create_document(self, user_id: str, record: DocumentRecord, original: bytes) -> None:
        self._pick(user_id).create_document(user_id, record, original)

    def get_document(self, user_id: str, document_id: str) -> DocumentRecord:
        return self._pick(user_id).get_document(user_id, document_id)

    def get_original(self, user_id: str, document_id: str) -> bytes:
        return self._pick(user_id).get_original(user_id, document_id)

    def save_draft(self, user_id: str, document_id: str, draft: Draft) -> None:
        self._pick(user_id).save_draft(user_id, document_id, draft)

    def clear_conversation(self, user_id: str, conversation_id: str) -> None:
        self._pick(user_id).clear_conversation(user_id, conversation_id)
