"""Benchmark an isolated index using public postings; never rewrite serving sections."""
import argparse
import json
import sqlite3
import tempfile
from pathlib import Path
from time import perf_counter
from statistics import median
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from ..career_db import CareerBase
from .opportunity_search import OpportunitySearch
from .qwen_embeddings import QwenEmbeddings
from .search_startup import prepare_search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    with sqlite3.connect(f"file:{(root / 'career.db').as_posix()}?mode=ro", uri=True) as db:
        rows = [json.loads(row[0]) for row in db.execute("SELECT data FROM postings") if row[0]]
    with tempfile.TemporaryDirectory(prefix="search-benchmark-") as temp:
        engine = create_engine("sqlite:///" + str(Path(temp) / "index.db"))
        CareerBase.metadata.create_all(engine)
        search = OpportunitySearch(sessionmaker(engine), lambda: rows, QwenEmbeddings())
        startup = prepare_search(search)
        timings, examples = [], []
        queries = ["SQLD 데이터 분석", "심리검사 상담", "모델 서빙 AI", "Python 머신러닝", "컴퓨터활용능력"]
        for i in range(30):
            query = queries[i % len(queries)] + (f" 목표{i}" if i < 25 else "")
            started = perf_counter()
            result = search.search(query, "employment", limit=3)
            timings.append(perf_counter() - started)
            if i < 5:
                examples.append({"query": query, "mode": result["mode"], "hits": result["hits"]})
        report = {"scope": "isolated search function, not HTTP; employment only",
                  "startup": startup, "requests": len(timings), "p50Seconds": median(timings),
                  "p95Seconds": sorted(timings)[28], "samplesSeconds": timings, "examples": examples}
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in report.items() if k not in {"samplesSeconds", "examples"}}))
        engine.dispose()


if __name__ == "__main__":
    main()
