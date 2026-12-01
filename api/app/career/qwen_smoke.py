"""Small, isolated Qwen retrieval experiment using public posting paragraphs."""
import json
import re
import sqlite3
import time
from pathlib import Path


def main():
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(2)
    api = Path(__file__).resolve().parents[2]
    patterns = [r"머신러닝|딥러닝|LLM", r"심리상담|심리검사|내담자", r"사업계획서|시제품"]
    docs, seen = [], set()
    with sqlite3.connect((api / "career.db").as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("SELECT id,posting_id,title,quote,kind FROM opportunity_search_sections ORDER BY id").fetchall()
    for index, pattern in enumerate(patterns):
        count = 0
        for identity, pid, title, quote, kind in rows:
            if pid in seen or (index == 2 and kind != "startup") or not re.search(pattern, quote, re.I):
                continue
            seen.add(pid)
            docs.append(dict(id=identity, posting_id=pid, title=title, quote=quote, kind=kind))
            count += 1
            if count == 6:
                break
    if not docs:
        raise SystemExit("No source paragraphs available")
    print(json.dumps(dict(event="loading", documents=len(docs), threads=2)), flush=True)
    started = time.monotonic()
    model = SentenceTransformer("Qwen/Qwen3-Embedding-0.6B", device="cpu",
                                tokenizer_kwargs={"padding_side": "left"})
    model.max_seq_length = 2048
    loaded = time.monotonic()
    vectors = model.encode([d["title"] + "\n" + d["quote"] for d in docs],
                           batch_size=2, normalize_embeddings=True, show_progress_bar=False)
    encoded = time.monotonic()
    queries = ["머신러닝 모델 개발과 평가를 하는 AI 신입 직무",
               "심리검사와 내담자 상담 업무", "시제품 제작비를 지원받을 수 있는 창업 공고"]
    prompt = "Instruct: Retrieve job or startup support posting passages relevant to the user's goal.\nQuery: "
    qvectors = model.encode(queries, prompt=prompt, batch_size=1,
                            normalize_embeddings=True, show_progress_bar=False)
    results = []
    for query, vector in zip(queries, qvectors):
        scores = vectors @ vector
        ranking = sorted(range(len(docs)), key=lambda i: -float(scores[i]))[:3]
        results.append(dict(query=query, hits=[dict(title=docs[i]["title"], posting_id=docs[i]["posting_id"],
                                                   score=round(float(scores[i]), 4)) for i in ranking]))
    output = dict(model="Qwen/Qwen3-Embedding-0.6B", device="cpu", documents=len(docs),
                  dimensions=int(vectors.shape[1]), load_seconds=round(loaded-started, 2),
                  document_seconds=round(encoded-loaded, 2), query_seconds=round(time.monotonic()-encoded, 2),
                  results=results, note="Small curated candidate set; not a full-corpus quality benchmark.")
    # Separate experiment file: existing Gemini vectors are never overwritten.
    with sqlite3.connect(api / "qwen-experiment.db") as db:
        db.execute("CREATE TABLE IF NOT EXISTS vectors(id TEXT PRIMARY KEY, model TEXT, data TEXT, vector TEXT)")
        for doc, vector in zip(docs, vectors):
            db.execute("INSERT OR REPLACE INTO vectors VALUES(?,?,?,?)", (doc["id"], output["model"],
                        json.dumps(doc, ensure_ascii=False), json.dumps(vector.tolist())))
        db.execute("CREATE TABLE IF NOT EXISTS runs(result TEXT)")
        db.execute("INSERT INTO runs VALUES(?)", (json.dumps(output, ensure_ascii=False),))
    print(json.dumps(output, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
