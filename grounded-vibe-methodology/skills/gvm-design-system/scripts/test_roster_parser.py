"""Tests for `_roster_parser.py` — the roster-file parser.

Covers schema ADR-101 (frontmatter + fenced entry blocks), ADR-102 (the
bounded YAML-style subset), and ADR-105 (unparseable as a typed parse
outcome). Built P30-C02.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _roster_parser import ParseResult, parse

# A complete, well-formed Tier-2a primary entry (schema §4.1 anatomy). Uses
# `chr(96) * 3` to build the triple-backtick fences without confusing editors.
_F = chr(96) * 3
_WELL_FORMED = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler", "*Refactoring*"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell", "legacy code"]
{_F}

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 5 | 5 | 5 | Canonical |

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 4 | 5 | Canonical |

### Role

Fowler grounds refactoring reviews — naming, code smells, structural change.
"""


def _write(tmp_path: Path, content: str, name: str = "roster.md") -> str:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return str(path)


def test_parse_well_formed_entry(tmp_path):
    """A complete Tier-2a file parses: frontmatter, one entry with block
    fields, two score tables, and the Role slot."""
    result = parse(_write(tmp_path, _WELL_FORMED))
    assert result.ok
    rf = result.roster_file
    assert rf is not None

    assert rf.metadata.present is True
    assert rf.metadata.tier == "2a"
    assert rf.metadata.file_id == "domain/refactoring.md"
    assert rf.metadata.activation_signal == "refactoring"

    assert len(rf.entries) == 1
    entry = rf.entries[0]
    assert entry.display_heading == "Martin Fowler — Refactoring"
    assert entry.metadata_present is True
    assert entry.malformed_lines == ()
    assert entry.fields["canonical-name"] == "Martin Fowler"
    assert entry.fields["preferred-citation"] == "Fowler"
    assert entry.fields["tier"] == "2a"
    assert entry.fields["classification"] == "Canonical"

    assert len(entry.score_tables) == 2
    assert entry.score_tables[0].columns == (
        "Authority",
        "Publication",
        "Breadth",
        "Adoption",
        "Currency",
        "Classification",
    )
    assert entry.score_tables[0].rows == (("5", "5", "5", "5", "5", "Canonical"),)
    assert entry.score_tables[1].columns[0] == "Specificity"

    assert entry.role_present is True
    assert "Fowler grounds refactoring reviews" in entry.role_text


def test_parse_inline_list_field(tmp_path):
    """Inline lists parse to a tuple; whitespace is insignificant; `[]` is an
    empty tuple (ADR-102)."""
    result = parse(_write(tmp_path, _WELL_FORMED))
    entry = result.roster_file.entries[0]
    assert entry.fields["citation-aliases"] == (
        "Fowler",
        "Martin Fowler",
        "*Refactoring*",
    )
    assert entry.fields["activation-signals"] == (
        "refactoring",
        "code smell",
        "legacy code",
    )

    content = (
        f"## X\n\n{_F}roster-entry\n"
        'citation-aliases: [   "A"  ,   "B"   ]\n'
        "activation-signals: []\n"
        f"{_F}\n"
    )
    entry = parse(_write(tmp_path, content, "spaced.md")).roster_file.entries[0]
    assert entry.fields["citation-aliases"] == ("A", "B")
    assert entry.fields["activation-signals"] == ()


def test_parse_malformed_metadata_line(tmp_path):
    """Lines matching neither ADR-102 form — an embedded double-quote, a
    trailing-comma list, and a junk line — are captured in `malformed_lines`;
    parsing still succeeds."""
    content = (
        f"## X\n\n{_F}roster-entry\n"
        'canonical-name: "O\'Brien"\n'  # valid — apostrophe is fine
        'preferred-citation: "say "hi" now"\n'  # malformed — embedded quote
        'citation-aliases: ["A", "B",]\n'  # malformed — trailing comma
        "this line is junk\n"  # malformed — no key: value
        f"{_F}\n"
    )
    result = parse(_write(tmp_path, content))
    assert result.ok
    entry = result.roster_file.entries[0]
    assert entry.fields["canonical-name"] == "O'Brien"
    assert "preferred-citation" not in entry.fields
    assert "citation-aliases" not in entry.fields
    assert len(entry.malformed_lines) == 3
    assert any("say " in line for line in entry.malformed_lines)
    assert any('"B",]' in line for line in entry.malformed_lines)
    assert any("junk" in line for line in entry.malformed_lines)


def test_parse_heading_without_block(tmp_path):
    """A `##` heading with no `roster-entry` fence parses as an entry with
    `metadata_present=False` — not a parse failure (ADR-101)."""
    content = "## Someone Unmigrated\n\n### Role\n\nSome role prose.\n"
    result = parse(_write(tmp_path, content))
    assert result.ok
    entry = result.roster_file.entries[0]
    assert entry.metadata_present is False
    assert entry.fields == {}
    assert entry.role_present is True


