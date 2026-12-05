"""Unit tests for `observability.audit_query.main` — P6-C06-audit.

Per impl-guide §3 wiring matrix: this module owns the pure-data logic for the
`gvm-hooks audit` subcommand. Tests cover the five filter axes (since /
outcome / skill_id / rule_name / limit), the missing-audit-log path, the
invalid-input boundaries (duration grammar, unknown outcome, non-positive
limit), and a realistic-fixture variant (TDD-3 parsing domain) for malformed
records and Unicode content.

TDD-1: the user-facing surface is owned by `tests/integration/test_audit_cli_smoke.py`
(P6-C06-audit Red commit `783afa0`). This file covers the pure-data module
exhaustively so the CLI wrapper can stay thin.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gvm_hooks.observability.audit_query import (
    AuditQueryReport,
    AuditQueryRow,
    main as audit_query_main,
)


_FIXED_NOW = datetime(2026, 5, 24, 12, 0, 0, tzinfo=timezone.utc)


def _ts(offset_seconds: int = 0) -> str:
    """Wire-format ISO-8601 UTC ms, offset from `_FIXED_NOW`."""
    from datetime import timedelta

    t = _FIXED_NOW + timedelta(seconds=offset_seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def _record(
    *,
    outcome: str = "pass",
    skill_id: str | None = "skill-a",
    rule_name: str | None = "rule-a",
    ts_offset: int = -60,
    reason: str = "",
    session_id: str = "sess-1",
) -> dict:
    return {
        "v": 1,
        "ts": _ts(ts_offset),
        "monotonic_ns": 1_000_000_000,
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event": "PreToolUse:Read",
        "outcome": outcome,
        "reason": reason,
        "context": {},
        "predicate_context": None,
        "latency_ms": 50,
        "runtime_version": "0.1.0",
        "failure_mode": "protocol-drift",
        "pass_kind": "active" if outcome == "pass" else None,
    }


def _seed_log(tmp_path: Path, records: list[dict]) -> Path:
    path = tmp_path / "hook-audit.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
    return path


# --- Happy-path filter coverage -----------------------------------------


def test_main_no_filters_returns_all_records_in_window(tmp_path):
    records = [
        _record(outcome="block"),
        _record(outcome="pass"),
        _record(outcome="warn"),
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(since="1h", audit_path=log, now=_FIXED_NOW)
    assert report.total_matched == 3
    assert len(report.rows) == 3
    assert not report.truncated


def test_main_outcome_filter_excludes_mismatched_records(tmp_path):
    records = [
        _record(outcome="block"),
        _record(outcome="pass"),
        _record(outcome="block"),
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(
        since="1h", outcome="block", audit_path=log, now=_FIXED_NOW
    )
    assert report.total_matched == 2
    assert all(row.outcome == "block" for row in report.rows)


def test_main_skill_id_filter_excludes_mismatched_records(tmp_path):
    records = [
        _record(skill_id="skill-a"),
        _record(skill_id="skill-b"),
        _record(skill_id="skill-a"),
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(
        since="1h", skill_id="skill-a", audit_path=log, now=_FIXED_NOW
    )
    assert report.total_matched == 2
    assert all(row.skill_id == "skill-a" for row in report.rows)


def test_main_rule_name_filter_excludes_mismatched_records(tmp_path):
    records = [
        _record(rule_name="rule-a"),
        _record(rule_name="rule-b"),
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(
        since="1h", rule_name="rule-a", audit_path=log, now=_FIXED_NOW
    )
    assert report.total_matched == 1
    assert report.rows[0].rule_name == "rule-a"


def test_main_event_filter_excludes_mismatched_records(tmp_path):
    """Pass-1 finding: pure-data API parity with iter_records.event_filter."""
    records = [
        {**_record(), "event": "PreToolUse:Read"},
        {**_record(), "event": "PreToolUse:Write"},
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(
        since="1h",
        event_filter="PreToolUse:Write",
        audit_path=log,
        now=_FIXED_NOW,
    )
    assert report.total_matched == 1
    assert report.rows[0].event == "PreToolUse:Write"


def test_main_combined_filters_intersect(tmp_path):
    records = [
        _record(outcome="block", skill_id="skill-a"),  # match
        _record(outcome="block", skill_id="skill-b"),  # outcome match, skill mismatch
        _record(outcome="pass", skill_id="skill-a"),  # skill match, outcome mismatch
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(
        since="1h",
        outcome="block",
        skill_id="skill-a",
        audit_path=log,
        now=_FIXED_NOW,
    )
    assert report.total_matched == 1


# --- since_ts windowing -------------------------------------------------


def test_main_since_window_excludes_records_older_than_cutoff(tmp_path):
    records = [
        _record(ts_offset=-60),  # inside 1h window
        _record(ts_offset=-7200),  # 2h ago — outside 1h window
    ]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(since="1h", audit_path=log, now=_FIXED_NOW)
    assert report.total_matched == 1


# --- limit + truncated semantics ---------------------------------------


def test_main_limit_caps_rows_and_sets_truncated(tmp_path):
    records = [_record() for _ in range(10)]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(since="1h", limit=3, audit_path=log, now=_FIXED_NOW)
    assert report.total_matched == 10
    assert len(report.rows) == 3
    assert report.truncated is True


def test_main_limit_exactly_matches_count_no_truncation(tmp_path):
    records = [_record() for _ in range(3)]
    log = _seed_log(tmp_path, records)
    report = audit_query_main(since="1h", limit=3, audit_path=log, now=_FIXED_NOW)
    assert report.total_matched == 3
    assert report.truncated is False


# --- Missing-audit-log + empty -----------------------------------------


def test_main_missing_audit_log_returns_empty_report(tmp_path):
    nonexistent = tmp_path / "missing.jsonl"
    report = audit_query_main(since="1h", audit_path=nonexistent, now=_FIXED_NOW)
    assert report.total_matched == 0
    assert report.rows == ()
    assert report.truncated is False


def test_main_empty_audit_log_returns_empty_report(tmp_path):
    log = _seed_log(tmp_path, [])
    report = audit_query_main(since="1h", audit_path=log, now=_FIXED_NOW)
    assert report.total_matched == 0


# --- Input validation ---------------------------------------------------


def test_main_invalid_duration_raises_valueerror(tmp_path):
    log = _seed_log(tmp_path, [])
    with pytest.raises(ValueError, match=r"does not match grammar"):
        audit_query_main(since="bogus", audit_path=log, now=_FIXED_NOW)


def test_main_unknown_outcome_raises_valueerror(tmp_path):
    log = _seed_log(tmp_path, [])
    with pytest.raises(ValueError, match="KNOWN_OUTCOMES"):
        audit_query_main(
            since="1h", outcome="blokc", audit_path=log, now=_FIXED_NOW
        )


def test_main_non_positive_limit_raises_valueerror(tmp_path):
    log = _seed_log(tmp_path, [])
    with pytest.raises(ValueError, match="limit"):
        audit_query_main(since="1h", limit=0, audit_path=log, now=_FIXED_NOW)


def test_main_naive_now_raises_valueerror(tmp_path):
    log = _seed_log(tmp_path, [])
    with pytest.raises(ValueError, match="timezone-aware"):
        audit_query_main(
            since="1h", audit_path=log, now=datetime(2026, 5, 24, 12, 0, 0)
        )


# --- Report shape -------------------------------------------------------


def test_main_returns_frozen_dataclasses(tmp_path):
    log = _seed_log(tmp_path, [_record()])
    report = audit_query_main(since="1h", audit_path=log, now=_FIXED_NOW)
    assert isinstance(report, AuditQueryReport)
    assert isinstance(report.rows[0], AuditQueryRow)
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.rows[0].ts = "mutated"  # type: ignore[misc]


def test_main_filters_field_records_active_filters(tmp_path):
    log = _seed_log(tmp_path, [_record(outcome="block", skill_id="skill-a")])
    report = audit_query_main(
        since="1h",
        outcome="block",
        skill_id="skill-a",
        audit_path=log,
        now=_FIXED_NOW,
    )
    assert dict(report.filters) == {
        "outcome": "block",
        "skill_id": "skill-a",
        "rule_name": None,
        "event_filter": None,
    }


# --- Realistic-fixture variant (TDD-3 — parsing domain) ----------------
#
# Catches what synthetic happy-path fixtures encode by definition:
#   - Unicode in `reason` and `skill_id` (e.g. non-ASCII rule names from
#     i18n'd skill metadata)
#   - Very long `reason` strings (some predicates emit multi-paragraph
#     diagnostics)
#   - Records with missing optional fields (P3-C04b v1 dict shape: not
#     every record carries every key — `rule_name: None` for runtime-
#     emitted records, missing `reason` field on early-stage failures)
#   - Pre-existing malformed lines in the log that `iter_records` already
#     warns-and-skips (we must not double-fail on them)


def test_main_realistic_fixture_handles_unicode_and_malformed_records(tmp_path):
    """TDD-3 parsing-domain realistic-fixture variant."""
    very_long_reason = "boundary scan failed: " + ("trace " * 200)
    records = [
        # Unicode in reason and skill_id
        _record(
            outcome="block",
            skill_id="技能-α",
            reason="日本語で書かれた理由 — 詳細はログを参照",
        ),
        # Very long reason
        _record(outcome="warn", reason=very_long_reason),
        # Nullable fields at the boundary
        _record(skill_id=None, rule_name=None, reason=""),
    ]
    log = _seed_log(tmp_path, records)

    # Append a malformed line that `iter_records` warns-and-skips.
    with log.open("a", encoding="utf-8") as fh:
        fh.write("this is not json\n")

    report = audit_query_main(since="1h", audit_path=log, now=_FIXED_NOW)
    # Three valid records survive; malformed line silently dropped.
    assert report.total_matched == 3

    # Unicode round-trips intact.
    unicode_row = next(r for r in report.rows if r.skill_id == "技能-α")
    assert "日本語" in unicode_row.reason

    # Very-long-reason row preserved verbatim (no truncation in projection).
    long_row = next(r for r in report.rows if "boundary scan failed" in r.reason)
    assert len(long_row.reason) > 1000

    # Nullable skill_id projected as None, not empty string.
    null_row = next(r for r in report.rows if r.skill_id is None)
    assert null_row.rule_name is None


def test_main_record_missing_keys_projects_to_safe_defaults(tmp_path):
    """v1 iter_records yields dict[str, Any] — projection must tolerate
    missing keys without crashing. Defends the P6-C07 pre-refactor window."""
    log = tmp_path / "hook-audit.jsonl"
    minimal_record = {
        "ts": _ts(-60),
        "outcome": "pass",
        # session_id, skill_id, rule_name, event, reason all absent
    }
    with log.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps(minimal_record) + "\n")

    report = audit_query_main(since="1h", audit_path=log, now=_FIXED_NOW)
    assert report.total_matched == 1
    row = report.rows[0]
    assert row.outcome == "pass"
    assert row.session_id == ""
    assert row.skill_id is None
    assert row.rule_name is None
    assert row.event == ""
    assert row.reason == ""
