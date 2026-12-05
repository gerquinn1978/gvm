"""Shared predicate primitives — declarative `PredicateSchema` mechanism
(runtime-substrate ADR-RT-015).

Six built-in predicates re-declared the same config-validation primitives
independently: tool-string membership, match-block shape, regex
compilability, path-source resolution, args-context path matching.
ADR-CC-006 additionally required `validate_config` and `evaluate` to
re-guard the same rejection axes — author discipline alone proved
fragile (P4-C01c pass-2 review found 7 axes that needed re-guarding
when pass-1 had enumerated one).

This module encodes the contract once, declaratively. Each predicate
exports a module-level `SCHEMA: PredicateSchema = PredicateSchema(...)`
constant naming its accepted keys, optional keys, and validation axes.
`_shared.validate_config(config, schema=SCHEMA)` and
`_shared.reguard(config, schema=SCHEMA)` derive both code paths from
the same axis tuple — ADR-CC-006 symmetry holds by construction
(Fowler: refactor away the need for the check) rather than by author
discipline.

The shared layer raises `ConfigError` with `rule_name=None` (the schema
does not know which rule instance triggered it). The existing
`manifest.py::load` wrapper catches the `ConfigError` and re-raises as
a `ManifestError` that injects the rule name at the f-string level;
wire-format invariance for downstream consumers (stage-4 error surface,
test assertions) is preserved.

Authoring decision rule: if a check gates whether `evaluate` runs at
all (rejects the config before any scanning), it belongs in the
schema. If it changes how `evaluate` runs (drives scan logic,
pass-kind selection), it stays imperative on the predicate. Mixed
cases (e.g. cross-axis constraints — "key B is required when key A is
present") layer on top of the schema delegate in the predicate's own
`validate_config`.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, NamedTuple

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError


# --- Canonical constants --------------------------------------------


#: Claude Code's user-surfaced tool set, per rule-authoring §P-TOOLSEQ
#: sentence template. The host adapter (ADR-RT-003) surfaces these
#: names verbatim on `CanonicalEvent.tool_name`; predicate config
#: strings must match exactly.
_RECOGNISED_TOOLS: frozenset[str] = frozenset(
    {"Read", "Write", "Edit", "Bash", "Glob", "Grep", "Agent"}
)


#: Canonical order of keys inside `context.args` that may hold a file
#: path. Search is first-string-valued-hit-wins. The order is stable:
#: Claude Code's tool input names the path arg consistently per tool
#: (Read/Write/Edit use `file_path`; Glob/Grep variants use `path`;
#: NotebookEdit uses `notebook_path`).
_PATH_ARG_KEYS: tuple[str, ...] = ("file_path", "path", "notebook_path")


# --- Schema primitives ----------------------------------------------


_ConstraintKind = Literal[
    "required",
    "tool",
    "match-block",
    "regex",
    "non-empty-string",
    "int-positive",
    "prefix",
    "enum",
]


class Axis(NamedTuple):
    """A single rejection axis for a predicate's config.

    The (field_name, constraint_kind, sub_key, prefix) tuple is the
    canonical axis identifier ADR-RA-012 L2 compares. Equality is
    tuple-based.

    constraint_kind values:
    - ``"required"``: ``field_name`` must be present in config.
    - ``"tool"``: ``config[field_name]`` must be a string in
      ``_RECOGNISED_TOOLS``.
    - ``"match-block"``: ``config[field_name]`` must be a ``Mapping``;
      if it contains the key named by ``sub_key``, that sub-value
      must be a string.
    - ``"regex"``: ``config[field_name][sub_key]`` must be a string
      compilable as a Python regex.
    - ``"non-empty-string"``: ``config[field_name]`` must be a non-empty
      string. (P4-C01e-prep extension.)
    - ``"int-positive"``: ``config[field_name]`` must be an int
      (rejecting ``bool``) ≥ 1. (P4-C01e-prep extension; backfills the
      P4-C01d I-3 imperative guard into the schema.)
    - ``"prefix"``: ``config[field_name]`` must be a string starting
      with the literal in the axis's ``prefix`` field. (P4-C01e-prep
      extension.)
    - ``"enum"``: ``config[field_name]`` must be a string in the
      axis's ``choices`` tuple. (P4-C02 extension — closed-set string
      constraint for fields like ``side-effect`` ``expected_change``.)

    For ``required``/``tool``/``non-empty-string``/``int-positive`` axes,
    ``sub_key`` is ``None``. For ``match-block``/``regex`` axes,
    ``sub_key`` names the inner key inside the match block (e.g.
    ``"path_regex"``). For ``prefix`` axes, ``prefix`` carries the
    literal prefix string the value must start with. For ``enum`` axes,
    ``choices`` carries the permitted closed set.
    """

    field_name: str
    constraint_kind: _ConstraintKind
    sub_key: str | None
    prefix: str | None = None
    choices: tuple[str, ...] | None = None


_CrossAxisKind = Literal["must-differ", "xor-one-of", "at-most-one-of"]


class CrossAxis(NamedTuple):
    """A rejection axis that spans two or more named config fields.

    Distinct from ``Axis`` because the constraint cannot be evaluated
    against a single field in isolation. (P4-C01e-prep extension.)

    kind values:
    - ``"must-differ"``: every pair of named fields in ``field_names``
      must hold pairwise-distinct values. Equality between any two
      raises ``ConfigError``. **Partial-presence semantics:** when
      only ONE of the named fields is present in config, the pairwise
      loop has nothing to compare and the check silently passes
      (asserts equality-when-both-present, not joint-presence). For
      the canonical use case (``paired_file`` ``primary_suffix`` vs
      ``pair_suffix``, where both are `required_keys`) partial-presence
      is unreachable — the required-key pass fires first. For schemas
      applying ``must-differ`` to optional fields, pair this with a
      separate required-key axis or ``"xor-one-of"`` to demand joint
      presence.
    - ``"xor-one-of"``: exactly one of the named fields must be
      present in config. Zero or more-than-one raises ``ConfigError``.
      Use when the fields are jointly REQUIRED-but-mutually-exclusive
      (e.g. the path-form keys on ``content-shape`` — one form must be
      chosen).
    - ``"at-most-one-of"``: zero or one of the named fields may be
      present; two or more raises ``ConfigError``. Use for an OPTIONAL
      mutually-exclusive pair where absence is legal — the canonical
      use case is a deprecated-alias pair ``(canonical, deprecated)``
      (path-glob-semantics ADR-PG-004): supplying both is ambiguous
      intent, supplying neither is legal (the feature is optional).
      Distinct from ``xor-one-of`` precisely because zero-present must
      NOT raise (Brooks — one name, one operation: the both-keys guard
      is honestly named, not an overloaded ``xor-one-of``).

    ``id`` is the short identifier surfaced in the raised
    ``ConfigError.field_name`` (e.g. ``"primary_suffix vs pair_suffix"``
    for a must-differ violation).
    """

    field_names: tuple[str, ...]
    kind: _CrossAxisKind
    id: str


@dataclasses.dataclass(frozen=True)
class PredicateSchema:
    """Declarative config-validation contract for a predicate.

    Every predicate module exports its schema as the module-level
    constant ``SCHEMA: PredicateSchema = PredicateSchema(...)``. This
    is the canonical attribute name the lint mechanism
    (rule-authoring ADR-RA-012 L1/L3) looks up.

    Construction is immutable (``frozen=True``); the schema is
    declarative data, not behaviour.
    """

    predicate_type: str
    required_keys: frozenset[str]
    optional_keys: frozenset[str]
    axes: tuple[Axis, ...]
    #: P4-C01e-prep extension. Cross-field constraints walked AFTER per-Axis
    #: dispatch. Default empty for backwards-compat with schemas declared
    #: before the extension (tool_sequence, session_presence).
    cross_axes: tuple[CrossAxis, ...] = ()

    @property
    def accepted_keys(self) -> frozenset[str]:
        """Union of required + optional keys. Any config key not in
        this set raises ConfigError."""
        return self.required_keys | self.optional_keys


_MatchMode = Literal["fs-glob", "arg-match"]


class MatchDescriptor(NamedTuple):
    """Typed, parsed path-matching config (path-glob-semantics §5,
    ADR-PG-002; Alexis King — parse, don't validate).

    Predicate config is parsed once into this descriptor so ``evaluate``
    works only with the typed record and cannot re-inspect raw keys or
    confuse the two match modes (`fs-glob` vs `arg-match`). A frozen
    ``NamedTuple`` — the same declarative-schema convention as ``Axis``
    and ``PredicateSchema``.

    Fields:
    - ``mode``: which matching operation applies. P42-C01 constructs
      only ``"arg-match"`` descriptors; P42-C03 extends construction to
      ``"fs-glob"`` (the ``Literal`` already names both so the type need
      not change between chunks).
    - ``patterns``: the one-or-more patterns. A scalar config key is
      wrapped as a one-tuple; an absent key yields an empty tuple.
    - ``anchor``: ``fs-glob`` only — the filesystem anchor (``None``
      means cwd, resolved at match time). ``arg-match`` leaves this
      ``None`` (the candidate path is supplied per-match, not anchored).
    """

    mode: _MatchMode
    patterns: tuple[str, ...]
    anchor: Path | None = None


def arg_match(path: str, patterns: Sequence[str]) -> bool:
    """Relative-tolerant, segment-anchored payload-path matcher
    (path-glob-semantics ADR-PG-003).

    The single authoritative ``arg-match`` implementation (ADR-PG-002):
    both ``paired-file`` and ``triage-bypass`` route through it; no
    predicate calls ``fnmatch`` directly. Lifted verbatim from the
    proven ``triage_bypass._path_matches_denylist`` body (the
    legacy-equivalence security regression in
    ``tests/unit/test_arg_match_legacy_equivalence.py`` gates that the
    behaviour is byte-for-byte identical — ``triage-bypass`` is a
    security control, Anderson).

    A ``path`` is matched by a pattern when EITHER:
    - the pattern matches the candidate directly, OR
    - the pattern matches the candidate segment-anchored at a path
      boundary — retried with a leading ``**/`` prefix.

    So ``specs/*.md`` matches ``/a/b/specs/x.md`` (the absolute-path case
    that was silently dead on ``paired-file`` pre-P42) and does NOT match
    ``/a/my-specs/x.md`` (no ``/specs/`` boundary substring). Under stdlib
    ``fnmatch``, ``*`` is not path-separator-aware, so ``**/`` and ``*/``
    are equivalent prefixes; ``**/`` matches the lifted production code.
    ``fnmatchcase`` (not ``fnmatch``) keeps the match byte-exact and
    case-sensitive on every platform.

    SECURITY INVARIANT (path-glob-semantics §7): an empty ``path``
    returns ``False`` (fail-closed — a write event with no ``file_path``
    is NOT denylist-excluded, so the finding scan still runs). An empty
    ``patterns`` set returns ``False`` (zero-cost no-op).

    Path normalisation is the CALLER's responsibility, not the matcher's:
    ``fnmatch`` matches the literal candidate string, so ``..`` segments
    are NOT collapsed (``/a/../b/specs/x.md`` matches ``specs/*.md`` via
    the retry, the same as the legacy denylist did — equivalence is
    preserved). A caller that must defend against traversal should
    ``Path(candidate).resolve()`` before calling ``arg_match``.

    Every element of ``patterns`` must be a ``str``; a non-string element
    raises ``TypeError`` from ``fnmatch.fnmatchcase``. ``arg_match_descriptor``
    guarantees this for the predicate call sites; direct callers own the
    contract.
    """
    if not path or not patterns:
        return False
    for pattern in patterns:
        if fnmatch.fnmatchcase(path, pattern):
            return True
        if fnmatch.fnmatchcase(path, "**/" + pattern):
            return True
    return False


def arg_match_descriptor(value: str | Sequence[str] | None) -> MatchDescriptor:
    """Parse an ``arg-match`` config value into a typed ``MatchDescriptor``
    (ADR-PG-002; parse-don't-validate).

    Accepts the two cardinalities the arg-match predicates use plus the
    absent case:
    - a scalar string (``paired-file.primary_arg_glob``) → one-tuple;
    - a sequence of strings (``triage-bypass.arg_path_denylist``) → tuple;
    - ``None`` / absent → empty patterns (the predicate applies no
      arg-match filter).

    ``mode`` is fixed to ``"arg-match"`` and ``anchor`` to ``None`` —
    this descriptor variant never anchors to the filesystem.
    """
    if value is None:
        patterns: tuple[str, ...] = ()
    elif isinstance(value, str):
        patterns = (value,)
    else:
        patterns = tuple(value)
    return MatchDescriptor(mode="arg-match", patterns=patterns, anchor=None)


#: The three anchor-split trigger characters (``*``, ``?``, ``[``) —
#: a segment containing any of them stops the longest-metachar-free-prefix
#: split (path-glob-semantics ADR-PG-002). ``**`` is NOT listed separately
#: because it begins with ``*``; any segment containing ``*`` already stops
#: the split. Single source for the fs-glob anchor split AND the
#: predicate-layer "path_glob must contain a metachar" validation —
#: ``content_shape`` and ``artefact_existence`` repoint their local
#: ``_GLOB_METACHARS`` here (Hunt & Thomas, DRY).
FS_GLOB_METACHARS: frozenset[str] = frozenset("*?[")


def _split_fs_glob_anchor(pattern: str) -> tuple[Path, str]:
    """Split a glob into ``(anchor, remainder)`` (path-glob-semantics
    ADR-PG-002; lifted verbatim from the proven
    ``artefact_existence._split_glob``).

    Anchor is the longest leading prefix containing no glob
    metacharacters (``*``, ``?``, ``[``); the remainder is the rest.
    Symmetric with how ``pathlib`` itself parses globs. ``Path('.')``
    when the prefix is empty (a leading metachar segment such as
    ``*/x.md``). STUB (P2-C02): full skill-root resolution lands when
    the runtime injects the resolved skill root.

    The split is a pure string operation — it does NOT ``expanduser()``
    (the parser does, on the split anchor only).
    """
    parts = pattern.replace("\\", "/").split("/")
    for i, part in enumerate(parts):
        if any(c in FS_GLOB_METACHARS for c in part):
            anchor_str = "/".join(parts[:i])
            remainder = "/".join(parts[i:])
            anchor = Path(anchor_str) if anchor_str else Path(".")
            return anchor, remainder
    # No metacharacter found — treat whole thing as a literal anchor with empty pattern.
    return Path(pattern), ""


def fs_glob_descriptor(
    glob_pattern: str, *, expanduser_anchor: bool = False
) -> MatchDescriptor:
    """Parse an ``fs-glob`` config value (``path_glob``) into a typed
    ``MatchDescriptor`` (path-glob-semantics ADR-PG-002; Alexis King —
    parse, don't validate).

    Two cardinalities matching the two anchor strategies of the three
    fs-glob predicates:

    - ``expanduser_anchor=False`` (``content-shape`` / ``citation-extraction``):
      the full glob is resolved against the current working directory at
      match time. ``anchor`` is ``None`` (cwd, resolved in ``fs_glob``);
      ``patterns`` is the whole glob. ``~`` is NOT expanded — cwd-anchored
      ``Path.cwd().glob`` takes ``~`` literally, preserving the legacy
      behaviour.
    - ``expanduser_anchor=True`` (``artefact-existence``): the glob is split
      into ``(anchor, remainder)`` (``_split_fs_glob_anchor``) and the anchor
      is ``expanduser()``-resolved; ``patterns`` is the remainder. This is
      the only branch that expands ``~``.

    ``mode`` is fixed to ``"fs-glob"``.
    """
    if expanduser_anchor:
        anchor, remainder = _split_fs_glob_anchor(glob_pattern)
        if not remainder:
            # A metachar-free glob splits to an empty remainder; `Path.glob("")`
            # raises an opaque stdlib ValueError. Reject at the parse boundary
            # with an informative message instead (Alexis King — make the
            # illegal descriptor unconstructable; ASR-1 fail-loud). Production
            # never reaches this: every fs-glob predicate's `validate_config`
            # already requires `path_glob` to contain a metacharacter and
            # routes literal paths through the `path` form. Review I-2 (P42-C03).
            raise ValueError(
                f"fs-glob pattern {glob_pattern!r} contains no glob "
                f"metacharacter ({sorted(FS_GLOB_METACHARS)}); it resolves to "
                f"an empty match pattern. Use a literal-path predicate form "
                f"(`path`) for metachar-free paths."
            )
        return MatchDescriptor(
            mode="fs-glob", patterns=(remainder,), anchor=anchor.expanduser()
        )
    if not glob_pattern or not any(c in FS_GLOB_METACHARS for c in glob_pattern):
        # Symmetric with the expanduser branch above (review I-6, R30). A
        # metachar-free or empty cwd glob resolves to a literal/empty pattern;
        # `Path.cwd().glob("")` raises an opaque stdlib ValueError. Reject at
        # the parse boundary with an informative message instead (Alexis King;
        # ASR-1 fail-loud). Production never reaches this — every fs-glob
        # predicate's `validate_config` requires a metacharacter and routes
        # literal paths through the `path` form.
        raise ValueError(
            f"fs-glob pattern {glob_pattern!r} contains no glob metacharacter "
            f"({sorted(FS_GLOB_METACHARS)}); cwd-anchored resolution would "
            f"resolve to an empty/literal pattern. Use a literal-path predicate "
            f"form (`path`) for metachar-free paths."
        )
    return MatchDescriptor(mode="fs-glob", patterns=(glob_pattern,), anchor=None)


def fs_glob(descriptor: MatchDescriptor) -> list[Path]:
    """The single authoritative ``fs-glob`` resolver (path-glob-semantics
    ADR-PG-002, ASR-3). ``content-shape`` / ``citation-extraction`` /
    ``artefact-existence`` all enumerate the filesystem through here; no
    predicate calls ``Path.glob`` inline after P42-C03 (Brooks: one
    operation, one implementation).

    Resolution:

    - ``descriptor.anchor is None`` → cwd-anchored: ``Path.cwd().glob(pattern)``.
      Results are absolute (cwd is absolute) and ``~`` is taken literally.
    - ``descriptor.anchor`` set → resolve relative to that anchor (already
      ``expanduser()``-resolved by ``fs_glob_descriptor``).

    Output is a **sorted** list of existing matched ``Path`` objects
    (path-glob-semantics §5). The descriptor's ``patterns`` is a one-tuple
    for every current fs-glob caller; the resolver iterates it for
    generality and sorts the union.
    """
    if descriptor.mode != "fs-glob":
        # Boundary-contract guard (review I-5, R30; Keeling/Clements). The
        # descriptor carries its mode; a wrong-mode descriptor reaching this
        # resolver is a programming error, not a config error — fail loud
        # rather than silently glob the wrong patterns.
        raise ValueError(
            f"fs_glob requires a 'fs-glob' MatchDescriptor; got mode "
            f"{descriptor.mode!r}. arg-match patterns must go through arg_match."
        )
    base = descriptor.anchor if descriptor.anchor is not None else Path.cwd()
    matched: list[Path] = []
    for pattern in descriptor.patterns:
        matched.extend(base.glob(pattern))
    return sorted(matched)


def reject_deprecated_keys(
    config: Mapping[str, Any],
    deprecated_map: Mapping[str, str],
    *,
    predicate_type: str,
) -> None:
    """Fail closed if a deprecated alias key reaches ``evaluate``
    (path-glob-semantics ADR-PG-004; ASR-1 fail-loud).

    The manifest loader normalises deprecated keys to their canonical names at
    load (ADR-PG-004). ``evaluate`` therefore reads ONLY the canonical key
    (Brooks — one contract). A deprecated key surviving to ``evaluate`` means
    the loader was bypassed (a direct ``evaluate`` call); silently honouring a
    bare deprecated key is impossible (evaluate never reads it) and silently
    IGNORING it would disable an optional filter without warning — the
    "silently dead" outcome ASR-1 forbids, and for the security-relevant
    ``triage-bypass`` denylist a fail-OPEN (Anderson). Raise instead.

    Call this in ``evaluate`` immediately after ``reguard``. The
    ``at-most-one-of`` cross-axis already rejects supplying BOTH keys; this
    closes the deprecated-key-ONLY direct-evaluate path. Production traffic
    always flows through the loader, so this only fires on a bypass.
    """
    for deprecated, canonical in deprecated_map.items():
        if deprecated in config:
            raise ConfigError(
                predicate_type=predicate_type,
                field_name=deprecated,
                reason=(
                    f"deprecated key {deprecated!r} reached evaluate; it must "
                    f"be normalised to {canonical!r} by the manifest loader "
                    f"(load_manifest / validate_config bypassed?)"
                ),
            )


def canonicalise_config(
    config: Mapping[str, Any],
    deprecated_map: Mapping[str, str],
) -> tuple[dict[str, Any], list[str]]:
    """Rewrite deprecated config keys to their canonical names
    (path-glob-semantics ADR-PG-004 deprecation-alias normalisation).

    Pure: returns a NEW dict (the input ``config`` is never mutated) plus the
    list of deprecated keys that were present and renamed, in
    ``deprecated_map`` iteration order. The caller owns the I/O — it emits the
    stderr deprecation warning(s) from the returned list (Fowler — keep the
    side effect at the edge; this core is testable in isolation).

    Each entry ``deprecated -> canonical`` in ``deprecated_map``: when
    ``deprecated`` is present in ``config``, its value is moved to
    ``canonical`` and the deprecated key is dropped, so downstream consumers
    (``evaluate``) see only the canonical contract (Brooks).

    Invariant precondition: this is called AFTER the predicate's
    ``validate_config`` (which enforces the ``at-most-one-of`` cross-axis on
    each ``(canonical, deprecated)`` pair). So at most one of the pair is
    present here. Defensively, if the canonical key is ALSO present (a caller
    bypassed validation), the canonical value is kept and the deprecated key
    is dropped without clobbering — but ``validate_config`` is the real guard,
    and a hand-built both-keys config is caught by ``reguard`` at evaluate.
    """
    out = dict(config)
    renamed: list[str] = []
    for deprecated, canonical in deprecated_map.items():
        if deprecated not in out:
            continue
        renamed.append(deprecated)
        if canonical in out:
            # Both present (validation bypassed) — keep canonical, drop the
            # deprecated key rather than overwrite. Do not silently merge.
            del out[deprecated]
        else:
            out[canonical] = out.pop(deprecated)
    return out, renamed


# --- Named shared validators (callable per-axis) --------------------
#
# These are exposed for predicates whose validation logic does not fit
# cleanly into the schema's four constraint_kinds (cross-axis
# constraints, type coercion rules, etc.). The schema-driven
# entrypoints below dispatch to these same functions internally.


def validate_tool(value: Any, *, field_name: str, predicate_type: str) -> None:
    """Raise ConfigError unless `value` is a recognised Claude Code tool string."""
    if not isinstance(value, str):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be a string; got {type(value).__name__}",
        )
    if value not in _RECOGNISED_TOOLS:
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=(
                f"{value!r} is not a recognised Claude Code tool "
                f"(one of {sorted(_RECOGNISED_TOOLS)})"
            ),
        )


