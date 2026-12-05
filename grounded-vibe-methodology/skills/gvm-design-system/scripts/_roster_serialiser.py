"""Serialiser for the GVM expert-roster format — the fourth roster artefact.

`serialise` renders a :class:`~_roster_schema.RosterFile` typed model to
canonical roster markdown; `write_roster` writes it atomically. Together they
are the round-trip inverse of `_roster_parser.parse` (roster-format ADR-302,
R2-PAT-8 / R2-RST-4): `parse(serialise(M))` reproduces a model equal to a
canonical *M*, modulo the source-position incidentals (`RosterFile.path`,
`ExpertEntry.heading_line`) that pattern-and-scaffolding ADR-105 excludes from
the canonical shape.

The serialiser emits exactly one canonical shape and **refuses** — with
:class:`SerialiseError` — any model value the parser could not read back: a
`"` in a quoted scalar or list item (ADR-102 has no escape), a `,` in a list
item (the parser splits the inline list on `,`), a `|` or line-boundary
character in a score-table cell or column header, a line-boundary character in
a `## ` display heading, a `role_text` line the parser would re-read
structurally (a `#`/`##`/`###` heading, a `|`-led table row, or a ``` fence),
leading or trailing whitespace on a value the parser strips at an edge (a
score-table cell, a `## ` heading, the role body, the file preamble, the
source-work prose), and a non-empty `malformed_lines` tuple — a malformed
line has no canonical form, so a model carrying one is not canonical and
cannot round-trip.
Refusing is the LANGSEC stance — a non-serialisable model is rejected, never
silently corrupted into an unparseable file (mirrors `_calibration_serialiser`,
`_stubs_parser`).

The file-preamble and source-work prose slots (roster-format ADR-305, P38-C10)
are rendered verbatim — the preamble between the frontmatter and the first
entry, the source-work prose between an entry's `roster-entry` block and its
first score table. Each is refused if it carries a line the parser would
re-read structurally (a `## ` entry heading; for the source-work slot a
`### Role` heading or a `|`-led table header) or a `` ``` `` fence, or a
non-newline line-boundary character — all would break the round trip.

The typed model and every field/column-set constant are owned by
`_roster_schema` — this module restates none of them (DRY — Hunt & Thomas;
BC-1). Python 3 standard library only (cross-cutting ADR-001).

Public surface: :func:`serialise`, :func:`write_roster`,
:class:`SerialiseError`.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from _roster_schema import (
    ENTRY_CONDITIONAL_FIELD,
    ENTRY_REQUIRED_FIELDS,
    ExpertEntry,
    FileMetadata,
    RosterFile,
    ScoreTable,
)


class SerialiseError(Exception):
    """Raised by :func:`serialise` when a model value cannot be rendered to
    canonical roster markdown the parser would read back unchanged.

    Emitting such a value would break the round-trip contract (R2-PAT-8 /
    R2-RST-4); the serialiser refuses rather than write a file the parser
    cannot recover the model from."""


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def serialise(roster_file: RosterFile) -> str:
    """Render *roster_file* to canonical roster markdown.

    Round-trip-stable with `_roster_parser.parse`. Raises
    :class:`SerialiseError` if any value cannot be represented (see the module
    docstring). An empty roster (no frontmatter, no entries) renders to the
    empty string.
    """
    blocks: list[list[str]] = []
    if roster_file.metadata.present:
        blocks.append(_frontmatter_lines(roster_file.metadata))
    # The file preamble (the `# <title>` H1 + any pre-`##` prose) is its own
    # block between the frontmatter and the first entry — the round-trip
    # inverse of `_roster_parser._parse_preamble` (roster-format ADR-305).
    if roster_file.preamble:
        blocks.append(
            _check_prose_slot(
                roster_file.preamble, "file preamble", source_work=False
            ).splitlines()
        )
    for entry in roster_file.entries:
        blocks.append(_entry_lines(entry))

    if not blocks:
        return ""
    # Blocks are separated by exactly one blank line; the file ends with a
    # single trailing newline (matching `_calibration_serialiser` and the
    # canonical roster shape).
    return "\n\n".join("\n".join(block) for block in blocks) + "\n"


def write_roster(path: str | os.PathLike[str], roster_file: RosterFile) -> None:
    """Atomically write *roster_file* to *path* (write-temp-then-replace).

    The temp file is created in the destination's own directory so the final
    :meth:`Path.replace` is an atomic same-filesystem rename — a crashed write
    never leaves a half-written roster file (McConnell). Roster files carry no
    `schema_version`, so — unlike `_calibration_serialiser.write_calibration`
    — there is no downgrade guard.
    """
    p = Path(path)
    text = serialise(roster_file)
    parent = p.parent if p.parent != Path("") else Path(".")
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        delete=False,
        dir=parent,
        prefix=p.name + ".",
        suffix=".tmp",
    ) as tmp:
        tmp.write(text)
        tmp_path = Path(tmp.name)
    tmp_path.replace(p)


# --------------------------------------------------------------------------
# Internals — value guards (LANGSEC: refuse what the parser cannot read back)
# --------------------------------------------------------------------------

# Every character `str.splitlines()` treats as a line boundary. The parser
# segments a file with `splitlines()`, so any of these inside a value renders
# a line the parser would mis-segment — `\n` is the obvious one, `\r`, `\v`,
# `\f`, the file/group/record separators, NEL, and the Unicode line/paragraph
# separators break it identically. The last two are written as `\u2028` /
# `\u2029` escapes, not literal characters — a raw U+2028/U+2029 in the source
# is both invisible on screen and itself a line boundary, so it splits the
# source line for any line-wise tool. Matches `_calibration_serialiser`.
_LINE_BREAK_CHARS: frozenset[str] = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")

#: A `#`/`##`/`###` heading prefix — the parser's `_SECTION_BREAK_RE`. A
#: `role_text` line matching this would terminate the `### Role` slot early on
#: re-parse. A depth-4+ heading (`#### `) does NOT match and is permitted —
#: the parser treats it as legitimate role sub-structure.
_HEADING_RE = re.compile(r"#{1,3}\s")


def _check_value(value: str, what: str) -> str:
    """Return *value* unchanged, or raise if it carries a `"` or a line-boundary
    character — either breaks the single-line quoted-scalar form (ADR-102)."""
    bad = (frozenset('"') | _LINE_BREAK_CHARS) & set(value)
    if bad:
        raise SerialiseError(
            f"cannot serialise {what}: value {value!r} contains a '\"' or a "
            "line-boundary character — it would break the canonical "
            '`key: "value"` form'
        )
    return value


def _check_list_item(item: str, what: str) -> str:
    """Return *item* unchanged, or raise if it carries a `"`, a `,`, or a
    line-boundary character — `_parse_list_items` splits the inline list on
    `,`, so a comma in an item would split it into malformed pieces."""
    bad = (frozenset('",') | _LINE_BREAK_CHARS) & set(item)
    if bad:
        raise SerialiseError(
            f"cannot serialise {what}: list item {item!r} contains a '\"', a "
            "',', or a line-boundary character — it would break the inline "
            "list form"
        )
    return item


def _check_cell(value: str, what: str) -> str:
    """Return *value* unchanged, or raise if it cannot round-trip through a
    canonical markdown table row: a `|` or line-boundary character would break
    the row, and `_split_table_row` strips every cell — so a value with
    leading or trailing whitespace would not survive the round trip."""
    bad = (frozenset("|") | _LINE_BREAK_CHARS) & set(value)
    if bad:
        raise SerialiseError(
            f"cannot serialise {what}: table cell {value!r} contains a '|' or "
            "a line-boundary character — it would break the canonical "
            "markdown table"
        )
    if value != value.strip():
        raise SerialiseError(
            f"cannot serialise {what}: table cell {value!r} has leading or "
            "trailing whitespace — the parser strips table cells, so it "
            "would not round-trip"
        )
    return value


def _check_heading(heading: str) -> str:
    """Return *heading* unchanged, or raise if it cannot round-trip through a
    `## ` entry heading: a line-boundary character would split the single-line
    heading, and the parser's entry-heading regex strips leading/trailing
    whitespace — so a padded heading would not survive the round trip."""
    bad = _LINE_BREAK_CHARS & set(heading)
    if bad:
        raise SerialiseError(
            f"cannot serialise display heading {heading!r}: it contains a "
            "line-boundary character — a `## ` heading is a single line"
        )
    if heading != heading.strip():
        raise SerialiseError(
            f"cannot serialise display heading {heading!r}: it has leading or "
            "trailing whitespace — the entry-heading regex strips it, so it "
            "would not round-trip"
        )
    return heading


def _check_role_text(role_text: str) -> str:
    """Return *role_text* unchanged, or raise if any of its lines would be
    re-read structurally by the parser: a `#`/`##`/`###` heading would
    terminate the `### Role` slot; a `|`-led line would be captured as a score
    table; a ``` fence line would have its span stripped before the role body
    is read. All three would silently lose role content on the round trip.

    Also raises when *role_text* has leading or trailing whitespace —
    `_parse_role` strips the role body, so a padded value would not
    round-trip. Internal newlines (multi-paragraph prose) are fine."""
    if role_text != role_text.strip():
        raise SerialiseError(
            f"cannot serialise role prose {role_text!r}: it has leading or "
            "trailing whitespace — the parser strips the role body, so it "
            "would not round-trip"
        )
    for line in role_text.splitlines():
        stripped = line.lstrip()
        if _HEADING_RE.match(stripped):
            reason = "a `#`/`##`/`###` heading (it would end the Role slot)"
        elif stripped.startswith("|"):
            reason = "a `|`-led table row (it would be captured as a score table)"
        elif stripped.startswith("```"):
            reason = "a ``` fence (the parser strips fenced spans from the body)"
        else:
            continue
        raise SerialiseError(
            f"cannot serialise role prose: the line {line!r} is {reason}"
        )
    return role_text


