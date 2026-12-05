"""P40-C01 — NFR acceptance evidence.

Closes four MUST-priority NFR test cases that the existing Round-2 pytest
suite passes structurally but had no test asserting:

- TC-R2-NFR-2-01: validator latency within 200ms on typical files
- TC-R2-NFR-2-02: latency at the documented typical-large boundary
- TC-R2-NFR-1-01: serialised output is hand-editable UTF-8
- TC-R2-NFR-1-02: a format requiring an encoding step is refused

Surfaced by /gvm-test round 133 (test-012.html): the per-TC walk against
test-cases/roster-format-test-cases-002.md found these as GAPs (no evidence).
This module is pure acceptance-evidence pinning; no production code change.

Real fixtures only (TDD-2 mock budget 0 of 1): NFR-2 latency tests run
against the live reviews/calibration.md and the live references/ roster
root; NFR-1 hand-edit tests round-trip real Calibration / RosterFile
models through their serialisers.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from _calibration_parser import (
    BenchmarkRow,
    Calibration,
    ScoreHistoryRow,
    Verdict,
)
from _calibration_serialiser import serialise as serialise_calibration
from _calibration_validator import validate_file as validate_calibration_file
from _format_scaffold import UnparseableFileError
from _roster_schema import FileMetadata, RosterFile
from _roster_serialiser import serialise as serialise_roster
from _roster_validator import validate_roster

_REPO_ROOT = Path(__file__).resolve().parents[4]
_REAL_CALIBRATION = _REPO_ROOT / "reviews" / "calibration.md"
_LIVE_ROSTER_ROOT = (
    _REPO_ROOT
    / "grounded-vibe-methodology"
    / "skills"
    / "gvm-design-system"
    / "references"
)

#: Latency budget for the gate-enforcement hook consumer (R2-NFR-2). The
#: budget is a typical-case promise; the boundary test below documents the
#: typical-large row-count ceiling.
_LATENCY_BUDGET_S = 0.200

#: Documented typical-large boundary at 2026-05-21. The shared calibration
#: is at ~133 rounds; 200 leaves headroom without claiming worst-case.
#: Revise when the project exceeds it.
_TYPICAL_LARGE_ROW_COUNT = 200

#: ASCII control characters that the hand-editable text format must NOT contain
#: (per NFR-1 / R2-PAT plain-text-only design). `\t` and `\n` are allowed.
_FORBIDDEN_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 == 1 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _time_n(callable_, n: int = 5) -> list[float]:
    """Run *callable_* *n* times, return wall-clock elapsed (seconds) per run.
    Uses `time.perf_counter` — monotonic, highest-resolution stdlib clock."""
    elapsed: list[float] = []
    for _ in range(n):
        start = time.perf_counter()
        callable_()
        elapsed.append(time.perf_counter() - start)
    return elapsed


# ---------------------------------------------------------------- NFR-2 latency


def test_nfr_2_validator_latency_within_budget():
    """TC-R2-NFR-2-01 — `validate_file` (calibration) and `validate_roster`
    (roster) each return within 200ms on the live project fixtures. Median
    of 5 runs to dampen first-run cold-cache + GC noise; the budget is a
    typical-case promise the gate-enforcement hooks consume at hook time."""
    if not _REAL_CALIBRATION.is_file():
        pytest.skip(f"{_REAL_CALIBRATION} not present in this checkout")
    if not _LIVE_ROSTER_ROOT.is_dir():
        pytest.skip(f"{_LIVE_ROSTER_ROOT} not present in this checkout")

    cal_runs = _time_n(lambda: validate_calibration_file(_REAL_CALIBRATION))
    cal_median = _median(cal_runs)
    assert cal_median < _LATENCY_BUDGET_S, (
        f"calibration validator median latency {cal_median * 1000:.1f}ms "
        f"exceeded R2-NFR-2 budget of {_LATENCY_BUDGET_S * 1000:.0f}ms; "
        f"runs (ms): {[f'{e * 1000:.1f}' for e in cal_runs]}"
    )

    ros_runs = _time_n(lambda: validate_roster(str(_LIVE_ROSTER_ROOT)))
    ros_median = _median(ros_runs)
    assert ros_median < _LATENCY_BUDGET_S, (
        f"roster validator median latency {ros_median * 1000:.1f}ms "
        f"exceeded R2-NFR-2 budget of {_LATENCY_BUDGET_S * 1000:.0f}ms; "
        f"runs (ms): {[f'{e * 1000:.1f}' for e in ros_runs]}"
    )


def _inflate_score_history(base: str, target_rows: int) -> str:
    """Duplicate the Score History data row in *base* until the table has
    *target_rows* rows. The base fixture has exactly one row; we append
    `target_rows - 1` copies (renumbered) immediately after it."""
    template_row = (
        "| {n} | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |"
    )
    extra_rows = "\n".join(
        template_row.format(n=i) for i in range(2, target_rows + 1)
    )
    # The base fixture's row is row 1; insert the inflated rows on the next line.
    one_row = "| 1 | 2026-05-18 | design | 7.0 | [Design=7.0] | Demo-ready |"
    assert one_row in base, "base fixture must contain the single-row template"
    return base.replace(one_row, one_row + "\n" + extra_rows)


_CONFORMING_BASE = """\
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

Best and worst examples.

## Recurring Findings

