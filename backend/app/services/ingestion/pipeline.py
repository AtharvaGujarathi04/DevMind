"""Repository indexing pipeline: tree -> filter -> fetch -> redact -> parse -> chunk -> embed -> persist.

Properties
* Idempotent: files are keyed by (repository, path); unchanged blobs (same git blob SHA, pipeline config and
  embedding model) are skipped, changed files replace their old rows atomically, vanished files are deleted.
* Embedding reuse: chunks whose embedding input is unchanged re-use a stored vector instead of calling the provider.
* Honest: every skipped / failed file is counted with a reason and exposed in the job report and repository record.
"""

import asyncio
import hashlib
import logging
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import GitHubRateLimitError, UpstreamError
from app.db.session import get_sessionmaker
from app.models import ChunkEmbedding, CodeChunk, CodeSymbol, IndexingJob, Repository, RepositoryFile
from app.services.embeddings.providers import EmbeddingProvider, embed_in_batches, get_embedding_provider
from app.services.github.client import TreeEntry
from app.services.ingestion.filters import classify_content, classify_path, priority
from app.services.ingestion.redaction import redact_secrets
from app.services.ingestion.source import RepoSource
from app.services.parsing import ParsedFile, ParseError, parse_source
from app.services.parsing.chunker import ChunkLimits, ChunkSpec, chunk_fallback, chunk_parsed
from app.services.parsing.text import build_search_text, embedding_text

logger = logging.getLogger(__name__)

PIPELINE_VERSION = 1
CONTENT_SKIP_REASONS = {"binary_file", "non_utf8", "generated_file", "minified_or_data"}
FILE_BATCH = 25
MAX_STORED_SKIPPED = 4000


def pipeline_fingerprint(s: Settings) -> int:
    raw = f"{PIPELINE_VERSION}:{s.max_chunk_lines}:{s.max_chunk_chars}:{s.fallback_chunk_lines}:{s.fallback_chunk_overlap}"
    return zlib.crc32(raw.encode()) & 0x7FFFFFFF


def limits_from(s: Settings) -> ChunkLimits:
    return ChunkLimits(s.max_chunk_lines, s.max_chunk_chars, s.fallback_chunk_lines, s.fallback_chunk_overlap)


def sha256(text_: str) -> str:
    return hashlib.sha256(text_.encode("utf-8", "replace")).hexdigest()


@dataclass
class ProcessedFile:
    entry: TreeEntry
    language: str | None
    content: str
    parsed: ParsedFile | None
    chunks: list[ChunkSpec]
    parse_method: str
    parse_error: str | None
    redactions: int


def process_file(entry: TreeEntry, language: str | None, content: str, lim: ChunkLimits) -> ProcessedFile:
    """CPU-bound: parse + chunk one file. Runs in a worker thread."""
    parsed: ParsedFile | None = None
    error: str | None = None
    try:
        parsed = parse_source(entry.path, language, content)
    except ParseError as exc:
        error = str(exc)
    except Exception as exc:  # parser bug must not take down indexing; recorded and falls back
        logger.exception("Unexpected parser failure for %s", entry.path)
        error = f"parser crashed: {type(exc).__name__}"
    if parsed is not None:
        chunks = chunk_parsed(content, entry.path, parsed, lim)
        method = parsed.method
        error = error or parsed.error
        if not chunks:  # e.g. only whitespace/trivial lines
            chunks = chunk_fallback(content, language, lim)
    else:
        chunks = chunk_fallback(content, language, lim)
        method = "fallback"
    return ProcessedFile(entry, language, content, parsed, chunks, method, error, 0)


async def _set_job(session: AsyncSession, job: IndexingJob, **fields) -> None:
    for k, v in fields.items():
        setattr(job, k, v)
    await session.commit()


async def index_repository(
    repo_id: UUID, job_id: UUID, source: RepoSource, provider: EmbeddingProvider | None = None
) -> None:
    s = get_settings()
    provider = provider or get_embedding_provider()
    async with get_sessionmaker()() as session:
        repo = await session.get(Repository, repo_id)
        job = await session.get(IndexingJob, job_id)
        if repo is None or job is None:
            logger.warning("index_repository: repo or job vanished (%s / %s)", repo_id, job_id)
            return
        full_name = repo.full_name
        try:
            await _run(session, repo, job, source, provider, s)
        except Exception as exc:
            await session.rollback()
            logger.exception("Indexing failed for %s", full_name)
            message = exc.message if hasattr(exc, "message") else f"{type(exc).__name__}: {exc}"
            repo = await session.get(Repository, repo_id)
            job = await session.get(IndexingJob, job_id)
            if repo and job:
                repo.status = "failed"
                repo.status_message = str(message)[:1000]
                job.status, job.phase, job.error = "failed", "failed", str(message)[:1000]
                job.finished_at = datetime.now(UTC)
                await session.commit()
            if isinstance(exc, GitHubRateLimitError | UpstreamError):
                return
            raise


