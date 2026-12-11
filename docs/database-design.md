# Database design

PostgreSQL 16 with the `vector` extension. Schema is created by Alembic migration `0001_initial_schema` (hand-edited for the extension, HNSW index, generated column and partial unique index); `0002` adds `repositories.embedding_semantic` (nullable boolean: whether the embedder used for the index is a semantic model). The test suite builds its schema from the real migration, not `create_all`.

```mermaid
erDiagram
  users ||--o{ repositories : owns
  users ||--o{ user_api_keys : has
  users ||--o{ conversations : has
  users ||--o{ investigations : runs
  repositories ||--o{ repository_files : contains
  repositories ||--o{ code_symbols : contains
  repositories ||--o{ code_chunks : contains
  repositories ||--o{ indexing_jobs : has
  repositories ||--o{ conversations : scopes
  repositories ||--o{ investigations : scopes
  repository_files ||--o{ code_symbols : defines
  repository_files ||--o{ code_chunks : split_into
  code_symbols ||--o{ code_chunks : "symbol_id (nullable)"
  code_chunks ||--|| chunk_embeddings : embedded_as
  conversations ||--o{ messages : has
  investigations ||--o{ investigation_evidence : cites
  code_chunks ||--o{ investigation_evidence : "chunk_id (nullable)"
```

All ids are UUIDs except `chunk_embeddings.chunk_id` (also a UUID, it is the primary key). All child tables cascade on delete from their repository/user.

## Tables

**users** — `email` (unique index), `password_hash` (bcrypt over a SHA-256 pre-hash), `display_name`, `llm_provider`, `llm_model`.

**user_api_keys** — one row per `(user_id, provider)` (unique): `encrypted_key` (Fernet token), `last4`. The plaintext key is never stored or returned.

**repositories** — `owner_id`, `source` (`github`; `local` only in tests/evaluation), `gh_owner`, `name`, `full_name`, `url`, GitHub metadata (`description`, `default_branch`, `head_sha`, `primary_language`, `stars`, `size_kb`), `status` (`pending|indexing|ready|failed`), `status_message`, counters (`tree_file_count`, `indexed_file_count`, `skipped_file_count`, `symbol_count`, `chunk_count`, `indexed_bytes`), `skip_summary` (JSON reason → count), `language_stats` (JSON), `is_truncated`, `embedding_model/dimensions`, `last_indexed_at`. Unique `(owner_id, full_name)`.

**repository_files** — per path: `language`, `size_bytes`, `blob_sha` (git blob SHA used for change detection), `content_hash`, `commit_sha`, `content` (redacted text; null for skipped files), `line_count`, `status` (`indexed|skipped|failed`), `skip_reason`, `parse_method` (`ast|tree-sitter|fallback`), `parse_error`, `imports` (JSON), `has_redactions`, `pipeline_version` (fingerprint). Unique `(repository_id, path)`.

**code_symbols** — `name`, `qualified_name`, `kind`, `parent_name`, `start_line`, `end_line`, `signature`, `docstring`, `calls` (JSON array, GIN-indexed for callers lookup). Index `(repository_id, name)`.

**code_chunks** — retrieval unit: `file_path`, `language`, `symbol_name/kind/parent_name`, `start_line`, `end_line`, `chunk_index`, `part/parts_total`, `content`, `content_hash`, `commit_sha`, `chunking_method`, `search_text` (identifiers/path/doc words used for keyword matching), and `tsv` — a **generated** `tsvector` over `search_text || ' ' || content` with a GIN index. Unique `(file_id, chunk_index)`.

**chunk_embeddings** — `chunk_id` (PK, FK), `repository_id`, `embedding vector(384)`, `model`, `dimensions`, `input_hash`. Indexes: HNSW (`vector_cosine_ops`), `(repository_id, input_hash)` for reuse across re-indexes.

**indexing_jobs** — `status` (`queued|running|completed|failed`), `phase` (`queued, metadata, tree, indexing, finalizing, done, failed`), progress counters, `commit_sha`, `error`, `report` (JSON: skipped, failed files, warnings, embedding info). A **partial unique index** (`uq_indexing_jobs_active_per_repo`) allows only one `queued`/`running` job per repository.

**conversations / messages** — `messages.sources` (validated citations as shown to the user) and `messages.meta` (warnings, confidence, evidence level, validation counts, uncited retrieved sources, timings, LLM info). Assistant messages for failed requests are stored with the error.

**investigations** — `issue_number`, `issue_url`, `issue_title`, `issue_snapshot` (labels, body, comments, injection flag), `status`, `steps` (JSON progress), `report` (JSON, validated server-side), `error`, `commit_sha`, `llm_provider/model`. **investigation_evidence** — normalized evidence rows (`ref`, path, symbol, lines, snippet, score, `retrieval_query`).

## Vector & keyword indexes

- Vector: cosine distance; exact scan for repositories ≤ `RETRIEVAL_EXACT_SCAN_MAX_CHUNKS` (30,000) filtered by `repository_id`, HNSW (`ef_search` 400) above.
- Keyword: Postgres full-text matching on `tsv`. Candidates are scored with an idf-weighted term-match sum plus mild length normalisation (BM25-*inspired*: no term-frequency saturation), using **per-repository** document frequencies so words common in one repo don't dominate; terms present in more than half of a repository's chunks are down-weighted by 10×.

## Dimension

The vector column is `vector(384)`; the migration and `EMBEDDING_DIMENSIONS` must agree. Changing the model to a different dimension requires a new migration and re-indexing.
