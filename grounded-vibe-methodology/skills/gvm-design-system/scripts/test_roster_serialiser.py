"""Tests for `_roster_serialiser.py` — the fourth roster artefact.

`serialise` renders a `RosterFile` typed model to canonical roster markdown;
`write_roster` writes it atomically. Together they are the round-trip inverse
of `_roster_parser.parse` (ADR-302, R2-PAT-8 / R2-RST-4). Built P38-C08.

The `[PROPERTY]` round-trip test is the chunk's outside-in acceptance test
(pattern-and-scaffolding ADR-105): `parse(serialise(M))` reproduces a model
equal to a canonical `M`, with the source-position incidentals (`RosterFile.
path`, `ExpertEntry.heading_line`) normalised — ADR-105 makes the model
lossless with respect to the *canonical shape*, not those incidentals.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import pytest

pytest.importorskip(
    "hypothesis", reason="R2-PAT-8 property tests require hypothesis"
)
from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from _roster_parser import parse
from _roster_schema import (
    EXPERT_SCORE_COLUMNS,
    TIER_VALUES,
    WORK_SCORE_COLUMNS,
    ExpertEntry,
    FileMetadata,
    RosterFile,
    ScoreTable,
)
from _roster_serialiser import SerialiseError, serialise, write_roster

_F = chr(96) * 3  # ``` — built this way so editors do not see a stray fence.


# --- normalisation: drop the source-position incidentals (ADR-105) --------


def _norm(rf: RosterFile) -> RosterFile:
    """Rebuild *rf* with `path` and every entry's `heading_line` zeroed and
    `fields` coerced to a plain dict, so a round-trip comparison ignores the
    incidentals ADR-105 excludes from the canonical shape."""
    return RosterFile(
        path="",
        metadata=rf.metadata,
        entries=tuple(
            ExpertEntry(
                display_heading=e.display_heading,
                heading_line=0,
                metadata_present=e.metadata_present,
                fields=dict(e.fields),
                malformed_lines=e.malformed_lines,
                score_tables=e.score_tables,
                role_present=e.role_present,
                role_text=e.role_text,
                # Preserved (not zeroed) — the preamble and source-work prose
                # ARE part of the canonical shape (P38-C10), so a round-trip
                # discrepancy in them must surface, not be normalised away.
                source_work_text=e.source_work_text,
            )
            for e in rf.entries
        ),
        preamble=rf.preamble,
    )


def _round_trip(tmp: Path, rf: RosterFile) -> RosterFile:
    """`serialise` *rf*, write it, `parse` it back — return the parsed model."""
    p = tmp / "roster.md"
    p.write_text(serialise(rf), encoding="utf-8")
    result = parse(str(p))
    assert result.ok, result.error
    assert result.roster_file is not None
    return result.roster_file


# --- hypothesis strategy: a canonical RosterFile --------------------------

# Two strategies, because the parser admits different value spaces. Both
# exclude `"` (ADR-102 quoted-scalar has no escape), `|` (a table-cell
# separator), `` ` `` (a fence), `#` (a heading), and any whitespace the parser
# strips at an edge — the strip+filter keeps a generated value non-empty after
# that edge-trimming.
#   `_SCALAR` — quoted-scalar fields, frontmatter values, display headings,
#   score-table cells, role prose. A `,` is legal here (a quoted scalar may
#   contain one, e.g. "Smith, Jr."), so the alphabet includes it.
#   `_LIST_ITEM` — inline-list items. `_parse_list_items` splits the list on
#   `,`, so a comma in an item is NOT round-trippable — the alphabet omits it.
_ALPHA = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -"
_SCALAR = (
    st.text(alphabet=_ALPHA + ",", min_size=1, max_size=20)
    .map(str.strip)
    .filter(lambda s: s != "")
)
_LIST_ITEM = (
    st.text(alphabet=_ALPHA, min_size=1, max_size=20)
    .map(str.strip)
    .filter(lambda s: s != "")
)


@st.composite
def _score_table(draw, columns: tuple[str, ...]) -> ScoreTable:
    n_rows = draw(st.integers(min_value=0, max_value=3))
    rows = tuple(tuple(draw(_SCALAR) for _ in columns) for _ in range(n_rows))
    return ScoreTable(columns=columns, rows=rows)


@st.composite
def _entry(draw) -> ExpertEntry:
    fields: dict[str, str | tuple[str, ...]] = {
        "canonical-name": draw(_SCALAR),
        "preferred-citation": draw(_SCALAR),
        "citation-aliases": tuple(draw(st.lists(_LIST_ITEM, min_size=0, max_size=4))),
        "tier": draw(st.sampled_from(TIER_VALUES)),
        "classification": draw(_SCALAR),
        "activation-signals": tuple(draw(st.lists(_LIST_ITEM, min_size=1, max_size=4))),
    }
    has_tables = draw(st.booleans())
    if has_tables:
        score_tables = (
            draw(_score_table(EXPERT_SCORE_COLUMNS)),
            draw(_score_table(WORK_SCORE_COLUMNS)),
        )
    else:
        score_tables = ()
    role_present = draw(st.booleans())
    return ExpertEntry(
        display_heading=draw(_SCALAR),
        heading_line=0,
        metadata_present=True,
        fields=fields,
        malformed_lines=(),
        score_tables=score_tables,
        role_present=role_present,
        role_text=draw(_SCALAR) if role_present else "",
        # Source-work prose: present or absent. A `_SCALAR` value carries no
        # `#` / `|` / `` ` `` and no edge whitespace, so it round-trips through
        # the source-work slot (P38-C10).
        source_work_text=draw(st.one_of(st.just(""), _SCALAR)),
    )


@st.composite
def _roster_files(draw) -> RosterFile:
    present = draw(st.booleans())
    if present:
        metadata = FileMetadata(
            present=True,
            tier=draw(st.sampled_from(TIER_VALUES)),
            file_id=draw(_SCALAR),
            activation_signal=draw(st.one_of(st.just(""), _SCALAR)),
        )
    else:
        metadata = FileMetadata(present=False)
    entries = tuple(draw(st.lists(_entry(), min_size=0, max_size=3)))
    # File preamble: present or absent. A `_SCALAR` value round-trips through
    # the preamble slot (P38-C10).
    preamble = draw(st.one_of(st.just(""), _SCALAR))
    return RosterFile(
        path="generated.md", metadata=metadata, entries=entries, preamble=preamble
    )


@settings(max_examples=80, deadline=None)
@given(_roster_files())
def test_property_serialise_parse_round_trip(tmp_path_factory, roster_file):
    """[PROPERTY] `parse` after `serialise` reproduces an equal model
    (R2-PAT-8 / R2-RST-4) — the serialiser's defining contract. The
    source-position incidentals (`path`, `heading_line`) are normalised per
    ADR-105 — they are not part of the canonical shape."""
    tmp = tmp_path_factory.mktemp("rt")
    parsed = _round_trip(tmp, roster_file)
    assert _norm(parsed) == _norm(roster_file)


# --- a complete, well-formed example file ---------------------------------

_WELL_FORMED = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell"]
{_F}

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 5 | 5 | 5 | Canonical |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 4 | 5 | Canonical |

### Role

Fowler grounds refactoring reviews.
"""


