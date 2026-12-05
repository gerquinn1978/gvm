"""Tests for `_calibration_schema.py` — the complete calibration `Schema`
(P38-C03, calibration-format ADR-202/203/205, §4.1).

P38-C03 expands the P37-C02 walking-skeleton schema (Score History only) to all
seven `CAL-STRUCT` sections, encodes the canonical column sets, and defines the
`Verdict` enum here (moved from `_calibration_parser.py`, ADR-203).
"""

from __future__ import annotations

import enum

from _calibration_schema import CALIBRATION_SCHEMA, Verdict
from _format_scaffold import (
    ColumnSet,
    ParsedDocument,
    ParsedSection,
    ProseSlot,
    Schema,
    SectionKind,
    check_section_presence_and_order,
)


def _section(heading: str):
    return next(s for s in CALIBRATION_SCHEMA.sections if s.heading == heading)


# --------------------------------------------------------------------------
# The complete seven-section schema (ADR-202)
# --------------------------------------------------------------------------


def test_calibration_schema_is_a_schema_for_the_calibration_artefact():
    assert isinstance(CALIBRATION_SCHEMA, Schema)
    assert CALIBRATION_SCHEMA.artefact_name == "calibration"


def test_schema_declares_all_seven_cal_struct_sections_in_canonical_order():
    sections = CALIBRATION_SCHEMA.sections
    assert len(sections) == 7
    assert [s.heading for s in sections] == [
        "Score History",
        "Dimension Benchmarks",
        "Anchor Examples",
        "Recurring Findings",
        "Resolved Findings",
        "R1 Detection Metrics",
        "Dual Review Metadata",
    ]
    assert [s.position for s in sections] == [0, 1, 2, 3, 4, 5, 6]


def test_section_kinds_match_adr_202():
    kinds = {s.heading: s.kind for s in CALIBRATION_SCHEMA.sections}
    assert kinds["Score History"] is SectionKind.TABULAR
    assert kinds["Dimension Benchmarks"] is SectionKind.TABULAR
    assert kinds["Recurring Findings"] is SectionKind.TABULAR
    assert kinds["Anchor Examples"] is SectionKind.PROSE_SLOT
    assert kinds["Resolved Findings"] is SectionKind.PROSE_SLOT
    assert kinds["R1 Detection Metrics"] is SectionKind.CONDITIONAL
    assert kinds["Dual Review Metadata"] is SectionKind.CONDITIONAL


# --------------------------------------------------------------------------
# Canonical column sets on the tabular sections (ADR-202, R2-CAL-3)
# --------------------------------------------------------------------------


def test_score_history_carries_the_canonical_six_column_set():
    """ADR-202 fixes this tuple verbatim — Overall is a first-class column,
    no `verdict_under_schema` (that was a schema-1-only transitional field)."""
    columns = _section("Score History").columns
    assert columns == ColumnSet(
        headers=(
            "Round",
            "Date",
            "Type",
            "Overall",
            "Per-dimension scores",
            "Verdict",
        )
    )


def test_dimension_benchmarks_carries_its_column_set():
    assert _section("Dimension Benchmarks").columns == ColumnSet(
        headers=("Dimension", "Baseline", "Current", "Trend")
    )


def test_recurring_findings_carries_its_column_set():
    assert _section("Recurring Findings").columns == ColumnSet(
        headers=("Signature", "First Round", "Last Round", "Severity History")
    )


def test_tabular_sections_carry_columns_and_non_tabular_sections_do_not():
    """Descriptor field contract (§4.1): `columns` present iff kind==tabular."""
    for section in CALIBRATION_SCHEMA.sections:
        if section.kind is SectionKind.TABULAR:
            assert section.columns is not None
        else:
            assert section.columns is None


# --------------------------------------------------------------------------
# Prose-slot sections — no enforced per-dimension frame (ADR-205, revised)
# --------------------------------------------------------------------------


def test_anchor_examples_is_a_prose_slot_with_no_required_sub_labels():
    """ADR-205 (revised 2026-05-19): no fixed project-wide scored-dimension set
    exists — scored dimensions are review-type-specific and extensible
    (R2-CAL-11). Anchor Examples enforces heading + position only."""
    section = _section("Anchor Examples")
    assert isinstance(section.prose_slot, ProseSlot)
    assert section.prose_slot.required_sub_labels is None


def test_resolved_findings_is_a_prose_slot_with_no_required_sub_labels():
    section = _section("Resolved Findings")
    assert isinstance(section.prose_slot, ProseSlot)
    assert section.prose_slot.required_sub_labels is None


# --------------------------------------------------------------------------
# Conditional sections (ADR-202 rows 6-7, R2-CAL-5)
# --------------------------------------------------------------------------


def test_conditional_sections_carry_a_non_empty_condition_string():
    for heading in ("R1 Detection Metrics", "Dual Review Metadata"):
        section = _section(heading)
        assert section.condition is not None
        assert section.condition.strip() != ""


# --------------------------------------------------------------------------
# Verdict enum — moved here from _calibration_parser.py (ADR-203)
# --------------------------------------------------------------------------


def test_verdict_enum_has_the_three_taxonomy_values():
    assert isinstance(Verdict.SHIP_READY, enum.Enum)
    assert Verdict.SHIP_READY.value == "Ship-ready"
    assert Verdict.DEMO_READY.value == "Demo-ready"
    assert Verdict.NOT_SHIPPABLE.value == "Not shippable"
    assert {v.value for v in Verdict} == {
        "Ship-ready",
        "Demo-ready",
        "Not shippable",
    }


def test_verdict_is_re_exported_from_the_parser_as_the_same_object():
    """ADR-203: the parser imports `Verdict` from the schema (the only
    non-circular direction). Existing `_calibration_parser.Verdict` references
    must keep resolving — to the *same* enum object, not a second copy."""
    from _calibration_parser import Verdict as ParserVerdict

    assert ParserVerdict is Verdict


# --------------------------------------------------------------------------
# Integration — the complete schema against the scaffolding's section checker
# --------------------------------------------------------------------------


def test_complete_schema_passes_section_presence_check_on_a_conforming_document():
    """A document carrying all seven section headings in canonical order is
    clean under the complete schema — the schema plugs into the P38-C01
    scaffolding checker end-to-end."""
    sections = tuple(
        ParsedSection(heading=s.heading, position=i, body="content", table=None)
        for i, s in enumerate(CALIBRATION_SCHEMA.sections)
    )
    doc = ParsedDocument(
        file_path="cal.md", schema_version=2, frontmatter={}, sections=sections
    )
    assert check_section_presence_and_order(CALIBRATION_SCHEMA, doc) == ()


def test_document_missing_a_mandatory_section_fails_the_presence_check():
    """A document with only the two conditional sections absent is clean; one
    missing a mandatory (non-conditional) section is not."""
    mandatory = [
        s.heading
        for s in CALIBRATION_SCHEMA.sections
        if s.kind is not SectionKind.CONDITIONAL
    ]
    # Drop "Anchor Examples" — a mandatory prose-slot section.
    present = [h for h in mandatory if h != "Anchor Examples"]
    sections = tuple(
        ParsedSection(heading=h, position=i, body="content", table=None)
        for i, h in enumerate(present)
    )
    doc = ParsedDocument(
        file_path="cal.md", schema_version=2, frontmatter={}, sections=sections
    )
    violations = check_section_presence_and_order(CALIBRATION_SCHEMA, doc)
    assert any("Anchor Examples" in v.message for v in violations)
