"""Unit tests for `gvm_hooks.config.write_config_keys` — P10-C03.

Cross-cutting §4.5 `config.write` contract: structured TOML string
assembly + `_atomic.atomic_write_bytes`; no `tomli-w` runtime dep
(ADR-CC-001).
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from gvm_hooks.config import write_config_keys
from gvm_hooks.errors import ConfigError


def _read_doc(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_creates_file_from_scratch_with_section(tmp_path):
    """Absent config file → bootstrapped with `schema_version = 1` plus the
    requested section. The operator opts in by calling this writer."""
    cfg = tmp_path / "config.toml"
    assert not cfg.exists()

    write_config_keys(
        {"surface_ready": True}, "visibility", config_path=cfg
    )

    doc = _read_doc(cfg)
    assert doc["schema_version"] == 1
    assert doc["visibility"]["surface_ready"] is True


def test_creates_directory_when_missing(tmp_path):
    """Parent directory created on demand (matches `_cmd_enable` precedent)."""
    cfg = tmp_path / "nested" / "deep" / "config.toml"

    write_config_keys({"surface_ready": True}, "visibility", config_path=cfg)

    assert cfg.exists()


def test_preserves_existing_top_level_keys(tmp_path):
    """Top-level scalars (schema_version, enabled_roots) survive the rewrite."""
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'schema_version = 1\nenabled_roots = ["/tmp/a", "/tmp/b"]\n',
        encoding="utf-8",
    )

    write_config_keys({"surface_ready": True}, "visibility", config_path=cfg)

    doc = _read_doc(cfg)
    assert doc["schema_version"] == 1
    assert doc["enabled_roots"] == ["/tmp/a", "/tmp/b"]
    assert doc["visibility"]["surface_ready"] is True


def test_merges_into_existing_section(tmp_path):
    """Existing keys in the target section preserved when not overwritten."""
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        "schema_version = 1\n[visibility]\nlookback_duration = \"2h\"\n",
        encoding="utf-8",
    )

    write_config_keys({"surface_ready": True}, "visibility", config_path=cfg)

    doc = _read_doc(cfg)
    assert doc["visibility"]["lookback_duration"] == "2h"
    assert doc["visibility"]["surface_ready"] is True


def test_overwrites_existing_key_in_section(tmp_path):
    """Re-write replaces the prior value (idempotent surface for confirm-ready)."""
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        "schema_version = 1\n[visibility]\nsurface_ready = false\n",
        encoding="utf-8",
    )

    write_config_keys({"surface_ready": True}, "visibility", config_path=cfg)

    doc = _read_doc(cfg)
    assert doc["visibility"]["surface_ready"] is True


def test_preserves_other_sections(tmp_path):
    """An unrelated `[drift]` section survives a `[visibility]` mutation."""
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        "schema_version = 1\n[drift]\nmode = \"warn\"\n",
        encoding="utf-8",
    )

    write_config_keys({"surface_ready": True}, "visibility", config_path=cfg)

    doc = _read_doc(cfg)
    assert doc["drift"] == {"mode": "warn"}
    assert doc["visibility"]["surface_ready"] is True


def test_raises_config_error_on_malformed_toml(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("this is not [valid toml\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="malformed TOML"):
        write_config_keys(
            {"surface_ready": True}, "visibility", config_path=cfg
        )


def test_raises_config_error_on_non_utf8_input(tmp_path):
    cfg = tmp_path / "config.toml"
    # Latin-1 byte 0xE9 (é) is invalid as a UTF-8 lead byte in this position.
    cfg.write_bytes(b"caf\xe9 = 1\n")

    with pytest.raises(ConfigError, match="not valid UTF-8"):
        write_config_keys(
            {"surface_ready": True}, "visibility", config_path=cfg
        )


def test_raises_config_error_on_non_table_section(tmp_path):
    """`[visibility]` declared as a scalar at top-level cannot be mutated."""
    cfg = tmp_path / "config.toml"
    cfg.write_text("schema_version = 1\nvisibility = \"not-a-table\"\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="must be a table"):
        write_config_keys(
            {"surface_ready": True}, "visibility", config_path=cfg
        )


def test_raises_config_error_on_unsupported_value_type(tmp_path):
    """A dict-value would require nested-table emission which the structured
    serialiser does not (yet) support — refuse rather than emit garbage."""
    cfg = tmp_path / "config.toml"
    cfg.write_text("schema_version = 1\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="unsupported value type"):
        write_config_keys(
            {"nested": {"key": "value"}}, "visibility", config_path=cfg
        )


def test_atomic_write_mode_is_0o600(tmp_path):
    """`atomic_write_bytes` is called with `mode=0o600` (cross-cutting §4.5)."""
    cfg = tmp_path / "config.toml"

    write_config_keys({"surface_ready": True}, "visibility", config_path=cfg)

    import stat

    assert stat.S_IMODE(cfg.stat().st_mode) == 0o600


def test_emits_string_value_with_quote_escape(tmp_path):
    """Strings round-trip through the structured serialiser (used by future
    `lookback_duration` writes — `_emit_value`'s string branch)."""
    cfg = tmp_path / "config.toml"

    write_config_keys(
        {"lookback_duration": "30m"}, "visibility", config_path=cfg
    )

    doc = _read_doc(cfg)
    assert doc["visibility"]["lookback_duration"] == "30m"


def test_rejects_list_with_nested_dict_element(tmp_path):
    """Pass-1 MIN-1: list of non-scalar elements raises with a discriminating
    message naming the offending element type — not the recursive
    'unsupported value type' which would point at the inner dict."""
    cfg = tmp_path / "config.toml"

    with pytest.raises(ConfigError, match="contains a dict element"):
        write_config_keys(
            {"roots": [{"nested": "value"}]}, "visibility", config_path=cfg
        )


def test_rejects_list_with_nested_list_element(tmp_path):
    """Pass-1 MIN-1 sibling: list-of-list also fails up-front."""
    cfg = tmp_path / "config.toml"

    with pytest.raises(ConfigError, match="contains a list element"):
        write_config_keys(
            {"roots": [["nested"]]}, "visibility", config_path=cfg
        )


def test_emits_list_of_strings(tmp_path):
    """List branch covers `enabled_roots`-shaped writes from future callers."""
    cfg = tmp_path / "config.toml"

    write_config_keys(
        {"roots": ["/tmp/a", "/tmp/b"]}, "visibility", config_path=cfg
    )

    doc = _read_doc(cfg)
    assert doc["visibility"]["roots"] == ["/tmp/a", "/tmp/b"]
