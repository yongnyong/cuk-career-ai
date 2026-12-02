"""신청서 문항 대화: 모델이 문항을 다듬어 저장하고, 모델이 없으면 규칙으로 처리한다."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.assistant.errors import ModelServiceUnavailable
from app.assistant.router import make_router
from app.assistant.service_data import MemoryAssistantStore


def client_with(model):
    app = FastAPI()
    app.include_router(make_router(lambda: SimpleNamespace(id="founder"),
                                   SimpleNamespace(store=MemoryAssistantStore(), model=model)))
    client = TestClient(app)
    assert client.post("/api/assistant/chat", json={
        "message": "온라인 법률 커뮤니티 및 법률 상담 제공", "mode": "startup_idea"}).status_code == 200
    revision = client.get("/api/assistant/startup-plan").json()["revision"]
    assert client.post("/api/assistant/startup-application",
                       json={"revision": revision, "action": "generate"}).status_code == 200
    return client


def ask(client, message, field="solution"):
    return client.post("/api/assistant/chat", json={
        "message": message, "context": {"page": "tree", "applicationField": field, "applicationRevision": 0}})


def saved(client, field="solution"):
    return client.get("/api/assistant/startup-plan").json()["plan"]["application"]["fields"].get(field, {})


def test_model_rewrites_the_selected_field_and_saves_it():
    class Model:
        def generate(self, instruction, data, schema):
            self.data = data
            return {"reply": "실현 가능성 문항을 정리했어요.", "value": "완료: 화면 시안. 예정: 상담 예약 기능."}

    model = Model()
    client = client_with(model)
    response = ask(client, "저장된 구현 내용으로 이 문항을 정리해줘")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["startupPlanUpdated"] is True
    assert "완료: 화면 시안" in body["answer"]
    assert model.data["field"] == "실현 가능성(Solution)"
    assert model.data["team"]["아이디어"] == "온라인 법률 커뮤니티 및 법률 상담 제공"
    field = saved(client)
    assert field["value"] == "완료: 화면 시안. 예정: 상담 예약 기능."
    assert field["status"] == "edited" and "문항 보완 대화" in field["sources"]


def test_model_question_does_not_change_the_field():
    class Model:
        def generate(self, instruction, data, schema):
            return {"reply": "지금까지 만든 결과물이 있나요?", "value": ""}

    client = client_with(Model())
    before = saved(client)
    response = ask(client, "정리해줘")
    assert response.json()["answer"] == "지금까지 만든 결과물이 있나요?"
    assert saved(client) == before


def test_unavailable_model_falls_back_to_rules():
    class Down:
        def generate(self, *args, **kwargs):
            raise ModelServiceUnavailable("down")

    for model in (Down(), None):
        client = client_with(model)
        assert "구분해 주세요" in ask(client, "뭘 써야 하나요?").json()["answer"]
        assert ask(client, "화면 시안을 만들었고 상담 예약은 만들 예정").status_code == 200
        assert "화면 시안을 만들었고" in saved(client)["value"]


def test_downloads_answer_503_until_the_template_is_bundled():
    client = client_with(None)
    revision = client.get("/api/assistant/startup-plan").json()["revision"]
    for path in ("/api/assistant/startup-application/template",
                 f"/api/assistant/startup-application/download?revision={revision}"):
        response = client.get(path)
        assert response.status_code == 503 and "준비 중" in response.json()["detail"]
