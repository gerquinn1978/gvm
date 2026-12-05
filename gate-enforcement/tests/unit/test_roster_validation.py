"""Tests for P35-C01 `roster-validation` predicate.

Covers the TDD-1 outside-in acceptance test (the predicate blocks a roster file
carrying a schema violation and passes a clean one), every branch of `evaluate`
and `validate_config`, the ADR-405 block-kind mapping, ADR-406 path scoping, the
ADR-404 exception contract (catch only `FileNotFoundError`; propagate the rest),
and a TDD-3 realistic-fixture variant (mixed Unicode / trailing whitespace).

Spec: `roster-format-hook-integration.md` — ADR-401, ADR-402, ADR-405, ADR-406.

TDD-2: the predicate is driven against real `tmp_path` roster fixtures and the
real `validate_file`. The single permitted external-boundary mock substitutes
`validate_file` for the "unexpected exception propagates" test; the
import-failure test uses real `sys.path` / `sys.modules` manipulation, no mock.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import REGISTRY, roster_validation
from gvm_hooks.predicates._protocol import Predicate

# The roster validator lives in a separate, non-package source tree (ADR-402).
# Single source of truth for the path lives in `tests/_paths.py` (Hunt &
# Thomas DRY — one derivation, four consumers).
from _paths import RESOLVER_SCRIPTS_DIR as _RESOLVER_SCRIPTS_DIR  # noqa: E402

# `Violation` / `ViolationKind` are the v2.6.0 scaffolding-owned structured
# violation types (cross-cutting ADR-004); after the schema migration, every
# kind returned by `validate_file` blocks (`UNPARSEABLE`, `SCHEMA_VIOLATION`).
# Collisions are surfaced via `CollisionAdvisory` at activation time and do
# not appear in `validate_file`'s return value.
if str(_RESOLVER_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_RESOLVER_SCRIPTS_DIR))
from _format_scaffold import Violation, ViolationKind  # noqa: E402  (cross-tree import)


# --- Roster fixtures (mirror P31-C01's validator-test fixtures) -----------

_F = chr(96) * 3  # ``` — fence for a roster-entry block

_EXPERT_TABLE = (
    "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
    "|---|---|---|---|---|---|\n"
    "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
)
_WORK_TABLE = (
    "| Specificity | Depth | Currency | Influence | Classification |\n"
    "|---|---|---|---|---|\n"
    "| 5 | 5 | 4 | 5 | Canonical |\n"
)

# A roster file fully clean under the P30-C03 / P31-C01 structural checks.
_CLEAN_ROSTER = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Fowler grounds refactoring reviews.
"""

# Same file with `classification` removed — a missing-required-field schema
# violation (kind == "schema_violation", which blocks per ADR-004 / ADR-405).
_BAD_ROSTER = _CLEAN_ROSTER.replace('classification: "Canonical"\n', "")

# TDD-3 realistic-fixture variant (parsing domain): the body carries non-ASCII
# characters and trailing whitespace — data shapes a happy-path fixture omits.
_UNICODE_ROSTER = _CLEAN_ROSTER.replace(
    "Fowler grounds refactoring reviews.",
    "Fowler grounds refactoring reviews — café, naïve, 日本語の専門知識.   \n"
    "Trailing-whitespace line below.\t  ",
)


# --- Helpers --------------------------------------------------------------


def _event(file_path: str | None) -> CanonicalEvent:
    """A `PostToolUse:Write` event; `args` carries `file_path` unless None."""
    args = {} if file_path is None else {"file_path": file_path}
    return CanonicalEvent(
        kind="PostToolUse",
        tool="Write",
        args=MappingProxyType(dict(args)),
        result=None,
        session_id="s1",
        session_start_ts="2026-05-17T10:00:00.000Z",
        audit_path=Path("/tmp/hook-audit.jsonl"),
    )