def test_parse_absent_frontmatter(tmp_path):
    """A file with no `---` block parses; `FileMetadata.present` is False
    (ADR-105 parser contract)."""
    content = "# Title\n\n## X\n\n### Role\n\nprose\n"
    result = parse(_write(tmp_path, content))
    assert result.ok
    assert result.roster_file.metadata.present is False
    assert result.roster_file.metadata.tier == ""


def test_parse_empty_file(tmp_path):
    """An empty file parses successfully with zero entries (schema §7)."""
    result = parse(_write(tmp_path, ""))
    assert result.ok
    assert result.roster_file.entries == ()
    assert result.roster_file.metadata.present is False


def test_parse_unparseable_unterminated_fence(tmp_path):
    """An opened-but-never-closed `roster-entry` fence is `unparseable`."""
    content = f'## X\n\n{_F}roster-entry\ncanonical-name: "X"\n'
    result = parse(_write(tmp_path, content))
    assert not result.ok
    assert result.roster_file is None
    assert "never closed" in result.error


def test_parse_unparseable_unterminated_frontmatter(tmp_path):
    """An opened-but-never-closed `---` frontmatter block is `unparseable`."""
    content = '---\ntier: "1"\nfile-id: "architecture-specialists.md"\n'
    result = parse(_write(tmp_path, content))
    assert not result.ok
    assert "frontmatter" in result.error


def test_parse_unparseable_non_utf8(tmp_path):
    """A non-UTF-8 / binary file is `unparseable` ("not markdown")."""
    path = tmp_path / "binary.md"
    path.write_bytes(b"\xff\xfe\x00\x01 not text \x80\x81")
    result = parse(str(path))
    assert not result.ok
    assert "UTF-8" in result.error


def test_parse_missing_file_raises(tmp_path):
    """A nonexistent path raises `FileNotFoundError` — a programmer error,
    not an `unparseable` result (schema §5)."""
    with pytest.raises(FileNotFoundError):
        parse(str(tmp_path / "does-not-exist.md"))


def test_parse_result_invariant():
    """`ParseResult` rejects a both-set or neither-set construction."""
    with pytest.raises(ValueError, match="exactly one"):
        ParseResult(roster_file=None, error=None)


def test_parse_realistic_messy_file(tmp_path):
    """Realistic-fixture variant (TDD-3, parsing domain — mixed encodings,
    trailing whitespace, CRLF): a file with a UTF-8 BOM, CRLF line endings,
    and trailing whitespace on metadata lines still parses cleanly."""
    body = (
        "---\n"
        'tier: "2a"   \n'  # trailing whitespace
        'file-id: "domain/refactoring.md"\t\n'  # trailing tab
        'activation-signal: "refactoring"\n'
        "---\n"
        "\n"
        "## Messy Entry\n"
        "\n"
        f"{_F}roster-entry\n"
        '  canonical-name: "Jane Roe"  \n'  # indented + trailing space
        'citation-aliases: ["Roe"]   \n'
        f"{_F}\n"
        "\n"
        "### Role\n"
        "\n"
        "Role prose.\n"
    )
    crlf = body.replace("\n", "\r\n")
    path = tmp_path / "messy.md"
    path.write_text("﻿" + crlf, encoding="utf-8")  # prepend a UTF-8 BOM

    result = parse(str(path))
    assert result.ok, result.error
    rf = result.roster_file
    assert rf.metadata.tier == "2a"
    assert rf.metadata.file_id == "domain/refactoring.md"
    assert rf.metadata.malformed_lines == ()
    entry = rf.entries[0]
    assert entry.fields["canonical-name"] == "Jane Roe"
    assert entry.fields["citation-aliases"] == ("Roe",)
    assert entry.malformed_lines == ()
    # The BOM must be stripped, not leak into the first parsed field value.
    assert "﻿" not in rf.metadata.tier
    assert "﻿" not in entry.fields["canonical-name"]


def test_parse_role_keeps_deeper_subheadings(tmp_path):
    """A `### Role` slot containing a `####` sub-heading keeps the deeper
    content — only a heading of depth 1–3 ends the slot (ADR-101: role prose
    is not constrained at the parser level)."""
    content = (
        "## X\n\n"
        "### Role\n\n"
        "Intro paragraph.\n\n"
        "#### Detail\n\n"
        "Deeper paragraph that must NOT be truncated.\n"
    )
    entry = parse(_write(tmp_path, content)).roster_file.entries[0]
    assert entry.role_present is True
    assert "Intro paragraph." in entry.role_text
    assert "#### Detail" in entry.role_text
    assert "must NOT be truncated" in entry.role_text