def validate_match_block(
    value: Any,
    *,
    field_name: str,
    regex_key: str,
    predicate_type: str,
) -> None:
    """Raise ConfigError unless `value` is a Mapping; the sub-key, if
    present, must be a string. (Empty mapping is legal — degrades to
    "match anything".)"""
    if not isinstance(value, Mapping):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be a mapping; got {type(value).__name__}",
        )
    if regex_key not in value:
        return  # Empty match block is legal.
    inner = value[regex_key]
    if not isinstance(inner, str):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=f"{field_name}.{regex_key}",
            reason=f"must be a string; got {type(inner).__name__}",
        )


def compile_match(
    block: Mapping[str, Any] | None,
    *,
    regex_key: str,
    field_name: str,
    predicate_type: str,
) -> re.Pattern[str] | None:
    """Return the compiled regex for a match block, or None if the
    block is absent / missing the regex key / non-mapping.

    Raises ConfigError when the regex key IS present but is not a
    compilable pattern. Canonicalises P4-C01c session_presence
    behaviour (feedback_no_silent_allows): malformed regex is a typed
    config error, not a silent "match nothing" / "match anything"
    degradation. This is a *behaviour change* from the legacy
    `tool_sequence._compile_match` (which returned None on
    `re.error`) — but `validate_config` rejects malformed regex
    before `evaluate` runs, so the change is a defensive backstop,
    not a user-visible semantic shift.
    """
    if not isinstance(block, Mapping):
        return None
    raw = block.get(regex_key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        # validate_match_block would have rejected this; reaching here
        # implies a caller bypassed validation. Surface the typed error.
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=f"{field_name}.{regex_key}",
            reason=f"must be a string; got {type(raw).__name__}",
        )
    try:
        return re.compile(raw)
    except re.error as exc:
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=f"{field_name}.{regex_key}",
            reason=f"not a compilable regex: {exc}",
        ) from exc


