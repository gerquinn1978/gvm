"""Tests for `gvm_hooks._text.normalise_section_name` (P5-C08).

Spec: `specs/rule-authoring.md` §ADR-RA-001 — Canonical normalisation function (DR3-I1).
Required test vectors per DR4-C6.
"""

import pytest

from gvm_hooks._text import normalise_section_name


# Spec vectors — rule-authoring.md table, rows 1–5. DO NOT EDIT without
# matching the spec table; the spec is the contract surface, the test is the
# enforcement.
SPEC_VECTORS = [
    ("Hard Gate 3", "hard-gate-3"),
    ("fail-fast logging", "fail-fast-logging"),
    ("Audit—Log Integrity", "auditlog-integrity"),  # em-dash U+2014
    ("Pre-commit Hook", "pre-commit-hook"),
    ("foo--bar", "foo-bar"),
]


@pytest.mark.parametrize("raw,expected", SPEC_VECTORS)
def test_normalise_spec_vectors(raw: str, expected: str) -> None:
    assert normalise_section_name(raw) == expected


# TDD-3 realistic-fixture variant — parsing-domain shapes (NBSP, leading/
# trailing whitespace, en-dash, empty input, combining marks, very long).
REALISTIC_VECTORS = [
    # NBSP (U+00A0) — visually indistinguishable from ASCII space in source;
    # written via \u00a0 escape so a reader can see what is being asserted.
    ("Hard Gate 3", "hard-gate-3"),
    ("  Hard Gate 3  ", "hard-gate-3"),  # leading/trailing whitespace
    ("Phase–1", "phase1"),  # en-dash U+2013 stripped
    ("", ""),  # empty input is empty output
    ("Café Setup", "cafe-setup"),  # NFKD strips combining acute
    ("Step\t\tOne", "step-one"),  # tab run collapses to single hyphen
]


@pytest.mark.parametrize("raw,expected", REALISTIC_VECTORS)
def test_normalise_realistic_fixture_variants(raw: str, expected: str) -> None:
    assert normalise_section_name(raw) == expected


def test_normalise_is_idempotent() -> None:
    # An already-normalised slug must round-trip unchanged. Spec doesn't state
    # this explicitly, but it falls out of the algorithm and is the property
    # P5-C07's pre-commit hook depends on (comparing TOML value vs heading
    # both normalised — same input on second call must equal first).
    for raw, expected in SPEC_VECTORS:
        once = normalise_section_name(raw)
        twice = normalise_section_name(once)
        assert once == twice == expected
