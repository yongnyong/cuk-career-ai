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
    assert r["source"] == "model"
    assert fake.seen[0]["nodes"][1] == {"id": "my-1", "name": "정보처리기사", "done": False}
    # 모델이 동작을 제안하지 않거나 안 되면 빈 결과(브라우저는 평소 대화로 넘어간다)
    monkeypatch.setattr(main.assistant_service, "model", Fake({"reply": "", "actions": []}))
    assert c.post("/api/assistant/act", json=body, headers={"x-demo-id": "demo-hoyong"}).json() == {"reply": "", "actions": []}
    # 모델이 안 되면 단순 규칙으로 처리하고, 그렇게 했다고 답에 적는다
    monkeypatch.setattr(main.assistant_service, "model", Fake(error=ModelUnavailable("x")))
    ruled = c.post("/api/assistant/act", json=body, headers={"x-demo-id": "demo-hoyong"}).json()
    assert ruled["actions"] == [{"type": "add_node", "name": "생성형 AI 경진대회 우승", "kind": "경험"}] and ruled["source"] == "rule"
    assert ruled["reply"].endswith("(AI 응답이 늦어 규칙으로 처리했어요.)")
    chat = {"message": "나한테 맞는 공고 있어?", "nodes": NODES}
    assert c.post("/api/assistant/act", json=chat, headers={"x-demo-id": "demo-hoyong"}).json() == {"reply": "", "actions": []}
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
    from fastapi import FastAPI

    separate = FastAPI()  # 상한 기록이 다른 테스트와 섞이지 않게 따로 만든 앱
    separate.include_router(actions.make_actions_router(lambda: fake, main.session_user))
    fresh = TestClient(separate)
    codes = [fresh.post("/api/assistant/act", json={"message": "목표 추가", "nodes": []}, headers={"x-demo-id": f"demo-x{i}"}).status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_job_switch_only_within_offered_jobs_and_with_clear_intent():
    jobs = [{"id": "ai-engineer", "name": "AI 엔지니어"}, {"id": "ai-research", "name": "AI 연구원"}, {"id": "ai-data", "name": "데이터과학 연구원"}]
    ask = lambda message: actions.ActRequest(message=message, nodes=NODES, jobs=jobs, jobId="ai-engineer")  # noqa: E731
    said = "나 AI 연구원으로 바꿀래"
    assert actions.confirm(ask(said), [prop("set_job", job_id="ai-research", quote="AI 연구원으로 바꿀래")]) == [
        {"type": "set_job", "id": "ai-research", "name": "AI 연구원"}]
    assert actions.confirm(ask(said), [prop("set_job", job_id="nurse", quote="바꿀래")]) == []  # 목록에 없는 직무
    assert actions.confirm(ask(said), [prop("set_job", job_id="ai-engineer", quote="바꿀래")]) == []  # 이미 그 직무
    assert actions.confirm(ask(said), [prop("set_job", job_id="ai-data", quote="바꿀래")]) == []  # 말하지 않은 직무
    # 낱말 일부만 말해도, 그 말에 걸리는 직무가 하나뿐이면 받는다
    assert actions.confirm(ask("데이터과학 쪽으로 바꿔 줘"), [prop("set_job", job_id="ai-data", quote="데이터과학 쪽으로")])[0]["id"] == "ai-data"
    assert actions.confirm(ask("연구원 쪽으로 바꿔 줘"), [prop("set_job", job_id="ai-data", quote="연구원 쪽으로")]) == []  # 두 직무에 걸려 모호하다
    # 바꾸겠다는 말이 없으면 트리를 바꾸지 않는다
    assert actions.confirm(ask("AI 연구원은 뭐 하는 직업이야?"), [prop("set_job", job_id="ai-research", quote="AI 연구원")]) == []
    assert actions.summary([{"type": "set_job", "id": "ai-research", "name": "AI 연구원"}]) == \
        "목표 직무를 'AI 연구원'(으)로 바꿨어요. 스킬트리를 그 직무에 맞춰 다시 그렸어요."


def test_rule_fallback_understands_the_stage_phrases_and_nothing_else():
    jobs = [{"id": "ai-engineer", "name": "AI 엔지니어"}, {"id": "ai-research", "name": "AI 연구원"}, {"id": "ai-robot", "name": "로봇·자율주행"}]
    mine = NODES + [{"id": "my-9", "name": "생성형 AI 경진대회 우승", "done": False}]

    def ruled(message, nodes=NODES, company=None):
        request = actions.ActRequest(message=message, nodes=nodes, jobs=jobs, jobId="ai-engineer", targetCompany=company)
        return actions.confirm(request, actions.by_rule(request))

    assert ruled("내 목표는 생성형 AI 경진대회 우승하기") == [{"type": "add_node", "name": "생성형 AI 경진대회 우승", "kind": "경험"}]
    assert ruled("내 노드중에 생성형 ai 경진대회 노드 추가해줘") == [{"type": "add_node", "name": "생성형 ai 경진대회", "kind": "경험"}]
    assert ruled("나 삼성 입사하기") == [{"type": "set_target_company", "company": "삼성"}]
    assert ruled("생성형 AI 경진대회 우승 완료로 표시해 줘", mine) == [{"type": "complete_node", "id": "my-9", "name": "생성형 AI 경진대회 우승"}]
    assert ruled("나 AI 연구원으로 바꿀래") == [{"type": "set_job", "id": "ai-research", "name": "AI 연구원"}]
    assert ruled("로봇 쪽으로 스킬트리 바꿔줘") == [{"type": "set_job", "id": "ai-robot", "name": "로봇·자율주행"}]
    assert ruled("목표 기업 지워 줘", company="삼성") == [{"type": "clear_target_company"}]
    for chat in ("나한테 맞는 공고 있어?", "다음에 뭐 준비하면 돼?", "AI 연구원은 뭐 하는 직업이야?", "나 요즘 정보처리기사 준비하고 있어"):
        assert ruled(chat) == [], chat


def test_slow_model_does_not_hold_the_screen(monkeypatch):
    import time as clock

    class Slow:
        def generate(self, instruction, data, schema):
            clock.sleep(1.5)
            return {"reply": "", "actions": []}

    monkeypatch.setattr(actions, "WAIT", 0.2)
    monkeypatch.setattr(main.assistant_service, "model", Slow())
    c = TestClient(main.app)
    started = clock.monotonic()
    r = c.post("/api/assistant/act", json={"message": "나 삼성 입사하기", "nodes": NODES}, headers={"x-demo-id": "demo-slow"}).json()
    assert clock.monotonic() - started < 1.2
    assert r["actions"] == [{"type": "set_target_company", "company": "삼성"}] and r["source"] == "rule"


def test_no_queue_builds_up_when_every_model_slot_is_busy(monkeypatch):
    from threading import BoundedSemaphore

    class Counting:
        calls = 0

        def generate(self, instruction, data, schema):
            Counting.calls += 1
            return {"reply": "", "actions": []}

    full = BoundedSemaphore(1)
    full.acquire()  # 자리가 모두 찬 상태
    monkeypatch.setattr(actions, "_SLOTS", full)
    monkeypatch.setattr(main.assistant_service, "model", Counting())
    c = TestClient(main.app)
    r = c.post("/api/assistant/act", json={"message": "나 삼성 입사하기", "nodes": NODES}, headers={"x-demo-id": "demo-full"}).json()
    assert Counting.calls == 0 and r["source"] == "rule"
    full.release()
    c.post("/api/assistant/act", json={"message": "나 삼성 입사하기", "nodes": NODES}, headers={"x-demo-id": "demo-full"})
    assert Counting.calls == 1
    assert full.acquire(timeout=2)  # 끝난 요청이 자리를 돌려줬다


def test_node_names_drop_the_verb_ending_and_named_completion_never_depends_on_the_model(monkeypatch):
    said = "내 목표는 생성형 AI 경진대회 우승하기"
    request = actions.ActRequest(message=said, nodes=NODES)
    proposal = {"type": "add_node", "name": "생성형 AI 경진대회 우승하기", "kind": "경험", "quote": said}
    assert actions.confirm(request, [proposal]) == [{"type": "add_node", "name": "생성형 AI 경진대회 우승", "kind": "경험"}]

    class Silent:
        def generate(self, instruction, data, schema):
            return {"reply": "", "actions": []}

    monkeypatch.setattr(main.assistant_service, "model", Silent())
    c = TestClient(main.app)
    mine = NODES + [{"id": "my-9", "name": "생성형 AI 경진대회 우승", "done": False}]
    r = c.post("/api/assistant/act", json={"message": "생성형 AI 경진대회 우승 완료로 표시해 줘", "nodes": mine}, headers={"x-demo-id": "demo-fin"}).json()
    assert r["actions"] == [{"type": "complete_node", "id": "my-9", "name": "생성형 AI 경진대회 우승"}] and r["source"] == "rule"
    # 모델이 동작이 아니라고 본 다른 말은 규칙으로 되살리지 않는다
    r = c.post("/api/assistant/act", json={"message": "삼성 입사하려면 뭐 준비해?", "nodes": mine}, headers={"x-demo-id": "demo-fin"}).json()
    assert r == {"reply": "", "actions": []}



def test_already_applied_commands_get_a_plain_answer_instead_of_falling_to_chat(monkeypatch):
    jobs = [{"id": "ai-engineer", "name": "AI 엔지니어"}, {"id": "ai-robot", "name": "로봇·자율주행"}]
    notes: list[str] = []
    # 이미 있는 노드, 이미 완료한 노드, 이미 그 직무: 동작은 없고 그 사실만 적힌다
    assert actions.confirm(req("정보처리기사 노드 추가해줘"), [prop("add_node", name="정보처리기사", quote="정보처리기사")], notes) == []
    assert actions.confirm(req("토익 끝냈어"), [prop("complete_node", node_id="SK-TOEIC", quote="토익 끝냈어")], notes) == []
    same = actions.ActRequest(message="로봇 직무 트리로 바꿔줘", nodes=NODES, jobs=jobs, jobId="ai-robot")
    assert actions.confirm(same, [prop("set_job", job_id="ai-robot", quote="로봇 직무 트리로 바꿔줘")], notes) == []
    assert notes == ["'정보처리기사' 노드는 이미 스킬트리에 있어요.", "'TOEIC 성적표 확보' 노드는 이미 완료돼 있어요.",
                     "목표 직무가 이미 '로봇·자율주행'이에요."]
    # 근거 없는 제안은 여전히 조용히 버린다
    quiet: list[str] = []
    assert actions.confirm(req("나한테 맞는 공고 있어?"), [prop("add_node", name="정보처리기사", quote="정보처리기사")], quiet) == []
    assert quiet == []

    c = TestClient(main.app)
    demo = {"x-demo-id": "demo-hoyong"}
    # 모델이 아무 제안도 하지 않아도(이미 그 상태라서) 규칙이 알아듣고 안내한다
    monkeypatch.setattr(main.assistant_service, "model", Fake({"reply": "", "actions": []}))
    body = {"message": "로봇 직무 트리로 바꿔줘", "nodes": NODES, "jobs": jobs, "jobId": "ai-robot"}
    assert c.post("/api/assistant/act", json=body, headers=demo).json() == {
        "reply": "목표 직무가 이미 '로봇·자율주행'이에요.", "actions": [], "source": "rule"}
    added = {"message": "정보처리기사 노드 추가해줘", "nodes": NODES}
    assert c.post("/api/assistant/act", json=added, headers=demo).json() == {
        "reply": "'정보처리기사' 노드는 이미 스킬트리에 있어요.", "actions": [], "source": "rule"}
    # 동작이 하나라도 되면 안내 대신 평소처럼 실행 결과를 답한다
    monkeypatch.setattr(main.assistant_service, "model", Fake({"reply": "", "actions": [
        prop("add_node", name="정보처리기사", quote="정보처리기사"), prop("add_node", name="해커톤 참가", quote="해커톤 참가")]}))
    both = c.post("/api/assistant/act", json={"message": "정보처리기사, 해커톤 참가 노드 추가해줘", "nodes": NODES}, headers=demo).json()
    assert [a["name"] for a in both["actions"]] == ["해커톤 참가"]
