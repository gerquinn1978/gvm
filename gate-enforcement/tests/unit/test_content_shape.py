"""Tests for P4-C04 `content-shape` predicate (rule-authoring §4.4, ADR-RA-005).

Covers:
- Per-assertion-type pass/fail (must_match_regex, must_contain,
  must_be_valid_json, must_be_valid_toml).
- on_missing_file fail / skip branches.
- 1 MiB latency cap with truncation recorded in context.
- Path-form coverage: `path`, `path_glob`, `path_in_payload`.
- validate_config schema discipline (typed ConfigError on every axis).
- Defensive evaluate guard (bypass validate_config → ConfigError).
- Predicate protocol conformance + registry presence.
- TDD-3 realistic-fixture variant (parsing domain): UTF-8 BOM,
  Latin-1 fallback, trailing whitespace.

No mocks (TDD-2 mock-budget = 0). Real Path I/O on tmp_path.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import content_shape
from gvm_hooks.predicates._protocol import Predicate


# --- Fixtures -------------------------------------------------------


def _event(
    tmp_path: Path,
    *,
    args: dict[str, Any] | None = None,
) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType(args or {}),
        result=None,
        session_id="content-shape-unit",
        session_start_ts="2026-05-23T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def _base_config(
    file_path: str,
    *,
    on_missing: str = "fail",
) -> dict[str, Any]:
    return {
        "path": file_path,
        "must_contain": "expected",
        "on_missing_file": on_missing,
    }


# --- Per-assertion pass/fail ------------------------------------------


def test_must_match_regex_pass(tmp_path: Path) -> None:
    f = tmp_path / "skill.md"
    f.write_text("# Skill\n\n## Hard Gates\n\nGates here.\n", encoding="utf-8")
    config = {
        "path": str(f),
        "must_match_regex": "## Hard Gates",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.context["assertion"] == "must_match_regex"
    assert result.context["anchors_checked"] == 1


def test_must_match_regex_fail_names_pattern(tmp_path: Path) -> None:
    f = tmp_path / "skill.md"
    f.write_text("# Skill\n\nNo gates here.\n", encoding="utf-8")
    config = {
        "path": str(f),
        "must_match_regex": "## Hard Gates",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert "## Hard Gates" in result.reason
    assert result.context["first_failing_path"] == str(f)


def test_must_match_regex_uses_search_not_fullmatch(tmp_path: Path) -> None:
    """Spec §4.4 explicit: `re.search`, not `re.fullmatch`."""
    f = tmp_path / "skill.md"
    f.write_text("preamble\n## Hard Gates\nepilogue\n", encoding="utf-8")
    config = {
        "path": str(f),
        "must_match_regex": "## Hard Gates",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True


def test_must_contain_pass(tmp_path: Path) -> None:
    f = tmp_path / "skill.md"
    f.write_text("contains the expected substring\n", encoding="utf-8")
    result = content_shape.evaluate(_event(tmp_path), _base_config(str(f)))
    assert result.passed is True


def test_must_contain_fail_names_substring(tmp_path: Path) -> None:
    f = tmp_path / "skill.md"
    f.write_text("nope\n", encoding="utf-8")
    result = content_shape.evaluate(_event(tmp_path), _base_config(str(f)))
    assert result.passed is False
    assert "expected" in result.reason


def test_must_be_valid_json_pass(tmp_path: Path) -> None:
    f = tmp_path / "data.json"
    f.write_text('{"k": 1}\n', encoding="utf-8")
    config = {
        "path": str(f),
        "must_be_valid_json": True,
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True


def test_must_be_valid_json_fail(tmp_path: Path) -> None:
    f = tmp_path / "data.json"
    f.write_text("{not json}\n", encoding="utf-8")
    config = {
        "path": str(f),
        "must_be_valid_json": True,
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert "not valid JSON" in result.reason


def test_must_be_valid_toml_pass(tmp_path: Path) -> None:
    f = tmp_path / "config.toml"
    f.write_text("key = 1\n", encoding="utf-8")
    config = {
        "path": str(f),
        "must_be_valid_toml": True,
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True


def test_must_be_valid_toml_fail(tmp_path: Path) -> None:
    f = tmp_path / "config.toml"
    f.write_text("not = valid = toml\n", encoding="utf-8")
    config = {
        "path": str(f),
        "must_be_valid_toml": True,
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert "not valid TOML" in result.reason


# --- on_missing_file branches -----------------------------------------


def test_on_missing_file_fail_returns_block(tmp_path: Path) -> None:
    config = _base_config(str(tmp_path / "does-not-exist.md"), on_missing="fail")
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert "does not exist" in result.reason
    assert "does-not-exist.md" in result.reason


def test_on_missing_file_skip_returns_vacuous_pass(tmp_path: Path) -> None:
    config = _base_config(str(tmp_path / "does-not-exist.md"), on_missing="skip")
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- 1 MiB latency cap -----------------------------------------------


def test_content_read_cap_truncates_large_file(tmp_path: Path) -> None:
    """File > 1 MiB: predicate reads first 1 MiB; context records truncated=True."""
    f = tmp_path / "big.md"
    # Pre-cap content holds the marker; post-cap content holds the substring
    # that the assertion is looking for. Since truncation drops post-cap bytes,
    # the assertion must FAIL — and context.truncated must be True so the
    # reviewer knows why.
    pre_cap = "x" * (1024 * 1024)  # exactly 1 MiB of filler
    post_cap = "AFTERCAP_MARKER\n"
    f.write_text(pre_cap + post_cap, encoding="utf-8")
    config = {
        "path": str(f),
        "must_contain": "AFTERCAP_MARKER",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert result.context["truncated"] is True
    assert "truncated at 1 MiB" in result.reason


def test_content_truncated_but_passing_still_records_truncation(
    tmp_path: Path,
) -> None:
    """Regression: a truncated file whose assertion PASSES against the first
    1 MiB still records context.truncated=True, so reviewers auditing a pass
    record can tell whether the assertion saw the full file or only the
    capped prefix.
    """
    f = tmp_path / "big_passing.md"
    # The marker is in the pre-cap region, so the assertion passes against
    # the truncated content. But the file IS over 1 MiB and the truncation
    # must surface in context.
    marker = "## Hard Gates"
    filler_after = "x" * (1024 * 1024)  # 1 MiB of post-marker filler
    f.write_text(marker + "\n" + filler_after, encoding="utf-8")
    config = {
        "path": str(f),
        "must_contain": marker,
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.context["truncated"] is True, (
        "truncation must surface in context even on pass outcomes "
        "(spec §4.4 + prompt §Algorithm)"
    )


def test_content_no_truncation_for_small_file(tmp_path: Path) -> None:
    f = tmp_path / "small.md"
    f.write_text("expected content\n", encoding="utf-8")
    result = content_shape.evaluate(_event(tmp_path), _base_config(str(f)))
    assert result.passed is True
    assert result.context["truncated"] is False


# --- Path-form coverage -----------------------------------------------


def test_path_form_literal(tmp_path: Path) -> None:
    f = tmp_path / "x.md"
    f.write_text("expected\n", encoding="utf-8")
    result = content_shape.evaluate(_event(tmp_path), _base_config(str(f)))
    assert result.passed is True


def test_path_form_glob_one_match_passing(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.md").write_text("expected\n", encoding="utf-8")
    config = {
        "path_glob": "*.md",
        "must_contain": "expected",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.context["anchors_checked"] == 1


def test_path_form_glob_zero_matches_is_vacuous(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.chdir(tmp_path)
    config = {
        "path_glob": "nonexistent-*.md",
        "must_contain": "expected",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_path_form_glob_one_failing_match_returns_block(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.md").write_text("expected\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("nope\n", encoding="utf-8")
    config = {
        "path_glob": "*.md",
        "must_contain": "expected",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(_event(tmp_path), config)
    # Sorted glob: a.md first (passes), b.md second (fails) — first-fail
    # diagnostic should name b.md.
    assert result.passed is False
    assert "b.md" in result.context["first_failing_path"]


def test_path_form_in_payload(tmp_path: Path) -> None:
    f = tmp_path / "from-payload.md"
    f.write_text("expected\n", encoding="utf-8")
    event = _event(tmp_path, args={"file_path": str(f)})
    config = {
        "path_in_payload": "tool_input.file_path",
        "must_contain": "expected",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(event, config)
    assert result.passed is True


def test_path_form_in_payload_absent_arg_is_vacuous(tmp_path: Path) -> None:
    event = _event(tmp_path, args={})
    config = {
        "path_in_payload": "tool_input.file_path",
        "must_contain": "expected",
        "on_missing_file": "fail",
    }
    result = content_shape.evaluate(event, config)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- Defensive evaluate guard -----------------------------------------


def test_evaluate_missing_path_form_raises_config_error(tmp_path: Path) -> None:
    config = {"must_contain": "x", "on_missing_file": "fail"}
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), config)
    assert "path" in exc.value.field_name


def test_evaluate_missing_assertion_raises_config_error(tmp_path: Path) -> None:
    config = {"path": str(tmp_path / "x.md"), "on_missing_file": "fail"}
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), config)
    assert "must_match_regex" in exc.value.field_name or "assertion" in exc.value.field_name.lower() or "must_contain" in exc.value.field_name


def test_evaluate_missing_on_missing_file_raises_config_error(
    tmp_path: Path,
) -> None:
    config = {"path": str(tmp_path / "x.md"), "must_contain": "x"}
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), config)
    assert exc.value.field_name == "on_missing_file"


# --- validate_config: schema discipline -------------------------------


def test_validate_config_accepts_canonical(tmp_path: Path) -> None:
    config = {
        "path": "SKILL.md",
        "must_match_regex": "## Hard Gates",
        "on_missing_file": "fail",
    }
    content_shape.validate_config(config)


def test_validate_config_rejects_unknown_key() -> None:
    config = {
        "path": "x.md",
        "must_contain": "x",
        "on_missing_file": "fail",
        "bogus": "y",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert exc.value.field_name == "bogus"


def test_validate_config_rejects_zero_path_forms() -> None:
    config = {"must_contain": "x", "on_missing_file": "fail"}
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "path" in exc.value.field_name


def test_validate_config_rejects_two_path_forms() -> None:
    config = {
        "path": "x.md",
        "path_glob": "*.md",
        "must_contain": "x",
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "path" in exc.value.field_name


def test_validate_config_rejects_zero_assertions() -> None:
    config = {"path": "x.md", "on_missing_file": "fail"}
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "assertion" in exc.value.field_name.lower() or "must_match_regex" in exc.value.field_name


def test_validate_config_rejects_two_assertions() -> None:
    config = {
        "path": "x.md",
        "must_contain": "x",
        "must_match_regex": "y",
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "assertion" in exc.value.field_name.lower() or "must_match_regex" in exc.value.field_name


@pytest.mark.parametrize("bad_value", [42, "", None])
def test_validate_config_rejects_malformed_path(bad_value: Any) -> None:
    config = {
        "path": bad_value,
        "must_contain": "x",
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError):
        content_shape.validate_config(config)


def test_validate_config_rejects_traversal_path() -> None:
    config = {
        "path": "../escape.md",
        "must_contain": "x",
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "traversal" in exc.value.reason


def test_validate_config_rejects_glob_without_metachar() -> None:
    config = {
        "path_glob": "literal.md",
        "must_contain": "x",
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "metacharacter" in exc.value.reason


def test_validate_config_rejects_bad_regex() -> None:
    config = {
        "path": "x.md",
        "must_match_regex": "[",  # unterminated character class
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "compilable regex" in exc.value.reason


def test_validate_config_rejects_empty_must_contain() -> None:
    config = {
        "path": "x.md",
        "must_contain": "",
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError):
        content_shape.validate_config(config)


@pytest.mark.parametrize("bad_value", ["true", 1, 0, None])
def test_validate_config_rejects_non_bool_json_flag(bad_value: Any) -> None:
    config = {
        "path": "x.md",
        "must_be_valid_json": bad_value,
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError):
        content_shape.validate_config(config)


def test_validate_config_rejects_false_json_flag() -> None:
    """`must_be_valid_json = false` is degenerate — to disable, omit the key."""
    config = {
        "path": "x.md",
        "must_be_valid_json": False,
        "on_missing_file": "fail",
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert "degenerate" in exc.value.reason or "false" in exc.value.reason


@pytest.mark.parametrize("bad_value", ["raise", "FAIL", "", 1, None])
def test_validate_config_rejects_bad_on_missing_file(bad_value: Any) -> None:
    config = {
        "path": "x.md",
        "must_contain": "x",
        "on_missing_file": bad_value,
    }
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(config)
    assert exc.value.field_name == "on_missing_file"


# --- Predicate protocol conformance ----------------------------------


def test_module_satisfies_predicate_protocol() -> None:
    pred: Predicate = content_shape  # type: ignore[assignment]
    assert callable(pred.evaluate)
    assert callable(pred.validate_config)


def test_registry_contains_content_shape() -> None:
    from gvm_hooks.predicates import REGISTRY

    assert "content-shape" in REGISTRY
    assert REGISTRY["content-shape"] is content_shape


# --- TDD-3 realistic-fixture variant (parsing domain) -----------------


def test_content_shape_realistic_file_encodings(tmp_path: Path) -> None:
    """Realistic-fixture variant (Bach & Bolton — *Rapid Software Testing*).

    Parsing-domain edge shapes from the TDD-3 catalogue:

    1. **UTF-8 BOM** — file starts with 0xEF 0xBB 0xBF. The decoded
       string includes a leading U+FEFF; `must_contain` and
       `must_match_regex` operate on the decoded form. A regex anchored
       at start-of-string with `^pattern` would miss the pattern if the
       BOM is not stripped. Documented behaviour: predicate does NOT
       strip the BOM; authors writing regex anchors must account for it.

    2. **Latin-1 fallback** — file with bytes that are not valid UTF-8
       (e.g. 0xFF 0xFE bytes) decodes via latin-1 fallback rather than
       crashing. The assertion runs against the latin-1-decoded string.

    3. **Trailing whitespace** — content with trailing spaces around the
       matched token still matches (regex/substring searches don't care
       about surrounding whitespace).
    """
    # Shape 1: UTF-8 BOM. The BOM is the leading character; a regex that
    # matches "## Heading" at start-of-line ANYWHERE in the file still
    # works because of re.search semantics.
    f1 = tmp_path / "bom.md"
    f1.write_bytes(b"\xef\xbb\xbf# Title\n\n## Hard Gates\n")
    config1 = {
        "path": str(f1),
        "must_match_regex": r"## Hard Gates",
        "on_missing_file": "fail",
    }
    result1 = content_shape.evaluate(_event(tmp_path), config1)
    assert result1.passed is True, "BOM-prefixed file must decode and match"

    # Shape 2: Latin-1 fallback. Write bytes that are NOT valid UTF-8 but
    # decode cleanly under latin-1. 0xA3 = £ in latin-1, invalid alone in UTF-8.
    f2 = tmp_path / "latin1.md"
    f2.write_bytes(b"\xa3 expected token here\n")
    config2 = {
        "path": str(f2),
        "must_contain": "expected token",
        "on_missing_file": "fail",
    }
    result2 = content_shape.evaluate(_event(tmp_path), config2)
    assert result2.passed is True, (
        "Latin-1 bytes must decode via fallback and match the substring"
    )

    # Shape 3: trailing whitespace around the match — non-issue for re.search.
    f3 = tmp_path / "trailing.md"
    f3.write_text("   ## Hard Gates   \n", encoding="utf-8")
    config3 = {
        "path": str(f3),
        "must_match_regex": r"## Hard Gates",
        "on_missing_file": "fail",
    }
    result3 = content_shape.evaluate(_event(tmp_path), config3)
    assert result3.passed is True

    # Shape 4: file that is genuinely undecodable in BOTH UTF-8 and
    # latin-1 — impossible (latin-1 maps every byte) but document the
    # claim with a 0xFF 0xFE pair that fails UTF-8.
    f4 = tmp_path / "binary.md"
    f4.write_bytes(b"\xff\xfe\x00\x00")
    config4 = {
        "path": str(f4),
        "must_contain": "expected",
        "on_missing_file": "fail",
    }
    result4 = content_shape.evaluate(_event(tmp_path), config4)
    # latin-1 decodes the bytes; the substring isn't there → fail (not crash).
    assert result4.passed is False


# --- Symmetry parametrize tests (P4-C01e-c migration onto PredicateSchema) ---
#
# The schema mechanism enforces ADR-CC-006 contract symmetry by
# construction: validate_config and reguard MUST reject the same axes.
# These tests walk SCHEMA.axes and SCHEMA.cross_axes through BOTH paths
# (validate_config + evaluate-via-reguard) so a future refactor that
# desyncs the two paths fails loudly. The unknown-key-symmetry gap
# surfaced in P4-C01e-b is closed here by dedicated tests on both paths
# (the parametrize alone cannot reach unknown-key rejection because it
# lives outside the axis tuple).


def _violate_axis(axis: Any, base_config: dict[str, Any]) -> dict[str, Any]:
    """Mutate `base_config` to violate the named axis. Returns the
    mutated config. Tripwire — extending SCHEMA.axes with a new
    constraint_kind must also extend this helper."""
    cfg = dict(base_config)
    kind = axis.constraint_kind
    if kind == "required":
        cfg.pop(axis.field_name, None)
        return cfg
    if kind == "non-empty-string":
        cfg[axis.field_name] = ""
        return cfg
    # Tripwire — surface the gap loudly.
    raise AssertionError(
        f"_violate_axis: unhandled constraint_kind {kind!r} on axis {axis.field_name!r}"
    )


def _base_schema_config_with_path_and_assertion() -> dict[str, Any]:
    """A minimal valid config covering on_missing_file + one path-form +
    one string assertion. Used as the starting point for axis-violation
    parametrize tests."""
    return {
        "path": "/tmp/skill.md",
        "must_contain": "expected",
        "on_missing_file": "fail",
    }


@pytest.mark.parametrize(
    "axis",
    [a for a in content_shape.SCHEMA.axes if a.constraint_kind in {"required", "non-empty-string"}],
    ids=lambda a: f"{a.field_name}-{a.constraint_kind}",
)
def test_validate_config_axis_symmetry(axis: Any, tmp_path: Path) -> None:
    """Every SCHEMA axis must raise ConfigError via validate_config when
    violated. Skips axes whose field is not in the base config (they
    would not fire — schema dispatches per-axis only when present)."""
    base = _base_schema_config_with_path_and_assertion()
    if axis.constraint_kind == "non-empty-string" and axis.field_name not in base:
        pytest.skip(f"axis {axis.field_name!r} not present in base config")
    bad = _violate_axis(axis, base)
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(bad)
    assert exc.value.predicate_type == "content-shape"


@pytest.mark.parametrize(
    "axis",
    [a for a in content_shape.SCHEMA.axes if a.constraint_kind in {"required", "non-empty-string"}],
    ids=lambda a: f"{a.field_name}-{a.constraint_kind}",
)
def test_evaluate_reguard_axis_symmetry(axis: Any, tmp_path: Path) -> None:
    """Every SCHEMA axis must raise ConfigError via evaluate's reguard
    when violated. Asserts the bypass-hint suffix is appended."""
    base = _base_schema_config_with_path_and_assertion()
    if axis.constraint_kind == "non-empty-string" and axis.field_name not in base:
        pytest.skip(f"axis {axis.field_name!r} not present in base config")
    bad = _violate_axis(axis, base)
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), bad)
    assert exc.value.predicate_type == "content-shape"
    assert "validate_config not called?" in (exc.value.reason or "")


@pytest.mark.parametrize(
    "cross_axis",
    list(content_shape.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_validate_config_cross_axis_xor_missing(cross_axis: Any) -> None:
    """xor-one-of with ZERO present fields raises via validate_config."""
    base = _base_schema_config_with_path_and_assertion()
    for name in cross_axis.field_names:
        base.pop(name, None)
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(base)
    assert exc.value.predicate_type == "content-shape"
    assert exc.value.field_name == cross_axis.id


@pytest.mark.parametrize(
    "cross_axis",
    list(content_shape.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_validate_config_cross_axis_xor_duplicate(cross_axis: Any) -> None:
    """xor-one-of with TWO present fields raises via validate_config."""
    base = _base_schema_config_with_path_and_assertion()
    # Ensure exactly the two field_names from the cross_axis are present.
    for name in cross_axis.field_names:
        base.pop(name, None)
    # Choose two distinct fields and set non-empty values appropriate to each.
    f1, f2 = cross_axis.field_names[0], cross_axis.field_names[1]
    base[f1] = True if f1.startswith("must_be_valid_") else "/tmp/a.md" if "path" in f1 else "a"
    if f1 == "path_glob":
        base[f1] = "*.md"
    base[f2] = True if f2.startswith("must_be_valid_") else "/tmp/b.md" if "path" in f2 else "b"
    if f2 == "path_glob":
        base[f2] = "*.md"
    with pytest.raises(ConfigError) as exc:
        content_shape.validate_config(base)
    assert exc.value.predicate_type == "content-shape"
    assert exc.value.field_name == cross_axis.id


@pytest.mark.parametrize(
    "cross_axis",
    list(content_shape.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_evaluate_reguard_cross_axis_xor_missing(cross_axis: Any, tmp_path: Path) -> None:
    """xor-one-of with ZERO present fields raises via evaluate's reguard
    with bypass-hint suffix."""
    base = _base_schema_config_with_path_and_assertion()
    for name in cross_axis.field_names:
        base.pop(name, None)
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), base)
    assert exc.value.predicate_type == "content-shape"
    assert exc.value.field_name == cross_axis.id
    assert "validate_config not called?" in (exc.value.reason or "")


@pytest.mark.parametrize(
    "cross_axis",
    list(content_shape.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_evaluate_reguard_cross_axis_xor_duplicate(
    cross_axis: Any, tmp_path: Path
) -> None:
    """xor-one-of with TWO present fields raises via evaluate's reguard
    with bypass-hint suffix. Closes the duplicate-via-reguard coverage
    gap surfaced in pass 1 review — mirrors the validate_config-duplicate
    test on the reguard path to complete the cross_axes × (validate|reguard)
    × (zero|duplicate) symmetry matrix."""
    base = _base_schema_config_with_path_and_assertion()
    for name in cross_axis.field_names:
        base.pop(name, None)
    f1, f2 = cross_axis.field_names[0], cross_axis.field_names[1]
    base[f1] = True if f1.startswith("must_be_valid_") else "/tmp/a.md" if "path" in f1 else "a"
    if f1 == "path_glob":
        base[f1] = "*.md"
    base[f2] = True if f2.startswith("must_be_valid_") else "/tmp/b.md" if "path" in f2 else "b"
    if f2 == "path_glob":
        base[f2] = "*.md"
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), base)
    assert exc.value.predicate_type == "content-shape"
    assert exc.value.field_name == cross_axis.id
    assert "validate_config not called?" in (exc.value.reason or "")


def test_evaluate_reguard_rejects_unknown_key(tmp_path: Path) -> None:
    """Unknown-key rejection on the reguard path (closes the symmetry
    gap surfaced in P4-C01e-b). A typo'd optional key like
    `on_missing_files` for `on_missing_file` must be caught by reguard,
    not silently ignored."""
    bad = _base_schema_config_with_path_and_assertion()
    bad["on_missing_files"] = "fail"  # typo
    with pytest.raises(ConfigError) as exc:
        content_shape.evaluate(_event(tmp_path), bad)
    assert exc.value.field_name == "on_missing_files"
    assert "validate_config not called?" in (exc.value.reason or "")
