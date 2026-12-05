"""Tests for `_roster_schema.py` — the single-source roster schema definition.

Covers cross-cutting ADR-003 (single-source schema, NFR-2). The shared
violation model is now the scaffolding `Violation` (ADR-004, two closed kinds);
the roster's non-blocking advisory is the roster-owned `CollisionAdvisory`
(ADR-304). Built P30-C01; refactored onto the scaffolding P38-C09.
"""

from __future__ import annotations

import dataclasses

import pytest

from _format_scaffold import Schema
from _roster_schema import (
    ALWAYS_ACTIVE_SENTINEL,
    CLASSIFICATION_VALUES,
    ENTRY_CONDITIONAL_FIELD,
    ENTRY_REQUIRED_FIELDS,
    EXPERT_SCORE_COLUMNS,
    FILE_CONDITIONAL_FIELD,
    FILE_REQUIRED_FIELDS,
    INDEXED_TIER_VALUES,
    ROSTER_SCHEMA,
    TIER_1_VALUE,
    TIER_VALUES,
    WORK_SCORE_COLUMNS,
    CollisionAdvisory,
    heading_anchor_slug,
)


def test_tier_values():
    """`tier` enum is the exact closed set from schema §4.2."""
    assert TIER_VALUES == ("1", "2a", "2b", "3")


def test_classification_values():
    """`classification` enum is the exact `expert-scoring.md` vocabulary (§4.2)."""
    assert CLASSIFICATION_VALUES == (
        "Canonical",
        "Established",
        "Recognised",
        "Emerging",
        "Provisional",
    )


def test_score_table_column_sets():
    """Score-table column sets are exact and ordered (§4.3, SCH-6)."""
    assert EXPERT_SCORE_COLUMNS == (
        "Authority",
        "Publication",
        "Breadth",
        "Adoption",
        "Currency",
        "Classification",
    )
    assert WORK_SCORE_COLUMNS == (
        "Specificity",
        "Depth",
        "Currency",
        "Influence",
        "Classification",
    )


def test_entry_and_file_field_sets():
    """Per-entry (§4.2) and file-level (§4.4) field sets; the singular and
    plural activation fields are distinct constants (§4.4 naming note)."""
    assert ENTRY_REQUIRED_FIELDS == (
        "canonical-name",
        "preferred-citation",
        "citation-aliases",
        "tier",
        "classification",
        "activation-signals",
    )
    assert ENTRY_CONDITIONAL_FIELD == "score-tables-ref"
    assert FILE_REQUIRED_FIELDS == ("tier", "file-id")
    assert FILE_CONDITIONAL_FIELD == "activation-signal"
    # The per-entry plural and the file-level singular are NOT the same string.
    assert FILE_CONDITIONAL_FIELD != "activation-signals"
    assert "activation-signals" in ENTRY_REQUIRED_FIELDS


def test_always_active_sentinel():
    """Tier-1 entries carry exactly the `always-active` sentinel (ADR-003)."""
    assert ALWAYS_ACTIVE_SENTINEL == ("always-active",)


def test_tier_partition_constants():
    """The STR-1 tier partition (`TIER_1_VALUE`, `INDEXED_TIER_VALUES`) is a
    faithful partition of `TIER_VALUES` — every tier is in exactly one part."""
    assert TIER_1_VALUE == "1"
    assert INDEXED_TIER_VALUES == ("2a", "2b", "3")
    assert {TIER_1_VALUE, *INDEXED_TIER_VALUES} == set(TIER_VALUES)


def test_heading_anchor_slug():
    """`heading_anchor_slug` derives the ADR-106 GFM heading-anchor slug:
    lowercase, non-alphanumeric dropped, whitespace runs to one hyphen,
    leading/trailing hyphens stripped."""
    assert heading_anchor_slug("Martin Fowler") == "martin-fowler"
    assert heading_anchor_slug("Martin Fowler — Refactoring") == (
        "martin-fowler-refactoring"
    )
    assert heading_anchor_slug("Robert C. Martin") == "robert-c-martin"
    assert heading_anchor_slug("  Kent  Beck  ") == "kent-beck"
    assert heading_anchor_slug("Brooks (1975)") == "brooks-1975"
    # A heading that is all punctuation slugs to the empty string — degenerate
    # but well-defined (no leading/trailing hyphen residue).
    assert heading_anchor_slug("—  —") == ""


def test_collision_advisory_shape():
    """A `CollisionAdvisory` carries the ADR-304 field contract — `code`,
    `citation_form`, `experts`, `message` — is frozen, and has no `kind` field
    (it is not a `Violation`; being a `CollisionAdvisory` is its non-blocking
    classification)."""
    adv = CollisionAdvisory(
        code="VAL-3",
        citation_form="fowler",
        experts=("Martin Fowler", "Susan Fowler"),
        message="alias collision: 'fowler' maps to 2 experts",
    )
    assert adv.code == "VAL-3"
    assert adv.citation_form == "fowler"
    assert adv.experts == ("Martin Fowler", "Susan Fowler")
    assert adv.message == "alias collision: 'fowler' maps to 2 experts"
    assert not hasattr(adv, "kind")
    with pytest.raises(dataclasses.FrozenInstanceError):
        adv.code = "CIT-6"  # type: ignore[misc]


def test_collision_advisory_experts_is_immutable_tuple():
    """ADR-304: `experts` is an immutable tuple, read-only — a consumer
    iterates it, never mutates it."""
    adv = CollisionAdvisory(
        code="VAL-3",
        citation_form="beck",
        experts=("Kent Beck", "Glenn Beck"),
        message="m",
    )
    assert isinstance(adv.experts, tuple)
    assert list(adv.experts) == ["Kent Beck", "Glenn Beck"]


def test_roster_schema_is_a_scaffolding_schema():
    """`ROSTER_SCHEMA` is the roster's declarative identity — a scaffolding
    `Schema` named `roster` (ADR-303). Its `sections` are empty in P38-C09;
    the gap-closure prose-slot/preamble sections are populated by P38-C10."""
    assert isinstance(ROSTER_SCHEMA, Schema)
    assert ROSTER_SCHEMA.artefact_name == "roster"
    assert ROSTER_SCHEMA.sections == ()
