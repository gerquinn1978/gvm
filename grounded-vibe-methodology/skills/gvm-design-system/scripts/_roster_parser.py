"""Parser for the GVM expert roster format.

Reads a roster markdown file into the schema dataclasses defined in
`_roster_schema` — `RosterFile`, `FileMetadata`, `ExpertEntry`, `ScoreTable`.
A hand-rolled `re` parser, Python 3 stdlib only (cross-cutting ADR-001); there
is no YAML dependency (ADR-102 bounded subset).

The parser produces structure only — it emits no ``Violation`` and makes
no field-level judgement. A structurally broken or non-markdown file is
reported as a typed parse failure (``ParseResult.error`` set); the validator
turns that into a single scaffolding ``Violation(kind=UNPARSEABLE)``.
Built P30-C02; spec: schema ADR-101 / ADR-102 / ADR-105. Refactored onto the
shared violation model P38-C09 (roster-format ADR-303/ADR-304).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from _roster_schema import ExpertEntry, FileMetadata, RosterFile, ScoreTable

# --- ADR-102 value-form patterns -----------------------------------------

#: Quoted scalar `key: "value"`. The value may not contain a `"` — there is no
#: escape convention (ADR-102); a value needing an embedded quote fails this
#: pattern and is recorded as a malformed line.
_SCALAR_RE = re.compile(r'^([a-z][a-z-]*):\s*"([^"]*)"\s*$')

#: Inline list `key: [...]`. The bracket content is parsed separately so a
#: trailing comma or an unquoted item can be rejected (ADR-102).
_LIST_RE = re.compile(r"^([a-z][a-z-]*):\s*\[(.*)\]\s*$")

#: One quoted item inside an inline list.
_LIST_ITEM_RE = re.compile(r'^"([^"]*)"$')

#: A top-level `## ` entry heading — exactly two hashes (not three).
_ENTRY_HEADING_RE = re.compile(r"##(?!#)\s+(.+?)\s*$")

#: The `### Role` slot heading — exactly three hashes (schema ADR-101).
_ROLE_HEADING_RE = re.compile(r"###\s+Role\s*$")

#: A heading that ends the Role slot — depth 1–3 (`#`/`##`/`###`). A deeper
#: heading is role-prose sub-structure and does not terminate the slot.
_SECTION_BREAK_RE = re.compile(r"#{1,3}\s")

_FRONTMATTER_FENCE = "---"
_ENTRY_FENCE_OPEN = "```roster-entry"
_FENCE_CLOSE = "```"


@dataclass(frozen=True)
class ParseResult:
    """Typed parse outcome (schema ADR-105).

    Exactly one of the two fields is set: ``roster_file`` on a successful
    parse, ``error`` (a human-readable reason) on an ``unparseable`` file.
    """

    roster_file: RosterFile | None
    error: str | None

    def __post_init__(self) -> None:
        if (self.roster_file is None) == (self.error is None):
            raise ValueError(
                "ParseResult: exactly one of roster_file / error must be set"
            )

    @property
    def ok(self) -> bool:
        """True when the file parsed successfully."""
        return self.roster_file is not None


def parse(path: str) -> ParseResult:
    """Parse a roster file at ``path`` into a :class:`ParseResult`.

    A nonexistent ``path`` raises ``FileNotFoundError`` — that is a programmer
    error (schema §5), not an ``unparseable`` result. A non-UTF-8 file, an
    unterminated `---` frontmatter block, and an unterminated
    ` ```roster-entry ` fence are the three ``unparseable`` branches.
    """
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return ParseResult(None, f"file is not valid UTF-8 text: {path}")

    lines = text.splitlines()

    metadata, body_start, fm_error = _parse_frontmatter(lines)
    if fm_error is not None:
        return ParseResult(None, fm_error)

    entries, body_error = _parse_entries(lines, body_start)
    if body_error is not None:
        return ParseResult(None, body_error)

    return ParseResult(
        RosterFile(
            path=path,
            metadata=metadata,
            entries=tuple(entries),
            preamble=_parse_preamble(lines, body_start),
        ),
        None,
    )


def _parse_preamble(lines: list[str], start: int) -> str:
    """Capture the verbatim file-preamble prose slot (roster-format ADR-305,
    P38-C10).

    The preamble is the body text between the `---` frontmatter and the first
    `## ` entry heading — the `# <title>` H1 and any pre-`##` prose — returned
    stripped. Empty when the first body line is already an entry heading, or
    when the file has no entries at all and the body is blank. The first
    `## ` heading is located the same way ``_parse_entries`` locates it
    (``_top_level_heading_indices`` — fenced `## ` lines do not count), so the
    preamble and the entry segmentation always agree on the boundary.
    """
    heads = _top_level_heading_indices(lines, start)
    end = heads[0] if heads else len(lines)
    return "\n".join(lines[start:end]).strip()


def _parse_frontmatter(
    lines: list[str],
) -> tuple[FileMetadata, int, str | None]:
    """Parse the leading `---` block, if any.

    Returns ``(metadata, body_start_index, error)``. An absent block is a
    success — ``FileMetadata(present=False)`` (ADR-105); an opened-but-never-
    closed block is the ``unparseable`` error.
    """
    if not lines or lines[0].strip() != _FRONTMATTER_FENCE:
        return FileMetadata(present=False), 0, None

    closing = None
    for i in range(1, len(lines)):
        if lines[i].strip() == _FRONTMATTER_FENCE:
            closing = i
            break
    if closing is None:
        return (
            FileMetadata(present=False),
            0,
            "frontmatter block opened with '---' but never closed",
        )

    tier = file_id = activation_signal = domain_name = ""
    column_signals: tuple[str, ...] = ()
    strong_signals: tuple[str, ...] = ()
    malformed: list[str] = []
    for raw in lines[1:closing]:
        if raw.strip() == "":
            continue
        stripped = raw.strip()
        # An inline-list field (`key: ["a", "b"]`) takes precedence over the
        # scalar match — the scalar regex would otherwise fail on the bracketed
        # value and the line would be reported malformed.
        list_match = _LIST_RE.match(stripped)
        if list_match is not None:
            key = list_match.group(1)
            items = _parse_list_items(list_match.group(2))
            if items is None:
                malformed.append(raw)
                continue
            if key == "strong-signals":
                strong_signals = items
            elif key == "column-signals":
                column_signals = items
            # Other unrecognised list keys: syntactically valid, judged elsewhere.
            continue
        m = _SCALAR_RE.match(stripped)
        if m is None:
            malformed.append(raw)
            continue
        key, value = m.group(1), m.group(2)
        if key == "tier":
            tier = value
        elif key == "file-id":
            file_id = value
        elif key == "activation-signal":
            activation_signal = value
        elif key == "domain-name":
            domain_name = value
        # A syntactically valid `key: "value"` line with an unrecognised key
        # is NOT malformed — `malformed_lines` is reserved for genuine syntax
        # errors so a consumer never has to re-parse it to tell the two apart.
        # The parser captures only the recognised §4.4 fields and judges nothing.

    metadata = FileMetadata(
        present=True,
        tier=tier,
        file_id=file_id,
        activation_signal=activation_signal,
        column_signals=column_signals,
        strong_signals=strong_signals,
        domain_name=domain_name,
        malformed_lines=tuple(malformed),
    )
    return metadata, closing + 1, None


def _iter_unfenced(lines: list[str]):
    """Yield ``(index, line)`` for each line that is neither a fence delimiter
    nor inside a fenced code block.

    Both an opening fence (``` optionally followed by an info string) and a
    closing fence (a bare ```) are detected by the same leading-``` check; the
    distinction is the condition nesting — a leading-``` line is an *open* when
    ``not in_fence`` and a *close* only when ``in_fence`` and the line is a bare
    ```. Tracking the two separately (rather than toggling on either
    identically) keeps the state correct for a region with more than one fenced
    block. This single tracker is shared by entry-boundary discovery and by the
    role/score-table body stripping (DRY).
    """
    in_fence = False
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith(_FENCE_CLOSE):
            if in_fence and stripped.rstrip() == _FENCE_CLOSE:
                in_fence = False
            elif not in_fence:
                in_fence = True
            continue
        if not in_fence:
            yield i, line


def _top_level_heading_indices(lines: list[str], start: int) -> list[int]:
    """Indices of `## ` entry headings that are not inside a fenced block — a
    `## ` line inside a code fence (e.g. in role prose) does not start an
    entry."""
    return [
        start + i
        for i, line in _iter_unfenced(lines[start:])
        if _ENTRY_HEADING_RE.match(line)
    ]


def _parse_entries(
    lines: list[str], start: int
) -> tuple[list[ExpertEntry], str | None]:
    """Segment the body into entries and parse each.

    Returns ``(entries, error)``; ``error`` is non-None only for an
    unterminated ` ```roster-entry ` fence (an ``unparseable`` file).
    """
    heads = _top_level_heading_indices(lines, start)
    entries: list[ExpertEntry] = []
    for n, head_idx in enumerate(heads):
        end_idx = heads[n + 1] if n + 1 < len(heads) else len(lines)
        entry, error = _parse_one_entry(lines, head_idx, end_idx)
        if error is not None:
            return [], error
        entries.append(entry)
    return entries, None


def _parse_one_entry(
    lines: list[str], head_idx: int, end_idx: int
) -> tuple[ExpertEntry, str | None]:
    """Parse a single entry occupying ``lines[head_idx:end_idx]``."""
    display_heading = _ENTRY_HEADING_RE.match(lines[head_idx]).group(1)  # type: ignore[union-attr]
    region = lines[head_idx + 1 : end_idx]

    # Fence detection uses `.strip()` (both sides) for consistency with
    # `_iter_unfenced`, which left-strips before matching. A right-strip-only
    # comparison here would reject an indented closing fence that
    # `_iter_unfenced` accepts — the two detectors must agree.
    fence_open = fence_close = None
    for i, line in enumerate(region):
        if line.strip() == _ENTRY_FENCE_OPEN:
            fence_open = i
            break
    if fence_open is not None:
        for i in range(fence_open + 1, len(region)):
            if region[i].strip() == _FENCE_CLOSE:
                fence_close = i
                break
        if fence_close is None:
            return (
                _empty_entry(display_heading, head_idx),
                f"'{_ENTRY_FENCE_OPEN}' block opened under heading "
                f"'{display_heading}' but never closed",
            )

    if fence_open is None:
        fields: dict[str, str | tuple[str, ...]] = {}
        malformed: list[str] = []
        metadata_present = False
    else:
        fields, malformed = _parse_block(region[fence_open + 1 : fence_close])
        metadata_present = True

    # Score tables and the Role slot live in the entry body, outside every
    # fenced block. Stripping all fenced spans (the `roster-entry` block and
    # any code fence inside role prose) means a `##`/`|`-table line that is
    # fenced example content is not mistaken for a heading or a score table.
    body = [line for _, line in _iter_unfenced(region)]
    score_tables = _parse_score_tables(body)
    role_present, role_text = _parse_role(body)
    source_work_text = _parse_source_work(body)

    entry = ExpertEntry(
        display_heading=display_heading,
        heading_line=head_idx + 1,
        metadata_present=metadata_present,
        # A read-only view: `ExpertEntry` is a frozen value object, and a
        # plain dict would let a consumer mutate a shared/cached entry —
        # `frozen=True` freezes attribute rebinding, not dict contents.
        fields=MappingProxyType(dict(fields)),
        malformed_lines=tuple(malformed),
        score_tables=score_tables,
        role_present=role_present,
        role_text=role_text,
        source_work_text=source_work_text,
    )
    return entry, None


