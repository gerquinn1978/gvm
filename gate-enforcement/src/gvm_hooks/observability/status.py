"""Status report + three-condition exit code — P6-C05.

Implements observability ADR-OB-004 §4.2 + ADR-RT-012 + the GE-N11 contract.

`main(...)` returns a `StatusReport` value object carrying:
- `totals`: outcome counts in the queried window
- `blocked_skills`: registered skills whose folder is missing BOTH
  `SKILL.rules.toml` AND `SKILL.no-rules` (the BLOCKED tri-state per
  ADR-RT-008b)
- `enabled_roots_missing`: config `enabled_roots` paths that do not
  resolve on disk
- `exit_code`: the three-condition exit per ADR-RT-012 + TC-GE-N11-01..04

The CLI surface (`python -m gvm_hooks status ...`) is owned by P6-C06-min;
this module ships the pure data API.

Config-reading rationale: the status command must REPORT missing enabled_roots
rather than raise on them, so it cannot use `config.load_config` (which
fail-closes on missing paths per ADR-RT-008c). Instead, this module reads the
raw TOML and walks `enabled_roots` independently.

Spec note: `specs/implementation-guide.md` §2.2 P6-C05 row says
`outcome ∈ {error, block}` for condition (a). The canonical contract per
ADR-OB-004 + ADR-RT-012 line 532 + TC-GE-N11-01..04 uses `error` ONLY. This
module follows the ADR + test cases. The impl-guide drift is recorded in the
chunk handover's Surfaced Requirements.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType

from gvm_hooks._global_rules import GLOBAL_SKILL_ID, load_global_rules
from gvm_hooks._paths import (
    UTF8_BOM,
    default_audit_path,
    default_config_path,
    default_global_rules_path,
    default_registry_path,
)
from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES
from gvm_hooks.audit.query import iter_records
from gvm_hooks.errors import ManifestError
from gvm_hooks.manifest import load_manifest
from gvm_hooks.registry import Registry, load_registry
from gvm_hooks.skill_resolution import SKILL_NO_RULES_FILENAME, SKILL_RULES_FILENAME


# --- Public dataclasses --------------------------------------------------


@dataclass(frozen=True, slots=True)
class BlockedSkill:
    """A registered skill whose folder is missing both manifest and opt-out marker."""

    skill_id: str
    path: str
    last_seen: str


@dataclass(frozen=True, slots=True)
class ErrorRecordSummary:
    """A summary of one `outcome=error` audit record — fields the CLI displays.

    Added by P6-C06-min as an upstream fix to P6-C05 (rule 17 — backward
    modification recorded forward). TC-GE-N11-01 mandates that the CLI stdout
    contain the offending error record's `reason` field; carrying the summaries
    in `StatusReport` avoids re-querying the audit log in the CLI handler.
    """

    skill_id: str | None
    rule_name: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class GlobalRulesStatus:
    """Status of the framework-shipped global rules manifest (ADR-RT-018 §6).

    P41-C03. `present` is whether `global.rules.toml` exists in the GVM home;
    `rule_count`/`rule_names` describe its [[rules]]; `active_overrides` are the
    global rule names that at least one registered skill overrides by declaring
    a per-skill rule of the same name (per-skill wins — ADR-RT-018 §5). When the
    manifest is absent (or present-but-invalid) the counts are zero/empty —
    `status` is informational and never raises on a malformed manifest.
    """

    present: bool
    rule_count: int
    rule_names: tuple[str, ...]
    active_overrides: tuple[str, ...]

    @classmethod
    def absent(cls) -> GlobalRulesStatus:
        return cls(present=False, rule_count=0, rule_names=(), active_overrides=())


@dataclass(frozen=True, slots=True)
class StatusReport:
    """Output of `status.main()` — pure data; CLI formatting lives in P6-C06-min."""

    since: str
    totals: Mapping[str, int]
    blocked_skills: tuple[BlockedSkill, ...]
    enabled_roots_missing: tuple[str, ...]
    # Per-error summaries for the CLI's "offending record's reason" display
    # (TC-GE-N11-01). Empty when totals["error"] == 0. Added P6-C06-min.
    error_records: tuple[ErrorRecordSummary, ...] = ()
    # Populated by drift.py (later Phase 6 chunk per impl-guide §2A); always
    # () in P6-C05's slice. The field is declared here so consumers (P6-C06-min
    # CLI handler, --json formatter per §5.3) have a stable shape now.
    hash_drift_skills: tuple[str, ...] = ()
    # P41-C03 (ADR-RT-018 §6): global rules manifest presence + overrides.
    # Defaulted so existing constructors (and tests) need no change.
    global_rules: GlobalRulesStatus = field(default_factory=GlobalRulesStatus.absent)
    exit_code: int = 0


# --- Duration grammar (R13 I-4) ------------------------------------------

# Anchored intrinsically (\A...\Z) so future callers using `.match` or
# `.search` cannot accept `"24h-junk"` — anchoring is a property of the
# pattern, not a contract on the caller.
_DURATION_PATTERN = re.compile(r"\A([1-9]\d*)([smhd])\Z")
_DURATION_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


# Module-level invariant (pass-2 I-1): the hyphen→underscore transliteration
# must be injective over `KNOWN_OUTCOMES`. A future enum-extension PR that
# introduced two values colliding under the transliteration (e.g. `error-x`
# alongside `error_x`) would silently merge their counts in `_aggregate_totals`
# without test failure. This assert fails fast at import time so the
# regression surfaces in CI, not in production observability.
assert len({name.replace("-", "_") for name in KNOWN_OUTCOMES}) == len(
    KNOWN_OUTCOMES
), (
    "KNOWN_OUTCOMES collision under hyphen→underscore transliteration "
    "(P6-C05 status totals invariant)"
)


def _parse_duration(value: str) -> int:
    """Parse a duration string like `30m`, `24h`, `7d` to seconds.

    Grammar: `<positive-int><s|m|h|d>` — no whitespace, no decimals, no zero,
    no negative, no uppercase units, no compound durations.

    Raises:
        ValueError: any deviation from the grammar.
    """
    if not isinstance(value, str) or not value:
        raise ValueError(f"duration must be a non-empty string, got {value!r}")
    match = _DURATION_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError(
            f"duration {value!r} does not match grammar `<int>(s|m|h|d)` "
            "(e.g. `30m`, `24h`, `7d`)"
        )
    quantity, unit = match.groups()
    return int(quantity) * _DURATION_UNIT_SECONDS[unit]


# --- Internal helpers ----------------------------------------------------


def _resolve_path(arg: Path | None, default_factory) -> Path:
    return arg if arg is not None else default_factory()


def _aggregate(
    audit_path: Path, since_ts: str
) -> tuple[dict[str, int], tuple[ErrorRecordSummary, ...]]:
    """Iterate audit records once, returning (totals, error_record_summaries).

    See `_aggregate_totals` (kept as a thin wrapper for backwards
    compatibility) for the closed-enum + boundary-guard rationale. Single-pass
    aggregation avoids a second iteration in the CLI handler.
    """
    totals: dict[str, int] = {_outcome_key(name): 0 for name in KNOWN_OUTCOMES}
    error_summaries: list[ErrorRecordSummary] = []
    if not audit_path.exists():
        return totals, ()
    for record in iter_records(audit_path, since_ts=since_ts):
        outcome = record.get("outcome")
        if not isinstance(outcome, str):
            continue
        key = _outcome_key(outcome)
        if key not in totals:
            continue
        totals[key] += 1
        if outcome == "error":
            reason = record.get("reason")
            error_summaries.append(
                ErrorRecordSummary(
                    skill_id=record.get("skill_id")
                    if isinstance(record.get("skill_id"), str)
                    else None,
                    rule_name=record.get("rule_name")
                    if isinstance(record.get("rule_name"), str)
                    else None,
                    reason=reason if isinstance(reason, str) else "",
                )
            )
    return totals, tuple(error_summaries)


def _aggregate_totals(audit_path: Path, since_ts: str) -> dict[str, int]:
    """Backward-compat wrapper preserving the original signature for tests."""
    totals, _ = _aggregate(audit_path, since_ts)
    return totals


def _outcome_key(outcome: str) -> str:
    """Transliterate hyphens to underscores for JSON identifier hygiene (§5.3)."""
    return outcome.replace("-", "_")


def _detect_blocked_skills(registry: Registry) -> tuple[BlockedSkill, ...]:
    """A skill is BLOCKED iff its folder has neither manifest nor no-rules marker.

    Per ADR-RT-008b tri-state: a skill folder is in (rules / no-rules / BLOCKED).
    BLOCKED = the registered manifest_path's parent directory is missing BOTH
    files. Iteration order follows the registry's `skills` mapping iteration
    order, which is the JSON load order from `registered-skills.json` (a
    `MappingProxyType` over the parsed dict).
    """
    blocked: list[BlockedSkill] = []
    for skill_id, entry in registry.skills.items():
        # P41-C02 (ADR-RT-018): the <global> pseudo-skill is a framework-owned
        # cross-cutting manifest (~/.claude/gvm/global.rules.toml), not a skill
        # folder — it has no SKILL.rules.toml / .no-rules sibling and can never
        # be "BLOCKED" in the ADR-RT-008b tri-state sense. Skip it so a
        # registered global manifest is not mis-reported as a blocked skill.
        if skill_id == GLOBAL_SKILL_ID:
            continue
        folder = entry.manifest_path.parent
        has_manifest = (folder / SKILL_RULES_FILENAME).exists()
        has_opt_out = (folder / SKILL_NO_RULES_FILENAME).exists()
        if not has_manifest and not has_opt_out:
            blocked.append(
                BlockedSkill(
                    skill_id=skill_id,
                    path=folder.as_posix(),
                    last_seen=entry.last_seen_ts,
                )
            )
    return tuple(blocked)


def _detect_missing_enabled_roots(config_path: Path) -> tuple[str, ...]:
    """Read raw config TOML and return enabled_roots entries that don't exist.

    The status command MUST report missing enabled_roots, not raise on them.
    This bypasses `config.load_config`'s fail-closed validation (ADR-RT-008c).

    File missing or unreadable → empty tuple (a missing config is a separate
    failure surface; startup validation in `runtime.dispatch` handles that).
    Malformed TOML → empty tuple (same rationale — diagnose, don't compound).
    """
    if not config_path.exists():
        return ()
    try:
        raw = config_path.read_bytes()
    except OSError:
        return ()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    try:
        doc = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return ()
    raw_roots = doc.get("enabled_roots")
    if not isinstance(raw_roots, list):
        return ()
    missing: list[str] = []
    for entry in raw_roots:
        if not isinstance(entry, str) or not entry:
            continue
        expanded = Path(entry).expanduser()
        if not expanded.exists():
            missing.append(expanded.as_posix())
    return tuple(missing)


def _detect_global_rules(
    global_rules_path: Path, registry: Registry
) -> GlobalRulesStatus:
    """Report the global manifest's presence, rules, and active per-skill
    overrides (ADR-RT-018 §6). Informational — never raises.

    `active_overrides` are global rule names also declared by at least one
    registered (non-`<global>`) skill: under composition the per-skill rule
    wins and the global one is suppressed (ADR-RT-018 §5). Each skill manifest
    is loaded best-effort; a skill whose manifest is missing/corrupt/opted-out
    is skipped (its absence cannot create an override).
    """
    if not global_rules_path.exists():
        return GlobalRulesStatus.absent()
    try:
        manifest = load_global_rules(global_rules_path)
    except ManifestError:
        # Present but invalid — report presence with no usable rules rather
        # than raise (status is informational; malformed manifests surface as
        # fail-closed at dispatch, not here).
        return GlobalRulesStatus(
            present=True, rule_count=0, rule_names=(), active_overrides=()
        )
    if manifest is None:  # raced deletion between exists() and load
        return GlobalRulesStatus.absent()

    global_names = tuple(r.name for r in manifest.rules)
    global_name_set = set(global_names)

    overridden: set[str] = set()
    for skill_id, entry in registry.skills.items():
        if skill_id == GLOBAL_SKILL_ID:
            continue  # the global manifest cannot override itself
        try:
            skill_manifest = load_manifest(entry.manifest_path, skill_id=skill_id)
        except (ManifestError, OSError, FileNotFoundError):
            continue  # missing / corrupt / opted-out skill — no override
        for rule in skill_manifest.rules:
            if rule.name in global_name_set:
                overridden.add(rule.name)

    return GlobalRulesStatus(
        present=True,
        rule_count=len(global_names),
        rule_names=global_names,
        active_overrides=tuple(sorted(overridden)),
    )


def _since_ts(now: datetime, seconds: int) -> str:
    """Render the lower-bound timestamp in the same wire format as audit records.

    Format: ISO-8601 UTC with ms precision and `Z` suffix (observability §5.1).
    """
    cutoff = now - timedelta(seconds=seconds)
    return cutoff.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# --- Public entry point --------------------------------------------------


def main(
    *,
    since: str = "24h",
    exit_on_error: bool = False,
    audit_path: Path | None = None,
    registry_path: Path | None = None,
    config_path: Path | None = None,
    global_rules_path: Path | None = None,
    now: datetime | None = None,
) -> StatusReport:
    """Produce a status report + three-condition exit code.

    Args:
        since: Duration string per the grammar (`30s` / `30m` / `24h` / `7d`).
            Default `"24h"`. Raises `ValueError` on invalid grammar.
        exit_on_error: If True, exit_code follows the three-condition contract.
            If False, exit_code is always 0 (informational mode).
        audit_path: Override for `_paths.default_audit_path()` (testability).
        registry_path: Override for `_paths.default_registry_path()`.
        config_path: Override for `_paths.default_config_path()`.
        now: Override for `datetime.now(timezone.utc)` (deterministic tests).

    Returns:
        A frozen `StatusReport`.

    Raises:
        ValueError: `since` doesn't match the duration grammar.

    Three-condition exit (when `exit_on_error=True`):
        exit_code == 0 iff ALL of:
          (a) zero `error` outcomes in the window
          (b) zero BLOCKED-state skills
          (c) every enabled_roots entry exists on disk
    """
    seconds = _parse_duration(since)
    now_dt = now if now is not None else datetime.now(timezone.utc)
    # Defensive boundary (McConnell): a naive datetime would render a
    # wire-format-divergent timestamp (no `Z` suffix) and silently mis-filter
    # against the audit log's tz-aware ISO strings. Reject at the boundary.
    if now_dt.tzinfo is None:
        raise ValueError("`now` must be timezone-aware UTC, got naive datetime")
    since_ts = _since_ts(now_dt, seconds)

    resolved_audit = _resolve_path(audit_path, default_audit_path)
    resolved_registry = _resolve_path(registry_path, default_registry_path)
    resolved_config = _resolve_path(config_path, default_config_path)

    resolved_global = _resolve_path(global_rules_path, default_global_rules_path)

    totals, error_records = _aggregate(resolved_audit, since_ts)
    registry = load_registry(resolved_registry)
    blocked = _detect_blocked_skills(registry)
    missing_roots = _detect_missing_enabled_roots(resolved_config)
    global_rules = _detect_global_rules(resolved_global, registry)

    if exit_on_error:
        has_error = totals.get("error", 0) > 0
        has_blocked = bool(blocked)
        has_missing_root = bool(missing_roots)
        exit_code = 1 if (has_error or has_blocked or has_missing_root) else 0
    else:
        exit_code = 0

    return StatusReport(
        since=since,
        totals=MappingProxyType(totals),
        blocked_skills=blocked,
        enabled_roots_missing=missing_roots,
        error_records=error_records,
        hash_drift_skills=(),
        global_rules=global_rules,
        exit_code=exit_code,
    )
