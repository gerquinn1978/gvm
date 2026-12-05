"""Phase 3 concurrent stress tests — GE-N9 atomicity + ADR-OB-005 rotation.

This pack is the realistic-fixture variant of P3-C02's TDD-3 obligation
(concurrency domain, catalogue shapes: race conditions, partial failures,
retry-after-success). Tests are gated behind ``-m stress`` so they do
not run on every ``pytest`` invocation.

The pack exercises four named invariants (forward-note §P3-C05 +
runtime-substrate §8 / ASR-RT-4):

1. Line-granularity atomicity under N concurrent writers (TC-GE-N9-01
   [PROPERTY] + TC-GE-N9-02 [EXAMPLE]).
2. Rotation under contention loses no records (carried-note shape 2).
3. Exactly one archive per threshold crossing (carried-note shape 1).
4. Same-second double rotation produces a suffixed archive
   (carried-note shape 3).

Design notes:

- ``multiprocessing.get_context("spawn")`` is explicit — macOS default
  since 3.8, but specifying survives test-runner reconfiguration AND
  forces every worker to import ``gvm_hooks`` fresh (real import-time
  platform dispatch in ``_platform.py``).
- The worker function is module-level (spawn-picklable).
- ``ctx.Barrier`` forces all workers to start the append phase
  simultaneously — without it, the first worker can finish before the
  second even imports the package (Fagan: stress tests are notorious
  for false greens when contention is not enforced).
- Rotation-threshold overrides happen INSIDE the worker via module-level
  attribute assignment; module-level constants do NOT propagate across
  ``spawn`` (each worker starts a fresh interpreter).
"""

from __future__ import annotations

import json
import multiprocessing as mp
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from gvm_hooks.audit import rotate as _rotate
from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES

pytestmark = pytest.mark.stress


# --- Constants -------------------------------------------------------
# Spec-derived; named so drift surfaces in tests rather than as silent
# magic numbers (McConnell).

_ASR_RT_4_PROCESSES: int = 8
_ASR_RT_4_RECORDS_PER_PROCESS: int = 500
_ASR_RT_4_TOTAL: int = _ASR_RT_4_PROCESSES * _ASR_RT_4_RECORDS_PER_PROCESS

# ~200-byte payload matches the runtime-substrate §8 scenario for
# TC-GE-N9-02. Smaller than PIPE_BUF (4096) so per-write atomicity is
# the OS guarantee; flock buys atomicity once payloads exceed PIPE_BUF.
_PAYLOAD_BYTES: int = 200

# Sized so rotation triggers mid-test without blowing the 60s budget.
# 200 bytes × ~50 records per archive = 10 KB threshold.
_SMALL_THRESHOLD_BYTES: int = 10 * 1024


# --- Worker (top-level, spawn-picklable) -----------------------------


def _stress_writer_worker(
    audit_path_str: str,
    worker_id: int,
    n_records: int,
    payload_bytes: int,
    threshold_override: int | None,
    barrier: Any,
) -> None:
    """Append ``n_records`` records to ``audit_path``, gated on barrier.

    MUST be module-level for ``spawn`` pickling.  Re-imports the package
    inside the fresh interpreter — exercises the real import-time
    dispatch in ``_platform.py``.

    Records carry ``worker_id`` + sequence so the verifier can confirm
    no record was lost between archive and live log.
    """
    # Late import — each spawned worker runs this in its own interpreter.
    from gvm_hooks.audit import rotate as _worker_rotate
    from gvm_hooks.audit import writer as _worker_writer

    if threshold_override is not None:
        # Module-level reassignment; `maybe_rotate` reads the attribute
        # at each call, so this takes effect immediately. Constants do
        # not propagate across spawn — every worker patches its own copy.
        _worker_rotate.AUDIT_ROTATE_THRESHOLD_BYTES = threshold_override
        # Suppress the detached compressor: the real impl unlinks the
        # uncompressed `.jsonl` archive after gzip succeeds, which races
        # against the verifier's record-count assertion. Stress tests
        # care about atomicity, not compression — keep archives on disk
        # as plain `.jsonl` so `_collect_all_records` can read them.
        _worker_rotate._spawn_compressor = lambda _path: None

    audit_path = Path(audit_path_str)
    # Pad context to approximate target byte count. Subtract envelope
    # overhead (~80 bytes) so the on-disk line size ≈ payload_bytes.
    pad_len = max(0, payload_bytes - 80)
    pad = "x" * pad_len

    barrier.wait()  # release all workers simultaneously → tight contention

    try:
        for seq in range(n_records):
            record = {
                "v": 1,
                "ts": "2026-05-15T00:00:00Z",
                "outcome": "pass",
                "worker_id": worker_id,
                "seq": seq,
                "pad": pad,
            }
            _worker_writer.append(record, audit_path=audit_path)
    except BaseException as exc:  # surface to parent via exit code
        sys.stderr.write(f"worker {worker_id}: {type(exc).__name__}: {exc}\n")
        sys.exit(1)
    sys.exit(0)


