# Deployment

What is required to run DevMind outside a laptop, and what has and has not been verified. See [security.md](security.md) for the threat model and [../README.md](../README.md) for local setup.

## Topology

```
browser ──HTTPS──> reverse proxy ──> Next.js (:3000) ──rewrite /api/v1/*──> FastAPI (:8000) ──> Postgres 16 + pgvector
                                                                    └──> GitHub (REST + raw), LLM provider, embedding provider
```

The browser only ever talks to the Next.js origin; `/api/v1/*` is proxied to the API by a Next.js rewrite. **The rewrite target is baked in at build time** (`BACKEND_URL` build arg, default `http://backend:8000`). Changing it needs a rebuild of the frontend image.

`docker compose up --build` was run end to end on Docker Desktop (Windows, WSL2) with the default configuration: both images build, the backend entrypoint applies Alembic migrations, all three healthchecks go green, and the full flow (sign-up, connect `expressjs/express`, index, chat over SSE, investigation) works through `http://localhost:3000`. Other platforms, orchestrators and registries have not been tried.

## Environment variables

Backend variables are read from the process environment or `.env` (see `.env.example`; `docker compose` loads the root `.env`).

| Variable | Default | Notes |
|---|---|---|
| `ENVIRONMENT` | `development` | `production` refuses to start with the default `SECRET_KEY`, a key shorter than 32 chars, or `COOKIE_SECURE=false`. |
| `SECRET_KEY` | insecure dev value | ≥ 32 random chars. Signs session JWTs **and** derives the key that encrypts users' stored LLM API keys. |
| `COOKIE_SECURE` | `false` | Must be `true` behind HTTPS. |
| `DATABASE_URL` | local Postgres | `postgresql+asyncpg://user:pass@host:5432/db`. The `pgvector` extension must be installable (`CREATE EXTENSION vector`); the `pgvector/pgvector:pg16` image has it. |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated. Set to the public web origin. |
| `GITHUB_TOKEN` | empty | Optional, server-side only. Raises the GitHub REST limit from 60 to 5000 requests/hour. DevMind only reads public repositories; use a token with the minimum access GitHub allows. |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | `local-hash` / `devmind-hash-v1` / `384` | `local-hash` is **not semantic**. The column is `vector(384)`: use a 384-d model (`sentence-transformers/all-MiniLM-L6-v2`, or OpenAI `text-embedding-3-small` with `EMBEDDING_DIMENSIONS=384`). A mismatch fails with a clear error before any vector is written. |
| `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL` | empty / OpenAI URL | For `EMBEDDING_PROVIDER=openai` (any OpenAI-compatible endpoint). |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL` | `local` | `local` = extractive answers, clearly labelled, no model. `groq` default model is `openai/gpt-oss-120b`; `openai` default is `gpt-4o-mini`. Users can also store their own key in Settings (encrypted). |
| `CONTEXT_MAX_CHARS`, `LLM_MAX_OUTPUT_TOKENS` | `24000`, `2048` | Prompt budget. Providers with small per-minute token caps need less: on Groq's free tier (8000 tokens/min for `openai/gpt-oss-120b`) `CONTEXT_MAX_CHARS=10000` worked; the default produced HTTP 413. |
| `MAX_FILE_BYTES`, `MAX_REPO_FILES`, `MAX_REPO_BYTES` | 200 000 / 3 000 / 60 000 000 | Ingestion limits. Repositories over the limits are indexed partially and flagged. |
| `RATE_LIMIT_ENABLED` and `RATE_LIMIT_*_PER_MINUTE` | on; 10 / 120 / 20 | See "Scaling out". |
| `POSTGRES_PASSWORD` | `devmind` | docker compose only; change it. |
| `RUN_MIGRATIONS` | `true` | Set `false` in the backend container to skip `alembic upgrade head` at start. |

### Semantic embeddings in Docker
The default backend image does **not** contain `sentence-transformers` (it pulls in PyTorch, ~1 GB+). Either use `EMBEDDING_PROVIDER=openai`, or extend the image yourself (`pip install sentence-transformers`, ideally pre-downloading the model). The sentence-transformers provider was verified on the host (venv), not in Docker.

## HTTPS and cookies
Terminate TLS in front of the web container (Caddy, nginx, a cloud load balancer). Set `ENVIRONMENT=production`, `COOKIE_SECURE=true`, `CORS_ORIGINS=https://your.domain`. The session cookie is `httpOnly`, `SameSite=Lax`; state-changing cookie requests also need the `X-Requested-With: devmind` header (the web app sends it). Because the browser only calls the web origin there is no cross-site API traffic.

