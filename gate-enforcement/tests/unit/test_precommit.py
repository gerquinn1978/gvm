"""Unit tests for `gvm_hooks.precommit` (P5-C07).

Spec: `specs/rule-authoring.md` ADR-RA-011. Covers TC-GE-22-01/02/03 and
TC-GE-23-01 at the unit level (the CLI smoke test covers them end-to-end).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.migrate import _CONTRACT_VERBS
from gvm_hooks.precommit import (
    Manifest,
    audit_enforced_markers,
    audit_manifest,
    scan_file,
)


def _all_lines(text: str) -> list[tuple[int, str]]:
    return list(enumerate(text.splitlines(), start=1))


# ---------------------------------------------------------------------------
# Check 1 — contract verbs without matching manifest entry.
# ---------------------------------------------------------------------------


def test_must_verb_without_matching_rule_warns(tmp_path: Path) -> None:
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "# X\n\n## New section\nThe skill MUST log every Write.\n",
        encoding="utf-8",
    )
    warnings = scan_file(
        skill_md,
        [(4, "The skill MUST log every Write.")],
        manifest=Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
    )
    assert len(warnings) == 1
    assert "MUST log" in warnings[0].message


def test_sentence_with_no_contract_verb_does_not_warn(tmp_path: Path) -> None:
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "# X\n\n## Sec\nThis is just a description.\n", encoding="utf-8"
    )
    warnings = scan_file(
        skill_md,
        [(4, "This is just a description.")],
        manifest=None,
    )
    assert warnings == []


@pytest.mark.parametrize("verb", [v for v in _CONTRACT_VERBS if v.isupper()])
def test_every_uppercase_contract_verb_triggers_warning(
    tmp_path: Path, verb: str
) -> None:
    """TC-GE-22-03: every contract verb fires the check (uppercase forms)."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        f"# X\n\n## Sec\nAuthors {verb} log expert citations.\n",
        encoding="utf-8",
    )
    warnings = scan_file(
        skill_md,
        [(4, f"Authors {verb} log expert citations.")],
        manifest=None,
    )
    assert len(warnings) == 1, f"verb {verb!r} did not trigger warning"


def test_judgement_only_section_suppresses_warning(tmp_path: Path) -> None:
    """TC-GE-22-02."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "# X\n\n## Polite section [judgement-only]\n"
        "The skill MUST be polite to the user.\n",
        encoding="utf-8",
    )
    warnings = scan_file(
        skill_md,
        [(4, "The skill MUST be polite to the user.")],
        manifest=None,
    )
    assert warnings == []


def test_source_section_correlation_passes(tmp_path: Path) -> None:
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "# X\n\n## Hard Gate 3\nReviewers MUST converge.\n", encoding="utf-8"
    )
    manifest = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=(
            {
                "name": "hg3-converge",
                "source_section": "hard-gate-3",
                "description": "Anything",
            },
        ),
    )
    warnings = scan_file(skill_md, [(4, "Reviewers MUST converge.")], manifest=manifest)
    assert warnings == []


def test_description_substring_fallback_passes(tmp_path: Path) -> None:
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "# X\n\n## Random\nReviewers MUST converge.\n", encoding="utf-8"
    )
    manifest = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=(
            {
                "name": "fallback",
                "source_section": "some-other-slug",
                "description": "Reviewers MUST converge.",
            },
        ),
    )
    warnings = scan_file(skill_md, [(4, "Reviewers MUST converge.")], manifest=manifest)
    assert warnings == []


# ---------------------------------------------------------------------------
# Check 2 — dangling source_section.
# ---------------------------------------------------------------------------


def test_audit_manifest_flags_dangling_source_section(tmp_path: Path) -> None:
    """TC-GE-23-01."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text("# X\n\n## Real section\nbody\n", encoding="utf-8")
    manifest = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=(
            {
                "name": "dangler",
                "source_section": "Hard Gate 7",
                "description": "x",
            },
        ),
    )
    warnings = audit_manifest(manifest, [skill_md])
    assert len(warnings) == 1
    assert "dangler" in warnings[0].message
    assert "Hard Gate 7" in warnings[0].message


def test_audit_manifest_suggests_close_match(tmp_path: Path) -> None:
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text("# X\n\n## Hard Gate 3\nbody\n", encoding="utf-8")
    manifest = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=(
            {
                "name": "typo",
                "source_section": "Hard Gate 33",
                "description": "x",
            },
        ),
    )
    warnings = audit_manifest(manifest, [skill_md])
    assert len(warnings) == 1
    assert "did you mean" in warnings[0].message
    assert "Hard Gate 3" in warnings[0].message


