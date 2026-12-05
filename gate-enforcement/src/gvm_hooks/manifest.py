"""Full SKILL.rules.toml schema validator — P2-C02.

Wholesale-replaces the P1-C04 stub (Fowler Replace Algorithm).

Validates per ADR-RA-001 (top-level + per-rule schema) and ADR-RT-010
(fail-fast across the load path). Every spec violation raises
`ManifestError` (P2-C01) with a discriminating message naming the rule
+ field + expected value.

Out of scope (deferred):
- `[[tail_check]]` internal schema validation → P7-C09
  (cross-skill-contracts.md ADR-CS-001 §5.1; per shared rule 29 this
  module accepts any tail_check count and passes through unvalidated).
- Custom-predicate loading (`custom:<dotted.path>` import resolution) →
  P5-C03. The in-process REGISTRY is the sole source of truth for
  registered types; a `custom:` prefix is not yet recognised.

Closed by P4-C07b (2026-05-22) — was previously deferred to P5-C03:
- `predicate.type` registry-based existence check — `_validate_predicate`
  now consults `gvm_hooks.predicates.REGISTRY` and raises `ManifestError`
  on an unregistered type.
- `predicate.config` per-predicate schema check — `_validate_predicate`
  now invokes the registered predicate's `validate_config(config)` and
  wraps any raised `ConfigError` in a `ManifestError` naming the rule +
  field + reason.
"""

from __future__ import annotations

import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from gvm_hooks._types import (
    AssertionSpec,
    PredicateSpec,
    Rule,
    RuleManifest,
    TailCheckSpec,
)
from gvm_hooks.assertions import REGISTRY as _ASSERTION_REGISTRY
from gvm_hooks.baselines import is_baseline_capture_trigger
from gvm_hooks.errors import ConfigError, ManifestError, PromotionBlockedError
from gvm_hooks.predicates import REGISTRY as _PREDICATE_REGISTRY
from gvm_hooks.predicates import _shared as _predicate_shared
from gvm_hooks._paths import UTF8_BOM

# Forward import for type-only references (avoids the registry/config import
# cost in the dispatch hot path; check_promotion_guard accepts whatever
# matches the Registry / Config shape via duck typing).
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from gvm_hooks.config import Config
    from gvm_hooks.registry import Registry


# Per-artefact schema; the three artefacts (registered-skills.json,
# config.toml, SKILL.rules.toml) version INDEPENDENTLY. R10 I-3:
# do NOT consolidate — a future bump in one schema must not propagate.
_SUPPORTED_SCHEMA_VERSIONS: frozenset[int] = frozenset({1})

_ENFORCEMENTS: frozenset[str] = frozenset({"block", "warn"})

_ON_ERRORS: frozenset[str] = frozenset({"fail-closed", "continue"})

#: Process-lifetime dedup set for deprecation-alias warnings (ADR-PG-004).
#: load_manifest runs once per hook dispatch, so an un-throttled per-rule
#: warning would storm stderr every event. Keyed (manifest path, rule name,
#: deprecated key) — one warning per distinct deprecation per process.
_EMITTED_DEPRECATION_WARNINGS: set[tuple[str, str, str]] = set()

_FAILURE_MODES: frozenset[str] = frozenset(
    {
        "silent-skip",
        "schema-discipline",
        "triage-bypass",
        "protocol-drift",
        "attribution-loss",
        "contract-drift",
        "coverage-gap",
        "other",
    }
)

# Recognised event grammar per ADR-RA-003. Centralised in
# host_adapter.claude_code per GE-N5; restated here as the validator's
# stage-4 hardcoded set (the values are stable; P7-C01 may centralise
# the lookup but the strings themselves don't change).
_HOOK_KINDS: frozenset[str] = frozenset({"PreToolUse", "PostToolUse", "Stop"})