# Line-boundary characters other than `\n` — a multi-line prose slot (the
# preamble, the source-work prose) is joined with `\n`, so any of these inside
# it would be re-split differently by the parser's `str.splitlines()`.
_NON_NEWLINE_BREAKS: frozenset[str] = _LINE_BREAK_CHARS - frozenset("\n")

#: A `## ` entry heading — exactly two `#` (not three), followed by at least
#: one non-whitespace title character. This mirrors the parser's
#: `_ENTRY_HEADING_RE` (`##(?!#)\s+(.+?)\s*$`), whose `(.+?)` requires a
#: non-empty title: a degenerate `"## "` line (no title) is NOT an entry
#: heading to the parser, so the serialiser must not refuse it either.
_ENTRY_HEADING_RE = re.compile(r"^##(?!#)[ \t]+\S")

#: The `### Role` slot heading. A line matching this inside the source-work
#: slot would truncate the slot at parse time (`_parse_source_work` stops there).
_ROLE_HEADING_RE = re.compile(r"^###[ \t]+Role[ \t]*$")


def _is_table_separator_line(line: str) -> bool:
    """True iff *line* is what ``_roster_parser._is_separator_row`` accepts.

    A header row followed by such a line inside the source-work slot would be
    captured as a score table (``_parse_source_work`` stops there). This MUST
    mirror the parser exactly: the parser splits the line on ``|``, drops a
    leading/trailing ``|``, trims each cell, and accepts the row iff every
    cell is non-empty and drawn only from ``-`` and ``:``. Critically the
    parser does **not** require a leading ``|`` — a bare ``---`` is a
    separator row to it — so this guard must not require one either, or a
    ``|``-led header above a bare ``---`` would evade the guard and silently
    truncate the slot on re-parse (round-trip data loss)."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells = [cell.strip() for cell in stripped.split("|")]
    return len(cells) > 0 and all(
        cell != "" and set(cell) <= set("-:") for cell in cells
    )


def _check_prose_slot(text: str, what: str, *, source_work: bool) -> str:
    """Return *text* unchanged, or raise if it cannot round-trip as a verbatim
    multi-line prose slot — the file preamble or the source-work prose.

    Both slots are parsed by stripping the slot region, so leading/trailing
    whitespace would not round-trip; both are line-segmented by the parser, so
    a non-`\\n` line-boundary character would be re-split differently. A `## `
    entry-heading line would be re-segmented as a new entry, and a ``` fence
    line would corrupt the parser's fence tracking. For the source-work slot
    only, a `### Role` heading or a `|`-led table header/separator pair would
    end the slot early at parse time (`_parse_source_work` stops there). The
    file preamble legitimately carries a `# <title>` H1 — that is its frame,
    not a defect — so heading lines other than `## ` are permitted there."""
    if text != text.strip():
        raise SerialiseError(
            f"cannot serialise {what}: the value has leading or trailing "
            "whitespace — the parser strips the slot, so it would not round-trip"
        )
    bad = _NON_NEWLINE_BREAKS & set(text)
    if bad:
        raise SerialiseError(
            f"cannot serialise {what}: the value contains a non-newline "
            "line-boundary character — the parser would re-segment it"
        )
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        # The entry-heading check matches the RAW line, not `stripped`: the
        # parser's `_top_level_heading_indices` anchors `## ` at column 0, so
        # an indented `  ## x` does NOT start an entry and round-trips intact
        # — refusing it here would be a false refusal. The fence and the
        # `### Role` / table checks below DO use `stripped`: the parser
        # detects fences, the Role heading, and table rows after an lstrip.
        if _ENTRY_HEADING_RE.match(line):
            reason = "a `## ` entry heading (it would start a new entry)"
        elif stripped.startswith("```"):
            reason = "a ``` fence (it would corrupt the parser's fence tracking)"
        elif source_work and _ROLE_HEADING_RE.match(stripped):
            reason = "a `### Role` heading (it would end the source-work slot)"
        elif (
            source_work
            and stripped.startswith("|")
            and i + 1 < len(lines)
            and _is_table_separator_line(lines[i + 1])
        ):
            reason = "a table header row (it would be captured as a score table)"
        else:
            continue
        raise SerialiseError(f"cannot serialise {what}: the line {line!r} is {reason}")
    return text


# --------------------------------------------------------------------------
# Internals — markdown rendering
# --------------------------------------------------------------------------


def _frontmatter_lines(metadata: FileMetadata) -> list[str]:
    """Render the file-level `---` frontmatter block (schema §4.4).

    Fields are emitted in canonical order — `tier`, `file-id`, then
    `activation-signal` only when non-empty (it is forbidden on a Tier-1 file
    and stored as `""` when absent).

    Raises :class:`SerialiseError` if `metadata.malformed_lines` is non-empty —
    a malformed frontmatter line has no canonical form to emit, so a model
    carrying one is not a canonical model and cannot round-trip."""
    if metadata.malformed_lines:
        raise SerialiseError(
            f"cannot serialise frontmatter: it carries "
            f"{len(metadata.malformed_lines)} malformed line(s) with no "
            "canonical form — the model is not canonical and would not "
            "round-trip"
        )
    lines = [
        "---",
        f'tier: "{_check_value(metadata.tier, "frontmatter tier")}"',
        f'file-id: "{_check_value(metadata.file_id, "frontmatter file-id")}"',
    ]
    # Field-emission order below MUST match the canonical
    # `FRONTMATTER_FIELD_ORDER` tuple in `_roster_schema` — the migrate
    # tool's `_render_frontmatter` keeps the same order. If you reorder
    # here, update the constant AND the migrate renderer in lockstep.
    if metadata.activation_signal:
        lines.append(
            "activation-signal: "
            f'"{_check_value(metadata.activation_signal, "frontmatter activation-signal")}"'
        )
    if metadata.column_signals:
        items = ", ".join(
            f'"{_check_value(s, "frontmatter column-signals item")}"'
            for s in metadata.column_signals
        )
        lines.append(f"column-signals: [{items}]")
    if metadata.strong_signals:
        items = ", ".join(
            f'"{_check_value(s, "frontmatter strong-signals item")}"'
            for s in metadata.strong_signals
        )
        lines.append(f"strong-signals: [{items}]")
    if metadata.domain_name:
        lines.append(
            "domain-name: "
            f'"{_check_value(metadata.domain_name, "frontmatter domain-name")}"'
        )
    lines.append("---")
    return lines


def _ordered_keys(fields) -> list[str]:
    """The `roster-entry` block keys in canonical order: the six
    `ENTRY_REQUIRED_FIELDS`, then `ENTRY_CONDITIONAL_FIELD` (`score-tables-ref`)
    when present, then any other key in mapping order. The canonical order is
    sourced from `_roster_schema` — never restated here (DRY)."""
    canonical = (*ENTRY_REQUIRED_FIELDS, ENTRY_CONDITIONAL_FIELD)
    ordered = [k for k in canonical if k in fields]
    ordered += [k for k in fields if k not in canonical]
    return ordered


def _entry_block_lines(fields) -> list[str]:
    """Render the fenced ``roster-entry`` metadata block (ADR-101 / ADR-102).

    A `tuple` value renders as an ADR-102 inline list `key: ["a", "b"]`; a
    `str` value renders as a quoted scalar `key: "value"`. The value's runtime
    type — not a name lookup — selects the form, so the rendering is faithful
    to whatever the parser captured."""
    lines = ["```roster-entry"]
    for key in _ordered_keys(fields):
        value = fields[key]
        if isinstance(value, tuple):
            items = ", ".join(
                f'"{_check_list_item(item, f"entry field {key!r}")}"' for item in value
            )
            lines.append(f"{key}: [{items}]")
        else:
            lines.append(f'{key}: "{_check_value(value, f"entry field {key!r}")}"')
    lines.append("```")
    return lines


def _score_table_lines(table: ScoreTable) -> list[str]:
    """Render one score table — header row, separator row, then data rows."""
    headers = [_check_cell(c, "score-table column header") for c in table.columns]
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(table.columns)) + "|",
    ]
    for row in table.rows:
        cells = [_check_cell(c, "score-table cell") for c in row]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _entry_lines(entry: ExpertEntry) -> list[str]:
    """Render one expert entry: the `## ` heading, the ``roster-entry`` block
    (when `metadata_present`), each score table, and the `### Role` slot (when
    `role_present`). Sub-blocks are separated by exactly one blank line.

    Raises :class:`SerialiseError` if `entry.malformed_lines` is non-empty — a
    malformed `roster-entry` block line has no canonical form to emit, so a
    model carrying one is not a canonical model and cannot round-trip."""
    if entry.malformed_lines:
        raise SerialiseError(
            f"cannot serialise entry {entry.display_heading!r}: it carries "
            f"{len(entry.malformed_lines)} malformed block line(s) with no "
            "canonical form — the model is not canonical and would not "
            "round-trip"
        )
    parts: list[list[str]] = [[f"## {_check_heading(entry.display_heading)}"]]
    if entry.metadata_present:
        parts.append(_entry_block_lines(entry.fields))
    # The source-work prose slot sits between the roster-entry block and the
    # first score table — the round-trip inverse of
    # `_roster_parser._parse_source_work` (roster-format ADR-305).
    if entry.source_work_text:
        parts.append(
            _check_prose_slot(
                entry.source_work_text,
                f"source-work prose on entry {entry.display_heading!r}",
                source_work=True,
            ).splitlines()
        )
    for table in entry.score_tables:
        parts.append(_score_table_lines(table))
    if entry.role_present:
        role = ["### Role"]
        if entry.role_text:
            role += ["", _check_role_text(entry.role_text)]
        parts.append(role)

    out: list[str] = []
    for i, part in enumerate(parts):
        if i > 0:
            out.append("")
        out.extend(part)
    return out
