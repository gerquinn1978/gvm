"""`roster-validation` built-in predicate (hook-integration ADR-401, 402, 405, 406).

Runs the roster validator (`validate_file`, P31-C01) as a `gvm_hooks` gate on
every Write/Edit to a roster file (VAL-6). Module-level `evaluate` and
`validate_config` callables together satisfy the structural `Predicate`
protocol (`predicates/_protocol.py`).

The validator lives in a *separate, unconnected* source tree — the
`gvm-design-system/scripts/` directory, which is a flat non-package collection
of bare-name modules. This predicate reaches it by the ADR-402 mechanism: the
absolute scripts directory is declared in predicate config (`resolver_scripts_dir`),
placed on `sys.path`, and `validate_file` is imported **lazily** — on the first
`evaluate` call, cached at module scope — so a misconfigured path surfaces as a
propagated `ImportError` on the first event rather than breaking predicate load.

Exception contract (ADR-404 / §7): the predicate catches exactly **one**
exception itself — `FileNotFoundError` from `validate_file` on a missing target
path (→ pass; a roster-file-creating Write must not be deadlocked). Every other
exception propagates out of `evaluate`; the rule's `on_error="fail-closed"`
converts a propagated exception into a block. There is deliberately **no broad
`except Exception`** — a swallowed validator bug is a silent allow.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, PredicateSchema

_PREDICATE_TYPE = "roster-validation"
#: Path fields that require an existence check on top of the schema's
#: non-empty-string axis. (Was `_REQUIRED_STR_FIELDS` pre-P4-C01e-b;
#: the legacy name described the schema axes rather than this loop's
#: actual purpose — McConnell.)
_PATH_FIELDS = ("resolver_scripts_dir", "roster_root")


#: Declarative config-validation contract (ADR-RT-015). Partial schema:
#: the required-key + non-empty-string axes for the two path fields
#: collapse into _shared dispatch; the path-existence check (filesystem
#: I/O) and the `roster_globs` list-shape validation stay imperative
#: because no current constraint_kind covers them.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type=_PREDICATE_TYPE,
    required_keys=frozenset({"resolver_scripts_dir", "roster_root", "roster_globs"}),
    optional_keys=frozenset(),
    axes=(
        Axis(
            field_name="resolver_scripts_dir", constraint_kind="required", sub_key=None
        ),
        Axis(
            field_name="resolver_scripts_dir",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(field_name="roster_root", constraint_kind="required", sub_key=None),
        Axis(
            field_name="roster_root",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(field_name="roster_globs", constraint_kind="required", sub_key=None),
    ),
)

#: Module-scope lazy-import cache (ADR-402). `None` until the first `evaluate`
#: call resolves `validate_file`; thereafter the resolved callable. The manifest
#: is single-source (NFR-2) — exactly one `resolver_scripts_dir` — and the cache
#: pairs the callable with the resolved scripts directory it was imported from
#: so a second distinct `resolver_scripts_dir` fails loudly instead of silently
#: returning the first cached callable (R17 M-4 — McConnell defensive guard).
_validate_file_cache: tuple[str, Callable[[str, str], tuple[Any, ...]]] | None = None


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    """Validate the roster file named by a Write/Edit event.

    Returns a vacuous pass when the event names no roster file (ADR-406), an
    active pass on a clean file (no violations), and a failing result on any
    returned violation. After the v2.6.0 roster schema migration, every
    `Violation` kind returned by `validate_file` blocks (`UNPARSEABLE` and
    `SCHEMA_VIOLATION`); collisions are surfaced via the separate
    `CollisionAdvisory` channel at roster activation time, not per-file. Raises
    `ConfigError` on a config missing a required key (defensive guard for
    callers that bypassed `validate_config`); propagates `ImportError` /
    unexpected validator errors per the ADR-404 contract.
    """
    # Defensive re-guard via the schema (ADR-CC-006 symmetry by construction
    # for the keys the schema covers: required + non-empty-string on the two
    # path fields, plus required for roster_globs).
    _shared.reguard(config, schema=SCHEMA)

    scripts_dir = config["resolver_scripts_dir"]
    roster_root = config["roster_root"]
    roster_globs = config["roster_globs"]

    file_path = event.args.get("file_path") if event.args is not None else None
    if not isinstance(file_path, str) or file_path == "":
        return _vacuous("event carries no file_path")

    # `roster_root` and the written path are each canonicalised exactly once
    # here, then threaded through — the glob match and the `validate_file` call
    # see the same resolved values (one concept, one derivation).
    target = Path(file_path).expanduser().resolve()
    root = Path(roster_root).expanduser().resolve()
    if not _is_roster_file(target, root, roster_globs):
        return _vacuous(f"path is not a roster file: {file_path}")

    validate_file = _load_validate_file(scripts_dir)
    try:
        violations = validate_file(str(target), str(root))
    except FileNotFoundError:
        # The roster file was removed between the write and the PostToolUse
        # event — a missing file is not a schema violation, and the contract
        # forbids deadlocking a roster-file-creating Write (ADR-404; schema
        # spec §5). This is the ONLY exception the predicate catches.
        # `pass_kind="vacuous"` rather than "active" because the validator
        # never produced a verdict on this file (R17 M-3 — Martin: distinguish
        # "validated clean" from "validation could not occur" so audit
        # consumers branching on pass_kind see the right thing).
        return PredicateResult(
            passed=True,
            reason=f"roster file absent at PostToolUse: {file_path}",
            context={"file_path": file_path},
            pass_kind="vacuous",
        )
    return _result_from_violations(violations, file_path)


def validate_config(config: Mapping[str, Any]) -> None:
    """Raise `ConfigError` (typed, per ADR-CC-006) on malformed predicate config.

    Schema covers required-key presence, unknown-key rejection, and
    non-empty-string axes for the two path fields. After the schema call,
    two imperative checks remain: filesystem path-existence on the two
    path fields, and the `roster_globs` list-shape validation (no
    constraint_kind covers list-of-non-empty-strings yet).
    """
    _shared.validate_config(config, schema=SCHEMA)

    # Path-existence — filesystem I/O, no schema kind covers it.
    # Without this, a misconfigured path would surface at the first
    # PostToolUse event as an `ImportError` (resolver_scripts_dir) or
    # as a vacuous-pass-only result (roster_root). Both modes are
    # indistinguishable from a genuine validation failure once
    # `on_error="fail-closed"` converts the `ImportError` into a block.
    # Catching the divergence at manifest-load time turns "silent block
    # on every Write" into a named, diagnosable `ConfigError`.
    for field in _PATH_FIELDS:
        resolved = Path(config[field]).expanduser()
        if not resolved.is_dir():
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=field,
                reason=(
                    f"path does not resolve to a readable directory: "
                    f"{resolved} (set {field!r} to an existing directory; "
                    f"install the plugin or point at the project source tree)"
                ),
            )

    # roster_globs list-shape validation — no constraint_kind yet for
    # "list of non-empty strings". Stays imperative.
    globs = config["roster_globs"]
    if not isinstance(globs, list):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="roster_globs",
            reason=f"must be a list of strings; got {type(globs).__name__}",
        )
    if not globs:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="roster_globs",
            reason="must not be empty (a rule with no globs gates nothing)",
        )
    for pattern in globs:
        if not isinstance(pattern, str):
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name="roster_globs",
                reason=f"every glob must be a string; got {type(pattern).__name__}",
            )
        if pattern == "":
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name="roster_globs",
                reason="globs must not be empty strings",
            )


# --- internals ------------------------------------------------------------


def _load_validate_file(
    resolver_scripts_dir: str,
) -> Callable[[str, str], tuple[Any, ...]]:
    """Lazily import `validate_file` across the tree boundary (ADR-402).

    The resolver scripts directory is placed on `sys.path` and `validate_file`
    is imported by bare name. Performed once per interpreter — the result is
    cached at module scope alongside the resolved scripts dir that produced
    it. A bad `resolver_scripts_dir` makes the import raise `ImportError`,
    which is allowed to propagate (ADR-404). A second `evaluate` call with a
    DIFFERENT resolved scripts dir raises `RuntimeError` rather than silently
    returning the first cache entry — the manifest is single-source (NFR-2),
    so a divergence is a configuration bug worth surfacing."""
    global _validate_file_cache
    scripts_dir = str(Path(resolver_scripts_dir).expanduser().resolve())
    if _validate_file_cache is not None:
        cached_dir, cached_callable = _validate_file_cache
        if cached_dir != scripts_dir:
            raise RuntimeError(
                "roster-validation cache mismatch: this process already "
                f"loaded validate_file from {cached_dir!r}; a second call "
                f"with resolver_scripts_dir resolving to {scripts_dir!r} is "
                "a manifest-divergence bug (NFR-2 single-source invariant)."
            )
        return cached_callable
    added = scripts_dir not in sys.path
    if added:
        sys.path.insert(0, scripts_dir)
    imported = False
    try:
        from _roster_validator import validate_file  # cross-tree (ADR-402)

        imported = True
    finally:
        # A failed import must not leave a stale directory on `sys.path`
        # for the interpreter's lifetime — that would pollute every other
        # bare-name import. Roll the insertion back by INDEX (we inserted at
        # position 0; `pop(0)` is correct regardless of any concurrent path
        # mutation that would mislead a value-match `remove`), then let the
        # `ImportError` propagate (ADR-404).
        if added and not imported:
            if sys.path and sys.path[0] == scripts_dir:
                sys.path.pop(0)
    _validate_file_cache = (scripts_dir, validate_file)
    return validate_file


def _is_roster_file(
    target: Path,
    root: Path,
    roster_globs: list[str],
) -> bool:
    """ADR-406 path-scoping match.

    `target` and `root` are already-resolved absolute paths (canonicalised by
    the caller). `roster_globs` patterns are relative to `root`. Require the
    target to sit inside `root`, then test its `root`-relative form against each
    glob (`PurePath.match` semantics)."""
    if not target.is_relative_to(root):
        return False
    relative = target.relative_to(root)
    return any(relative.match(pattern) for pattern in roster_globs)


def _result_from_violations(
    violations: tuple,
    file_path: str,
) -> PredicateResult:
    """Map a `validate_file` result tuple to a `PredicateResult` (ADR-405).

    After the v2.6.0 roster schema migration, `validate_file` returns
    `tuple[Violation, ...]` where every `Violation.kind` is one of
    `ViolationKind.UNPARSEABLE` or `ViolationKind.SCHEMA_VIOLATION` — both
    block. Collisions are no longer returned per-file; they are surfaced as
    `CollisionAdvisory` records at roster-activation time. The predicate
    therefore treats every returned violation as blocking and re-derives no
    severity from message text."""
    context: dict[str, Any] = {
        "file_path": file_path,
        "violations": [_violation_data(v) for v in violations],
    }
    if not violations:
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="active"
        )
    # "first" is the first violation in `validate_file`'s emission order
    # (deterministic — sorted paths, document-order entries); ADR-405 asks
    # only that `reason` name *a* first blocking violation, not a particular
    # sort, so this is a display convenience, not a contract.
    first = violations[0]
    reason = (
        f"{len(violations)} blocking roster violation(s); "
        f"first: {first.code} — {first.message}"
    )
    # `passed=False` ⇒ `pass_kind` omitted (resolves to None — §5.4 invariant).
    return PredicateResult(passed=False, reason=reason, context=context)


def _violation_data(violation: Any) -> dict[str, str]:
    """A `Violation` as a plain dict, so `context` carries data not cross-tree
    objects. `kind` is a `ViolationKind` enum — serialise its string value."""
    return {
        "kind": violation.kind.value,
        "code": violation.code,
        "file_path": violation.file_path,
        "message": violation.message,
        "location": violation.location,
    }


def _vacuous(reason: str) -> PredicateResult:
    """A vacuous pass — the `gvm_hooks`-native way to record 'this rule did not
    apply' (ADR-406); auditable and distinct from an active pass."""
    return PredicateResult(passed=True, reason=reason, context={}, pass_kind="vacuous")