# Tools the manifest may attach to a HookKind. Stop has no tool. The
# Tool subset is the Claude Code built-in tool surface; the recognised
# set lives canonically in host_adapter.claude_code (P7-C01) but the
# stage-4 validator uses a hardcoded mirror so it can fail-fast without
# importing the host adapter (which would couple the validator to a
# specific host). This mirror covers only the BUILT-IN tools — dynamic
# MCP tool names (`mcp__<server>__<tool>`) are accepted separately in
# `_validate_event`, matching the host adapter's open-tool-set policy.
_HOOK_TOOLS: frozenset[str] = frozenset(
    {
        "Read",
        "Write",
        "Edit",
        "Bash",
        "Glob",
        "Grep",
        "Agent",
        "TaskCreate",
        "WebFetch",
        "WebSearch",
        "NotebookEdit",
    }
)

# Required and optional per-rule fields per ADR-RA-001.
_RULE_REQUIRED_FIELDS: tuple[str, ...] = (
    "name",
    "event",
    "enforcement",
    "failure_mode",
    "gated_artefact_or_tool",
)


def load_manifest(
    path: Path, *, skill_id: str, raw: bytes | None = None
) -> RuleManifest:
    """Parse + validate `path` and return a fully-populated `RuleManifest`.

    `raw`: pre-read manifest bytes. When provided, `path` is used for
    error messages only and is NOT re-opened. Callers that hold a
    `_platform` lock on an open handle MUST pass the bytes read through
    that handle — a second open of the path under a Windows mandatory
    lock cannot read the locked region (R34 C-1; the same single-handle
    contract as `audit/query.iter_records`).

    Raises:
        FileNotFoundError: `path` does not exist (only when `raw` is None).
        ManifestError: any TOML or schema violation (with discriminating
            message naming the rule + field + expected).
    """
    if raw is None:
        raw = path.read_bytes()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ManifestError(
            f"{path}: file is not valid UTF-8 ({exc.reason} at byte {exc.start})"
        ) from exc
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        # tomllib's TOMLDecodeError str() includes "(at line N, column M)" —
        # carry it verbatim rather than reach for non-standard attrs.
        raise ManifestError(f"{path}: malformed TOML: {exc}") from exc

    schema_version = _validate_schema_version(doc, path)
    rules = _validate_rules(doc, path)
    tail_checks = _parse_tail_checks(doc, path)
    _check_baseline_capture_reachability(rules, tail_checks, path)

    return RuleManifest(
        skill_id=skill_id,
        schema_version=schema_version,
        rules=rules,
        tail_checks=tail_checks,
    )


# --- Top-level validators -------------------------------------------


def _validate_schema_version(doc: dict[str, Any], path: Path) -> int:
    if "schema_version" not in doc:
        raise ManifestError(f"{path}: missing required top-level key 'schema_version'")
    value = doc["schema_version"]
    if not isinstance(value, int) or isinstance(value, bool):
        raise ManifestError(
            f"{path}: 'schema_version' must be an integer; "
            f"got {type(value).__name__} ({value!r})"
        )
    if value not in _SUPPORTED_SCHEMA_VERSIONS:
        raise ManifestError(
            f"{path}: unknown 'schema_version' {value!r}; "
            f"supported: {sorted(_SUPPORTED_SCHEMA_VERSIONS)} "
            f"(ADR-RT-010 — do not best-effort)"
        )
    return value


def _validate_rules(doc: dict[str, Any], path: Path) -> tuple[Rule, ...]:
    if "rules" not in doc:
        raise ManifestError(f"{path}: missing required top-level key 'rules'")
    raw_rules = doc["rules"]
    if not isinstance(raw_rules, list):
        raise ManifestError(
            f"{path}: 'rules' must be an array of inline tables; "
            f"got {type(raw_rules).__name__}"
        )
    if not raw_rules:
        # Per ADR-RA-001 line 73: name the marker so authors know the alternative.
        raise ManifestError(
            f"{path}: 'rules' array is empty — remove the file or add a "
            f"SKILL.no-rules marker instead"
        )

    rules = tuple(
        _validate_rule(entry, path, index=i) for i, entry in enumerate(raw_rules)
    )
    _check_unique_rule_names(rules, path)
    return rules


