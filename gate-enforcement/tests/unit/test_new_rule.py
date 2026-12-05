"""Unit tests for `gvm_hooks.new_rule` (P5-C06, ADR-RA-010)."""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.new_rule import (
    find_placeholders,
    main,
    select_editor,
)


# ---------------------------------------------------------------------------
# Placeholder detection
# ---------------------------------------------------------------------------


def test_find_placeholders_returns_empty_for_filled_body() -> None:
    body = (
        "## Rule 1 — clear title\n\n"
        "**Statement:** The system MUST do the thing.\n\n"
        "**Examples:**\n- passing\n- failing\n"
    )
    assert find_placeholders(body) == []


def test_find_placeholders_flags_template_markers() -> None:
    body = "## Rule N — <short imperative title>\n\n**Statement:** <one-sentence imperative>\n"
    found = find_placeholders(body)
    assert "short imperative title" in found
    assert "one-sentence imperative" in found


def test_find_placeholders_ignores_html_close_tags() -> None:
    body = "<details>\n<summary>Stuff</summary>\nBody\n</details>\n"
    # </details> is excluded by the leading '/' filter; <details> and
    # <summary> are excluded by the multi-token requirement.
    found = find_placeholders(body)
    assert all("/" not in p for p in found)


def test_find_placeholders_ignores_html_open_tags() -> None:
    """Regression for IMP-C-1: bare HTML open tags like <details>/<summary>
    are single-token and must not match the placeholder regex."""
    body = "<details>\n<summary>edge case</summary>\nBody.\n</details>\n"
    assert find_placeholders(body) == []


def test_find_placeholders_ignores_markdown_autolinks() -> None:
    """Regression for IMP-C-1: Markdown autolinks like <https://example.com>
    are single-token (no internal space/hyphen/underscore between alphanums
    after the scheme) and must not match the placeholder regex."""
    body = "See the docs at <https://example.com> for details.\n"
    assert find_placeholders(body) == []


def test_find_placeholders_accepts_canonical_template_markers() -> None:
    """The canonical multi-word placeholders in rule-template.md must still
    be detected after the IMP-C-1 regex tightening."""
    body = (
        "## Rule N — <short imperative title>\n"
        "**Statement:** <one-sentence imperative>\n"
        "**When it fires (event):** <event-name>\n"
    )
    found = find_placeholders(body)
    assert "short imperative title" in found
    assert "one-sentence imperative" in found
    assert "event-name" in found


# ---------------------------------------------------------------------------
# Editor selection
# ---------------------------------------------------------------------------


def test_select_editor_honours_gvm_hooks_editor_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_editor = tmp_path / "fake-editor"
    fake_editor.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_editor.chmod(0o755)
    monkeypatch.setenv("GVM_HOOKS_EDITOR", str(fake_editor))
    assert select_editor() == str(fake_editor)


def test_select_editor_falls_back_to_editor_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_editor = tmp_path / "edit"
    fake_editor.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_editor.chmod(0o755)
    monkeypatch.delenv("GVM_HOOKS_EDITOR", raising=False)
    monkeypatch.setenv("EDITOR", str(fake_editor))
    assert select_editor() == str(fake_editor)


def test_select_editor_returns_none_when_no_editor_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GVM_HOOKS_EDITOR", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.setenv("PATH", "")
    assert select_editor() is None


# ---------------------------------------------------------------------------
# main() — direct invocation
# ---------------------------------------------------------------------------


@pytest.fixture
def skill(tmp_path: Path) -> Path:
    s = tmp_path / "skill"
    s.mkdir()
    (s / "SKILL.md").write_text("# Skill\n\nBody.\n", encoding="utf-8")
    return s