def _write_roster(tmp_path: Path, content: str, name: str = "domain.md") -> str:
    target = tmp_path / name
    target.write_text(content, encoding="utf-8")
    return str(target)


def _config(roster_root: Path, globs: list[str] | None = None) -> dict:
    return {
        "resolver_scripts_dir": str(_RESOLVER_SCRIPTS_DIR),
        "roster_root": str(roster_root),
        "roster_globs": globs if globs is not None else ["*.md"],
    }


# --- TDD-1 outside-in acceptance test ------------------------------------


def test_acceptance_predicate_blocks_schema_violation_passes_clean(
    tmp_path: Path,
) -> None:
    """TDD-1: the `roster-validation` predicate, driven by a `PostToolUse:Write`
    event for a roster file, BLOCKS a file carrying a schema violation and
    PASSES a clean file — end-to-end against the real validator."""
    bad = _write_roster(tmp_path, _BAD_ROSTER, "bad.md")
    blocked = roster_validation.evaluate(_event(bad), _config(tmp_path))
    assert blocked.passed is False
    assert blocked.pass_kind is None
    assert "blocking" in blocked.reason.lower()

    clean = _write_roster(tmp_path, _CLEAN_ROSTER, "clean.md")
    allowed = roster_validation.evaluate(_event(clean), _config(tmp_path))
    assert allowed.passed is True
    assert allowed.pass_kind == "active"


# --- Protocol + registry wiring ------------------------------------------


def test_module_satisfies_predicate_protocol() -> None:
    assert isinstance(roster_validation, Predicate)


def test_registry_wires_roster_validation() -> None:
    assert REGISTRY["roster-validation"] is roster_validation


# --- ADR-406 path scoping -------------------------------------------------


def test_evaluate_vacuous_when_no_file_path(tmp_path: Path) -> None:
    result = roster_validation.evaluate(_event(None), _config(tmp_path))
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_evaluate_vacuous_when_path_outside_roster_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    stray = _write_roster(outside, _CLEAN_ROSTER, "stray.md")
    result = roster_validation.evaluate(_event(stray), _config(root))
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_evaluate_vacuous_when_path_matches_no_glob(tmp_path: Path) -> None:
    """A file inside `roster_root` but not matching any `roster_globs` pattern
    is a vacuous pass — `validate_file` is never called (ADR-406)."""
    path = _write_roster(tmp_path, _CLEAN_ROSTER, "other.md")
    result = roster_validation.evaluate(
        _event(path), _config(tmp_path, globs=["domain/*.md"])
    )
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_evaluate_matches_nested_glob(tmp_path: Path) -> None:
    domain = tmp_path / "domain"
    domain.mkdir()
    nested = _write_roster(domain, _CLEAN_ROSTER, "refactoring.md")
    result = roster_validation.evaluate(
        _event(nested), _config(tmp_path, globs=["domain/*.md"])
    )
    assert result.passed is True
    assert result.pass_kind == "active"


# --- ADR-405 block-kind mapping (clean / collision-only / blocking) -------


def test_evaluate_active_pass_on_clean_file(tmp_path: Path) -> None:
    clean = _write_roster(tmp_path, _CLEAN_ROSTER)
    result = roster_validation.evaluate(_event(clean), _config(tmp_path))
    assert result.passed is True
    assert result.pass_kind == "active"


def test_evaluate_blocks_on_schema_violation(tmp_path: Path) -> None:
    bad = _write_roster(tmp_path, _BAD_ROSTER)
    result = roster_validation.evaluate(_event(bad), _config(tmp_path))
    assert result.passed is False
    assert result.pass_kind is None
    assert result.context["violations"]  # all violations carried as data


def test_result_mapping_empty_tuple_is_active_pass() -> None:
    result = roster_validation._result_from_violations((), "domain.md")
    assert result.passed is True
    assert result.pass_kind == "active"


