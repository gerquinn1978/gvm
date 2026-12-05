"""P2-C03 — Tests for `gvm_hooks.config` (config.toml validator).

Mirrors the structure of test_manifest.py: parametrised enum sweeps,
discriminating-message assertions, TDD-3 parsing-domain variants
(BOM, Latin-1, malformed TOML, very long fields).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.config import Config, load_config
from gvm_hooks.errors import ConfigError


def _write(path: Path, content: str, *, encoding: str = "utf-8") -> Path:
    path.write_text(content, encoding=encoding)
    return path


def _write_bytes(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
    return path


def _make_root(tmp_path: Path, name: str = "skills") -> Path:
    root = tmp_path / name
    root.mkdir()
    return root


# --- Happy path ----------------------------------------------------------


def test_load_config_minimal_valid_returns_config(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n',
    )
    cfg = load_config(cfg_path)
    assert isinstance(cfg, Config)
    assert cfg.schema_version == 1
    assert cfg.enabled_roots == (root,)
    assert dict(cfg.drift) == {}


def test_load_config_with_drift_table_passes_through_unvalidated(
    tmp_path: Path,
) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f"""schema_version = 1
enabled_roots = ["{root.as_posix()}"]

[drift]
stopped_firing_zero_runs = 5
degrading_rate_ratio = 2.0
""",
    )
    cfg = load_config(cfg_path)
    assert cfg.drift["stopped_firing_zero_runs"] == 5
    assert cfg.drift["degrading_rate_ratio"] == 2.0


def test_load_config_unknown_top_level_keys_silently_accepted(tmp_path: Path) -> None:
    """Forward-compat: future versions may add sections this chunk doesn't know about."""
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f"""schema_version = 1
enabled_roots = ["{root.as_posix()}"]

[future_section]
some_key = "future_value"
""",
    )
    cfg = load_config(cfg_path)
    assert cfg.schema_version == 1


def test_load_config_drift_is_immutable(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n[drift]\nx = 1\n',
    )
    cfg = load_config(cfg_path)
    with pytest.raises(TypeError):
        cfg.drift["mutated"] = "no"  # type: ignore[index]


# --- Tilde expansion -----------------------------------------------------


def test_load_config_expands_tilde_in_enabled_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `monkeypatch.setenv("HOME", ...)` is justified-at-the-external-boundary
    # per TDD-2: the unit under test IS tilde-expansion, which is defined
    # by HOME. Pre-expanding the tilde defeats the test's purpose. HOME is
    # an os.environ value (external boundary allowlist).
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    skills = fake_home / ".claude" / "skills"
    skills.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))

    cfg_path = _write(
        tmp_path / "config.toml",
        'schema_version = 1\nenabled_roots = ["~/.claude/skills"]\n',
    )
    cfg = load_config(cfg_path)
    assert cfg.enabled_roots == (skills,)


def test_load_config_mixes_tilde_and_absolute_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    tilde_root = fake_home / ".claude" / "skills"
    tilde_root.mkdir(parents=True)
    abs_root = tmp_path / "abs_skills"
    abs_root.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["~/.claude/skills", "{abs_root.as_posix()}"]\n',
    )
    cfg = load_config(cfg_path)
    assert cfg.enabled_roots == (tilde_root, abs_root)


# --- schema_version ------------------------------------------------------


def test_load_config_missing_schema_version_raises(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml", f'enabled_roots = ["{root.as_posix()}"]\n'
    )
    with pytest.raises(ConfigError, match="schema_version"):
        load_config(cfg_path)


@pytest.mark.parametrize("bad_value", ['"1"', "[1]", "1.0"])
def test_load_config_non_int_schema_version_raises(
    tmp_path: Path, bad_value: str
) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = {bad_value}\nenabled_roots = ["{root.as_posix()}"]\n',
    )
    with pytest.raises(ConfigError, match="schema_version"):
        load_config(cfg_path)


def test_load_config_unsupported_schema_version_raises(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 99\nenabled_roots = ["{root.as_posix()}"]\n',
    )
    with pytest.raises(ConfigError, match="schema_version"):
        load_config(cfg_path)


def test_load_config_schema_version_bool_rejected(tmp_path: Path) -> None:
    """Python bools are ints in tomllib; explicitly reject."""
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = true\nenabled_roots = ["{root.as_posix()}"]\n',
    )
    with pytest.raises(ConfigError, match="schema_version"):
        load_config(cfg_path)


