"""P3-C07 ★ Outside-in acceptance test for the MVP-1 tracer-bullet.

Owns TC-GE-DOG-01: synthetic Claude Code PreToolUse:Read stdin piped into
`python -m gvm_hooks fire` produces ONE 15-field audit record on disk with
`outcome="registered-no-match"` and `event="PreToolUse:Read"`.

This is the walking-skeleton slice — `fire` bypasses the 8-stage dispatch
pipeline entirely (no config load, no rule evaluation, no enforcement)
and is the FIRST CLI entry to be wired into Claude Code via
`~/.claude/settings.json` PreToolUse hook. Every downstream chunk runs
against a framework that is already firing on real tool calls.

Realistic-fixture variant included per TDD-3 (parsing-adjacent + the host
sends event kinds the adapter does not model as canonical events): an
unsupported event kind MUST be recorded as `outcome="error"` and the
process MUST still exit 0 — observability-only failure path. Breaking
Claude Code while dogfooding is the failure mode this test is here to
prevent.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from gvm_hooks.audit.outcomes import AUDIT_RECORD_FIELDS, KNOWN_OUTCOMES


_PRE_TOOL_USE_READ_PAYLOAD: dict[str, object] = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "/tmp/dogfood-target.txt"},
    "session_id": "dogfood-session-001",
    "timestamp": "2026-05-15T10:00:00Z",
}


_REAL_CLAUDE_CODE_PRE_TOOL_USE_READ_PAYLOAD: dict[str, object] = {
    # Mirrors what real Claude Code actually sends on PreToolUse — note
    # the absence of a `timestamp` field. The original synthetic fixture
    # above included one because an earlier stub-author guessed Claude
    # Code would send it; the P3-C07 dogfood proved otherwise. Keeping
    # this variant prevents that class of drift from recurring.
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "/tmp/dogfood-target.txt"},
    "session_id": "real-claude-code-session-001",
}


_UNSUPPORTED_EVENT_PAYLOAD: dict[str, object] = {
    # SessionStart is not one of the three canonical CanonicalEvent
    # kinds (PreToolUse / PostToolUse / Stop) — even the full P7-C01
    # adapter raises ValueError for it, since extending the kind model
    # is a spec change. Claude Code sends SessionStart on every session
    # entry; fire.main MUST record an error record and exit 0.
    "hook_event_name": "SessionStart",
    "tool_name": "Read",
    "tool_input": {},
    "session_id": "dogfood-session-002",
    "timestamp": "2026-05-15T10:01:00Z",
}


def _invoke_fire_raw(
    payload_bytes: bytes, audit_path: Path, *, extra_argv: tuple[str, ...] = ()
) -> subprocess.CompletedProcess[bytes]:
    """Run `python -m gvm_hooks fire [...extra_argv]` with raw stdin bytes.

    The audit-path override flows via `GVM_AUDIT_PATH` (the canonical
    `_paths.default_audit_path` resolver honours it); the test scopes the
    override to its own tmp_path so concurrent tests cannot collide.
    """
    env = os.environ.copy()
    env["GVM_AUDIT_PATH"] = str(audit_path)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "fire", *extra_argv],
        input=payload_bytes,
        env=env,
        capture_output=True,
        timeout=30,
    )


def _invoke_fire(
    payload: dict[str, object], audit_path: Path
) -> subprocess.CompletedProcess[bytes]:
    """JSON-payload variant — encodes the dict then dispatches to
    ``_invoke_fire_raw``. Single seam for the subprocess wiring so a
    future change (PYTHONPATH layout, env override) lands in one place."""
    return _invoke_fire_raw(json.dumps(payload).encode("utf-8"), audit_path)


def _read_audit_records(audit_path: Path) -> list[dict[str, object]]:
    """Read the JSONL audit log and return the parsed records (in order)."""
    if not audit_path.exists():
        return []
    text = audit_path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]


def test_synthetic_pre_tool_use_read_records_audit_record_with_all_fields(
    tmp_path: Path,
) -> None:
    """TC-GE-DOG-01 — happy path: synthetic Claude Code stdin → one
    15-field audit record on disk with `outcome="registered-no-match"`."""
    audit_path = tmp_path / "hook-audit.jsonl"

    result = _invoke_fire(_PRE_TOOL_USE_READ_PAYLOAD, audit_path)

    assert result.returncode == 0, (
        f"fire exited {result.returncode}; stderr={result.stderr!r}"
    )

    records = _read_audit_records(audit_path)
    assert len(records) == 1, (
        f"expected exactly 1 record, got {len(records)}: {records!r}"
    )

    record = records[0]
    assert set(record.keys()) == AUDIT_RECORD_FIELDS, (
        f"audit record key drift: "
        f"missing={AUDIT_RECORD_FIELDS - set(record.keys())!r}, "
        f"extra={set(record.keys()) - AUDIT_RECORD_FIELDS!r}"
    )
    assert record["outcome"] in KNOWN_OUTCOMES
    assert record["outcome"] == "registered-no-match"
    assert record["event"] == "PreToolUse:Read"
    assert record["session_id"] == "dogfood-session-001"
    assert record["rule_name"] is None
    assert record["predicate_context"] is None
    assert record["pass_kind"] is None


def test_fire_against_real_claude_code_wire_format_records_registered_no_match(
    tmp_path: Path,
) -> None:
    """Realistic-fixture variant (TDD-3) — payload mirrors what Claude
    Code actually sends (no `timestamp` field). Asserts the happy path:
    one `registered-no-match` record, not an error record. This test is
    the regression guard for the bug surfaced by P3-C07 dogfood on
    2026-05-15."""
    audit_path = tmp_path / "hook-audit.jsonl"
    result = _invoke_fire(_REAL_CLAUDE_CODE_PRE_TOOL_USE_READ_PAYLOAD, audit_path)
    assert result.returncode == 0, (
        f"fire exited {result.returncode}; stderr={result.stderr!r}"
    )
    records = _read_audit_records(audit_path)
    assert len(records) == 1
    record = records[0]
    assert record["outcome"] == "registered-no-match", (
        f"expected happy-path outcome on a real-Claude-Code-shaped "
        f"payload (no `timestamp`); got outcome={record['outcome']!r}, "
        f"reason={record['reason']!r}"
    )
    assert record["event"] == "PreToolUse:Read"
    assert record["session_id"] == "real-claude-code-session-001"


def test_fire_records_unsupported_event_as_error_and_exits_zero(tmp_path: Path) -> None:
    """TDD-3 realistic-fixture variant — Claude Code emits event kinds the
    adapter does not model as canonical events (SessionStart, Notification,
    SubagentStop, ...). `fire.main` MUST record the parse failure and exit
    0; breaking Claude Code on the unsupported events is the failure mode
    this test prevents."""
    audit_path = tmp_path / "hook-audit.jsonl"

    result = _invoke_fire(_UNSUPPORTED_EVENT_PAYLOAD, audit_path)

    assert result.returncode == 0, (
        f"fire MUST exit 0 on unsupported event kind (observability-only "
        f"failure path); got returncode={result.returncode}, "
        f"stderr={result.stderr!r}"
    )

    records = _read_audit_records(audit_path)
    assert len(records) == 1, f"expected exactly 1 error record, got {len(records)}"
    record = records[0]
    assert set(record.keys()) == AUDIT_RECORD_FIELDS
    assert record["outcome"] == "error"
    assert (
        "unsupported event kind" in record["reason"].lower()
        or "sessionstart" in record["reason"].lower()
    )


def test_fire_malformed_json_records_error_and_exits_zero(tmp_path: Path) -> None:
    """Malformed stdin (not valid JSON) MUST also be observability-only:
    record an error, exit 0. Claude Code can occasionally emit truncated
    or empty stdin under shell pipe edge cases; fail-open is intentional
    for the dogfood path."""
    audit_path = tmp_path / "hook-audit.jsonl"
    result = _invoke_fire_raw(b"{not valid json", audit_path)

    assert result.returncode == 0
    records = _read_audit_records(audit_path)
    assert len(records) == 1
    assert records[0]["outcome"] == "error"


def test_fire_usage_when_argv_present(tmp_path: Path) -> None:
    """`fire` takes no positional args (stdin only). Extra argv prints
    usage and exits 2 — same shape as the other __main__ subcommands."""
    audit_path = tmp_path / "hook-audit.jsonl"
    result = _invoke_fire_raw(b"", audit_path, extra_argv=("unexpected-arg",))
    assert result.returncode == 2
    assert b"usage:" in result.stderr.lower()


def test_fire_against_corrupt_audit_log_emits_diagnostic_stays_exit_zero(
    tmp_path: Path,
) -> None:
    """P3-C06 R1 I-1 fix: when `fire` hits a corrupt audit tail it MUST
    emit the TC-GE-N8 stderr diagnostic (audit path + contract phrase
    naming the failing check) so the operator can see WHICH file is
    corrupt — AND MUST still exit 0 to preserve the don't-break-
    Claude-Code contract that the fire path was built to honour.

    Prior behaviour: `AuditCorruptError` was silently swallowed,
    producing zero stderr across an unbounded sequence of fires while
    every record was dropped."""
    audit_path = tmp_path / "hook-audit.jsonl"
    # Pre-seed the audit with a shape-corrupt tail: parseable JSON, but
    # missing the `outcome` field required by verify_tail step 7.
    audit_path.write_bytes(b'{"v":1,"ts":"2026-05-15T00:00:00Z"}\n')
    initial_lines = len(audit_path.read_bytes().splitlines())

    result = _invoke_fire(_REAL_CLAUDE_CODE_PRE_TOOL_USE_READ_PAYLOAD, audit_path)

    assert result.returncode == 0, (
        "fire MUST stay exit 0 on audit corruption (don't-break-Claude-Code); "
        f"got {result.returncode}; stderr={result.stderr!r}"
    )
    stderr = result.stderr.decode("utf-8", "replace")
    assert "corrupt" in stderr, f"stderr must contain 'corrupt'; got {stderr!r}"
    assert str(audit_path) in stderr, (
        f"stderr must contain audit path {audit_path!s}; got {stderr!r}"
    )
    assert "missing required field 'outcome'" in stderr, (
        f"stderr must name the missing 'outcome' field; got {stderr!r}"
    )
    final_lines = len(audit_path.read_bytes().splitlines())
    assert final_lines == initial_lines, (
        f"audit MUST NOT be appended after corruption; "
        f"initial={initial_lines}, final={final_lines}"
    )


def test_fire_against_lock_unavailable_emits_diagnostic_stays_exit_zero(
    tmp_path: Path,
) -> None:
    """P3-C06 R11 C-6: when `fire` hits AuditLockError (sustained lock
    contention) it MUST emit a single-line stderr diagnostic so the
    operator sees the failure, AND MUST stay exit 0 to preserve the
    don't-break-Claude-Code contract. Prior behaviour: silently
    swallowed — every fire dropped its audit record with zero signal.

    Holds an exclusive flock in a sibling subprocess (POSIX-only;
    Windows flock semantics differ) and dispatches fire while the
    lock is held — the writer's retry budget exhausts and raises
    AuditLockError, which fire must surface to stderr."""
    if sys.platform == "win32":
        import pytest

        pytest.skip("POSIX flock-based test; Windows path TODO")

    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.touch()

    # Subprocess that flocks the audit path and idles until killed.
    # Module-level shape avoids multiprocessing pickling constraints
    # (macOS default `spawn` cannot pickle local functions).
    lock_script = (
        "import fcntl, os, sys, time;"
        f"fd = os.open({str(audit_path)!r}, os.O_RDWR);"
        "fcntl.flock(fd, fcntl.LOCK_EX);"
        "sys.stdout.write('LOCKED\\n');"
        "sys.stdout.flush();"
        "time.sleep(30)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", lock_script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Wait for the lock holder to announce it has the lock.
        readline = proc.stdout.readline if proc.stdout else lambda: ""  # type: ignore[union-attr]
        assert readline().strip() == "LOCKED", "lock holder failed to acquire"
        result = _invoke_fire(_REAL_CLAUDE_CODE_PRE_TOOL_USE_READ_PAYLOAD, audit_path)
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    assert result.returncode == 0, (
        "fire MUST stay exit 0 on lock contention (don't-break-Claude-Code); "
        f"got {result.returncode}; stderr={result.stderr!r}"
    )
    stderr = result.stderr.decode("utf-8", "replace")
    # R12-14: pin the full prefix `gvm-hooks: audit unavailable:` so a
    # future regression that drifts the prefix (e.g. to `hook:` or drops
    # the colon-space) fails the test rather than passing on a loose
    # substring. The full prefix is the contract.
    assert "gvm-hooks: audit unavailable:" in stderr, (
        f"stderr must contain literal prefix 'gvm-hooks: audit unavailable:'; "
        f"got {stderr!r}"
    )