def test_audit_manifest_resolves_valid_section_via_normalisation(
    tmp_path: Path,
) -> None:
    """source_section is hand-authored case/punctuation-insensitive."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text("# X\n\n## Pre-commit Hook\nbody\n", encoding="utf-8")
    manifest = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=(
            {
                "name": "ok",
                "source_section": "pre-commit-hook",
                "description": "x",
            },
        ),
    )
    assert audit_manifest(manifest, [skill_md]) == []


# ---------------------------------------------------------------------------
# Contract: imported verb set is the canonical one.
# ---------------------------------------------------------------------------


def test_precommit_imports_canonical_verb_set() -> None:
    from gvm_hooks import precommit as pc

    assert pc._CONTRACT_VERBS is _CONTRACT_VERBS


def test_lowercase_must_also_triggers_warning(tmp_path: Path) -> None:
    """C-1 regression: precommit's verb detection MUST agree with migrate's.
    Migrate uses substring case-insensitive match across all verbs; precommit
    historically had per-verb case rules that diverged. The two tools share
    the canonical _CONTRACT_VERBS set and MUST share the canonical detector
    (Brooks conceptual integrity; Hunt & Thomas DRY)."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "# X\n\n## Sec\nthe skill must log every Write.\n", encoding="utf-8"
    )
    warnings = scan_file(
        skill_md,
        [(4, "the skill must log every Write.")],
        manifest=None,
    )
    assert len(warnings) == 1, "lowercase 'must' should fire (canonical detector)"


def test_malformed_manifest_warns_does_not_crash(tmp_path: Path) -> None:
    """I-2 regression: tomllib.TOMLDecodeError must not propagate. The hook
    surfaces a parse warning and exits 0 (ADR-RA-011 failure-mode policy)."""
    from gvm_hooks.precommit import precommit

    skill = tmp_path / "skill"
    skill.mkdir()
    # Fixture sentence DOES contain a contract verb to exercise the
    # parse-warning-vs-per-sentence-warning interaction (M-10 tighten).
    (skill / "SKILL.md").write_text(
        "# X\n\n## A\nThe skill MUST log every Write.\n", encoding="utf-8"
    )
    (skill / "SKILL.rules.toml").write_text(
        "this is = = not [valid TOML\n", encoding="utf-8"
    )
    warnings, exit_code = precommit(
        paths=[skill / "SKILL.md"], cwd=tmp_path, full_scan=True
    )
    assert exit_code == 0
    # Exactly TWO warnings: (1) the parse error, (2) the per-sentence
    # warning fired because the malformed manifest contributes no rules.
    # Tightening prevents a future change from silently collapsing or
    # multiplying the warning set.
    assert len(warnings) == 2, f"expected 2 warnings, got {warnings!r}"
    parse_warnings = [w for w in warnings if "not valid TOML" in w.message]
    assert len(parse_warnings) == 1


def test_precommit_emits_single_no_manifest_warning_per_skill(
    tmp_path: Path,
) -> None:
    """I-1 regression: a skill with SKILL.md but no SKILL.rules.toml must
    surface a single guidance warning rather than N per-sentence warnings."""
    from gvm_hooks.precommit import precommit

    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "# X\n\n## A\nThe skill MUST log A.\nThe skill MUST log B.\n",
        encoding="utf-8",
    )
    warnings, exit_code = precommit(
        paths=[skill / "SKILL.md"], cwd=tmp_path, full_scan=True
    )
    assert exit_code == 0
    # One "no manifest" warning, zero per-sentence flood.
    assert len(warnings) == 1
    assert "no SKILL.rules.toml" in warnings[0].message


# ---------------------------------------------------------------------------
# TDD-3 realistic-fixture variant — parsing-domain shapes.
# ---------------------------------------------------------------------------


def test_realistic_fixture_bom_nbsp_endash_crlf(tmp_path: Path) -> None:
    """BOM + NBSP in heading + en-dash in prose + CRLF line endings."""
    skill_md = tmp_path / "SKILL.md"
    raw = (
        "﻿# Realistic\r\n"
        "\r\n"
        "## Hard Gate 3\r\n"  # NBSP between words
        "Authors MUST log– every cited expert.\r\n"  # en-dash mid-prose
    )
    skill_md.write_text(raw, encoding="utf-8")

    manifest = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=(
            {
                "name": "hg3",
                "source_section": "hard-gate-3",  # matches via normalisation
                "description": "x",
            },
        ),
    )
    warnings = scan_file(
        skill_md,
        [(4, "Authors MUST log– every cited expert.")],
        manifest=manifest,
    )
    assert warnings == [], (
        f"NBSP-in-heading should normalise to hard-gate-3 and match manifest; "
        f"got {warnings!r}"
    )


# ---------------------------------------------------------------------------
# Frontmatter skip + visible under-heading marker + Check 3 drift-guard.
# ---------------------------------------------------------------------------