def _parse_source_work(body: list[str]) -> str:
    """Capture the verbatim source-work prose slot (roster-format ADR-305,
    P38-C10).

    The source-work prose is the entry-body region before the first score
    table — or, for a secondary entry carrying no inline tables, before the
    `### Role` slot — returned stripped. ``body`` is the entry's unfenced lines
    (the `roster-entry` block is already excluded by ``_iter_unfenced``), so
    the captured region is exactly the prose between the block and the tables.
    Empty when the entry body has no pre-table prose.
    """
    for i, line in enumerate(body):
        if _ROLE_HEADING_RE.match(line.lstrip()):
            return "\n".join(body[:i]).strip()
        if (
            _is_table_row(body[i])
            and i + 1 < len(body)
            and _is_separator_row(body[i + 1])
        ):
            return "\n".join(body[:i]).strip()
    return "\n".join(body).strip()


def _empty_entry(display_heading: str, head_idx: int) -> ExpertEntry:
    """A placeholder entry used only on the unterminated-fence error path."""
    return ExpertEntry(
        display_heading=display_heading,
        heading_line=head_idx + 1,
        metadata_present=False,
        fields=MappingProxyType({}),
        malformed_lines=(),
        score_tables=(),
        role_present=False,
        role_text="",
    )


def _parse_block(
    block_lines: list[str],
) -> tuple[dict[str, str | tuple[str, ...]], list[str]]:
    """Parse `roster-entry` block lines into fields (ADR-102).

    A line matching neither value form is recorded verbatim in the malformed
    list — never silently skipped. Blank lines are ignored.
    """
    fields: dict[str, str | tuple[str, ...]] = {}
    malformed: list[str] = []
    for raw in block_lines:
        stripped = raw.strip()
        if stripped == "":
            continue
        scalar = _SCALAR_RE.match(stripped)
        if scalar is not None:
            fields[scalar.group(1)] = scalar.group(2)
            continue
        listing = _LIST_RE.match(stripped)
        if listing is not None:
            items = _parse_list_items(listing.group(2))
            if items is None:
                malformed.append(raw)
            else:
                fields[listing.group(1)] = items
            continue
        malformed.append(raw)
    return fields, malformed