# --- enabled_roots -------------------------------------------------------


def test_load_config_missing_enabled_roots_raises(tmp_path: Path) -> None:
    cfg_path = _write(tmp_path / "config.toml", "schema_version = 1\n")
    with pytest.raises(ConfigError, match="enabled_roots"):
        load_config(cfg_path)


def test_load_config_empty_enabled_roots_raises(tmp_path: Path) -> None:
    cfg_path = _write(
        tmp_path / "config.toml",
        "schema_version = 1\nenabled_roots = []\n",
    )
    with pytest.raises(ConfigError, match="enabled_roots"):
        load_config(cfg_path)


def test_load_config_enabled_roots_not_array_raises(tmp_path: Path) -> None:
    cfg_path = _write(
        tmp_path / "config.toml",
        'schema_version = 1\nenabled_roots = "not-an-array"\n',
    )
    with pytest.raises(ConfigError, match="enabled_roots"):
        load_config(cfg_path)


def test_load_config_enabled_roots_non_string_entry_raises(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}", 42]\n',
    )
    with pytest.raises(ConfigError, match=r"enabled_roots\[1\]"):
        load_config(cfg_path)


def test_load_config_enabled_roots_empty_string_entry_raises(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}", ""]\n',
    )
    with pytest.raises(ConfigError, match=r"enabled_roots\[1\]"):
        load_config(cfg_path)


# --- Disk existence (TC-GE-N10-01 — message must contain path AND `repair-config`) --


def test_load_config_missing_disk_path_raises_with_repair_config_hint(
    tmp_path: Path,
) -> None:
    real = _make_root(tmp_path, name="real_skills")
    missing = tmp_path / "deleted_skills"  # NOT created
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{real.as_posix()}", "{missing.as_posix()}"]\n',
    )
    with pytest.raises(ConfigError) as excinfo:
        load_config(cfg_path)
    msg = str(excinfo.value)
    assert missing.as_posix() in msg, f"missing path not in error message: {msg!r}"
    assert "repair-config" in msg, f"`repair-config` literal not in message: {msg!r}"


def test_load_config_path_is_file_not_directory_raises(tmp_path: Path) -> None:
    not_a_dir = tmp_path / "i_am_a_file"
    not_a_dir.write_text("hello", encoding="utf-8")
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{not_a_dir.as_posix()}"]\n',
    )
    with pytest.raises(ConfigError) as excinfo:
        load_config(cfg_path)
    msg = str(excinfo.value)
    assert not_a_dir.as_posix() in msg
    assert "repair-config" in msg


# --- File-level errors ---------------------------------------------------


def test_load_config_file_not_found_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "does-not-exist.toml")


def test_load_config_malformed_toml_raises_with_line_info(tmp_path: Path) -> None:
    cfg_path = _write(
        tmp_path / "config.toml",
        "schema_version = 1\nenabled_roots = [unterminated\n",
    )
    with pytest.raises(ConfigError) as excinfo:
        load_config(cfg_path)
    msg = str(excinfo.value).lower()
    # tomllib's str(exc) embeds "(at line N, column M)" or similar
    assert "line" in msg or "column" in msg, f"line/col not surfaced: {msg!r}"


# --- TDD-3 parsing-domain variants ---------------------------------------


def test_load_config_strips_utf8_bom(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    body = f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'.encode(
        "utf-8"
    )
    bom_body = b"\xef\xbb\xbf" + body
    cfg_path = _write_bytes(tmp_path / "config.toml", bom_body)
    cfg = load_config(cfg_path)
    assert cfg.schema_version == 1


def test_load_config_latin1_encoding_raises(tmp_path: Path) -> None:
    """Non-UTF-8 byte sequence must surface a ConfigError, not crash."""
    root = _make_root(tmp_path)
    # Latin-1 byte 0xE9 ('é') is invalid as UTF-8 standalone.
    body = f'schema_version = 1\n# c\xe9dille\nenabled_roots = ["{root.as_posix()}"]\n'.encode(
        "latin-1"
    )
    cfg_path = _write_bytes(tmp_path / "config.toml", body)
    with pytest.raises(ConfigError, match="UTF-8"):
        load_config(cfg_path)