def test_result_mapping_schema_violation_blocks_and_names_first() -> None:
    """ADR-405 + v2.6.0 migration: every returned `Violation` blocks. The
    `reason` names the first violation in emission order — a display
    convenience, not a contract on sort."""
    violations = (
        Violation(
            kind=ViolationKind.SCHEMA_VIOLATION,
            code="STR-1",
            file_path="domain.md",
            message="file-level metadata block missing",
        ),
        Violation(
            kind=ViolationKind.SCHEMA_VIOLATION,
            code="STR-2",
            file_path="domain.md",
            message="second structural violation",
        ),
    )
    result = roster_validation._result_from_violations(violations, "domain.md")
    assert result.passed is False
    assert result.pass_kind is None
    assert "STR-1" in result.reason
    assert "metadata block missing" in result.reason
    assert len(result.context["violations"]) == 2


def test_result_mapping_unparseable_blocks() -> None:
    violations = (
        Violation(
            kind=ViolationKind.UNPARSEABLE,
            code="VAL-1",
            file_path="domain.md",
            message="file could not be parsed",
        ),
    )
    result = roster_validation._result_from_violations(violations, "domain.md")
    assert result.passed is False
    assert result.pass_kind is None


def test_violation_data_serialises_kind_enum_as_string() -> None:
    """The `_violation_data` helper emits `kind` as the enum's string value so
    `context["violations"]` carries plain data, not cross-tree enum objects."""
    violations = (
        Violation(
            kind=ViolationKind.SCHEMA_VIOLATION,
            code="STR-1",
            file_path="domain.md",
            message="missing field",
            location="entries[0]",
        ),
    )
    result = roster_validation._result_from_violations(violations, "domain.md")
    payload = result.context["violations"][0]
    assert payload["kind"] == "schema_violation"
    assert isinstance(payload["kind"], str)
    assert payload["code"] == "STR-1"


# --- ADR-404 exception contract ------------------------------------------


