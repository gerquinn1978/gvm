"""P2-C07 ★ Outside-in acceptance tests for `repair-config` CLI.

Subprocess-driven; mirrors the PYTHONPATH-injection pattern from
`test_cli_init_opt_out.py`. The Hard Gate 8 smoke for P2-C07 is
exactly this file's pytest invocation.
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
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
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


def _write_config(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


# --- Outside-in acceptance: the canonical Red→Green flow ---------------


def test_dry_run_then_yes_removes_broken_entry_and_round_trips(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good-skills"
    good.mkdir()
    broken = tmp_path / "missing-skills"
    _write_config(
        config,
        f"schema_version = 1\n"
        f'enabled_roots = ["{good.as_posix()}", "{broken.as_posix()}"]\n',
    )
    env = {"GVM_CONFIG_PATH": str(config)}

    # Dry-run must NOT modify the file.
    pre_bytes = config.read_bytes()
    dry = _run_cli("repair-config", env_extra=env)
    assert dry.returncode == 0, dry.stderr
    assert broken.as_posix().encode() in dry.stdout
    assert b"--yes" in dry.stdout
    assert config.read_bytes() == pre_bytes

    # --yes applies the fix.
    apply = _run_cli("repair-config", "--yes", env_extra=env)
    assert apply.returncode == 0, apply.stderr
    assert b"removed" in apply.stdout
    assert broken.as_posix().encode() in apply.stdout

    # The result must round-trip through load_config cleanly.
    sys.path.insert(0, str(_SRC_ROOT))
    try:
        from gvm_hooks.config import load_config
    finally:
        sys.path.pop(0)
    loaded = load_config(config)
    assert loaded.enabled_roots == (good,)


# --- Branch coverage ----------------------------------------------------


def test_no_broken_entries_is_noop(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good-skills"
    good.mkdir()
    _write_config(
        config,
        f'schema_version = 1\nenabled_roots = ["{good.as_posix()}"]\n',
    )
    pre = config.read_bytes()
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0
    assert b"no broken" in result.stdout
    assert config.read_bytes() == pre


def test_all_broken_produces_empty_enabled_roots(tmp_path):
    config = tmp_path / "config.toml"
    a = tmp_path / "a"
    b = tmp_path / "b"
    _write_config(
        config,
        f'schema_version = 1\nenabled_roots = ["{a.as_posix()}", "{b.as_posix()}"]\n',
    )
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0
    assert b"removed" in result.stdout
    text = config.read_text(encoding="utf-8")
    assert "enabled_roots = []" in text


def test_missing_config_file_exits_1(tmp_path):
    nowhere = tmp_path / "does-not-exist.toml"
    result = _run_cli("repair-config", env_extra={"GVM_CONFIG_PATH": str(nowhere)})
    assert result.returncode == 1
    assert b"does-not-exist.toml" in result.stderr


def test_malformed_toml_exits_1(tmp_path):
    config = tmp_path / "config.toml"
    _write_config(config, "this is not = valid toml [[\n")
    result = _run_cli("repair-config", env_extra={"GVM_CONFIG_PATH": str(config)})
    assert result.returncode == 1
    assert b"config.toml" in result.stderr


def test_unknown_flag_exits_2(tmp_path):
    config = tmp_path / "config.toml"
    _write_config(config, "schema_version = 1\nenabled_roots = []\n")
    result = _run_cli(
        "repair-config",
        "--bogus",
        env_extra={"GVM_CONFIG_PATH": str(config)},
    )
    assert result.returncode == 2


def test_usage_lists_repair_config():
    # No args at all triggers the top-level usage banner.
    result = _run_cli()
    assert result.returncode == 2
    assert b"repair-config" in result.stderr


def test_tilde_expansion_broken_path_detected(tmp_path):
    config = tmp_path / "config.toml"
    # ~/__definitely_not_a_real_path_for_p2c07__ should not exist.
    _write_config(
        config,
        "schema_version = 1\n"
        'enabled_roots = ["~/__definitely_not_a_real_path_for_p2c07__"]\n',
    )
    result = _run_cli("repair-config", env_extra={"GVM_CONFIG_PATH": str(config)})
    assert result.returncode == 0
    assert b"__definitely_not_a_real_path_for_p2c07__" in result.stdout


# --- TDD-3 realistic-fixture variants (parsing + filesystem-edge) ------


def test_drift_table_and_schema_version_preserved(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good-skills"
    good.mkdir()
    broken = tmp_path / "broken"
    _write_config(
        config,
        f"schema_version = 1\n"
        f'enabled_roots = ["{good.as_posix()}", "{broken.as_posix()}"]\n'
        f"\n"
        f"[drift]\n"
        f"enabled = true\n"
        f'baseline_path = "/tmp/baseline.json"\n',
    )
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0, result.stderr
    text = config.read_text(encoding="utf-8")
    assert "schema_version = 1" in text
    assert "[drift]" in text
    assert "enabled = true" in text
    assert 'baseline_path = "/tmp/baseline.json"' in text


def test_utf8_bom_handled(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good"
    good.mkdir()
    body = (f'schema_version = 1\nenabled_roots = ["{good.as_posix()}"]\n').encode(
        "utf-8"
    )
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_bytes(b"\xef\xbb\xbf" + body)
    result = _run_cli("repair-config", env_extra={"GVM_CONFIG_PATH": str(config)})
    assert result.returncode == 0
    assert b"no broken" in result.stdout


def test_mixed_broken_good_preserves_good_order(tmp_path):
    config = tmp_path / "config.toml"
    g1 = tmp_path / "g1"
    g2 = tmp_path / "g2"
    g1.mkdir()
    g2.mkdir()
    broken = tmp_path / "broken"
    _write_config(
        config,
        f"schema_version = 1\n"
        f'enabled_roots = ["{g1.as_posix()}", "{broken.as_posix()}", "{g2.as_posix()}"]\n',
    )
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0
    text = config.read_text(encoding="utf-8")
    g1_pos = text.index(g1.as_posix())
    g2_pos = text.index(g2.as_posix())
    assert g1_pos < g2_pos
    assert broken.as_posix() not in text


def test_trailing_comment_on_inline_form_supported(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good"
    good.mkdir()
    broken = tmp_path / "broken"
    _write_config(
        config,
        f"schema_version = 1\n"
        f'enabled_roots = ["{good.as_posix()}", "{broken.as_posix()}"]  '
        f"# user comment about roots\n",
    )
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 0, result.stderr
    text = config.read_text(encoding="utf-8")
    assert broken.as_posix() not in text
    assert good.as_posix() in text


def test_non_string_array_element_refuses_to_rewrite(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good"
    good.mkdir()
    broken = tmp_path / "broken"
    _write_config(
        config,
        f"schema_version = 1\n"
        f'enabled_roots = ["{good.as_posix()}", "{broken.as_posix()}", 42]\n',
    )
    pre = config.read_bytes()
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 1
    assert b"non-string" in result.stderr
    # File must be unchanged.
    assert config.read_bytes() == pre


def test_multiline_enabled_roots_format_unsupported_loud_failure(tmp_path):
    config = tmp_path / "config.toml"
    good = tmp_path / "good"
    good.mkdir()
    broken = tmp_path / "broken"
    _write_config(
        config,
        f"schema_version = 1\n"
        f"enabled_roots = [\n"
        f'  "{good.as_posix()}",\n'
        f'  "{broken.as_posix()}",\n'
        f"]\n",
    )
    result = _run_cli(
        "repair-config", "--yes", env_extra={"GVM_CONFIG_PATH": str(config)}
    )
    assert result.returncode == 1
    assert b"unsupported" in result.stderr.lower() or b"format" in result.stderr.lower()
