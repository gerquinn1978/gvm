"""Acceptance test for `python -m gvm_hooks new-rule` (P5-C06, TDD-1).

Spec: rule-authoring ADR-RA-010. Exercises the CLI end-to-end via subprocess,
covering the no-editor fallback path and the `--finish` second-pass entry.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


def _run_new_rule(
    args: list[str],
    *,
    env_overrides: dict[str, str] | None = None,
    strip_editor: bool = False,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if strip_editor:
        env.pop("GVM_HOOKS_EDITOR", None)
        env.pop("EDITOR", None)
        # Strip PATH so vi/notepad cannot be located by shutil.which.
        env["PATH"] = ""
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "new-rule", *args],
        capture_output=True,
        text=True,
        env=env,
    )


@pytest.fixture
def skill_dir(tmp_path: Path) -> Path:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "# Test Skill\n\nExisting body.\n", encoding="utf-8"
    )
    return skill


def test_new_rule_no_editor_fallback_prints_path_and_exits_0(skill_dir: Path) -> None:
    result = _run_new_rule([str(skill_dir)], strip_editor=True)
    assert result.returncode == 0, (
        f"no-editor fallback must exit 0; stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "gvm-hooks: no editor available" in result.stdout
    # Draft path should be mentioned in the fallback message.
    assert "--finish" in result.stdout
    # The draft file should exist where the message points.
    draft = skill_dir / ".gvm-new-rule-draft.md"
    assert draft.is_file(), "draft file must be created on no-editor fallback"


def test_new_rule_finish_appends_filled_draft_to_skill_md(skill_dir: Path) -> None:
    draft = skill_dir / "filled-draft.md"
    draft.write_text(
        "## Rule 99 — test rule\n\n"
        "**Statement:** The framework MUST exit cleanly.\n\n"
        "**When it fires (event):** Stop\n\n"
        "**Predicate type:** artefact-existence\n\n"
        "**Enforcement:** block\n\n"
        "**Rationale:** Prevent silent failure.\n\n"
        "**Examples:**\n- passing example\n- failing example\n",
        encoding="utf-8",
    )
    result = _run_new_rule([str(skill_dir), "--finish", str(draft)])
    assert result.returncode == 0, (
        f"--finish on filled draft must exit 0; stderr={result.stderr!r}"
    )
    assert "appended" in result.stdout
    skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "Rule 99 — test rule" in skill_md
    assert "Existing body." in skill_md
    assert not draft.exists(), "draft must be deleted after successful --finish"


def test_new_rule_finish_rejects_unfilled_placeholders(skill_dir: Path) -> None:
    draft = skill_dir / "draft.md"
    draft.write_text(
        "## Rule N — <short imperative title>\n\n"
        "**Statement:** <one-sentence imperative>\n",
        encoding="utf-8",
    )
    result = _run_new_rule([str(skill_dir), "--finish", str(draft)])
    assert result.returncode == 1
    assert "unfilled placeholder" in result.stderr
    # Original SKILL.md unmodified (atomic — no partial append).
    skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "<short imperative title>" not in skill_md
    assert draft.exists(), "draft must be preserved on rejection so user can edit"


def test_new_rule_missing_skill_path_exits_1(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    result = _run_new_rule([str(missing)])
    assert result.returncode == 1
    assert "does not exist" in result.stderr


def test_new_rule_no_args_exits_2(tmp_path: Path) -> None:
    result = _run_new_rule([])
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
