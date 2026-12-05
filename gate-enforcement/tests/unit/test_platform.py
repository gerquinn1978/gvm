"""Tests for P3-C01 platform-conditional concurrency primitives.

Per cross-cutting ADR-CC-004. POSIX path runs natively on macOS/Linux;
Windows path is exercised via mocks so the suite does not require running
on Windows.

TDD-2 boundary mocks: `fcntl`, `msvcrt`, `subprocess.Popen`, `sys.platform`.
All four are external boundaries (stdlib syscalls and process spawn).
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from gvm_hooks import _platform
from gvm_hooks.errors import AuditLockError


# --- Constants --------------------------------------------------------


def test_constants_present_and_correct_types() -> None:
    assert isinstance(_platform._POLL_INTERVAL_SECONDS, float)
    assert isinstance(_platform._POLL_DEADLINE_SECONDS, float)
    assert isinstance(_platform._WIN_LOCK_RANGE_LENGTH_BYTES, int)
    assert isinstance(_platform._WIN_LOCK_SAFETY_MARGIN_BYTES, int)
    assert _platform._POLL_INTERVAL_SECONDS > 0
    assert _platform._POLL_DEADLINE_SECONDS > _platform._POLL_INTERVAL_SECONDS
    assert (
        _platform._WIN_LOCK_RANGE_LENGTH_BYTES > _platform._WIN_LOCK_SAFETY_MARGIN_BYTES
    )


def test_win_lock_range_is_double_rotation_threshold() -> None:
    """Single-source-of-truth invariant per DR6-IM-DUAL-25.

    Asserts the DERIVATION (range = threshold × 2) against the canonical
    constant imported from `audit/rotate.py` — P3-C04 closes the forward-
    notes §P3-C04 migration by sourcing the threshold from its canonical
    module. The relationship is what matters; the absolute value is
    pinned separately in `test_rotate.py`.
    """
    from gvm_hooks.audit.rotate import AUDIT_ROTATE_THRESHOLD_BYTES

    assert _platform._WIN_LOCK_RANGE_LENGTH_BYTES == AUDIT_ROTATE_THRESHOLD_BYTES * 2


def test_module_exposes_canonical_surface() -> None:
    """ADR-CC-004 four-function surface + Cancellable Protocol."""
    for name in (
        "Cancellable",
        "acquire_exclusive_lock",
        "acquire_shared_lock",  # GE-N13 — added post P3-C04b
        "release_lock",
        "set_timeout",
        "spawn_detached",
    ):
        assert hasattr(_platform, name), f"missing public symbol: {name}"


# --- POSIX lock acquire / release ------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX lock path")
def test_acquire_release_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "lock.target"
    target.write_text("x")
    fd = os.open(str(target), os.O_RDWR)
    try:
        _platform.acquire_exclusive_lock(fd)
        _platform.release_lock(fd)
    finally:
        os.close(fd)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX lock path")
def test_acquire_blocks_when_held_then_times_out(tmp_path: Path) -> None:
    """Realistic-fixture variant — concurrency lock contention (TDD-3 domain 6).

    Holds the lock on fd1, attempts to acquire on fd2 of the same file,
    asserts TimeoutError raised within deadline + slack.
    """
    target = tmp_path / "lock.target"
    target.write_text("x")
    fd1 = os.open(str(target), os.O_RDWR)
    fd2 = os.open(str(target), os.O_RDWR)
    try:
        _platform.acquire_exclusive_lock(fd1)
        # Tighten deadline so the test runs fast — patch the module constant.
        tight_deadline = 0.2
        with patch.object(_platform, "_POLL_DEADLINE_SECONDS", tight_deadline):
            t0 = time.monotonic()
            with pytest.raises(TimeoutError):
                _platform.acquire_exclusive_lock(fd2)
            elapsed = time.monotonic() - t0
        # Bounds expressed RELATIVE to the patched deadline so the test
        # keeps tracking the contract if the deadline is ever changed.
        # Lower bound proves the lock was actually held for the deadline
        # (not a fast spurious failure); upper bound proves the poll loop
        # exits promptly after the deadline (not a runaway).
        assert tight_deadline * 0.9 <= elapsed < tight_deadline + 0.5, (
            f"elapsed={elapsed!r}, deadline={tight_deadline!r}"
        )
        _platform.release_lock(fd1)
    finally:
        os.close(fd1)
        os.close(fd2)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX lock path")
def test_release_after_no_acquire_does_not_raise(tmp_path: Path) -> None:
    """fcntl.flock(LOCK_UN) on an unlocked fd is a no-op on POSIX."""
    target = tmp_path / "lock.target"
    target.write_text("x")
    fd = os.open(str(target), os.O_RDWR)
    try:
        _platform.release_lock(fd)  # no exception
    finally:
        os.close(fd)


# --- set_timeout -----------------------------------------------------


def test_set_timeout_returns_object_with_cancel_method() -> None:
    handle = _platform.set_timeout(10.0, lambda: None)
    try:
        assert hasattr(handle, "cancel")
        assert callable(handle.cancel)
    finally:
        handle.cancel()


def test_set_timeout_invokes_callback_after_delay() -> None:
    flag = threading.Event()
    handle = _platform.set_timeout(0.05, flag.set)
    try:
        assert flag.wait(timeout=0.5), "callback was never invoked"
    finally:
        handle.cancel()


def test_set_timeout_cancel_prevents_callback() -> None:
    flag = threading.Event()
    handle = _platform.set_timeout(0.05, flag.set)
    handle.cancel()
    time.sleep(0.15)
    assert not flag.is_set(), "cancel did not prevent callback"


# --- Windows path (mocked) -------------------------------------------


def test_win_acquire_raises_audit_lock_error_when_file_too_large() -> None:
    """Windows precheck per ADR-CC-004: file size above lock range minus
    safety margin must refuse with AuditLockError naming the rotation
    threshold (so a misconfigured rotation step surfaces loudly)."""
    fake_msvcrt = MagicMock()
    fake_msvcrt.LK_NBLCK = 1
    fake_msvcrt.LK_UNLCK = 0

    fake_stat = MagicMock()
    # File size larger than range - margin (so precheck must refuse).
    too_large = (
        _platform._WIN_LOCK_RANGE_LENGTH_BYTES
        - _platform._WIN_LOCK_SAFETY_MARGIN_BYTES
        + 1
    )
    fake_stat.st_size = too_large

    with (
        patch.object(_platform, "_win_msvcrt", fake_msvcrt, create=True),
        patch("os.fstat", return_value=fake_stat),
    ):
        with pytest.raises(AuditLockError) as excinfo:
            _platform._win_acquire_exclusive_lock(fd=99)
    msg = str(excinfo.value)
    # Reference to the rotation threshold should appear in the diagnostic.
    assert "rotation" in msg.lower() or "100" in msg, f"unhelpful message: {msg!r}"


def test_spawn_detached_on_posix_uses_start_new_session() -> None:
    """POSIX spawn_detached must pass start_new_session=True, close_fds=True,
    and DEVNULL for all three stdio streams."""
    if sys.platform == "win32":
        pytest.skip("POSIX spawn_detached path")
    fake_popen = MagicMock()
    with patch("subprocess.Popen", fake_popen):
        _platform._posix_spawn_detached(["echo", "hi"])
    assert fake_popen.called
    args, kwargs = fake_popen.call_args
    assert args[0] == ["echo", "hi"]
    assert kwargs.get("start_new_session") is True
    assert kwargs.get("close_fds") is True
    assert kwargs.get("stdin") == subprocess.DEVNULL
    assert kwargs.get("stdout") == subprocess.DEVNULL
    assert kwargs.get("stderr") == subprocess.DEVNULL


def test_cancellable_protocol_structural_conformance() -> None:
    """Cancellable is a Protocol — anything with cancel() -> None satisfies it.
    The threading.Timer wrapper returned by set_timeout must satisfy it."""
    handle: _platform.Cancellable = _platform.set_timeout(10.0, lambda: None)
    try:
        # If this type-checks at runtime (no AttributeError), the Protocol
        # is satisfied structurally.
        result: Any = handle.cancel()
        assert result is None
    finally:
        pass  # already cancelled


# --- GE-N13 shared-lock primitive ---------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX LOCK_SH only")
def test_posix_shared_lock_admits_concurrent_holder(tmp_path: Path) -> None:
    """GE-N13: two POSIX `flock(LOCK_SH)` holders coexist; the second
    acquisition does NOT block. This is the OS-level contract `iter_records`
    relies on for read concurrency across Stop-hook predicates."""
    p = tmp_path / "f"
    p.write_text("x")
    fd_a = os.open(p, os.O_RDONLY)
    fd_b = os.open(p, os.O_RDONLY)
    try:
        _platform.acquire_shared_lock(fd_a)
        _platform.acquire_shared_lock(fd_b)
        _platform.release_lock(fd_a)
        _platform.release_lock(fd_b)
    finally:
        os.close(fd_a)
        os.close(fd_b)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX LOCK_SH only")
def test_posix_exclusive_lock_blocks_when_shared_held(tmp_path: Path) -> None:
    """A shared-lock holder blocks an exclusive-lock acquirer.
    Writers serialise against readers — the correctness invariant."""
    p = tmp_path / "f"
    p.write_text("x")
    fd_reader = os.open(p, os.O_RDONLY)
    fd_writer = os.open(p, os.O_RDONLY)
    try:
        _platform.acquire_shared_lock(fd_reader)
        # Exclusive acquire while shared is held must time out (the
        # poll-loop deadline is 5s; reduce by patching is unnecessary
        # — the assertion is that a TimeoutError fires, not on time).
        with pytest.raises(TimeoutError):
            _platform.acquire_exclusive_lock(fd_writer)
        _platform.release_lock(fd_reader)
        # Now the writer can acquire.
        _platform.acquire_exclusive_lock(fd_writer)
        _platform.release_lock(fd_writer)
    finally:
        os.close(fd_reader)
        os.close(fd_writer)
