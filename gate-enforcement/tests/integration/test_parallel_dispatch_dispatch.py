"""P4-C05 ★ `parallel-dispatch` predicate acceptance test (TDD-1 outside-in).

End-to-end via subprocess dispatch with a `PreToolUse:Agent` event
against a fixture skill whose manifest declares a `parallel-dispatch`
rule. The predicate scans the session's audit log for prior
`PreToolUse:Agent` records and counts those whose `ts` falls within
the operator-configurable window of `iso_now()` at fire time. Active
pass when `cluster + 1 >= min_concurrent_agents`.

Four scenarios:

1. Happy (active pass): one prior PreToolUse:Agent record within
   100ms of now; `min_concurrent_agents=2` → cluster of 2 → active.
2. Threshold not met: zero prior PreToolUse:Agent records;
   `min_concurrent_agents=2` → cluster of 1 → block (exit 1).
3. Outside window: prior PreToolUse:Agent record is 5 seconds old →
   does NOT join the cluster; `min_concurrent_agents=2` → block.
4. Operator-tunable: `[predicates] parallel_dispatch_batch_window_ms
   = 10000` in config.toml widens the window; the 5-seconds-old prior
   record now joins the cluster → active.

TDD-1: this acceptance test is the FIRST deliverable in P4-C05. The
unit-test surface (config validation, ts parsing, fallback defaults)
falls out from this acceptance test's structural failures.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


#: Generous override that swamps any plausible subprocess-startup
#: latency on a loaded CI agent. Without it, the 100ms default window
#: races Python interpreter import time between the test's
#: `datetime.now()` (recorded BEFORE subprocess.run) and the
#: predicate's `iso_now()` (called AFTER interpreter+import) — pass-2
#: review Important #1. Tests that want to assert exclusion behaviour
#: explicitly omit this override and use a multi-second prior offset.
_WIDENED_WINDOW_LINES: str = textwrap.dedent(
    """\

    [predicates]
    parallel_dispatch_batch_window_ms = 10000
    """
)


_RULE_NAME = "parallel-dispatch-warns-when-no-cluster"
_SESSION = "parallel-dispatch-acceptance"


def _iso(ts: datetime) -> str:
    """ISO-8601 UTC with ms precision and trailing Z, matching iso_now()."""
    return ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z"


def _build_manifest() -> str:
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "PreToolUse:Agent must occur as part of a batch of >= 2"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "PreToolUse:Agent"
        enforcement = "block"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Agent"

        [rules.predicate]
        type = "parallel-dispatch"

        [rules.predicate.config]
        min_concurrent_agents = 2
        within_n_calls = 50
        """
    )


