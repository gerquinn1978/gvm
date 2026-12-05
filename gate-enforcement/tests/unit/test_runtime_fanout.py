"""P4-C06c — unit tests for the multi-rule fan-out exit-code aggregator.

Covers:
- Precedence matrix: every pairing of (outcome, on_error) collapses to
  the correct exit code per ``_OUTCOME_PRECEDENCE``.
- Backwards compat: single-element evaluations reproduce
  ``_exit_code_for`` exactly for every outcome (no behavioural change
  for single-rule manifests).
- Empty evaluations: defensive default of exit 0 (registered-no-match
  shouldn't reach here, but the function must not crash).

These are pure-function tests; no fixture, no I/O.
"""

from __future__ import annotations

import pytest

from gvm_hooks._types import PredicateSpec, Rule
from gvm_hooks.runtime import (
    _OUTCOME_PRECEDENCE,
    _aggregate_exit_code,
    _exit_code_for,
    _outcome_severity_key,
)


def _rule(*, on_error: str = "fail-closed", name: str = "r") -> Rule:
    return Rule(
        name=name,
        event="Stop",
        predicate=PredicateSpec(type="tool-sequence", config={}),
        enforcement="warn",
        on_error=on_error,  # type: ignore[arg-type]
        failure_mode="silent-skip",
        gated_artefact_or_tool="-",
        description=None,
        source_section=None,
    )


def test_outcome_severity_key_splits_error_by_on_error() -> None:
    assert _outcome_severity_key("error", "continue") == "error-continue"
    assert _outcome_severity_key("error", "fail-closed") == "error-fail-closed"
    # Non-error outcomes pass through unchanged regardless of on_error.
    assert _outcome_severity_key("block", "continue") == "block"
    assert _outcome_severity_key("warn", "fail-closed") == "warn"
    assert _outcome_severity_key("pass", "continue") == "pass"


def test_outcome_severity_key_raises_on_unknown_on_error_for_error() -> None:
    """M-1: defence-in-depth barricade per ADR-RT-005. Stage-4 validation
    should bound on_error to two strings; if a future enum addition
    bypasses stage-4, _outcome_severity_key surfaces the misconfig
    loudly here rather than silently defaulting to error-fail-closed."""
    with pytest.raises(ValueError, match="unexpected on_error"):
        _outcome_severity_key("error", "abort")
    with pytest.raises(ValueError, match="unexpected on_error"):
        _outcome_severity_key("error", "")


def test_precedence_table_is_total_ordering_over_five_keys() -> None:
    """Five precedence keys, strictly increasing severity."""
    assert _OUTCOME_PRECEDENCE == {
        "pass": 0,
        "error-continue": 1,
        "warn": 2,
        "error-fail-closed": 3,
        "block": 4,
    }


@pytest.mark.parametrize(
    "evaluations,expected_exit",
    [
        # Single-rule cases — must match _exit_code_for exactly.
        ([(_rule(), "pass")], 0),
        ([(_rule(), "warn")], 0),
        ([(_rule(on_error="continue"), "error")], 0),
        ([(_rule(on_error="fail-closed"), "error")], 1),
        ([(_rule(), "block")], 1),
        # Two-rule pairs — worst wins.
        ([(_rule(), "pass"), (_rule(), "pass")], 0),
        ([(_rule(), "pass"), (_rule(), "warn")], 0),
        ([(_rule(), "pass"), (_rule(), "block")], 1),
        ([(_rule(), "warn"), (_rule(), "block")], 1),
        ([(_rule(), "block"), (_rule(), "pass")], 1),  # order-independent
        ([(_rule(on_error="continue"), "error"), (_rule(), "pass")], 0),
        ([(_rule(on_error="continue"), "error"), (_rule(), "block")], 1),
        ([(_rule(on_error="fail-closed"), "error"), (_rule(), "pass")], 1),
        # Three-rule mix.
        ([(_rule(), "pass"), (_rule(), "warn"), (_rule(), "block")], 1),
        # M-5: two-error-different-policies row — the most diagnostic case
        # for the on_error splitter. continue (precedence 1) + fail-closed
        # (precedence 3) → worst is 3 → exit 1.
        (
            [
                (_rule(on_error="continue", name="r_cont"), "error"),
                (_rule(on_error="fail-closed", name="r_fc"), "error"),
            ],
            1,
        ),
        # And the inverse — two continue errors only → worst is 1 → exit 0.
        (
            [
                (_rule(on_error="continue", name="r1"), "error"),
                (_rule(on_error="continue", name="r2"), "error"),
            ],
            0,
        ),
    ],
)
def test_aggregate_exit_code_precedence(evaluations, expected_exit) -> None:
    assert _aggregate_exit_code(evaluations) == expected_exit


def test_aggregate_exit_code_empty_defaults_to_zero() -> None:
    """Defensive default: empty list returns 0 (registered-no-match
    shouldn't reach here, but the function must not crash)."""
    assert _aggregate_exit_code([]) == 0


@pytest.mark.parametrize(
    "outcome,on_error,expected_exit",
    [
        ("pass", "fail-closed", 0),
        ("warn", "fail-closed", 0),
        ("error", "continue", 0),
        ("error", "fail-closed", 1),
        ("block", "fail-closed", 1),
    ],
)
def test_single_rule_aggregator_matches_dispatch_end_to_end_contract(
    outcome: str, on_error: str, expected_exit: int
) -> None:
    """Backwards-compat lock: single-rule manifests must produce the
    same dispatch exit code under the new aggregator as the runtime
    historically produced. The legacy ``_exit_code_for`` did NOT split
    on on_error (it returned 1 for any error outcome) — the old code
    short-circuited with ``return 0`` on the `error+continue` branch
    BEFORE calling _exit_code_for. The aggregator centralises both
    concerns; the integration suite covers the end-to-end equivalence.
    These cases lock the equivalence to specific outcomes."""
    rule = _rule(on_error=on_error)
    assert _aggregate_exit_code([(rule, outcome)]) == expected_exit


def test_exit_code_for_legacy_helper_still_used_for_pre_match_paths() -> None:
    """``_exit_code_for`` is still called from
    ``_emit_post_stage1_outcome`` for outcomes that arise BEFORE
    rule selection (outside-enabled-roots, explicitly-no-rules,
    registered-no-match) — none of which carry an on_error policy.
    For those outcomes the helper's coarse on_error-blind behaviour
    is exactly right. Verify it stays correct for those non-error
    outcomes."""
    assert _exit_code_for("pass") == 0
    assert _exit_code_for("warn") == 0
    assert _exit_code_for("block") == 1
    assert _exit_code_for("registered-no-match") == 0
    assert _exit_code_for("outside-enabled-roots") == 0
    assert _exit_code_for("explicitly-no-rules") == 0
