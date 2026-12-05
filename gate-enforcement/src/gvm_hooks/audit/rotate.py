"""Audit-log rotation — P3-C04.

Implements observability ADR-OB-005 step-for-step:

1. Trigger: if `os.stat(audit_path).st_size >= AUDIT_ROTATE_THRESHOLD_BYTES`,
   rotate inside the writer's existing lock window.
2. Synchronous step (rename to timestamped archive + create fresh empty
   file with O_WRONLY|O_CREAT|O_EXCL, mode 0600).
3. Spawn the detached `_compress` subprocess via `_platform.spawn_detached`.
   Wrapped in `try/except OSError` — rotation success is independent of
   compression success (Nygard: best-effort decoupled process). On spawn
   failure, log a single-line stderr warning and continue; the uncompressed
   `.jsonl` archive remains on disk for the operator.

The 100 MB threshold is the canonical single source of truth — `_platform.py`
imports it from here to derive the Windows lock range (DR6-IM-DUAL-25).
"""

from __future__ import annotations

import datetime as _dt
import os
import subprocess
import sys
from pathlib import Path

from gvm_hooks.errors import AuditCorruptError


# ADR-OB-005 part (1) — rotation threshold. Single declaration; `_platform.py`
# imports this constant to derive `_WIN_LOCK_RANGE_LENGTH_BYTES = threshold * 2`.
AUDIT_ROTATE_THRESHOLD_BYTES: int = 100 * 1024 * 1024  # 100 MB

# ADR-OB-005 part (2) — fresh-file creation flags. O_BINARY per R34 C-3
# (canonical rationale: `_platform.O_BINARY_FLAG`; restated inline —
# a top import of `_platform` here would be circular).
_FRESH_FILE_FLAGS: int = (
    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
)
_FRESH_FILE_MODE: int = 0o600

# Windows rotation strategy. `os.rename` fails on Windows for a path
# with an open handle — and the caller (the audit writer) holds exactly
# that: its own locked fd. `msvcrt` locks are also MANDATORY, so a
# second read handle cannot even copy the locked region. Rotation on
# Windows therefore goes THROUGH the lock-owner fd: copy to the
# archive, fsync, then `ftruncate(fd, 0)` — logrotate's "copytruncate"
# strategy. Loss-free because every appender holds the exclusive lock
# this runs under. POSIX keeps the atomic-rename shape below.
_USE_COPY_TRUNCATE: bool = sys.platform == "win32"

_COPY_CHUNK_BYTES: int = 1024 * 1024


def maybe_rotate(audit_path: Path, fd: int | None = None) -> bool:
    """Rotate `audit_path` when its size meets the threshold.

    MUST be called inside the writer's exclusive-lock window so that only
    the first writer through the gate sees the over-threshold file (per
    ADR-OB-005 — the rename inside the lock window makes double-rotation
    impossible).

    `fd` is the writer's lock-owner fd. Required on Windows
    (`_USE_COPY_TRUNCATE`), where rotation copies through that fd and
    truncates it in place; ignored on POSIX, where rotation renames the
    file out from under it.

    Returns ``True`` when rotation occurred (the writer must reopen its
    fd — on POSIX the original fd now points at the renamed archive;
    on Windows the reopen is redundant but harmless), ``False`` for the
    no-op under-threshold path.

    Sequence on trigger — shared steps:
        1. Stat current size.
        2. If below threshold → return ``False`` immediately.
        3. Build timestamped archive path (UTC, `YYYYMMDD-HHMMSS`).
        4. Platform rotation step (below).
        5. Spawn detached compressor for `archive_path`. On `OSError`,
           emit single-line stderr warning and continue — rotation
           success is independent of compression.
        6. Return ``True``.

    Step 4, POSIX (rename strategy):
        4a. `os.rename(audit_path → archive_path)` — atomic same-fs op.
        4b. Create fresh empty `audit_path` with mode 0600 (O_EXCL).

    Step 4, Windows (`_copy_truncate` strategy — see its docstring):
        4a. Copy the log to `archive_path` THROUGH the lock-owner `fd`.
        4b. fsync the archive, then `ftruncate(fd, 0)` in place.
    """
    try:
        st_size = os.stat(audit_path).st_size
    except FileNotFoundError:
        # First-ever write: nothing to rotate. The writer creates the
        # file under O_CREAT, so subsequent calls will see it.
        return False

    if st_size < AUDIT_ROTATE_THRESHOLD_BYTES:
        return False

    timestamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    archive_path = _resolve_archive_path(audit_path.parent, timestamp)

    if _USE_COPY_TRUNCATE:
        _copy_truncate(archive_path, fd)
    else:
        # `os.rename` on POSIX silently overwrites an existing target on the
        # same filesystem; we must guarantee the target name is unique BEFORE
        # the rename or a same-wall-second double rotation would clobber a
        # prior archive (Fagan: untested rotation branch; Nygard: archive
        # uniqueness is part of the rotation contract). `_resolve_archive_path`
        # appends `-1`, `-2`, ... if `hook-audit-<ts>.jsonl` already exists.
        os.rename(audit_path, archive_path)

        # Create the fresh empty file with O_EXCL — refuses to clobber an
        # existing file (would only happen on filesystem state corruption
        # since we just renamed away from this path under exclusive lock).
        fresh_fd = os.open(audit_path, _FRESH_FILE_FLAGS, _FRESH_FILE_MODE)
        os.close(fresh_fd)

    _spawn_compressor(archive_path)
    return True


