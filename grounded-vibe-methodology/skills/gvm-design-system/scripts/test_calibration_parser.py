"""Tests for `_calibration_parser.py` — the schema-2 seven-section parser (P38-C04).

Schema-0/1 round-trip tests are superseded (Fowler Replace Algorithm): schema 2
is the only shape `load_calibration` produces. A schema-0/1 file is recognised
as non-conforming and rejected distinctly (`LegacySchemaError`).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _schema import CURRENT_SCHEMA_VERSIONS, SchemaTooNewError
from _format_scaffold import UnparseableFileError
from _calibration_parser import (
    BenchmarkRow,
    Calibration,
    CalibrationParseError,
    DualReviewMetadata,
    LegacySchemaError,
    R1Metrics,
    RecurringFinding,
    ScoreHistoryRow,
    UnknownVerdictError,
    Verdict,
    load_calibration,
    map_v0_to_v1,
)


def _write(tmp_path: Path, body: str, name: str = "calibration.md") -> Path:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return p


# A conforming, fully-populated schema-2 calibration file (all seven sections).
SCHEMA2_FULL = """---
schema_version: 2
---
# Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|---|---|---|---|---|---|
| 1 | 2026-01-15 | code | 4.2 | a=4 b=5 | Ship-ready |
| 2 | 2026-02-15 | design | 3.1 | a=3 b=3 | Demo-ready |

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|---|---|---|---|
| clarity | 3.0 | 4.2 | up |

## Anchor Examples

A worked example of a Ship-ready review.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|---|---|---|---|
| auth-mock-leak | 1 | 3 | Important, Important, Minor |

## Resolved Findings

The schema-drift finding from round 1 is resolved.

## R1 Detection Metrics

| estimated_total | unique_found | coverage_pct | borderline_kept | borderline_total |
|---|---|---|---|---|
| 40 | 28 | 0.7 | 5 | 8 |

## Dual Review Metadata

| calibrated_only | blind_only | confirmed_by_both | regressions |
|---|---|---|---|
| 3 | 2 | 7 | 1 |
"""

# The five mandatory (non-conditional) sections, no conditional sections.
SCHEMA2_NO_CONDITIONALS = """---
schema_version: 2
---
# Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|---|---|---|---|---|---|
| 1 | 2026-01-15 | code | 4.2 | a=4 | Not shippable |

## Dimension Benchmarks

| Dimension | Baseline | Current | Trend |
|---|---|---|---|

## Anchor Examples

Prose.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|---|---|---|---|

## Resolved Findings

Prose.
"""


# --- Outside-in acceptance test (first deliverable, TDD-1) ---


def test_acceptance_load_calibration_schema2_round(tmp_path):
    """`load_calibration` drives a conforming schema-2 file to a fully-populated
    seven-field `Calibration` — the public library boundary, end to end."""
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))

    assert isinstance(c, Calibration)
    assert c.schema_version == 2

    assert len(c.score_history) == 2
    assert c.score_history[0] == ScoreHistoryRow(
        round=1,
        date="2026-01-15",
        type="code",
        overall="4.2",
        per_dimension_scores="a=4 b=5",
        verdict=Verdict.SHIP_READY,
    )
    assert c.score_history[1].verdict is Verdict.DEMO_READY

    assert c.dimension_benchmarks == (
        BenchmarkRow(dimension="clarity", baseline="3.0", current="4.2", trend="up"),
    )

    assert c.anchor_examples == "A worked example of a Ship-ready review."

    assert c.recurring_findings == (
        RecurringFinding(
            signature="auth-mock-leak",
            first_round=1,
            last_round=3,
            severity_history="Important, Important, Minor",
        ),
    )

    assert c.resolved_findings == ("The schema-drift finding from round 1 is resolved.")

    assert c.r1_detection_metrics == R1Metrics(
        estimated_total=40,
        unique_found=28,
        coverage_pct=0.7,
        borderline_kept=5,
        borderline_total=8,
    )

    assert c.dual_review_metadata == DualReviewMetadata(
        calibrated_only=3,
        blind_only=2,
        confirmed_by_both=7,
        regressions=1,
    )

    # The `trailing_body` catch-all is gone — every section is a named field.
    assert not hasattr(c, "trailing_body")


# --- `_schema.py` v2 bump (ADR-201) ---


def test_schema_registry_calibration_is_v2():
    assert CURRENT_SCHEMA_VERSIONS["calibration"] == 2


# --- Conditional sections: present vs absent ---


def test_conditional_sections_absent_are_none(tmp_path):
    c = load_calibration(_write(tmp_path, SCHEMA2_NO_CONDITIONALS))
    assert c.r1_detection_metrics is None
    assert c.dual_review_metadata is None
    assert c.score_history[0].verdict is Verdict.NOT_SHIPPABLE
    assert c.dimension_benchmarks == ()
    assert c.recurring_findings == ()


def test_malformed_present_conditional_raises(tmp_path):
    # R1 Detection Metrics present but its table is missing a column.
    body = (
        SCHEMA2_NO_CONDITIONALS
        + """
