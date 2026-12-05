"""Tests for `_calibration_validator.py` — the completed calibration validator
(P38-C06; walking skeleton P37-C02). calibration-format ADR-202/203/204, §4.3;
pattern ADR-104 §4.3, ADR-106.

The first test is the TDD-1 outside-in acceptance test: it drives a real file
end-to-end through `validate_file` (parse → validate → `tuple[Violation]`) and
proves the calibration file type plugs into the shared scaffolding. The unit
tests below it cover each generic checker the complete validator runs, the
calibration-specific Verdict-enum check, and the ADR-106 verify-and-refuse
archive-and-start-fresh recovery path.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from _schema import CURRENT_SCHEMA_VERSIONS, SchemaTooNewError
import _calibration_validator
from _calibration_validator import (
    start_fresh_calibration,
    validate_file,
    write_fresh_calibration,
)
from _format_scaffold import ViolationKind, archive_and_start_fresh


def _write(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


# A conforming schema-2 file: all seven sections, canonical order, canonical
# column sets, a Verdict cell within the taxonomy, conditional sections present
# with content.
_CONFORMING_7_SECTION = """\
---
schema_version: 2
---
# Review Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|-------|------|------|---------|----------------------|---------|
| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|-----------|----------|---------|-------|
| Design | 6.0 | 7.0 | improving |

## Anchor Examples

Best and worst examples from this project.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|-----------|-------------|------------|------------------|
| example | 1 | 2 | Important |

## Resolved Findings

Issues confirmed fixed.

## R1 Detection Metrics

Capture-recapture data for round 1.

## Dual Review Metadata

Findings counted by source.
"""

# Conforming except the Score History Verdict cell carries a value outside the
# three-verdict taxonomy.
_BAD_VERDICT = _CONFORMING_7_SECTION.replace(
    "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |",
    "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Pass with gaps |",
)

# Conforming except R1 Detection Metrics is present with an empty body.
_MALFORMED_CONDITIONAL = _CONFORMING_7_SECTION.replace(
    "## R1 Detection Metrics\n\nCapture-recapture data for round 1.\n",
    "## R1 Detection Metrics\n\n",
)

# Score History with the legacy schema-0/1 five-column header (no `Overall`,
# `Verdict` before `Per-dimension scores`) — a deviant column set.
_DEVIANT_SCORE_COLUMNS = """\
---
schema_version: 2
---
# Review Calibration

## Score History

| Round | Date | Type | Verdict | Per-dimension scores |
|-------|------|------|---------|-----------------------|
| 1 | 2026-05-18 | design | Demo-ready | [Design=7.0] |

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|-----------|----------|---------|-------|
| Design | 6.0 | 7.0 | improving |

## Anchor Examples

Examples.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|-----------|-------------|------------|------------------|
| example | 1 | 2 | Important |

## Resolved Findings

Fixed.
"""

# Only the Score History section (the R126 file shape) — conforming Score
# History table, the other six sections absent.
_SCORE_HISTORY_ONLY = """\
---
schema_version: 2
---
# Review Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|-------|------|------|---------|----------------------|---------|
| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Ship-ready |
"""

_MISSING_SCORE_HISTORY = """\
---
schema_version: 2
---
# Review Calibration

## Some Other Section

