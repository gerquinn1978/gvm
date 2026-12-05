"""Tests for `artefact-existence` predicate.

P1-C06 covered TC-GE-7-06 happy path + symmetric inverse + path_glob
+ boundary config validation against the stub (`path` + `path_glob`).
P4-C03 (Slice H) added the third ADR-RA-007 path form,
`path_in_payload` — the new tests live in the `# --- path_in_payload
form` section below.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.predicates import artefact_existence
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates._protocol import Predicate


def _event(tmp_path: Path) -> CanonicalEvent:
    """Stub event — `artefact-existence` is a pure file-stat check; the
    predicate only reads `event` to satisfy the protocol signature."""
    return CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args=MappingProxyType({}),
        result=None,
        session_id="s1",
        session_start_ts="2026-05-14T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


# --- Protocol structural conformance --------------------------------


def test_module_satisfies_predicate_protocol() -> None:
    assert isinstance(artefact_existence, Predicate)


# --- evaluate: path + must_exist (TC-GE-7-06 + symmetric) -----------


def test_evaluate_path_present_and_required_passes(tmp_path: Path) -> None:
    target = tmp_path / "spec.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path": str(target), "must_exist": True}
    )

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["path"] == str(target)
    assert "missing" not in result.reason.lower()


def test_evaluate_path_missing_and_required_fails(tmp_path: Path) -> None:
    target = tmp_path / "absent.md"

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path": str(target), "must_exist": True}
    )

    assert result.passed is False
    assert result.pass_kind is None
    assert str(target) in result.reason
    assert "not present" in result.reason


def test_evaluate_path_missing_and_forbidden_passes(tmp_path: Path) -> None:
    target = tmp_path / "should-not-exist.md"

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path": str(target), "must_exist": False}
    )

    assert result.passed is True
    assert result.pass_kind == "active"


def test_evaluate_path_present_and_forbidden_fails(tmp_path: Path) -> None:
    target = tmp_path / "spec.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path": str(target), "must_exist": False}
    )

    assert result.passed is False
    assert result.pass_kind is None
    assert "unexpectedly present" in result.reason


# --- evaluate: path_glob --------------------------------------------


def test_evaluate_path_glob_matches_files_passes(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("a", encoding="utf-8")
    (tmp_path / "b.md").write_text("b", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event(tmp_path),
        {"path_glob": str(tmp_path / "*.md"), "must_exist": True},
    )

    assert result.passed is True
    assert result.pass_kind == "active"
    # P42-C03: `matches` now routes through `_shared.fs_glob`, whose output is
    # deterministically sorted (path-glob-semantics §5). Assert the exact
    # sorted order (not `sorted(...)` on both sides) so the determinism is a
    # real regression guard rather than a masked one (review I-1).
    assert result.context["matches"] == [
        str(tmp_path / "a.md"),
        str(tmp_path / "b.md"),
    ]


def test_evaluate_path_glob_no_matches_when_required_fails(tmp_path: Path) -> None:
    result = artefact_existence.evaluate(
        _event(tmp_path),
        {"path_glob": str(tmp_path / "*.md"), "must_exist": True},
    )

    assert result.passed is False
    assert result.pass_kind is None
    assert "no matches" in result.reason


def test_evaluate_path_glob_no_matches_when_forbidden_passes(tmp_path: Path) -> None:
    result = artefact_existence.evaluate(
        _event(tmp_path),
        {"path_glob": str(tmp_path / "*.md"), "must_exist": False},
    )

    assert result.passed is True
    assert result.pass_kind == "active"


# --- validate_config -------------------------------------------------


def test_validate_config_missing_must_exist_raises() -> None:
    with pytest.raises(ConfigError, match="must_exist"):
        artefact_existence.validate_config({"path": "x.md"})


def test_validate_config_non_bool_must_exist_raises() -> None:
    with pytest.raises(ConfigError, match="must_exist"):
        artefact_existence.validate_config({"path": "x.md", "must_exist": "true"})


def test_validate_config_both_path_and_path_glob_raises() -> None:
    with pytest.raises(ConfigError, match="exactly one"):
        artefact_existence.validate_config(
            {"path": "x.md", "path_glob": "*.md", "must_exist": True}
        )


def test_validate_config_neither_path_nor_path_glob_raises() -> None:
    with pytest.raises(ConfigError, match="exactly one"):
        artefact_existence.validate_config({"must_exist": True})


def test_validate_config_rejects_path_traversal() -> None:
    with pytest.raises(ConfigError, match="traversal"):
        artefact_existence.validate_config({"path": "../escape.md", "must_exist": True})


def test_validate_config_rejects_embedded_path_traversal() -> None:
    with pytest.raises(ConfigError, match="traversal"):
        artefact_existence.validate_config(
            {"path": "foo/../bar.md", "must_exist": True}
        )


def test_validate_config_rejects_path_glob_traversal() -> None:
    with pytest.raises(ConfigError, match="traversal"):
        artefact_existence.validate_config(
            {"path_glob": "../**/*.md", "must_exist": True}
        )


def test_validate_config_rejects_empty_path() -> None:
    with pytest.raises(ConfigError, match="empty"):
        artefact_existence.validate_config({"path": "", "must_exist": True})


def test_validate_config_rejects_empty_path_glob() -> None:
    with pytest.raises(ConfigError, match="empty"):
        artefact_existence.validate_config({"path_glob": "", "must_exist": True})


def test_validate_config_rejects_non_string_path() -> None:
    with pytest.raises(ConfigError, match="path"):
        artefact_existence.validate_config({"path": 42, "must_exist": True})


def test_validate_config_rejects_non_string_path_glob() -> None:
    with pytest.raises(ConfigError, match="path_glob"):
        artefact_existence.validate_config({"path_glob": ["*.md"], "must_exist": True})


def test_validate_config_accepts_well_formed_path() -> None:
    artefact_existence.validate_config({"path": "specs/x.md", "must_exist": True})


def test_validate_config_accepts_well_formed_path_glob() -> None:
    artefact_existence.validate_config(
        {"path_glob": "references/**/*.md", "must_exist": False}
    )


def test_validate_config_rejects_metachar_free_path_glob() -> None:
    """A path_glob with no metacharacter would crash inside pathlib at evaluate
    time with an opaque ValueError. Reject at config-load with a discriminating
    message — McConnell I/O-boundary convention."""
    with pytest.raises(ConfigError, match="must contain a glob metacharacter"):
        artefact_existence.validate_config(
            {"path_glob": "specs/x.md", "must_exist": True}
        )


# --- TDD-3 realistic-fixture variant --------------------------------


def test_evaluate_path_with_unicode_filename_passes(tmp_path: Path) -> None:
    """Parsing-domain edge: non-ASCII filename. Catches a future regression
    where path handling introduces a lossy ASCII normalisation."""
    target = tmp_path / "café — 日本語.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path": str(target), "must_exist": True}
    )

    assert result.passed is True
    assert result.context["path"] == str(target)


# --- path_in_payload form (P4-C03 Slice H) --------------------------


def _event_with_args(tmp_path: Path, **args: object) -> CanonicalEvent:
    """Variant of `_event` that injects ``args`` into the canonical event."""
    return CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args=MappingProxyType(dict(args)),
        result=None,
        session_id="s1",
        session_start_ts="2026-05-14T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def test_path_in_payload_present_and_required_passes(tmp_path: Path) -> None:
    """tool_input.file_path → real existing file, must_exist=true → active pass."""
    target = tmp_path / "real.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event_with_args(tmp_path, file_path=str(target)),
        {"path_in_payload": "tool_input.file_path", "must_exist": True},
    )

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["path_in_payload"] == "tool_input.file_path"
    assert result.context["path"] == str(target)


def test_path_in_payload_present_and_required_fails(tmp_path: Path) -> None:
    """tool_input.file_path → non-existing path, must_exist=true → block."""
    result = artefact_existence.evaluate(
        _event_with_args(tmp_path, file_path="/nonexistent/never.md"),
        {"path_in_payload": "tool_input.file_path", "must_exist": True},
    )

    assert result.passed is False
    assert result.pass_kind is None
    assert "required path not present" in result.reason


def test_path_in_payload_absent_required_is_vacuous(tmp_path: Path) -> None:
    """Manifest expects tool_input.file_path but args lacks it → vacuous pass."""
    result = artefact_existence.evaluate(
        _event_with_args(tmp_path),  # no file_path in args
        {"path_in_payload": "tool_input.file_path", "must_exist": True},
    )

    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_path_in_payload_empty_string_is_vacuous(tmp_path: Path) -> None:
    """Args has empty string at the named key → vacuous pass (mirrors content_shape)."""
    result = artefact_existence.evaluate(
        _event_with_args(tmp_path, file_path=""),
        {"path_in_payload": "tool_input.file_path", "must_exist": True},
    )

    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_path_in_payload_must_exist_false_passes_when_arg_absent(
    tmp_path: Path,
) -> None:
    """Absent arg AND must_exist=false → active pass (absent path is trivially "not present")."""
    result = artefact_existence.evaluate(
        _event_with_args(tmp_path),
        {"path_in_payload": "tool_input.file_path", "must_exist": False},
    )

    assert result.passed is True
    assert result.pass_kind == "active"


def test_path_in_payload_must_exist_false_present_path_fails(
    tmp_path: Path,
) -> None:
    """tool_input.file_path → existing file, must_exist=false → block (unexpectedly present)."""
    target = tmp_path / "real.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event_with_args(tmp_path, file_path=str(target)),
        {"path_in_payload": "tool_input.file_path", "must_exist": False},
    )

    assert result.passed is False
    assert "unexpectedly present" in result.reason


def test_validate_config_path_and_payload_raises() -> None:
    """xor-one-of on (path, path_glob, path_in_payload) — path + path_in_payload."""
    with pytest.raises(ConfigError):
        artefact_existence.validate_config(
            {
                "path": "specs/x.md",
                "path_in_payload": "tool_input.file_path",
                "must_exist": True,
            }
        )


def test_validate_config_glob_and_payload_raises() -> None:
    """xor-one-of on (path, path_glob, path_in_payload) — path_glob + path_in_payload."""
    with pytest.raises(ConfigError):
        artefact_existence.validate_config(
            {
                "path_glob": "specs/*.md",
                "path_in_payload": "tool_input.file_path",
                "must_exist": True,
            }
        )


def test_validate_config_rejects_empty_path_in_payload() -> None:
    """non-empty-string axis fires on empty path_in_payload value."""
    with pytest.raises(ConfigError):
        artefact_existence.validate_config({"path_in_payload": "", "must_exist": True})


def test_validate_config_accepts_well_formed_path_in_payload() -> None:
    """Smoke: a well-formed path_in_payload config loads without raising.

    The dotted-key value is NOT subjected to traversal / metachar checks
    (it is a config-time key into event.args, not an on-disk path).
    """
    artefact_existence.validate_config(
        {"path_in_payload": "tool_input.file_path", "must_exist": True}
    )


def test_path_in_payload_unicode_filename_passes(tmp_path: Path) -> None:
    """TDD-3 realistic-fixture (parsing domain): runtime arg carries
    a non-ASCII path. Catches a future regression where args resolution
    introduces a lossy ASCII normalisation along the way.
    """
    target = tmp_path / "café — 日本語.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event_with_args(tmp_path, file_path=str(target)),
        {"path_in_payload": "tool_input.file_path", "must_exist": True},
    )

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["path"] == str(target)


# --- evaluate: tilde / ~ home expansion (cross-predicate parity) ----
# artefact-existence's path / path_glob branches must expanduser() the
# leading `~`, matching content_shape, side_effect, citation_extraction,
# roster_validation, and the _shared resolver. Before this fix the two
# branches took `~/...` literally — the lone outlier among the path-
# resolving predicates (surfaced by the Slice-H-live-rule parallel-site
# sweep, rule 26; the module docstring already claimed expanduser).


def test_evaluate_path_with_tilde_expands_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
    target = tmp_path / "spec.md"
    target.write_text("ok", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path": "~/spec.md", "must_exist": True}
    )

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["path"] == str(target)


def test_evaluate_path_glob_with_tilde_expands_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
    (tmp_path / "a.md").write_text("a", encoding="utf-8")

    result = artefact_existence.evaluate(
        _event(tmp_path), {"path_glob": "~/*.md", "must_exist": True}
    )

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["matches"] == [str(tmp_path / "a.md")]
