"""P9-C06 acceptance — `predicate_context` cap-and-collapse enforces the
4 KB whole-object bound in audit records built by `build_full_audit_record`.

Outside-in: drives the runtime stage-6 audit-record-finalisation surface
with pathological predicate-result shapes and asserts the resulting
record's `predicate_context` field is bounded per
`specs/runtime-substrate.md` §4.4.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType

from gvm_hooks import _audit_record
from gvm_hooks._types import (
    CanonicalEvent,
    DispatchPlanBuilder,
    PredicateResult,
    PredicateSpec,
    Rule,
)


_CAP = 4096


def _make_event() -> CanonicalEvent:
    return CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args=MappingProxyType({}),
        result=None,
        session_id="s-acc",
        session_start_ts="2026-05-22T12:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )


def _make_rule(name: str = "r1") -> Rule:
    return Rule(
        name=name,
        event="PreToolUse:Read",
        predicate=PredicateSpec(type="artefact-existence", config={}),
        enforcement="block",
        on_error="fail-closed",
        failure_mode="schema-discipline",
        gated_artefact_or_tool="x",
        description=None,
        source_section=None,
    )


def _predicate_context_bytes(record: dict) -> int:
    # R10 I-1: must mirror production `_canonical_size` exactly —
    # compact separators (no spaces). Default separators add 2 bytes
    # per key:value pair and per list element, producing false-negative
    # cap-violations near the 4096 boundary.
    return len(
        json.dumps(
            record["predicate_context"], sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    )


def test_oversize_predicate_result_produces_bounded_record():
    """Step 2 path: a `matches` list of 10,000 path strings produces a
    record whose `predicate_context` is ≤ 4 KB after list-truncation."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event()
    builder.skill_id = "acc-skill"
    rule = _make_rule()
    # 10 000 path-shaped strings — ~20× the cap.
    matches = [f"/var/data/file-{i:08d}.json" for i in range(10_000)]
    result = PredicateResult(
        passed=False,
        reason="too many matches",
        context={"path_glob": "**/*.json", "matches": matches},
    )

    record = _audit_record.build_full_audit_record(
        builder,
        outcome="block",
        reason="too many matches",
        rule=rule,
        result=result,
        latency_ms=3,
    )

    assert _predicate_context_bytes(record) <= _CAP
    # And the rule entry survives (single-entry context — not collapsed).
    assert "r1" in record["predicate_context"]


def test_under_cap_predicate_context_passes_through_unchanged():
    """Sanity: small predicate results are not mutated by the cap."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event()
    builder.skill_id = "acc-skill"
    rule = _make_rule()
    result = PredicateResult(
        passed=True, reason="ok", context={"matches": ["a", "b", "c"]}
    )

    record = _audit_record.build_full_audit_record(
        builder,
        outcome="pass",
        reason="ok",
        rule=rule,
        result=result,
        latency_ms=1,
    )

    assert record["predicate_context"] == {
        "r1": {"matches": ["a", "b", "c"]}
    }


def test_pathological_single_entry_triggers_whole_object_fallback():
    """Step 4 path: a single entry whose own bytes exceed the cap even
    after step-2 truncation cannot be dropped (it's the highest-priority
    survivor). The whole-object fallback sentinel replaces the dict."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event()
    builder.skill_id = "acc-skill"
    rule = _make_rule()
    # An unbounded field NOT in `_LIST_FIELD_CAPS`, so step 2 can't trim it.
    pathological = {"unknown_field": ["x" * 100 for _ in range(200)]}
    result = PredicateResult(
        passed=False, reason="boom", context=pathological
    )

    record = _audit_record.build_full_audit_record(
        builder,
        outcome="block",
        reason="boom",
        rule=rule,
        result=result,
        latency_ms=2,
    )

    pc = record["predicate_context"]
    assert pc.get("_truncated") is True
    assert pc.get("_reason") == "predicate-context-oversize-after-collapse"
    assert isinstance(pc.get("_size_bytes"), int)
    assert isinstance(pc.get("_sha256"), str) and len(pc["_sha256"]) == 64
    assert _predicate_context_bytes(record) <= _CAP