This file has no Score History section.
"""


# --------------------------------------------------------------------------
# TDD-1 outside-in acceptance test — the validator, end-to-end
# --------------------------------------------------------------------------


def test_acceptance_calibration_validates_end_to_end(tmp_path):
    """Outside-in acceptance test (TDD-1). A calibration file is driven through
    `validate_file` — parse → scaffolding generic checkers + the Verdict check →
    `tuple[Violation]`.

    A file missing the Score History section returns a NON-EMPTY tuple; a fully
    conforming seven-section schema-2 file validates clean."""
    missing = _write(tmp_path / "calibration.md", _MISSING_SCORE_HISTORY)
    violations = validate_file(missing)
    assert isinstance(violations, tuple)
    assert len(violations) >= 1
    assert any("Score History" in v.message for v in violations)

    conforming = _write(tmp_path / "ok.md", _CONFORMING_7_SECTION)
    assert validate_file(conforming) == ()


# --------------------------------------------------------------------------
# Conforming / unparseable
# --------------------------------------------------------------------------


def test_conforming_file_returns_empty_tuple(tmp_path):
    result = validate_file(_write(tmp_path / "cal.md", _CONFORMING_7_SECTION))
    assert result == ()


def test_unparseable_file_returns_one_whole_file_violation(tmp_path):
    """A non-markdown / no-frontmatter file is reported distinctly as
    unparseable — one whole-file violation, never a fabricated field error
    (R2-CAL-9, LANGSEC)."""
    bad = _write(tmp_path / "cal.md", "this file has no frontmatter at all\n")
    result = validate_file(bad)
    assert len(result) == 1
    assert result[0].kind is ViolationKind.UNPARSEABLE
    assert result[0].code == "R2-CAL-9"
    assert result[0].location == ""


def test_non_markdown_blob_is_unparseable(tmp_path):
    bad = tmp_path / "cal.md"
    bad.write_bytes(b"\xff\xfe\x00not text at all\x00")
    result = validate_file(bad)
    assert len(result) == 1
    assert result[0].kind is ViolationKind.UNPARSEABLE


def test_schema_too_new_propagates_not_reported_as_unparseable(tmp_path):
    """A calibration file from a newer schema version is structurally sound —
    `SchemaTooNewError` propagates rather than being masked as `unparseable`
    (which would route it to ADR-106 archive-and-start-fresh)."""
    too_new = _write(
        tmp_path / "cal.md",
        "---\nschema_version: 99\n---\n\n## Score History\n",
    )
    with pytest.raises(SchemaTooNewError):
        validate_file(too_new)


# --------------------------------------------------------------------------
# Section presence-and-order (R2-CAL-2) + the Score-History-only count
# --------------------------------------------------------------------------


def test_missing_mandatory_sections_return_schema_violations(tmp_path):
    """A file carrying none of the mandatory sections fails the presence check
    — one `schema_violation` per missing mandatory section."""
    result = validate_file(_write(tmp_path / "cal.md", _MISSING_SCORE_HISTORY))
    assert len(result) >= 1
    assert all(v.kind is ViolationKind.SCHEMA_VIOLATION for v in result)
    assert any("Score History" in v.message for v in result)


def test_score_history_only_yields_four_section_violations(tmp_path):
    """The R126 file shape — only Score History present. Of the six other
    sections, the FOUR mandatory ones (Dimension Benchmarks, Anchor Examples,
    Recurring Findings, Resolved Findings) each emit a `schema_violation`; the
    TWO conditional ones (R1 Detection Metrics, Dual Review Metadata) are absent
    and clean (calibration-format §6/§7, reconciled — the carried §P38-C06
    note)."""
    result = validate_file(_write(tmp_path / "cal.md", _SCORE_HISTORY_ONLY))
    missing = [v for v in result if v.code == "SECTION-MISSING"]
    assert len(missing) == 4
    assert all(v.kind is ViolationKind.SCHEMA_VIOLATION for v in missing)
    missing_headings = {v.location for v in missing}
    assert missing_headings == {
        "Dimension Benchmarks",
        "Anchor Examples",
        "Recurring Findings",
        "Resolved Findings",
    }
    # No violation names a conditional section as absent.
    assert not any(
        v.location in {"R1 Detection Metrics", "Dual Review Metadata"} for v in result
    )


# --------------------------------------------------------------------------
# Table column sets (R2-CAL-3)
# --------------------------------------------------------------------------


def test_deviant_score_history_columns_surface_a_violation(tmp_path):
    """A Score History table with the legacy five-column header deviates from
    the canonical schema-2 column set — the column-set checker flags it
    (R2-CAL-3); the file is not silently accepted."""
    result = validate_file(_write(tmp_path / "cal.md", _DEVIANT_SCORE_COLUMNS))
    column_violations = [v for v in result if v.code == "COLUMN-SET"]
    assert column_violations
    assert all(v.kind is ViolationKind.SCHEMA_VIOLATION for v in column_violations)
    assert all(v.location == "Score History" for v in column_violations)


# --------------------------------------------------------------------------
# Conditional sections (R2-CAL-5)
# --------------------------------------------------------------------------


def test_conditional_section_absent_when_not_applicable_is_clean(tmp_path):
    """TC-R2-CAL-5-01 — a file with the five mandatory sections and neither
    conditional section present validates clean: absence of a conditional
    section is never a violation."""
    body = _CONFORMING_7_SECTION.split("## R1 Detection Metrics")[0].rstrip() + "\n"
    result = validate_file(_write(tmp_path / "cal.md", body))
    assert result == ()


def test_conditional_section_present_but_malformed_is_violation(tmp_path):
    """TC-R2-CAL-5-02 — R1 Detection Metrics present with an empty body is a
    `schema_violation` for that present-but-malformed conditional section."""
    result = validate_file(_write(tmp_path / "cal.md", _MALFORMED_CONDITIONAL))
    conditional = [v for v in result if v.code == "CONDITIONAL-MALFORMED"]
    assert len(conditional) == 1
    assert conditional[0].kind is ViolationKind.SCHEMA_VIOLATION
    assert conditional[0].location == "R1 Detection Metrics"


# --------------------------------------------------------------------------
# Verdict taxonomy (R2-CAL-6)
# --------------------------------------------------------------------------


def test_verdict_value_within_taxonomy_validates_clean(tmp_path):
    """TC-R2-CAL-6-01 — a Score History row whose Verdict cell is within the
    three-verdict taxonomy raises no taxonomy violation."""
    result = validate_file(_write(tmp_path / "cal.md", _CONFORMING_7_SECTION))
    assert not any(v.code == "R2-CAL-6" for v in result)


def test_verdict_value_outside_taxonomy_is_violation(tmp_path):
    """TC-R2-CAL-6-02 — a Verdict cell reading "Pass with gaps" is a
    `schema_violation` naming the disallowed value (R2-CAL-9: a structured
    field-level violation, not an unparseable report)."""
    result = validate_file(_write(tmp_path / "cal.md", _BAD_VERDICT))
    verdict_violations = [v for v in result if v.code == "R2-CAL-6"]
    assert len(verdict_violations) == 1
    v = verdict_violations[0]
    assert v.kind is ViolationKind.SCHEMA_VIOLATION
    assert "Pass with gaps" in v.message
    assert v.location == "Score History"


@pytest.mark.parametrize("bad_verdict", ["Pass with gaps", "Pass", "Fail", ""])
def test_verdict_invalid_equivalence_classes_each_a_violation(tmp_path, bad_verdict):
    """The R2-CAL-6 invalid equivalence class — "Pass with gaps", "Pass",
    "Fail", "" (empty) — every value outside the taxonomy is a violation."""
    body = _CONFORMING_7_SECTION.replace(
        "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |",
        f"| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | {bad_verdict} |",
    )
    result = validate_file(_write(tmp_path / "cal.md", body))
    assert any(v.code == "R2-CAL-6" for v in result)


@pytest.mark.parametrize("verdict", ["Ship-ready", "Demo-ready", "Not shippable"])
def test_verdict_valid_equivalence_classes_are_clean(tmp_path, verdict):
    """Each of the three taxonomy values raises no taxonomy violation."""
    body = _CONFORMING_7_SECTION.replace(
        "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |",
        f"| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | {verdict} |",
    )
    result = validate_file(_write(tmp_path / "cal.md", body))
    assert not any(v.code == "R2-CAL-6" for v in result)


def test_legacy_pre_verdict_column_row_is_exempt(tmp_path):
    """A Score History row shorter than the header — a legacy pre-Verdict-column
    row — carries no Verdict cell and is exempt from the taxonomy check
    (CAL-PROC-1); it does not crash the validator."""
    body = _CONFORMING_7_SECTION.replace(
        "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |",
        "| 1 | 2026-05-18 | design | 7.0 |",
    )
    result = validate_file(_write(tmp_path / "cal.md", body))
    assert not any(v.code == "R2-CAL-6" for v in result)


# --------------------------------------------------------------------------
# Verify-and-refuse + archive-and-start-fresh (R2-CAL-10, ADR-106)
# --------------------------------------------------------------------------


def test_non_conforming_file_is_refused_not_silently_accepted(tmp_path):
    """TC-R2-CAL-10-02 — a non-conforming calibration file is refused: the
    validator returns violations, never an empty (conforming) result. Nothing
    stamps a file the validator has not passed."""
    # `_DEVIANT_SCORE_COLUMNS` is non-conforming in two ways — a deviant Score
    # History column set AND three absent mandatory sections — so the result is
    # a mix of COLUMN-SET and SECTION-MISSING violations; both classes are
    # `schema_violation`. The property under test is refusal (a non-empty,
    # all-`schema_violation` result), not which single defect triggered it.
    bad = _write(tmp_path / "calibration.md", _DEVIANT_SCORE_COLUMNS)
    result = validate_file(bad)
    assert result != ()
    assert all(v.kind is ViolationKind.SCHEMA_VIOLATION for v in result)


def test_start_fresh_archives_original_and_writes_clean_calibration(tmp_path):
    """TC-R2-CAL-10-01 — the verify-and-refuse start-fresh path: a non-conforming
    file is refused, then `archive_and_start_fresh` with `write_fresh_calibration`
    archives the original under a new name (never deleted) and writes a fresh
    schema-2 calibration that validates clean."""
    target = _write(tmp_path / "calibration.md", _DEVIANT_SCORE_COLUMNS)
    original_text = target.read_text(encoding="utf-8")
    assert validate_file(target) != ()  # refused

    archive = archive_and_start_fresh(target, write_fresh_calibration)

    assert archive.exists()
    assert archive.read_text(encoding="utf-8") == original_text  # never deleted
    assert target.exists()
    assert validate_file(target) == ()  # the fresh file is conforming


def test_write_fresh_calibration_produces_a_conforming_schema_2_file(tmp_path):
    """`write_fresh_calibration` (the injected ADR-106 callable) writes a fresh,
    minimal, schema-2 calibration that the validator accepts."""
    fresh = tmp_path / "calibration.md"
    write_fresh_calibration(fresh)
    assert fresh.exists()
    text = fresh.read_text(encoding="utf-8")
    assert f"schema_version: {CURRENT_SCHEMA_VERSIONS['calibration']}" in text
    assert validate_file(fresh) == ()


# --------------------------------------------------------------------------
# Prose-slot bodies are unconstrained (ADR-205)
# --------------------------------------------------------------------------


def test_prose_slot_body_is_not_inspected(tmp_path):
    """The Anchor Examples / Resolved Findings prose bodies are free text inside
    an enforced heading-and-position frame — odd content (pipes, backticks) in
    the body is never a violation (ADR-205; the slots declare no sub-labels)."""
    body = _CONFORMING_7_SECTION.replace(
        "Best and worst examples from this project.",
        "Free | prose with `pipes` and ### not-a-heading-in-a-table.",
    )
    result = validate_file(_write(tmp_path / "cal.md", body))
    assert result == ()


# --------------------------------------------------------------------------
# TDD-3 realistic-fixture variant — the real reviews/calibration.md
# --------------------------------------------------------------------------


def test_validate_real_calibration_file_is_non_conforming_legacy(tmp_path):
    """Realistic fixture (parsing domain): the real `reviews/calibration.md` is
    a genuine legacy schema-0 file — a deviant Score History column set and
    out-of-taxonomy verdict values. Against the complete schema-2 validator it
    is non-conforming: a NON-EMPTY tuple of `schema_violation`s (never
    `unparseable` — it is valid markdown). This is precisely the R2-CAL-10
    verify-and-refuse case the legacy file exists to exercise."""
    repo_root = Path(__file__).resolve().parents[4]
    real = repo_root / "reviews" / "calibration.md"
    if not real.exists():
        pytest.skip("reviews/calibration.md not present in this checkout")
    result = validate_file(real)
    assert isinstance(result, tuple)
    assert result != ()
    assert all(v.kind is ViolationKind.SCHEMA_VIOLATION for v in result)


# --------------------------------------------------------------------------
# P39-C03 — `start_fresh_calibration` production-caller entry (ADR-106)
# --------------------------------------------------------------------------
#
# These two acceptance tests pin the production-caller seam wiring matrix Row 8
# declares: a named entry point in `_calibration_validator` that routes through
# `_format_scaffold.archive_and_start_fresh` with `write_fresh_calibration` as
# the injected callable. Before P39-C03 the helper had no production caller —
# only `test_calibration_validator.test_start_fresh_archives_original_and_writes_clean_calibration`
# wired the two arguments together inline.


_UNPARSEABLE_NO_FRONTMATTER = """\
# Not a calibration file

