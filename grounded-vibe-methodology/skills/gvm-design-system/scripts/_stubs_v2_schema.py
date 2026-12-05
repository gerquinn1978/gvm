"""STUBS.md schema (R2-PAT-7 representative probe — P39-C01a).

The declarative :class:`Schema` value the four-artefact `_stubs_v2_*` set
shares (R2-PAT-4). The probe demonstrates that a new GVM file type adopts
the full-machine-readability pattern by authoring this `Schema` plus its
four `_<type>_*` modules — without touching `_format_scaffold.py`.

The artefact name is ``"stubs"`` — already declared in
``_schema.CURRENT_SCHEMA_VERSIONS["stubs"] = 1`` (cross-cutting ADR-004).

The schema declares **one** mandatory tabular section, ``Active Stubs``,
with the canonical five-column header set. The optional Round-1
``Requirement`` column is deliberately not modelled — extending
:class:`_format_scaffold.ColumnSet` to support optional columns is a
separate scaffolding feature, not a file-type adoption deliverable.
"""

from __future__ import annotations

from _format_scaffold import ColumnSet, Schema, Section, SectionKind

#: The Active Stubs table's mandatory column headers, in canonical order.
#: Matches `_stubs_parser.REQUIRED_COLUMNS` for the Round-1 shape; the
#: optional ``Requirement`` column is *not* in the v2 probe schema.
ACTIVE_STUBS_COLUMNS: tuple[str, ...] = (
    "Path",
    "Reason",
    "Real-provider Plan",
    "Owner",
    "Expiry",
)


STUBS_V2_SCHEMA: Schema = Schema(
    artefact_name="stubs",
    sections=(
        Section(
            heading="Active Stubs",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=ACTIVE_STUBS_COLUMNS),
        ),
    ),
)
