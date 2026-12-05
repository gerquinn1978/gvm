"""Manifest-load + NFR-1 timing tests for the roster-validation hook — P9-C01.

Gate-enforcement chunk: P9-C01 (roster-validation contract cleanup).
Tests the P35-C02 gvm-plugin deliverable manifest (`SKILL.rules.toml`).


Two concerns, both keyed off the real `gvm-design-system/SKILL.rules.toml`
deliverable:

1. **Manifest load** — the authored manifest parses through the framework's
   own `load_manifest`, declares `schema_version`, and produces exactly the
   two `[[rules]]` (`PostToolUse:Write` / `PostToolUse:Edit`) the
   hook-integration spec contracts (ADR-404). Each rule's `predicate.config`
   additionally satisfies the predicate's own `validate_config` — together
   that is "both rules validate" (spec §8).
2. **NFR-1** — the predicate's warm-interpreter per-event cost on a 600-line
   roster fixture is under the 200 ms budget (§7 NFR-1).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import MappingProxyType

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.manifest import load_manifest
from gvm_hooks.predicates import REGISTRY, roster_validation

from _paths import REAL_MANIFEST as _REAL_MANIFEST  # noqa: E402  (shared DRY)
from _paths import RESOLVER_SCRIPTS_DIR as _RESOLVER_SCRIPTS_DIR  # noqa: E402

# The three generated index files (ADR-406) — the manifest globs must NOT
# match any of them.
_INDEX_FILES = (
    "domain-specialists.md",
    "stack-specialists.md",
    "industry-specialists.md",
)

_NFR1_BUDGET_MS = 200.0


# --- Roster fixtures (mirror P31-C01 / P35-C01 validator-test fixtures) ----

_F = chr(96) * 3

_EXPERT_TABLE = (
    "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
    "|---|---|---|---|---|---|\n"
    "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
)
_WORK_TABLE = (
    "| Specificity | Depth | Currency | Influence | Classification |\n"
    "|---|---|---|---|---|\n"
    "| 5 | 5 | 4 | 5 | Canonical |\n"
)
_CLEAN_ROSTER = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Fowler grounds refactoring reviews.
"""


# --- Manifest-load tests --------------------------------------------------


def test_real_manifest_parses_with_two_rules() -> None:
    """The authored `SKILL.rules.toml` loads through `load_manifest` without
    error, declares `schema_version`, and produces exactly two rules."""
    manifest = load_manifest(_REAL_MANIFEST, skill_id="gvm-design-system")

    assert manifest.skill_id == "gvm-design-system"
    assert manifest.schema_version == 1
    assert len(manifest.rules) == 2


def test_real_manifest_rules_match_adr_404() -> None:
    """Both rules match the ADR-404 contract: a Write rule and an Edit rule,
    both `block` / `fail-closed` / `schema-discipline`, both naming the
    `roster-validation` predicate."""
    manifest = load_manifest(_REAL_MANIFEST, skill_id="gvm-design-system")
    by_event = {rule.event: rule for rule in manifest.rules}

    assert set(by_event) == {"PostToolUse:Write", "PostToolUse:Edit"}
    assert by_event["PostToolUse:Write"].name == "roster-validation-on-write"
    assert by_event["PostToolUse:Edit"].name == "roster-validation-on-edit"

    for rule in manifest.rules:
        assert rule.enforcement == "block"
        assert rule.on_error == "fail-closed"
        assert rule.failure_mode == "schema-discipline"
        assert rule.predicate.type == "roster-validation"

    # The predicate the manifest names is the one P35-C01 registered.
    assert REGISTRY["roster-validation"] is roster_validation


def test_real_manifest_config_passes_validate_config() -> None:
    """Each rule's `predicate.config` satisfies the predicate's own
    `validate_config` — the second half of "both rules validate" (§8).
    `load_manifest` does not call `validate_config` (deferred to P5-C03), so
    this asserts it directly."""
    manifest = load_manifest(_REAL_MANIFEST, skill_id="gvm-design-system")
    for rule in manifest.rules:
        # Raises ConfigError on malformed config — a clean return is the pass.
        roster_validation.validate_config(rule.predicate.config)


