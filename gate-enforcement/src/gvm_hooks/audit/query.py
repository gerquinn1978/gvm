"""Streaming audit-log query API — P3-C04b.

Implements observability ADR-OB-002: `iter_records(audit_path, **filters)`
opens the audit log, reads it line-by-line, parses each line as JSON, and
yields records matching the seven keyword filters from the ADR's table.

Malformed JSON lines are logged ONCE to stderr (per Nygard "fail loud
not noisy") and SKIPPED — read-time integrity is best-effort. Write-time
integrity is enforced by GE-N8 (`verify_tail` in `audit/writer.py`).

DR6-C11 + GE-N13: callers on the dispatch path pass `acquire_lock=True`
to hold a SHARED lock during iteration. Multiple concurrent readers
coexist (Stop-hook predicates, drift, status, tail-check can iterate
in parallel without serialising against each other); a concurrent
writer's exclusive-lock acquire blocks until every reader has released.
Offline analysis callers pass `acquire_lock=False` (the default) for
zero-lock-cost reads when concurrent writers are not a concern.

Windows: `msvcrt.locking` lacks a shared-lock primitive; the Windows
path degrades to the exclusive lock — readers serialise against each
other on Windows but writers still serialise against readers (the
correctness invariant holds). See `_platform._win_acquire_shared_lock`
docstring for the LockFileEx-via-ctypes upgrade path.

v1 schema note: P6-C07 ships the frozen `AuditRecord` dataclass and will
refactor this iterator to yield `AuditRecord` instances. For v1 the
iterator yields the parsed `dict[str, Any]` view — the public surface
(field names per observability §5.1) is identical.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from gvm_hooks import _platform
from gvm_hooks.errors import AuditLockError


# Equality filters from ADR-OB-002. Threshold filters (`since_ts`,
# `since_monotonic_ns`) are handled separately in `_record_matches` —
# do NOT add them here or the dispatch loop will compare scalars by
# equality instead of `>=`. `event_filter` is deliberately NOT named
# `event` (DR3-I10 — avoids shadowing `AuditRecord.event` when consumers
# pattern-match on records).
_EQUALITY_FILTERS: tuple[tuple[str, str], ...] = (
    # (kwarg name, audit-record field name) — kwarg → field projection.
    ("session_id", "session_id"),
    ("skill_id", "skill_id"),
    ("rule_name", "rule_name"),
    ("event_filter", "event"),
    ("outcome", "outcome"),
)


def iter_records(
    audit_path: Path,
    *,
    acquire_lock: bool = False,
    since_ts: str | None = None,
    since_monotonic_ns: int | None = None,
    session_id: str | None = None,
    skill_id: str | None = None,
    rule_name: str | None = None,
    event_filter: str | None = None,
    outcome: str | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream audit-log records, applying in-stream filters.

    See module docstring for the v1 yield type (`dict[str, Any]`) and the
    P6-C07 refactor that will switch to `AuditRecord`. The keyword surface
    follows ADR-OB-002's table verbatim.

    A missing file returns an empty iterator — query is a read API for
    analysis; absence of the file is a normal "no records yet" condition,
    not a fault. Consumers that need fault detection check `audit_path.exists()`
    BEFORE calling.

    Generator close semantics: the underlying file is closed when the
    iterator is exhausted, when the consumer calls `.close()` on it
    (Python generator protocol), or when an exception propagates out.

    Lock-hold contract (`acquire_lock=True`): a SHARED lock is held
    ONLY for the duration of the read — matching records are
    materialised into a list under the lock, the lock is released, the
    file is closed, and yielding then proceeds from the in-memory list.
    The lock is NOT held across `yield` boundaries (Nygard short
    critical section — consumer pacing cannot block writers; Brooks
    bounded lock scope). Memory cost: bounded by the size of the
    filtered matches; dispatch-path consumers typically restrict to a
    session/rule window so the materialised set is small.

    Concurrent readers (GE-N13): the shared lock admits other shared-
    lock holders, so N parallel `iter_records(acquire_lock=True)` calls
    complete in time proportional to ONE scan, not N × scan. A
    concurrent writer's `acquire_exclusive_lock` blocks until every
    reader's shared lock is released — the writer is starvable in
    principle but the bounded materialise-then-release contract above
    keeps each reader's hold short.

    Threshold-filter type semantics (`since_ts` / `since_monotonic_ns`):
    a record whose `ts` is missing or non-string (resp. `monotonic_ns`
    missing or non-int) is excluded from the iteration AND emits a
    single-line stderr warning naming the line number. This matches
    the malformed-line warn-and-skip pattern and prevents the silent-
    zero-results failure mode under a future v2 schema rename.

    Raises (R12-7 — explicit consumer contract):
    - `AuditLockError` — `acquire_lock=True` and the shared-lock
      poll-deadline expired without acquiring. The exception's message
      carries the audit path; the lock_fd is closed before the raise
      propagates. Mirrors the typed contract of the writer's exclusive
      lock acquisition (P3-C06 R11 C-5 — the conversion from bare
      `TimeoutError`).
    - `OSError` — filesystem-edge failures opening the audit path or
      reading lines (e.g. permission revoked between `exists()` and
      `open()`).
    """
    if not audit_path.exists():
        return

    # Bind locals once so the inner filter loop doesn't reach back through
    # `**kwargs`-style lookups. Hunt & Thomas DRY + perf hygiene.
    filters: dict[str, Any] = {
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event_filter": event_filter,
        "outcome": outcome,
    }

    if acquire_lock:
        # ONE handle for lock AND read. Windows `msvcrt` locks are
        # MANDATORY — a second handle on the audit file cannot read the
        # locked region, so the earlier two-handle shape (lock_fd +
        # `open(path)` read stream) self-deadlocked the reader on
        # Windows. The read wrapper below uses `closefd=False`, keeping
        # the lock lifecycle explicit: the historical release-on-
        # closed-fd defect (single-fd design that closed the fd via the
        # `with` before releasing) cannot recur because only the outer
        # finallys release + close `lock_fd`. Lock is released BEFORE
        # we yield (no indefinite hold). Flags via
        # `_platform.lockable_read_flags` — CRT `_locking` needs write
        # access on the fd, POSIX stays O_RDONLY.
        lock_fd = os.open(audit_path, _platform.lockable_read_flags())
        try:
            # Shared lock per GE-N13 — readers don't serialise against
            # each other; a concurrent writer's exclusive acquire still
            # blocks until every reader has released.
            # P3-C06 R11 C-5: convert the bare TimeoutError raised by
            # the poll-and-deadline acquire path into the typed
            # AuditLockError, matching the writer's exclusive-lock
            # contract. Without this, callers' `except (AuditLockError,
            # ...)` tuples would let a TimeoutError escape — same
            # diagnostic asymmetry that R8 found on the writer side.
            try:
                _platform.acquire_shared_lock(lock_fd)
            except TimeoutError as exc:
                # R12-5: do NOT call release_lock here — the platform
                # contract guarantees TimeoutError is raised ONLY when
                # the deadline expired WITHOUT acquiring. There is no
                # partial-acquire state. Calling release_lock on a
                # never-acquired lock would itself raise on Windows
                # (msvcrt.locking(LK_UNLCK) on an unlocked region).
                # The outer `finally: os.close(lock_fd)` is sufficient
                # cleanup; on POSIX `flock` is also released on close.
                raise AuditLockError(
                    f"could not acquire shared lock on {audit_path}: {exc}"
                ) from exc
            try:
                os.lseek(lock_fd, 0, os.SEEK_SET)
                with open(lock_fd, encoding="utf-8", closefd=False) as fp:
                    records = list(
                        _stream_matching_records(
                            fp,
                            filters,
                            since_ts=since_ts,
                            since_monotonic_ns=since_monotonic_ns,
                            audit_path=audit_path,
                        )
                    )
            finally:
                _platform.release_lock(lock_fd)
        finally:
            os.close(lock_fd)
        # Lock released; yield from the materialised list. Consumer
        # pacing cannot block the writer.
        yield from records
        return

    # Streaming path (acquire_lock=False): lazy yield, no lock held.
    with open(audit_path, encoding="utf-8") as fp:
        yield from _stream_matching_records(
            fp,
            filters,
            since_ts=since_ts,
            since_monotonic_ns=since_monotonic_ns,
            audit_path=audit_path,
        )


