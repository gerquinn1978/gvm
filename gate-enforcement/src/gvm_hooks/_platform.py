"""Platform-conditional concurrency primitives — P3-C01.

Per cross-cutting ADR-CC-004: a four-function surface plus a Cancellable
Protocol that abstracts POSIX (`fcntl.flock`) and Windows (`msvcrt.locking`)
behind one API. Stdlib only (GE-N3).

Dispatch happens at import time (branch decided once, not per call) so the
public symbols `acquire_exclusive_lock`, `release_lock`, and `spawn_detached`
bind directly to the platform implementations. `set_timeout` is platform-
agnostic — single implementation backed by `threading.Timer`.

Why polling, not signal-interrupt (POSIX): PEP 475 makes `fcntl.flock` auto-
retry on EINTR, so `signal.alarm` does not actually interrupt a blocking
acquire. Non-blocking acquire + poll loop is the only correct shape.

Why polling, not blocking (Windows): `msvcrt.locking` blocking mode is not
interruptible by `threading.Timer` (Timer fires in another thread; main
thread stays in the C call). Same poll shape as POSIX.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterator, Protocol, runtime_checkable

from gvm_hooks.audit.rotate import AUDIT_ROTATE_THRESHOLD_BYTES
from gvm_hooks.errors import AuditLockError


# --- Module-level constants ------------------------------------------
# Single source of truth (Hunt & Thomas DRY); spec-grade values per
# ADR-CC-004 + observability ADR-OB-005.

_POLL_INTERVAL_SECONDS: float = 0.01
_POLL_DEADLINE_SECONDS: float = 5.0

# Windows lock-range length is 2× the rotation threshold per DR6-IM-DUAL-25.
# Canonical declaration of the threshold lives in `audit/rotate.py`; this
# module derives the lock range from the imported constant so a future
# threshold change propagates without manual sync (closes the P3-C01 →
# P3-C04 forward-note migration).
_WIN_LOCK_RANGE_LENGTH_BYTES: int = AUDIT_ROTATE_THRESHOLD_BYTES * 2
_WIN_LOCK_SAFETY_MARGIN_BYTES: int = 1024 * 1024  # 1 MB headroom


# --- Cancellable protocol --------------------------------------------


@runtime_checkable
class Cancellable(Protocol):
    """Returned by `set_timeout`; lets callers abort a pending callback."""

    def cancel(self) -> None: ...


class _TimerHandle:
    """Wraps `threading.Timer` to satisfy the Cancellable protocol.

    The timer thread is daemonic so a hung callback does not block
    interpreter shutdown.
    """

    def __init__(self, timer: threading.Timer) -> None:
        self._timer = timer

    def cancel(self) -> None:
        self._timer.cancel()


def set_timeout(seconds: float, callback: Callable[[], None]) -> Cancellable:
    """Schedule `callback` to fire on a daemon background thread after
    `seconds`. The returned handle's `cancel()` aborts the pending call."""
    timer = threading.Timer(seconds, callback)
    timer.daemon = True
    timer.start()
    return _TimerHandle(timer)


# --- POSIX path ------------------------------------------------------

