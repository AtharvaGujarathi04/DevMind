from app.services.rag.citations import confidence_level, extract_mentions, validate_citations

VALID = {"S1": ("server/auth.py", 30, 36), "S2": ("server/orders.py", 20, 34)}
PATHS = {"server/auth.py", "server/orders.py", "web/src/apiClient.ts"}
LINES = {"server/auth.py": 80, "server/orders.py": 60, "web/src/apiClient.ts": 40}
SYMS = {"create_jwt", "OrderService", "create_order"}
CTX = "def create_jwt(email): hmac sha256"


def v(answer, **kw):
    return validate_citations(
        answer, valid_refs=VALID, known_paths=PATHS, line_counts=LINES, known_symbols=SYMS, context_text=CTX, **kw
    )


def test_valid_citations_pass_untouched_and_are_ordered():
    r = v(
        "JWTs come from `create_jwt` in `server/auth.py` [S1]. Orders are created in `OrderService.create_order` [S2][S1]."
    )
    assert r.cited_refs == ["S1", "S2"] and not r.warnings and r.unsupported == 0
    assert "[S1]" in r.answer and "[S2]" in r.answer


def test_invented_refs_are_stripped_and_reported():
    r = v("Handled in `create_jwt` [S1, S7] and elsewhere [S9].")
    assert r.cited_refs == ["S1"] and r.invalid_refs == ["S7", "S9"]
    assert "S7" not in r.answer and "S9" not in r.answer and "[S1]" in r.answer
    assert any("do not correspond" in w for w in r.warnings)


def test_invented_paths_and_symbols_are_flagged():
    r = v(
        "See `server/payments.py` and `charge_card()` and `web/missing.ts` [S1]. Real: `server/orders.py`, `OrderService`."
    )
    assert set(r.unverified_paths) == {"server/payments.py", "web/missing.ts"}
    assert r.unverified_symbols == ["charge_card"]
    assert r.unsupported == 3 and 0 < r.unsupported_rate < 1


def test_suffix_paths_resolve_but_bare_prose_names_are_ignored():
    r = v("The client in `apiClient.ts` [S1]; frameworks like Node.js and Next.js are irrelevant, e.g. example.com.")
    assert not r.unverified_paths


def test_line_numbers_checked_against_real_file_length_and_evidence():
    r = v("Token logic at `server/auth.py:31-33` [S1], also `server/auth.py:999` and `server/auth.py:70`.")
    assert r.bad_lines == ["server/auth.py:999"]
    assert any("outside the retrieved evidence" in w and "server/auth.py:70" in w for w in r.warnings)


def test_code_fences_are_not_scanned_for_mentions():
    m = extract_mentions("```python\nimport nonexistent_module  # see fake/path.py\n```\nUse `create_jwt`.")
    assert m.paths == set() and m.symbols == {"create_jwt"}


def test_insufficient_evidence_detected_and_confidence():
    r = v("**Insufficient evidence.** The retrieved code does not show where sessions are stored.")
    assert r.insufficient_evidence and not r.cited_refs
    assert confidence_level("strong", r) == "low"
    good = v("`create_jwt` signs tokens [S1].")
    assert confidence_level("strong", good) == "high" and confidence_level("weak", good) == "medium"
    bad = v("`ghost_fn` [S5]")
    assert confidence_level("weak", bad) == "low"


def test_fullwidth_bracket_citations_are_recognised_and_normalised():
    r = v("`create_jwt` signs the token【S1】 and orders are stored【S2, S9】.")
    assert r.cited_refs == ["S1", "S2"] and r.invalid_refs == ["S9"]
    assert "[S1]" in r.answer and "[S2]" in r.answer and "【" not in r.answer


def test_citation_with_line_range_suffix_is_recognised():
    r = v("`create_jwt` signs the token [S1†36-38]; orders are stored [S2:20-30, S9†1-2] and again [S1].")
    assert r.cited_refs == ["S1", "S2"] and r.invalid_refs == ["S9"]
    assert "†" not in r.answer and "[S1]" in r.answer and "[S2]" in r.answer
