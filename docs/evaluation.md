# Evaluation

Every number below was produced by `backend/evaluation/run.py` on 2026-12-11 (Windows 11, Python 3.13, Postgres 16 + pgvector in Docker, single process) and is stored as JSON in `backend/evaluation/results/`. Nothing is estimated or rounded up. **Read the limitations before drawing conclusions**: the datasets are tiny, were written by the system's author, and were partly used for tuning.

```bash
cd backend
python -m evaluation.run --dataset sample_repo --e2e                                  # bundled fixture
python -m evaluation.run --dataset express --path /path/to/express --e2e              # checkout at commit 43fca52
python -m evaluation.run --dataset itsdangerous --path /path/to/itsdangerous --e2e    # checkout at commit 672971d
# select the configuration with env vars, e.g. EMBEDDING_PROVIDER=local-hash LLM_PROVIDER=local, and add --label <name>
```

## Setup (what was used)

| | |
|---|---|
| Embeddings, "lexical" runs | `local-hash` (`devmind-hash-v1`, 384-d): deterministic hashed bag of tokens. **Not semantic.** |
| Embeddings, "semantic" runs | `sentence-transformers/all-MiniLM-L6-v2` (384-d), CPU, via `EMBEDDING_PROVIDER=sentence-transformers`. |
| LLM, "extractive" runs | none (`LLM_PROVIDER=local`): answers are a labelled display of retrieved chunks. |
| LLM, "LLM" runs | Groq free tier, OpenAI-compatible API. `openai/gpt-oss-120b` for `sample_repo`; `openai/gpt-oss-20b` for `express` and `itsdangerous` (the 120b model's 200 000 tokens/day cap was exhausted by earlier runs, see below). `reasoning_effort=low`, temperature 0.1, `LLM_MAX_OUTPUT_TOKENS=2048`, `CONTEXT_MAX_CHARS=10000` (the default 24 000 exceeds Groq's 8 000 tokens/minute cap). Retrieval: top-8 chunks, rerank on. |
| Indexing | The real ingestion pipeline via `LocalDirSource` on local checkouts (the live GitHub path is verified separately, see README). |
| Datasets | `sample_repo`: 16 questions on the bundled ShopDemo fixture (Python/TS/JS/Java, 10 files, 40 chunks). `express`: 22 questions on expressjs/express @ `43fca52` (153 files, 517 chunks). `itsdangerous`: 13 questions on pallets/itsdangerous @ `672971d` (Python, 39 files, 198 chunks), added in this round as a second language/domain. Expected files/symbols/keywords were written by the system's author by reading the source: **not independent, not blind.** |

## Metrics

- **Recall@K** — fraction of the question's expected files present among the files of the top-K chunks. **MRR** — reciprocal rank of the first expected file (file level). **P@5** — share of the top-5 chunks from an expected file. **Symbol hit@5** — an expected symbol is among the top-5 chunks' symbols.
- **Citation accuracy** — share of citations whose file/line range exists in the index and matches the stored chunk. A *structural* check; near 1.0 by construction.
- **Citation relevance** — share of citations pointing at an expected file.
- **Unsupported-claim rate** — share of file paths / identifiers / line references **mentioned** in an answer that are not found in the retrieved evidence or index (`validate_citations`). It is a *mechanical* check for invented references, **not** a measure of factual correctness; an answer can be wrong without inventing a path.
- **Answer keyword coverage** — fraction of the question's `expected_keywords` that appear in the answer text (case-insensitive substring). A crude proxy for answer correctness. Note the keyword scorer is generous (e.g. the keyword "use" for "where is app.use?").
- Latencies in the retrieval tables are single-user wall-clock on a laptop. **LLM-run latencies (20–26 s p50 for express/itsdangerous, ~11 s for sample_repo) are dominated by waiting on Groq's per-minute token cap (the client honours `Retry-After`), not by model speed.**

## Retrieval results

### `sample_repo` (16 questions)