def test_parse_heading_inside_fence_not_an_entry(tmp_path):
    """A `## ` line inside a fenced code block in role prose is fenced
    content, not a new entry boundary — one entry, not two."""
    content = (
        "## Real Entry\n\n"
        f"{_F}roster-entry\n"
        'canonical-name: "X"\n'
        f"{_F}\n\n"
        "### Role\n\n"
        f"{_F}\n"
        "## Not A Heading — this is fenced code\n"
        f"{_F}\n"
    )
    result = parse(_write(tmp_path, content))
    assert result.ok
    assert len(result.roster_file.entries) == 1
    entry = result.roster_file.entries[0]
    assert entry.display_heading == "Real Entry"
    assert entry.role_present is True
    # The fenced `##` line is code, not a heading — and the fenced span is
    # stripped from the body, so it does not leak into role_text either.
    assert "Not A Heading" not in entry.role_text


def test_parse_fenced_table_not_captured_as_score_table(tmp_path):
    """A pipe-delimited table inside a fenced code block in role prose is
    example content, not a score table — only the real (unfenced) table is
    captured, so the validator gets no spurious SCH-6 violation."""
    content = (
        "## X\n\n"
        f"{_F}roster-entry\n"
        'canonical-name: "X"\n'
        f"{_F}\n\n"
        "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
        "|-----------|-------------|---------|----------|----------|----------------|\n"
        "| 5 | 5 | 5 | 5 | 5 | Canonical |\n\n"
        "### Role\n\n"
        "Example of a bad table:\n\n"
        f"{_F}\n"
        "| Wrong | Columns |\n"
        "|-------|---------|\n"
        "| a | b |\n"
        f"{_F}\n"
    )
    entry = parse(_write(tmp_path, content)).roster_file.entries[0]
    assert len(entry.score_tables) == 1
    assert entry.score_tables[0].columns[0] == "Authority"


def test_expert_entry_fields_is_read_only(tmp_path):
    """`ExpertEntry.fields` is a read-only mapping — a consumer cannot mutate
    a frozen entry through its dict."""
    entry = parse(_write(tmp_path, _WELL_FORMED)).roster_file.entries[0]
    with pytest.raises(TypeError):
        entry.fields["canonical-name"] = "tampered"  # type: ignore[index]


def test_parse_indented_fence(tmp_path):
    """An indented `roster-entry` fence (open and close) parses — the two
    fence detectors (`_iter_unfenced` and `_parse_one_entry`) agree on
    leading whitespace (code-review-021 I-1)."""
    content = (
        "## Indented Expert\n\n"
        f"  {_F}roster-entry\n"
        '  canonical-name: "Indented Expert"\n'
        f"  {_F}\n\n"
        "### Role\n\nRole prose.\n"
    )
    result = parse(_write(tmp_path, content, "indented.md"))
    assert result.ok, result.error
    entry = result.roster_file.entries[0]
    assert entry.metadata_present is True
    assert entry.fields["canonical-name"] == "Indented Expert"


def test_parse_long_field_values(tmp_path):
    """Realistic-fixture variant (TDD-3, parsing domain — very long fields):
    a 600-char scalar and a 300-char alias item parse intact; a runaway
    unquoted line (a paste that drops the closing quote) is captured as a
    malformed line, not silently truncated (code-review-021 I-3)."""
    long_name = "Dr " + "Verbose " * 80 + "Name"  # ~640 chars
    long_alias = "x" * 300
    content = (
        f"## Long\n\n{_F}roster-entry\n"
        f'canonical-name: "{long_name}"\n'
        f'citation-aliases: ["{long_alias}"]\n'
        'preferred-citation: "say "unterminated\n'  # runaway — embedded quote
        f"{_F}\n"
    )
    result = parse(_write(tmp_path, content, "long.md"))
    assert result.ok
    entry = result.roster_file.entries[0]
    assert entry.fields["canonical-name"] == long_name
    assert entry.fields["citation-aliases"] == (long_alias,)
    assert len(entry.malformed_lines) == 1
    assert "unterminated" in entry.malformed_lines[0]


def test_parse_latin1_encoded_file(tmp_path):
    """Realistic-fixture variant (TDD-3, parsing domain — mixed encodings): a
    file saved in Latin-1 with an accented expert name is reported as
    `unparseable` with an actionable message, not partially decoded
    (code-review-021 I-4)."""
    path = tmp_path / "latin1.md"
    body = f'## Rémi Müller\n\n{_F}roster-entry\ncanonical-name: "Rémi Müller"\n{_F}\n'
    path.write_bytes(body.encode("latin-1"))
    result = parse(str(path))
    assert not result.ok
    assert "UTF-8" in result.error


