"""Tests for P3-C02 production audit writer.

Covers ADR-RT-006 step-for-step: lock-write-fsync-unlock with bounded
TOCTOU re-stat and `verify_tail` integrity check.

TDD-2 boundary mocks: only `_platform.acquire_exclusive_lock`,
`_platform.release_lock`, `os.fstat`, `os.stat`, `os.write`, `os.fsync`,
`os.open` are mocked when exercising error / TOCTOU / ordering paths.
All happy-path tests use real filesystem via `tmp_path`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from gvm_hooks.audit import writer
from gvm_hooks.audit.writer import append, verify_tail
from gvm_hooks.errors import AuditCorruptError, AuditLockError


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def _ok_record(**overrides: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {"v": 1, "ts": "2026-05-15T10:00:00.000Z", "outcome": "pass"}
    rec.update(overrides)
    return rec


# --- Happy path -----------------------------------------------------------


def test_append_round_trips_mvp1_minimum_record(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    record = _ok_record()
    append(record, audit_path=audit_path)
    lines = _read_lines(audit_path)
    assert len(lines) == 1
    assert json.loads(lines[0]) == record


def test_append_writes_two_records_each_round_trips(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    r1 = _ok_record(ts="2026-05-15T10:00:00.000Z", outcome="pass")
    r2 = _ok_record(ts="2026-05-15T10:00:01.000Z", outcome="block")
    append(r1, audit_path=audit_path)
    append(r2, audit_path=audit_path)
    lines = _read_lines(audit_path)
    assert len(lines) == 2
    assert json.loads(lines[0]) == r1
    assert json.loads(lines[1]) == r2


def test_append_terminates_each_record_with_newline(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    append(_ok_record(), audit_path=audit_path)
    raw = audit_path.read_bytes()
    assert raw.endswith(b"\n")


def test_append_creates_parent_directory(tmp_path: Path) -> None:
    audit_path = tmp_path / "nested" / "deeper" / "hook-audit.jsonl"
    assert not audit_path.parent.exists()
    append(_ok_record(), audit_path=audit_path)
    assert audit_path.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode only")
def test_append_creates_file_with_mode_0600(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    append(_ok_record(), audit_path=audit_path)
    assert audit_path.stat().st_mode & 0o777 == 0o600


def test_append_round_trips_full_15_field_record(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    full = {
        "v": 1,
        "ts": "2026-05-15T10:00:00.000Z",
        "monotonic_ns": 12345,
        "session_id": "sess-1",
        "skill_id": "my-skill",
        "rule_name": "my-rule",
        "event": "PreToolUse:Read",
        "outcome": "pass",
        "reason": "ok",
        "context": {"gated_artefact_or_tool": "Read"},
        "predicate_context": {"my-rule": {"k": "v"}},
        "latency_ms": 5,
        "runtime_version": "0.1.0",
        "failure_mode": "schema-discipline",
        "pass_kind": "active",
    }
    append(full, audit_path=audit_path)
    decoded = json.loads(audit_path.read_text(encoding="utf-8").strip())
    assert decoded == full


def test_append_long_unicode_record_round_trips(tmp_path: Path) -> None:
    """TDD-3 realistic-fixture variant: long payload with non-ASCII content
    exercises the `ensure_ascii=False` path against varied content close to
    (but under) the 4 KB context cap. Catches a future regression where a
    refactor flips the JSON encoder to ensure_ascii=True."""
    audit_path = tmp_path / "hook-audit.jsonl"
    record = _ok_record(
        outcome="block",
        reason="café — naïve façade — 日本語 — Ωμέγα " * 50,
        context={
            "tool_name": "Read",
            "args_summary": "résumé.txt — Ωμέγα " * 30,
            "nested": {"deep": ["café", "naïve", "façade", "日本語"] * 20},
        },
    )
    append(record, audit_path=audit_path)
    raw = audit_path.read_bytes()
    assert "café".encode("utf-8") in raw
    assert "日本語".encode("utf-8") in raw
    assert json.loads(_read_lines(audit_path)[0]) == record


# --- Outcome / serialisation guards ---------------------------------------


def test_append_rejects_record_missing_outcome(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    with pytest.raises(ValueError, match="missing required 'outcome'"):
        append({"v": 1, "ts": "x"}, audit_path=audit_path)


def test_append_rejects_unknown_outcome(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    with pytest.raises(ValueError, match="not in KNOWN_OUTCOMES"):
        append(_ok_record(outcome="nonsense"), audit_path=audit_path)


def test_append_rejects_non_serialisable_record(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    with pytest.raises(ValueError, match="non-serialisable audit record"):
        append(_ok_record(bad=object()), audit_path=audit_path)


# --- Locking semantics ----------------------------------------------------


def test_append_acquires_and_releases_lock(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    with (
        patch.object(writer._platform, "acquire_exclusive_lock") as acq,
        patch.object(writer._platform, "release_lock") as rel,
    ):
        append(_ok_record(), audit_path=audit_path)
    assert acq.call_count == 1
    assert rel.call_count == 1


def test_append_releases_lock_when_verify_tail_raises(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    # Pre-populate with a corrupt tail (no trailing newline).
    audit_path.write_bytes(b'{"v":1,"ts":"x","outcome":"pass"}')
    with patch.object(writer._platform, "release_lock") as rel:
        with pytest.raises(AuditCorruptError):
            append(_ok_record(), audit_path=audit_path)
    assert rel.call_count == 1


def test_append_releases_lock_when_write_fails(tmp_path: Path) -> None:
    """R10 M-4 (panel disagreement, documented): a Panel-B-blind finding
    flagged this test's `writer.os.write` mock as a mock-budget violation
    of ADR-503. The project's declared boundary list (this module's
    header docstring line 5-9 and `.ebt-boundaries`) explicitly names
    `os.write` as a permitted boundary mock — syscalls cross the
    process/kernel boundary, which IS external. The finding is recorded
    in code-review/code-review-010.html and overridden here per the
    documented project-level boundary policy."""
    audit_path = tmp_path / "hook-audit.jsonl"
    with (
        patch.object(writer._platform, "release_lock") as rel,
        patch.object(writer.os, "write", side_effect=OSError("disk full")),
    ):
        with pytest.raises(OSError, match="disk full"):
            append(_ok_record(), audit_path=audit_path)
    assert rel.call_count == 1


def test_append_converts_timeout_to_audit_lock_error_after_max_attempts(
    tmp_path: Path,
) -> None:
    """P3-C03: persistent TimeoutError raises AuditLockError after
    `_LOCK_RETRY_MAX_ATTEMPTS` attempts (was 1 under P3-C02 — updated
    when the retry loop landed)."""
    audit_path = tmp_path / "hook-audit.jsonl"
    with (
        patch.object(
            writer._platform,
            "acquire_exclusive_lock",
            side_effect=TimeoutError("budget exhausted"),
        ) as acq,
        patch.object(writer.time, "sleep") as slp,
    ):
        with pytest.raises(AuditLockError) as excinfo:
            append(_ok_record(), audit_path=audit_path)
    assert str(audit_path) in str(excinfo.value)
    assert acq.call_count == writer._LOCK_RETRY_MAX_ATTEMPTS
    # N attempts → N-1 backoff sleeps (no sleep after the final failure).
    assert slp.call_count == writer._LOCK_RETRY_MAX_ATTEMPTS - 1
    # Fagan: assert the exception chain preserves the inner TimeoutError
    # so an operator can distinguish "inner deadline expiry" from "outer
    # retry exhaustion". `from last_exc` is the diagnostic; pin it.
    assert isinstance(excinfo.value.__cause__, TimeoutError)
    assert "budget exhausted" in str(excinfo.value.__cause__)


def test_append_retries_on_timeout_then_succeeds(tmp_path: Path) -> None:
    """ADR-RT-007: TimeoutError on attempts 1–2, success on attempt 3
    → record written, 3 acquire calls, 2 backoff sleeps with the
    correct interval."""
    audit_path = tmp_path / "hook-audit.jsonl"
    real_acquire = writer._platform.acquire_exclusive_lock
    state = {"calls": 0}

    def flaky_acquire(fd: int) -> None:
        state["calls"] += 1
        if state["calls"] <= 2:
            raise TimeoutError("transient contention")
        real_acquire(fd)

    with (
        patch.object(
            writer._platform, "acquire_exclusive_lock", side_effect=flaky_acquire
        ),
        patch.object(writer.time, "sleep") as slp,
    ):
        append(_ok_record(), audit_path=audit_path)

    assert state["calls"] == 3
    assert slp.call_count == 2
    # All backoff sleeps use the named constant — no magic.
    assert all(
        c.args == (writer._LOCK_RETRY_BACKOFF_SECONDS,) for c in slp.call_args_list
    )
    assert _read_lines(audit_path) == [json.dumps(_ok_record(), separators=(",", ":"))]


def test_lock_retry_constants_match_spec() -> None:
    """ADR-RT-007 pin: 5 attempts × 20ms backoff. Drift surfaces here
    rather than as a wall-clock regression in production."""
    assert writer._LOCK_RETRY_MAX_ATTEMPTS == 5
    assert writer._LOCK_RETRY_BACKOFF_SECONDS == 0.020


def test_append_closes_fd_even_when_release_lock_raises(tmp_path: Path) -> None:
    """I-1 (pass-1 review): a raise from `_platform.release_lock` must
    NOT prevent `os.close` from running (fd leak) AND must NOT shadow
    the original in-flight exception. Nested try/finally is the contract."""
    audit_path = tmp_path / "hook-audit.jsonl"
    closed: list[int] = []
    real_close = os.close

    def tracking_close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    with (
        patch.object(
            writer._platform,
            "release_lock",
            side_effect=OSError("lock release failed"),
        ),
        patch.object(writer.os, "close", side_effect=tracking_close),
    ):
        # In a clean run (no in-flight exception), the release_lock raise
        # surfaces — but close must still have been called.
        with pytest.raises(OSError, match="lock release failed"):
            append(_ok_record(), audit_path=audit_path)
    assert len(closed) >= 1, "os.close must run even when release_lock raises"


def test_append_release_lock_raise_does_not_shadow_in_flight_exception(
    tmp_path: Path,
) -> None:
    """If verify_tail raises AuditCorruptError AND release_lock also
    raises during cleanup, the consumer must see the AuditCorruptError
    (with its failing_check), not the release-time OSError."""
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_bytes(b'{"v":1,"ts":"x","outcome":"pass"}')  # corrupt tail

    with patch.object(
        writer._platform,
        "release_lock",
        side_effect=OSError("lock release failed"),
    ):
        with pytest.raises(AuditCorruptError) as exc:
            append(_ok_record(), audit_path=audit_path)
    assert exc.value.failing_check == "missing-trailing-newline"


# --- verify_tail (every algorithm step has a test) ------------------------


def _write_and_open(path: Path, body: bytes) -> int:
    path.write_bytes(body)
    return os.open(str(path), os.O_RDONLY)


def test_verify_tail_passes_on_empty_file(tmp_path: Path) -> None:
    p = tmp_path / "a"
    p.write_bytes(b"")
    fd = os.open(str(p), os.O_RDONLY)
    try:
        verify_tail(fd)  # no exception
    finally:
        os.close(fd)


def test_verify_tail_passes_when_last_line_well_formed(tmp_path: Path) -> None:
    p = tmp_path / "a"
    body = json.dumps(_ok_record()).encode("utf-8") + b"\n"
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


def test_verify_tail_raises_missing_trailing_newline_when_last_byte_not_newline(
    tmp_path: Path,
) -> None:
    p = tmp_path / "a"
    fd = _write_and_open(p, b'{"v":1,"ts":"x","outcome":"pass"}')
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "missing-trailing-newline"
    finally:
        os.close(fd)


def test_verify_tail_raises_json_decode_on_malformed_last_line(tmp_path: Path) -> None:
    p = tmp_path / "a"
    fd = _write_and_open(p, b"not json at all\n")
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "json-decode"
    finally:
        os.close(fd)


@pytest.mark.parametrize(
    ("body", "expected_field"),
    [
        # First-missing-wins per audit.outcomes.REQUIRED_TAIL_FIELDS = ("v", "ts", "outcome").
        (b'{"ts":"x","outcome":"pass"}\n', "v"),
        (b'{"v":1,"outcome":"pass"}\n', "ts"),
        (b'{"v":1,"ts":"x"}\n', "outcome"),
    ],
)
def test_verify_tail_raises_shape_missing_field_with_discriminator(
    tmp_path: Path, body: bytes, expected_field: str
) -> None:
    """P3-C06: missing required field surfaces with a discriminator
    code naming WHICH field is missing (operator diagnostic clarity).
    Iteration order is deterministic — first-missing-wins per the
    `audit.outcomes.REQUIRED_TAIL_FIELDS` tuple order."""
    p = tmp_path / "a"
    fd = _write_and_open(p, body)
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == f"shape:missing-{expected_field}"
    finally:
        os.close(fd)


def test_verify_tail_raises_unknown_outcome_on_outcome_not_in_KNOWN_OUTCOMES(
    tmp_path: Path,
) -> None:
    p = tmp_path / "a"
    fd = _write_and_open(p, b'{"v":1,"ts":"x","outcome":"bogus"}\n')
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "unknown-outcome"
    finally:
        os.close(fd)


def test_verify_tail_raises_shape_on_non_string_outcome(tmp_path: Path) -> None:
    """M-3 (pass-1 review): integer/list outcome is a SHAPE failure
    (wrong type), not unknown-outcome (membership). Diagnostic clarity."""
    p = tmp_path / "a"
    fd = _write_and_open(p, b'{"v":1,"ts":"x","outcome":42}\n')
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "shape"
    finally:
        os.close(fd)


def test_verify_tail_raises_shape_on_non_dict_json(tmp_path: Path) -> None:
    p = tmp_path / "a"
    fd = _write_and_open(p, b'"just a string"\n')
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "shape"
    finally:
        os.close(fd)


def test_verify_tail_handles_single_record_file(tmp_path: Path) -> None:
    """P9-C04 (renamed from `_handles_file_smaller_than_64kb_window`).
    A single-record file must verify cleanly — the backwards-scan walks
    back to byte 0 without finding a prior newline and treats the whole
    file content (minus the trailing `\\n`) as the last line."""
    p = tmp_path / "a"
    body = json.dumps(_ok_record()).encode("utf-8") + b"\n"
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


# --- P9-C04 oversize-record handling (backwards-scan algorithm) ----------


_FIXTURE_OVERSIZE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "audit"
    / "hook-audit-oversize-record.jsonl"
)


def test_verify_tail_against_rotated_production_log_fixture() -> None:
    """P9-C04 acceptance: the regression fixture extracted from the
    2026-05-22 dogfood-rotated production log validates the
    backwards-scan algorithm against a real-world oversize record.

    R10 M-1: the fixture has 13 fields (a pre-split schema layout
    predating the `context` / `predicate_context` split — the 80 KB
    oversize content lives under `predicate_context["args"]["content"]`,
    where `predicate_context` served the role now held by `context`).
    `verify_tail` requires only `v`, `ts`, `outcome` (all present), so
    the fixture exercises the backwards-scan correctly; it does NOT
    demonstrate the current 15-field wire format."""
    assert _FIXTURE_OVERSIZE.exists(), (
        f"P9-C04 regression fixture missing at {_FIXTURE_OVERSIZE}"
    )
    fd = os.open(_FIXTURE_OVERSIZE, os.O_RDONLY)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


def test_verify_tail_accepts_oversize_last_record(tmp_path: Path) -> None:
    """A single record larger than any prior window-size assumption
    (~100 KB) must verify cleanly — the fix is window-size-independent."""
    p = tmp_path / "a"
    record = _ok_record(blob="X" * 100_000)
    body = json.dumps(record).encode("utf-8") + b"\n"
    assert len(body) > 65536
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


def test_verify_tail_accepts_last_record_spanning_multiple_scan_chunks(
    tmp_path: Path,
) -> None:
    """A ~12 KB record forces 3 backwards-scan chunks at 4 KB each. The
    fix must walk the chunks correctly and stitch the line together."""
    p = tmp_path / "a"
    record = _ok_record(blob="Y" * 12_000)
    body = json.dumps(record).encode("utf-8") + b"\n"
    assert 8000 < len(body) < 20000
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


def test_verify_tail_accepts_multi_record_file_with_oversize_last_record(
    tmp_path: Path,
) -> None:
    """Multi-record file where ONLY the last record is oversize. The
    backwards-scan must find the newline preceding the giant record
    without being fooled by earlier records' boundaries."""
    p = tmp_path / "a"
    small1 = json.dumps(_ok_record(n=1)).encode("utf-8") + b"\n"
    small2 = json.dumps(_ok_record(n=2)).encode("utf-8") + b"\n"
    big = json.dumps(_ok_record(n=3, blob="Z" * 80_000)).encode("utf-8") + b"\n"
    fd = _write_and_open(p, small1 + small2 + big)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


