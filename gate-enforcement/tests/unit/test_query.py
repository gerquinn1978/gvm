"""Tests for P3-C04b streaming audit-log query API (`audit.query.iter_records`).

Covers observability ADR-OB-002 step-for-step: the seven keyword filters,
malformed-line stderr-and-skip, generator close semantics, and the
DR6-C11 `acquire_lock` keyword.

TDD-2 boundary mocks: `_platform.acquire_shared_lock`/`release_lock`
(external file-lock boundary) — only for the lock-acquired path tests.
All other tests use real filesystem via `tmp_path`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from gvm_hooks.audit.query import iter_records


# --- Fixtures ----------------------------------------------------------


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n",
        encoding="utf-8",
    )


def _ok_record(**overrides: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "v": 1,
        "ts": "2026-05-15T10:00:00.000Z",
        "monotonic_ns": 1_000_000,
        "session_id": "sess-A",
        "skill_id": "skill-A",
        "rule_name": "rule-A",
        "event": "PreToolUse:Read",
        "outcome": "pass",
    }
    rec.update(overrides)
    return rec


# --- Empty / missing-file paths ---------------------------------------


def test_iter_records_empty_file_yields_nothing(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_text("", encoding="utf-8")
    assert list(iter_records(audit_path)) == []


def test_iter_records_missing_file_returns_empty(tmp_path: Path) -> None:
    audit_path = tmp_path / "does-not-exist.jsonl"
    assert list(iter_records(audit_path)) == []


# --- Happy path -------------------------------------------------------


def test_iter_records_yields_each_well_formed_line(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    records = [_ok_record(rule_name=f"rule-{i}") for i in range(3)]
    _write_jsonl(audit_path, records)
    out = list(iter_records(audit_path))
    assert len(out) == 3
    assert [r["rule_name"] for r in out] == ["rule-0", "rule-1", "rule-2"]


# --- Filters ----------------------------------------------------------


def test_iter_records_filters_by_session_id(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [
            _ok_record(session_id="A"),
            _ok_record(session_id="B"),
            _ok_record(session_id="A"),
        ],
    )
    out = list(iter_records(audit_path, session_id="A"))
    assert len(out) == 2
    assert all(r["session_id"] == "A" for r in out)


def test_iter_records_filters_by_skill_id(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [_ok_record(skill_id="x"), _ok_record(skill_id="y")],
    )
    out = list(iter_records(audit_path, skill_id="y"))
    assert len(out) == 1
    assert out[0]["skill_id"] == "y"


def test_iter_records_filters_by_rule_name(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [_ok_record(rule_name="r1"), _ok_record(rule_name="r2")],
    )
    out = list(iter_records(audit_path, rule_name="r2"))
    assert [r["rule_name"] for r in out] == ["r2"]


def test_iter_records_filters_by_outcome(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [_ok_record(outcome="pass"), _ok_record(outcome="block")],
    )
    out = list(iter_records(audit_path, outcome="block"))
    assert [r["outcome"] for r in out] == ["block"]


def test_iter_records_filters_by_event_filter_not_event_kwarg(tmp_path: Path) -> None:
    """DR3-I10: kwarg is `event_filter`, NOT `event`, to avoid shadowing
    `AuditRecord.event`. A caller passing `event=...` would shadow the
    record field — this test pins the keyword name."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [_ok_record(event="PreToolUse:Read"), _ok_record(event="Stop")],
    )
    out = list(iter_records(audit_path, event_filter="Stop"))
    assert [r["event"] for r in out] == ["Stop"]


def test_iter_records_filters_by_since_ts_string_compare(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [
            _ok_record(ts="2026-05-15T09:00:00.000Z"),
            _ok_record(ts="2026-05-15T10:00:00.000Z"),
            _ok_record(ts="2026-05-15T11:00:00.000Z"),
        ],
    )
    out = list(iter_records(audit_path, since_ts="2026-05-15T10:00:00.000Z"))
    assert [r["ts"] for r in out] == [
        "2026-05-15T10:00:00.000Z",
        "2026-05-15T11:00:00.000Z",
    ]


