"""`~/.claude/gvm/config.toml` loader + schema validator — P2-C03.

Validates per ADR-RT-008b/c. Mirrors the structure of `manifest.py`
(P2-C02): module-level frozenset enums, `_validate_*` helpers per
top-level field, discriminating messages naming `path:field:expected:got`.

Out of scope (deferred):
- `[drift]` table internal schema → owned by the future drift-detection
  chunk per shared rule 29; this module passes through as
  `MappingProxyType` without validating internal fields.
- Stage-0 wiring (calling `load_config` from the dispatch loop) → P2-C05.
- The first-seen-cwd-root warning (`seen_outside_roots`) → P2-C06.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from gvm_hooks.errors import ConfigError
from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks._paths import UTF8_BOM, default_config_path


# Canonical duration grammar — cross-cutting §4.5 (`<int>(s|m|h|d)`).
# Co-located here so config-load fails fast on malformed `lookback_duration`
# rather than deferring to visibility.collect's fail-open path. The
# observability.status module uses the same grammar; sync changes via BC-1b.
_DURATION_GRAMMAR = re.compile(r"^[1-9]\d*[smhd]$")


# Per-artefact schema; the three artefacts (registered-skills.json,
# config.toml, SKILL.rules.toml) version INDEPENDENTLY. R10 I-3:
# do NOT consolidate — a future bump in one schema must not propagate.
_SUPPORTED_SCHEMA_VERSIONS: frozenset[int] = frozenset({1})


@dataclass(frozen=True, slots=True)
class ContractsConfig:
    """Validated `[contracts]` sub-config (runtime-substrate ADR-RT-008b).

    The canonical default values + key names live in ADR-RT-008b `[contracts]`
    (single source per shared rule 29); this dataclass is the in-code authority
    `_polling.py` imports via `gvm_hooks.config` rather than restating numerics.

    `wait_extend_for_busy_producer_ms` is VALIDATED but NOT YET CONSUMED:
    P7-C10b ships basic-polling, so `_polling.py` reads only
    `wait_poll_interval_ms` + `wait_timeout_ms`. The busy-producer extension
    (the only consumer of `wait_extend_for_busy_producer_ms`) is deferred to
    P7-C10c — forward-note Finding C — because no code emits the
    `producer_session_started` record it keys on. The key is range-checked here
    (not silently dropped) so a spec-faithful three-key config does not hard-fail
    dispatch (McConnell barricade vs. footgun) and so P7-C10c only wires the
    consumption, not the schema.
    """

    wait_poll_interval_ms: int
    wait_timeout_ms: int
    wait_extend_for_busy_producer_ms: int


# Canonical ADR-RT-008b `[contracts]` defaults (single source for the runtime;
# the spec table documents the same values per shared rule 29).
CONTRACTS_DEFAULTS = ContractsConfig(
    wait_poll_interval_ms=250,
    wait_timeout_ms=30000,
    wait_extend_for_busy_producer_ms=60000,
)


@dataclass(frozen=True, slots=True)
class Config:
    """Parsed + validated `config.toml` payload.

    `enabled_roots` is the canonical tuple of expanded, on-disk-validated
    `Path` objects (tilde already resolved). `drift` is a read-only mapping
    of the raw `[drift]` table (or empty if absent); per shared rule 29,
    its internal schema is the drift chunk's responsibility. `contracts` is
    the closed-schema `[contracts]` sub-config (ADR-RT-008b), defaulted when
    the table is absent.
    """

    schema_version: int
    enabled_roots: tuple[Path, ...]
    drift: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    visibility: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    contracts: ContractsConfig = CONTRACTS_DEFAULTS


def load_config(path: Path) -> Config:
    """Parse + validate `path` and return a fully-populated `Config`.

    Raises:
        FileNotFoundError: `path` does not exist.
        ConfigError: any TOML or schema violation, with discriminating
            message naming `path:field:expected:got`. Disk-existence
            failures additionally embed the literal `repair-config`
            (TC-GE-N10-01) so the CLI can surface the remediation
            command verbatim from the exception text.
    """
    raw = path.read_bytes()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"{path}: file is not valid UTF-8 ({exc.reason} at byte {exc.start})"
        ) from exc
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        # tomllib's str(exc) embeds "(at line N, column M)" — carry verbatim.
        raise ConfigError(f"{path}: malformed TOML: {exc}") from exc

    schema_version = _validate_schema_version(doc, path)
    enabled_roots = _validate_enabled_roots(doc, path)
    drift = _validate_drift(doc, path)
    visibility = _validate_visibility(doc, path)
    contracts = _validate_contracts(doc, path)

    return Config(
        schema_version=schema_version,
        enabled_roots=enabled_roots,
        drift=drift,
        visibility=visibility,
        contracts=contracts,
    )


# --- Top-level validators -------------------------------------------


def _validate_schema_version(doc: dict[str, Any], path: Path) -> int:
    if "schema_version" not in doc:
        raise ConfigError(f"{path}: missing required top-level key 'schema_version'")
    value = doc["schema_version"]
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(
            f"{path}: 'schema_version' must be an integer; "
            f"got {type(value).__name__} ({value!r})"
        )
    if value not in _SUPPORTED_SCHEMA_VERSIONS:
        raise ConfigError(
            f"{path}: unknown 'schema_version' {value!r}; "
            f"supported: {sorted(_SUPPORTED_SCHEMA_VERSIONS)} "
            f"(ADR-RT-008b — do not best-effort)"
        )
    return value


def _validate_enabled_roots(doc: dict[str, Any], path: Path) -> tuple[Path, ...]:
    if "enabled_roots" not in doc:
        raise ConfigError(f"{path}: missing required top-level key 'enabled_roots'")
    raw = doc["enabled_roots"]
    if not isinstance(raw, list):
        raise ConfigError(
            f"{path}: 'enabled_roots' must be an array of strings; "
            f"got {type(raw).__name__}"
        )
    if not raw:
        raise ConfigError(
            f"{path}: 'enabled_roots' must contain at least one root path"
        )

    expanded: list[Path] = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, str) or not entry:
            raise ConfigError(
                f"{path}: 'enabled_roots[{index}]' must be a non-empty string; "
                f"got {type(entry).__name__} ({entry!r})"
            )
        expanded.append(Path(entry).expanduser())

    # Disk-existence check (ADR-RT-008c). Any missing entry → ConfigError
    # naming the broken path AND the literal `repair-config` so CLI can
    # surface the remediation pointer verbatim per TC-GE-N10-01.
    for index, expanded_path in enumerate(expanded):
        if not expanded_path.exists():
            raise ConfigError(
                f"{path}: 'enabled_roots[{index}]' path does not exist on disk: "
                f"{expanded_path.as_posix()}; "
                f"run `python -m gvm_hooks repair-config` to remove or fix it"
            )
        if not expanded_path.is_dir():
            raise ConfigError(
                f"{path}: 'enabled_roots[{index}]' is not a directory: "
                f"{expanded_path.as_posix()}; "
                f"run `python -m gvm_hooks repair-config` to remove or fix it"
            )

    return tuple(expanded)


def _validate_drift(doc: dict[str, Any], path: Path) -> Mapping[str, Any]:
    """Per shared rule 29: drift internal schema is owned by the
    drift-detection chunk. Validate top-level shape only; pass through
    as a read-only mapping."""
    if "drift" not in doc:
        return MappingProxyType({})
    raw = doc["drift"]
    if not isinstance(raw, dict):
        raise ConfigError(
            f"{path}: '[drift]' must be a table; got {type(raw).__name__}"
        )
    return MappingProxyType(dict(raw))


_VISIBILITY_KEYS: frozenset[str] = frozenset({"lookback_duration", "surface_ready"})


def _validate_visibility(doc: dict[str, Any], path: Path) -> Mapping[str, Any]:
    """Cross-cutting §4.5 — closed schema for the `[visibility]` table.

    Keys: `lookback_duration: str` (canonical duration grammar
    `<int>(s|m|h|d)`, see cross-cutting §4.5), `surface_ready: bool`
    (default false). Absent table → empty mapping; the visibility-collect
    path defaults the duration to "1h" when the key is absent. Unknown
    keys rejected — adding a key is a spec change. Malformed
    `lookback_duration` raises `ConfigError` at load time per cross-cutting
    §4.5 (fail-fast at startup beats silent fail-open at every visibility
    fire).
    """
    if "visibility" not in doc:
        return MappingProxyType({})
    raw = doc["visibility"]
    if not isinstance(raw, dict):
        raise ConfigError(
            f"{path}: '[visibility]' must be a table; got {type(raw).__name__}"
        )

    for key in raw:
        if key not in _VISIBILITY_KEYS:
            raise ConfigError(
                f"{path}: '[visibility]' has unknown key {key!r}; "
                f"supported: {sorted(_VISIBILITY_KEYS)}"
            )

    if "lookback_duration" in raw:
        lb = raw["lookback_duration"]
        if not isinstance(lb, str) or not lb:
            raise ConfigError(
                f"{path}: '[visibility].lookback_duration' must be a non-empty string; "
                f"got {type(lb).__name__} ({lb!r})"
            )
        if not _DURATION_GRAMMAR.fullmatch(lb):
            raise ConfigError(
                f"{path}: '[visibility].lookback_duration' {lb!r} does not match "
                f"canonical duration grammar `<int>(s|m|h|d)` "
                f"(e.g. `30m`, `1h`, `24h`, `7d`); see cross-cutting §4.5"
            )

    if "surface_ready" in raw:
        sr = raw["surface_ready"]
        if not isinstance(sr, bool):
            raise ConfigError(
                f"{path}: '[visibility].surface_ready' must be a boolean; "
                f"got {type(sr).__name__} ({sr!r})"
            )

    return MappingProxyType(dict(raw))


_CONTRACTS_KEYS: frozenset[str] = frozenset(
    {
        "wait_poll_interval_ms",
        "wait_timeout_ms",
        "wait_extend_for_busy_producer_ms",
    }
)


def _validate_contracts(doc: dict[str, Any], path: Path) -> ContractsConfig:
    """Closed schema for the `[contracts]` table (runtime-substrate ADR-RT-008b).

    Absent table → `CONTRACTS_DEFAULTS`. Each key is optional; an absent key
    takes its canonical default. Every present key MUST be a positive int
    (`bool` excluded — `True == 1`). Unknown keys reject (same no-silent-drift
    posture as `[visibility]`). The three documented keys are all accepted even
    though `_polling.py` consumes only two today (see `ContractsConfig` —
    `wait_extend_for_busy_producer_ms` is P7-C10c-pending), so a config copied
    from the spec table does not hard-fail dispatch.
    """
    if "contracts" not in doc:
        return CONTRACTS_DEFAULTS
    raw = doc["contracts"]
    if not isinstance(raw, dict):
        raise ConfigError(
            f"{path}: '[contracts]' must be a table; got {type(raw).__name__}"
        )

    for key in raw:
        if key not in _CONTRACTS_KEYS:
            raise ConfigError(
                f"{path}: '[contracts]' has unknown key {key!r}; "
                f"supported: {sorted(_CONTRACTS_KEYS)}"
            )

    values: dict[str, int] = {}
    for key in _CONTRACTS_KEYS:
        if key not in raw:
            values[key] = getattr(CONTRACTS_DEFAULTS, key)
            continue
        candidate = raw[key]
        if isinstance(candidate, bool) or not isinstance(candidate, int):
            raise ConfigError(
                f"{path}: '[contracts].{key}' must be a positive integer "
                f"(milliseconds); got {type(candidate).__name__} ({candidate!r})"
            )
        if candidate <= 0:
            raise ConfigError(
                f"{path}: '[contracts].{key}' must be a positive integer "
                f"(milliseconds); got {candidate}"
            )
        values[key] = candidate

    return ContractsConfig(
        wait_poll_interval_ms=values["wait_poll_interval_ms"],
        wait_timeout_ms=values["wait_timeout_ms"],
        wait_extend_for_busy_producer_ms=values["wait_extend_for_busy_producer_ms"],
    )


# --- Config writer (cross-cutting §4.5 `config.write` contract) ----------


def write_config_keys(
    keys: Mapping[str, Any],
    section: str,
    *,
    config_path: Path | None = None,
) -> None:
    """Apply `keys` under `[section]` in the config file; atomic.

    Per cross-cutting §4.5 binding decision: structured TOML string
    assembly + `_atomic.atomic_write_bytes` (no `tomli-w` runtime dep per
    ADR-CC-001 zero-runtime-deps). Read + parse existing config via
    `tomllib`, apply key mutations, re-serialise full document, atomic
    write at mode 0o600.

    The SOLE runtime-config-mutation path (Hunt & Thomas single source).
    Future `gvm-hooks set <key> <value>` CLIs extend this API rather than
    introduce parallel write paths.

    Acknowledged limitation: comments in the existing file are dropped on
    rewrite. Users hand-edit comments back if needed; a future v2 may
    adopt `tomlkit` as a dev-time dep if comment preservation becomes
    load-bearing.

    Args:
        keys: Mapping of key→value (bool / int / float / str) to write
            under `[section]`. Existing keys in the section that are NOT
            in `keys` are preserved. Existing top-level keys and other
            sections are preserved.
        section: Section name (e.g. `"visibility"`). Created if absent.
        config_path: Override for `default_config_path()` (testability).
            Bootstraps a minimal `schema_version = 1` document when the
            file does not exist — the operator is opting in to runtime
            config by calling this writer.

    Raises:
        ConfigError: pre-existing file is non-UTF-8, malformed TOML, or
            an unsupported value type appears in `keys`.
        OSError: filesystem failure on write (propagates to CLI handler).
    """
    path = config_path if config_path is not None else default_config_path()

    if path.exists():
        raw = path.read_bytes()
        if raw.startswith(UTF8_BOM):
            raw = raw[len(UTF8_BOM) :]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ConfigError(
                f"{path}: file is not valid UTF-8 ({exc.reason} at byte {exc.start})"
            ) from exc
        try:
            doc = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: malformed TOML: {exc}") from exc
    else:
        doc = {"schema_version": 1}

    existing_section = doc.get(section)
    if existing_section is None:
        section_dict: dict[str, Any] = {}
    elif isinstance(existing_section, dict):
        section_dict = dict(existing_section)
    else:
        raise ConfigError(
            f"{path}: '[{section}]' must be a table; got "
            f"{type(existing_section).__name__}"
        )
    section_dict.update(keys)
    doc[section] = section_dict

    body = _serialise_toml(doc, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, body.encode("utf-8"), mode=0o600)


def _serialise_toml(doc: Mapping[str, Any], path: Path) -> str:
    """Structured TOML emit: top-level scalars/arrays first, then tables.

    The output is a stable, round-trippable subset — only the value types
    used by the runtime today (bool, int, float, str, list-of-str). An
    unsupported type raises `ConfigError` rather than emitting garbage
    (no silent type drift — `feedback_no_silent_suppression`).
    """
    top_level: list[tuple[str, Any]] = []
    tables: list[tuple[str, Mapping[str, Any]]] = []
    for key, value in doc.items():
        if isinstance(value, dict):
            tables.append((key, value))
        else:
            top_level.append((key, value))

    lines: list[str] = []
    for key, value in top_level:
        lines.append(f"{key} = {_emit_value(value, path, f'{key}')}")

    for name, table in tables:
        if lines:
            lines.append("")
        lines.append(f"[{name}]")
        for key, value in table.items():
            lines.append(f"{key} = {_emit_value(value, path, f'[{name}].{key}')}")

    return "\n".join(lines) + "\n"


def _emit_value(value: Any, path: Path, key_path: str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        # Minimal escape for the characters TOML basic strings reserve.
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )
        return f'"{escaped}"'
    if isinstance(value, list):
        # Lists of scalars only (bool / int / float / str). A nested dict
        # or list would recurse and hit the `raise ConfigError` below —
        # surface the structural violation up-front so the diagnostic
        # names the offending element shape, not the inner type.
        for elem in value:
            if isinstance(elem, (dict, list)):
                raise ConfigError(
                    f"{path}: list value for {key_path!r} contains a "
                    f"{type(elem).__name__} element; only flat lists of "
                    f"scalars (bool, int, float, str) are supported"
                )
        items = ", ".join(_emit_value(v, path, key_path) for v in value)
        return f"[{items}]"
    raise ConfigError(
        f"{path}: unsupported value type for {key_path!r}: "
        f"{type(value).__name__} (supported: bool, int, float, str, list)"
    )
