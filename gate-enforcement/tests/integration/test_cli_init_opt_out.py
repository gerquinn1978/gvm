"""P2-C05 ★ Outside-in acceptance tests for `init` / `opt-out` / `unregister` CLI.

Subprocess-driven; mirrors the PYTHONPATH-injection pattern from
`test_smoke_mvp1.py` so the tests run under conda-shadowed venvs.

The Hard Gate 8 smoke for P2-C05 is exactly this file's pytest invocation.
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


# --- init ----------------------------------------------------------------


def test_init_scaffolds_a_valid_manifest(tmp_path: Path) -> None:
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    result = _run_cli("init", str(skill_dir))
    assert result.returncode == 0, (
        f"expected exit 0, got {result.returncode}; stderr={result.stderr.decode()!r}"
    )
    manifest = skill_dir / "SKILL.rules.toml"
    assert manifest.exists(), "init must create SKILL.rules.toml"
    # The stub MUST parse cleanly via the P2-C02 validator.
    sys.path.insert(0, str(_SRC_ROOT))
    try:
        from gvm_hooks.manifest import load_manifest

        load_manifest(manifest, skill_id="test-skill")  # raises on any defect
    finally:
        sys.path.remove(str(_SRC_ROOT))


def test_init_creates_parent_directories(tmp_path: Path) -> None:
    skill_dir = tmp_path / "deep" / "nested" / "skill"
    # NB: parents not created.
    result = _run_cli("init", str(skill_dir))
    assert result.returncode == 0, result.stderr.decode()
    assert (skill_dir / "SKILL.rules.toml").exists()


def test_init_refuses_overwrite_when_manifest_exists(tmp_path: Path) -> None:
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    manifest = skill_dir / "SKILL.rules.toml"
    manifest.write_text("# do not overwrite", encoding="utf-8")
    result = _run_cli("init", str(skill_dir))
    assert result.returncode == 1, "init must refuse to overwrite existing manifest"
    assert b"SKILL.rules.toml" in result.stderr
    assert manifest.read_text(encoding="utf-8") == "# do not overwrite"


# --- opt-out -------------------------------------------------------------


def test_opt_out_creates_no_rules_marker(tmp_path: Path) -> None:
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    result = _run_cli("opt-out", str(skill_dir))
    assert result.returncode == 0, result.stderr.decode()
    marker = skill_dir / "SKILL.no-rules"
    assert marker.exists()
    assert marker.read_text(encoding="utf-8") == "", (
        "marker must be empty per ADR-RA-002"
    )


def test_opt_out_creates_parent_directories(tmp_path: Path) -> None:
    skill_dir = tmp_path / "deep" / "skill"
    result = _run_cli("opt-out", str(skill_dir))
    assert result.returncode == 0, result.stderr.decode()
    assert (skill_dir / "SKILL.no-rules").exists()


def test_opt_out_refuses_when_manifest_already_present(tmp_path: Path) -> None:
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.rules.toml").write_text(
        "schema_version = 1\n", encoding="utf-8"
    )
    result = _run_cli("opt-out", str(skill_dir))
    assert result.returncode == 1, (
        "opt-out must refuse when SKILL.rules.toml exists "
        "(both markers must not coexist per ADR-RT-008b)"
    )
    err = result.stderr.decode()
    assert "SKILL.rules.toml" in err
    assert "SKILL.no-rules" in err


def test_opt_out_idempotent_when_marker_already_exists(tmp_path: Path) -> None:
    """Re-opting-out is fine — the marker file content is unused, only presence matters."""
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.no-rules").touch()
    result = _run_cli("opt-out", str(skill_dir))
    assert result.returncode == 0, result.stderr.decode()


# --- unregister ----------------------------------------------------------


def test_unregister_against_empty_registry_exits_zero(tmp_path: Path) -> None:
    """Per registry.unregister_skill: idempotent no-op when id not present."""
    registry_path = tmp_path / "registered-skills.json"
    result = _run_cli(
        "unregister",
        "never-registered-skill",
        env_extra={"GVM_REGISTRY_PATH": str(registry_path)},
    )
    assert result.returncode == 0, result.stderr.decode()
    out = result.stdout.decode()
    assert "never-registered-skill" in out
    assert "not registered" in out


def test_unregister_removes_existing_skill(tmp_path: Path) -> None:
    registry_path = tmp_path / "registered-skills.json"
    # Pre-populate via the registry API directly.
    sys.path.insert(0, str(_SRC_ROOT))
    try:
        from gvm_hooks.registry import load_registry, register_skill

        register_skill(
            registry_path,
            skill_id="alpha",
            manifest_path=Path("/fake/SKILL.rules.toml"),
            manifest_hash="a" * 64,
            now_iso="2026-05-15T10:00:00.000Z",
        )
        result = _run_cli(
            "unregister", "alpha", env_extra={"GVM_REGISTRY_PATH": str(registry_path)}
        )
        assert result.returncode == 0, result.stderr.decode()
        out = result.stdout.decode()
        assert "alpha" in out
        assert "unregistered" in out
        reg = load_registry(registry_path)
        assert "alpha" not in reg.skills
    finally:
        sys.path.remove(str(_SRC_ROOT))


# --- usage / unknown subcommands -----------------------------------------


def test_no_args_prints_usage_and_exits_two() -> None:
    result = _run_cli()
    assert result.returncode == 2, result.stderr.decode()
    err = result.stderr.decode()
    for sub in ("init", "opt-out", "unregister", "dispatch"):
        assert sub in err, f"usage must list subcommand {sub!r}; stderr={err!r}"


def test_unknown_subcommand_prints_usage_and_exits_two() -> None:
    result = _run_cli("nonexistent-subcommand")
    assert result.returncode == 2
    assert (
        b"nonexistent-subcommand" in result.stderr or b"usage" in result.stderr.lower()
    )


def test_init_missing_path_arg_exits_two() -> None:
    result = _run_cli("init")
    assert result.returncode == 2


def test_opt_out_missing_path_arg_exits_two() -> None:
    result = _run_cli("opt-out")
    assert result.returncode == 2


def test_unregister_missing_id_arg_exits_two() -> None:
    result = _run_cli("unregister")
    assert result.returncode == 2


# --- dispatch (preservation of P1-C07 spike behaviour) -------------------


def test_dispatch_subcommand_still_recognised_after_rewrite(tmp_path) -> None:
    """The dispatch subcommand must remain recognised after the P2-C08
    Fowler-replace. With no config on disk and a malformed payload the
    pipeline exits 1 (stage-0 fallback), not 2 (unknown subcommand)."""
    nonexistent_config = tmp_path / "no-config.toml"
    result = _run_cli(
        "dispatch",
        env_extra={
            "GVM_CONFIG_PATH": str(nonexistent_config),
            "GVM_REGISTRY_PATH": str(tmp_path / "reg.json"),
            "GVM_AUDIT_PATH": str(tmp_path / "audit.jsonl"),
        },
    )
    # Stage-0 fails (config missing) \u2014 dispatch exits 1, not 2.
    assert result.returncode == 1, result.stderr.decode()
    err = result.stderr.decode()
    assert "no-config.toml" in err