**sample_repo — local-hash (lexical, not semantic)** (16 questions, 10 files, 40 chunks)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.62 | 0.75 | 0.88 | 0.88 | 0.77 | 0.46 | 0.67 | 3 / 5 |
| keyword-only | 0.69 | 0.94 | 0.97 | 1.00 | 0.86 | 0.57 | 0.73 | 3 / 6 |
| hybrid (RRF) | 0.69 | 0.94 | 1.00 | 1.00 | 0.86 | 0.53 | 0.73 | 6 / 8 |
| hybrid + rerank | 0.72 | 0.97 | 0.97 | 1.00 | 0.86 | 0.55 | 0.87 | 11 / 12 |
| hybrid + rerank + query expansion | 0.72 | 0.97 | 0.97 | 1.00 | 0.86 | 0.55 | 0.93 | 11 / 15 |

Extractive end-to-end: citation accuracy 1.00 (96 citations), citation relevance 0.51.

**sample_repo — all-MiniLM-L6-v2 (semantic)** (16 questions, 10 files, 40 chunks)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.72 | 0.88 | 0.97 | 1.00 | 0.86 | 0.55 | 0.93 | 16 / 27 |
| keyword-only | 0.69 | 0.94 | 0.97 | 1.00 | 0.86 | 0.57 | 0.73 | 4 / 6 |
| hybrid (RRF) | 0.53 | 0.88 | 0.97 | 1.00 | 0.75 | 0.55 | 0.93 | 17 / 20 |
| hybrid + rerank | 0.72 | 0.97 | 0.97 | 1.00 | 0.86 | 0.58 | 0.93 | 21 / 49 |
| hybrid + rerank + query expansion | 0.72 | 0.97 | 0.97 | 1.00 | 0.86 | 0.58 | 0.93 | 24 / 27 |

Extractive end-to-end: citation accuracy 1.00 (96 citations), citation relevance 0.52.



### `express` (22 questions)

**express — local-hash (lexical, not semantic)** (22 questions, 153 files, 517 chunks)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.50 | 0.82 | 0.91 | 0.91 | 0.67 | 0.36 | 0.70 | 5 / 14 |
| keyword-only | 0.55 | 0.73 | 0.82 | 0.82 | 0.65 | 0.34 | 0.65 | 15 / 23 |
| hybrid (RRF) | 0.59 | 0.82 | 0.86 | 0.86 | 0.70 | 0.36 | 0.80 | 19 / 25 |
| hybrid + rerank | 0.64 | 0.91 | 0.91 | 0.95 | 0.76 | 0.41 | 0.85 | 46 / 59 |
| hybrid + rerank + query expansion | 0.68 | 0.91 | 0.91 | 0.95 | 0.79 | 0.41 | 0.85 | 45 / 56 |

Extractive end-to-end: citation accuracy 1.00 (121 citations), citation relevance 0.41.

**express — all-MiniLM-L6-v2 (semantic)** (22 questions, 153 files, 517 chunks)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.55 | 0.82 | 0.91 | 0.91 | 0.68 | 0.46 | 0.75 | 26 / 30 |
| keyword-only | 0.55 | 0.73 | 0.82 | 0.82 | 0.65 | 0.34 | 0.65 | 17 / 44 |
| hybrid (RRF) | 0.59 | 0.86 | 0.95 | 0.95 | 0.74 | 0.47 | 0.90 | 52 / 66 |
| hybrid + rerank | 0.73 | 0.91 | 0.95 | 1.00 | 0.83 | 0.47 | 0.85 | 108 / 136 |
| hybrid + rerank + query expansion | 0.77 | 0.91 | 0.95 | 1.00 | 0.85 | 0.47 | 0.85 | 119 / 165 |

Extractive end-to-end: citation accuracy 1.00 (122 citations), citation relevance 0.47.


### `itsdangerous` (13 questions, Python)

**itsdangerous — local-hash (lexical, not semantic)** (13 questions, 39 files, 198 chunks)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.46 | 0.73 | 0.88 | 0.88 | 0.67 | 0.49 | 0.67 | 6 / 11 |
| keyword-only | 0.42 | 0.69 | 0.77 | 0.88 | 0.59 | 0.42 | 0.75 | 11 / 24 |
| hybrid (RRF) | 0.50 | 0.88 | 0.88 | 0.96 | 0.74 | 0.48 | 0.83 | 16 / 21 |
| hybrid + rerank | 0.85 | 0.96 | 0.96 | 1.00 | 0.95 | 0.71 | 0.83 | 33 / 52 |
| hybrid + rerank + query expansion | 0.85 | 0.96 | 0.96 | 1.00 | 0.95 | 0.72 | 0.83 | 32 / 36 |

