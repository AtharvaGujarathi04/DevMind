# Architecture

## Components

```mermaid
flowchart TB
  subgraph Browser
    UI[Next.js pages<br/>SWR + SSE client]
  end
  subgraph Web["Next.js server"]
    MW[edge middleware<br/>cookie presence guard]
    PX["rewrite /api/v1/* → BACKEND_URL"]
  end
  subgraph API["FastAPI (async)"]
    R[routers + dependencies<br/>auth, ownership, rate limit]
    S[services]
    BG[in-process background tasks<br/>indexing, investigation]
  end
  DB[(PostgreSQL 16 + pgvector)]
  GH[GitHub REST + raw]
  LLM[OpenAI-compatible LLM<br/>optional]
  EMB[Embedding provider]
  UI --> MW --> PX --> R
  R --> S --> DB
  R --> BG --> S
  S --> GH
  S --> LLM
  S --> EMB
```

The browser only talks to the Next.js origin. `/api/v1/*` is proxied by a Next.js rewrite (`BACKEND_URL` is baked in at build time; Docker passes it as a build arg). `compress: false` is set so SSE chunks are not buffered. There are no secrets and no `NEXT_PUBLIC_*` variables in the frontend.

## Backend layout (`backend/app`)

| Path | Responsibility |
|---|---|
| `core/` | settings (+ production secret validation), logging with request IDs, error types/handlers, security (bcrypt, JWT, Fernet), in-memory rate limiter |
| `models/`, `db/` | SQLAlchemy models, async session factory |
| `api/` | dependencies (current user, CSRF check, ownership helpers) and `v1` routers |
| `services/github/` | strict URL parsing, GitHub client (retry/backoff, rate-limit messages, raw fetch with blob-API fallback) |
| `services/ingestion/` | path filters, content classification, secret redaction, `RepoSource` abstraction, pipeline, worker |
| `services/parsing/` | Python `ast` parser, tree-sitter parser (JS/TS/TSX/Java), chunker, text/Markdown fallback |
| `services/embeddings/` | provider interface + hashing / OpenAI-compatible / sentence-transformers |
| `services/retrieval/` | query preprocessing, vector/keyword/exact search, fusion, rerank |
| `services/rag/` | context building, prompts, citation validation, RAG orchestration |
| `services/investigation/` | issue signal extraction, report schema, patch anchoring/diffing, pipeline |
| `services/llm/` | `LLMClient` protocol, OpenAI-compatible client, per-request resolution (user key → server default → none) |

## Ingestion

```
GitHub tree ─► path filter ─► fetch (raw, blob fallback) ─► classify (binary/generated/secret)
            ─► redact secret-like values (line-preserving) ─► parse (symbols, calls, imports)
            ─► chunk (AST boundaries, exact line ranges) ─► embed (reuse by input hash) ─► persist
```

- **Idempotent re-index.** A file is skipped when its git blob SHA and the pipeline fingerprint are unchanged. Files rejected *after* download (binary/generated) are remembered by blob SHA so they are not re-fetched. Embeddings are reused when the `input_hash` (model + text) matches.
- **No silent gaps.** Every skipped file stores a reason (`too_large`, `binary_file`, `secret_file`, `generated_file`, `excluded_directory`, …). Hitting `MAX_REPO_FILES`/`MAX_REPO_BYTES` or a failed file sets `is_truncated`, which the UI shows as "Partial".
- **Concurrency.** One active job per repository (partial unique index). Jobs run as asyncio tasks in the API process; on startup, interrupted jobs are re-queued.
- **Sources.** `GitHubSource` for production. `LocalDirSource` exists for tests and the evaluation runner only; it is not reachable from the API.

## Chunking

Function/method chunks and class-header chunks follow AST boundaries; remaining module-level gaps become module chunks; oversize chunks are split into numbered parts (`part`/`parts_total`); unparseable or non-code files use line windows (60 lines, 8 overlap) or Markdown headings. Chunks in a file are contiguous with exact `start_line`/`end_line`, which is what makes citations checkable.

## Request lifecycles

**Chat.** `POST /repositories/{id}/chat` → ownership check → persist user message → resolve LLM → retrieve → build context → (LLM stream | extractive answer) → validate citations → persist assistant message with sources/meta → SSE events `status`, `sources`, `token…`, `final`, `done` (or `error`).

**Investigation.** `POST …/investigations` creates a row (status `running`) and starts a background task that records each step (`fetch_issue`, `extract_signals`, `retrieve_code`, `expand_relations`, `analyze`, `validate`) with detail text; the UI polls `GET /investigations/{id}`. On server restart, rows still `running` are marked `failed`.

## Frontend

Next.js App Router. Route groups: `(auth)` for login/signup, `(app)` for the authenticated shell (sidebar, repository switcher, `AuthProvider`). The repository layout (`/repositories/[id]`) owns repository status polling and the indexing progress banner, and gates content on `ready`. Monaco is copied from `node_modules` to `public/monaco/vs` at build time and loaded from the same origin (no CDN). Assistant Markdown is rendered with `react-markdown` (no raw HTML); `[S#]` references become buttons only if the reference exists in the message's sources.

## Design decisions & trade-offs

- **Separate `chunk_embeddings` table** so embedding model changes don't rewrite chunk rows and so a different dimension/model can be introduced later.
- **Exact vector scan for small repositories** (≤30k chunks, scoped to the repository) instead of HNSW, to avoid approximate-recall loss where an exact scan is cheap; HNSW (`ef_search=400`) above that.
- **In-process jobs** keep the deployment to two containers + Postgres; the cost is no durable queue (see Limitations in the README).
- **Citations are validated structurally**, not semantically: DevMind can prove a cited file/line range exists and was retrieved; it cannot prove the sentence is entailed by that code. See [rag-pipeline.md](rag-pipeline.md).
