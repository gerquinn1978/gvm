"""`artefact-existence` built-in predicate (rule-authoring §4.3, ADR-RA-005).

Pure file-stat assertion: a configured path (literal or glob) MUST exist
(or MUST NOT exist) at hook fire. Module-level `evaluate` and
`validate_config` callables — together they satisfy the structural
`Predicate` Protocol per ADR-RA-005 / ADR-RA-006.

Scope (P4-C03 — Slice H upgrade per impl-guide §2.2):
  - `path` (literal string) — `expanduser()`-resolved, then `.exists()`
    (cross-predicate parity with content_shape / side_effect /
    citation_extraction / roster_validation / the _shared resolver)
  - `path_glob` (glob pattern string) — anchor `expanduser()`-resolved,
    then `.glob` (relative anchors resolve against cwd)
  - `path_in_payload` (dotted key into `event.args` — runtime path the
    tool is reading/writing). Mirrors content_shape /
    citation_extraction's resolution exactly per ADR-RA-007.
  - `must_exist` (bool)

Skill-root resolution (per impl-guide Slice H + ADR-CC-004):
  the dispatcher invokes the predicate with cwd == the skill folder,
  so `path` and `path_glob` are already "skill-root relative" by
  virtue of the dispatch contract. No explicit skill-root injection
  is required at the predicate boundary (verified parity with
  content_shape and citation_extraction).

Out of scope:
  - Audit-context recording for glob expansion cost (GE-N1) — later P3.

Per ADR-CC-006 + the canonical Predicate protocol (`predicates/_protocol.py`):
`validate_config` raises `ConfigError` (typed) on malformed config; `evaluate`
guards on missing required keys and raises `ConfigError` rather than letting
a raw `KeyError` escape (defends the producer/consumer contract even if a
caller bypasses `validate_config`).

P4-C01f-a migration: schema absorbs the required-key + non-empty-string
+ xor-one-of axes. Imperative remainders: `must_exist` bool type-check,
traversal check, and glob-metachar presence check.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, CrossAxis, PredicateSchema

_PREDICATE_TYPE = "artefact-existence"

_GLOB_METACHARS = _shared.FS_GLOB_METACHARS  # single source (ADR-PG-002)

#: ADR-RT-015 schema. Absorbs: required `must_exist`; non-empty-string
#: on each path-form key (when present); xor-one-of cross-axis on the
#: path-form pair. Imperative remainders below the schema call:
#: `must_exist` bool type-check, traversal check, glob-metachar
#: presence check on `path_glob`.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type=_PREDICATE_TYPE,
    required_keys=frozenset({"must_exist"}),
    optional_keys=frozenset({"path", "path_glob", "path_in_payload"}),
    axes=(
        Axis(field_name="must_exist", constraint_kind="required", sub_key=None),
        Axis(field_name="path", constraint_kind="non-empty-string", sub_key=None),
        Axis(field_name="path_glob", constraint_kind="non-empty-string", sub_key=None),
        Axis(
            field_name="path_in_payload",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
    ),
    cross_axes=(
        CrossAxis(
            field_names=("path", "path_glob", "path_in_payload"),
            kind="xor-one-of",
            id="path-form",
        ),
    ),
)


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # `event` is consumed only by the `path_in_payload` branch (the
    # other two branches are pure file-stat); the parameter name is
    # load-bearing for ADR-RA-006's `inspect.signature` conformance
    # check (P5-C03) regardless of branch.
    _shared.reguard(config, schema=SCHEMA)
    must_exist: bool = config["must_exist"]

    if "path_in_payload" in config:
        # Dotted-key lookup against event.args, mirroring
        # content_shape._resolve_source_paths exactly (the runtime
        # flattens tool_input.* into args.*, so only the leaf segment
        # matters). Absent / empty / non-string arg semantics:
        #   - must_exist=True  → vacuous pass (nothing to enforce
        #     when the tool didn't actually name a path).
        #   - must_exist=False → active pass (the absent path is
        #     trivially "not present").
        dotted: str = config["path_in_payload"]
        leaf = dotted.rsplit(".", 1)[-1]
        raw = event.args.get(leaf) if event.args is not None else None
        context: dict[str, Any] = {"path_in_payload": dotted}
        if not isinstance(raw, str) or raw == "":
            if must_exist:
                return PredicateResult(
                    passed=True, reason="", context=context, pass_kind="vacuous"
                )
            return PredicateResult(passed=True, reason="", context=context)
        resolved = Path(raw).expanduser()
        context["path"] = str(resolved)
        exists = resolved.exists()
        if exists == must_exist:
            return PredicateResult(passed=True, reason="", context=context)
        if must_exist:
            reason = f"required path not present: {resolved}"
        else:
            reason = f"path unexpectedly present: {resolved}"
        return PredicateResult(passed=False, reason=reason, context=context)

    if "path" in config:
        path_str: str = config["path"]
        resolved = Path(path_str).expanduser()
        exists = resolved.exists()
        context: dict[str, Any] = {"path": str(resolved)}
        if exists == must_exist:
            return PredicateResult(passed=True, reason="", context=context)
        if must_exist:
            reason = f"required path not present: {resolved}"
        else:
            reason = f"path unexpectedly present: {resolved}"
        return PredicateResult(passed=False, reason=reason, context=context)

    # path_glob — resolved through the single fs-glob resolver (ADR-PG-002).
    # expanduser_anchor=True: the resolver splits the glob internally and
    # expanduser()s the split anchor (the `~`-expanding branch), preserving
    # this predicate's legacy behaviour byte-for-byte.
    glob_str: str = config["path_glob"]
    matches = [
        str(p)
        for p in _shared.fs_glob(
            _shared.fs_glob_descriptor(glob_str, expanduser_anchor=True)
        )
    ]
    context = {"path_glob": glob_str, "matches": matches}
    exists = bool(matches)
    if exists == must_exist:
        return PredicateResult(passed=True, reason="", context=context)
    if must_exist:
        reason = f"path_glob produced no matches: {glob_str}"
    else:
        reason = f"path_glob unexpectedly matched: {glob_str}"
    return PredicateResult(passed=False, reason=reason, context=context)


def validate_config(config: Mapping[str, Any]) -> None:
    _shared.validate_config(config, schema=SCHEMA)

    # Imperative remainders below the schema call.
    if not isinstance(config["must_exist"], bool):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="must_exist",
            reason=f"must be a bool; got {type(config['must_exist']).__name__}",
        )

    # path_in_payload's value is a config-time DOTTED KEY (e.g.
    # `tool_input.file_path`), not an on-disk path. Traversal /
    # metachar checks apply only to the literal-or-glob branches —
    # the runtime path the tool reads/writes is validated elsewhere
    # (enabled_roots gate per ADR-CC-004).
    if "path_in_payload" in config:
        return

    has_path = "path" in config
    key = "path" if has_path else "path_glob"
    value = config[key]
    if _has_traversal(value):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=key,
            reason=f"must not contain '..' traversal segments; got {value!r}",
        )
    if not has_path and not any(c in _GLOB_METACHARS for c in value):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="path_glob",
            reason=(
                f"'path_glob' must contain a glob metacharacter "
                f"(one of {sorted(_GLOB_METACHARS)}); "
                f"use 'path' for literal paths; got {value!r}"
            ),
        )


def _has_traversal(value: str) -> bool:
    # Per ADR-RA-007: no `..` traversal escapes the skill directory.
    # Split on both POSIX and Windows separators so the check is platform-agnostic.
    return any(seg == ".." for seg in value.replace("\\", "/").split("/"))


# Glob anchor splitting moved to `_shared._split_fs_glob_anchor` (ADR-PG-002,
# P42-C03) — the single fs-glob implementation. `evaluate`'s path_glob branch
# routes through `_shared.fs_glob(_shared.fs_glob_descriptor(..., expanduser_anchor=True))`.
