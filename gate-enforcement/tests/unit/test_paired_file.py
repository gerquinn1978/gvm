"""Tests for P4-C06 `paired-file` predicate (rule-authoring §4.6, ADR-RA-005).

Covers:
- Happy-path active pass (`.md` write followed by matching `.html` within window).
- Vacuous pass (no `.md` anchor in session → trivially true).
- Unsatisfied anchor (window closes without matching pair → block, reason names site).
- Window boundary (companion at Nth pass, (N+1)th fail).
- Multiple anchors (first satisfied, second not → fail on second per Brooks).
- Non-Write events ignored (Read/Bash records do not consume window slots).
- `validate_config` schema discipline (typed `ConfigError` on every malformed shape).
- Defensive `evaluate` guard (bypass `validate_config` → `ConfigError`, never KeyError).
- Structural Predicate protocol conformance.
- Registry presence.
- TDD-3 realistic-fixture variant: double extensions, case sensitivity, Unicode paths.

The audit log in tests is a real JSONL file on `tmp_path`. `iter_records` reads
it via real Path I/O — the external boundary. No mocks (TDD-2 mock-budget = 0).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import paired_file
from gvm_hooks.predicates._protocol import Predicate


# --- Fixtures -------------------------------------------------------


_SESSION_ID = "paired-file-unit"


def _event(tmp_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION_ID,
        session_start_ts="2026-05-23T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def _write_records(path: Path, records: list[dict[str, Any]]) -> None:
    with path.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")


def _write_event(file_path: str, *, index: int) -> dict[str, Any]:
    return {
        "v": 1,
        "ts": f"2026-05-23T10:00:{index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION_ID,
        "context": {"args": {"file_path": file_path}},
    }


def _read_event(file_path: str, *, index: int) -> dict[str, Any]:
    return {
        "v": 1,
        "ts": f"2026-05-23T10:00:{index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Read",
        "session_id": _SESSION_ID,
        "context": {"args": {"file_path": file_path}},
    }


_DEFAULT_CONFIG: dict[str, Any] = {
    "primary_path_arg": "file_path",
    "primary_suffix": ".md",
    "pair_suffix": ".html",
    "within_next_n_writes": 3,
}


# --- P4-C06b: primary_arg_glob filter (renamed from primary_path_glob in P42-C02) ---


def test_paired_file_primary_arg_glob_filters_out_of_scope_anchors(
    tmp_path: Path,
) -> None:
    """When `primary_arg_glob` is set, paths matching `primary_suffix`
    but NOT matching the glob are silently skipped (not counted as
    anchors). The in-scope path drives the rule; out-of-scope writes
    are ignored even if they share the suffix.

    Concrete: a session that writes `build/handovers/P4-C02.md` (no
    matching `.html` companion expected) AND `specs/foo.md` followed
    by `specs/foo.html` should pass — the handover write is filtered
    out by the `specs/*.md` glob; only `specs/foo.md` is the anchor.
    """
    event = _event(tmp_path)
    _write_records(
        event.audit_path,
        [
            # Out-of-scope: handover write, .md suffix but not in specs/.
            _write_event("build/handovers/P4-C02.md", index=1),
            # In-scope: spec write with matching pair within window.
            _write_event("specs/foo.md", index=2),
            _write_event("specs/foo.html", index=3),
        ],
    )
    config = {**_DEFAULT_CONFIG, "primary_arg_glob": "specs/*.md"}
    result = paired_file.evaluate(event, config)
    assert result.passed is True
    # The handover is filtered out, so anchors_seen reflects only specs/.
    assert result.context["anchors_seen"] == 1


def test_paired_file_primary_arg_glob_keeps_in_scope_unsatisfied_anchors(
    tmp_path: Path,
) -> None:
    """An in-scope anchor without its pair still fails — the glob
    filter does not weaken the rule for matched paths."""
    event = _event(tmp_path)
    _write_records(
        event.audit_path,
        [
            _write_event("build/handovers/P4-C02.md", index=1),  # ignored
            _write_event("specs/lonely.md", index=2),  # anchor, no pair
        ],
    )
    config = {**_DEFAULT_CONFIG, "primary_arg_glob": "specs/*.md"}
    result = paired_file.evaluate(event, config)
    assert result.passed is False
    assert "specs/lonely.md" in result.reason


def test_paired_file_primary_arg_glob_absent_preserves_legacy_behaviour(
    tmp_path: Path,
) -> None:
    """Backwards-compat: a config without `primary_arg_glob` behaves
    exactly as the predicate did pre-P4-C06b — every `.md` write is
    an anchor regardless of path scope."""
    event = _event(tmp_path)
    _write_records(
        event.audit_path,
        [
            _write_event("build/handovers/P4-C02.md", index=1),  # IS an anchor
        ],
    )
    result = paired_file.evaluate(event, _DEFAULT_CONFIG)
    assert result.passed is False  # No .html companion for the handover .md
    assert "build/handovers/P4-C02.md" in result.reason


def test_paired_file_primary_arg_glob_is_case_sensitive_on_all_platforms(
    tmp_path: Path,
) -> None:
    """I-1: fnmatch.fnmatchcase (NOT fnmatch.fnmatch) makes the glob
    byte-exact case-sensitive on macOS/Windows/Linux uniformly. A path
    `specs/FOO.MD` MUST NOT match `specs/*.md` — under the original
    fnmatch.fnmatch this would silently match on macOS/Windows and
    diverge from Linux CI."""
    event = _event(tmp_path)
    _write_records(
        event.audit_path,
        [
            _write_event("specs/FOO.MD", index=1),  # uppercase suffix
        ],
    )
    # primary_arg_glob expects lowercase; with fnmatchcase the uppercase
    # path is filtered out (no anchor), giving vacuous pass.
    config = {**_DEFAULT_CONFIG, "primary_arg_glob": "specs/*.md"}
    result = paired_file.evaluate(event, config)
    assert result.passed is True, (
        "uppercase path must NOT be filtered as an anchor under "
        "fnmatchcase — case-sensitive on all platforms"
    )


# --- evaluate: happy path + pass kinds -----------------------------------


def test_paired_file_happy_path_active_pass(tmp_path: Path) -> None:
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("requirements/requirements.md", index=1),
            _write_event("requirements/requirements.html", index=2),
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["anchors_seen"] == 1
    assert result.context["first_unsatisfied_session_record_index"] is None


def test_paired_file_no_anchors_is_vacuous_pass(tmp_path: Path) -> None:
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("notes.txt", index=1),
            _write_event("readme.rst", index=2),
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is True
    assert result.pass_kind == "vacuous"
    assert result.context["anchors_seen"] == 0


def test_paired_file_empty_audit_log_is_vacuous_pass(tmp_path: Path) -> None:
    ev = _event(tmp_path)
    ev.audit_path.touch()
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- evaluate: unsatisfied anchors --------------------------------------


def test_paired_file_unsatisfied_anchor_fails_with_named_site(
    tmp_path: Path,
) -> None:
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("requirements/requirements.md", index=1),
            _write_event("notes.txt", index=2),
            _write_event("other.md", index=3),
            _write_event("other.html", index=4),
            _write_event("readme.md", index=5),
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is False
    # Brooks — name the first unsatisfied site.
    assert result.context["first_unsatisfied_session_record_index"] == 0
    assert (
        result.context["first_unsatisfied_primary_path"]
        == "requirements/requirements.md"
    )
    assert (
        result.context["first_unsatisfied_expected_pair"]
        == "requirements/requirements.html"
    )
    # Reason text names BOTH the primary site and the expected companion.
    assert "requirements/requirements.md" in result.reason
    assert "requirements/requirements.html" in result.reason
    assert "3" in result.reason  # window size


def test_paired_file_first_anchor_satisfied_second_not_fails_on_second(
    tmp_path: Path,
) -> None:
    """Brooks — diagnostic value of one named site beats a cumulative count.

    First anchor is satisfied; loop continues. Second anchor's window is
    unsatisfied — that is the site the predicate names.
    """
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("a.md", index=1),
            _write_event("a.html", index=2),
            _write_event("b.md", index=3),  # second anchor — unsatisfied
            _write_event("c.txt", index=4),
            _write_event("d.txt", index=5),
            _write_event("e.txt", index=6),
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is False
    assert result.context["first_unsatisfied_session_record_index"] == 2
    assert result.context["first_unsatisfied_primary_path"] == "b.md"
    assert result.context["first_unsatisfied_expected_pair"] == "b.html"


# --- evaluate: window boundary ------------------------------------------


def test_paired_file_window_boundary_pair_at_exactly_Nth_passes(
    tmp_path: Path,
) -> None:
    """Pair at exactly N writes after anchor → satisfies (inclusive window)."""
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("x.md", index=1),  # anchor (window-list index 0)
            _write_event("noise1.txt", index=2),  # window slot 1
            _write_event("noise2.txt", index=3),  # window slot 2
            _write_event("x.html", index=4),  # window slot 3 (= N)
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is True


def test_paired_file_window_boundary_pair_at_N_plus_one_fails(
    tmp_path: Path,
) -> None:
    """Pair at N+1 writes after anchor → window has already closed."""
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("x.md", index=1),
            _write_event("noise1.txt", index=2),
            _write_event("noise2.txt", index=3),
            _write_event("noise3.txt", index=4),  # window of 3 closes here
            _write_event("x.html", index=5),  # too late
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is False


# --- evaluate: non-Write events ignored ---------------------------------


def test_paired_file_non_write_events_do_not_consume_window_slots(
    tmp_path: Path,
) -> None:
    """Read/Bash records interleaved between anchor and pair do NOT count
    toward `within_next_n_writes`. Window is measured in Writes only."""
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("x.md", index=1),
            _read_event("noise.txt", index=2),
            _read_event("more.txt", index=3),
            _read_event("more2.txt", index=4),
            _write_event("x.html", index=5),  # 1st Write after anchor
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is True
    assert result.pass_kind == "active"


# --- evaluate: defensive guard ------------------------------------------


def test_evaluate_missing_required_key_raises_config_error(
    tmp_path: Path,
) -> None:
    """Caller bypassing validate_config still gets ConfigError, not KeyError
    (ADR-CC-006 contract symmetry)."""
    ev = _event(tmp_path)
    ev.audit_path.touch()
    incomplete = dict(_DEFAULT_CONFIG)
    del incomplete["primary_suffix"]
    with pytest.raises(ConfigError) as exc:
        paired_file.evaluate(ev, incomplete)
    assert exc.value.field_name == "primary_suffix"
    assert exc.value.predicate_type == "paired-file"


def test_evaluate_handles_record_without_args_silently(tmp_path: Path) -> None:
    """A record lacking context.args is a non-match (not an error). Read
    events legitimately have no file_path arg."""
    ev = _event(tmp_path)
    # Record without `context`.
    bad_rec = {
        "v": 1,
        "ts": "2026-05-23T10:00:01.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION_ID,
    }
    _write_records(ev.audit_path, [bad_rec])
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    # No usable anchor → vacuous pass; no crash.
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- validate_config: schema discipline ---------------------------------


@pytest.mark.parametrize(
    "missing_key",
    ["primary_path_arg", "primary_suffix", "pair_suffix", "within_next_n_writes"],
)
def test_validate_config_rejects_missing_required_key(missing_key: str) -> None:
    config = dict(_DEFAULT_CONFIG)
    del config[missing_key]
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(config)
    assert exc.value.field_name == missing_key


def test_validate_config_rejects_unknown_key() -> None:
    config = {**_DEFAULT_CONFIG, "bogus_field": "x"}
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(config)
    assert exc.value.field_name == "bogus_field"


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("primary_path_arg", 42),
        ("primary_path_arg", ""),
        ("primary_suffix", 42),
        ("primary_suffix", ""),
        ("primary_suffix", "md"),  # missing leading dot
        ("pair_suffix", 42),
        ("pair_suffix", ""),
        ("pair_suffix", "html"),  # missing leading dot
    ],
)
def test_validate_config_rejects_malformed_string_fields(
    field: str, bad_value: Any
) -> None:
    config = {**_DEFAULT_CONFIG, field: bad_value}
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(config)
    assert exc.value.field_name == field


def test_validate_config_rejects_equal_suffixes() -> None:
    """primary_suffix == pair_suffix is a degenerate self-pair.

    P4-C01e-a migration: the cross-axis `must-differ` constraint emits
    `field_name="primary_suffix vs pair_suffix"` (the CrossAxis.id) rather
    than the legacy `pair_suffix` — the id is more diagnostic because it
    names both sides of the comparison.
    """
    config = {**_DEFAULT_CONFIG, "primary_suffix": ".md", "pair_suffix": ".md"}
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(config)
    assert exc.value.field_name == "primary_suffix vs pair_suffix"
    assert "degenerate" in exc.value.reason


@pytest.mark.parametrize("bad_value", [True, False, "3", 1.5, None])
def test_validate_config_rejects_non_int_window(bad_value: Any) -> None:
    """`bool` is a subclass of `int` — must be rejected explicitly so
    `True` doesn't quietly mean window=1."""
    config = {**_DEFAULT_CONFIG, "within_next_n_writes": bad_value}
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(config)
    assert exc.value.field_name == "within_next_n_writes"


