"""P7-C09 — unit tests for ``gvm_hooks.tail_check``.

Covers:

- ``TailCheckResult`` frozen + slots dataclass + observed-default ``{}``
  (DR6-C13 lift contract).
- ``_lift`` preserves ``AssertionResult.observed`` verbatim and produces
  ``{}`` not ``None`` when source omits it.
- ``_evaluate_accepts_artefact_kwarg`` discrimination: keyword-only
  ``artefact`` parameter → True; positional or missing → False.
- ``_dispatch`` branches: ``BASELINE_SHAPE = 'single'`` with + without
  kwarg; ``BASELINE_SHAPE = 'full-mapping'`` receives full mapping;
  unknown shape → ValueError.
- ``run_all`` happy path: returns one ``TailCheckResult`` per spec.
- ``run_all`` empty manifest: returns empty tuple cleanly.
- ``run_all`` unknown assertion type at runtime → failing TailCheckResult
  with diagnostic reason (defence in depth — manifest-load already
  rejects, but the runtime catch is the second barricade).
- ``run_all`` assertion module raise → failing TailCheckResult naming
  the assertion type and exception.
- ``build_tail_check_audit_record`` shape per ADR-CS-002 §4 + the 15
  canonical audit-record fields.
- ``outcome_for`` maps passed → "tail-check-pass", not-passed →
  "tail-check-fail".

TDD-2: no mocks of internal classes. Real fixture assertion modules
constructed via module type per `inspect.signature` introspection.
The only "fake" is a stub `BaselineState` constant (data, not behaviour).
"""

from __future__ import annotations

import types
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks._types import (
    AssertionResult,
    AssertionSpec,
    CanonicalEvent,
    TailCheckSpec,
)
from gvm_hooks.baselines import BaselineState
from gvm_hooks.tail_check import (
    TailCheckResult,
    _dispatch,
    _evaluate_accepts_artefact_kwarg,
    _lift,
    build_tail_check_audit_record,
    outcome_for,
    run_all,
)


# --- Fixtures ------------------------------------------------------------


def _event() -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="test-session",
        session_start_ts="2026-05-25T12:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )


def _spec(*, name: str = "tc1", artefact: str = "output.md") -> TailCheckSpec:
    return TailCheckSpec(
        name=name,
        artefact=Path(artefact),
        description=None,
        assertion=AssertionSpec(type="content-shape", config={"must_contain": "x"}),
    )


# --- TailCheckResult value type -----------------------------------------


def test_tail_check_result_is_frozen() -> None:
    r = TailCheckResult(tail_check_name="x", artefact=Path("a"), passed=True, reason="")
    with pytest.raises(Exception):  # FrozenInstanceError or AttributeError on slots
        r.passed = False  # type: ignore[misc]


def test_tail_check_result_has_slots() -> None:
    assert hasattr(TailCheckResult, "__slots__")
    assert "passed" in TailCheckResult.__slots__


def test_tail_check_result_observed_defaults_empty_dict() -> None:
    r = TailCheckResult(tail_check_name="x", artefact=Path("a"), passed=True, reason="")
    assert r.observed == {}
    assert isinstance(r.observed, dict)


# --- Lift contract -------------------------------------------------------


def test_lift_preserves_observed_verbatim() -> None:
    src = AssertionResult(passed=True, reason="ok", observed={"k": 1, "v": "x"})
    out = _lift(src, _spec())
    assert out.observed == {"k": 1, "v": "x"}


def test_lift_observed_default_empty_when_source_omits() -> None:
    """DR6-C13: source default is {}; lift produces {}, never None."""
    src = AssertionResult(passed=True, reason="ok")  # observed default {}
    out = _lift(src, _spec())
    assert out.observed == {}
    assert out.observed is not None


def test_lift_copies_spec_identity() -> None:
    src = AssertionResult(passed=False, reason="boom")
    out = _lift(src, _spec(name="my-tc", artefact="docs/x.md"))
    assert out.tail_check_name == "my-tc"
    assert out.artefact == Path("docs/x.md")
    assert out.passed is False
    assert out.reason == "boom"


# --- Kwarg detection -----------------------------------------------------


def _make_module(evaluate_fn: Any, baseline_shape: str = "single") -> types.ModuleType:
    mod = types.ModuleType("fake_assertion")
    mod.BASELINE_SHAPE = baseline_shape  # type: ignore[attr-defined]
    mod.evaluate = evaluate_fn  # type: ignore[attr-defined]
    return mod


def test_detects_keyword_only_artefact_param() -> None:
    def evaluate(event, config, baseline_state, *, artefact: Path) -> AssertionResult:
        return AssertionResult(passed=True, reason="")

    mod = _make_module(evaluate)
    assert _evaluate_accepts_artefact_kwarg(mod) is True


def test_rejects_positional_artefact_param() -> None:
    """A positional `artefact` is NOT the documented signature extension."""

    def evaluate(event, config, baseline_state, artefact) -> AssertionResult:
        return AssertionResult(passed=True, reason="")

    mod = _make_module(evaluate)
    assert _evaluate_accepts_artefact_kwarg(mod) is False


