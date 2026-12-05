"""Acceptance test for `python -m gvm_hooks precommit` (P5-C07, TDD-1).

Builds a fixture skill tree with a staged SKILL.md edit that adds a
contract-shaped sentence without a matching manifest entry, runs the
CLI end-to-end via git's staged diff, and asserts the hook emits the
expected warning to stderr and exits 0 (warnings, not blocks per
ADR-RA-011 failure-mode policy).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


FIXTURE_INITIAL_SKILL_MD = """\
# Fixture Skill

## Existing section
Initial content only.
"""

FIXTURE_INITIAL_MANIFEST = """\
schema_version = 1
description = "fixture skill for precommit smoke"

[[rules]]
name = "existing-rule"
event = "PreToolUse:Read"
enforcement = "warn"
source_section = "existing-section"
description = "Pre-existing rule covering the existing section."

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "SKILL.md"
"""


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def staged_skill_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "skill-repo"
    repo.mkdir()
    _run_git(repo, "init", "-q")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")

    skill_dir = repo / "skill"
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(FIXTURE_INITIAL_SKILL_MD, encoding="utf-8")
    (skill_dir / "SKILL.rules.toml").write_text(
        FIXTURE_INITIAL_MANIFEST, encoding="utf-8"
    )

    _run_git(repo, "add", "skill/SKILL.md", "skill/SKILL.rules.toml")
    _run_git(repo, "commit", "-q", "-m", "baseline")

    edited = (
        FIXTURE_INITIAL_SKILL_MD
        + "\n## New triage section\n"
        + "Critical findings MUST be triaged before any subsequent Write.\n"
    )
    skill_md.write_text(edited, encoding="utf-8")
    _run_git(repo, "add", "skill/SKILL.md")

    return skill_dir


def test_precommit_flags_unmatched_contract_verb(staged_skill_repo: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "precommit"],
        cwd=staged_skill_repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"hook must exit 0 (warnings, not blocks). stderr={result.stderr!r}"
    )
    assert "gvm-hooks-precommit" in result.stderr
    assert "1 warning" in result.stderr
    assert "SKILL.md" in result.stderr
    assert "Critical findings MUST be triaged" in result.stderr


def test_precommit_judgement_only_marker_suppresses_warning(
    staged_skill_repo: Path,
) -> None:
    skill_md = staged_skill_repo / "SKILL.md"
    edited = (
        FIXTURE_INITIAL_SKILL_MD
        + "\n## Judgement section [judgement-only]\n"
        + "The skill MUST be polite to the user.\n"
    )
    skill_md.write_text(edited, encoding="utf-8")
    _run_git(staged_skill_repo.parent, "add", "skill/SKILL.md")

    result = subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "precommit"],
        cwd=staged_skill_repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "0 warnings" in result.stderr


def test_precommit_full_scan_mode_on_explicit_path(staged_skill_repo: Path) -> None:
    skill_md = staged_skill_repo / "SKILL.md"
    edited = (
        FIXTURE_INITIAL_SKILL_MD
        + "\n## Orphan rule\n"
        + "Authors SHALL never bypass the audit log.\n"
    )
    skill_md.write_text(edited, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "gvm_hooks",
            "precommit",
            "--scan",
            str(skill_md),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "Authors SHALL never bypass" in result.stderr
