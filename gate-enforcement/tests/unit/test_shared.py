"""Unit tests for `predicates/_shared.py` — declarative `PredicateSchema`
mechanism (ADR-RT-015).

Tests are organised by primitive (Axis / PredicateSchema construction) →
named validator (validate_tool / validate_match_block / compile_match /
resolve_source_paths / args_match_path) → schema-driven entrypoints
(validate_config / reguard). Symmetry-by-construction is verified at the
top level: every axis declared on a schema raises ConfigError in BOTH
validate_config AND reguard for the same offending config.

TDD-3 realistic-fixture variant (parsing-catalogue category — malformed
inputs): the `_malformed` parametrise families cover invalid-regex,
non-string sub-keys, and unrecognised tool strings.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import (
    Axis,
    CrossAxis,
    PredicateSchema,
    args_match_path,
    compile_match,
    reguard,
    resolve_source_paths,
    validate_config,
    validate_int_positive,
    validate_match_block,
    validate_non_empty_string,
    validate_prefix,
    validate_tool,
)


# --- Fixtures --------------------------------------------------------


def _event(
    args: dict | None = None, *, audit_path: Path = Path("/tmp/x.jsonl")
) -> CanonicalEvent:
    """Minimal CanonicalEvent for resolve_source_paths tests."""
    return CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args=args if args is not None else {},
        result=None,
        session_id="test-session",
        session_start_ts="2026-05-23T00:00:00Z",
        audit_path=audit_path,
    )


#: Mirror of `tool_sequence.SCHEMA` for in-test symmetry parametrise
#: coverage. Must stay in sync with the real schema (drift would silently
#: shrink the parametrise coverage). After the P4-C01e-prep backfill,
#: includes the int-positive axis on within_next_n_calls.
_TS_SCHEMA = PredicateSchema(
    predicate_type="tool-sequence",
    required_keys=frozenset({"after_tool", "within_next_n_calls"}),
    optional_keys=frozenset(
        {"expected_tool", "after_arg_match", "expected_command_match"}
    ),
    axes=(
        Axis(field_name="after_tool", constraint_kind="required", sub_key=None),
        Axis(field_name="after_tool", constraint_kind="tool", sub_key=None),
        Axis(
            field_name="within_next_n_calls", constraint_kind="required", sub_key=None
        ),
        Axis(
            field_name="within_next_n_calls",
            constraint_kind="int-positive",
            sub_key=None,
        ),
        Axis(field_name="expected_tool", constraint_kind="tool", sub_key=None),
        Axis(
            field_name="after_arg_match",
            constraint_kind="match-block",
            sub_key="path_regex",
        ),
        Axis(
            field_name="after_arg_match", constraint_kind="regex", sub_key="path_regex"
        ),
        Axis(
            field_name="expected_command_match",
            constraint_kind="match-block",
            sub_key="command_regex",
        ),
        Axis(
            field_name="expected_command_match",
            constraint_kind="regex",
            sub_key="command_regex",
        ),
    ),
)


_VALID_TS_CONFIG = MappingProxyType(
    {
        "after_tool": "Read",
        "within_next_n_calls": 5,
        "expected_tool": "Bash",
        "after_arg_match": {"path_regex": r".*\.md$"},
        "expected_command_match": {"command_regex": r"^pytest"},
    }
)


# --- Axis / PredicateSchema construction ----------------------------


def test_axis_is_a_3_field_record():
    a = Axis(field_name="x", constraint_kind="required", sub_key=None)
    assert a.field_name == "x"
    assert a.constraint_kind == "required"
    assert a.sub_key is None


def test_axis_canonical_tuple_form():
    """Axis must support tuple equality — ADR-RA-012 L2 compares axes as tuples."""
    a = Axis("x", "match-block", "path_regex")
    b = Axis(field_name="x", constraint_kind="match-block", sub_key="path_regex")
    assert a == b


def test_predicate_schema_is_frozen():
    s = PredicateSchema(
        predicate_type="t",
        required_keys=frozenset({"k"}),
        optional_keys=frozenset(),
        axes=(),
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.predicate_type = "other"  # type: ignore[misc]


def test_predicate_schema_accepted_keys_is_union():
    s = PredicateSchema(
        predicate_type="t",
        required_keys=frozenset({"a"}),
        optional_keys=frozenset({"b", "c"}),
        axes=(),
    )
    assert s.accepted_keys == frozenset({"a", "b", "c"})


def test_recognised_tools_canonical_set():
    assert _shared._RECOGNISED_TOOLS == frozenset(
        {"Read", "Write", "Edit", "Bash", "Glob", "Grep", "Agent"}
    )


# --- validate_tool ---------------------------------------------------


def test_validate_tool_accepts_recognised():
    validate_tool("Read", field_name="after_tool", predicate_type="tool-sequence")


def test_validate_tool_rejects_unrecognised():
    with pytest.raises(ConfigError) as exc:
        validate_tool(
            "NotARealTool", field_name="after_tool", predicate_type="tool-sequence"
        )
    assert exc.value.predicate_type == "tool-sequence"
    assert exc.value.field_name == "after_tool"
    assert "NotARealTool" in (exc.value.reason or "")


def test_validate_tool_rejects_non_string():
    with pytest.raises(ConfigError) as exc:
        validate_tool(7, field_name="after_tool", predicate_type="tool-sequence")
    assert exc.value.predicate_type == "tool-sequence"
    assert exc.value.field_name == "after_tool"
    assert "string" in (exc.value.reason or "").lower()


# --- validate_match_block --------------------------------------------


def test_validate_match_block_accepts_well_formed():
    validate_match_block(
        {"path_regex": r".*\.md$"},
        field_name="after_arg_match",
        regex_key="path_regex",
        predicate_type="tool-sequence",
    )


def test_validate_match_block_accepts_empty_mapping():
    # Empty match block degrades to "any args" — legal at config level.
    validate_match_block(
        {},
        field_name="after_arg_match",
        regex_key="path_regex",
        predicate_type="tool-sequence",
    )


def test_validate_match_block_rejects_non_mapping():
    with pytest.raises(ConfigError) as exc:
        validate_match_block(
            ["not", "a", "mapping"],
            field_name="after_arg_match",
            regex_key="path_regex",
            predicate_type="tool-sequence",
        )
    assert exc.value.field_name == "after_arg_match"


def test_validate_match_block_rejects_non_string_sub_key():
    """TDD-3 parsing realistic-fixture: non-string regex sub-key."""
    with pytest.raises(ConfigError) as exc:
        validate_match_block(
            {"path_regex": 7},
            field_name="after_arg_match",
            regex_key="path_regex",
            predicate_type="tool-sequence",
        )
    assert exc.value.field_name == "after_arg_match.path_regex"


# --- compile_match ---------------------------------------------------


def test_compile_match_returns_compiled_pattern():
    pat = compile_match(
        {"path_regex": r".*\.md$"},
        regex_key="path_regex",
        field_name="after_arg_match",
        predicate_type="tool-sequence",
    )
    assert pat is not None
    assert pat.search("README.md") is not None


def test_compile_match_returns_none_for_missing_key():
    pat = compile_match(
        {},
        regex_key="path_regex",
        field_name="after_arg_match",
        predicate_type="tool-sequence",
    )
    assert pat is None


def test_compile_match_returns_none_for_non_mapping_block():
    pat = compile_match(
        None,
        regex_key="path_regex",
        field_name="after_arg_match",
        predicate_type="tool-sequence",
    )
    assert pat is None


def test_compile_match_raises_on_malformed_regex():
    """TDD-3 parsing realistic-fixture: invalid regex must raise, not silently degrade.

    Canonicalises P4-C01c session_presence behaviour (feedback_no_silent_allows).
    """
    with pytest.raises(ConfigError) as exc:
        compile_match(
            {"path_regex": "["},  # unterminated character class
            regex_key="path_regex",
            field_name="after_arg_match",
            predicate_type="tool-sequence",
        )
    assert exc.value.predicate_type == "tool-sequence"
    assert exc.value.field_name == "after_arg_match.path_regex"
    assert "regex" in (exc.value.reason or "").lower()


# --- args_match_path -------------------------------------------------


def test_args_match_path_finds_string_valued_path_arg():
    pat = re.compile(r"\.py$")
    rec = {"context": {"args": {"file_path": "/tmp/x.py"}}}
    assert args_match_path(rec, pat) is True


def test_args_match_path_searches_canonical_key_order():
    pat = re.compile(r"\.md$")
    rec = {"context": {"args": {"path": "/tmp/README.md"}}}
    assert args_match_path(rec, pat) is True


def test_args_match_path_returns_false_without_context():
    pat = re.compile(r".*")
    assert args_match_path({}, pat) is False


def test_args_match_path_returns_false_without_args_mapping():
    pat = re.compile(r".*")
    assert args_match_path({"context": {}}, pat) is False


def test_args_match_path_skips_non_string_values():
    pat = re.compile(r".*")
    rec = {"context": {"args": {"file_path": 7}}}
    assert args_match_path(rec, pat) is False


# --- resolve_source_paths --------------------------------------------


def test_resolve_source_paths_literal_path():
    paths = resolve_source_paths(_event(), {"path": "/tmp/x.md"})
    assert paths == (Path("/tmp/x.md"),)


def test_resolve_source_paths_path_in_payload_leaf_lookup():
    event = _event(args={"file_path": "/tmp/y.md"})
    paths = resolve_source_paths(event, {"path_in_payload": "tool_input.file_path"})
    assert paths == (Path("/tmp/y.md"),)


def test_resolve_source_paths_path_in_payload_empty_returns_empty():
    event = _event(args={})
    paths = resolve_source_paths(event, {"path_in_payload": "tool_input.file_path"})
    assert paths == ()


def test_resolve_source_paths_path_glob(tmp_path, monkeypatch):
    (tmp_path / "a.md").write_text("a")
    (tmp_path / "b.md").write_text("b")
    monkeypatch.chdir(tmp_path)
    paths = resolve_source_paths(_event(), {"path_glob": "*.md"})
    # Order: sorted by Path.glob's traversal — implementation sorts.
    assert sorted(p.name for p in paths) == ["a.md", "b.md"]


# --- validate_config (schema-driven) ---------------------------------


def test_validate_config_accepts_full_valid_config():
    validate_config(_VALID_TS_CONFIG, schema=_TS_SCHEMA)


def test_validate_config_accepts_minimal_required_only():
    cfg = {"after_tool": "Read", "within_next_n_calls": 3}
    validate_config(cfg, schema=_TS_SCHEMA)


def test_validate_config_rejects_unknown_key():
    cfg = {"after_tool": "Read", "within_next_n_calls": 3, "bogus": True}
    with pytest.raises(ConfigError) as exc:
        validate_config(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "bogus"
    assert "unknown" in (exc.value.reason or "").lower()


def test_validate_config_rejects_missing_required_key():
    cfg = {"within_next_n_calls": 3}
    with pytest.raises(ConfigError) as exc:
        validate_config(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "after_tool"
    assert exc.value.predicate_type == "tool-sequence"
    assert "missing" in (exc.value.reason or "").lower()


def test_validate_config_rejects_unrecognised_tool_string():
    cfg = {"after_tool": "NotATool", "within_next_n_calls": 3}
    with pytest.raises(ConfigError) as exc:
        validate_config(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "after_tool"


def test_validate_config_rejects_non_mapping_match_block():
    cfg = {
        "after_tool": "Read",
        "within_next_n_calls": 3,
        "after_arg_match": "not-a-mapping",
    }
    with pytest.raises(ConfigError) as exc:
        validate_config(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "after_arg_match"


def test_validate_config_rejects_malformed_regex():
    cfg = {
        "after_tool": "Read",
        "within_next_n_calls": 3,
        "after_arg_match": {"path_regex": "["},
    }
    with pytest.raises(ConfigError) as exc:
        validate_config(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "after_arg_match.path_regex"


def test_validate_config_skips_absent_optional_keys():
    cfg = {"after_tool": "Read", "within_next_n_calls": 3}
    validate_config(cfg, schema=_TS_SCHEMA)  # must not raise


# --- reguard (defensive backstop) -----------------------------------


def test_reguard_raises_on_missing_required_with_caller_bypass_hint():
    """reguard mirrors validate_config but appends the bypass hint per ADR-CC-006."""
    cfg = {"within_next_n_calls": 3}
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "after_tool"
    assert "validate_config not called" in (exc.value.reason or "")


def test_reguard_raises_on_malformed_optional_match_block():
    cfg = {
        "after_tool": "Read",
        "within_next_n_calls": 3,
        "after_arg_match": "not-a-mapping",
    }
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "after_arg_match"


def test_reguard_silent_on_clean_config():
    reguard(_VALID_TS_CONFIG, schema=_TS_SCHEMA)


def test_reguard_rejects_unknown_key_with_bypass_hint():
    """P4-C01e session-presence migration surfaced this as a parallel-site
    gap on the original reguard implementation. A bypassed validate_config
    with a typo'd optional key (e.g. `after_arg_matcher` instead of
    `after_arg_match`) silently widened the filter — exact silent-allow
    failure mode. reguard now mirrors validate_config's unknown-key
    rejection."""
    cfg = {"after_tool": "Read", "within_next_n_calls": 3, "bogus_typo": True}
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == "bogus_typo"
    assert "unknown" in (exc.value.reason or "").lower()
    assert "validate_config not called" in (exc.value.reason or "")


# --- Symmetry-by-construction (ADR-CC-006 + ADR-RT-015) -------------


def _violate_axis(axis: Axis) -> dict:
    """Build a tool-sequence config that violates exactly the named axis.

    Required axes: omit the key.
    `tool` axes: set the field to an unrecognised string.
    `match-block` axes: set the field to a non-mapping.
    `regex` axes: set the sub-key to an unparseable pattern.
    `non-empty-string` axes: set the field to "" (P4-C01e-prep extension).
    `int-positive` axes: set the field to True (bool subclass — the
        canonical silent-coerces-to-1 violator; P4-C01e-prep backfill).
    `prefix` axes: set the field to a string lacking the required prefix.
    """
    base: dict = {"after_tool": "Read", "within_next_n_calls": 3}
    if axis.constraint_kind == "required":
        base.pop(axis.field_name, None)
        return base
    if axis.constraint_kind == "tool":
        base[axis.field_name] = "NotARealTool"
        return base
    if axis.constraint_kind == "match-block":
        base[axis.field_name] = "not-a-mapping"
        return base
    if axis.constraint_kind == "regex":
        base[axis.field_name] = {axis.sub_key: "["}
        return base
    if axis.constraint_kind == "non-empty-string":
        # NOTE: currently unreachable from `_TS_SCHEMA`-driven parametrise
        # (tool_sequence has no non-empty-string axis). Targeted coverage
        # lives in `test_reguard_rejects_empty_string_axis_*`. The branch
        # is here so a future schema extending _TS_SCHEMA with this kind
        # can rely on the helper without changes.
        base[axis.field_name] = ""
        return base
    if axis.constraint_kind == "int-positive":
        base[axis.field_name] = True
        return base
    if axis.constraint_kind == "prefix":
        # NOTE: unreachable from `_TS_SCHEMA` parametrise today (see above).
        base[axis.field_name] = "no-prefix-here"
        return base
    raise AssertionError(f"unhandled constraint_kind: {axis.constraint_kind}")


@pytest.mark.parametrize("axis", list(_TS_SCHEMA.axes))
def test_each_axis_raises_in_validate_config(axis: Axis):
    cfg = _violate_axis(axis)
    with pytest.raises(ConfigError) as exc:
        validate_config(cfg, schema=_TS_SCHEMA)
    # The raised field_name names either the axis field or `<field>.<sub_key>`
    # for sub-keyed axes.
    expected_field = (
        f"{axis.field_name}.{axis.sub_key}"
        if axis.constraint_kind == "regex"
        else axis.field_name  # parallel-site fix-propagation per P4-C01e-prep
    )
    assert exc.value.field_name == expected_field
    assert exc.value.predicate_type == "tool-sequence"


@pytest.mark.parametrize(
    "axis", [a for a in _TS_SCHEMA.axes if a.constraint_kind == "required"]
)
def test_each_required_axis_raises_in_reguard(axis: Axis):
    cfg = _violate_axis(axis)
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_TS_SCHEMA)
    assert exc.value.field_name == axis.field_name
    assert "validate_config not called" in (exc.value.reason or "")


# --- P4-C01e-prep: new single-axis constraint kinds -----------------


def test_validate_non_empty_string_accepts_non_empty():
    validate_non_empty_string("ok", field_name="f", predicate_type="t")


@pytest.mark.parametrize("bad", ["", 7, None, [], {}])
def test_validate_non_empty_string_rejects(bad):
    with pytest.raises(ConfigError) as exc:
        validate_non_empty_string(bad, field_name="f", predicate_type="t")
    assert exc.value.field_name == "f"


def test_validate_int_positive_accepts():
    validate_int_positive(1, field_name="f", predicate_type="t")
    validate_int_positive(42, field_name="f", predicate_type="t")


@pytest.mark.parametrize("bad", [True, False, 0, -1, "5", 1.5, None])
def test_validate_int_positive_rejects(bad):
    with pytest.raises(ConfigError) as exc:
        validate_int_positive(bad, field_name="f", predicate_type="t")
    assert exc.value.field_name == "f"


def test_validate_prefix_accepts():
    validate_prefix(".md", field_name="f", prefix=".", predicate_type="t")
    validate_prefix("/abs/path", field_name="f", prefix="/", predicate_type="t")


@pytest.mark.parametrize("bad", ["md", "x.md", 7, None])
def test_validate_prefix_rejects(bad):
    with pytest.raises(ConfigError) as exc:
        validate_prefix(bad, field_name="f", prefix=".", predicate_type="t")
    assert exc.value.field_name == "f"


# --- Schema entrypoints exercise the new single-axis kinds -----------


_EXT_SCHEMA = PredicateSchema(
    predicate_type="ext-test",
    required_keys=frozenset({"name", "suffix", "window"}),
    optional_keys=frozenset(),
    axes=(
        Axis("name", "required", None),
        Axis("name", "non-empty-string", None),
        Axis("suffix", "required", None),
        Axis("suffix", "non-empty-string", None),
        Axis("suffix", "prefix", None, prefix="."),
        Axis("window", "required", None),
        Axis("window", "int-positive", None),
    ),
)


def test_validate_config_accepts_extended_schema():
    validate_config({"name": "x", "suffix": ".md", "window": 5}, schema=_EXT_SCHEMA)


def test_validate_config_rejects_empty_string_axis():
    with pytest.raises(ConfigError) as exc:
        validate_config({"name": "", "suffix": ".md", "window": 5}, schema=_EXT_SCHEMA)
    assert exc.value.field_name == "name"
    assert "non-empty" in (exc.value.reason or "")


def test_validate_config_rejects_bad_prefix():
    with pytest.raises(ConfigError) as exc:
        validate_config({"name": "x", "suffix": "md", "window": 5}, schema=_EXT_SCHEMA)
    assert exc.value.field_name == "suffix"
    assert "start with" in (exc.value.reason or "")


@pytest.mark.parametrize("bad_window", [True, 0, -1, "5"])
def test_validate_config_rejects_bad_int_positive(bad_window):
    with pytest.raises(ConfigError) as exc:
        validate_config(
            {"name": "x", "suffix": ".md", "window": bad_window},
            schema=_EXT_SCHEMA,
        )
    assert exc.value.field_name == "window"


def test_reguard_rejects_bool_int_positive_with_bypass_hint():
    """Confirms int-positive axis is symmetric in reguard (validate_config bypass)."""
    cfg = {"name": "x", "suffix": ".md", "window": True}
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_EXT_SCHEMA)
    assert exc.value.field_name == "window"
    assert "validate_config not called" in (exc.value.reason or "")


# Pass-1 I-1: reguard symmetry must cover non-empty-string and prefix too.
# Single-kind targeted tests because _EXT_SCHEMA is the only declaration
# using these kinds at schema-mechanism level (until P4-C01e fan-out lands
# them on paired_file etc.).


def test_reguard_rejects_empty_string_axis_with_bypass_hint():
    cfg = {"name": "", "suffix": ".md", "window": 3}
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_EXT_SCHEMA)
    assert exc.value.field_name == "name"
    assert "non-empty" in (exc.value.reason or "")
    assert "validate_config not called" in (exc.value.reason or "")


def test_reguard_rejects_bad_prefix_axis_with_bypass_hint():
    cfg = {"name": "x", "suffix": "md", "window": 3}
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_EXT_SCHEMA)
    assert exc.value.field_name == "suffix"
    assert "start with" in (exc.value.reason or "")
    assert "validate_config not called" in (exc.value.reason or "")


# --- CrossAxis (must-differ, xor-one-of) ----------------------------


_MD_SCHEMA = PredicateSchema(
    predicate_type="must-differ-test",
    required_keys=frozenset({"a", "b"}),
    optional_keys=frozenset(),
    axes=(
        Axis("a", "required", None),
        Axis("b", "required", None),
    ),
    cross_axes=(CrossAxis(field_names=("a", "b"), kind="must-differ", id="a vs b"),),
)


def test_must_differ_accepts_distinct_values():
    validate_config({"a": "x", "b": "y"}, schema=_MD_SCHEMA)


def test_must_differ_rejects_equal_values():
    with pytest.raises(ConfigError) as exc:
        validate_config({"a": "x", "b": "x"}, schema=_MD_SCHEMA)
    assert exc.value.field_name == "a vs b"
    assert "must differ" in (exc.value.reason or "")


def test_must_differ_reguard_with_bypass_hint():
    cfg = {"a": "x", "b": "x"}
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_MD_SCHEMA)
    assert "validate_config not called" in (exc.value.reason or "")
    # I-2 (Pass 1): the reguard-raised error must surface the CrossAxis
    # `id` as field_name. A regression that re-raised with the wrong
    # field_name would otherwise pass this test silently.
    assert exc.value.field_name == "a vs b"


_XOR_SCHEMA = PredicateSchema(
    predicate_type="xor-test",
    required_keys=frozenset(),
    optional_keys=frozenset({"p", "q", "r"}),
    axes=(),
    cross_axes=(CrossAxis(field_names=("p", "q", "r"), kind="xor-one-of", id="p|q|r"),),
)


def test_xor_one_of_accepts_exactly_one():
    validate_config({"p": 1}, schema=_XOR_SCHEMA)
    validate_config({"q": 1}, schema=_XOR_SCHEMA)
    validate_config({"r": 1}, schema=_XOR_SCHEMA)


def test_xor_one_of_rejects_zero():
    with pytest.raises(ConfigError) as exc:
        validate_config({}, schema=_XOR_SCHEMA)
    assert exc.value.field_name == "p|q|r"


def test_xor_one_of_rejects_two():
    with pytest.raises(ConfigError) as exc:
        validate_config({"p": 1, "q": 2}, schema=_XOR_SCHEMA)
    assert exc.value.field_name == "p|q|r"


def test_xor_one_of_reguard_with_bypass_hint():
    with pytest.raises(ConfigError) as exc:
        reguard({"p": 1, "q": 2}, schema=_XOR_SCHEMA)
    assert "validate_config not called" in (exc.value.reason or "")
    # I-2 (Pass 1): field_name correctness check on reguard path.
    assert exc.value.field_name == "p|q|r"


# --- at-most-one-of cross-axis (P42-C02, ADR-PG-004 deprecation guard) ---
#
# Distinct from xor-one-of: zero-present is LEGAL (the guarded pair is an
# optional canonical/deprecated alias). Only two-or-more raises.

_AMO_SCHEMA = PredicateSchema(
    predicate_type="amo-test",
    required_keys=frozenset(),
    optional_keys=frozenset({"canon", "deprecated"}),
    axes=(),
    cross_axes=(
        CrossAxis(
            field_names=("canon", "deprecated"),
            kind="at-most-one-of",
            id="canon vs deprecated",
        ),
    ),
)


def test_at_most_one_of_accepts_zero():
    # The whole reason this is not xor-one-of: absence is legal.
    validate_config({}, schema=_AMO_SCHEMA)


def test_at_most_one_of_accepts_exactly_one():
    validate_config({"canon": 1}, schema=_AMO_SCHEMA)
    validate_config({"deprecated": 1}, schema=_AMO_SCHEMA)


def test_at_most_one_of_rejects_two():
    with pytest.raises(ConfigError) as exc:
        validate_config({"canon": 1, "deprecated": 2}, schema=_AMO_SCHEMA)
    assert exc.value.field_name == "canon vs deprecated"
    assert "at most one" in (exc.value.reason or "")


def test_at_most_one_of_reguard_with_bypass_hint():
    with pytest.raises(ConfigError) as exc:
        reguard({"canon": 1, "deprecated": 2}, schema=_AMO_SCHEMA)
    assert exc.value.field_name == "canon vs deprecated"
    assert "validate_config not called" in (exc.value.reason or "")


# --- canonicalise_config (deprecation-alias normalisation) ----------


def test_canonicalise_config_renames_deprecated_key():
    out, renamed = _shared.canonicalise_config({"a": 1, "old": "v"}, {"old": "new"})
    assert out == {"a": 1, "new": "v"}
    assert renamed == ["old"]


def test_canonicalise_config_noop_when_no_deprecated_key():
    out, renamed = _shared.canonicalise_config({"a": 1}, {"old": "new"})
    assert out == {"a": 1}
    assert renamed == []


def test_canonicalise_config_does_not_mutate_input():
    original = {"old": "v"}
    out, _ = _shared.canonicalise_config(original, {"old": "new"})
    assert original == {"old": "v"}, "input mapping must not be mutated"
    assert out == {"new": "v"}


def test_canonicalise_config_both_present_keeps_canonical_drops_deprecated():
    # Defensive: validate_config's at-most-one-of guard makes this
    # unreachable in production, but if a caller bypasses it the canonical
    # value is preserved and the deprecated key dropped — never a silent merge.
    out, renamed = _shared.canonicalise_config(
        {"new": "keep", "old": "discard"}, {"old": "new"}
    )
    assert out == {"new": "keep"}
    assert renamed == ["old"]


# --- reject_deprecated_keys (fail-closed deprecated-key-at-evaluate) -----


def test_reject_deprecated_keys_raises_on_deprecated_present():
    with pytest.raises(ConfigError) as exc:
        _shared.reject_deprecated_keys({"old": "v"}, {"old": "new"}, predicate_type="t")
    assert exc.value.field_name == "old"
    assert exc.value.predicate_type == "t"
    assert "new" in (exc.value.reason or ""), "must name the canonical replacement"


def test_reject_deprecated_keys_noop_on_canonical_only():
    # No raise when only the canonical key (or unrelated keys) is present.
    _shared.reject_deprecated_keys(
        {"new": "v", "other": 1}, {"old": "new"}, predicate_type="t"
    )


def test_reject_deprecated_keys_noop_on_empty_deprecated_map():
    _shared.reject_deprecated_keys({"old": "v"}, {}, predicate_type="t")


# --- Backwards-compat with original tool_sequence schema ------------


def test_axis_prefix_field_defaults_to_none():
    """tool_sequence + session_presence schemas declared Axis with 3 args
    before the prefix field was added. The default value preserves
    backwards-compatibility."""
    a = Axis("f", "required", None)
    assert a.prefix is None


def test_schema_cross_axes_field_defaults_to_empty():
    """Existing schemas declared PredicateSchema with 4 fields before
    cross_axes was added. The default value preserves backwards-compat."""
    s = PredicateSchema(
        predicate_type="t",
        required_keys=frozenset(),
        optional_keys=frozenset(),
        axes=(),
    )
    assert s.cross_axes == ()


# P4-C01d Pass-1 review I-2: reguard symmetry must hold for the
# non-required axes (tool / match-block / regex / int-positive). Without
# this parametrise, a regression that silently removed `_dispatch_axis`
# from `reguard` would not be caught by the required-key tests alone.
@pytest.mark.parametrize(
    "axis", [a for a in _TS_SCHEMA.axes if a.constraint_kind != "required"]
)
def test_each_non_required_axis_raises_in_reguard(axis: Axis):
    cfg = _violate_axis(axis)
    with pytest.raises(ConfigError) as exc:
        reguard(cfg, schema=_TS_SCHEMA)
    expected_field = (
        f"{axis.field_name}.{axis.sub_key}"
        if axis.constraint_kind == "regex"
        else axis.field_name
    )
    assert exc.value.field_name == expected_field, (
        f"axis {axis} reguard raised field_name={exc.value.field_name!r}, "
        f"expected {expected_field!r}"
    )
    assert exc.value.predicate_type == "tool-sequence"


# --- P42-C01: arg-match matcher + typed descriptor (ADR-PG-002/003) ---
#
# `arg_match` is the single relative-tolerant, segment-anchored payload-
# path matcher lifted from triage_bypass._path_matches_denylist. Both
# paired-file and triage-bypass route through it. `arg_match_descriptor`
# parses a scalar/list/absent config value into the typed MatchDescriptor.


class TestArgMatch:
    """Relative-tolerant, segment-anchored arg-match (ADR-PG-003)."""

    def test_direct_match(self):
        assert _shared.arg_match("specs/x.md", ("specs/*.md",)) is True

    def test_segment_anchored_retry_matches_absolute_path(self):
        # The P4-C06b dead case: a relative pattern matches an absolute
        # path via the `**/`-prefixed retry.
        assert _shared.arg_match("/a/b/specs/x.md", ("specs/*.md",)) is True

    def test_segment_anchoring_rejects_lookalike_dir(self):
        # `/a/my-specs/x.md` has no `/specs/` boundary substring.
        assert _shared.arg_match("/a/my-specs/x.md", ("specs/*.md",)) is False

    def test_empty_path_is_false_fail_closed(self):
        # SECURITY INVARIANT (path-glob-semantics §7): empty candidate
        # path returns False so triage-bypass treats a file_path-less
        # write as NOT denylist-excluded (the finding scan still runs).
        assert _shared.arg_match("", ("specs/*.md",)) is False

    def test_empty_patterns_is_false(self):
        assert _shared.arg_match("/a/b/specs/x.md", ()) is False

    def test_any_of_multiple_patterns_matches(self):
        patterns = ("build/prompts/**", "specs/**")
        assert _shared.arg_match("/u/p/specs/x.md", patterns) is True

    def test_accepts_list_and_tuple(self):
        assert _shared.arg_match("/a/specs/x.md", ["specs/*.md"]) is True
        assert _shared.arg_match("/a/specs/x.md", ("specs/*.md",)) is True

    def test_case_sensitive_on_all_platforms(self):
        # fnmatchcase, not fnmatch — `.MD` must not match `*.md`.
        assert _shared.arg_match("/a/specs/X.MD", ("specs/*.md",)) is False


class TestArgMatchRealisticFixtures:
    """TDD-3 realistic-fixture variant (security-validation domain).

    `arg_match` is a path recogniser; the engineer's happy-path mental
    model misses escape characters, length edges, percent-encoding, and
    Unicode-normalised path components (Bach & Bolton, RST).
    """

    def test_escape_and_glob_metachars_in_path(self):
        # A literal `[` in the path is a char-class opener in the PATTERN
        # but a plain char in the candidate — must not crash and must not
        # spuriously match a different pattern.
        assert _shared.arg_match("/a/sp[ec]s/x.md", ("specs/*.md",)) is False

    def test_zero_length_and_very_long_path(self):
        assert _shared.arg_match("", ("*.md",)) is False
        long_path = "/" + "a/" * 4000 + "specs/x.md"
        assert _shared.arg_match(long_path, ("specs/*.md",)) is True

    def test_percent_encoded_segment(self):
        # `%20` is opaque to fnmatch — treated as literal chars.
        assert _shared.arg_match("/a/specs/my%20file.md", ("specs/*.md",)) is True

    def test_unicode_path_components(self):
        assert _shared.arg_match("/プロジェクト/specs/設計.md", ("specs/*.md",)) is True


class TestArgMatchDescriptor:
    """Parse a config value into the typed arg-match MatchDescriptor."""

    def test_scalar_wraps_to_one_tuple(self):
        d = _shared.arg_match_descriptor("specs/*.md")
        assert d.mode == "arg-match"
        assert d.patterns == ("specs/*.md",)
        assert d.anchor is None

    def test_list_becomes_tuple(self):
        d = _shared.arg_match_descriptor(["a/**", "b/**"])
        assert d.mode == "arg-match"
        assert d.patterns == ("a/**", "b/**")

    def test_none_becomes_empty_patterns(self):
        d = _shared.arg_match_descriptor(None)
        assert d.mode == "arg-match"
        assert d.patterns == ()

    def test_empty_list_becomes_empty_patterns(self):
        d = _shared.arg_match_descriptor([])
        assert d.patterns == ()

    def test_descriptor_is_frozen(self):
        d = _shared.arg_match_descriptor("specs/*.md")
        with pytest.raises(AttributeError):
            d.patterns = ("other",)  # type: ignore[misc]

    def test_descriptor_feeds_matcher(self):
        d = _shared.arg_match_descriptor("specs/*.md")
        assert _shared.arg_match("/a/b/specs/x.md", d.patterns) is True


# --- fs-glob resolver + descriptor (P42-C03, path-glob-semantics ADR-PG-002) ----
# C03 gives the `fs-glob` mode one authoritative implementation in `_shared`,
# mirroring what C01 did for `arg-match`. The three fs-glob predicates
# (content-shape, citation-extraction, artefact-existence) route their
# `path_glob` resolution through `_shared.fs_glob` via a typed descriptor.
# Byte-for-byte regression against the pre-refactor inline logic is the
# binding contract (these predicates were always correct — §8).


class TestSplitFsGlobAnchor:
    """`_shared._split_fs_glob_anchor` — lifted verbatim from the proven
    `artefact_existence._split_glob`. Longest metachar-free prefix → anchor;
    `Path('.')` when the prefix is empty; whole pattern as a literal anchor
    with empty remainder when no metacharacter is present."""

    def test_splits_relative_glob(self):
        assert _shared._split_fs_glob_anchor("specs/*.md") == (Path("specs"), "*.md")

    def test_empty_anchor_when_leading_segment_has_metachar(self):
        assert _shared._split_fs_glob_anchor("*/specs/*.md") == (
            Path("."),
            "*/specs/*.md",
        )

    def test_tilde_anchor_preserved_unexpanded(self):
        # The split itself does NOT expanduser — that is the resolver/parser's
        # job (so the split stays a pure string operation).
        assert _shared._split_fs_glob_anchor("~/*.md") == (Path("~"), "*.md")

    def test_no_metachar_is_literal_anchor_with_empty_remainder(self):
        assert _shared._split_fs_glob_anchor("foo/bar") == (Path("foo/bar"), "")

    def test_charclass_metachar_splits(self):
        assert _shared._split_fs_glob_anchor("docs/[ab]*.md") == (
            Path("docs"),
            "[ab]*.md",
        )


class TestFsGlobDescriptor:
    """`_shared.fs_glob_descriptor` — parse a `path_glob` value into a typed
    `MatchDescriptor` (Alexis King — parse, don't validate). Two cardinalities:
    cwd-anchored (anchor None) and expanduser-anchored (artefact-existence)."""

    def test_cwd_descriptor_anchor_is_none_and_pattern_is_full_glob(self):
        d = _shared.fs_glob_descriptor("specs/*.md")
        assert d.mode == "fs-glob"
        assert d.patterns == ("specs/*.md",)
        assert d.anchor is None

    def test_expanduser_descriptor_splits_and_expands_anchor(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        d = _shared.fs_glob_descriptor("~/*.md", expanduser_anchor=True)
        assert d.mode == "fs-glob"
        assert d.patterns == ("*.md",)
        assert d.anchor == tmp_path  # ~ expanded

    def test_expanduser_descriptor_absolute_anchor(self):
        d = _shared.fs_glob_descriptor("/abs/dir/*.md", expanduser_anchor=True)
        assert d.patterns == ("*.md",)
        assert d.anchor == Path("/abs/dir")

    def test_expanduser_descriptor_empty_anchor_is_dot(self):
        d = _shared.fs_glob_descriptor("*/x.md", expanduser_anchor=True)
        assert d.anchor == Path(".")
        assert d.patterns == ("*/x.md",)

    def test_expanduser_metachar_free_glob_raises_informative_error(self):
        # Review I-2 (P42-C03): a metachar-free glob splits to an empty
        # remainder; rather than letting `Path.glob("")` raise an opaque stdlib
        # ValueError, the parser rejects it at the boundary with a message
        # naming the metacharacters and the literal-path alternative (Alexis
        # King — illegal descriptor unconstructable; ASR-1 fail-loud).
        # Unreachable from production (the fs-glob predicates' validate_config
        # require a metachar) — this guards direct callers of the public helper.
        with pytest.raises(ValueError, match="no glob metacharacter"):
            _shared.fs_glob_descriptor("foo/bar", expanduser_anchor=True)

    def test_cwd_metachar_free_glob_raises_informative_error(self):
        # Review I-6 (R30): symmetric with the expanduser branch above. A
        # metachar-free or empty cwd glob resolves to a literal/empty pattern;
        # `Path.cwd().glob("")` raises an opaque stdlib ValueError. The cwd
        # branch now rejects it at the parse boundary too (Alexis King; ASR-1).
        with pytest.raises(ValueError, match="no glob metacharacter"):
            _shared.fs_glob_descriptor("foo/bar")
        with pytest.raises(ValueError, match="no glob metacharacter"):
            _shared.fs_glob_descriptor("")


class TestFsGlobResolver:
    """`_shared.fs_glob` — the authoritative fs-glob resolver. Output is a
    sorted list of existing matched Paths (§5). anchor None → cwd-anchored
    (absolute, no expanduser); anchor given → that anchor (already
    expanduser-resolved by the parser)."""

    def test_cwd_anchor_returns_sorted_absolute_paths(self, tmp_path, monkeypatch):
        (tmp_path / "b.md").write_text("b")
        (tmp_path / "a.md").write_text("a")
        monkeypatch.chdir(tmp_path)
        result = _shared.fs_glob(_shared.fs_glob_descriptor("*.md"))
        assert result == sorted(result)  # sorted
        assert all(p.is_absolute() for p in result)  # cwd is absolute
        assert [p.name for p in result] == ["a.md", "b.md"]

    def test_cwd_anchor_no_match_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert _shared.fs_glob(_shared.fs_glob_descriptor("*.md")) == []

    def test_cwd_anchor_does_not_expanduser(self, tmp_path, monkeypatch):
        # content-shape / citation-extraction behaviour: `~` is NOT expanded
        # in cwd mode (Path.cwd().glob takes `~` literally).
        monkeypatch.chdir(tmp_path)
        tilde_dir = tmp_path / "~"
        tilde_dir.mkdir()
        (tilde_dir / "z.md").write_text("z")
        result = _shared.fs_glob(_shared.fs_glob_descriptor("~/*.md"))
        # Matches the literal `~` directory under cwd, NOT $HOME.
        assert [p.name for p in result] == ["z.md"]

    def test_expanduser_anchor_resolves_tilde(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        (tmp_path / "a.md").write_text("a")
        result = _shared.fs_glob(
            _shared.fs_glob_descriptor("~/*.md", expanduser_anchor=True)
        )
        assert [str(p) for p in result] == [str(tmp_path / "a.md")]

    def test_realistic_charclass_glob(self, tmp_path, monkeypatch):
        # TDD-3 realistic-fixture (parsing): charclass `[ab]*.md` selects a
        # subset; `c.md` is excluded.
        for name in ("a1.md", "b2.md", "c3.md"):
            (tmp_path / name).write_text(name)
        monkeypatch.chdir(tmp_path)
        result = _shared.fs_glob(_shared.fs_glob_descriptor("[ab]*.md"))
        assert [p.name for p in result] == ["a1.md", "b2.md"]

    def test_realistic_nested_anchor_glob(self, tmp_path, monkeypatch):
        # TDD-3: anchored relative glob `sub/*.md` resolves the subtree.
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "x.md").write_text("x")
        monkeypatch.chdir(tmp_path)
        result = _shared.fs_glob(_shared.fs_glob_descriptor("sub/*.md"))
        assert [p.name for p in result] == ["x.md"]
        assert all(p.is_absolute() for p in result)


class TestFsGlobByteForByteRegression:
    """The deletion gate (impl-guide P42-C03): the consolidated resolver must
    produce results identical to the pre-refactor inline logic.
    cwd callers: `sorted(Path.cwd().glob(g))`.
    anchor callers: legacy `_split` + `anchor.expanduser().glob(remainder)`."""

    def test_cwd_equivalence_to_legacy_cwd_glob(self, tmp_path, monkeypatch):
        for name in ("a.md", "b.md", "c.txt"):
            (tmp_path / name).write_text(name)
        sub = tmp_path / "specs"
        sub.mkdir()
        (sub / "d.md").write_text("d")
        monkeypatch.chdir(tmp_path)
        for g in ("*.md", "specs/*.md", "*/[!f]*.md", "*.txt"):
            legacy = sorted(Path.cwd().glob(g))
            new = _shared.fs_glob(_shared.fs_glob_descriptor(g))
            assert new == legacy, f"cwd glob {g!r}: {new} != {legacy}"

    def test_anchor_equivalence_to_legacy_split_expanduser_glob(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        (tmp_path / "a.md").write_text("a")
        (tmp_path / "b.md").write_text("b")
        sub = tmp_path / "specs"
        sub.mkdir()
        (sub / "c.md").write_text("c")

        def _legacy(glob_str):
            # Pre-refactor artefact_existence anchor-split logic, with a final
            # sort applied to match the resolver's §5 output contract (the
            # resolver sorts; the predicate's previously-unsorted `matches`
            # order is exercised separately in test_artefact_existence.py).
            parts = glob_str.replace("\\", "/").split("/")
            anchor = Path(glob_str)
            remainder = ""
            for i, part in enumerate(parts):
                if any(ch in "*?[" for ch in part):
                    anchor_str = "/".join(parts[:i])
                    remainder = "/".join(parts[i:])
                    anchor = Path(anchor_str) if anchor_str else Path(".")
                    break
            anchor = anchor.expanduser()
            return sorted(str(p) for p in anchor.glob(remainder))

        for g in ("~/*.md", str(tmp_path / "*.md"), str(tmp_path / "specs" / "*.md")):
            legacy = _legacy(g)
            new = sorted(
                str(p)
                for p in _shared.fs_glob(
                    _shared.fs_glob_descriptor(g, expanduser_anchor=True)
                )
            )
            assert new == legacy, f"anchor glob {g!r}: {new} != {legacy}"
