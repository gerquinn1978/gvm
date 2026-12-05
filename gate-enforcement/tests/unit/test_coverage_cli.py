"""Tests for the `gvm-hooks coverage <skill_dir>` CLI (`_cmd_coverage`).

R35 regression (code-review-019): F-MANIFEST (manifest loaded through the
single canonical parser so shape guards apply) and F-TOCTOU (the is_file()->read
window is guarded, yielding a clean exit 2 not a traceback).
"""

from __future__ import annotations

from pathlib import Path

from gvm_hooks.__main__ import _cmd_coverage


def _skill(tmp_path: Path, skill_md: str, rules_toml: str | None = None) -> Path:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(skill_md, encoding="utf-8")
    if rules_toml is not None:
        (skill / "SKILL.rules.toml").write_text(rules_toml, encoding="utf-8")
    return skill


def test_coverage_reports_enforced_section(tmp_path: Path, capsys) -> None:
    skill = _skill(
        tmp_path,
        "# X\n\n## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: r-one.\n",
        'schema_version = 1\n[[rules]]\nname = "r-one"\nsource_section = "Hard Gates"\n'
        'event = "PreToolUse:Write"\nenforcement = "warn"\nfailure_mode = "other"\n'
        'gated_artefact_or_tool = "Write"\n[rules.predicate]\ntype = "artefact-existence"\n'
        '[rules.predicate.config]\nmust_exist = false\npath = "ABSENT"\n',
    )
    code = _cmd_coverage([str(skill)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "enforced: 1" in out


def test_coverage_wrong_rules_shape_does_not_crash(tmp_path: Path, capsys) -> None:
    """F-MANIFEST: a `[rules]` table (valid TOML, wrong shape) is normalised to
    zero rules by the canonical parser — same as the hook — instead of silently
    iterating dict keys or building an unhashable Manifest."""
    skill = _skill(
        tmp_path,
        "# X\n\n## Hard Gates\nGate prose MUST hold.\n",
        'schema_version = 1\n[rules]\nname = "oops-a-table-not-array"\n',
    )
    code = _cmd_coverage([str(skill)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "enforced: 0" in out


def test_coverage_malformed_toml_returns_2(tmp_path: Path, capsys) -> None:
    skill = _skill(
        tmp_path,
        "# X\n\n## Hard Gates\nGate prose MUST hold.\n",
        "this is [[ not valid toml",
    )
    code = _cmd_coverage([str(skill)])
    err = capsys.readouterr().err
    assert code == 2
    assert "not valid TOML" in err


def test_coverage_undecodable_skill_md_returns_2(tmp_path: Path, capsys) -> None:
    """F-TOCTOU / read-guard: an unreadable SKILL.md yields a clean exit 2 with a
    stderr message, not an uncaught traceback."""
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_bytes(b"\xff\xfe invalid utf-8 \x80\x81")
    code = _cmd_coverage([str(skill)])
    err = capsys.readouterr().err
    assert code == 2
    assert "cannot read" in err


def test_coverage_missing_skill_md_returns_2(tmp_path: Path, capsys) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    code = _cmd_coverage([str(empty)])
    err = capsys.readouterr().err
    assert code == 2
    assert "no SKILL.md" in err


def test_coverage_drift_returns_1(tmp_path: Path, capsys) -> None:
    skill = _skill(
        tmp_path,
        "# X\n\n## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: ghost.\n",
        'schema_version = 1\n[[rules]]\nname = "r-real"\nsource_section = "Hard Gates"\n'
        'event = "PreToolUse:Write"\nenforcement = "warn"\nfailure_mode = "other"\n'
        'gated_artefact_or_tool = "Write"\n[rules.predicate]\ntype = "artefact-existence"\n'
        '[rules.predicate.config]\nmust_exist = false\npath = "ABSENT"\n',
    )
    code = _cmd_coverage([str(skill)])
    out = capsys.readouterr().out
    assert code == 1, out
    assert "DRIFT" in out
