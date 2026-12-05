"""End-of-run summary on Stop — P6-C05b.

Implements observability ADR-OB-004 §4.2 + §5.4 + the GE-24 / GE-25 contracts.

`write_end_of_run_summary(session_id)` is the public surface. It reads
`audit.query.iter_records(session_id=session_id)` for the just-closed
session, partitions outcomes (and pass_kind-tagged passes per GE-25),
and writes a multi-line structured block to **stderr** — the surface
Claude Code's hook integration shows inline at skill completion.

**Best-effort fail-open (ADR-RT-001).** The summary MUST NEVER break
Claude Code. Every I/O at the function boundary is wrapped; on failure
the function writes a single-line stderr diagnostic and returns.

**Slice A scope (R13 I-5).** Section headers for tail-checks and exit
assertions ALWAYS render, with zero counts when the buckets are empty.
P7-C09 ships real tail-check records; until then the rows are zero by
construction. The header presence — not the value — is the load-bearing
contract per TC-GE-24-01.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

from gvm_hooks._paths import default_audit_path
from gvm_hooks.audit.query import iter_records

# Pre-stage-1 sentinel from ADR-OB-001 / cross-cutting §4.4. Used to
# distinguish records emitted BEFORE stage 1 (parse failure / stage-0
# config error) from records produced after the manifest could be loaded.
# Centralising the literal here avoids future drift if the sentinel is
# renamed; Pass 1 M-1 fix.
_PRE_STAGE_1_EVENT_SENTINEL = "<runtime-pre-stage-1>"


# --- Public entry point --------------------------------------------------


def write_end_of_run_summary(
    session_id: str, *, audit_path: Path | None = None
) -> None:
    """Render the end-of-run summary for one session to stderr.

    Args:
        session_id: The dispatching Stop event's `CanonicalEvent.session_id`.
        audit_path: Optional override for testability; defaults to
            `_paths.default_audit_path()`.

    Side effect: writes one structured block to `sys.stderr`. Never raises.

    Per ADR-OB-004 numbered steps 1..8:
        1. Filter audit records by session_id.
        2. Header naming skill_id + session_id.
        3. Count outcomes (pass / warn / block / error).
        4. Within pass: partition by `pass_kind` (active / vacuous → pass_through).
        5..6. Tail-check + exit-assertion section headers (zero-count until P7-C09).
        7. Sum `latency_ms`.
        8. Write to stderr.
    """
    resolved = audit_path if audit_path is not None else default_audit_path()
    try:
        records = list(iter_records(resolved, session_id=session_id))
    except OSError as exc:
        # ADR-RT-001 fail-open: the summary is a visibility surface, not a
        # correctness surface. A read failure must not propagate.
        sys.stderr.write(
            f"gvm-hooks: end-of-run summary unavailable: {exc}\n"
        )
        return

    block = _format_summary(session_id, records)
    try:
        sys.stderr.write(block)
    except OSError as exc:
        # If stderr itself is broken there is nowhere to log — swallow and
        # return so dispatch's exit code is preserved (Nygard fail-open).
        try:
            sys.stderr.write(
                f"gvm-hooks: end-of-run summary stderr write failed: {exc}\n"
            )
        except OSError:
            pass


# --- Formatting ----------------------------------------------------------


def _format_summary(session_id: str, records: list[dict]) -> str:
    """Build the multi-line structured block.

    Section headers are ALWAYS present (R13 I-5). The counts may be zero —
    that is meaningful information (TC-GE-25-02: distinguishes all-pass-
    through from manifest-not-loaded).
    """
    # Resolve skill_id from the first record carrying one (most records
    # in a session share the skill; the placeholder `<unknown-pre-stage-1>`
    # is acceptable when no record has resolved a skill yet).
    skill_id = _first_skill_id(records)

    # Step 3 — outcome partition.
    totals = {
        "pass": 0,
        "warn": 0,
        "block": 0,
        "error": 0,
        "tail-check-pass": 0,
        "tail-check-fail": 0,
        "tail-check-not-yet-run": 0,
    }
    # Step 4 — within `pass`, partition by pass_kind.
    active_pass = 0
    pass_through = 0
    # Step 7 — latency aggregation.
    total_latency_ms = 0
    # manifest_loaded heuristic per TC-GE-25-02: a record produced AFTER
    # the manifest loaded carries a real event identity (e.g.
    # `PreToolUse:Read` / `Stop`). Records emitted BEFORE stage 1 (parse
    # failure / stage-0 config error) carry the `<runtime-pre-stage-1>`
    # sentinel per ADR-OB-001. Filter on the sentinel rather than `bool(records)`
    # so a session that produced only pre-stage-1 error records does not
    # falsely flip manifest_loaded=true. Pass 1 M-1 fix.
    manifest_loaded = any(
        record.get("event") not in (None, _PRE_STAGE_1_EVENT_SENTINEL)
        for record in records
    )

    for record in records:
        outcome = record.get("outcome")
        if not isinstance(outcome, str):
            # Malformed / legacy record — skip the outcome bucketing but
            # still attempt to read latency_ms below so a partial record
            # contributes its latency contribution.
            outcome = ""
        if outcome in totals:
            totals[outcome] += 1
        if outcome == "pass":
            pass_kind = record.get("pass_kind")
            if pass_kind == "active":
                active_pass += 1
            else:
                # `pass_kind="vacuous"`, None, or missing/legacy → pass_through.
                # The cross-cutting §4.3 contract treats `None + outcome=pass`
                # on a runtime-emitted record as pass-through (DR7-PD7-C01).
                pass_through += 1
        latency = record.get("latency_ms")
        # Exclude `bool` (which is an `int` subclass in Python) so a record
        # carrying `latency_ms=True` cannot add 1 to the total. Pass 1 M-2 fix.
        if isinstance(latency, int) and not isinstance(latency, bool):
            total_latency_ms += latency

    rules_evaluated = totals["pass"] + totals["warn"] + totals["block"] + totals["error"]

    buf = io.StringIO()
    buf.write("\n")
    buf.write(f"gvm-hooks end-of-run summary (skill={skill_id}, session={session_id})\n")
    # Step 3 — Rules Evaluated section.
    buf.write("Rules Evaluated:\n")
    buf.write(f"  total:             {rules_evaluated}\n")
    buf.write(f"  manifest_loaded={'true' if manifest_loaded else 'false'}\n")
    # Step 3 + 4 — Predicate Verdicts section.
    buf.write("Predicate Verdicts:\n")
    buf.write(f"  active_pass={active_pass}\n")
    buf.write(f"  pass_through={pass_through}\n")
    buf.write(f"  warn={totals['warn']}\n")
    buf.write(f"  block={totals['block']}\n")
    buf.write(f"  error={totals['error']}\n")
    # Step 3 — Enforcement Actions Taken section (block + error-fail-closed).
    enforcement_actions = totals["block"] + totals["error"]
    buf.write("Enforcement Actions Taken:\n")
    buf.write(f"  total:             {enforcement_actions}\n")
    # Step 5 + 6 — Tail-check + exit-assertion section. Counts populated
    # from audit records emitted by `tail_check.run_all` (P7-C09); the
    # outcome strings are registered in `audit/outcomes.KNOWN_OUTCOMES`.
    #
    # `tail-check-not-yet-run` is reserved for a future producer (§5.3
    # poll-deadline path) — Slice I has no code path that emits it
    # because the §5.1 manifest-load fail-fast rejects the only
    # configuration that would produce it (growth-style tail-check
    # without a PreToolUse capture trigger). The row renders as zero
    # until that producer ships (R22 MIN-3).
    buf.write("Exit Assertion Results:\n")
    buf.write(f"  tail-check-pass:      {totals['tail-check-pass']}\n")
    buf.write(f"  tail-check-fail:      {totals['tail-check-fail']}\n")
    buf.write(f"  tail-check-not-yet-run: {totals['tail-check-not-yet-run']}  (reserved — future §5.3 path)\n")
    # Step 7 — duration line.
    buf.write(f"Total latency: {total_latency_ms} ms\n")
    return buf.getvalue()


def _first_skill_id(records: list[dict]) -> str:
    """Return the first non-empty `skill_id` in the record set, or `<unknown>`."""
    for record in records:
        skill = record.get("skill_id")
        if isinstance(skill, str) and skill:
            return skill
    return "<unknown>"