def _stream_matching_records(
    fp: Any,
    filters: dict[str, Any],
    *,
    since_ts: str | None,
    since_monotonic_ns: int | None,
    audit_path: Path,
) -> Iterator[dict[str, Any]]:
    """Read-and-filter inner loop. Shared between the locked-materialise
    path and the streaming-no-lock path so filter / malformed / skip
    semantics are identical (Hunt & Thomas DRY — one parser, two
    consumer modes)."""
    for line_number, raw_line in enumerate(fp, start=1):
        line = raw_line.rstrip("\n")
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            sys.stderr.write(
                f"gvm-hooks audit.query: malformed JSON on "
                f"{audit_path}:{line_number}; skipped\n"
            )
            continue
        if not isinstance(record, dict):
            sys.stderr.write(
                f"gvm-hooks audit.query: non-dict record on "
                f"{audit_path}:{line_number}; skipped\n"
            )
            continue
        if _record_matches(
            record,
            filters,
            since_ts=since_ts,
            since_monotonic_ns=since_monotonic_ns,
            audit_path=audit_path,
            line_number=line_number,
        ):
            yield record


def _record_matches(
    record: dict[str, Any],
    filters: dict[str, Any],
    *,
    since_ts: str | None,
    since_monotonic_ns: int | None,
    audit_path: Path,
    line_number: int,
) -> bool:
    """Return True iff `record` satisfies every active filter.

    Equality filters use simple ==, except `event_filter` which maps to
    the record's `event` field. Threshold filters (`since_*`) use >=
    semantics (lower-bound inclusive). When a threshold filter is active
    and the corresponding record field is missing or the wrong type, the
    record is excluded AND a single-line stderr warning is emitted —
    matches the malformed-line pattern in the caller, prevents the silent-
    zero-results failure mode under a future schema rename (McConnell:
    defensive programming distinguishes "absent" from "out of range")."""
    for kwarg, field in _EQUALITY_FILTERS:
        wanted = filters.get(kwarg)
        if wanted is not None and record.get(field) != wanted:
            return False
    if since_ts is not None:
        record_ts = record.get("ts")
        if not isinstance(record_ts, str):
            sys.stderr.write(
                f"gvm-hooks audit.query: record on {audit_path}:{line_number} "
                f"missing or non-string 'ts'; excluded from since_ts filter\n"
            )
            return False
        if record_ts < since_ts:
            return False
    if since_monotonic_ns is not None:
        record_mn = record.get("monotonic_ns")
        if not isinstance(record_mn, int):
            sys.stderr.write(
                f"gvm-hooks audit.query: record on {audit_path}:{line_number} "
                f"missing or non-int 'monotonic_ns'; excluded from "
                f"since_monotonic_ns filter\n"
            )
            return False
        if record_mn < since_monotonic_ns:
            return False
    return True