def _parse_text(tmp_path: Path, text: str) -> RosterFile:
    p = tmp_path / "in.md"
    p.write_text(text, encoding="utf-8")
    result = parse(str(p))
    assert result.ok, result.error
    assert result.roster_file is not None
    return result.roster_file


class TestRoundTripExamples:
    def test_well_formed_file_round_trips(self, tmp_path):
        """parse(serialise(parse(file))) is model-equivalent to parse(file)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        again = _round_trip(tmp_path, original)
        assert _norm(again) == _norm(original)

    def test_preamble_round_trips(self, tmp_path):
        """The file preamble — the `# <title>` H1 plus pre-`##` prose —
        round-trips through serialise → parse (P38-C10)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        rf = replace(
            original,
            preamble=(
                "# Refactoring — Domain Specialist\n\n"
                "Experts grounding refactoring reviews."
            ),
        )
        again = _round_trip(tmp_path, rf)
        assert again.preamble == rf.preamble
        assert _norm(again) == _norm(rf)

    def test_source_work_prose_round_trips(self, tmp_path):
        """The source-work prose slot — the `**Sources:**` block between the
        roster-entry block and the score tables — round-trips (P38-C10)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        entry = replace(
            original.entries[0],
            source_work_text="**Sources:**\n- Fowler, *Refactoring* (2018)",
        )
        rf = replace(original, entries=(entry,))
        again = _round_trip(tmp_path, rf)
        assert again.entries[0].source_work_text == entry.source_work_text
        assert _norm(again) == _norm(rf)

    def test_preamble_and_source_work_together_round_trip(self, tmp_path):
        """A file carrying both a preamble and a source-work slot round-trips —
        the realistic migrated-roster shape (P38-C10, TDD-3 parsing domain)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        entry = replace(
            original.entries[0],
            source_work_text="**Sources:**\n- Fowler, *Refactoring*, 2nd ed.",
        )
        rf = replace(
            original,
            preamble="# Refactoring — Domain Specialist\n\nTier 2a reference.",
            entries=(entry,),
        )
        again = _round_trip(tmp_path, rf)
        assert _norm(again) == _norm(rf)

    def test_entry_heading_in_preamble_is_refused(self, tmp_path):
        """A `## ` line in the preamble would be re-segmented as a new entry —
        the serialiser refuses it (P38-C10)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        rf = replace(original, preamble="# Title\n\n## Sneaky Entry")
        with pytest.raises(SerialiseError, match="entry heading"):
            serialise(rf)

    def test_role_heading_in_source_work_is_refused(self, tmp_path):
        """A `### Role` line in the source-work slot would end the slot early
        at parse time — the serialiser refuses it (P38-C10)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        entry = replace(original.entries[0], source_work_text="**Sources:**\n### Role")
        rf = replace(original, entries=(entry,))
        with pytest.raises(SerialiseError, match="Role"):
            serialise(rf)

    def test_table_header_in_source_work_is_refused(self, tmp_path):
        """A `|`-led header row + separator in the source-work slot would be
        captured as a score table — the serialiser refuses it (P38-C10)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        entry = replace(
            original.entries[0],
            source_work_text="**Sources:**\n| A | B |\n|---|---|",
        )
        rf = replace(original, entries=(entry,))
        with pytest.raises(SerialiseError, match="score table"):
            serialise(rf)

    def test_whitespace_padded_preamble_is_refused(self, tmp_path):
        """A preamble with leading/trailing whitespace would not round-trip —
        the parser strips the slot — so the serialiser refuses it (P38-C10)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        rf = replace(original, preamble="  # Padded\n")
        with pytest.raises(SerialiseError, match="whitespace"):
            serialise(rf)

    def test_source_work_table_with_unpiped_separator_is_refused(self, tmp_path):
        """A `|`-led header above a bare `---` separator (no leading `|`) is a
        score table to the parser — `_parse_source_work` stops there. The
        serialiser must refuse it, not only the `|---|`-piped form, or the
        slot is silently truncated on round-trip (P38-C10 review pass-1)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        entry = replace(
            original.entries[0], source_work_text="**Sources:**\n| A | B |\n---"
        )
        rf = replace(original, entries=(entry,))
        with pytest.raises(SerialiseError, match="score table"):
            serialise(rf)

    def test_indented_entry_heading_in_preamble_round_trips(self, tmp_path):
        """The parser anchors a `## ` entry heading at column 0 — an indented
        `  ## x` line does NOT start an entry, so it round-trips intact and
        the serialiser must not falsely refuse it (P38-C10 review pass-1)."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        rf = replace(original, preamble="# Title\n\n  ## indented, not a heading")
        again = _round_trip(tmp_path, rf)
        assert again.preamble == rf.preamble

    def test_serialise_output_parses_clean(self, tmp_path):
        """The serialiser emits a file the parser reads without error."""
        original = _parse_text(tmp_path, _WELL_FORMED)
        text = serialise(original)
        p = tmp_path / "out.md"
        p.write_text(text, encoding="utf-8")
        assert parse(str(p)).ok

    def test_serialise_ends_with_a_single_newline(self, tmp_path):
        text = serialise(_parse_text(tmp_path, _WELL_FORMED))
        assert text.endswith("\n")
        assert not text.endswith("\n\n")

    def test_round_trip_empty_role_text(self, tmp_path):
        """`role_present=True` with an empty `role_text` round-trips: the
        serialiser emits a bare `### Role` heading and the parser reads it back
        as `role_present=True, role_text=""`."""
        entry = _primary(role_present=True, role_text="")
        rf = RosterFile("g.md", FileMetadata(present=False), (entry,))
        again = _round_trip(tmp_path, rf)
        assert _norm(again) == _norm(rf)

    def test_round_trip_realistic_edge_shapes(self, tmp_path):
        """[realistic-fixture variant — TDD-3, Parsing domain] a secondary
        entry (`score-tables-ref`, no score tables), an entry with no
        `roster-entry` block, a roleless entry, an empty `citation-aliases`
        list, Unicode + em-dash text, multi-line role prose, and an absent
        frontmatter block — all round-trip."""
        secondary = ExpertEntry(
            display_heading="Kent Beck — TDD",
            heading_line=0,
            metadata_present=True,
            fields=MappingProxyType(
                {
                    "canonical-name": "Kent Beck",
                    "preferred-citation": "Beck",
                    "citation-aliases": (),
                    "tier": "2a",
                    "classification": "Canonical",
                    "activation-signals": ("tdd",),
                    "score-tables-ref": "kent-beck-tdd",
                }
            ),
            malformed_lines=(),
            score_tables=(),
            role_present=True,
            role_text="Beck grounds TDD reviews.\n\nSecond paragraph — café.",
        )
        no_block = ExpertEntry(
            display_heading="Heading only — no block",
            heading_line=0,
            metadata_present=False,
            fields=MappingProxyType({}),
            malformed_lines=(),
            score_tables=(),
            role_present=False,
            role_text="",
        )
        rf = RosterFile(
            path="generated.md",
            metadata=FileMetadata(present=False),
            entries=(secondary, no_block),
        )
        again = _round_trip(tmp_path, rf)
        assert _norm(again) == _norm(rf)


