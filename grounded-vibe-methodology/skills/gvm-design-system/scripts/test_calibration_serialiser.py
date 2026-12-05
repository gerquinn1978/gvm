"""Tests for `_calibration_serialiser.py` — schema-2 calibration serialiser (P38-C05).

`serialise` / `write_calibration` moved here from `_calibration_parser.py` under
the four-artefact convention (ADR-204). The round-trip property test
(R2-PAT-8 / R2-CAL-8) is the chunk's outside-in acceptance test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

hypothesis = pytest.importorskip(
    "hypothesis", reason="R2-PAT-8 property tests require hypothesis"
)
from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from _calibration_parser import (
    BenchmarkRow,
    Calibration,
    CalibrationParseError,
    DualReviewMetadata,
    R1Metrics,
    RecurringFinding,
    ScoreHistoryRow,
    Verdict,
    load_calibration,
)
from _calibration_serialiser import (
    SchemaDowngradeError,
    SerialiseError,
    serialise,
    write_calibration,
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


# --- Outside-in acceptance test (first deliverable, TDD-1): round-trip ---


@st.composite
def _calibrations(draw):
    n_rows = draw(st.integers(min_value=1, max_value=4))
    verdicts = list(Verdict)
    score_history = tuple(
        ScoreHistoryRow(
            round=i + 1,
            date="2026-01-15",
            type=draw(st.sampled_from(["code", "design", "doc"])),
            overall=str(draw(st.integers(min_value=0, max_value=5))),
            per_dimension_scores=f"a={draw(st.integers(min_value=0, max_value=5))}",
            verdict=draw(st.sampled_from(verdicts)),
        )
        for i in range(n_rows)
    )
    # Cell text free of `|` and of every line-boundary character — the
    # scaffolding splits rows with `str.splitlines()` (see `_CELL_BREAK_CHARS`
    # in `_calibration_serialiser`). `\n` / `\r` and the rest are already below
    # `min_codepoint`, but the common two are named in the blacklist explicitly
    # so the guard survives a future widening of the codepoint range.
    _cell = (
        st.text(
            alphabet=st.characters(
                min_codepoint=48, max_codepoint=122, blacklist_characters="|\n\r"
            ),
            min_size=1,
            max_size=12,
        )
        .map(str.strip)
        .filter(lambda s: s != "")
    )

    dimension_benchmarks = tuple(
        BenchmarkRow(
            dimension=draw(_cell),
            baseline=draw(_cell),
            current=draw(_cell),
            trend=draw(_cell),
        )
        for _ in range(draw(st.integers(min_value=0, max_value=3)))
    )
    recurring_findings = tuple(
        RecurringFinding(
            signature=draw(_cell),
            first_round=draw(st.integers(min_value=1, max_value=99)),
            last_round=draw(st.integers(min_value=1, max_value=99)),
            severity_history=draw(_cell),
        )
        for _ in range(draw(st.integers(min_value=0, max_value=3)))
    )
    r1 = draw(
        st.one_of(
            st.none(),
            st.builds(
                R1Metrics,
                estimated_total=st.integers(min_value=0, max_value=999),
                unique_found=st.integers(min_value=0, max_value=999),
                coverage_pct=st.sampled_from([0.0, 0.5, 0.7, 1.0]),
                borderline_kept=st.integers(min_value=0, max_value=99),
                borderline_total=st.integers(min_value=0, max_value=99),
            ),
        )
    )
    dual = draw(
        st.one_of(
            st.none(),
            st.builds(
                DualReviewMetadata,
                calibrated_only=st.integers(min_value=0, max_value=99),
                blind_only=st.integers(min_value=0, max_value=99),
                confirmed_by_both=st.integers(min_value=0, max_value=99),
                regressions=st.integers(min_value=0, max_value=99),
            ),
        )
    )
    return Calibration(
        schema_version=2,
        score_history=score_history,
        dimension_benchmarks=dimension_benchmarks,
        anchor_examples="anchor prose",
        recurring_findings=recurring_findings,
        resolved_findings="resolved prose",
        r1_detection_metrics=r1,
        dual_review_metadata=dual,
    )


@settings(max_examples=50, deadline=None)
@given(_calibrations())
def test_property_serialise_load_round_trip(tmp_path_factory, calibration):
    """[PROPERTY] `load_calibration` after `serialise` reproduces an equal model
    (R2-PAT-8 / R2-CAL-8) — the serialiser's defining contract."""
    tmp = tmp_path_factory.mktemp("rt")
    p = tmp / "calibration.md"
    p.write_text(serialise(calibration), encoding="utf-8")
    assert load_calibration(p) == calibration