This file has no `---` frontmatter, so `parse_document` raises
`UnparseableFileError` and `validate_file` reports it as `unparseable`.
"""


def test_start_fresh_calibration_archives_original_and_writes_clean_schema_2(
    tmp_path,
):
    """TDD-1 outside-in acceptance test (P39-C03). Given an unparseable
    calibration file, `start_fresh_calibration(path)` archives the original
    under a timestamped name (never deleted) and writes a fresh, conforming
    schema-2 calibration in its place; it returns the archive `Path` so the
    caller has the audit record."""
    target = _write(tmp_path / "calibration.md", _UNPARSEABLE_NO_FRONTMATTER)
    original_text = target.read_text(encoding="utf-8")
    refusal = validate_file(target)
    assert refusal != ()
    assert any(v.kind is ViolationKind.UNPARSEABLE for v in refusal)

    archive = start_fresh_calibration(target)

    assert isinstance(archive, Path)
    assert archive.exists()
    assert archive.read_text(encoding="utf-8") == original_text  # never deleted
    assert target.exists()
    assert validate_file(target) == ()  # fresh file is conforming


def test_start_fresh_calibration_archives_a_parseable_file_before_clobbering(
    tmp_path,
):
    """TDD-3 realistic-fixture variant (parsing domain — pre-clobber invariant).

    A *parseable* but non-conforming legacy file at the target path is still
    archived before the fresh write; the helper does not pre-check parseability,
    so the rename-first guarantee covers the "parseable-but-downstream-write-
    would-clobber" case. The original content remains recoverable from the
    archive name (LANGSEC / King — rename, never delete)."""
    target = _write(tmp_path / "calibration.md", _DEVIANT_SCORE_COLUMNS)
    original_text = target.read_text(encoding="utf-8")
    # The file *parses* — non-conformance is schema-level, not unparseable.
    refusal = validate_file(target)
    assert refusal != ()
    assert all(v.kind is ViolationKind.SCHEMA_VIOLATION for v in refusal)

    archive = start_fresh_calibration(target)

    assert archive.exists()
    assert archive.read_text(encoding="utf-8") == original_text
    assert target.read_text(encoding="utf-8") != original_text  # was overwritten
    assert validate_file(target) == ()


def test_start_fresh_raises_verify_failed_when_fresh_write_fails_validate(tmp_path):
    """F-04 / ADR-106 verify-and-refuse — `archive_and_start_fresh` must
    call the injected `verify` and raise `VerifyFailedError` when the
    freshly-written file does not validate clean. Uses a deliberately
    broken `write_fresh` callable that emits a non-conforming file; the
    helper should refuse, naming the archive path so the original is
    recoverable."""
    from _format_scaffold import VerifyFailedError

    target = _write(tmp_path / "calibration.md", _DEVIANT_SCORE_COLUMNS)
    original_text = target.read_text(encoding="utf-8")

    def write_garbage(path):
        # Emits a file that parses but fails schema (missing all sections).
        Path(path).write_text(
            "---\nschema_version: 2\n---\n# Wrong heading\n", encoding="utf-8"
        )

    with pytest.raises(VerifyFailedError) as excinfo:
        archive_and_start_fresh(target, write_garbage, verify=validate_file)

    # The original is preserved under the archive path on the exception.
    assert excinfo.value.archive_path.exists()
    assert excinfo.value.archive_path.read_text(encoding="utf-8") == original_text
    assert len(excinfo.value.violations) > 0


def test_load_calibration_round_trips_a_crlf_file(tmp_path):
    """F-12 / TDD-3 realistic-fixture variant (parsing domain): a calibration
    file with CRLF line endings round-trips through `load_calibration`
    correctly. `_calibration_parser` cell destructuring sits on top of
    `_format_scaffold.parse_document`; a CRLF defect in either layer would
    surface as a tuple-unpacking error on read-back. Uses a 5-mandatory-
    section body (conditional R1 / Dual sections omitted) so the test
    exercises only the always-present table-parsing path."""
    from _calibration_parser import load_calibration

    body = """\
