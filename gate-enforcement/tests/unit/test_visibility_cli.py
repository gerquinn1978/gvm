"""Unit tests for `gvm_hooks.observability.cli.visibility_handler` — P10-C03.

Synthetic happy-path coverage of both sub-subcommands. Realistic-fixture
variants (parsing domain — TDD-3 §6.5 mandate) live in the sibling
`test_visibility_cli_realistic_fixtures.py` file as a separate deliverable.
"""

from __future__ import annotations

import io
import json
import sys
import tomllib
from pathlib import Path

import pytest

from gvm_hooks.observability.cli import visibility_handler


def _seed_config(tmp_path: Path, *, body: str | None = None) -> Path:
    cfg = tmp_path / "config.toml"
    if body is None:
        skills_root = tmp_path / "skills_root"
        skills_root.mkdir(exist_ok=True)
        body = (
            f'schema_version = 1\n'
            f'enabled_roots = ["{skills_root.as_posix()}"]\n'
        )
    cfg.write_text(body, encoding="utf-8")
    return cfg


def _seed_audit_log(tmp_path: Path, records: list[dict]) -> Path:
    audit = tmp_path / "hook-audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    with audit.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
    return audit


def _record(**overrides) -> dict:
    from datetime import datetime, timezone

    n = datetime.now(timezone.utc)
    ts = n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"
    base = {
        "v": 1,
        "ts": ts,
        "monotonic_ns": 1_000_000_000,
        "session_id": "sess-1",
        "skill_id": "skill-a",
        "rule_name": "rule-a",
        "event": "PreToolUse:Read",
        "outcome": "warn",
        "reason": "synthetic",
        "context": {},
        "predicate_context": None,
        "latency_ms": 50,
        "runtime_version": "0.1.0",
        "failure_mode": "schema-discipline",
        "pass_kind": None,
    }
    base.update(overrides)
    return base


@pytest.fixture
def env_paths(tmp_path, monkeypatch):
    """Override GVM_* env vars + redirect stdin/stdout/stderr to BytesIO/StringIO."""
    cfg = _seed_config(tmp_path)
    audit = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_CONFIG_PATH", cfg.as_posix())
    monkeypatch.setenv("GVM_AUDIT_PATH", audit.as_posix())
    monkeypatch.setenv(
        "GVM_REGISTRY_PATH", (tmp_path / "registered-skills.json").as_posix()
    )
    return {"config": cfg, "audit": audit, "tmp": tmp_path}


# --- visibility_handler dispatch -----------------------------------------


def test_handler_no_action_returns_2(env_paths, capsys):
    rc = visibility_handler([])
    assert rc == 2
    captured = capsys.readouterr()
    assert "usage" in captured.err.lower()


def test_handler_unknown_action_returns_2(env_paths, capsys):
    rc = visibility_handler(["bogus"])
    assert rc == 2
    captured = capsys.readouterr()
    assert "unknown" in captured.err.lower()


# --- confirm-ready -------------------------------------------------------


def test_confirm_ready_writes_flag_and_returns_0(env_paths):
    cfg = env_paths["config"]
    rc = visibility_handler(["confirm-ready"])
    assert rc == 0
    doc = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert doc["visibility"]["surface_ready"] is True


def test_confirm_ready_already_true_returns_3(env_paths, capsys):
    cfg = env_paths["config"]
    cfg.write_text(
        "schema_version = 1\n[visibility]\nsurface_ready = true\n",
        encoding="utf-8",
    )
    rc = visibility_handler(["confirm-ready"])
    assert rc == 3
    assert "already" in capsys.readouterr().err.lower()


def test_confirm_ready_rejects_extra_args_returns_2(env_paths, capsys):
    rc = visibility_handler(["confirm-ready", "--surprise"])
    assert rc == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_confirm_ready_malformed_config_returns_1(env_paths, capsys):
    env_paths["config"].write_text(
        "this is not [valid toml\n", encoding="utf-8"
    )
    rc = visibility_handler(["confirm-ready"])
    assert rc == 1
    assert "cannot parse" in capsys.readouterr().err.lower()


def test_confirm_ready_creates_config_when_absent(env_paths):
    env_paths["config"].unlink()
    rc = visibility_handler(["confirm-ready"])
    assert rc == 0
    doc = tomllib.loads(env_paths["config"].read_text(encoding="utf-8"))
    assert doc["visibility"]["surface_ready"] is True


# --- emit ----------------------------------------------------------------


def test_emit_rejects_extra_args_returns_2(env_paths, capsys):
    rc = visibility_handler(["emit", "--surprise"])
    assert rc == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_emit_with_warn_record_writes_envelope_and_audit(env_paths, monkeypatch, capsys):
    _seed_audit_log(env_paths["tmp"], [_record(outcome="warn")])
    payload = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-1"}
    )
    monkeypatch.setattr(
        sys, "stdin", _StdinBytes(payload.encode("utf-8"))
    )

    rc = visibility_handler(["emit"])
    assert rc == 0

    out = capsys.readouterr().out
    envelope = json.loads(out)
    assert envelope["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    body = envelope["hookSpecificOutput"]["additionalContext"]
    assert body.startswith("<gvm-hooks-visibility>")
    assert body.endswith("</gvm-hooks-visibility>")

    # ADR-RT-011 invariant: exactly one audit record per fire.
    lines = [
        json.loads(ln)
        for ln in env_paths["audit"].read_text(encoding="utf-8").splitlines()
        if ln
    ]
    emitted = [r for r in lines if r["outcome"] == "visibility-emitted"]
    assert len(emitted) == 1
    assert emitted[0]["event"] == "UserPromptSubmit"
    assert emitted[0]["session_id"] == "host-1"
    assert emitted[0]["rule_name"] is None


def test_emit_empty_window_writes_visibility_empty_record(env_paths, monkeypatch, capsys):
    # Only pass records — filtered out.
    _seed_audit_log(env_paths["tmp"], [_record(outcome="pass")])
    payload = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-2"}
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(payload.encode("utf-8")))

    rc = visibility_handler(["emit"])
    assert rc == 0
    assert capsys.readouterr().out == ""

    lines = [
        json.loads(ln)
        for ln in env_paths["audit"].read_text(encoding="utf-8").splitlines()
        if ln
    ]
    empty = [r for r in lines if r["outcome"] == "visibility-empty"]
    assert len(empty) == 1


