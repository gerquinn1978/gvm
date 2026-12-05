"""Basic consumer-block polling-wait (`gvm_hooks._polling`, P7-C10b).

The state machine entered on a `NOT_YET_RUN` contract: poll the audit log for a
terminal tail-check on a cadence, checking the accept-stale override store each
iteration, until a terminal outcome or override appears OR the timeout elapses.
NO busy-producer extension (P7-C10c). Clock + sleep are injected so the loop is
deterministic; the audit/override stores are real temp files (TDD-2: no
internal-class mocks).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gvm_hooks._paths import iso_now
from gvm_hooks._polling import PollOutcome, wait_for_upstream
from gvm_hooks.consumer_block import AcceptStaleOverride, add_override


def _now() -> datetime:
    return datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc)


def _write_tail_check(
    audit_path: Path, producer: str, contract: str, outcome: str
) -> None:
    """Append a producer tail-check record in the real shipped shape:
    rule_name=None, linkage name nested in context.tail_check_name."""
    record = {
        "v": 1,
        "ts": iso_now(),
        "skill_id": producer,
        "rule_name": None,
        "outcome": outcome,
        "context": {"tail_check_name": contract},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


@pytest.fixture
def stores(tmp_path: Path) -> tuple[Path, Path]:
    return tmp_path / "audit.jsonl", tmp_path / "overrides.json"


def _call(audit: Path, override: Path, **kw):
    base = dict(
        audit_path=audit,
        override_path=override,
        producer="producer-skill",
        contract_name="c1",
        poll_interval_ms=250,
        timeout_ms=1000,
        now_fn=_now,
    )
    base.update(kw)
    return wait_for_upstream(**base)


# --- terminal already present → no wait ----------------------------------


def test_terminal_pass_present_returns_immediately(stores: tuple[Path, Path]) -> None:
    audit, override = stores
    _write_tail_check(audit, "producer-skill", "c1", "tail-check-pass")
    slept: list[float] = []
    res = _call(audit, override, sleep_fn=slept.append, monotonic_ns_fn=lambda: 0)
    assert res.outcome is PollOutcome.TERMINAL
    assert res.upstream is not None and res.upstream.outcome == "tail-check-pass"
    assert slept == []  # converged before any sleep


# --- terminal appears on the Nth poll ------------------------------------


def test_terminal_fail_appears_mid_wait(stores: tuple[Path, Path]) -> None:
    audit, override = stores
    calls = {"n": 0}

    def sleep_fn(_seconds: float) -> None:
        calls["n"] += 1
        if calls["n"] == 2:  # producer finishes during the 2nd cadence
            _write_tail_check(audit, "producer-skill", "c1", "tail-check-fail")

    # monotonic stays well inside the deadline so the loop runs until the record.
    res = _call(audit, override, sleep_fn=sleep_fn, monotonic_ns_fn=lambda: 0)
    assert res.outcome is PollOutcome.TERMINAL
    assert res.upstream.outcome == "tail-check-fail"
    assert calls["n"] == 2


# --- override appears mid-wait -------------------------------------------


def test_override_appears_mid_wait(stores: tuple[Path, Path]) -> None:
    audit, override = stores
    calls = {"n": 0}

    def sleep_fn(_seconds: float) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            add_override(override, AcceptStaleOverride("c1", iso_now()))

    res = _call(audit, override, sleep_fn=sleep_fn, monotonic_ns_fn=lambda: 0)
    assert res.outcome is PollOutcome.OVERRIDE
    assert res.upstream is None


# --- timeout → first-run tolerance ---------------------------------------


def test_timeout_with_no_records(stores: tuple[Path, Path]) -> None:
    audit, override = stores
    ms = 1_000_000
    ticks = iter([0, 0, 400 * ms, 800 * ms, 1200 * ms, 1600 * ms])

    res = _call(
        audit,
        override,
        sleep_fn=lambda _s: None,
        monotonic_ns_fn=lambda: next(ticks),
    )
    assert res.outcome is PollOutcome.TIMEOUT
    assert res.upstream is None


def test_poll_interval_converted_to_seconds(stores: tuple[Path, Path]) -> None:
    audit, override = stores
    slept: list[float] = []
    ticks = iter([0, 0, 2_000_000_000])  # second check is past the 1000ms deadline

    _call(
        audit,
        override,
        poll_interval_ms=250,
        sleep_fn=slept.append,
        monotonic_ns_fn=lambda: next(ticks),
    )
    assert slept == [0.25]  # 250 ms → 0.25 s, exactly one cadence before timeout


# --- busy-producer extension (GE-36 / ADR-CS-007) -------------------------

MS = 1_000_000


def test_absent_producer_plain_timeout_no_extension(stores: tuple[Path, Path]) -> None:
    """TC-GE-36-03: producer absent (busy_fn False) → plain TIMEOUT, no
    extension; the deadline is not moved."""
    audit, override = stores
    ticks = iter([0, 0, 1200 * MS])  # past the 1000ms deadline on the first check
    res = _call(
        audit,
        override,
        sleep_fn=lambda _s: None,
        monotonic_ns_fn=lambda: next(ticks),
        extend_ms=60_000,
        producer_busy_fn=lambda: False,
    )
    assert res.outcome is PollOutcome.TIMEOUT


def test_busy_producer_extends_deadline_once(stores: tuple[Path, Path]) -> None:
    """TC-GE-36-02: busy producer at the first deadline extends the wait by
    extend_ms; the loop keeps polling past the bare timeout rather than
    returning TIMEOUT immediately."""
    audit, override = stores
    # ticks: entry-anchor=0; check1 at 1200ms (past 1000ms bare deadline →
    # extend to 1000+500=1500ms); check2 at 1300ms (inside extended deadline,
    # keep polling); check3 at 1600ms (past extended deadline → TIMEOUT_BUSY).
    ticks = iter([0, 1200 * MS, 1300 * MS, 1600 * MS])
    busy_calls = {"n": 0}

    def busy_fn() -> bool:
        busy_calls["n"] += 1
        return True

    res = _call(
        audit,
        override,
        timeout_ms=1000,
        extend_ms=500,
        sleep_fn=lambda _s: None,
        monotonic_ns_fn=lambda: next(ticks),
        producer_busy_fn=busy_fn,
    )
    assert res.outcome is PollOutcome.TIMEOUT_BUSY
    # extension consulted exactly once (extend-once contract)
    assert busy_calls["n"] == 1


def test_terminal_during_extension_returns_terminal(stores: tuple[Path, Path]) -> None:
    """TC-GE-36-01: a terminal tail-check that lands DURING the extended window
    resolves to TERMINAL, not TIMEOUT_BUSY."""
    audit, override = stores
    # entry=0; check1 at 1200ms (past bare deadline → busy → extend to 1500ms);
    # before check2 the producer writes its terminal record.
    ticks = iter([0, 1200 * MS, 1300 * MS])

    def sleep_fn(_s: float) -> None:
        # the producer finishes during the post-extension cadence
        _write_tail_check(audit, "producer-skill", "c1", "tail-check-pass")

    res = _call(
        audit,
        override,
        timeout_ms=1000,
        extend_ms=500,
        sleep_fn=sleep_fn,
        monotonic_ns_fn=lambda: next(ticks),
        producer_busy_fn=lambda: True,
    )
    assert res.outcome is PollOutcome.TERMINAL
    assert res.upstream.outcome == "tail-check-pass"


def test_total_wait_bounded_by_timeout_plus_extend(stores: tuple[Path, Path]) -> None:
    """TC-GE-36-06 (boundary): the extended deadline is exactly
    timeout_ms + extend_ms off the monotonic anchor — a tick at that bound
    elapses; the busy_fn is never consulted twice (single extension)."""
    audit, override = stores
    # anchor=0, bare deadline=1000ms, extended deadline=1000+500=1500ms.
    # check1 at exactly 1000ms (>= bare deadline → busy → extend);
    # check2 at exactly 1500ms (>= extended deadline → TIMEOUT_BUSY).
    ticks = iter([0, 1000 * MS, 1500 * MS])
    res = _call(
        audit,
        override,
        timeout_ms=1000,
        extend_ms=500,
        sleep_fn=lambda _s: None,
        monotonic_ns_fn=lambda: next(ticks),
        producer_busy_fn=lambda: True,
    )
    assert res.outcome is PollOutcome.TIMEOUT_BUSY


def test_default_busy_fn_reads_audit_session_started(stores: tuple[Path, Path]) -> None:
    """When producer_busy_fn is not injected, the default queries the audit log:
    a producer-session-started record present → busy → TIMEOUT_BUSY."""
    audit, override = stores
    # seed a session-started record for the producer (no terminal yet)
    rec = {
        "v": 1,
        "ts": iso_now(),
        "skill_id": "producer-skill",
        "rule_name": None,
        "outcome": "producer-session-started",
        "context": {},
    }
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
    ticks = iter([0, 1200 * MS, 1600 * MS])
    res = _call(
        audit,
        override,
        timeout_ms=1000,
        extend_ms=500,
        sleep_fn=lambda _s: None,
        monotonic_ns_fn=lambda: next(ticks),
    )
    assert res.outcome is PollOutcome.TIMEOUT_BUSY


# --- TDD-3 realistic-fixture variant (concurrency domain) -----------------


def test_realistic_busy_producer_interleaved_write_resolves_terminal(
    stores: tuple[Path, Path],
) -> None:
    """Realistic concurrency interleave (Bach & Bolton): a producer races the
    consumer's poll loop — it writes its `producer-session-started` record AND
    then its terminal `tail-check-pass` *interleaved* across the consumer's poll
    iterations (the timeout-mid-write / retry-after-success shape). The wait
    must (a) NOT double-extend (busy_fn consulted at most once), and (b) resolve
    to TERMINAL once the producer's terminal record lands — not TIMEOUT_BUSY.

    Unlike the happy-path tests above, the producer is not a static fixture: its
    audit records appear mid-loop, modelling the real cross-process race the
    busy-extension exists to absorb. The default busy_fn (real audit query) is
    used so the session-started record genuinely drives the busy classification.
    """
    audit, override = stores
    busy_consults = {"n": 0}

    # Wrap the real default busy query to count how many times it is consulted.
    from gvm_hooks.consumer_block import producer_session_started_present

    def counting_busy_fn() -> bool:
        busy_consults["n"] += 1
        return producer_session_started_present(audit, "producer-skill")

    # Clock: entry=0 (deadline=1000ms). check1 at 500ms (inside deadline → sleep
    # #1, on which the producer emits session-started). check2 at 1200ms (past
    # the bare deadline → busy_fn now sees session-started → extend to 1500ms,
    # sleep #2 writes the terminal). iter3 finds the terminal → TERMINAL.
    ticks = iter([0, 500 * MS, 1200 * MS])
    step = {"n": 0}

    def sleep_fn(_s: float) -> None:
        step["n"] += 1
        if step["n"] == 1:
            # producer comes alive mid-wait: liveness signal first…
            with audit.open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "v": 1,
                            "ts": iso_now(),
                            "skill_id": "producer-skill",
                            "rule_name": None,
                            "outcome": "producer-session-started",
                            "context": {},
                        }
                    )
                    + "\n"
                )
        elif step["n"] == 2:
            # …then its terminal tail-check lands (retry-after-success shape)
            _write_tail_check(audit, "producer-skill", "c1", "tail-check-pass")

    res = _call(
        audit,
        override,
        timeout_ms=1000,
        extend_ms=500,
        sleep_fn=sleep_fn,
        monotonic_ns_fn=lambda: next(ticks),
        producer_busy_fn=counting_busy_fn,
    )
    assert res.outcome is PollOutcome.TERMINAL
    assert res.upstream.outcome == "tail-check-pass"
    # no double-extension: the busy branch fired at most once
    assert busy_consults["n"] == 1
