"""핸드폰·브라우저 푸시 알림(Web Push).

전화번호나 이메일을 받지 않는다. 학생이 '알림 켜기'를 누른 기기의 구독 정보(푸시 서비스 주소와 공개키)와
공고 판정에 쓰는 프로필 일부(학과·계열·학년·학적·목표 직무)만 저장한다.
수집기가 한 번 돌 때마다 기기별로 맞는 공고를 골라 한 통만 보낸다. 판정은 규칙이 하고 AI는 쓰지 않는다.
한 통에 담는 것: 마감이 바뀐 공고(정정) > 마감 임박 > 새 공고. 종류가 여러 개여도 가장 급한 것을 제목으로 묶는다.
"""
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, BigInteger, String, Text, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column

VAPID_PUBLIC = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE = os.environ.get("VAPID_PRIVATE_KEY", "")
# 푸시 서비스에 알리는 운영 주체. 메일 주소 대신 서비스 주소를 쓴다(개인 연락처를 싣지 않는다)
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "https://cuk-career-ai.vercel.app")
SITE = os.environ.get("PUBLIC_SITE_URL", "https://cuk-career-ai.vercel.app")
# 구독 주소는 브라우저가 준 푸시 서비스로만 보낸다(서버가 임의 주소로 요청하지 않게 한다)
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com", ".notify.windows.com")
DEMO_ID = re.compile(r"^demo-[a-z]{2,12}$")
PREVIEW_GAP = 10  # 같은 계정의 '지금 받아 보기'는 10초에 한 번
MAX_DEVICES = 5  # 계정당 기기 수
SOON = timedelta(hours=48)  # 마감 임박으로 알리는 범위

_previewed: dict[str, float] = {}


class Keys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class Subscription(BaseModel):
    model_config = ConfigDict(extra="ignore")
    endpoint: str = Field(min_length=20, max_length=1000)
    keys: Keys


class PushProfile(BaseModel):
    """공고 판정에 쓰는 값만. 아이디·입학년도·점수·거주지는 받지 않는다."""
    model_config = ConfigDict(extra="forbid")
    departmentId: str = Field(max_length=40)
    field: str = Field(max_length=20)
    grade: int = Field(ge=1, le=6)
    status: str = Field(max_length=10)
    jobId: str = Field(max_length=40)
    interests: list[str] = Field(default_factory=list, max_length=10)


class SubscribeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subscription: Subscription
    profile: PushProfile


class EndpointBody(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)


def allowed_endpoint(endpoint: str) -> bool:
    url = urlsplit(endpoint)
    host = (url.hostname or "").lower()
    return url.scheme == "https" and any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


def deadline_of(posting: dict, now: datetime) -> datetime | None:
    try:
        deadline = datetime.fromisoformat(posting["versions"][-1]["deadline"])
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    return deadline if deadline.tzinfo else deadline.replace(tzinfo=now.tzinfo)


def is_open(posting: dict, now: datetime) -> bool:
    deadline = deadline_of(posting, now)
    return bool(deadline and deadline > now)


def closing_label(posting: dict, now: datetime) -> str:
    """마감까지 남은 날: 오늘 마감 / 내일 마감 / D-n (달력 날짜 기준)."""
    deadline = deadline_of(posting, now)
    days = (deadline.astimezone(now.tzinfo).date() - now.date()).days if deadline else 0
    return "오늘 마감" if days <= 0 else "내일 마감" if days == 1 else f"D-{days}"


def is_closing_soon(posting: dict, now: datetime) -> bool:
    deadline = deadline_of(posting, now)
    return bool(deadline and now < deadline <= now + SOON)


def correction_of(posting: dict) -> tuple[str, str] | None:
    """가장 최근 버전이 마감 정정이면 (이전, 이후) 마감."""
    try:
        for change in posting["versions"][-1].get("changes") or []:
            if change.get("field") == "마감":
                return change["before"], change["after"]
    except (KeyError, IndexError, TypeError):
        pass
    return None


def short_time(value: str) -> str:
    try:
        t = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return str(value)[:16]
    return f"{t.month}/{t.day} {t:%H:%M}"


def verdict(posting: dict, profile: dict) -> str | None:
    """이 학생에게 알릴 공고면 "pass"(명시 조건 충족) 또는 "check"(일부 확인 필요), 아니면 None.
    웹의 규칙 엔진(evaluateCondition)과 같은 기준: 학적·학년·계열·학과가 어긋나면 알리지 않는다.
    어학·경력처럼 여기서 판정하지 않는 조건이 있으면 '확인 필요'로 알린다."""
    wanted = {profile.get("jobId"), *profile.get("interests", [])} - {None, ""}
    jobs = set(posting.get("jobs") or [])
    if jobs and not jobs & wanted:
        return None
    result = "pass"
    for c in posting.get("required") or []:
        key = c.get("key")
        if key == "status":
            if profile.get("status") not in (c.get("status") or []):
                return None
        elif key == "grade":
            if profile.get("grade") not in (c.get("grades") or []):
                return None
        elif key == "major":
            if profile.get("field") == "open":
                result = "check"
            elif profile.get("field") not in (c.get("majors") or []):
                return None
        elif key == "department":
            ids, majors = c.get("departmentIds") or [], c.get("majors") or []
            if c.get("scope") == "posting":
                result = "check"
            elif profile.get("departmentId") in ids or profile.get("field") in majors:
                pass
            elif c.get("related") or not (ids or majors):
                result = "check"
            else:
                return None
        else:
            result = "check"
    return result


