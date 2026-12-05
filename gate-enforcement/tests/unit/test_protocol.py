"""Tests for `gvm_hooks.predicates._protocol` — Predicate structural protocol (ADR-RA-006, ADR-RT-004)."""

from pathlib import Path


from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.predicates._protocol import Predicate


class _ConformingPredicate:
    def evaluate(self, event, config):
        return PredicateResult(passed=True, reason="ok")

    def validate_config(self, config):
        return None


class _MissingValidateConfig:
    def evaluate(self, event, config):
        return PredicateResult(passed=True, reason="ok")


class _MissingEvaluate:
    def validate_config(self, config):
        return None


def test_conforming_class_satisfies_protocol():
    assert isinstance(_ConformingPredicate(), Predicate)


def test_missing_validate_config_fails_protocol():
    assert not isinstance(_MissingValidateConfig(), Predicate)


def test_missing_evaluate_fails_protocol():
    assert not isinstance(_MissingEvaluate(), Predicate)


def test_conforming_predicate_returns_predicate_result():
    p = _ConformingPredicate()
    event = CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args={},
        result=None,
        session_id="s1",
        session_start_ts="2026-05-14T00:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )
    r = p.evaluate(event, {})
    assert isinstance(r, PredicateResult)
    assert r.passed is True
