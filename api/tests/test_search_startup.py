from types import SimpleNamespace
from app.career.search_startup import prepare_search
from app.career.embeddings import EmbeddingUnavailable


def test_failed_encoder_is_disabled_until_restart():
    def fail(*args):
        raise EmbeddingUnavailable("offline")
    search = SimpleNamespace(embeddings=SimpleNamespace(default_retrieval="semantic", scores=fail),
                             refresh=lambda: ([], False))
    assert prepare_search(search)["status"] == "degraded"
    assert search.embeddings is None


def test_warmup_uses_serving_index_and_encoder():
    seen = []
    search = SimpleNamespace(embeddings=SimpleNamespace(default_retrieval="semantic",
        scores=lambda ids, query: seen.append(ids)), refresh=lambda: ([SimpleNamespace(id="source")], False))
    assert prepare_search(search)["status"] == "ready"
    assert seen == [{"source"}]


def test_incomplete_vectors_degrade_instead_of_serving_partial_semantics():
    search = SimpleNamespace(embeddings=SimpleNamespace(default_retrieval="semantic", covers=lambda ids: False),
                             refresh=lambda: ([SimpleNamespace(id="missing")], False))
    assert prepare_search(search)["status"] == "degraded"
    assert search.embeddings is None
