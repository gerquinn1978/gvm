"""Hard Gate 8 acceptance smoke for the warn→block promotion guard — P10-C02 (Slice J).

TDD-1 outside-in: this test is the FIRST deliverable for P10-C02. It transitions
Red → Green during the chunk. Red proves `check_promotion_guard` and
`migrate_registry_v1_to_v2` do not exist; Green proves the GE-34 block-mode
promotion-safety precondition fires correctly per runtime-substrate ADR-RT-017.

Exercises the seam directly (no full dispatch round-trip):
  load_registry → migrate_registry_v1_to_v2 → load_registry (v2) →
  load_manifest → check_promotion_guard

The runtime stage-4 + stage-6 wiring is covered by tests/unit/test_runtime.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _write_registry_v1(path: Path, *, skills: dict | None = None) -> None:
    """Seed a v1 registry — no rule_enforcement_history field on skills."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema_version": 1,
        "skills": skills or {},
        "sessions": {},
        "seen_outside_roots": [],
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


def _write_registry_v2(path: Path, *, skills: dict) -> None:
    """Seed a v2 registry — skills carry rule_enforcement_history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema_version": 2,
        "skills": skills,
        "sessions": {},
        "seen_outside_roots": [],
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


def _write_manifest(path: Path, *, rule_name: str, enforcement: str) -> None:
    """Seed a minimal SKILL.rules.toml with one rule."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""schema_version = 1

[[rules]]
name = "{rule_name}"
event = "PreToolUse:Bash"
enforcement = "{enforcement}"
failure_mode = "protocol-drift"
gated_artefact_or_tool = "Bash"

[rules.predicate]
type = "tool-sequence"

[rules.predicate.config]
after_tool = "Read"
expected_tool = "Write"
within_next_n_calls = 1
""",
        encoding="utf-8",
    )


def _write_config(path: Path, *, surface_ready: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    skills_root = path.parent / "skills_root"
    skills_root.mkdir(exist_ok=True)
    sr = "true" if surface_ready else "false"
    path.write_text(
        "schema_version = 1\n"
        f'enabled_roots = ["{skills_root.as_posix()}"]\n'
        "[visibility]\n"
        f"surface_ready = {sr}\n",
        encoding="utf-8",
    )


def _skill_v2_entry(
    *,
    history: dict[str, str],
    manifest_path: Path,
) -> dict:
    return {
        "manifest_path": manifest_path.as_posix(),
        "last_seen_hash": "0" * 64,
        "first_registered_ts": "2026-05-01T00:00:00.000Z",
        "last_seen_ts": "2026-05-24T00:00:00.000Z",
        "rule_enforcement_history": history,
    }


def test_warn_to_block_with_surface_ready_false_raises_PromotionBlockedError(
    tmp_path: Path,
) -> None:
    from gvm_hooks.config import load_config
    from gvm_hooks.errors import PromotionBlockedError
    from gvm_hooks.manifest import check_promotion_guard, load_manifest
    from gvm_hooks.registry import load_registry

    manifest = tmp_path / "SKILL.rules.toml"
    registry_path = tmp_path / "registry.json"
    config_path = tmp_path / "config.toml"

    _write_manifest(manifest, rule_name="my-rule", enforcement="block")
    _write_registry_v2(
        registry_path,
        skills={
            "my-skill": _skill_v2_entry(
                history={"my-rule": "warn"}, manifest_path=manifest
            )
        },
    )
    _write_config(config_path, surface_ready=False)

    registry = load_registry(registry_path)
    cfg = load_config(config_path)
    loaded = load_manifest(manifest, skill_id="my-skill")

    with pytest.raises(PromotionBlockedError) as excinfo:
        check_promotion_guard(
            loaded,
            skill_id="my-skill",
            registry=registry,
            config=cfg,
            manifest_path=manifest,
        )

    exc = excinfo.value
    assert exc.rule_name == "my-rule"
    assert exc.skill_id == "my-skill"
    assert exc.prior_enforcement == "warn"
    assert exc.proposed_enforcement == "block"
    assert exc.manifest_path == manifest
    assert "gvm-hooks visibility confirm-ready" in str(exc)


def test_warn_to_block_with_surface_ready_true_returns_pending_pair(
    tmp_path: Path,
) -> None:
    from gvm_hooks.config import load_config
    from gvm_hooks.manifest import check_promotion_guard, load_manifest
    from gvm_hooks.registry import load_registry

    manifest = tmp_path / "SKILL.rules.toml"
    registry_path = tmp_path / "registry.json"
    config_path = tmp_path / "config.toml"

    _write_manifest(manifest, rule_name="my-rule", enforcement="block")
    _write_registry_v2(
        registry_path,
        skills={
            "my-skill": _skill_v2_entry(
                history={"my-rule": "warn"}, manifest_path=manifest
            )
        },
    )
    _write_config(config_path, surface_ready=True)

    registry = load_registry(registry_path)
    cfg = load_config(config_path)
    loaded = load_manifest(manifest, skill_id="my-skill")

    pending = check_promotion_guard(
        loaded,
        skill_id="my-skill",
        registry=registry,
        config=cfg,
        manifest_path=manifest,
    )

    assert pending == frozenset({("my-skill", "my-rule")})


def test_first_time_block_rule_is_not_a_promotion(tmp_path: Path) -> None:
    """No prior history → block is the initial state → not a promotion."""
    from gvm_hooks.config import load_config
    from gvm_hooks.manifest import check_promotion_guard, load_manifest
    from gvm_hooks.registry import load_registry

    manifest = tmp_path / "SKILL.rules.toml"
    registry_path = tmp_path / "registry.json"
    config_path = tmp_path / "config.toml"

    _write_manifest(manifest, rule_name="my-rule", enforcement="block")
    # Empty history — the rule has never been recorded before.
    _write_registry_v2(
        registry_path,
        skills={"my-skill": _skill_v2_entry(history={}, manifest_path=manifest)},
    )
    _write_config(config_path, surface_ready=False)  # would block if a promotion

    registry = load_registry(registry_path)
    cfg = load_config(config_path)
    loaded = load_manifest(manifest, skill_id="my-skill")

    pending = check_promotion_guard(
        loaded,
        skill_id="my-skill",
        registry=registry,
        config=cfg,
        manifest_path=manifest,
    )

    assert pending == frozenset()


def test_v1_registry_migrates_to_v2_with_empty_history(tmp_path: Path) -> None:
    """End-to-end: v1 registry → migrate → reload → skill carries empty history."""
    from gvm_hooks.registry import load_registry, migrate_registry_v1_to_v2

    registry_path = tmp_path / "registry.json"
    manifest = tmp_path / "SKILL.rules.toml"

    _write_registry_v1(
        registry_path,
        skills={
            "my-skill": {
                "manifest_path": manifest.as_posix(),
                "last_seen_hash": "0" * 64,
                "first_registered_ts": "2026-05-01T00:00:00.000Z",
                "last_seen_ts": "2026-05-24T00:00:00.000Z",
            }
        },
    )

    migrate_registry_v1_to_v2(registry_path)

    registry = load_registry(registry_path)
    assert registry.schema_version == 2
    skill = registry.skills["my-skill"]
    assert dict(skill.rule_enforcement_history) == {}
