# DevMind — Understand. Investigate. Improve.

DevMind is a repository-intelligence platform. You connect a **public GitHub repository**; DevMind indexes it (AST-aware parsing, chunking, embeddings in Postgres/pgvector) and lets you **explore** the code, **ask questions** answered with validated file/line citations, and **investigate GitHub issues** with an evidence-backed report.

This README describes what is implemented today. Anything not implemented or not measured is listed under [Limitations](#16-limitations) and [Evaluation](#14-evaluation).

![Explorer](frontend/public/screens/explorer.png)

*Screenshots in this repo are real captures from a local run without an LLM (extractive mode), see [docs/evaluation.md](docs/evaluation.md) and the note under Local execution.*

## 1. Project overview

| | |
|---|---|
| Backend | FastAPI (async), SQLAlchemy 2, Alembic, PostgreSQL 16 + pgvector |
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, hand-written shadcn-style components, Monaco, Recharts |
| Retrieval | vector + idf-weighted keyword + exact symbol/path candidates → RRF fusion → heuristic rerank |
| Generation | Any OpenAI-compatible chat endpoint (Groq / OpenAI), per-user keys, or a clearly labelled *extractive* fallback |

## 2. Problem statement

Understanding an unfamiliar codebase, or triaging a bug report against it, means grepping, reading and guessing. Generic chatbots answer from memory and invent file names and line numbers. DevMind answers only from code it retrieved from *your* index, shows the exact lines, checks every citation against the database before showing it, and says so when evidence is thin.

## 3. Product features

Implemented and covered by tests:

- **Auth**: register/login/logout, bcrypt, JWT in an httpOnly cookie (or Bearer), per-user data isolation.
- **Connect repositories**: strict `github.com/<owner>/<repo>` URL parsing; background indexing with live progress; re-index (unchanged files are skipped by blob SHA); delete.
- **Ingestion**: file-type/size/directory/secret/binary/generated-file filtering with recorded skip reasons; secret-like values redacted before storage (line numbers preserved); repo limits mark the index as *partial*.
- **Parsing & chunking**: Python via `ast`; JavaScript, TypeScript/TSX and Java via tree-sitter; symbols, calls, imports, doc comments; chunks on function/class boundaries with exact line ranges; Markdown/line-window fallback.
- **Search**: hybrid retrieval over indexed code (UI search panel + `POST /search`).
- **Chat**: SSE-streamed, repository-scoped, multi-turn; citations `[S#]` validated against the index; confidence and evidence level shown; honest "insufficient evidence" behaviour.
- **Code explorer**: file tree with filter, Monaco viewer (served locally, no CDN), symbol panel, deep links `?file=&line=&end=`.
- **Issue investigation**: fetch issue (+comments), extract errors/stack frames/identifiers, retrieve and expand related code, produce a structured report (summary, affected components, relevant files, root-cause *hypotheses*, debugging steps, proposed patches as diffs, suggested tests, limitations). Patches are never applied or executed.
- **Settings**: profile, password, per-user LLM provider/model/key (encrypted, write-only), embedding/index info.
- **Dashboard**: totals, language breakdown, recent activity (all computed from real rows).

## 4. Architecture diagram

```mermaid
flowchart LR
  B[Browser] -->|"/api/v1 (same origin)"| N[Next.js server<br/>rewrite proxy]
  N --> A[FastAPI]
  A --> P[(PostgreSQL + pgvector)]
  A -->|REST + raw files| G[GitHub]
  A -->|OpenAI-compatible API| L[LLM provider<br/>optional]
  A -->|embeddings| E[Embedding provider<br/>local-hash / OpenAI / sentence-transformers]
```

Ingestion: `tree → path filter → fetch → classify → redact → parse → chunk → embed (reuse by input hash) → persist`. Details in [docs/architecture.md](docs/architecture.md).

## 5. Technology stack

Python 3.12, FastAPI, SQLAlchemy 2 (asyncpg), Alembic, pgvector (HNSW), tree-sitter, PyJWT, bcrypt, cryptography (Fernet), httpx · Next.js 15, React 19, TypeScript, Tailwind 3, Radix primitives, SWR, react-markdown, Monaco, Recharts · pytest, respx, Vitest, Testing Library, Playwright · Docker Compose, GitHub Actions.

## 6. RAG pipeline explanation

1. **Query preprocessing** — identifiers, paths, keywords; light stemming; follow-up questions are rewritten using only the previous *user* question.
2. **Candidates** — vector search (exact scan up to 30k chunks, else HNSW), keyword search (idf-weighted term matching over a Postgres `tsvector`, BM25-inspired, per-repository document frequencies), exact symbol/path matches.
3. **Fusion & rerank** — reciprocal-rank fusion, then a heuristic reranker (symbol/path/keyword/doc signals, shown per result), per-file cap.
4. **Evidence level** — `none | weak | strong`; with `none` no generation is attempted.
5. **Context** — numbered `[S#]` blocks with file, line range and a line gutter; delimiter-like text is neutralised; prompt-injection phrases are flagged.
6. **Generation** — strict system prompt (answer only from context, cite every claim) or extractive mode when no LLM is configured.
7. **Validation** — invalid `[S#]` references are stripped; mentioned paths, `path:line` pairs and backticked symbols are checked against the database; warnings are attached.

See [docs/rag-pipeline.md](docs/rag-pipeline.md).

## 7. Database design

12 tables: `users`, `user_api_keys`, `repositories`, `repository_files`, `code_symbols`, `code_chunks`, `chunk_embeddings`, `indexing_jobs`, `conversations`, `messages`, `investigations`, `investigation_evidence`. Embeddings are in their own table (`vector(384)` + HNSW cosine index); `code_chunks.tsv` is a generated `tsvector` with a GIN index. A partial unique index allows one active indexing job per repository. See [docs/database-design.md](docs/database-design.md).

## 8. API overview

All routes are under `/api/v1`: `health`, `auth/*`, `repositories` (+ `tree`, `file`, `symbols`, `search`, `issues`, `reindex`, `jobs/latest`), `repositories/{id}/chat` (SSE or JSON), `conversations`, `repositories/{id}/investigations`, `investigations/{id}`, `settings/llm`, `dashboard`. Interactive docs at `/docs` when the API runs. Full reference: [docs/api-documentation.md](docs/api-documentation.md).

## 9. Installation instructions

Requirements: Python 3.12+, Node 22+, PostgreSQL 16 with the `pgvector` extension (or Docker).

```bash
git clone <this repo> && cd DevMind
cp .env.example .env                      # used by docker compose
cp backend/.env.example backend/.env      # used when running the API directly (section 11)
```

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
```

```bash
cd frontend
npm ci
```

## 10. Environment configuration

Copy `.env.example` (documented line by line). Key variables:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://…` |
| `SECRET_KEY` | JWT signing and derivation of the key that encrypts stored LLM keys. **Must be ≥32 random chars in production** (the app refuses to start otherwise). |
| `COOKIE_SECURE` | must be `true` in production |
| `GITHUB_TOKEN` | optional, server-side only; raises GitHub's rate limit (60 → 5000/h) |
| `EMBEDDING_PROVIDER` | `local-hash` (dev/test only, **not semantic**), `openai`, `sentence-transformers` |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL` | server default LLM; `local` = extractive mode. Users can add their own key in Settings. |

The frontend has no secrets and no `NEXT_PUBLIC_*` variables; `BACKEND_URL` only tells the Next server where to proxy `/api/v1`.

## 11. Local execution

```bash
# 1. database (pgvector image), created once
docker run -d --name devmind-db -p 5432:5432 -e POSTGRES_USER=devmind -e POSTGRES_PASSWORD=devmind -e POSTGRES_DB=devmind pgvector/pgvector:pg16
```

```bash
# 2. API (applies migrations first)
cd backend && alembic upgrade head && uvicorn app.main:app --reload --port 8000
```

```bash
# 3. web
cd frontend && npm run dev     # http://localhost:3000
```

Open http://localhost:3000, create an account, connect e.g. `https://github.com/expressjs/express`.

**Without GitHub access** (offline sandboxes, CI), `backend/qa/qa_server.py` runs the real API while simulating only the GitHub responses from local files. It is a test/QA harness, not part of the product: `python -m qa.qa_server --port 8000 [--express /path/to/express]`. The screenshots in this repo were captured this way (hence extractive mode, and the sample issue on the sample repository).

## 12. Docker setup

```bash
cp .env.example .env
docker compose up --build        # db + backend (runs migrations) + frontend
```

Web: http://localhost:3000 · API docs: http://127.0.0.1:8000/docs (the API port is bound to loopback; browsers use the web container's `/api/v1` proxy).

**Verified** (Docker Desktop on Windows/WSL2, default `.env` with `EMBEDDING_PROVIDER=local-hash`): both images build, the backend entrypoint runs `alembic upgrade head`, all healthchecks go green, the frontend reaches the backend through the build-time `BACKEND_URL` rewrite, and sign-up → connect `expressjs/express` → index → chat over SSE works at http://localhost:3000. Not verified: other platforms/registries, and the sentence-transformers provider *inside* the image (it is not installed in the default image; see [docs/deployment.md](docs/deployment.md)). Behind the compose proxy all users currently share one rate-limit bucket (documented there).

## 13. Testing

```bash
cd backend && pytest -q                # 166 tests, real Postgres+pgvector, real Alembic migrations
cd backend && ruff check . && ruff format --check . && mypy app
cd frontend && npm run lint && npm run typecheck && npm test      # Vitest + Testing Library (51 tests)
cd frontend && npm run build && npx playwright test                # E2E (3 tests) against the QA harness (see above)
```

Backend tests need a database named `devmind_test` (`TEST_DATABASE_URL`). GitHub is mocked with `respx`; LLM calls in tests use a scripted fake client (plus `respx`-mocked provider responses for the OpenAI-compatible client). The same checks were run on Windows 11 / Python 3.13 / Node 22 on 2026-12-11: all green (see [docs/evaluation.md](docs/evaluation.md) for the evaluation runs). The GitHub Actions workflow itself has **not** been run on GitHub (the push was rejected, see Limitations); its steps were executed locally.

## 14. Evaluation

`python -m evaluation.run --dataset sample_repo|express|itsdangerous --path <checkout> --e2e [--label x]` indexes a checkout with the real pipeline and measures retrieval (Recall@K, MRR, Precision@K, symbol hit, latency) per configuration plus end-to-end citation accuracy/relevance, unsupported-claim rate and answer keyword coverage. Results were measured on 2026-12-11 with both the lexical `local-hash` and the semantic `all-MiniLM-L6-v2` embedders, and with a real LLM (Groq `openai/gpt-oss-120b` for the sample set, `openai/gpt-oss-20b` for Express and itsdangerous). Datasets are small (16 / 22 / 13 questions) and **author-written, not blind**.

Headline (hybrid + rerank + expansion, MRR / Recall@5): Express (22 q) local-hash 0.79 / 0.91 → MiniLM 0.85 / 0.95; itsdangerous (13 q, Python) local-hash 0.95 / 0.96 → MiniLM 0.88 / 1.00; sample_repo (16 q) 0.86 / 0.97 for both. Semantic embeddings helped on Express and hurt MRR on itsdangerous: differences of a few questions. With the real LLM: citation accuracy 1.00 (structural), citation relevance 0.75–0.80, unsupported-claim rate 0.00–0.04 (a mechanical check for invented paths/identifiers, not factual correctness), answer keyword coverage 0.88–1.00 (a crude proxy; answers were **not** human-graded). A first real-LLM run exposed citation-format drift that is now handled and disclosed. Express keyword-scoring was changed after seeing Express results (disclosed). Full tables, configuration and caveats: [docs/evaluation.md](docs/evaluation.md).

## 15. Security considerations

Ownership checks on every resource (404, not 403), strict GitHub URL parsing (SSRF), CSRF header for cookie-authenticated writes, rate limiting, encrypted write-only LLM keys, secret redaction before indexing, prompt-injection mitigation, no code execution, production secret validation. See [docs/security.md](docs/security.md) for details and known gaps.

## 16. Limitations

- Public GitHub repositories only; GitHub is accessed unauthenticated unless `GITHUB_TOKEN` is set (60 requests/h otherwise).
- The live GitHub path (metadata, tree, raw files, issues list/detail, re-index with unchanged files skipped) **was exercised against real github.com** (expressjs/express, pallets/itsdangerous, octocat/Hello-World) on 2026-12-11. The rate-limit path was also verified live: after exhausting the unauthenticated quota, connecting returned HTTP 429 `github_rate_limited` with the real reset time. Repository delete (204, then 404) was verified too. The *authenticated* path (`GITHUB_TOKEN`) was not exercised: no token was provided.
- Only the default branch's head at connect/re-index time is indexed; no incremental webhooks.
- Languages with symbol-level parsing: Python, JavaScript, TypeScript/TSX, Java. Other text files get line-window/Markdown chunking.
- Default embeddings are lexical hashes, not semantic. Semantic search needs `EMBEDDING_PROVIDER=sentence-transformers` (verified on the host with `all-MiniLM-L6-v2`; not in the default Docker image) or an OpenAI-compatible embedding endpoint (**not tested**: no key was available).
- One real LLM was tested: Groq `openai/gpt-oss-120b` (free tier, 8000 tokens/min, which needs `CONTEXT_MAX_CHARS≈10000`). Other providers/models are untested; model-specific citation drift (`【S1】`, `[S1†36-38]`) was found and handled, others may exist. Answer quality beyond the small author-written datasets is unmeasured.
- The embedding dimension is fixed at 384 by migration `0001`.
- Indexing and investigations run as in-process background tasks; there is no separate worker or durable queue. After a restart, interrupted indexing jobs are re-queued and interrupted investigations are marked failed (not resumed). "Cancel indexing" only works on the process running the job.
- Rate limiter is in-memory (per process); behind the bundled Docker proxy all users share one bucket.
- Large repositories are truncated at configured limits and flagged "Partial" (verified with `MAX_REPO_FILES=40` on Express). The file tree API is not paginated (bounded by `MAX_REPO_FILES`, default 3000).
- No cross-encoder reranker was added: the existing heuristic reranker was not compared against one.
- Small, author-written evaluation sets; see above. The GitHub Actions workflow has not been observed running on GitHub.

## 17. Future enhancements

Real-LLM evaluation (answer correctness, unsupported-claim rate), semantic embedding benchmarks, a cross-encoder reranker, GitHub App auth and private repositories, incremental indexing, a durable job queue, Redis-backed rate limiting, more tree-sitter languages, OAuth login, and running proposed patches' tests in an isolated sandbox (explicitly out of scope today).

---

Repository layout: `backend/` (app, alembic, evaluation, qa, tests) · `frontend/` (app, components, lib, e2e, tests) · `docs/` · `docker-compose.yml` · `.github/workflows/ci.yml`.
