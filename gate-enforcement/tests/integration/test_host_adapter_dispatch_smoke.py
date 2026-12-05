"""Hard Gate 8 acceptance smoke for the full host adapter — P7-C01.

Asserts that the full adapter parses `PreToolUse:Bash` (and every other
tool) end-to-end: the dispatch pipeline emits a proper `PreToolUse:Bash`
audit record with a real `session_id` and populated `context.args`,
rather than the `<runtime-pre-stage-1>` error record the earlier stub
adapter produced for any non-Read/Write tool.

This is the exact gap the Slice A dogfood run surfaced on 2026-05-16:
the `tool-sequence` rule's `expected_tool = "Bash"` cannot be satisfied
while Bash events are unparseable. (Authored TDD-1 outside-in: this test
was the first P7-C01 deliverable and was Red against the stub adapter.)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Playground with a SKILL.no-rules skill so dispatch reaches a
    post-stage-1 path (the audit record then carries a real `event`
    string and `context.args`)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "adapter-smoke"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.no-rules").write_text("", encoding="utf-8")
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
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
    env["PYTHONPATH"] = str(SRC)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _read_records(audit_path: Path) -> list[dict]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_pretooluse_bash_round_trips_to_audit_record(tmp_path: Path) -> None:
    """A PreToolUse:Bash payload produces an audit record whose `event`
    is `PreToolUse:Bash` and whose `context` carries the tool args."""
    skill, config, registry, audit = _setup_fixture(tmp_path)
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "log-expert.py --name=Fowler"},
        "session_id": "adapter-smoke-bash",
    }
    result = _run_dispatch(
        cwd=skill,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    records = _read_records(audit)
    assert records, (
        f"no audit record written; dispatch exit={result.returncode} "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    rec = records[-1]
    assert rec["event"] == "PreToolUse:Bash", (
        f"full adapter must record event=PreToolUse:Bash; "
        f"got {rec.get('event')!r}"
    )
    assert rec["session_id"] == "adapter-smoke-bash", (
        f"session_id lost — Bash event hit the pre-stage-1 reject path; "
        f"got {rec.get('session_id')!r}"
    )
    # P4-C01b seeds context with dict(event.args); the Bash command must
    # survive the parse so a tool-sequence predicate can match on it.
    context = rec.get("context") or {}
    args = context.get("args") or {}
    assert args.get("command") == "log-expert.py --name=Fowler", (
        f"tool args lost in parse; context={context!r}"
    )


def test_pretooluse_edit_round_trips_to_audit_record(tmp_path: Path) -> None:
    """An Edit payload (nested tool_input) also round-trips — proves the
    adapter is not Bash-special-cased."""
    skill, config, registry, audit = _setup_fixture(tmp_path)
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "/tmp/x.py",
            "old_string": "a",
            "new_string": "b",
        },
        "session_id": "adapter-smoke-edit",
    }
    _run_dispatch(
        cwd=skill,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    records = _read_records(audit)
    assert records, "no audit record written for Edit payload"
    assert records[-1]["event"] == "PreToolUse:Edit"