def resolve_source_paths(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> tuple[Path, ...]:
    """Resolve the source file(s) named by the three ADR-RA-007 path
    forms. Returns a ``tuple[Path, ...]``.

    Intended single home for path-form resolution, but the P4-C01e
    migration of `citation_extraction._resolve_source_paths` and
    `content_shape._resolve_source_paths` onto this helper has NOT yet
    landed — both predicates still carry their own functionally-identical
    private copies (which return ``list[Path]``, not this ``tuple``). A
    mechanical lift onto this helper must reconcile that return-type
    difference. The migration is tracked as a forward note for a future
    chunk (P42-C04 §`_resolve_source_paths consolidation`). C03 routed only
    this helper's `path_glob` branch through `_shared.fs_glob` (ADR-PG-002).

    Path forms (precedence order — the first form present in config wins):

    - ``path_in_payload``: dotted lookup into ``event.args``. The
      runtime flattens ``tool_input.*`` into ``args.*``; the predicate
      reads the leaf segment of the dotted key.
    - ``path``: a single literal path; ``Path(raw).expanduser()`` applied.
    - ``path_glob``: glob resolved against cwd; returns sorted matches.

    Empty payload / non-string payload returns an empty tuple. Non-existent
    glob matches return an empty tuple. The caller decides pass/fail.
    """
    if "path_in_payload" in config:
        dotted = config["path_in_payload"]
        leaf = dotted.rsplit(".", 1)[-1]
        raw = event.args.get(leaf) if event.args is not None else None
        if not isinstance(raw, str) or raw == "":
            return ()
        return (Path(raw).expanduser(),)

    if "path" in config:
        raw_path = config["path"]
        return (Path(raw_path).expanduser(),)

    if "path_glob" in config:
        # Route through the single fs-glob resolver (ADR-PG-002, ASR-3):
        # `_shared` must hold exactly one fs-glob implementation. Cwd-anchored,
        # behaviour-identical to the prior `sorted(Path.cwd().glob(pattern))`.
        return tuple(fs_glob(fs_glob_descriptor(config["path_glob"])))

    return ()


def validate_non_empty_string(
    value: Any, *, field_name: str, predicate_type: str
) -> None:
    """Raise ConfigError unless `value` is a non-empty string."""
    if not isinstance(value, str):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be a string; got {type(value).__name__}",
        )
    if not value:
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason="must be non-empty",
        )


