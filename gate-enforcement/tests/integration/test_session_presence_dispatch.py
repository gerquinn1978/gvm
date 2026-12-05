"""P4-C01c ★ `session-presence` predicate acceptance test.

End-to-end via subprocess dispatch with Stop event against a fixture
skill whose manifest declares a session-presence rule. The predicate
walks the session-scoped audit log for ANY anchor match and ANY
expected match; order is irrelevant and there is no temporal window.

Four scenarios:

1. Happy (active pass): anchor record then expected record in the
   session. Result: exit 0, outcome=pass, pass_kind=active.
2. Reverse order (still active pass): expected record BEFORE the
   anchor record in the session log. Result: exit 0, outcome=pass,
   pass_kind=active. This test exists to prevent re-introducing
   implicit ordering — the discipline is presence, not sequence.
3. Vacuous: no anchor record in the session (expected may or may
   not be present). Result: exit 0, outcome=pass, pass_kind=vacuous.
4. Violation: anchor present, expected absent. Result: exit 1,
   outcome=block, reason names the anchor's diagnostic site.

This is the TDD-1 outside-in first deliverable. The unit tests fall
out from this acceptance test's failures.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_RULE_NAME = "log-expert-after-expert-reference-read"
_SESSION = "session-presence-acceptance"

_ANCHOR_PATH_REGEX = r"gvm-design-system/references/architecture-specialists\.md$"
_EXPECTED_COMMAND_REGEX = r"log-expert\.py"


def _build_manifest() -> str:
    """Stop-event rule using `session-presence` predicate."""
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "After Read of an expert-reference file, expect log-expert.py somewhere in the session"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "Stop"
        enforcement = "block"
        failure_mode = "silent-skip"
        gated_artefact_or_tool = "shared rule 1 activation-logging discipline"

        [rules.predicate]
        type = "session-presence"

        [rules.predicate.config]
        anchor_tool = "Read"
        anchor_arg_match = {{ path_regex = '{_ANCHOR_PATH_REGEX}' }}
        expected_tool = "Bash"
        expected_command_match = {{ command_regex = '{_EXPECTED_COMMAND_REGEX}' }}
        """
    )


def _seed_read_record(
    *,
    audit_path: Path,
    file_path: str,
    record_index: int,
) -> None:
    """Append a PreToolUse:Read record to the audit log."""
    record = {
        "v": 1,
        "ts": f"2026-05-23T10:00:{record_index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Read",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {"file_path": file_path}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _seed_bash_record(
    *,
    audit_path: Path,
    command: str,
    record_index: int,
) -> None:
    """Append a PreToolUse:Bash record to the audit log."""
    record = {
        "v": 1,
        "ts": f"2026-05-23T10:00:{record_index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Bash",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {"command": command}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Construct skill folder, config, registry, audit paths."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "session-presence-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _build_manifest(), encoding="utf-8"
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


_STOP_PAYLOAD: dict[str, object] = {
    "hook_event_name": "Stop",
    "session_id": _SESSION,
}


def test_session_presence_happy_path_active_pass(tmp_path: Path) -> None:
    """Anchor + expected both present in session → active pass, exit 0."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_read_record(
        audit_path=audit,
        file_path="/Users/x/.claude/skills/gvm-design-system/references/architecture-specialists.md",
        record_index=1,
    )
    _seed_bash_record(
        audit_path=audit,
        command="python3 ~/.claude/skills/gvm-design-system/scripts/log-expert.py /gvm-build planning Brooks Mythical Canonical tier1 loaded",
        record_index=2,
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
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
    assert record["pass_kind"] == "active", (
        f"expected pass_kind=active, got {record.get('pass_kind')!r}; record={record!r}"
    )


def test_session_presence_reverse_order_still_active_pass(tmp_path: Path) -> None:
    """Expected BEFORE anchor in session log → still active pass.

    This test exists to prevent re-introducing implicit ordering. The
    discipline being enforced is presence (anchor and expected both
    occurred in the session), not sequence.
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    # Bash log-expert.py first, then Read of architecture-specialists.md.
    _seed_bash_record(
        audit_path=audit,
        command="python3 ~/.claude/skills/gvm-design-system/scripts/log-expert.py /gvm-build planning Brooks Mythical Canonical tier1 loaded",
        record_index=1,
    )
    _seed_read_record(
        audit_path=audit,
        file_path="/Users/x/.claude/skills/gvm-design-system/references/architecture-specialists.md",
        record_index=2,
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "active"


def test_session_presence_no_anchor_vacuous_pass(tmp_path: Path) -> None:
    """No anchor record in session → vacuous pass, exit 0.

    Even if the expected record is present, absence of the anchor means
    the rule has nothing to enforce — vacuous.
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    # Session has unrelated reads and bash, but no architecture-specialists.md.
    _seed_read_record(
        audit_path=audit,
        file_path="/some/other/file.md",
        record_index=1,
    )
    _seed_bash_record(
        audit_path=audit,
        command="ls -la",
        record_index=2,
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "vacuous", (
        f"expected pass_kind=vacuous, got {record.get('pass_kind')!r}; record={record!r}"
    )


def test_session_presence_anchor_without_expected_blocks(tmp_path: Path) -> None:
    """Anchor present, expected absent → block, exit 1.

    The reason field MUST identify that the rule was active (anchor
    seen) and that the expected call was absent — Nygard operational
    diagnosability.
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_read_record(
        audit_path=audit,
        file_path="/Users/x/.claude/skills/gvm-design-system/references/architecture-specialists.md",
        record_index=1,
    )
    # Bash invocations, none matching log-expert.py.
    _seed_bash_record(
        audit_path=audit,
        command="grep foo bar.txt",
        record_index=2,
    )
    _seed_bash_record(
        audit_path=audit,
        command="ls -la /tmp",
        record_index=3,
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 1, (
        f"expected exit 1 (block), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "block"
    assert record["rule_name"] == _RULE_NAME
    reason = record.get("reason", "")
    # Reason must identify the rule as active (anchor seen) and name
    # what was missing (expected command pattern absent).
    assert _EXPECTED_COMMAND_REGEX in reason or "log-expert" in reason, (
        f"expected reason to name the missing expected command pattern; got {reason!r}"
    )
