"""Unit coverage for `observability.visibility.collect` — P10-C01 (Slice J).

Covers the pure-data contract from observability §5.5: filter to
warn/block/error, row cap with truncation flag, projection drops
prompt-bloat fields, fail-open on OSError / AuditLockError / ConfigError.

TDD-2 compliance: every test seeds a real `audit.jsonl` + `config.toml` on
`tmp_path`. The only mock-style construct (used in fail-open tests) is
monkeypatching `iter_records` to raise — that's mocking an internal
collaborator, which is exactly the wrapper-as-SUT exemption: the SUT IS
the boundary handler around `iter_records`, so the mock IS the boundary
the test must verify.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks.errors import AuditLockError
from gvm_hooks.observability.visibility import (
    VisibilityPayload,
    collect,
)


def _now_iso() -> str:
    n = datetime.now(timezone.utc)
    return n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"


def _record(
    *,
    outcome: str,
    skill_id: str | None = "skill-a",
    rule_name: str | None = "rule-a",
    reason: str = "",
    ts: str | None = None,
    session_id: str = "sess-1",
) -> dict:
    if ts is None:
        ts = _now_iso()
    return {
        "v": 1,
        "ts": ts,
        "monotonic_ns": 1_000_000_000,
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event": "PreToolUse:Bash",
        "outcome": outcome,
        "reason": reason,
        "context": {},
        "predicate_context": None,
        "latency_ms": 50,
        "runtime_version": "0.1.0",
        "failure_mode": "protocol-drift",
        "pass_kind": "active" if outcome == "pass" else None,
    }


def _seed_audit(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _seed_config(path: Path, *, lookback: str = "1h") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    skills_root = path.parent / "skills_root"
    skills_root.mkdir(exist_ok=True)
    path.write_text(
        "schema_version = 1\n"
        f'enabled_roots = ["{skills_root.as_posix()}"]\n'
        "[visibility]\n"
        f'lookback_duration = "{lookback}"\n',
        encoding="utf-8",
    )


# --- Empty-window behaviour --------------------------------------------------


def test_empty_window_returns_empty_payload(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [])
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert isinstance(payload, VisibilityPayload)
    assert payload.rows == ()
    assert payload.total_matched == 0
    assert payload.truncated is False
    assert payload.lookback_duration == "1h"


def test_missing_audit_file_returns_empty_payload(tmp_path: Path) -> None:
    """`iter_records` returns an empty iterator for a missing file —
    a normal "no records yet" condition, not a fault."""
    config = tmp_path / "config.toml"
    _seed_config(config)
    audit = tmp_path / "never-written.jsonl"  # never created

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.rows == ()
    assert payload.total_matched == 0


def test_missing_config_file_fails_open(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    audit = tmp_path / "audit.jsonl"
    _seed_audit(audit, [_record(outcome="warn")])
    config = tmp_path / "never-written.toml"  # never created

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.rows == ()
    assert payload.total_matched == 0
    assert "fail-open" in capsys.readouterr().err


# --- Outcome filtering ------------------------------------------------------


def test_outcome_filter_restricts_to_warn_block_error(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(
        audit,
        [
            _record(outcome="pass", reason="p"),
            _record(outcome="warn", reason="w"),
            _record(outcome="block", reason="b"),
            _record(outcome="error", reason="e"),
            _record(outcome="visibility-emitted", reason="ve"),  # not surfaced
            _record(outcome="visibility-empty", reason="vempty"),  # not surfaced
        ],
    )
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.total_matched == 3
    assert sorted(r.outcome for r in payload.rows) == ["block", "error", "warn"]


# --- Lookback window filter -------------------------------------------------


def test_lookback_filter_excludes_out_of_window_records(tmp_path: Path) -> None:
    """A `warn` record from 25 hours ago is outside the default 1h window."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"

    old_ts = "2020-01-01T00:00:00.000Z"  # far outside 1h
    _seed_audit(
        audit,
        [
            _record(outcome="warn", ts=old_ts, reason="ancient"),
            _record(outcome="warn", reason="recent"),
        ],
    )
    _seed_config(config, lookback="1h")

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.total_matched == 1
    assert payload.rows[0].reason == "recent"


# --- Row cap + truncation flag ----------------------------------------------


def test_truncation_caps_at_50_rows_and_sets_truncated_true(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn", reason=f"w-{i}") for i in range(60)])
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert len(payload.rows) == 50
    assert payload.total_matched == 60
    assert payload.truncated is True


def test_total_matched_counts_pre_cap(tmp_path: Path) -> None:
    """Records below the cap → total_matched == len(rows); truncated is False."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="block", reason=f"b-{i}") for i in range(5)])
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.total_matched == 5
    assert len(payload.rows) == 5
    assert payload.truncated is False


# --- Projection drops prompt-bloat fields -----------------------------------


def test_visibility_row_projection_drops_latency_runtime_version_context(
    tmp_path: Path,
) -> None:
    """§5.5 — VisibilityRow has exactly 6 fields; bloat fields absent."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn", reason="r")])
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    row = payload.rows[0]
    expected_fields = {"ts", "session_id", "skill_id", "rule_name", "outcome", "reason"}
    actual_fields = {f.name for f in row.__dataclass_fields__.values()}  # type: ignore[attr-defined]
    assert actual_fields == expected_fields


