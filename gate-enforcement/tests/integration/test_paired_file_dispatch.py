"""P4-C06 ★ `paired-file` predicate acceptance test (TC-GE-7-03).

Asserts the full Stop-dispatch → predicate → audit-record chain against
a session that wrote `requirements/requirements.md` with vs without a
companion `requirements.html` within the window.

The rule fires on Stop and walks the session-scoped audit log. Records
representing the prior PreToolUse:Write events in the session are seeded
into the audit log as JSONL fixtures BEFORE the Stop dispatch is fired
— this mirrors how the runtime would see history at end-of-session
without depending on a long subprocess chain to produce the writes.

Slice C live-rule shape: every `.md` Write in a session must have a
corresponding `.html` Write within 3 subsequent Writes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_RULE_NAME = "paired-md-html-companion"
_SESSION = "paired-file-acceptance"


def _build_manifest() -> str:
    """Stop-event rule using `paired-file` predicate."""
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "Every .md Write must have a .html companion within 3 Writes"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "Stop"
        enforcement = "block"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Stop"

        [rules.predicate]
        type = "paired-file"

        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 3
        """
    )


def _seed_write_record(
    *,
    audit_path: Path,
    file_path: str,
    record_index: int,
) -> None:
    """Append a PreToolUse:Write record to the audit log.

    Minimal schema: `v`, `ts`, `outcome`, `event`, `session_id`,
    `context.args.file_path` — the fields the predicate reads, plus
    the integrity trio verify_tail requires.
    """
    record = {
        "v": 1,
        "ts": f"2026-05-23T10:00:{record_index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {"file_path": file_path}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Construct skill folder, config, registry, audit paths.

    Returns: (skill_folder, config_path, registry_path, audit_path).
    """
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "paired-file-test"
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


def test_paired_file_happy_path_records_pass_exits_zero(tmp_path: Path) -> None:
    """`.md` write followed by matching `.html` write within window → pass."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    # Session timeline: .md then .html within 1 subsequent write — satisfies
    # the 3-write window.
    _seed_write_record(
        audit_path=audit, file_path="requirements/requirements.md", record_index=1
    )
    _seed_write_record(
        audit_path=audit,
        file_path="requirements/requirements.html",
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


def test_paired_file_missing_companion_records_block_exits_one(
    tmp_path: Path,
) -> None:
    """`.md` write with NO matching `.html` write within window → block.

    The reason field MUST name the missing `.html` path so a practitioner
    can act on the diagnostic without grepping (Nygard — operational
    diagnosability at the failure boundary).
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    # Session timeline: .md write, then 3+ subsequent writes that are NOT
    # the matching .html — window closes unsatisfied.
    _seed_write_record(
        audit_path=audit, file_path="requirements/requirements.md", record_index=1
    )
    _seed_write_record(
        audit_path=audit, file_path="notes.txt", record_index=2
    )
    _seed_write_record(
        audit_path=audit, file_path="other.md", record_index=3
    )
    _seed_write_record(
        audit_path=audit, file_path="other.html", record_index=4
    )
    _seed_write_record(
        audit_path=audit, file_path="readme.md", record_index=5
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
    assert record["outcome"] == "block", (
        f"expected outcome=block, got {record['outcome']!r}; record={record!r}"
    )
    assert record["rule_name"] == _RULE_NAME
    # Reason must name the expected companion path so the practitioner
    # can locate the missing file.
    reason = record.get("reason", "")
    assert "requirements/requirements.html" in reason, (
        f"expected reason to name the missing companion path; got {reason!r}"
    )
