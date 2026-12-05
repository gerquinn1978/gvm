"""Unit tests for `gvm_hooks.cli.fire.main` — P3-C07.

Drives `fire.main` directly (not via subprocess) for fast feedback. The
integration-level subprocess-driven acceptance test lives in
`tests/integration/test_fire_mvp1.py` (TC-GE-DOG-01); these tests
exercise the same paths cheaply for the convergence loop.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks.audit.outcomes import AUDIT_RECORD_FIELDS
from gvm_hooks.cli.fire import main as fire_main


_PRE_TOOL_USE_READ_PAYLOAD: dict[str, Any] = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "/tmp/dogfood.txt"},
    "session_id": "unit-test-session",
    "timestamp": "2026-05-15T10:00:00Z",
}


def _read_records(audit_path: Path) -> list[dict[str, Any]]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def test_main_happy_path_writes_registered_no_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))

    rc = fire_main(json.dumps(_PRE_TOOL_USE_READ_PAYLOAD).encode("utf-8"))

    assert rc == 0
    records = _read_records(audit_path)
    assert len(records) == 1
    record = records[0]
    assert set(record.keys()) == AUDIT_RECORD_FIELDS
    assert record["outcome"] == "registered-no-match"
    assert record["event"] == "PreToolUse:Read"
    assert record["session_id"] == "unit-test-session"
    assert record["rule_name"] is None
    assert record["latency_ms"] is not None
    assert record["latency_ms"] >= 0


def test_main_unsupported_event_records_error_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))
    payload = dict(_PRE_TOOL_USE_READ_PAYLOAD, hook_event_name="SessionStart")

    rc = fire_main(json.dumps(payload).encode("utf-8"))

    assert rc == 0
    records = _read_records(audit_path)
    assert len(records) == 1
    assert records[0]["outcome"] == "error"
    assert "unsupported event kind" in records[0]["reason"].lower()


def test_main_malformed_json_records_error_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))

    rc = fire_main(b"{not valid json")

    assert rc == 0
    records = _read_records(audit_path)
    assert len(records) == 1
    assert records[0]["outcome"] == "error"


def test_main_swallows_audit_writer_value_error_returns_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The observability-only path MUST NOT propagate audit-writer
    failures to Claude Code. A simulated writer ValueError stays
    contained; exit code remains 0."""
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))

    from gvm_hooks.audit import writer as _writer

    def _boom(record: object, *, audit_path: Path) -> None:
        raise ValueError("simulated record-shape failure")

    monkeypatch.setattr(_writer, "append", _boom)

    rc = fire_main(json.dumps(_PRE_TOOL_USE_READ_PAYLOAD).encode("utf-8"))

    assert rc == 0
    # No record on disk (the simulated writer raised); the point is
    # that fire still returned 0 rather than breaking Claude Code.
    assert not audit_path.exists()


def test_main_propagates_programmer_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-audit-related exceptions (programmer errors like
    AttributeError) MUST propagate so they surface in development. The
    swallow-list is deliberately narrow."""
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))

    from gvm_hooks.audit import writer as _writer

    def _explode(record: object, *, audit_path: Path) -> None:
        raise AttributeError("simulated programmer error")

    monkeypatch.setattr(_writer, "append", _explode)

    with pytest.raises(AttributeError):
        fire_main(json.dumps(_PRE_TOOL_USE_READ_PAYLOAD).encode("utf-8"))