def test_evaluate_caught_pass_when_target_file_missing(tmp_path: Path) -> None:
    """A roster path that matches the glob set but is not on disk (deleted
    between the write and the PostToolUse event) raises `FileNotFoundError`
    inside `validate_file`; the predicate catches THIS exception and passes
    with `pass_kind="vacuous"` (no validation outcome was produced — R17 M-3)."""
    ghost = str(tmp_path / "ghost.md")  # matches "*.md" but never created
    result = roster_validation.evaluate(_event(ghost), _config(tmp_path))
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_evaluate_propagates_unexpected_validate_file_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unexpected `validate_file` error (a validator bug) is NOT swallowed —
    a swallowed validator bug is a silent allow. It propagates out of
    `evaluate`; `on_error="fail-closed"` (P35-C02) converts it to a block.

    TDD-2: the single external-boundary mock. The substitution is made at the
    module-scope cache slot that holds the resolved cross-tree `validate_file`
    callable — that slot IS the external-boundary seam (the predicate has no
    other handle on the validator)."""

    def _boom(path: str, roster_root: str):  # noqa: ANN202
        raise RuntimeError("simulated validator bug")

    # Cache is a (resolved_scripts_dir, callable) tuple (R17 M-4); pair the
    # boom with the path the predicate will resolve so the cache-key check
    # finds a match and the boom fires inside `validate_file`, not before.
    cached_dir = str(_RESOLVER_SCRIPTS_DIR.expanduser().resolve())
    monkeypatch.setattr(
        roster_validation, "_validate_file_cache", (cached_dir, _boom)
    )
    clean = _write_roster(tmp_path, _CLEAN_ROSTER)
    with pytest.raises(RuntimeError, match="simulated validator bug"):
        roster_validation.evaluate(_event(clean), _config(tmp_path))


def test_evaluate_propagates_import_failure(tmp_path: Path) -> None:
    """A misconfigured `resolver_scripts_dir` makes the lazy cross-tree import of
    `validate_file` fail; the `ImportError` propagates out of `evaluate` (it is
    NOT caught). Real import-system manipulation — no mock object."""
    empty_dir = tmp_path / "empty-scripts"
    empty_dir.mkdir()
    clean = _write_roster(tmp_path, _CLEAN_ROSTER)

    saved_path = sys.path[:]
    saved_modules = dict(sys.modules)
    saved_cache = roster_validation._validate_file_cache
    try:
        # Force a cold lazy import: drop the cache and make `_roster_validator`
        # (and its bare-name siblings) unresolvable.
        roster_validation._validate_file_cache = None
        sys.path[:] = [p for p in sys.path if p != str(_RESOLVER_SCRIPTS_DIR)]
        for mod in ("_roster_validator", "_roster_schema", "_roster_parser"):
            sys.modules.pop(mod, None)
        bad_config = {
            "resolver_scripts_dir": str(empty_dir),
            "roster_root": str(tmp_path),
            "roster_globs": ["*.md"],
        }
        with pytest.raises(ImportError):
            roster_validation.evaluate(_event(clean), bad_config)
        # A failed lazy import must not leak its directory onto `sys.path`
        # for the interpreter's lifetime (pass-1 Important finding).
        assert str(empty_dir.resolve()) not in sys.path
    finally:
        sys.path[:] = saved_path
        sys.modules.clear()
        sys.modules.update(saved_modules)
        roster_validation._validate_file_cache = saved_cache


def test_evaluate_raises_config_error_on_missing_key(tmp_path: Path) -> None:
    """`evaluate` defends the contract even when a caller bypassed
    `validate_config` — a missing required key raises `ConfigError`."""
    clean = _write_roster(tmp_path, _CLEAN_ROSTER)
    with pytest.raises(ConfigError, match="roster_globs"):
        roster_validation.evaluate(
            _event(clean),
            {
                "resolver_scripts_dir": str(_RESOLVER_SCRIPTS_DIR),
                "roster_root": str(tmp_path),
            },
        )


# --- validate_config ------------------------------------------------------


def test_validate_config_accepts_well_formed_config(tmp_path: Path) -> None:
    roster_validation.validate_config(_config(tmp_path))


@pytest.mark.parametrize(
    "missing", ["resolver_scripts_dir", "roster_root", "roster_globs"]
)
def test_validate_config_missing_key_raises(tmp_path: Path, missing: str) -> None:
    config = _config(tmp_path)
    del config[missing]
    with pytest.raises(ConfigError, match=missing):
        roster_validation.validate_config(config)


@pytest.mark.parametrize("field", ["resolver_scripts_dir", "roster_root"])
def test_validate_config_non_string_path_field_raises(
    tmp_path: Path, field: str
) -> None:
    config = _config(tmp_path)
    config[field] = 42
    with pytest.raises(ConfigError, match=field):
        roster_validation.validate_config(config)


@pytest.mark.parametrize("field", ["resolver_scripts_dir", "roster_root"])
def test_validate_config_empty_path_field_raises(tmp_path: Path, field: str) -> None:
    config = _config(tmp_path)
    config[field] = ""
    with pytest.raises(ConfigError, match=field):
        roster_validation.validate_config(config)


def test_validate_config_non_list_globs_raises(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config["roster_globs"] = "*.md"
    with pytest.raises(ConfigError, match="roster_globs"):
        roster_validation.validate_config(config)


def test_validate_config_non_string_glob_member_raises(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config["roster_globs"] = ["*.md", 7]
    with pytest.raises(ConfigError, match="roster_globs"):
        roster_validation.validate_config(config)


def test_validate_config_empty_glob_list_raises(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config["roster_globs"] = []
    with pytest.raises(ConfigError, match="roster_globs"):
        roster_validation.validate_config(config)


def test_validate_config_empty_glob_member_raises(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config["roster_globs"] = ["*.md", ""]
    with pytest.raises(ConfigError, match="roster_globs"):
        roster_validation.validate_config(config)


# --- TDD-3 realistic-fixture variant -------------------------------------


def test_evaluate_handles_unicode_and_trailing_whitespace(tmp_path: Path) -> None:
    """Parsing-domain realistic fixture: a roster file with non-ASCII body text
    and trailing whitespace. The predicate must produce a well-formed
    `PredicateResult` — never crash — whatever the validator concludes."""
    path = _write_roster(tmp_path, _UNICODE_ROSTER, "unicodé.md")
    result = roster_validation.evaluate(_event(path), _config(tmp_path))
    assert isinstance(result, PredicateResult)
    assert isinstance(result.reason, str)
    # The constructor invariant must hold regardless of the verdict.
    if result.passed:
        assert result.pass_kind in ("active", "vacuous")
    else:
        assert result.pass_kind is None


# --- R17 hardening tests (M-4, M-5) --------------------------------------


def test_evaluate_vacuous_when_event_args_is_none(tmp_path: Path) -> None:
    """ADR-406 defensive guard: a `CanonicalEvent` with `args=None` (rather
    than an empty mapping) returns a vacuous pass — the guard at the top of
    `evaluate` for the `event.args is None` branch (R17 M-5a — Fagan)."""
    event = CanonicalEvent(
        kind="PostToolUse",
        tool="Write",
        args=None,
        result=None,
        session_id="s1",
        session_start_ts="2026-05-17T10:00:00.000Z",
        audit_path=Path("/tmp/hook-audit.jsonl"),
    )
    result = roster_validation.evaluate(event, _config(tmp_path))
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_violation_data_location_defaults_to_empty_string() -> None:
    """`_violation_data` must always emit `location` (even when the producer
    omits it and the dataclass default applies). Locks the audit-trail
    contract so a future producer change cannot silently drop the key
    (R17 M-5b — Beck)."""
    violations = (
        Violation(
            kind=ViolationKind.UNPARSEABLE,
            code="VAL-1",
            file_path="domain.md",
            message="file could not be parsed",
            # `location` omitted — takes the dataclass default ("").
        ),
    )
    result = roster_validation._result_from_violations(violations, "domain.md")
    payload = result.context["violations"][0]
    assert "location" in payload
    assert payload["location"] == ""


def test_load_validate_file_rejects_divergent_resolver_scripts_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cache pairs (resolved_scripts_dir, callable). A second call with a
    DIFFERENT resolved dir raises `RuntimeError` (NFR-2 single-source invariant
    — R17 M-4). Without this guard the second call would silently use the
    first cached callable, hiding a manifest-divergence bug."""
    sentinel_dir = str((tmp_path / "fake-scripts").resolve())

    def _sentinel(path: str, roster_root: str):  # noqa: ANN202
        return ()

    monkeypatch.setattr(
        roster_validation,
        "_validate_file_cache",
        (sentinel_dir, _sentinel),
    )
    with pytest.raises(RuntimeError, match="cache mismatch"):
        roster_validation._load_validate_file(str(_RESOLVER_SCRIPTS_DIR))