# --- Helpers ---------------------------------------------------------


def _run_workers(
    audit_path: Path,
    n_processes: int,
    records_per_process: int,
    *,
    threshold_override: int | None = None,
    payload_bytes: int = _PAYLOAD_BYTES,
) -> None:
    """Spawn ``n_processes`` workers with a Barrier handshake; assert
    every worker exited 0. Raises AssertionError naming any failed
    worker so the parent test surfaces the real error class."""
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(n_processes)
    processes = [
        ctx.Process(
            target=_stress_writer_worker,
            args=(
                str(audit_path),
                wid,
                records_per_process,
                payload_bytes,
                threshold_override,
                barrier,
            ),
        )
        for wid in range(n_processes)
    ]
    for p in processes:
        p.start()
    for p in processes:
        p.join(timeout=45)
    # Nygard: any worker still alive after the join timeout is a hung
    # process — terminate before reading exitcode so we don't leak
    # orphans for the rest of the test run. exitcode stays None after
    # terminate(), which the failure assertion below still surfaces.
    for p in processes:
        if p.is_alive():
            p.terminate()
            p.join(timeout=5)
    failures = [(p.pid, p.exitcode) for p in processes if p.exitcode != 0]
    assert not failures, f"worker failures: {failures}"


def _read_all_records(path: Path) -> list[dict[str, Any]]:
    """Read every line of ``path``, assert each parses to a dict with
    a known outcome. Returns the parsed records."""
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AssertionError(
                f"{path}:{line_no} not valid JSON: {exc}; line={raw!r}"
            ) from exc
        assert isinstance(obj, dict), f"{path}:{line_no} non-dict record"
        assert obj.get("outcome") in KNOWN_OUTCOMES, (
            f"{path}:{line_no} unknown outcome {obj.get('outcome')!r}"
        )
        records.append(obj)
    return records


def _collect_all_records(audit_path: Path) -> list[dict[str, Any]]:
    """Read live log + every archive sibling, return concatenated records."""
    out = _read_all_records(audit_path)
    for archive in sorted(audit_path.parent.glob("hook-audit-*.jsonl")):
        out.extend(_read_all_records(archive))
    return out


# --- Test 1 (PROPERTY): atomicity for arbitrary (N, M) ---------------


