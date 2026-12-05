"""Tests for _citation_resolver — normalise / build_index / resolve /
detect_collisions / scan_prose_corpus / val8_scan_cli.

Test-first per Hard Gate 5. Every failing test was written before its
implementation counterpart. Covers TC-CIT-2-01/02, TC-CIT-3-01/02/03,
TC-CIT-4-01/02/03/04/05, TC-CIT-5-01/02/03/04, TC-CIT-6-01/02, TC-VAL-8-01/02
(prose scan detects / does not false-report), plus the TDD-3 realistic-fixture
variants (test_realistic_fixture_shapes,
test_detect_collisions_with_emphasis_and_case_variants,
test_scan_prose_corpus_with_adjacent_and_nested_emphasis).

TDD-1: the P32-C03 additions (scan_prose_corpus / val8_scan_cli) ARE a
user-facing CLI surface — TestVal8ScanCliAcceptance is the outside-in
acceptance test, written first. The P32-C01/C02 functions
(normalise/build_index/resolve/detect_collisions) remain internal-library
TDD-1-exempt — they have no smoke surface of their own.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

import pytest

from _citation_resolver import (
    CitationIndex,
    Resolution,
    UnregisteredCitation,
    build_index,
    detect_collisions,
    normalise,
    resolve,
    scan_prose_corpus,
    val8_scan_cli,
)
from _format_scaffold import Violation, ViolationKind
from _roster_schema import CollisionAdvisory, ExpertEntry, ScoreTable


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _make_entry(
    canonical_name: str,
    preferred_citation: str,
    citation_aliases: tuple[str, ...],
    tier: str,
) -> ExpertEntry:
    """Build a minimal but structurally valid ExpertEntry for resolver tests."""
    fields: Mapping[str, str | tuple[str, ...]] = MappingProxyType(
        {
            "canonical-name": canonical_name,
            "preferred-citation": preferred_citation,
            "citation-aliases": citation_aliases,
            "tier": tier,
            "classification": "Canonical",
            "activation-signals": ("always-active",),
        }
    )
    return ExpertEntry(
        display_heading=canonical_name,
        heading_line=1,
        metadata_present=True,
        fields=fields,
        malformed_lines=(),
        score_tables=(
            ScoreTable(
                columns=(
                    "Authority",
                    "Publication",
                    "Breadth",
                    "Adoption",
                    "Currency",
                    "Classification",
                ),
                rows=(("9", "9", "8", "9", "7", "Canonical"),),
            ),
        ),
        role_present=True,
        role_text="Expert authority.",
    )


# ---------------------------------------------------------------------------
# Shared realistic fixture entries (used across multiple tests)
# ---------------------------------------------------------------------------

ENTRY_HUNT_THOMAS = _make_entry(
    canonical_name="Andrew Hunt & David Thomas",
    preferred_citation="Hunt & Thomas",
    citation_aliases=(
        "Hunt & Thomas",
        "Pragmatic Programmers",
        "the Pragmatic Programmers",
        "The Pragmatic Programmer",
    ),
    tier="1",
)

ENTRY_FOWLER = _make_entry(
    canonical_name="Martin Fowler",
    preferred_citation="Fowler",
    citation_aliases=(
        "Fowler",
        "Martin Fowler",
        "Refactoring",
        "*Refactoring*",
        "Martin",
    ),
    tier="1",
)

ENTRY_BECK = _make_entry(
    canonical_name="Kent Beck",
    preferred_citation="Beck",
    citation_aliases=("Beck", "Kent Beck", "TDD by Example"),
    tier="1",
)

ENTRY_MARTIN = _make_entry(
    canonical_name="Robert C. Martin",
    preferred_citation="Uncle Bob",
    citation_aliases=("Uncle Bob", "Robert C. Martin", "Robert Martin", "Martin"),
    tier="2a",
)

ENTRY_FREEMAN_PRYCE = _make_entry(
    canonical_name="Steve Freeman & Nat Pryce",
    preferred_citation="Freeman & Pryce",
    citation_aliases=(
        "Freeman & Pryce",
        "GOOS",
        "Growing Object-Oriented Software, Guided by Tests",
    ),
    tier="2a",
)

# A hypothetical Fowler+Beck co-author entry for TC-CIT-4-02.
ENTRY_FOWLER_BECK = _make_entry(
    canonical_name="Martin Fowler & Kent Beck",
    preferred_citation="Fowler & Beck",
    citation_aliases=("Fowler & Beck", "Fowler and Beck"),
    tier="2a",
)


# ---------------------------------------------------------------------------
# normalise — TC-CIT-4-01/02/03/04
# ---------------------------------------------------------------------------


class TestNormalise:
    """Unit tests for the four-transform bounded normalisation (ADR-201)."""

    # TC-CIT-4-01: strips markdown emphasis and folds case
    def test_strips_bold_emphasis(self) -> None:
        assert normalise("**Hunt & Thomas**") == "hunt & thomas"

    def test_strips_italic_star_emphasis(self) -> None:
        assert normalise("*Refactoring*") == "refactoring"

    def test_strips_underscore_emphasis(self) -> None:
        assert normalise("_Style_") == "style"

    def test_folds_case(self) -> None:
        assert normalise("FOWLER") == "fowler"

    def test_mixed_emphasis_and_case(self) -> None:
        # TC-CIT-4-01: bold form → same normalised string as plain form
        assert normalise("**Hunt & Thomas**") == normalise("Hunt & Thomas")

    # TC-CIT-4-02: & and 'and' are equivalent (token-scoped, not substring)
    def test_ampersand_and_and_are_equivalent(self) -> None:
        assert normalise("Fowler and Beck") == normalise("Fowler & Beck")

    def test_and_token_not_mangled_in_compound_word(self) -> None:
        # "Anderson" must not be altered by transform 3
        assert normalise("Anderson") == "anderson"

    def test_canonical_token_is_ampersand(self) -> None:
        # Transform 3 canonicalises to '&' (the form the roster data uses).
        # Both `&` and `and` inputs must produce the `&` form — the assertion
        # locks down the canonical token, not just the equivalence.
        result = normalise("Fowler and Beck")
        assert result == "fowler & beck"
        assert normalise("Fowler & Beck") == result

    # TC-CIT-4-03: whitespace collapse
    def test_collapses_extra_whitespace(self) -> None:
        assert normalise("Hunt  &  Thomas") == normalise("Hunt & Thomas")

    def test_trims_leading_trailing_whitespace(self) -> None:
        assert normalise("  Fowler  ") == "fowler"

    # TC-CIT-4-04: typo → distinct normalised form, not fuzzy-matched
    def test_typo_produces_distinct_normalised_form(self) -> None:
        assert normalise("Hunt & Tomas") != normalise("Hunt & Thomas")


# ---------------------------------------------------------------------------
# normalise — TC-CIT-4-05 [PROPERTY] idempotence
# ---------------------------------------------------------------------------

# Counterexample strategy from the spec: already-normalised strings,
# double emphasis, mixed &/and with surrounding spaces, multiple whitespace
# runs, Unicode characters near emphasis markers.
_IDEMPOTENCE_CASES = [
    # Already normalised (no-op)
    "hunt & thomas",
    "fowler",
    "kent beck",
    # Double/triple emphasis
    "****bold****",
    "***Refactoring***",
    "**__mixed__**",
    # Mixed & / and with surrounding spaces
    "fowler   and   beck",
    "fowler &  beck",
    " and ",
    # Multiple whitespace runs
    "hunt    &     thomas   junior",
    # Unicode characters near emphasis markers — not treated as markdown
    "café *latte*",
    "ABC",  # plain uppercase — exercises case-fold only, no other transform
    # Empty and whitespace-only (TDD-3 overlap)
    "",
    "   ",
    # word containing 'and' as substring
    "Anderson",
    "command",
    "Chandler & Bing",
]


@pytest.mark.parametrize("s", _IDEMPOTENCE_CASES)
def test_normalise_idempotent(s: str) -> None:
    """TC-CIT-4-05 [PROPERTY]: normalise(normalise(s)) == normalise(s)."""
    assert normalise(normalise(s)) == normalise(s)


# ---------------------------------------------------------------------------
# TDD-3: Realistic-fixture variant — distinctly named, covers awkward shapes
# ---------------------------------------------------------------------------


class TestRealisticFixtureShapes:
    """TDD-3 realistic-fixture variant.

    Drives normalise (and resolve where appropriate) against awkward real-prose
    shapes the happy-path tests miss: double/triple emphasis, & with no spaces,
    substring-'and'-in-word, empty, whitespace-only. Asserts idempotence holds
    and the word-containing-'and' case is unaltered by transform 3.
    """

    def test_triple_emphasis_stripped(self) -> None:
        # ***Refactoring*** → same as *Refactoring* → same as Refactoring
        assert normalise("***Refactoring***") == "refactoring"

    def test_double_star_idempotent(self) -> None:
        r = normalise("****Refactoring****")
        assert normalise(r) == r

    def test_ampersand_no_spaces(self) -> None:
        # "Hunt&Thomas" — no surrounding spaces; after collapse should equal
        # normalised "Hunt & Thomas" once whitespace is handled.
        # Transform order: strip emphasis → lowercase → & ↔ and → collapse ws
        # "hunt&thomas" → canonical "&" already there; collapse → "hunt&thomas"
        # vs "hunt & thomas" — these differ (no spaces around &).
        # The spec says whitespace collapse; it does not inject spaces.
        # So "Hunt&Thomas" normalises to "hunt&thomas" (distinct from "hunt & thomas").
        result = normalise("Hunt&Thomas")
        assert normalise(result) == result  # idempotence

    def test_substring_and_in_word_not_mangled(self) -> None:
        # "Anderson" must reach the output unchanged by transform 3.
        assert normalise("Anderson") == "anderson"
        # "command" likewise
        assert normalise("command") == "command"

    def test_empty_string(self) -> None:
        assert normalise("") == ""
        assert normalise(normalise("")) == normalise("")

    def test_whitespace_only_string(self) -> None:
        assert normalise("   ") == ""
        assert normalise(normalise("   ")) == normalise("   ")

    def test_resolve_triple_emphasis_alias(self) -> None:
        """normalise strips all * so *Refactoring* resolves to Martin Fowler."""
        index = build_index((ENTRY_FOWLER,))
        result = resolve("*Refactoring*", index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Martin Fowler"


# ---------------------------------------------------------------------------
# build_index — structural tests
# ---------------------------------------------------------------------------


class TestBuildIndex:
    """Tests for the normalised-form index builder (ADR-202)."""

    def test_returns_citation_index(self) -> None:
        index = build_index((ENTRY_HUNT_THOMAS,))
        assert isinstance(index, CitationIndex)

    def test_indexes_aliases_by_normalised_form(self) -> None:
        index = build_index((ENTRY_HUNT_THOMAS,))
        # "Hunt & Thomas" normalised → lookup should return Hunt & Thomas canonical name
        result = resolve("Hunt & Thomas", index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Andrew Hunt & David Thomas"

    def test_deduplicates_canonical_name_per_form(self) -> None:
        """A multi-file expert's repeated entry must not create a collision."""
        # Simulate a primary + secondary entry with the same canonical-name
        # and overlapping aliases (same name appears twice under one form).
        entry_primary = _make_entry(
            canonical_name="Martin Fowler",
            preferred_citation="Fowler",
            citation_aliases=("Fowler", "Martin Fowler"),
            tier="1",
        )
        entry_secondary = _make_entry(
            canonical_name="Martin Fowler",
            preferred_citation="Fowler",
            citation_aliases=("Fowler", "Martin Fowler"),
            tier="1",
        )
        index = build_index((entry_primary, entry_secondary))
        result = resolve("Fowler", index)
        # Same name twice under one form is NOT a collision — resolved, not ambiguous
        assert result.outcome == "resolved"
        assert result.canonical_name == "Martin Fowler"

    def test_empty_entries_yields_empty_index(self) -> None:
        index = build_index(())
        result = resolve("anything", index)
        assert result.outcome == "unregistered"


