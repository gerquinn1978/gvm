"""Parser for `reviews/calibration.md` — the schema-2 seven-section model (P38-C04).

`load_calibration` delegates structural recognition to the shared scaffolding
(`_format_scaffold.parse_document`) and produces a precisely-typed
:class:`Calibration` — the seven-section model of calibration-format §4.2 — or
raises (Alexis King, *parse, don't validate*; LANGSEC — full recognition before
processing). There is no half-populated `Calibration` and no `trailing_body`
catch-all: every section is a named field, so a downstream skill can never
silently receive an unmodelled section (R2-CAL-7).

A legacy schema-0/1 file is recognised as **non-conforming to schema 2** and
rejected distinctly via :class:`LegacySchemaError`; it is not auto-converted
(ADR-201 — legacy files recover through ADR-106 verify-and-refuse). A
structurally broken / non-markdown / no-frontmatter file surfaces as the
scaffolding's :class:`~_format_scaffold.UnparseableFileError`, propagated
unwrapped.

Public surface: :func:`load_calibration`, :func:`map_v0_to_v1`,
:class:`Calibration` and the five row types (:class:`ScoreHistoryRow`,
:class:`BenchmarkRow`, :class:`RecurringFinding`, :class:`R1Metrics`,
:class:`DualReviewMetadata`), :class:`Verdict`,
:class:`CalibrationParseError`, :class:`LegacySchemaError`,
:class:`UnknownVerdictError`.

Serialisation (`serialise` / `write_calibration` / `SchemaDowngradeError`)
lives in `_calibration_serialiser.py` (ADR-204 — the four-artefact split; moved
there in P38-C05). The serialiser imports the :class:`Calibration` model and
the column helpers from this module.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from _calibration_schema import CALIBRATION_SCHEMA, Verdict
from _format_scaffold import (
    ParsedDocument,
    ParsedSection,
    SectionKind,
    parse_document,
)

# `Verdict` is defined in `_calibration_schema.py` (ADR-203 — the schema is the
# single source the four artefacts import; a schema importing the parser's enum
# would be circular). It is re-exported here: `from _calibration_parser import
# Verdict` continues to resolve for existing consumers.

# The two conditional sections (R1 Detection Metrics, Dual Review Metadata) are
# `conditional` `Section`s in `CALIBRATION_SCHEMA` — the schema declares no
# `ColumnSet` for them (the generic checkers do not column-check conditionals).
# Their on-disk shape is a single-data-row markdown table whose header cells are
# the typed field names verbatim (calibration-format §4.2 — "a present
# conditional section whose table does not yield exactly these fields"). The
# parser is the authority for that table shape; these are not restated schema
# columns, so FN-4 does not apply.
#
# Cross-module consumer: `_calibration_serialiser` imports both tuples (and
# `_schema_columns` below) to render the same tables — they are `_`-prefixed
# (parser-internal by convention) but the serialiser is a deliberate in-package
# consumer. A rename here must be propagated to `_calibration_serialiser`.
_R1_METRICS_COLUMNS: tuple[str, ...] = (
    "estimated_total",
    "unique_found",
    "coverage_pct",
    "borderline_kept",
    "borderline_total",
)
_DUAL_REVIEW_COLUMNS: tuple[str, ...] = (
    "calibrated_only",
    "blind_only",
    "confirmed_by_both",
    "regressions",
)


class CalibrationParseError(Exception):
    """Base for calibration parser errors."""


class LegacySchemaError(CalibrationParseError):
    """The file is a legacy schema-0/1 calibration — non-conforming to schema 2.

    Raised by :func:`load_calibration`. The file is not auto-converted (ADR-201);
    the practitioner recovers it through the ADR-106 verify-and-refuse flow.
    """


class UnknownVerdictError(CalibrationParseError):
    """Raised by :func:`map_v0_to_v1` when verdict text is not recognized."""

    def __init__(self, text: str) -> None:
        super().__init__(f"unknown v0 verdict text: {text!r}")
        self._text = text

    @property
    def text(self) -> str:
        return self._text


# --------------------------------------------------------------------------
# The typed seven-section model (calibration-format §4.2)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ScoreHistoryRow:
    round: int
    date: str
    type: str
    overall: str
    per_dimension_scores: str
    verdict: Verdict


@dataclass(frozen=True)
class BenchmarkRow:
    dimension: str
    baseline: str
    current: str
    trend: str


@dataclass(frozen=True)
class RecurringFinding:
    signature: str
    first_round: int
    last_round: int
    severity_history: str


@dataclass(frozen=True)
class R1Metrics:
    estimated_total: int
    unique_found: int
    coverage_pct: float
    borderline_kept: int
    borderline_total: int


@dataclass(frozen=True)
class DualReviewMetadata:
    calibrated_only: int
    blind_only: int
    confirmed_by_both: int
    regressions: int


@dataclass(frozen=True)
class Calibration:
    schema_version: int
    score_history: tuple[ScoreHistoryRow, ...]
    dimension_benchmarks: tuple[BenchmarkRow, ...]
    anchor_examples: str
    recurring_findings: tuple[RecurringFinding, ...]
    resolved_findings: str
    r1_detection_metrics: R1Metrics | None
    dual_review_metadata: DualReviewMetadata | None


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def map_v0_to_v1(verdict_text: str) -> Verdict | None:
    """Map a legacy schema-0 verdict string to a :class:`Verdict` (parse-side
    legacy handling, ADR-204). ``"Pass with gaps"`` has no closed-taxonomy
    equivalent and maps to ``None``; an unrecognized string raises."""
    table: dict[str, Verdict | None] = {
        "Pass": Verdict.SHIP_READY,
        "Pass with gaps": None,
        "Do not release": Verdict.NOT_SHIPPABLE,
    }
    if verdict_text in table:
        return table[verdict_text]
    raise UnknownVerdictError(verdict_text)


def load_calibration(path: str | os.PathLike[str]) -> Calibration:
    """Recognise *path* fully and produce a schema-2 :class:`Calibration`.

    Raises :class:`~_format_scaffold.UnparseableFileError` for a structurally
    broken / non-markdown / no-frontmatter file (the scaffolding's gate,
    propagated). Propagates :class:`~_schema.SchemaTooNewError` unwrapped — a
    newer-schema file must never be masked. Raises :class:`LegacySchemaError`
    for a schema-0/1 file. Raises :class:`CalibrationParseError` for a schema-2
    file whose body does not conform to the seven-section model.
    """
    document = parse_document(path, CALIBRATION_SCHEMA.artefact_name)
    if document.schema_version < 2:
        raise LegacySchemaError(
            f"{path}: calibration schema_version {document.schema_version} is a "
            f"legacy schema, non-conforming to schema 2 — recover via ADR-106 "
            f"verify-and-refuse (fix by hand and re-validate, or "
            f"archive-and-start-fresh); no auto-converter (ADR-201)"
        )
    return _build_calibration(document)


# --------------------------------------------------------------------------
# Internals — schema-2 model construction
# --------------------------------------------------------------------------


def _schema_columns(heading: str) -> tuple[str, ...]:
    """The canonical column headers of a tabular section, read from
    `CALIBRATION_SCHEMA` (FN-4 — the schema is the single source; the parser
    never restates a column set)."""
    for section in CALIBRATION_SCHEMA.sections:
        if section.heading == heading and section.columns is not None:
            return section.columns.headers
    raise CalibrationParseError(
        f"CALIBRATION_SCHEMA declares no column set for tabular section {heading!r}"
    )


def _build_calibration(document: ParsedDocument) -> Calibration:
    schema_headings = {section.heading for section in CALIBRATION_SCHEMA.sections}
    by_heading: dict[str, ParsedSection] = {}
    for section in document.sections:
        if section.heading in schema_headings and section.heading in by_heading:
            # A repeated schema section would silently drop the second
            # occurrence's data — the same defect class R2-CAL-7 forbids for an
            # absent section. Reject it (LANGSEC — non-conforming input is
            # refused, not quietly normalised).
            raise CalibrationParseError(
                f"{document.file_path}: section '{section.heading}' appears more "
                f"than once — a calibration file declares each section exactly "
                f"once; a duplicate would silently drop data (R2-CAL-7)"
            )
        by_heading.setdefault(section.heading, section)

    # Surface every absent mandatory section in one error — never silently
    # dropped (R2-CAL-7; TC-R2-CAL-7-02, the R126 regression). Conditional
    # sections absent are clean (§6). `CALIBRATION_SCHEMA.sections` is already
    # declared in canonical position order, so the message reads canonically.
    missing = [
        section.heading
        for section in CALIBRATION_SCHEMA.sections
        if section.kind is not SectionKind.CONDITIONAL
        and section.heading not in by_heading
    ]
    if missing:
        raise CalibrationParseError(
            f"{document.file_path}: mandatory calibration section(s) absent — "
            f"the parser surfaces absence, never silently drops a section "
            f"(R2-CAL-7): {', '.join(missing)}"
        )

    fp = document.file_path
    score_history = tuple(
        _to_score_row(row, fp)
        for row in _table_rows(
            by_heading["Score History"], _schema_columns("Score History"), fp
        )
    )
    dimension_benchmarks = tuple(
        _to_benchmark_row(row)
        for row in _table_rows(
            by_heading["Dimension Benchmarks"],
            _schema_columns("Dimension Benchmarks"),
            fp,
        )
    )
    recurring_findings = tuple(
        _to_recurring_finding(row, fp)
        for row in _table_rows(
            by_heading["Recurring Findings"], _schema_columns("Recurring Findings"), fp
        )
    )
    anchor_examples = by_heading["Anchor Examples"].body.strip()
    resolved_findings = by_heading["Resolved Findings"].body.strip()

    r1_detection_metrics = _to_r1_metrics(by_heading.get("R1 Detection Metrics"), fp)
    dual_review_metadata = _to_dual_review(by_heading.get("Dual Review Metadata"), fp)

    return Calibration(
        schema_version=2,
        score_history=score_history,
        dimension_benchmarks=dimension_benchmarks,
        anchor_examples=anchor_examples,
        recurring_findings=recurring_findings,
        resolved_findings=resolved_findings,
        r1_detection_metrics=r1_detection_metrics,
        dual_review_metadata=dual_review_metadata,
    )


def _table_rows(
    section: ParsedSection,
    expected_headers: tuple[str, ...],
    file_path: str,
) -> tuple[tuple[str, ...], ...]:
    """Return a tabular section's data rows, verifying header and cell counts.

    A present section carrying no markdown table, a deviant header, or a row
    with the wrong cell count is a :class:`CalibrationParseError` naming the
    section — never dropped.
    """
    heading = section.heading
    if section.table is None:
        raise CalibrationParseError(
            f"{file_path}: section {heading!r} has no markdown table"
        )
    if section.table.headers != expected_headers:
        raise CalibrationParseError(
            f"{file_path}: section {heading!r} has a deviant column header — "
            f"expected {expected_headers}, found {section.table.headers}"
        )
    for row in section.table.rows:
        if len(row) != len(expected_headers):
            raise CalibrationParseError(
                f"{file_path}: section {heading!r} has a row with {len(row)} "
                f"cells, expected {len(expected_headers)}"
            )
    return section.table.rows


def _to_score_row(cells: tuple[str, ...], file_path: str) -> ScoreHistoryRow:
    round_s, date, type_, overall, scores, verdict_s = cells
    return ScoreHistoryRow(
        round=_to_int(round_s, "Round", file_path),
        date=date,
        type=type_,
        overall=overall,
        per_dimension_scores=scores,
        verdict=_to_verdict(verdict_s, file_path),
    )


def _to_benchmark_row(cells: tuple[str, ...]) -> BenchmarkRow:
    dimension, baseline, current, trend = cells
    return BenchmarkRow(
        dimension=dimension, baseline=baseline, current=current, trend=trend
    )


def _to_recurring_finding(cells: tuple[str, ...], file_path: str) -> RecurringFinding:
    signature, first_round, last_round, severity_history = cells
    return RecurringFinding(
        signature=signature,
        first_round=_to_int(first_round, "First Round", file_path),
        last_round=_to_int(last_round, "Last Round", file_path),
        severity_history=severity_history,
    )


def _to_r1_metrics(section: ParsedSection | None, file_path: str) -> R1Metrics | None:
    if section is None:
        return None
    cells = _conditional_row(section, _R1_METRICS_COLUMNS, file_path)
    return R1Metrics(
        estimated_total=_to_int(cells[0], "estimated_total", file_path),
        unique_found=_to_int(cells[1], "unique_found", file_path),
        coverage_pct=_to_float(cells[2], "coverage_pct", file_path),
        borderline_kept=_to_int(cells[3], "borderline_kept", file_path),
        borderline_total=_to_int(cells[4], "borderline_total", file_path),
    )


def _to_dual_review(
    section: ParsedSection | None, file_path: str
) -> DualReviewMetadata | None:
    if section is None:
        return None
    cells = _conditional_row(section, _DUAL_REVIEW_COLUMNS, file_path)
    return DualReviewMetadata(
        calibrated_only=_to_int(cells[0], "calibrated_only", file_path),
        blind_only=_to_int(cells[1], "blind_only", file_path),
        confirmed_by_both=_to_int(cells[2], "confirmed_by_both", file_path),
        regressions=_to_int(cells[3], "regressions", file_path),
    )


def _conditional_row(
    section: ParsedSection,
    expected_headers: tuple[str, ...],
    file_path: str,
) -> tuple[str, ...]:
    """Return the single data row of a present conditional section.

    A conditional section is well-formed when it carries exactly one data row
    under the expected header set; any other shape is a
    :class:`CalibrationParseError` naming the section (R2-CAL-5 — a malformed
    present conditional section is a violation).
    """
    rows = _table_rows(section, expected_headers, file_path)
    if len(rows) != 1:
        raise CalibrationParseError(
            f"{file_path}: conditional section {section.heading!r} must carry "
            f"exactly one data row, found {len(rows)}"
        )
    return rows[0]


def _to_verdict(value: str, file_path: str) -> Verdict:
    """Map a Score History Verdict cell to a :class:`Verdict`; a value outside
    the closed taxonomy is a parse error (King — parse-side recognition)."""
    try:
        return Verdict(value)
    except ValueError as exc:
        raise CalibrationParseError(
            f"{file_path}: Score History Verdict value {value!r} is outside the "
            f"taxonomy {[v.value for v in Verdict]}"
        ) from exc


def _to_int(value: str, field_name: str, file_path: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise CalibrationParseError(
            f"{file_path}: field {field_name!r} value {value!r} is not an integer"
        ) from exc


def _to_float(value: str, field_name: str, file_path: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise CalibrationParseError(
            f"{file_path}: field {field_name!r} value {value!r} is not a number"
        ) from exc
