"""Shared full-machine-readability scaffolding — foundation (P37-C01).

This is the architectural keystone of Round 2 (Deliverable D-10). It provides
the cross-file-type machinery exactly once (Hunt & Thomas — DRY) so any GVM
structured file type adopts the full-machine-readability pattern by authoring a
declarative :class:`Schema` value plus its four ``_<type>_*`` modules — never by
editing this module (R2-PAT-7; open for extension, closed for modification —
ADR-102).

P37-C01 (this chunk) delivers the foundation:

* the declarative descriptor vocabulary — :class:`Schema`, :class:`Section`,
  :class:`ColumnSet`, :class:`ProseSlot`;
* the shared structured-violation type :class:`Violation` with its closed
  two-value :class:`ViolationKind` (ADR-004);
* :class:`ParsedDocument` — the generic parsed representation the generic
  checkers and each file type's parser consume;
* :class:`UnparseableFileError` and :func:`parse_document` — the unparseable
  gate: full recognition before processing (LANGSEC), a precisely-typed model
  or an exception, never a partial document (King — parse, don't validate);
* :func:`check_section_presence_and_order` — the section presence-and-order
  generic checker.

P38-C01 completes the module — it adds the remaining three generic checkers
(:func:`check_table_column_sets`, :func:`check_prose_slot_frames`,
:func:`check_conditional_sections` — R2-PAT-3) and the
:func:`archive_and_start_fresh` verify-and-refuse helper (ADR-106). After
P38-C01 the module is frozen for the rest of Phase 38: every file type builds
on it but never edits it (R2-PAT-7, open/closed — ADR-102).

This module builds on :mod:`_schema` (frontmatter / ``schema_version``
handling — ADR-103); it does not replace it.
"""

from __future__ import annotations

import enum
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from _schema import (
    MissingFrontmatterError,
    MissingSchemaVersionError,
    load_with_schema,
)

__all__ = [
    "SectionKind",
    "ViolationKind",
    "ColumnSet",
    "ProseSlot",
    "Section",
    "Schema",
    "Violation",
    "ParsedTable",
    "ParsedSection",
    "ParsedDocument",
    "UnparseableFileError",
    "parse_document",
    "check_section_presence_and_order",
    "check_table_column_sets",
    "check_prose_slot_frames",
    "check_conditional_sections",
    "archive_and_start_fresh",
]

# Generic, file-type-agnostic violation codes emitted by the generic checkers.
# A generic checker cannot know a file type's requirement IDs (e.g. R2-CAL-2);
# it emits a stable structural code and the message names the specifics.
_CODE_SECTION_MISSING = "SECTION-MISSING"
_CODE_SECTION_ORDER = "SECTION-ORDER"
_CODE_TABLE_MISSING = "TABLE-MISSING"
_CODE_COLUMN_SET = "COLUMN-SET"
_CODE_PROSE_SLOT_FRAME = "PROSE-SLOT-FRAME"
_CODE_CONDITIONAL_MALFORMED = "CONDITIONAL-MALFORMED"


# --------------------------------------------------------------------------
# Enums — both str-based so a misspelled member is a call-site type error
# --------------------------------------------------------------------------


class SectionKind(str, enum.Enum):
    """The three section kinds a :class:`Schema` can describe (§4.1)."""

    TABULAR = "tabular"
    PROSE_SLOT = "prose_slot"
    CONDITIONAL = "conditional"


class ViolationKind(str, enum.Enum):
    """Closed at two universal values (ADR-004).

    A file type needing a non-blocking advisory signal carries it as a
    separate, file-type-owned advisory type — it never widens this enum, so a
    consumer's branch on ``kind`` stays exhaustive.
    """

    UNPARSEABLE = "unparseable"
    SCHEMA_VIOLATION = "schema_violation"


# --------------------------------------------------------------------------
# Declarative descriptor vocabulary — a file type's Schema is built from these
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ColumnSet:
    """A tabular section's canonical column set — ordered, mandatory headers."""

    headers: tuple[str, ...]


