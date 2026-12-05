"""TDD-3 realistic-fixture variant for ``file_line_count`` (P7-C06).

Per the per-domain catalogue (`/gvm-build` SKILL.md § TDD-3 — Realistic-
Fixture Catalogue), the parsing domain edge shapes apply here: file
reads + line counting touches "data shapes the engineer didn't
anticipate" (Bach & Bolton, *Rapid Software Testing*).

Shapes exercised:
1. Empty file at Stop (0 lines) — engineer may default to 1.
2. No trailing newline — engineer may off-by-one against ``\\n``-count.
3. Mixed line endings (LF + CRLF + CR) — CR-only endings count as
   1 line under the canonical ``b"\\n"``-byte algorithm (NOT
   ``str.splitlines``, which would also terminate on bare CR — that
   divergence is what the pass-1 Critical fix repaired).
4. Very long single line (no newlines) — counts as 1 line, not 0.
5. UTF-8 with BOM + multi-byte content — counted by byte, not decoded.
6. Invalid bytes (encoding-agnostic) — byte-counting does not need to decode.

Pure unit tests against ``_count_lines`` and ``evaluate``; no
subprocess overhead.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.assertions.file_line_count import _count_lines, evaluate
from gvm_hooks.baselines import BaselineState


def _stop_event() -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="unit-test-fixture",
        session_start_ts="2026-05-25T00:00:00Z",
        # Platform-portable dummy path; the assertion does not write here.
        audit_path=Path(tempfile.gettempdir()) / "unit-test-audit.jsonl",
    )


def _baseline(line_count: int) -> BaselineState:
    return BaselineState(existed=True, line_count=line_count, file_hash="b")


# ---------------------------------------------------------------------------
# Shape 1 — empty file
# ---------------------------------------------------------------------------


def test_count_lines_empty_file_returns_zero(tmp_path: Path) -> None:
    artefact = tmp_path / "empty.md"
    artefact.write_bytes(b"")
    assert _count_lines(artefact) == 0


def test_evaluate_empty_file_with_growth_threshold_fails(tmp_path: Path) -> None:
    artefact = tmp_path / "empty.md"
    artefact.write_bytes(b"")
    result = evaluate(
        _stop_event(),
        {"expect_growth_at_least": 1, "baseline": "session_start"},
        _baseline(line_count=5),
        artefact=artefact,
    )
    assert result.passed is False
    assert result.observed["current_line_count"] == 0
    assert result.observed["growth"] == -5


# ---------------------------------------------------------------------------
# Shape 2 — no trailing newline
# ---------------------------------------------------------------------------


def test_count_lines_no_trailing_newline(tmp_path: Path) -> None:
    artefact = tmp_path / "no-trail.md"
    # ``"abc"`` is one line of content even without the terminating \n.
    artefact.write_bytes(b"abc")
    assert _count_lines(artefact) == 1


def test_count_lines_multi_line_no_trailing_newline(tmp_path: Path) -> None:
    artefact = tmp_path / "multi-no-trail.md"
    artefact.write_bytes(b"abc\ndef\nghi")  # 3 lines
    assert _count_lines(artefact) == 3


# ---------------------------------------------------------------------------
# Shape 3 — mixed line endings (LF + CRLF + CR)
# ---------------------------------------------------------------------------


def test_count_lines_crlf_endings(tmp_path: Path) -> None:
    # CRLF: the LF is what gets counted; the CR is a same-line prefix.
    # Three LFs → 3 lines.
    artefact = tmp_path / "crlf.md"
    artefact.write_bytes(b"line1\r\nline2\r\nline3\r\n")
    assert _count_lines(artefact) == 3


def test_count_lines_cr_only_endings_count_as_one_line(tmp_path: Path) -> None:
    # Classic-Mac CR-only file: the canonical algorithm counts only \n.
    # Zero LFs, ends without \n → 1 line. The choice is consistent with
    # baseline capture so round-trip growth detection works correctly
    # (P7-C06 review pass 1 Critical fix — both sides must agree).
    artefact = tmp_path / "cr.md"
    artefact.write_bytes(b"line1\rline2\rline3\r")
    assert _count_lines(artefact) == 1


def test_count_lines_mixed_endings_counts_only_lf(tmp_path: Path) -> None:
    # Three \n characters (the \n in \r\n counts too); ends with \n
    # → 3 lines. CR alone does NOT terminate a line per the canonical
    # baseline algorithm, so "line3\rline4" is one continuous line.
    artefact = tmp_path / "mixed.md"
    artefact.write_bytes(b"line1\nline2\r\nline3\rline4\n")
    assert _count_lines(artefact) == 3


# ---------------------------------------------------------------------------
# Shape 4 — very long single line (no newlines)
# ---------------------------------------------------------------------------


def test_count_lines_very_long_single_line(tmp_path: Path) -> None:
    artefact = tmp_path / "long.md"
    artefact.write_bytes(b"a" * 100_000)  # 100KB, no newlines
    assert _count_lines(artefact) == 1


def test_count_lines_large_file_with_midfile_newline(tmp_path: Path) -> None:
    # Regression: a 1.5 MiB file with a single newline well past the
    # 1 MiB mark must count as 2 lines. The whole-file read + canonical
    # newline-count algorithm handles this without any chunk-boundary
    # bookkeeping.
    artefact = tmp_path / "large.md"
    body = (b"a" * (1024 * 1024 - 1)) + b"\n" + (b"b" * (1024 * 512))
    artefact.write_bytes(body)
    assert _count_lines(artefact) == 2


# ---------------------------------------------------------------------------
# Shape 5 — UTF-8 BOM + multi-byte content
# ---------------------------------------------------------------------------


def test_count_lines_utf8_bom(tmp_path: Path) -> None:
    artefact = tmp_path / "bom.md"
    # UTF-8 BOM (EF BB BF) + 3 lines of content.
    artefact.write_bytes(b"\xef\xbb\xbfline1\nline2\nline3\n")
    assert _count_lines(artefact) == 3


def test_count_lines_multibyte_utf8(tmp_path: Path) -> None:
    artefact = tmp_path / "multibyte.md"
    artefact.write_text("café\nrésumé\nnaïve\n", encoding="utf-8")
    assert _count_lines(artefact) == 3


# ---------------------------------------------------------------------------
# Shape 6 — Invalid bytes (encoding-agnostic byte counting)
# ---------------------------------------------------------------------------


def test_count_lines_invalid_utf8_bytes_do_not_crash(tmp_path: Path) -> None:
    # Byte-counting is encoding-agnostic — 0xFF is invalid as UTF-8 but
    # the canonical algorithm counts b"\n" bytes directly without
    # attempting a decode, so invalid byte sequences pass through.
    artefact = tmp_path / "invalid-utf8.md"
    artefact.write_bytes(b"\xfflatin\n\xffmore\n")
    assert _count_lines(artefact) == 2


# ---------------------------------------------------------------------------
# Shape 7 — single-newline-only file (edge: only newline, no content)
# ---------------------------------------------------------------------------


def test_count_lines_only_newline(tmp_path: Path) -> None:
    # ``"\n".splitlines()`` returns ``[""]`` — one (empty) line.
    artefact = tmp_path / "newline.md"
    artefact.write_bytes(b"\n")
    assert _count_lines(artefact) == 1


def test_count_lines_two_newlines(tmp_path: Path) -> None:
    # ``"\n\n".splitlines()`` returns ``["", ""]`` — two (empty) lines.
    artefact = tmp_path / "two-newlines.md"
    artefact.write_bytes(b"\n\n")
    assert _count_lines(artefact) == 2


# ---------------------------------------------------------------------------
# Round-trip regression (P7-C06 review pass 1 Critical fix)
# ---------------------------------------------------------------------------


def test_cr_only_file_round_trip_does_not_phantom_grow(tmp_path: Path) -> None:
    """An unchanged CR-only file must NOT report growth on Stop evaluate.

    Pre-fix defect: baselines.py counted ``b"\\n"`` (so CR-only file → 1
    line) but evaluate used ``splitlines`` (CR-only file → 3 lines).
    Result: delta of +2 reported as growth on an unchanged file.
    Both legs now share ``count_lines_for_baseline``.
    """
    from gvm_hooks.baselines import _state_for_existing_file

    artefact = tmp_path / "classic-mac.md"
    artefact.write_bytes(b"line1\rline2\rline3\r")

    # Capture-time line count (the baseline).
    baseline_state = _state_for_existing_file(artefact)

    # Stop-time line count (no mutation between capture and evaluate).
    current = _count_lines(artefact)

    assert baseline_state.line_count == current, (
        f"CR-only round-trip phantom growth: baseline={baseline_state.line_count} "
        f"current={current} — both legs must use the canonical algorithm"
    )

    # Sanity: a fail-fast evaluate against expect_growth_at_least=1 must FAIL
    # (no growth on an unchanged file).
    result = evaluate(
        _stop_event(),
        {"expect_growth_at_least": 1, "baseline": "session_start"},
        baseline_state,
        artefact=artefact,
    )
    assert result.passed is False, (
        f"Unchanged CR-only file must not pass a growth assertion; got {result!r}"
    )
    assert result.observed["growth"] == 0