def test_iter_records_warns_and_skips_when_since_ts_field_wrong_type(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """I1: a record missing `ts` or with a non-string `ts` is excluded
    AND warned about under `since_ts` filter — prevents silent zero
    results under a future schema rename (Kleppmann DDIA + McConnell)."""
    audit_path = tmp_path / "hook-audit.jsonl"
    rec_no_ts = _ok_record()
    del rec_no_ts["ts"]
    rec_int_ts = _ok_record(ts=12345)  # wrong type
    rec_ok = _ok_record(ts="2026-05-15T11:00:00.000Z")
    _write_jsonl(audit_path, [rec_no_ts, rec_int_ts, rec_ok])
    out = list(iter_records(audit_path, since_ts="2026-05-15T10:00:00.000Z"))
    captured = capsys.readouterr()
    assert len(out) == 1
    assert out[0]["ts"] == "2026-05-15T11:00:00.000Z"
    # Two warnings (one per malformed record).
    assert captured.err.count("missing or non-string 'ts'") == 2


def test_iter_records_warns_when_since_monotonic_ns_field_wrong_type(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Symmetric I1 fix for the monotonic_ns threshold filter — covers
    BOTH missing AND wrong-type cases (pass-2 N3 — earlier version only
    tested the missing case despite the test name)."""
    audit_path = tmp_path / "hook-audit.jsonl"
    rec_no_mn = _ok_record()
    del rec_no_mn["monotonic_ns"]
    rec_str_mn = _ok_record(monotonic_ns="not-an-int")  # wrong type
    rec_ok = _ok_record(monotonic_ns=300)
    _write_jsonl(audit_path, [rec_no_mn, rec_str_mn, rec_ok])
    out = list(iter_records(audit_path, since_monotonic_ns=200))
    captured = capsys.readouterr()
    assert len(out) == 1
    assert captured.err.count("missing or non-int 'monotonic_ns'") == 2


def test_iter_records_filters_by_since_monotonic_ns(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [
            _ok_record(monotonic_ns=100),
            _ok_record(monotonic_ns=200),
            _ok_record(monotonic_ns=300),
        ],
    )
    out = list(iter_records(audit_path, since_monotonic_ns=200))
    assert [r["monotonic_ns"] for r in out] == [200, 300]


def test_iter_records_combines_multiple_filters(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(
        audit_path,
        [
            _ok_record(session_id="A", outcome="pass"),
            _ok_record(session_id="A", outcome="block"),
            _ok_record(session_id="B", outcome="block"),
        ],
    )
    out = list(iter_records(audit_path, session_id="A", outcome="block"))
    assert len(out) == 1
    assert out[0]["session_id"] == "A" and out[0]["outcome"] == "block"


# --- Malformed handling ----------------------------------------------


def test_iter_records_skips_malformed_line_with_stderr_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    valid_line = json.dumps(_ok_record())
    audit_path.write_text(
        f"{valid_line}\n{{ malformed not json\n{valid_line}\n",
        encoding="utf-8",
    )
    out = list(iter_records(audit_path))
    captured = capsys.readouterr()
    assert len(out) == 2
    assert "malformed JSON" in captured.err
    assert f"{audit_path}:2" in captured.err
    # Single warning line.
    assert captured.err.count("\n") == 1


def test_iter_records_skips_non_dict_scalar_with_stderr_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_text(
        json.dumps(_ok_record())
        + "\n"
        + json.dumps("just-a-string")
        + "\n"
        + json.dumps(_ok_record(rule_name="r2"))
        + "\n",
        encoding="utf-8",
    )
    out = list(iter_records(audit_path))
    captured = capsys.readouterr()
    assert len(out) == 2
    assert "non-dict record" in captured.err


def test_iter_records_realistic_mixed_fixture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """TDD-3 realistic-fixture variant: 20 records with two malformed
    interleaved lines. Operator-encountered shape, not synthetic happy
    path. Catches a future regression where the malformed-skip path
    silently drops valid records that follow."""
    audit_path = tmp_path / "hook-audit.jsonl"
    lines: list[str] = []
    for i in range(20):
        if i == 7:
            lines.append('{"v":1,"ts":"truncated')  # malformed
        elif i == 13:
            lines.append("42")  # non-dict scalar
        else:
            lines.append(json.dumps(_ok_record(rule_name=f"r-{i}")))
    audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    out = list(iter_records(audit_path))
    captured = capsys.readouterr()
    assert len(out) == 18
    assert "malformed JSON" in captured.err
    assert "non-dict record" in captured.err
    # Two skips → two stderr lines.
    assert captured.err.count("\n") == 2


# --- Forward-compat ---------------------------------------------------


def test_iter_records_with_unknown_extra_fields_in_record_does_not_crash(
    tmp_path: Path,
) -> None:
    """Kleppmann DDIA forward-compat: a record with future fields must
    not crash old readers. The iterator yields the dict view as-is; new
    fields ride along."""
    audit_path = tmp_path / "hook-audit.jsonl"
    rec = _ok_record(future_field_v2="hello", another_new_field={"nested": True})
    _write_jsonl(audit_path, [rec])
    out = list(iter_records(audit_path))
    assert len(out) == 1
    assert out[0]["future_field_v2"] == "hello"


# --- Lock acquisition (DR6-C11) ---------------------------------------


def test_iter_records_does_not_acquire_lock_by_default(tmp_path: Path) -> None:
    """Default `acquire_lock=False` — offline analysis path; no lock
    contention with the writer."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record()])
    with (
        patch("gvm_hooks._platform.acquire_shared_lock") as acq,
        patch("gvm_hooks._platform.release_lock") as rel,
    ):
        list(iter_records(audit_path))
    acq.assert_not_called()
    rel.assert_not_called()


def test_iter_records_acquires_lock_when_requested(tmp_path: Path) -> None:
    """`acquire_lock=True` — dispatch-path callers hold the lock during
    iteration (DR6-C11) so concurrent writers cannot rotate mid-read.
    v1 uses the exclusive lock; LOCK_SH is a surfaced requirement."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record()])
    with (
        patch("gvm_hooks._platform.acquire_shared_lock") as acq,
        patch("gvm_hooks._platform.release_lock") as rel,
    ):
        list(iter_records(audit_path, acquire_lock=True))
    acq.assert_called_once()
    rel.assert_called_once()


def test_iter_records_releases_lock_before_first_yield(tmp_path: Path) -> None:
    """The lock-hold contract: when acquire_lock=True, matching records
    are materialised under the lock and the lock is RELEASED before the
    generator yields anything. Consumer pacing therefore cannot pause
    the writer (Nygard short critical section). Asserts the call order:
    acquire → release happens before the consumer sees the first record.
    """
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record(rule_name="r1"), _ok_record(rule_name="r2")])
    call_order: list[str] = []
    with (
        patch(
            "gvm_hooks._platform.acquire_shared_lock",
            side_effect=lambda fd: call_order.append("acquire"),
        ),
        patch(
            "gvm_hooks._platform.release_lock",
            side_effect=lambda fd: call_order.append("release"),
        ),
    ):
        gen = iter_records(audit_path, acquire_lock=True)
        first = next(gen)
        call_order.append("first_yield")
        # Drain the rest so the test cleans up.
        list(gen)
    assert first["rule_name"] == "r1"
    # release MUST appear before first_yield — lock not held across yields.
    assert call_order.index("release") < call_order.index("first_yield")
    assert call_order == ["acquire", "release", "first_yield"]


def test_iter_records_no_lock_held_when_consumer_pauses(tmp_path: Path) -> None:
    """End-to-end: a real-flock acquire+release, then a *second*
    concurrent attempt to acquire the same lock from another fd SUCCEEDS
    while the consumer is paused mid-iteration. Pins the no-indefinite-
    lock contract under real OS-level flock semantics."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record(rule_name=f"r{i}") for i in range(5)])

    gen = iter_records(audit_path, acquire_lock=True)
    first = next(gen)  # lock has been acquired and released by now
    assert first["rule_name"] == "r0"

    # While the generator is paused (only one record consumed), a
    # competing flock acquisition from another fd must succeed
    # immediately. Under the prior "lock held across yields" design
    # this would block/raise.
    from gvm_hooks import _platform as _p

    competing_fd = os.open(audit_path, os.O_RDONLY)
    try:
        _p.acquire_exclusive_lock(competing_fd)
        # If we got here, the writer's lock contract is honoured.
        _p.release_lock(competing_fd)
    finally:
        os.close(competing_fd)

    # Drain the rest cleanly.
    rest = list(gen)
    assert [r["rule_name"] for r in rest] == ["r1", "r2", "r3", "r4"]


def test_shared_lock_admits_concurrent_reader(tmp_path: Path) -> None:
    """GE-N13: two simultaneous shared-lock holders MUST coexist on
    POSIX. The earlier exclusive-lock-for-readers shape would block the
    second `acquire_shared_lock` call; under LOCK_SH the second
    acquisition completes immediately. Proves the read-concurrency
    contract at the OS-level primitive, not just at the `iter_records`
    surface."""
    if os.name != "posix":
        pytest.skip("LOCK_SH semantics: POSIX-only; Windows degrades to exclusive")

    from gvm_hooks import _platform as _p

    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record()])

    fd_a = os.open(audit_path, os.O_RDONLY)
    fd_b = os.open(audit_path, os.O_RDONLY)
    try:
        _p.acquire_shared_lock(fd_a)
        # The contention case the v1 LOCK_EX-for-readers shape would
        # have failed: a second concurrent reader acquiring while the
        # first still holds. Under LOCK_SH this is admitted immediately.
        _p.acquire_shared_lock(fd_b)
        _p.release_lock(fd_b)
        _p.release_lock(fd_a)
    finally:
        os.close(fd_a)
        os.close(fd_b)