@dataclass(frozen=True)
class ProseSlot:
    """A prose-slot section's internal frame.

    Carries no ``heading`` / ``position`` — those belong to the owning
    :class:`Section`. ``required_sub_labels``, when set, names the mandatory
    ``### <label>`` sub-blocks the prose-slot frame checker (P38-C01) verifies.
    """

    required_sub_labels: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Section:
    """One modelled section of a file type."""

    heading: str
    position: int
    kind: SectionKind
    columns: ColumnSet | None = None
    prose_slot: ProseSlot | None = None
    condition: str | None = None


@dataclass(frozen=True)
class Schema:
    """One file type's single, complete declarative definition (R2-PAT-4)."""

    artefact_name: str
    sections: tuple[Section, ...]


# --------------------------------------------------------------------------
# The shared structured-violation type (ADR-004)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """One structured violation emitted by a generic checker or the gate.

    ``location`` is optional (ADR-004) — empty for a whole-file ``unparseable``
    violation. It carries a ``""`` default and is positioned last because a
    dataclass field with a default must follow the required fields; the ADR-004
    table lists a field *set*, not a constructor order — callers use keyword
    arguments.
    """

    kind: ViolationKind
    code: str
    file_path: str
    message: str
    location: str = ""


# --------------------------------------------------------------------------
# The generic parsed representation
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ParsedTable:
    """A markdown table parsed from a section body."""

    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class ParsedSection:
    """One generic ``## ``-level section of a parsed document."""

    heading: str
    position: int
    body: str
    table: ParsedTable | None


@dataclass(frozen=True)
class ParsedDocument:
    """The generic parsed representation the scaffolding produces from a file.

    It is *not* a file-type typed model — the generic checkers and each file
    type's parser both consume it; a file type's typed model (``Calibration``,
    ``RosterFile``) is what that file type's parser produces.
    """

    file_path: str
    schema_version: int
    frontmatter: dict[str, Any]
    sections: tuple[ParsedSection, ...]


# --------------------------------------------------------------------------
# The unparseable gate
# --------------------------------------------------------------------------


class VerifyFailedError(Exception):
    """Raised by :func:`archive_and_start_fresh` when the injected ``verify``
    callable reports any violations on the freshly-written file (ADR-106
    verify-and-refuse, structural enforcement).

    The original file has already been archived by the time this is raised —
    the "rename, never delete" property holds, the original is recoverable
    under :attr:`archive_path`. The fresh write is left in place on disk so
    the practitioner can inspect what went wrong; the next start-fresh call
    will overwrite it.
    """

    def __init__(
        self,
        archive_path: Path,
        fresh_path: Path,
        violations: "tuple[Violation, ...]",
    ) -> None:
        self.archive_path = archive_path
        self.fresh_path = fresh_path
        self.violations = violations
        super().__init__(
            f"verify-and-refuse: fresh write at {fresh_path} reports "
            f"{len(violations)} violation(s); original preserved at {archive_path}"
        )


class UnparseableFileError(Exception):
    """A file is structurally broken or not markdown — parsing failed outright.

    :func:`parse_document` raises this rather than returning a partial
    document. The validator catches it and converts it to one whole-file
    :class:`Violation` with ``kind = ViolationKind.UNPARSEABLE`` — that catch is
    the single place this exception becomes a violation.
    """


# Level-2 heading only. `### ` (level-3) does not match: after the two `#`
# the `[ \t]` class fails on a third `#`, so a sub-block heading stays in body.
_HEADING_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$")
# Level-3 heading — the canonical labelled-sub-block form `### <label>` (§4.1).
# `####` does not match: after the three `#` the `[ \t]` class fails on a
# fourth `#`. The prose-slot frame checker scans section bodies with this.
_SUBHEADING_RE = re.compile(r"^###[ \t]+(.+?)[ \t]*$")
# A separator cell: optional leading/trailing alignment colon around dashes.
_SEPARATOR_CELL_RE = re.compile(r"^:?-+:?$")


