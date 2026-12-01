"""Isolated experimental role index. Never writes the serving search tables."""
import hashlib
import json
import sqlite3
import math
from pathlib import Path
from .qwen_embeddings import QwenEmbeddings

NAMESPACE = 'role-cell-v2-context1'


def valid_vector(vector, dimensions=None):
    return (isinstance(vector, (list, tuple)) and bool(vector)
            and (dimensions is None or len(vector) == dimensions)
            and all(type(value) in (int, float) and math.isfinite(value) for value in vector))


class RoleIndex:
    def __init__(self, path, encoder=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables:
                if 'role_index_meta' not in tables or db.execute(
                    'SELECT namespace FROM role_index_meta').fetchall() != [(NAMESPACE,)]:
                    raise ValueError('Refusing to modify a database outside the role index namespace')
            else:
                db.execute('CREATE TABLE role_index_meta(namespace TEXT NOT NULL)')
                db.execute('INSERT INTO role_index_meta VALUES(?)', (NAMESPACE,))
                db.execute('CREATE TABLE role_documents(id TEXT PRIMARY KEY, data TEXT NOT NULL)')
        self.encoder = encoder or QwenEmbeddings(self.path)

    def build(self, posting_id, chunks, *, batch_size=8):
        if batch_size < 1:
            raise ValueError('batch_size must be positive')
        documents = []
        for chunk in chunks:
            data = dict(chunk, postingId=posting_id, indexNamespace=NAMESPACE)
            # Context format changes require a new namespace and vector identity.
            text = f"직무: {chunk['roleTitle']}\n조건 유형: {chunk['conditionType']}\n{chunk['quote']}"
            identity = hashlib.sha256((NAMESPACE + json.dumps(data, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()
            documents.append((identity, data, text))
        # Keep the previous published documents until every pending batch is ready.
        existing = self.encoder.stored({d[0] for d in documents})
        existing = {i: v for i, v in existing.items()
                    if valid_vector(v, getattr(self.encoder, 'dimensions', None))}
        pending = [d for d in documents if d[0] not in existing]
        for start in range(0, len(pending), batch_size):
            batch = pending[start:start + batch_size]
            # Complete cells are required: silently truncating a long condition is unsafe.
            from .embeddings import EmbeddingUnavailable
            vectors = getattr(self.encoder, 'embed_complete', self.encoder.embed)([d[2] for d in batch])
            if len(vectors) != len(batch):
                raise EmbeddingUnavailable('Role vector count mismatch')
            if any(not valid_vector(v, getattr(self.encoder, 'dimensions', None)) for v in vectors):
                raise EmbeddingUnavailable('Invalid role vector dimensions or values')
            self.encoder.save([(d[0], v) for d, v in zip(batch, vectors)])
        with sqlite3.connect(self.path) as db:
            previous = [(identity, json.loads(data)) for identity, data in db.execute('SELECT id,data FROM role_documents')]
            db.executemany('DELETE FROM role_documents WHERE id=?',
                           [(i,) for i, d in previous if d['postingId'] == posting_id])
            db.executemany('INSERT OR REPLACE INTO role_documents VALUES(?,?)',
                           [(i, json.dumps(d, ensure_ascii=False)) for i, d, _ in documents])
        return dict(documents=len(documents), embedded=len(pending), namespace=NAMESPACE)

    def search(self, query, limit=5):
        with sqlite3.connect(self.path) as db:
            documents = {i: json.loads(d) for i, d in db.execute('SELECT id,data FROM role_documents')}
        scores = self.encoder.scores(set(documents), query)
        return [dict(documents[i], evidenceId=i, score=score, indexNamespace=NAMESPACE)
                for i, score in sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]]