def test_iter_records_real_flock_round_trip_is_clean(tmp_path: Path) -> None:
    """Pass-2 N2: integration test with REAL `_platform.acquire_exclusive_lock`
    + `release_lock` (no mocks). Exercises the actual flock unwind
    that mocked tests cannot see. Catches the N1 defect class —
    release-on-closed-fd would surface as a propagating OSError(EBADF).

    Two sequential `iter_records(..., acquire_lock=True)` calls must
    both succeed: the first proves acquire+release works; the second
    proves the file is genuinely unlocked after the first returned
    (not relying on GC).
    """
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record(rule_name=f"r{i}") for i in range(3)])

    out1 = list(iter_records(audit_path, acquire_lock=True))
    assert len(out1) == 3
    # Second call must not hang or raise — file is unlocked.
    out2 = list(iter_records(audit_path, acquire_lock=True))
    assert len(out2) == 3


def test_iter_records_consumer_raising_does_not_strand_lock(
    tmp_path: Path,
) -> None:
    """Under the materialise-then-yield contract, the lock is already
    released by the time the consumer's for-loop body runs. A consumer
    that raises mid-loop therefore cannot strand the lock — it was
    never holding it. Pins the invariant under real flock."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record(rule_name=f"r{i}") for i in range(5)])

    with pytest.raises(RuntimeError, match="consumer abort"):
        for r in iter_records(audit_path, acquire_lock=True):
            if r["rule_name"] == "r2":
                raise RuntimeError("consumer abort")

    # File is unlocked — a second real-flock acquisition completes.
    from gvm_hooks import _platform as _p

    fd = os.open(audit_path, os.O_RDONLY)
    try:
        _p.acquire_exclusive_lock(fd)
        _p.release_lock(fd)
    finally:
        os.close(fd)


# --- Resource hygiene -------------------------------------------------


def test_iter_records_closes_file_after_exhaustion(tmp_path: Path) -> None:
    """No fd leak: consume the iterator fully N times; open-fd count
    must not grow. Detects a regression where the generator forgets
    to close its file handle."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _write_jsonl(audit_path, [_ok_record() for _ in range(5)])
    before = _count_open_fds()
    for _ in range(20):
        list(iter_records(audit_path))
    after = _count_open_fds()
    # Allow ±2 for test-runner noise; growth >5 would indicate a leak.
    assert after - before <= 2, f"fd count grew from {before} to {after}"