def test_parse_two_fenced_blocks_in_role_prose(tmp_path):
    """Two separate fenced code blocks in one entry's role prose are both
    stripped from the body — `_iter_unfenced` tracks open/close across
    multiple fences (code-review-021 M-4)."""
    content = (
        "## Two Fences\n\n"
        f"{_F}roster-entry\n"
        'canonical-name: "Two Fences"\n'
        f"{_F}\n\n"
        "### Role\n\n"
        "First example:\n\n"
        f"{_F}\n## Fenced One\n{_F}\n\n"
        "Second example:\n\n"
        f"{_F}\n## Fenced Two\n{_F}\n\n"
        "Closing prose.\n"
    )
    result = parse(_write(tmp_path, content, "twofences.md"))
    assert result.ok
    assert len(result.roster_file.entries) == 1
    role = result.roster_file.entries[0].role_text
    assert "Fenced One" not in role
    assert "Fenced Two" not in role
    assert "Closing prose." in role


# --- P38-C10 — preamble + source-work prose capture (roster-format ADR-305) --


def test_parse_captures_file_preamble(tmp_path):
    """The file preamble — the `# <title>` H1 and any pre-`##` prose — is
    captured verbatim into `RosterFile.preamble`, stripped (P38-C10)."""
    result = parse(_write(tmp_path, _WELL_FORMED))
    assert result.ok
    assert result.roster_file.preamble == "# Refactoring — Domain Specialist"


def test_parse_no_preamble_is_empty(tmp_path):
    """A file whose body opens directly with a `## ` entry heading — no
    pre-`##` content — has an empty preamble (P38-C10)."""
    content = (
        '---\ntier: "2a"\nfile-id: "domain/x.md"\nactivation-signal: "x"\n---\n\n'
        f'## X\n\n{_F}roster-entry\ncanonical-name: "X"\n{_F}\n'
    )
    result = parse(_write(tmp_path, content, "nopreamble.md"))
    assert result.ok
    assert result.roster_file.preamble == ""


def test_parse_captures_source_work_prose(tmp_path):
    """The source-work prose — the `**Sources:**` region between the
    roster-entry block and the first score table — is captured verbatim into
    `ExpertEntry.source_work_text`, stripped (P38-C10)."""
    content = (
        '---\ntier: "2a"\nfile-id: "domain/x.md"\nactivation-signal: "x"\n---\n\n'
        "# X — Domain Specialist\n\n"
        "## Martin Fowler\n\n"
        f'{_F}roster-entry\ncanonical-name: "Martin Fowler"\n{_F}\n\n'
        "**Sources:**\n- Fowler, *Refactoring* (2018)\n\n"
        "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
        "|---|---|---|---|---|---|\n"
        "| 5 | 5 | 5 | 5 | 5 | Canonical |\n\n"
        "### Role\n\nFowler grounds refactoring reviews.\n"
    )
    result = parse(_write(tmp_path, content, "sourcework.md"))
    assert result.ok
    entry = result.roster_file.entries[0]
    assert entry.source_work_text == ("**Sources:**\n- Fowler, *Refactoring* (2018)")


def test_parse_no_source_work_prose_is_empty(tmp_path):
    """An entry whose roster-entry block is followed directly by its score
    tables has an empty source-work slot (P38-C10)."""
    result = parse(_write(tmp_path, _WELL_FORMED))
    assert result.ok
    assert result.roster_file.entries[0].source_work_text == ""


def test_parse_realistic_preamble_and_source_work(tmp_path):
    """TDD-3 realistic variant (parsing domain): a multi-line preamble
    (H1 + a paragraph) and a multi-line source-work block with an italic
    work-title span — the migrated-roster shape the happy-path fixtures omit."""
    content = (
        '---\ntier: "2a"\nfile-id: "domain/x.md"\nactivation-signal: "x"\n---\n\n'
        "# X — Domain Specialist\n\n"
        "Tier 2a reference. Experts grounding domain X reviews.\n\n"
        "## Martin Fowler\n\n"
        f'{_F}roster-entry\ncanonical-name: "Martin Fowler"\n{_F}\n\n'
        "**Sources:**\n"
        "- Fowler, *Refactoring*, 2nd ed. (2018)\n"
        "- Fowler, *Patterns of Enterprise Application Architecture* (2002)\n\n"
        "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
        "|---|---|---|---|---|---|\n"
        "| 5 | 5 | 5 | 5 | 5 | Canonical |\n\n"
        "### Role\n\nFowler grounds refactoring reviews.\n"
    )
    result = parse(_write(tmp_path, content, "realistic.md"))
    assert result.ok
    rf = result.roster_file
    assert rf.preamble == (
        "# X — Domain Specialist\n\n"
        "Tier 2a reference. Experts grounding domain X reviews."
    )
    assert "Patterns of Enterprise Application Architecture" in (
        rf.entries[0].source_work_text
    )
