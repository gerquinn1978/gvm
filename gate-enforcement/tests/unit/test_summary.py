"""Unit tests for `observability.summary` — P6-C05b.

Pure-function tests over `write_end_of_run_summary` and the internal
`_format_summary` helper. Stderr capture via pytest's `capsys` fixture.

Coverage map:
- TC-GE-24-01: section headers present (all four).
- TC-GE-24-02: inline content, not a log-pointer.
- TC-GE-25-01: active_pass vs pass_through counted separately.
- TC-GE-25-02: all-pass-through emits `manifest_loaded=true`.
- R13 I-5: section headers always present (zero counts allowed).
- TDD-3 (parsing domain): missing `pass_kind` / missing `outcome` /
  legacy records without v1 schema fields handled without crashing.
- ADR-RT-001 fail-open: OSError swallowed with stderr diagnostic.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks.observability.summary import (
    _format_summary,
    _first_skill_id,
    write_end_of_run_summary,
)


# --- Fixture helpers -----------------------------------------------------


def _rec(
    *,
    outcome: str = "pass",
    pass_kind: str | None = "active",
    skill_id: str = "skill-a",
    rule_name: str = "rule-a",
    latency_ms: int = 25,
    session_id: str = "sess-1",
) -> dict:
    return {
        "v": 1,
        "ts": "2026-05-15T12:00:00.000Z",
        "monotonic_ns": 1_000_000_000,
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event": "PreToolUse:Read",
        "outcome": outcome,
        "reason": "",
        "context": {},
        "predicate_context": None,
        "latency_ms": latency_ms,
        "runtime_version": "0.1.0",
        "failure_mode": "protocol-drift",
        "pass_kind": pass_kind,
    }


def _audit_file(tmp_path: Path, records: list[dict]) -> Path:
    audit = tmp_path / "hook-audit.jsonl"
    with audit.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
    return audit


# --- Section-header presence (TC-GE-24-01) ------------------------------


# --- Tail-check counting (P7-C09 follow-up — summary wiring) ------------


def test_tail_check_records_are_counted_in_exit_assertion_results() -> None:
    """P7-C09 dogfood surfaced this: tail-check audit records were emitted
    by run_all but the summary hardcoded zero counts (R13 I-5 placeholder).
    The summary must count by outcome string after P7-C09 ships."""
    records = [
        _rec(outcome="tail-check-pass", pass_kind=None, rule_name=None),
        _rec(outcome="tail-check-fail", pass_kind=None, rule_name=None),
        _rec(outcome="tail-check-fail", pass_kind=None, rule_name=None),
    ]
    block = _format_summary("sess-tc", records)
    assert "tail-check-pass:      1" in block
    assert "tail-check-fail:      2" in block
    assert "tail-check-not-yet-run: 0" in block


def test_tail_check_records_do_not_inflate_rules_evaluated() -> None:
    """Tail-checks are NOT rules; they must not increment the Rules
    Evaluated total. Only pass/warn/block/error contribute."""
    records = [
        _rec(outcome="pass"),  # 1 rule
        _rec(outcome="tail-check-pass", pass_kind=None, rule_name=None),
        _rec(outcome="tail-check-fail", pass_kind=None, rule_name=None),
    ]
    block = _format_summary("sess-tc", records)
    assert "total:             1\n" in block  # 1 rule, not 3


def test_section_headers_present_when_zero_counts_R13_I_5() -> None:
    """All four section headers emit even with empty records (R13 I-5)."""
    block = _format_summary("sess-empty", [])
    assert "Rules Evaluated:" in block
    assert "Predicate Verdicts:" in block
    assert "Enforcement Actions Taken:" in block
    assert "Exit Assertion Results:" in block


def test_section_headers_present_with_pass_records() -> None:
    block = _format_summary("sess-1", [_rec(pass_kind="active")])
    assert "Rules Evaluated:" in block
    assert "Predicate Verdicts:" in block
    assert "Enforcement Actions Taken:" in block
    assert "Exit Assertion Results:" in block


# --- Active-pass vs pass-through partition (TC-GE-25-01) ----------------


def test_partitions_active_pass_vs_pass_through() -> None:
    records = [
        _rec(pass_kind="active"),
        _rec(pass_kind="vacuous"),
        _rec(pass_kind="vacuous"),
    ]
    block = _format_summary("sess-25-01", records)
    assert "active_pass=1" in block
    assert "pass_through=2" in block
    # Negative contract per TC-GE-25-01: MUST NOT collapse to passed=3.
    assert "passed=3" not in block


def test_all_active_pass_no_pass_through() -> None:
    records = [_rec(pass_kind="active") for _ in range(4)]
    block = _format_summary("sess-active", records)
    assert "active_pass=4" in block
    assert "pass_through=0" in block


def test_all_pass_through_run_includes_manifest_loaded_true_TC_GE_25_02() -> None:
    """All-pass-through run is distinguishable from manifest-not-loaded."""
    records = [_rec(pass_kind="vacuous") for _ in range(3)]
    block = _format_summary("sess-25-02", records)
    assert "active_pass=0" in block
    assert "pass_through=3" in block
    assert "manifest_loaded=true" in block


def test_empty_session_marks_manifest_loaded_false() -> None:
    """Zero records → no audit activity → manifest_loaded=false."""
    block = _format_summary("sess-empty", [])
    assert "manifest_loaded=false" in block


def test_pre_stage_1_records_do_not_flip_manifest_loaded_true() -> None:
    """Pass 1 M-1 fix: records emitted BEFORE stage 1 carry the
    `<runtime-pre-stage-1>` event sentinel (ADR-OB-001) and MUST NOT flip
    `manifest_loaded=true` — that would falsely report a session that
    never got past parse failure as having loaded its manifest.
    """
    record = _rec()
    record["event"] = "<runtime-pre-stage-1>"
    block = _format_summary("sess-pre-stage-1", [record])
    assert "manifest_loaded=false" in block, (
        f"pre-stage-1 sentinel records must keep manifest_loaded=false; "
        f"got block:\n{block}"
    )


def test_bool_latency_does_not_count_toward_total() -> None:
    """Pass 1 M-2 fix: `True` is an `int` subclass in Python; ensure a
    record carrying `latency_ms=True` (a malformed/legacy serialisation)
    does NOT silently add 1 to the latency sum.
    """
    record = _rec(latency_ms=25)
    record["latency_ms"] = True
    block = _format_summary("sess-bool", [record])
    assert "Total latency: 0 ms" in block


# --- TDD-3 realistic-fixture variants (parsing domain) ------------------


def test_handles_missing_pass_kind_field_gracefully() -> None:
    """Legacy/malformed record without `pass_kind` → treated as pass_through.

    Realistic-fixture variant (TDD-3 parsing domain): the v1 schema names
    `pass_kind` as nullable, but a pre-schema record might lack the key
    entirely. The summary MUST NOT crash on the missing key — `.get()`
    semantics, not subscript.
    """
    record = _rec()
    del record["pass_kind"]  # absent key, not None
    block = _format_summary("sess-legacy", [record])
    assert "active_pass=0" in block
    assert "pass_through=1" in block


def test_handles_missing_outcome_field_gracefully() -> None:
    """Malformed record without `outcome` key → skipped, no crash.

    Realistic-fixture variant (TDD-3): a record corrupted at the wire
    boundary might be missing `outcome` (the JSONL parser tolerates
    incomplete dicts). The summary skips the bucket update but does
    not propagate the malformation.
    """
    record = _rec()
    del record["outcome"]
    block = _format_summary("sess-malformed", [record])
    # The record exists so manifest_loaded=true; but it contributes 0
    # to all outcome buckets.
    assert "manifest_loaded=true" in block
    assert "active_pass=0" in block
    assert "pass_through=0" in block


def test_handles_non_int_latency_ms_gracefully() -> None:
    """Realistic-fixture variant: `latency_ms=None` (outside-roots short-circuit
    per ADR-OB-001 §5.1 nullability) must not crash the latency sum."""
    record = _rec(latency_ms=25)
    record["latency_ms"] = None  # the outside-roots null case
    block = _format_summary("sess-null-latency", [record])
    assert "Total latency: 0 ms" in block


# --- Header content ------------------------------------------------------


def test_summary_header_includes_session_id() -> None:
    block = _format_summary("the-session-id", [_rec()])
    assert "the-session-id" in block


def test_summary_header_includes_skill_id_from_records() -> None:
    block = _format_summary("sess-1", [_rec(skill_id="resolved-skill")])
    assert "resolved-skill" in block


def test_summary_header_uses_unknown_when_no_skill_in_records() -> None:
    block = _format_summary("sess-empty", [])
    assert "<unknown>" in block


# --- Latency aggregation -------------------------------------------------


def test_latency_sum_formatted_in_ms() -> None:
    records = [_rec(latency_ms=10), _rec(latency_ms=15), _rec(latency_ms=25)]
    block = _format_summary("sess-1", records)
    assert "Total latency: 50 ms" in block


# --- Outcome counters ----------------------------------------------------


def test_warn_block_error_counted() -> None:
    records = [
        _rec(outcome="warn", pass_kind=None),
        _rec(outcome="block", pass_kind=None),
        _rec(outcome="block", pass_kind=None),
        _rec(outcome="error", pass_kind=None),
    ]
    block = _format_summary("sess-1", records)
    assert "warn=1" in block
    assert "block=2" in block
    assert "error=1" in block
    # Enforcement Actions Taken = block + error = 3.
    enforcement_section = block.split("Enforcement Actions Taken:", 1)[1]
    # The next line after the header carries the total count.
    next_line = enforcement_section.splitlines()[1] if enforcement_section.splitlines() else ""
    assert "3" in next_line, f"expected enforcement-actions total=3; got {next_line!r}"


# --- End-to-end via the public function (capsys for stderr) -------------


def test_write_end_of_run_summary_writes_to_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit = _audit_file(tmp_path, [_rec(pass_kind="active")])
    write_end_of_run_summary("sess-1", audit_path=audit)
    captured = capsys.readouterr()
    assert "Rules Evaluated:" in captured.err
    assert captured.out == ""  # nothing on stdout — stderr-only surface.


def test_write_end_of_run_summary_filters_by_session(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Records from a different session are excluded from the summary."""
    audit = _audit_file(
        tmp_path,
        [
            _rec(pass_kind="active", session_id="target"),
            _rec(pass_kind="active", session_id="other"),
            _rec(pass_kind="active", session_id="other"),
        ],
    )
    write_end_of_run_summary("target", audit_path=audit)
    captured = capsys.readouterr()
    # Only the one record from session=target should be counted.
    assert "active_pass=1" in captured.err


