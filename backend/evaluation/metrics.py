"""Pure, unit-tested retrieval/answer metrics."""

import math
from collections.abc import Sequence


def recall_at_k(ranked_files: Sequence[str], expected: set[str], k: int) -> float:
    """Fraction of expected files that appear among the files of the top-k chunks."""
    if not expected:
        return 0.0
    return len(expected & set(ranked_files[:k])) / len(expected)


def hit_at_k(ranked_files: Sequence[str], expected: set[str], k: int) -> float:
    return 1.0 if expected & set(ranked_files[:k]) else 0.0


def reciprocal_rank(ranked_files: Sequence[str], expected: set[str]) -> float:
    for i, f in enumerate(ranked_files, 1):
        if f in expected:
            return 1.0 / i
    return 0.0


def precision_at_k(ranked_files: Sequence[str], expected: set[str], k: int) -> float:
    """Retrieval relevance: share of the top-k chunks that come from an expected file."""
    top = ranked_files[:k]
    return sum(1 for f in top if f in expected) / len(top) if top else 0.0


def symbol_hit_at_k(ranked_symbols: Sequence[str | None], expected: set[str], k: int) -> float:
    if not expected:
        return float("nan")
    got = {s for s in ranked_symbols[:k] if s}
    got |= {s.split(".")[-1] for s in got}
    exp = expected | {e.split(".")[-1] for e in expected}
    return 1.0 if got & exp else 0.0


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    idx = (len(s) - 1) * p
    lo, hi = math.floor(idx), math.ceil(idx)
    return s[lo] + (s[hi] - s[lo]) * (idx - lo)


def mean(values: Sequence[float]) -> float:
    vals = [v for v in values if not math.isnan(v)]
    return sum(vals) / len(vals) if vals else float("nan")
