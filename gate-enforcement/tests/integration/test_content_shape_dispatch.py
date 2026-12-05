"""P4-C04 ★ `content-shape` predicate acceptance test (TC-GE-7-07).

End-to-end via subprocess dispatch with Stop event against a fixture
skill whose manifest declares a content-shape rule against the fixture
SKILL.md. Two scenarios:

1. Happy path: SKILL.md contains `## Hard Gates` → exit 0, outcome=pass.
2. Violation: SKILL.md lacks `## Hard Gates` → exit 1, outcome=block,
   reason contains the absent regex string (per TC-GE-7-07 spec language).

Slice D live-rule shape: every SKILL.md must contain `## Hard Gates`.
The rule fires on Stop and reads the static SKILL.md path (path-form
literal).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_RULE_NAME = "skill-md-contains-hard-gates"
_SESSION = "content-shape-acceptance"


def _build_manifest() -> str:
    """Stop-event rule using content-shape predicate.

    SKILL.md path is resolved relative to cwd (the predicate uses
    Path(raw).expanduser() — no skill-root injection in v1, matching
    citation_extraction's behaviour).
    """
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "Every SKILL.md must contain '## Hard Gates' section"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "Stop"
        enforcement = "block"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Stop"

        [rules.predicate]
        type = "content-shape"

        [rules.predicate.config]
        path = "SKILL.md"
        must_match_regex = "## Hard Gates"
        on_missing_file = "fail"
        """
    )


def _setup_fixture(
    tmp_path: Path, *, skill_md_contents: str
) -> tuple[Path, Path, Path, Path]:
    """Construct skill folder + SKILL.md fixture + config + audit paths."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "content-shape-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _build_manifest(), encoding="utf-8"
    )
    (skill_folder / "SKILL.md").write_text(skill_md_contents, encoding="utf-8")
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


_SKILL_MD_WITH_HARD_GATES = """# Skill

Some preamble.

## Hard Gates

Gate text.
"""


_SKILL_MD_WITHOUT_HARD_GATES = """# Skill

Some preamble.

## Process

Step text.
"""


def test_content_shape_happy_path_records_pass_exits_zero(
    tmp_path: Path,
) -> None:
    """SKILL.md contains `## Hard Gates` → predicate passes."""
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, skill_md_contents=_SKILL_MD_WITH_HARD_GATES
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


def test_content_shape_missing_regex_records_block_exits_one(
    tmp_path: Path,
) -> None:
    """SKILL.md lacks `## Hard Gates` → block; reason names absent regex.

    Per TC-GE-7-07: the reason must quote the absent regex pattern so
    the practitioner can locate the missing content.
    """
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, skill_md_contents=_SKILL_MD_WITHOUT_HARD_GATES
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
    reason = record.get("reason", "")
    assert "## Hard Gates" in reason, (
        f"reason must quote the absent regex per TC-GE-7-07; got {reason!r}"
    )