def test_validate_config_rejects_nonexistent_resolver_scripts_dir(
    tmp_path: Path,
) -> None:
    """R17 I-2: a `resolver_scripts_dir` that does not resolve to a directory
    raises `ConfigError` at manifest-load time, not as a runtime `ImportError`
    converted-to-block by `on_error="fail-closed"`."""
    config = _config(tmp_path)
    config["resolver_scripts_dir"] = str(tmp_path / "definitely-not-here")
    with pytest.raises(ConfigError, match="resolver_scripts_dir"):
        roster_validation.validate_config(config)


def test_validate_config_rejects_nonexistent_roster_root(tmp_path: Path) -> None:
    """R17 I-2 (sibling site): `roster_root` existence is also checked at
    manifest-load time."""
    config = _config(tmp_path)
    config["roster_root"] = str(tmp_path / "definitely-not-here")
    with pytest.raises(ConfigError, match="roster_root"):
        roster_validation.validate_config(config)


# --- ADR-RT-015 symmetry-by-construction tests (P4-C01e-b) ----------
#
# Every Axis declared on roster_validation.SCHEMA must raise ConfigError
# in BOTH validate_config (manifest-load path) AND evaluate's defensive
# reguard (runtime-bypass path). The schema covers the path-field
# required + non-empty-string axes + the roster_globs required axis;
# the imperative path-existence and roster_globs list-shape checks are
# OUT of scope for this symmetry parametrize (they remain imperative
# and are covered by the dedicated tests above).


