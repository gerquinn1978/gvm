"""P1-C08 ★ End-to-end MVP-1 smoke test.

Drives `python -m gvm_hooks dispatch` end-to-end via subprocess against
TWO fixture scenarios per impl-guide line 150:

1. Pass — artefact-existence target file EXISTS → exit 0 + outcome=pass.
2. Block — artefact-existence target file MISSING → exit 1 + outcome=block.

Both records carry the MVP-1 minimum schema {v, ts, outcome}.

These ARE the outside-in acceptance tests for the Phase 1 walking
skeleton. Every prior P1 chunk's correctness is validated by these two
subprocess invocations succeeding.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_PAYLOAD_TEMPLATE = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "/some/file"},
    "session_id": "smoke-test-session",
    "timestamp": "2026-05-15T10:00:00Z",
}


def _build_manifest(target_path: Path) -> str:
    """Minimal one-rule TOML matching the P1-C04 stub loader's contract."""
    return textwrap.dedent(
        f"""\
        schema_version = 1

        [[rules]]
        name = "smoke-test-rule"
        event = "PreToolUse:Read"
        enforcement = "block"
        failure_mode = "schema-discipline"
        gated_artefact_or_tool = "Read"

        [rules.predicate]
        type = "artefact-existence"

        [rules.predicate.config]
        must_exist = true
        path = "{target_path.as_posix()}"
        """
    )


_SRC_ROOT = Path(__file__).resolve().parents[2] / "src"


def _run_dispatch(
    *,
    skill_folder: Path,
    config_path: Path,
    registry_path: Path,
    audit_path: Path,
    payload: dict,
) -> subprocess.CompletedProcess[bytes]:
    """Drive the full P2-C08 8-stage pipeline using the production env-var
    trio: GVM_CONFIG_PATH / GVM_REGISTRY_PATH / GVM_AUDIT_PATH. (Earlier
    walking-skeleton spike used a now-retired pre-trio interface; that
    interface no longer exists in the framework.)"""
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(_SRC_ROOT)
    )
    env = {
        **os.environ,
        "PYTHONPATH": pythonpath,
        "GVM_CONFIG_PATH": str(config_path),
        "GVM_REGISTRY_PATH": str(registry_path),
        "GVM_AUDIT_PATH": str(audit_path),
    }
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(dict(payload)).encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=str(skill_folder),
        timeout=10,
        check=False,
    )


def _setup_fixture(tmp_path: Path, target: Path) -> tuple[Path, Path, Path, Path]:
    """Construct the on-disk fixture: enabled_root, skill folder, config,
    registry and audit paths under tmp_path."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "smoke-skill"
    skill_folder.mkdir(parents=True, exist_ok=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _build_manifest(target), encoding="utf-8"
    )
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{enabled_root.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    return skill_folder, config, registry, audit


def _read_single_audit_record(audit_path: Path) -> dict:
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1, (
        f"expected exactly one audit record, got {len(lines)}: {lines!r}"
    )
    return json.loads(lines[0])


def _assert_mvp1_minimum_schema(record: dict) -> None:
    """Per impl-guide line 150 — the integrity-load-bearing trio."""
    for key in ("v", "ts", "outcome"):
        assert key in record, f"audit record missing MVP-1 key {key!r}: {record!r}"
    assert record["v"] == 1, f"audit schema version should be 1, got {record['v']!r}"
    assert isinstance(record["ts"], str) and record["ts"].endswith("Z"), (
        f"audit ts should be ISO-Z string, got {record['ts']!r}"
    )


def test_smoke_pass_scenario_exits_zero_and_records_pass(
    tmp_path: Path,
) -> None:
    target = tmp_path / "exists.md"
    target.write_text("present", encoding="utf-8")
    skill_folder, config, registry, audit = _setup_fixture(tmp_path, target)

    result = _run_dispatch(
        skill_folder=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_PAYLOAD_TEMPLATE,
    )

    assert result.returncode == 0, (
        f"expected exit 0, got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_single_audit_record(audit)
    _assert_mvp1_minimum_schema(record)
    assert record["outcome"] == "pass", (
        f"expected outcome=pass, got {record['outcome']!r}; full record={record!r}"
    )


def test_smoke_block_scenario_exits_one_and_records_block(
    tmp_path: Path,
) -> None:
    target = tmp_path / "missing.md"
    # NB: target deliberately not created \u2014 the predicate must fail-closed.
    skill_folder, config, registry, audit = _setup_fixture(tmp_path, target)

    result = _run_dispatch(
        skill_folder=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_PAYLOAD_TEMPLATE,
    )

    assert result.returncode == 1, (
        f"expected exit 1 (BLOCK), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_single_audit_record(audit)
    _assert_mvp1_minimum_schema(record)
    assert record["outcome"] == "block", (
        f"expected outcome=block, got {record['outcome']!r}; full record={record!r}"
    )
