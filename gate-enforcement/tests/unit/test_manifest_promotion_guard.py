"""Unit coverage for `manifest.check_promotion_guard` — P10-C02 (Slice J).

Covers ADR-RT-017 promotion semantics: only warn→block transitions in a
v2 registry under `surface_ready=false` are blocked; first-time-block
rules are exempt; warn→warn / block→block are non-promotions; the typed
exception carries the documented structured fields.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks.config import load_config
from gvm_hooks.errors import ManifestError, PromotionBlockedError
from gvm_hooks.manifest import check_promotion_guard, load_manifest
from gvm_hooks.registry import load_registry


def _write_registry_v2(path: Path, *, skills: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "skills": skills,
                "sessions": {},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )


def _entry(*, history: dict[str, str], manifest_path: Path) -> dict:
    return {
        "manifest_path": manifest_path.as_posix(),
        "last_seen_hash": "0" * 64,
        "first_registered_ts": "2026-05-01T00:00:00.000Z",
        "last_seen_ts": "2026-05-24T00:00:00.000Z",
        "rule_enforcement_history": history,
    }


def _write_manifest(
    path: Path,
    *,
    rules: list[tuple[str, str]],
) -> None:
    """rules: list of (rule_name, enforcement) pairs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["schema_version = 1\n"]
    for name, enforcement in rules:
        lines.append(
            f"""
[[rules]]
name = "{name}"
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
"""
        )
    path.write_text("".join(lines), encoding="utf-8")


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


def _setup(
    tmp_path: Path,
    *,
    rules: list[tuple[str, str]],
    history: dict[str, str],
    surface_ready: bool,
):
    manifest_path = tmp_path / "SKILL.rules.toml"
    registry_path = tmp_path / "registry.json"
    config_path = tmp_path / "config.toml"

    _write_manifest(manifest_path, rules=rules)
    _write_registry_v2(
        registry_path,
        skills={"my-skill": _entry(history=history, manifest_path=manifest_path)},
    )
    _write_config(config_path, surface_ready=surface_ready)

    manifest = load_manifest(manifest_path, skill_id="my-skill")
    registry = load_registry(registry_path)
    config = load_config(config_path)
    return manifest, registry, config, manifest_path


# --- Non-promotion paths -----------------------------------------------------


def test_first_time_block_rule_is_not_a_promotion(tmp_path: Path) -> None:
    manifest, registry, config, mp = _setup(
        tmp_path,
        rules=[("r1", "block")],
        history={},  # never recorded → initial state, not a promotion
        surface_ready=False,
    )
    pending = check_promotion_guard(
        manifest,
        skill_id="my-skill",
        registry=registry,
        config=config,
        manifest_path=mp,
    )
    assert pending == frozenset()


def test_warn_to_warn_no_promotion(tmp_path: Path) -> None:
    manifest, registry, config, mp = _setup(
        tmp_path,
        rules=[("r1", "warn")],
        history={"r1": "warn"},
        surface_ready=False,
    )
    pending = check_promotion_guard(
        manifest,
        skill_id="my-skill",
        registry=registry,
        config=config,
        manifest_path=mp,
    )
    assert pending == frozenset()


def test_block_to_block_no_promotion(tmp_path: Path) -> None:
    """Rule was already at block; manifest still at block → no transition."""
    manifest, registry, config, mp = _setup(
        tmp_path,
        rules=[("r1", "block")],
        history={"r1": "block"},
        surface_ready=False,
    )
    pending = check_promotion_guard(
        manifest,
        skill_id="my-skill",
        registry=registry,
        config=config,
        manifest_path=mp,
    )
    assert pending == frozenset()


def test_skill_absent_from_registry_treats_all_rules_as_initial(
    tmp_path: Path,
) -> None:
    """A manifest for a skill the registry has never seen → all rules initial."""
    manifest_path = tmp_path / "SKILL.rules.toml"
    registry_path = tmp_path / "registry.json"
    config_path = tmp_path / "config.toml"
    _write_manifest(manifest_path, rules=[("r1", "block"), ("r2", "warn")])
    _write_registry_v2(registry_path, skills={})  # empty
    _write_config(config_path, surface_ready=False)

    manifest = load_manifest(manifest_path, skill_id="unseen-skill")
    registry = load_registry(registry_path)
    config = load_config(config_path)

    pending = check_promotion_guard(
        manifest,
        skill_id="unseen-skill",
        registry=registry,
        config=config,
        manifest_path=manifest_path,
    )
    assert pending == frozenset()


# --- Promotion-blocked paths -------------------------------------------------