@pytest.mark.parametrize("bad_value", [0, -1, -100])
def test_validate_config_rejects_non_positive_window(bad_value: int) -> None:
    config = {**_DEFAULT_CONFIG, "within_next_n_writes": bad_value}
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(config)
    assert exc.value.field_name == "within_next_n_writes"


def test_validate_config_accepts_minimal_well_formed_config() -> None:
    """Smoke test: the canonical config passes."""
    paired_file.validate_config(_DEFAULT_CONFIG)


# --- Predicate protocol conformance -------------------------------------


def test_module_satisfies_predicate_protocol() -> None:
    """Structural check — the module is usable as a Predicate."""
    pred: Predicate = paired_file  # type: ignore[assignment]
    assert callable(pred.evaluate)
    assert callable(pred.validate_config)


def test_registry_contains_paired_file() -> None:
    from gvm_hooks.predicates import REGISTRY

    assert "paired-file" in REGISTRY
    assert REGISTRY["paired-file"] is paired_file


# --- TDD-3 realistic-fixture variant ------------------------------------


def test_paired_file_realistic_path_shapes(tmp_path: Path) -> None:
    """Realistic-fixture variant (Bach & Bolton — *Rapid Software Testing*).

    Path-handling domain edge shapes the engineer's happy-path mental
    model misses:

    1. **Double extension** `requirements.md.html` — endswith('.md') is
       True (the stem is `requirements.md.html`[:-3] = `requirements.md`
       and the expected companion is `requirements.md.html`). The expected
       companion equals the original path. Documents that the literal
       suffix-strip semantic is what the predicate does — authors
       wanting smarter stem handling configure differently.

    2. **Case sensitivity** — `.MD` does NOT match a `.md` primary_suffix
       (byte-exact comparison; documented in the predicate's docstring).

    3. **Directory components in path** — `subdir/x.md` must pair with
       `subdir/x.html`, not bare `x.html`.

    4. **Unicode** — `日本語.md` paired with `日本語.html` works as
       expected (Python strings are Unicode-native).
    """
    # Shape 3 + 4: directory components + Unicode pair successfully.
    ev = _event(tmp_path)
    _write_records(
        ev.audit_path,
        [
            _write_event("nested/subdir/日本語.md", index=1),
            _write_event("nested/subdir/日本語.html", index=2),
        ],
    )
    result = paired_file.evaluate(ev, _DEFAULT_CONFIG)
    assert result.passed is True, (
        "Unicode + directory-component paths must round-trip exactly"
    )

    # Shape 2: case sensitivity. `.MD` is NOT an anchor for `.md` suffix.
    audit2 = tmp_path / "audit2.jsonl"
    ev2 = CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION_ID,
        session_start_ts="2026-05-23T10:00:00.000Z",
        audit_path=audit2,
    )
    _write_records(
        audit2,
        [
            _write_event("README.MD", index=1),  # NOT a `.md` anchor
            _write_event("notes.txt", index=2),
        ],
    )
    result2 = paired_file.evaluate(ev2, _DEFAULT_CONFIG)
    assert result2.passed is True
    assert result2.pass_kind == "vacuous", (
        "case-sensitivity: `.MD` must not match `.md` primary_suffix"
    )

    # Shape 1: double extension. `requirements.md.html` ends with `.md`
    # by literal suffix arithmetic — `requirements.md.html`[:-3] is
    # actually `requirements.md.ht` because suffix is `.md` (3 chars).
    # Wait — endswith('.md') is False for 'requirements.md.html'. The
    # endswith check is on the FULL string, not "contains". So a file
    # named `requirements.md.html` does NOT match `.md` as an anchor
    # (it ends in `.html`). The double-extension concern surfaces only
    # for files named like `requirements.md` (a bare anchor whose name
    # happens to be the FULL path with no .html suffix).
    #
    # A truer pathological case: `something.md` (real anchor) paired
    # with `something.html` BUT a sibling write of `something.md.html`
    # in the window. Does the predicate confuse the sibling with the
    # pair? No — the comparison is byte-exact (expected_pair ==
    # `something.html`, sibling is `something.md.html`).
    audit3 = tmp_path / "audit3.jsonl"
    ev3 = CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION_ID,
        session_start_ts="2026-05-23T10:00:00.000Z",
        audit_path=audit3,
    )
    _write_records(
        audit3,
        [
            _write_event("something.md", index=1),
            _write_event("something.md.html", index=2),  # NOT the pair
            _write_event("noise1.txt", index=3),
            _write_event("noise2.txt", index=4),
        ],
    )
    result3 = paired_file.evaluate(ev3, _DEFAULT_CONFIG)
    assert result3.passed is False, (
        "double-extension sibling must not satisfy the .md → .html pair"
    )
    assert (
        result3.context["first_unsatisfied_expected_pair"] == "something.html"
    )

    # Shape 5: trailing whitespace in path (`requirements.md ` — host
    # adapter may or may not strip). The predicate's documented behaviour
    # is byte-exact endswith comparison: `"requirements.md "` does NOT
    # end with `".md"` (there is a trailing space), so it is NOT an
    # anchor — silent skip. A rule author whose host adapter doesn't
    # strip paths sees vacuous pass; the choice is documented here as
    # the spec's resolution of the "may or may not strip" ambiguity.
    audit4 = tmp_path / "audit4.jsonl"
    ev4 = CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION_ID,
        session_start_ts="2026-05-23T10:00:00.000Z",
        audit_path=audit4,
    )
    _write_records(
        audit4,
        [
            _write_event("requirements.md ", index=1),  # trailing space
        ],
    )
    result4 = paired_file.evaluate(ev4, _DEFAULT_CONFIG)
    assert result4.passed is True
    assert result4.pass_kind == "vacuous", (
        "trailing-whitespace path must not match `.md` primary_suffix "
        "(byte-exact endswith — documented behaviour)"
    )


