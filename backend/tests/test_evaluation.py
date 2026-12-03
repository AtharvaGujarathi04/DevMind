import math

import pytest

from app.services.embeddings.providers import get_embedding_provider
from evaluation.metrics import hit_at_k, mean, percentile, precision_at_k, recall_at_k, reciprocal_rank, symbol_hit_at_k
from tests.conftest import index_fixture, register


def test_metrics_known_values():
    ranked = ["a.py", "b.py", "a.py", "c.py"]
    assert recall_at_k(ranked, {"a.py", "c.py"}, 1) == 0.5 and recall_at_k(ranked, {"a.py", "c.py"}, 4) == 1.0
    assert hit_at_k(ranked, {"c.py"}, 3) == 0.0 and hit_at_k(ranked, {"c.py"}, 4) == 1.0
    assert reciprocal_rank(ranked, {"b.py"}) == 0.5 and reciprocal_rank(ranked, {"zzz"}) == 0.0
    assert precision_at_k(ranked, {"a.py"}, 4) == 0.5
    assert symbol_hit_at_k(["use", None], {"app.use"}, 1) == 1.0 and math.isnan(symbol_hit_at_k(["x"], set(), 1))
    assert percentile([1, 2, 3, 4], 0.5) == 2.5 and math.isnan(mean([]))


async def test_retrieval_quality_regression_on_sample_repo(client, db, fixture_repo):
    """Guards retrieval quality: hybrid must stay strong on the bundled dataset (see docs/evaluation.md)."""
    import json

    from app.services.retrieval.query import preprocess_query
    from app.services.retrieval.search import hybrid_search
    from evaluation.run import DATASETS

    await register(client)
    repo, _ = await index_fixture(db, fixture_repo)
    questions = json.loads((DATASETS / "sample_repo.json").read_text())["questions"]
    rrs, recalls = [], []
    for q in questions:
        res = await hybrid_search(
            db,
            repo.id,
            preprocess_query(q["question"]),
            get_embedding_provider(),
            top_k=8,
            total_chunks=repo.chunk_count,
        )
        files = [c.file_path for c in res.chunks]
        rrs.append(reciprocal_rank(files, set(q["expected_files"])))
        recalls.append(recall_at_k(files, set(q["expected_files"]), 5))
    assert mean(rrs) >= 0.75, rrs
    assert mean(recalls) >= 0.9, recalls


@pytest.mark.parametrize("name", ["sample_repo", "express"])
def test_datasets_are_well_formed(name):
    import json

    from evaluation.run import DATASETS

    ds = json.loads((DATASETS / f"{name}.json").read_text())
    ids = [q["id"] for q in ds["questions"]]
    assert len(ids) == len(set(ids)) >= 15
    assert all(q["question"] and q["expected_files"] for q in ds["questions"])
