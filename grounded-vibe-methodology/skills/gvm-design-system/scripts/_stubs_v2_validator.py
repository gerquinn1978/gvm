"""STUBS.md validator (R2-PAT-7 representative probe — P39-C01a).

`_stubs_v2_validator.py` is the probe's gate-enforcement seam (the same
shape `_calibration_validator.validate_file` and `_roster_validator.validate_file`
follow — cross-cutting ADR-002, R2-PAT-6). It runs the pattern ADR-104
flow: the scaffolding produces a generic :class:`ParsedDocument`, the
scaffolding's generic checkers run against it with
:data:`STUBS_V2_SCHEMA`, and the validator returns the resulting
:class:`Violation` tuple.

Five checks: the four scaffolding generic checkers (presence-and-order,
table column sets, prose-slot frames, conditional sections) plus the one
stubs-specific check the scaffolding cannot express — the
``PATH_PREFIXES`` namespace rule (each ``Path`` cell must begin with
``stubs/`` or ``walking-skeleton/stubs/``; honesty-triad ADR-104).
"""

from __future__ import annotations

import os

from _format_scaffold import (
    ParsedDocument,
    UnparseableFileError,
    Violation,
    ViolationKind,
    check_conditional_sections,
    check_prose_slot_frames,
    check_section_presence_and_order,
    check_table_column_sets,
    parse_document,
)
from _stubs_v2_schema import ACTIVE_STUBS_COLUMNS, STUBS_V2_SCHEMA

#: The canonical stub-path prefixes — must be kept in sync with
#: `_stubs_parser.PATH_PREFIXES` (Round-1). The probe re-declares the
#: constant rather than import-coupling to the legacy module — the
#: pattern's adoption is meant to be independent of the legacy code so
#: legacy retirement (deferred) does not break the probe.
PATH_PREFIXES: tuple[str, ...] = ("stubs/", "walking-skeleton/stubs/")

#: Stubs-specific violation code for an out-of-namespace `Path` cell.
_CODE_PATH_PREFIX = "STUBS-V2-PATH-PREFIX"

#: Stubs-specific violation code for a row whose cell count does not match
#: the canonical column count. The scaffolding's `check_table_column_sets`
#: checks headers, not row arity; without this check a truncated data row
#: would slip past `validate_file` while `load_stubs_v2` would raise on it
#: (parser/validator divergence — caught in P39-C01a review pass 1).
_CODE_ROW_ARITY = "STUBS-V2-ROW-ARITY"

#: The `Path` column header (declarative; sourced from the schema, not
#: restated as a string literal here — Hunt & Thomas DRY).
_PATH_COLUMN = ACTIVE_STUBS_COLUMNS[0]


def validate_file(path: str | os.PathLike[str]) -> tuple[Violation, ...]:
    """Validate the STUBS-v2 file at *path* against :data:`STUBS_V2_SCHEMA`.

    Returns a tuple of :class:`Violation` — empty iff the file is
    conforming. A non-empty result is the verify-and-refuse refusal
    (the same posture ADR-106 names for the other file types).

    A structurally broken / non-markdown file yields exactly one
    whole-file :class:`Violation` with ``kind = ViolationKind.UNPARSEABLE``
    (LANGSEC — the unparseable signal is distinct from a field-level
    ``schema_violation``, never a fabricated field error). When the file
    is parseable, all five checks run and their violations are
    concatenated, so a near-conforming file gets a complete diagnosis in
    one pass.
    """
    try:
        document = parse_document(path, STUBS_V2_SCHEMA.artefact_name)
    except UnparseableFileError as exc:
        return (
            Violation(
                kind=ViolationKind.UNPARSEABLE,
                code="STUBS-V2-UNPARSEABLE",
                file_path=str(path),
                message=f"stubs file is unparseable: {exc}",
            ),
        )

    violations: list[Violation] = []
    violations.extend(check_section_presence_and_order(STUBS_V2_SCHEMA, document))
    violations.extend(check_table_column_sets(STUBS_V2_SCHEMA, document))
    violations.extend(check_prose_slot_frames(STUBS_V2_SCHEMA, document))
    violations.extend(check_conditional_sections(STUBS_V2_SCHEMA, document))
    violations.extend(_check_row_arity(document))
    violations.extend(_check_path_prefixes(document))
    return tuple(violations)


def _check_row_arity(document: ParsedDocument) -> tuple[Violation, ...]:
    """Emit a ``schema_violation`` for every Active Stubs row whose cell
    count does not equal the canonical column count.

    The scaffolding's :func:`check_table_column_sets` validates the
    *header* arity but not data-row arity; a truncated or over-long row
    therefore slips past it. Without this check `validate_file` would
    return clean on a file `load_stubs_v2` raises on — a parser/validator
    divergence McConnell would flag (fail loud at every boundary).

    Skip on an absent section / table / deviant header (those are the
    presence-and-column-set checkers' findings, not this one's)."""
    heading = STUBS_V2_SCHEMA.sections[0].heading
    section = next((s for s in document.sections if s.heading == heading), None)
    if section is None or section.table is None:
        return ()
    if section.table.headers != ACTIVE_STUBS_COLUMNS:
        return ()
    expected_arity = len(ACTIVE_STUBS_COLUMNS)
    violations: list[Violation] = []
    for row_number, row in enumerate(section.table.rows, start=1):
        if len(row) != expected_arity:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code=_CODE_ROW_ARITY,
                    file_path=document.file_path,
                    location=heading,
                    message=(
                        f"section '{heading}' row {row_number} in "
                        f"{document.file_path} has {len(row)} cell(s); "
                        f"expected {expected_arity}"
                    ),
                )
            )
    return tuple(violations)


def _check_path_prefixes(document: ParsedDocument) -> tuple[Violation, ...]:
    """Emit a ``schema_violation`` for every Active Stubs ``Path`` cell
    whose value does not begin with one of :data:`PATH_PREFIXES`
    (honesty-triad ADR-104 namespace rule).

    Two defensive guards stand down without emitting (their findings are
    owned by other checkers):

    - A section or table absent / a deviant header (no ``Path`` column)
      is the presence-and-order / column-set checkers' finding.
    - A row whose cell count is below the ``Path`` column index is the
      :func:`_check_row_arity` checker's finding (which runs before
      this check in :func:`validate_file`); double-emitting on the same
      malformed row would be noise. The ``continue`` below is the
      "already flagged; do not pile on" branch."""
    heading = STUBS_V2_SCHEMA.sections[0].heading
    section = next((s for s in document.sections if s.heading == heading), None)
    if section is None or section.table is None:
        return ()
    headers = section.table.headers
    if _PATH_COLUMN not in headers:
        return ()
    path_index = headers.index(_PATH_COLUMN)

    violations: list[Violation] = []
    for row_number, row in enumerate(section.table.rows, start=1):
        if path_index >= len(row):
            continue
        cell = row[path_index]
        if not any(cell.startswith(prefix) for prefix in PATH_PREFIXES):
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code=_CODE_PATH_PREFIX,
                    file_path=document.file_path,
                    location=heading,
                    message=(
                        f"section '{heading}' row {row_number} in "
                        f"{document.file_path} has Path value {cell!r} "
                        f"outside the namespace path prefix rule "
                        f"{list(PATH_PREFIXES)}"
                    ),
                )
            )
    return tuple(violations)
