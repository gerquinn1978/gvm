"""Tests for `gvm_hooks._types` — canonical data contracts (cross-cutting §4, runtime-substrate ADR-RT-003, §4.2)."""

from pathlib import Path

import dataclasses
import pytest

from gvm_hooks._types import (
    CanonicalEvent,
    PredicateSpec,
    Rule,
    RuleManifest,
    PredicateResult,
    RuleEvaluation,
    DispatchPlan,
    DispatchPlanBuilder,
)


# --- CanonicalEvent -------------------------------------------------------


def _make_event(**overrides):
    defaults = dict(
        kind="PreToolUse",
        tool="Read",
        args={"path": "/tmp/foo"},
        result=None,
        session_id="sess-1",
        session_start_ts="2026-05-14T12:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )
    defaults.update(overrides)
    return CanonicalEvent(**defaults)


def test_canonical_event_construction():
    e = _make_event()
    assert e.kind == "PreToolUse"
    assert e.tool == "Read"
    assert e.args == {"path": "/tmp/foo"}
    assert e.result is None
    assert e.session_id == "sess-1"
    assert e.session_start_ts == "2026-05-14T12:00:00.000Z"
    assert e.audit_path == Path("/tmp/audit.jsonl")


def test_canonical_event_is_frozen():
    e = _make_event()
    with pytest.raises(dataclasses.FrozenInstanceError):
        e.kind = "Stop"  # type: ignore[misc]


def test_canonical_event_stop_has_no_tool():
    e = _make_event(kind="Stop", tool=None)
    assert e.tool is None


def test_canonical_event_post_tool_use_carries_result():
    e = _make_event(kind="PostToolUse", result={"content": "hello"})
    assert e.result == {"content": "hello"}


# --- PredicateResult -----------------------------------------------------


def test_predicate_result_pass_kind_defaults_active_when_passed():
    r = PredicateResult(passed=True, reason="ok")
    assert r.pass_kind == "active"


def test_predicate_result_pass_kind_none_when_failed():
    r = PredicateResult(passed=False, reason="boom")
    assert r.pass_kind is None


def test_predicate_result_context_defaults_empty_mapping():
    r = PredicateResult(passed=True, reason="ok")
    assert dict(r.context) == {}


def test_predicate_result_is_frozen():
    r = PredicateResult(passed=True, reason="ok")
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.passed = False  # type: ignore[misc]


def test_predicate_result_vacuous_pass():
    r = PredicateResult(
        passed=True, reason="no precondition matched", pass_kind="vacuous"
    )
    assert r.pass_kind == "vacuous"


# --- Rule / PredicateSpec / RuleManifest ---------------------------------


def _make_rule(**overrides):
    defaults = dict(
        name="experts-logged",
        event="Stop",
        predicate=PredicateSpec(
            type="artefact-existence", config={"path": "log.csv", "must_exist": True}
        ),
        enforcement="block",
        on_error="fail-closed",
        failure_mode="silent-skip",
        gated_artefact_or_tool="log.csv",
        description=None,
        source_section=None,
    )
    defaults.update(overrides)
    return Rule(**defaults)


def test_rule_construction_with_required_fields_only():
    r = _make_rule()
    assert r.name == "experts-logged"
    assert r.predicate.type == "artefact-existence"
    assert r.gated_artefact_or_tool == "log.csv"
    assert r.failure_mode == "silent-skip"
    assert r.source_section is None
    assert r.description is None  # optional field omitted


def test_rule_is_frozen():
    r = _make_rule()
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.name = "renamed"  # type: ignore[misc]


def test_predicate_spec_is_frozen():
    s = PredicateSpec(type="tool-sequence", config={})
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.type = "side-effect"  # type: ignore[misc]


def test_rule_manifest_default_empty_tail_checks():
    m = RuleManifest(skill_id="my-skill", schema_version=1, rules=())
    assert m.tail_checks == ()


def test_rule_manifest_carries_rules_as_tuple():
    r = _make_rule()
    m = RuleManifest(skill_id="my-skill", schema_version=1, rules=(r,))
    assert isinstance(m.rules, tuple)
    assert m.rules[0] is r


# --- RuleEvaluation ------------------------------------------------------


def test_rule_evaluation_passing_carries_result_no_error():
    pr = PredicateResult(passed=True, reason="ok")
    e = RuleEvaluation(
        rule_name="r1",
        skill_id="s1",
        enforcement="block",
        on_error="fail-closed",
        result=pr,
        error=None,
    )
    assert e.result is pr
    assert e.error is None


def test_rule_evaluation_predicate_raised_carries_error_no_result():
    e = RuleEvaluation(
        rule_name="r1",
        skill_id="s1",
        enforcement="block",
        on_error="fail-closed",
        result=None,
        error="ValueError: boom",
    )
    assert e.result is None
    assert e.error == "ValueError: boom"


def test_rule_evaluation_invariant_violation_both_set():
    pr = PredicateResult(passed=True, reason="ok")
    with pytest.raises((ValueError, AssertionError)):
        RuleEvaluation(
            rule_name="r1",
            skill_id="s1",
            enforcement="block",
            on_error="fail-closed",
            result=pr,
            error="should not be set",
        )


def test_rule_evaluation_invariant_violation_both_none():
    with pytest.raises((ValueError, AssertionError)):
        RuleEvaluation(
            rule_name="r1",
            skill_id="s1",
            enforcement="block",
            on_error="fail-closed",
            result=None,
            error=None,
        )


# --- DispatchPlan + DispatchPlanBuilder ---------------------------------


def test_dispatch_plan_is_frozen():
    e = _make_event()
    # Construct via the builder to honour the spec invariant that `config` is
    # populated by stage 0 (Minor-4 from R1 — directly constructing
    # DispatchPlan(config=None) demonstrates a gap between the dataclass and
    # the finalise() guard; the gap itself is tracked as a known item for the
    # post-P1 hardening pass).
    b = DispatchPlanBuilder(monotonic_ns_start=1_000_000)
    b.event = e
    b.config = {
        "audit_path": "/tmp/audit.jsonl"
    }  # placeholder; concrete type in P2-C03
    b.skill_id = "my-skill"
    plan = b.finalise()
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.decision = "block"  # type: ignore[misc]


def test_dispatch_plan_builder_requires_monotonic_ns_start():
    # constructor MUST accept monotonic_ns_start; no default
    b = DispatchPlanBuilder(monotonic_ns_start=42)
    assert b.monotonic_ns_start == 42


def test_dispatch_plan_builder_monotonic_ns_start_is_read_only():
    b = DispatchPlanBuilder(monotonic_ns_start=42)
    with pytest.raises(AttributeError):
        b.monotonic_ns_start = 99  # type: ignore[misc]


def test_dispatch_plan_builder_finalise_returns_frozen_snapshot():
    e = _make_event()
    b = DispatchPlanBuilder(monotonic_ns_start=42)
    b.event = e
    b.config = {"audit_path": "/tmp/audit.jsonl"}  # placeholder, real Config in P2-C03
    b.decision = "allow"
    snapshot = b.finalise()
    assert isinstance(snapshot, DispatchPlan)
    assert snapshot.event is e
    assert snapshot.monotonic_ns_start == 42
    assert snapshot.evaluations == ()
    assert snapshot.reasons == ()


def test_dispatch_plan_builder_finalise_asserts_event_populated():
    b = DispatchPlanBuilder(monotonic_ns_start=42)
    # event not set
    with pytest.raises((AssertionError, ValueError)):
        b.finalise()


def test_dispatch_plan_builder_finalise_asserts_config_populated():
    b = DispatchPlanBuilder(monotonic_ns_start=42)
    b.event = _make_event()
    # config still None (stage 0 didn't populate it)
    with pytest.raises((AssertionError, ValueError)):
        b.finalise()


def test_predicate_result_rejects_none_pass_kind_when_passed():
    with pytest.raises(ValueError):
        PredicateResult(passed=True, reason="ok", pass_kind=None)


def test_predicate_result_rejects_active_pass_kind_when_failed():
    with pytest.raises(ValueError):
        PredicateResult(passed=False, reason="boom", pass_kind="active")


def test_dispatch_plan_rejects_none_config_at_construction():
    """Spec invariant: config must not be None on a constructed DispatchPlan
    (SR-P1-C02-01 — close the dataclass-vs-finalise gap)."""
    e = _make_event()
    with pytest.raises(ValueError):
        DispatchPlan(
            event=e,
            evaluations=(),
            decision="allow",
            reasons=(),
            monotonic_ns_start=1,
            config=None,
            contracts=None,
            skill_id=None,
            manifest_path=None,
        )