def test_emit_missing_audit_log_writes_visibility_empty(env_paths, monkeypatch, capsys):
    # Audit file does not exist — visibility.collect fail-opens to empty.
    payload = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-3"}
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(payload.encode("utf-8")))

    rc = visibility_handler(["emit"])
    assert rc == 0
    assert capsys.readouterr().out == ""
    # Audit file now exists (writer created it) with exactly one
    # visibility-empty record.
    lines = [
        json.loads(ln)
        for ln in env_paths["audit"].read_text(encoding="utf-8").splitlines()
        if ln
    ]
    assert len(lines) == 1
    assert lines[0]["outcome"] == "visibility-empty"


# --- ADR-RT-001 carve-out (P10-C04): audit-write OSError surfaces stderr -


def test_emit_stderr_surfaces_on_audit_write_oserror(env_paths, monkeypatch, capsys):
    """ADR-RT-001 carve-out: silent OSError swallow is replaced by stderr line.

    Sustained filesystem failure (disk full, permission revoked, vanished
    mount) MUST produce a one-line stderr diagnostic naming the audit path
    and error class. Process still exits 0 (host-boundary fail-open invariant
    preserved). The previously-silent ``(ValueError, OSError)`` branch in
    ``_safe_append`` is the defect class this regression test pins closed.
    """
    _seed_audit_log(env_paths["tmp"], [_record(outcome="warn")])
    payload = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-osr"}
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(payload.encode("utf-8")))

    def _raises_oserror(record, *, audit_path):
        raise OSError("disk full")

    monkeypatch.setattr(
        "gvm_hooks.audit.writer.append", _raises_oserror
    )

    rc = visibility_handler(["emit"])
    assert rc == 0, "host-boundary fail-open invariant: exit 0 preserved"

    err = capsys.readouterr().err
    assert "gvm-hooks visibility: audit-write failed at" in err, (
        f"expected canonical stderr surface line; got: {err!r}"
    )
    assert "OSError" in err, f"stderr must name the error class; got: {err!r}"
    assert "disk full" in err, f"stderr must include the error message; got: {err!r}"
    assert str(env_paths["audit"]) in err, (
        f"stderr must name the audit path; got: {err!r}"
    )


def test_emit_stderr_surfaces_on_audit_write_valueerror(env_paths, monkeypatch, capsys):
    """Sibling case: record-shape / encoding ValueError also surfaces stderr.

    The previously-silent branch caught both ``ValueError`` and ``OSError``;
    both must now produce the canonical stderr line.
    """
    _seed_audit_log(env_paths["tmp"], [_record(outcome="warn")])
    payload = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-val"}
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(payload.encode("utf-8")))

    def _raises_value(record, *, audit_path):
        raise ValueError("bad record shape")

    monkeypatch.setattr(
        "gvm_hooks.audit.writer.append", _raises_value
    )

    rc = visibility_handler(["emit"])
    assert rc == 0

    err = capsys.readouterr().err
    assert "gvm-hooks visibility: audit-write failed at" in err
    assert "ValueError" in err
    assert "bad record shape" in err
    # Pin the full contract format: <path> is a mandatory field of the
    # ADR-RT-001 carve-out line shape. Without this, a future refactor that
    # silently dropped the path interpolation on the ValueError branch would
    # ship undetected (pass-1 IMP-1 fix).
    assert str(env_paths["audit"]) in err


def test_emit_stderr_diagnostic_is_one_line_on_multiline_exc(env_paths, monkeypatch, capsys):
    """ADR-RT-001 carve-out mandates a ONE-line stderr diagnostic.

    libc-derived OSError messages can embed newlines; the implementation
    MUST flatten them so downstream line-oriented log aggregators (filtering
    on the ``gvm-hooks visibility:`` prefix) see a single line per failure.
    R23 IMP-C-1 regression coverage.
    """
    _seed_audit_log(env_paths["tmp"], [_record(outcome="warn")])
    payload = json.dumps(
        {"hook_event_name": "UserPromptSubmit", "session_id": "host-multiline"}
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(payload.encode("utf-8")))

    def _raises_multiline(record, *, audit_path):
        raise OSError("first line\nsecond line\rthird line")

    monkeypatch.setattr("gvm_hooks.audit.writer.append", _raises_multiline)

    rc = visibility_handler(["emit"])
    assert rc == 0

    err = capsys.readouterr().err
    # Exactly one trailing newline; no embedded newlines within the payload.
    assert err.count("\n") == 1, (
        f"contract violation: stderr must be one line; got {err.count(chr(10))} "
        f"newlines in: {err!r}"
    )
    # Data preserved (flattened, not truncated): all three message segments
    # survive in the single-line output.
    assert "first line" in err
    assert "second line" in err
    assert "third line" in err


# --- Stdin shim ----------------------------------------------------------


class _StdinBytes:
    """Test shim: stdin replacement exposing a `.buffer.read()` byte source."""

    def __init__(self, data: bytes) -> None:
        self.buffer = io.BytesIO(data)
