"""Root conftest — exposes shared test helpers.

Adds the `tests/` directory to `sys.path` so nested test modules can
import sibling helper modules like `_paths` (DRY — single source of truth
for cross-tree paths used across multiple test files).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))


# --- Global-rules tier isolation (P41-C03, ADR-RT-018) -------------------
# C03 makes an ABSENT global manifest an audited `global-manifest-absent`
# event + first-seen stderr. A real install runs `gvm-hooks init-global`, so
# the default global.rules.toml is PRESENT; absence only happens if the
# operator deletes it. The per-skill dispatch suite, however, runs in tmp GVM
# homes that never bootstrap the default — so without isolation every such
# dispatch would now emit the absent-audit and break exact-record assertions
# (the ~26 tests the C01 deferral note predicted, specs/forward-notes.md
# §P41-C03).
#
# The fix mirrors how these tests already pin GVM_CONFIG_PATH / GVM_REGISTRY_PATH
# / GVM_AUDIT_PATH to controlled tmp values: pin GVM_GLOBAL_RULES_PATH to a
# PRESENT-but-INERT global manifest. Its single rule fires on `PreToolUse:WebFetch`
# — a real (allowlist-valid) tool that the per-skill dispatch suite never fires
# (those tests use Read/Write/Edit/Bash/Stop/PostToolUse) — so the global tier
# contributes zero matches and zero absent-audits, staying fully transparent.
# (The event grammar enforces a fixed tool allowlist, so a synthetic sentinel
# tool would fail-closed; WebFetch is valid AND unused by these tests.) Tests
# that DO exercise the global tier (test_global_rules_dispatch / _cli) build
# their own env and override this value, so the isolation never masks them.
_INERT_GLOBAL_MANIFEST = """\
schema_version = 1
description = "Inert global manifest for the per-skill dispatch test suite (P41-C03 isolation)."

[[rules]]
name = "gvm-test-inert-global-rule"
event = "PreToolUse:WebFetch"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "WebFetch"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "GVM_INERT_SENTINEL_NEVER_PRESENT"
"""


@pytest.fixture(scope="session")
def _inert_global_manifest_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("gvm-global-isolation") / "global.rules.toml"
    path.write_text(_INERT_GLOBAL_MANIFEST, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _isolate_global_rules_tier(
    _inert_global_manifest_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pin GVM_GLOBAL_RULES_PATH to a present-but-inert manifest so the global
    tier is transparent to tests that aren't exercising it. Subprocess dispatch
    tests inherit this via `**os.environ`; tests that set their own
    GVM_GLOBAL_RULES_PATH override it."""
    monkeypatch.setenv("GVM_GLOBAL_RULES_PATH", str(_inert_global_manifest_path))


@pytest.fixture(autouse=True)
def _clear_deprecation_warning_dedup() -> None:
    """Reset the process-lifetime deprecation-warning dedup set between tests
    (review I-10, R30). `manifest._EMITTED_DEPRECATION_WARNINGS` is a module
    global that suppresses repeat warnings within a process (correct for
    production: one process per hook fire). In-process pytest accumulates it
    across functions, so a test asserting a deprecation warning fires could be
    silently contaminated by a prior test that already emitted the same
    `(path, rule, key)` tuple. `tmp_path` uniqueness masks this today; clearing
    before and after each test removes the latent hazard without touching the
    production singleton semantics."""
    from gvm_hooks import manifest as _manifest_mod

    _manifest_mod._EMITTED_DEPRECATION_WARNINGS.clear()
    yield
    _manifest_mod._EMITTED_DEPRECATION_WARNINGS.clear()
