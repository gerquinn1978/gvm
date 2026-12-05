"""Cross-skill contract-registry loader (cross-skill-contracts §5.3, ADR-CS-003).

Reads `~/.claude/gvm/contract-registry.toml` (path overridable via the
`GVM_CONTRACT_REGISTRY_PATH` env var or the `path` argument) and returns an
immutable `ContractRegistry` value with read-only query methods. The registry
names producer/consumer pairs over pipeline artefacts; P7-C10's consumer-block
later uses it to refuse running a consumer against an upstream artefact whose
producer's exit assertions failed (GE-31). This chunk (P7-C04, GE-30) ships the
registry *loader and value types* only — it is not wired into dispatch and has
no CLI surface yet.

**Module name:** spec §5.1/§5.3 call this `_contracts.py`, but the shipped
sibling orchestration modules are `tail_check.py` / `baselines.py` /
`manifest.py` (no leading underscore — the spec's `_tail_check.py` was never
followed in code). The wiring matrix names `gvm_hooks.contracts.load`. This
module follows the de-facto convention as `contracts.py`.

**Concurrency (cross-skill-contracts § "Concurrency / atomicity"):** reads
acquire a shared `_platform` flock (`LOCK_SH` on POSIX) for the duration of the
parse, mirroring `_global_rules._load_global_rules` and `audit.query`. Writers
(the future `contracts` CLI) use an exclusive lock + atomic rename.

**Absent registry → empty registry.** A missing file means "no contracts
published" — a valid state, returned as `ContractRegistry(schema_version=1,
contracts=())`. This is a lookup table, not a gate: the absence of a contract
cannot bypass enforcement (the fail-closed consumer-block lives in P7-C10).
Treating absent-as-empty keeps skills that publish no contracts cost-free.
"""

from __future__ import annotations

import dataclasses
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gvm_hooks import _platform
from gvm_hooks._paths import (
    SUPPORTED_SCHEMA_V1,
    UTF8_BOM,
    default_contract_registry_path,
)
from gvm_hooks.baselines import normalise_artefact_path
from gvm_hooks.errors import RegistryCorruptError


# Reuse the centralised literal (BC-5 single-source — _paths declares it so a
# future schema bump touches one site, not N loaders).
_SUPPORTED_SCHEMA_VERSIONS: frozenset[int] = frozenset({SUPPORTED_SCHEMA_V1})


@dataclasses.dataclass(frozen=True, slots=True)
class Contract:
    """One registry entry (cross-skill-contracts §5.1 / DR7-CF-5)."""

    name: str
    producer: str
    artefact: str  # POSIX-form relative, normalised at load
    consumers: tuple[str, ...]
    description: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class ContractRegistry:
    """Immutable contract set returned by `load` (cross-skill-contracts §5.3)."""

    schema_version: int
    contracts: tuple[Contract, ...]

    def for_consumer(self, skill_id: str) -> tuple[Contract, ...]:
        """All contracts where `skill_id` appears in `consumers`."""
        return tuple(c for c in self.contracts if skill_id in c.consumers)

    def for_producer(self, skill_id: str) -> tuple[Contract, ...]:
        """All contracts where `producer == skill_id`."""
        return tuple(c for c in self.contracts if c.producer == skill_id)

    def for_artefact(self, path: str) -> Contract | None:
        """The contract owning `path`, or None.

        Both the argument and each contract's stored `artefact` are run
        through `normalise_artefact_path` before comparison so a Windows
        registry written with backslashes / mixed case does not cause a
        silent lookup-miss (DR6-C9 + DR7-NEW-B-06). The stored artefact is
        already normalised at load; the argument is normalised here.
        """
        target = normalise_artefact_path(path)
        for c in self.contracts:
            if c.artefact == target:
                return c
        return None