def _violate_axis(axis, tmp_path):
    """Build a roster-validation config that violates exactly the named axis."""
    base = _config(tmp_path)
    if axis.constraint_kind == "required":
        base.pop(axis.field_name, None)
        return base
    if axis.constraint_kind == "non-empty-string":
        base[axis.field_name] = ""
        return base
    # Tripwire — extending SCHEMA.axes with a new constraint_kind must
    # also extend this helper, else the parametrize fails loudly at
    # collection time.
    raise AssertionError(f"unhandled constraint_kind: {axis.constraint_kind}")


@pytest.mark.parametrize("axis", list(roster_validation.SCHEMA.axes))
def test_every_schema_axis_raises_in_validate_config(
    tmp_path: Path, axis
) -> None:
    """ADR-CC-006 + ADR-RT-015: each axis = one validate_config raise."""
    cfg = _violate_axis(axis, tmp_path)
    with pytest.raises(ConfigError) as exc:
        roster_validation.validate_config(cfg)
    assert exc.value.predicate_type == "roster-validation"
    assert exc.value.field_name == axis.field_name


@pytest.mark.parametrize("axis", list(roster_validation.SCHEMA.axes))
def test_every_schema_axis_raises_in_evaluate_reguard(
    tmp_path: Path, axis
) -> None:
    """Defensive backstop: bypassing validate_config still raises
    ConfigError (not KeyError / silent allow) on every schema axis."""
    cfg = _violate_axis(axis, tmp_path)
    clean = _write_roster(tmp_path, _CLEAN_ROSTER)
    with pytest.raises(ConfigError) as exc:
        roster_validation.evaluate(_event(clean), cfg)
    assert exc.value.field_name == axis.field_name
    assert "validate_config not called" in (exc.value.reason or "")


def test_validate_config_rejects_unknown_key(tmp_path: Path) -> None:
    """P4-C01e-b: schema migration adds unknown-key rejection that the
    legacy imperative body lacked (feedback_no_silent_allows). A typo'd
    key like `roster_glob` (singular) would previously have been silently
    ignored; now it raises."""
    config = _config(tmp_path)
    config["roster_glob"] = ["*.md"]  # typo: should be roster_globs
    with pytest.raises(ConfigError, match="roster_glob"):
        roster_validation.validate_config(config)


def test_evaluate_reguard_rejects_unknown_key(tmp_path: Path) -> None:
    """ADR-CC-006 symmetry — unknown-key rejection holds on the
    runtime-bypass path too, with the `(validate_config not called?)`
    suffix. Catches the I-1 pass-1 review gap: the symmetry parametrize
    walks `SCHEMA.axes` but unknown-key rejection lives outside the
    axis tuple, so a future refactor dropping the `extras` block from
    `_shared.reguard` would otherwise go undetected at the consumer."""
    clean = _write_roster(tmp_path, _CLEAN_ROSTER)
    config = _config(tmp_path)
    config["roster_glob"] = ["*.md"]  # typo: should be roster_globs
    with pytest.raises(ConfigError) as exc:
        roster_validation.evaluate(_event(clean), config)
    assert "roster_glob" in (exc.value.field_name or "")
    assert "validate_config not called" in (exc.value.reason or "")
