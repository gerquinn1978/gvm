"""Calibration validator — complete (P38-C06; walking skeleton P37-C02).

`_calibration_validator.py` is the calibration file type's gate-enforcement
seam (calibration-format ADR-204, cross-cutting ADR-003, R2-PAT-6): the single
checking surface gate-enforcement imports. Its entry point is uniformly named
``validate_file`` across every file type (cross-cutting ADR-002).

The validator runs the pattern ADR-104 flow: the scaffolding produces a generic
``ParsedDocument`` from the file, the scaffolding's generic checkers run against
it with the calibration ``Schema``, and the validator returns the resulting
``Violation`` tuple. The validator never calls the file-type parser
(``_calibration_parser.py``) — per ADR-104 it checks a ``ParsedDocument``.

``validate_file`` runs five checks and concatenates their violations (ADR-106 —
a precise, complete diagnosis lets a maintainer fix a near-conforming file by
hand): the four scaffolding generic checkers (section presence-and-order, table
column sets, prose-slot frames, conditional sections) plus the one
calibration-specific check the scaffolding cannot express — the Score History
Verdict column's closed enum (R2-CAL-6, ADR-203).

It contains **no enforcement logic** — no blocking, gating, or hook-wiring; that
is gate-enforcement's responsibility (cross-cutting ADR-003).

**Verify-and-refuse (R2-CAL-10, ADR-106).** ``validate_file`` *is* the "verify"
and "refuse" of the posture: a non-empty result is a refusal. The two recovery
paths follow — path 1 (fix manually, re-validate) needs no code, it is a
``validate_file`` re-run; path 2 (archive-and-start-fresh) is the scaffolding's
``archive_and_start_fresh`` helper supplied with this module's
``write_fresh_calibration`` as the injected ``write_fresh`` callable.
"""

from __future__ import annotations

import os
from pathlib import Path

from _calibration_schema import CALIBRATION_SCHEMA, Verdict
from _format_scaffold import (
    ParsedDocument,
    UnparseableFileError,
    Violation,
    ViolationKind,
    archive_and_start_fresh,
    check_conditional_sections,
    check_prose_slot_frames,
    check_section_presence_and_order,
    check_table_column_sets,
    parse_document,
)

__all__ = [
    "validate_file",
    "write_fresh_calibration",
    "start_fresh_calibration",
]

# The Score History column the `Verdict` enum constrains (ADR-203). The schema
# carries no machine tag linking the enum to its column, so the validator names
# the heading once here — the single calibration-specific literal this module
# owns beyond what the generic checkers read from `CALIBRATION_SCHEMA`. The
# owning section is resolved from the schema (`_verdict_section_heading`), so the
# section name is never restated (Hunt & Thomas — DRY; R2-PAT-4).
_VERDICT_COLUMN = "Verdict"

# The calibration-specific violation code for an out-of-taxonomy Verdict cell.
_CODE_VERDICT_TAXONOMY = "R2-CAL-6"


def validate_file(path: str | os.PathLike[str]) -> tuple[Violation, ...]:
    """Validate the calibration file at *path* against ``CALIBRATION_SCHEMA``.

    Returns a tuple of :class:`Violation` — empty iff the file is conforming.
    A non-empty result is the verify-and-refuse refusal (R2-CAL-10).

    A structurally broken / non-markdown file yields exactly one whole-file
    :class:`Violation` with ``kind = ViolationKind.UNPARSEABLE`` (R2-CAL-9,
    LANGSEC — the unparseable signal is distinct from a field-level
    ``schema_violation``, never a fabricated field error). When the file is
    parseable, all five checks run and their violations are concatenated, so a
    near-conforming file gets a complete diagnosis in one pass.

    :class:`_schema.SchemaTooNewError` is deliberately **not** caught — a
    calibration file from a newer schema version is structurally sound and must
    not be reported as ``unparseable`` (that would route it into ADR-106
    archive-and-start-fresh and destroy it); it propagates so the caller treats
    it as a "bump the helper" condition. See the P37-C01 handover.
    """
    try:
        # The schema is the single source of the artefact's identity
        # (R2-PAT-4) — reference it, never restate the artefact name.
        document = parse_document(path, CALIBRATION_SCHEMA.artefact_name)
    except UnparseableFileError as exc:
        return (
            Violation(
                kind=ViolationKind.UNPARSEABLE,
                code="R2-CAL-9",
                file_path=str(path),
                message=f"calibration file is unparseable: {exc}",
            ),
        )

    violations: list[Violation] = []
    violations.extend(check_section_presence_and_order(CALIBRATION_SCHEMA, document))
    violations.extend(check_table_column_sets(CALIBRATION_SCHEMA, document))
    violations.extend(check_prose_slot_frames(CALIBRATION_SCHEMA, document))
    violations.extend(check_conditional_sections(CALIBRATION_SCHEMA, document))
    violations.extend(_check_verdict_taxonomy(document))
    return tuple(violations)


# --------------------------------------------------------------------------
# The Verdict-enum check (R2-CAL-6, ADR-203) — calibration-specific
# --------------------------------------------------------------------------


