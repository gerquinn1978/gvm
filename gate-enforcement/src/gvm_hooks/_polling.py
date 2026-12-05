"""Consumer-block polling-wait state machine (cross-skill-contracts ADR-CS-004 §5).

Entered by the stage-3 wiring when `consumer_block.evaluate` reports
`NOT_YET_RUN` for a contract — the producer has not yet written a terminal
tail-check, so the consumer waits (rather than racing to first-run tolerance and
silently proceeding past an upstream that is merely mid-session — DR4-C14).

**Polling + busy-producer extension (P7-C10b basic, P7-C10c busy).** This module
re-polls the audit log on the `wait_poll_interval_ms` cadence until a terminal
`tail-check-pass`/`tail-check-fail` appears OR the deadline elapses, checking the
accept-stale override store (lock-free) each iteration. At the FIRST deadline
with still no terminal/override, if the producer is mid-session (a
`producer-session-started` record exists — GE-36 / ADR-CS-007 decision 5) the
deadline is extended ONCE by `wait_extend_for_busy_producer_ms` and polling
continues; an extended deadline that still elapses returns `TIMEOUT_BUSY` (the
caller adds a producer-busy stderr warning on top of the GE-31 first-run
disposition). An absent producer (no session-started record) is NOT extended —
it returns plain `TIMEOUT` straight to first-run tolerance. All numeric defaults
come from `config.ContractsConfig` (single source per shared rule 29 /
ADR-RT-008b); this module restates no numerics.

**Lock-ordering (runtime-substrate ADR-RT-006).** The terminal-outcome query
takes the audit shared lock per iteration and releases it before sleeping; the
override existence check holds no lock (the CLI's atomic rename makes a marker
visible atomically). The consume — which acquires the override-store exclusive
lock — is the WIRING's job at the proceed point, NOT this module's, so no lock is
held across the sleep and the consume never nests inside the audit/registry window.

**GE-N1 carve-out (DR5-C9).** While this wait is active the 200ms p95 budget is
suspended for that fire; the upper bound is `wait_timeout_ms`. The wiring is
responsible for not sampling latency against the budget during the wait.
"""

from __future__ import annotations

import dataclasses
import enum
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from gvm_hooks.consumer_block import (
    UpstreamOutcome,
    find_override,
    load_overrides,
    most_recent_tail_check_outcome,
    producer_session_started_present,
)


class PollOutcome(enum.Enum):
    """How the polling-wait resolved."""

    TERMINAL = "terminal"  # a tail-check-pass/fail appeared → caller re-decides
    OVERRIDE = "override"  # an accept-stale override appeared → caller consumes
    TIMEOUT = "timeout"  # deadline elapsed, producer absent → first-run tolerance
    TIMEOUT_BUSY = "timeout-busy"  # extended deadline elapsed, producer was busy
    # → first-run tolerance PLUS a producer-busy stderr warning (GE-36)


@dataclasses.dataclass(frozen=True, slots=True)
class PollResult:
    """Outcome of `wait_for_upstream`. `upstream` is set iff TERMINAL."""

    outcome: PollOutcome
    upstream: UpstreamOutcome | None


def _default_now() -> datetime:
    return datetime.now(timezone.utc)


def wait_for_upstream(
    *,
    audit_path: Path,
    override_path: Path,
    producer: str,
    contract_name: str,
    poll_interval_ms: int,
    timeout_ms: int,
    extend_ms: int = 0,
    producer_busy_fn: Callable[[], bool] | None = None,
    now_fn: Callable[[], datetime] = _default_now,
    monotonic_ns_fn: Callable[[], int] = time.monotonic_ns,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> PollResult:
    """Poll until a terminal upstream outcome / override appears or timeout.

    Each iteration, in order (cross-skill-contracts §4.2): (1) query the most
    recent terminal tail-check for `(producer, contract_name)` — present →
    `TERMINAL`; (2) lock-free override existence check — a live override for
    `contract_name` → `OVERRIDE`; (3) deadline elapsed → see the busy branch
    below; else sleep one cadence and repeat.

    **Busy-producer extension (GE-36 / ADR-CS-007 decision 5).** At the FIRST
    deadline with still no terminal/override, `producer_busy_fn()` is consulted:
    a busy producer (a `producer-session-started` record exists) extends the
    deadline ONCE by `extend_ms` and polling continues; the second elapse
    returns `TIMEOUT_BUSY`. An absent producer (busy_fn False) returns plain
    `TIMEOUT` immediately. `producer_busy_fn` defaults to a presence query over
    `(audit_path, producer)`; it is injectable for deterministic tests.

    The deadline is anchored at entry off `monotonic_ns_fn` so a wall-clock
    change cannot perturb it; the extension is added to the same monotonic
    anchor (GE-N2 determinism — no wall-clock comparison). `now_fn` is used only
    for override-expiry evaluation. `now_fn`, `monotonic_ns_fn`, `sleep_fn`, and
    `producer_busy_fn` are injectable for deterministic tests.
    """
    if producer_busy_fn is None:
        producer_busy_fn = lambda: producer_session_started_present(  # noqa: E731
            audit_path, producer
        )
    deadline_ns = monotonic_ns_fn() + timeout_ms * 1_000_000
    interval_s = poll_interval_ms / 1000
    extended = False

    while True:
        upstream = most_recent_tail_check_outcome(audit_path, producer, contract_name)
        if upstream is not None:
            return PollResult(PollOutcome.TERMINAL, upstream)

        overrides = load_overrides(override_path)
        if find_override(overrides, contract_name, now=now_fn()) is not None:
            return PollResult(PollOutcome.OVERRIDE, None)

        if monotonic_ns_fn() >= deadline_ns:
            if not extended and producer_busy_fn():
                # Producer is mid-session — extend the deadline ONCE and keep
                # polling rather than racing to first-run tolerance (ADR-CS-007
                # decision 5). Added to the monotonic anchor, not wall-clock.
                deadline_ns += extend_ms * 1_000_000
                extended = True
                sleep_fn(interval_s)
                continue
            # Absent producer → plain TIMEOUT; busy-but-still-incomplete after
            # the one extension → TIMEOUT_BUSY (caller warns + first-run).
            return PollResult(
                PollOutcome.TIMEOUT_BUSY if extended else PollOutcome.TIMEOUT, None
            )

        sleep_fn(interval_s)