_TAIL_CHECK_REQUIRED_FIELDS: tuple[str, ...] = ("name", "artefact", "assertion")
_ASSERTION_REQUIRED_FIELDS: tuple[str, ...] = ("type", "config")

# Growth-style assertions need a baseline captured at first PreToolUse.
# `content-shape` and `paired-files` are stateless (they read the current
# filesystem at Stop) and do NOT require a baseline — paired-files globs
# the project root and stats the current files (P7-C08 "read current FS at
# Stop" resolution). Only `file-line-count` (with `baseline="session_start"`)
# needs a baseline. The set lives here rather than in `assertions/` because
# the reachability check runs at manifest-load before assertion modules are
# dispatched — keeping the source close to the check site avoids a forward
# import.
_GROWTH_STYLE_ASSERTION_TYPES: frozenset[str] = frozenset(
    {"file-line-count"}
)


def _parse_tail_checks(doc: dict[str, Any], path: Path) -> tuple[TailCheckSpec, ...]:
    """Validate + parse the `[[tail_check]]` array (P7-C09).

    Replaces P2-C02's `_passthrough_tail_checks` silent allow (forward-
    note §P7-C09 #1). The full schema lives in cross-skill-contracts
    §5.1; this is the structural enforcement.
    """
    raw = doc.get("tail_check", [])
    if not isinstance(raw, list):
        raise ManifestError(
            f"{path}: 'tail_check' must be an array of inline tables; "
            f"got {type(raw).__name__}"
        )
    parsed = tuple(
        _validate_tail_check(entry, path, index=i) for i, entry in enumerate(raw)
    )
    _check_unique_tail_check_names(parsed, path)
    return parsed


def _validate_tail_check(entry: Any, path: Path, *, index: int) -> TailCheckSpec:
    if not isinstance(entry, dict):
        raise ManifestError(
            f"{path}: tail_check[{index}] must be an inline table; "
            f"got {type(entry).__name__}"
        )

    label = entry.get("name", f"tail_check[{index}]")

    for field in _TAIL_CHECK_REQUIRED_FIELDS:
        if field not in entry:
            raise ManifestError(
                f"{path}: tail_check {label!r} missing required field {field!r}"
            )

    name = entry["name"]
    if not isinstance(name, str) or not name:
        raise ManifestError(
            f"{path}: tail_check[{index}] field 'name' must be a non-empty string"
        )

    artefact = entry["artefact"]
    if not isinstance(artefact, str) or not artefact:
        raise ManifestError(
            f"{path}: tail_check {name!r} field 'artefact' must be a non-empty "
            f"string (relative-to-cwd path)"
        )

    description = entry.get("description")
    if description is not None and not isinstance(description, str):
        raise ManifestError(
            f"{path}: tail_check {name!r} field 'description' must be a string "
            f"or omitted; got {type(description).__name__}"
        )

    assertion = _validate_assertion(entry["assertion"], path, tail_check_name=name)

    return TailCheckSpec(
        name=name,
        artefact=Path(artefact),
        description=description,
        assertion=assertion,
    )


