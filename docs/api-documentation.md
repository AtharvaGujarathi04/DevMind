# API documentation

Base path `/api/v1`. Interactive OpenAPI docs: `GET /docs` (Swagger UI) and `/openapi.json` on the API origin. This page documents behaviour that the OpenAPI schema can't express.

## Conventions
- **Auth:** cookie `devmind_session` (set by login/register) or `Authorization: Bearer <access_token>`. Cookie-authenticated `POST/PUT/PATCH/DELETE` must send `X-Requested-With: devmind`.
- **Errors:** `{"error": {"code": "...", "message": "...", "details": {...}}}`. Codes: `validation_error` (422, `details.errors[{field,message}]`), `unauthenticated` (401), `forbidden` (403), `not_found` (404, also for resources owned by others), `conflict` (409), `rate_limited` (429, `details.retry_after` seconds), `github_rate_limited` (429), `upstream_error` (502; GitHub/LLM/embedding provider failure with a human-readable cause), `service_unavailable` (503), `bad_request` (400), `internal_error` (500). Validation of GitHub input uses `validation_error`.
- **IDs** are UUIDs. Timestamps are ISO-8601 UTC. Every response carries `x-request-id`.

## Health
| | |
|---|---|
| `GET /health` | liveness: `{"status":"ok"}` |
| `GET /health/ready` | readiness: `{status: ok|degraded, database, pgvector, embedding{provider,model,dimensions}, llm{provider,configured}}`; `degraded` if the pgvector extension is missing; the request errors (500) if the database is unreachable |

## Auth
| Route | Body → Response |
|---|---|
| `POST /auth/register` | `{email, password (≥10), display_name}` → `{user, access_token}` + cookie. 409 if the email exists. |
| `POST /auth/login` | `{email, password}` → `{user, access_token}` + cookie. 401 `Invalid email or password`. |
| `POST /auth/logout` | clears the cookie (204). |
| `GET /auth/me` · `PATCH /auth/me` | current user · update `display_name`. |
| `POST /auth/change-password` | `{current_password, new_password}` → 204. |

## Repositories
| Route | Notes |
|---|---|
| `POST /repositories` `{url}` | Accepts `owner/repo`, `github.com/owner/repo`, or an `https://github.com/...` URL (extra `/tree/…`, `.git` tolerated). **202** `{repository, job, already_connected}`; indexing continues in the background. Errors: 422 invalid URL; GitHub failures are reported with the cause (not found, rate limited → 429 `github_rate_limited`, denied → 502 `upstream_error`; set `GITHUB_TOKEN` to raise limits). |
| `GET /repositories` · `GET /repositories/{id}` | list / detail incl. counters, `skip_summary`, `language_stats`, `is_truncated`, `status` (`pending|indexing|ready|failed`), `embedding_model`, `embedding_semantic` (`true`/`false`; `null` for repositories indexed before migration 0002). Job `status` is `queued|running|completed|failed|cancelled`. |
| `DELETE /repositories/{id}` | removes the repository and everything derived from it (204). |
| `POST /repositories/{id}/reindex` | new job; 409 if one is already active. Unchanged files are skipped. |
| `POST /repositories/{id}/cancel` | cancels the queued/running job and returns it as `cancelled` once its state is stored (202). 409 if nothing is active, or the job runs in another API process. A repository that was never indexed becomes `failed` ("cancelled"); one with an earlier index stays `ready`. |
| `GET /repositories/{id}/jobs/latest` | phase, `files_done/files_total`, `chunks_*`, `progress_ratio`, `error`, `report`. |
| `GET /repositories/{id}/tree` | every known file, including skipped ones with `skip_reason`. |
| `GET /repositories/{id}/file?path=` | content (null for skipped files), symbols, imports, parse info, `has_redactions`. Content is the **redacted** text that was indexed. |
| `GET /repositories/{id}/symbols?q=&limit=` | symbol search by name. |
| `POST /repositories/{id}/search` `{query, top_k?, mode?, language?}` | `mode`: `hybrid` (default) `vector` `keyword`. Returns `results[]` (file, symbol, lines, content, `score`, `similarity`, per-signal breakdown), `evidence` (`none|weak|strong`), `timings_ms`, `candidate_counts`, and the active `embedding` info (`semantic:false` for the dev hash embedder). Requires status `ready` (409 otherwise). |
| `GET /repositories/{id}/issues` | open issues from GitHub (pull requests excluded); GitHub failures are returned with their reason (see error codes above). |

## Chat
`POST /repositories/{id}/chat` `{content (≤4000), conversation_id?, stream=true}`; repository must be `ready`.

- `stream=false` → `{conversation, user_message, assistant_message}`.
- `stream=true` → `text/event-stream` with events, each `data:` a JSON object:
  - `status` `{stage: "retrieving"|"generating", query}`
  - `sources` `{sources: Citation[]}` — **all** retrieved sources, sent before generation
  - `token` `{text}` — raw model output (extractive mode streams its text too)
  - `final` `{answer, citations, retrieved_sources, warnings, confidence, evidence, insufficient_evidence, validation, meta, conversation_id, message_id}`
  - `error` `{code, message}` (then `done`), `done`
- **`answer` in `final` is the validated text and supersedes the streamed tokens.** `citations` are the sources the answer actually cites (invalid `[S#]` removed); `retrieved_sources` are the *remaining, uncited* retrieved sources. Union them to resolve every `[S#]`.
- `Citation`: `{ref, chunk_id, file_path, symbol_name, symbol_kind, parent_name, language, start_line, end_line, commit_sha, score, truncated}`.

| Route | |
|---|---|
| `GET /repositories/{id}/conversations` | newest first |
| `GET /conversations/{id}` · `DELETE /conversations/{id}` | messages with `sources` and `meta` |

## Investigations
| Route | |
|---|---|
| `POST /repositories/{id}/investigations` `{issue_url? | issue_number?}` | **202**, returns the row (status `running`). Exactly one of the two; a URL must be an issue of *this* repository; PRs are rejected. Runs in the background. |
| `GET /repositories/{id}/investigations` | list |
| `GET /investigations/{id}` | poll: `status` (`running|completed|failed`), `steps[{name,label,status,detail}]`, `report` when completed |
| `DELETE /investigations/{id}` | 204 |

`report`: `issue_summary`, `affected_components`, `relevant_files`, `root_causes[{description, reasoning, confidence, refs, status:"hypothesis"}]`, `debugging_steps`, `proposed_patches[{title, file_path, ref, original_code, proposed_code, explanation, risks, anchored, start_line, end_line, diff, match_mode, syntax_check, status:"proposed_unverified", applied:false, tests_run:false}]`, `suggested_tests`, `limitations`, `warnings`, `overall_confidence`, `evidence_strength`, `mode` (`llm|extractive`), `evidence[]` (citations + `retrieval_query`, `relation`), `signals`, `meta`.

## Account
| Route | |
|---|---|
| `GET /settings/llm` | `{user_provider, user_model, saved_keys[{provider,last4}], active{provider,model,configured,source}, server_default, supported_providers, embedding}` |
| `PUT /settings/llm` | `{provider|null, model?, api_key?}` — the key is write-only; `provider:null` returns to the server default |
| `DELETE /settings/llm/keys/{provider}` | 204 |
| `GET /dashboard` | totals, language file counts, recent activity — aggregates over the user's rows only |