def _verdict_section_heading() -> str | None:
    """The heading of the section whose :class:`ColumnSet` carries the Verdict
    column, read from ``CALIBRATION_SCHEMA`` — so the section name is sourced,
    never restated. ``None`` if the schema declares no such column."""
    for section in CALIBRATION_SCHEMA.sections:
        if section.columns is not None and _VERDICT_COLUMN in section.columns.headers:
            return section.heading
    return None


def _check_verdict_taxonomy(document: ParsedDocument) -> tuple[Violation, ...]:
    """Emit a ``schema_violation`` for every Score History Verdict cell outside
    the closed three-verdict taxonomy (R2-CAL-6, ADR-203).

    The generic ``check_table_column_sets`` checker verifies the *header*; this
    check verifies the *cell values* of the one enum-constrained column — a
    check the scaffolding's declarative descriptors cannot express.

    A row with no cell at the Verdict column position is a legacy
    pre-Verdict-column row — exempt (``CAL-PROC-1``), not faulted. A section or
    table absent / a deviant header (no ``Verdict`` column) is the
    presence/column-set checkers' finding, not this one's — this check then
    emits nothing.
    """
    heading = _verdict_section_heading()
    if heading is None:
        return ()
    section = next((s for s in document.sections if s.heading == heading), None)
    if section is None or section.table is None:
        return ()
    headers = section.table.headers
    if _VERDICT_COLUMN not in headers:
        # Deviant column set — check_table_column_sets owns that finding; the
        # Verdict column cannot be located, so the taxonomy check stands down.
        return ()
    verdict_index = headers.index(_VERDICT_COLUMN)
    allowed = {member.value for member in Verdict}

    violations: list[Violation] = []
    for row_number, row in enumerate(section.table.rows, start=1):
        if verdict_index >= len(row):
            # Legacy pre-Verdict-column row — exempt (CAL-PROC-1).
            continue
        cell = row[verdict_index]
        if cell not in allowed:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code=_CODE_VERDICT_TAXONOMY,
                    file_path=document.file_path,
                    location=heading,
                    message=(
                        f"section '{heading}' row {row_number} in "
                        f"{document.file_path} has Verdict value {cell!r} "
                        f"outside the taxonomy {sorted(allowed)}"
                    ),
                )
            )
    return tuple(violations)


# --------------------------------------------------------------------------
# Verify-and-refuse archive-and-start-fresh callable (R2-CAL-10, ADR-106)
# --------------------------------------------------------------------------


def write_fresh_calibration(path: str | os.PathLike[str]) -> None:
    """Write a fresh, minimal, schema-2 calibration file at *path*.

    This is the injected ``Callable[[Path], None]`` for the scaffolding's
    :func:`_format_scaffold.archive_and_start_fresh` (ADR-106) — the calibration
    file type's "write a fresh file" step of the verify-and-refuse start-fresh
    recovery path. The fresh file has every mandatory section, empty tables and
    prose, and no conditional sections; it validates clean.

    The ``_calibration_serialiser`` / ``_calibration_parser`` imports are
    function-local **by design**: ``validate_file``, the gate-enforcement seam,
    consumes only ``_calibration_schema`` and ``_format_scaffold`` (pattern
    ADR-104 — the validator checks a ``ParsedDocument``, it never calls the
    file-type parser; the wiring matrix records this). The start-fresh recovery
    path is a distinct entry point that legitimately needs the serialiser; the
    local import confines that dependency to this function and keeps the
    ``validate_file`` seam clean (the same in-function-import discipline
    ``gvm_migrate_calibration.py`` uses).
    """
    from _calibration_parser import Calibration
    from _calibration_serialiser import write_calibration
    from _schema import CURRENT_SCHEMA_VERSIONS

    fresh = Calibration(
        schema_version=CURRENT_SCHEMA_VERSIONS[CALIBRATION_SCHEMA.artefact_name],
        score_history=(),
        dimension_benchmarks=(),
        anchor_examples="",
        recurring_findings=(),
        resolved_findings="",
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    write_calibration(path, fresh)


def start_fresh_calibration(path: str | os.PathLike[str]) -> Path:
    """Verify-and-refuse archive-and-start-fresh entry for calibration files
    (ADR-106, R2-CAL-10) — the named production caller wiring-matrix Row 8
    declares.

    Routes the destructive start-fresh path through the scaffolding's
    :func:`_format_scaffold.archive_and_start_fresh` helper with
    :func:`write_fresh_calibration` as the injected ``write_fresh`` callable.
    The existing file at *path* is renamed to a timestamped archive (never
    deleted — the rename-first invariant the helper guarantees), then a fresh
    schema-2 calibration is written at the original location. Returns the
    :class:`Path` to the archive so the caller has the audit record.

    The freshly-written file is structurally re-validated via the injected
    *verify=validate_file* — ADR-106 verify-and-refuse, enforced in code, not
    only in test discipline. If the fresh write fails to validate clean,
    :class:`_format_scaffold.VerifyFailedError` propagates with the archive
    path on the exception so the practitioner can recover the original.

    Invoked only on the practitioner's explicit choice of the start-fresh
    recovery path — tooling never auto-starts-fresh. A missing target file
    propagates :class:`FileNotFoundError` from the helper; if
    :func:`write_fresh_calibration` raises, the helper does not roll back the
    archive (the original is intact under the archive name).
    """
    return archive_and_start_fresh(
        path, write_fresh_calibration, verify=validate_file
    )
