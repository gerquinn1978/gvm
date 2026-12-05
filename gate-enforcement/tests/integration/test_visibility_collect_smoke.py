"""Hard Gate 8 acceptance smoke for `visibility.collect` — P10-C01 (Slice J).

TDD-1 outside-in: this test is the FIRST deliverable for P10-C01. It transitions
Red → Green during the chunk. Red proves `gvm_hooks.observability.visibility`
does not yet exist; Green proves the pure-data entry projects warn/block/error
records into a `VisibilityPayload` per observability ADR-OB-006 / §5.5.

The hook's downstream — CLI emit, host-adapter UserPromptSubmit wiring, audit
writes — ships in later chunks (P10-C03 for the CLI, P10-C02 for the manifest
guard). This smoke covers ONLY the pure-data collect contract end-to-end against
a real seeded audit.jsonl + config.toml.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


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
) -> dict:
    if ts is None:
        ts = _now_iso()
    return {
        "v": 1,
        "ts": ts,
        "monotonic_ns": 1_000_000_000,
        "session_id": "sess-1",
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


def _write_audit_log(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _write_config(path: Path, *, lookback: str = "1h") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    skills_root = path.parent / "skills_root"
    skills_root.mkdir(exist_ok=True)
    path.write_text(
        "schema_version = 1\n"
        f'enabled_roots = ["{skills_root.as_posix()}"]\n'
        "\n"
        "[visibility]\n"
        f'lookback_duration = "{lookback}"\n'
        "surface_ready = false\n",
        encoding="utf-8",
    )


def test_collect_projects_warn_block_excludes_pass(tmp_path: Path) -> None:
    """End-to-end: seeded log with warn + pass + block + error yields warn + block + error rows."""
    from gvm_hooks.observability.visibility import collect

    audit = tmp_path / "hook-audit.jsonl"
    config = tmp_path / "config.toml"

    records = [
        _record(outcome="pass", reason="happy path"),
        _record(outcome="warn", reason="rule-1 fired warn"),
        _record(outcome="block", reason="rule-2 fired block"),
        _record(outcome="error", reason="protocol-drift"),
    ]
    _write_audit_log(audit, records)
    _write_config(config, lookback="1h")

    now = datetime.now(timezone.utc)
    payload = collect(now=now, audit_path=audit, config_path=config)

    assert payload.lookback_duration == "1h"
    assert payload.truncated is False
    assert payload.total_matched == 3
    assert len(payload.rows) == 3

    outcomes = sorted(row.outcome for row in payload.rows)
    assert outcomes == ["block", "error", "warn"]

    # Projection drops fields that bloat the prompt — VisibilityRow has only the
    # fields the LLM actor needs to act on (§5.5).
    for row in payload.rows:
        assert hasattr(row, "ts")
        assert hasattr(row, "session_id")
        assert hasattr(row, "skill_id")
        assert hasattr(row, "rule_name")
        assert hasattr(row, "outcome")
        assert hasattr(row, "reason")
        # These MUST be absent — the projection drops them.
        assert not hasattr(row, "latency_ms")
        assert not hasattr(row, "runtime_version")
        assert not hasattr(row, "context")
        assert not hasattr(row, "predicate_context")
        assert not hasattr(row, "monotonic_ns")


def test_collect_truncates_beyond_cap(tmp_path: Path) -> None:
    """60 records → 50 rows + truncated=True + total_matched=60."""
    from gvm_hooks.observability.visibility import collect

    audit = tmp_path / "hook-audit.jsonl"
    config = tmp_path / "config.toml"

    records = [_record(outcome="warn", reason=f"warn-{i}") for i in range(60)]
    _write_audit_log(audit, records)
    _write_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.total_matched == 60
    assert len(payload.rows) == 50
    assert payload.truncated is True


def test_collect_empty_window_returns_empty_payload(tmp_path: Path) -> None:
    """Empty audit log → empty payload; signals the CLI hook to emit nothing."""
    from gvm_hooks.observability.visibility import collect

    audit = tmp_path / "hook-audit.jsonl"
    config = tmp_path / "config.toml"

    _write_audit_log(audit, [])
    _write_config(config)

    payload = collect(
        now=datetime.now(timezone.utc), audit_path=audit, config_path=config
    )

    assert payload.rows == ()
    assert payload.total_matched == 0
    assert payload.truncated is False
    assert payload.lookback_duration == "1h"