def _validate_assertion(
    entry: Any, path: Path, *, tail_check_name: str
) -> AssertionSpec:
    if not isinstance(entry, dict):
        raise ManifestError(
            f"{path}: tail_check {tail_check_name!r} 'assertion' must be an "
            f"inline table; got {type(entry).__name__}"
        )
    for field in _ASSERTION_REQUIRED_FIELDS:
        if field not in entry:
            raise ManifestError(
                f"{path}: tail_check {tail_check_name!r} assertion missing "
                f"required field {field!r}"
            )
    a_type = entry["type"]
    if not isinstance(a_type, str) or not a_type:
        raise ManifestError(
            f"{path}: tail_check {tail_check_name!r} 'assertion.type' must be "
            f"a non-empty string"
        )
    a_config = entry["config"]
    if not isinstance(a_config, dict):
        raise ManifestError(
            f"{path}: tail_check {tail_check_name!r} 'assertion.config' must be "
            f"an inline table; got {type(a_config).__name__}"
        )

    # Registry check — assertion.type must be registered. Mirrors the
    # predicate.type check in `_validate_predicate`.
    if a_type not in _ASSERTION_REGISTRY:
        raise ManifestError(
            f"{path}: tail_check {tail_check_name!r} unknown assertion type "
            f"{a_type!r}; registered: {sorted(_ASSERTION_REGISTRY)}"
        )

    # Per-assertion config validation — call the module's validate_config.
    module = _ASSERTION_REGISTRY[a_type]
    try:
        module.validate_config(a_config)
    except ConfigError as exc:
        raise ManifestError(
            f"{path}: tail_check {tail_check_name!r} assertion config invalid "
            f"for {a_type!r}: {exc}"
        ) from exc

    return AssertionSpec(
        type=a_type,
        config=MappingProxyType(dict(a_config)),
    )


def _check_unique_tail_check_names(
    specs: tuple[TailCheckSpec, ...], path: Path
) -> None:
    seen: set[str] = set()
    for spec in specs:
        if spec.name in seen:
            raise ManifestError(f"{path}: duplicate tail_check name {spec.name!r}")
        seen.add(spec.name)


def _check_baseline_capture_reachability(
    rules: tuple[Rule, ...],
    tail_checks: tuple[TailCheckSpec, ...],
    path: Path,
) -> None:
    """§5.1 'Baseline absent at Stop' fail-fast check.

    If any tail-check is growth-style (needs a baseline) AND no rule has
    an event that triggers baseline capture, the manifest is rejected at
    load time per ADR-RT-010 fail-fast discipline.

    The reachability check delegates to ``baselines.is_baseline_capture_trigger``
    (single source of truth) so the manifest validator and the runtime
    trigger cannot disagree — see code-review-012 IMP-2 (Brooks/Fagan:
    one concept, one site).

    Raises ``ConfigError`` (not ``ManifestError``) so consumers can
    distinguish "structurally well-formed but unreachable" from "schema-
    invalid" — matches cross-skill-contracts §5.1 wording.
    """
    growth_specs = tuple(
        spec
        for spec in tail_checks
        if spec.assertion.type in _GROWTH_STYLE_ASSERTION_TYPES
    )
    if not growth_specs:
        return

    has_capture_trigger = any(
        is_baseline_capture_trigger(rule.event) for rule in rules
    )
    if has_capture_trigger:
        return

    failing_names = sorted(spec.name for spec in growth_specs)
    raise ConfigError(
        predicate_type="tail_check",
        field_name=None,
        reason=(
            f"{path}: manifest declares growth-style tail-check(s) "
            f"{failing_names} but no PreToolUse rule precedes them; "
            f"baseline cannot be captured (cross-skill-contracts §5.1 — "
            f"Baseline absent at Stop)"
        ),
    )


# --- Per-rule validators --------------------------------------------