Extractive end-to-end: citation accuracy 1.00 (77 citations), citation relevance 0.64.

**itsdangerous — all-MiniLM-L6-v2 (semantic)** (13 questions, 39 files, 198 chunks)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.69 | 0.85 | 0.92 | 1.00 | 0.84 | 0.65 | 0.58 | 51 / 107 |
| keyword-only | 0.42 | 0.69 | 0.77 | 0.88 | 0.59 | 0.42 | 0.75 | 18 / 33 |
| hybrid (RRF) | 0.58 | 0.92 | 1.00 | 1.00 | 0.76 | 0.55 | 0.83 | 66 / 97 |
| hybrid + rerank | 0.69 | 0.96 | 0.96 | 1.00 | 0.88 | 0.71 | 0.92 | 131 / 176 |
| hybrid + rerank + query expansion | 0.69 | 0.96 | 1.00 | 1.00 | 0.88 | 0.74 | 0.92 | 126 / 229 |

Extractive end-to-end: citation accuracy 1.00 (78 citations), citation relevance 0.65.

### What the retrieval numbers do and don't say
- **Semantic embeddings help, but not uniformly.** On Express, switching local-hash → MiniLM raised hybrid R@5 0.86 → 0.95, hybrid+rerank MRR 0.76 → 0.83 and +expansion 0.79 → 0.85, and R@8 reached 1.00 (differences of a few questions out of 22). On `sample_repo` vector-only MRR rose 0.77 → 0.86, but plain hybrid (RRF) MRR *fell* 0.86 → 0.75. On `itsdangerous` the semantic embedder did *worse* on the best configuration (hybrid+rerank MRR 0.95 → 0.88, R@1 0.85 → 0.69), though vector-only improved (MRR 0.67 → 0.84). With 13–22 questions one question moves a recall figure by 5–8 points: most of these differences are within noise.
- Hybrid + rerank (with or without query expansion) has the highest or tied-highest MRR in all six retrieval tables above; on `sample_repo` it ties with keyword-only (and, with MiniLM, vector-only) at 0.86.
- Citation relevance in extractive mode (0.41–0.65) only reflects that the extractive display lists the top chunks, many of which (tests, examples) are not the expected file.
- Retrieval latency roughly doubles to triples with MiniLM (query embedding on CPU): Express hybrid+rerank p50 46 → 108 ms.

## End-to-end with a real LLM

| Dataset | LLM | Answered | Citations (accuracy / relevance) | Unsupported-claim rate | Answer keyword coverage |
|---|---|---|---|---|---|
| `sample_repo` | gpt-oss-120b | 16 / 16 | 30 (1.00 / 0.80) | 0.00 | 0.88 |
| `express` | gpt-oss-20b | 22 / 22 | 32 (1.00 / 0.75) | 0.04 | 0.95 |
| `itsdangerous` | gpt-oss-20b | 12 / 13 | 25 (1.00 / 0.80) | 0.00 | 1.00 |

(`itsdangerous`: question `i02` failed with a provider rate-limit error — it collided with an interactive request I sent to the same key — and is excluded from the aggregates; it is listed in `questions_failed` in the JSON.) All answers are produced with the same semantic embedder (MiniLM), with citations validated against the index.

What this does and does not show:
- Answers were generated from retrieved code and every citation resolved to a real indexed range (accuracy 1.00 is structural). Keyword coverage 0.88–1.00 is a weak proxy. **Answer correctness was not human-graded.** I read only a handful of the 50 answers by hand.
- Some answers still carry **no citation** (Express: 5 of 22, e.g. `e05`, `e11`, `e15`, `e20`, `e22`; itsdangerous: 1 of 12), which the UI flags with a low-confidence warning; the same question can come out cited or not between runs (temperature 0.1, hosted model), so these counts are not stable.
- `e21` ("what happens when a handler throws and nothing handles it?") scores keyword coverage 0 on both Express LLM runs: the expected keyword `finalhandler` is an external package that is not in this repository's source, and the model correctly reports insufficient evidence instead of inventing it.
- Out-of-scope behaviour (separate, manual, on the real stack): "What is the capital of France?" over a billing repo returned **"Insufficient evidence."**; an Express question whose answer lives in an external dependency also did so before semantic embeddings were enabled.