# --- frontmatter rendering ------------------------------------------------


class TestFrontmatter:
    def test_absent_frontmatter_emits_no_block(self):
        rf = RosterFile("g.md", FileMetadata(present=False), ())
        assert "---" not in serialise(rf)

    def test_activation_signal_omitted_when_empty(self):
        rf = RosterFile(
            "g.md",
            FileMetadata(present=True, tier="1", file_id="root.md"),
            (),
        )
        text = serialise(rf)
        assert 'tier: "1"' in text
        assert 'file-id: "root.md"' in text
        assert "activation-signal" not in text

    def test_activation_signal_emitted_when_present(self):
        rf = RosterFile(
            "g.md",
            FileMetadata(
                present=True,
                tier="2a",
                file_id="domain/x.md",
                activation_signal="testing",
            ),
            (),
        )
        assert 'activation-signal: "testing"' in serialise(rf)


# --- entry-block + score-table + role rendering ---------------------------


def _primary(**overrides) -> ExpertEntry:
    fields: dict[str, str | tuple[str, ...]] = {
        "canonical-name": "Ann Author",
        "preferred-citation": "Author",
        "citation-aliases": ("Author", "Ann Author"),
        "tier": "2a",
        "classification": "Established",
        "activation-signals": ("topic-a", "topic-b"),
    }
    base = dict(
        display_heading="Ann Author — Topic",
        heading_line=0,
        metadata_present=True,
        fields=fields,
        malformed_lines=(),
        score_tables=(),
        role_present=True,
        role_text="Author grounds topic reviews.",
    )
    base.update(overrides)
    return ExpertEntry(**base)  # type: ignore[arg-type]