def message_for(matched: list[tuple[dict, str]]) -> dict:
    first, how = matched[0]
    more = f" 외 {len(matched) - 1}건" if len(matched) > 1 else ""
    note = "명시 조건 충족" if how == "pass" else "일부 조건 확인 필요"
    return {"title": "새 맞춤 공고가 올라왔어요", "body": f"{first['title'][:60]}{more} · {note}",
            "url": f"{SITE}/opportunities/{first['id']}", "tag": "new-opportunity"}


def digest(new: list[tuple[dict, str]], changed: list[tuple[dict, str]], closing: list[tuple[dict, str]], now: datetime) -> dict | None:
    """이번에 알릴 것을 한 통으로 묶는다. 가장 급한 종류가 제목이 되고 나머지는 건수만 덧붙인다."""
    more = lambda items: f" 외 {len(items) - 1}건" if len(items) > 1 else ""  # noqa: E731
    if changed:
        first = changed[0][0]
        before, after = correction_of(first) or ("", "")
        payload = {"title": "마감이 바뀐 공고가 있어요", "body": f"{first['title'][:40]}{more(changed)} · {short_time(before)} → {short_time(after)}"}
        rest = [("새 맞춤 공고", new), ("마감 임박", closing)]
    elif closing:
        first = closing[0][0]
        payload = {"title": f"마감 임박 공고 {len(closing)}건", "body": f"{closing_label(first, now)} · {first['title'][:50]}{more(closing)}"}
        rest = [("새 맞춤 공고", new)]
    elif new:
        return message_for(new)
    else:
        return None
    extra = ", ".join(f"{name} {len(items)}건" for name, items in rest if items)
    if extra:
        payload["body"] += f" · 그 밖에 {extra}"
    return {**payload, "url": f"{SITE}/opportunities/{first['id']}", "tag": "digest"}


def send(row, payload: dict) -> int:
    """푸시 한 통. 돌려주는 값은 푸시 서비스의 응답 코드(구독이 사라졌으면 404·410)."""
    from pywebpush import WebPushException, webpush

    try:
        webpush({"endpoint": row.endpoint, "keys": {"p256dh": row.p256dh, "auth": row.auth}},
                data=json.dumps(payload, ensure_ascii=False), vapid_private_key=VAPID_PRIVATE,
                vapid_claims={"sub": VAPID_SUBJECT}, ttl=3600, timeout=10)
        return 201
    except WebPushException as exc:
        return getattr(exc.response, "status_code", None) or 502
    except Exception:  # 키 형식 오류·네트워크 오류. 한 기기의 실패가 나머지 발송을 막지 않게 한다
        return 502


def deliver(db: Session, Device, rows, payload_for, sender=None) -> dict:
    """기기별로 보낼 내용이 있으면 한 통 보낸다. 사라진 구독은 지운다."""
    stats = {"sent": 0, "gone": 0, "failed": 0}
    for row in rows:
        payload = payload_for(row)
        if not payload:
            continue
        code = (sender or send)(row, payload)
        if code in (404, 410):
            db.execute(delete(Device).where(Device.id == row.id))
            stats["gone"] += 1
        elif 200 <= code < 300:
            stats["sent"] += 1
        else:
            stats["failed"] += 1
    db.commit()
    return stats