def test_frontmatter_lines_are_skipped(tmp_path: Path) -> None:
    """A contract verb inside YAML frontmatter (e.g. the `description:`) is
    metadata, not a gate — it must not be flagged."""
    text = (
        "---\nname: x\n"
        "description: Use before you must act\n---\n\n"
        "## Body\nPlain prose, no verb.\n"
    )
    p = tmp_path / "SKILL.md"
    p.write_text(text, encoding="utf-8")
    warnings = scan_file(
        p, _all_lines(text),
        Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
        full_file_text=text,
    )
    assert warnings == []


def test_under_heading_judgement_marker_clears_section(tmp_path: Path) -> None:
    """The visible marker as the first non-blank line under the heading marks
    the whole section judgement-only."""
    text = (
        "# T\n\n## Judgy\n"
        "\U0001f9e0 **Judgement-only** — reviewer's call.\n\n"
        "The reviewer MUST use judgement.\n"
    )
    p = tmp_path / "SKILL.md"
    p.write_text(text, encoding="utf-8")
    warnings = scan_file(
        p, _all_lines(text),
        Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
        full_file_text=text,
    )
    assert warnings == []


def test_stranded_judgement_marker_does_not_clear(tmp_path: Path) -> None:
    """A marker that is NOT the first content line under the heading does not
    count — the fail-safe against an orphaned marker silently exempting a
    section."""
    text = (
        "# T\n\n## Sec\nSome intro prose first.\n"
        "\U0001f9e0 **Judgement-only** — too late.\n"
        "The skill MUST log.\n"
    )
    p = tmp_path / "SKILL.md"
    p.write_text(text, encoding="utf-8")
    warnings = scan_file(
        p, _all_lines(text),
        Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
        full_file_text=text,
    )
    assert any("MUST log" in w.message for w in warnings)


def test_enforced_marker_matches_manifest(tmp_path: Path) -> None:
    text = "## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: r-one.\n"
    man = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=({"name": "r-one", "source_section": "Hard Gates"},),
    )
    assert audit_enforced_markers(tmp_path / "SKILL.md", text.splitlines(), man) == []


def test_enforced_marker_drift_flagged(tmp_path: Path) -> None:
    text = "## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: r-stale.\n"
    man = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=({"name": "r-actual", "source_section": "Hard Gates"},),
    )
    warnings = audit_enforced_markers(tmp_path / "SKILL.md", text.splitlines(), man)
    assert len(warnings) == 1
    assert "r-stale" in warnings[0].message and "r-actual" in warnings[0].message


def test_enforcement_map_classifies_sections(tmp_path: Path) -> None:
    """The generated map: enforced sections (from source_section) and
    judgement sections (from the visible marker), with detail."""
    from gvm_hooks.precommit import enforcement_map

    text = (
        "# T\n\n## Hard Gates\n"
        "\U0001f512 **Mechanically enforced** — rules: r-one.\n\n"
        "Gate prose MUST hold.\n\n"
        "## Key Rules\n"
        "\U0001f9e0 **Judgement-only** — principles, not steps.\n\n"
        "Reviewers MUST judge.\n"
    )
    man = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=({"name": "r-one", "source_section": "Hard Gates"},),
    )
    rows = enforcement_map(text.splitlines(), man)
    assert ("enforced", "Hard Gates", "r-one") in rows
    assert any(
        s == "judgement" and sec == "Key Rules" and "principles" in detail
        for s, sec, detail in rows
    )


# ---------------------------------------------------------------------------
# R35 regression tests (code-review-019).
# ---------------------------------------------------------------------------


def test_bare_judgement_mention_does_not_exempt_section(tmp_path: Path) -> None:
    """F-REGEX: a heading (or line) that merely MENTIONS 'judgement-only'
    without the bracketed or bold-delimited marker must NOT suppress Check 1 —
    an unanchored substring match reintroduces the silent-skip GE-22 closes."""
    text = (
        "# T\n\n## Migrating judgement-only markers\n"
        "The migration MUST rewrite every marker.\n"
    )
    p = tmp_path / "SKILL.md"
    p.write_text(text, encoding="utf-8")
    warnings = scan_file(
        p, _all_lines(text),
        Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
        full_file_text=text,
    )
    assert any("MUST rewrite" in w.message for w in warnings)


def test_bracketed_and_bold_markers_still_exempt(tmp_path: Path) -> None:
    """F-REGEX: both anchored forms still clear their section."""
    bracket = "# T\n\n## Polite [judgement-only]\nThe reviewer MUST decide.\n"
    bold = (
        "# T\n\n## Polite\n\U0001f9e0 **Judgement-only** — call it.\n\n"
        "The reviewer MUST decide.\n"
    )
    for text in (bracket, bold):
        p = tmp_path / "SKILL.md"
        p.write_text(text, encoding="utf-8")
        warnings = scan_file(
            p, _all_lines(text),
            Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
            full_file_text=text,
        )
        assert warnings == [], text


