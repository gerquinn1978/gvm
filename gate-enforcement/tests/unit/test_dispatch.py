"""P2-C08 production unit test suite for the 8-stage dispatch.

Acceptance-shape coverage lives in `tests/integration/test_dispatch_e2e.py`.
This file targets stage-level branches that are awkward to cover via
subprocess: `_select_matching_rules` arity, `_within_enabled_roots`
edges, `_audit_record` builders, `resolve_skill_folder` walk semantics,
and the `_exit_code_for` mapping. In-process; no subprocess overhead.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks import _audit_record, runtime
from gvm_hooks._types import (
    CanonicalEvent,
    DispatchPlanBuilder,
    PredicateResult,
    PredicateSpec,
    Rule,
    RuleManifest,
)
from gvm_hooks.audit.outcomes import AUDIT_RECORD_FIELDS as _EXPECTED_KEYS
from gvm_hooks.skill_resolution import resolve_skill_folder


# --- _exit_code_for -----------------------------------------------------


@pytest.mark.parametrize(
    "outcome,expected",
    [
        ("pass", 0),
        ("warn", 0),
        ("registered-no-match", 0),
        ("outside-enabled-roots", 0),
        ("explicitly-no-rules", 0),
        # R9 I-7: cover the 3 KNOWN_OUTCOMES added to _EXIT_0_OUTCOMES in
        # R8 I-1 (preemptive for stage-7). Without these tests the
        # parametrise drifts from the canonical set.
        ("tail-check-pass", 0),
        ("tail-check-not-yet-run", 0),
        ("proceeding-with-stale-upstream", 0),
        # P7-C10c / GE-36: producer liveness signal is informational → exit 0.
        ("producer-session-started", 0),
        ("block", 1),
        ("error", 1),
        ("tail-check-fail", 1),
    ],
)
def test_exit_code_for_each_outcome(outcome, expected):
    assert runtime._exit_code_for(outcome) == expected


# --- _within_enabled_roots ---------------------------------------------


def test_within_enabled_roots_cwd_inside(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    nested = root / "a" / "b"
    nested.mkdir(parents=True)
    assert runtime._within_enabled_roots(nested, (root,))


def test_within_enabled_roots_cwd_equals_root(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    assert runtime._within_enabled_roots(root, (root,))


def test_within_enabled_roots_cwd_outside(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    outside = tmp_path / "other"
    outside.mkdir()
    assert not runtime._within_enabled_roots(outside, (root,))


def test_within_enabled_roots_multiple_roots_one_matches(tmp_path):
    r1 = tmp_path / "r1"
    r1.mkdir()
    r2 = tmp_path / "r2"
    r2.mkdir()
    child = r2 / "child"
    child.mkdir()
    assert runtime._within_enabled_roots(child, (r1, r2))


def test_within_enabled_roots_neither_root_matches(tmp_path):
    r1 = tmp_path / "r1"
    r1.mkdir()
    r2 = tmp_path / "r2"
    r2.mkdir()
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert not runtime._within_enabled_roots(other, (r1, r2))


# --- resolve_skill_folder ----------------------------------------------


def test_resolve_skill_folder_finds_immediate_marker(tmp_path):
    root = tmp_path / "skills"
    skill = root / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.rules.toml").touch()
    assert resolve_skill_folder(skill, (root,)) == skill.resolve()


def test_resolve_skill_folder_walks_upward(tmp_path):
    root = tmp_path / "skills"
    skill = root / "my-skill"
    nested = skill / "src" / "deep"
    nested.mkdir(parents=True)
    (skill / "SKILL.rules.toml").touch()
    assert resolve_skill_folder(nested, (root,)) == skill.resolve()


def test_resolve_skill_folder_recognises_no_rules_marker(tmp_path):
    root = tmp_path / "skills"
    skill = root / "no-rules-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.no-rules").touch()
    assert resolve_skill_folder(skill, (root,)) == skill.resolve()


def test_resolve_skill_folder_returns_none_outside_root(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    outside = tmp_path / "other"
    outside.mkdir()
    assert resolve_skill_folder(outside, (root,)) is None


def test_resolve_skill_folder_returns_none_when_no_marker(tmp_path):
    root = tmp_path / "skills"
    nested = root / "not-a-skill" / "deep"
    nested.mkdir(parents=True)
    assert resolve_skill_folder(nested, (root,)) is None


# --- _select_matching_rules --------------------------------------------


def _make_rule(name: str, event: str) -> Rule:
    return Rule(
        name=name,
        event=event,
        predicate=PredicateSpec(type="artefact-existence", config={}),
        enforcement="block",
        on_error="fail-closed",
        failure_mode="schema-discipline",
        gated_artefact_or_tool="x",
        description=None,
        source_section=None,
    )


def _make_event(kind: str, tool: str | None) -> CanonicalEvent:
    return CanonicalEvent(
        kind=kind,  # type: ignore[arg-type]
        tool=tool,
        # MappingProxyType, not a bare dict — match the type fidelity the
        # host adapter always delivers in production (R14 CR6-M3).
        args=MappingProxyType({}),
        result=None,
        session_id="s1",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )


def test_select_matching_rules_kind_only_matches_event_kind():
    manifest = RuleManifest(
        skill_id="s",
        schema_version=1,
        rules=(_make_rule("r1", "PreToolUse"),),
    )
    event = _make_event("PreToolUse", "Read")
    matches = runtime._select_matching_rules(manifest, event)
    assert [r.name for r in matches] == ["r1"]


def test_select_matching_rules_kind_tool_requires_both():
    manifest = RuleManifest(
        skill_id="s",
        schema_version=1,
        rules=(
            _make_rule("r-pre-read", "PreToolUse:Read"),
            _make_rule("r-pre-write", "PreToolUse:Write"),
        ),
    )
    event = _make_event("PreToolUse", "Read")
    matches = runtime._select_matching_rules(manifest, event)
    assert [r.name for r in matches] == ["r-pre-read"]


def test_select_matching_rules_no_match():
    manifest = RuleManifest(
        skill_id="s",
        schema_version=1,
        rules=(_make_rule("r-post", "PostToolUse:Write"),),
    )
    event = _make_event("PreToolUse", "Read")
    assert runtime._select_matching_rules(manifest, event) == []


# --- _audit_record builders --------------------------------------------


def test_build_error_audit_record_has_15_fields_with_event_none():
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    record = _audit_record.build_error_audit_record(
        builder, error=ValueError("boom"), failing_stage=0
    )
    assert set(record.keys()) == _EXPECTED_KEYS
    assert record["outcome"] == "error"
    assert record["event"] == "<runtime-pre-stage-1>"
    assert record["session_id"] == "<unknown-pre-stage-1>"
    assert record["skill_id"] == "<unknown-pre-stage-1>"
    assert record["rule_name"] is None  # R9 C-6: observability \u00a75.1 mandates None
    assert record["failure_mode"] == "protocol-drift"
    assert record["pass_kind"] is None
    assert record["latency_ms"] is None
    assert record["context"] == {"failing_stage": 0}


def test_build_error_audit_record_uses_event_when_present():
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event("PreToolUse", "Read")
    builder.skill_id = "my-skill"
    record = _audit_record.build_error_audit_record(
        builder, error=ValueError("boom"), failing_stage=2
    )
    assert record["event"] == "PreToolUse:Read"
    assert record["session_id"] == "s1"
    assert record["skill_id"] == "my-skill"


def test_build_full_audit_record_pass_carries_pass_kind_active():
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event("PreToolUse", "Read")
    builder.skill_id = "my-skill"
    rule = _make_rule("r1", "PreToolUse:Read")
    result = PredicateResult(passed=True, reason="ok", context={"k": "v"})
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="pass",
        reason="ok",
        rule=rule,
        result=result,
        latency_ms=5,
    )
    assert set(record.keys()) == _EXPECTED_KEYS
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "active"
    assert record["rule_name"] == "r1"
    assert record["predicate_context"] == {"r1": {"k": "v"}}
    assert record["latency_ms"] == 5
    assert record["failure_mode"] == "schema-discipline"


def test_build_full_audit_record_fallback_when_event_none():
    """Defensive: if a caller invokes the full builder with event=None,
    it routes through the error builder rather than crash."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="pass",
        reason="",
        rule=None,
        result=None,
        latency_ms=0,
    )
    assert record["outcome"] == "error"  # fallback shape
    assert set(record.keys()) == _EXPECTED_KEYS


