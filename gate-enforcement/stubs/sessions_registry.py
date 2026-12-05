"""Sessions-registry resolution — STUB (honesty-triad ADR-101).

**Current state.** The production code at `src/gvm_hooks/host_adapter/claude_code.py:159`
implements `_resolve_session_start_ts` as: accept the payload's `timestamp`
field if a host provides a usable one, otherwise fall back to `iso_now()`.
Each hook fire within a session therefore receives a fresh wall-clock
timestamp — NOT the first-hook-fire timestamp the spec contracts.

**Spec'd behaviour (not yet wired).** Per DR6-C6 / ADR-RT-009, the session
start timestamp is supposed to be the first-hook-fire wall-clock per
`session_id`, persisted in `registered-skills.json`, and returned identically
to every subsequent hook in the same session. That persistence layer does
not exist; the registry has the persistence primitive (P3 atomic write +
read) but no consumer wires it for sessions.

**Why this is a stub and not a defect.** The function behaves correctly
against the documented `timestamp = "read-but-discarded"` contract
(ADR-RT-003 / §5.1) — Claude Code's payload does not carry the timestamp
field on real fires, so the fallback path is what actually runs in
production. No data loss; no audit-record corruption. The gap surfaces only
for a hypothetical future predicate that needs spec'd per-session timestamp
semantics.

**Real-provider plan.** A future chunk wires:
  1. `claude_code.parse(stdin)` consults `registered-skills.json` for
     `session_id → first_fire_ts`; sets first_fire_ts if absent, reads it
     if present.
  2. `_resolve_session_start_ts` returns the persisted value instead of
     `iso_now()`.
  3. Cleanup of stale session entries on Stop.

**Owner:** Gerard Quinn.
**Expiry:** 2026-08-31 — aligns with the EU AI Act enforcement deadline
(2026-08), at which point either the framework has external users that need
the per-session semantic, or the project archives this stub as a
forever-fallback and updates ADR-RT-003 to reflect the operational reality.

**Stub registration is in `STUBS.md` per honesty-triad ADR-101.** This file
is the path-prefix anchor that satisfies the parser's `PATH_PREFIXES`
constraint; the actual production code lives at the host-adapter module.
"""

from __future__ import annotations

# Intentionally empty. The production implementation is at
# `src/gvm_hooks/host_adapter/claude_code.py:_resolve_session_start_ts`.
# This file exists as the STUBS.md path anchor (honesty-triad ADR-101
# PATH_PREFIXES) for the documented forward-dependency.