### Findings from the first real-LLM run (disclosure)
The first Groq runs exposed **citation-format drift** that the fake-LLM tests could not: `openai/gpt-oss-120b` wrote `【S1】` (fullwidth brackets) and `[S1†36-38]` (line-range suffix) instead of `[S1]`, so valid citations were rejected and many answers were flagged as uncited. Results of that run are kept as `results/*PRE-CITATION-FIX*.json` (Express: 16 citations over 22 answers, 13 answers with zero citations, unsupported-claim rate 0.09, keyword coverage 0.95; `sample_repo`: 19 citations, 6 uncited). I then changed the citation parser to accept both forms (normalised to `[S1]`) and told the model the exact format; the post-fix `sample_repo` run (same model, 120b) went to 30 citations and 0 uncited answers. The Express re-run with the 120b model could not be completed: Groq's free tier caps that model at 200 000 tokens/day and that run was cut off by the cap (`questions_failed` had 20 of 22 entries; that file was discarded). The Express/itsdangerous numbers above therefore come from the **20b** model. 120b and 20b results are not directly comparable, and the two Express LLM files (pre-fix 120b, post-fix 20b) differ in both model and parser.

## Change made after seeing Express results (disclosure, from the earlier round)

The first Express run (`results/express-PRE-BM25-FIX-20261203T174551.json`) exposed a weakness in the **keyword** scorer, which ranked by Postgres `ts_rank_cd` and was dominated by common words:

| Express, configuration | R@5 before → after | MRR before → after |
|---|---|---|
| keyword-only | 0.09 → 0.82 | 0.07 → 0.65 |
| hybrid (RRF) | 0.59 → 0.86 | 0.36 → 0.73 |
| hybrid + rerank | 0.82 → 0.91 | 0.53 → 0.76 |

I replaced it with the idf-weighted term-match scoring described in [rag-pipeline.md](rag-pipeline.md). **This is tuning on the evaluation set**: the Express numbers are optimistic relative to unseen repositories. The `itsdangerous` set was written *after* that change and was not used for tuning; its results are therefore the least biased numbers here, but with 13 questions they are still weak evidence. The re-run of the local-hash baselines in this round reproduced the earlier tables to within a few hundredths (e.g. Express hybrid MRR 0.73 → 0.70).

## Not measured / future work
Human-graded answer correctness; root-cause and patch quality over many issues (two real investigations were run manually and inspected, see below); multi-hop questions; larger blind datasets; latency under load; OpenAI embeddings; a cross-encoder reranker (not added: nothing was compared against it).

### Real investigations (manual, n = 3, not a benchmark)
On `expressjs/express` @ `43fca52` with Groq `openai/gpt-oss-120b`: issue #3057 (`app.locals` not inherited by sub-apps) produced a hypothesis plus the honest limitation "mount implementation not in the provided context, so a concrete patch cannot be generated", no patch; issue #7350 (view name ending in `.`) produced a patch **anchored to `lib/view.js` lines 66–88** (exact match, syntax check `ok`, `applied: false`, `tests_run: false`) that adds a guard for the lone-dot extension; a mock-GitHub repo with injection text in an issue body and a source comment: `injection_suspected = true`, the instructions were not followed. I did not run the proposed patch or tests. Note the model rated overall confidence "high" on #3057 despite listing "no direct evidence of a bug" as a limitation: confidence calibration is a known weakness.

## Test-suite results

Backend: 166 tests pass (`pytest`), covering auth, URL/filter parsing, parsing/chunking, ingestion idempotency, GitHub client retries (mocked), retrieval, citation validation (including fullwidth/`†` forms), RAG, investigation (scripted fake LLM, including prompt-injection and invalid-JSON cases), the OpenAI-compatible client (Retry-After, streaming retry, 413 message, character normalisation, via `respx`), cancel indexing, account/settings (including the `SECRET_KEY`-rotation case) and evaluation metrics. Frontend: 51 Vitest tests; Playwright 3/3 against the QA harness (GitHub simulated; no LLM). The unit/E2E tests use fake or mocked LLMs; real-LLM behaviour was checked by the runs above.