if sys.platform != "win32":
    import fcntl as _posix_fcntl

    def _posix_acquire_shared_lock(fd: int) -> None:
        """Non-blocking shared lock + poll loop. Multiple shared-lock
        holders can coexist; a pending exclusive-lock acquire blocks
        until every shared holder releases. Per GE-N13 — readers
        (`iter_records`) hold this; writers (`append`) hold LOCK_EX."""
        deadline = time.monotonic() + _POLL_DEADLINE_SECONDS
        while True:
            try:
                _posix_fcntl.flock(fd, _posix_fcntl.LOCK_SH | _posix_fcntl.LOCK_NB)
                return
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"could not acquire shared lock within "
                        f"{_POLL_DEADLINE_SECONDS}s"
                    )
                time.sleep(_POLL_INTERVAL_SECONDS)

    def _posix_acquire_exclusive_lock(fd: int) -> None:
        """Non-blocking exclusive lock + poll loop. Raises TimeoutError
        once the monotonic deadline elapses (PEP 475 rationale: blocking
        flock is non-interruptible)."""
        deadline = time.monotonic() + _POLL_DEADLINE_SECONDS
        while True:
            try:
                _posix_fcntl.flock(fd, _posix_fcntl.LOCK_EX | _posix_fcntl.LOCK_NB)
                return
            except BlockingIOError:
                # Check deadline BEFORE sleeping so the final sleep does
                # not push us past the budget.
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"could not acquire exclusive lock within "
                        f"{_POLL_DEADLINE_SECONDS}s"
                    )
                time.sleep(_POLL_INTERVAL_SECONDS)

    def _posix_release_lock(fd: int) -> None:
        _posix_fcntl.flock(fd, _posix_fcntl.LOCK_UN)

    def _posix_spawn_detached(argv: list[str]) -> None:
        """Fire-and-forget detached child. `start_new_session=True` makes
        the child its own process group leader; signals to the parent
        do not propagate."""
        subprocess.Popen(
            argv,
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


# --- Windows path ----------------------------------------------------
# Always defined (mock-testable from POSIX); imports of `msvcrt` are
# guarded so import on POSIX does not blow up.

if sys.platform == "win32":
    import msvcrt as _win_msvcrt
else:
    _win_msvcrt = None  # type: ignore[assignment]


def _win_acquire_shared_lock(fd: int) -> None:
    """Windows fallback: `msvcrt.locking` only supports exclusive byte-
    range locks; there is no `LK_NBLCK_SH` equivalent in the stdlib.
    For GE-N13's read-concurrency goal we would need `LockFileEx` via
    ctypes (LOCKFILE_FAIL_IMMEDIATELY without LOCKFILE_EXCLUSIVE_LOCK).
    v1: degrade gracefully to the exclusive lock on Windows — readers
    serialise against each other on Windows, but writers still serialise
    against readers (the correctness invariant). Documented asymmetry;
    surface as a Surfaced Requirement for a future Windows-port chunk.
    """
    _win_acquire_exclusive_lock(fd)


def _win_acquire_exclusive_lock(fd: int) -> None:
    """Windows non-blocking byte-range lock over a fixed 2× rotation-
    threshold range starting at offset 0. Polls on contention. Refuses
    with `AuditLockError` if the file has grown beyond the lock range
    minus the safety margin — this catches a misconfigured rotation
    step (without it, appends past the lock range silently lose the
    concurrency guarantee)."""
    if _win_msvcrt is None:  # pragma: no cover — POSIX path takes the dispatch
        raise RuntimeError("Windows lock path called on non-Windows platform")

    st_size = os.fstat(fd).st_size
    safe_ceiling = _WIN_LOCK_RANGE_LENGTH_BYTES - _WIN_LOCK_SAFETY_MARGIN_BYTES
    if st_size > safe_ceiling:
        raise AuditLockError(
            f"audit-log size {st_size} exceeds safe Windows lock ceiling "
            f"({safe_ceiling}); rotation threshold is "
            f"{AUDIT_ROTATE_THRESHOLD_BYTES} bytes — "
            f"check that audit rotation is configured"
        )

    deadline = time.monotonic() + _POLL_DEADLINE_SECONDS
    while True:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            _win_msvcrt.locking(fd, _win_msvcrt.LK_NBLCK, _WIN_LOCK_RANGE_LENGTH_BYTES)
            return
        except (OSError, BlockingIOError):
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"could not acquire Windows byte-range lock within "
                    f"{_POLL_DEADLINE_SECONDS}s"
                )
            time.sleep(_POLL_INTERVAL_SECONDS)


def _win_release_lock(fd: int) -> None:
    if _win_msvcrt is None:  # pragma: no cover
        raise RuntimeError("Windows lock path called on non-Windows platform")
    os.lseek(fd, 0, os.SEEK_SET)
    _win_msvcrt.locking(fd, _win_msvcrt.LK_UNLCK, _WIN_LOCK_RANGE_LENGTH_BYTES)


def _win_spawn_detached(argv: list[str]) -> None:
    """Windows-only: combine DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP
    so the child survives parent exit and is fully decoupled."""
    detached = getattr(subprocess, "DETACHED_PROCESS", 0)
    new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        argv,
        creationflags=detached | new_group,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# --- Import-time dispatch --------------------------------------------

if sys.platform == "win32":
    acquire_exclusive_lock = _win_acquire_exclusive_lock
    acquire_shared_lock = _win_acquire_shared_lock
    release_lock = _win_release_lock
    spawn_detached = _win_spawn_detached