def test_real_manifest_both_rules_share_identical_config() -> None:
    """ADR-404 / NFR-2: the two rules' predicate config is identical — one
    source for the roster file set and the cross-tree paths."""
    manifest = load_manifest(_REAL_MANIFEST, skill_id="gvm-design-system")
    write_cfg, edit_cfg = (dict(r.predicate.config) for r in manifest.rules)
    assert write_cfg == edit_cfg


def test_real_manifest_globs_exclude_generated_index_files() -> None:
    """ADR-406: the `roster_globs` must not match any of the three generated
    index files — those are validated by `validate_roster`'s VAL-4 pass, not
    by this per-file hook. A glob that catches `domain-specialists.md` is a
    defect."""
    manifest = load_manifest(_REAL_MANIFEST, skill_id="gvm-design-system")
    for rule in manifest.rules:
        globs = rule.predicate.config["roster_globs"]
        for index_file in _INDEX_FILES:
            matched = [g for g in globs if Path(index_file).match(g)]
            assert not matched, (
                f"rule {rule.name!r}: glob(s) {matched} wrongly match the "
                f"generated index file {index_file!r} (ADR-406)"
            )


# --- NFR-1 warm-interpreter timing ---------------------------------------


def _event(file_path: str) -> CanonicalEvent:
    return CanonicalEvent(
        kind="PostToolUse",
        tool="Write",
        args=MappingProxyType({"file_path": file_path}),
        result=None,
        session_id="nfr1",
        session_start_ts="2026-05-17T10:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )


def test_nfr1_warm_evaluate_under_budget(tmp_path) -> None:
    """NFR-1 (§7): the predicate's warm per-event cost on a 600-line roster
    fixture is under 200 ms. The first call pays the one-time cross-tree
    import of `validate_file`; the timed call is warm."""
    # A ~600-line clean roster file — `_CLEAN_ROSTER` plus padding prose.
    padding = "\n".join(f"Line {i} of supplementary role notes." for i in range(570))
    roster = tmp_path / "architecture-specialists.md"
    roster.write_text(_CLEAN_ROSTER + padding + "\n", encoding="utf-8")
    assert roster.read_text(encoding="utf-8").count("\n") >= 600

    config = {
        "resolver_scripts_dir": str(_RESOLVER_SCRIPTS_DIR),
        "roster_root": str(tmp_path),
        "roster_globs": ["*.md"],
    }
    event = _event(str(roster.resolve()))

    # Warm: first call resolves + caches `validate_file` (ADR-402).
    warm = roster_validation.evaluate(event, config)
    assert warm.passed is True

    # Timed: fastest of several warm calls, to damp scheduler noise.
    best_ms = min(_elapsed_ms(event, config) for _ in range(5))
    assert best_ms < _NFR1_BUDGET_MS, (
        f"warm evaluate took {best_ms:.1f} ms, over the {_NFR1_BUDGET_MS:.0f} ms "
        f"NFR-1 budget"
    )


def _elapsed_ms(event: CanonicalEvent, config: dict) -> float:
    start = time.perf_counter()
    roster_validation.evaluate(event, config)
    return (time.perf_counter() - start) * 1000.0


# Ensure the roster scripts dir does not leak onto `sys.path` for other test
# modules if this module's evaluate call was the first to warm the cache.
def test_sys_path_only_carries_scripts_dir_once() -> None:
    """Hygiene: a successful lazy import inserts `resolver_scripts_dir` exactly
    once (P35-C01 I-1) — assert no duplicate insertion across calls."""
    occurrences = [p for p in sys.path if p == str(_RESOLVER_SCRIPTS_DIR.resolve())]
    assert len(occurrences) <= 1
