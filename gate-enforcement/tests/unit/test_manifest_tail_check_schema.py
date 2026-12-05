"""P7-C09 — unit tests for the typed ``_parse_tail_checks`` schema validator.

Replaces P2-C02's ``_passthrough_tail_checks`` silent allow (forward-note
§P7-C09 #1). Per cross-skill-contracts §5.1 the validator MUST:

- raise ``ManifestError`` when ``tail_check`` is not a list
- raise ``ManifestError`` for each missing required field
  (``name``, ``artefact``, ``assertion``)
- raise ``ManifestError`` for malformed assertion blocks
  (missing ``type`` / ``config`` / non-string ``type`` / non-table
  ``config``)
- raise ``ManifestError`` for unregistered ``assertion.type``
- raise ``ManifestError`` (wrapping ``ConfigError``) when the assertion
  module's ``validate_config`` rejects the config
- raise ``ManifestError`` for duplicate tail-check names
- raise ``ConfigError`` (§5.1 fail-fast) when growth-style tail-checks
  declared without a preceding non-Stop rule
- return a tuple of typed ``TailCheckSpec`` on happy path

The §5.1 fail-fast unit test bypasses the assertion-registry check by
constructing the ``RuleManifest`` directly (the growth-style assertion
types ``paired-files`` / ``file-line-count`` are not yet registered as
of Slice I).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from gvm_hooks._types import (
    AssertionSpec,
    PredicateSpec,
    Rule,
    TailCheckSpec,
)
from gvm_hooks.errors import ConfigError, ManifestError
from gvm_hooks.manifest import (
    _check_baseline_capture_reachability,
    _GROWTH_STYLE_ASSERTION_TYPES,
    load_manifest,
)


_BASE_MANIFEST = textwrap.dedent(
    """\
    schema_version = 1
    description = "Tail-check schema validator test fixture."

    [[rules]]
    name = "noop-pretooluse"
    event = "PreToolUse:Bash"
    enforcement = "warn"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "Bash"

    [rules.predicate]
    type = "tool-sequence"

    [rules.predicate.config]
    after_tool = "Read"
    within_next_n_calls = 10
    """
)


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "SKILL.rules.toml"
    path.write_text(body, encoding="utf-8")
    return path


# --- Top-level shape ----------------------------------------------------


def test_rejects_non_list_tail_check(tmp_path: Path) -> None:
    """P2-C02 returned () silently; P7-C09 raises (forward-note #1).

    A scalar at top-level: declared BEFORE the [[rules]] table so it
    lands at the document root, not inside the predicate config table.
    """
    body = textwrap.dedent(
        """\
        schema_version = 1
        description = "non-list tail_check test."
        tail_check = "not a list"

        [[rules]]
        name = "noop-pretooluse"
        event = "PreToolUse:Bash"
        enforcement = "warn"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Bash"

        [rules.predicate]
        type = "tool-sequence"

        [rules.predicate.config]
        after_tool = "Read"
        within_next_n_calls = 10
        """
    )
    with pytest.raises(ManifestError, match="'tail_check' must be an array"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_empty_tail_check_array_returns_empty_tuple(tmp_path: Path) -> None:
    """An empty `tail_check` array is well-formed; the manifest just has no checks."""
    body = _BASE_MANIFEST  # no tail_check at all
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert manifest.tail_checks == ()


# --- Required field missing ---------------------------------------------


_BLOCK_TEMPLATE = textwrap.dedent(
    """\

    [[tail_check]]
    {name_line}
    {artefact_line}
    {description_line}
    [tail_check.assertion]
    {type_line}
    [tail_check.assertion.config]
    {config_lines}
    """
)


def _block(
    *,
    name: str | None = "tc",
    artefact: str | None = "output.md",
    description: str | None = None,
    a_type: str | None = "content-shape",
    config_lines: str = 'must_contain = "x"',
) -> str:
    return _BLOCK_TEMPLATE.format(
        name_line=f'name = "{name}"' if name is not None else "",
        artefact_line=f'artefact = "{artefact}"' if artefact is not None else "",
        description_line=(
            f'description = "{description}"' if description is not None else ""
        ),
        type_line=f'type = "{a_type}"' if a_type is not None else "",
        config_lines=config_lines,
    )


def test_rejects_missing_name(tmp_path: Path) -> None:
    body = _BASE_MANIFEST + _block(name=None)
    with pytest.raises(ManifestError, match="missing required field 'name'"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_rejects_missing_artefact(tmp_path: Path) -> None:
    body = _BASE_MANIFEST + _block(artefact=None)
    with pytest.raises(ManifestError, match="missing required field 'artefact'"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_rejects_empty_name(tmp_path: Path) -> None:
    body = _BASE_MANIFEST + _block(name="")
    with pytest.raises(ManifestError, match="'name' must be a non-empty string"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_rejects_empty_artefact(tmp_path: Path) -> None:
    body = _BASE_MANIFEST + _block(artefact="")
    with pytest.raises(ManifestError, match="'artefact' must be a non-empty"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_rejects_unknown_assertion_type(tmp_path: Path) -> None:
    body = _BASE_MANIFEST + _block(a_type="bogus")
    with pytest.raises(ManifestError, match="unknown assertion type 'bogus'"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_rejects_invalid_assertion_config(tmp_path: Path) -> None:
    """Wraps the assertion module's ConfigError in a ManifestError."""
    body = _BASE_MANIFEST + _block(config_lines='unknown_key = "x"')
    with pytest.raises(ManifestError, match="assertion config invalid"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_rejects_duplicate_tail_check_names(tmp_path: Path) -> None:
    body = (
        _BASE_MANIFEST
        + _block(name="dup", artefact="a.md")
        + _block(name="dup", artefact="b.md")
    )
    with pytest.raises(ManifestError, match="duplicate tail_check name"):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- Happy path returns typed TailCheckSpec ------------------------------


def test_happy_path_returns_typed_tail_check_spec(tmp_path: Path) -> None:
    body = _BASE_MANIFEST + _block(
        name="author-attribution",
        artefact="output.md",
        description="every Author line must trace",
        config_lines='must_contain = "[Author:"',
    )
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert len(manifest.tail_checks) == 1
    spec = manifest.tail_checks[0]
    assert isinstance(spec, TailCheckSpec)
    assert spec.name == "author-attribution"
    assert spec.artefact == Path("output.md")
    assert spec.description == "every Author line must trace"
    assert isinstance(spec.assertion, AssertionSpec)
    assert spec.assertion.type == "content-shape"
    assert spec.assertion.config["must_contain"] == "[Author:"


# --- §5.1 'Baseline absent at Stop' fail-fast ----------------------------


def _stop_only_rule() -> Rule:
    return Rule(
        name="stop-noop",
        event="Stop",
        predicate=PredicateSpec(type="tool-sequence", config={"after_tool": "Read"}),
        enforcement="warn",
        on_error="fail-closed",
        failure_mode="coverage-gap",
        gated_artefact_or_tool="-",
        description=None,
        source_section=None,
    )


def _pretooluse_rule() -> Rule:
    return Rule(
        name="pre-noop",
        event="PreToolUse:Bash",
        predicate=PredicateSpec(type="tool-sequence", config={"after_tool": "Read"}),
        enforcement="warn",
        on_error="fail-closed",
        failure_mode="coverage-gap",
        gated_artefact_or_tool="Bash",
        description=None,
        source_section=None,
    )


def _posttooluse_rule() -> Rule:
    return Rule(
        name="post-noop",
        event="PostToolUse:Bash",
        predicate=PredicateSpec(type="tool-sequence", config={"after_tool": "Read"}),
        enforcement="warn",
        on_error="fail-closed",
        failure_mode="coverage-gap",
        gated_artefact_or_tool="Bash",
        description=None,
        source_section=None,
    )


def _growth_style_spec(t: str = "file-line-count") -> TailCheckSpec:
    return TailCheckSpec(
        name="growth-tc",
        artefact=Path("out.md"),
        description=None,
        assertion=AssertionSpec(type=t, config={}),
    )


def test_reachability_rejects_growth_style_without_pretooluse(tmp_path: Path) -> None:
    """§5.1: Stop-only rules + growth-style tail-checks → ConfigError."""
    rules = (_stop_only_rule(),)
    tail_checks = (_growth_style_spec(),)
    with pytest.raises(ConfigError, match="Baseline absent at Stop"):
        _check_baseline_capture_reachability(rules, tail_checks, tmp_path / "x")


def test_reachability_allows_growth_style_with_pretooluse(tmp_path: Path) -> None:
    rules = (_stop_only_rule(), _pretooluse_rule())
    tail_checks = (_growth_style_spec(),)
    # No raise.
    _check_baseline_capture_reachability(rules, tail_checks, tmp_path / "x")


def test_reachability_rejects_growth_style_with_only_posttooluse(tmp_path: Path) -> None:
    """code-review-012 IMP-2 regression: PostToolUse alone does NOT trigger
    baseline capture (baseline = pre-mutation state; PostToolUse fires
    after mutation). A growth-style + PostToolUse-only manifest must be
    rejected at load, not silently run with no baseline.
    """
    rules = (_stop_only_rule(), _posttooluse_rule())
    tail_checks = (_growth_style_spec(),)
    with pytest.raises(ConfigError, match="Baseline absent at Stop"):
        _check_baseline_capture_reachability(rules, tail_checks, tmp_path / "x")


def test_reachability_allows_no_tail_checks(tmp_path: Path) -> None:
    rules = (_stop_only_rule(),)
    # No raise (zero tail-checks → no baseline needed).
    _check_baseline_capture_reachability(rules, (), tmp_path / "x")


def test_reachability_allows_stateless_tail_checks_without_pretooluse(
    tmp_path: Path,
) -> None:
    """content-shape and paired-files are stateless — no baseline needed,
    even Stop-only is fine (paired-files reads the current FS at Stop, P7-C08)."""
    rules = (_stop_only_rule(),)
    stateless = TailCheckSpec(
        name="stateless",
        artefact=Path("out.md"),
        description=None,
        assertion=AssertionSpec(type="content-shape", config={"must_contain": "x"}),
    )
    paired = TailCheckSpec(
        name="paired",
        artefact=Path("specs"),
        description=None,
        assertion=AssertionSpec(
            type="paired-files",
            config={"primary_glob": "specs/*.md", "pair_suffix": ".html"},
        ),
    )
    # No raise.
    _check_baseline_capture_reachability(rules, (stateless, paired), tmp_path / "x")


def test_growth_style_set_contents() -> None:
    """Pin the catalogue.

    Stateless assertions (read the current filesystem at Stop) are NOT
    growth-style: `content-shape` and — since P7-C08 — `paired-files`,
    which globs the project root and stats the current files rather than
    comparing against a captured baseline. Only `file-line-count` needs a
    baseline.
    """
    assert "file-line-count" in _GROWTH_STYLE_ASSERTION_TYPES
    assert "paired-files" not in _GROWTH_STYLE_ASSERTION_TYPES
    assert "content-shape" not in _GROWTH_STYLE_ASSERTION_TYPES


# --- RuleManifest typing ------------------------------------------------


def test_rule_manifest_tail_checks_field_typed_as_tuple_of_tail_check_specs(
    tmp_path: Path,
) -> None:
    body = _BASE_MANIFEST + _block()
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert isinstance(manifest.tail_checks, tuple)
    for spec in manifest.tail_checks:
        assert isinstance(spec, TailCheckSpec)
