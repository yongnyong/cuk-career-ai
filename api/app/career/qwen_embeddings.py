"""Optional CPU Qwen encoder with a separate, resumable local vector cache."""
import json
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from threading import RLock

from .embeddings import EmbeddingUnavailable


class QwenEmbeddings:
    model = "Qwen/Qwen3-Embedding-0.6B"
    dimensions = 1024
    # Provisional candidate cutoff; evaluate ranking before treating it as confidence.
    min_similarity = .4
    default_retrieval = "semantic"

    def __init__(self, cache=None):
        self.cache = Path(cache or os.environ.get("CAREER_QWEN_CACHE", "") or
                          Path(__file__).resolve().parents[2] / "qwen-vectors.db")
        self.lock = RLock()
        self.encoder = None
        self.matrix_snapshot = None
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS vectors (id TEXT PRIMARY KEY, model TEXT NOT NULL, vector TEXT NOT NULL)")

    def connect(self):
        return sqlite3.connect(self.cache, timeout=30)

    def stored(self, ids):
        with self.connect() as db:
            return {identity: json.loads(vector) for identity, vector in
                    db.execute("SELECT id, vector FROM vectors WHERE model=?", (self.model,)) if identity in ids}

    def covers(self, ids):
        with self.connect() as db:
            stored = {r[0] for r in db.execute('SELECT id FROM vectors WHERE model=?', (self.model,))}
        return ids <= stored

    def save(self, pairs):
        with self.connect() as db:
            db.executemany("INSERT OR REPLACE INTO vectors VALUES(?,?,?)",
                           [(identity, self.model, json.dumps(vector)) for identity, vector in pairs])
        self.matrix_snapshot = None

    def scores(self, ids, text, *, cutoff=None):
        import numpy as np
        # File stamps invalidate on external commits as well as in-process writes.
        with self.lock:
            paths = (self.cache, Path(str(self.cache) + "-wal"))
            stamp = tuple((p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in paths)
            if self.matrix_snapshot is None or self.matrix_snapshot[0] != stamp:
                with self.connect() as db:
                    rows = db.execute("SELECT id, vector FROM vectors WHERE model=? ORDER BY id", (self.model,)).fetchall()
                names = [row[0] for row in rows]
                matrix = np.asarray([json.loads(row[1]) for row in rows], dtype=np.float32)
                self.matrix_snapshot = (stamp, names, matrix)
            _, names, matrix = self.matrix_snapshot
        if not names:
            return {}
        query = np.asarray(self.query(text), dtype=np.float32)
        values = matrix @ query
        return {name: float(score) for name, score in zip(names, values)
                if name in ids and np.isfinite(score) and score >= (self.min_similarity if cutoff is None else cutoff)}

    def embed(self, texts, *, query=False):
        try:
            with self.lock:
                if self.encoder is None:
                    os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[2] / ".model-cache"))
                    os.environ.setdefault("HF_HUB_OFFLINE", "1")
                    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
                    import torch
                    from sentence_transformers import SentenceTransformer
                    torch.set_num_threads(int(os.environ.get("CAREER_QWEN_THREADS", "2")))
                    self.encoder = SentenceTransformer(self.model, device="cpu", local_files_only=True)
                    self.encoder.max_seq_length = 2048
                prompt = "Instruct: Retrieve job or startup support posting passages relevant to the user's goal.\nQuery: " if query else ""
                return self.encoder.encode(texts, prompt=prompt, batch_size=2,
                    normalize_embeddings=True, show_progress_bar=False).tolist()
        except (ImportError, OSError, RuntimeError) as error:
            raise EmbeddingUnavailable("Local Qwen encoder unavailable") from error

    @lru_cache(maxsize=128)
    def query(self, text):
        return self.embed([text], query=True)[0]

    def embed_complete(self, texts):
        # Loading also configures the encoder token limit. Check before encoding
        # so a qualification at the end of a long cell is never silently lost.
        self.query("색인 준비")
        if any(len(self.encoder.tokenizer.encode(text, truncation=False)) > self.encoder.max_seq_length
               for text in texts):
            raise EmbeddingUnavailable("Role cell exceeds encoder token limit; review before indexing")
        return self.embed(texts)