| Signature | First Round | Last Round | Severity History |
|-----------|-------------|------------|------------------|
| example | 1 | 2 | Important |

## Resolved Findings

Issues confirmed fixed.
"""


def test_nfr_2_boundary_value(tmp_path):
    """TC-R2-NFR-2-02 — at the documented typical-large boundary
    (200 rows of Score History), `validate_file` still returns within
    200ms. 200 leaves headroom over the live calibration (~133 rounds at
    2026-05-21). Median of 5 runs."""
    inflated = _inflate_score_history(_CONFORMING_BASE, _TYPICAL_LARGE_ROW_COUNT)
    target = tmp_path / "calibration.md"
    target.write_text(inflated, encoding="utf-8")

    runs = _time_n(lambda: validate_calibration_file(target))
    median = _median(runs)
    assert median < _LATENCY_BUDGET_S, (
        f"boundary calibration ({_TYPICAL_LARGE_ROW_COUNT} rows) median "
        f"latency {median * 1000:.1f}ms exceeded R2-NFR-2 budget of "
        f"{_LATENCY_BUDGET_S * 1000:.0f}ms; runs (ms): "
        f"{[f'{e * 1000:.1f}' for e in runs]}"
    )


# ---------------------------------------------------- NFR-1 hand-editability


def _representative_calibration() -> Calibration:
    """Construct a representative `Calibration` for serialiser hand-edit checks.
    Heterogeneous on purpose — Score History row + Dimension Benchmark row +
    prose sections — to exercise every output codepath in `serialise`."""
    return Calibration(
        schema_version=2,
        score_history=(
            ScoreHistoryRow(
                round=1,
                date="2026-05-21",
                type="design",
                overall="7.0",
                per_dimension_scores="[Design=7.0]",
                verdict=Verdict.DEMO_READY,
            ),
        ),
        dimension_benchmarks=(
            BenchmarkRow(
                dimension="Design", baseline="6.0", current="7.0", trend="improving"
            ),
        ),
        anchor_examples="Best and worst examples.",
        recurring_findings=(),
        resolved_findings="Issues confirmed fixed.",
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )


def _representative_roster(tmp_path: Path) -> RosterFile:
    """An empty `RosterFile` is a representative case — `_roster_serialiser`
    renders an empty roster to the empty string, which is still subject to
    the hand-editability rules (empty UTF-8, no encoding, no BOM)."""
    return RosterFile(
        path=str(tmp_path / "fresh.md"),
        metadata=FileMetadata(present=False),
        entries=(),
        preamble="",
    )


def _assert_hand_editable(output: str, name: str) -> None:
    """Shared NFR-1 assertions: output is a `str`, encodes/decodes as UTF-8
    with no BOM, contains no forbidden control characters, and uses only
    LF line endings (platform-portable plain text)."""
    assert isinstance(output, str), f"{name}: serialise must return str, not bytes"
    encoded = output.encode("utf-8")
    assert encoded.decode("utf-8") == output, f"{name}: round-trip not UTF-8 clean"
    assert not encoded.startswith(b"\xef\xbb\xbf"), f"{name}: must not emit a UTF-8 BOM"
    assert "\x00" not in output, f"{name}: must not contain zero bytes"
    bad = _FORBIDDEN_CONTROLS.search(output)
    assert bad is None, (
        f"{name}: forbidden control char {ord(bad.group()):#x} at offset "
        f"{bad.start()}"
    )
    # LF-only — assert directly that no carriage return is present. The
    # earlier `"\n".join(output.split("\n")) == output` form was a tautology
    # (split+rejoin on the same delimiter is the identity function, so any
    # `\r` would slip through). `\r` is also outside the
    # `_FORBIDDEN_CONTROLS` range, so a CRLF-emitting serialiser would
    # otherwise pass every NFR-1 check silently — exactly the regression
    # this assertion exists to catch.
    assert "\r" not in output, (
        f"{name}: must use LF-only line endings (no \\r) — found carriage "
        f"return at offset {output.find(chr(13))}"
    )


def test_nfr_1_calibration_serialised_output_is_hand_editable_utf8():
    """TC-R2-NFR-1-01 (calibration) — `_calibration_serialiser.serialise`
    output is plain UTF-8 LF-line-ending markdown with no BOM, no control
    characters, no encoding step. A practitioner can open it in any text
    editor and edit it in place."""
    output = serialise_calibration(_representative_calibration())
    _assert_hand_editable(output, "calibration")


def test_nfr_1_roster_serialised_output_is_hand_editable_utf8(tmp_path):
    """TC-R2-NFR-1-01 (roster) — same assertion for the roster serialiser."""
    output = serialise_roster(_representative_roster(tmp_path))
    _assert_hand_editable(output, "roster")


def test_nfr_1_a_format_requiring_encoding_step_is_refused(tmp_path):
    """TC-R2-NFR-1-02 — a fixture that would require an out-of-band
    encoding step to read (UTF-16-LE with BOM) is REFUSED by the parser,
    not silently transcoded. The format does not accept non-UTF-8 input;
    a parser that auto-detected encoding would be an NFR-1 violation."""
    from _calibration_parser import CalibrationParseError, load_calibration

    body = _CONFORMING_BASE
    target = tmp_path / "calibration.md"
    target.write_bytes(b"\xff\xfe" + body.encode("utf-16-le"))

    with pytest.raises((UnparseableFileError, CalibrationParseError)):
        load_calibration(target)
