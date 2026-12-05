"""P2-C05 — Unit tests for `gvm_hooks.skill_resolution`."""

from __future__ import annotations

from pathlib import Path

from gvm_hooks.skill_resolution import (
    SKILL_NO_RULES_FILENAME,
    SKILL_RULES_FILENAME,
    has_manifest,
    has_no_rules_marker,
)


def test_marker_filenames_are_stable_constants() -> None:
    assert SKILL_RULES_FILENAME == "SKILL.rules.toml"
    assert SKILL_NO_RULES_FILENAME == "SKILL.no-rules"


def test_has_no_rules_marker_returns_false_for_empty_folder(tmp_path: Path) -> None:
    assert has_no_rules_marker(tmp_path) is False


def test_has_no_rules_marker_returns_true_when_marker_present(tmp_path: Path) -> None:
    (tmp_path / SKILL_NO_RULES_FILENAME).touch()
    assert has_no_rules_marker(tmp_path) is True


def test_has_no_rules_marker_ignores_marker_contents(tmp_path: Path) -> None:
    (tmp_path / SKILL_NO_RULES_FILENAME).write_text(
        "irrelevant content per ADR-RA-002", encoding="utf-8"
    )
    assert has_no_rules_marker(tmp_path) is True


def test_has_manifest_returns_false_for_empty_folder(tmp_path: Path) -> None:
    assert has_manifest(tmp_path) is False


def test_has_manifest_returns_true_when_manifest_present(tmp_path: Path) -> None:
    (tmp_path / SKILL_RULES_FILENAME).write_text(
        "schema_version = 1\n", encoding="utf-8"
    )
    assert has_manifest(tmp_path) is True


def test_both_predicates_can_be_true_simultaneously(tmp_path: Path) -> None:
    """The illegal-coexistence rule (ADR-RT-008b) is enforced by the CLI's
    `opt-out` and `init` commands, NOT by these primitives. The primitives
    are pure presence checks."""
    (tmp_path / SKILL_RULES_FILENAME).write_text(
        "schema_version = 1\n", encoding="utf-8"
    )
    (tmp_path / SKILL_NO_RULES_FILENAME).touch()
    assert has_manifest(tmp_path) is True
    assert has_no_rules_marker(tmp_path) is True