## R1 Detection Metrics

| estimated_total | unique_found | coverage_pct | borderline_kept |
|---|---|---|---|
| 40 | 28 | 0.7 | 5 |
"""
    )
    with pytest.raises(CalibrationParseError, match="R1 Detection Metrics"):
        load_calibration(_write(tmp_path, body))


# --- Legacy schema-0/1 rejection (ADR-204) ---


def test_schema_1_file_raises_legacy_error(tmp_path):
    body = """---
schema_version: 1
---
# Calibration

## Score History

| Round | Date | Type | Verdict | verdict_under_schema | Per-dimension scores |
|---|---|---|---|---|---|
| 1 | 2026-05-15 | code | Ship-ready | 1 | a=5 |
"""
    with pytest.raises(LegacySchemaError, match="1"):
        load_calibration(_write(tmp_path, body))


def test_schema_0_no_frontmatter_raises_unparseable(tmp_path):
    # A schema-0 file has no frontmatter; the scaffolding's gate refuses it
    # before a schema_version can even be read. Verify-and-refuse handles it.
    body = """# Calibration

## Score History

| Round | Date | Type | Verdict | Per-dimension scores |
|---|---|---|---|---|
| 1 | 2026-01-15 | code | Pass | a=5 |
"""
    with pytest.raises(UnparseableFileError):
        load_calibration(_write(tmp_path, body))


def test_schema_too_new_propagates(tmp_path):
    body = "---\nschema_version: 99\n---\n# Calibration\n"
    with pytest.raises(SchemaTooNewError):
        load_calibration(_write(tmp_path, body))


def test_broken_non_markdown_file_raises_unparseable(tmp_path):
    # Frontmatter terminator missing — structurally broken.
    body = "---\nschema_version: 2\n# Calibration\n"
    with pytest.raises(UnparseableFileError):
        load_calibration(_write(tmp_path, body))


# --- TC-R2-CAL-7-02: absent sections surfaced, never silently dropped ---


def test_score_history_only_surfaces_absent_sections(tmp_path):
    """The R126 file shape — Score History only. Every absent mandatory section
    is surfaced in the error; the parser never silently drops a section."""
    body = """---
schema_version: 2
---
# Calibration

## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|---|---|---|---|---|---|
| 1 | 2026-01-15 | code | 4.2 | a=4 | Ship-ready |
"""
    with pytest.raises(CalibrationParseError) as exc_info:
        load_calibration(_write(tmp_path, body))
    message = str(exc_info.value)
    for absent in (
        "Dimension Benchmarks",
        "Anchor Examples",
        "Recurring Findings",
        "Resolved Findings",
    ):
        assert absent in message


def test_duplicate_section_heading_is_rejected(tmp_path):
    """A repeated schema section would silently drop the second occurrence's
    data — the same defect class R2-CAL-7 forbids. The parser rejects it."""
    body = (
        SCHEMA2_NO_CONDITIONALS
        + """
