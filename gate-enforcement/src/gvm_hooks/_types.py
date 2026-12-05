"""Canonical data contracts for gvm-hooks.

Single source of truth for the value types consumed across the runtime, predicates,
and observability layers. Every type here is a `dataclass` — frozen for value
types; mutable only for `DispatchPlanBuilder`, the staged builder consumed by
`runtime.dispatch` stages 0..5 and finalised to a frozen `DispatchPlan` at stage 6.

Spec anchors:
- CanonicalEvent — runtime-substrate ADR-RT-003
- PredicateResult — cross-cutting §4.3
- Rule / PredicateSpec / RuleManifest — cross-cutting §4.1
- RuleEvaluation / DispatchPlan / DispatchPlanBuilder — runtime-substrate §4.2

Deferred-type fields (`config`, `contracts`) are typed `Any` here; the concrete
types land in their owning chunks (P2-C03 Config, P7-C04 ContractRegistry).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal


# --- CanonicalEvent (ADR-RT-003) -----------------------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class CanonicalEvent:
    kind: Literal["PreToolUse", "PostToolUse", "Stop"]
    tool: str | None
    args: Mapping[str, Any]
    result: Mapping[str, Any] | None
    session_id: str
    session_start_ts: str  # ISO-8601 UTC
    audit_path: Path


# --- PredicateResult (cross-cutting §4.3) --------------------------------


_PASS_KIND_UNSET: Any = object()  # module-private sentinel; callers never see it.


@dataclasses.dataclass(frozen=True, slots=True)
class PredicateResult:
    passed: bool
    reason: str
    context: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    # When omitted, __post_init__ resolves to "active" if passed else None
    # (cross-cutting §4.3). Explicit None on a passing predicate is rejected —
    # the spec defines pass_kind as load-bearing for the GE-25 partition, so a
    # passing result without active/vacuous is undefined.
    pass_kind: Literal["active", "vacuous"] | None = dataclasses.field(
        default=_PASS_KIND_UNSET
    )

    def __post_init__(self) -> None:
        if self.pass_kind is _PASS_KIND_UNSET:
            resolved: str | None = "active" if self.passed else None
            object.__setattr__(self, "pass_kind", resolved)
            return
        if self.passed and self.pass_kind not in ("active", "vacuous"):
            raise ValueError(
                "PredicateResult(passed=True) requires pass_kind in {'active', 'vacuous'}; "
                f"got {self.pass_kind!r}"
            )
        if not self.passed and self.pass_kind is not None:
            raise ValueError(
                "PredicateResult(passed=False) requires pass_kind=None; "
                f"got {self.pass_kind!r}"
            )


# --- AssertionResult (cross-skill-contracts §5.1) ------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class AssertionResult:
    """Return value of a tail-check assertion module's ``evaluate``.

    Lifted to ``TailCheckResult`` by ``tail_check.run_all`` (DR6-C13:
    when source ``observed`` is omitted, the lift preserves ``{}``,
    never ``None``).
    """

    passed: bool
    reason: str
    observed: Mapping[str, Any] = dataclasses.field(default_factory=dict)


# --- Rule / PredicateSpec / RuleManifest (cross-cutting §4.1) ------------


@dataclasses.dataclass(frozen=True, slots=True)
class PredicateSpec:
    type: str
    config: Mapping[str, Any]


@dataclasses.dataclass(frozen=True, slots=True)
class Rule:
    name: str
    event: str
    predicate: PredicateSpec
    enforcement: Literal["block", "warn"]
    on_error: Literal["fail-closed", "continue"]
    failure_mode: Literal[
        "silent-skip",
        "schema-discipline",
        "triage-bypass",
        "protocol-drift",
        "attribution-loss",
        "contract-drift",
        "coverage-gap",
        "other",
    ]
    gated_artefact_or_tool: str
    description: str | None
    source_section: str | None


@dataclasses.dataclass(frozen=True, slots=True)
class AssertionSpec:
    """Parsed `[[tail_check]].assertion` block (cross-skill-contracts §5.1)."""

    type: str
    config: Mapping[str, Any]


@dataclasses.dataclass(frozen=True, slots=True)
class TailCheckSpec:
    """Parsed `[[tail_check]]` block (cross-skill-contracts §5.1)."""

    name: str
    artefact: Path
    description: str | None
    assertion: AssertionSpec


@dataclasses.dataclass(frozen=True, slots=True)
class RuleManifest:
    skill_id: str
    schema_version: int
    rules: tuple[Rule, ...]
    tail_checks: tuple[TailCheckSpec, ...] = ()


# --- RuleEvaluation / DispatchPlan (runtime-substrate §4.2) --------------


@dataclasses.dataclass(frozen=True, slots=True)
class RuleEvaluation:
    # R10 M-7: distinct from `AuditRecord.rule_name` (`str | None`) \u2014
    # `RuleEvaluation` is per-rule by construction, so `rule_name` here
    # is always a real, non-empty string. Do not relax to `str | None`.
    rule_name: str
    skill_id: str
    enforcement: Literal["block", "warn"]
    on_error: Literal["fail-closed", "continue"]
    result: PredicateResult | None
    error: str | None

    def __post_init__(self) -> None:
        # Load-bearing invariant: exactly one of {result, error} is set.
        if (self.result is None) == (self.error is None):
            raise ValueError(
                "RuleEvaluation requires exactly one of {result, error} to be set "
                f"(result={self.result!r}, error={self.error!r})"
            )


@dataclasses.dataclass(frozen=True, slots=True)
class DispatchPlan:
    event: CanonicalEvent
    evaluations: tuple[RuleEvaluation, ...]
    decision: Literal["allow", "warn", "block"]
    reasons: tuple[str, ...]
    monotonic_ns_start: int
    # Config: concrete type lands in P2-C03; typed Any until then.
    config: Any
    # ContractRegistry: concrete type lands in P7-C04; typed Any until then.
    contracts: Any | None
    skill_id: str | None
    manifest_path: Path | None

    def __post_init__(self) -> None:
        # Spec invariant (runtime-substrate §4.2): event and config are non-optional.
        # Enforce at construction, not just at DispatchPlanBuilder.finalise(), so that
        # direct construction (test fixtures, future shortcuts) cannot ship a malformed plan.
        if self.event is None:
            raise ValueError("DispatchPlan.event must not be None (spec invariant)")
        if self.config is None:
            raise ValueError(
                "DispatchPlan.config must not be None (spec invariant — populated by stage 0)"
            )


# --- DispatchPlanBuilder (mutable; constructor-required monotonic_ns_start) ---


class DispatchPlanBuilder:
    """Mutable, staged builder consumed by `runtime.dispatch` stages 0..5.

    `monotonic_ns_start` is constructor-required and read-only after construction
    (private `_monotonic_ns_start` field exposed via property). This eliminates
    the silent-clobber risk where a later stage could overwrite the dispatch-entry
    monotonic anchor — any such attempt raises AttributeError at the property
    setter boundary. See runtime-substrate §4.2 (DR6-IM-C-15).
    """

    __slots__ = (
        "_monotonic_ns_start",
        "event",
        "evaluations",
        "decision",
        "reasons",
        "config",
        "contracts",
        "skill_id",
        "manifest_path",
    )

    def __init__(self, monotonic_ns_start: int) -> None:
        self._monotonic_ns_start = monotonic_ns_start
        self.event: CanonicalEvent | None = None
        self.evaluations: list[RuleEvaluation] = []
        self.decision: Literal["allow", "warn", "block"] = "allow"
        self.reasons: list[str] = []
        self.config: Any = None
        self.contracts: Any | None = None
        self.skill_id: str | None = None
        self.manifest_path: Path | None = None

    @property
    def monotonic_ns_start(self) -> int:
        return self._monotonic_ns_start

    def finalise(self) -> DispatchPlan:
        """Convert this mutable builder to a frozen `DispatchPlan` snapshot.

        Asserts the load-bearing invariants required by stage 6: `event` populated
        (by stage 1), `config` populated (by stage 0). A missing field is a
        runtime-internal programmer error, not a runtime drift; raise rather than
        silently emit a malformed plan.
        """
        if self.event is None:
            raise ValueError(
                "DispatchPlanBuilder.finalise: event must be populated by stage 1"
            )
        if self.config is None:
            raise ValueError(
                "DispatchPlanBuilder.finalise: config must be populated by stage 0"
            )
        return DispatchPlan(
            event=self.event,
            evaluations=tuple(self.evaluations),
            decision=self.decision,
            reasons=tuple(self.reasons),
            monotonic_ns_start=self._monotonic_ns_start,
            config=self.config,
            contracts=self.contracts,
            skill_id=self.skill_id,
            manifest_path=self.manifest_path,
        )
