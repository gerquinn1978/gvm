"""Acceptance test for `python -m gvm_hooks validate <skill_path>` (P5-C04, TDD-1).

Exercises stages 2–4 of the dispatch load path without firing any hook —
authoring-time manifest validation per ADR-RT-010 + ADR-OB-004.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


CLEAN_MANIFEST = """\
schema_version = 1
description = "fixture"

[[rules]]
name = "example"
event = "Stop"
enforcement = "warn"
on_error = "continue"
failure_mode = "coverage-gap"
gated_artefact_or_tool = "SKILL.md"
description = "fixture rule"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "SKILL.md"
"""


@pytest.fixture
def skill_with_clean_manifest(tmp_path: Path) -> Path:
    skill_dir = tmp_path / "fixture-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("# fixture\n", encoding="utf-8")
    (skill_dir / "SKILL.rules.toml").write_text(CLEAN_MANIFEST, encoding="utf-8")
    return skill_dir


def _run_validate(skill_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "validate", str(skill_path)],
        capture_output=True,
        text=True,
    )


def test_validate_passes_on_clean_manifest(skill_with_clean_manifest: Path) -> None:
    result = _run_validate(skill_with_clean_manifest)
    assert result.returncode == 0, (
        f"clean manifest must validate; stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "OK" in result.stdout
    assert "schema_version=1" in result.stdout


def test_validate_fails_on_missing_schema_version(tmp_path: Path) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.rules.toml").write_text(
        '[[rules]]\nname = "x"\nevent = "Stop"\n', encoding="utf-8"
    )
    result = _run_validate(skill)
    assert result.returncode == 1
    assert "schema_version" in result.stderr


def test_validate_fails_on_unsupported_schema_version(tmp_path: Path) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.rules.toml").write_text(
        "schema_version = 999\nrules = []\n", encoding="utf-8"
    )
    result = _run_validate(skill)
    assert result.returncode == 1
    assert "999" in result.stderr
    assert "supported" in result.stderr


def test_validate_fails_on_malformed_toml(tmp_path: Path) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.rules.toml").write_text(
        "this is = = not [valid TOML\n", encoding="utf-8"
    )
    result = _run_validate(skill)
    assert result.returncode == 1
    assert "error:" in result.stderr
