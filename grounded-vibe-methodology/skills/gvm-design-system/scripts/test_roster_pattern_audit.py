"""Tests for `references/roster-format-pattern-audit.md` — the R2-RST-2
domain-completion check.

The roster domain is complete when no row in the pattern audit is classified
`gap` (roster-format ADR-301, R2-RST-2, TC-R2-RST-2-02). P38-C07 produced the
audit with three `gap` rows; P38-C10 closed all three. This test mechanically
guards that they stay closed — a future roster-format change that reopens a
gap fails here.

Run from the scripts directory:
    python3 -m pytest test_roster_pattern_audit.py -q
"""

from __future__ import annotations

from pathlib import Path

_AUDIT = (
    Path(__file__).resolve().parent.parent
    / "references"
    / "roster-format-pattern-audit.md"
)

#: The three classification values the audit's §1–§5 tables use (the "How to
#: read this audit" section). `gap` is the one P38-C10 must have eliminated.
_CLASSIFICATIONS = frozenset({"under-schema", "enforced-frame-prose", "gap"})


def _classification_rows(text: str) -> list[list[str]]:
    """Every audit table row whose second cell is one of the three audit
    classification values — i.e. every real section/column row, excluding
    header rows, separator rows, and the unrelated §6 code-path table."""
    rows: list[list[str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) >= 2 and cells[1] in _CLASSIFICATIONS:
            rows.append(cells)
    return rows


def test_pattern_audit_file_exists():
    """The P38-C07 audit artefact is present at its canonical path."""
    assert _AUDIT.is_file(), f"pattern audit not found at {_AUDIT}"


def test_pattern_audit_has_no_gap_row():
    """R2-RST-2 / TC-R2-RST-2-02: no audit row is classified `gap` — the
    roster domain is complete (P38-C10 closed the three P38-C07 gap rows)."""
    rows = _classification_rows(_AUDIT.read_text(encoding="utf-8"))
    # The audit has section/column rows — a parse that found none would be a
    # silent pass, so guard the sample is non-empty before asserting on it.
    assert rows, "no classification rows parsed from the audit"
    gap_rows = [r for r in rows if r[1] == "gap"]
    assert gap_rows == [], f"audit still classifies rows as `gap`: {gap_rows}"