def test_warn_to_block_with_surface_ready_false_raises(tmp_path: Path) -> None:
    manifest, registry, config, mp = _setup(
        tmp_path,
        rules=[("r1", "block")],
        history={"r1": "warn"},
        surface_ready=False,
    )
    with pytest.raises(PromotionBlockedError) as excinfo:
        check_promotion_guard(
            manifest,
            skill_id="my-skill",
            registry=registry,
            config=config,
            manifest_path=mp,
        )
    exc = excinfo.value
    assert exc.rule_name == "r1"
    assert exc.skill_id == "my-skill"
    assert exc.prior_enforcement == "warn"
    assert exc.proposed_enforcement == "block"
    assert exc.manifest_path == mp
    assert "gvm-hooks visibility confirm-ready" in str(exc)
    assert "GE-34" in str(exc)


def test_warn_to_block_with_surface_ready_absent_raises(tmp_path: Path) -> None:
    """Missing surface_ready key → treated as False per ADR-RT-017."""
    manifest_path = tmp_path / "SKILL.rules.toml"
    registry_path = tmp_path / "registry.json"
    config_path = tmp_path / "config.toml"
    _write_manifest(manifest_path, rules=[("r1", "block")])
    _write_registry_v2(
        registry_path,
        skills={
            "my-skill": _entry(history={"r1": "warn"}, manifest_path=manifest_path)
        },
    )
    # Config has no [visibility] table at all → surface_ready absent.
    skills_root = config_path.parent / "skills_root"
    skills_root.mkdir(exist_ok=True)
    config_path.write_text(
        f'schema_version = 1\nenabled_roots = ["{skills_root.as_posix()}"]\n',
        encoding="utf-8",
    )

    manifest = load_manifest(manifest_path, skill_id="my-skill")
    registry = load_registry(registry_path)
    config = load_config(config_path)

    with pytest.raises(PromotionBlockedError):
        check_promotion_guard(
            manifest,
            skill_id="my-skill",
            registry=registry,
            config=config,
            manifest_path=manifest_path,
        )


# --- Promotion-admitted paths -----------------------------------------------


def test_warn_to_block_with_surface_ready_true_returns_pending_pair(
    tmp_path: Path,
) -> None:
    manifest, registry, config, mp = _setup(
        tmp_path,
        rules=[("r1", "block")],
        history={"r1": "warn"},
        surface_ready=True,
    )
    pending = check_promotion_guard(
        manifest,
        skill_id="my-skill",
        registry=registry,
        config=config,
        manifest_path=mp,
    )
    assert pending == frozenset({("my-skill", "r1")})


def test_multi_rule_partial_promotion_returns_only_promoted_pairs(
    tmp_path: Path,
) -> None:
    """Three rules: one promoted, one non-promotion, one initial-block. Only the
    promoted one appears in pending."""
    manifest, registry, config, mp = _setup(
        tmp_path,
        rules=[("promoted", "block"), ("steady", "warn"), ("initial-block", "block")],
        history={"promoted": "warn", "steady": "warn"},  # "initial-block" absent
        surface_ready=True,
    )
    pending = check_promotion_guard(
        manifest,
        skill_id="my-skill",
        registry=registry,
        config=config,
        manifest_path=mp,
    )
    assert pending == frozenset({("my-skill", "promoted")})


# --- Exception hierarchy + composed message ---------------------------------


def test_PromotionBlockedError_is_subclass_of_ManifestError() -> None:
    """ADR-CC-006: stage-4 caller's existing `except ManifestError` MUST catch it."""
    assert issubclass(PromotionBlockedError, ManifestError)


def test_PromotionBlockedError_composed_message_includes_all_fields(
    tmp_path: Path,
) -> None:
    mp = tmp_path / "fake.toml"
    exc = PromotionBlockedError(
        rule_name="r1",
        skill_id="s1",
        prior_enforcement="warn",
        proposed_enforcement="block",
        manifest_path=mp,
    )
    s = str(exc)
    assert "r1" in s
    assert "s1" in s
    assert "warn" in s
    assert "block" in s
    assert str(mp) in s
    assert "gvm-hooks visibility confirm-ready" in s
    assert "GE-34" in s


def test_PromotionBlockedError_explicit_message_overrides_composed(
    tmp_path: Path,
) -> None:
    """Caller can pass an explicit message; structured fields still attach."""
    exc = PromotionBlockedError(
        "custom explicit text",
        rule_name="r1",
        skill_id="s1",
        prior_enforcement="warn",
        proposed_enforcement="block",
        manifest_path=tmp_path / "fake.toml",
    )
    assert str(exc) == "custom explicit text"
    assert exc.rule_name == "r1"