# --- Round-trip on the canonical fixtures ---


def test_round_trip_full(tmp_path):
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))
    re_read = load_calibration(_write(tmp_path, serialise(c), name="out.md"))
    assert re_read == c


def test_round_trip_no_conditionals(tmp_path):
    c = load_calibration(_write(tmp_path, SCHEMA2_NO_CONDITIONALS))
    re_read = load_calibration(_write(tmp_path, serialise(c), name="out.md"))
    assert re_read == c


def test_round_trip_empty_prose_sections(tmp_path):
    """An empty prose field serialises to a bare framed heading and round-trips
    back to "" — no run of stray blank lines."""
    c = load_calibration(_write(tmp_path, SCHEMA2_NO_CONDITIONALS))
    empty_prose = Calibration(
        schema_version=2,
        score_history=c.score_history,
        dimension_benchmarks=c.dimension_benchmarks,
        anchor_examples="",
        recurring_findings=c.recurring_findings,
        resolved_findings="",
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    re_read = load_calibration(_write(tmp_path, serialise(empty_prose), name="e.md"))
    assert re_read == empty_prose


# --- TC-R2-CAL-8-03: serialise → parse-clean ---


def test_serialise_output_parses_clean(tmp_path):
    """TC-R2-CAL-8-03 (parser-side realisation). A serialised file is accepted
    by `load_calibration` with no `CalibrationParseError`. The full
    serialise→`_calibration_validator.validate_file` form is completed by
    P38-C06's test suite once the validator exists."""
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))
    out = _write(tmp_path, serialise(c), name="serialised.md")
    # Must not raise — a clean parse is the validate-clean precondition.
    assert load_calibration(out) == c


# --- write_calibration: atomic write + downgrade guard ---


def test_write_and_reload(tmp_path):
    p = tmp_path / "calibration.md"
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL, name="src.md"))
    write_calibration(p, c)
    assert p.exists()
    assert load_calibration(p) == c


def test_write_refuses_downgrade_over_newer_file(tmp_path):
    p = tmp_path / "calibration.md"
    p.write_text("---\nschema_version: 99\n---\n# Calibration\n", encoding="utf-8")
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL, name="src.md"))
    with pytest.raises(SchemaDowngradeError):
        write_calibration(p, c)


def test_write_refuses_lower_attempted_over_higher_existing(tmp_path):
    """The second `_assert_no_downgrade` branch: the attempted schema_version
    is below the existing file's. Unreachable via `load_calibration` (it always
    returns schema 2) but reachable by direct `Calibration` construction."""
    p = tmp_path / "calibration.md"
    p.write_text("---\nschema_version: 2\n---\n# Calibration\n", encoding="utf-8")
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL, name="src.md"))
    downgraded = Calibration(
        schema_version=1,
        score_history=c.score_history,
        dimension_benchmarks=c.dimension_benchmarks,
        anchor_examples=c.anchor_examples,
        recurring_findings=c.recurring_findings,
        resolved_findings=c.resolved_findings,
        r1_detection_metrics=c.r1_detection_metrics,
        dual_review_metadata=c.dual_review_metadata,
    )
    with pytest.raises(SchemaDowngradeError):
        write_calibration(p, downgraded)


def test_write_to_fresh_path_succeeds(tmp_path):
    """No existing file at the path — `_assert_no_downgrade` returns cleanly."""
    p = tmp_path / "new" / "calibration.md"
    p.parent.mkdir()
    c = load_calibration(_write(tmp_path, SCHEMA2_NO_CONDITIONALS, name="src.md"))
    write_calibration(p, c)
    assert load_calibration(p) == c


# --- SerialiseError: a non-serialisable cell is refused, not corrupted ---


