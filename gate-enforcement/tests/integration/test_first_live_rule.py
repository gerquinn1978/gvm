"""P3-C08 ★ First-live-rule acceptance test (TC-GE-DOG-02).

Asserts the full dispatch → predicate → block-decision → audit-record
chain end-to-end against a kill-switch rule wired through the
`artefact-existence` predicate. The kill-switch toggles enforcement by
the presence/absence of a sentinel file (`GVM_PANIC`):

- Sentinel absent → predicate passes (`must_exist=false` matches "not
  present") → outcome=pass, exit 0
- Sentinel present → predicate fails → outcome=block, exit 1, stderr
  names the rule and the manifest path

The live setup on the practitioner's machine wires this exact rule
into Claude Code via `~/.claude/settings.json`'s second PreToolUse
hook entry (matcher: "Read"). This test programmatically constructs
the same setup in a tmp_path and exercises it via subprocess so the
chain is regression-guarded even when the practitioner's environment
is unavailable.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_PAYLOAD_TEMPLATE: dict[str, object] = {
    # Real Claude Code wire format: no `timestamp` field per P3-C07
    # dogfood findings (regression-guarded in test_fire_mvp1.py too).
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "./some-file.txt"},
    "session_id": "first-live-rule-test",
}


def _build_manifest(panic_sentinel_path: Path) -> str:
    """Kill-switch rule: must_exist=false against the sentinel path.

    The predicate passes when the sentinel does NOT exist and fails
    (blocks) when it DOES — exactly the inverse-presence semantics the
    P3-C08 live setup uses. Path is an absolute literal because the
    stub predicate does not yet resolve skill-root-relative paths
    (P2-C02 plumbing)."""
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "Kill-switch test rule"

        [[rules]]
        name = "block-while-sentinel-exists"
        event = "PreToolUse:Read"
        enforcement = "block"
        failure_mode = "schema-discipline"
        gated_artefact_or_tool = "Read"

        [rules.predicate]
        type = "artefact-existence"

        [rules.predicate.config]
        must_exist = false
        path = "{panic_sentinel_path.as_posix()}"
        """
    )


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    """Construct playground, skill folder, config, registry, audit paths.

    Returns: (skill_folder, config_path, registry_path, audit_path,
    panic_sentinel_path)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "dogfood-test"
    skill_folder.mkdir(parents=True)
    panic_sentinel = playground / "GVM_PANIC"
    (skill_folder / "SKILL.rules.toml").write_text(
        _build_manifest(panic_sentinel), encoding="utf-8"
    )
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    return skill_folder, config, registry, audit, panic_sentinel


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


def _read_single_audit_record(audit_path: Path) -> dict:
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1, (
        f"expected exactly one audit record, got {len(lines)}: {lines!r}"
    )
    return json.loads(lines[0])


def test_kill_switch_sentinel_absent_records_pass_exits_zero(
    tmp_path: Path,
) -> None:
    """Sentinel absent → predicate passes → outcome=pass, exit 0."""
    skill_folder, config, registry, audit, _panic = _setup_fixture(tmp_path)
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_PAYLOAD_TEMPLATE,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_single_audit_record(audit)
    assert record["outcome"] == "pass", (
        f"expected outcome=pass, got {record['outcome']!r}; record={record!r}"
    )
    assert record["rule_name"] == "block-while-sentinel-exists"


def test_kill_switch_sentinel_present_records_block_exits_one(
    tmp_path: Path,
) -> None:
    """Sentinel present → predicate fails → outcome=block, exit 1, stderr
    names the rule and the manifest path."""
    skill_folder, config, registry, audit, panic = _setup_fixture(tmp_path)
    panic.touch()  # arm the kill-switch
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_PAYLOAD_TEMPLATE,
    )
    assert result.returncode == 1, (
        f"expected exit 1 (block), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_single_audit_record(audit)
    assert record["outcome"] == "block", (
        f"expected outcome=block, got {record['outcome']!r}; record={record!r}"
    )
    assert record["rule_name"] == "block-while-sentinel-exists"
    # Stderr structural contract: must name the rule and the manifest path
    # so the practitioner can locate and edit the rule (Nygard — operational
    # diagnosability at the failure boundary).
    stderr = result.stderr.decode("utf-8", "replace")
    assert "block-while-sentinel-exists" in stderr
    assert "SKILL.rules.toml" in stderr


def test_dispatch_outside_enabled_roots_records_outside_exits_zero(
    tmp_path: Path,
) -> None:
    """When the hook fires from a cwd OUTSIDE every enabled_roots entry,
    the dispatch path exits 0 with outcome=outside-enabled-roots without
    enforcing any rule. This is the dormant-in-this-session behaviour
    that keeps the live setup safe: only sessions launched inside the
    playground undergo enforcement."""
    _skill_folder, config, registry, audit, _panic = _setup_fixture(tmp_path)
    # Run from a cwd that is OUTSIDE the playground (tmp_path itself
    # is a parent of the playground; enabled_roots = [<tmp>/playground]).
    result = _run_dispatch(
        cwd=tmp_path,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_PAYLOAD_TEMPLATE,
    )
    assert result.returncode == 0, (
        f"outside-enabled-roots MUST exit 0 (non-enforcing); "
        f"got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_single_audit_record(audit)
    assert record["outcome"] == "outside-enabled-roots"
