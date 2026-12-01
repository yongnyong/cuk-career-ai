import os
import tempfile

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db").replace("\\", "/")
os.environ["CAREER_DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "career.db").replace("\\", "/")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.assistant import actions  # noqa: E402
from app.assistant.errors import ModelUnavailable  # noqa: E402

NODES = [{"id": "SK-TOEIC", "name": "TOEIC 성적표 확보", "done": True}, {"id": "my-1", "name": "정보처리기사", "done": False}]


def req(message, **extra):
    return actions.ActRequest(message=message, nodes=NODES, **extra)


def prop(action, **fields):
    return {"type": action, "name": "", "kind": "경험", "company": "", "node_id": "", "quote": "", **fields}


def test_node_name_must_come_from_what_the_user_said():
    said = "내 목표는 생성형 AI 경진대회 우승하기"
    ok = actions.confirm(req(said), [prop("add_node", name="생성형 AI 경진대회 우승", kind="경험", quote="생성형 AI 경진대회 우승하기")])
    assert ok == [{"type": "add_node", "name": "생성형 AI 경진대회 우승", "kind": "경험"}]
    # 모델이 낱말을 보태거나 바꾸면 버린다
    assert actions.confirm(req(said), [prop("add_node", name="생성형 AI 경진대회 대상 수상", quote="생성형 AI 경진대회")]) == []
    # 근거 인용이 사용자의 말에 없으면 버린다
    assert actions.confirm(req(said), [prop("add_node", name="생성형 AI 경진대회 우승", quote="전국 대회에서 우승")]) == []
    # 이미 트리에 있는 노드는 다시 넣지 않는다
    assert actions.confirm(req("정보처리기사 따는 게 목표야"), [prop("add_node", name="정보처리기사", quote="정보처리기사")]) == []
    # 종류가 목록 밖이면 기본값
    odd = actions.confirm(req(said), [prop("add_node", name="생성형 AI 경진대회 우승", kind="수상", quote="우승하기")])
    assert odd[0]["kind"] == "경험"


def test_target_company_keeps_the_users_own_wording():
    said = "나 삼성 입사하기"
    assert actions.confirm(req(said), [prop("set_target_company", company="삼성", quote="삼성 입사하기")]) == [
        {"type": "set_target_company", "company": "삼성"}]
    # 사용자가 말하지 않은 정식 명칭으로 바꾸면 버린다
    assert actions.confirm(req(said), [prop("set_target_company", company="삼성전자", quote="삼성 입사하기")]) == []
    # 지우기는 지워 달라는 말이 있고 정해 둔 기업이 있을 때만
    assert actions.confirm(req("목표 기업 지워 줘", targetCompany="삼성"), [prop("clear_target_company", quote="지워 줘")]) == [
        {"type": "clear_target_company"}]
    assert actions.confirm(req("목표 기업 지워 줘"), [prop("clear_target_company", quote="지워 줘")]) == []
    assert actions.confirm(req("나 삼성 입사하기", targetCompany="LG"), [prop("clear_target_company", quote="삼성")]) == []


def test_completion_only_for_nodes_on_screen_and_at_most_two_actions():
    said = "정보처리기사 땄어, 완료로 표시해 줘"
    assert actions.confirm(req(said), [prop("complete_node", node_id="my-1", quote="정보처리기사 땄어")]) == [
        {"type": "complete_node", "id": "my-1", "name": "정보처리기사"}]
    assert actions.confirm(req(said), [prop("complete_node", node_id="없는-노드", quote="정보처리기사 땄어")]) == []
    assert actions.confirm(req("토익 끝냈어"), [prop("complete_node", node_id="SK-TOEIC", quote="토익 끝냈어")]) == []  # 이미 완료
    many = "내 목표는 해커톤 참가, 논문 투고, 인턴 지원"
    out = actions.confirm(req(many), [prop("add_node", name=n, quote=n) for n in ("해커톤 참가", "논문 투고", "인턴 지원")])
    assert [a["name"] for a in out] == ["해커톤 참가", "논문 투고"]
    assert actions.confirm(req(many), [prop("delete_everything", quote="해커톤"), "잘못된 값", prop("add_node", name="", quote="해커톤")]) == []


def test_summary_states_only_what_was_done():
    text = actions.summary([{"type": "add_node", "name": "생성형 AI 경진대회 우승", "kind": "경험"}, {"type": "set_target_company", "company": "삼성"}])
    assert text == "스킬트리에 '생성형 AI 경진대회 우승' 노드를 추가했어요. 목표 기업을 '삼성'(으)로 정했어요."


class Fake:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.seen = result, error, []

    def generate(self, instruction, data, schema):
        self.seen.append(data)
        if self.error:
            raise self.error
        return self.result


def test_endpoint_returns_confirmed_actions_and_falls_back_quietly(monkeypatch):
    c = TestClient(main.app)
    body = {"message": "내 목표는 생성형 AI 경진대회 우승하기", "nodes": NODES}
    assert c.post("/api/assistant/act", json=body).status_code == 401
    fake = Fake({"reply": "멋진 목표네요, 응원할게요!", "actions": [
        prop("add_node", name="생성형 AI 경진대회 우승", quote="생성형 AI 경진대회 우승하기"),
        prop("set_target_company", company="구글", quote="생성형 AI")]})
    monkeypatch.setattr(main.assistant_service, "model", fake)
    r = c.post("/api/assistant/act", json=body, headers={"x-demo-id": "demo-hoyong"}).json()
    assert r["actions"] == [{"type": "add_node", "name": "생성형 AI 경진대회 우승", "kind": "경험"}]  # 말하지 않은 기업은 빠진다
    assert r["reply"] == "스킬트리에 '생성형 AI 경진대회 우승' 노드를 추가했어요. 멋진 목표네요, 응원할게요!"
    assert fake.seen[0]["nodes"][1] == {"id": "my-1", "name": "정보처리기사", "done": False}
    # 모델이 동작을 제안하지 않거나 안 되면 빈 결과(브라우저는 평소 대화로 넘어간다)
    monkeypatch.setattr(main.assistant_service, "model", Fake({"reply": "", "actions": []}))
    assert c.post("/api/assistant/act", json=body, headers={"x-demo-id": "demo-hoyong"}).json() == {"reply": "", "actions": []}
    monkeypatch.setattr(main.assistant_service, "model", Fake(error=ModelUnavailable("x")))
    assert c.post("/api/assistant/act", json=body, headers={"x-demo-id": "demo-hoyong"}).json() == {"reply": "", "actions": []}
    assert c.post("/api/assistant/act", json={**body, "extra": 1}, headers={"x-demo-id": "demo-hoyong"}).status_code == 422


def test_model_input_is_redacted_and_demo_requests_share_a_cap(monkeypatch):
    fake = Fake({"reply": "", "actions": []})
    request = actions.ActRequest(message="내 번호는 010-1234-5678이야", targetCompany="연락처 010-9999-8888",
                                 nodes=[{"id": "my-1", "name": "멘토 010-2222-3333에게 연락", "done": False}])
    actions.propose(fake, request)
    sent = str(fake.seen[0])
    assert "010-1234-5678" not in sent and "010-2222-3333" not in sent and "010-9999-8888" not in sent
    c = TestClient(main.app)
    bad = {"message": "추가해 줘", "nodes": [{"id": "나쁜 id <script>", "name": "x", "done": False}]}
    assert c.post("/api/assistant/act", json=bad, headers={"x-demo-id": "demo-hoyong"}).status_code == 422
    # 시연 계정 이름을 바꿔 가며 보내도 시연 전체 상한에 걸린다
    monkeypatch.setattr(main.assistant_service, "model", fake)
    monkeypatch.setattr(actions, "DEMO_LIMIT", 3)
    fresh = TestClient(main.app)
    main.app.router.routes[:] = [r for r in main.app.router.routes if getattr(r, "path", "") != "/api/assistant/act"]
    main.app.include_router(actions.make_actions_router(lambda: fake, main.session_user))
    codes = [fresh.post("/api/assistant/act", json={"message": "목표 추가", "nodes": []}, headers={"x-demo-id": f"demo-x{i}"}).status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]