def test_main_no_editor_writes_draft_and_exits_0(
    skill: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GVM_HOOKS_EDITOR", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.setenv("PATH", "")
    code = main([str(skill)])
    assert code == 0
    captured = capsys.readouterr()
    assert "no editor available" in captured.out
    assert "python -m gvm_hooks new-rule --finish" in captured.out
    assert (skill / ".gvm-new-rule-draft.md").is_file()


def test_main_finish_appends_and_deletes_draft(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    draft = skill / "ready.md"
    draft.write_text(
        "## Rule 5 — title here\n\n**Statement:** It MUST work.\n", encoding="utf-8"
    )
    code = main([str(skill), "--finish", str(draft)])
    assert code == 0
    assert "appended" in capsys.readouterr().out
    assert not draft.exists()
    skill_md = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert "Rule 5 — title here" in skill_md


def test_main_finish_rejects_unfilled_draft(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    draft = skill / "templated.md"
    draft.write_text("## Rule N — <short imperative title>\n", encoding="utf-8")
    code = main([str(skill), "--finish", str(draft)])
    assert code == 1
    err = capsys.readouterr().err
    assert "unfilled placeholder" in err
    assert "short imperative title" in err
    # Draft preserved for the user to fix.
    assert draft.is_file()


def test_main_finish_missing_draft_exits_1(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([str(skill), "--finish", str(skill / "no-such-draft.md")])
    assert code == 1
    assert "does not exist" in capsys.readouterr().err


def test_main_target_file_override(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    custom_target = skill / "references" / "rules.md"
    custom_target.parent.mkdir()
    custom_target.write_text("# Rules\n", encoding="utf-8")
    draft = skill / "ready.md"
    draft.write_text(
        "## Rule 9 — title\n\n**Statement:** It MUST work.\n", encoding="utf-8"
    )
    code = main(
        [str(skill), "--finish", str(draft), "--target-file", str(custom_target)]
    )
    assert code == 0
    assert "Rule 9 — title" in custom_target.read_text(encoding="utf-8")


def test_main_scaffold_failure_exits_1_with_structured_error(
    skill: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression for CRT-C-1: when _scaffold_draft raises OSError (e.g.
    read-only skill directory), main() must return 1 with a structured
    `error: ...` on stderr — not propagate a bare traceback."""
    monkeypatch.delenv("GVM_HOOKS_EDITOR", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.setenv("PATH", "")

    def fail_write(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("gvm_hooks.new_rule.atomic_write_bytes", fail_write)
    code = main([str(skill)])
    assert code == 1
    err = capsys.readouterr().err
    assert "error:" in err
    assert "failed to scaffold draft" in err
    assert "Permission denied" in err


def test_main_not_a_directory_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "afile"
    f.write_text("x", encoding="utf-8")
    code = main([str(f)])
    assert code == 1
    assert "not a directory" in capsys.readouterr().err


def test_main_unknown_flag_exits_2(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([str(skill), "--bogus"])
    assert code == 2
    assert "unknown flag" in capsys.readouterr().err


def test_main_finish_requires_arg(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([str(skill), "--finish"])
    assert code == 2
    assert "--finish requires" in capsys.readouterr().err


def test_main_editor_spawn_invokes_subprocess_and_appends_when_filled(
    skill: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Wrapper-as-SUT: subprocess.run is the external boundary (TDD-2)."""
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> object:
        calls.append(cmd)
        # Simulate the user filling in the draft.
        draft_path = Path(cmd[1])
        draft_path.write_text(
            "## Rule 7 — done\n\n**Statement:** It MUST happen.\n",
            encoding="utf-8",
        )

        class _Result:
            returncode = 0

        return _Result()

    monkeypatch.setattr("gvm_hooks.new_rule.subprocess.run", fake_run)
    monkeypatch.setenv("GVM_HOOKS_EDITOR", "/bin/true")
    monkeypatch.setattr("gvm_hooks.new_rule.shutil.which", lambda name: name)
    code = main([str(skill)])
    assert code == 0
    assert calls, "subprocess.run must be called when an editor is found"
    assert "Rule 7 — done" in (skill / "SKILL.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# TDD-3 realistic-fixture variant — parsing-domain shapes
# ---------------------------------------------------------------------------


def test_main_finish_handles_utf8_bom_nbsp_crlf(
    skill: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Filled draft with UTF-8 BOM + NBSP + CRLF — append must produce a
    clean concatenation and placeholder detection must not trip on NBSP.

    The body literal below contains a NBSP (U+00A0) between "MUST" and
    "handle" on the Statement line; the final assertion checks the NBSP
    survives the round-trip verbatim (we do not normalise on append).
    """
    draft = skill / "exotic.md"
    body = (
        "﻿## Rule 11 — exotic\r\n\r\n"
        "**Statement:** The framework MUST handle exotic encodings.\r\n"
    )
    draft.write_text(body, encoding="utf-8")
    code = main([str(skill), "--finish", str(draft)])
    assert code == 0, (
        f"BOM+NBSP+CRLF draft must append; err={capsys.readouterr().err!r}"
    )
    skill_md = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert "Rule 11 — exotic" in skill_md
    # NBSP preserved (we don't normalise — we just append).
    assert " " in skill_md


def test_packaged_template_has_no_corruption(
    skill: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The packaged template body should load via importlib.resources and
    contain the canonical 'Rule N' marker (ADR-RA-010 required structure)."""
    monkeypatch.delenv("GVM_HOOKS_EDITOR", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.setenv("PATH", "")
    main([str(skill)])
    draft = skill / ".gvm-new-rule-draft.md"
    assert draft.is_file()
    body = draft.read_text(encoding="utf-8")
    assert "## Rule N —" in body
    assert "**Statement:**" in body
    assert "**Predicate type:**" in body
    assert "**Enforcement:**" in body
