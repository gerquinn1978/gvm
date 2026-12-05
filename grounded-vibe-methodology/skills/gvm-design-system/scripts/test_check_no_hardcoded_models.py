"""Tests for `check_no_hardcoded_models` — the single-source guard that keeps
skills referencing cognitive-demand tiers (rule 22) instead of hardcoding model
names in dispatch form. Prevents drift back to the 26-site duplication the
tier abstraction removed.
"""

from __future__ import annotations

from pathlib import Path

from check_no_hardcoded_models import find_violations


def _skill(tmp_path: Path, name: str, body: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    p = d / "SKILL.md"
    p.write_text(body, encoding="utf-8")
    return p


def test_flags_hardcoded_haiku(tmp_path: Path) -> None:
    _skill(tmp_path, "gvm-x", "Dispatch as a Haiku subagent (`model: haiku`).\n")
    violations = find_violations(tmp_path)
    assert len(violations) == 1
    assert violations[0].model == "haiku"


def test_flags_sonnet_and_opus_variants(tmp_path: Path) -> None:
    _skill(
        tmp_path,
        "gvm-y",
        "Use model: sonnet for panels.\nDispatch with `model:opus` for hard work.\n",
    )
    models = {v.model for v in find_violations(tmp_path)}
    assert models == {"sonnet", "opus"}


def test_tier_reference_passes(tmp_path: Path) -> None:
    _skill(
        tmp_path,
        "gvm-z",
        "Dispatch HTML generation as a **LOW-demand** subagent (rule 22).\n",
    )
    assert find_violations(tmp_path) == []


def test_prose_model_mention_without_dispatch_form_passes(tmp_path: Path) -> None:
    """A bare prose mention (not the `model: <name>` dispatch form) is fine —
    rule 22's own default table names the models legitimately."""
    _skill(
        tmp_path,
        "gvm-w",
        "The LOW tier resolves to haiku by default; MEDIUM to sonnet.\n",
    )
    assert find_violations(tmp_path) == []


def test_real_skills_have_no_hardcoded_models(tmp_path: Path) -> None:
    """Integration: the shipped skills must be clean after the tier migration.
    This is the regression guard that keeps them clean."""
    skills_root = Path(__file__).resolve().parents[2]
    violations = find_violations(skills_root)
    assert violations == [], (
        "hardcoded model dispatch-forms remain in skills — replace with a rule-22 "
        f"tier reference: {[(str(v.path), v.line_no, v.model) for v in violations]}"
    )