def _validate_rule(entry: Any, path: Path, *, index: int) -> Rule:
    if not isinstance(entry, dict):
        raise ManifestError(
            f"{path}: rule[{index}] must be an inline table; got {type(entry).__name__}"
        )

    rule_label = entry.get("name", f"rule[{index}]")

    for field in _RULE_REQUIRED_FIELDS:
        if field not in entry:
            raise ManifestError(
                f"{path}: rule {rule_label!r} missing required field {field!r}"
            )
        value = entry[field]
        if not isinstance(value, str) or not value:
            raise ManifestError(
                f"{path}: rule {rule_label!r} field {field!r} must be a non-empty string"
            )

    name = entry["name"]
    event = entry["event"]
    enforcement = entry["enforcement"]
    failure_mode = entry["failure_mode"]
    gated_artefact_or_tool = entry["gated_artefact_or_tool"]

    _validate_event(event, name=name, path=path)

    if enforcement not in _ENFORCEMENTS:
        raise ManifestError(
            f"{path}: rule {name!r} field 'enforcement' must be one of "
            f"{sorted(_ENFORCEMENTS)}; got {enforcement!r}"
        )

    if failure_mode not in _FAILURE_MODES:
        raise ManifestError(
            f"{path}: rule {name!r} field 'failure_mode' must be one of "
            f"{sorted(_FAILURE_MODES)}; got {failure_mode!r}"
        )

    on_error = entry.get("on_error", "fail-closed")
    if on_error not in _ON_ERRORS:
        raise ManifestError(
            f"{path}: rule {name!r} field 'on_error' must be one of "
            f"{sorted(_ON_ERRORS)}; got {on_error!r}"
        )

    description = _validate_optional_str(entry, "description", name=name, path=path)
    source_section = _validate_optional_str(
        entry, "source_section", name=name, path=path
    )

    predicate = _validate_predicate(entry, name=name, path=path)

    return Rule(
        name=name,
        event=event,
        predicate=predicate,
        enforcement=enforcement,  # type: ignore[arg-type]  # validated above
        on_error=on_error,  # type: ignore[arg-type]  # validated above
        failure_mode=failure_mode,  # type: ignore[arg-type]  # validated above
        gated_artefact_or_tool=gated_artefact_or_tool,
        description=description,
        source_section=source_section,
    )


def _validate_event(event: str, *, name: str, path: Path) -> None:
    """Enforce ADR-RA-003 grammar: `<HookKind>` or `<HookKind>:<Tool>`."""
    parts = event.split(":")
    if len(parts) == 1:
        kind = parts[0]
        if kind not in _HOOK_KINDS:
            raise ManifestError(
                f"{path}: rule {name!r} 'event' has unrecognised HookKind {kind!r}; "
                f"supported: {sorted(_HOOK_KINDS)}"
            )
        return
    if len(parts) == 2:
        kind, tool = parts
        if kind not in _HOOK_KINDS:
            raise ManifestError(
                f"{path}: rule {name!r} 'event' has unrecognised HookKind {kind!r}; "
                f"supported: {sorted(_HOOK_KINDS)}"
            )
        if kind == "Stop":
            # ADR-RA-003: `Stop` carries no tool component. Reject the
            # `Stop:<Tool>` cross-product at manifest load (stage 4) so
            # malformed rules never reach dispatch (P2-C02 forward note
            # → P2-C08 triage 2026-05-15: option 1).
            raise ManifestError(
                f"{path}: rule {name!r} 'event' must not carry a tool with 'Stop'; "
                f"got {event!r} (use bare 'Stop' \u2014 ADR-RA-003)"
            )
        if not tool:
            raise ManifestError(
                f"{path}: rule {name!r} 'event' has empty Tool component "
                f"(use bare {kind!r} for any-tool match)"
            )
        if "__" in tool:
            # MCP tool — name is `mcp__<server>__<tool>`, dynamic and not
            # enumerable in a closed allowlist. The host adapter (P7-C01)
            # accepts any non-empty tool name; the manifest validator must
            # not reject what the adapter would parse fine (R14 CR6-4).
            # ADR-RA-003 — recognised tool set is open for MCP names.
            return
        if tool not in _HOOK_TOOLS:
            raise ManifestError(
                f"{path}: rule {name!r} 'event' has unrecognised Tool {tool!r}; "
                f"supported: {sorted(_HOOK_TOOLS)} (or an 'mcp__<server>__<tool>' name)"
            )
        return
    raise ManifestError(
        f"{path}: rule {name!r} 'event' has wrong arity {event!r}; "
        f"expected '<HookKind>' or '<HookKind>:<Tool>'"
    )