async def _run(
    session: AsyncSession,
    repo: Repository,
    job: IndexingJob,
    source: RepoSource,
    provider: EmbeddingProvider,
    s: Settings,
) -> None:
    lim = limits_from(s)
    fingerprint = pipeline_fingerprint(s)
    now = datetime.now(UTC)
    repo.status, repo.status_message = "indexing", None
    job.status, job.phase, job.started_at = "running", "metadata", now
    await session.commit()

    # ---- 1. metadata
    meta = await source.fetch_meta()
    repo.default_branch, repo.head_sha, repo.description = meta.default_branch, meta.head_sha, meta.description
    repo.primary_language, repo.stars, repo.size_kb = meta.primary_language, meta.stars, meta.size_kb
    repo.embedding_model, repo.embedding_dimensions = provider.model, provider.dimensions
    repo.embedding_semantic = provider.semantic
    job.commit_sha = meta.head_sha
    await _set_job(session, job, phase="tree")

    # ---- 2. tree + path-level filtering
    tree = await source.list_tree(meta.head_sha)
    skipped: Counter[str] = Counter()
    skipped_rows: list[tuple[TreeEntry, str | None, str]] = []
    included: list[tuple[TreeEntry, str]] = []
    for e in tree.entries:
        d = classify_path(e.path, e.size, max_file_bytes=s.max_file_bytes)
        if d.include:
            assert d.language
            included.append((e, d.language))
        else:
            skipped[d.reason or "skipped"] += 1
            if d.reason != "excluded_directory":
                skipped_rows.append((e, d.language, d.reason or "skipped"))
    if tree.submodules:
        skipped["submodule"] += len(tree.submodules)

    # repo-level limits: keep highest-priority files, report the rest
    included.sort(key=lambda t: priority(t[0].path, t[1]))
    kept: list[tuple[TreeEntry, str]] = []
    total_bytes, limit_hit = 0, False
    for e, lang in included:
        if len(kept) >= s.max_repo_files or total_bytes + e.size > s.max_repo_bytes:
            limit_hit = True
            skipped["repo_limit"] += 1
            skipped_rows.append((e, lang, "repo_limit"))
            continue
        kept.append((e, lang))
        total_bytes += e.size
    truncated = limit_hit or tree.truncated
    repo.tree_file_count = len(tree.entries)
    job.files_total = len(kept)
    await _set_job(session, job, phase="indexing")

    # ---- 3. reconcile with existing rows
    existing = {
        f.path: f
        for f in (await session.scalars(select(RepositoryFile).where(RepositoryFile.repository_id == repo.id))).all()
    }
    incomplete_rows = await session.execute(
        text(
            "SELECT DISTINCT c.file_id FROM code_chunks c LEFT JOIN chunk_embeddings e "
            "ON e.chunk_id = c.id AND e.model = :m WHERE c.repository_id = :r AND e.chunk_id IS NULL"
        ),
        {"m": provider.model, "r": repo.id},
    )
    incomplete_ids = {row[0] for row in incomplete_rows}

    keep_paths = {e.path for e, _ in kept}
    # files rejected after download (binary/generated/...) are remembered by blob SHA so re-indexing never re-downloads them
    prior_content_skips = {
        p: f for p, f in existing.items() if f.status == "skipped" and f.skip_reason in CONTENT_SKIP_REASONS
    }
    stale = [f.id for p, f in existing.items() if p not in keep_paths and f.status == "indexed"]
    if stale:
        await session.execute(delete(RepositoryFile).where(RepositoryFile.id.in_(stale)))
    # refresh skipped rows wholesale (cheap, metadata only)
    await session.execute(
        delete(RepositoryFile).where(RepositoryFile.repository_id == repo.id, RepositoryFile.status != "indexed")
    )
    for s_entry, s_lang, s_reason in skipped_rows[:MAX_STORED_SKIPPED]:
        session.add(
            RepositoryFile(
                repository_id=repo.id,
                path=s_entry.path,
                language=s_lang,
                size_bytes=s_entry.size,
                blob_sha=s_entry.sha,
                status="skipped",
                skip_reason=s_reason,
                commit_sha=meta.head_sha,
            )
        )
    await session.commit()
    existing = {p: f for p, f in existing.items() if f.status == "indexed" and p in keep_paths}

    todo: list[tuple[TreeEntry, str]] = []
    unchanged = 0
    content_skips: Counter[str] = Counter()
    for e, lang in kept:
        row = existing.get(e.path)
        prior = prior_content_skips.get(e.path)
        if prior is not None and prior.blob_sha == e.sha:
            content_skips[prior.skip_reason or "binary_file"] += 1
            session.add(
                RepositoryFile(
                    repository_id=repo.id,
                    path=e.path,
                    language=lang,
                    size_bytes=e.size,
                    blob_sha=e.sha,
                    status="skipped",
                    skip_reason=prior.skip_reason,
                    commit_sha=meta.head_sha,
                )
            )
        elif (
            row
            and row.status == "indexed"
            and row.blob_sha == e.sha
            and row.pipeline_version == fingerprint
            and row.id not in incomplete_ids
        ):
            unchanged += 1
        else:
            todo.append((e, lang))
    job.files_unchanged = unchanged
    job.files_done = unchanged
    await session.commit()

    # ---- 4. process changed files in batches
    sem = asyncio.Semaphore(s.github_fetch_concurrency)
    failed_files: list[dict] = []
    chunks_embedded = chunks_reused = 0

    async def fetch(e: TreeEntry) -> bytes | Exception:
        async with sem:
            try:
                return await source.fetch_file(e, meta.head_sha)
            except GitHubRateLimitError:
                raise
            except Exception as exc:  # recorded per file; whole job fails only if most files fail
                logger.warning("fetch failed for %s: %s", e.path, exc)
                return exc

    for i in range(0, len(todo), FILE_BATCH):
        batch = todo[i : i + FILE_BATCH]
        blobs = await asyncio.gather(*(fetch(e) for e, _ in batch))
        processed: list[ProcessedFile] = []
        for (e, lang), blob in zip(batch, blobs, strict=True):
            if isinstance(blob, Exception):
                failed_files.append({"path": e.path, "error": f"{type(blob).__name__}: {blob}"[:200]})
                continue
            text_, c_reason = classify_content(blob)
            if c_reason or text_ is None:
                content_skips[c_reason or "binary_file"] += 1
                await _upsert_skipped(
                    session, repo.id, existing.get(e.path), e, lang, c_reason or "binary_file", meta.head_sha
                )
                continue
            clean, n_red = redact_secrets(text_)
            pf = await asyncio.to_thread(process_file, e, lang, clean, lim)
            pf.redactions = n_red
            processed.append(pf)
        emb_new, emb_reused = await _persist_batch(
            session, repo, processed, existing, provider, s, meta.head_sha, fingerprint
        )
        chunks_embedded += emb_new
        chunks_reused += emb_reused
        job.files_done = unchanged + min(len(todo), i + len(batch)) - len(failed_files)
        job.chunks_embedded, job.chunks_reused = chunks_embedded, chunks_reused
        job.progress_ratio = min(1.0, (i + len(batch)) / max(1, len(todo)))
        await session.commit()

    for reason, n in content_skips.items():
        skipped[reason] += n

    # ---- 5. finalize
    await _set_job(session, job, phase="finalizing")
    await session.execute(
        update(RepositoryFile)
        .where(RepositoryFile.repository_id == repo.id, RepositoryFile.status == "indexed")
        .values(commit_sha=meta.head_sha)
    )
    await session.execute(update(CodeChunk).where(CodeChunk.repository_id == repo.id).values(commit_sha=meta.head_sha))

    files_n = await session.scalar(
        select(func.count())
        .select_from(RepositoryFile)
        .where(RepositoryFile.repository_id == repo.id, RepositoryFile.status == "indexed")
    )
    sym_n = await session.scalar(
        select(func.count()).select_from(CodeSymbol).where(CodeSymbol.repository_id == repo.id)
    )
    chunk_n = await session.scalar(
        select(func.count()).select_from(CodeChunk).where(CodeChunk.repository_id == repo.id)
    )
    bytes_n = await session.scalar(
        select(func.coalesce(func.sum(RepositoryFile.size_bytes), 0)).where(
            RepositoryFile.repository_id == repo.id, RepositoryFile.status == "indexed"
        )
    )
    lang_rows = (
        await session.execute(
            text(
                "SELECT f.language, count(DISTINCT f.id), COALESCE(sum(f.line_count), 0) FROM repository_files f "
                "WHERE f.repository_id = :r AND f.status = 'indexed' GROUP BY f.language"
            ),
            {"r": repo.id},
        )
    ).all()
    sym_rows: dict[str | None, int] = dict((await session.execute(text(
        "SELECT f.language, count(*) FROM code_symbols s JOIN repository_files f ON f.id = s.file_id "
        "WHERE s.repository_id = :r GROUP BY f.language"), {"r": repo.id})).all())  # fmt: skip
    repo.language_stats = {
        lang or "other": {"files": n, "lines": int(lines), "symbols": int(sym_rows.get(lang, 0))}
        for lang, n, lines in lang_rows
    }
    repo.indexed_file_count, repo.symbol_count, repo.chunk_count, repo.indexed_bytes = (
        files_n or 0,
        sym_n or 0,
        chunk_n or 0,
        int(bytes_n or 0),
    )
    repo.skipped_file_count = sum(skipped.values())
    repo.skip_summary = dict(skipped)
    repo.is_truncated = bool(truncated or failed_files)
    repo.last_indexed_at = datetime.now(UTC)

    warnings: list[str] = []
    if tree.truncated:
        warnings.append("GitHub truncated the repository tree listing; some files were not visible to DevMind.")
    if limit_hit:
        warnings.append(
            f"Repository exceeds configured limits (MAX_REPO_FILES={s.max_repo_files}, MAX_REPO_BYTES={s.max_repo_bytes}); {skipped['repo_limit']} lower-priority files were not indexed."
        )
    if failed_files:
        warnings.append(f"{len(failed_files)} files could not be downloaded and are not indexed.")
    if not provider.semantic:
        warnings.append(f"Embedding provider '{provider.name}' is lexical (dev mode), not a semantic model.")

    if (files_n or 0) == 0:
        repo.status, repo.status_message = (
            "failed",
            "No supported source files were indexed (all files were filtered, too large or failed).",
        )
    elif todo and len(failed_files) > len(todo) / 2:
        repo.status, repo.status_message = (
            "failed",
            f"Most file downloads failed ({len(failed_files)}/{len(todo)}). Re-index later.",
        )
    else:
        repo.status = "ready"
        repo.status_message = " ".join(warnings) or None
    job.status = "completed" if repo.status == "ready" else "failed"
    job.phase = "done" if repo.status == "ready" else "failed"
    job.error = repo.status_message if repo.status == "failed" else None
    job.finished_at = datetime.now(UTC)
    job.progress_ratio = 1.0
    job.chunks_total = chunk_n or 0
    job.report = {
        "skipped": dict(skipped),
        "failed_files": failed_files[:25],
        "warnings": warnings,
        "truncated": repo.is_truncated,
        "unchanged_files": unchanged,
        "processed_files": len(todo) - len(failed_files),
        "limits": {
            "max_file_bytes": s.max_file_bytes,
            "max_repo_files": s.max_repo_files,
            "max_repo_bytes": s.max_repo_bytes,
        },
        "embedding": provider.describe(),
    }
    await session.commit()
    logger.info(
        "Indexed %s: %d files, %d symbols, %d chunks (%d embedded, %d reused, %d unchanged files)",
        repo.full_name,
        files_n,
        sym_n,
        chunk_n,
        chunks_embedded,
        chunks_reused,
        unchanged,
    )