def test_build_full_audit_record_outside_enabled_roots_no_rule():
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event("PreToolUse", "Read")
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="outside-enabled-roots",
        reason="cwd outside",
        rule=None,
        result=None,
        latency_ms=None,
    )
    assert record["outcome"] == "outside-enabled-roots"
    assert record["rule_name"] is None
    assert record["predicate_context"] is None
    assert record["latency_ms"] is None
    assert record["failure_mode"] == "protocol-drift"


def test_audit_record_is_json_serialisable():
    """The wire format must json.dumps cleanly \u2014 no datetime, no Path
    in field values that should be primitives."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event("PreToolUse", "Read")
    record = _audit_record.build_error_audit_record(
        builder, error=ValueError("boom"), failing_stage=0
    )
    # Round-trip via json must not raise.
    text = json.dumps(record)
    reloaded = json.loads(text)
    assert set(reloaded.keys()) == _EXPECTED_KEYS


# --- DispatchPlanBuilder finalise invariants ---------------------------


def test_builder_finalise_raises_when_event_is_none():
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.config = object()  # populated config
    with pytest.raises(ValueError, match="event must be populated"):
        builder.finalise()


def test_builder_finalise_raises_when_config_is_none():
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event("PreToolUse", "Read")
    with pytest.raises(ValueError, match="config must be populated"):
        builder.finalise()


def test_builder_monotonic_ns_start_is_readonly():
    builder = DispatchPlanBuilder(monotonic_ns_start=42)
    with pytest.raises(AttributeError):
        builder.monotonic_ns_start = 99  # type: ignore[misc]
    assert builder.monotonic_ns_start == 42


# --- Stop:Tool rejection (P2-C02 forward-note consumption) -------------


def test_stop_tool_rule_rejected_at_manifest_load(tmp_path):
    """ADR-RA-003: `Stop` carries no tool; `Stop:Read` must raise."""
    from gvm_hooks.errors import ManifestError
    from gvm_hooks.manifest import load_manifest

    manifest = tmp_path / "SKILL.rules.toml"
    manifest.write_text(
        """schema_version = 1