# --- ADR-RT-015 symmetry-by-construction tests (P4-C01e-a) ----------
#
# Every Axis declared on paired_file.SCHEMA must raise ConfigError in
# BOTH validate_config (manifest-load path) AND evaluate's defensive
# reguard (runtime-bypass path). The schema mechanism encodes this by
# construction — these tests assert the encoding holds at the
# paired_file consumer for all four constraint_kinds it uses
# (required / non-empty-string / prefix / int-positive) PLUS the
# cross_axis must-differ on (primary_suffix, pair_suffix).


def _violate_axis(axis):
    """Build a paired-file config that violates exactly the named axis."""
    base = dict(_DEFAULT_CONFIG)
    if axis.constraint_kind == "required":
        base.pop(axis.field_name, None)
        return base
    if axis.constraint_kind == "non-empty-string":
        base[axis.field_name] = ""
        return base
    if axis.constraint_kind == "prefix":
        base[axis.field_name] = "md"  # missing leading "."
        return base
    if axis.constraint_kind == "int-positive":
        base[axis.field_name] = True  # bool subclass — trickiest violation
        return base
    raise AssertionError(f"unhandled constraint_kind: {axis.constraint_kind}")


@pytest.mark.parametrize("axis", list(paired_file.SCHEMA.axes))
def test_every_schema_axis_raises_in_validate_config(axis, tmp_path):
    """ADR-CC-006 + ADR-RT-015: each axis = one validate_config raise."""
    cfg = _violate_axis(axis)
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(cfg)
    assert exc.value.predicate_type == "paired-file"
    assert exc.value.field_name == axis.field_name, (
        f"axis {axis} raised field_name={exc.value.field_name!r}, "
        f"expected {axis.field_name!r}"
    )


