"""Unit tests for `gvm_hooks.observability.cli.validate_handler` (P5-C04).

Spec: ADR-RT-010 (authoring-time validation) + ADR-OB-004 (CLI surface).
"""

from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from gvm_hooks.observability.cli import validate_handler


_CLEAN_MANIFEST = """\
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


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = validate_handler(argv)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def clean_skill(tmp_path: Path) -> Path:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.rules.toml").write_text(_CLEAN_MANIFEST, encoding="utf-8")
    return skill


def test_validate_handler_exits_0_on_clean_manifest(clean_skill: Path) -> None:
    code, out, err = _run([str(clean_skill)])
    assert code == 0
    assert "OK" in out
    assert "schema_version=1" in out
    assert "1 rules" in out


def test_validate_handler_exits_1_on_manifest_error(tmp_path: Path) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    # Missing schema_version triggers the ManifestError path.
    (skill / "SKILL.rules.toml").write_text('[[rules]]\nname = "x"\n', encoding="utf-8")
    code, out, err = _run([str(skill)])
    assert code == 1
    assert "error:" in err


def test_validate_handler_exits_2_on_missing_argv() -> None:
    code, out, err = _run([])
    assert code == 2
    assert "usage" in err


def test_validate_handler_exits_1_on_missing_skill_path(tmp_path: Path) -> None:
    code, out, err = _run([str(tmp_path / "does-not-exist")])
    assert code == 1
    assert "does not exist" in err


def test_validate_handler_exits_1_on_non_directory(tmp_path: Path) -> None:
    f = tmp_path / "afile"
    f.write_text("x", encoding="utf-8")
    code, out, err = _run([str(f)])
    assert code == 1
    assert "not a directory" in err


def test_validate_handler_exits_1_on_directory_without_manifest(
    tmp_path: Path,
) -> None:
    skill = tmp_path / "empty"
    skill.mkdir()
    code, out, err = _run([str(skill)])
    assert code == 1
    assert "no SKILL.rules.toml" in err


def test_validate_handler_honours_skill_no_rules_marker(tmp_path: Path) -> None:
    skill = tmp_path / "opted-out"
    skill.mkdir()
    (skill / "SKILL.no-rules").touch()
    code, out, err = _run([str(skill)])
    assert code == 0
    assert "opted out" in out


def test_validate_handler_rejects_unsupported_schema_version(
    tmp_path: Path,
) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.rules.toml").write_text(
        "schema_version = 999\nrules = []\n", encoding="utf-8"
    )
    code, out, err = _run([str(skill)])
    assert code == 1
    assert "999" in err
    assert "supported" in err


def test_validate_handler_rejects_malformed_toml(tmp_path: Path) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.rules.toml").write_text(
        "this is = = not [valid TOML\n", encoding="utf-8"
    )
    code, out, err = _run([str(skill)])
    assert code == 1
    assert "error:" in err


# ---------------------------------------------------------------------------
# TDD-3 realistic-fixture variant — parsing-domain shapes.
# ---------------------------------------------------------------------------


def test_validate_handler_handles_utf8_bom_and_nbsp(tmp_path: Path) -> None:
    """UTF-8 BOM at file start + NBSP in description body — manifest.load
    handles the BOM strip; description with NBSP is valid TOML string content."""
    skill = tmp_path / "skill"
    skill.mkdir()
    # ﻿ BOM at start;   NBSP in description.
    raw = "﻿" + _CLEAN_MANIFEST.replace('"fixture"', '"fixture with nbsp"')
    (skill / "SKILL.rules.toml").write_text(raw, encoding="utf-8")
    code, out, err = _run([str(skill)])
    assert code == 0, f"BOM+NBSP should validate; err={err!r}"


def test_validate_handler_rejects_latin1_encoded_file(tmp_path: Path) -> None:
    """Latin-1 file with non-ASCII bytes should fail the UTF-8 decode boundary."""
    skill = tmp_path / "skill"
    skill.mkdir()
    raw_bytes = _CLEAN_MANIFEST.replace('"fixture"', '"café"').encode("latin-1")
    (skill / "SKILL.rules.toml").write_bytes(raw_bytes)
    code, out, err = _run([str(skill)])
    assert code == 1
    assert "UTF-8" in err or "utf-8" in err