def load(path: Path | None = None) -> ContractRegistry:
    """Load the contract registry from `path` (or the default location).

    Absent file → empty registry. Present file → shared-flock'd `tomllib`
    parse + schema validation. Every non-absent failure (lock timeout, I/O
    error, malformed TOML, schema violation) surfaces as `RegistryCorruptError`
    — one error type for the whole non-absent failure space (McConnell
    barricade; mirrors `_global_rules._load_global_rules`).
    """
    registry_path = path if path is not None else default_contract_registry_path()

    # Absent file → empty registry. Resolve "absent" at open() rather than a
    # prior exists() check: a TOCTOU delete between exists() and open() would
    # otherwise raise FileNotFoundError into the OSError branch and surface a
    # misleading RegistryCorruptError, violating the absent→empty contract.
    # FileNotFoundError IS the absent case (incl. a dangling symlink).
    try:
        # Mode via `_platform.lockable_read_mode` — CRT `_locking` needs
        # write access on the fd it locks, POSIX stays "rb".
        handle = open(registry_path, _platform.lockable_read_mode())  # noqa: SIM115 — fd lifecycle managed below
    except FileNotFoundError:
        return ContractRegistry(schema_version=1, contracts=())
    except OSError as exc:
        raise RegistryCorruptError(
            f"{registry_path}: could not open contract registry: {exc}"
        ) from exc

    try:
        # acquire is OUTSIDE the inner try on purpose (audit.query R12-5):
        # if acquire raises TimeoutError on a partial-acquire, the inner
        # try is never entered, so release_lock is NOT called on an
        # unacquired lock (which msvcrt.locking would reject on Windows).
        # release_lock runs only after a successful acquire.
        _platform.acquire_shared_lock(handle.fileno())
        try:
            raw = handle.read()
        finally:
            _platform.release_lock(handle.fileno())
    except (TimeoutError, OSError) as exc:
        raise RegistryCorruptError(
            f"{registry_path}: could not read contract registry: {exc}"
        ) from exc
    finally:
        handle.close()

    # Operators may hand-edit on Windows; strip a leading UTF-8 BOM so
    # tomllib does not choke on it.
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]

    try:
        doc = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise RegistryCorruptError(
            f"{registry_path}: contract registry is not valid TOML: {exc}"
        ) from exc

    return _build_registry(doc, registry_path)


# --- helpers ---------------------------------------------------------


def _build_registry(doc: Mapping[str, Any], path: Path) -> ContractRegistry:
    schema_version = doc.get("schema_version")
    # `bool` is a subclass of `int` and `True == 1`, so `True in {1}` is True —
    # exclude bool explicitly so `schema_version = true` is rejected, not
    # silently stored as `schema_version=True` (McConnell barricade).
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version not in _SUPPORTED_SCHEMA_VERSIONS
    ):
        raise RegistryCorruptError(
            f"{path}: contract registry schema_version must be one of "
            f"{sorted(_SUPPORTED_SCHEMA_VERSIONS)} (int); got {schema_version!r}"
        )

    raw_contracts = doc.get("contracts", [])
    if not isinstance(raw_contracts, list):
        raise RegistryCorruptError(
            f"{path}: 'contracts' must be an array of tables; "
            f"got {type(raw_contracts).__name__}"
        )

    contracts = tuple(
        _build_contract(entry, path, index=i) for i, entry in enumerate(raw_contracts)
    )

    # Spec §5.3: `name` is the unique contract identifier (cross-referenced
    # from `[[tail_check]].name`). Enforce uniqueness at load — a duplicate
    # would make one contract's enforcement invisible (first-match wins in
    # for_artefact / future P7-C10 lookup). Fagan exit criterion.
    seen: set[str] = set()
    for c in contracts:
        if c.name in seen:
            raise RegistryCorruptError(
                f"{path}: duplicate contract name {c.name!r} "
                "(contract names must be unique, cross-skill-contracts §5.3)"
            )
        seen.add(c.name)

    return ContractRegistry(schema_version=schema_version, contracts=contracts)


def _build_contract(entry: Any, path: Path, *, index: int) -> Contract:
    if not isinstance(entry, dict):
        raise RegistryCorruptError(
            f"{path}: contracts[{index}] must be a table; got {type(entry).__name__}"
        )

    label = entry.get("name", f"contracts[{index}]")

    name = _require_str(entry, "name", path, label)
    producer = _require_str(entry, "producer", path, label)
    artefact_raw = _require_str(entry, "artefact", path, label)

    consumers_raw = entry.get("consumers")
    if not isinstance(consumers_raw, list) or not all(
        isinstance(c, str) for c in consumers_raw
    ):
        raise RegistryCorruptError(
            f"{path}: contract {label!r} field 'consumers' must be a list of "
            f"strings; got {consumers_raw!r}"
        )

    description = entry.get("description")
    if description is not None and not isinstance(description, str):
        raise RegistryCorruptError(
            f"{path}: contract {label!r} field 'description' must be a string "
            f"when present; got {type(description).__name__}"
        )

    return Contract(
        name=name,
        producer=producer,
        artefact=normalise_artefact_path(artefact_raw),
        consumers=tuple(consumers_raw),
        description=description,
    )


def _require_str(entry: Mapping[str, Any], field: str, path: Path, label: str) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or value == "":
        raise RegistryCorruptError(
            f"{path}: contract {label!r} field {field!r} must be a non-empty "
            f"string; got {value!r}"
        )
    return value