def _count_open_fds() -> int:
    """Open-fd count for the current process.

    Linux exposes per-pid fd via `/proc/<pid>/fd`; macOS exposes the
    current process's fd via `/dev/fd`. The macOS path is a symbolic
    link to the current process's fd table (per Darwin's devfs), so it
    enumerates real fds — not a vacuous fallback. If neither is
    available the test that calls this should `pytest.skip` rather
    than assert on a constant (RLIMIT_NOFILE was the old fallback;
    that path was vacuous on macOS and is removed)."""
    pid_fd_dir = Path(f"/proc/{os.getpid()}/fd")
    if pid_fd_dir.is_dir():  # Linux
        return len(list(pid_fd_dir.iterdir()))
    dev_fd = Path("/dev/fd")
    if dev_fd.is_dir():  # macOS (devfs)
        return len(list(dev_fd.iterdir()))
    pytest.skip("no fd-enumeration mechanism on this platform")


# --- R12-8: AuditLockError conversion (P3-C06 R11 C-5 regression guard) ---


def test_iter_records_converts_shared_lock_timeout_to_audit_lock_error(
    tmp_path: Path,
) -> None:
    """R12-8 regression test for P3-C06 R11 C-5.

    `iter_records(acquire_lock=True)` calls `_platform.acquire_shared_lock`,
    which can raise `TimeoutError` when its poll-deadline expires. The R11
    C-5 fix converts that bare `TimeoutError` into the typed
    `AuditLockError` so consumers see a single typed exception across both
    lock kinds (writer's exclusive lock + reader's shared lock).

    Without this test the conversion code at `query.py:143-148` is
    unguarded — a future refactor could drop or swap the conversion and
    no test would catch it. R12 blind-Panel-C surfaced the gap; this is
    the regression pin.

    The test patches `_platform.acquire_shared_lock` (the external lock
    boundary — Metz-compliant) to raise `TimeoutError`, then asserts the
    consumer sees `AuditLockError` with the audit path in the message
    AND the original `TimeoutError` chained via `__cause__`.
    """
    from gvm_hooks.errors import AuditLockError

    audit_path = tmp_path / "audit.jsonl"
    audit_path.write_text(
        '{"v":1,"ts":"2026-05-15T00:00:00Z","outcome":"pass"}\n',
        encoding="utf-8",
    )

    with patch(
        "gvm_hooks._platform.acquire_shared_lock",
        side_effect=TimeoutError("budget exhausted"),
    ):
        with pytest.raises(AuditLockError) as excinfo:
            # Materialise the iterator so the lock acquire runs.
            list(iter_records(audit_path, acquire_lock=True))

    # Consumer-facing contract: audit path is in the message.
    assert str(audit_path) in str(excinfo.value), (
        f"AuditLockError message must contain audit path {audit_path!s}; "
        f"got {excinfo.value!s}"
    )
    # Chain preserved so the original diagnostic is recoverable.
    assert isinstance(excinfo.value.__cause__, TimeoutError)
