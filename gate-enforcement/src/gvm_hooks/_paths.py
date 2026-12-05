"""Single source of truth for default paths and env-var overrides.

Per shared rule 29 (single-source cross-artefact contracts) and code-review
finding I-2: `_default_config_path` / `_default_registry_path` /
`_default_audit_path` were duplicated across `__main__.py` and `runtime.py`.
A drift between the two would cause the CLI subcommands to read/write a
different file than the dispatch loop \u2014 a silent split-brain. This module
centralises the contract.

Env vars honoured (per runtime-substrate ADR-RT-008b/c \u2014 R10 I-9 fix; the
R9 docstring incorrectly cited cross-cutting):
- GVM_CONFIG_PATH        \u2192 ~/.claude/gvm/config.toml
- GVM_REGISTRY_PATH      \u2192 ~/.claude/gvm/registered-skills.json
- GVM_AUDIT_PATH         \u2192 ~/.claude/gvm/hook-audit.jsonl
- GVM_GLOBAL_RULES_PATH  \u2192 ~/.claude/gvm/global.rules.toml  (P41-C01, ADR-RT-018)
- GVM_CONTRACT_REGISTRY_PATH \u2192 ~/.claude/gvm/contract-registry.toml  (P7-C04, ADR-CS-003)
- GVM_ACCEPT_STALE_OVERRIDES_PATH \u2192 ~/.claude/gvm/accept-stale-overrides.json  (P7-C10a, ADR-CS-004)
- GVM_SESSIONS_DIR        \u2192 ~/.claude/gvm/sessions  (P7-C10c, ADR-CS-007)
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path


def iso_now() -> str:
    """ISO-8601 UTC timestamp, ms precision, trailing 'Z'.

    Single-source helper consumed by `runtime.py` and `_audit_record.py`
    (R9 M-5: was duplicated as `_iso_now` in runtime + `_now_iso_z` in
    _audit_record \u2014 same drift class as the path-resolver duplication
    fixed in R8 I-2).
    """
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


_GVM_DIR = Path.home() / ".claude" / "gvm"


# R10 I-3 (BC-5 single-source-contract): the UTF-8 BOM byte sequence
# was duplicated as `_UTF8_BOM` in 5 modules (`__main__`, `registry`,
# `config`, `manifest`, `host_adapter`). Centralised here so a future
# change (extremely unlikely but: the world has multi-byte BOMs too)
# happens in one place.
UTF8_BOM: bytes = b"\xef\xbb\xbf"

# Currently-supported config-file schema version. The registry,
# config, and manifest each declare `_SUPPORTED_SCHEMA_VERSIONS`
# locally because the three artefacts can independently version
# their own schemas in future. For now they are all `{1}`. Centralising
# the LITERAL here avoids accidental drift if a future bump touches
# only one site (BC-5 / parallel-site discipline).
SUPPORTED_SCHEMA_V1: int = 1


def default_config_path() -> Path:
    override = os.environ.get("GVM_CONFIG_PATH")
    return Path(override) if override else _GVM_DIR / "config.toml"


def default_registry_path() -> Path:
    override = os.environ.get("GVM_REGISTRY_PATH")
    return Path(override) if override else _GVM_DIR / "registered-skills.json"


def default_audit_path() -> Path:
    override = os.environ.get("GVM_AUDIT_PATH")
    return Path(override) if override else _GVM_DIR / "hook-audit.jsonl"


def default_baselines_dir() -> Path:
    override = os.environ.get("GVM_BASELINES_DIR")
    return Path(override) if override else _GVM_DIR / "baselines"


def default_sessions_dir() -> Path:
    """Directory holding per-session producer-liveness sentinels
    (cross-skill-contracts ADR-CS-007, P7-C10c). One file per
    `(skill_id, session_id)`, written at a producer's first hook fire and
    cleaned at Stop. Sibling of `baselines/` under the GVM home; honours the
    GVM_SESSIONS_DIR override (used by tests and operators), mirroring
    `default_baselines_dir`."""
    override = os.environ.get("GVM_SESSIONS_DIR")
    return Path(override) if override else _GVM_DIR / "sessions"


def default_global_rules_path() -> Path:
    """Path to the framework-shipped global cross-cutting rules manifest
    (ADR-RT-018). Sibling of config.toml under the GVM home; honours the
    GVM_GLOBAL_RULES_PATH override (used by tests and operators)."""
    override = os.environ.get("GVM_GLOBAL_RULES_PATH")
    return Path(override) if override else _GVM_DIR / "global.rules.toml"


def default_contract_registry_path() -> Path:
    """Path to the cross-skill contract registry (cross-skill-contracts
    §5.3, ADR-CS-003). Sibling of config.toml under the GVM home; honours
    the GVM_CONTRACT_REGISTRY_PATH override (used by tests and operators)."""
    override = os.environ.get("GVM_CONTRACT_REGISTRY_PATH")
    return Path(override) if override else _GVM_DIR / "contract-registry.toml"


def default_accept_stale_overrides_path() -> Path:
    """Path to the single-use `accept-stale` override store (cross-skill-
    contracts ADR-CS-004). Sibling of config.toml under the GVM home; honours
    the GVM_ACCEPT_STALE_OVERRIDES_PATH override (used by tests and operators)."""
    override = os.environ.get("GVM_ACCEPT_STALE_OVERRIDES_PATH")
    return Path(override) if override else _GVM_DIR / "accept-stale-overrides.json"
