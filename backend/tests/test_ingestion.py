import pytest
from sqlalchemy import func, select

from app.models import ChunkEmbedding, CodeChunk, CodeSymbol, RepositoryFile
from app.services.ingestion.pipeline import index_repository
from app.services.ingestion.source import LocalDirSource
from tests.conftest import index_fixture, make_repo, register

EXPECTED_INDEXED = {
    "README.md", "docs/CHANGELOG.md", "java/src/main/java/shop/InventoryService.java", "server/api.py", "server/auth.py",
    "server/config.py", "server/db.py", "server/orders.py", "web/src/apiClient.ts", "web/src/cart.js",
}  # fmt: skip


@pytest.fixture
async def user(client):
    return await register(client)


async def test_indexes_fixture_and_reports_skips(db, fixture_repo, user):
    repo, job = await index_fixture(db, fixture_repo)
    assert repo.status == "ready", repo.status_message
    files = (await db.scalars(select(RepositoryFile).where(RepositoryFile.repository_id == repo.id))).all()
    indexed = {f.path for f in files if f.status == "indexed"}
    assert indexed == EXPECTED_INDEXED
    skipped = {f.path: f.skip_reason for f in files if f.status == "skipped"}
    assert skipped[".env"] == "secret_file"
    assert skipped["server/deploy.pem"] == "secret_file"
    assert skipped["web/logo.png"] == "binary_file"
    assert skipped["web/package-lock.json"] == "generated_file"
    assert skipped["web/big.ts"] == "too_large"
    assert skipped["data/blob.py"] == "binary_file"  # NUL bytes detected after download
    assert "web/node_modules/lib/index.js" not in skipped  # excluded dirs are counted, not listed
    assert repo.skip_summary["excluded_directory"] == 2
    assert repo.skip_summary["secret_file"] == 2
    assert repo.skipped_file_count == sum(repo.skip_summary.values())
    assert job.status == "completed" and job.report["skipped"]["too_large"] == 1
    assert repo.head_sha and repo.chunk_count > 0 and repo.symbol_count > 0
    assert set(repo.language_stats) >= {"python", "typescript", "javascript", "java", "markdown"}


async def test_chunk_metadata_and_embeddings_persisted(db, fixture_repo, user):
    repo, _ = await index_fixture(db, fixture_repo)
    chunks = (await db.scalars(select(CodeChunk).where(CodeChunk.repository_id == repo.id))).all()
    assert chunks
    for c in chunks:
        assert c.repository_id == repo.id and c.commit_sha == repo.head_sha
        assert c.file_path and c.language and c.start_line >= 1 and c.end_line >= c.start_line
        assert c.content and len(c.content_hash) == 64 and c.symbol_kind
    n_emb = await db.scalar(
        select(func.count()).select_from(ChunkEmbedding).where(ChunkEmbedding.repository_id == repo.id)
    )
    assert n_emb == len(chunks)
    emb = (await db.scalars(select(ChunkEmbedding).limit(1))).one()
    assert emb.dimensions == 384 and emb.model == repo.embedding_model and len(emb.embedding) == 384
    create_order = next(c for c in chunks if c.symbol_name == "create_order")
    assert (create_order.parent_name, create_order.symbol_kind, create_order.file_path) == (
        "OrderService",
        "method",
        "server/orders.py",
    )
    src = (fixture_repo / "server/orders.py").read_text().split("\n")
    assert create_order.content == "\n".join(src[create_order.start_line - 1 : create_order.end_line])
    sym = await db.scalar(
        select(CodeSymbol).where(
            CodeSymbol.repository_id == repo.id, CodeSymbol.qualified_name == "OrderService.create_order"
        )
    )
    assert sym and "calculate_total" in sym.calls and "reserve" in sym.calls


async def test_secrets_are_redacted_everywhere(db, fixture_repo, user):
    repo, _ = await index_fixture(db, fixture_repo)
    cfg = await db.scalar(select(RepositoryFile).where(RepositoryFile.path == "server/config.py"))
    assert cfg.has_redactions and "[REDACTED]" in cfg.content
    assert "sk-abcdefghijkl" not in cfg.content and "hunter2" not in cfg.content
    leaked = await db.scalar(
        select(func.count())
        .select_from(CodeChunk)
        .where(CodeChunk.content.like("%sk-abcdefghijkl%") | CodeChunk.content.like("%hunter2-super%"))
    )
    assert leaked == 0


