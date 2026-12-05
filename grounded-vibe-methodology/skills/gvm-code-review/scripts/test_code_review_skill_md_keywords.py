"""Keyword presence test for `/gvm-code-review` SKILL.md (partial TC-PP-1-01).

The full PP-1 verifier (P13-C03) scans every affected SKILL.md across the
plugin tree. This chunk-level test covers the gvm-code-review side: the
SKILL.md must reference Panel E (Concurrency & Timing, general) and Panel F
(Stub Detection, conditional), the prompt/allowlist/promotion helpers, the
findings JSON sidecar producer, and the violation_type vocabulary.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SKILL_MD = Path(__file__).resolve().parents[1] / "SKILL.md"


@pytest.fixture(scope="module")
def skill_text() -> str:
    return SKILL_MD.read_text(encoding="utf-8")


REQUIRED_KEYWORDS = (
    "Panel E",  # Concurrency & Timing (general)
    "Panel F",  # Stub Detection (conditional)
    "stub-detection",
    "_panel_e_prompt",
    "_allowlist",
    "_sd5_promotion",
    "_findings_serialiser",
    "code-review-NNN.findings.json",
    "unregistered",
    "expired",
    "namespace_violation",
    # P12-C08 — Panel B EBT contract/collaboration lint (testing-mandates ADR-508).
    # The single-source refactor moved this to the EBT-LINT-* contract IDs in
    # ebt-lint-rules.md; SKILL.md cites the contract surface, not the helper
    # module/function names, so the keywords assert the contract IDs.
    "EBT-LINT-CALLERS",
    "rainsberger",
    "metz",
    "ADR-503",
    "ADR-504",
    "ADR-508",
    "EBT-LINT-API",
    "EBT-LINT-BOUNDARIES",
    "ebt_boundaries_path",
    # P13-C02 — first-run migration hook (pipeline-propagation ADR-608, TC-PP-8-02)
    "schema_version",
    "gvm-migrate-calibration",  # script display name (hyphens)
    "gvm_migrate_calibration",  # module name (underscores) — invoked via python -m
    "ADR-608",
    "TC-PP-8-02",
)


def test_skill_md_first_run_hook_offers_migration_options(skill_text: str):
    # Per ADR-608 sequence: the AskUserQuestion options must match verbatim so
    # the practitioner sees a clear binary choice with an explicit consequence
    # for deferring.
    assert "Yes, run gvm-migrate-calibration now" in skill_text, (
        "ADR-608 first-run hook is missing the affirmative option"
    )
    assert "Skip (legacy calibration retained)" in skill_text, (
        "ADR-608 first-run hook is missing the deferred-consequence option"
    )


def test_skill_md_first_run_hook_covers_both_missing_cases(skill_text: str):
    # The hook must trigger when (a) the file has no frontmatter, OR (b) the
    # frontmatter is present but does not declare schema_version. Both cases
    # are explicit in the ADR-608 sequence — drift between the two would let
    # half the legacy fleet through unmigrated.
    assert "no frontmatter" in skill_text.lower(), (
        "first-run hook does not name the no-frontmatter trigger"
    )
    assert "no schema_version" in skill_text or "no `schema_version`" in skill_text, (
        "first-run hook does not name the missing-schema_version trigger"
    )


@pytest.mark.parametrize("keyword", REQUIRED_KEYWORDS)
def test_skill_md_contains_keyword(skill_text: str, keyword: str):
    assert keyword in skill_text, (
        f"PP-1 keyword {keyword!r} missing from gvm-code-review/SKILL.md"
    )


@pytest.mark.parametrize("panel", ["Panel E", "Panel F"])
def test_skill_md_dispatches_panel_in_parallel(skill_text: str, panel: str):
    # The bug this guards against is a panel being described elsewhere (e.g. in
    # its definition or an "always-on" blurb) without being wired into the
    # step-4 parallel dispatch. So bound the check to the dispatch step itself,
    # not the whole file — a co-location check across the whole document would
    # pass on the definition alone even if step 4 were deleted.
    # Panel E = Concurrency & Timing (general, wired via the "A, B, C, D, E"
    # general set); Panel F = Stub Detection (conditional, named literally).
    start = skill_text.find("4. DISPATCH PARALLEL AGENTS")
    end = skill_text.find("5. SYNTHESISE RESULTS")
    assert start != -1 and end != -1 and end > start, (
        "step-4 dispatch block not found — cannot verify parallel wiring"
    )
    dispatch = skill_text[start:end]
    assert "PARALLEL" in dispatch.upper(), (
        "step-4 block does not state parallel dispatch"
    )
    wired = panel in dispatch or (panel == "Panel E" and "A, B, C, D, E" in dispatch)
    assert wired, (
        f"{panel} is not wired into the step-4 parallel dispatch block"
    )


def test_skill_md_documents_serialise_step(skill_text: str):
    # The serialise-findings step must be discoverable as a heading.
    assert (
        "SERIALISE FINDINGS" in skill_text
        or "Serialise findings" in skill_text
        or "serialise findings" in skill_text
    )


def test_skill_md_names_ndjson_sidecar_format(skill_text: str):
    # Sidecar is NDJSON — readers must be able to find this fact.
    assert "NDJSON" in skill_text or "one JSON object per line" in skill_text
