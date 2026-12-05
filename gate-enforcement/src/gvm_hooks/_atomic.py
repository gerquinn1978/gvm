"""Shared atomic-write primitive (P9-C03 — Hunt & Thomas DRY closure).

Extracted from `registry._atomic_write` (P2-C04) and
`__main__._atomic_write_text` (P2-C07), which were near-duplicates of the
same Kleppmann *DDIA* Ch. 7 durability recipe:

    open temp → write body → fsync file → close → rename → fsync parent dir

The directory fsync is what makes the rename durable — a rename is not
durable until the directory entry itself is flushed (Kleppmann). Without
it, a crash between the rename completing in-memory and the directory
being written can leave the old file visible after recovery.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# R34 C-2 — Windows sharing-violation retry budget. Unlocked readers
# (`registry.load_registry` on every dispatch, `consumer_block.
# load_overrides` in the consumer poll loop) open the data file via
# `open()`/`Path.read_bytes()`, which on Windows goes through CRT
# `_wopen` WITHOUT `FILE_SHARE_DELETE` (verified against CPython
# Modules/_io/fileio.c) — so while a reader's sub-millisecond handle is
# open, `os.replace` onto that path fails with a sharing violation
# (`PermissionError`). The writer polls within a bounded deadline; on
# exhaustion the error propagates (no silent lost update).
_REPLACE_RETRY_INTERVAL_SECONDS: float = 0.005
_REPLACE_RETRY_DEADLINE_SECONDS: float = 2.0


def _replace_with_retry(tmp_path: Path, path: Path) -> None:
    """`os.replace` with a bounded retry on Windows sharing violations.

    POSIX: rename never contends with open readers — single attempt.
    Windows: retry on `PermissionError` until the deadline, then raise
    the last error. Platform checked at call time (testable from POSIX).
    """
    if sys.platform != "win32":
        os.replace(tmp_path, path)
        return
    deadline = time.monotonic() + _REPLACE_RETRY_DEADLINE_SECONDS
    while True:
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_REPLACE_RETRY_INTERVAL_SECONDS)


def atomic_write_bytes(
    path: Path, body: bytes, *, mode: int = 0o600
) -> None:
    """Write `body` to `path` atomically with full POSIX durability.

    Steps (Kleppmann *DDIA* Ch. 7):
      1. Open `<path>.tmp` with the requested mode.
      2. Write `body` and fsync the file fd.
      3. Close the file fd.
      4. `os.replace(tmp, path)` — atomic on POSIX, atomic-on-Windows for
         the destination-already-exists case.
      5. Open the parent directory and fsync it — closes the POSIX
         durability gap.

    Failure contract (R10 C-1 — Kleppmann partial-failure mode):
      - Failures BEFORE `os.replace` (open, write, fsync, close, replace
        itself): the tmp file is unlinked (`missing_ok=True`) and the
        original `path` is undisturbed. Exception propagates.
      - Failures AFTER `os.replace` (parent-directory open or fsync): the
        rename has already committed. `path` contains `body`. Such
        failures are swallowed (best-effort durability on the directory
        entry) with a `gvm-hooks: dir fsync failed` warning to stderr.
        Callers MUST NOT retry the write — the data is already in place.
    """
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    # O_BINARY per R34 C-3 (canonical rationale: `_platform.O_BINARY_FLAG`;
    # restated inline — this module is deliberately dependency-free):
    # CRT text mode would LF→CRLF-translate the body on Windows, so the
    # bytes on disk would not be the bytes the caller hashed/serialised.
    fd = os.open(
        tmp_path,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0),
        mode,
    )
    try:
        try:
            os.write(fd, body)
            os.fsync(fd)
        finally:
            os.close(fd)
        _replace_with_retry(tmp_path, path)
    except BaseException:
        # McConnell defensive: leave no detectable trace of a failed atomic
        # write. `missing_ok=True` expresses "remove if exists; do nothing
        # otherwise" without branching on a flag.
        tmp_path.unlink(missing_ok=True)
        raise
    # Post-rename dir fsync: best-effort. The rename has committed; the
    # data IS at `path`. If the dir-fsync raises (read-only mount, EROFS,
    # ENOMEM, EPERM), surface a warning but do NOT re-raise — re-raising
    # would tell a caller the write failed when in fact it succeeded,
    # inviting a retry that would either clobber a concurrent writer or
    # double-write. Best-effort dir-entry durability is the documented
    # trade-off.
    if sys.platform == "win32":
        # Directory fsync is a POSIX durability concept. Windows cannot
        # open a directory via os.open AT ALL, so attempting it would
        # emit the warning below on EVERY write (hook stderr reaches the
        # user). NTFS journals the rename's metadata; skipping is the
        # platform equivalent of best-effort — a documented no-op, not a
        # suppressed error.
        return
    try:
        dir_fd = os.open(str(path.parent), os.O_RDONLY)
    except OSError as exc:
        sys.stderr.write(
            f"gvm-hooks: dir fsync failed (open): {exc!r} "
            f"(rename committed; file is at {path})\n"
        )
        return
    try:
        try:
            os.fsync(dir_fd)
        except OSError as exc:
            sys.stderr.write(
                f"gvm-hooks: dir fsync failed (fsync): {exc!r} "
                f"(rename committed; file is at {path})\n"
            )
    finally:
        os.close(dir_fd)
