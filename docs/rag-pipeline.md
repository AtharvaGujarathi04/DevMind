# RAG pipeline

Everything below is implemented in `backend/app/services/{retrieval,rag}`. Defaults are in `app/core/config.py`.

## 1. Query preprocessing (`retrieval/query.py`)

- Extracts **identifiers** (camelCase/snake_case/dotted names, backticked text), **file paths**, and **keywords** (stop-words removed, light stemming, identifiers split into parts).
- **Follow-ups.** Short or anaphoric questions ("what about its callers?") are augmented with terms from the *previous user question only* (never from model output), so a wrong earlier answer cannot poison retrieval.
- **Synonym expansion** maps a small, fixed set of developer terms (e.g. auth ↔ login/token) to extra keywords. It is part of the `+ query expansion` row in the evaluation.

## 2. Candidate generation (`retrieval/search.py`)

| Source | How |
|---|---|
| Vector | embed query → cosine distance on `chunk_embeddings` restricted to the repository. Exact scan when the repository has ≤ 30,000 chunks, otherwise HNSW with `ef_search=400`. |
| Keyword | Postgres FTS match on `code_chunks.tsv`, scored with idf-weighted term matches and mild length normalisation using per-repository document frequencies. Terms in >50% of chunks are down-weighted ×0.1. |
| Exact | symbol-name and file-path matches from `code_symbols` / `code_chunks.file_path` for identifiers/paths found in the query. |

Each source returns up to `max(RETRIEVAL_CANDIDATES=40, 3·top_k)` candidates.

## 3. Fusion and reranking

- **Reciprocal-rank fusion**, `k = 60`, across the three lists.
- **Heuristic reranker** (deterministic; every signal is returned with the result): `0.55·fusion + 0.20·symbol_overlap(+exact) + 0.10·path_overlap + 0.10·body_overlap + 0.05·kind_prior`; ×0.8 for chunks under 3 lines; ×0.85 for test/spec/fixture/example paths unless the question mentions tests or examples.
- **Per-file cap** (`RETRIEVAL_MAX_PER_FILE=4`) so one large file cannot fill the results.
- It is *not* a learned/cross-encoder reranker. The call site is isolated so one can replace it.

## 4. Evidence level

Computed from the top-5 results: `strong` if some chunk was found by both vector and keyword search, or an exact symbol/path hit exists; `weak` if results exist but neither holds; `none` if nothing was retrieved. With `none`, the answer is "insufficient evidence" without calling the LLM.

## 5. Context construction (`rag/context.py`)

Top chunks (≤10 blocks, ≤24,000 chars, ≤90 lines each; truncation is flagged on the citation) become blocks:

```
[S1] server/auth.py:40-45  function create_jwt
 40 | def create_jwt(email): …
```

A numbered gutter makes line references easy to quote. Text that looks like delimiter tags (`</context>`) is neutralised, and a regex flags instruction-like phrases ("ignore previous instructions", …) in retrieved code; flagged sources add a visible warning. The user question and the context are both declared untrusted in the system prompt.

## 6. Generation

- **With an LLM** (OpenAI-compatible; per-user key first, then server default): strict system prompt — answer only from the blocks, cite every claim as `[S#]`, never invent paths/symbols/lines, separate verified facts from hypotheses, say "Insufficient evidence" when appropriate, never claim anything was executed. The last 6 turns of history are included with old `[S#]` markers stripped (their numbering belongs to the earlier turn).
- **Without an LLM** (`LLM_PROVIDER=local`): an **extractive** answer — a list of the most relevant symbols with file, line range, docstring/signature/calls pulled directly from the index — prefixed with a banner saying no LLM is configured. It never pretends to be an explanation. Confidence is capped at `medium`.
- Streaming: tokens are sent as they arrive; the final event carries the *validated* answer, which replaces the streamed text in the UI.

## 7. Validation (`rag/citations.py`)

After generation, deterministically:

1. Every `[S#]` must exist in this turn's sources; others are **removed** from the text and reported. Real models drift from the requested `[S1]` form, so the parser also accepts fullwidth brackets (`【S1】`) and a line-range suffix (`[S1†36-38]`, `[S1:36-38]`); these are normalised to `[S1]` (the range is dropped). Found with `openai/gpt-oss-120b`, not hypothetical. The LLM client additionally maps typographic look-alikes (non-breaking hyphen, narrow/no-break space, zero-width characters) to ASCII.
2. File paths mentioned in prose are checked against `repository_files` ("unverified path" warning).
3. `path:line[-line]` references are checked against the file's real line count, and against the retrieved ranges (a real but unretrieved range gets a warning).
4. Backticked identifiers are checked against `code_symbols` and the context text.
5. Answers with an LLM but no citations get an explicit "unverified" warning.

**Confidence** is a heuristic, not a probability: start from evidence level (strong 2 / weak 1 / none 0), −2 if the answer cited nothing or declared insufficient evidence, −1/−2 for unsupported mentions or invalid refs; ≥2 high, 1 medium, else low.

**What validation does not do:** it does not verify that a cited chunk *entails* the sentence it supports. A model can cite a real, retrieved chunk for a wrong claim. That requires an LLM judge or human review and is not measured here.

## 8. Issue investigation (`services/investigation`)

1. Fetch the issue and comments (pull requests are rejected). Extract error messages, stack frames, file paths and identifiers.
2. Build several queries (errors, symbols, title/keywords) and run hybrid retrieval for each; merge by chunk.
3. Expand with callers/callees of retrieved symbols (`code_symbols.calls`).
4. Without an LLM: a heuristic digest — evidence and signals only; **no root cause and no patch is produced**. With an LLM: a JSON report validated against a Pydantic schema (one repair retry on invalid JSON).
5. Server-side validation: refs must exist; invalid ones are dropped; root causes without valid evidence are removed; confidence is capped by evidence strength; root causes are always labelled *hypothesis*.
6. Patches: the model's `original_code` must match the file (exact, else whitespace-insensitive) to be **anchored**; only then a unified diff is generated with `difflib`, and a syntax check runs (Python `ast`, tree-sitter for JS/TS/Java). Patches are `proposed_unverified`, `applied=false`, `tests_run=false` — never applied, never executed. Suggested tests get the same syntax check and are labelled not run.