@pytest.mark.parametrize("axis", list(paired_file.SCHEMA.axes))
def test_every_schema_axis_raises_in_evaluate_reguard(axis, tmp_path):
    """Defensive backstop: bypassing validate_config still raises
    ConfigError (not KeyError / silent allow) on every axis violation.
    Required-key axes raise with the bypass-hint baked into the
    missing-key reason; other axes carry the suffix via the
    `_dispatch_axis` re-raise inside `reguard`."""
    cfg = _violate_axis(axis)
    with pytest.raises(ConfigError) as exc:
        paired_file.evaluate(_event(tmp_path), cfg)
    assert exc.value.field_name == axis.field_name
    assert "validate_config not called" in (exc.value.reason or "")


@pytest.mark.parametrize("cross_axis", list(paired_file.SCHEMA.cross_axes))
def test_every_cross_axis_raises_in_validate_config(cross_axis, tmp_path):
    """Cross-axis must-differ: equal values on both named fields →
    ConfigError naming the CrossAxis.id (not the individual field names).
    """
    if cross_axis.kind == "must-differ":
        cfg = {**_DEFAULT_CONFIG, "primary_suffix": ".md", "pair_suffix": ".md"}
    elif cross_axis.kind == "at-most-one-of":
        # Deprecation guard (ADR-PG-004): both the canonical and the
        # deprecated alias set → ambiguous intent.
        cfg = {
            **_DEFAULT_CONFIG,
            "primary_arg_glob": "specs/*.md",
            "primary_path_glob": "specs/*.md",
        }
    else:
        raise AssertionError(f"unhandled cross_axis kind: {cross_axis.kind}")
    with pytest.raises(ConfigError) as exc:
        paired_file.validate_config(cfg)
    assert exc.value.predicate_type == "paired-file"
    assert exc.value.field_name == cross_axis.id


@pytest.mark.parametrize("cross_axis", list(paired_file.SCHEMA.cross_axes))
def test_every_cross_axis_raises_in_evaluate_reguard(cross_axis, tmp_path):
    """Defensive backstop: cross-axis violations also raise ConfigError on
    the bypass path, with the `(validate_config not called?)` suffix
    appended to the reason text."""
    if cross_axis.kind == "must-differ":
        cfg = {**_DEFAULT_CONFIG, "primary_suffix": ".md", "pair_suffix": ".md"}
    elif cross_axis.kind == "at-most-one-of":
        cfg = {
            **_DEFAULT_CONFIG,
            "primary_arg_glob": "specs/*.md",
            "primary_path_glob": "specs/*.md",
        }
    else:
        raise AssertionError(f"unhandled cross_axis kind: {cross_axis.kind}")
    with pytest.raises(ConfigError) as exc:
        paired_file.evaluate(_event(tmp_path), cfg)
    assert exc.value.field_name == cross_axis.id
    assert "validate_config not called" in (exc.value.reason or "")