def test_rejects_missing_artefact_param() -> None:
    def evaluate(event, config, baseline_state) -> AssertionResult:
        return AssertionResult(passed=True, reason="")

    mod = _make_module(evaluate)
    assert _evaluate_accepts_artefact_kwarg(mod) is False


def test_handles_unintrospectable_evaluate() -> None:
    """A builtin / C-implemented callable that `inspect.signature` rejects
    must degrade to "no kwarg" rather than crashing the dispatcher."""

    mod = types.ModuleType("fake")
    mod.evaluate = sum  # builtin, no usable signature in some interpreters  # type: ignore[attr-defined]
    # Either branch is acceptable behaviour — what we test is no raise.
    _evaluate_accepts_artefact_kwarg(mod)


# --- Dispatch branches ---------------------------------------------------


def test_dispatch_single_shape_passes_artefact_kwarg_when_declared(
    tmp_path: Path,
) -> None:
    calls: dict[str, Any] = {}

    def evaluate(event, config, baseline_state, *, artefact: Path) -> AssertionResult:
        calls["artefact"] = artefact
        calls["baseline_state"] = baseline_state
        return AssertionResult(passed=True, reason="ok")

    mod = _make_module(evaluate, baseline_shape="single")
    project_root = tmp_path
    out = _dispatch(
        module=mod,
        baseline_shape="single",
        event=_event(),
        config={},
        baselines={
            "output.md": BaselineState(existed=True, line_count=1, file_hash="x")
        },
        normalised_artefact="output.md",
        project_root=project_root,
    )
    assert out.passed is True
    assert calls["artefact"] == project_root / "output.md"
    assert calls["baseline_state"].existed is True


def test_dispatch_single_shape_omits_artefact_kwarg_when_undeclared(
    tmp_path: Path,
) -> None:
    seen: list[Any] = []

    def evaluate(event, config, baseline_state) -> AssertionResult:
        seen.append((event, config, baseline_state))
        return AssertionResult(passed=True, reason="ok")

    mod = _make_module(evaluate, baseline_shape="single")
    _dispatch(
        module=mod,
        baseline_shape="single",
        event=_event(),
        config={"k": "v"},
        baselines={
            "output.md": BaselineState(existed=True, line_count=1, file_hash="x")
        },
        normalised_artefact="output.md",
        project_root=tmp_path,
    )
    assert len(seen) == 1
    assert seen[0][1] == {"k": "v"}


def test_dispatch_single_shape_synthesises_absent_baseline_state(
    tmp_path: Path,
) -> None:
    seen: list[Any] = []

    def evaluate(event, config, baseline_state) -> AssertionResult:
        seen.append(baseline_state)
        return AssertionResult(passed=True, reason="ok")

    mod = _make_module(evaluate, baseline_shape="single")
    _dispatch(
        module=mod,
        baseline_shape="single",
        event=_event(),
        config={},
        baselines={},  # no entry for the artefact
        normalised_artefact="missing.md",
        project_root=tmp_path,
    )
    state: BaselineState = seen[0]
    assert state.existed is False
    assert state.line_count is None
    assert state.file_hash is None


def test_dispatch_full_mapping_passes_entire_baselines(tmp_path: Path) -> None:
    seen: list[Any] = []
    seen_root: list[Any] = []

    # Full-mapping modules (paired-files) receive project_root keyword-only
    # per §5.2 (amended 2026-06-02, P7-C08): they glob the project root at
    # Stop, so the dispatcher threads project_root through.
    def evaluate(event, config, baselines, *, project_root) -> AssertionResult:
        seen.append(baselines)
        seen_root.append(project_root)
        return AssertionResult(passed=True, reason="ok")

    mod = _make_module(evaluate, baseline_shape="full-mapping")
    full = {
        "a.md": BaselineState(existed=True, line_count=1, file_hash="x"),
        "b.md": BaselineState(existed=True, line_count=2, file_hash="y"),
    }
    _dispatch(
        module=mod,
        baseline_shape="full-mapping",
        event=_event(),
        config={},
        baselines=full,
        normalised_artefact="a.md",
        project_root=tmp_path,
    )
    assert seen[0] == full
    assert seen_root[0] == tmp_path


def test_dispatch_unknown_baseline_shape_raises(tmp_path: Path) -> None:
    def evaluate(*args, **kwargs) -> AssertionResult:
        return AssertionResult(passed=True, reason="ok")

    mod = _make_module(evaluate, baseline_shape="bogus")
    with pytest.raises(ValueError, match="unknown BASELINE_SHAPE"):
        _dispatch(
            module=mod,
            baseline_shape="bogus",
            event=_event(),
            config={},
            baselines={},
            normalised_artefact="a.md",
            project_root=tmp_path,
        )


# --- run_all -------------------------------------------------------------


class _FakeManifest:
    """Minimal duck-typed RuleManifest stand-in (avoids construction noise)."""

    def __init__(self, tail_checks: tuple[TailCheckSpec, ...]) -> None:
        self.tail_checks = tail_checks