description = "stop tool"

[[rules]]
name = "bad-stop"
event = "Stop:Read"
enforcement = "block"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "x"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "/tmp/x"
""",
        encoding="utf-8",
    )
    with pytest.raises(ManifestError, match="must not carry a tool with 'Stop'"):
        load_manifest(manifest, skill_id="s")


# --- R10 I-7: registered-no-match audit shape (was deleted-test scar) ---


def test_build_full_audit_record_no_rule_no_result_shape():
    """No-rule outcomes (registered-no-match, explicitly-no-rules,
    outside-enabled-roots) produce records with `predicate_context is
    None`, `pass_kind is None`, `failure_mode == "protocol-drift"`.

    P4-C01b: `context` now always carries `args` (a dict copy of
    `event.args`) so downstream predicates like `tool-sequence` can
    match against the historical record. For an event with no args
    the value is an empty dict — the KEY is still present."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = _make_event("PreToolUse", "Read")
    builder.skill_id = "my-skill"
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="registered-no-match",
        reason="",
        rule=None,
        result=None,
        latency_ms=5,
    )
    assert set(record.keys()) == _EXPECTED_KEYS
    assert record["outcome"] == "registered-no-match"
    assert record["context"] == {"args": {}}
    assert record["predicate_context"] is None
    assert record["pass_kind"] is None
    assert record["failure_mode"] == "protocol-drift"
    assert record["rule_name"] is None