def _copy_truncate(archive_path: Path, fd: int | None) -> None:
    """Windows rotation body: copy the audit log to `archive_path`
    through the lock-owner `fd`, then truncate `fd` in place.

    On any failure before the truncate, the partial archive is removed
    and the original audit file is undisturbed — the exception
    propagates so the writer's append raises rather than silently
    losing the rotation (`feedback_no_silent_allows`).
    """
    if fd is None:
        raise ValueError(
            "copy-truncate rotation requires the writer's lock-owner fd "
            "(a second handle cannot read the mandatorily-locked region)"
        )
    archive_fd = os.open(archive_path, _FRESH_FILE_FLAGS, _FRESH_FILE_MODE)
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        while chunk := os.read(fd, _COPY_CHUNK_BYTES):
            os.write(archive_fd, chunk)
        # Archive durability before the destructive truncate (Kleppmann:
        # never destroy the only copy before the new copy is on disk).
        os.fsync(archive_fd)
    except BaseException:
        # R34 I-3: a close failure here must not replace the root-cause
        # error (e.g. ENOSPC from the copy/fsync) — close best-effort,
        # then unlink the partial archive and re-raise the original.
        try:
            os.close(archive_fd)
        except OSError:
            pass  # best-effort; the in-flight exception is the signal
        try:
            archive_path.unlink(missing_ok=True)
        except OSError:
            # Same shadow-guard as the close above (R34 fix-cycle
            # verification): a cleanup unlink failure (AV/indexer
            # sharing violation on win32) must not replace the root
            # cause. A surviving partial archive is harmless — the
            # rotation raises loudly and the next attempt gets a fresh
            # collision-suffixed archive name.
            pass
        raise
    os.close(archive_fd)
    os.ftruncate(fd, 0)


# Hard cap on archive-name collision search (P3-C06 R11 C-3). Under
# adversarial filesystem conditions or a bug that keeps producing the
# current-second timestamp, an unbounded `while True` would loop forever
# while the caller holds the audit's exclusive lock — starving every
# other writer. 100 is well above the pragmatic <10 collision count and
# converts a livelock into a clean AuditCorruptError raise that the
# operator can diagnose (Nygard — bound every loop, raise on cap).
_ARCHIVE_NAME_COLLISION_CAP = 100


def _resolve_archive_path(parent: Path, timestamp: str) -> Path:
    """Return a non-existing archive path for the given timestamp.

    Same-wall-second double rotations (rare but possible under bursty
    write load) would otherwise collide and `os.rename` would silently
    overwrite a prior archive. Append `-1`, `-2`, ... until the name is
    unique. The bound on the loop is the filesystem's collision count
    within one second — pragmatically <10; hard-capped at
    `_ARCHIVE_NAME_COLLISION_CAP` (100) to prevent livelock under
    adversarial conditions. On cap exhaustion raises
    `AuditCorruptError(failing_check="archive-name-collision")`.
    """
    base = parent / f"hook-audit-{timestamp}.jsonl"
    if not base.exists():
        return base
    for suffix in range(1, _ARCHIVE_NAME_COLLISION_CAP + 1):
        candidate = parent / f"hook-audit-{timestamp}-{suffix}.jsonl"
        if not candidate.exists():
            return candidate
    raise AuditCorruptError(failing_check="archive-name-collision")


def _spawn_compressor(archive_path: Path) -> None:
    """Fire-and-forget detached compressor. ADR-OB-005 part (3):
    rotation has already succeeded; compression is best-effort. An
    `OSError` here (resource limits, interpreter not on PATH, restricted
    environment) is swallowed after a single-line stderr warning so the
    AuditCorruptError / AuditLockError contract of `writer.append` is
    not perturbed by a compression-spawn failure.

    `_platform` is imported lazily here to break the import cycle:
    `_platform` imports `AUDIT_ROTATE_THRESHOLD_BYTES` from this module
    at load time to derive the Windows lock range, so a top-level
    `from gvm_hooks import _platform` here would deadlock the import."""
    from gvm_hooks import _platform  # lazy — see docstring

    argv = [sys.executable, "-m", "gvm_hooks.audit._compress", str(archive_path)]
    # Spec says `try/except OSError`, but `subprocess.Popen` can also
    # raise `ValueError` (e.g. embedded NUL in argv) or `SubprocessError`
    # subclasses for related misconfigurations. The contract is "rotation
    # must not perturb append()'s declared raises" — widen the catch so
    # an operator-broke-their-Python-install signal degrades to the same
    # single-line warning instead of escaping into AuditCorruptError /
    # AuditLockError surface area (McConnell: narrow the failure mode
    # set deliberately; Nygard: every spawn failure mode is best-effort).
    try:
        _platform.spawn_detached(argv)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Single-line per Nygard "fail loud, not fail noisy". Operator
        # sees the archive remains uncompressed; data is intact.
        sys.stderr.write(
            f"gvm-hooks: rotation completed but background compress failed: "
            f"{exc}; archive {archive_path} remains uncompressed\n"
        )
