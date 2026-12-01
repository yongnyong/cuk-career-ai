import os
import tempfile
from datetime import datetime, timedelta, timezone

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db").replace("\\", "/")
os.environ["CAREER_DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "career.db").replace("\\", "/")

from fastapi.testclient import TestClient  # noqa: E402

from app import main, push  # noqa: E402

KST = timezone(timedelta(hours=9))
PROFILE = {"departmentId": "ai", "field": "ict", "grade": 4, "status": "재학", "jobId": "ai-engineer", "interests": []}
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc-device-token-123"
SUB = {"endpoint": ENDPOINT, "keys": {"p256dh": "B" * 87, "auth": "a" * 22}}


def posting(pid="t-1", jobs=("ai-engineer",), required=(), days=10, title="AI 엔지니어 인턴"):
    deadline = (datetime.now(KST) + timedelta(days=days)).isoformat(timespec="seconds")
    return {"id": pid, "title": title, "jobs": list(jobs), "required": list(required),
            "versions": [{"version": 1, "checkedAt": datetime.now(KST).isoformat(timespec="seconds"), "deadline": deadline}]}


def test_verdict_follows_explicit_conditions_and_never_guesses():
    assert push.verdict(posting(), PROFILE) == "pass"
    assert push.verdict(posting(jobs=["nurse"]), PROFILE) is None  # 내 목표 직무와 무관한 공고는 알리지 않는다
    assert push.verdict(posting(jobs=[]), PROFILE) == "pass"  # 대상 직무가 없는 학교 공지는 조건만 본다
    assert push.verdict(posting(required=[{"key": "grade", "grades": [1, 2]}]), PROFILE) is None
    assert push.verdict(posting(required=[{"key": "status", "status": ["휴학"]}]), PROFILE) is None
    assert push.verdict(posting(required=[{"key": "major", "majors": ["ict"]}]), PROFILE) == "pass"
    assert push.verdict(posting(required=[{"key": "major", "majors": ["nursing"]}]), PROFILE) is None
    # 여기서 판정하지 않는 조건(어학·경력 등)이 있으면 맞다고 하지 않고 '확인 필요'로 알린다
    assert push.verdict(posting(required=[{"key": "skill", "skill": "SK-TOEIC", "min": "800"}]), PROFILE) == "check"
    assert push.verdict(posting(required=[{"key": "department", "departmentIds": ["cs"], "related": True}]), PROFILE) == "check"
    assert push.verdict(posting(required=[{"key": "department", "departmentIds": ["cs"]}]), PROFILE) is None


def test_only_known_push_services_are_accepted():
    assert push.allowed_endpoint(ENDPOINT)
    assert push.allowed_endpoint("https://wns2-sg2p.notify.windows.com/w/?token=x")
    assert not push.allowed_endpoint("http://fcm.googleapis.com/fcm/send/x")
    assert not push.allowed_endpoint("https://evil.example.com/fcm.googleapis.com")
    assert not push.allowed_endpoint("https://169.254.169.254/latest/meta-data")


def test_closed_postings_are_not_announced():
    now = datetime.now(KST)
    assert push.is_open(posting(), now)
    assert not push.is_open(posting(days=-1), now)
    assert not push.is_open({"versions": [{"deadline": "모름"}]}, now)


def test_subscribe_needs_an_owner_and_a_real_push_service(monkeypatch):
    monkeypatch.setattr(push, "VAPID_PUBLIC", "pub")
    monkeypatch.setattr(push, "VAPID_PRIVATE", "priv")
    c = TestClient(main.app)
    assert c.get("/api/push/key").json() == {"key": "pub"}
    body = {"subscription": SUB, "profile": PROFILE}
    assert c.post("/api/push/subscribe", json=body).status_code == 401
    assert c.post("/api/push/subscribe", json=body, headers={"x-demo-id": "admin"}).status_code == 401
    bad = {**body, "subscription": {**SUB, "endpoint": "https://evil.example.com/steal-this-request"}}
    assert c.post("/api/push/subscribe", json=bad, headers={"x-demo-id": "demo-hoyong"}).status_code == 400
    # 판정에 쓰지 않는 값(이름·연락처 등)은 받지 않는다
    extra = {**body, "profile": {**PROFILE, "phone": "010-0000-0000"}}
    assert c.post("/api/push/subscribe", json=extra, headers={"x-demo-id": "demo-hoyong"}).status_code == 422
    assert c.post("/api/push/subscribe", json=body, headers={"x-demo-id": "demo-hoyong"}).json() == {"ok": True}
    assert c.post("/api/push/subscribe", json=body, headers={"x-demo-id": "demo-hoyong"}).json() == {"ok": True}  # 같은 기기는 한 줄
    with main.SessionLocal() as db:
        rows = db.query(main.PushDevice).all()
        assert [(r.owner, r.profile["jobId"]) for r in rows] == [("demo-hoyong", "ai-engineer")]
    assert c.post("/api/push/unsubscribe", json={"endpoint": ENDPOINT}).json() == {"ok": True}
    with main.SessionLocal() as db:
        assert db.query(main.PushDevice).count() == 0


def test_push_is_off_without_keys(monkeypatch):
    monkeypatch.setattr(push, "VAPID_PUBLIC", "")
    monkeypatch.setattr(push, "VAPID_PRIVATE", "")
    c = TestClient(main.app)
    assert c.get("/api/push/key").status_code == 503
    assert main.notify_new(["t-1"]) == {"sent": 0, "gone": 0, "failed": 0}


def test_new_postings_reach_only_matching_devices_and_dead_devices_are_removed(monkeypatch):
    monkeypatch.setattr(push, "VAPID_PUBLIC", "pub")
    monkeypatch.setattr(push, "VAPID_PRIVATE", "priv")
    with main.SessionLocal() as db:
        db.query(main.PushDevice).delete()
        for i, (owner, profile) in enumerate([("demo-hoyong", PROFILE), ("nurse01", {**PROFILE, "jobId": "nurse", "field": "nursing"}),
                                               ("gone01", PROFILE)]):
            db.add(main.PushDevice(id=f"d{i}", owner=owner, endpoint=ENDPOINT + str(i), p256dh="k", auth="a", profile=profile, created_at=i))
        db.commit()
    with main.CareerSessionLocal() as career:
        for p in (posting("n-1", title="AI 엔지니어 신입"), posting("n-2", required=[{"key": "skill", "skill": "SK-TOEIC", "min": "800"}]),
                  posting("n-old", days=-3)):
            career.merge(main.Posting(id=p["id"], raw_hash="h", data=p, checked_at=1))
        career.commit()
    sent = []

    def sender(row, payload):
        sent.append((row.owner, payload))
        return 410 if row.owner == "gone01" else 201

    stats = main.notify_new(["n-1", "n-2", "n-old", "없는-공고"], sender)
    assert stats == {"sent": 1, "gone": 1, "failed": 0}
    owner, payload = next(x for x in sent if x[0] == "demo-hoyong")
    assert payload["title"] == "새 맞춤 공고가 올라왔어요"
    assert payload["body"] == "AI 엔지니어 신입 외 1건 · 명시 조건 충족"  # 조건을 다 충족한 공고를 앞에, 한 통으로 묶는다
    assert payload["url"].endswith("/opportunities/n-1")
    assert not any(o == "nurse01" for o, _ in sent)  # 직무가 다른 학생에게는 보내지 않는다
    with main.SessionLocal() as db:
        assert sorted(r.owner for r in db.query(main.PushDevice).all()) == ["demo-hoyong", "nurse01"]


def test_preview_sends_one_current_match_to_my_devices(monkeypatch):
    monkeypatch.setattr(push, "VAPID_PUBLIC", "pub")
    monkeypatch.setattr(push, "VAPID_PRIVATE", "priv")
    monkeypatch.setattr(push, "_previewed", {})
    calls = []
    monkeypatch.setattr(push, "send", lambda row, payload: calls.append(payload) or 201)
    c = TestClient(main.app)
    assert c.post("/api/push/preview", headers={"x-demo-id": "demo-minji"}).status_code == 404  # 켠 기기가 없다
    monkeypatch.setattr(push, "_previewed", {})
    r = c.post("/api/push/preview", headers={"x-demo-id": "demo-hoyong"})
    assert r.status_code == 200 and r.json()["sent"] == 1
    assert calls[0]["title"] == "맞춤 공고 알림" and "/opportunities/" in calls[0]["url"]
    assert c.post("/api/push/preview", headers={"x-demo-id": "demo-hoyong"}).status_code == 429  # 연달아 누르지 못한다