@settings(
    max_examples=5,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(
    processes=st.integers(min_value=2, max_value=4),
    records=st.integers(min_value=10, max_value=50),
)
def test_atomic_property_for_all_n_m(tmp_path_factory, processes, records):
    """TC-GE-N9-01 [PROPERTY]: for all (N≥2, M≥1), N×M valid JSONL records.

    Property: concurrent writers cannot produce partial / merged lines.
    Counterexample strategy in the test case spec: high contention with
    small per-record payloads. We bound (N, M) so hypothesis's outer
    re-runs stay under the 60s budget."""
    scratch = tmp_path_factory.mktemp(f"stress_property_{processes}_{records}")
    audit_path = scratch / "hook-audit.jsonl"
    _run_workers(audit_path, processes, records)
    parsed = _read_all_records(audit_path)
    expected = processes * records
    assert len(parsed) == expected, f"expected {expected} records, got {len(parsed)}"
    # Per-worker completeness: every (worker_id, seq) pair appears exactly
    # once. Line-count alone is a false-green factory — duplication of one
    # worker's records + loss of another's keeps the count correct while
    # violating atomicity (Fagan: stress-test false-green pattern).
    seen: set[tuple[int, int]] = set()
    for rec in parsed:
        key = (rec["worker_id"], rec["seq"])
        assert key not in seen, f"duplicate record {key}"
        seen.add(key)
    assert len(seen) == expected


# --- Test 2 (EXAMPLE): 8 × 500 = 4000, ASR-RT-4 verbatim --------------


def test_atomic_8x500_no_interleaved_records(tmp_path):
    """TC-GE-N9-02 [EXAMPLE]: 8 processes × 500 records → exactly 4000
    well-formed records. Matches runtime-substrate ASR-RT-4 fit criterion
    verbatim. No record's JSON parse may fail because two writers
    interleaved within a single line."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _run_workers(
        audit_path,
        n_processes=_ASR_RT_4_PROCESSES,
        records_per_process=_ASR_RT_4_RECORDS_PER_PROCESS,
    )
    parsed = _read_all_records(audit_path)
    assert len(parsed) == _ASR_RT_4_TOTAL, (
        f"expected {_ASR_RT_4_TOTAL} records, got {len(parsed)}"
    )
    # Per-worker completeness: every (worker_id, seq) pair appears exactly once.
    seen: set[tuple[int, int]] = set()
    for rec in parsed:
        key = (rec["worker_id"], rec["seq"])
        assert key not in seen, f"duplicate record {key}"
        seen.add(key)
    assert len(seen) == _ASR_RT_4_TOTAL


# --- Test 3: rotation under contention — no records lost --------------


def test_rotation_under_contention_loses_no_records(tmp_path):
    """Carried-note shape 2: a process holding the lock at threshold-1
    bytes rotates AND yields to a contender that lands on the fresh
    empty file. Sum(archive records) + sum(live records) must equal
    total records written.

    The override pushes the threshold down to ``_SMALL_THRESHOLD_BYTES``
    so rotation triggers multiple times across the run."""
    audit_path = tmp_path / "hook-audit.jsonl"
    n_processes = 4
    records_per_process = 100  # 4 × 100 × ~200 bytes ≈ 80 KB → multiple rotations
    _run_workers(
        audit_path,
        n_processes=n_processes,
        records_per_process=records_per_process,
        threshold_override=_SMALL_THRESHOLD_BYTES,
    )
    all_records = _collect_all_records(audit_path)
    expected = n_processes * records_per_process
    assert len(all_records) == expected, (
        f"records lost across rotation: expected {expected}, "
        f"got {len(all_records)} "
        f"(live={len(_read_all_records(audit_path))}, "
        f"archives={[p.name for p in sorted(audit_path.parent.glob('hook-audit-*.jsonl'))]})"
    )
    # Per-worker completeness across archives + live log.
    seen = {(r["worker_id"], r["seq"]) for r in all_records}
    assert len(seen) == expected, "duplicate or missing (worker_id, seq) keys"


# --- Test 4: exactly one archive per threshold crossing ---------------


def test_rotation_exactly_one_archive_per_crossing(tmp_path):
    """Carried-note shape 1 + ADR-OB-005 part (1): the rename-inside-flock
    invariant guarantees only the FIRST writer through the gate rotates.

    Sizing: total bytes ≈ 1.5 × threshold so exactly one crossing occurs.
    N parallel processes must observe exactly one archive sibling, not N."""
    audit_path = tmp_path / "hook-audit.jsonl"
    n_processes = 4
    # Total ≈ 4 × 15 × 200 = 12 KB; threshold 10 KB → exactly one
    # crossing (post-rotation fresh file has only ~2 KB, well under
    # threshold, so no second rotation). Sizing matters: a wider margin
    # would trigger N rotations and the test loses its meaning.
    records_per_process = 15
    _run_workers(
        audit_path,
        n_processes=n_processes,
        records_per_process=records_per_process,
        threshold_override=_SMALL_THRESHOLD_BYTES,
    )
    archives = sorted(audit_path.parent.glob("hook-audit-*.jsonl"))
    # At least one (the test would be meaningless without rotation),
    # at most one per crossing — we sized the run for exactly one.
    assert len(archives) >= 1, "rotation did not trigger under threshold override"
    assert len(archives) == 1, (
        f"N processes produced {len(archives)} archives at one crossing — "
        f"expected exactly 1 per ADR-OB-005 'first writer rotates' invariant; "
        f"archives={[a.name for a in archives]}"
    )


# --- Test 5: same-second double rotation produces suffixed archive ----


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX rename-strategy rotation; Windows uses copy-truncate (test_windows_portability.py)",
)
def test_same_second_double_rotation_yields_suffixed_archive(tmp_path, monkeypatch):
    """Carried-note shape 3 + P3-C04 `_resolve_archive_path`: two rotations
    within the same wall-clock second produce ``hook-audit-<ts>.jsonl``
    AND ``hook-audit-<ts>-1.jsonl``.

    This is a unit-level assertion on the rotation helper — driving it
    via multiprocessing is overkill because the test isolates the
    collision branch of ``_resolve_archive_path``."""
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setattr(_rotate, "AUDIT_ROTATE_THRESHOLD_BYTES", 256)

    # Freeze "now" so both rotations land on the same timestamp string.
    # Capture the real datetime class BEFORE patching — the patched
    # _FrozenUTC.now() needs to construct a real datetime, and patching
    # _rotate._dt.datetime would otherwise make _FrozenUTC recursive.
    import datetime as _dt

    _real_datetime = _dt.datetime
    frozen = _real_datetime(2026, 5, 15, 12, 0, 0, tzinfo=_dt.timezone.utc)

    class _FrozenUTC:
        @staticmethod
        def now(tz=None):
            return frozen

    monkeypatch.setattr(_rotate._dt, "datetime", _FrozenUTC)

    # Suppress compressor spawn — best-effort path is irrelevant here.
    monkeypatch.setattr(_rotate, "_spawn_compressor", lambda _path: None)

    # First rotation.
    audit_path.write_bytes(b"x" * 512)  # > threshold
    assert _rotate.maybe_rotate(audit_path) is True

    # Second rotation (re-fill, same wall second).
    audit_path.write_bytes(b"y" * 512)
    assert _rotate.maybe_rotate(audit_path) is True

    archives = sorted(audit_path.parent.glob("hook-audit-*.jsonl"))
    assert len(archives) == 2, f"expected 2 archives, got {[a.name for a in archives]}"
    names = {a.name for a in archives}
    assert "hook-audit-20260515-120000.jsonl" in names
    assert "hook-audit-20260515-120000-1.jsonl" in names