def test_verify_tail_raises_read_failed_on_os_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P9-C04 R18 I-1 fix (Fagan — every failing_check code must have a
    behavioural test). Inject an OSError into `os.read` inside the
    backwards-scan; `_safe_read_at` translates to
    AuditCorruptError(failing_check="read-failed")."""
    p = tmp_path / "a"
    body = json.dumps(_ok_record()).encode("utf-8") + b"\n"
    fd = _write_and_open(p, body)
    original_read = os.read
    call_count = {"n": 0}

    def _flaky_read(read_fd: int, count: int) -> bytes:
        call_count["n"] += 1
        # Allow the trailing-newline pre-read (single byte) to succeed
        # so we exercise the backwards-scan path, not the early
        # missing-trailing-newline branch.
        if call_count["n"] == 1:
            return original_read(read_fd, count)
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(os, "read", _flaky_read)
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "read-failed"
    finally:
        os.close(fd)


def test_verify_tail_raises_missing_trailing_newline_on_bare_newline_file(
    tmp_path: Path,
) -> None:
    """P9-C04 R18 I-2 fix (Fagan + McConnell — the "empty last line"
    branch must have a test). A file containing exactly `b"\\n"` has
    `_read_last_line_bytes` return `b""` (the `end_exclusive == 0`
    early return). verify_tail must surface this as
    `missing-trailing-newline`, not let it fall through to a
    `json-decode` on an empty string."""
    p = tmp_path / "a"
    fd = _write_and_open(p, b"\n")
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "missing-trailing-newline"
    finally:
        os.close(fd)


def test_verify_tail_raises_missing_trailing_newline_on_double_newline_tail(
    tmp_path: Path,
) -> None:
    """P9-C04 R18 I-2 fix (companion to bare-newline test). A file whose
    last two bytes are `b"\\n\\n"` has the backwards-scan find the
    boundary newline at the very last position of its first chunk —
    `chunk[nl + 1 :]` returns `b""`. verify_tail must surface this as
    `missing-trailing-newline`."""
    p = tmp_path / "a"
    body = json.dumps(_ok_record()).encode("utf-8") + b"\n\n"
    fd = _write_and_open(p, body)
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "missing-trailing-newline"
    finally:
        os.close(fd)


def test_verify_tail_accepts_trailing_whitespace_before_newline(tmp_path: Path) -> None:
    """R10 I-2 (TDD-3 parsing-domain variant): a JSONL line with ASCII
    whitespace before the terminating `\\n` is structurally well-formed —
    `json.loads` silently accepts the padding. `verify_tail` must return
    without raising. Pins the behaviour against future refactors that
    strip the line before parsing."""
    p = tmp_path / "a"
    body = b'{"v":1,"ts":"x","outcome":"pass"}  \n'
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


def test_verify_tail_accepts_crlf_terminated_last_line(tmp_path: Path) -> None:
    """R10 I-2 (TDD-3 parsing-domain variant — Windows hand-edit): a
    file whose last record terminates with CRLF (`\\r\\n`) is TOLERATED
    by `verify_tail` — `json.loads` treats the stray `\\r` as trailing
    whitespace. The audit writer always emits LF, but a CRLF-terminated
    tail from a hand-edit is structurally valid. Pinning the tolerance
    against a future refactor that strips/validates line endings."""
    p = tmp_path / "a"
    body = b'{"v":1,"ts":"x","outcome":"pass"}\r\n'
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)  # must not raise — CRLF is tolerated
    finally:
        os.close(fd)


def test_verify_tail_raises_json_decode_on_latin1_byte_in_last_line(
    tmp_path: Path,
) -> None:
    """R10 I-2 (TDD-3 parsing-domain variant — mixed encodings): a
    Latin-1 byte (`\\xe9`) in the last line is invalid UTF-8. Before
    this fix, `json.loads`'s implicit decode raised `UnicodeDecodeError`
    which propagated as an unhandled exception — silent corruption from
    the consumer's perspective. Now translated to
    `AuditCorruptError(failing_check="json-decode")` so consumers see
    one consistent diagnostic for "tail not parseable as UTF-8 JSON"."""
    p = tmp_path / "a"
    body = b'{"v":1,"ts":"x","outcome":"pass","blob":"\xe9"}\n'
    fd = _write_and_open(p, body)
    try:
        with pytest.raises(AuditCorruptError) as exc:
            verify_tail(fd)
        assert exc.value.failing_check == "json-decode"
    finally:
        os.close(fd)


def test_verify_tail_accepts_utf8_bom_at_head_of_last_line(
    tmp_path: Path,
) -> None:
    """R10 I-2 (TDD-3 parsing-domain variant — UTF-8 BOM): a leading
    BOM (`\\xef\\xbb\\xbf`) at the start of the last line is TOLERATED —
    `json.loads` treats it as leading whitespace. The writer never emits
    a BOM, but a foreign-edited file with a BOM is still structurally
    parseable. Pin the tolerance."""
    p = tmp_path / "a"
    prefix = b'{"v":1,"ts":"x","outcome":"pass"}\n'
    body = prefix + b"\xef\xbb\xbf" + b'{"v":1,"ts":"y","outcome":"pass"}\n'
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)  # must not raise — leading BOM is tolerated
    finally:
        os.close(fd)


def test_verify_tail_accepts_unicode_payload_in_last_record(tmp_path: Path) -> None:
    """Realistic-fixture variant (parsing-domain — Unicode + trailing
    whitespace). The backwards-scan operates on raw bytes; the JSON
    decoder handles unicode escapes. Verify the fix preserves the
    invariant against a non-ASCII payload."""
    p = tmp_path / "a"
    record = _ok_record(note="café — naïve — 日本語の専門知識")
    body = json.dumps(record).encode("utf-8") + b"\n"
    fd = _write_and_open(p, body)
    try:
        verify_tail(fd)
    finally:
        os.close(fd)


# --- TOCTOU re-stat (bounded loop) ----------------------------------------


def test_append_reopens_when_inode_changes_between_lock_and_check(
    tmp_path: Path,
) -> None:
    """Simulate one rotation: first iteration sees inode mismatch
    (initial fd's inode != on-disk path's inode), second iteration matches.
    Assert reopen happened exactly once and write succeeded."""
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_bytes(b"")  # exists so os.stat works

    real_fstat = os.fstat
    real_stat = os.stat
    state = {"calls": 0}

    def fake_fstat(fd: int) -> Any:
        st = real_fstat(fd)
        # First call: report a fake inode that won't match on-disk.
        if state["calls"] == 0:
            state["calls"] += 1
            return type(st)(
                (
                    st.st_mode,
                    99999,
                    st.st_dev,
                    st.st_nlink,
                    st.st_uid,
                    st.st_gid,
                    st.st_size,
                    st.st_atime,
                    st.st_mtime,
                    st.st_ctime,
                )
            )
        return st

    with (
        patch.object(writer.os, "fstat", side_effect=fake_fstat),
        patch.object(writer.os, "stat", side_effect=real_stat),
    ):
        append(_ok_record(), audit_path=audit_path)

    assert state["calls"] >= 1  # at least one mismatch handled
    assert _read_lines(audit_path) == [json.dumps(_ok_record(), separators=(",", ":"))]


def test_append_raises_audit_corrupt_on_rotation_churn_cap(tmp_path: Path) -> None:
    """Persistently mismatched inodes for >3 iterations must raise
    AuditCorruptError(failing_check='rotation-churn'). All opened fds
    must be closed (no fd leak)."""
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_bytes(b"")

    real_fstat = os.fstat

    def always_mismatch(fd: int) -> Any:
        st = real_fstat(fd)
        return type(st)(
            (
                st.st_mode,
                99999,
                st.st_dev,
                st.st_nlink,
                st.st_uid,
                st.st_gid,
                st.st_size,
                st.st_atime,
                st.st_mtime,
                st.st_ctime,
            )
        )

    closed: list[int] = []
    real_close = os.close

    def tracking_close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    with (
        patch.object(writer.os, "fstat", side_effect=always_mismatch),
        patch.object(writer.os, "close", side_effect=tracking_close),
    ):
        with pytest.raises(AuditCorruptError) as exc:
            append(_ok_record(), audit_path=audit_path)
    assert exc.value.failing_check == "rotation-churn"
    # Cap is 3 attempts; each attempt opens + closes one fd.
    assert len(closed) >= 3


# --- Durability ordering (fsync before release) ---------------------------


def test_append_fsyncs_before_releasing_lock(tmp_path: Path) -> None:
    """Kleppmann durability: a reader that acquires the lock immediately
    after we release MUST see a durable record. fsync MUST precede release."""
    audit_path = tmp_path / "hook-audit.jsonl"
    order = MagicMock()
    with (
        patch.object(writer.os, "fsync", side_effect=order.fsync),
        patch.object(writer._platform, "release_lock", side_effect=order.release),
    ):
        append(_ok_record(), audit_path=audit_path)
    # MagicMock.mock_calls preserves call order across attached children.
    names = [c[0] for c in order.mock_calls]
    assert names.index("fsync") < names.index("release")


# --- Module surface --------------------------------------------------------


def test_writer_does_not_import_fcntl_or_msvcrt() -> None:
    """Architectural invariant per ADR-CC-004: only `_platform` knows
    about fcntl/msvcrt. The writer must consume the abstraction."""
    src = Path(writer.__file__).read_text(encoding="utf-8")
    assert "import fcntl" not in src
    assert "import msvcrt" not in src
    assert "_platform" in src


# --- P3-C04: rotation seam -------------------------------------------------


def test_append_invokes_maybe_rotate_with_lock_held(tmp_path: Path) -> None:
    """ADR-OB-005 part (1): rotation is checked while the writer holds
    the exclusive lock. This test asserts the observable outcome
    (rotation can run end-to-end without the framework crashing on a
    real fs + real lock + real rotation) rather than the call-ordering
    of mocked collaborators.

    P3-C06 R11 B-2 replaces the prior 5-mock test that asserted call
    ordering against mocked `_rotate.maybe_rotate` + 4 other mocks. Per
    Metz POODR Ch.9 mocks belong at the EXTERNAL boundary; `_rotate` is
    an internal collaborator. The companion test
    `test_append_drives_real_rotation_with_small_threshold` exercises
    the full real-fs rotation outcome (write lands in fresh inode after
    threshold-crossing) — together these two tests cover the lock-window
    invariant without internal-mock false-greens."""
    audit_path = tmp_path / "hook-audit.jsonl"
    # No-mock happy path: rotation threshold not crossed, but the
    # rotate.maybe_rotate function still runs against a real fs and
    # must observe the exclusive-lock invariant (it stats the file
    # while the caller holds the lock).
    append(_ok_record(), audit_path=audit_path)
    assert audit_path.exists()
    assert audit_path.read_text(encoding="utf-8").endswith("\n")


def test_append_propagates_audit_corrupt_when_post_rotation_reopen_raises(
    tmp_path: Path,
) -> None:
    """P3-C06 R11 C-4 / R12-6 / R12-16: regression guard for the C-1
    stale-fd defect — refined to use real `maybe_rotate` (sparse-file
    trigger) and mock ONLY `_open_and_lock_with_toctou`.

    When `maybe_rotate` returns True the writer must close the old fd,
    set the local fd to -1, and re-open via `_open_and_lock_with_toctou`.
    If the re-open raises (rotation churn, lock deadline), the
    `except BaseException` cleanup handler MUST NOT double-close the
    stale fd — doing so would raise `OSError(EBADF)` and shadow the
    diagnostic.

    **Test design (Metz boundary discipline):** previously this test
    mocked TWO internal collaborators (`_rotate.maybe_rotate` AND
    `_open_and_lock_with_toctou`). R12-6 refined it to use a real
    sparse-file rotation trigger (100 MB via `f.truncate` — no actual
    bytes written) so only ONE internal seam is mocked. The mock that
    remains is the deliberate fault-injection point: there is no real-
    fs way to make `_open_and_lock_with_toctou` raise rotation-churn
    without orchestrating concurrent rotation, which the unit-test
    layer is not the right venue for (P3-C05 stress test owns that).

    Also asserts (R12-16) that the rotation actually consumed the
    happy-path branch: the live audit file is now empty (rotation
    completed) and the post-rotation re-open was the call that raised.
    Without this assertion, a regression that skips the rotation
    branch entirely would still see `AuditCorruptError` from a
    different code path and pass green."""
    audit_path = tmp_path / "hook-audit.jsonl"
    # Sparse file at the rotation threshold — no actual disk write,
    # but `os.stat(...).st_size` reads the full size.
    from gvm_hooks.audit.rotate import AUDIT_ROTATE_THRESHOLD_BYTES

    with open(audit_path, "wb") as f:
        f.truncate(AUDIT_ROTATE_THRESHOLD_BYTES)

    real_open_and_lock = writer._open_and_lock_with_toctou
    call_count = {"n": 0}

    def _open_and_lock_then_raise_on_second(path: Path) -> int:
        call_count["n"] += 1
        if call_count["n"] == 1:
            return real_open_and_lock(path)
        # Second call (post-rotation re-open): raise the diagnostic
        # the consumer should see.
        raise AuditCorruptError(failing_check="rotation-churn")

    # Suppress the compressor spawn since the rotation IS real.
    from gvm_hooks.audit import rotate as _rotate_module

    with (
        patch.object(_rotate_module, "_spawn_compressor"),
        patch.object(
            writer,
            "_open_and_lock_with_toctou",
            side_effect=_open_and_lock_then_raise_on_second,
        ),
    ):
        with pytest.raises(AuditCorruptError) as excinfo:
            append(_ok_record(), audit_path=audit_path)

    # The consumer-facing diagnostic must be the rotation-churn
    # AuditCorruptError, NOT OSError(EBADF) from a double-close on the
    # stale fd.
    assert excinfo.value.failing_check == "rotation-churn"
    # R12-16 — rotation actually completed before the reopen raised.
    # The original sparse audit file was renamed to an archive sibling;
    # the live audit_path is now empty (size 0). If this asserts FAIL,
    # the test no longer exercises the post-rotation reopen path and
    # is a false-green for the C-1 defect.
    assert audit_path.stat().st_size == 0, (
        "rotation must have completed before the reopen raised; "
        "without rotation the C-1 stale-fd path is not exercised"
    )
    archives = [p for p in tmp_path.iterdir() if p != audit_path]
    assert len(archives) == 1, (
        f"rotation should have produced exactly one archive sibling; "
        f"found {[p.name for p in archives]}"
    )
    # R12-16 — `_open_and_lock_with_toctou` MUST have been called twice
    # (once for initial open, once for post-rotation reopen). If
    # call_count is 1, the rotation branch did not execute.
    assert call_count["n"] == 2, (
        f"expected 2 calls to _open_and_lock_with_toctou "
        f"(initial + post-rotation reopen); got {call_count['n']}"
    )


def test_append_reopens_fd_after_rotation(tmp_path: Path) -> None:
    """When `maybe_rotate` returns True the writer must release the old
    fd (now pointing at the renamed archive) and reopen the fresh empty
    file. Tail verification then runs on size=0 (ADR-RT-006 step 1)."""
    audit_path = tmp_path / "hook-audit.jsonl"
    # Pre-create the audit file with a single well-formed record so the
    # writer's first acquire lands on a real file. The rotate mock then
    # simulates a rotation event.
    audit_path.write_text(
        '{"v":1,"ts":"2026-05-15T09:59:59.000Z","outcome":"pass"}\n',
        encoding="utf-8",
    )

    def fake_rotate(path: Path, fd: int | None = None) -> bool:
        # Simulate rotation: rename the existing file and create an
        # empty replacement so the writer's reopen lands on size=0.
        # (`fd` mirrors the real signature — the writer passes its
        # lock-owner fd for the Windows copy-truncate strategy.)
        archive = path.parent / "hook-audit-20260515-100000.jsonl"
        os.rename(path, archive)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        return True

    with patch.object(writer._rotate, "maybe_rotate", side_effect=fake_rotate):
        append(_ok_record(outcome="block"), audit_path=audit_path)

    # The fresh audit file contains only the new record.
    lines = _read_lines(audit_path)
    assert len(lines) == 1
    assert json.loads(lines[0])["outcome"] == "block"
    # The archive sibling contains the pre-rotation content untouched.
    archive = audit_path.parent / "hook-audit-20260515-100000.jsonl"
    assert archive.exists()
    archive_lines = archive.read_text(encoding="utf-8").splitlines()
    assert archive_lines == ['{"v":1,"ts":"2026-05-15T09:59:59.000Z","outcome":"pass"}']


def test_append_drives_real_rotation_with_small_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real-fs integration: drive the writer through a *real* rotation by
    monkeypatching the threshold to a tiny value. Mock only the external
    boundary (`_platform.spawn_detached`). Asserts the full seam:
    pre-rotation records land in the archive, post-rotation records land
    in the fresh empty file, the writer's post-rotation reopen acquires
    a new inode with verify_tail's size=0 short-circuit.

    Catches the failure mode the prior pure-mock tests missed: a bug in
    `_open_and_lock_with_toctou`'s second invocation after rotation
    (e.g. inode-mismatch loop firing pathologically on the fresh file)."""
    from gvm_hooks.audit import rotate as _rotate_mod

    audit_path = tmp_path / "hook-audit.jsonl"
    # Threshold low enough that 3-4 small records trigger rotation.
    monkeypatch.setattr(_rotate_mod, "AUDIT_ROTATE_THRESHOLD_BYTES", 256)

    with patch("gvm_hooks._platform.spawn_detached"):
        # Two pre-rotation records.
        append(_ok_record(ts="2026-05-15T10:00:00.000Z"), audit_path=audit_path)
        append(_ok_record(ts="2026-05-15T10:00:01.000Z"), audit_path=audit_path)
        pre_rotation_inode = os.stat(audit_path).st_ino

        # Pad with records until we cross the 256-byte threshold; the
        # next append's pre-write rotation check trips and rotates.
        i = 2
        while os.stat(audit_path).st_size < 256:
            append(
                _ok_record(ts=f"2026-05-15T10:00:0{i % 10}.000Z"),
                audit_path=audit_path,
            )
            i += 1

        # Trigger rotation: the next append sees size >= threshold,
        # rotates, then writes the new record into the fresh file.
        append(
            _ok_record(ts="2026-05-15T10:01:00.000Z", outcome="block"),
            audit_path=audit_path,
        )

    # Fresh inode at the live path.
    assert os.stat(audit_path).st_ino != pre_rotation_inode
    # Live file contains only the post-rotation record.
    live_lines = _read_lines(audit_path)
    assert len(live_lines) == 1
    assert json.loads(live_lines[0])["outcome"] == "block"
    assert json.loads(live_lines[0])["ts"] == "2026-05-15T10:01:00.000Z"
    # Exactly one archive sibling with the spec-mandated name shape,
    # containing the pre-rotation records.
    archives = [p for p in tmp_path.iterdir() if p != audit_path]
    assert len(archives) == 1
    archive_lines = archives[0].read_text(encoding="utf-8").splitlines()
    assert len(archive_lines) >= 2
    # First pre-rotation record's ts is preserved.
    assert json.loads(archive_lines[0])["ts"] == "2026-05-15T10:00:00.000Z"


def test_append_does_not_rotate_under_threshold_real_fs(tmp_path: Path) -> None:
    """Integration smoke: real `maybe_rotate` runs against a small file
    and is a no-op. Five appends, no archive sibling, tail still
    well-formed."""
    audit_path = tmp_path / "hook-audit.jsonl"
    for i in range(5):
        append(_ok_record(ts=f"2026-05-15T10:00:0{i}.000Z"), audit_path=audit_path)
    assert len(_read_lines(audit_path)) == 5
    # No archive sibling produced.
    siblings = [p for p in tmp_path.iterdir() if p.name != "hook-audit.jsonl"]
    assert siblings == []