def test_visibility_row_is_frozen(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn")])
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    with pytest.raises((AttributeError, Exception)):
        payload.rows[0].outcome = "block"  # type: ignore[misc]


# --- Fail-open paths (ADR-RT-001) -------------------------------------------


def test_fail_open_on_oserror_returns_empty_payload(
    tmp_path: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn")])
    _seed_config(config)

    def _raise_os(*_args: Any, **_kw: Any):
        raise OSError("simulated disk failure")

    monkeypatch.setattr("gvm_hooks.observability.visibility.iter_records", _raise_os)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.rows == ()
    assert payload.total_matched == 0
    err = capsys.readouterr().err
    assert "fail-open" in err
    assert "audit" in err


def test_fail_open_on_audit_lock_error_returns_empty_payload(
    tmp_path: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn")])
    _seed_config(config)

    def _raise_lock(*_args: Any, **_kw: Any):
        raise AuditLockError("could not acquire shared lock")

    monkeypatch.setattr("gvm_hooks.observability.visibility.iter_records", _raise_lock)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.rows == ()
    assert "fail-open" in capsys.readouterr().err


def test_fail_open_on_naive_now_returns_empty_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """A naive (non-timezone-aware) now is treated as fail-open, not ValueError —
    the visibility hook MUST NOT propagate ValueError into Claude Code."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn")])
    _seed_config(config)

    payload = collect(
        now=datetime.now(),
        audit_path=audit,
        config_path=config,  # naive
    )

    assert payload.rows == ()
    assert "fail-open" in capsys.readouterr().err


def test_fail_open_when_config_carries_malformed_lookback_duration(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Malformed `lookback_duration` is rejected at config-load time
    (config.py::_validate_visibility enforces canonical grammar per
    cross-cutting §4.5). `collect` catches the ConfigError as part of its
    config-read fail-open boundary and returns an empty payload.

    Sister test on the config side (test_config.py) verifies the ConfigError
    is actually raised; this test verifies `collect`'s boundary handles it."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    _seed_audit(audit, [_record(outcome="warn")])
    config.parent.mkdir(parents=True, exist_ok=True)
    skills_root = config.parent / "skills_root_bad"
    skills_root.mkdir(exist_ok=True)
    config.write_text(
        "schema_version = 1\n"
        f'enabled_roots = ["{skills_root.as_posix()}"]\n'
        "[visibility]\n"
        'lookback_duration = "five-minutes"\n',  # not <int>(s|m|h|d)
        encoding="utf-8",
    )

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.rows == ()
    err = capsys.readouterr().err
    assert "fail-open" in err
    assert "config" in err


# --- Default lookback when [visibility] absent -------------------------------


def test_default_lookback_when_visibility_table_absent(tmp_path: Path) -> None:
    """Absent [visibility] → defaults to "1h"."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    config.write_text(
        "schema_version = 1\n"
        f'enabled_roots = ["{skills_root.as_posix()}"]\n',  # no [visibility]
        encoding="utf-8",
    )
    _seed_audit(audit, [_record(outcome="warn")])

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.lookback_duration == "1h"
    assert payload.total_matched == 1


# --- TDD-3 realistic-fixture variant (parsing-domain) -----------------------


def test_collect_with_realistic_fixture_handles_empty_reason_long_strings_and_none_ids(
    tmp_path: Path,
) -> None:
    """Realistic-fixture (parsing domain): records with `reason=""`, very long
    `reason` strings, `skill_id=None`, `rule_name=None` must project cleanly.
    Real audit logs in the wild contain all of these shapes (pre-stage-1
    records have `<unknown-pre-stage-1>` IDs; warn-with-no-reason is common
    for pass-through outcomes that escalated; long reasons appear when
    predicates concatenate context). Bach & Bolton: synthetic happy-path
    fixtures encode the engineer's mental model — these shapes test what the
    mental model misses."""
    audit = tmp_path / "audit.jsonl"
    config = tmp_path / "config.toml"
    long_reason = "x" * 8000  # 8 KB reason
    _seed_audit(
        audit,
        [
            _record(outcome="warn", reason=""),
            _record(outcome="block", reason=long_reason),
            _record(outcome="error", skill_id=None, rule_name=None, reason="rt"),
            _record(
                outcome="warn",
                skill_id="<unknown-pre-stage-1>",
                rule_name=None,
                reason="parse failure",
            ),
        ],
    )
    _seed_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.total_matched == 4
    assert len(payload.rows) == 4

    by_reason = {row.reason: row for row in payload.rows}
    assert by_reason[""].outcome == "warn"
    assert by_reason[long_reason].outcome == "block"
    assert len(by_reason[long_reason].reason) == 8000

    rt = by_reason["rt"]
    assert rt.skill_id is None
    assert rt.rule_name is None

    parse_fail = by_reason["parse failure"]
    assert parse_fail.skill_id == "<unknown-pre-stage-1>"
    assert parse_fail.rule_name is None
