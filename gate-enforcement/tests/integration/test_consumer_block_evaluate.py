"""Acceptance test for the consumer-block decision core (P7-C10a).

TDD-1 surface for this internal-library chunk: `evaluate()` reads a REAL
on-disk audit log + a REAL override file (through the real flock-protected
consume primitive) and returns the consumer-block decision. No mocks — real
files on tmp_path through the real `iter_records` + override-file paths.

Covers the four ADR-CS-004 terminal cases (fail-without-override → BLOCK;
fail-with-override → PROCEED_STALE; pass → PROCEED; no-record →
NOT_YET_RUN) plus the `consume_override` round-trip.
"""

from __future__ import annotations

import json
from pathlib import Path

from gvm_hooks.consumer_block import (
    ConsumerBlockDecision,
    ContractOutcome,
    consume_override,
    evaluate,
)
from gvm_hooks.contracts import Contract, ContractRegistry

_PRODUCER = "gvm-doc-write"
_CONSUMER = "gvm-doc-review"
_CONTRACT = "doc-write-output"
_ARTEFACT = "output.md"


def _registry() -> ContractRegistry:
    return ContractRegistry(
        schema_version=1,
        contracts=(Contract(_CONTRACT, _PRODUCER, _ARTEFACT, (_CONSUMER,)),),
    )


def _write_audit(
    path: Path, outcome: str | None, *, ts: str = "2026-06-03T10:00:01.000Z"
) -> None:
    path.touch()
    if outcome is None:
        return
    # Mirror the real producer tail-check record (tail_check.py): rule_name is
    # None; the contract-linkage name is in context.tail_check_name.
    record = {
        "v": 1,
        "ts": ts,
        "outcome": outcome,
        "event": "Stop",
        "session_id": "S1",
        "skill_id": _PRODUCER,
        "rule_name": None,
        "context": {"tail_check_name": _CONTRACT},
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _write_override(path: Path, *overrides: dict[str, str]) -> None:
    body = {"schema_version": 1, "overrides": list(overrides)}
    path.write_text(json.dumps(body), encoding="utf-8")


def test_blocks_on_upstream_fail_without_override(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    _write_audit(audit, "tail-check-fail")
    override = tmp_path / "overrides.json"  # absent

    decision = evaluate(
        _registry(), consumer=_CONSUMER, audit_path=audit, override_path=override
    )

    assert isinstance(decision, ConsumerBlockDecision)
    assert decision.blocked is True
    assert decision.decisions[0].decision is ContractOutcome.BLOCK_FAIL
    assert decision.block_message is not None
    # message names consumer, producer, artefact, contract (ADR-CS-004 stderr).
    for token in (_CONSUMER, _PRODUCER, _ARTEFACT, _CONTRACT):
        assert token in decision.block_message


def test_proceeds_with_valid_override(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    _write_audit(audit, "tail-check-fail")
    override = tmp_path / "overrides.json"
    _write_override(
        override,
        {
            "contract_name": _CONTRACT,
            "captured_at": "2026-06-03T09:00:00.000Z",
            "expires_at": "2099-01-01T00:00:00.000Z",
        },
    )

    decision = evaluate(
        _registry(), consumer=_CONSUMER, audit_path=audit, override_path=override
    )

    assert decision.blocked is False
    assert decision.decisions[0].decision is ContractOutcome.PROCEED_STALE_OVERRIDE
    assert decision.block_message is None


def test_proceeds_on_upstream_pass(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    _write_audit(audit, "tail-check-pass")
    override = tmp_path / "overrides.json"

    decision = evaluate(
        _registry(), consumer=_CONSUMER, audit_path=audit, override_path=override
    )

    assert decision.blocked is False
    assert decision.decisions[0].decision is ContractOutcome.PROCEED_PASS


def test_not_yet_run_when_no_record(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    _write_audit(audit, None)  # empty log
    override = tmp_path / "overrides.json"

    decision = evaluate(
        _registry(), consumer=_CONSUMER, audit_path=audit, override_path=override
    )

    assert decision.blocked is False
    assert decision.decisions[0].decision is ContractOutcome.NOT_YET_RUN


def test_no_contracts_for_consumer_proceeds(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    _write_audit(audit, "tail-check-fail")
    override = tmp_path / "overrides.json"

    decision = evaluate(
        _registry(),
        consumer="some-other-skill",
        audit_path=audit,
        override_path=override,
    )

    assert decision.blocked is False
    assert decision.decisions == ()


def test_consume_override_round_trip(tmp_path: Path) -> None:
    override = tmp_path / "overrides.json"
    _write_override(
        override,
        {"contract_name": "c-keep", "captured_at": "2026-06-03T09:00:00.000Z"},
        {"contract_name": _CONTRACT, "captured_at": "2026-06-03T09:00:00.000Z"},
    )

    assert consume_override(override, _CONTRACT) is True
    # The other override survives; the consumed one is gone.
    remaining = json.loads(override.read_text(encoding="utf-8"))["overrides"]
    names = [o["contract_name"] for o in remaining]
    assert names == ["c-keep"]
    # Second consume of the same contract finds nothing.
    assert consume_override(override, _CONTRACT) is False


def test_consume_override_absent_file(tmp_path: Path) -> None:
    assert consume_override(tmp_path / "nope.json", _CONTRACT) is False