def validate_int_positive(value: Any, *, field_name: str, predicate_type: str) -> None:
    """Raise ConfigError unless `value` is an int (rejecting bool) ≥ 1.

    `bool` is a subclass of `int` in Python — `True == 1`, `False == 0`.
    A bare `isinstance(value, int)` check would silently admit `True`
    as a "window of 1". Reject explicitly.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be an int; got {type(value).__name__}",
        )
    if value < 1:
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be ≥ 1; got {value}",
        )


def validate_prefix(
    value: Any, *, field_name: str, prefix: str, predicate_type: str
) -> None:
    """Raise ConfigError unless `value` is a string starting with `prefix`."""
    if not isinstance(value, str):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be a string; got {type(value).__name__}",
        )
    if not value.startswith(prefix):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must start with {prefix!r}; got {value!r}",
        )


def validate_enum(
    value: Any, *, field_name: str, choices: tuple[str, ...], predicate_type: str
) -> None:
    """Raise ConfigError unless `value` is a string in `choices`."""
    if not isinstance(value, str):
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=f"must be a string; got {type(value).__name__}",
        )
    if value not in choices:
        raise ConfigError(
            predicate_type=predicate_type,
            field_name=field_name,
            reason=(f"must be one of {list(choices)!r}; got {value!r}"),
        )


def args_match_path(
    record: Mapping[str, Any],
    path_re: re.Pattern[str],
) -> bool:
    """True iff ``record.context.args`` contains a string-valued
    path-shaped arg whose value matches ``path_re.search``.

    Searches `_PATH_ARG_KEYS` in canonical order; first string-valued
    hit decides. Records without a usable args mapping return False
    (non-match — does not raise).
    """
    context = record.get("context")
    if not isinstance(context, Mapping):
        return False
    args = context.get("args")
    if not isinstance(args, Mapping):
        return False
    for key in _PATH_ARG_KEYS:
        value = args.get(key)
        if isinstance(value, str) and path_re.search(value):
            return True
    return False


# --- Schema-driven entrypoints --------------------------------------


def validate_config(config: Mapping[str, Any], *, schema: PredicateSchema) -> None:
    """Walk the schema and raise ConfigError on the first axis violation.

    Order:

    1. Required-key presence — every key in ``schema.required_keys`` must
       be in ``config``. The first missing key (in iteration order over
       the schema's axes filtered to required) raises.
    2. Unknown-key rejection — any key in ``config`` not in
       ``schema.accepted_keys`` raises. ``sorted(extras)[0]`` is named in
       the ConfigError for determinism (multi-extra cases would otherwise
       depend on dict iteration order).
    3. Per-axis dispatch — iterate ``schema.axes`` in declaration order
       and apply the constraint named by ``constraint_kind``. Axes whose
       ``field_name`` is absent from config are skipped (the required-key
       pass above already raised for absent required keys; absent optional
       keys are legal).
    4. Cross-axis dispatch (P4-C01e-prep extension) — iterate
       ``schema.cross_axes`` in declaration order and apply each
       ``CrossAxis`` constraint. Cross-axes walk AFTER per-Axis dispatch
       so simpler single-axis violations surface first (a predicate
       author seeing a `must-differ` error has reason to trust that
       individual field-shape errors are already absent).
    """
    # 1. Required-key presence — iterate schema.axes for deterministic order.
    for axis in schema.axes:
        if axis.constraint_kind == "required":
            if axis.field_name not in config:
                raise ConfigError(
                    predicate_type=schema.predicate_type,
                    field_name=axis.field_name,
                    reason="missing required key",
                )

    # 2. Unknown-key rejection.
    extras = set(config) - schema.accepted_keys
    if extras:
        offender = sorted(extras)[0]
        raise ConfigError(
            predicate_type=schema.predicate_type,
            field_name=offender,
            reason=f"unknown config key(s): {sorted(extras)}",
        )

    # 3. Per-axis dispatch (non-required constraints).
    for axis in schema.axes:
        if axis.constraint_kind == "required":
            continue  # Handled above.
        if axis.field_name not in config:
            continue  # Optional and absent.
        value = config[axis.field_name]
        _dispatch_axis(axis, value, schema.predicate_type)

    # 4. Cross-axis dispatch (P4-C01e-prep extension).
    for cross_axis in schema.cross_axes:
        _dispatch_cross_axis(
            cross_axis, config, schema.predicate_type, bypass_hint=False
        )


def reguard(config: Mapping[str, Any], *, schema: PredicateSchema) -> None:
    """Defensive backstop for callers that bypassed ``validate_config``.

    Mirrors ``validate_config`` over the FULL axis set — required-key
    presence, unknown-key rejection, and per-axis structural dispatch.
    For required-key axes and unknown-key rejection, the raised
    ConfigError's ``reason`` is suffixed ``"(validate_config not
    called?)"`` so a manifest-load failure and a runtime-bypass failure
    produce distinguishable diagnostics (ADR-CC-006 contract symmetry —
    the *same* axes raise on *both* paths; the reason text identifies
    which path raised).

    P4-C01e session-presence migration surfaced a parallel-site gap on
    the P4-C01d reguard implementation: the original docstring claimed
    unknown-key rejection was not mirrored because the manifest loader
    would have caught it — but that reasoning only holds when
    `validate_config` was actually called. The whole point of `reguard`
    is the bypass case where it WAS NOT. session_presence's existing
    test `test_evaluate_unknown_key_raises_config_error` correctly
    demanded the symmetric guard (typo'd optional key like
    `anchor_arg_matcher` for `anchor_arg_match` would silently widen
    the filter to "match anything" — a silent allow per
    `feedback_no_silent_allows`). Mirroring unknown-key rejection here
    fixes session_presence AND the latent tool_sequence parallel site
    by construction.
    """
    # Required-key presence.
    for axis in schema.axes:
        if axis.constraint_kind == "required":
            if axis.field_name not in config:
                raise ConfigError(
                    predicate_type=schema.predicate_type,
                    field_name=axis.field_name,
                    reason="missing required key (validate_config not called?)",
                )

    # Unknown-key rejection (parallel-site fix surfaced by P4-C01e).
    extras = set(config) - schema.accepted_keys
    if extras:
        offender = sorted(extras)[0]
        raise ConfigError(
            predicate_type=schema.predicate_type,
            field_name=offender,
            reason=(
                f"unknown config key(s): {sorted(extras)} (validate_config not called?)"
            ),
        )

    # Per-axis structural dispatch with bypass-hint suffix appended to
    # any raised ConfigError so a runtime-bypass failure is
    # distinguishable from a manifest-load failure (ADR-CC-006
    # diagnostic-distinguishability convention).
    for axis in schema.axes:
        if axis.constraint_kind == "required":
            continue
        if axis.field_name not in config:
            continue  # Optional and absent.
        value = config[axis.field_name]
        try:
            _dispatch_axis(axis, value, schema.predicate_type)
        except ConfigError as exc:
            raise ConfigError(
                predicate_type=exc.predicate_type,
                field_name=exc.field_name,
                reason=(exc.reason or "") + " (validate_config not called?)",
            ) from exc

    # Cross-axis dispatch (P4-C01e-prep extension) with bypass-hint suffix.
    for cross_axis in schema.cross_axes:
        _dispatch_cross_axis(
            cross_axis, config, schema.predicate_type, bypass_hint=True
        )


def _dispatch_axis(axis: Axis, value: Any, predicate_type: str) -> None:
    """Apply the named constraint to a config value. Raises ConfigError
    on violation; returns silently on pass."""
    kind = axis.constraint_kind
    if kind == "tool":
        validate_tool(value, field_name=axis.field_name, predicate_type=predicate_type)
        return
    if kind == "match-block":
        if axis.sub_key is None:
            raise AssertionError(
                f"match-block axis on {axis.field_name!r} requires sub_key"
            )
        validate_match_block(
            value,
            field_name=axis.field_name,
            regex_key=axis.sub_key,
            predicate_type=predicate_type,
        )
        return
    if kind == "regex":
        if axis.sub_key is None:
            raise AssertionError(f"regex axis on {axis.field_name!r} requires sub_key")
        # Re-use compile_match for its parse+raise behaviour; we
        # discard the returned pattern (validation only).
        compile_match(
            value if isinstance(value, Mapping) else None,
            regex_key=axis.sub_key,
            field_name=axis.field_name,
            predicate_type=predicate_type,
        )
        return
    if kind == "non-empty-string":
        validate_non_empty_string(
            value, field_name=axis.field_name, predicate_type=predicate_type
        )
        return
    if kind == "int-positive":
        validate_int_positive(
            value, field_name=axis.field_name, predicate_type=predicate_type
        )
        return
    if kind == "prefix":
        if axis.prefix is None:
            raise AssertionError(
                f"prefix axis on {axis.field_name!r} requires the Axis.prefix field"
            )
        validate_prefix(
            value,
            field_name=axis.field_name,
            prefix=axis.prefix,
            predicate_type=predicate_type,
        )
        return
    if kind == "enum":
        if axis.choices is None:
            raise AssertionError(
                f"enum axis on {axis.field_name!r} requires the Axis.choices field"
            )
        validate_enum(
            value,
            field_name=axis.field_name,
            choices=axis.choices,
            predicate_type=predicate_type,
        )
        return
    raise AssertionError(  # pragma: no cover — exhaustive over _ConstraintKind
        f"unhandled constraint_kind on axis {axis.field_name!r}: {kind!r}"
    )


def _dispatch_cross_axis(
    cross_axis: CrossAxis,
    config: Mapping[str, Any],
    predicate_type: str,
    *,
    bypass_hint: bool,
) -> None:
    """Apply a cross-axis constraint to the config. Raises ConfigError
    on violation; returns silently on pass.

    ``bypass_hint=True`` is set by ``reguard``; appends the
    ``(validate_config not called?)`` suffix to the raised reason text
    (ADR-CC-006 distinguishable diagnostics convention).
    """
    suffix = " (validate_config not called?)" if bypass_hint else ""
    if cross_axis.kind == "must-differ":
        present = {
            name: config[name] for name in cross_axis.field_names if name in config
        }
        # Pairwise inequality — first equal pair raises.
        names = list(present)
        for i, a in enumerate(names):
            for b in names[i + 1 :]:
                if present[a] == present[b]:
                    raise ConfigError(
                        predicate_type=predicate_type,
                        field_name=cross_axis.id,
                        reason=(
                            f"{a!r} and {b!r} must differ "
                            f"(both {present[a]!r}) — degenerate{suffix}"
                        ),
                    )
        return
    if cross_axis.kind == "xor-one-of":
        present_names = [name for name in cross_axis.field_names if name in config]
        if len(present_names) != 1:
            raise ConfigError(
                predicate_type=predicate_type,
                field_name=cross_axis.id,
                reason=(
                    f"exactly one of {list(cross_axis.field_names)!r} must be "
                    f"set; got {present_names!r}{suffix}"
                ),
            )
        return
    if cross_axis.kind == "at-most-one-of":
        present_names = [name for name in cross_axis.field_names if name in config]
        if len(present_names) > 1:
            raise ConfigError(
                predicate_type=predicate_type,
                field_name=cross_axis.id,
                reason=(
                    f"at most one of {list(cross_axis.field_names)!r} may be "
                    f"set; got {present_names!r}{suffix}"
                ),
            )
        return
    raise AssertionError(  # pragma: no cover — exhaustive over _CrossAxisKind
        f"unhandled cross_axis kind on {cross_axis.id!r}: {cross_axis.kind!r}"
    )