def _seed_agent_record(
    *,
    audit_path: Path,
    ts: str,
) -> None:
    """Append a PreToolUse:Agent record to the audit log."""
    record = {
        "v": 1,
        "ts": ts,
        "outcome": "pass",
        "event": "PreToolUse:Agent",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _setup_fixture(
    tmp_path: Path,
    *,
    extra_config_lines: str = "",
) -> tuple[Path, Path, Path, Path]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "parallel-dispatch-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(_build_manifest(), encoding="utf-8")
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        (
            f"schema_version = 1\n"
            f'enabled_roots = ["{playground.as_posix()}"]\n'
            f"{extra_config_lines}"
        ),
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.touch()
    return skill_folder, config, registry, audit


def _run_dispatch(
    *,
    cwd: Path,
    config_path: Path,
    registry_path: Path,
    audit_path: Path,
    payload: dict[str, object],
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env["GVM_CONFIG_PATH"] = str(config_path)
    env["GVM_REGISTRY_PATH"] = str(registry_path)
    env["GVM_AUDIT_PATH"] = str(audit_path)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _read_last_audit_record(audit_path: Path) -> dict[str, Any]:
    lines = [
        line
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert lines, f"audit log is empty: {audit_path}"
    return json.loads(lines[-1])


_AGENT_PAYLOAD: dict[str, object] = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Agent",
    "tool_input": {
        "description": "test",
        "prompt": "noop",
        "subagent_type": "general-purpose",
    },
    "session_id": _SESSION,
}


def test_parallel_dispatch_cluster_within_window_active_pass(
    tmp_path: Path,
) -> None:
    """Prior Agent record within the (widened) window → active pass.

    Uses a 10000ms window override so subprocess-startup latency cannot
    push a "within window" prior outside the window between the test's
    `datetime.now()` (before subprocess.run) and the predicate's
    `iso_now()` (after Python interpreter + import) — pass-2 review
    Important #1.
    """
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, extra_config_lines=_WIDENED_WINDOW_LINES
    )
    prior_ts = datetime.now(timezone.utc) - timedelta(milliseconds=500)
    _seed_agent_record(audit_path=audit, ts=_iso(prior_ts))

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_AGENT_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["rule_name"] == _RULE_NAME
    assert record["outcome"] == "pass", (
        f"expected outcome=pass, got {record['outcome']!r}; record={record!r}"
    )
    assert record["pass_kind"] == "active", (
        f"expected pass_kind=active, got {record.get('pass_kind')!r}; record={record!r}"
    )


def test_parallel_dispatch_first_fire_of_session_vacuous_exempt(
    tmp_path: Path,
) -> None:
    """First Agent fire of the session (zero prior Agent records) → vacuous
    pass, NOT a deficit warn/block (ADR-RA-014 P4-C05b outside-in acceptance).

    The session's first ``PreToolUse:Agent`` cannot observe its batch
    siblings — their records are not written yet at PreToolUse time
    (ADR-RT-001). Asserting ``cluster >= min_concurrent_agents`` on it is
    structurally unsatisfiable for a legitimate parallel batch, so the
    predicate exempts it as ``pass_kind="vacuous"`` rather than blocking.
    The rule is ``enforcement="block"`` precisely to prove the exemption
    converts what *was* an exit-1 block into an exit-0 pass.
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    # No prior Agent records seeded → this fire is the session's first.

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_AGENT_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (vacuous pass, first-fire exempt), got "
        f"{result.returncode}; stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["rule_name"] == _RULE_NAME
    assert record["outcome"] == "pass", (
        f"expected outcome=pass, got {record['outcome']!r}; record={record!r}"
    )
    assert record["pass_kind"] == "vacuous", (
        f"expected pass_kind=vacuous, got {record.get('pass_kind')!r}; "
        f"record={record!r}"
    )
    reason = record.get("reason", "")
    assert "first" in reason.lower() and "exempt" in reason.lower(), (
        f"expected reason to name the first-fire exemption (no silent pass); "
        f"got {reason!r}"
    )


def test_parallel_dispatch_outside_window_blocks(tmp_path: Path) -> None:
    """Prior Agent record 5 seconds old → outside 100ms default window → block.

    This also exercises ADR-RA-014 decision #3 (the residual, accepted
    false-positive): a 2nd-or-later SOLO dispatch still warns/blocks. The
    seeded prior Agent record makes this NOT the session's first fire
    (``prior_agent_records_in_session >= 1``), so the first-fire vacuous
    exemption does NOT apply and the cluster deficit is enforced.
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    prior_ts = datetime.now(timezone.utc) - timedelta(seconds=5)
    _seed_agent_record(audit_path=audit, ts=_iso(prior_ts))

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_AGENT_PAYLOAD,
    )
    assert result.returncode == 1, (
        f"expected exit 1 (block), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "block"


def test_parallel_dispatch_operator_tunable_window_widens_cluster(
    tmp_path: Path,
) -> None:
    """`parallel_dispatch_batch_window_ms = 10000` brings 5s-old prior in scope."""
    extra = textwrap.dedent(
        """\

        [predicates]
        parallel_dispatch_batch_window_ms = 10000
        """
    )
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, extra_config_lines=extra
    )
    prior_ts = datetime.now(timezone.utc) - timedelta(seconds=5)
    _seed_agent_record(audit_path=audit, ts=_iso(prior_ts))

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_AGENT_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass) with widened window, got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "active"
