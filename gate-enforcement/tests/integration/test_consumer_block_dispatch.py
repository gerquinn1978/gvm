"""Stage-3.5 consumer-block wired into the live dispatch (P7-C10b, GE-31).

Real-chain integration: the actual `runtime.dispatch` from the DI root down,
real config / registry / contract-registry / audit / override stores on temp
files (env-var redirected), only the cwd + clock are controlled. Exercises the
three §4.2 terminal paths end-to-end: BLOCK on a failing upstream, PROCEED via
a single-use accept-stale override, and first-run tolerance (timeout) when the
producer has not run.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks._paths import iso_now
from gvm_hooks.runtime import dispatch


# --- scaffolding ----------------------------------------------------------


def _write_consumer_skill(folder: Path, target: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.rules.toml").write_text(
        f"""schema_version = 1
description = "consumer skill"

[[rules]]
name = "consumer-rule"
event = "PreToolUse:Read"
enforcement = "block"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "{target.as_posix()}"
""",
        encoding="utf-8",
    )


def _write_config(path: Path, enabled_root: Path, contracts_block: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'schema_version = 1\nenabled_roots = ["{enabled_root.as_posix()}"]\n'
        f"{contracts_block}",
        encoding="utf-8",
    )


def _write_contract_registry(path: Path, *, producer: str, consumer: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""schema_version = 1

[[contracts]]
name = "req-tail-check"
producer = "{producer}"
artefact = "requirements/requirements.md"
consumers = ["{consumer}"]
""",
        encoding="utf-8",
    )


def _seed_producer_tail_check(audit: Path, *, producer: str, outcome: str) -> None:
    audit.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "v": 1,
        "ts": iso_now(),
        "skill_id": producer,
        "rule_name": None,
        "outcome": outcome,
        "context": {"tail_check_name": "req-tail-check"},
    }
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def _payload(target: Path) -> bytes:
    return json.dumps(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": str(target)},
            "session_id": "sess-consumer",
            "timestamp": "2026-06-04T10:00:00.000Z",
        }
    ).encode("utf-8")


def _records(audit: Path) -> list[dict]:
    if not audit.exists():
        return []
    return [
        json.loads(line)
        for line in audit.read_text("utf-8").splitlines()
        if line.strip()
    ]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    enabled_root = tmp_path / "skills"
    consumer = enabled_root / "consumer-skill"
    target = tmp_path / "exists.txt"
    target.write_text("present", encoding="utf-8")
    _write_consumer_skill(consumer, target)

    config = tmp_path / "gvm" / "config.toml"
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"
    contract_registry = tmp_path / "gvm" / "contract-registry.toml"
    overrides = tmp_path / "gvm" / "accept-stale-overrides.json"

    monkeypatch.setenv("GVM_CONFIG_PATH", str(config))
    monkeypatch.setenv("GVM_REGISTRY_PATH", str(registry))
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit))
    monkeypatch.setenv("GVM_CONTRACT_REGISTRY_PATH", str(contract_registry))
    monkeypatch.setenv("GVM_ACCEPT_STALE_OVERRIDES_PATH", str(overrides))
    monkeypatch.chdir(consumer)

    return {
        "enabled_root": enabled_root,
        "consumer": consumer,
        "target": target,
        "config": config,
        "audit": audit,
        "contract_registry": contract_registry,
        "overrides": overrides,
    }


# --- BLOCK: failing upstream, no override ---------------------------------


def test_failing_upstream_blocks_consumer(env) -> None:
    _write_config(env["config"], env["enabled_root"])
    _write_contract_registry(
        env["contract_registry"], producer="producer-skill", consumer="consumer-skill"
    )
    _seed_producer_tail_check(
        env["audit"], producer="producer-skill", outcome="tail-check-fail"
    )

    rc = dispatch(_payload(env["target"]))

    assert rc == 1
    recs = _records(env["audit"])
    block = [r for r in recs if r["outcome"] == "block"]
    assert len(block) == 1
    assert block[0]["skill_id"] == "consumer-skill"
    assert block[0]["rule_name"] is None  # cross-skill gate, not a rule
    # the consumer's own rule never evaluated → no pass record
    assert not [r for r in recs if r["outcome"] == "pass"]


# --- PROCEED: failing upstream WITH accept-stale override -----------------


def test_failing_upstream_with_override_proceeds_and_consumes(env) -> None:
    _write_config(env["config"], env["enabled_root"])
    _write_contract_registry(
        env["contract_registry"], producer="producer-skill", consumer="consumer-skill"
    )
    _seed_producer_tail_check(
        env["audit"], producer="producer-skill", outcome="tail-check-fail"
    )
    # operator records the override first
    from gvm_hooks.__main__ import _main

    assert _main(["gvm_hooks", "accept-stale", "req-tail-check"]) == 0

    rc = dispatch(_payload(env["target"]))

    assert rc == 0
    recs = _records(env["audit"])
    assert [r for r in recs if r["outcome"] == "proceeding-with-stale-upstream"]
    # the consumer's own rule then evaluated and passed
    assert [r for r in recs if r["outcome"] == "pass"]
    # single-use: the override was consumed
    from gvm_hooks.consumer_block import load_overrides

    assert load_overrides(env["overrides"]) == ()