def test_load_config_very_long_path_in_enabled_roots(tmp_path: Path) -> None:
    """Long but valid string should parse and validate based on disk presence."""
    long_segment = "a" * 200
    deep = tmp_path / long_segment
    deep.mkdir()
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{deep.as_posix()}"]\n',
    )
    cfg = load_config(cfg_path)
    assert cfg.enabled_roots == (deep,)


# --- Discriminating-message ergonomics -----------------------------------


def test_load_config_error_messages_name_path(tmp_path: Path) -> None:
    """Every ConfigError must name the config-file path for operator triage."""
    cfg_path = _write(tmp_path / "config.toml", "schema_version = 1\n")
    with pytest.raises(ConfigError) as excinfo:
        load_config(cfg_path)
    assert str(cfg_path) in str(excinfo.value)


# --- TDD-3 realistic-fixture: trailing whitespace (I-7 fix) ----------


def test_load_config_handles_trailing_whitespace(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good"
    good.mkdir()
    config.write_text(
        f'schema_version = 1   \nenabled_roots = ["{good.as_posix()}"]   \n',
        encoding="utf-8",
    )
    from gvm_hooks.config import load_config

    result = load_config(config)
    assert result.schema_version == 1


# --- [visibility] table (P10-C01, cross-cutting §4.5) ----------------


def test_load_config_visibility_absent_returns_empty_mapping(tmp_path: Path) -> None:
    """Absent [visibility] table → empty mapping; collect defaults to 1h."""
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n',
    )
    cfg = load_config(cfg_path)
    assert dict(cfg.visibility) == {}


def test_load_config_visibility_explicit_values_pass_through(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f"""schema_version = 1
enabled_roots = ["{root.as_posix()}"]

[visibility]
lookback_duration = "24h"
surface_ready = true
""",
    )
    cfg = load_config(cfg_path)
    assert cfg.visibility["lookback_duration"] == "24h"
    assert cfg.visibility["surface_ready"] is True


def test_load_config_visibility_is_immutable(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'
        '[visibility]\nlookback_duration = "1h"\n',
    )
    cfg = load_config(cfg_path)
    with pytest.raises(TypeError):
        cfg.visibility["mutated"] = "no"  # type: ignore[index]


def test_load_config_visibility_unknown_key_raises(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'
        '[visibility]\nunknown_key = "x"\n',
    )
    with pytest.raises(ConfigError, match="unknown key"):
        load_config(cfg_path)


def test_load_config_visibility_not_a_table_raises(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'
        'visibility = "not-a-table"\n',
    )
    with pytest.raises(ConfigError, match="must be a table"):
        load_config(cfg_path)


def test_load_config_visibility_lookback_duration_wrong_type_raises(
    tmp_path: Path,
) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'
        '[visibility]\nlookback_duration = 60\n',
    )
    with pytest.raises(ConfigError, match="non-empty string"):
        load_config(cfg_path)


def test_load_config_visibility_surface_ready_wrong_type_raises(
    tmp_path: Path,
) -> None:
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'
        '[visibility]\nsurface_ready = "yes"\n',
    )
    with pytest.raises(ConfigError, match="boolean"):
        load_config(cfg_path)


@pytest.mark.parametrize(
    "bad_value",
    [
        "five-minutes",  # words, no integer prefix
        "1.5h",  # decimal
        "0h",  # zero quantity (grammar requires positive int)
        "1H",  # uppercase unit
        "1y",  # unsupported unit (year)
        "60",  # no unit
        "h",  # no quantity
        "1h ",  # trailing whitespace
    ],
)
def test_load_config_visibility_lookback_duration_grammar_rejected(
    tmp_path: Path, bad_value: str
) -> None:
    """Cross-cutting §4.5 — malformed duration grammar raises ConfigError at
    load time. Fail-fast at startup beats silent fail-open at every visibility
    fire (the visibility hook's fail-open would otherwise mask a permanently
    broken config with no operator signal)."""
    root = _make_root(tmp_path)
    cfg_path = _write(
        tmp_path / "config.toml",
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'
        f'[visibility]\nlookback_duration = "{bad_value}"\n',
    )
    with pytest.raises(ConfigError, match="canonical duration grammar"):
        load_config(cfg_path)
