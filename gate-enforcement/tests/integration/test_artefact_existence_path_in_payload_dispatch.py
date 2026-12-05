"""P4-C03 ★ `artefact-existence` `path_in_payload` acceptance test (TDD-1).

End-to-end via subprocess dispatch with a `PreToolUse:Read` event
against a fixture skill whose manifest declares an
`artefact-existence` rule using the `path_in_payload` form. The
predicate reads the leaf of the dotted key out of `event.args`,
checks `.exists()`, and emits a pass/block outcome accordingly.

Three scenarios:

1. **Happy (active pass):** `tool_input.file_path` points at a
   real fixture file; `must_exist=true` → exit 0, outcome=pass,
   pass_kind=active.
2. **Block:** `tool_input.file_path` points at a missing path;
   `must_exist=true` → exit 1, outcome=block.
3. **Absent arg (vacuous pass):** the manifest expects the path
   in `tool_input.file_path` but the payload omits it;
   `must_exist=true` → exit 0, outcome=pass, pass_kind=vacuous.

TDD-1: this acceptance test is the FIRST deliverable in P4-C03.
Red state expected: the P1-C06 stub's SCHEMA does NOT list
`path_in_payload` as an optional key, so manifest load rejects
the rule with `unknown key` at startup.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any


_RULE_NAME = "expect-payload-path-exists"
_SESSION = "artefact-pip-acceptance"


def _build_manifest() -> str:
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "PreToolUse:Read of tool_input.file_path must hit an existing file"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "PreToolUse:Read"
        enforcement = "block"
        failure_mode = "contract-drift"
        gated_artefact_or_tool = "Read"

        [rules.predicate]
        type = "artefact-existence"

        [rules.predicate.config]
        must_exist = true
        path_in_payload = "tool_input.file_path"
        """
    )


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "artefact-pip-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(_build_manifest(), encoding="utf-8")

    fixture_file = playground / "fixtures" / "real.md"
    fixture_file.parent.mkdir(parents=True, exist_ok=True)
    fixture_file.write_text("real content\n", encoding="utf-8")

    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.touch()
    return skill_folder, config, registry, audit, fixture_file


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


def test_path_in_payload_present_existing_file_active_pass(tmp_path: Path) -> None:
    """tool_input.file_path → real file, must_exist=true → active pass."""
    skill_folder, config, registry, audit, fixture = _setup_fixture(tmp_path)
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": str(fixture)},
        "session_id": _SESSION,
        "timestamp": "2026-05-24T10:00:00.000Z",
    }
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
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
    assert record["pass_kind"] == "active"


def test_path_in_payload_present_missing_file_blocks(tmp_path: Path) -> None:
    """tool_input.file_path → missing path, must_exist=true → block (exit 1)."""
    skill_folder, config, registry, audit, _ = _setup_fixture(tmp_path)
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": "/nonexistent/path/never.md"},
        "session_id": _SESSION,
        "timestamp": "2026-05-24T10:00:00.000Z",
    }
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    assert result.returncode == 1, (
        f"expected exit 1 (block), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "block"
    assert record["rule_name"] == _RULE_NAME


def test_path_in_payload_absent_arg_is_vacuous(tmp_path: Path) -> None:
    """Manifest expects tool_input.file_path but payload omits it → vacuous pass."""
    skill_folder, config, registry, audit, _ = _setup_fixture(tmp_path)
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {},  # no file_path key
        "session_id": _SESSION,
        "timestamp": "2026-05-24T10:00:00.000Z",
    }
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (vacuous pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "vacuous", (
        f"expected pass_kind=vacuous, got {record.get('pass_kind')!r}; "
        f"record={record!r}"
    )
