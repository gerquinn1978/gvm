"""Unit tests for `gvm_hooks.migrate` (P5-C05).

Spec: `specs/rule-authoring.md` ADR-RA-009 §6 pattern table. Every auto
pattern carries at least one example case, plus the P-TRIAGE regression
test for the literal-pipe-escape bug.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.migrate import (
    FlaggedSentence,
    MigratedRule,
    MigrationReport,
    _classify_sentence,
    _CONTRACT_VERBS,
    _PATTERNS,
    migrate,
)


# ---------------------------------------------------------------------------
# Pattern coverage — one canonical sentence per auto pattern.
# Each case asserts: classification produces a MigratedRule with the right
# predicate_type, pattern_id, and confidence (per spec §6 table).
# ---------------------------------------------------------------------------

PATTERN_CASES = [
    (
        "After reading shared-rules.md, log every cited expert.",
        "citation-extraction",
        "P-CITE",
        "high",
    ),
    (
        "Every .md write must be paired with a .html file.",
        "paired-file",
        "P-PAIR",
        "high",
    ),
    (
        "After Read, within 10 calls expect Bash.",
        "tool-sequence",
        "P-TOOLSEQ",
        "high",
    ),
    (
        "This skill produces output.json on Stop.",
        "artefact-existence",
        "P-EXIST",
        "medium",
    ),
    (
        "Dispatch 5 agents in parallel.",
        "parallel-dispatch",
        "P-PARALLEL",
        "high",
    ),
    (
        "SKILL.md must contain `Hard Gates`.",
        "content-shape",
        "P-CONTENT",
        "medium",
    ),
    (
        "Critical findings must be triaged before any subsequent Write.",
        "triage-bypass",
        "P-TRIAGE",
        "high",
    ),
]


@pytest.mark.parametrize("sentence,predicate_type,pattern_id,confidence", PATTERN_CASES)
def test_pattern_classifies_to_expected_type(
    sentence: str,
    predicate_type: str,
    pattern_id: str,
    confidence: str,
) -> None:
    result = _classify_sentence(
        sentence,
        line_no=1,
        source_file=Path("SKILL.md"),
        section="test-section",
    )
    assert isinstance(result, MigratedRule), f"expected MigratedRule, got {result!r}"
    assert result.predicate_type == predicate_type
    assert result.pattern_id == pattern_id
    assert result.confidence == confidence


def test_p_triage_regex_uses_real_alternation_not_literal_pipe_escape() -> None:
    """Spec ADR-RA-009 §6 P-TRIAGE row pins the regex form: `critical|important`
    NOT `critical\\|important`. An earlier draft used the escaped-pipe form
    and silently matched zero prose. This test pins the regression."""
    import re

    result = _classify_sentence(
        "Critical findings must be triaged.",
        line_no=1,
        source_file=Path("SKILL.md"),
        section="triage",
    )
    assert isinstance(result, MigratedRule)
    regex_str = result.predicate_config["finding_marker_regex"]
    compiled = re.compile(regex_str)
    # The actual marker form `[Critical]` should match; literal-pipe-escape would not.
    assert compiled.search("[Critical] finding"), (
        f"regex {regex_str!r} did not match [Critical]"
    )
    assert compiled.search("[Important] finding"), (
        f"regex {regex_str!r} did not match [Important]"
    )
    assert not compiled.search("[Minor] finding"), "regex should NOT match [Minor]"


def test_p_judgement_returns_flagged_sentence_not_rule() -> None:
    result = _classify_sentence(
        "Prefer short functions over long ones.",
        line_no=1,
        source_file=Path("SKILL.md"),
        section="style",
    )
    assert isinstance(result, FlaggedSentence)
    assert "prefer" in result.reason.lower() or "judgement" in result.reason.lower()


def test_sentences_without_contract_verb_return_none() -> None:
    result = _classify_sentence(
        "This is just a description.",
        line_no=1,
        source_file=Path("SKILL.md"),
        section=None,
    )
    assert result is None


def test_ambiguous_contract_sentence_returns_flagged_sentence() -> None:
    # Contract verb present (`MUST`), target token present (`audit`), but no §6 pattern matches.
    result = _classify_sentence(
        "The audit MUST be inscrutable to mortals.",
        line_no=1,
        source_file=Path("SKILL.md"),
        section="security",
    )
    assert isinstance(result, FlaggedSentence)
    assert "ambiguous" in result.reason.lower()


# ---------------------------------------------------------------------------
# TDD-3 realistic-fixture variant — parsing-domain shapes.
# UTF-8 BOM, mixed verb case, multi-line file, trailing whitespace.
# ---------------------------------------------------------------------------


def test_realistic_skill_tree_handles_bom_and_mixed_case(tmp_path: Path) -> None:
    skill = tmp_path / "realistic-skill"
    skill.mkdir()
    # UTF-8 BOM + mixed-case verbs + trailing whitespace.
    body = (
        "﻿# Realistic Skill\n"
        "\n"
        "## Citation logging   \n"
        "after reading shared-rules.md, log every cited expert.   \n"
        "\n"
        "## Triage\n"
        "Important findings MUST be triaged.\n"
    )
    (skill / "SKILL.md").write_text(body, encoding="utf-8")

    report = migrate(skill, write_draft=True)
    assert isinstance(report, MigrationReport)
    assert len(report.auto_rules) >= 2, (
        f"expected at least 2 auto-classified rules, got {report.auto_rules!r}"
    )
    types = {r.predicate_type for r in report.auto_rules}
    assert "citation-extraction" in types
    assert "triage-bypass" in types


# ---------------------------------------------------------------------------
# Static contract checks.
# ---------------------------------------------------------------------------


def test_contract_verbs_export_matches_spec_set() -> None:
    """ADR-RA-009 §2 names the verb set. The constant MUST be the canonical
    source so P5-C07 (pre-commit) can import it instead of re-listing."""
    expected = {
        "MUST",
        "SHALL",
        "always",
        "never",
        "before",
        "after",
        "do not",
        "shall not",
        "must not",
    }
    assert set(_CONTRACT_VERBS) == expected


def test_pattern_table_order_matches_spec() -> None:
    """First-match-wins ordering — spec §6 table row order is the contract."""
    ids = [p.pattern_id for p in _PATTERNS if p.pattern_id != "P-JUDGEMENT"]
    expected = [
        "P-CITE",
        "P-PAIR",
        "P-TOOLSEQ",
        "P-EXIST",
        "P-PARALLEL",
        "P-CONTENT",
        "P-TRIAGE",
    ]
    assert ids == expected


def test_records_are_frozen_dataclasses() -> None:
    rule = MigratedRule(
        source_file=Path("SKILL.md"),
        source_line=1,
        source_section="x",
        sentence="x",
        predicate_type="x",
        predicate_config={},
        confidence="high",
        pattern_id="P-CITE",
    )
    with pytest.raises((AttributeError, Exception)):
        rule.source_line = 2  # type: ignore[misc]
