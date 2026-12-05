"""Full-schema audit-record builders — P2-C08.

Produces dict-shaped audit records carrying all 15 fields per
observability \u00a75.1. The typed `AuditRecord` dataclass lands at P6-C05;
until then the wire format is a `dict[str, Any]` and the writer
(`audit/writer.py` stub) accepts any `Mapping[str, Any]`.

Two entry points:
- `build_full_audit_record(builder, *, outcome, reason, rule, result)` \u2014
  the main path used by stages 1.5, 2, 3, 4, 5, 6.
- `build_error_audit_record(builder, error, *, failing_stage)` \u2014 the
  stage-0 fallback (DR6-C10): callable from stage 0 onward because it
  reads only `builder.monotonic_ns_start` and `builder.config` (which
  may be None on stage-0 failures).

Pure functions; no I/O. The writer is the I/O seam.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from typing import Any

from gvm_hooks import __version__
from gvm_hooks._paths import iso_now as _now_iso_z
from gvm_hooks._types import (
    CanonicalEvent,
    DispatchPlanBuilder,
    PredicateResult,
    Rule,
)


_RUNTIME_FAILURE_MODE = "protocol-drift"
_PRE_STAGE_1_PLACEHOLDER = "<unknown-pre-stage-1>"
_RUNTIME_EVENT_PLACEHOLDER = "<runtime-pre-stage-1>"

# P9-C05 — per-field payload caps for `context.args`. When a string-valued
# field listed here exceeds its cap (byte-length, UTF-8), the value is
# replaced with the tamper-evident sentinel {_truncated, _size_bytes,
# _sha256} so the audit trail keeps an integrity reference but the bulk
# is discarded. Composes with P9-C04 (verify_tail backwards-scan): bounded
# records + size-independent reader = no more silent corruption from
# oversize payloads. See specs/forward-notes.md § "fire payload-size cap".
_FIRE_ARG_PAYLOAD_CAP_BYTES = 4096
_PAYLOAD_FIELD_CAPS: dict[str, int] = {
    "content": _FIRE_ARG_PAYLOAD_CAP_BYTES,
    "old_string": _FIRE_ARG_PAYLOAD_CAP_BYTES,
    "new_string": _FIRE_ARG_PAYLOAD_CAP_BYTES,
    "stdout": _FIRE_ARG_PAYLOAD_CAP_BYTES,
    "stderr": _FIRE_ARG_PAYLOAD_CAP_BYTES,
}


def _truncate_payload_field(name: str, value: Any) -> Any:
    """Return ``value`` unchanged unless ``name`` is in `_PAYLOAD_FIELD_CAPS`
    AND ``value`` is a string whose UTF-8 byte-length exceeds the cap.

    Over-cap string values are replaced with the tamper-evident sentinel:
    ``{"_truncated": True, "_size_bytes": <int>, "_sha256": "<64-hex>"}``.

    Non-string values pass through regardless of size (caller's
    responsibility — nested structures are out of scope for v0).
    The cap is strict-greater-than (``>``), not ``>=``: a value exactly
    at the cap passes through unchanged.
    """
    if not isinstance(value, str):
        return value
    cap = _PAYLOAD_FIELD_CAPS.get(name)
    if cap is None:
        return value
    encoded = value.encode("utf-8")
    if len(encoded) <= cap:
        return value
    return {
        "_truncated": True,
        "_size_bytes": len(encoded),
        "_sha256": hashlib.sha256(encoded).hexdigest(),
    }


def _apply_payload_caps(args: dict[str, Any]) -> dict[str, Any]:
    """Apply `_truncate_payload_field` to every top-level field in ``args``.

    Operates on the plain (post-`_to_plain`) dict; does not recurse into
    nested structures by design — the cap is configured per top-level
    field name, matching the tool_input shapes that have produced
    oversize records in the field (Write `content`, Edit `old_string`/
    `new_string`, Bash `stdout`/`stderr`).

    Note on `stdout`/`stderr`: `event.result` (PostToolUse `tool_response`)
    is NOT currently mirrored into the audit record by
    `build_full_audit_record`, so the table entries for `stdout`/`stderr`
    are vacuously satisfied today. They remain in the table as forward
    plumbing — a future chunk that adds `event.result` mirroring will
    thread `_apply_payload_caps` through that new site without changing
    the table.
    """
    return {name: _truncate_payload_field(name, value) for name, value in args.items()}


# --- P9-C06: predicate_context cap-and-collapse (runtime-substrate §4.4) ---
# Whole-object bound on `predicate_context` keeps audit records below the
# ~10 KB combined ceiling that composes with P9-C04's window-independent
# verify_tail. Algorithm is pure and replay-deterministic: same input →
# byte-identical output (Kleppmann DDIA Ch. 11 cap-and-shed under bounded
# memory). Sentinel variants per spec §4.4 table — list-tail marker uses
# `_list_truncated` to remain distinguishable from P9-C05's `_truncated`
# string sentinel when nested in a value position.
# Per-field list cap is tighter than the whole-object cap to leave
# headroom for the surrounding `{rule_name: ctx}` wrapping plus sibling
# fields in the same entry. 3/4 of the whole-object cap is the default
# headroom; pure-implementation choice — spec §4.4 names the fields, not
# the byte values. Step 4 fallback remains the structural guarantee for
# pathological inputs (multiple list fields, unbounded non-list fields).
_LIST_FIELD_CAP_BYTES = _FIRE_ARG_PAYLOAD_CAP_BYTES * 3 // 4
_LIST_FIELD_CAPS: dict[str, int] = {
    "matches": _LIST_FIELD_CAP_BYTES,
    "source_paths": _LIST_FIELD_CAP_BYTES,
    "violations": _LIST_FIELD_CAP_BYTES,
}

# R10 M-7: public wire-format constant. The `_reason` value in the
# step-4 fallback sentinel is consumer-facing (runtime-substrate §4.4
# step 4 sentinel-shape locality table) — a consumer testing
# `record["predicate_context"]["_reason"] == ???` needs an importable
# name. `_FALLBACK_REASON` is retained as a private alias for in-module
# use; new code SHOULD import `PREDICATE_CONTEXT_OVERSIZE_REASON`.
PREDICATE_CONTEXT_OVERSIZE_REASON = "predicate-context-oversize-after-collapse"
_FALLBACK_REASON = PREDICATE_CONTEXT_OVERSIZE_REASON


def _canonical_size(obj: Any) -> int:
    """UTF-8 byte length of canonical JSON (sort_keys=True, no whitespace)."""
    return len(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _truncate_list_field(name: str, value: Any) -> Any:
    """Truncate a list-valued field to its per-field cap, appending the
    list-tail marker as the final element. Non-list values pass through;
    fields not in `_LIST_FIELD_CAPS` pass through.

    The marker shape is::

        {"_list_truncated": True, "_total_items": M, "_kept_items": K,
         "_sha256_of_dropped_tail_json": "<hex>"}

    Cap is strict-`>` (P9-C05 convention): a list whose encoded length
    is exactly at the cap passes through unchanged. K is the largest
    integer for which the truncated list with marker still fits.
    """
    if not isinstance(value, list):
        return value
    cap = _LIST_FIELD_CAPS.get(name)
    if cap is None:
        return value
    if _canonical_size(value) <= cap:
        return value
    total = len(value)
    # Binary search for largest K such that [items[:K]] + [marker] fits.
    lo, hi = 0, total
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        marker_placeholder = {
            "_list_truncated": True,
            "_total_items": total,
            "_kept_items": mid,
            "_sha256_of_dropped_tail_json": "0" * 64,
        }
        candidate = value[:mid] + [marker_placeholder]
        if _canonical_size(candidate) <= cap:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    dropped_json = json.dumps(
        value[best:], sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    marker = {
        "_list_truncated": True,
        "_total_items": total,
        "_kept_items": best,
        "_sha256_of_dropped_tail_json": hashlib.sha256(dropped_json).hexdigest(),
    }
    return value[:best] + [marker]


def _priority_key(
    passed: bool, pass_kind: str | None, rule_name: str
) -> tuple[int, str]:
    """Collapse priority per spec §4.4 step 3.

    0 = vacuous-pass (dropped first), 1 = active-pass, 2 = failed (kept
    longest). Tie-break alphabetical by rule_name for replay determinism.
    Unknown pass_kind on a passing predicate falls to priority 1 — closer
    to active than vacuous, defensive.
    """
    if passed and pass_kind == "vacuous":
        priority = 0
    elif passed:
        priority = 1
    else:
        priority = 2
    return (priority, rule_name)


def cap_predicate_context(
    predicate_context: dict[str, dict[str, Any]],
    priority_signals: dict[str, tuple[bool, str | None]],
    cap_bytes: int = _FIRE_ARG_PAYLOAD_CAP_BYTES,
) -> dict[str, Any]:
    """Four-step cap-and-collapse on a multi-rule `predicate_context`.

    Pure function: no I/O, no wall-clock, no random. Two calls on
    byte-equal inputs return byte-equal outputs (replay determinism per
    spec §4.4 determinism contract).

    Steps (early-exit at the first whose post-condition holds):

    1. Measure unchanged input. Return as-is if ≤ ``cap_bytes``.
    2. Per-entry field truncation. String fields in
       ``_PAYLOAD_FIELD_CAPS`` → P9-C05 sentinel; list fields in
       ``_LIST_FIELD_CAPS`` → list-tail marker. Re-measure.
    3. Drop entries one at a time, lowest-priority first, appending a
       top-level ``_collapsed_rules`` metadata list. Re-measure after
       each drop. Stop when ≤ cap or only the highest-priority entry
       remains.
    4. Whole-object fallback sentinel — replaces the dict entirely with
       ``{_truncated, _size_bytes, _sha256, _reason}``.
    """
    # Step 1.
    if _canonical_size(predicate_context) <= cap_bytes:
        return predicate_context

    # Step 2 — per-entry field truncation. Inner dicts are new copies; the
    # caller's input is not mutated (P9-C05 convention).
    truncated: dict[str, dict[str, Any]] = {}
    for rule_name, ctx in predicate_context.items():
        new_ctx: dict[str, Any] = {}
        for k, v in ctx.items():
            if isinstance(v, str):
                new_ctx[k] = _truncate_payload_field(k, v)
            elif isinstance(v, list):
                new_ctx[k] = _truncate_list_field(k, v)
            else:
                new_ctx[k] = v
        truncated[rule_name] = new_ctx
    if _canonical_size(truncated) <= cap_bytes:
        return truncated

    # Step 3 — collapse rule entries by priority.
    sorted_by_priority = sorted(
        truncated.keys(),
        key=lambda name: _priority_key(
            *priority_signals.get(name, (False, None)), name
        ),
    )
    kept: dict[str, Any] = dict(truncated)
    collapsed: list[str] = []
    # Drop everything except the single highest-priority entry; check fit
    # after each drop. `sorted_by_priority[:-1]` excludes the survivor.
    for to_drop in sorted_by_priority[:-1]:
        del kept[to_drop]
        collapsed.append(to_drop)
        candidate: dict[str, Any] = {**kept, "_collapsed_rules": list(collapsed)}
        if _canonical_size(candidate) <= cap_bytes:
            return candidate

    # Step 4 — whole-object fallback. The single survivor still exceeds
    # the cap; replace the entire predicate_context with the sentinel.
    current_state: dict[str, Any] = (
        {**kept, "_collapsed_rules": list(collapsed)} if collapsed else dict(kept)
    )
    encoded = json.dumps(current_state, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return {
        "_truncated": True,
        "_size_bytes": len(encoded),
        "_sha256": hashlib.sha256(encoded).hexdigest(),
        "_reason": _FALLBACK_REASON,
    }


# R9 C-6: rule_name is None for runtime-emitted records (observability
# \u00a75.1 wins per shared rule 29 \u2014 wire-format spec is the consumer's
# contract). The `event` field's `<runtime-pre-stage-1>` placeholder is
# the runtime-discriminator; rule_name doesn't need to repeat it.


def _to_plain(value: Any) -> Any:
    """Recursively convert a deep-frozen structure back to plain,
    JSON-serialisable types.

    The host adapter deep-freezes `event.args` / `event.result`
    (`host_adapter.claude_code._deep_freeze` — dict -> MappingProxyType,
    list/tuple -> tuple) at every nesting level. `json.dumps` cannot
    serialise a `MappingProxyType`, so a shallow `dict(...)` copy leaves
    nested proxies that crash the audit writer's encoder for any tool
    whose `tool_input` carries a nested object (R14 CR6-7). This thaw is
    the counterpart to `_deep_freeze`: MappingProxyType/Mapping -> dict,
    tuple/list -> list, scalars unchanged — applied recursively.
    """
    if isinstance(value, Mapping):
        return {k: _to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain(item) for item in value]
    return value


def _event_string(event: CanonicalEvent | None) -> str:
    if event is None:
        return _RUNTIME_EVENT_PLACEHOLDER
    if event.tool is None:
        return event.kind
    return f"{event.kind}:{event.tool}"


def build_full_audit_record(
    builder: DispatchPlanBuilder,
    *,
    outcome: str,
    reason: str,
    rule: Rule | None,
    result: PredicateResult | None,
    latency_ms: int | None,
    rule_source: str | None = None,
) -> dict[str, Any]:
    """Build the 15-field audit record for any post-stage-1 outcome.

    `latency_ms=None` is acceptable for the `outside-enabled-roots`
    early-exit path (the spec says latency is irrelevant there).

    `rule_source` (P41-C01, ADR-RT-018): when set (e.g. ``"global"`` for a
    rule that came from the global cross-cutting manifest rather than the
    per-skill ``SKILL.rules.toml``), it is recorded as ``context["rule_source"]``
    so the audit distinguishes the two manifest tiers. Default ``None`` leaves
    ``context`` unchanged — per-skill records are byte-for-byte as before, so
    the canonical 15-field ``AUDIT_RECORD_FIELDS`` set is not widened (user
    decision 2026-05-29: tag inside the free-form ``context`` field, not as a
    16th top-level field).
    """
    event = builder.event
    if event is None:
        # Defensive: callers should only invoke this after stage 1.
        # If event is None, fall back to error-shape for runtime-internal
        # programmer error visibility rather than blowing up.
        return build_error_audit_record(
            builder,
            error=RuntimeError("build_full_audit_record called with event=None"),
            failing_stage=0,
        )

    rule_failure_mode = rule.failure_mode if rule is not None else _RUNTIME_FAILURE_MODE
    rule_name = rule.name if rule is not None else None

    # P4-C01b: copy event.args into context so downstream Stop-hook
    # predicates (notably `tool-sequence`) can match against historical
    # records via `after_arg_match.path_regex` / `expected_command_match.
    # command_regex`. Until this wired, those features were unreachable
    # against the live audit log (surfaced by P4-C01 handover).
    #
    # `event.args` is a recursively-frozen MappingProxyType (P7-C01
    # deep freeze). `_to_plain` thaws it at EVERY depth into plain
    # JSON-serialisable types — a shallow `dict(...)` would leave nested
    # MappingProxyType values that crash the audit writer's encoder
    # (R14 CR6-7). The 4 KB context cap (observability §5.1) is enforced
    # per-field via `_apply_payload_caps` (P9-C05) — over-cap string
    # fields are replaced with the tamper-evident truncation sentinel.
    context: dict[str, Any] = {"args": _apply_payload_caps(_to_plain(event.args))}
    if rule is not None:
        context["gated_artefact_or_tool"] = rule.gated_artefact_or_tool
    if rule_source is not None:
        # P41-C01 (ADR-RT-018): provenance tag for global-manifest rules.
        # Only set when supplied so per-skill records are unchanged.
        context["rule_source"] = rule_source

    predicate_context: dict[str, Any] | None
    pass_kind: str | None
    if result is not None:
        # Invariant: a non-None `result` implies a predicate ran, which
        # requires a matched rule \u2014 therefore `rule_name` is non-None.
        # R10 C-4 / parallel-site discipline: was `assert rule_name is not None`.
        # AssertionError escaped the runtime's catch tuple; raise ValueError
        # so it's caught by `_safe_audit_write` (which catches ValueError).
        if rule_name is None:
            raise ValueError(
                "build_full_audit_record: result present implies rule is not None"
            )
        # `_to_plain`, not `dict(...)` — `result.context` may carry
        # nested frozen structures too (R14 CR6-7 parallel site).
        # P9-C06: enforce the 4 KB whole-object bound declared in
        # observability §5.1 via the cap-and-collapse algorithm in
        # runtime-substrate §4.4. Pure transform; the raw dict is
        # constructed first so callers' invariants on `predicate_context`
        # shape (single-entry-keyed-by-rule-name in the current wire) are
        # preserved when the input fits the cap.
        raw_predicate_context: dict[str, dict[str, Any]] = {
            rule_name: _to_plain(result.context)
        }
        priority_signals: dict[str, tuple[bool, str | None]] = {
            rule_name: (result.passed, result.pass_kind)
        }
        predicate_context = cap_predicate_context(
            raw_predicate_context, priority_signals
        )
        pass_kind = result.pass_kind
    else:
        predicate_context = None
        pass_kind = None

    return {
        "v": 1,
        "ts": _now_iso_z(),
        "monotonic_ns": time.monotonic_ns(),
        "session_id": event.session_id,
        "skill_id": builder.skill_id,
        "rule_name": rule_name,
        "event": _event_string(event),
        "outcome": outcome,
        "reason": reason,
        "context": context,
        "predicate_context": predicate_context,
        "latency_ms": latency_ms,
        "runtime_version": __version__,
        "failure_mode": rule_failure_mode,
        "pass_kind": pass_kind,
    }


def build_error_audit_record(
    builder: DispatchPlanBuilder,
    error: BaseException,
    *,
    failing_stage: int,
) -> dict[str, Any]:
    """Stage-0 fallback (DR6-C10) \u2014 callable from stage 0 onward.

    Uses ONLY fields guaranteed to be set at builder construction time
    (`monotonic_ns_start`) plus optionally-populated stage-0 outputs
    (`config` may be None on stage-0 failures).

    The audit record's `event` field carries the `<runtime-pre-stage-1>`
    placeholder when stage 1 has not yet populated `builder.event`;
    otherwise the canonical event string.
    """
    event = builder.event
    session_id = event.session_id if event is not None else _PRE_STAGE_1_PLACEHOLDER
    skill_id = (
        builder.skill_id if builder.skill_id is not None else _PRE_STAGE_1_PLACEHOLDER
    )
    return {
        "v": 1,
        "ts": _now_iso_z(),
        "monotonic_ns": time.monotonic_ns(),
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": None,  # R9 C-6: observability \u00a75.1 says null for no-rule records
        "event": _event_string(event),
        "outcome": "error",
        "reason": str(error),
        "context": {"failing_stage": failing_stage},
        "predicate_context": None,
        "latency_ms": None,
        "runtime_version": __version__,
        "failure_mode": _RUNTIME_FAILURE_MODE,
        "pass_kind": None,
    }


# --- Module-load self-check (R9 C-4 + R10 I-1) ---------------------------
# Producer/consumer drift detector: assert at import time that BOTH
# builders' output key sets equal `AUDIT_RECORD_FIELDS` (the canonical
# 15-field set in audit/outcomes.py). R9 only covered the error builder
# (parallel-site leak); R10 extends to `build_full_audit_record`.
#
# R10 M-3: this check is a DEVELOPER guard, not a runtime guard. It
# fires at module import time \u2014 if it raises AssertionError, Python
# aborts the import and `gvm_hooks.runtime.dispatch` is never reachable.
# The runtime's catch-all cannot help; the failure mode is a hard
# import failure with a Python traceback (not a `gvm-hooks:`-prefixed
# stderr line). This is intentional: drift between the builders and
# AUDIT_RECORD_FIELDS is a programmer error that MUST surface loudly
# during development, not be papered over at runtime.
def _self_check_audit_record_fields() -> None:
    from pathlib import Path

    from gvm_hooks._types import CanonicalEvent
    from gvm_hooks.audit.outcomes import AUDIT_RECORD_FIELDS

    # DispatchPlanBuilder is already in module scope; no local re-import (R10 M-4).
    sentinel_builder = DispatchPlanBuilder(monotonic_ns_start=0)
    # Branch 1: error builder \u2014 no event populated.
    error_record = build_error_audit_record(
        sentinel_builder, error=ValueError("self-check"), failing_stage=0
    )
    if set(error_record.keys()) != AUDIT_RECORD_FIELDS:
        missing = AUDIT_RECORD_FIELDS - set(error_record.keys())
        extra = set(error_record.keys()) - AUDIT_RECORD_FIELDS
        raise AssertionError(
            f"build_error_audit_record drift vs AUDIT_RECORD_FIELDS: "
            f"missing={missing!r}, extra={extra!r}"
        )
    # Branch 2: full builder with event populated, no rule/result (the
    # `outside-enabled-roots` / `registered-no-match` / `explicitly-no-rules`
    # shape). Most realistic minimal call site.
    sentinel_builder.event = CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args={},
        result=None,
        session_id="self-check",
        session_start_ts="2026-01-01T00:00:00.000Z",
        audit_path=Path("/dev/null"),
    )
    full_record = build_full_audit_record(
        sentinel_builder,
        outcome="registered-no-match",
        reason="",
        rule=None,
        result=None,
        latency_ms=0,
    )
    if set(full_record.keys()) != AUDIT_RECORD_FIELDS:
        missing = AUDIT_RECORD_FIELDS - set(full_record.keys())
        extra = set(full_record.keys()) - AUDIT_RECORD_FIELDS
        raise AssertionError(
            f"build_full_audit_record drift vs AUDIT_RECORD_FIELDS: "
            f"missing={missing!r}, extra={extra!r}"
        )


_self_check_audit_record_fields()
del _self_check_audit_record_fields
