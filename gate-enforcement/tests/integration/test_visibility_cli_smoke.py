"""Hard Gate 8 acceptance smoke for `python -m gvm_hooks visibility` — P10-C03.

TDD-1 outside-in: this test is the FIRST deliverable of P10-C03. It
transitions Red → Green during the chunk. Red proves the `visibility`
subcommand is not in `_HANDLERS` and `write_config_keys` does not exist;
Green proves the chunk delivers the Slice J operator and host surfaces
end-to-end (GE-33 + GE-34 closure).

Two acceptance scenarios, both subprocess-driven:

1. `visibility confirm-ready` flips `[visibility].surface_ready=true` in
   the config file. Re-run is idempotent and returns exit 3 (per
   observability §5.5 R11 SP-R11-B4 fix — distinct from argparse exit 2).
2. `visibility emit` with a recent `warn` audit record produces the
   documented Claude Code `UserPromptSubmit` hook output envelope on
   stdout AND appends one audit record with `outcome=visibility-emitted`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"


def _now_iso() -> str:
    n = datetime.now(timezone.utc)
    return n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"


def _record(
    *,
    outcome: str = "warn",
    skill_id: str | None = "skill-a",
    rule_name: str | None = "disposition-write-requires-auq-after-finding",
    ts: str | None = None,
    reason: str = "triage bypass: disposition write at session record index 131",
    session_id: str = "978f0ed6",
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
        "event": "PreToolUse:Read",
        "outcome": outcome,
        "reason": reason,
        "context": {},
        "predicate_context": None,
        "latency_ms": 50,
        "runtime_version": "0.1.0",
        "failure_mode": "schema-discipline",
        "pass_kind": None,
    }


def _write_audit_log(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _write_config(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _env_for(tmp_path: Path, config: Path, audit: Path) -> dict[str, str]:
    return {
        **os.environ,
        "GVM_CONFIG_PATH": config.as_posix(),
        "GVM_AUDIT_PATH": audit.as_posix(),
        "GVM_REGISTRY_PATH": (tmp_path / "registered-skills.json").as_posix(),
        "PYTHONPATH": SRC.as_posix(),
    }


def _run(env: dict[str, str], *args: str, stdin: bytes | None = None
         ) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "visibility", *args],
        env=env,
        input=stdin,
        capture_output=True,
        timeout=30,
    )


# --- TC-GE-34-* — confirm-ready writes the flag ----------------------------


def test_confirm_ready_writes_surface_ready_true_TC_GE_34(tmp_path):
    """Acceptance: `visibility confirm-ready` sets `[visibility].surface_ready=true`."""
    config = tmp_path / "config.toml"
    audit = tmp_path / "hook-audit.jsonl"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    _write_config(
        config,
        f'schema_version = 1\nenabled_roots = ["{skills_root.as_posix()}"]\n',
    )
    env = _env_for(tmp_path, config, audit)

    result = _run(env, "confirm-ready")
    assert result.returncode == 0, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )

    doc = tomllib.loads(config.read_text(encoding="utf-8"))
    assert doc.get("visibility", {}).get("surface_ready") is True
    # Other top-level keys preserved.
    assert doc.get("schema_version") == 1
    assert len(doc.get("enabled_roots", [])) == 1


def test_confirm_ready_idempotent_returns_exit_3(tmp_path):
    """Re-run when already-true returns exit 3 (R11 SP-R11-B4 — distinct from
    argparse exit 2 so idempotent setup scripts can tell the difference)."""
    config = tmp_path / "config.toml"
    audit = tmp_path / "hook-audit.jsonl"
    _write_config(
        config,
        "schema_version = 1\n[visibility]\nsurface_ready = true\n",
    )
    env = _env_for(tmp_path, config, audit)

    result = _run(env, "confirm-ready")
    assert result.returncode == 3, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )
    assert b"already" in result.stderr.lower()


# --- TC-GE-33-01 — emit produces the documented hook envelope --------------


def test_visibility_emit_envelope_with_recent_warn_record_TC_GE_33_01(tmp_path):
    """Acceptance: `visibility emit` with one recent `warn` record produces the
    Claude Code `UserPromptSubmit` hook output envelope on stdout AND appends
    one audit record with `outcome=visibility-emitted`."""
    config = tmp_path / "config.toml"
    audit = tmp_path / "hook-audit.jsonl"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    _write_config(
        config,
        f'schema_version = 1\nenabled_roots = ["{skills_root.as_posix()}"]\n',
    )
    _write_audit_log(audit, [_record(outcome="warn", session_id="978f0ed6")])
    env = _env_for(tmp_path, config, audit)

    stdin = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-sess-1"}
    ).encode("utf-8")
    result = _run(env, "emit", stdin=stdin)

    assert result.returncode == 0, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )

    envelope = json.loads(result.stdout.decode("utf-8"))
    assert envelope["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    additional = envelope["hookSpecificOutput"]["additionalContext"]
    assert additional.startswith("<gvm-hooks-visibility>")
    assert additional.endswith("</gvm-hooks-visibility>")
    # Per TC-GE-33-01: the projected row carries identifying fields.
    assert "disposition-write-requires-auq-after-finding" in additional
    assert "warn" in additional
    assert "978f0ed6" in additional

    # ADR-RT-011 invariant exception: every UserPromptSubmit fire writes
    # ONE audit record.
    lines = [
        json.loads(ln)
        for ln in audit.read_text(encoding="utf-8").splitlines()
        if ln
    ]
    visibility_records = [r for r in lines if r["outcome"] == "visibility-emitted"]
    assert len(visibility_records) == 1


# --- TC-GE-33-02 — empty window produces no envelope -----------------------


def test_visibility_emit_empty_window_no_envelope_TC_GE_33_02(tmp_path):
    """Acceptance: empty in-window match set → exit 0 with NO stdout AND audit
    record with `outcome=visibility-empty` (one record per fire)."""
    config = tmp_path / "config.toml"
    audit = tmp_path / "hook-audit.jsonl"
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    _write_config(
        config,
        f'schema_version = 1\nenabled_roots = ["{skills_root.as_posix()}"]\n',
    )
    # Only pass records — filtered out by visibility.collect.
    _write_audit_log(audit, [_record(outcome="pass")])
    env = _env_for(tmp_path, config, audit)

    stdin = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-sess-1"}
    ).encode("utf-8")
    result = _run(env, "emit", stdin=stdin)

    assert result.returncode == 0, (
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )
    # No signal → no noise.
    assert result.stdout == b""

    lines = [
        json.loads(ln)
        for ln in audit.read_text(encoding="utf-8").splitlines()
        if ln
    ]
    empty_records = [r for r in lines if r["outcome"] == "visibility-empty"]
    assert len(empty_records) == 1