else:
    acquire_exclusive_lock = _posix_acquire_exclusive_lock  # type: ignore[assignment]
    acquire_shared_lock = _posix_acquire_shared_lock  # type: ignore[assignment]
    release_lock = _posix_release_lock  # type: ignore[assignment]
    spawn_detached = _posix_spawn_detached  # type: ignore[assignment]


# --- Mutation-lock strategy ------------------------------------------
# The POSIX mutation shape — lock the data file itself, atomic-replace
# it inside the lock window — breaks twice on Windows: `msvcrt`
# byte-range locks are MANDATORY (a second handle cannot even read the
# locked region), and `os.replace`/`os.rename` fail on any path with an
# open handle (CRT opens lack FILE_SHARE_DELETE). Read-modify-write
# artefacts (skill registry, accept-stale override store) therefore
# lock a `<name>.lock` sidecar on Windows: the data file stays
# handle-free during `os.replace`, and processes waiting on the lock
# hold only the sidecar open. POSIX keeps the proven
# lock-the-data-file flow; consumers branch on this flag.

USE_SIDECAR_MUTATION_LOCK: bool = sys.platform == "win32"

# R34 C-3 — raw `os.open` on Windows defaults to CRT TEXT mode (unlike
# the builtin `open()`, whose io.FileIO forces O_BINARY — verified
# against CPython Modules/_io/fileio.c). Text-mode fds translate line
# endings and treat 0x1A as EOF, corrupting every byte-offset
# computation a locked fd relies on (tail scans, size thresholds,
# msvcrt byte-range locks). EVERY Windows-live `os.open` must carry
# this flag. Canonical declaration; `audit/writer.py`, `audit/rotate.py`
# and `_atomic.py` restate `getattr(os, "O_BINARY", 0)` inline because a
# top-level import of this module from `audit/rotate.py` would be
# circular (this module imports its rotation threshold) and `_atomic.py`
# is deliberately dependency-free.
O_BINARY_FLAG: int = getattr(os, "O_BINARY", 0)


def lockable_read_flags() -> int:
    """`os.open` flags for a READ handle that will hold a `_platform` lock.

    CRT `_locking` requires the fd be open with WRITE access, so on
    Windows a lock-holding handle must be `O_RDWR` even when the caller
    only reads through it. POSIX `flock` has no such requirement — stay
    `O_RDONLY` there so read-only files remain queryable. The Windows
    flags carry `O_BINARY` (R34 C-3 — see `O_BINARY_FLAG`). Evaluated at
    call time (not import) so tests can flip `sys.platform`.
    """
    if sys.platform == "win32":
        return os.O_RDWR | getattr(os, "O_BINARY", 0)
    return os.O_RDONLY


def lockable_read_mode() -> str:
    """`open()` mode-string equivalent of `lockable_read_flags`."""
    return "r+b" if sys.platform == "win32" else "rb"


@contextlib.contextmanager
def sidecar_exclusive_lock(data_path: Path, *, mode: int = 0o600) -> Iterator[None]:
    """Hold the exclusive lock on `data_path`'s `<name>.lock` sidecar.

    The sidecar is created if absent and never deleted — deleting it
    would let a late-arriving process lock a fresh inode while an
    earlier holder still owns the old one (the classic unlink-vs-lock
    race). The data file itself is never opened here, so callers may
    freely `os.replace` it inside the context on any platform.
    Raises the platform acquire's `TimeoutError` on deadline
    exhaustion, unacquired (no partial state to release).
    """
    lock_path = data_path.with_name(data_path.name + ".lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, mode)
    try:
        acquire_exclusive_lock(fd)
        try:
            yield
        finally:
            # Shadow guard (P3-C02 I-1 pattern; R34 I-2): when the body
            # raised, a release failure must not replace the original
            # diagnostic — release best-effort and let the in-flight
            # exception propagate. On clean exit a release failure IS
            # the signal and propagates. The outer finally still closes
            # the fd either way (POSIX flock also releases on close).
            if sys.exc_info()[0] is not None:
                try:
                    release_lock(fd)
                except OSError:
                    pass
            else:
                release_lock(fd)
    finally:
        os.close(fd)


__all__ = [
    "Cancellable",
    "O_BINARY_FLAG",
    "USE_SIDECAR_MUTATION_LOCK",
    "acquire_exclusive_lock",
    "acquire_shared_lock",
    "lockable_read_flags",
    "lockable_read_mode",
    "release_lock",
    "set_timeout",
    "sidecar_exclusive_lock",
    "spawn_detached",
]