def test_run_all_empty_manifest_returns_empty_tuple(tmp_path: Path) -> None:
    out = run_all(
        manifest=_FakeManifest(()),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out == ()


def test_run_all_handles_none_baselines_gracefully(tmp_path: Path) -> None:
    """First-run tolerance: baselines=None for stateless assertions."""
    spec = TailCheckSpec(
        name="t",
        artefact=Path("output.md"),
        description=None,
        assertion=AssertionSpec(
            type="content-shape", config={"must_contain": "[Author:"}
        ),
    )
    (tmp_path / "output.md").write_text("[Author: Brooks]\n", encoding="utf-8")
    out = run_all(
        manifest=_FakeManifest((spec,)),  # type: ignore[arg-type]
        event=_event(),
        baselines=None,
        project_root=tmp_path,
    )
    assert len(out) == 1
    assert out[0].passed is True


def test_run_all_unknown_assertion_type_at_runtime_returns_failing_result(
    tmp_path: Path,
) -> None:
    """Runtime-internal defence: manifest-load already rejects, but the
    runtime catch is the second barricade (McConnell layered defence)."""
    spec = TailCheckSpec(
        name="t",
        artefact=Path("output.md"),
        description=None,
        assertion=AssertionSpec(type="bogus-type", config={}),
    )
    out = run_all(
        manifest=_FakeManifest((spec,)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert len(out) == 1
    assert out[0].passed is False
    assert "bogus-type" in out[0].reason
    assert out[0].observed == {}


def test_run_all_lifts_assertion_raise_to_failing_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Assertion module raising → failing TailCheckResult, never propagates."""

    def evaluate(event, config, baseline_state, *, artefact: Path) -> AssertionResult:
        raise RuntimeError("kaboom")

    fake_mod = _make_module(evaluate, baseline_shape="single")
    from gvm_hooks import tail_check as tc_mod

    monkeypatch.setitem(tc_mod.ASSERTION_REGISTRY, "content-shape", fake_mod)

    spec = TailCheckSpec(
        name="t",
        artefact=Path("output.md"),
        description=None,
        assertion=AssertionSpec(type="content-shape", config={}),
    )
    out = run_all(
        manifest=_FakeManifest((spec,)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert len(out) == 1
    assert out[0].passed is False
    assert "kaboom" in out[0].reason
    assert "content-shape" in out[0].reason


# --- Audit record construction ------------------------------------------


def test_build_audit_record_has_15_canonical_fields() -> None:
    from gvm_hooks.audit.outcomes import AUDIT_RECORD_FIELDS

    record = build_tail_check_audit_record(
        event=_event(),
        skill_id="my-skill",
        result=TailCheckResult(
            tail_check_name="t",
            artefact=Path("output.md"),
            passed=True,
            reason="ok",
            observed={"k": "v"},
        ),
        outcome="tail-check-pass",
        latency_ms=12,
    )
    assert set(record.keys()) == AUDIT_RECORD_FIELDS


def test_build_audit_record_context_shape_matches_adr_cs_002_step_4() -> None:
    """ADR-CS-002 §4 mandates {artefact, tail_check_name, observed}."""
    record = build_tail_check_audit_record(
        event=_event(),
        skill_id="x",
        result=TailCheckResult(
            tail_check_name="my-tc",
            artefact=Path("docs/output.md"),
            passed=True,
            reason="",
            observed={"line_count": 42},
        ),
        outcome="tail-check-pass",
        latency_ms=0,
    )
    ctx = record["context"]
    assert ctx == {
        "artefact": "docs/output.md",
        "tail_check_name": "my-tc",
        "observed": {"line_count": 42},
    }


def test_build_audit_record_rule_name_is_none() -> None:
    """Tail-checks are not rules; rule_name field MUST be None."""
    record = build_tail_check_audit_record(
        event=_event(),
        skill_id="x",
        result=TailCheckResult(
            tail_check_name="t",
            artefact=Path("a"),
            passed=True,
            reason="",
        ),
        outcome="tail-check-pass",
        latency_ms=0,
    )
    assert record["rule_name"] is None


def test_build_audit_record_pass_kind_is_none_for_tail_checks() -> None:
    """pass_kind is a predicate-side concept; tail-checks emit None."""
    record = build_tail_check_audit_record(
        event=_event(),
        skill_id="x",
        result=TailCheckResult(
            tail_check_name="t",
            artefact=Path("a"),
            passed=True,
            reason="",
        ),
        outcome="tail-check-pass",
        latency_ms=0,
    )
    assert record["pass_kind"] is None


# --- outcome_for ---------------------------------------------------------


def test_outcome_for_passing_result() -> None:
    r = TailCheckResult(tail_check_name="t", artefact=Path("a"), passed=True, reason="")
    assert outcome_for(r) == "tail-check-pass"


def test_outcome_for_failing_result() -> None:
    r = TailCheckResult(
        tail_check_name="t", artefact=Path("a"), passed=False, reason="x"
    )
    assert outcome_for(r) == "tail-check-fail"
