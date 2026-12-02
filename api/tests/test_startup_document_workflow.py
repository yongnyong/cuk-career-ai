"""One saved draft shared by document edits, targeted conversation and download."""
from io import BytesIO
from types import SimpleNamespace

import olefile
import zlib
import struct
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.assistant.router import make_router
from app.assistant.service_data import MemoryAssistantStore
from app.assistant.startup_plan import StartupPlan, update_plan
from app.assistant.startup_application import LABELS
from app.assistant.startup_application_export import verify_original_preserved, TEMPLATE, export_hwp


def test_strict_paragraph_validation_rejects_stale_line_counts():
    from app.assistant.startup_application_export import _verify_paragraph_counts
    with olefile.OleFileIO(TEMPLATE) as doc:
        compressed = doc.openstream('BodyText/Section0').read()
    _verify_paragraph_counts(compressed)
    raw = bytearray(zlib.decompress(compressed, -15))
    # First record is PARA_HEADER. Simulate the stale count left by clearing
    # a multiline placeholder without updating its header.
    struct.pack_into('<H', raw, 4 + 16, 3)
    compressor = zlib.compressobj(wbits=-15)
    broken = compressor.compress(raw) + compressor.flush()
    with pytest.raises(ValueError, match='paragraph header count'):
        _verify_paragraph_counts(broken)


def test_missing_values_are_blank_and_inserted_text_is_black():
    from app.assistant.startup_application import ApplicationRequest, apply_request
    from app.assistant.startup_application_export import _docinfo_records
    plan = apply_request(update_plan(StartupPlan(), {
        'idea': '대학생 진로 AI', 'format': '맞춤 트리와 공고 추천',
        'customer': '대학생', 'problem': '준비 순서가 어렵다', 'strengths': '웹 개발',
        'goal': '이번 달 인터뷰 완료',
    }), ApplicationRequest(revision=0, action='generate'))
    assert '현재 목표' not in plan.application.fields['solution'].value
    assert '이번 달 인터뷰 완료' not in plan.application.fields['solution'].value
    result = export_hwp(plan)
    text = body_text(result)
    for example in ('@', '2000000000', '010-0000-0000', '000학과'):
        assert example not in text
    assert '성장전략' in text and '서명' in text
    with olefile.OleFileIO(BytesIO(result)) as doc:
        # Strict HWP readers require added character styles to remain children
        # of ID_MAPPINGS, just like the template's existing level-1 styles.
        raw = zlib.decompress(doc.openstream('DocInfo').read(), -15)
        offset = 0
        while offset < len(raw):
            header, = struct.unpack_from('<I', raw, offset)
            offset += 4
            size = header >> 20
            if size == 4095:
                size, = struct.unpack_from('<I', raw, offset)
                offset += 4
            if header & 1023 == 21:
                assert (header >> 10) & 1023 == 1
            offset += size
        shapes = [value for tag, value in _docinfo_records(doc.openstream('DocInfo').read()) if tag == 21]
        records = _docinfo_records(doc.openstream('BodyText/Section0').read())
    target_paragraph = False
    checked = 0
    for tag, value in records:
        if tag == 66:
            target_paragraph = False
        elif tag == 67:
            target_paragraph = '대학생 진로 AI' in value.decode('utf-16-le') or '맞춤 트리' in value.decode('utf-16-le')
        elif tag == 68 and target_paragraph:
            for offset in range(0, len(value), 8):
                shape_id, = struct.unpack_from('<I', value, offset + 4)
                assert shapes[shape_id][52:56] == bytes(4)
            checked += 1
    assert checked >= 2


def body_text(contents):
    with olefile.OleFileIO(BytesIO(contents)) as doc:
        raw = zlib.decompress(doc.openstream('BodyText/Section0').read(), -15)
    parts, offset = [], 0
    while offset < len(raw):
        header, = struct.unpack_from('<I', raw, offset)
        offset += 4
        size = header >> 20
        if size == 4095:
            size, = struct.unpack_from('<I', raw, offset)
            offset += 4
        if header & 1023 == 67:
            parts.append(raw[offset:offset+size].decode('utf-16-le').replace('\r','\n'))
        offset += size
    return '\n'.join(parts)


