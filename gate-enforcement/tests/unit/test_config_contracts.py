"""`[contracts]` sub-config schema (P7-C10b, runtime-substrate ADR-RT-008b).

Closed schema over the three documented keys (`wait_poll_interval_ms`,
`wait_timeout_ms`, `wait_extend_for_busy_producer_ms`), each a positive int
with the canonical default. `_polling.py` consumes only the first two; the
third is validated-but-not-yet-consumed (wired in P7-C10c). Mirrors the
`[visibility]` closed-schema posture (unknown key rejects, no silent drift).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.config import (
    CONTRACTS_DEFAULTS,
    ContractsConfig,
    load_config,
)
from gvm_hooks.errors import ConfigError


def _write(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def _make_root(tmp_path: Path, name: str = "skills") -> Path:
    root = tmp_path / name
    root.mkdir()
    return root


def _cfg(tmp_path: Path, contracts_block: str = "") -> Path:
    root = _make_root(tmp_path)
    return _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n{contracts_block}',
    )


# --- defaults (absent table) ---------------------------------------------


def test_contracts_absent_uses_canonical_defaults(tmp_path: Path) -> None:
    cfg = load_config(_cfg(tmp_path))
    assert isinstance(cfg.contracts, ContractsConfig)
    assert cfg.contracts.wait_poll_interval_ms == 250
    assert cfg.contracts.wait_timeout_ms == 30000
    assert cfg.contracts.wait_extend_for_busy_producer_ms == 60000
    assert cfg.contracts == CONTRACTS_DEFAULTS


# --- happy path: spec-faithful three-key copy ----------------------------


def test_contracts_all_three_keys_accepted(tmp_path: Path) -> None:
    block = (
        "[contracts]\n"
        "wait_poll_interval_ms = 100\n"
        "wait_timeout_ms = 5000\n"
        "wait_extend_for_busy_producer_ms = 90000\n"
    )
    cfg = load_config(_cfg(tmp_path, block))
    assert cfg.contracts.wait_poll_interval_ms == 100
    assert cfg.contracts.wait_timeout_ms == 5000
    assert cfg.contracts.wait_extend_for_busy_producer_ms == 90000


def test_contracts_partial_keys_fill_defaults(tmp_path: Path) -> None:
    cfg = load_config(_cfg(tmp_path, "[contracts]\nwait_timeout_ms = 1234\n"))
    assert cfg.contracts.wait_poll_interval_ms == 250  # default
    assert cfg.contracts.wait_timeout_ms == 1234
    assert cfg.contracts.wait_extend_for_busy_producer_ms == 60000  # default


# --- realistic-fixture variants (TDD-3): malformed values reject ----------


@pytest.mark.parametrize(
    "value",
    ["0", "-1", "1.5", "true", '"250"'],
)
def test_contracts_non_positive_int_rejects(tmp_path: Path, value: str) -> None:
    block = f"[contracts]\nwait_poll_interval_ms = {value}\n"
    with pytest.raises(ConfigError, match="wait_poll_interval_ms"):
        load_config(_cfg(tmp_path, block))


def test_contracts_unknown_key_rejects(tmp_path: Path) -> None:
    block = "[contracts]\nwait_forever_ms = 10\n"
    with pytest.raises(ConfigError, match="unknown key"):
        load_config(_cfg(tmp_path, block))


def test_contracts_not_a_table_rejects(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"\[contracts\]"):
        load_config(_cfg(tmp_path, "contracts = 5\n"))


def test_contracts_config_is_frozen() -> None:
    c = ContractsConfig(
        wait_poll_interval_ms=1,
        wait_timeout_ms=2,
        wait_extend_for_busy_producer_ms=3,
    )
    with pytest.raises(Exception):
        c.wait_timeout_ms = 9  # type: ignore[misc]
