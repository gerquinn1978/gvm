"""Shared test paths — single source of truth (Hunt & Thomas DRY).

Replaces independent `parents[N]` derivations in
`tests/unit/test_roster_validation.py`,
`tests/unit/test_roster_validation_manifest.py`,
`tests/unit/test_citation_extraction.py`, and
`tests/integration/test_roster_validation_dispatch.py`. A future
repository restructure changes the depth here once, not in four files.
"""

from __future__ import annotations

from pathlib import Path

#: Repository root — two levels above `tests/` (gate-enforcement project
#: root one level up, then the umbrella `grounded_vibe_methodology` repo).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

#: Cross-tree gvm-design-system scripts directory (ADR-402). Contains the
#: bare-name modules (`_roster_validator`, `_format_scaffold`,
#: `_roster_parser`, `_citation_resolver`, …) that `gvm_hooks` predicates
#: import lazily at first-evaluate time.
RESOLVER_SCRIPTS_DIR = (
    _PROJECT_ROOT
    / "grounded-vibe-methodology"
    / "skills"
    / "gvm-design-system"
    / "scripts"
)

#: The live plugin manifest the integration test loads + edits.
REAL_MANIFEST = (
    _PROJECT_ROOT
    / "grounded-vibe-methodology"
    / "skills"
    / "gvm-design-system"
    / "SKILL.rules.toml"
)

#: The framework's OWN dogfood manifest (gate-enforcement self-enforcement).
#: One level up from `tests/`. The P7-C03 self-dogfood acceptance test loads
#: this to assert the authored `pytest-after-source-edit` rules parse cleanly.
GATE_ENFORCEMENT_MANIFEST = Path(__file__).resolve().parent.parent / "SKILL.rules.toml"
