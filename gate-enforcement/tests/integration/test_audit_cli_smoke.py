"""Hard Gate 8 acceptance smoke for `python -m gvm_hooks audit` — P6-C06-audit.

TDD-1 outside-in: this test is the FIRST deliverable. It transitions Red →
Green during P6-C06-audit. Red proves the `audit` subcommand doesn't exist
in `_HANDLERS`; Green proves the chunk delivers the GE-26 operator query
surface end-to-end (Slice A2).

Env-var plumbing: GVM_AUDIT_PATH, GVM_REGISTRY_PATH, GVM_CONFIG_PATH point
to the temp fixture so the subprocess reads from `tmp_path` rather than the
practitioner's real `~/.claude/gvm/`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _now_iso() -> str:
    """Wall-clock ISO-8601 UTC with ms precision, Z-suffixed — audit-record
    wire format. Records must fall inside the `--since` window relative to
    whatever wall clock the subprocess sees."""
    n = datetime.now(timezone.utc)
    return n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"


def _write_audit_log(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _write_registry(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema_version": 1,
        "skills": {},
        "sessions": {},
        "seen_outside_roots": [],
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


def _write_config(path: Path, enabled_roots: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    roots = ", ".join(f'"{r}"' for r in enabled_roots)
    path.write_text(
        f"schema_version = 1\nenabled_roots = [{roots}]\n", encoding="utf-8"
    )


def _record(
    *,
    outcome: str = "pass",
    skill_id: str | None = "skill-a",
    rule_name: str | None = "rule-a",
    ts: str | None = None,
    reason: str = "",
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


def _run_audit(
    tmp_path: Path,
    *cli_args: str,
    audit_records: list[dict] | None = None,
) -> subprocess.CompletedProcess:
    audit = tmp_path / "hook-audit.jsonl"
    registry = tmp_path / "registered-skills.json"
    config = tmp_path / "config.toml"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)

    if audit_records is not None:
        _write_audit_log(audit, audit_records)
    _write_registry(registry)
    _write_config(config, [skills_root.as_posix()])

    env = {
        **os.environ,
        "GVM_AUDIT_PATH": audit.as_posix(),
        "GVM_REGISTRY_PATH": registry.as_posix(),
        "GVM_CONFIG_PATH": config.as_posix(),
        "PYTHONPATH": SRC.as_posix(),
    }
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "audit", *cli_args],
        env=env,
        capture_output=True,
        timeout=30,
    )


# --- TC-GE-26-01 (Slice A2) — outcome+skill filter narrows the result ---


def test_audit_subcommand_outcome_and_skill_filter_TC_GE_26_01(tmp_path):
    """Acceptance: `gvm-hooks audit --since 1h --outcome block --skill skill-a --json`
    returns exactly the records matching both filters."""
    records = [
        _record(outcome="block", skill_id="skill-a", reason="rule-a blocked"),
        _record(outcome="pass", skill_id="skill-a"),
        _record(outcome="block", skill_id="skill-b", reason="other skill"),
    ]
    result = _run_audit(
        tmp_path,
        "--since=1h",
        "--outcome=block",
        "--skill=skill-a",
        "--json",
        audit_records=records,
    )

    assert result.returncode == 0, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )
    payload = json.loads(result.stdout.decode("utf-8"))
    assert payload["total_matched"] == 1
    assert len(payload["rows"]) == 1
    row = payload["rows"][0]
    assert row["outcome"] == "block"
    assert row["skill_id"] == "skill-a"
    assert row["reason"] == "rule-a blocked"


# --- Outcome-only filter — broader than the skill+outcome case ---


def test_audit_subcommand_outcome_only_filter(tmp_path):
    """`--outcome block` with no skill filter returns both block records."""
    records = [
        _record(outcome="block", skill_id="skill-a"),
        _record(outcome="pass", skill_id="skill-a"),
        _record(outcome="block", skill_id="skill-b"),
    ]
    result = _run_audit(
        tmp_path, "--since=1h", "--outcome=block", "--json", audit_records=records
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout.decode("utf-8"))
    assert payload["total_matched"] == 2
    skills = sorted(row["skill_id"] for row in payload["rows"])
    assert skills == ["skill-a", "skill-b"]


# --- No filters — returns all records inside the window ---


def test_audit_subcommand_no_filters_returns_all(tmp_path):
    records = [
        _record(outcome="block", skill_id="skill-a"),
        _record(outcome="pass", skill_id="skill-a"),
        _record(outcome="block", skill_id="skill-b"),
    ]
    result = _run_audit(tmp_path, "--since=1h", "--json", audit_records=records)

    assert result.returncode == 0
    payload = json.loads(result.stdout.decode("utf-8"))
    assert payload["total_matched"] == 3


# --- Missing audit log — empty report, exit 0 ---


def test_audit_subcommand_missing_audit_log_returns_empty(tmp_path):
    audit = tmp_path / "hook-audit.jsonl"
    registry = tmp_path / "registered-skills.json"
    config = tmp_path / "config.toml"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir()
    _write_registry(registry)
    _write_config(config, [skills_root.as_posix()])
    # Deliberately do NOT create the audit log file.

    env = {
        **os.environ,
        "GVM_AUDIT_PATH": audit.as_posix(),
        "GVM_REGISTRY_PATH": registry.as_posix(),
        "GVM_CONFIG_PATH": config.as_posix(),
        "PYTHONPATH": SRC.as_posix(),
    }
    result = subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "audit", "--since=1h", "--json"],
        env=env,
        capture_output=True,
        timeout=30,
    )

    assert result.returncode == 0, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )
    payload = json.loads(result.stdout.decode("utf-8"))
    assert payload["total_matched"] == 0
    assert payload["rows"] == []


# --- Invalid --since grammar — exit 2, friendly stderr ---


def test_audit_subcommand_invalid_duration_returns_exit_2(tmp_path):
    result = _run_audit(tmp_path, "--since=bogus", "--json", audit_records=[])
    assert result.returncode == 2
    assert b"duration" in result.stderr


# --- Invalid --outcome value — exit 2, friendly stderr ---


def test_audit_subcommand_unknown_outcome_returns_exit_2(tmp_path):
    result = _run_audit(
        tmp_path, "--since=1h", "--outcome=blokc", "--json", audit_records=[]
    )
    assert result.returncode == 2
    assert b"outcome" in result.stderr


# --- Human-readable output (no --json) — header + row lines ---


def test_audit_subcommand_human_output_shape(tmp_path):
    records = [_record(outcome="block", skill_id="skill-a", reason="boom")]
    result = _run_audit(
        tmp_path, "--since=1h", "--outcome=block", audit_records=records
    )
    assert result.returncode == 0
    assert b"gvm-hooks audit" in result.stdout
    assert b"skill-a" in result.stdout
    assert b"block" in result.stdout
    assert b"boom" in result.stdout