---
schema_version: 2
---
# Review Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|-------|------|------|---------|----------------------|---------|
| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|-----------|----------|---------|-------|
| Design | 6.0 | 7.0 | improving |

## Anchor Examples

Best and worst examples from this project.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|-----------|-------------|------------|------------------|
| example | 1 | 2 | Important |

## Resolved Findings

Issues confirmed fixed.
"""
    target = tmp_path / "calibration.md"
    target.write_text(body.replace("\n", "\r\n"), encoding="utf-8")
    calibration = load_calibration(target)
    assert calibration.schema_version == 2
    assert len(calibration.score_history) == 1
    assert calibration.score_history[0].overall == "7.0"
    assert calibration.score_history[0].round == 1


# ---------------------------------------------------------------------------
# P40-C02 — CAL-11 dimension-free schema acceptance evidence.
# Closes TC-R2-CAL-11-01 (heterogeneous review-type rows validate clean) and
# TC-R2-CAL-11-02 (novel review type validates without schema change). The
# production schema is already review-type-agnostic by design (the `Type`
# column is free text; the `Per-dimension scores` cell is free text); these
# tests pin that behaviour as acceptance evidence — surfaced by /gvm-test
# round 133's per-TC walk as a GAP before P40 closure.
# ---------------------------------------------------------------------------


def _calibration_with_score_rows(rows: str) -> str:
    """Build a 5-mandatory-section calibration body around the given Score
    History data rows (caller supplies the rendered `| n | date | type | ... |`
    rows joined by `\\n`, without the header or separator). Uses the same
    section layout as `_CONFORMING_7_SECTION` but with caller-controlled
    Score History rows so each test states its heterogeneity intent in-line."""
    return f"""\