def make_push(Base, SessionLocal, CareerSessionLocal, get_db, get_career_db, session_user, Posting):
    class Device(Base):
        """알림을 켠 기기. 전화번호가 아니라 브라우저가 발급한 구독 정보다."""

        __tablename__ = "push_devices"
        id: Mapped[str] = mapped_column(String(64), primary_key=True)  # 구독 주소의 해시
        owner: Mapped[str] = mapped_column(String(40), index=True)  # 로그인 아이디 또는 시연 계정 id
        endpoint: Mapped[str] = mapped_column(Text)
        p256dh: Mapped[str] = mapped_column(String(200))
        auth: Mapped[str] = mapped_column(String(100))
        profile: Mapped[dict[str, Any]] = mapped_column(JSON)
        created_at: Mapped[int] = mapped_column(BigInteger)

    router = APIRouter()

    def owner_of(user, demo_id: str | None) -> str:
        if user:
            return user.id
        if demo_id and DEMO_ID.match(demo_id):
            return demo_id
        raise HTTPException(401, "로그인이 필요해요.")

    def configured() -> None:
        if not (VAPID_PUBLIC and VAPID_PRIVATE):
            raise HTTPException(503, "이 서버는 푸시 알림을 켜 두지 않았어요.")

    @router.get("/api/push/key")
    def key():
        configured()
        return {"key": VAPID_PUBLIC}

    @router.post("/api/push/subscribe")
    def subscribe(body: SubscribeBody, user=Depends(session_user), x_demo_id: str | None = Header(default=None),
                  db: Session = Depends(get_db)):
        configured()
        owner = owner_of(user, x_demo_id)
        endpoint = body.subscription.endpoint
        if not allowed_endpoint(endpoint):
            raise HTTPException(400, "지원하지 않는 푸시 서비스예요.")
        device_id = hashlib.sha256(endpoint.encode()).hexdigest()
        db.merge(Device(id=device_id, owner=owner, endpoint=endpoint, p256dh=body.subscription.keys.p256dh,
                        auth=body.subscription.keys.auth, profile=body.profile.model_dump(), created_at=int(time.time())))
        db.flush()
        mine = db.scalars(select(Device).where(Device.owner == owner).order_by(Device.created_at.desc(), Device.id)).all()
        for old in [d for d in mine if d.id != device_id][MAX_DEVICES - 1:]:  # 계정당 최근 기기 몇 대만 둔다
            db.execute(delete(Device).where(Device.id == old.id))
        db.commit()
        return {"ok": True}

    @router.post("/api/push/unsubscribe")
    def unsubscribe(body: EndpointBody, db: Session = Depends(get_db)):
        # 구독 주소는 그 기기만 아는 값이라, 주소를 아는 쪽이 해지할 수 있다
        db.execute(delete(Device).where(Device.id == hashlib.sha256(body.endpoint.encode()).hexdigest()))
        db.commit()
        return {"ok": True}

    @router.post("/api/push/preview")
    def preview(kind: Literal["new", "closing"] = "new", user=Depends(session_user), x_demo_id: str | None = Header(default=None),
                db: Session = Depends(get_db), career: Session = Depends(get_career_db)):
        """내 기기로 지금 맞는 공고 한 건을 보내 본다(알림이 실제로 오는지 확인하는 용도).
        kind="closing"이면 내게 맞는 공고 중 마감이 가장 가까운 것을 마감 임박 형식으로 보낸다."""
        configured()
        owner = owner_of(user, x_demo_id)
        now = time.time()
        if now - _previewed.get(owner, 0) < PREVIEW_GAP:
            raise HTTPException(429, "잠시 뒤에 다시 눌러 주세요.")
        _previewed[owner] = now
        rows = db.scalars(select(Device).where(Device.owner == owner)).all()
        if not rows:
            raise HTTPException(404, "알림을 켠 기기가 없어요.")
        today = datetime.now().astimezone()
        postings = [p for p in career.scalars(select(Posting.data).where(Posting.data.is_not(None))).all() if p and is_open(p, today)]
        if kind == "closing":
            postings.sort(key=lambda p: deadline_of(p, today))
        else:
            postings.sort(key=lambda p: p["versions"][-1].get("checkedAt", ""), reverse=True)

        def payload_for(row):
            for p in postings:
                how = verdict(p, row.profile)
                if how and kind == "closing":
                    return {**digest([], [], [(p, how)], today), "title": "마감 임박 알림"}
                if how:
                    return {**message_for([(p, how)]), "title": "맞춤 공고 알림"}
            return {"title": "알림이 켜졌어요", "body": "맞는 공고가 올라오면 이 기기로 알려 드릴게요.", "url": SITE, "tag": "hello"}

        return deliver(db, Device, rows, payload_for)

    def notify_run(new_ids: list[str], changed_ids: list[str], closing: bool, sender=None) -> dict:
        """수집 한 번이 끝난 뒤 기기별로 한 통. new_ids: 새로 들어온 공고, changed_ids: 마감이 정정된 공고,
        closing: 마감 임박(48시간 안)도 함께 알릴지(하루 한 번, 아침 수집에서만 켠다)."""
        if not (VAPID_PUBLIC and VAPID_PRIVATE) or not (new_ids or changed_ids or closing):
            return {"sent": 0, "gone": 0, "failed": 0}
        with SessionLocal() as db, CareerSessionLocal() as career:
            today = datetime.now().astimezone()
            wanted = set(new_ids) | set(changed_ids)
            query = select(Posting.data).where(Posting.data.is_not(None))
            if not closing:
                query = query.where(Posting.id.in_(wanted))
            postings = [p for p in career.scalars(query).all() if p and is_open(p, today)]
            fresh = [p for p in postings if p["id"] in set(new_ids)]
            corrected = [p for p in postings if p["id"] in set(changed_ids) and correction_of(p)]
            soon = sorted((p for p in postings if is_closing_soon(p, today)), key=lambda p: deadline_of(p, today)) if closing else []
            rows = db.scalars(select(Device)).all()

            def payload_for(row):
                def mine(items, by_verdict=False):
                    matched = [(p, how) for p in items if (how := verdict(p, row.profile))]
                    if by_verdict:
                        matched.sort(key=lambda m: m[1] != "pass")
                    return matched
                return digest(mine(fresh, True), mine(corrected), mine(soon), today)

            return deliver(db, Device, rows, payload_for, sender)

    def notify_new(posting_ids: list[str], sender=None) -> dict:
        """새로 들어온 공고만 알린다."""
        return notify_run(posting_ids, [], False, sender)

    return router, Device, notify_new, notify_run
