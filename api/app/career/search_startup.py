"""Prepare the serving search instance before accepting user requests."""
from time import perf_counter
from .embeddings import EmbeddingUnavailable


def prepare_search(search):
    started = perf_counter()
    state = "ready"
    if getattr(search.embeddings, "default_retrieval", None) == "semantic":
        try:
            sections, _ = search.refresh()
            ids = {section.id for section in sections}
            if hasattr(search.embeddings, 'covers') and not search.embeddings.covers(ids):
                raise EmbeddingUnavailable('Serving index vectors are incomplete')
            search.embeddings.scores(ids, "검색 준비")
        except (EmbeddingUnavailable, OSError, ValueError):
            # Retry only after restarting; don't repeatedly load a failed model.
            search.embeddings = None
            state = "degraded"
    return {"status": state, "startupSeconds": round(perf_counter() - started, 3)}