# --- Fail-open posture (ADR-RT-001) -------------------------------------


def test_oserror_on_audit_path_swallowed_with_stderr_diagnostic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """If iter_records raises OSError, the summary writes a diagnostic and returns."""

    def boom(*_args, **_kwargs):
        raise OSError("simulated audit-path failure")

    monkeypatch.setattr(
        "gvm_hooks.observability.summary.iter_records", boom
    )
    # Must not raise.
    write_end_of_run_summary("sess-1", audit_path=tmp_path / "audit.jsonl")
    captured = capsys.readouterr()
    assert "end-of-run summary unavailable" in captured.err
    assert "simulated audit-path failure" in captured.err


def test_missing_audit_file_handled_silently(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No audit file → empty session → still emits the structured block."""
    write_end_of_run_summary("sess-empty", audit_path=tmp_path / "does-not-exist.jsonl")
    captured = capsys.readouterr()
    # iter_records returns empty on missing file (per query.py:123) — no
    # OSError, so the diagnostic line does NOT fire.
    assert "end-of-run summary unavailable" not in captured.err
    assert "Rules Evaluated:" in captured.err
    assert "manifest_loaded=false" in captured.err


# --- _first_skill_id helper ---------------------------------------------


def test_first_skill_id_picks_first_non_empty() -> None:
    records = [
        {"skill_id": ""},
        {"skill_id": None},
        {"skill_id": "real-skill"},
        {"skill_id": "later-skill"},
    ]
    assert _first_skill_id(records) == "real-skill"


def test_first_skill_id_returns_unknown_when_all_missing() -> None:
    assert _first_skill_id([]) == "<unknown>"
    assert _first_skill_id([{"skill_id": None}, {"skill_id": ""}]) == "<unknown>"
