"""Acceptance test for `python -m gvm_hooks migrate` (P5-C05, TDD-1).

Builds a fixture skill tree with one contract-shaped sentence per known
pattern, runs the CLI end-to-end, and asserts the draft manifest + report
land with the expected shape and contents.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


FIXTURE_SKILL_MD = """\
# Fixture Skill

## Citation logging
After reading shared-rules.md, log every cited expert via Bash.

## Paired markdown
Every .md write must be paired with a .html file.

## Tool sequence
After Read, within 10 calls expect Bash.

## Artefact existence
This skill produces output.json on Stop.

## Parallel dispatch
Dispatch 5 agents in parallel.

## Content shape
SKILL.md must contain `Hard Gates`.

## Triage discipline
Critical findings must be triaged before any subsequent Write.

## Judgement only
Prefer short functions over long ones.
"""


@pytest.fixture
def fixture_skill(tmp_path: Path) -> Path:
    skill_dir = tmp_path / "fixture-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(FIXTURE_SKILL_MD, encoding="utf-8")
    return skill_dir


def test_migrate_writes_draft_and_report(fixture_skill: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "migrate", str(fixture_skill)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"

    draft = fixture_skill / "SKILL.rules.toml.draft"
    report = fixture_skill / "SKILL.rules.migration-report.md"

    assert draft.exists(), "draft manifest not written"
    assert report.exists(), "migration report not written"

    draft_text = draft.read_text(encoding="utf-8")
    assert "schema_version = 1" in draft_text
    # Every auto pattern except P-JUDGEMENT should appear as a [[rules]] entry.
    assert draft_text.count("[[rules]]") >= 7
    # Enforcement must default to warn on the draft (Slice Z conservative-default).
    assert 'enforcement = "warn"' in draft_text
    # The P-TRIAGE pattern's regex regression: must contain proper alternation.
    assert "critical|important" in draft_text.lower()

    report_text = report.read_text(encoding="utf-8")
    assert "# Migration Report" in report_text
    assert "Files scanned:" in report_text
    assert "Auto-migrated rules:" in report_text
    # Judgement-only sentences are surfaced in their own section.
    assert "Judgement-only" in report_text


def test_migrate_does_not_overwrite_existing_live_manifest(fixture_skill: Path) -> None:
    live = fixture_skill / "SKILL.rules.toml"
    live.write_text(
        "# hand-authored — do not touch\nschema_version = 1\n", encoding="utf-8"
    )

    result = subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "migrate", str(fixture_skill)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0

    assert live.read_text(encoding="utf-8").startswith("# hand-authored")
    draft = fixture_skill / "SKILL.rules.toml.draft"
    assert draft.exists(), "draft should be written alongside existing live manifest"


def test_migrate_also_scan_includes_external_files(
    fixture_skill: Path, tmp_path: Path
) -> None:
    external = tmp_path / "shared-rules.md"
    external.write_text(
        "## Activation logging\nAfter reading architecture-specialists.md, log every cited expert.\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "gvm_hooks",
            "migrate",
            str(fixture_skill),
            "--also-scan",
            str(external),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"stderr={result.stderr!r}"

    report = (fixture_skill / "SKILL.rules.migration-report.md").read_text(
        encoding="utf-8"
    )
    assert "shared-rules.md" in report, "external file did not surface in report"
