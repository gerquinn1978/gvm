"""Tail-check orchestrator (P7-C09, Slice I closer).

Implements ``run_all`` per cross-skill-contracts §5.2 (amended 2026-05-25
for the keyword-only ``artefact: Path`` extension) and ADR-CS-002 (Stop-
event execution).

Module-name discrepancy note: cross-skill-contracts §5.1 AND §5.2 line
360 both use ``_tail_check.py`` (underscore prefix). The implementation
guide's wiring matrix row for ``gvm_hooks.tail_check.run_all`` is
authoritative and uses ``tail_check.py`` without the prefix.
Implementation follows the wiring matrix; surface for follow-up spec
reconciliation (P7-C05 SR-1 sibling — reconciliation sweep must touch
both §5.1 and §5.2; see R22 MIN-4).

Concurrent-write contract (forward-note §P7-C09 #2):
the dispatcher calls ``baselines.capture`` exactly once per session at
first-PreToolUse. Claude Code's hook protocol fires events sequentially
per session (one process per fire), so the process model itself provides
the serialisation. ``baselines`` takes no in-process lock. Revisit if a
future Claude Code release ships concurrent hooks per session.

Audit record context shape (ADR-CS-002 step 4):

    {"artefact": str(result.artefact),
     "tail_check_name": result.tail_check_name,
     "observed": result.observed}

The ``build_tail_check_audit_record`` helper produces the full 15-field
record per observability §5.1; the per-outcome shape lives in ``context``.
"""

from __future__ import annotations

import dataclasses
import inspect
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gvm_hooks import __version__
from gvm_hooks._audit_record import _now_iso_z
from gvm_hooks._types import (
    AssertionResult,
    CanonicalEvent,
    RuleManifest,
    TailCheckSpec,
)
from gvm_hooks.assertions import REGISTRY as ASSERTION_REGISTRY
from gvm_hooks.baselines import BaselineState, normalise_artefact_path


_RUNTIME_FAILURE_MODE = "other"


@dataclasses.dataclass(frozen=True, slots=True)
class TailCheckResult:
    """One per ``[[tail_check]]`` block — lifted from ``AssertionResult``.

    Cross-skill-contracts §5.1 lift rule (DR6-C13): when the source
    ``AssertionResult.observed`` is omitted, the lift preserves ``{}``,
    never ``None``.
    """

    tail_check_name: str
    artefact: Path
    passed: bool
    reason: str
    observed: Mapping[str, Any] = dataclasses.field(default_factory=dict)


def run_all(
    manifest: RuleManifest,
    event: CanonicalEvent,
    baselines: Mapping[str, BaselineState] | None,
    project_root: Path,
) -> tuple[TailCheckResult, ...]:
    """Evaluate every ``TailCheckSpec`` in the manifest.

    Returns one ``TailCheckResult`` per spec. Empty tuple when the
    manifest declares no tail-checks (the "no tail-checks declared"
    regression path).

    First-run tolerance: when ``baselines`` is ``None`` (no baseline
    file at Stop — Stop-only session with non-growth assertions), the
    runner still evaluates stateless assertions like ``content-shape``
    against an empty per-artefact ``BaselineState(existed=False, ...)``.
    The dispatcher in ``runtime.dispatch`` is responsible for surfacing
    ``tail-check-not-yet-run`` for growth-style assertions whose
    manifest-load check passed but whose baseline is absent at Stop.
    Such cases are caught earlier by the §5.1 "Baseline absent at Stop"
    manifest-load fail-fast check in ``manifest.py``; ``run_all`` itself
    is single-responsibility and does not re-emit that diagnostic.
    """
    if not manifest.tail_checks:
        return ()

    results: list[TailCheckResult] = []
    baselines_or_empty: Mapping[str, BaselineState] = baselines or {}
    for spec in manifest.tail_checks:
        result = _evaluate_one(spec, event, baselines_or_empty, project_root)
        results.append(result)
    return tuple(results)


def _evaluate_one(
    spec: TailCheckSpec,
    event: CanonicalEvent,
    baselines: Mapping[str, BaselineState],
    project_root: Path,
) -> TailCheckResult:
    """Dispatch one assertion module and lift its result."""
    assertion_type = spec.assertion.type
    if assertion_type not in ASSERTION_REGISTRY:
        # Spec contract: manifest-load already validated assertion.type
        # against the registry. Reaching here is a runtime-internal
        # programmer error, not a domain error. Surface a failing
        # TailCheckResult so the audit record carries the diagnosis.
        return TailCheckResult(
            tail_check_name=spec.name,
            artefact=spec.artefact,
            passed=False,
            reason=(
                f"runtime: unknown assertion type {assertion_type!r} "
                f"(registry: {sorted(ASSERTION_REGISTRY)})"
            ),
            observed={},
        )

    module = ASSERTION_REGISTRY[assertion_type]
    baseline_shape: str = getattr(module, "BASELINE_SHAPE", "single")

    normalised_path = normalise_artefact_path(str(spec.artefact))

    try:
        assertion_result = _dispatch(
            module=module,
            baseline_shape=baseline_shape,
            event=event,
            config=spec.assertion.config,
            baselines=baselines,
            normalised_artefact=normalised_path,
            project_root=project_root,
        )
    except Exception as exc:  # noqa: BLE001 — assertion raise → failing TailCheckResult
        return TailCheckResult(
            tail_check_name=spec.name,
            artefact=spec.artefact,
            passed=False,
            reason=f"runtime: assertion {assertion_type!r} raised: {exc!r}",
            observed={},
        )

    return _lift(assertion_result, spec)