# ---------------------------------------------------------------------------
# resolve — TC-CIT-2-01/02, TC-CIT-3-01/02/03, TC-CIT-4-01/04
# ---------------------------------------------------------------------------


class TestResolveBasic:
    """Basic resolved / unregistered outcomes (ADR-202)."""

    def setup_method(self) -> None:
        self.index = build_index(
            (
                ENTRY_HUNT_THOMAS,
                ENTRY_FOWLER,
                ENTRY_BECK,
                ENTRY_FREEMAN_PRYCE,
            )
        )

    # TC-CIT-2-01: alias including group name resolves
    def test_group_name_alias_resolves(self) -> None:
        result = resolve("the Pragmatic Programmers", self.index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Andrew Hunt & David Thomas"

    # TC-CIT-2-02: form not in any alias set → unregistered
    def test_unknown_form_unregistered(self) -> None:
        result = resolve("Andy Hunt", self.index)
        assert result.outcome == "unregistered"
        assert result.canonical_name == ""

    # TC-CIT-3-01: work-title alias resolves (italic markdown stripped)
    def test_work_title_italic_resolves(self) -> None:
        result = resolve("*Refactoring*", self.index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Martin Fowler"

    def test_work_title_plain_resolves(self) -> None:
        result = resolve("Refactoring", self.index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Martin Fowler"

    # TC-CIT-3-02: short-form work-title resolves
    def test_short_form_work_title_goos(self) -> None:
        result = resolve("GOOS", self.index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Steve Freeman & Nat Pryce"

    # TC-CIT-3-03: work title absent from all alias sets → unregistered
    def test_absent_work_title_unregistered(self) -> None:
        result = resolve("On Lisp", self.index)
        assert result.outcome == "unregistered"
        assert result.canonical_name == ""

    # TC-CIT-4-01: bold emphasis stripped before match
    def test_bold_emphasis_stripped_before_match(self) -> None:
        result = resolve("**Hunt & Thomas**", self.index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Andrew Hunt & David Thomas"

    # TC-CIT-4-04: typo → distinct form → unregistered (no fuzzy matching)
    def test_typo_is_unregistered(self) -> None:
        result = resolve("Hunt & Tomas", self.index)
        assert result.outcome == "unregistered"
        assert result.canonical_name == ""

    # TC-CIT-4-02: & and 'and' equivalent
    def test_and_equivalent_to_ampersand(self) -> None:
        index2 = build_index((ENTRY_FOWLER_BECK,))
        r1 = resolve("Fowler & Beck", index2)
        r2 = resolve("Fowler and Beck", index2)
        assert r1.outcome == "resolved"
        assert r2.outcome == "resolved"
        assert r1.canonical_name == r2.canonical_name

    # TC-CIT-4-03: whitespace variants normalise equal
    def test_extra_whitespace_resolves(self) -> None:
        result = resolve("Hunt  &  Thomas", self.index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Andrew Hunt & David Thomas"


# ---------------------------------------------------------------------------
# resolve — disambiguation TC-CIT-5-02/03/04
# ---------------------------------------------------------------------------


class TestResolveDisambiguation:
    """Disambiguation rules 1 and 2 (ADR-203)."""

    def test_tc_cit_5_02_tier_precedence_rule_2(self) -> None:
        """TC-CIT-5-02: 'Martin' collides Fowler (Tier 1) vs R.C.Martin (Tier 2a).

        Rule 2 (tier precedence): Tier 1 > Tier 2a → resolved to Martin Fowler.
        Rule 1 is checked first: 'martin' is the preferred-citation of neither
        entry, so rule 1 does not fire; rule 2 selects Fowler.
        """
        index = build_index((ENTRY_FOWLER, ENTRY_MARTIN))
        result = resolve("Martin", index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Martin Fowler"

    def test_tc_cit_5_03_ambiguous_same_tier_no_rule(self) -> None:
        """TC-CIT-5-03: 'Martin' collides two Tier 2a entries with no applicable rule.

        Rule 1: 'martin' is not the preferred-citation of either.
        Rule 2: both are Tier 2a — tier does not disambiguate.
        → ambiguous.
        """
        entry_a = _make_entry(
            canonical_name="Martin Odersky",
            preferred_citation="Odersky",
            citation_aliases=("Odersky", "Martin"),
            tier="2a",
        )
        entry_b = _make_entry(
            canonical_name="Martin Thompson",
            preferred_citation="Thompson",
            citation_aliases=("Thompson", "Martin"),
            tier="2a",
        )
        index = build_index((entry_a, entry_b))
        result = resolve("Martin", index)
        assert result.outcome == "ambiguous"
        assert result.canonical_name == ""

    def test_tc_cit_5_04_preferred_form_precedence_rule_1(self) -> None:
        """TC-CIT-5-04: 'Fowler' collides Martin Fowler (preferred) vs a Tier 2a alias.

        Rule 1: 'fowler' is the preferred-citation of Martin Fowler but only an
        alias of the second entry. Rule 1 fires — resolved to Martin Fowler
        before rule 2 is consulted (entries are same tier here, confirming rule 1
        acts independently of tier).
        """
        entry_second = _make_entry(
            canonical_name="Chad Fowler",
            preferred_citation="Chad Fowler",
            citation_aliases=("Chad Fowler", "Fowler"),
            tier="1",  # same tier as Martin Fowler — ensures rule 2 cannot help
        )
        index = build_index((ENTRY_FOWLER, entry_second))
        result = resolve("Fowler", index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Martin Fowler"

    def test_rule_2_both_top_tier_is_ambiguous(self) -> None:
        """Rule 2: if highest tier is shared by >1 colliding entry → ambiguous."""
        entry_a = _make_entry(
            canonical_name="Expert Alpha",
            preferred_citation="Alpha Full",
            citation_aliases=("Alpha Full", "Alpha"),
            tier="1",
        )
        entry_b = _make_entry(
            canonical_name="Expert Beta",
            preferred_citation="Beta Full",
            citation_aliases=("Beta Full", "Alpha"),
            tier="1",
        )
        index = build_index((entry_a, entry_b))
        result = resolve("Alpha", index)
        assert result.outcome == "ambiguous"
        assert result.canonical_name == ""

    def test_rule_1_preferred_by_exactly_one_among_many(self) -> None:
        """Rule 1 with three colliding entries — exactly one has the form as preferred."""
        entry_preferred = _make_entry(
            canonical_name="Sam Smith",
            preferred_citation="Smith",
            citation_aliases=("Smith", "S. Smith"),
            tier="2b",
        )
        entry_alias_a = _make_entry(
            canonical_name="Alice Smithson",
            preferred_citation="Smithson",
            citation_aliases=("Smithson", "Smith"),
            tier="2b",
        )
        entry_alias_b = _make_entry(
            canonical_name="Bob Smithwick",
            preferred_citation="Smithwick",
            citation_aliases=("Smithwick", "Smith"),
            tier="2a",
        )
        index = build_index((entry_preferred, entry_alias_a, entry_alias_b))
        result = resolve("Smith", index)
        assert result.outcome == "resolved"
        assert result.canonical_name == "Sam Smith"

    def test_rule_1_preferred_by_multiple_is_not_decisive(self) -> None:
        """Rule 1 cannot select if >1 entry holds the form as preferred → falls to rule 2."""
        entry_a = _make_entry(
            canonical_name="Jane Smith",
            preferred_citation="Smith",
            citation_aliases=("Smith",),
            tier="1",
        )
        entry_b = _make_entry(
            canonical_name="John Smith",
            preferred_citation="Smith",
            citation_aliases=("Smith",),
            tier="2a",
        )
        index = build_index((entry_a, entry_b))
        result = resolve("Smith", index)
        # Rule 1 fails (two preferred owners); rule 2: Tier 1 (Jane) wins.
        assert result.outcome == "resolved"
        assert result.canonical_name == "Jane Smith"


# ---------------------------------------------------------------------------
# Resolution type invariant
# ---------------------------------------------------------------------------


class TestResolutionInvariant:
    """Resolution.__post_init__ enforces canonical_name iff outcome=='resolved'."""

    def test_resolved_requires_non_empty_name(self) -> None:
        with pytest.raises(ValueError):
            Resolution(outcome="resolved", canonical_name="")

    def test_ambiguous_requires_empty_name(self) -> None:
        with pytest.raises(ValueError):
            Resolution(outcome="ambiguous", canonical_name="Some Name")

    def test_unregistered_requires_empty_name(self) -> None:
        with pytest.raises(ValueError):
            Resolution(outcome="unregistered", canonical_name="Some Name")

    def test_valid_resolved(self) -> None:
        r = Resolution(outcome="resolved", canonical_name="Martin Fowler")
        assert r.outcome == "resolved"
        assert r.canonical_name == "Martin Fowler"

    def test_valid_ambiguous(self) -> None:
        r = Resolution(outcome="ambiguous", canonical_name="")
        assert r.outcome == "ambiguous"

    def test_valid_unregistered(self) -> None:
        r = Resolution(outcome="unregistered", canonical_name="")
        assert r.outcome == "unregistered"

    def test_invalid_outcome_rejected(self) -> None:
        with pytest.raises(ValueError):
            Resolution(outcome="unknown", canonical_name="")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# detect_collisions — ADR-204 (P32-C02)
# TC-CIT-5-01 (alias-collision flag), TC-CIT-6-01/02 (preferred-form collision)
# ---------------------------------------------------------------------------


def _advs(
    advisories: tuple[CollisionAdvisory, ...], code: str
) -> list[CollisionAdvisory]:
    """The collision advisories carrying *code*."""
    return [a for a in advisories if a.code == code]


def _vios(violations: tuple[Violation, ...], code: str) -> list[Violation]:
    """The violations carrying *code*."""
    return [v for v in violations if v.code == code]


class TestDetectCollisions:
    """ADR-304 — `detect_collisions` returns the two-tuple
    `(blocking Violations, non-blocking CollisionAdvisories)`: CIT-6
    preferred-form collisions are blocking `Violation`s (element 0); VAL-3 alias
    collisions are non-blocking `CollisionAdvisory`s (element 1)."""

    def test_no_collision_clean_roster(self) -> None:
        """TC-CIT-6-01 — distinct experts with distinct aliases and distinct
        preferred forms produce no collision of either type."""
        assert detect_collisions((ENTRY_BECK, ENTRY_FREEMAN_PRYCE)) == ((), ())

    def test_alias_collision_flagged(self) -> None:
        """TC-CIT-5-01 — two distinct experts sharing a normalised alias form
        ('Martin' is an alias of both Fowler and Robert C. Martin) yield exactly
        one non-blocking VAL-3 `CollisionAdvisory` for that form (ADR-304)."""
        violations, advisories = detect_collisions((ENTRY_FOWLER, ENTRY_MARTIN))
        val3 = _advs(advisories, "VAL-3")
        martin = [a for a in val3 if "martin" in a.message]
        assert len(martin) == 1
        assert isinstance(martin[0], CollisionAdvisory)
        assert "Martin Fowler" in martin[0].experts
        assert "Robert C. Martin" in martin[0].experts
        assert "Martin Fowler" in martin[0].message
        assert "Robert C. Martin" in martin[0].message

    def test_preferred_form_collision_blocks(self) -> None:
        """TC-CIT-6-02 — two entries with distinct canonical names sharing a
        normalised `preferred-citation` yield a blocking `schema_violation` /
        CIT-6 `Violation` (element 0). (The shared form is also an alias of
        both, so a VAL-3 advisory co-occurs in element 1 — §4 runs both checks
        independently.)"""
        alan = _make_entry(
            canonical_name="Alan Smith",
            preferred_citation="Smith",
            citation_aliases=("Smith", "Alan Smith"),
            tier="1",
        )
        bob = _make_entry(
            canonical_name="Bob Smith",
            preferred_citation="*Smith*",  # normalises to the same form
            citation_aliases=("Smith", "Bob Smith"),
            tier="1",
        )
        violations, advisories = detect_collisions((alan, bob))
        cit6 = _vios(violations, "CIT-6")
        assert len(cit6) == 1
        assert cit6[0].kind is ViolationKind.SCHEMA_VIOLATION
        assert cit6[0].code == "CIT-6"
        assert "Alan Smith" in cit6[0].message
        assert "Bob Smith" in cit6[0].message
        # The shared preferred form is also a shared alias — a VAL-3 advisory
        # co-occurs.
        assert len(_advs(advisories, "VAL-3")) == 1

    def test_preferred_form_collision_free_passes(self) -> None:
        """TC-CIT-6-01 — distinct preferred forms across two experts whose
        alias sets do NOT otherwise overlap yield no violation at all."""
        a = _make_entry("Expert A", "Aye", ("Aye", "Expert A"), "1")
        b = _make_entry("Expert B", "Bee", ("Bee", "Expert B"), "1")
        assert detect_collisions((a, b)) == ((), ())

    def test_multi_file_expert_is_not_a_collision(self) -> None:
        """A canonical name repeated across a primary + secondary entry sharing
        aliases (SCH-7 multi-file expert) is NOT a collision — `build_index`
        de-duplicates by canonical name, so the same name under one form
        collapses to one, and the metadata map is keyed by canonical name."""
        primary = _make_entry(
            "Martin Fowler", "Fowler", ("Fowler", "Martin Fowler"), "1"
        )
        secondary = _make_entry(
            "Martin Fowler", "Fowler", ("Fowler", "Martin Fowler"), "2a"
        )
        assert detect_collisions((primary, secondary)) == ((), ())

    def test_malformed_entries_skipped_no_crash(self) -> None:
        """Entries missing `canonical-name` or with a non-tuple
        `citation-aliases` are skipped silently (the validator flags them) —
        `detect_collisions` does not crash (McConnell — defensive)."""
        no_name = _make_entry("", "Ghost", ("Ghost",), "1")
        bad_aliases = ExpertEntry(
            display_heading="Bad",
            heading_line=1,
            metadata_present=True,
            fields=MappingProxyType(
                {"canonical-name": "Bad Expert", "citation-aliases": "not-a-tuple"}
            ),
            malformed_lines=(),
            score_tables=(),
            role_present=False,
            role_text="",
        )
        # No exception; the malformed entries contribute no collision.
        assert detect_collisions((no_name, bad_aliases, ENTRY_BECK)) == ((), ())

    def test_empty_entries_no_collision(self) -> None:
        """An empty entry tuple yields no violations and no advisories."""
        assert detect_collisions(()) == ((), ())

    def test_returns_two_tuple(self) -> None:
        """The return is the ADR-304 two-tuple — element 0 blocking
        `Violation`s, element 1 non-blocking `CollisionAdvisory`s."""
        result = detect_collisions((ENTRY_FOWLER, ENTRY_MARTIN))
        assert isinstance(result, tuple) and len(result) == 2
        violations, advisories = result
        assert all(isinstance(v, Violation) for v in violations)
        assert all(isinstance(a, CollisionAdvisory) for a in advisories)

    def test_cit6_violations_have_empty_file_path(self) -> None:
        """A collision is a roster-wide property — `ExpertEntry` carries no
        file path and §5 fixes the input as `tuple[ExpertEntry]`, so an emitted
        CIT-6 `Violation` carries `file_path=""` and names the experts in the
        message instead."""
        alan = _make_entry("Alan Smith", "Smith", ("Smith", "Alan Smith"), "1")
        bob = _make_entry("Bob Smith", "*Smith*", ("Smith", "Bob Smith"), "1")
        violations, _ = detect_collisions((alan, bob))
        assert violations  # guard — the assertion below is not vacuous
        for v in violations:
            assert v.file_path == ""

    def test_detect_collisions_with_emphasis_and_case_variants(self) -> None:
        """Realistic-fixture variant (TDD-3) — aliases that differ only in
        markdown emphasis, letter case, and `and`/`&` spelling but normalise to
        the SAME form across two distinct experts are a genuine alias
        collision; a multi-file expert in the same roster is not."""
        # Two distinct experts whose aliases normalise to the same form via
        # emphasis-strip ('**Refactor**' vs 'refactor') and the and↔& transform.
        ex_a = _make_entry(
            canonical_name="Pat Jones",
            preferred_citation="Jones",
            citation_aliases=("Jones", "**Refactor & Tidy**"),
            tier="1",
        )
        ex_b = _make_entry(
            canonical_name="Sam Lee",
            preferred_citation="Lee",
            citation_aliases=("Lee", "refactor and tidy"),
            tier="2a",
        )
        # A multi-file expert sharing its own canonical name — not a collision.
        mf_primary = _make_entry("Kim Park", "Park", ("Park", "*Kim Park*"), "1")
        mf_secondary = _make_entry("Kim Park", "Park", ("Park", "Kim Park"), "2a")
        violations, advisories = detect_collisions(
            (ex_a, ex_b, mf_primary, mf_secondary)
        )
        val3 = _advs(advisories, "VAL-3")
        # Exactly one alias collision — 'refactor & tidy' shared by A and B.
        assert len(val3) == 1
        assert "refactor & tidy" in val3[0].message
        assert "Pat Jones" in val3[0].message
        assert "Sam Lee" in val3[0].message
        # The multi-file expert produced no collision; no CIT-6 anywhere.
        assert _vios(violations, "CIT-6") == []
        assert all("Kim Park" not in v.message for v in violations)
        assert all("Kim Park" not in a.message for a in advisories)


# ---------------------------------------------------------------------------
# P32-C03 — scan_prose_corpus (VAL-8) + val8_scan_cli
# ---------------------------------------------------------------------------

_FENCE = chr(96) * 3  # ``` markdown code fence

#: A clean single-expert roster file: Martin Fowler, aliases "Fowler" /
#: "Martin Fowler". Used as the index source for VAL-8 scan tests.
_VAL8_ROSTER = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## Martin Fowler — Refactoring

{_FENCE}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell"]
{_FENCE}

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 5 | 5 | 5 | Canonical |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 4 | 5 | Canonical |

### Role

Fowler grounds refactoring reviews.
"""


def _index_with_fowler() -> CitationIndex:
    """A CitationIndex carrying one registered expert — Martin Fowler."""
    entry = _make_entry(
        canonical_name="Martin Fowler",
        preferred_citation="Fowler",
        citation_aliases=("Fowler", "Martin Fowler"),
        tier="2a",
    )
    return build_index((entry,))


class TestVal8ScanCliAcceptance:
    """Outside-in acceptance test (TDD-1) — TC-VAL-8-01/02.

    `val8_scan_cli` is a user-facing CLI surface; this test is the first
    deliverable of P32-C03 and drives the unit tests below.
    """

    def test_val8_scan_cli_reports_unregistered(self, tmp_path, capsys):
        """A practitioner runs the VAL-8 scan over a prose file that cites one
        registered expert (**Fowler**) and one unregistered one
        (**Nonexistent Sage**). The CLI exits 0 (detection report, not a gate —
        ADR-205), names the unregistered span, and does NOT name the registered
        one."""
        roster_dir = tmp_path / "roster"
        roster_dir.mkdir()
        (roster_dir / "refactoring.md").write_text(_VAL8_ROSTER, encoding="utf-8")

        prose = tmp_path / "chapter.md"
        prose.write_text(
            "We follow **Fowler** on refactoring, and we also cite "
            "**Nonexistent Sage** here.\n",
            encoding="utf-8",
        )

        exit_code = val8_scan_cli([str(roster_dir), str(prose)])

        assert exit_code == 0
        captured = capsys.readouterr()
        # Guard: the roster fixture must actually have parsed. An empty
        # index would make every span (including **Fowler**) scan as
        # unregistered, masking a parser regression as a scan-logic bug.
        assert "no roster entries" not in captured.err
        assert "Nonexistent Sage" in captured.out
        assert "Fowler" not in captured.out


class TestUnregisteredCitation:
    """The UnregisteredCitation record (§5 contract)."""

    def test_is_frozen(self) -> None:
        rec = UnregisteredCitation(
            prose_file="ch.md", span="**X**", normalised_form="x"
        )
        with pytest.raises(Exception):
            rec.prose_file = "other.md"  # type: ignore[misc]

    def test_field_shape(self) -> None:
        rec = UnregisteredCitation(
            prose_file="ch.md", span="**Sage**", normalised_form="sage"
        )
        assert rec.prose_file == "ch.md"
        assert rec.span == "**Sage**"
        assert rec.normalised_form == "sage"


class TestScanProseCorpus:
    """Unit tests for scan_prose_corpus (VAL-8, ADR-205)."""

    def _prose(self, tmp_path, name: str, text: str) -> str:
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_detects_unregistered_candidate(self, tmp_path) -> None:
        index = _index_with_fowler()
        path = self._prose(
            tmp_path, "ch.md", "We cite **Nonexistent Sage** in this chapter.\n"
        )
        result = scan_prose_corpus((path,), index)
        assert len(result) == 1
        assert result[0].span == "Nonexistent Sage"
        assert result[0].prose_file == path
        assert result[0].normalised_form == "nonexistent sage"

    def test_does_not_report_registered_candidate(self, tmp_path) -> None:
        index = _index_with_fowler()
        path = self._prose(tmp_path, "ch.md", "We follow **Fowler** here.\n")
        assert scan_prose_corpus((path,), index) == ()

    def test_does_not_report_italic_registered_candidate(self, tmp_path) -> None:
        index = _index_with_fowler()
        path = self._prose(tmp_path, "ch.md", "See *Martin Fowler* on this.\n")
        assert scan_prose_corpus((path,), index) == ()

    def test_does_not_report_ambiguous_candidate(self, tmp_path) -> None:
        """An emphasised span resolving to >1 expert is `ambiguous` — it is
        registered (to several experts), so VAL-8 does not report it; VAL-8
        reports only `unregistered` (ADR-205)."""
        # Two same-tier experts, neither preferring the shared alias → ambiguous.
        a = _make_entry("Alpha One", "Alpha", ("Alpha", "shared"), "1")
        b = _make_entry("Beta Two", "Beta", ("Beta", "shared"), "1")
        index = build_index((a, b))
        assert resolve("shared", index).outcome == "ambiguous"
        path = self._prose(tmp_path, "ch.md", "A point about **shared** ideas.\n")
        assert scan_prose_corpus((path,), index) == ()

    def test_empty_prose_paths_returns_empty_tuple(self) -> None:
        assert scan_prose_corpus((), _index_with_fowler()) == ()

    def test_no_emphasis_returns_empty_tuple(self, tmp_path) -> None:
        index = _index_with_fowler()
        path = self._prose(tmp_path, "ch.md", "Plain prose with no emphasis.\n")
        assert scan_prose_corpus((path,), index) == ()

    def test_multiple_files_ordered_by_path_then_position(self, tmp_path) -> None:
        index = _index_with_fowler()
        first = self._prose(
            tmp_path, "a.md", "Cite **Sage One** and then **Sage Two**.\n"
        )
        second = self._prose(tmp_path, "b.md", "Cite **Sage Three** here.\n")
        result = scan_prose_corpus((first, second), index)
        assert [r.span for r in result] == ["Sage One", "Sage Two", "Sage Three"]
        assert [r.prose_file for r in result] == [first, first, second]

    def test_returns_tuple_of_unregistered_citation(self, tmp_path) -> None:
        index = _index_with_fowler()
        path = self._prose(tmp_path, "ch.md", "Cite **Unknown Sage** now.\n")
        result = scan_prose_corpus((path,), index)
        assert isinstance(result, tuple)
        assert all(isinstance(r, UnregisteredCitation) for r in result)

    def test_normalised_form_matches_normalise(self, tmp_path) -> None:
        index = _index_with_fowler()
        path = self._prose(tmp_path, "ch.md", "Cite **The  Unknown SAGE** here.\n")
        result = scan_prose_corpus((path,), index)
        assert len(result) == 1
        assert result[0].normalised_form == normalise(result[0].span)

    def test_underscore_emphasis_not_extracted(self, tmp_path) -> None:
        """ADR-205 names the GVM citation convention as `**bold**` / `*italic*`
        — asterisk emphasis only. Underscore emphasis (`_x_`) is outside that
        convention and is intentionally NOT a candidate form: an unregistered
        citation written `_Sage_` is an accepted miss (VAL-8 is a non-gated
        review report). This test pins the boundary so a future maintainer
        cannot mistake the intentional miss for a forgotten case."""
        index = _index_with_fowler()
        path = self._prose(
            tmp_path, "ch.md", "An underscore cite _Nonexistent Sage_ here.\n"
        )
        assert scan_prose_corpus((path,), index) == ()

    # --- TDD-3 realistic-fixture variant (parsing domain) ------------------
    def test_scan_prose_corpus_with_adjacent_and_nested_emphasis(
        self, tmp_path
    ) -> None:
        """Realistic prose shapes the happy-path fixture omits: adjacent bold
        spans, an italic span mid-sentence, a span with trailing whitespace,
        and a UTF-8 BOM-prefixed file. The BOM must not leak into any span."""
        index = _index_with_fowler()
        adjacent = self._prose(
            tmp_path, "a.md", "Two cites: **Sage Alpha** **Sage Beta** here.\n"
        )
        italic = self._prose(
            tmp_path, "b.md", "A mid-sentence *Sage Gamma* citation.\n"
        )
        trailing = self._prose(tmp_path, "c.md", "Padded **Sage Delta ** span.\n")
        bom_path = tmp_path / "d.md"
        bom_path.write_text("﻿**Sage Epsilon** opens this BOM file.\n", encoding="utf-8")

        result = scan_prose_corpus((adjacent, italic, trailing, str(bom_path)), index)
        spans = [r.span for r in result]
        # Adjacent bold spans both extracted, not merged.
        assert "Sage Alpha" in spans
        assert "Sage Beta" in spans
        # Italic span extracted.
        assert "Sage Gamma" in spans
        # Trailing whitespace preserved in the raw span; normalised form trims.
        delta = next(r for r in result if r.span.strip() == "Sage Delta")
        assert delta.span == "Sage Delta "
        assert delta.normalised_form == "sage delta"
        # BOM-prefixed file: the candidate is extracted and the span is
        # *exactly* the inner text — the leading U+FEFF sits before the
        # `**` markers, so the regex never captures it. Asserting exact
        # equality (not just membership) pins that no BOM leaks in.
        epsilon = next(r for r in result if r.span.endswith("Sage Epsilon"))
        assert epsilon.span == "Sage Epsilon"
        assert epsilon.normalised_form == "sage epsilon"


class TestVal8ScanCli:
    """val8_scan_cli — CLI-boundary behaviour beyond the acceptance test."""

    def test_clean_corpus_exit_zero(self, tmp_path, capsys) -> None:
        roster_dir = tmp_path / "roster"
        roster_dir.mkdir()
        (roster_dir / "refactoring.md").write_text(_VAL8_ROSTER, encoding="utf-8")
        prose = tmp_path / "ch.md"
        prose.write_text("Only **Fowler** is cited here.\n", encoding="utf-8")
        assert val8_scan_cli([str(roster_dir), str(prose)]) == 0
        out = capsys.readouterr().out
        assert "no unregistered" in out.lower()

    def test_findings_still_exit_zero(self, tmp_path, capsys) -> None:
        """ADR-205 — VAL-8 is a detection report, not a gate: findings do not
        flip the exit code."""
        roster_dir = tmp_path / "roster"
        roster_dir.mkdir()
        (roster_dir / "refactoring.md").write_text(_VAL8_ROSTER, encoding="utf-8")
        prose = tmp_path / "ch.md"
        prose.write_text("Cite **Unknown Sage** here.\n", encoding="utf-8")
        assert val8_scan_cli([str(roster_dir), str(prose)]) == 0
        assert "Unknown Sage" in capsys.readouterr().out  # findings -> stdout

    def test_missing_prose_path_exit_two(self, tmp_path, capsys) -> None:
        roster_dir = tmp_path / "roster"
        roster_dir.mkdir()
        (roster_dir / "refactoring.md").write_text(_VAL8_ROSTER, encoding="utf-8")
        missing = str(tmp_path / "nope.md")
        exit_code = val8_scan_cli([str(roster_dir), missing])
        captured = capsys.readouterr()
        assert exit_code == 2
        # Error goes to stderr (report channel stays clean) and names the path.
        assert "error" in captured.err.lower()
        assert missing in captured.err

    def test_prose_directory_argument_expanded(self, tmp_path, capsys) -> None:
        """A prose path that is a directory is expanded to its `*.md` files."""
        roster_dir = tmp_path / "roster"
        roster_dir.mkdir()
        (roster_dir / "refactoring.md").write_text(_VAL8_ROSTER, encoding="utf-8")
        prose_dir = tmp_path / "prose"
        prose_dir.mkdir()
        (prose_dir / "ch1.md").write_text("Cite **Sage Nine** here.\n", "utf-8")
        assert val8_scan_cli([str(roster_dir), str(prose_dir)]) == 0
        out = capsys.readouterr().out
        assert "Sage Nine" in out

    def test_non_utf8_prose_file_exit_two(self, tmp_path, capsys) -> None:
        """A prose file that is not valid UTF-8 is an operational error — the
        CLI prints a clean error line and exits 2, never a raw traceback."""
        roster_dir = tmp_path / "roster"
        roster_dir.mkdir()
        (roster_dir / "refactoring.md").write_text(_VAL8_ROSTER, encoding="utf-8")
        bad = tmp_path / "latin1.md"
        # 0xFF is not a valid UTF-8 byte — read_text(encoding="utf-8") raises.
        bad.write_bytes(b"A Latin-1 cite \xff and **Sage** here.\n")
        exit_code = val8_scan_cli([str(roster_dir), str(bad)])
        captured = capsys.readouterr()
        assert exit_code == 2
        assert "error" in captured.err.lower()

    def test_empty_roster_warns_on_stderr(self, tmp_path, capsys) -> None:
        """A roster_root with no parseable entries makes every prose candidate
        scan as unregistered — the CLI warns on stderr so the practitioner is
        not misled by a large noisy report (still exit 0; ADR-205)."""
        roster_dir = tmp_path / "empty_roster"
        roster_dir.mkdir()
        prose = tmp_path / "ch.md"
        prose.write_text("Cite **Fowler** here.\n", encoding="utf-8")
        exit_code = val8_scan_cli([str(roster_dir), str(prose)])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "no roster entries" in captured.err.lower()
        # With an empty index even a normally-registered name is unregistered.
        assert "Fowler" in captured.out
