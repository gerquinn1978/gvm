"""R9 C-3 / I-3 \u2014 acceptance tests for the `enable` CLI subcommand.

The subcommand was added in R8 (C-1 fix) but shipped without tests. This
file covers the parsing-domain TDD-3 catalogue plus the production
branches: bootstrap (no config), idempotent re-add, missing path, not-a-
directory, multi-line format refusal, non-string array refusal,
trailing-whitespace + UTF-8 BOM handling.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src"


def _run_cli(
    *args: str, env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"
        if os.environ.get("PYTHONPATH")
        else str(_SRC_ROOT)
    )
    env = {**os.environ, "PYTHONPATH": pythonpath}
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", *args],
        capture_output=True,
        env=env,
        timeout=10,
        check=False,
    )


def test_enable_bootstraps_missing_config(tmp_path):
    """Config file does not exist \u2014 enable creates it with the new root."""
    new_root = tmp_path / "new-root"
    new_root.mkdir()
    config = tmp_path / "gvm" / "config.toml"
    result = _run_cli(
        "enable", str(new_root), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0, result.stderr
    text = config.read_text(encoding="utf-8")
    assert "schema_version = 1" in text
    assert new_root.as_posix() in text


def test_enable_idempotent_already_enabled(tmp_path):
    """Re-enabling an existing root is a no-op."""
    root = tmp_path / "root"
    root.mkdir()
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n',
        encoding="utf-8",
    )
    pre_bytes = config.read_bytes()
    result = _run_cli("enable", str(root), env_extra={"GVM_CONFIG_PATH": str(config)})
    assert result.returncode == 0, result.stderr
    assert b"already in enabled_roots" in result.stdout
    assert config.read_bytes() == pre_bytes


def test_enable_appends_to_existing(tmp_path):
    """A new root is appended; existing roots preserved in order."""
    r1 = tmp_path / "r1"
    r2 = tmp_path / "r2"
    r1.mkdir()
    r2.mkdir()
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{r1.as_posix()}"]\n',
        encoding="utf-8",
    )
    result = _run_cli("enable", str(r2), env_extra={"GVM_CONFIG_PATH": str(config)})
    assert result.returncode == 0, result.stderr
    text = config.read_text(encoding="utf-8")
    assert r1.as_posix() in text
    assert r2.as_posix() in text
    assert text.index(r1.as_posix()) < text.index(r2.as_posix())


def test_enable_missing_path_exits_1(tmp_path):
    nowhere = tmp_path / "definitely-not-a-real-dir"
    config = tmp_path / "config.toml"
    result = _run_cli(
        "enable", str(nowhere), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 1
    assert b"does not exist" in result.stderr


def test_enable_not_a_directory_exits_1(tmp_path):
    file_not_dir = tmp_path / "afile.txt"
    file_not_dir.write_text("hi", encoding="utf-8")
    config = tmp_path / "config.toml"
    result = _run_cli(
        "enable", str(file_not_dir), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 1
    assert b"not a directory" in result.stderr


def test_enable_refuses_heterogeneous_array(tmp_path):
    """R9 C-3: non-string elements must be refused, not silently dropped."""
    root = tmp_path / "root"
    root.mkdir()
    new_root = tmp_path / "new"
    new_root.mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{root.as_posix()}", 42]\n',
        encoding="utf-8",
    )
    pre = config.read_bytes()
    result = _run_cli(
        "enable", str(new_root), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 1
    assert b"non-string" in result.stderr
    assert config.read_bytes() == pre  # file untouched


def test_enable_multi_line_format_unsupported(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    new_root = tmp_path / "new"
    new_root.mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        f'schema_version = 1\nenabled_roots = [\n  "{root.as_posix()}",\n]\n',
        encoding="utf-8",
    )
    result = _run_cli(
        "enable", str(new_root), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 1
    assert (
        b"multi-line" in result.stderr.lower()
        or b"unsupported" in result.stderr.lower()
    )


def test_enable_handles_utf8_bom(tmp_path):
    """TDD-3 realistic-fixture: existing config with UTF-8 BOM."""
    root = tmp_path / "root"
    root.mkdir()
    new_root = tmp_path / "new"
    new_root.mkdir()
    config = tmp_path / "config.toml"
    body = f'schema_version = 1\nenabled_roots = ["{root.as_posix()}"]\n'.encode(
        "utf-8"
    )
    config.write_bytes(b"\xef\xbb\xbf" + body)
    result = _run_cli(
        "enable", str(new_root), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0, result.stderr


def test_enable_handles_trailing_whitespace(tmp_path):
    """TDD-3 realistic-fixture: existing config with trailing whitespace."""
    root = tmp_path / "root"
    root.mkdir()
    new_root = tmp_path / "new"
    new_root.mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        f'schema_version = 1   \nenabled_roots = ["{root.as_posix()}"]   \n',
        encoding="utf-8",
    )
    result = _run_cli(
        "enable", str(new_root), env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0, result.stderr


def test_enable_usage_error_exits_2(tmp_path):
    result = _run_cli("enable", env_extra={"GVM_CONFIG_PATH": str(tmp_path / "c.toml")})
    assert result.returncode == 2
    assert b"usage" in result.stderr.lower()