def _parse_list_items(inner: str) -> tuple[str, ...] | None:
    """Parse the content between `[` and `]` of an inline list.

    Returns the item tuple, or ``None`` when the list is malformed (a trailing
    comma, or an unquoted item — ADR-102). An empty `[]` is a valid empty
    tuple, not a malformed list.
    """
    if inner.strip() == "":
        return ()
    items: list[str] = []
    for raw_item in inner.split(","):
        m = _LIST_ITEM_RE.match(raw_item.strip())
        if m is None:
            return None
        items.append(m.group(1))
    return tuple(items)


def _is_table_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def _is_separator_row(line: str) -> bool:
    """True for a markdown table separator row, e.g. `|---|:--:|`."""
    cells = _split_table_row(line)
    return len(cells) > 0 and all(
        cell != "" and set(cell) <= set("-:") for cell in cells
    )


def _split_table_row(line: str) -> list[str]:
    """Split a `|`-delimited row into trimmed cell values."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _parse_score_tables(body: list[str]) -> tuple[ScoreTable, ...]:
    """Capture every markdown table in the entry body verbatim.

    A table is a header row, a separator row, and zero or more data rows. The
    parser captures tables; it does not classify them as expert/work-score —
    that is the validator's column-set check (SCH-6).
    """
    tables: list[ScoreTable] = []
    i = 0
    while i < len(body):
        if (
            _is_table_row(body[i])
            and i + 1 < len(body)
            and _is_separator_row(body[i + 1])
        ):
            columns = tuple(_split_table_row(body[i]))
            rows: list[tuple[str, ...]] = []
            j = i + 2
            while j < len(body) and _is_table_row(body[j]):
                rows.append(tuple(_split_table_row(body[j])))
                j += 1
            tables.append(ScoreTable(columns=columns, rows=tuple(rows)))
            i = j
        else:
            i += 1
    return tuple(tables)


def _parse_role(body: list[str]) -> tuple[bool, str]:
    """Locate the `### Role` slot and return ``(present, role_text)``.

    ``role_text`` is the prose between the `### Role` heading and the next
    heading (or the end of the entry), stripped. Presence is reported; the
    prose is not constrained (SCH-8 — that check is the validator's).
    """
    for i, line in enumerate(body):
        # lstrip before matching so the role-heading test and the section-
        # break test below normalise the line stream identically.
        if _ROLE_HEADING_RE.match(line.lstrip()):
            prose: list[str] = []
            for follow in body[i + 1 :]:
                # Terminate only at a heading of the Role slot's depth or
                # shallower (`#`, `##`, `###`). A deeper sub-heading
                # (`####`+) is legitimate role-prose structure and is kept,
                # not silently truncated (ADR-101: role prose is not
                # constrained at the parser level).
                if _SECTION_BREAK_RE.match(follow.lstrip()):
                    break
                prose.append(follow)
            return True, "\n".join(prose).strip()
    return False, ""