def _validate_predicate(
    entry: dict[str, Any], *, name: str, path: Path
) -> PredicateSpec:
    if "predicate" not in entry:
        raise ManifestError(f"{path}: rule {name!r} missing required block 'predicate'")
    block = entry["predicate"]
    if not isinstance(block, dict):
        raise ManifestError(
            f"{path}: rule {name!r} 'predicate' must be an inline table; "
            f"got {type(block).__name__}"
        )
    if "type" not in block:
        raise ManifestError(
            f"{path}: rule {name!r} 'predicate' missing required field 'type'"
        )
    ptype = block["type"]
    if not isinstance(ptype, str) or not ptype:
        raise ManifestError(
            f"{path}: rule {name!r} 'predicate.type' must be a non-empty string; "
            f"got {ptype!r}"
        )
    config = block.get("config", {})
    if not isinstance(config, dict):
        raise ManifestError(
            f"{path}: rule {name!r} 'predicate.config' must be a table; "
            f"got {type(config).__name__}"
        )
    # Defensive boundary — predicates receive an immutable config view
    # (mirrors host_adapter._freeze_mapping; McConnell defensive at boundary).
    frozen: Mapping[str, Any] = MappingProxyType(dict(config))

    # P4-C07b stage-4 hardening (ADR-RT-010): registered-type existence +
    # per-predicate schema check. Both checks were deferred to "P5-C03" in
    # the P2-C02 docstring; re-targeted here when the predicate REGISTRY
    # became live with Slice B's citation-extraction landing.
    predicate = _PREDICATE_REGISTRY.get(ptype)
    if predicate is None:
        raise ManifestError(
            f"{path}: rule {name!r} 'predicate.type' is unknown predicate type "
            f"{ptype!r}; registered types: {sorted(_PREDICATE_REGISTRY)}"
        )
    try:
        predicate.validate_config(frozen)
    except ConfigError as exc:
        # Preserve the typed ConfigError's discriminating fields in the
        # ManifestError message — the practitioner reading the load failure
        # needs the predicate type, the field name, and the underlying reason
        # without unwrapping a chained exception. The original ConfigError
        # remains accessible via __cause__ for callers that introspect.
        # ADR-CC-006 lets ConfigError's structured fields be None when raised
        # via the positional message path; fall back to the registry-known
        # ptype and the exception's str() so a future predicate using the
        # positional form still produces an actionable message rather than
        # "None: field None — None".
        type_label = exc.predicate_type or ptype
        field_label = exc.field_name or "?"
        reason_label = exc.reason or str(exc)
        raise ManifestError(
            f"{path}: rule {name!r} predicate config invalid for "
            f"{type_label!r}: field {field_label!r} — {reason_label}"
        ) from exc

    # ADR-PG-004 deprecation-alias normalisation. validate_config has now
    # accepted the config AND its at-most-one-of cross-axis has rejected
    # supplying both a canonical key and its deprecated alias — so at most one
    # of each pair survives here. Rewrite any surviving deprecated key to its
    # canonical name so downstream consumers (evaluate) see one contract
    # (Brooks), and emit a stderr deprecation warning per renamed key naming
    # the rule + canonical replacement (no silent allows — ADR-PG-004 §3). A
    # predicate opts in by exporting a module-level DEPRECATED_KEYS map;
    # predicates without one are unaffected.
    deprecated_map = getattr(predicate, "DEPRECATED_KEYS", None)
    if deprecated_map:
        canonical_config, renamed = _predicate_shared.canonicalise_config(
            frozen, deprecated_map
        )
        for old_key in renamed:
            # Deduplicate within the process: load_manifest runs once per hook
            # dispatch (stage 4), so an un-throttled warning would storm stderr
            # on every event until the operator edits the manifest, drowning
            # real signal. Warn once per (file, rule, deprecated key); the text
            # names the file to edit.
            dedup_key = (str(path), name, old_key)
            if dedup_key in _EMITTED_DEPRECATION_WARNINGS:
                continue
            _EMITTED_DEPRECATION_WARNINGS.add(dedup_key)
            sys.stderr.write(
                f"warning: rule {name!r} predicate config uses deprecated key "
                f"{old_key!r}; use {deprecated_map[old_key]!r} instead "
                f"(normalised automatically — edit {path} to silence this).\n"
            )
        if renamed:
            # canonicalise_config always returns a fresh dict; when nothing was
            # renamed it is a no-op copy and is discarded here (the original
            # `frozen` is passed through). The allocation on the no-rename path
            # is cheap and intentional — guarding it would not be worth the
            # branch (review M-1, R30).
            frozen = MappingProxyType(canonical_config)

    return PredicateSpec(type=ptype, config=frozen)