class TestEntryRendering:
    def test_scalar_and_list_fields_use_the_right_value_form(self):
        text = serialise(RosterFile("g.md", FileMetadata(present=False), (_primary(),)))
        assert 'canonical-name: "Ann Author"' in text
        assert 'citation-aliases: ["Author", "Ann Author"]' in text
        assert 'activation-signals: ["topic-a", "topic-b"]' in text

    def test_empty_list_field_renders_as_empty_brackets(self):
        entry = _primary(
            fields={
                "canonical-name": "X",
                "preferred-citation": "X",
                "citation-aliases": (),
                "tier": "1",
                "classification": "Canonical",
                "activation-signals": ("always-active",),
            }
        )
        assert "citation-aliases: []" in serialise(
            RosterFile("g.md", FileMetadata(present=False), (entry,))
        )

    def test_no_block_when_metadata_absent(self):
        entry = _primary(metadata_present=False, fields={})
        text = serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))
        assert "roster-entry" not in text

    def test_score_table_renders_header_separator_and_rows(self):
        table = ScoreTable(
            columns=EXPERT_SCORE_COLUMNS,
            rows=(("5", "4", "3", "2", "1", "Canonical"),),
        )
        entry = _primary(score_tables=(table,))
        text = serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))
        assert "| Authority | Publication |" in text
        assert "| 5 | 4 | 3 | 2 | 1 | Canonical |" in text

    def test_zero_row_score_table_renders_header_and_separator_only(self):
        table = ScoreTable(columns=WORK_SCORE_COLUMNS, rows=())
        entry = _primary(score_tables=(table,))
        text = serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))
        assert "| Specificity | Depth |" in text

    def test_role_slot_omitted_when_absent(self):
        entry = _primary(role_present=False, role_text="")
        text = serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))
        assert "### Role" not in text

    def test_role_slot_emitted_when_present(self):
        text = serialise(RosterFile("g.md", FileMetadata(present=False), (_primary(),)))
        assert "### Role" in text
        assert "Author grounds topic reviews." in text