---
schema_version: 2
---
# Review Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|-------|------|------|---------|----------------------|---------|
{rows}

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|-----------|----------|---------|-------|
| Design | 6.0 | 7.0 | improving |

## Anchor Examples

Best and worst examples.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|-----------|-------------|------------|------------------|
| example | 1 | 2 | Important |

## Resolved Findings

Issues confirmed fixed.
"""


def test_heterogeneous_review_type_rows_validate_clean(tmp_path):
    """TC-R2-CAL-11-01 — the calibration schema admits heterogeneous Score
    History rows: one row per established review type (design / test / code /
    doc), each carrying a different Per-dimension scores shape. The point is
    the ADR-205 dimension-free claim: a single schema accepts every review
    type's native shape without per-type variants.

    Note on fixture provenance: the live `reviews/calibration.md` is
    schema_version: 0 (legacy five-column Score History — no `Overall`
    column, prose-style `Per-dimension scores` cells); these four shapes
    are *representative* schema-2 forms consistent with the project's
    existing schema-2 test fixtures (`_CONFORMING_7_SECTION`, the v2
    bump in P38-C04). Once the legacy `gvm_migrate_calibration --start-
    fresh` retrofit lands (deferred per
    [[project_legacy_calibration_consumers_deferred]]) and the live file
    is on schema-2, the docstring can be updated to claim live-file
    provenance honestly. A regression that tightened the `Per-dimension
    scores` cell into per-type structure would fail this test loudly."""
    rows = "\n".join(
        [
            "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |",
            "| 2 | 2026-05-19 | test   | —   |              | Ship-ready |",
            "| 3 | 2026-05-20 | code   | 8.5 | [Overall=8.5] | Demo-ready |",
            "| 4 | 2026-05-21 | doc    | 8.4 | [Overall=8.4; calibrated=8.8, blind=7.4] | Demo-ready |",
        ]
    )
    body = _calibration_with_score_rows(rows)
    target = _write(tmp_path / "calibration.md", body)
    assert validate_file(target) == ()


def test_novel_review_type_validates_without_schema_change(tmp_path):
    """TC-R2-CAL-11-02 — adding a review type that is NOT in the four
    established values (code/doc/design/test) requires no schema change.
    The schema's `Type` column is free text and the `Per-dimension scores`
    cell is free text; a row with `Type = "fuzz"` and a novel
    `[Coverage=92%]` shape must validate clean.

    A regression that introduced enum validation on `Type` (or shape
    validation on `Per-dimension scores`) would break this test — and
    correctly so, because such a regression would silently couple the
    calibration schema to the current set of review-type names."""
    rows = "| 1 | 2026-05-21 | fuzz | 92% | [Coverage=92%] | Ship-ready |"
    body = _calibration_with_score_rows(rows)
    target = _write(tmp_path / "calibration.md", body)
    assert validate_file(target) == ()


# --------------------------------------------------------------------------
# P40-C04 — Decision-table + fix-by-hand coverage
# Closes TC-R2-PAT-5-03, TC-R2-PAT-5-04, TC-R2-CAL-2-03, TC-R2-CAL-4-02,
# TC-R2-CAL-5-03 — acceptance-evidence gaps surfaced by /gvm-test round 133.
# --------------------------------------------------------------------------


# A fixture body in which Anchor Examples (canonical position 2) precedes
# Dimension Benchmarks (canonical position 1) — every other section in
# canonical order. Drives the calibration-specific wiring (validate_file)
# to surface the SECTION-ORDER violation from the generic checker.
_ANCHOR_BEFORE_DIMENSION = """\
---
schema_version: 2
---
# Review Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|-------|------|------|---------|----------------------|---------|
| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |

