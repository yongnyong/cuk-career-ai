import os
import tempfile

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db").replace("\\", "/")
os.environ["CAREER_DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "career.db").replace("\\", "/")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

PW = "test-password-1"


def client():
    return TestClient(main.app)


def test_signup_sets_httponly_cookie_and_me_works():
    c = client()
    r = c.post("/api/auth/signup", json={"id": "alice01", "password": PW})
    assert r.status_code == 200 and r.json() == {"id": "alice01", "state": None, "admin": False}
    assert "httponly" in r.headers["set-cookie"].lower()
    assert c.get("/api/me").json()["id"] == "alice01"


def test_signup_interest_is_saved_before_onboarding_and_restored_on_login():
    c = client()
    r = c.post('/api/auth/signup', json={'id': 'founder01', 'password': PW, 'careerInterest': 'startup'})
    assert r.status_code == 200
    assert r.json()['state'] == {'careerInterest': 'startup'}
    c.post('/api/auth/logout')
    restored = c.post('/api/auth/login', json={'id': 'founder01', 'password': PW})
    assert restored.json()['state']['careerInterest'] == 'startup'
    assert c.post('/api/auth/signup', json={'id': 'invalidinterest', 'password': PW, 'careerInterest': 'invalid'}).status_code == 422


def test_startup_signup_resumes_saved_intake_and_keeps_completed_work(monkeypatch):
    class Model:
        def generate(self, _instruction, data, _schema):
            if "message" not in data:  # 계획 저장 때의 맞춤 노드 생성 호출. 이 시나리오에서는 규칙 계획을 쓴다
                raise OSError("no generated nodes in this scenario")
            if data["message"].startswith("서점 재고"):
                return {"idea": "서점 재고 예측 앱", "format": "소프트웨어", "customer": "서점주",
                        "artifacts": "시제품", "goal": "다음 주 고객 시연"}
            if data["message"].startswith("담당자가"):
                assert "가장 큰 불편" in data["lastQuestion"]
                return {"problem": "재고를 매일 수기로 세어야 해요", "strengths": "Python"}
            if data["message"].startswith("아이템을"):
                return {"idea": "운동 코칭", "customer": "초보 러너", "goal": "시장 조사"}
            assert data["startupPlan"]["idea"] == "운동 코칭"
            assert any(f["kind"] == "department" for f in data["facts"])
            return {"answer": "초보 러너가 사용하는 대안을 조사해 보세요."}

    monkeypatch.setattr(main.assistant_service, "model", Model())
    account = {"id": "flowfounder01", "password": PW}
    first = client()
    signed_up = first.post("/api/auth/signup", json={**account, "careerInterest": "startup"})
    assert signed_up.json()["state"] == {"careerInterest": "startup"}

    def intake(c, message, request_id):
        return c.post("/api/assistant/chat", json={"mode": "startup_intake", "message": message,
            "conversationId": "main", "requestId": request_id, "context": {"page": "onboarding"}})

    started = intake(first, "서점 재고 예측 앱을 만들고 있어요. 대상은 서점주예요. "
        "소프트웨어 시제품이 있고 다음 주 고객 시연을 할 예정이에요.", "initial")
    assert started.status_code == 200 and "시연본" in started.json()["answer"]
    assert first.post("/api/auth/logout").status_code == 200
    assert first.get("/api/assistant/startup-plan").status_code == 401

    resumed = client()
    assert resumed.post("/api/auth/login", json=account).json()["state"] == {"careerInterest": "startup"}
    assert len(resumed.get("/api/assistant/conversations/main").json()["messages"]) == 1
    assert intake(resumed, "담당자가 재고를 매일 수기로 세어야 해요. 저는 Python을 쓸 줄 알아요.", "problem").status_code == 200
    current = resumed.get("/api/assistant/startup-plan").json()
    old = current["plan"]["nodes"][0]
    assert current["plan"]["problem"] == "재고를 매일 수기로 세어야 해요"
    assert resumed.patch("/api/assistant/startup-plan", json={"revision": current["revision"],
        "node_id": old["id"], "completed": True}).status_code == 200
    assert resumed.patch("/api/assistant/startup-plan", json={"revision": current["revision"],
        "fields": {"idea": "다른 탭의 오래된 이름"}}).status_code == 409
    assert intake(resumed, "아이템을 운동 코칭으로 바꿨어요. 초보 러너를 대상으로 시장 조사를 할 계획이에요.", "change").status_code == 200
    plan = resumed.get("/api/assistant/startup-plan").json()["plan"]
    assert plan["idea"] == "운동 코칭" and plan["problem"] == "" and plan["artifacts"] == ""
    assert any(node["id"] == old["id"] and node["completed"] and not node["active"] for node in plan["nodes"])
    assert plan["nodes"][0]["action"] == "market" and not plan["nodes"][0]["completed"]
    profile = {"departmentId": "ai", "grade": 3, "jobId": "founder", "careerInterest": "startup",
               "startup": {"stage": "pre"}, "weeklyHours": 5}
    assert resumed.put("/api/me/state", json={"state": {"profile": profile, "careerInterest": "startup"}}).status_code == 200
    answer = resumed.post("/api/assistant/chat", json={"message": "다음에는 무엇부터 하면 되나요?", "conversationId": "main"})
    assert answer.status_code == 200 and "초보 러너" in answer.json()["answer"]
    assert resumed.post("/api/auth/logout").status_code == 200
    assert resumed.post("/api/auth/login", json=account).json()["state"]["profile"] == profile

    employed = client()
    assert employed.post("/api/auth/signup", json={"id": "flowworker01", "password": PW, "careerInterest": "employment"}).status_code == 200
    assert employed.get("/api/assistant/startup-plan").json()["plan"] is None
    assert employed.get("/api/assistant/conversations/main").status_code == 404
    assert resumed.get("/api/assistant/startup-plan").json()["plan"]["idea"] == "운동 코칭"


def test_startup_exploration_timeout_skip_and_retry_are_isolated(monkeypatch):
    from app.assistant.errors import ModelTimeout

    class Model:
        calls = 0

        def generate(self, _instruction, _data, _schema):
            self.calls += 1
            raise ModelTimeout("응답 시간이 초과됐어요.")

    model = Model()
    monkeypatch.setattr(main.assistant_service, "model", model)
    c = client()
    assert c.post("/api/auth/signup", json={"id": "flowexplorer01", "password": PW, "careerInterest": "startup"}).status_code == 200
    turn = {"mode": "startup_intake", "conversationId": "main", "context": {"page": "onboarding"}}
    for index, text in enumerate(["아직 아이디어를 정하지 못했어요", "배달 앱을 만들까 고민 중이에요"]):
        response = c.post("/api/assistant/chat", json={**turn, "message": text, "requestId": f"explore-{index}"})
        assert response.status_code == 200 and "공통 스킬트리" in response.json()["answer"]
    assert model.calls == 0
    before = c.get("/api/assistant/startup-plan").json()
    assert before["plan"]["idea"] == "" and before["plan"]["exploring"] and before["plan"]["nodes"] == []
    request = {**turn, "message": "도서관 물품 대여 서비스를 만들고 있어요.", "requestId": "timeout"}
    for _ in range(2):
        assert c.post("/api/assistant/chat", json=request).status_code == 504
    assert model.calls == 2
    assert c.get("/api/assistant/startup-plan").json() == before
    assert len(c.get("/api/assistant/conversations/main").json()["messages"]) == 2
    assert c.put("/api/me/state", json={"state": {"profile": {"jobId": "founder", "careerInterest": "startup"}}}).status_code == 200


def test_concurrent_chat_retries_coalesce_model_requests(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import sleep

    invoked, release = Event(), Event()

    class Model:
        calls = 0

        def generate(self, _instruction, _data, _schema):
            self.calls += 1
            invoked.set()
            assert release.wait(5)
            return {"idea": "도서관 예약 앱"}

    model = Model()
    monkeypatch.setattr(main.assistant_service, "model", model)
    c, other_device = client(), client()
    assert c.post("/api/auth/signup", json={"id": "flowretry01", "password": PW, "careerInterest": "startup"}).status_code == 200
    other_device.cookies.update(c.cookies)
    body = {"mode": "startup_intake", "message": "도서관 예약 앱을 만들고 있어요.", "requestId": "same"}
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(c.post, "/api/assistant/chat", json=body)
        assert invoked.wait(5)
        replay = workers.submit(other_device.post, "/api/assistant/chat", json=body)
        sleep(0.1)
        release.set()
        first_response, replay_response = first.result(), replay.result()
    assert first_response.status_code == replay_response.status_code == 200
    assert first_response.json() == replay_response.json()
    assert model.calls == 1
    assert len(c.get("/api/assistant/conversations/default").json()["messages"]) == 1


def test_document_upload_by_header_uses_cookie_owner():
    from urllib.parse import quote

    a, b = client(), client()
    for c, name in ((a, "flowdocowner01"), (b, "flowdocreader01")):
        assert c.post("/api/auth/signup", json={"id": name, "password": PW}).status_code == 200
    uploaded = a.post("/api/assistant/documents", content=b'{"fields":[{"id":"name","label":"Project"}]}',
                      headers={"X-Assistant-Filename": quote("검증용 양식.json")})
    assert uploaded.status_code == 201
    record = uploaded.json()
    assert record["filename"] == "검증용 양식.json"
    path = f"/api/assistant/documents/{record['id']}"
    assert a.get(path).status_code == 200
    assert b.get(path).status_code == 404
    assert b.get(path + "/draft/download").status_code == 404


def test_password_is_stored_hashed():
    with main.SessionLocal() as db:
        u = db.get(main.User, "alice01")
        assert u.password_hash.startswith("$argon2") and PW not in u.password_hash


def test_signup_validation_and_duplicate():
    c = client()
    assert c.post("/api/auth/signup", json={"id": "Ab", "password": PW}).status_code == 422
    assert c.post("/api/auth/signup", json={"id": "short01", "password": "123"}).status_code == 422
    assert c.post("/api/auth/signup", json={"id": "alice01", "password": PW}).status_code == 409


def test_login_wrong_password_and_unknown_user_look_the_same():
    c = client()
    a = c.post("/api/auth/login", json={"id": "alice01", "password": "wrong-pass"})
    b = c.post("/api/auth/login", json={"id": "nobody99", "password": "wrong-pass"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    assert c.get("/api/me").status_code == 401


def test_state_roundtrip_across_logins():
    c = client()
    assert c.post("/api/auth/login", json={"id": "alice01", "password": PW}).status_code == 200
    state = {"profile": {"departmentId": "ai", "grade": 3}, "followed": ["opp-1"]}
    assert c.put("/api/me/state", json={"state": state}).status_code == 200
    c.post("/api/auth/logout")
    assert c.get("/api/me").status_code == 401
    other = client()  # 다른 기기
    assert other.post("/api/auth/login", json={"id": "alice01", "password": PW}).json()["state"] == state


def test_state_requires_login_and_is_per_user():
    assert client().put("/api/me/state", json={"state": {}}).status_code == 401
    c = client()
    c.post("/api/auth/signup", json={"id": "bob0001", "password": PW})
    assert c.get("/api/me").json()["state"] is None


def test_state_size_limit():
    c = client()
    c.post("/api/auth/login", json={"id": "bob0001", "password": PW})
    assert c.put("/api/me/state", json={"state": {"x": "a" * 250_000}}).status_code == 413


def test_login_rate_limit():
    c = client()
    for _ in range(5):
        assert c.post("/api/auth/login", json={"id": "bob0001", "password": "nope-nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"id": "bob0001", "password": PW}).status_code == 429
    main._failures.clear()


def test_delete_account_removes_user_and_sessions():
    c = client()
    c.post("/api/auth/login", json={"id": "bob0001", "password": PW})
    assert c.delete("/api/me").status_code == 200
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/auth/login", json={"id": "bob0001", "password": PW}).status_code == 401


def test_admin_overview_requires_admin(monkeypatch):
    import app.main as m

    c = client()
    c.post("/api/auth/signup", json={"id": "boss01", "password": "secret12"})
    assert c.get("/api/admin/overview").status_code == 403
    monkeypatch.setattr(m, "ADMIN_IDS", {"boss01"})
    assert c.get("/api/me").json()["admin"] is True
    body = c.get("/api/admin/overview").json()
    assert body["users"] >= 1 and set(body["postings"]) == {"total", "open", "pendingReview", "bySource", "byType"}
    assert "boss01" not in str(body)


def test_catalog_is_public_to_read_and_admin_only_to_write(monkeypatch):
    import app.main as m

    c = client()
    assert c.get("/api/catalog").json() == {"skills": {}, "jobs": {}}
    c.post("/api/auth/signup", json={"id": "editor01", "password": "secret12"})
    body = {"skills": {"ADM-1": {"id": "ADM-1", "name": "새 노드"}}, "jobs": {}}
    assert c.put("/api/admin/catalog", json=body).status_code == 403
    monkeypatch.setattr(m, "ADMIN_IDS", {"editor01"})
    assert c.put("/api/admin/catalog", json=body).status_code == 200
    assert client().get("/api/catalog").json()["skills"]["ADM-1"]["name"] == "새 노드"