def test_partial_export_chat_manual_edit_revision_and_isolation(tmp_path):
    store = MemoryAssistantStore()
    identity = SimpleNamespace(id="alice")
    state = store.get_state(identity.id)
    state.startup_plan = update_plan(StartupPlan(), {"idea": "대학생 진로 AI", "strengths": "Python 웹 개발"})
    store.save_state(identity.id, state)
    class NeverGenerate:
        def generate(self, *args):
            raise AssertionError("Document operations must not regenerate quests")
    app = FastAPI()
    app.include_router(make_router(lambda: identity, SimpleNamespace(store=store, model=NeverGenerate())))
    with TestClient(app) as client:
        original = client.get('/api/assistant/startup-application/template')
        assert original.status_code == 200
        assert original.content == TEMPLATE.read_bytes()
        assert 'cuk-global-2026-template.hwp' in original.headers['content-disposition']
        def snapshot():
            return client.get('/api/assistant/startup-plan').json()
        def change(**values):
            return client.post('/api/assistant/startup-application', json={"revision": snapshot()['revision'], **values})
        def download(revision):
            return client.get('/api/assistant/startup-application/download', params={"revision": revision})
        first = change(action="generate")
        assert first.status_code == 200, first.text
        fields = first.json()['plan']['application']['fields']
        assert set(fields) == set(LABELS)
        assert fields['growth']['value'] == fields['representative']['value'] == ''
        assert 'Python' in fields['team']['value']
        partial = download(snapshot()['revision'])
        assert partial.status_code == 200
        assert partial.content.startswith(bytes.fromhex('d0cf11e0a1b11ae1'))
        verify_original_preserved(TEMPLATE.read_bytes(), partial.content)
        assert '대학생 진로 AI' in body_text(partial.content)
        assert fields['team_name']['value'] == ''
        assert change(action="chat", field_id="growth", message="어떻게 작성하나요?").status_code == 200
        assert snapshot()['plan']['application']['fields']['growth']['value'] == ''
        assert change(action="chat", field_id="growth", message="수익 모델은 대학 구독 계약을 가설로 검토 중입니다.").status_code == 200
        written = snapshot()
        assert download(first.json()['revision']).status_code == 409
        assert '대학 구독' in written['plan']['application']['fields']['growth']['value']
        # Web manual edits survive both regeneration and later conversation.
        assert change(action="save", values={"growth": "팀이 검토한 유료 구독 가설"}).status_code == 200
        assert change(action="generate").status_code == 200
        assert change(action="chat", field_id="growth", message="인터뷰 후 가격을 결정할 계획입니다.").status_code == 200
        exported = download(snapshot()['revision'])
        text = body_text(exported.content)
        assert '팀이 검토한 유료 구독 가설\n인터뷰 후 가격을 결정할 계획입니다.' in text
        assert '어떻게 작성하나요?' not in text
        assert '실현 가능성' in text and '팀 구성' in text and '서명' in text
        assert len(snapshot()['plan']['application']['messages']) == 6
        assert change(action="chat", field_id="growth", message="가격 가설 보류", replace=True).status_code == 200
        assert snapshot()['plan']['application']['fields']['growth']['value'] == '가격 가설 보류'
        assert change(action="chat", field_id="invented", message="x").status_code == 422
        identity.id = 'bob'
        assert download(snapshot()['revision']).status_code == 422
        assert snapshot()['plan'] is None


def test_original_template_long_input_and_stale_draft(tmp_path, monkeypatch):
    import hashlib
    from app.assistant import startup_application_export as module
    from app.assistant.startup_application import ApplicationRequest, apply_request
    source_hash = hashlib.sha256(TEMPLATE.read_bytes()).hexdigest()
    plan = apply_request(update_plan(StartupPlan(), {'idea':'반려동물 간식'}), ApplicationRequest(revision=0, action='generate'))
    plan = apply_request(plan, ApplicationRequest(revision=0, action='save', values={'growth':'가설 검증 계획 '*100}))
    with pytest.raises(ValueError, match='700자'):
        export_hwp(plan)
    assert hashlib.sha256(TEMPLATE.read_bytes()).hexdigest() == source_hash
    # Missing Node must fail explicitly instead of returning a converted file.
    plan = apply_request(plan, ApplicationRequest(revision=0, action='save', values={'growth':''}))
    monkeypatch.setenv('CAREER_HWP_NODE', 'missing-hwp-node-runtime')
    with pytest.raises(module.HwpExportUnavailable, match='Node.js'):
        export_hwp(plan)
