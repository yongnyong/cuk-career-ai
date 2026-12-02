"""Personal assistant edits the same form using shared user memory and history."""
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.assistant.contracts import ChatResult, Conversation, Fact, Profile, Screen, Turn
from app.assistant.router import make_router
from app.assistant.service import AssistantService
from app.assistant.service_data import MemoryAssistantStore
from app.assistant.startup_application import ApplicationRequest, apply_request
from app.assistant.startup_plan import StartupPlan, update_plan


def client_fixture(model):
    store = MemoryAssistantStore()
    identity = SimpleNamespace(id="alice")
    state = store.get_state('alice')
    state.startup_plan = apply_request(update_plan(StartupPlan(), {'idea': '대학생 진로 AI'}),
                                     ApplicationRequest(revision=0, action='generate'))
    state.startup_plan.application.feedback = '학생들이 준비 순서를 알기 어렵다고 답변했다.'
    state.memory = [Fact(id='interview', kind='project', value='대학생 5명과 인터뷰 완료', source='user_claim')]
    state.conversations['main'] = Conversation(turns=[Turn(timestamp=datetime.now(timezone.utc),
        message='인터뷰에서 학생들이 준비 순서를 어렵게 느낀다고 했어.',
        result=ChatResult(answer='고객 문제를 확인하셨군요.', conversation_id='main'), context=Screen(page='home'))])
    store.save_state('alice', state)
    app = FastAPI()
    service = AssistantService(store=store, model=model, data=SimpleNamespace(get_profile=lambda _: Profile()))
    app.include_router(make_router(lambda: identity, service))
    return TestClient(app), store, identity


def request(client, message, request_id='edit1', field='problem', revision=None):
    if revision is None:
        revision = client.get('/api/assistant/startup-plan').json()['revision']
    return client.post('/api/assistant/chat', json={
        'message': message, 'conversationId': 'main', 'requestId': request_id,
        'context': {'page': 'tree', 'applicationField': field, 'applicationRevision': revision}})


def test_shared_memory_history_edit_download_and_idempotency():
    class Model:
        calls = 0
        def generate(self, instruction, data, schema):
            self.calls += 1
            evidence = {e['id']: e['text'] for e in data['evidence']}
            assert '대학생 5명' in evidence['memory:interview']
            assert '준비 순서' in evidence['turn:0']
            assert '준비 순서' in evidence['feedback']
            assert data['question'] == '문제 인식(Problem)'
            return {'answer': '기억과 인터뷰 내용을 바탕으로 정리했어요.', 'update': True,
                    'value': '대학생 5명과의 인터뷰에서 진로 준비 순서를 정하기 어렵다는 문제를 확인했습니다.',
                    'source_ids': ['memory:interview', 'turn:0']}
    model = Model()
    client, store, identity = client_fixture(model)
    before = client.get('/api/assistant/startup-plan').json()
    response = request(client, '기억하는 인터뷰 내용을 바탕으로 문제 인식을 작성해줘.', revision=before['revision'])
    assert response.status_code == 200, response.text
    assert response.json()['startupPlanUpdated']
    after = client.get('/api/assistant/startup-plan').json()
    value = after['plan']['application']['fields']['problem']['value']
    assert value.startswith('대학생 5명과의 인터뷰')
    assert '작성해줘' not in value
    assert after['plan']['application']['fields']['growth'] == before['plan']['application']['fields']['growth']
    history = client.get('/api/assistant/conversations/main').json()['messages']
    assert len(history) == 2 and value in history[-1]['result']['answer']
    assert client.get('/api/assistant/startup-application/download', params={'revision': after['revision']}).status_code == 200
    retry = request(client, '기억하는 인터뷰 내용을 바탕으로 문제 인식을 작성해줘.', revision=before['revision'])
    assert retry.status_code == 200 and model.calls == 1
    identity.id = 'bob'
    assert request(client, '이전 인터뷰로 작성해줘.').status_code == 409
    assert model.calls == 1


def test_question_preserves_field_and_next_edit_uses_new_revision():
    class Model:
        calls = 0
        def generate(self, instruction, data, schema):
            self.calls += 1
            if self.calls == 1:
                return {'answer': '어떤 수익 방식을 검토 중인가요?', 'update': False, 'value': '', 'source_ids': []}
            return {'answer': '가설로 구분해서 반영했어요.', 'update': True,
                    'value': '대학 구독형 수익 모델을 가설로 검토 중입니다.', 'source_ids': ['request']}
    client, _, _ = client_fixture(Model())
    assert request(client, '성장전략은 어떻게 써?', field='growth').status_code == 200
    snapshot = client.get('/api/assistant/startup-plan').json()
    assert snapshot['plan']['application']['fields']['growth']['value'] == ''
    assert request(client, '대학 구독형을 가설로 검토 중이야. 반영해줘.', 'edit2', field='growth').status_code == 200
    assert '가설' in client.get('/api/assistant/startup-plan').json()['plan']['application']['fields']['growth']['value']
    assert request(client, '다시 써줘.', 'edit3', revision=0).status_code == 409


def test_bad_model_sources_leave_form_and_history_unchanged():
    class Model:
        def generate(self, *args):
            return {'answer': '완료', 'update': True, 'value': '고객 100명 확보', 'source_ids': ['invented']}
    client, _, _ = client_fixture(Model())
    before = client.get('/api/assistant/startup-plan').json()
    assert request(client, '문제 인식을 작성해줘.').status_code == 502
    assert client.get('/api/assistant/startup-plan').json() == before
    assert len(client.get('/api/assistant/conversations/main').json()['messages']) == 1


def test_concurrent_manual_save_is_not_overwritten_by_model():
    class Model:
        def generate(self, *args):
            state = store.get_state('alice')
            state.startup_plan = apply_request(state.startup_plan,
                ApplicationRequest(revision=state.revision, action='save', values={'problem': '다른 창에서 저장한 내용'}))
            store.save_state('alice', state)
            return {'answer': '수정', 'update': True, 'value': '모델이 늦게 만든 내용', 'source_ids': ['request']}
    client, store, _ = client_fixture(Model())
    assert request(client, '다시 써줘.').status_code == 409
    snapshot = client.get('/api/assistant/startup-plan').json()
    assert snapshot['plan']['application']['fields']['problem']['value'] == '다른 창에서 저장한 내용'
