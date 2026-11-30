"""In-process FastAPI search benchmark with an isolated database and fixed identity."""
import json
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from time import perf_counter
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from ..career_db import CareerBase
from ..assistant.router import make_router
from .opportunity_search import OpportunitySearch
from .qwen_embeddings import QwenEmbeddings
from .search_startup import prepare_search


def main():
    root = Path(__file__).resolve().parents[2]
    with sqlite3.connect(f"file:{(root / 'career.db').as_posix()}?mode=ro", uri=True) as db:
        rows = [json.loads(r[0]) for r in db.execute('SELECT data FROM postings') if r[0]]
    with tempfile.TemporaryDirectory(prefix='api-search-benchmark-') as temp:
        engine = create_engine('sqlite:///' + str(Path(temp) / 'index.db'), connect_args={'check_same_thread': False})
        CareerBase.metadata.create_all(engine)
        search = OpportunitySearch(sessionmaker(engine), lambda: rows, QwenEmbeddings(), version=lambda: 1)
        startup = {}
        @asynccontextmanager
        async def lifespan(app):
            startup.update(prepare_search(search))
            yield
        app = FastAPI(lifespan=lifespan)
        app.include_router(make_router(lambda: SimpleNamespace(id='benchmark'),
            SimpleNamespace(data=SimpleNamespace(search=search))))
        queries = ['SQLD 데이터 분석', '심리검사 상담', '모델 서빙 AI', 'Python 머신러닝', '컴퓨터활용능력']
        groups = []
        with TestClient(app) as client:
            for workers in (1, 2, 4):
                def request(i):
                    started = perf_counter()
                    response = client.post('/api/assistant/opportunity-search', json={
                        'query': queries[i % 5] + f' 목표{workers}-{i}', 'kind': 'employment', 'limit': 3})
                    response.raise_for_status()
                    return perf_counter()-started, response.json()['mode']
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    samples = list(pool.map(request, range(30)))
                values = sorted(v for v, _ in samples)
                group = dict(concurrency=workers, requests=30, p50Seconds=median(values),
                    p95Seconds=values[28], errors=0, modes=sorted({m for _, m in samples}), samplesSeconds=values)
                groups.append(group)
                print(json.dumps({k: v for k, v in group.items() if k != 'samplesSeconds'}), flush=True)
        report = dict(scope='FastAPI TestClient, fixed identity and unchanged posting version cache; excludes TCP, auth, startup catalog and browser',
                      startup=startup, groups=groups)
        output = root / '.collection/api-search-benchmark.json'
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(report, indent=2), encoding='utf-8')
        engine.dispose()


if __name__ == '__main__':
    main()