async def test_reindex_is_idempotent_and_skips_unchanged(db, fixture_repo, user):
    from app.models import IndexingJob

    repo, _ = await index_fixture(db, fixture_repo)
    counts = (repo.chunk_count, repo.symbol_count, repo.indexed_file_count)
    job2 = IndexingJob(repository_id=repo.id)
    db.add(job2)
    await db.commit()
    await index_repository(repo.id, job2.id, LocalDirSource(fixture_repo))
    await db.refresh(repo)
    await db.refresh(job2)
    assert (repo.chunk_count, repo.symbol_count, repo.indexed_file_count) == counts
    assert (
        job2.files_unchanged == repo.indexed_file_count
        and job2.chunks_embedded == 0
        and job2.report["processed_files"] == 0
    )
    assert await db.scalar(select(func.count()).select_from(ChunkEmbedding)) == repo.chunk_count  # no duplicates


async def test_incremental_update_reuses_embeddings_and_removes_deleted(db, fixture_repo, user):
    from app.models import IndexingJob

    repo, _ = await index_fixture(db, fixture_repo)
    orders = fixture_repo / "server/orders.py"
    orders.write_text(
        orders.read_text().replace(
            "return round(subtotal * (1 + TAX_RATE), 2)", "return round(subtotal * (1 + TAX_RATE) + SHIPPING, 2)"
        ),
        newline="\n",
    )
    (fixture_repo / "web/src/cart.js").unlink()
    (fixture_repo / "server/shipping.py").write_text(
        'def shipping_cost(weight):\n    """Compute shipping."""\n    return 5 + weight * 2\n',
        newline="\n",
    )
    job2 = IndexingJob(repository_id=repo.id)
    db.add(job2)
    await db.commit()
    await index_repository(repo.id, job2.id, LocalDirSource(fixture_repo))
    await db.refresh(job2)
    await db.refresh(repo)
    assert repo.status == "ready"
    paths = set(
        await db.scalars(
            select(RepositoryFile.path).where(
                RepositoryFile.repository_id == repo.id, RepositoryFile.status == "indexed"
            )
        )
    )
    assert "web/src/cart.js" not in paths and "server/shipping.py" in paths
    assert job2.report["processed_files"] == 2  # orders.py (changed) + shipping.py (new)
    assert job2.chunks_reused > 0  # unchanged chunks of orders.py kept their vectors
    assert 0 < job2.chunks_embedded < 6
    total_chunks = await db.scalar(
        select(func.count()).select_from(CodeChunk).where(CodeChunk.repository_id == repo.id)
    )
    assert total_chunks == await db.scalar(select(func.count()).select_from(ChunkEmbedding))
    ct = await db.scalar(select(CodeChunk).where(CodeChunk.symbol_name == "calculate_total"))
    assert "SHIPPING" in ct.content


async def test_empty_repository_fails_with_clear_message(db, tmp_path, user):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "image.png").write_bytes(b"\x89PNG\x00")
    repo, job = await make_repo(db)
    await index_repository(repo.id, job.id, LocalDirSource(tmp_path / "x"))
    await db.refresh(repo)
    assert repo.status == "failed" and "No supported source files" in repo.status_message


async def test_repo_limits_truncate_and_report(db, tmp_path, user, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_repo_files", 3)
    d = tmp_path / "many"
    d.mkdir()
    for i in range(6):
        (d / f"mod{i}.py").write_text(f"def f{i}():\n    return {i}\n", newline="\n")
    repo, job = await make_repo(db)
    await index_repository(repo.id, job.id, LocalDirSource(d))
    await db.refresh(repo)
    assert repo.status == "ready" and repo.indexed_file_count == 3 and repo.is_truncated
    assert repo.skip_summary["repo_limit"] == 3 and "exceeds configured limits" in repo.status_message


async def test_parse_failure_falls_back_to_line_chunks(db, tmp_path, user):
    d = tmp_path / "bad"
    d.mkdir()
    (d / "broken.py").write_text("def oops(:\n    pass\n" + "x = 1\n" * 10, newline="\n")
    repo, job = await make_repo(db)
    await index_repository(repo.id, job.id, LocalDirSource(d))
    f = await db.scalar(select(RepositoryFile).where(RepositoryFile.path == "broken.py"))
    assert f.parse_method == "fallback" and "SyntaxError" in (f.parse_error or "")
    chunks = (await db.scalars(select(CodeChunk).where(CodeChunk.file_id == f.id))).all()
    assert chunks and all(c.chunking_method == "fallback" for c in chunks)


class FailingProvider:
    name, model, dimensions, semantic = "failing", "x", 384, True

    def describe(self):
        return {}

    async def embed(self, texts):
        from app.core.errors import UpstreamError

        raise UpstreamError("embedding provider down")


async def test_embedding_provider_failure_marks_job_failed(db, fixture_repo, user):
    repo, job = await make_repo(db)
    await index_repository(repo.id, job.id, LocalDirSource(fixture_repo), provider=FailingProvider())
    await db.refresh(repo)
    await db.refresh(job)
    assert repo.status == "failed" and "embedding provider down" in repo.status_message
    assert job.status == "failed" and job.error
