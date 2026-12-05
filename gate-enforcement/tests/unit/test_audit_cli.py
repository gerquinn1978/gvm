"""Unit tests for `observability.cli.audit_handler` — P6-C06-audit.

Covers argparse parsing, friendly-error paths, JSON/human formatting, and
exit-code contract. Acceptance smoke (subprocess invocation) lives in
`tests/integration/test_audit_cli_smoke.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

from gvm_hooks.observability.cli import audit_handler


def _seed_log(tmp_path: Path, records: list[dict]) -> Path:
    path = tmp_path / "hook-audit.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
    return path


def _record(outcome: str = "pass") -> dict:
    return {
        "v": 1,
        "ts": "2026-05-24T11:59:00.000Z",
        "monotonic_ns": 1_000_000_000,
        "session_id": "sess-1",
        "skill_id": "skill-a",
        "rule_name": "rule-a",
        "event": "PreToolUse:Read",
        "outcome": outcome,
        "reason": "test",
        "context": {},
        "predicate_context": None,
        "latency_ms": 50,
        "runtime_version": "0.1.0",
        "failure_mode": "protocol-drift",
        "pass_kind": "active" if outcome == "pass" else None,
    }


def test_audit_handler_unknown_outcome_returns_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GVM_AUDIT_PATH", str(_seed_log(tmp_path, [])))
    code = audit_handler(["--outcome", "blokc"])
    captured = capsys.readouterr()
    assert code == 2
    assert "outcome" in captured.err
    assert "blokc" in captured.err


def test_audit_handler_invalid_duration_returns_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GVM_AUDIT_PATH", str(_seed_log(tmp_path, [])))
    code = audit_handler(["--since", "bogus"])
    captured = capsys.readouterr()
    assert code == 2
    assert "duration" in captured.err


def test_audit_handler_non_positive_limit_returns_exit_2(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("GVM_AUDIT_PATH", str(_seed_log(tmp_path, [])))
    code = audit_handler(["--limit", "0"])
    captured = capsys.readouterr()
    assert code == 2
    assert "limit" in captured.err


def test_audit_handler_help_returns_exit_0(monkeypatch, capsys):
    """argparse --help raises SystemExit(0); handler must return 0."""
    code = audit_handler(["--help"])
    assert code == 0


def test_audit_handler_argparse_error_returns_exit_2(monkeypatch, capsys):
    """Unknown flag must produce exit 2 (argparse usage error)."""
    code = audit_handler(["--bogus-flag"])
    assert code == 2


def test_audit_handler_json_output_shape(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(
        "GVM_AUDIT_PATH", str(_seed_log(tmp_path, [_record(outcome="block")]))
    )
    # Use a since window large enough to capture the fixed-timestamp record
    # regardless of when this test runs.
    code = audit_handler(["--since", "365d", "--json"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert "since" in payload
    assert "filters" in payload
    assert "rows" in payload
    assert "total_matched" in payload
    assert "truncated" in payload
    assert payload["total_matched"] == 1
    assert payload["rows"][0]["outcome"] == "block"


def test_audit_handler_human_output_includes_header_and_rows(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv(
        "GVM_AUDIT_PATH",
        str(_seed_log(tmp_path, [_record(outcome="block")])),
    )
    code = audit_handler(["--since", "365d", "--outcome", "block"])
    captured = capsys.readouterr()
    assert code == 0
    assert "gvm-hooks audit" in captured.out
    assert "outcome=block" in captured.out
    assert "block" in captured.out
    assert "skill-a/rule-a" in captured.out


def test_audit_handler_truncation_surfaces_in_human_output(
    tmp_path, monkeypatch, capsys
):
    records = [_record() for _ in range(5)]
    monkeypatch.setenv("GVM_AUDIT_PATH", str(_seed_log(tmp_path, records)))
    code = audit_handler(["--since", "365d", "--limit", "2"])
    captured = capsys.readouterr()
    assert code == 0
    assert "truncated" in captured.out


def test_audit_handler_no_active_filters_shows_none_in_header(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("GVM_AUDIT_PATH", str(_seed_log(tmp_path, [_record()])))
    code = audit_handler(["--since", "365d"])
    captured = capsys.readouterr()
    assert code == 0
    assert "filters: (none)" in captured.out


def test_audit_handler_missing_audit_log_succeeds_with_zero_rows(
    tmp_path, monkeypatch, capsys
):
    nonexistent = tmp_path / "missing.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(nonexistent))
    code = audit_handler(["--since", "1h", "--json"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["total_matched"] == 0
    assert payload["rows"] == []
