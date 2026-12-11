# Security

Describes implemented controls and known gaps. DevMind has not had an external security review.

## Authentication and sessions
- Passwords: bcrypt over a SHA-256 pre-hash (avoids bcrypt's 72-byte truncation); minimum 10 characters.
- Session: HS256 JWT (24 h by default), set as an **httpOnly, SameSite=Lax** cookie (`Secure` required in production) and also accepted as a Bearer token for API clients.
- **CSRF:** for cookie-authenticated requests with unsafe methods the API requires `X-Requested-With: devmind`; browsers cannot add that header cross-site without a CORS preflight, which only `CORS_ORIGINS` passes. Bearer-token requests are not subject to the check.
- Login/registration errors don't reveal whether an email exists beyond what registration inherently does (duplicate email returns a conflict).
- Rate limiting (in-memory, per process, per client): auth 10/min, LLM-backed endpoints (chat, investigations, connect) 20/min, others 120/min. A multi-process deployment needs a shared store.

## Authorization
Every repository, file, conversation and investigation is looked up with the current user's id. Resources owned by someone else return **404**, not 403, so existence is not disclosed. Tested in `test_repositories_api`, `test_rag`, `test_investigation`, `test_account`.

## GitHub / SSRF
Only `https://github.com/<owner>/<repo>` (and issue URLs for that same repo) are accepted; URLs are parsed strictly (no userinfo, ports, other hosts, path tricks) and the server then calls fixed GitHub API/raw hosts itself — user input is never used as a request URL. `GITHUB_TOKEN` is server-side only.

## Secrets in indexed code
- Files whose names look like secrets (`.env*`, `*.pem`, `id_rsa`, `.npmrc`, `*.tfstate`, service-account JSON, …) are skipped entirely.
- In other files, patterns for private keys, AWS/GitHub/Slack/OpenAI/Groq/Google keys, JWTs and `key = "…"`-style assignments are replaced with `[REDACTED]` before storage, preserving line numbers. This is pattern-based and **will miss secrets that don't match** (e.g. custom formats); don't index repositories you wouldn't want an LLM provider to see. Retrieved snippets are sent to the configured LLM provider.

## LLM key handling
User API keys are encrypted with Fernet (key derived from `SECRET_KEY`), stored in `user_api_keys`, never returned (only `last4`), never logged, and deleted via `DELETE /settings/llm/keys/{provider}`. Rotating `SECRET_KEY` makes stored keys undecryptable (users must re-enter them) and invalidates sessions.

## Prompt injection
Retrieved code, issue text and user questions are treated as untrusted: delimiter neutralisation, an explicit system rule not to follow embedded instructions, regex flagging surfaced as warnings, history stripped of old citations. These **reduce but cannot eliminate** injection risk. The blast radius is limited by design: the model has no tools, cannot execute code or make network requests, and its output is rendered as Markdown without raw HTML (`react-markdown`; `javascript:` links dropped; external links `rel="noopener noreferrer"`).

## Generated code
Proposed patches and tests are text. The backend never writes them to a repository, applies them, or executes them; they are labelled *proposed / unverified / not run* in the API and UI.

## Production configuration
`ENVIRONMENT=production` refuses to start with the default `SECRET_KEY`, a key shorter than 32 characters, or `COOKIE_SECURE=false`. Responses carry `X-Content-Type-Options`, `Referrer-Policy`; the Next.js app adds `X-Content-Type-Options`, `Referrer-Policy` and `X-Frame-Options: DENY` (see `frontend/next.config.mjs`). Errors returned to clients never include stack traces; unexpected exceptions are logged with a request id.

## Known gaps
- No email verification or password reset; no MFA or OAuth.
- Rate limiter is per process and in memory; no account lockout. Behind the bundled Docker setup all users share one bucket (the peer is the web container), see [deployment.md](deployment.md#scaling-out).
- JWTs cannot be revoked server-side before expiry (logout clears the cookie only).
- Docker images were built and run (see [deployment.md](deployment.md)) but not scanned for vulnerabilities. `pip-audit` (requirements.txt) and `npm audit` were clean on 2026-12-11 (the `npm audit` postcss advisory in Next 15 was cleared with an `overrides` entry); both run in CI as **non-blocking** steps.
- Secret redaction is heuristic (see above).
- No CSP header beyond what Next.js sets by default.