# --- SerialiseError: refuse a model the parser cannot read back -----------


class TestSerialiseRefusal:
    def test_quote_in_a_scalar_field_is_refused(self):
        entry = _primary(
            fields={
                "canonical-name": 'Ann "Quote" Author',
                "preferred-citation": "Author",
                "citation-aliases": ("Author",),
                "tier": "2a",
                "classification": "Established",
                "activation-signals": ("topic",),
            }
        )
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_quote_in_a_list_item_is_refused(self):
        entry = _primary(
            fields={
                "canonical-name": "X",
                "preferred-citation": "X",
                "citation-aliases": ('a "b" c',),
                "tier": "2a",
                "classification": "Established",
                "activation-signals": ("topic",),
            }
        )
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_comma_in_a_list_item_is_refused(self):
        """`_parse_list_items` splits the inline list on `,` — an item
        carrying a comma would be split into two malformed items on re-parse."""
        entry = _primary(
            fields={
                "canonical-name": "X",
                "preferred-citation": "X",
                "citation-aliases": ("Smith, John",),
                "tier": "2a",
                "classification": "Established",
                "activation-signals": ("topic",),
            }
        )
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_quote_in_a_frontmatter_value_is_refused(self):
        rf = RosterFile(
            "g.md",
            FileMetadata(present=True, tier="2a", file_id='a"b'),
            (),
        )
        with pytest.raises(SerialiseError):
            serialise(rf)

    def test_pipe_in_a_score_table_cell_is_refused(self):
        table = ScoreTable(
            columns=EXPERT_SCORE_COLUMNS,
            rows=(("5", "4", "3", "2", "1", "Cano|nical"),),
        )
        entry = _primary(score_tables=(table,))
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_newline_in_a_score_table_cell_is_refused(self):
        table = ScoreTable(
            columns=WORK_SCORE_COLUMNS,
            rows=(("5", "4", "3", "two\nlines", "Canonical"),),
        )
        entry = _primary(score_tables=(table,))
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_whitespace_padded_score_cell_is_refused(self):
        """The parser strips table cells (`_split_table_row`), so a cell with
        leading or trailing whitespace would not round-trip."""
        table = ScoreTable(
            columns=WORK_SCORE_COLUMNS,
            rows=(("5", "4", "3", "2", "  padded  "),),
        )
        entry = _primary(score_tables=(table,))
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_whitespace_padded_display_heading_is_refused(self):
        """The entry-heading regex strips leading/trailing whitespace, so a
        padded `display_heading` would not round-trip."""
        entry = _primary(display_heading="  Padded Heading  ")
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_whitespace_padded_role_text_is_refused(self):
        """`_parse_role` strips the role body, so a `role_text` with leading or
        trailing whitespace would not round-trip (internal newlines are fine)."""
        entry = _primary(role_text="role prose\n")
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_pipe_in_a_score_table_column_header_is_refused(self):
        table = ScoreTable(columns=("Au|thority",), rows=())
        entry = _primary(score_tables=(table,))
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_newline_in_a_display_heading_is_refused(self):
        entry = _primary(display_heading="Two\nLines")
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_heading_line_in_role_prose_is_refused(self):
        """A `### `-shaped line in role prose would terminate the slot on
        re-parse — the round trip would lose everything after it."""
        entry = _primary(role_text="ok line\n### Sneaky\nlost")
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_table_row_in_role_prose_is_refused(self):
        """A `|`-led line in role prose would be captured as a score table on
        re-parse."""
        entry = _primary(role_text="ok line\n| a | b |\nmore")
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_fence_line_in_role_prose_is_refused(self):
        """A ``` fence in role prose: the parser strips fenced spans before
        reading the role body, so the fenced text would be lost."""
        entry = _primary(role_text=f"ok line\n{_F}\ncode\n{_F}")
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_malformed_lines_in_an_entry_block_is_refused(self):
        """A malformed `roster-entry` block line (captured by the parser, not
        in `fields`) has no canonical form — the serialiser must refuse the
        model rather than silently drop the broken line."""
        entry = _primary(malformed_lines=("not a valid field line",))
        with pytest.raises(SerialiseError):
            serialise(RosterFile("g.md", FileMetadata(present=False), (entry,)))

    def test_malformed_lines_in_frontmatter_is_refused(self):
        """A malformed `---` frontmatter line is refused for the same reason —
        it has no canonical form, so the model is not round-trippable."""
        rf = RosterFile(
            "g.md",
            FileMetadata(
                present=True,
                tier="2a",
                file_id="domain/x.md",
                malformed_lines=("garbage frontmatter line",),
            ),
            (),
        )
        with pytest.raises(SerialiseError):
            serialise(rf)