## Anchor Examples

Best and worst examples from this project.

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|-----------|----------|---------|-------|
| Design | 6.0 | 7.0 | improving |

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|-----------|-------------|------------|------------------|
| example | 1 | 2 | Important |

## Resolved Findings

Issues confirmed fixed.
"""


def test_anchor_examples_out_of_canonical_position_via_validate_file(tmp_path):
    """TC-R2-CAL-2-03 + TC-R2-CAL-4-02 — a calibration file with Anchor
    Examples appearing before Dimension Benchmarks is refused via the
    calibration-specific wiring (`validate_file`), not only via a direct
    call to the generic scaffolding checker. The frame violation surfaces
    end-to-end through the validator the gate-enforcement seam imports."""
    target = _write(tmp_path / "calibration.md", _ANCHOR_BEFORE_DIMENSION)
    result = validate_file(target)
    order_violations = [v for v in result if v.code == "SECTION-ORDER"]
    assert order_violations, (
        "expected at least one SECTION-ORDER violation routed via "
        "validate_file; got: " + repr(result)
    )
    assert all(
        v.kind is ViolationKind.SCHEMA_VIOLATION for v in order_violations
    )
    affected = {v.location for v in order_violations}
    assert affected & {"Dimension Benchmarks", "Anchor Examples"}, (
        f"order violation location {affected!r} does not name an "
        "affected section"
    )


def test_no_dual_review_metadata_when_not_applicable_and_present_well_formed(
    tmp_path,
):
    """TC-R2-CAL-5-03 — round ≤ 2 with a well-formed Dual Review Metadata
    section present validates clean. The conditional rule covers "absent"
    (clean) and "present but malformed" (CONDITIONAL-MALFORMED); the
    "present well-formed when not applicable" case is the missing
    decision-table row — the schema's conditional semantics treat
    present-and-well-formed as always-clean regardless of the documented
    condition. A regression that introduced condition-aware checking on
    Dual Review Metadata would break this test."""
    target = _write(tmp_path / "calibration.md", _CONFORMING_7_SECTION)
    result = validate_file(target)
    assert result == (), (
        "present-well-formed Dual Review Metadata must not produce any "
        "violation; got: " + repr(result)
    )


def test_fix_by_hand_recovery_round_trips(tmp_path):
    """TC-R2-PAT-5-04 — the fix-by-hand recovery path: write a
    non-conforming file, confirm `validate_file` refuses it, edit the file
    in place to fix the violation (test code, not via tooling), re-run
    `validate_file`, assert `()`. This is the recovery decision table's
    path 1, asserted end-to-end."""
    target = _write(tmp_path / "calibration.md", _BAD_VERDICT)
    refused = validate_file(target)
    assert refused != (), "non-conforming file must refuse on first pass"
    target.write_text(_CONFORMING_7_SECTION, encoding="utf-8")
    assert validate_file(target) == (), (
        "fix-by-hand round-trip: edited file must validate clean on "
        "re-run of validate_file"
    )


def test_tooling_does_not_auto_select_recovery_path():
    """TC-R2-PAT-5-03 — the "tooling never chooses" contract: no public
    API in `_calibration_validator` has a name that suggests auto-selection
    of a recovery path. The decision is the practitioner's; existence of
    an `auto_recover`-class entry point would violate the contract
    regardless of its implementation."""
    source = Path(_calibration_validator.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    # `ast.walk` collects every `FunctionDef` in the module — top-level and
    # nested — so the forbidden-name check fires whether the offending
    # entry point is module-level or hidden inside another function.
    all_function_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    forbidden = {
        "auto_recover",
        "auto_fix",
        "auto_start_fresh",
        "start_fresh_if_refused",
        "recover_on_refusal",
        "fix_on_refusal",
        "recover",
    }
    intersection = all_function_names & forbidden
    assert intersection == set(), (
        "tooling-never-chooses contract: `_calibration_validator` exposes "
        f"forbidden auto-recovery name(s): {sorted(intersection)!r}"
    )

