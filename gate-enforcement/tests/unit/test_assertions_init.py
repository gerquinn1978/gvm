"""Tests for the `gvm_hooks.assertions` package registry (P7-C07).

The registry maps tail-check assertion-type strings to assertion modules,
mirroring `gvm_hooks.predicates.REGISTRY`. P7-C07 shipped `content-shape`;
P7-C06 / P7-C08 added `file-line-count` / `paired-files` via the same
alphabetical insertion-point convention.

Every registered module MUST expose:
- `BASELINE_SHAPE: Literal["single", "full-mapping"]`
- `evaluate(...)` callable
- `validate_config(config)` callable
"""

from __future__ import annotations

import pytest


def test_registry_contains_content_shape() -> None:
    from gvm_hooks.assertions import REGISTRY

    assert "content-shape" in REGISTRY


def test_registered_module_exposes_baseline_shape_constant() -> None:
    from gvm_hooks.assertions import REGISTRY

    mod = REGISTRY["content-shape"]
    assert getattr(mod, "BASELINE_SHAPE", None) in ("single", "full-mapping")


def test_registered_module_exposes_evaluate_callable() -> None:
    from gvm_hooks.assertions import REGISTRY

    mod = REGISTRY["content-shape"]
    assert callable(getattr(mod, "evaluate", None))


def test_registered_module_exposes_validate_config_callable() -> None:
    from gvm_hooks.assertions import REGISTRY

    mod = REGISTRY["content-shape"]
    assert callable(getattr(mod, "validate_config", None))


def test_unknown_assertion_type_raises_key_error() -> None:
    from gvm_hooks.assertions import REGISTRY

    with pytest.raises(KeyError):
        REGISTRY["definitely-not-registered"]


def test_content_shape_baseline_shape_is_single() -> None:
    """Pinned by cross-skill-contracts §5.2 for content-shape."""
    from gvm_hooks.assertions import content_shape

    assert content_shape.BASELINE_SHAPE == "single"


def test_registry_contains_paired_files() -> None:
    from gvm_hooks.assertions import REGISTRY

    assert "paired-files" in REGISTRY


def test_paired_files_baseline_shape_is_full_mapping() -> None:
    """Pinned by cross-skill-contracts §5.2 — paired-files needs the whole
    baselines mapping (full-mapping dispatch)."""
    from gvm_hooks.assertions import paired_files

    assert paired_files.BASELINE_SHAPE == "full-mapping"


def test_registry_keys_match_module_predicate_types() -> None:
    """Every registry key equals its module's `_PREDICATE_TYPE` error name."""
    from gvm_hooks.assertions import REGISTRY

    for key, mod in REGISTRY.items():
        assert getattr(mod, "_PREDICATE_TYPE", key) == key