async def _upsert_skipped(
    session: AsyncSession,
    repo_id: UUID,
    row: RepositoryFile | None,
    e: TreeEntry,
    lang: str | None,
    reason: str,
    sha: str,
) -> None:
    if row is not None:
        await session.execute(delete(RepositoryFile).where(RepositoryFile.id == row.id))
    session.add(
        RepositoryFile(
            repository_id=repo_id,
            path=e.path,
            language=lang,
            size_bytes=e.size,
            blob_sha=e.sha,
            status="skipped",
            skip_reason=reason,
            commit_sha=sha,
        )
    )
    await session.flush()


async def _persist_batch(
    session: AsyncSession,
    repo: Repository,
    processed: list[ProcessedFile],
    existing: dict[str, RepositoryFile],
    provider: EmbeddingProvider,
    s: Settings,
    commit_sha: str,
    fingerprint: int,
) -> tuple[int, int]:
    if not processed:
        return 0, 0

    # embedding inputs for every chunk of the batch
    inputs: list[tuple[ProcessedFile, ChunkSpec, str, str]] = []
    for pf in processed:
        for spec in pf.chunks:
            etext = embedding_text(
                language=pf.language,
                kind=spec.symbol_kind,
                qualified_name=spec.qualified_name,
                path=pf.entry.path,
                docstring=spec.docstring,
                content=spec.content,
            )
            inputs.append((pf, spec, etext, sha256(f"{provider.model}\n{etext}")))

    # reuse existing vectors (old rows are still present until replaced below)
    hashes = list({h for *_, h in inputs})
    reused_vecs: dict[str, list[float]] = {}
    if hashes:
        rows = await session.execute(
            select(ChunkEmbedding.input_hash, ChunkEmbedding.embedding)
            .where(ChunkEmbedding.repository_id == repo.id, ChunkEmbedding.model == provider.model, ChunkEmbedding.input_hash.in_(hashes))
        )  # fmt: skip
        for h, vec in rows:
            reused_vecs.setdefault(h, [float(x) for x in vec])
    to_embed = {h: t for _, _, t, h in inputs if h not in reused_vecs}
    new_vecs: dict[str, list[float]] = {}
    if to_embed:
        keys = list(to_embed)
        vecs = await embed_in_batches(provider, [to_embed[k] for k in keys], s.embedding_batch_size)
        new_vecs = dict(zip(keys, vecs, strict=True))
    all_vecs = {**reused_vecs, **new_vecs}

    # replace rows file by file
    file_rows: dict[str, RepositoryFile] = {}
    for pf in processed:
        old = existing.get(pf.entry.path)
        if old is not None:
            await session.execute(delete(CodeChunk).where(CodeChunk.file_id == old.id))
            await session.execute(delete(CodeSymbol).where(CodeSymbol.file_id == old.id))
            row = old
        else:
            row = RepositoryFile(repository_id=repo.id, path=pf.entry.path)
            session.add(row)
        row.language, row.size_bytes, row.blob_sha = pf.language, pf.entry.size, pf.entry.sha
        row.content, row.content_hash = pf.content, sha256(pf.content)
        row.line_count = pf.content.count("\n") + (0 if pf.content.endswith("\n") else 1)
        row.status, row.skip_reason, row.commit_sha = "indexed", None, commit_sha
        row.parse_method, row.parse_error = pf.parse_method, pf.parse_error
        row.imports = pf.parsed.imports if pf.parsed else []
        row.has_redactions = pf.redactions > 0
        row.pipeline_version = fingerprint
        file_rows[pf.entry.path] = row
        existing[pf.entry.path] = row
    await session.flush()

    sym_ids: dict[tuple[str, int], UUID] = {}
    for pf in processed:
        if not pf.parsed:
            continue
        frow = file_rows[pf.entry.path]
        for idx, sym in enumerate(pf.parsed.symbols):
            cs = CodeSymbol(
                repository_id=repo.id, file_id=frow.id, file_path=pf.entry.path, name=sym.name[:300], qualified_name=sym.qualified_name[:600],
                kind=sym.kind, parent_name=sym.parent[:300] if sym.parent else None, start_line=sym.start_line, end_line=sym.end_line,
                signature=sym.signature, docstring=sym.docstring[:2000] if sym.docstring else None, calls=sym.calls,
            )  # fmt: skip
            session.add(cs)
            await session.flush()
            sym_ids[(pf.entry.path, idx)] = cs.id

    chunk_objs: list[tuple[CodeChunk, str]] = []
    counters: Counter[str] = Counter()
    for pf, spec, _etext, ihash in inputs:
        frow = file_rows[pf.entry.path]
        ci = counters[pf.entry.path]
        counters[pf.entry.path] += 1
        chunk = CodeChunk(
            repository_id=repo.id, file_id=frow.id, symbol_id=sym_ids.get((pf.entry.path, spec.symbol_index)) if spec.symbol_index is not None else None,
            commit_sha=commit_sha, file_path=pf.entry.path, language=pf.language, symbol_name=spec.symbol_name, symbol_kind=spec.symbol_kind,
            parent_name=spec.parent_name, start_line=spec.start_line, end_line=spec.end_line, chunk_index=ci, part=spec.part, parts_total=spec.parts_total,
            content=spec.content, content_hash=sha256(spec.content), chunking_method=spec.method,
            search_text=build_search_text(path=pf.entry.path, qualified_name=spec.qualified_name, docstring=spec.docstring, signature=spec.signature, content=spec.content),
        )  # fmt: skip
        session.add(chunk)
        chunk_objs.append((chunk, ihash))
    await session.flush()
    if chunk_objs:
        await session.execute(
            insert(ChunkEmbedding),
            [
                {
                    "chunk_id": c.id,
                    "repository_id": repo.id,
                    "embedding": all_vecs[h],
                    "model": provider.model,
                    "dimensions": provider.dimensions,
                    "input_hash": h,
                }
                for c, h in chunk_objs
            ],
        )
    n_reused = sum(1 for _, h in chunk_objs if h in reused_vecs)
    return len(chunk_objs) - n_reused, n_reused