def _dispatch(
    *,
    module: Any,
    baseline_shape: str,
    event: CanonicalEvent,
    config: Mapping[str, Any],
    baselines: Mapping[str, BaselineState],
    normalised_artefact: str,
    project_root: Path,
) -> AssertionResult:
    """`inspect.signature`-driven dispatch per §5.2 (amended 2026-05-25)."""
    if baseline_shape == "full-mapping":
        # paired-files (the sole full-mapping module) globs the project root
        # itself at Stop and anchors pair derivation to it, so it receives
        # project_root as a keyword-only argument (§5.2 amended 2026-06-02,
        # P7-C08). baselines is still passed (diagnostic only — the module
        # is stateless).
        return module.evaluate(event, config, baselines, project_root=project_root)

    if baseline_shape != "single":
        raise ValueError(
            f"unknown BASELINE_SHAPE={baseline_shape!r} on assertion "
            f"module {module.__name__!r}; expected 'single' or 'full-mapping'"
        )

    # BASELINE_SHAPE = "single": look up the per-artefact baseline.
    baseline_state = baselines.get(
        normalised_artefact,
        BaselineState(existed=False, line_count=None, file_hash=None),
    )

    if _evaluate_accepts_artefact_kwarg(module):
        artefact_abs = project_root / normalised_artefact
        return module.evaluate(event, config, baseline_state, artefact=artefact_abs)

    return module.evaluate(event, config, baseline_state)


def _evaluate_accepts_artefact_kwarg(module: Any) -> bool:
    """Detect the keyword-only ``artefact`` parameter per §5.2 amendment.

    On introspection failure (rare; e.g. a C-implemented ``evaluate``),
    emit a one-line stderr diagnostic naming the module so the
    practitioner can see the degraded path rather than silently masking
    behind a failing TailCheckResult downstream (R22 MIN-8 —
    diagnose-before-fallback).
    """
    try:
        sig = inspect.signature(module.evaluate)
    except (TypeError, ValueError) as exc:
        sys.stderr.write(
            f"gvm-hooks: tail-check artefact-kwarg discovery skipped for "
            f"assertion module {getattr(module, '__name__', module)!r}: "
            f"inspect.signature raised {exc!r}; dispatching without kwarg.\n"
        )
        return False
    param = sig.parameters.get("artefact")
    if param is None:
        return False
    return param.kind == inspect.Parameter.KEYWORD_ONLY


def _lift(assertion_result: AssertionResult, spec: TailCheckSpec) -> TailCheckResult:
    """Lift ``AssertionResult → TailCheckResult`` per §5.1 DR6-C13.

    Preserves ``observed`` verbatim; when the source omits it (default
    ``{}`` on the AssertionResult dataclass), the lift produces ``{}``
    too — never ``None``.
    """
    return TailCheckResult(
        tail_check_name=spec.name,
        artefact=spec.artefact,
        passed=assertion_result.passed,
        reason=assertion_result.reason,
        observed=dict(assertion_result.observed),
    )


# --- Audit record construction ------------------------------------------


def build_tail_check_audit_record(
    *,
    event: CanonicalEvent,
    skill_id: str | None,
    result: TailCheckResult,
    outcome: str,
    latency_ms: int | None,
) -> dict[str, Any]:
    """Build the 15-field audit record for one tail-check evaluation.

    ``outcome`` is one of ``tail-check-pass`` / ``tail-check-fail`` /
    ``tail-check-not-yet-run`` (KNOWN_OUTCOMES — already registered in
    ``audit/outcomes.py``). The per-outcome ``context`` shape follows
    ADR-CS-002 step 4: ``{"artefact": str(result.artefact),
    "tail_check_name": result.tail_check_name, "observed":
    result.observed}``.

    The 4 KB ``context`` size bound (ADR-OB-001) applies in principle.
    For ``content-shape`` (the only assertion shipping in Slice I) the
    observed mapping carries 5 short string/int fields and stays well
    under cap; the cap-and-collapse path is not exercised in this chunk.
    """
    context: dict[str, Any] = {
        "artefact": str(result.artefact),
        "tail_check_name": result.tail_check_name,
        "observed": dict(result.observed),
    }
    return {
        "v": 1,
        "ts": _now_iso_z(),
        "monotonic_ns": time.monotonic_ns(),
        "session_id": event.session_id,
        "skill_id": skill_id,
        "rule_name": None,  # tail-checks are not rules
        "event": f"{event.kind}",
        "outcome": outcome,
        "reason": result.reason,
        "context": context,
        "predicate_context": None,
        "latency_ms": latency_ms,
        "runtime_version": __version__,
        "failure_mode": _RUNTIME_FAILURE_MODE,
        "pass_kind": None,
    }


def outcome_for(result: TailCheckResult) -> str:
    """Map a ``TailCheckResult`` to its audit outcome string."""
    return "tail-check-pass" if result.passed else "tail-check-fail"