def test_build_full_audit_record_carries_event_args_in_context_P4_C01b():
    """P4-C01b: tool-sequence predicate needs `context.args` populated
    on historical records to match `after_arg_match` / `expected_command_match`.
    Verify the args are copied through and the populated dict makes it
    into the record."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args=MappingProxyType({"file_path": "/skills/foo/shared-rules.md"}),
        result=None,
        session_id="s-args",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )
    builder.skill_id = "my-skill"
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="registered-no-match",
        reason="",
        rule=None,
        result=None,
        latency_ms=1,
    )
    assert record["context"]["args"] == {
        "file_path": "/skills/foo/shared-rules.md",
    }


def test_build_full_audit_record_nested_args_are_json_serialisable_CR6_7():
    """R14 CR6-7 — P7-C01 deep-freezes `event.args` recursively, so a
    nested object inside `tool_input` arrives as a `MappingProxyType`.
    A shallow `dict(event.args)` would leave nested proxies that crash
    `json.dumps` in the audit writer, silently dropping the record for
    any tool with structured input (MultiEdit, structured MCP tools).
    The record's `context` must be fully plain and JSON-serialisable."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = CanonicalEvent(
        kind="PreToolUse",
        tool="MultiEdit",
        # Recursively frozen, as the host adapter delivers it.
        args=MappingProxyType(
            {
                "file_path": "/tmp/x.py",
                "edits": (
                    MappingProxyType({"old_string": "a", "new_string": "b"}),
                ),
                "metadata": MappingProxyType({"reviewer": "Fowler"}),
            }
        ),
        result=None,
        session_id="s-nested",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )
    builder.skill_id = "my-skill"
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="registered-no-match",
        reason="",
        rule=None,
        result=None,
        latency_ms=1,
    )
    # Must not raise — every nesting level is plain dict/list now.
    json.dumps(record)
    assert record["context"]["args"]["metadata"] == {"reviewer": "Fowler"}
    assert record["context"]["args"]["edits"] == [
        {"old_string": "a", "new_string": "b"},
    ]


def test_evaluate_one_rule_resolves_tool_sequence_predicate_P7_C01b(tmp_path):
    """A `tool-sequence` rule must resolve through the built-in predicate
    registry — NOT fail at stage 5 with `unknown predicate type`.

    Regression guard for the P7-C01b wiring gap: `runtime` resolved
    predicates through a hardcoded `_PREDICATES` dict (P2-C08) that
    carried only `artefact-existence`, so every `tool-sequence` rule —
    including the Slice A activation-tracking rule — errored at stage 5
    even though P4-C01 had registered `tool-sequence` in
    `predicates.REGISTRY`. The dogfood run surfaced it (2026-05-16)."""
    rule = Rule(
        name="log-expert-after-shared-rules",
        event="Stop",
        predicate=PredicateSpec(
            type="tool-sequence",
            config={
                "after_tool": "Read",
                "after_arg_match": {"path_regex": r"shared-rules\.md$"},
                "within_next_n_calls": 10,
                "expected_tool": "Bash",
                "expected_command_match": {"command_regex": r"log-expert\.py"},
            },
        ),
        enforcement="warn",
        on_error="continue",
        failure_mode="attribution-loss",
        gated_artefact_or_tool="log-expert.py",
        description=None,
        source_section=None,
    )
    event = CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="p7c01b-sess",
        session_start_ts="2026-05-16T10:00:00.000Z",
        # Nonexistent audit path → iter_records yields nothing → the
        # tool-sequence predicate trivially holds (no Read records).
        audit_path=tmp_path / "no-such-audit.jsonl",
    )
    outcome, reason, _result = runtime._evaluate_one_rule(rule, event)
    assert "unknown predicate type" not in reason, (
        f"tool-sequence did not resolve through the registry: {reason!r}"
    )
    assert outcome != "error", (
        f"expected the predicate to evaluate, got error: {reason!r}"
    )


def test_build_full_audit_record_args_coexist_with_gated_artefact():
    """P4-C01b: when a rule populates `gated_artefact_or_tool`, the
    args copy still lands alongside (both keys present in context)."""
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = CanonicalEvent(
        kind="PreToolUse",
        tool="Bash",
        args={"command": "python log-expert.py --name=Beck"},
        result=None,
        session_id="s-coexist",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )
    builder.skill_id = "my-skill"
    rule = Rule(
        name="r1",
        event="PreToolUse:Bash",
        predicate=PredicateSpec(type="tool-sequence", config={}),
        enforcement="block",
        on_error="fail-closed",
        failure_mode="attribution-loss",
        gated_artefact_or_tool="log-expert.py",
        description=None,
        source_section=None,
    )
    result = PredicateResult(passed=True, reason="", context={})
    record = _audit_record.build_full_audit_record(
        builder,
        outcome="pass",
        reason="",
        rule=rule,
        result=result,
        latency_ms=1,
    )
    assert record["context"]["gated_artefact_or_tool"] == "log-expert.py"
    assert record["context"]["args"] == {
        "command": "python log-expert.py --name=Beck",
    }