def parse_document(path: str | os.PathLike[str], artefact_name: str) -> ParsedDocument:
    """Recognise *path* fully and produce a :class:`ParsedDocument`.

    Frontmatter and ``schema_version`` come from :func:`_schema.load_with_schema`
    (ADR-103); the body is split into generic ``## ``-level sections and the
    first markdown table per section is parsed.

    Raises :class:`UnparseableFileError` when the file is structurally broken
    or not markdown — no ``---`` frontmatter, a missing ``schema_version``, an
    unreadable / non-UTF-8 / absent file. It never returns a partial document
    and never returns ``None`` (King — parse, don't validate).

    A *parseable* markdown file that is merely non-conforming (e.g. mandatory
    sections absent) is **not** unparseable — its non-conformance surfaces as
    :class:`Violation`s from the generic checkers, not from this gate.

    Two :mod:`_schema` errors are **deliberately propagated unwrapped**, not
    converted to :class:`UnparseableFileError`:

    * :class:`_schema.SchemaTooNewError` — the file is structurally sound
      markdown from a *newer* schema version. It is emphatically not
      "unparseable": masking it as ``unparseable`` would route a newer-version
      file into the ADR-106 verify-and-refuse archive-and-start-fresh path and
      destroy it. The correct response is "bump the helper and ship a
      migration", so the distinct error must reach the caller.
    * :class:`_schema.UnknownArtefactError` — the caller passed an
      *artefact_name* not in ``_schema.CURRENT_SCHEMA_VERSIONS``. That is a
      programming error at the call site, not a property of the file; it
      propagates loudly so the bug is fixed, never silently swallowed.
    """
    try:
        loaded = load_with_schema(path, artefact_name)
    except (MissingFrontmatterError, MissingSchemaVersionError) as exc:
        raise UnparseableFileError(
            f"{path}: file is not conforming markdown — {exc}"
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise UnparseableFileError(
            f"{path}: file could not be read as UTF-8 text — {exc}"
        ) from exc

    sections = _split_sections(loaded.body)
    return ParsedDocument(
        file_path=str(path),
        schema_version=loaded.schema_version,
        frontmatter=loaded.frontmatter,
        sections=sections,
    )


def _split_sections(body: str) -> tuple[ParsedSection, ...]:
    """Split a document body into generic ``## ``-level sections.

    Text before the first ``## `` heading is preamble and is discarded — a
    generic section must have a heading.
    """
    sections: list[ParsedSection] = []
    current_heading: str | None = None
    current_lines: list[str] = []

    def _flush() -> None:
        if current_heading is None:
            return
        body_text = "\n".join(current_lines)
        sections.append(
            ParsedSection(
                heading=current_heading,
                position=len(sections),
                body=body_text,
                table=_parse_table(current_lines),
            )
        )

    for line in body.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            _flush()
            current_heading = match.group(1).strip()
            current_lines = []
        elif current_heading is not None:
            current_lines.append(line)
    _flush()
    return tuple(sections)


def _parse_table(lines: list[str]) -> ParsedTable | None:
    """Parse the first markdown table found in *lines*, or return ``None``.

    A table is a header row, a separator row (dashes with optional alignment
    colons), then zero or more data rows — every row a ``|``-delimited line.
    """
    for i in range(len(lines) - 1):
        header_line = lines[i].strip()
        if not header_line.startswith("|"):
            continue
        if not _is_separator_row(lines[i + 1]):
            continue
        headers = _split_row(header_line)
        rows: list[tuple[str, ...]] = []
        for data_line in lines[i + 2 :]:
            stripped = data_line.strip()
            if not stripped.startswith("|"):
                break
            rows.append(_split_row(stripped))
        return ParsedTable(headers=headers, rows=tuple(rows))
    return None


def _split_row(line: str) -> tuple[str, ...]:
    """Split a ``|``-delimited markdown row into trimmed cells.

    The leading and trailing pipes produce empty boundary cells, which are
    dropped; interior cells keep their (trimmed) content.
    """
    cells = [cell.strip() for cell in line.split("|")]
    if cells and cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return tuple(cells)


def _is_separator_row(line: str) -> bool:
    """True iff *line* is a markdown table separator row."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return False
    cells = _split_row(stripped)
    return bool(cells) and all(_SEPARATOR_CELL_RE.match(cell) for cell in cells)


# --------------------------------------------------------------------------
# The section presence-and-order generic checker (R2-PAT-3)
# --------------------------------------------------------------------------


def check_section_presence_and_order(
    schema: Schema, document: ParsedDocument
) -> tuple[Violation, ...]:
    """Check every mandatory :class:`Section` is present, in canonical order.

    A ``tabular`` or ``prose_slot`` section that is absent emits a
    ``schema_violation``. A ``conditional`` section absent is never a violation
    (the conditional-section well-formedness checker is P38-C01); a
    ``conditional`` section *present* participates in the order check.

    A section present but earlier in the document than a section that
    canonically precedes it emits an order ``schema_violation`` naming both.

    Returns an empty tuple when the document is clean. The checker is fully
    generic — every per-file-type detail comes from the *schema* argument; no
    file-type name, heading, or column literal appears in this module.
    """
    violations: list[Violation] = []

    # First occurrence wins, so a duplicated heading does not shadow ordering.
    first_index: dict[str, int] = {}
    for index, parsed in enumerate(document.sections):
        first_index.setdefault(parsed.heading, index)

    last_index = -1
    # The heading of the most recent *present* section in canonical order — the
    # offender's canonical predecessor for an order-violation message. Updated
    # only when a section is actually in the document: a message must never
    # cite an absent section as the predecessor (it would read "C appears
    # before B" when B is not in the file at all).
    canonical_predecessor: str | None = None

    for section in sorted(schema.sections, key=lambda s: s.position):
        index = first_index.get(section.heading)
        if index is None:
            if section.kind is not SectionKind.CONDITIONAL:
                # absence of a conditional section is clean; a mandatory one is not
                violations.append(
                    Violation(
                        kind=ViolationKind.SCHEMA_VIOLATION,
                        code=_CODE_SECTION_MISSING,
                        file_path=document.file_path,
                        location=section.heading,
                        message=(
                            f"mandatory section '{section.heading}' is missing "
                            f"from {document.file_path}"
                        ),
                    )
                )
            continue

        if index < last_index and canonical_predecessor is not None:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code=_CODE_SECTION_ORDER,
                    file_path=document.file_path,
                    location=section.heading,
                    message=(
                        f"section '{section.heading}' is out of canonical "
                        f"order in {document.file_path} — it appears earlier "
                        f"in the document than '{canonical_predecessor}', "
                        f"which canonically precedes it"
                    ),
                )
            )
        if index > last_index:
            last_index = index
        # `index == last_index` is unreachable for current schemas (no two
        # canonical sections share a heading; first_index.setdefault collapses
        # duplicates of one heading to its first occurrence). The strict `>`
        # is therefore deliberate, not a typo: in the hypothetical future
        # where the schema authors two distinct sections at the same position,
        # equality is "same canonical rank — neither ahead nor behind" and
        # should not trigger an order violation.
        canonical_predecessor = section.heading

    return tuple(violations)


def _sections_by_heading(document: ParsedDocument) -> dict[str, ParsedSection]:
    """Map each section heading to its *first* occurrence in *document*.

    First occurrence wins — consistent with
    :func:`check_section_presence_and_order`, so a duplicated ``## `` heading
    never shadows the section a generic checker looks up.
    """
    by_heading: dict[str, ParsedSection] = {}
    for section in document.sections:
        by_heading.setdefault(section.heading, section)
    return by_heading


# --------------------------------------------------------------------------
# The table column-set generic checker (R2-PAT-3)
# --------------------------------------------------------------------------


def check_table_column_sets(
    schema: Schema, document: ParsedDocument
) -> tuple[Violation, ...]:
    """Check every ``tabular`` section's table header matches its ``ColumnSet``.

    For each :class:`Section` of kind ``tabular``:

    * a section whose ``columns`` is ``None`` is skipped — without a
      :class:`ColumnSet` there is nothing to check (the P37-C02 walking-skeleton
      calibration schema leaves Score History ``columns=None`` until P38-C03);
    * a section absent from *document* is skipped — its absence is
      :func:`check_section_presence_and_order`'s finding, not this checker's;
    * a section present but carrying no markdown table emits one
      ``schema_violation`` (a broken frame);
    * otherwise the parsed table header is compared to the ``ColumnSet`` headers
      positionally — one ``schema_violation`` per position that deviates
      (a wrong, missing, or extra column).

    Returns an empty tuple when every tabular section conforms. Fully generic —
    every per-file-type detail comes from *schema*.
    """
    violations: list[Violation] = []
    by_heading = _sections_by_heading(document)

    for section in sorted(schema.sections, key=lambda s: s.position):
        if section.kind is not SectionKind.TABULAR or section.columns is None:
            continue
        parsed = by_heading.get(section.heading)
        if parsed is None:
            continue
        if parsed.table is None:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code=_CODE_TABLE_MISSING,
                    file_path=document.file_path,
                    location=section.heading,
                    message=(
                        f"tabular section '{section.heading}' in "
                        f"{document.file_path} has no markdown table"
                    ),
                )
            )
            continue

        expected = section.columns.headers
        actual = parsed.table.headers
        for position in range(max(len(expected), len(actual))):
            want = expected[position] if position < len(expected) else None
            have = actual[position] if position < len(actual) else None
            if want != have:
                violations.append(
                    Violation(
                        kind=ViolationKind.SCHEMA_VIOLATION,
                        code=_CODE_COLUMN_SET,
                        file_path=document.file_path,
                        location=section.heading,
                        message=(
                            f"tabular section '{section.heading}' in "
                            f"{document.file_path} has a deviant column at "
                            f"position {position}: expected {want!r}, "
                            f"found {have!r}"
                        ),
                    )
                )

    return tuple(violations)


# --------------------------------------------------------------------------
# The prose-slot frame generic checker (R2-PAT-3)
# --------------------------------------------------------------------------


def check_prose_slot_frames(
    schema: Schema, document: ParsedDocument
) -> tuple[Violation, ...]:
    """Check every ``prose_slot`` section carries its required labelled blocks.

    For each :class:`Section` of kind ``prose_slot`` whose :class:`ProseSlot`
    declares ``required_sub_labels``, every label must have a matching
    ``### <label>`` level-3 heading in the section body (the one canonical
    labelled-sub-block markdown form, §4.1). One ``schema_violation`` per label
    with no matching heading.

    A section whose ``prose_slot`` is ``None`` or whose ``required_sub_labels``
    is ``None`` is skipped — it declares no required frame. A section absent
    from *document* is skipped (the presence-and-order checker's finding). The
    prose *beneath* each heading is unconstrained free text — never inspected
    (§6: the body itself is unchecked).
    """
    violations: list[Violation] = []
    by_heading = _sections_by_heading(document)

    for section in sorted(schema.sections, key=lambda s: s.position):
        if section.kind is not SectionKind.PROSE_SLOT:
            continue
        if section.prose_slot is None or section.prose_slot.required_sub_labels is None:
            continue
        parsed = by_heading.get(section.heading)
        if parsed is None:
            continue

        present_labels = {
            match.group(1).strip()
            for line in parsed.body.splitlines()
            if (match := _SUBHEADING_RE.match(line))
        }
        for label in section.prose_slot.required_sub_labels:
            if label not in present_labels:
                violations.append(
                    Violation(
                        kind=ViolationKind.SCHEMA_VIOLATION,
                        code=_CODE_PROSE_SLOT_FRAME,
                        file_path=document.file_path,
                        location=section.heading,
                        message=(
                            f"prose-slot section '{section.heading}' in "
                            f"{document.file_path} is missing the required "
                            f"labelled sub-block '### {label}'"
                        ),
                    )
                )

    return tuple(violations)


# --------------------------------------------------------------------------
# The conditional-section generic checker (R2-PAT-3)
# --------------------------------------------------------------------------


def check_conditional_sections(
    schema: Schema, document: ParsedDocument
) -> tuple[Violation, ...]:
    """Check every *present* ``conditional`` section is well-formed.

    A ``conditional`` section absent from *document* is never a violation (§6:
    absence is clean — a conditional section appears only when its condition
    holds). A ``conditional`` section *present* must be well-formed: it must
    carry content. A present conditional section with an empty / whitespace-only
    body emits one ``schema_violation``.

    "Well-formed" is checked at the structural level the scaffolding can reach:
    the scaffolding has no per-conditional descriptor (a ``conditional``
    :class:`Section` carries only a human-readable ``condition`` string, which
    §4.1 states the checker does *not* evaluate), so an empty body is the one
    malformation it can detect. A present conditional section that carries
    content passes — its internal structure, if any, is the owning file type's
    concern, not the generic checker's.
    """
    violations: list[Violation] = []
    by_heading = _sections_by_heading(document)

    for section in sorted(schema.sections, key=lambda s: s.position):
        if section.kind is not SectionKind.CONDITIONAL:
            continue
        parsed = by_heading.get(section.heading)
        if parsed is None:
            continue  # absence of a conditional section is always clean (§6)
        if not parsed.body.strip():
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code=_CODE_CONDITIONAL_MALFORMED,
                    file_path=document.file_path,
                    location=section.heading,
                    message=(
                        f"conditional section '{section.heading}' is present "
                        f"in {document.file_path} but malformed — its body is "
                        f"empty"
                    ),
                )
            )

    return tuple(violations)


# --------------------------------------------------------------------------
# The verify-and-refuse archive-and-start-fresh helper (ADR-106)
# --------------------------------------------------------------------------


def _non_colliding_archive_path(original: Path, stamp: str) -> Path:
    """Return an archive path for *original* that does not yet exist on disk.

    The base name is ``<original name>.<stamp>.bak``; if that is taken (a second
    archive within the same timestamp second), a counter is inserted —
    ``<original name>.<stamp>.<n>.bak`` — until a free name is found. *stamp* is
    a parameter so the collision branch is deterministically testable;
    :func:`archive_and_start_fresh` supplies a timestamp.
    """
    candidate = original.with_name(f"{original.name}.{stamp}.bak")
    counter = 1
    while candidate.exists():
        candidate = original.with_name(f"{original.name}.{stamp}.{counter}.bak")
        counter += 1
    return candidate


def archive_and_start_fresh(
    path: str | os.PathLike[str],
    write_fresh: Callable[[str | os.PathLike[str]], None],
    *,
    verify: Callable[[str | os.PathLike[str]], "tuple[Violation, ...]"] | None = None,
) -> Path:
    """Archive the file at *path*, then write a fresh one in its place (ADR-106).

    This is the verify-and-refuse "archive-and-start-fresh" recovery path — the
    escape hatch for a file too broken to repair by hand. It is file-type-
    agnostic: the scaffolding must not import file-type modules (open/closed —
    ADR-102), so the "write a fresh minimal file" step is the injected
    *write_fresh* callable, supplied by the file type's tooling at the call
    site. The helper is invoked only on the practitioner's explicit choice of
    this path — tooling never auto-starts-fresh.

    The existing file is renamed to a non-colliding archive name via
    :func:`os.replace` (atomic) **first**; only then is *write_fresh* invoked
    with the original path to populate a fresh schema-conforming file. If a
    *verify* callable is supplied (the structural enforcement of the
    "verify-and-refuse" name), it is called with the fresh path; any returned
    violations raise :class:`VerifyFailedError` and the archive path is held on
    the exception so the caller can recover.

    The archive path is returned.

    **Error contract (ADR-106).** If *write_fresh* raises, the helper does
    **not** roll back the rename and does **not** swallow the exception — it
    propagates. This is safe by the "rename, never delete" property: the
    original content is intact under the archive name and fully recoverable, so
    the practitioner sees the error and retries or restores. The helper
    guarantees only that the original is never lost — not that a fresh file
    exists after a failed write. The same property holds if *verify* reports
    violations: the original is preserved at :attr:`VerifyFailedError.archive_path`.

    The default *verify=None* is the no-op recovery path — appropriate when an
    empty/minimal fresh file is an acceptable end-state (e.g. an empty roster
    root). Callers whose fresh-write is expected to produce a schema-conforming
    file should pass their format's ``validate_file`` to engage the structural
    check.

    *path* must name an existing file (the helper is invoked only after the
    validator has refused that file). If it does not, :func:`os.replace` raises
    :class:`FileNotFoundError`, which propagates — the absence is a call-site
    error, not something this helper masks.
    """
    original = Path(path)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    # `os.replace` would clobber an existing destination, so the archive name is
    # checked free first. The window between the check and the rename is benign:
    # a same-second collision is rare, and the timestamp+counter scheme is the
    # approach ADR-106 / §6 prescribe; "rename, never delete" still holds.
    archive = _non_colliding_archive_path(original, stamp)
    os.replace(original, archive)
    write_fresh(original)
    if verify is not None:
        violations = verify(original)
        if violations:
            raise VerifyFailedError(archive, original, violations)
    return archive
