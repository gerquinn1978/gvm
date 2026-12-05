"""Hard Gate 8 acceptance smoke for `python -m gvm_hooks status` — P6-C06-min.

TDD-1 outside-in: this test is the FIRST deliverable. It transitions Red →
Green during the chunk. Red proves the user-facing surface doesn't yet exist;
Green proves the chunk delivered the GE-N11 contract end-to-end.

Env-var plumbing: the test sets `GVM_AUDIT_PATH`, `GVM_REGISTRY_PATH`,
`GVM_CONFIG_PATH` so the subprocess reads from the test fixture rather than
the practitioner's real `~/.claude/gvm/` directory. The handler MUST honour
these env vars (delegating to `_paths.default_*()` which already does).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _now_iso() -> str:
    """Wall-clock ISO-8601 UTC with ms precision, Z-suffixed — matches the
    audit-record wire format. Used so smoke records fall inside `--since` windows
    relative to whatever wall clock the subprocess sees."""
    n = datetime.now(timezone.utc)
    return n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"


def _write_audit_log(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _write_registry(path: Path, skills: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema_version": 1,
        "skills": skills,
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
    ts: str | None = None,
    reason: str = "",
    skill_id: str | None = "skill-a",
) -> dict:
    if ts is None:
        ts = _now_iso()
    return {
        "v": 1,
        "ts": ts,
        "monotonic_ns": 1_000_000_000,
        "session_id": "sess-1",
        "skill_id": skill_id,
        "rule_name": "rule-a",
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


def _run_status(
    tmp_path: Path,
    *cli_args: str,
    audit_records: list[dict] | None = None,
    skills: dict | None = None,
    enabled_roots: list[str] | None = None,
) -> subprocess.CompletedProcess:
    audit = tmp_path / "hook-audit.jsonl"
    registry = tmp_path / "registered-skills.json"
    config = tmp_path / "config.toml"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)

    if audit_records is not None:
        _write_audit_log(audit, audit_records)
    _write_registry(registry, skills or {})
    _write_config(config, enabled_roots or [skills_root.as_posix()])

    env = {
        **os.environ,
        "GVM_AUDIT_PATH": audit.as_posix(),
        "GVM_REGISTRY_PATH": registry.as_posix(),
        "GVM_CONFIG_PATH": config.as_posix(),
        "PYTHONPATH": SRC.as_posix(),
    }
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "status", *cli_args],
        env=env,
        capture_output=True,
        timeout=30,
    )


# --- TC-GE-N11-01 — error outcome → exit 1, reason surfaced -------------


def test_status_subcommand_end_to_end_TC_GE_N11_01(tmp_path):
    """Acceptance test: error in window → exit 1, error count + reason in stdout."""
    records = [_record(outcome="pass") for _ in range(5)] + [
        _record(outcome="error", reason="manifest corrupt at line 7"),
    ]
    result = _run_status(
        tmp_path, "--since=1h", "--exit-on-error", audit_records=records
    )

    assert result.returncode == 1, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )
    assert b"error" in result.stdout
    # TC-GE-N11-01: stdout MUST contain the offending record's reason field.
    assert b"manifest corrupt at line 7" in result.stdout
    # Pass count visible.
    assert b"pass" in result.stdout


# --- TC-GE-N11-02 — BLOCKED skill → exit 1, id + path surfaced ----------


def test_status_subcommand_blocked_skill_TC_GE_N11_02(tmp_path):
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    blocked_folder = skills_root / "blocked-skill"
    blocked_folder.mkdir()
    # No SKILL.rules.toml, no SKILL.no-rules — BLOCKED state.
    manifest_path = blocked_folder / "SKILL.rules.toml"
    skills = {
        "blocked-skill": {
            "manifest_path": manifest_path.as_posix(),
            "last_seen_hash": "f00d" * 16,
            "first_registered_ts": "2026-05-01T00:00:00.000Z",
            "last_seen_ts": "2026-05-14T12:00:00.000Z",
        }
    }
    result = _run_status(
        tmp_path,
        "--since=24h",
        "--exit-on-error",
        audit_records=[_record(outcome="pass")],
        skills=skills,
    )

    assert result.returncode == 1
    assert b"blocked-skill" in result.stdout
    assert blocked_folder.as_posix().encode() in result.stdout


# --- TC-GE-N11-03 — clean state → exit 0, no BLOCKED marker -------------


def test_status_subcommand_clean_exits_zero_TC_GE_N11_03(tmp_path):
    result = _run_status(
        tmp_path,
        "--since=24h",
        "--exit-on-error",
        audit_records=[_record(outcome="pass"), _record(outcome="registered-no-match")],
        skills={},
    )

    assert result.returncode == 0, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )
    # TC-GE-N11-03 verbatim: stdout MUST NOT contain BLOCKED. No zero-count
    # form, no section header — the BLOCKED section is suppressed entirely
    # when clean. Asserting on the literal "BLOCKED" substring catches any
    # future regression that re-introduces a zero-count line.
    assert b"BLOCKED" not in result.stdout
    # Totals shown.
    assert b"pass" in result.stdout


# --- TC-GE-N11-04 — missing enabled_roots → exit 1, broken path surfaced


def test_status_subcommand_missing_enabled_root_TC_GE_N11_04(tmp_path):
    missing_root = tmp_path / "vanished"  # never created
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    result = _run_status(
        tmp_path,
        "--since=24h",
        "--exit-on-error",
        audit_records=[_record(outcome="pass")],
        enabled_roots=[skills_root.as_posix(), missing_root.as_posix()],
    )

    assert result.returncode == 1
    assert missing_root.as_posix().encode() in result.stdout


# --- --json mode ---------------------------------------------------------


def test_status_subcommand_json_output_shape(tmp_path):
    """--json emits valid JSON matching observability §5.3."""
    result = _run_status(
        tmp_path,
        "--since=24h",
        "--json",
        audit_records=[_record(outcome="pass"), _record(outcome="error", reason="x")],
        skills={},
    )

    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    doc = json.loads(result.stdout)
    assert doc["since"] == "24h"
    assert isinstance(doc["totals"], dict)
    assert doc["totals"]["pass"] == 1
    assert doc["totals"]["error"] == 1
    assert doc["blocked_skills"] == []
    assert doc["enabled_roots_missing"] == []
    assert doc["hash_drift_skills"] == []
    assert doc["exit_code"] == 0


# --- Bad-input handling --------------------------------------------------


def test_status_subcommand_bad_duration(tmp_path):
    result = _run_status(
        tmp_path,
        "--since=garbage",
        audit_records=[_record(outcome="pass")],
    )
    assert result.returncode == 2
    assert b"duration" in result.stderr


def test_status_subcommand_unknown_flag(tmp_path):
    result = _run_status(
        tmp_path,
        "--bogus",
        audit_records=[_record(outcome="pass")],
    )
    assert result.returncode == 2
    # argparse must surface a usage banner on stderr; silent exit 2
    # would leave practitioners staring at a blank prompt.
    assert b"usage" in result.stderr.lower() or b"unrecognized" in result.stderr.lower()
