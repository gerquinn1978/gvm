"""P4-C02 ★ `side-effect` predicate acceptance test (TC-GE-7-04).

Asserts the full PostToolUse:Write dispatch → predicate → audit-record
chain against a session that wrote a file vs a session that claimed to
write a file but didn't.

DR4-C15 stateless redesign: the predicate decides from PostToolUse-time
observations alone (file existence + stat times relative to
session_start_ts). The acceptance test passes `timestamp` in the dispatch
payload to anchor `session_start_ts` deterministically (host_adapter
honours the field per claude_code.py::_resolve_session_start_ts).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path


_RULE_NAME = "write-must-actually-create-file"
_SESSION = "side-effect-acceptance"


def _build_manifest(*, expected_change: str, within_seconds: int = 5) -> str:
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "PostToolUse:Write must produce the named file"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "PostToolUse:Write"
        enforcement = "block"
        failure_mode = "contract-drift"
        gated_artefact_or_tool = "Write"

        [rules.predicate]
        type = "side-effect"

        [rules.predicate.config]
        after_tool = "Write"
        target_path_from_arg = "file_path"
        expected_change = "{expected_change}"
        within_seconds = {within_seconds}
        """
    )


def _setup_fixture(
    tmp_path: Path, *, expected_change: str = "created", within_seconds: int = 5
) -> tuple[Path, Path, Path, Path]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "side-effect-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _build_manifest(expected_change=expected_change, within_seconds=within_seconds),
        encoding="utf-8",
    )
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
    return skill_folder, config, registry, audit


def _iso_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _payload(
    *, tool: str, file_path: str, session_start_ts: str
) -> dict[str, object]:
    return {
        "hook_event_name": "PostToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": file_path},
        "tool_response": {},
        "session_id": _SESSION,
        "timestamp": session_start_ts,
    }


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


def _read_last_audit_record(audit_path: Path) -> dict:
    lines = [
        line
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert lines, f"audit log is empty: {audit_path}"
    return json.loads(lines[-1])


def test_side_effect_created_happy_path_records_pass(tmp_path: Path) -> None:
    """File created on disk during the session → predicate observes it,
    records outcome=pass, exit 0."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    target = tmp_path / "produced.txt"
    session_start = _iso_now()
    # Brief settle so the file's ctime is >= session_start_ts in the
    # filesystem's clock resolution.
    time.sleep(0.05)
    target.write_text("hello", encoding="utf-8")

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_payload(
            tool="Write", file_path=str(target), session_start_ts=session_start
        ),
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass", (
        f"expected outcome=pass, got {record['outcome']!r}; record={record!r}"
    )
    assert record["rule_name"] == _RULE_NAME


def test_side_effect_created_missing_file_records_block(tmp_path: Path) -> None:
    """No file on disk at PostToolUse time → predicate fails, exit 1."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    target = tmp_path / "never-written.txt"
    session_start = _iso_now()

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_payload(
            tool="Write", file_path=str(target), session_start_ts=session_start
        ),
    )
    assert result.returncode == 1, (
        f"expected exit 1 (block), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "block", (
        f"expected outcome=block, got {record['outcome']!r}; record={record!r}"
    )
    assert record["rule_name"] == _RULE_NAME
    reason = record.get("reason", "")
    assert "never-written.txt" in reason, (
        f"expected reason to name the missing target path; got {reason!r}"
    )


def test_side_effect_modified_mode_passes_when_file_touched_in_window(
    tmp_path: Path,
) -> None:
    """M-4: end-to-end dispatch for `expected_change="modified"`. A
    pre-existing file whose mtime is bumped inside the window passes.
    Closes the integration-coverage gap for the 'modified' enum branch
    (created and deleted had end-to-end fixtures; modified did not)."""
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, expected_change="modified", within_seconds=60
    )
    target = tmp_path / "edited.txt"
    target.write_text("v1", encoding="utf-8")
    session_start = _iso_now()
    time.sleep(0.05)
    target.write_text("v2", encoding="utf-8")  # bumps mtime > session_start

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_payload(
            tool="Write", file_path=str(target), session_start_ts=session_start
        ),
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass", (
        f"expected outcome=pass for modified-mode in-window edit, "
        f"got {record['outcome']!r}; record={record!r}"
    )
    assert record["rule_name"] == _RULE_NAME


def test_side_effect_deleted_mode_no_file_records_pass(tmp_path: Path) -> None:
    """`expected_change="deleted"` + target absent → pass (the absence IS
    the observation)."""
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, expected_change="deleted"
    )
    target = tmp_path / "should-be-gone.txt"

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_payload(
            tool="Write", file_path=str(target), session_start_ts=_iso_now()
        ),
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