def _validate_optional_str(
    entry: dict[str, Any], field: str, *, name: str, path: Path
) -> str | None:
    if field not in entry:
        return None
    value = entry[field]
    if not isinstance(value, str):
        raise ManifestError(
            f"{path}: rule {name!r} optional field {field!r} must be a string when present; "
            f"got {type(value).__name__}"
        )
    return value


def _check_unique_rule_names(rules: tuple[Rule, ...], path: Path) -> None:
    seen: set[str] = set()
    for r in rules:
        if r.name in seen:
            raise ManifestError(
                f"{path}: duplicate rule name {r.name!r} (rule names must be unique within a manifest)"
            )
        seen.add(r.name)


# --- Warn→block promotion guard (ADR-RT-017, P10-C02 / GE-34) ---------


def check_promotion_guard(
    manifest: RuleManifest,
    *,
    skill_id: str,
    registry: "Registry",
    config: "Config",
    manifest_path: Path,
) -> frozenset[tuple[str, str]]:
    """Refuse warn→block promotions while the visibility surface is not ready.

    Per ADR-RT-017: when a rule's enforcement transitions from a previously-
    recorded ``"warn"`` to ``"block"`` AND ``config.visibility["surface_ready"]``
    is not ``True``, raise ``PromotionBlockedError`` (fail-closed per
    ADR-RT-005). When the surface is ready, the rule's pair is added to the
    returned ``pending_promotion`` set; the dispatch caller drains the set
    into ``rule_enforcement_history`` after a successful stage-6 audit-write.

    First-time-block rules (no prior recorded history) are NOT a promotion —
    they are the initial state. Rules whose prior recorded enforcement matches
    the manifest's current enforcement are not promotions either.

    Returns a ``frozenset`` of ``(skill_id, rule_name)`` pairs that are valid
    promotions admitted by this load (empty when no rule was promoted).

    Raises:
        PromotionBlockedError: first detected promotion that the visibility
            guard refuses. The error is raised immediately on the first
            blocked promotion — earlier admitted promotions are discarded
            because the entire manifest-load is refused fail-closed (a
            partial admission would leave the runtime in an inconsistent
            state where the registry advances for some rules but not others
            in the same manifest).
    """
    skill = registry.skills.get(skill_id)
    history = skill.rule_enforcement_history if skill is not None else {}
    surface_ready = bool(config.visibility.get("surface_ready", False))

    pending: list[tuple[str, str]] = []
    for rule in manifest.rules:
        if rule.enforcement != "block":
            continue
        prior = history.get(rule.name)
        if prior != "warn":
            # Either no prior (initial-state) or prior=="block" (no-op).
            continue
        if not surface_ready:
            raise PromotionBlockedError(
                rule_name=rule.name,
                skill_id=skill_id,
                prior_enforcement="warn",
                proposed_enforcement="block",
                manifest_path=manifest_path,
            )
        pending.append((skill_id, rule.name))

    return frozenset(pending)