# --- write_roster: atomic write -------------------------------------------


class TestWriteRoster:
    def test_write_to_a_fresh_path(self, tmp_path):
        rf = RosterFile("g.md", FileMetadata(present=False), (_primary(),))
        p = tmp_path / "roster.md"
        write_roster(p, rf)
        assert p.read_text(encoding="utf-8") == serialise(rf)
        assert parse(str(p)).ok

    def test_write_overwrites_an_existing_file(self, tmp_path):
        p = tmp_path / "roster.md"
        p.write_text("stale content\n", encoding="utf-8")
        rf = RosterFile("g.md", FileMetadata(present=False), (_primary(),))
        write_roster(p, rf)
        assert "stale content" not in p.read_text(encoding="utf-8")
        assert parse(str(p)).ok

    def test_write_accepts_a_string_path(self, tmp_path):
        rf = RosterFile("g.md", FileMetadata(present=False), (_primary(),))
        p = tmp_path / "roster.md"
        write_roster(str(p), rf)
        assert p.is_file()

    def test_write_leaves_no_temp_files_behind(self, tmp_path):
        rf = RosterFile("g.md", FileMetadata(present=False), (_primary(),))
        write_roster(tmp_path / "roster.md", rf)
        assert {p.name for p in tmp_path.iterdir()} == {"roster.md"}