def test_serialise_rejects_pipe_in_cell(tmp_path):
    """A `|` in a table cell would break the canonical markdown row — refused."""
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))
    poisoned = Calibration(
        schema_version=2,
        score_history=c.score_history,
        dimension_benchmarks=(
            BenchmarkRow(dimension="a|b", baseline="3", current="4", trend="up"),
        ),
        anchor_examples=c.anchor_examples,
        recurring_findings=c.recurring_findings,
        resolved_findings=c.resolved_findings,
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    with pytest.raises(SerialiseError, match="Dimension Benchmarks"):
        serialise(poisoned)


def test_serialise_rejects_pipe_in_score_history_cell(tmp_path):
    """The guard fires for the Score History table too — every tabular section
    routes through `_table_block`, so the section name in the error is the one
    that carries the poisoned cell."""
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))
    poisoned = Calibration(
        schema_version=2,
        score_history=(
            ScoreHistoryRow(
                round=1,
                date="2026-01-15",
                type="code",
                overall="4.2",
                per_dimension_scores="a=4 | b=5",
                verdict=Verdict.SHIP_READY,
            ),
        ),
        dimension_benchmarks=c.dimension_benchmarks,
        anchor_examples=c.anchor_examples,
        recurring_findings=c.recurring_findings,
        resolved_findings=c.resolved_findings,
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    with pytest.raises(SerialiseError, match="Score History"):
        serialise(poisoned)


def test_serialise_rejects_newline_in_cell(tmp_path):
    """A newline in a table cell would split the row — refused."""
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))
    poisoned = Calibration(
        schema_version=2,
        score_history=c.score_history,
        dimension_benchmarks=c.dimension_benchmarks,
        anchor_examples=c.anchor_examples,
        recurring_findings=(
            RecurringFinding(
                signature="line1\nline2",
                first_round=1,
                last_round=2,
                severity_history="Minor",
            ),
        ),
        resolved_findings=c.resolved_findings,
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    with pytest.raises(SerialiseError, match="Recurring Findings"):
        serialise(poisoned)


def test_serialise_rejects_carriage_return_in_cell(tmp_path):
    """`str.splitlines()` (the scaffolding's line splitter) breaks on `\\r` too,
    not just `\\n` — a `\\r` in a cell would split the row on the way back in,
    so it must also be refused (round-trip soundness, R2-CAL-8)."""
    c = load_calibration(_write(tmp_path, SCHEMA2_FULL))
    poisoned = Calibration(
        schema_version=2,
        score_history=c.score_history,
        dimension_benchmarks=(
            BenchmarkRow(dimension="a\rb", baseline="3", current="4", trend="up"),
        ),
        anchor_examples=c.anchor_examples,
        recurring_findings=c.recurring_findings,
        resolved_findings=c.resolved_findings,
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    with pytest.raises(SerialiseError, match="Dimension Benchmarks"):
        serialise(poisoned)


def test_serialise_allows_newline_in_prose_body(tmp_path):
    """Prose bodies are multi-line — a newline in prose is not a cell and must
    not trip the `SerialiseError` guard."""
    c = load_calibration(_write(tmp_path, SCHEMA2_NO_CONDITIONALS))
    multiline = Calibration(
        schema_version=2,
        score_history=c.score_history,
        dimension_benchmarks=c.dimension_benchmarks,
        anchor_examples="First paragraph.\n\nSecond paragraph.",
        recurring_findings=c.recurring_findings,
        resolved_findings=c.resolved_findings,
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    # No raise — and the multi-line prose round-trips.
    re_read = load_calibration(_write(tmp_path, serialise(multiline), name="m.md"))
    assert re_read == multiline


# --- TDD-3 realistic-fixture variant (parsing domain) ---


def test_round_trip_realistic_edge_shapes(tmp_path):
    """A realistic calibration with edge shapes the happy-path fixture omits:
    both conditionals absent, empty prose bodies, unicode and leading/trailing
    whitespace in prose, zero data rows in the tabular sections."""
    edge = Calibration(
        schema_version=2,
        score_history=(
            ScoreHistoryRow(
                round=1,
                date="2026-01-15",
                type="code",
                overall="0",
                per_dimension_scores="a=0",
                verdict=Verdict.NOT_SHIPPABLE,
            ),
        ),
        dimension_benchmarks=(),
        anchor_examples="",
        recurring_findings=(),
        resolved_findings="  Résumé café — naïve façade.  ",
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    out = _write(tmp_path, serialise(edge), name="edge.md")
    re_read = load_calibration(out)
    # `load_calibration` strips prose; compare against the stripped form.
    assert re_read.anchor_examples == ""
    assert re_read.resolved_findings == "Résumé café — naïve façade."
    assert re_read.dimension_benchmarks == ()
    assert re_read.recurring_findings == ()
    assert re_read.r1_detection_metrics is None
    assert re_read.dual_review_metadata is None
    # And the stripped form is itself round-trip stable.
    assert (
        load_calibration(_write(tmp_path, serialise(re_read), name="e2.md")) == re_read
    )


# --- the moved functions are gone from the parser (Move Function, ADR-204) ---


def test_serialise_no_longer_exported_by_parser():
    import _calibration_parser as parser

    assert not hasattr(parser, "serialise")
    assert not hasattr(parser, "write_calibration")
    assert not hasattr(parser, "SchemaDowngradeError")


def test_parse_error_still_importable_from_parser():
    # CalibrationParseError stays parser-owned — sanity check the import used
    # above resolves.
    assert issubclass(CalibrationParseError, Exception)
