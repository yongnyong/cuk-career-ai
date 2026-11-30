from app.career.retrieval_ranking import FusionConfig, fuse


def test_credential_or_and_negative_requests_keep_their_meaning():
    from types import SimpleNamespace
    from app.career.retrieval_ranking import explicit_credential_evidence
    sections = [SimpleNamespace(id='sqld', section_id='body:0', quote='SQLD 우대'),
                SimpleNamespace(id='adsp', section_id='body:0', quote='ADsP 우대')]
    assert set(explicit_credential_evidence('SQLD 또는 ADsP', sections)) == {'sqld', 'adsp'}
    assert explicit_credential_evidence('SQLD 및 ADsP', sections) == {}
    assert explicit_credential_evidence('SQLD 없이 지원', sections) == {}


def test_semantic_support_gate_removes_lexical_homonym():
    ordered, _ = fuse(['restaurant', 'model'], ['model'], FusionConfig(require_semantic_support=True))
    assert ordered == ['model']


def test_weight_and_candidate_limit_are_applied_deterministically():
    ordered, _ = fuse(['keyword', 'tail'], ['semantic'], FusionConfig(semantic_weight=3, candidate_limit=1))
    assert ordered == ['semantic', 'keyword']


def test_semantic_only_keeps_posting_order():
    assert fuse([], ['first', 'second'], FusionConfig())[0] == ['first', 'second']