SSE (chat, investigations): the Next.js config sets `compress: false` so streams are not buffered. Your edge proxy must not buffer either (nginx: `proxy_buffering off;` for `/api/v1/`; the API already sends `X-Accel-Buffering: no`) and should allow read timeouts of a few minutes.

## SECRET_KEY rotation
Changing `SECRET_KEY`:
- invalidates every session (users must sign in again);
- makes every stored per-user LLM API key undecryptable. Chat and investigations for such a user fail with a clear message ("Your saved LLM API key can no longer be decrypted … Re-enter it in Settings") instead of silently using another key. The server-level `LLM_API_KEY` is unaffected.
There is no multi-key rotation window; plan rotations as a one-off event.

## Backups
All state is in Postgres. Back up the database with `pg_dump -Fc devmind` (or volume snapshots of `pgdata`); restore with `pg_restore`, then start the backend (migrations run on start). Chunks and embeddings are derivable from GitHub, so in a pinch you can restore only users/settings and re-index, but repositories are pinned to the commit they were indexed at, so a re-index moves them to the current default-branch head. Nothing is stored outside Postgres.

## Resource sizing (measured, small)
Only small data points exist; there is no load test.

| Item | Measured |
|---|---|
| `expressjs/express` @ `43fca52` (153 indexed files, 517 chunks) | indexing 6.8 s with `local-hash`, 26 s with MiniLM on a laptop CPU (local files; GitHub download time not included) |
| `pallets/itsdangerous` (39 files, 198 chunks) | 4.7 s / 17 s |
| Postgres size with 1 557 chunks in total | database 27 MB (chunks 9.0 MB, embeddings 7.0 MB) |
| Backend virtualenv with `sentence-transformers` + CPU PyTorch + dev tools | ≈ 1.1 GB on disk (the model cache is separate) |
| Retrieval latency (hybrid + rerank, Express, MiniLM) | p50 ≈ 108 ms, p95 ≈ 136 ms in the evaluation harness (single user) |

Rough extrapolation, **not measured**: about 17 KB of database per chunk (27 MB / 1 557 chunks), so a repository at the default 3 000-file cap would be in the hundreds of MB. Memory needs were not profiled; size Postgres and the API from your own monitoring, and expect the API to need noticeably more when PyTorch and the embedding model are loaded in-process. Indexing is CPU-bound when embeddings are local and network-bound (GitHub raw downloads, 8 concurrent) otherwise.

## Scaling out
- **Indexing worker** runs inside the API process (asyncio tasks, 2 concurrent jobs). Interrupted jobs are re-queued on start. "Cancel indexing" only works for a job running in the same process that receives the request (otherwise the API answers 409).
- **Rate limiter** is in memory and per process: with N uvicorn workers/replicas each keeps its own counters, so the effective limit is up to N× the configured value. Use one worker, or put rate limiting at the edge proxy. A shared (Redis/DB) limiter is not implemented.
- **Client IP for rate limiting** is the peer address of the TCP connection. **Verified under `docker compose`:** every request reaches the API from the web container's address, so *all users share one rate-limit bucket* (ten failed logins from anyone return 429 to everyone for a minute). A client-supplied `X-Forwarded-For` does not change this, which is the safe failure mode. Setting `FORWARDED_ALLOW_IPS` to a private range was tried and made it worse: the backend then trusted the client-supplied header, so the limit could be bypassed by spoofing. Only set `FORWARDED_ALLOW_IPS` to the exact address(es) of an edge proxy you control that *overwrites* `X-Forwarded-For`, and keep the API port unreachable from outside (compose binds it to 127.0.0.1). Otherwise rate-limit at the edge proxy.
- The GitHub unauthenticated limit (60 requests/hour per IP) is easy to exhaust; set `GITHUB_TOKEN`. When it is hit, the API reports the reset time in its error message.

## Health
`GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (database, pgvector version, embedding and LLM configuration). Both containers have Docker healthchecks.
