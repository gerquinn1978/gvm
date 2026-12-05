"""Producer-side `producer-session-started` emission wired into live dispatch
(P7-C10c, GE-36 / cross-skill-contracts ADR-CS-007).

TC-GE-36-05 (acceptance, outside-in): a registry *producer* skill emits exactly
ONE `producer-session-started` audit record at the first hook fire of a session
and does NOT re-emit on the 2nd/3rd fire of the same session; a fresh session
emits its own record. The emission is additive — it never alters the fire's own
block/warn/allow verdict or exit code (Brooks fault-containment).

Real-chain integration: the actual `runtime.dispatch` from the DI root down,
real config / registry / contract-registry / audit / sessions stores on temp
files (env-var redirected), only the cwd is controlled.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks.runtime import dispatch


# --- scaffolding (mirrors test_consumer_block_dispatch) -------------------


def _write_producer_skill(folder: Path, target: Path) -> None:
    """A producer skill with one ordinary PreToolUse rule so dispatch runs a
    normal evaluation; the session-started emission rides alongside it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.rules.toml").write_text(
        f"""schema_version = 1
description = "producer skill"

[[rules]]
name = "producer-rule"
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


def _write_config(path: Path, enabled_root: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'schema_version = 1\nenabled_roots = ["{enabled_root.as_posix()}"]\n',
        encoding="utf-8",
    )


def _write_contract_registry(path: Path, *, producer: str, consumer: str) -> None:
    """A contract whose `producer` is the dispatching skill — that is what makes
    this skill a registry producer and arms the session-started emission."""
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


def _payload(target: Path, *, session_id: str) -> bytes:
    return json.dumps(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": str(target)},
            "session_id": session_id,
            "timestamp": "2026-06-05T10:00:00.000Z",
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


def _session_started(audit: Path) -> list[dict]:
    return [r for r in _records(audit) if r["outcome"] == "producer-session-started"]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    enabled_root = tmp_path / "skills"
    producer = enabled_root / "producer-skill"
    target = tmp_path / "exists.txt"
    target.write_text("present", encoding="utf-8")
    _write_producer_skill(producer, target)

    config = tmp_path / "gvm" / "config.toml"
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"
    contract_registry = tmp_path / "gvm" / "contract-registry.toml"
    overrides = tmp_path / "gvm" / "accept-stale-overrides.json"
    sessions = tmp_path / "gvm" / "sessions"

    monkeypatch.setenv("GVM_CONFIG_PATH", str(config))
    monkeypatch.setenv("GVM_REGISTRY_PATH", str(registry))
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit))
    monkeypatch.setenv("GVM_CONTRACT_REGISTRY_PATH", str(contract_registry))
    monkeypatch.setenv("GVM_ACCEPT_STALE_OVERRIDES_PATH", str(overrides))
    monkeypatch.setenv("GVM_SESSIONS_DIR", str(sessions))
    monkeypatch.chdir(producer)

    _write_config(config, enabled_root)
    _write_contract_registry(
        contract_registry, producer="producer-skill", consumer="consumer-skill"
    )
    return {"target": target, "audit": audit, "sessions": sessions}


# --- TC-GE-36-05 ----------------------------------------------------------


def test_producer_emits_session_started_once_per_session(env) -> None:
    """First PreToolUse emits one producer-session-started; 2nd/3rd in the same
    session do not re-emit; a fresh session emits its own."""
    target, audit = env["target"], env["audit"]

    # First fire of session A → exactly one session-started record.
    rc1 = dispatch(_payload(target, session_id="sess-A"))
    assert rc1 == 0  # additive: emission does not change the pass verdict
    started = _session_started(audit)
    assert len(started) == 1
    rec = started[0]
    assert rec["skill_id"] == "producer-skill"
    assert rec["rule_name"] is None  # lifecycle record, not a rule evaluation
    assert rec["session_id"] == "sess-A"
    assert rec["predicate_context"] == {"producer_session_started": True}
    # the producer's own rule still evaluated and passed (emission is additive)
    assert [r for r in _records(audit) if r["outcome"] == "pass"]

    # Second + third fires of the SAME session → no new session-started record.
    dispatch(_payload(target, session_id="sess-A"))
    dispatch(_payload(target, session_id="sess-A"))
    assert len(_session_started(audit)) == 1

    # A DIFFERENT session → its own session-started record.
    dispatch(_payload(target, session_id="sess-B"))
    started = _session_started(audit)
    assert len(started) == 2
    assert {r["session_id"] for r in started} == {"sess-A", "sess-B"}


def test_unwritable_marker_does_not_flood_audit_log(env, monkeypatch) -> None:
    """Pass-2 regression: if the session marker can NEVER be written (e.g. an
    unwritable sessions dir), the emission must fail-CLOSE the signal — emit no
    record — rather than re-emit on every fire and flood the audit log. Because
    the marker is written BEFORE the record, a raising `write` means no record
    is appended, and the next fire (a fresh process) likewise emits nothing.
    This protects the once-per-session O(1) contract (ADR-CS-007)."""
    from gvm_hooks import _session_marker

    def _boom(*_a, **_k):
        raise OSError("sessions dir is read-only")

    monkeypatch.setattr(_session_marker, "write", _boom)

    # Three fires of the same session, each a would-be first fire (no marker
    # ever lands). Without the write-first ordering this would emit 3 records.
    for _ in range(3):
        assert dispatch(_payload(env["target"], session_id="sess-RO")) == 0
    # Fail-closed signal: zero records, NOT three. No audit flooding.
    assert _session_started(env["audit"]) == []


def test_non_producer_skill_emits_no_session_started(env, tmp_path) -> None:
    """A skill that is not a producer of any contract emits no session-started
    record even on first fire (decision 1: only registry producers emit)."""
    # Rewrite the contract registry so this skill is a CONSUMER, not producer.
    import os

    _write_contract_registry(
        Path(os.environ["GVM_CONTRACT_REGISTRY_PATH"]),
        producer="some-other-skill",
        consumer="producer-skill",
    )
    # producer-skill now consumes a contract whose producer never ran → it would
    # hit first-run tolerance, but crucially emits NO session-started record.
    dispatch(_payload(env["target"], session_id="sess-C"))
    assert _session_started(env["audit"]) == []