def test_horizontal_rule_is_not_frontmatter(tmp_path: Path) -> None:
    """F-FRONTMATTER: a doc opening with a '---' horizontal rule (not a YAML
    fence) must not have the span to the next '---' silently skipped."""
    from gvm_hooks.precommit import _frontmatter_end_line

    lines = ["---", "Some intro prose.", "The intro MUST be scanned.", "---", "Body."]
    assert _frontmatter_end_line(lines) == 0
    # And the contract verb between the rules is actually flagged.
    text = "\n".join(lines) + "\n"
    p = tmp_path / "SKILL.md"
    p.write_text(text, encoding="utf-8")
    warnings = scan_file(
        p, _all_lines(text),
        Manifest(path=tmp_path / "SKILL.rules.toml", rules=()),
        full_file_text=text,
    )
    assert any("MUST be scanned" in w.message for w in warnings)


def test_real_yaml_frontmatter_still_skipped(tmp_path: Path) -> None:
    """F-FRONTMATTER: a genuine YAML fence (first line is `key:`) is still
    skipped — the guard must not regress the intended behaviour."""
    from gvm_hooks.precommit import _frontmatter_end_line

    lines = ["---", "name: x", "description: this MUST not flag", "---", "# Body"]
    assert _frontmatter_end_line(lines) == 4


def test_enforced_marker_case_insensitive(tmp_path: Path) -> None:
    """F-CASE: `ge-22` in the badge vs `GE-22` in the manifest is not drift."""
    text = "## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: ge-22.\n"
    man = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=({"name": "GE-22", "source_section": "Hard Gates"},),
    )
    assert audit_enforced_markers(tmp_path / "SKILL.md", text.splitlines(), man) == []


def test_empty_enforced_marker_is_drift(tmp_path: Path) -> None:
    """F-EMPTYRULES: a badge ending exactly at 'rules:' with nothing after must
    still be caught as drift (the manifest enforces a rule it omits), not skip
    matching entirely."""
    text = "## Hard Gates\n\U0001f512 **Mechanically enforced** — rules:\n"
    man = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=({"name": "r-actual", "source_section": "Hard Gates"},),
    )
    warnings = audit_enforced_markers(tmp_path / "SKILL.md", text.splitlines(), man)
    assert len(warnings) == 1
    assert "r-actual" in warnings[0].message


def test_enforced_section_with_judgement_marker_is_conflict(tmp_path: Path) -> None:
    """F-CONFLICT: a section the manifest enforces that also carries a
    judgement-only marker is flagged — the badge cannot claim 'judgement' while
    the manifest enforces."""
    text = (
        "## Hard Gates\n\U0001f9e0 **Judgement-only** — reviewer's call.\n\n"
        "Gate prose MUST hold.\n"
    )
    man = Manifest(
        path=tmp_path / "SKILL.rules.toml",
        rules=({"name": "r-one", "source_section": "Hard Gates"},),
    )
    warnings = audit_enforced_markers(tmp_path / "SKILL.md", text.splitlines(), man)
    assert any("contradicts the manifest" in w.message for w in warnings)
    # And the coverage map surfaces it as a distinct 'conflict' row.
    from gvm_hooks.precommit import enforcement_map

    rows = enforcement_map(text.splitlines(), man)
    assert any(s == "conflict" and sec == "Hard Gates" for s, sec, _ in rows)


def test_no_manifest_enforced_marker_is_stale(tmp_path: Path) -> None:
    """F-NULLMANIFEST (function level): with no manifest, any enforced badge is
    entirely stale (documented behaviour the precommit loop must honour)."""
    text = "## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: r-one.\n"
    warnings = audit_enforced_markers(tmp_path / "SKILL.md", text.splitlines(), None)
    assert len(warnings) == 1
    assert "r-one" in warnings[0].message


def test_precommit_runs_check3_for_manifestless_skill(tmp_path: Path) -> None:
    """F-NULLMANIFEST (driver level): the precommit() hook must invoke Check 3
    even when a skill has no manifest — a `🔒 Mechanically enforced` badge with
    nothing behind it is drift the coverage CLI catches, so the hook must too."""
    from gvm_hooks.precommit import precommit

    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "# X\n\n## Hard Gates\n\U0001f512 **Mechanically enforced** — rules: ghost.\n",
        encoding="utf-8",
    )
    warnings, exit_code = precommit(
        paths=[skill / "SKILL.md"], cwd=tmp_path, full_scan=True
    )
    assert exit_code == 0
    assert any("ghost" in w.message and "drifted" in w.message for w in warnings), (
        f"stale enforced marker on a manifest-less skill must be flagged; got {warnings!r}"
    )
