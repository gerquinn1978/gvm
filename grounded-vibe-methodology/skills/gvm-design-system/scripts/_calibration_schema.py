"""Calibration file-type schema — the complete seven-section schema (P38-C03).

`_calibration_schema.py` is the single declarative definition of the
calibration file type's structure (calibration-format ADR-202, R2-PAT-4) — the
one place a section is named and a column set is fixed; `_calibration_parser.py`,
`_calibration_serialiser.py`, and `_calibration_validator.py` import this module
and never restate the section list, a column set, or the verdict taxonomy.

It exposes two public names:

* :data:`CALIBRATION_SCHEMA` — the calibration :class:`~_format_scaffold.Schema`
  value: the seven `CAL-STRUCT` sections in canonical order, each mapped to a
  scaffolding descriptor kind (ADR-202).
* :class:`Verdict` — the Score History Verdict column's closed value set
  (ADR-203). It is **defined here**, not in the parser: the parser imports the
  schema (the four-artefact contract, ADR-204), so a schema importing the
  parser's enum would be a circular dependency. `_calibration_parser.py`
  imports :class:`Verdict` from this module.

Section-kind mapping (ADR-202): Score History / Dimension Benchmarks /
Recurring Findings are ``tabular`` (each with a canonical :class:`ColumnSet`);
Anchor Examples / Resolved Findings are ``prose_slot`` — heading-and-position
frames with no enforced sub-structure (ADR-205, revised 2026-05-19: scored
dimensions are review-type-specific and extensible, so no fixed per-dimension
block set exists — requirement R2-CAL-11); R1 Detection Metrics / Dual Review
Metadata are ``conditional``.
"""

from __future__ import annotations

import enum

from _format_scaffold import ColumnSet, ProseSlot, Schema, Section, SectionKind

__all__ = ["CALIBRATION_SCHEMA", "Verdict"]


class Verdict(enum.Enum):
    """The closed value set of the Score History Verdict column (ADR-203).

    The three-verdict taxonomy (honesty-triad ADR-105). Moved here from
    `_calibration_parser.py` in P38-C03 so the schema module is the single
    source the four calibration artefacts import (R2-PAT-4).
    """

    SHIP_READY = "Ship-ready"
    DEMO_READY = "Demo-ready"
    NOT_SHIPPABLE = "Not shippable"


# Canonical column sets for the three tabular sections (ADR-202, R2-CAL-3).
# Score History is fixed verbatim by ADR-202 — `Overall` is a first-class
# column; the schema-1-only `verdict_under_schema` field is not carried into
# schema 2. Recurring Findings matches `_calibration_parser.RECURRING_COLUMNS`.
_SCORE_HISTORY_COLUMNS = ColumnSet(
    headers=("Round", "Date", "Type", "Overall", "Per-dimension scores", "Verdict")
)
_DIMENSION_BENCHMARKS_COLUMNS = ColumnSet(
    headers=("Dimension", "Baseline", "Current", "Trend")
)
_RECURRING_FINDINGS_COLUMNS = ColumnSet(
    headers=("Signature", "First Round", "Last Round", "Severity History")
)


CALIBRATION_SCHEMA = Schema(
    artefact_name="calibration",
    sections=(
        Section(
            heading="Score History",
            position=0,
            kind=SectionKind.TABULAR,
            columns=_SCORE_HISTORY_COLUMNS,
        ),
        Section(
            heading="Dimension Benchmarks",
            position=1,
            kind=SectionKind.TABULAR,
            columns=_DIMENSION_BENCHMARKS_COLUMNS,
        ),
        Section(
            heading="Anchor Examples",
            position=2,
            kind=SectionKind.PROSE_SLOT,
            # No enforced per-dimension sub-structure (ADR-205, revised).
            prose_slot=ProseSlot(required_sub_labels=None),
        ),
        Section(
            heading="Recurring Findings",
            position=3,
            kind=SectionKind.TABULAR,
            columns=_RECURRING_FINDINGS_COLUMNS,
        ),
        Section(
            heading="Resolved Findings",
            position=4,
            kind=SectionKind.PROSE_SLOT,
            prose_slot=ProseSlot(required_sub_labels=None),
        ),
        Section(
            heading="R1 Detection Metrics",
            position=5,
            kind=SectionKind.CONDITIONAL,
            condition="present on round 1 only (CAL-PROC-3)",
        ),
        Section(
            heading="Dual Review Metadata",
            position=6,
            kind=SectionKind.CONDITIONAL,
            condition="present on round 3+ dual-review rounds only (CAL-PROC-8)",
        ),
    ),
)