## Score History

| Round | Date | Type | Overall | Per-dimension scores | Verdict |
|---|---|---|---|---|---|
| 9 | 2026-09-09 | code | 1.0 | a=1 | Demo-ready |
"""
    )
    with pytest.raises(CalibrationParseError, match="Score History"):
        load_calibration(_write(tmp_path, body))


# --- Verdict enum recognition (parse-side, King) ---


def test_bad_verdict_value_raises(tmp_path):
    body = SCHEMA2_NO_CONDITIONALS.replace("Not shippable", "Mostly fine")
    with pytest.raises(CalibrationParseError, match="Mostly fine"):
        load_calibration(_write(tmp_path, body))


# --- Deviant table header ---


def test_deviant_score_history_header_raises(tmp_path):
    body = SCHEMA2_FULL.replace(
        "| Round | Date | Type | Overall | Per-dimension scores | Verdict |",
        "| Round | Date | Type | Score | Per-dimension scores | Verdict |",
    )
    with pytest.raises(CalibrationParseError, match="Score History"):
        load_calibration(_write(tmp_path, body))


def test_non_integer_round_raises(tmp_path):
    body = SCHEMA2_NO_CONDITIONALS.replace(
        "| 1 | 2026-01-15 | code | 4.2 | a=4 | Not shippable |",
        "| not-an-int | 2026-01-15 | code | 4.2 | a=4 | Not shippable |",
    )
    with pytest.raises(CalibrationParseError, match="Round"):
        load_calibration(_write(tmp_path, body))


def test_tabular_section_without_table_raises(tmp_path):
    body = SCHEMA2_NO_CONDITIONALS.replace(
        "## Recurring Findings\n\n"
        "| Signature | First Round | Last Round | Severity History |\n"
        "|---|---|---|---|\n",
        "## Recurring Findings\n\nNo table here.\n",
    )
    with pytest.raises(CalibrationParseError, match="Recurring Findings"):
        load_calibration(_write(tmp_path, body))


# --- map_v0_to_v1 (retained — parse-side legacy verdict mapping) ---


def test_map_pass():
    assert map_v0_to_v1("Pass") == Verdict.SHIP_READY


def test_map_pass_with_gaps_returns_none():
    assert map_v0_to_v1("Pass with gaps") is None


def test_map_do_not_release():
    assert map_v0_to_v1("Do not release") == Verdict.NOT_SHIPPABLE


def test_map_unknown_raises():
    with pytest.raises(UnknownVerdictError) as exc_info:
        map_v0_to_v1("Mostly fine")
    assert exc_info.value.text == "Mostly fine"


# --- TDD-3 realistic-fixture variant (parsing domain) ---


@pytest.mark.parametrize(
    "mutate, expectation",
    [
        # Trailing whitespace in cells — the scaffolding trims; parse succeeds.
        (
            lambda b: b.replace(
                "| 1 | 2026-01-15 | code | 4.2 | a=4 b=5 | Ship-ready |",
                "|  1  | 2026-01-15  | code |  4.2 | a=4 b=5  |  Ship-ready  |",
            ),
            "ok",
        ),
        # A deviant header in a table — surfaced, not absorbed.
        (
            lambda b: b.replace("| Dimension | Baseline", "| Dim | Baseline"),
            "raise",
        ),
        # A conditional section present but malformed (non-integer cell).
        (
            lambda b: b.replace(
                "| 40 | 28 | 0.7 | 5 | 8 |", "| forty | 28 | 0.7 | 5 | 8 |"
            ),
            "raise",
        ),
    ],
)
def test_load_calibration_realistic_malformed_variants(tmp_path, mutate, expectation):
    body = mutate(SCHEMA2_FULL)
    p = _write(tmp_path, body)
    if expectation == "ok":
        c = load_calibration(p)
        assert c.score_history[0].round == 1
        assert c.score_history[0].verdict is Verdict.SHIP_READY
    else:
        with pytest.raises(CalibrationParseError):
            load_calibration(p)
