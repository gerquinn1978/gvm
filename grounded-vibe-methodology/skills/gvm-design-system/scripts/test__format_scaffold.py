"""Tests for `_format_scaffold.py` — the shared full-machine-readability
scaffolding (pattern-and-scaffolding ADR-102/103/104/106, §4.1).

P37-C01 scope: descriptor types, the `Violation` model, `ParsedDocument`, the
`UnparseableFileError` exception, the `parse_document` unparseable gate, and the
`check_section_presence_and_order` generic checker.

P38-C01 scope (added below): the remaining three generic checkers
(`check_table_column_sets`, `check_prose_slot_frames`,
`check_conditional_sections`) and the `archive_and_start_fresh` helper (ADR-106).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from _schema import SchemaTooNewError, UnknownArtefactError
from _format_scaffold import (
    ColumnSet,
    ParsedDocument,
    ParsedSection,
    ParsedTable,
    ProseSlot,
    Schema,
    Section,
    SectionKind,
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
from _format_scaffold import _non_colliding_archive_path

# --------------------------------------------------------------------------
# Fixtures — `calibration` is a registered artefact in `_schema.py`
# (CURRENT_SCHEMA_VERSIONS), so it is a valid `artefact_name` for the gate.
# --------------------------------------------------------------------------

_GOOD_FILE = """\
---
schema_version: 1
---

## Score History

| Round | Date | Verdict |
|-------|------|---------|
| 127 | 2026-05-18 | Build with caveats |

## Dimension Benchmarks

Some prose for the benchmarks section.

## Anchor Examples

### accuracy

