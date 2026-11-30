# Local Qwen retrieval

Install `api/requirements-embeddings-local.txt` in the API virtual environment. Download
`Qwen/Qwen3-Embedding-0.6B` into `api/.model-cache` once (the smoke command already did this locally).
Runtime uses the cached model offline, CPU, two threads, 2048 tokens, normalized 1024-dimensional vectors.
Documents receive title plus quote; queries receive the English retrieval instruction.

From `api`:

```powershell
.venv/Scripts/python.exe -X utf8 -u -m app.career.run_qwen_pipeline
```

Each batch commits to ignored `api/qwen-vectors.db`. Restarting skips existing content-derived IDs.
Gemini vectors in career.db are preserved. Expired section IDs are ignored by retrieval.
The job explicitly selects local career.db; it never writes the AWS database.

To select Qwen in the API process environment before starting the existing API server:

```powershell
$env:CAREER_EMBEDDING_PROVIDER='qwen'
```

The API must run on the machine containing the optional dependencies, model cache and vector cache.
Adding a setting to api/.env alone does not ensure every server launcher reads it.
Deployment must separately provision those files/dependencies; they are not pushed with source.

Qwen defaults to semantic retrieval after the A2 comparison. Explicit hybrid experiments
combine BM25 and Qwen ranks using RRF (k=60). Other embedding providers retain hybrid defaults.
Exact SQLD/SQLP/ADsP/ADP requests promote postings with literal source-body evidence.
The Qwen .4 candidate
cutoff is provisional, not a confidence probability or an empirically optimized threshold.
Encoder failures fall back to lexical retrieval. Search retains original citation/version checks.
Eligibility and deadlines remain downstream responsibilities, not embedding similarity judgments.

`evaluate_search` writes api/retrieval-evaluation.json. The current set has 30 questions and
374 excerpt judgments; see RETRIEVAL_EVALUATION_STATUS.md for unknown/excluded cases.
`python -m app.career.tune_retrieval` compares 108 fusion configurations on the development split,
then reports validation results. Its experiment compares fusion before credential promotion;
the final exact-credential postprocessing has supplementary regression/smoke tests, not a new
independent full-corpus quality result. See QWEN_A2_RESULTS.md.

Vector lookup uses an in-memory float32 matrix with file-change invalidation. Startup warming,
high concurrency and deployment scalability still require measurement. Avoid multiple full embedding jobs at once.
