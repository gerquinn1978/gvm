"""Production audit-log writer (P3-C02).

Implements runtime-substrate ADR-RT-006 step-for-step:
lock → bounded TOCTOU re-stat → verify_tail → write → fsync → release.

Replaces the P1-C05 open/write/close stub via Fowler's Replace
Algorithm. The user-facing surface (`append(record, audit_path=...)`)
is unchanged; behaviour is now spec-compliant.

The retry policy (5× backoff per ADR-RT-007) is NOT implemented here —
P3-C03 wraps the `_platform.acquire_exclusive_lock` call site. This
chunk converts a single `TimeoutError` into `AuditLockError`; the retry
loop slots in around the conversion when P3-C03 lands (forward-note).
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gvm_hooks import _platform
from gvm_hooks.audit import rotate as _rotate
from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES, REQUIRED_TAIL_FIELDS
from gvm_hooks.errors import AuditCorruptError, AuditLockError

# Spec note (ADR-RT-006 step 1 names O_WRONLY, but step 4 invokes
# verify_tail(fd) which reads from the same fd — a spec-internal
# contradiction). Resolution: O_RDWR. The append semantics still come
# from O_APPEND; mode 0600 is unchanged. Surfaced as a spec-clarification
# candidate for a future runtime-substrate Changelog row.
# O_BINARY per R34 C-3 (canonical rationale: `_platform.O_BINARY_FLAG`):
# verify_tail's backward lseek scan and the msvcrt byte-range lock both
# assume binary offsets — CRT text mode would silently corrupt them.
_OPEN_FLAGS = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
_FILE_MODE = 0o600

# verify_tail's backwards-scan reads from EOF in chunks of this size,
# walking backwards until the newline preceding the last line is found
# (or the file start is reached). Window-size-independent (P9-C04): the
# algorithm correctly identifies the last line regardless of record
# size. The 4 KB chunk is a compromise between syscall amortisation
# (one read covers a typical record) and worst-case memory (a 1 MB
# single-record file needs ~256 reads to scan back through).
_BACKWARDS_SCAN_CHUNK_BYTES = 4096

# DR3-C16 / spec ADR-RT-006 step 3: bounded TOCTOU re-stat loop. Cap
# prevents pathological rotation churn from looping forever. Three
# iterations covers the (already astronomically unlikely) case of two
# rotations in the lock-acquire window.
_TOCTOU_RESTAT_CAP = 3

# verify_tail step 7 — required keys for the integrity-load-bearing trio.
# Single source: `audit/outcomes.REQUIRED_TAIL_FIELDS` (P3-C06 R11 A-2 fix —
# the tuple lives alongside AUDIT_RECORD_FIELDS / KNOWN_OUTCOMES so schema
# drift surfaces in one module).
_REQUIRED_TAIL_FIELDS = REQUIRED_TAIL_FIELDS

# ADR-RT-007 outer retry policy. The inner `_platform.acquire_exclusive_lock`
# poll loop owns the per-attempt deadline (default 500ms). This module
# retries up to MAX_ATTEMPTS times with BACKOFF_SECONDS between attempts.
# Worst-case wall-clock = 5 × 500ms + 4 × 20ms ≈ 2.58s before user-visible
# BLOCK. Constants module-level + named so spec drift surfaces in tests.
_LOCK_RETRY_MAX_ATTEMPTS: int = 5
_LOCK_RETRY_BACKOFF_SECONDS: float = 0.020


def append(record: Mapping[str, Any], *, audit_path: Path) -> None:
    """Append `record` as a single JSONL line to `audit_path`.

    Sequence per ADR-RT-006: lock-write-fsync-unlock with bounded
    TOCTOU re-stat and pre-write tail integrity check. Raises:

    - ``ValueError`` — record missing/unknown ``outcome`` or
      non-serialisable.
    - ``AuditLockError`` — `_platform` lock acquisition exceeded its
      deadline (P3-C03 will wrap this with retry).
    - ``AuditCorruptError`` — tail check failed OR rotation churn
      exhausted the re-stat cap.
    """
    _validate_outcome(record, audit_path)
    line_bytes = _encode_record(record, audit_path)

    audit_path.parent.mkdir(parents=True, exist_ok=True)

    fd = _open_and_lock_with_toctou(audit_path)
    # Split clean/error paths so a raise from `release_lock` cannot
    # shadow the in-flight exception (Python finally semantics:
    # re-raise inside finally replaces the active exception). I-1
    # from P3-C02 pass-1 review. The clean path lets release errors
    # propagate; the error path best-effort-releases and re-raises
    # the original exception with its full diagnostic intact.
    try:
        # ADR-OB-005 part (1): rotation trigger inside the lock window,
        # AFTER TOCTOU re-stat and BEFORE verify_tail / write. On
        # rotation the original fd points at the just-renamed archive,
        # so reopen the fresh empty file under the same TOCTOU + lock
        # semantics. verify_tail then runs on the new (empty) file,
        # which is the size=0 short-circuit (ADR-RT-006 step 1).
        if _rotate.maybe_rotate(audit_path, fd=fd):
            # P3-C06 R12-4: stash the old fd in a local AND clear the
            # outer `fd` to the sentinel BEFORE the release+close try/
            # finally. If `_platform.release_lock(old_fd)` raises, the
            # finally still closes `old_fd`, but the outer `fd` is
            # already -1 — so the `except BaseException` handler below
            # won't double-close. The prior fix only handled the case
            # where `_open_and_lock_with_toctou` raised; release_lock
            # raising in the same branch shadowed the diagnostic with
            # OSError(EBADF) (R12 blind-C finding F-2).
            old_fd = fd
            fd = -1
            try:
                _platform.release_lock(old_fd)
            except (
                OSError
            ):  # R12-15: narrow from `Exception` — only swallow OS-edge failures.
                pass  # best-effort; about to close the fd anyway
            finally:
                os.close(old_fd)
            fd = _open_and_lock_with_toctou(audit_path)
        verify_tail(fd)
        os.write(fd, line_bytes + b"\n")
        os.fsync(fd)
    except BaseException:
        if fd >= 0:  # P3-C06 R11 C-1: skip cleanup on the stale-fd sentinel.
            try:
                _platform.release_lock(fd)
            except OSError:  # R12-15: narrow from `Exception`.
                pass  # best-effort; original exception is the consumer's signal
            os.close(fd)
        raise
    else:
        try:
            _platform.release_lock(fd)
        finally:
            os.close(fd)


def _safe_read_at(fd: int, offset: int, count: int) -> bytes:
    """Read ``count`` bytes at absolute ``offset`` from ``fd``.

    Wraps the `lseek + read` pair with EINTR-retry-once + OSError
    translation to ``AuditCorruptError(failing_check="read-failed")`` so
    every backwards-scan read shares one error-translation policy.
    """
    try:
        os.lseek(fd, offset, os.SEEK_SET)
        return os.read(fd, count)
    except InterruptedError:
        # R10 M-5 (Fagan): defensive dead branch. PEP 475 (Python 3.5+)
        # auto-retries `os.read` on EINTR at the C level, so this handler
        # is unreachable on any compliant CPython. Retained as a belt-and-
        # braces guard for non-PEP-475 interpreters (e.g. PyPy variants)
        # rather than removed entirely — if it ever fires the second
        # attempt is the documented retry policy.
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            return os.read(fd, count)
        except OSError as exc:
            raise AuditCorruptError(failing_check="read-failed") from exc
    except OSError as exc:
        raise AuditCorruptError(failing_check="read-failed") from exc


def _read_last_line_bytes(fd: int, size: int) -> bytes:
    """Return the bytes of the last line of an audit file (EXCLUDING the
    trailing ``\\n``).

    The caller has already verified ``size > 0`` and that the file ends
    with ``\\n``. The scan reads backwards from ``size - 1`` (skipping the
    trailing newline) in ``_BACKWARDS_SCAN_CHUNK_BYTES`` chunks until
    either (a) a ``\\n`` is found in the read buffer — that newline is
    the boundary preceding the last line; or (b) the file start is
    reached — the entire file content (minus the trailing newline) is
    the last line.

    Window-size-independent. The legacy 64 KB window assumed records fit
    in the window; this scan walks back until the actual boundary is
    found regardless of record size.
    """
    # Skip the trailing `\n` — the caller verified its presence at
    # byte (size - 1). The last line spans [boundary_end, size - 1).
    end_exclusive = size - 1
    if end_exclusive == 0:
        # File is exactly one byte (the trailing `\n`). The "last line"
        # is empty — caller treats this as `missing-trailing-newline`.
        return b""

    pos = end_exclusive  # walk backwards from here
    accumulated = b""    # bytes of the last line, in reverse-read order
    while pos > 0:
        chunk_start = max(0, pos - _BACKWARDS_SCAN_CHUNK_BYTES)
        chunk_len = pos - chunk_start
        chunk = _safe_read_at(fd, chunk_start, chunk_len)
        nl = chunk.rfind(b"\n")
        if nl != -1:
            # Boundary found. Last line = bytes after this `\n` in the
            # current chunk + everything already accumulated (in order).
            return chunk[nl + 1 :] + accumulated
        # No newline in this chunk — the last line spans further back.
        accumulated = chunk + accumulated
        pos = chunk_start
    # Reached file start without finding a prior newline → the entire
    # file content (minus the trailing `\n`) is one giant last line.
    return accumulated


def verify_tail(fd: int) -> None:
    """Validate the tail of the audit log per ADR-RT-006 verify_tail.

    Returns silently when the tail is well-formed (or the file is empty).
    Raises ``AuditCorruptError`` with a discriminating ``failing_check``
    string when any algorithm step detects corruption.

    P9-C04: the algorithm is window-size-independent. The legacy 64 KB
    window-read + split could not handle records larger than 64 KB
    (`fire`-written PostToolUse:Write records routinely exceed this
    when mirroring large file bodies). The fix replaces the fixed
    window with a backwards-from-EOF scan that locates the actual last
    line regardless of record size (Kleppmann *DDIA* Ch. 7 — durability
    checks must be data-shape-independent).
    """
    size = os.fstat(fd).st_size
    if size == 0:
        return  # step 1: empty file is OK

    # step 4 — last byte must be `\n`. Read it first (cheap) so a
    # malformed tail short-circuits before the backwards scan.
    last_byte = _safe_read_at(fd, size - 1, 1)
    if last_byte != b"\n":
        raise AuditCorruptError(failing_check="missing-trailing-newline")

    last_line = _read_last_line_bytes(fd, size)
    if not last_line:
        # Tail is just a bare `\n` or a run of empty lines — same
        # corruption mode as the legacy "no non-empty segments" branch.
        raise AuditCorruptError(failing_check="missing-trailing-newline")

    try:
        parsed = json.loads(last_line)
    except json.JSONDecodeError as exc:
        raise AuditCorruptError(failing_check="json-decode") from exc
    except UnicodeDecodeError as exc:
        # R10 I-2 (TDD-3 parsing-domain — mixed encodings): a non-UTF-8
        # byte in the last line (e.g. a Latin-1 `\xe9`) raises
        # UnicodeDecodeError from `json.loads`'s implicit decode. This
        # is the same defect class as a JSON syntax error — a foreign
        # encoding from a hand-edit or tampering. Translate to
        # `json-decode` so consumers see one consistent failing_check
        # for all "tail not parseable as UTF-8 JSON" cases.
        raise AuditCorruptError(failing_check="json-decode") from exc

    if not isinstance(parsed, dict):  # step 7 (non-dict)
        raise AuditCorruptError(failing_check="shape")
    # First-missing-wins per `_REQUIRED_TAIL_FIELDS` iteration order
    # (P3-C06: operator needs to see WHICH field tripped, not a generic
    # "shape" code). Order is deterministic — declared as a tuple, not
    # a set.
    for required in _REQUIRED_TAIL_FIELDS:
        if required not in parsed:
            raise AuditCorruptError(failing_check=f"shape:missing-{required}")
    # outcome must be a string before the membership check — an integer
    # or list outcome is a shape failure, not an unknown-outcome failure.
    # M-3 from P3-C02 pass-1 review (diagnostic clarity).
    if not isinstance(parsed["outcome"], str):
        raise AuditCorruptError(failing_check="shape")
    if parsed["outcome"] not in KNOWN_OUTCOMES:
        raise AuditCorruptError(failing_check="unknown-outcome")


def _validate_outcome(record: Mapping[str, Any], audit_path: Path) -> None:
    """Pre-write outcome guard (Fagan author-prep — fail before any
    syscall on producer-side bugs)."""
    if "outcome" not in record:
        raise ValueError(
            f"audit record missing required 'outcome' field for {audit_path}; "
            f"see observability \u00a75.1 (15-field schema)."
        )
    outcome = record["outcome"]
    if outcome not in KNOWN_OUTCOMES:
        raise ValueError(
            f"audit record outcome {outcome!r} not in KNOWN_OUTCOMES; "
            f"see audit/outcomes.py (single-source enum)."
        )


def _encode_record(record: Mapping[str, Any], audit_path: Path) -> bytes:
    """Serialise the record to bytes; wrap TypeError as a typed
    ValueError naming the audit path (consistent with P1-C05's
    boundary-error wrap)."""
    try:
        line = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
    except TypeError as exc:
        raise ValueError(
            f"non-serialisable audit record for {audit_path}: {exc}"
        ) from exc
    return line.encode("utf-8")


def _open_and_lock_with_toctou(audit_path: Path) -> int:
    """Open the audit path, acquire the exclusive lock, and re-stat to
    detect rotation between open and lock. On inode mismatch, close +
    re-open + re-lock; bounded by `_TOCTOU_RESTAT_CAP` iterations.

    Returns the fd holding the lock on the live file. Raises
    `AuditLockError` on deadline; `AuditCorruptError(rotation-churn)`
    on cap exhaustion.
    """
    for _ in range(_TOCTOU_RESTAT_CAP):
        fd = os.open(audit_path, _OPEN_FLAGS, _FILE_MODE)
        try:
            _acquire_with_retry(fd, audit_path)
        except BaseException:
            os.close(fd)
            raise

        if os.fstat(fd).st_ino == os.stat(audit_path).st_ino:
            return fd

        # Rotation happened between open and lock; release and retry.
        # P3-C06 R11 C-2: wrap in try/finally so a release_lock raise
        # cannot prevent the fd from being closed. Without this, each
        # mismatch iteration would leak both the fd and the lock until
        # GC eventually closes the fd — and across _TOCTOU_RESTAT_CAP
        # iterations the framework could leak up to 3 fds + 3 held
        # locks before raising rotation-churn.
        try:
            _platform.release_lock(fd)
        except OSError:  # R12-11/R12-15: narrow from `Exception` so KeyboardInterrupt / SystemExit propagate; only OS-edge failures swallowed.
            pass  # best-effort; we're about to close the fd anyway
        finally:
            os.close(fd)

    raise AuditCorruptError(failing_check="rotation-churn")


def _acquire_with_retry(fd: int, audit_path: Path) -> None:
    """ADR-RT-007 outer retry. Calls `_platform.acquire_exclusive_lock`
    up to `_LOCK_RETRY_MAX_ATTEMPTS` times with `_LOCK_RETRY_BACKOFF_SECONDS`
    backoff. On exhaustion raises `AuditLockError` naming the audit path,
    chained from the final `TimeoutError` to preserve the inner-deadline
    diagnostic. Acquires on the SAME fd across attempts — rotation handling
    belongs to the caller's TOCTOU loop, not here."""
    last_exc: TimeoutError | None = None
    for attempt in range(_LOCK_RETRY_MAX_ATTEMPTS):
        try:
            _platform.acquire_exclusive_lock(fd)
            return
        except TimeoutError as exc:
            last_exc = exc
            if attempt < _LOCK_RETRY_MAX_ATTEMPTS - 1:
                time.sleep(_LOCK_RETRY_BACKOFF_SECONDS)
    raise AuditLockError(
        f"could not acquire exclusive lock on {audit_path} after "
        f"{_LOCK_RETRY_MAX_ATTEMPTS} attempts: {last_exc}"
    ) from last_exc