An anchor for the accuracy dimension.
"""


def _write(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def _schema(*sections: Section) -> Schema:
    return Schema(artefact_name="calibration", sections=tuple(sections))


# --------------------------------------------------------------------------
# Enums
# --------------------------------------------------------------------------


def test_section_kind_is_str_enum():
    assert SectionKind.TABULAR == "tabular"
    assert SectionKind.PROSE_SLOT == "prose_slot"
    assert SectionKind.CONDITIONAL == "conditional"
    assert isinstance(SectionKind.TABULAR, str)


def test_violation_kind_closed_at_two_values():
    assert ViolationKind.UNPARSEABLE == "unparseable"
    assert ViolationKind.SCHEMA_VIOLATION == "schema_violation"
    assert {k.value for k in ViolationKind} == {"unparseable", "schema_violation"}


# --------------------------------------------------------------------------
# Descriptor types — frozen dataclasses
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "instance",
    [
        ColumnSet(headers=("A", "B")),
        ProseSlot(required_sub_labels=("accuracy",)),
        Section(heading="X", position=0, kind=SectionKind.TABULAR),
        Schema(artefact_name="calibration", sections=()),
        Violation(
            kind=ViolationKind.SCHEMA_VIOLATION,
            code="R2-CAL-2",
            file_path="cal.md",
            message="missing",
        ),
    ],
)
def test_descriptor_types_are_frozen(instance):
    field_name = dataclasses.fields(instance)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(instance, field_name, "mutated")


def test_prose_slot_has_no_heading_or_position_field():
    names = {f.name for f in dataclasses.fields(ProseSlot)}
    assert "heading" not in names
    assert "position" not in names
    assert names == {"required_sub_labels"}


def test_section_optional_descriptor_fields_default_to_none():
    s = Section(heading="X", position=0, kind=SectionKind.PROSE_SLOT)
    assert s.columns is None
    assert s.prose_slot is None
    assert s.condition is None


def test_violation_location_defaults_to_empty():
    v = Violation(
        kind=ViolationKind.UNPARSEABLE,
        code="R2-CAL-9",
        file_path="cal.md",
        message="file is unparseable",
    )
    assert v.location == ""


# --------------------------------------------------------------------------
# parse_document — the happy path
# --------------------------------------------------------------------------


def test_parse_document_reads_sections_in_order(tmp_path):
    doc = parse_document(_write(tmp_path / "cal.md", _GOOD_FILE), "calibration")
    assert isinstance(doc, ParsedDocument)
    assert [s.heading for s in doc.sections] == [
        "Score History",
        "Dimension Benchmarks",
        "Anchor Examples",
    ]
    assert [s.position for s in doc.sections] == [0, 1, 2]


def test_parse_document_captures_frontmatter_and_version(tmp_path):
    doc = parse_document(_write(tmp_path / "cal.md", _GOOD_FILE), "calibration")
    assert doc.schema_version == 1
    assert "schema_version" not in doc.frontmatter
    assert str(doc.file_path).endswith("cal.md")


def test_parse_document_parses_a_section_table(tmp_path):
    doc = parse_document(_write(tmp_path / "cal.md", _GOOD_FILE), "calibration")
    score_history = doc.sections[0]
    assert score_history.table is not None
    assert isinstance(score_history.table, ParsedTable)
    assert score_history.table.headers == ("Round", "Date", "Verdict")
    assert score_history.table.rows == (("127", "2026-05-18", "Build with caveats"),)


def test_parse_document_section_without_table_has_none(tmp_path):
    doc = parse_document(_write(tmp_path / "cal.md", _GOOD_FILE), "calibration")
    benchmarks = doc.sections[1]
    assert benchmarks.table is None
    assert "prose for the benchmarks" in benchmarks.body


def test_parse_document_ignores_level_three_headings(tmp_path):
    """`### accuracy` is a sub-block of Anchor Examples, not its own section."""
    doc = parse_document(_write(tmp_path / "cal.md", _GOOD_FILE), "calibration")
    assert "accuracy" not in [s.heading for s in doc.sections]
    anchors = doc.sections[2]
    assert "### accuracy" in anchors.body


# --------------------------------------------------------------------------
# parse_document — the unparseable gate
# --------------------------------------------------------------------------


def test_parse_document_no_frontmatter_is_unparseable(tmp_path):
    bad = _write(tmp_path / "cal.md", "## Score History\n\nno frontmatter here\n")
    with pytest.raises(UnparseableFileError):
        parse_document(bad, "calibration")


def test_parse_document_missing_schema_version_is_unparseable(tmp_path):
    bad = _write(tmp_path / "cal.md", "---\ntitle: x\n---\n\n## Score History\n")
    with pytest.raises(UnparseableFileError):
        parse_document(bad, "calibration")


def test_parse_document_missing_file_is_unparseable(tmp_path):
    with pytest.raises(UnparseableFileError):
        parse_document(tmp_path / "does-not-exist.md", "calibration")


def test_parse_document_non_utf8_is_unparseable(tmp_path):
    bad = tmp_path / "cal.md"
    bad.write_bytes(b"\xff\xfe\x00binary not text\x00")
    with pytest.raises(UnparseableFileError):
        parse_document(bad, "calibration")


def test_parse_document_empty_body_parses_to_zero_sections(tmp_path):
    """Frontmatter-only file is parseable markdown — it is *not* unparseable;
    its emptiness surfaces as missing-section violations downstream."""
    doc = parse_document(
        _write(tmp_path / "cal.md", "---\nschema_version: 1\n---\n"), "calibration"
    )
    assert doc.sections == ()


def test_parse_document_schema_too_new_propagates_unwrapped(tmp_path):
    """A structurally sound file from a *newer* schema version is NOT
    unparseable — `SchemaTooNewError` propagates unwrapped so the file is never
    routed to ADR-106 archive-and-start-fresh and destroyed. (Deliberate
    contract — see `parse_document` docstring.)"""
    too_new = _write(
        tmp_path / "cal.md", "---\nschema_version: 99\n---\n\n## Score History\n"
    )
    with pytest.raises(SchemaTooNewError):
        parse_document(too_new, "calibration")


def test_parse_document_unknown_artefact_propagates_unwrapped(tmp_path):
    """An unregistered `artefact_name` is a call-site programming error, not a
    file defect — `UnknownArtefactError` propagates loudly, never swallowed as
    `UnparseableFileError`. (Deliberate contract — see `parse_document` docstring.)"""
    good = _write(tmp_path / "cal.md", _GOOD_FILE)
    with pytest.raises(UnknownArtefactError):
        parse_document(good, "not_a_registered_artefact")


# --------------------------------------------------------------------------
# parse_document — TDD-3 realistic-fixture variant (parsing domain, catalogue #4)
# --------------------------------------------------------------------------


def test_parse_document_realistic_fixture_crlf_padding_unicode(tmp_path):
    """Realistic parsing input: CRLF endings, trailing whitespace on headings,
    a table separator with alignment colons and irregular cell padding, and
    unicode in a section body. The gate must still recognise the structure."""
    realistic = (
        "---\r\n"
        "schema_version: 1\r\n"
        "---\r\n"
        "\r\n"
        "## Score History   \r\n"
        "\r\n"
        "|  Round | Date       |   Verdict        |\r\n"
        "|:------:|:-----------|-----------------:|\r\n"
        "|  127   | 2026-05-18 | Build — caveats ✓|\r\n"
        "\r\n"
        "## Dimension Benchmarks\t\r\n"
        "\r\n"
        "Prose with unicode — naïve café résumé ✓ and an em-dash —.\r\n"
    )
    bad_path = tmp_path / "cal.md"
    bad_path.write_bytes(realistic.encode("utf-8"))
    doc = parse_document(bad_path, "calibration")
    assert [s.heading for s in doc.sections] == [
        "Score History",
        "Dimension Benchmarks",
    ]
    table = doc.sections[0].table
    assert table is not None
    assert table.headers == ("Round", "Date", "Verdict")
    assert table.rows == (("127", "2026-05-18", "Build — caveats ✓"),)
    assert "naïve café résumé" in doc.sections[1].body


# --------------------------------------------------------------------------
# check_section_presence_and_order — the one P37-C01 checker
# --------------------------------------------------------------------------


def _doc(*headings: str) -> ParsedDocument:
    sections = tuple(
        ParsedSection(heading=h, position=i, body="", table=None)
        for i, h in enumerate(headings)
    )
    return ParsedDocument(
        file_path="cal.md", schema_version=2, frontmatter={}, sections=sections
    )


def test_all_sections_present_in_order_is_clean():
    schema = _schema(
        Section(heading="Score History", position=0, kind=SectionKind.TABULAR),
        Section(
            heading="Dimension Benchmarks", position=1, kind=SectionKind.PROSE_SLOT
        ),
    )
    doc = _doc("Score History", "Dimension Benchmarks")
    assert check_section_presence_and_order(schema, doc) == ()


def test_missing_mandatory_section_is_a_violation():
    schema = _schema(
        Section(heading="Score History", position=0, kind=SectionKind.TABULAR),
        Section(
            heading="Dimension Benchmarks", position=1, kind=SectionKind.PROSE_SLOT
        ),
    )
    doc = _doc("Score History")  # Dimension Benchmarks absent
    violations = check_section_presence_and_order(schema, doc)
    assert len(violations) == 1
    v = violations[0]
    assert v.kind == ViolationKind.SCHEMA_VIOLATION
    assert "Dimension Benchmarks" in v.message
    assert v.location == "Dimension Benchmarks"
    assert v.file_path == "cal.md"


def test_section_out_of_canonical_order_is_a_violation():
    schema = _schema(
        Section(
            heading="Dimension Benchmarks", position=0, kind=SectionKind.PROSE_SLOT
        ),
        Section(heading="Anchor Examples", position=1, kind=SectionKind.PROSE_SLOT),
    )
    doc = _doc("Anchor Examples", "Dimension Benchmarks")  # swapped
    violations = check_section_presence_and_order(schema, doc)
    assert len(violations) == 1
    assert violations[0].kind == ViolationKind.SCHEMA_VIOLATION
    assert "Anchor Examples" in violations[0].message
    assert "order" in violations[0].message.lower()
    # the message names the canonical predecessor, not the last-accepted section
    assert "Dimension Benchmarks" in violations[0].message


def test_section_order_check_uses_strict_inequality_on_last_index():
    """F-05 audit-pin — the order checker uses strict `<` and `>` against
    `last_index`. `index == last_index` is structurally unreachable because
    `first_index` is keyed by heading and `setdefault` ensures every
    canonical section maps to a *distinct* document index (a duplicate
    heading collapses to its first occurrence). The strict inequality is
    therefore deliberate and the equality branch is dead code by
    construction. This test pins the strict-inequality contract by
    exercising the two adjacent reachable cases: the immediate predecessor
    (smaller index → ordered) and the immediate successor (larger index →
    advances `last_index`)."""
    schema = _schema(
        Section(heading="Alpha", position=0, kind=SectionKind.PROSE_SLOT),
        Section(heading="Beta", position=1, kind=SectionKind.PROSE_SLOT),
    )
    # Sections in canonical order — clean.
    assert check_section_presence_and_order(schema, _doc("Alpha", "Beta")) == ()
    # Sections swapped — strict `<` fires the violation.
    violations = check_section_presence_and_order(schema, _doc("Beta", "Alpha"))
    assert len(violations) == 1
    assert violations[0].code == "SECTION-ORDER"


def test_conditional_section_absent_is_not_a_violation():
    schema = _schema(
        Section(heading="Score History", position=0, kind=SectionKind.TABULAR),
        Section(
            heading="Dual-Review Metadata",
            position=1,
            kind=SectionKind.CONDITIONAL,
            condition="present only on calibration rounds 3+",
        ),
    )
    doc = _doc("Score History")  # conditional section absent — clean
    assert check_section_presence_and_order(schema, doc) == ()


def test_conditional_section_present_participates_in_order_check():
    schema = _schema(
        Section(heading="Score History", position=0, kind=SectionKind.TABULAR),
        Section(
            heading="Dual-Review Metadata",
            position=1,
            kind=SectionKind.CONDITIONAL,
            condition="rounds 3+",
        ),
    )
    doc = _doc("Dual-Review Metadata", "Score History")  # conditional out of order
    violations = check_section_presence_and_order(schema, doc)
    assert len(violations) == 1
    assert "Score History" in violations[0].message


def test_missing_and_misordered_reported_independently():
    schema = _schema(
        Section(heading="A", position=0, kind=SectionKind.TABULAR),
        Section(heading="B", position=1, kind=SectionKind.PROSE_SLOT),
        Section(heading="C", position=2, kind=SectionKind.PROSE_SLOT),
    )
    doc = _doc("C", "A")  # B missing; C before A
    violations = check_section_presence_and_order(schema, doc)
    messages = " | ".join(v.message for v in violations)
    assert "B" in messages
    assert "C" in messages
    assert len(violations) == 2


# ==========================================================================
# P38-C01 — check_table_column_sets
# ==========================================================================


def _tabular_doc(
    heading: str, headers: tuple[str, ...], rows: tuple[tuple[str, ...], ...] = ()
) -> ParsedDocument:
    section = ParsedSection(
        heading=heading,
        position=0,
        body="",
        table=ParsedTable(headers=headers, rows=rows),
    )
    return ParsedDocument(
        file_path="cal.md", schema_version=2, frontmatter={}, sections=(section,)
    )


def test_table_column_set_matching_headers_is_clean():
    schema = _schema(
        Section(
            heading="Score History",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=("Round", "Date", "Verdict")),
        )
    )
    doc = _tabular_doc("Score History", ("Round", "Date", "Verdict"))
    assert check_table_column_sets(schema, doc) == ()


def test_table_column_set_deviant_header_is_a_violation():
    schema = _schema(
        Section(
            heading="Score History",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=("Round", "Date", "Verdict")),
        )
    )
    doc = _tabular_doc("Score History", ("Round", "When", "Verdict"))
    violations = check_table_column_sets(schema, doc)
    assert len(violations) == 1
    assert violations[0].kind == ViolationKind.SCHEMA_VIOLATION
    assert "Date" in violations[0].message
    assert "When" in violations[0].message
    assert violations[0].location == "Score History"


def test_table_column_set_extra_column_is_a_violation():
    schema = _schema(
        Section(
            heading="T",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=("A", "B")),
        )
    )
    doc = _tabular_doc("T", ("A", "B", "C"))  # one column too many
    violations = check_table_column_sets(schema, doc)
    assert len(violations) == 1
    assert "C" in violations[0].message


def test_table_column_set_columns_none_is_skipped():
    """The P37-C02 walking-skeleton schema leaves Score History `columns=None`
    until P38-C03 — a tabular section without a `ColumnSet` is not checkable."""
    schema = _schema(
        Section(heading="Score History", position=0, kind=SectionKind.TABULAR)
    )
    doc = _tabular_doc("Score History", ("anything", "at", "all"))
    assert check_table_column_sets(schema, doc) == ()


def test_table_column_set_missing_table_is_a_broken_frame():
    schema = _schema(
        Section(
            heading="Score History",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=("Round", "Date")),
        )
    )
    doc = ParsedDocument(
        file_path="cal.md",
        schema_version=2,
        frontmatter={},
        sections=(
            ParsedSection(
                heading="Score History", position=0, body="prose only", table=None
            ),
        ),
    )
    violations = check_table_column_sets(schema, doc)
    assert len(violations) == 1
    assert "table" in violations[0].message.lower()
    assert violations[0].location == "Score History"


def test_table_column_set_absent_section_is_skipped():
    """An absent section is the presence-and-order checker's job — the
    column-set checker does not double-report it."""
    schema = _schema(
        Section(
            heading="Score History",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=("Round",)),
        )
    )
    doc = ParsedDocument(
        file_path="cal.md", schema_version=2, frontmatter={}, sections=()
    )
    assert check_table_column_sets(schema, doc) == ()


def test_table_column_set_realistic_fixture_padding_unicode(tmp_path):
    """TDD-3 realistic fixture (parsing domain, catalogue #4): a real table
    authored with irregular cell padding, trailing whitespace, alignment
    colons, and a unicode header. `parse_document` trims cells, so the
    column-set checker must still match a clean `ColumnSet`."""
    body = (
        "---\nschema_version: 1\n---\n\n"
        "## Score History\n\n"
        "|  Round  | Dåte       |  Verdict |  \n"
        "|:-------:|------------|---------:|\n"
        "| 127     | 2026-05-18 | caveats  |\n"
    )
    doc = parse_document(_write(tmp_path / "cal.md", body), "calibration")
    schema = _schema(
        Section(
            heading="Score History",
            position=0,
            kind=SectionKind.TABULAR,
            columns=ColumnSet(headers=("Round", "Dåte", "Verdict")),
        )
    )
    assert check_table_column_sets(schema, doc) == ()


# ==========================================================================
# P38-C01 — check_prose_slot_frames
# ==========================================================================


def _prose_doc(heading: str, body: str) -> ParsedDocument:
    return ParsedDocument(
        file_path="cal.md",
        schema_version=2,
        frontmatter={},
        sections=(ParsedSection(heading=heading, position=0, body=body, table=None),),
    )


def test_prose_slot_frame_all_sub_labels_present_is_clean():
    schema = _schema(
        Section(
            heading="Anchor Examples",
            position=0,
            kind=SectionKind.PROSE_SLOT,
            prose_slot=ProseSlot(required_sub_labels=("accuracy", "depth")),
        )
    )
    doc = _prose_doc("Anchor Examples", "### accuracy\n\nfoo\n\n### depth\n\nbar\n")
    assert check_prose_slot_frames(schema, doc) == ()


def test_prose_slot_frame_missing_sub_label_is_a_violation():
    schema = _schema(
        Section(
            heading="Anchor Examples",
            position=0,
            kind=SectionKind.PROSE_SLOT,
            prose_slot=ProseSlot(required_sub_labels=("accuracy", "depth")),
        )
    )
    doc = _prose_doc("Anchor Examples", "### accuracy\n\nfoo\n")  # depth absent
    violations = check_prose_slot_frames(schema, doc)
    assert len(violations) == 1
    assert violations[0].kind == ViolationKind.SCHEMA_VIOLATION
    assert "depth" in violations[0].message
    assert violations[0].location == "Anchor Examples"


def test_prose_slot_frame_required_sub_labels_none_is_skipped():
    schema = _schema(
        Section(
            heading="Anchor Examples",
            position=0,
            kind=SectionKind.PROSE_SLOT,
            prose_slot=ProseSlot(required_sub_labels=None),
        )
    )
    doc = _prose_doc("Anchor Examples", "no sub-blocks at all\n")
    assert check_prose_slot_frames(schema, doc) == ()


def test_prose_slot_frame_prose_slot_none_is_skipped():
    schema = _schema(
        Section(heading="Anchor Examples", position=0, kind=SectionKind.PROSE_SLOT)
    )
    doc = _prose_doc("Anchor Examples", "anything\n")
    assert check_prose_slot_frames(schema, doc) == ()


def test_prose_slot_frame_body_text_is_never_checked():
    """§6: the prose beneath each `### label` is unconstrained free text —
    unicode and markdown specials are accepted; only the `### label` heading
    presence is verified."""
    schema = _schema(
        Section(
            heading="Anchor Examples",
            position=0,
            kind=SectionKind.PROSE_SLOT,
            prose_slot=ProseSlot(required_sub_labels=("accuracy",)),
        )
    )
    doc = _prose_doc(
        "Anchor Examples",
        "### accuracy\n\n| naïve | café — ✓ | <html> &amp;\n",
    )
    assert check_prose_slot_frames(schema, doc) == ()


# ==========================================================================
# P38-C01 — check_conditional_sections
# ==========================================================================


def test_conditional_section_absent_is_clean():
    schema = _schema(
        Section(
            heading="Dual-Review Metadata",
            position=0,
            kind=SectionKind.CONDITIONAL,
            condition="present only on calibration rounds 3+",
        )
    )
    doc = ParsedDocument(
        file_path="cal.md", schema_version=2, frontmatter={}, sections=()
    )
    assert check_conditional_sections(schema, doc) == ()


def test_conditional_section_present_with_content_is_clean():
    schema = _schema(
        Section(
            heading="Dual-Review Metadata",
            position=0,
            kind=SectionKind.CONDITIONAL,
            condition="rounds 3+",
        )
    )
    doc = _prose_doc("Dual-Review Metadata", "Reviewed by two panels on 2026-05-18.\n")
    assert check_conditional_sections(schema, doc) == ()


def test_conditional_section_present_but_empty_is_malformed():
    """Interpretation of the under-specified ADR-106/§6 "malformed present
    conditional": a present conditional section with an empty / whitespace-only
    body carries no content — the only structural malformation the scaffolding
    can detect without a per-conditional descriptor."""
    schema = _schema(
        Section(
            heading="Dual-Review Metadata",
            position=0,
            kind=SectionKind.CONDITIONAL,
            condition="rounds 3+",
        )
    )
    doc = _prose_doc("Dual-Review Metadata", "   \n\t\n")
    violations = check_conditional_sections(schema, doc)
    assert len(violations) == 1
    assert violations[0].kind == ViolationKind.SCHEMA_VIOLATION
    assert violations[0].location == "Dual-Review Metadata"


# ==========================================================================
# P38-C01 — archive_and_start_fresh (ADR-106)
# ==========================================================================


def test_archive_and_start_fresh_renames_then_writes(tmp_path):
    target = tmp_path / "cal.md"
    target.write_text("original broken content", encoding="utf-8")

    def write_fresh(p: Path) -> None:
        p.write_text("fresh minimal file", encoding="utf-8")

    archive = archive_and_start_fresh(target, write_fresh)

    assert archive != target
    assert archive.exists()
    assert archive.read_text(encoding="utf-8") == "original broken content"
    assert target.exists()
    assert target.read_text(encoding="utf-8") == "fresh minimal file"


def test_archive_and_start_fresh_propagates_callable_error_no_rollback(tmp_path):
    """ADR-106 error contract: the rename happens first; if the injected
    serialiser raises, the helper does NOT roll back and does NOT swallow —
    the original is intact under the archive name and fully recoverable."""
    target = tmp_path / "cal.md"
    target.write_text("original broken content", encoding="utf-8")

    def failing_write(p: Path) -> None:
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        archive_and_start_fresh(target, failing_write)

    # The original was renamed away — no rollback.
    assert not target.exists()
    # ...but it is not lost: exactly one archive carries the original content.
    archives = [p for p in tmp_path.iterdir() if p.name != "cal.md"]
    assert len(archives) == 1
    assert archives[0].read_text(encoding="utf-8") == "original broken content"


def test_non_colliding_archive_path_avoids_an_existing_archive(tmp_path):
    """The archive name is non-colliding (§6): a second archive within the
    same timestamp second falls through to a counter-suffixed name rather than
    `os.replace`-clobbering the first archive."""
    target = tmp_path / "cal.md"
    target.write_text("x", encoding="utf-8")

    first = _non_colliding_archive_path(target, stamp="20260518120000")
    assert first == tmp_path / "cal.md.20260518120000.bak"

    first.write_text("first archive occupies the slot", encoding="utf-8")
    second = _non_colliding_archive_path(target, stamp="20260518120000")
    assert second != first
    assert not second.exists()
    # Pin the counter-suffix scheme so a regression that reshaped it is caught.
    assert second == tmp_path / "cal.md.20260518120000.1.bak"