# --- first-run tolerance: contract present, producer never ran -----------


def test_no_producer_record_times_out_to_first_run_tolerance(env) -> None:
    # tiny timeout so the poll resolves fast (no producer record will appear)
    _write_config(
        env["config"],
        env["enabled_root"],
        contracts_block="[contracts]\nwait_poll_interval_ms = 1\nwait_timeout_ms = 1\n",
    )
    _write_contract_registry(
        env["contract_registry"], producer="producer-skill", consumer="consumer-skill"
    )

    rc = dispatch(_payload(env["target"]))

    assert rc == 0
    recs = _records(env["audit"])
    assert [r for r in recs if r["outcome"] == "tail-check-not-yet-run"]
    assert [r for r in recs if r["outcome"] == "pass"]  # consumer proceeded


# --- passing upstream proceeds silently (no consumer-block record) -------


def test_passing_upstream_proceeds(env) -> None:
    _write_config(env["config"], env["enabled_root"])
    _write_contract_registry(
        env["contract_registry"], producer="producer-skill", consumer="consumer-skill"
    )
    _seed_producer_tail_check(
        env["audit"], producer="producer-skill", outcome="tail-check-pass"
    )

    rc = dispatch(_payload(env["target"]))

    assert rc == 0
    recs = _records(env["audit"])
    assert [r for r in recs if r["outcome"] == "pass"]
    # a passing upstream emits no consumer-block lifecycle record
    assert not [
        r
        for r in recs
        if r["outcome"]
        in {"proceeding-with-stale-upstream", "tail-check-not-yet-run", "block"}
    ]


# --- no contract for this consumer → consumer-block is a no-op ------------


def test_consumer_with_no_contract_is_noop(env) -> None:
    _write_config(env["config"], env["enabled_root"])
    # contract registry names a DIFFERENT consumer
    env["contract_registry"].parent.mkdir(parents=True, exist_ok=True)
    env["contract_registry"].write_text(
        """schema_version = 1

[[contracts]]
name = "other"
producer = "producer-skill"
artefact = "x.md"
consumers = ["some-other-skill"]
""",
        encoding="utf-8",
    )
    _seed_producer_tail_check(
        env["audit"], producer="producer-skill", outcome="tail-check-fail"
    )

    rc = dispatch(_payload(env["target"]))

    assert rc == 0  # not our contract → proceed, rule passes
    recs = _records(env["audit"])
    assert [r for r in recs if r["outcome"] == "pass"]


# --- TC-GE-36-04: busy producer, extension elapses → not-yet-run + warn ----


def _seed_producer_session_started(audit: Path, *, producer: str) -> None:
    audit.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "v": 1,
        "ts": iso_now(),
        "skill_id": producer,
        "rule_name": None,
        "outcome": "producer-session-started",
        "predicate_context": {"producer_session_started": True},
        "context": {},
    }
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def test_busy_producer_extension_elapses_first_run_with_warning(env, capsys) -> None:
    """GE-36 / ADR-CS-007: the producer is mid-session (session-started present)
    but never writes a terminal tail-check. The consumer extends its wait once,
    still finds nothing, and resolves to first-run tolerance
    (tail-check-not-yet-run, exit 0) PLUS a producer-busy stderr warning naming
    the upstream skill — distinct from a clean first-run absence."""
    # tiny poll/timeout/extend so the (busy) wait resolves fast in the test
    _write_config(
        env["config"],
        env["enabled_root"],
        contracts_block=(
            "[contracts]\nwait_poll_interval_ms = 1\nwait_timeout_ms = 1\n"
            "wait_extend_for_busy_producer_ms = 1\n"
        ),
    )
    _write_contract_registry(
        env["contract_registry"], producer="producer-skill", consumer="consumer-skill"
    )
    # producer started a session but has NOT written a terminal tail-check
    _seed_producer_session_started(env["audit"], producer="producer-skill")

    rc = dispatch(_payload(env["target"]))

    assert rc == 0  # first-run tolerance — fail-open after the extended wait
    recs = _records(env["audit"])
    nyr = [r for r in recs if r["outcome"] == "tail-check-not-yet-run"]
    assert len(nyr) == 1
    # the busy-path reason text (not the plain-absence text) was recorded
    assert "mid-session" in nyr[0]["reason"]
    assert "producer-skill" in nyr[0]["reason"]
    # the consumer still proceeded and its own rule passed
    assert [r for r in recs if r["outcome"] == "pass"]
    # producer-busy warning surfaced on stderr naming the upstream skill
    assert "producer-skill" in capsys.readouterr().err
