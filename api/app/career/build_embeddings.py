"""Resumable local embedding job. Never logs keys or source text."""
import argparse
import json
import os
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--provider", choices=["gemini", "qwen"], default="gemini")
    parser.add_argument("--batch-size", type=int, default=24)
    parser.add_argument("--interval", type=float, default=65)
    args = parser.parse_args()
    if args.interval < 0:
        parser.error("interval must be nonnegative")
    api = Path(__file__).resolve().parents[2]
    os.environ["CAREER_EMBEDDING_PROVIDER"] = args.provider
    if args.provider == "qwen":
        os.environ.setdefault("HF_HOME", str(api / ".model-cache"))
    env = api / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key in {"GEMINI_API_KEY", "CAREER_EMBEDDING_MODEL", "CAREER_EMBEDDING_DIMENSIONS"}:
                os.environ.setdefault(key, value.strip().strip('"').strip("'"))
    # This command intentionally cannot write the remote account/public database.
    os.environ["CAREER_DATABASE_URL"] = "sqlite:///" + (api / "career.db").as_posix()
    from .embeddings import configured_embeddings, EmbeddingUnavailable
    from .opportunity_search import OpportunitySearch
    from ..career_db import CareerSessionLocal, Posting
    from ..assistant.service_data import ServiceCareerData
    model = configured_embeddings()
    if model is None:
        parser.error("GEMINI_API_KEY is missing in api/.env or environment")

    class Retrying:
        def __init__(self):
            self.model, self.dimensions = model.model, model.dimensions

        def embed(self, texts):
            for attempt in range(5):
                try:
                    return model.embed(texts)
                except EmbeddingUnavailable as error:
                    if error.quotas:
                        print(json.dumps(dict(event="quota", quotas=error.quotas)), flush=True)
                    if any("perday" in str(q).lower().replace("_", "") for q in error.quotas):
                        raise
                    if attempt == 4 or error.status in {400, 401, 403, 404}:
                        raise
                    delay = max(error.retry_after or 0, min(300, 65 * 2 ** attempt) if error.status == 429 else min(60, 5 * 2 ** attempt))
                    print(json.dumps(dict(event="retry", status=error.status, attempt=attempt + 1, wait_seconds=delay)), flush=True)
                    time.sleep(delay)

    started = time.monotonic()
    def progress(done, total):
        print(json.dumps(dict(event="progress", done=done, pending=total,
                              elapsed_seconds=round(time.monotonic() - started))), flush=True)
        if done and done < total:
            time.sleep(args.interval)

    data = ServiceCareerData(CareerSessionLocal, Posting, lambda _: None)
    search = OpportunitySearch(CareerSessionLocal, data.public_postings,
                               model if args.provider == "qwen" else Retrying())
    try:
        count = search.index_embeddings(args.batch_size, limit=args.limit, progress=progress)
    except (EmbeddingUnavailable, KeyboardInterrupt):
        print(json.dumps(dict(event="stopped", message="Committed batches retained; rerun to resume.")), flush=True)
        raise SystemExit(1) from None
    print(json.dumps(dict(event="complete", embedded=count, model=model.model, dimensions=model.dimensions)), flush=True)


if __name__ == "__main__":
    main()
