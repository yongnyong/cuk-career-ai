"""Exercise one disposable demo team against the local server, never real accounts."""
import json
from pathlib import Path
import uuid
import requests


def main():
    session = requests.Session()
    session.headers['x-demo-id'] = 'demo-goods-completion'
    base = 'http://127.0.0.1:8000/api/assistant'
    def call(path, method='GET', body=None):
        response = session.request(method, base + path, json=body, timeout=90)
        response.raise_for_status()
        return response.json()
    chat = call('/chat', 'POST', dict(mode='startup_intake', conversationId='main', requestId=uuid.uuid4().hex,
        message='동아리 학생들을 위한 동아리 굿즈를 만들고 있어. 시제품이 있고 동아리 학생에게 보여주며 반응을 확인할 거야.'))
    initial = call('/startup-plan')
    plan = initial['plan']
    assert plan and plan['idea'], 'Intake did not preserve the product idea'
    node = next(n for n in plan['nodes'] if n['active'] and not n['completed'] and not n.get('requires'))
    completed = call('/startup-plan', 'PATCH', dict(revision=initial['revision'], node_id=node['id'], completed=True))
    changed = call('/chat', 'POST', dict(mode='startup_intake', conversationId='main', requestId=uuid.uuid4().hex,
        message='이제 교내 창업경진대회에 낼래'))
    current = call('/startup-plan')
    assert any(n['id'] == node['id'] and n['completed'] for n in current['plan']['nodes'])
    draft = call('/startup-application', 'POST', dict(revision=current['revision'], action='generate'))
    assert draft['plan']['application']['fields']['problem']['status'] == 'missing'
    other = requests.Session()
    other.headers['x-demo-id'] = 'demo-other-completion'
    response = other.get(base + '/startup-plan', timeout=20)
    response.raise_for_status()
    assert response.json()['plan'] is None
    report = dict(scope='live local API, disposable demo cookie; not signup/browser or independent model evaluation',
        intakeAnswer=chat['answer'], idea=plan['idea'], firstQuest=node['title'],
        generationStatus=plan.get('generation_status'), completedPreserved=True,
        changedGoal=current['plan']['goal'], changedAnswer=changed['answer'], otherAccountIsolated=True,
        application=draft['plan']['application'])
    path = Path(__file__).resolve().parents[2] / '.collection/live-startup-smoke.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'application'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
