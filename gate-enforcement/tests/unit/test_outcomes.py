"""Tests for `gvm_hooks.audit.outcomes` — KNOWN_OUTCOMES canonical set (cross-cutting §4.4)."""

import pytest

from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES, is_known_outcome


EXPECTED = {
    "pass",
    "block",
    "warn",
    "error",
    "outside-enabled-roots",
    "explicitly-no-rules",
    "registered-no-match",
    "tail-check-pass",
    "tail-check-fail",
    "tail-check-not-yet-run",
    "proceeding-with-stale-upstream",
    "visibility-emitted",
    "visibility-empty",
    "global-rule-overridden",
    "global-manifest-absent",
    "producer-session-started",
}


def test_known_outcomes_is_frozenset():
    assert isinstance(KNOWN_OUTCOMES, frozenset)


def test_known_outcomes_has_exactly_sixteen_members():
    # 11 from initial spec + 2 from Slice J (visibility-emitted, visibility-empty)
    # + 1 from Slice K / P41-C02 (global-rule-overridden, ADR-RT-018 §5)
    # + 1 from Slice K / P41-C03 (global-manifest-absent, ADR-RT-018 §4)
    # + 1 from P7-C10c / GE-36 (producer-session-started, ADR-CS-007).
    assert len(KNOWN_OUTCOMES) == 16


def test_known_outcomes_membership_matches_spec():
    assert KNOWN_OUTCOMES == EXPECTED


def test_is_known_outcome_accepts_known_values():
    for value in EXPECTED:
        assert is_known_outcome(value)


def test_is_known_outcome_rejects_unknown_values():
    assert not is_known_outcome("bogus")
    assert not is_known_outcome("")
    assert not is_known_outcome(
        "PASS"
    )  # case-sensitive: wire format is kebab-case lowercase


def test_known_outcomes_is_immutable():
    with pytest.raises(AttributeError):
        KNOWN_OUTCOMES.add("new-outcome")  # type: ignore[attr-defined]
