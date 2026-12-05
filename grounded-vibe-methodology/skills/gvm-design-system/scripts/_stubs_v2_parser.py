"""STUBS.md parser (R2-PAT-7 representative probe — P39-C01a).

Reads a conforming STUBS-v2 file into a typed :class:`StubsV2File` model
(ADR-104 pattern flow: schema → parse_document → typed model). The parser
mirrors :func:`_calibration_parser.load_calibration`'s shape — a single-file
consumer that raises a typed exception on structural failure rather than
returning a tagged-union result (the P39-C02 typed-failure equivalence rule
leaves the choice to the file type; the probe uses raise for single-file
clarity).

Two distinct error types:

- :class:`_format_scaffold.UnparseableFileError` (re-raised, never caught) —
  structural failures the scaffolding's :func:`parse_document` reports
  (missing frontmatter, unreadable bytes).
- :class:`StubsV2ParseError` — row-level cell parse failures (a non-ISO
  ``Expiry`` value); the file structurally parses but a typed cell does
  not.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass

from _format_scaffold import parse_document
from _stubs_v2_schema import ACTIVE_STUBS_COLUMNS, STUBS_V2_SCHEMA


class StubsV2ParseError(Exception):
    """Row-level cell parse failure (e.g. a non-ISO ``Expiry`` value).

    Distinct from :class:`_format_scaffold.UnparseableFileError` — the file
    structurally parsed as markdown with valid frontmatter and the Active
    Stubs section, but one of the typed cells could not be converted. The
    validator catches neither; callers that need a typed model handle
    both. Schema-level deviations (missing section, wrong header set) are
    reported as :class:`_format_scaffold.Violation`s by the validator, not
    raised as exceptions (King — parse, don't validate; structural-failure
    and field-deviance are different signals).
    """


@dataclass(frozen=True)
class StubV2Entry:
    """One row of the Active Stubs table."""

    path: str
    reason: str
    real_provider_plan: str
    owner: str
    expiry: dt.date


@dataclass(frozen=True)
class StubsV2File:
    """A successfully parsed schema-1 STUBS-v2 file (R2-PAT-2 typed model)."""

    schema_version: int
    entries: tuple[StubV2Entry, ...]


def load_stubs_v2(path: str | os.PathLike[str]) -> StubsV2File:
    """Recognise *path* fully and produce a :class:`StubsV2File`.

    Raises :class:`_format_scaffold.UnparseableFileError` for a structurally
    broken / non-markdown / no-frontmatter file (the scaffolding's gate,
    propagated). Raises :class:`StubsV2ParseError` for a structurally
    parseable file whose Active Stubs table contains a row with an
    unparseable typed cell (e.g. a non-ISO ``Expiry``). A file that
    structurally parses but is *schema-non-conforming* (missing section,
    deviant headers) is **not** an exception — its non-conformance is
    reported as :class:`Violation`s by :func:`_stubs_v2_validator.validate_file`.
    """
    document = parse_document(path, STUBS_V2_SCHEMA.artefact_name)

    # Find the Active Stubs section; absence is a schema_violation, not an
    # exception (parse, don't validate — the validator owns that finding).
    section = next(
        (
            s
            for s in document.sections
            if s.heading == STUBS_V2_SCHEMA.sections[0].heading
        ),
        None,
    )
    if section is None or section.table is None:
        return StubsV2File(schema_version=document.schema_version, entries=())

    # If the header is deviant, also stand down (the validator emits
    # COLUMN-SET on the deviance; building entries from a wrong header set
    # would manufacture row-content errors that mask the real defect).
    if section.table.headers != ACTIVE_STUBS_COLUMNS:
        return StubsV2File(schema_version=document.schema_version, entries=())

    entries: list[StubV2Entry] = []
    for row_number, row in enumerate(section.table.rows, start=1):
        if len(row) != len(ACTIVE_STUBS_COLUMNS):
            # Truncated / over-long row — the column-set checker also flags
            # the header arity, but a runaway row at parse time is a
            # row-level failure the parser must signal loudly.
            raise StubsV2ParseError(
                f"Active Stubs row {row_number} in {path} has "
                f"{len(row)} cell(s); expected {len(ACTIVE_STUBS_COLUMNS)}"
            )
        path_cell, reason, plan, owner, expiry_cell = row
        try:
            expiry = dt.date.fromisoformat(expiry_cell)
        except ValueError as exc:
            raise StubsV2ParseError(
                f"Active Stubs row {row_number} in {path} has unparseable "
                f"Expiry value {expiry_cell!r}: {exc}"
            ) from exc
        entries.append(
            StubV2Entry(
                path=path_cell,
                reason=reason,
                real_provider_plan=plan,
                owner=owner,
                expiry=expiry,
            )
        )

    return StubsV2File(
        schema_version=document.schema_version,
        entries=tuple(entries),
    )
