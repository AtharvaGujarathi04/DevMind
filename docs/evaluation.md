# Evaluation

All numbers below were produced by `backend/evaluation/run.py` on 2026-12-03 and are stored in `backend/evaluation/results/`. Nothing is estimated or rounded up. Read the **limitations** before drawing conclusions.

```bash
cd backend
python -m evaluation.run --dataset sample_repo --e2e                    # bundled fixture
python -m evaluation.run --dataset express --path /path/to/express --e2e # checkout at commit 43fca52
```

## Setup (what was and wasn't used)

| | |
|---|---|
| Embeddings | `local-hash` (`devmind-hash-v1`, 384-d): a deterministic hashed bag-of-tokens embedder. **Not semantic.** No real embedding model was available in the development sandbox. |
| LLM | **None.** End-to-end rows run in extractive mode. |
| Indexing | The real ingestion pipeline via `LocalDirSource` on a local checkout (GitHub was unreachable from the sandbox). |
| Datasets | `sample_repo`: 16 questions on the bundled ShopDemo fixture (Python/TS/JS/Java, 10 files, 40 chunks). `express`: 22 questions on expressjs/express @ `43fca52` (153 indexed files, 517 chunks). Expected files/symbols were written by the system's author by reading the source — **not independent, not blind**. |
| Environment | Python 3.13, Linux x86_64, Postgres 16 + pgvector, single process; latency is wall-clock on a shared sandbox VM and varies run to run. |

## Metrics

- **Recall@K** — fraction of the question's expected files present among the files of the top-K chunks. **Hit@K**, **MRR** (first expected file's rank, file-level), **Precision@K** ("retrieval relevance": share of top-K chunks from an expected file). **Symbol hit@K** — an expected symbol appears among top-K chunks' symbols.
- **Citation accuracy** — share of citations whose file/line range exists in the index (a *structural* check; by construction near 1.0).
- **Citation relevance** — share of citations pointing at an expected file.
- **Not measured:** answer correctness, answer keyword coverage, unsupported-claim rate. They need an LLM; the runner prints "not measured" instead of a number.

## Results — `sample_repo` (16 questions)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.62 | 0.75 | 0.88 | 0.88 | 0.77 | 0.46 | 0.67 | 4 / 8 |
| keyword-only | 0.69 | 0.94 | 0.97 | 1.00 | 0.86 | 0.57 | 0.73 | 4 / 6 |
| hybrid (RRF) | 0.69 | 0.94 | 1.00 | 1.00 | 0.86 | 0.50 | 0.67 | 6 / 8 |
| hybrid + rerank | 0.72 | 0.97 | 0.97 | 1.00 | 0.86 | 0.54 | 0.87 | 12 / 14 |
| hybrid + rerank + expansion | 0.72 | 0.97 | 0.97 | 1.00 | 0.86 | 0.54 | 0.93 | 11 / 13 |

End to end (extractive): citation accuracy **1.00** (96 citations), citation relevance **0.51**, latency p50/p95 15/17 ms.

## Results — `express` (22 questions)

| Configuration | R@1 | R@3 | R@5 | R@8 | MRR | P@5 | Symbol hit@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector-only | 0.50 | 0.82 | 0.91 | 0.91 | 0.67 | 0.36 | 0.70 | 6 / 9 |
| keyword-only | 0.55 | 0.73 | 0.82 | 0.82 | 0.65 | 0.34 | 0.65 | 23 / 29 |
| hybrid (RRF) | 0.64 | 0.86 | 0.86 | 0.86 | 0.73 | 0.36 | 0.80 | 24 / 31 |
| hybrid + rerank | 0.64 | 0.91 | 0.91 | 0.95 | 0.76 | 0.42 | 0.85 | 46 / 64 |
| hybrid + rerank + expansion | 0.68 | 0.91 | 0.91 | 0.95 | 0.79 | 0.42 | 0.85 | 44 / 52 |

End to end (extractive): citation accuracy **1.00** (132 citations), citation relevance **0.37**, latency p50/p95 54/65 ms.

### What these numbers do and don't say
- Hybrid + rerank improves MRR over vector-only on both sets (0.77→0.86 on sample, 0.67→0.76/0.79 on Express) but **not Recall@5**: on Express vector-only already reaches 0.91 and hybrid variants land at 0.86–0.91; on the sample set plain keyword search ties or beats the fancier configurations at R@5. With 16–22 questions, one question moves a recall figure by 4–6 points, so most differences between the lower four rows are within noise.
- Because the embedder is lexical, "vector-only" here behaves like another keyword method. **These results say nothing about how semantic embeddings would perform**; the hybrid design's main premise (semantic + lexical complement each other) is untested.
- Citation relevance of 0.37–0.51 in extractive mode just shows that the extractive display lists the top retrieved chunks, many of which (tests, examples) are not the expected file. It is not an answer-quality measure.
- Citation accuracy of 1.00 is guaranteed by construction (citations come from retrieved chunks); it says validation plumbing works, not that claims are supported.

## Change made after seeing Express results (disclosure)

The first Express run (`results/express-PRE-BM25-FIX-20261203T174551.json`) exposed a weakness in the **keyword** scorer, which ranked by Postgres `ts_rank_cd` and was dominated by common words:

| Express, configuration | R@5 before → after | MRR before → after |
|---|---|---|
| keyword-only | 0.09 → 0.82 | 0.07 → 0.65 |
| hybrid (RRF) | 0.59 → 0.86 | 0.36 → 0.73 |
| hybrid + rerank | 0.82 → 0.91 | 0.53 → 0.76 |

I replaced it with the idf-weighted term-match scoring described in [rag-pipeline.md](rag-pipeline.md) using per-repository document frequencies. The sample set and the Express set were then re-run. **This is tuning on the evaluation set**: the Express numbers above are therefore optimistic relative to unseen repositories. On the sample set (`results/sample_repo-PRE-BM25-FIX-…json` vs the table above) vector-only, hybrid and hybrid+rerank were identical before and after; keyword-only got slightly *worse* (R@5 1.00 → 0.97, MRR 0.89 → 0.86). Citation relevance was 0.30 → 0.37 on Express and 0.52 → 0.51 on the sample set.

## Not measured / future work
Answer correctness, unsupported-claim rate on real model output, root-cause and patch quality for investigations, semantic-embedding retrieval quality, multi-hop questions, larger/blind datasets, and latency under load. To measure the LLM-dependent rows, set `LLM_PROVIDER`, `LLM_API_KEY` (and a semantic `EMBEDDING_PROVIDER`) and rerun with `--e2e`.

## Test-suite results

Backend: 154 tests pass (`pytest`), covering auth, URL/filter parsing, parsing/chunking, ingestion idempotency, GitHub client retries (mocked), retrieval, citation validation, RAG, investigation (with a scripted fake LLM, including prompt-injection and invalid-JSON cases), account/settings, and the evaluation metrics. Frontend: Vitest unit/component tests pass (SSE parser, API errors, citation rendering, forms, diff view, file tree) and a Playwright flow (signup → connect → explorer → chat with citation → investigation → settings → sign-out) passes against the QA harness, in which GitHub is simulated from local files. **The tests exercise a fake LLM, not a real one; real-provider behaviour is untested.**
