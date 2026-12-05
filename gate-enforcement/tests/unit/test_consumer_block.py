"""Unit tests for ``gvm_hooks.consumer_block`` (P7-C10a).

Value-type invariants, the pure ``decide`` branch matrix, most-recent-outcome
semantics over a real audit log, override expiry / default-TTL / malformed
fail-safe, and a TDD-3 realistic-fixture variant (interleaved foreign records
where an earlier pass precedes the latest fail; BOM-prefixed override store;
expired + missing-expires_at overrides).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gvm_hooks.consumer_block import (
    AcceptStaleOverride,
    ConsumerBlockDecision,
    Contract,
    ContractOutcome,
    UpstreamOutcome,
    consume_override,
    decide,
    find_override,
    load_overrides,
    most_recent_tail_check_outcome,
    producer_session_started_present,
)


def _now() -> datetime:
    return datetime(2026, 6, 3, 12, 0, 0, tzinfo=timezone.utc)


def _c(name: str, producer: str = "prod", artefact: str = "a.md") -> Contract:
    return Contract(name, producer, artefact, ("cons",))


# --- value types ----------------------------------------------------------


def test_override_is_frozen_and_slotted() -> None:
    o = AcceptStaleOverride("c", "2026-06-03T09:00:00.000Z")
    assert hasattr(AcceptStaleOverride, "__slots__")
    assert o.expires_at is None
    with pytest.raises(Exception):
        o.contract_name = "x"  # type: ignore[misc]


def test_decision_types_are_frozen() -> None:
    d = ConsumerBlockDecision(blocked=False, decisions=(), block_message=None)
    with pytest.raises(Exception):
        d.blocked = True  # type: ignore[misc]


# --- decide() branch matrix (pure) ----------------------------------------


def _pass() -> UpstreamOutcome:
    return UpstreamOutcome("tail-check-pass", "2026-06-03T10:00:00.000Z")


def _fail() -> UpstreamOutcome:
    return UpstreamOutcome("tail-check-fail", "2026-06-03T10:00:00.000Z")


def test_decide_pass_proceeds() -> None:
    d = decide([_c("c")], outcomes={"c": _pass()}, override_present={"c": False})
    assert d.blocked is False
    assert d.decisions[0].decision is ContractOutcome.PROCEED_PASS
    assert d.block_message is None


def test_decide_fail_without_override_blocks() -> None:
    d = decide([_c("c")], outcomes={"c": _fail()}, override_present={"c": False})
    assert d.blocked is True
    assert d.decisions[0].decision is ContractOutcome.BLOCK_FAIL
    assert d.block_message is not None


def test_decide_fail_with_override_proceeds_stale() -> None:
    d = decide([_c("c")], outcomes={"c": _fail()}, override_present={"c": True})
    assert d.blocked is False
    assert d.decisions[0].decision is ContractOutcome.PROCEED_STALE_OVERRIDE


def test_decide_no_record_not_yet_run() -> None:
    d = decide([_c("c")], outcomes={"c": None}, override_present={"c": False})
    assert d.blocked is False
    assert d.decisions[0].decision is ContractOutcome.NOT_YET_RUN


def test_decide_unrecognised_outcome_fails_closed() -> None:
    # I-3: an UpstreamOutcome with a non-terminal outcome string must BLOCK
    # (fail-closed), never silently PROCEED.
    weird = UpstreamOutcome("tail-check-unknown", "2026-06-03T10:00:00.000Z")
    d = decide([_c("c")], outcomes={"c": weird}, override_present={"c": False})
    assert d.blocked is True
    assert d.decisions[0].decision is ContractOutcome.BLOCK_FAIL
    assert "unrecognised" in d.block_message  # type: ignore[operator]


def test_block_message_renders_consumer_names_not_tuple_repr() -> None:
    # I-2: the stderr message must name the consumer skill(s), not render the
    # Python tuple repr.
    contract = Contract("c", "prod", "a.md", ("gvm-doc-review", "gvm-test"))
    d = decide([contract], outcomes={"c": _fail()}, override_present={"c": False})
    msg = d.block_message
    assert msg is not None
    assert "gvm-doc-review, gvm-test" in msg
    assert "('" not in msg and "',)" not in msg  # no tuple repr leaked


def test_decide_block_if_any_among_many() -> None:
    contracts = [_c("ok"), _c("bad"), _c("new")]
    d = decide(
        contracts,
        outcomes={"ok": _pass(), "bad": _fail(), "new": None},
        override_present={"ok": False, "bad": False, "new": False},
    )
    assert d.blocked is True
    kinds = {dec.contract.name: dec.decision for dec in d.decisions}
    assert kinds["ok"] is ContractOutcome.PROCEED_PASS
    assert kinds["bad"] is ContractOutcome.BLOCK_FAIL
    assert kinds["new"] is ContractOutcome.NOT_YET_RUN
    # block_message names the failing contract, not a passing one.
    assert "bad" in d.block_message  # type: ignore[operator]


# --- most_recent_tail_check_outcome ---------------------------------------


def _append(
    path: Path,
    *,
    ts: str,
    outcome: str,
    skill_id: str,
    tail_check_name: str | None = None,
) -> None:
    # Mirror the REAL producer tail-check record (tail_check.py): rule_name is
    # None and the contract-linkage name lives in context.tail_check_name — NOT
    # in the top-level rule_name field (Finding A realistic fixture).
    record: dict[str, object] = {
        "v": 1,
        "ts": ts,
        "monotonic_ns": 1,
        "event": "Stop",
        "session_id": "S1",
        "skill_id": skill_id,
        "rule_name": None,
        "outcome": outcome,
        "context": {"tail_check_name": tail_check_name} if tail_check_name else {},
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def test_most_recent_picks_last_terminal(tmp_path: Path) -> None:
    audit = tmp_path / "a.jsonl"
    audit.touch()
    _append(
        audit,
        ts="2026-06-03T10:00:01.000Z",
        outcome="tail-check-pass",
        skill_id="prod",
        tail_check_name="c",
    )
    _append(
        audit,
        ts="2026-06-03T10:00:02.000Z",
        outcome="tail-check-fail",
        skill_id="prod",
        tail_check_name="c",
    )
    out = most_recent_tail_check_outcome(audit, "prod", "c")
    assert out is not None
    assert out.outcome == "tail-check-fail"
    assert out.ts == "2026-06-03T10:00:02.000Z"


def test_most_recent_filters_other_producer_and_contract(tmp_path: Path) -> None:
    audit = tmp_path / "a.jsonl"
    audit.touch()
    # foreign producer (filtered by skill_id)
    _append(
        audit, ts="t1", outcome="tail-check-fail", skill_id="other", tail_check_name="c"
    )
    # right producer, wrong contract name (filtered by context.tail_check_name)
    _append(
        audit,
        ts="t2",
        outcome="tail-check-fail",
        skill_id="prod",
        tail_check_name="other",
    )
    # non-terminal outcome (filtered by outcome)
    _append(audit, ts="t3", outcome="pass", skill_id="prod", tail_check_name="c")
    # a record carrying the name in rule_name but NOT context — the OLD wrong
    # shape; must NOT match (guards against the Finding A regression).
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "v": 1,
                    "ts": "t4",
                    "outcome": "tail-check-fail",
                    "skill_id": "prod",
                    "rule_name": "c",
                    "event": "Stop",
                    "session_id": "S1",
                    "context": {},
                },
                separators=(",", ":"),
            )
            + "\n"
        )
    assert most_recent_tail_check_outcome(audit, "prod", "c") is None


def test_most_recent_absent_file(tmp_path: Path) -> None:
    assert most_recent_tail_check_outcome(tmp_path / "nope.jsonl", "prod", "c") is None


# --- producer_session_started_present (GE-36 / ADR-CS-007) ----------------


def test_session_started_present_true_when_emitted(tmp_path: Path) -> None:
    audit = tmp_path / "a.jsonl"
    audit.touch()
    _append(audit, ts="t1", outcome="producer-session-started", skill_id="prod")
    assert producer_session_started_present(audit, "prod") is True


def test_session_started_absent_when_not_emitted(tmp_path: Path) -> None:
    audit = tmp_path / "a.jsonl"
    audit.touch()
    _append(audit, ts="t1", outcome="pass", skill_id="prod")
    assert producer_session_started_present(audit, "prod") is False


def test_session_started_filters_other_producer(tmp_path: Path) -> None:
    audit = tmp_path / "a.jsonl"
    audit.touch()
    _append(audit, ts="t1", outcome="producer-session-started", skill_id="other")
    assert producer_session_started_present(audit, "prod") is False


def test_session_started_absent_file(tmp_path: Path) -> None:
    assert producer_session_started_present(tmp_path / "nope.jsonl", "prod") is False


# --- override expiry / default --------------------------------------------


def test_find_override_default_ttl_live(tmp_path: Path) -> None:
    # captured 1h before now, no expires_at → default 24h TTL → still live.
    ov = AcceptStaleOverride("c", "2026-06-03T11:00:00.000Z")
    assert find_override([ov], "c", now=_now()) is ov


def test_find_override_default_ttl_expired() -> None:
    # captured 25h before now, no expires_at → default 24h TTL → expired.
    ov = AcceptStaleOverride("c", "2026-06-02T11:00:00.000Z")
    assert find_override([ov], "c", now=_now()) is None


def test_find_override_explicit_expiry_past() -> None:
    ov = AcceptStaleOverride(
        "c", "2026-06-03T11:00:00.000Z", expires_at="2026-06-03T11:30:00.000Z"
    )
    assert find_override([ov], "c", now=_now()) is None


def test_find_override_uncomputable_expiry_denied() -> None:
    # captured_at unparseable AND no expires_at → cannot bound → DENY (not
    # permanent allow). DR6-C13.
    ov = AcceptStaleOverride("c", "not-a-timestamp")
    assert find_override([ov], "c", now=_now()) is None


def test_find_override_name_mismatch() -> None:
    ov = AcceptStaleOverride("other", "2026-06-03T11:00:00.000Z")
    assert find_override([ov], "c", now=_now()) is None


# --- malformed override store → fail-safe deny ----------------------------


def test_load_overrides_absent(tmp_path: Path) -> None:
    assert load_overrides(tmp_path / "nope.json") == ()


def test_load_overrides_malformed_json_denies(tmp_path: Path) -> None:
    p = tmp_path / "o.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_overrides(p) == ()  # warn + empty, never grants


def test_load_overrides_wrong_envelope_denies(tmp_path: Path) -> None:
    p = tmp_path / "o.json"
    p.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")  # no 'overrides'
    assert load_overrides(p) == ()


def test_load_overrides_skips_malformed_entry_keeps_good(tmp_path: Path) -> None:
    p = tmp_path / "o.json"
    p.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "overrides": [
                    {"contract_name": "", "captured_at": "x"},  # empty name → skip
                    {
                        "contract_name": "good",
                        "captured_at": "2026-06-03T09:00:00.000Z",
                    },
                    {"captured_at": "missing-name"},  # no name → skip
                ],
            }
        ),
        encoding="utf-8",
    )
    out = load_overrides(p)
    assert [o.contract_name for o in out] == ["good"]


# --- consume_override edge cases ------------------------------------------


def test_consume_override_malformed_store_returns_false(tmp_path: Path) -> None:
    p = tmp_path / "o.json"
    p.write_text("garbage", encoding="utf-8")
    assert consume_override(p, "c") is False


def test_load_overrides_schema_version_mismatch_denies(tmp_path: Path) -> None:
    # M-1 (M-C: renamed — exercises load_overrides, which shares
    # _parse_override_doc with consume_override): a v2 store (or
    # `schema_version = true`) must not be parsed as v1.
    p = tmp_path / "o.json"
    p.write_text(json.dumps({"schema_version": 2, "overrides": []}), encoding="utf-8")
    assert load_overrides(p) == ()
    p.write_text(
        json.dumps({"schema_version": True, "overrides": []}), encoding="utf-8"
    )
    assert load_overrides(p) == ()


def test_consume_override_budget_exhausted_returns_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # M-2 + I-1: when the fd's inode never matches the on-disk file (a
    # pathologically-rotating store), the re-stat budget exhausts and consume
    # aborts fail-closed (returns False), rather than mutating a stale inode.
    import gvm_hooks.consumer_block as cb

    p = tmp_path / "o.json"
    p.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "overrides": [
                    {"contract_name": "c", "captured_at": "2026-06-03T09:00:00.000Z"}
                ],
            }
        ),
        encoding="utf-8",
    )

    class _Bogus:
        st_ino = -1  # never equals a real inode → forces re-stat mismatch

    monkeypatch.setattr(cb.os, "fstat", lambda _fd: _Bogus())
    assert consume_override(p, "c") is False
    # The override survives — nothing was consumed.
    remaining = json.loads(p.read_text(encoding="utf-8"))["overrides"]
    assert [o["contract_name"] for o in remaining] == ["c"]


def test_consume_override_file_deleted_between_open_and_stat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # M-2: the disk_ino-None branch (file unlinked between open and stat) →
    # proceed against the still-open fd's content rather than looping.
    p = tmp_path / "o.json"
    p.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "overrides": [
                    {"contract_name": "c", "captured_at": "2026-06-03T09:00:00.000Z"}
                ],
            }
        ),
        encoding="utf-8",
    )

    real_stat = Path.stat

    def _raise_fnf(self: Path, *args: object, **kwargs: object) -> object:
        if self == p:
            raise FileNotFoundError
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", _raise_fnf)
    assert consume_override(p, "c") is True


def test_consume_override_single_use_only_first(tmp_path: Path) -> None:
    p = tmp_path / "o.json"
    p.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "overrides": [
                    {"contract_name": "dup", "captured_at": "2026-06-03T09:00:00.000Z"},
                    {"contract_name": "dup", "captured_at": "2026-06-03T09:30:00.000Z"},
                ],
            }
        ),
        encoding="utf-8",
    )
    assert consume_override(p, "dup") is True
    remaining = json.loads(p.read_text(encoding="utf-8"))["overrides"]
    assert len(remaining) == 1  # only the first duplicate removed


# --- TDD-3 realistic-fixture variant --------------------------------------


def test_realistic_fixture_shapes(tmp_path: Path) -> None:
    """Shapes outside the clean happy path.

    - audit log INTERLEAVED with foreign skills'/rules' records, where an
      EARLIER record for (prod, c) is a pass and the LATEST is a fail →
      most-recent must return fail (not the earlier pass, not a foreign fail)
    - override store written with a UTF-8 BOM prefix (operator Windows
      hand-edit) → BOM stripped, parses
    - an expired override and a missing-expires_at override coexist with the
      live one → only the live one is found
    """
    audit = tmp_path / "a.jsonl"
    audit.touch()
    _append(
        audit, ts="t1", outcome="tail-check-pass", skill_id="prod", tail_check_name="c"
    )
    _append(audit, ts="t2", outcome="block", skill_id="noisy", tail_check_name="other")
    _append(
        audit,
        ts="t3",
        outcome="tail-check-fail",
        skill_id="otherprod",
        tail_check_name="c",
    )
    _append(
        audit, ts="t4", outcome="tail-check-fail", skill_id="prod", tail_check_name="c"
    )
    out = most_recent_tail_check_outcome(audit, "prod", "c")
    assert out is not None and out.outcome == "tail-check-fail" and out.ts == "t4"

    # Override store: BOM + a live override for "c", plus an expired one.
    store = tmp_path / "o.json"
    body = json.dumps(
        {
            "schema_version": 1,
            "overrides": [
                {
                    "contract_name": "expired",
                    "captured_at": "2026-06-01T00:00:00.000Z",
                    "expires_at": "2026-06-02T00:00:00.000Z",
                },
                {
                    "contract_name": "c",
                    "captured_at": "2026-06-03T11:00:00.000Z",  # default TTL → live
                },
            ],
        }
    )
    store.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))

    overrides = load_overrides(store)
    assert {o.contract_name for o in overrides} == {"expired", "c"}
    assert find_override(overrides, "expired", now=_now()) is None
    assert find_override(overrides, "c", now=_now()) is not None
