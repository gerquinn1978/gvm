"""Tests for `_roster_validator.py` — `validate_file` / `validate_cli` /
`validate_roster`.

P30-C03 built the validation walking skeleton (MVP-1): the parse step plus the
per-entry required-field checks, and the outside-in CLI acceptance test
(`test_validate_cli_acceptance`).

P31-C01 extends `validate_file` with the remaining structural checks: the
file-level metadata block (STR-1), the `activation-signal` tier rule (STR-1),
score-table column sets (SCH-6), `score-tables-ref` syntax + ADR-106
path-traversal containment (SCH-7 / VAL-2 `[SECURITY]`), the `### Role` slot
(SCH-8), and the primary-vs-secondary score-table rule (SCH-7). The fixtures
below were updated for P31-C01: a roster file that is "clean" now also carries
its score tables — the P30-C03 fixtures were clean only under the narrower
P30-C03 check subset.

P31-C02 adds the whole-roster `validate_roster` entry point — canonical-name
uniqueness (SCH-1) and cross-reference resolution (VAL-2). P32-C02 adds the
`validate_roster` collision tests — alias collision (VAL-3) and preferred-form
collision (CIT-6), wired via `_citation_resolver.detect_collisions`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _format_scaffold import ViolationKind
from _roster_index import MARKER_END, generate_index
from _roster_schema import CollisionAdvisory
from _roster_validator import (
    find_primary_entry,
    roster_file_paths,
    start_fresh_roster,
    validate_cli,
    validate_file,
    validate_roster,
    write_fresh_roster,
)

_F = chr(96) * 3

# Canonical score tables (schema §4.3) — a primary entry carries both inline.
_EXPERT_TABLE = (
    "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
    "|---|---|---|---|---|---|\n"
    "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
)
_WORK_TABLE = (
    "| Specificity | Depth | Currency | Influence | Classification |\n"
    "|---|---|---|---|---|\n"
    "| 5 | 5 | 4 | 5 | Canonical |\n"
)

# A roster file fully clean under the P31-C01 checks: file-metadata block with
# tier + file-id + activation-signal (Tier 2a), one primary entry with all six
# required fields, both canonical score tables inline, and a non-empty
# `### Role` slot.
_CLEAN_ROSTER = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Fowler grounds refactoring reviews.
"""

# Same file with `classification` removed from the roster-entry block — a
# missing-required-field schema violation. The `classification: "Canonical"`
# match is the block line only; the score-table cells (`| ... | Canonical |`)
# do not match the replaced substring.
_BAD_ROSTER = _CLEAN_ROSTER.replace('classification: "Canonical"\n', "")


def _write(tmp_path: Path, content: str, name: str) -> str:
    # Flat write — `name` must be a bare filename. For a nested path
    # (`domain/x.md`), use `_write_tree` below, which creates parent dirs.
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return str(path)


def _secondary_roster(ref: str) -> str:
    """A Tier-2a roster file with one secondary entry whose `score-tables-ref`
    is ``ref`` — used to drive the SCH-7 / VAL-2 cross-reference checks."""
    return f"""---
tier: "2a"
file-id: "domain/mixed.md"
activation-signal: "mixed"
---

# Mixed — Domain Specialist

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring"]
score-tables-ref: "{ref}"
{_F}

### Role

Fowler grounds refactoring reviews in this file's domain context.
"""


# --- P30-C03 walking-skeleton tests (carried, fixtures updated) -----------


def test_validate_cli_acceptance(tmp_path, capsys):
    """Outside-in acceptance test (TDD-1): the CLI validates a roster file
    end-to-end — clean file exits 0, a schema violation exits 1 and is named
    in the output."""
    clean = _write(tmp_path, _CLEAN_ROSTER, "clean.md")
    rc = validate_cli([clean])
    out = capsys.readouterr().out
    assert rc == 0
    assert "clean.md" in out

    bad = _write(tmp_path, _BAD_ROSTER, "bad.md")
    rc = validate_cli([bad])
    out = capsys.readouterr().out
    assert rc == 1
    assert "schema_violation" in out
    assert "classification" in out


# --- P38-C10 outside-in acceptance test (TDD-1) ---------------------------
#
# The chunk closes the audit's file-preamble `gap` (R2-RST-3): the pre-`##`
# preamble region, when it carries non-blank content, must be FRAMED — it
# must lead with a `# <title>` H1, not arbitrary free text. The CLI is the
# user-facing surface; this test drives the parser preamble capture and the
# validator's roster-specific preamble-frame check end-to-end.

#: `_CLEAN_ROSTER` with its `# <title>` H1 preamble replaced by an unframed
#: free-text paragraph — currently clean (the preamble is discarded, unchecked),
#: an `R2-RST-3` violation after P38-C10.
_UNFRAMED_PREAMBLE_ROSTER = _CLEAN_ROSTER.replace(
    "# Refactoring — Domain Specialist",
    "This file lists the refactoring experts.",
)


def test_validate_cli_rejects_unframed_preamble(tmp_path, capsys):
    """Outside-in acceptance test (TDD-1, P38-C10 / R2-RST-3): `validate_cli`
    reports the file-preamble prose-frame gap — a roster file whose pre-`##`
    preamble carries free text not led by a `# <title>` H1 exits 1 with an
    `R2-RST-3` finding."""
    bad = _write(tmp_path, _UNFRAMED_PREAMBLE_ROSTER, "unframed.md")
    rc = validate_cli([bad])
    out = capsys.readouterr().out
    assert rc == 1
    assert "R2-RST-3" in out

    # A file whose preamble IS a `# ` H1 stays clean — the frame is satisfied.
    clean = _write(tmp_path, _CLEAN_ROSTER, "clean-preamble.md")
    rc = validate_cli([clean])
    assert rc == 0


def test_validate_file_clean(tmp_path):
    """A file clean under the full P31-C01 checks returns an empty tuple."""
    path = _write(tmp_path, _CLEAN_ROSTER, "clean.md")
    assert validate_file(path, str(tmp_path)) == ()


def test_validate_file_unparseable(tmp_path):
    """A file that does not parse yields exactly one `unparseable` violation
    and no `schema_violation` (ADR-105)."""
    path = _write(tmp_path, f'## X\n\n{_F}roster-entry\nx: "y"\n', "broken.md")
    violations = validate_file(path, str(tmp_path))
    assert len(violations) == 1
    assert violations[0].kind == "unparseable"
    assert violations[0].code == "VAL-1"


def test_validate_file_missing_roster_entry_block(tmp_path):
    """A `##` heading with no roster-entry block is a schema violation, and no
    field checks run on that entry. The file carries a valid metadata block so
    the only finding is the missing entry block."""
    content = (
        '---\ntier: "2a"\nfile-id: "domain/x.md"\nactivation-signal: "x"\n---\n\n'
        "## Unmigrated Expert\n\n### Role\n\nprose\n"
    )
    path = _write(tmp_path, content, "noblock.md")
    violations = validate_file(path, str(tmp_path))
    assert len(violations) == 1
    assert violations[0].kind == "schema_violation"
    assert violations[0].code == "SCH-NOBLOCK"
    assert "roster-entry block" in violations[0].message


def test_validate_file_malformed_line(tmp_path):
    """Each malformed metadata line is reported as its OWN schema violation —
    two junk lines yield two violations, not one collapsed report."""
    content = (
        f"## X\n\n{_F}roster-entry\n"
        'canonical-name: "X"\n'
        "this is junk\n"
        "so is this\n"
        f"{_F}\n"
    )
    path = _write(tmp_path, content, "malformed.md")
    violations = validate_file(path, str(tmp_path))
    malformed = [v for v in violations if v.code == "SCH-PARSE"]
    assert len(malformed) == 2
    assert all(
        v.kind == "schema_violation" and "malformed" in v.message for v in malformed
    )


def test_validate_file_missing_required_field(tmp_path):
    """An absent required field is named in a schema violation."""
    path = _write(tmp_path, _BAD_ROSTER, "bad.md")
    violations = validate_file(path, str(tmp_path))
    missing = [v for v in violations if "classification" in v.message]
    assert len(missing) == 1
    assert missing[0].kind == "schema_violation"
    assert missing[0].code == "SCH-4"


def test_validate_file_wrong_shape_field(tmp_path):
    """A list field supplied as a scalar (or vice versa) is a schema
    violation."""
    content = (
        f"## X\n\n{_F}roster-entry\n"
        'canonical-name: "X"\n'
        'preferred-citation: "X"\n'
        'citation-aliases: "X"\n'  # scalar — should be a list
        'tier: ["2a"]\n'  # list — should be a scalar
        'classification: "Canonical"\n'
        'activation-signals: ["a"]\n'
        f"{_F}\n"
    )
    path = _write(tmp_path, content, "shape.md")
    violations = validate_file(path, str(tmp_path))
    msgs = " ".join(v.message for v in violations)
    assert "citation-aliases" in msgs
    assert "tier" in msgs


def test_validate_file_bad_tier_and_classification(tmp_path):
    """`tier` / `classification` values outside the vocabulary are named."""
    content = (
        f"## X\n\n{_F}roster-entry\n"
        'canonical-name: "X"\n'
        'preferred-citation: "X"\n'
        'citation-aliases: ["X"]\n'
        'tier: "5"\n'  # not in {1,2a,2b,3}
        'classification: "Legendary"\n'  # not in the vocabulary
        'activation-signals: ["a"]\n'
        f"{_F}\n"
    )
    path = _write(tmp_path, content, "enum.md")
    violations = validate_file(path, str(tmp_path))
    codes = {v.code for v in violations}
    assert "SCH-3" in codes  # bad tier
    assert "SCH-4" in codes  # bad classification


def test_validate_file_empty_citation_aliases(tmp_path):
    """An empty `citation-aliases` list is a schema violation (SCH-2)."""
    content = (
        f"## X\n\n{_F}roster-entry\n"
        'canonical-name: "X"\n'
        'preferred-citation: "X"\n'
        "citation-aliases: []\n"
        'tier: "1"\n'
        'classification: "Canonical"\n'
        'activation-signals: ["always-active"]\n'
        f"{_F}\n"
    )
    path = _write(tmp_path, content, "empty.md")
    violations = validate_file(path, str(tmp_path))
    assert any(v.code == "SCH-2" for v in violations)


def test_validate_file_preferred_citation_not_a_member(tmp_path):
    """`preferred-citation` absent from `citation-aliases` is a CIT-1
    schema violation."""
    content = (
        f"## X\n\n{_F}roster-entry\n"
        'canonical-name: "X"\n'
        'preferred-citation: "Nope"\n'
        'citation-aliases: ["A", "B"]\n'
        'tier: "1"\n'
        'classification: "Canonical"\n'
        'activation-signals: ["always-active"]\n'
        f"{_F}\n"
    )
    path = _write(tmp_path, content, "member.md")
    violations = validate_file(path, str(tmp_path))
    member = [v for v in violations if v.code == "CIT-1"]
    assert len(member) == 1
    assert "Nope" in member[0].message


def test_validate_file_missing_path_raises(tmp_path):
    """A nonexistent path raises `FileNotFoundError` (propagated from parse)."""
    with pytest.raises(FileNotFoundError):
        validate_file(str(tmp_path / "absent.md"), str(tmp_path))


def test_validate_cli_nonexistent_file(tmp_path, capsys):
    """The CLI turns a missing-file `FileNotFoundError` into a clean error
    line and exit code 1 — no raw traceback reaches the user or the hook."""
    rc = validate_cli([str(tmp_path / "absent.md")])
    out = capsys.readouterr().out
    assert rc == 1
    assert "not found" in out


# NOTE (P38-C09 / ADR-304): the Round-1 `test_validate_cli_collision_flag_exits_zero`
# test was removed here. It patched `validate_file` to return a
# `collision_flag` violation, but under ADR-304 the single-file `validate_file`
# returns `tuple[Violation, ...]` over the scaffolding's closed two-kind
# `ViolationKind` (both kinds block) — collision detection is a whole-roster
# concern on `validate_roster`'s advisory channel, never on the single-file
# path. `validate_file` can no longer produce a non-blocking result, so the
# CLI's exit-0-with-violations branch is unreachable by construction. This is
# an ADR-304 consequence, recorded in the P38-C09 handover.


# --- P31-C01: STR-1 file-level metadata block -----------------------------


def test_validate_file_missing_metadata_block(tmp_path):
    """TC-STR-1-02 — a file with no `---` frontmatter block is a schema
    violation (`file-level metadata block missing`), not `unparseable`: the
    file parsed; it just lacks the block (ADR-105)."""
    content = (
        f"# Testing — Domain Specialist\n\n## X\n\n{_F}roster-entry\n"
        'canonical-name: "X"\n'
        'preferred-citation: "X"\n'
        'citation-aliases: ["X"]\n'
        'tier: "2a"\n'
        'classification: "Canonical"\n'
        'activation-signals: ["a"]\n'
        f"{_F}\n\n### Role\n\nprose\n"
    )
    path = _write(tmp_path, content, "nometa.md")
    violations = validate_file(path, str(tmp_path))
    meta = [v for v in violations if v.code == "STR-1"]
    assert len(meta) == 1
    assert meta[0].kind == "schema_violation"
    assert "file-level metadata block missing" in meta[0].message


def test_validate_file_malformed_frontmatter_line(tmp_path):
    """A frontmatter line matching no `key: \"value\"` form is its own STR-1
    schema violation — never silently skipped."""
    content = (
        "---\n"
        'tier: "2a"\n'
        'file-id: "domain/x.md"\n'
        'activation-signal: "x"\n'
        "this is junk frontmatter\n"
        "---\n\n# X\n"
    )
    path = _write(tmp_path, content, "malformedfm.md")
    violations = validate_file(path, str(tmp_path))
    junk = [v for v in violations if v.code == "STR-1" and "malformed" in v.message]
    assert len(junk) == 1


def test_validate_file_tier1_forbids_activation_signal(tmp_path):
    """A Tier-1 file carrying an `activation-signal` is a STR-1 schema
    violation — the field is forbidden, not merely optional, on Tier 1."""
    content = (
        "---\n"
        'tier: "1"\n'
        'file-id: "architecture-specialists.md"\n'
        'activation-signal: "spurious"\n'
        "---\n\n# Architecture Specialists\n"
    )
    path = _write(tmp_path, content, "tier1.md")
    violations = validate_file(path, str(tmp_path))
    forbidden = [
        v for v in violations if v.code == "STR-1" and "not permitted" in v.message
    ]
    assert len(forbidden) == 1


def test_validate_file_tier2a_requires_activation_signal(tmp_path):
    """A Tier-2a file with no `activation-signal` is a STR-1 schema
    violation — the field is required on every 2a/2b/3 file."""
    content = '---\ntier: "2a"\nfile-id: "domain/x.md"\n---\n\n# X\n'
    path = _write(tmp_path, content, "tier2a.md")
    violations = validate_file(path, str(tmp_path))
    missing = [
        v
        for v in violations
        if v.code == "STR-1"
        and "activation-signal" in v.message
        and "missing" in v.message
    ]
    assert len(missing) == 1


def test_validate_file_missing_file_id(tmp_path):
    """`file-id` is a required file-metadata field (FILE_REQUIRED_FIELDS)."""
    content = '---\ntier: "1"\n---\n\n# Architecture Specialists\n'
    path = _write(tmp_path, content, "noid.md")
    violations = validate_file(path, str(tmp_path))
    assert any(v.code == "STR-1" and "file-id" in v.message for v in violations)


# --- P31-C01: SCH-6 score-table column sets -------------------------------


def _primary_roster(table_block: str) -> str:
    """A Tier-2a roster file with one primary entry carrying ``table_block``
    as its only score-table content."""
    return f"""---
tier: "2a"
file-id: "domain/x.md"
activation-signal: "x"
---

# X — Domain Specialist

## Some Expert — X

{_F}roster-entry
canonical-name: "Some Expert"
preferred-citation: "Some"
citation-aliases: ["Some"]
tier: "2a"
classification: "Canonical"
activation-signals: ["x"]
{_F}

{table_block}
### Role

Grounds X reviews.
"""


def test_validate_file_canonical_score_tables_pass(tmp_path):
    """TC-SCH-6-01/03 — canonical expert-score and work-score column sets
    raise no SCH-6 violation."""
    path = _write(
        tmp_path, _primary_roster(_EXPERT_TABLE + "\n" + _WORK_TABLE), "ok.md"
    )
    violations = validate_file(path, str(tmp_path))
    assert [v for v in violations if v.code == "SCH-6"] == []


def test_validate_file_noncanonical_columns(tmp_path):
    """TC-SCH-6-02 — an expert-score table with non-canonical headers fails;
    the message names the offending columns."""
    bad_table = (
        "| Authority | Publications | Breadth | Adoption | Timeliness | Grade |\n"
        "|---|---|---|---|---|---|\n"
        "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
    )
    path = _write(tmp_path, _primary_roster(bad_table + "\n" + _WORK_TABLE), "bad.md")
    violations = validate_file(path, str(tmp_path))
    sch6 = [v for v in violations if v.code == "SCH-6"]
    assert len(sch6) == 1
    msg = sch6[0].message
    assert "Publications" in msg
    assert "Timeliness" in msg
    assert "Grade" in msg


def test_validate_file_work_table_missing_column(tmp_path):
    """TC-SCH-6-04 — a work-score table missing `Influence` fails; the message
    names the missing column."""
    bad_work = (
        "| Specificity | Depth | Currency | Classification |\n"
        "|---|---|---|---|\n"
        "| 5 | 5 | 4 | Canonical |\n"
    )
    path = _write(tmp_path, _primary_roster(_EXPERT_TABLE + "\n" + bad_work), "bad.md")
    violations = validate_file(path, str(tmp_path))
    sch6 = [v for v in violations if v.code == "SCH-6"]
    assert len(sch6) == 1
    assert "Influence" in sch6[0].message
    assert "missing" in sch6[0].message


def test_validate_file_primary_entry_no_score_tables(tmp_path):
    """A primary entry (no `score-tables-ref`) with no inline score tables is
    a schema violation — neither-present is invalid (schema §4.2)."""
    content = f"""---
tier: "2a"
file-id: "domain/x.md"
activation-signal: "x"
---

# X

## Some Expert

{_F}roster-entry
canonical-name: "Some Expert"
preferred-citation: "Some"
citation-aliases: ["Some"]
tier: "2a"
classification: "Canonical"
activation-signals: ["x"]
{_F}

### Role

Grounds X reviews.
"""
    path = _write(tmp_path, content, "notables.md")
    violations = validate_file(path, str(tmp_path))
    assert any(v.code == "SCH-7" and "score table" in v.message for v in violations)


# --- P36-C02: SCH-10 score-table cardinality ------------------------------


def test_validate_cli_sch10_acceptance(tmp_path, capsys):
    """Outside-in acceptance test (TDD-1) — the validator CLI on a primary
    entry carrying a score-table cardinality fault (two expert-score tables)
    exits 1 and reports the SCH-10 violation. Before the cardinality check
    exists, this file passes validation (the column sets are canonical), so
    the CLI exits 0 — this test drives SCH-10 Red."""
    two_expert = _EXPERT_TABLE + "\n" + _EXPERT_TABLE + "\n" + _WORK_TABLE
    path = _write(tmp_path, _primary_roster(two_expert), "card.md")
    rc = validate_cli([path, "--roster-root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "SCH-10" in out


def test_validate_cli_sch10_valid_cardinality(tmp_path, capsys):
    """TC-SCH-10-01 [EXAMPLE] — the validator CLI on a primary entry carrying
    exactly one expert-score table and one work-score table passes cleanly:
    exit 0, no cardinality violation.

    Note: the test-cases doc writes the MUST-contain token as `schema valid`;
    the validator CLI's actual clean-pass string is `OK: … — no violations`
    (the P30-C03 contract). This test asserts the real contract.
    """
    valid = _EXPERT_TABLE + "\n" + _WORK_TABLE
    path = _write(tmp_path, _primary_roster(valid), "ok.md")
    rc = validate_cli([path, "--roster-root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "no violations" in out
    assert "SCH-10" not in out


def test_validate_file_sch10_two_expert_tables(tmp_path):
    """TC-SCH-10-02 — a primary entry carrying two expert-score tables is a
    cardinality violation: exactly one expert-score table is required."""
    block = _EXPERT_TABLE + "\n" + _EXPERT_TABLE + "\n" + _WORK_TABLE
    path = _write(tmp_path, _primary_roster(block), "two.md")
    violations = validate_file(path, str(tmp_path))
    sch10 = [v for v in violations if v.code == "SCH-10"]
    assert len(sch10) == 1
    assert sch10[0].kind == "schema_violation"
    assert "expert-score" in sch10[0].message
    assert "2" in sch10[0].message
    assert "exactly one" in sch10[0].message


def test_validate_file_sch10_no_work_table(tmp_path):
    """TC-SCH-10-03 — a primary entry with one expert-score table and no
    work-score table is a cardinality violation: at least one work-score
    table is required."""
    path = _write(tmp_path, _primary_roster(_EXPERT_TABLE), "nowork.md")
    violations = validate_file(path, str(tmp_path))
    sch10 = [v for v in violations if v.code == "SCH-10"]
    assert len(sch10) == 1
    assert sch10[0].kind == "schema_violation"
    assert "no work-score table" in sch10[0].message


def test_validate_file_sch10_three_work_tables_valid(tmp_path):
    """TC-SCH-10-04 — a primary entry carrying one expert-score table and
    three work-score tables is valid: an expert is scored once, but each cited
    work carries its own work-score table, so multiple work tables are
    permitted."""
    block = _EXPERT_TABLE + "\n" + _WORK_TABLE + "\n" + _WORK_TABLE + "\n" + _WORK_TABLE
    path = _write(tmp_path, _primary_roster(block), "multi.md")
    violations = validate_file(path, str(tmp_path))
    assert [v for v in violations if v.code == "SCH-10"] == []
    assert [v for v in violations if v.code == "SCH-6"] == []


def test_validate_file_sch10_zero_expert_tables(tmp_path):
    """SCH-10 boundary — a primary entry carrying only a work-score table and
    no expert-score table is a cardinality violation: exactly one expert-score
    table is required. The `expert_count != 1` branch fires with count 0, and
    the work-count branch does not also fire (one work-score table satisfies
    `work_count >= 1`), so exactly one SCH-10 violation is reported."""
    path = _write(tmp_path, _primary_roster(_WORK_TABLE), "noexpert.md")
    violations = validate_file(path, str(tmp_path))
    sch10 = [v for v in violations if v.code == "SCH-10"]
    assert len(sch10) == 1
    assert sch10[0].kind == "schema_violation"
    assert "expert-score" in sch10[0].message
    assert "0" in sch10[0].message
    assert "exactly one" in sch10[0].message


def test_validate_file_sch10_uncountable_table_not_double_penalised(tmp_path):
    """Realistic-fixture variant (TDD-3, validation domain) — a hand-edited
    primary entry with one valid expert-score table, one valid work-score
    table, and a third table whose columns match neither the expert-score nor
    the work-score canonical set. SCH-6 fires on that table; SCH-10 does NOT
    double-penalise — a table matching neither set is excluded from both
    cardinality buckets (ADR-108), so the count is 1 expert + 1 work = valid."""
    typo_table = (
        "| Authority | Publications | Breadth | Adoption | Timeliness | Grade |\n"
        "|---|---|---|---|---|---|\n"
        "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
    )
    block = _EXPERT_TABLE + "\n" + _WORK_TABLE + "\n" + typo_table
    path = _write(tmp_path, _primary_roster(block), "typo.md")
    violations = validate_file(path, str(tmp_path))
    assert len([v for v in violations if v.code == "SCH-6"]) == 1
    assert [v for v in violations if v.code == "SCH-10"] == []


# --- P31-C01: SCH-7 / VAL-2 score-tables-ref ------------------------------


def test_validate_file_secondary_entry_valid_ref(tmp_path):
    """TC-SCH-7-01 — a secondary entry carrying an in-root `score-tables-ref`
    and no inline tables raises no SCH-7 / VAL-2 violation."""
    path = _write(
        tmp_path,
        _secondary_roster("architecture-specialists.md#martin-fowler"),
        "secondary.md",
    )
    violations = validate_file(path, str(tmp_path))
    assert [v for v in violations if v.code in ("SCH-7", "VAL-2")] == []


def test_validate_file_single_file_primary_not_flagged(tmp_path):
    """TC-SCH-7-03 — a single-file primary entry with full score tables and no
    cross-reference raises no SCH-7 violation."""
    path = _write(
        tmp_path, _primary_roster(_EXPERT_TABLE + "\n" + _WORK_TABLE), "single.md"
    )
    violations = validate_file(path, str(tmp_path))
    assert [v for v in violations if v.code == "SCH-7"] == []


def test_validate_file_secondary_entry_duplicated_tables(tmp_path):
    """TC-SCH-7-02 — a secondary entry (has `score-tables-ref`) that also
    carries inline score tables is a duplicated-tables schema violation."""
    content = f"""---
tier: "2a"
file-id: "domain/mixed.md"
activation-signal: "mixed"
---

# Mixed

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring"]
score-tables-ref: "architecture-specialists.md#martin-fowler"
{_F}

{_EXPERT_TABLE}
### Role

Fowler grounds refactoring reviews.
"""
    path = _write(tmp_path, content, "dup.md")
    violations = validate_file(path, str(tmp_path))
    dup = [v for v in violations if v.code == "SCH-7" and "duplicated" in v.message]
    assert len(dup) == 1


def test_validate_file_malformed_ref(tmp_path):
    """A `score-tables-ref` that is not a `file#anchor` reference (no anchor)
    is an SCH-7 schema violation when the path is itself in-root."""
    path = _write(
        tmp_path, _secondary_roster("architecture-specialists.md"), "noanchor.md"
    )
    violations = validate_file(path, str(tmp_path))
    assert any(v.code == "SCH-7" and "file#anchor" in v.message for v in violations)


def test_validate_file_path_traversal_rejected(tmp_path):
    """TC-VAL-2-03 `[SECURITY]` — a `score-tables-ref` whose file part escapes
    the roster root is rejected with `path traversal rejected: <value>`; the
    validator never opens the target."""
    path = _write(tmp_path, _secondary_roster("../../etc/passwd"), "evil.md")
    violations = validate_file(path, str(tmp_path))
    traversal = [v for v in violations if v.code == "VAL-2"]
    assert len(traversal) == 1
    assert traversal[0].message == "path traversal rejected: ../../etc/passwd"


def test_validate_file_path_traversal_battery(tmp_path):
    """Realistic-fixture variant (TDD-3) — a path-traversal battery: every
    escape shape (relative-up, absolute, nested-then-escape) yields exactly one
    VAL-2 violation; a benign in-root reference yields none. Containment is
    decided before any file read, so no out-of-root file is opened regardless
    of shape."""
    escapes = ("../../etc/passwd", "/etc/passwd", "nested/../../escape.md#a")
    for i, ref in enumerate(escapes):
        path = _write(tmp_path, _secondary_roster(ref), f"escape{i}.md")
        violations = validate_file(path, str(tmp_path))
        val2 = [v for v in violations if v.code == "VAL-2"]
        assert len(val2) == 1, f"{ref!r} should yield exactly one VAL-2 violation"
        assert val2[0].message == f"path traversal rejected: {ref}"

    benign = _write(tmp_path, _secondary_roster("peer.md#some-anchor"), "benign.md")
    violations = validate_file(benign, str(tmp_path))
    assert [v for v in violations if v.code == "VAL-2"] == []


# --- P31-C01: SCH-8 Role slot ---------------------------------------------


def test_validate_file_role_slot_present(tmp_path):
    """TC-SCH-8-01 — an entry with a non-empty `### Role` slot raises no
    SCH-8 violation."""
    path = _write(tmp_path, _CLEAN_ROSTER, "role.md")
    violations = validate_file(path, str(tmp_path))
    assert [v for v in violations if v.code == "SCH-8"] == []


def test_validate_file_missing_role_slot(tmp_path):
    """TC-SCH-8-02 — an entry with no `### Role` slot is an SCH-8 schema
    violation."""
    content = f"""---
tier: "2a"
file-id: "domain/x.md"
activation-signal: "x"
---

# X

## Boris Beizer — Testing

{_F}roster-entry
canonical-name: "Boris Beizer"
preferred-citation: "Beizer"
citation-aliases: ["Beizer"]
tier: "2a"
classification: "Canonical"
activation-signals: ["testing"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
"""
    path = _write(tmp_path, content, "norole.md")
    violations = validate_file(path, str(tmp_path))
    role = [v for v in violations if v.code == "SCH-8"]
    assert len(role) == 1
    assert role[0].kind == "schema_violation"
    assert "Role" in role[0].message


def test_validate_file_empty_role_slot(tmp_path):
    """SCH-8 has two distinct failure paths — a missing `### Role` heading and
    a heading present with empty prose. This covers the second: a `### Role`
    heading followed by no narrative is an SCH-8 schema violation naming the
    slot as empty."""
    content = f"""---
tier: "2a"
file-id: "domain/x.md"
activation-signal: "x"
---

# X

## Boris Beizer — Testing

{_F}roster-entry
canonical-name: "Boris Beizer"
preferred-citation: "Beizer"
citation-aliases: ["Beizer"]
tier: "2a"
classification: "Canonical"
activation-signals: ["testing"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role
"""
    path = _write(tmp_path, content, "emptyrole.md")
    violations = validate_file(path, str(tmp_path))
    role = [v for v in violations if v.code == "SCH-8"]
    assert len(role) == 1
    assert role[0].kind == "schema_violation"
    assert "empty" in role[0].message


# --- P31-C01: multi-entry realistic fixture (carried, fixture updated) ----


def test_validate_file_realistic_multi_entry(tmp_path):
    """A multi-entry file where one entry is clean and two others each trip a
    different check — the validator must report exactly the real defects,
    anchored to the right entries. The clean entry now carries score tables
    and a Role slot, as P31-C01 requires."""
    content = f"""---
tier: "2a"
file-id: "domain/mixed.md"
activation-signal: "mixed"
---

# Mixed

## Clean Expert

{_F}roster-entry
canonical-name: "Clean Expert"
preferred-citation: "Clean"
citation-aliases: ["Clean"]
tier: "2a"
classification: "Established"
activation-signals: ["mixed"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Fine.

## Bad Tier Expert

{_F}roster-entry
canonical-name: "Bad Tier Expert"
preferred-citation: "Bad"
citation-aliases: ["Bad"]
tier: "9z"
classification: "Established"
activation-signals: ["mixed"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Fine.

## No Block Expert

### Role

Has no roster-entry block at all.
"""
    path = _write(tmp_path, content, "mixed.md")
    violations = validate_file(path, str(tmp_path))
    clean_entry = [v for v in violations if v.location == "Clean Expert"]
    assert clean_entry == []
    assert any(
        v.code == "SCH-3" and v.location == "Bad Tier Expert" for v in violations
    )
    assert any(
        "roster-entry block" in v.message and v.location == "No Block Expert"
        for v in violations
    )


# --- P31-C02: validate_roster — whole-roster cross-file checks -------------


def _primary_file(heading: str, name: str) -> str:
    """A clean Tier-1 roster file with one primary entry — used as a
    cross-reference target and as a canonical-name source."""
    return f"""---
tier: "1"
file-id: "architecture-specialists.md"
---

# Architecture Specialists

## {heading}

{_F}roster-entry
canonical-name: "{name}"
preferred-citation: "{name}"
citation-aliases: ["{name}"]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Role prose for {name}.
"""


def _secondary_file(ref: str, name: str = "Martin Fowler") -> str:
    """A clean Tier-2a roster file with one secondary entry carrying
    ``score-tables-ref`` ``ref``."""
    return f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## {name} — Refactoring

{_F}roster-entry
canonical-name: "{name}"
preferred-citation: "{name}"
citation-aliases: ["{name}"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring"]
score-tables-ref: "{ref}"
{_F}

### Role

Role in the refactoring domain.
"""


def test_validate_roster_acceptance(tmp_path):
    """Outside-in acceptance test (TDD-1, library level): validate_roster runs
    end-to-end over a multi-file roster and catches a cross-file defect — two
    primary entries declaring the same canonical-name."""
    _write_tree(
        tmp_path, "domain/a.md", _primary_file("Robert C. Martin", "Robert C. Martin")
    )
    _write_tree(
        tmp_path, "domain/b.md", _primary_file("Robert C. Martin", "Robert C. Martin")
    )
    violations, advisories = validate_roster(str(tmp_path))
    dup = [v for v in violations if v.code == "SCH-1" and "duplicate" in v.message]
    assert len(dup) == 1
    assert "Robert C. Martin" in dup[0].message


def test_validate_roster_duplicate_canonical_name(tmp_path):
    """TC-SCH-1-03 — two primary entries across the roster declaring the same
    canonical-name yield exactly one duplicate-canonical-name violation."""
    _write_tree(tmp_path, "domain/one.md", _primary_file("Some Expert", "Some Expert"))
    _write_tree(tmp_path, "domain/two.md", _primary_file("Some Expert", "Some Expert"))
    violations, advisories = validate_roster(str(tmp_path))
    dup = [v for v in violations if v.code == "SCH-1" and "duplicate" in v.message]
    assert len(dup) == 1
    assert dup[0].kind == "schema_violation"


def test_validate_roster_three_primaries_duplicate(tmp_path):
    """Three primary entries sharing a canonical-name yield exactly one SCH-1
    violation that names all three files — the duplicate report accumulates
    every site, not just the first pair."""
    for name in ("one.md", "two.md", "three.md"):
        _write_tree(
            tmp_path,
            f"domain/{name}",
            _primary_file("Repeated Expert", "Repeated Expert"),
        )
    violations, advisories = validate_roster(str(tmp_path))
    dup = [v for v in violations if v.code == "SCH-1" and "duplicate" in v.message]
    assert len(dup) == 1
    assert "3 primary entries" in dup[0].message
    for name in ("one.md", "two.md", "three.md"):
        assert name in dup[0].message


def test_validate_roster_multi_file_expert_not_duplicate(tmp_path):
    """A multi-file expert — one primary entry plus a secondary entry that
    cross-references it — declares the same canonical-name in both entries by
    design (SCH-7). That is NOT a duplicate: only two PRIMARY entries with the
    same name collide."""
    _write_tree(
        tmp_path,
        "architecture-specialists.md",
        _primary_file("Martin Fowler", "Martin Fowler"),
    )
    _write_tree(
        tmp_path,
        "domain/refactoring.md",
        _secondary_file("architecture-specialists.md#martin-fowler"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    assert [
        v for v in violations if v.code == "SCH-1" and "duplicate" in v.message
    ] == []


def test_validate_roster_resolves_valid_cross_reference(tmp_path):
    """TC-VAL-2-01 — a secondary entry whose score-tables-ref resolves to a
    real `##` heading in the target file raises no unresolved-cross-reference
    violation."""
    _write_tree(
        tmp_path,
        "architecture-specialists.md",
        _primary_file("Martin Fowler", "Martin Fowler"),
    )
    _write_tree(
        tmp_path,
        "domain/refactoring.md",
        _secondary_file("architecture-specialists.md#martin-fowler"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    assert [v for v in violations if v.code == "VAL-2"] == []


def test_validate_roster_unresolved_cross_reference(tmp_path):
    """TC-VAL-2-02 — a secondary entry whose score-tables-ref anchor has no
    matching heading in the target file is an unresolved-cross-reference
    schema violation."""
    _write_tree(
        tmp_path,
        "architecture-specialists.md",
        _primary_file("Martin Fowler", "Martin Fowler"),
    )
    _write_tree(
        tmp_path,
        "domain/refactoring.md",
        _secondary_file("architecture-specialists.md#no-such-anchor"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    val2 = [v for v in violations if v.code == "VAL-2"]
    assert len(val2) == 1
    assert val2[0].kind == "schema_violation"
    assert "unresolved cross-reference" in val2[0].message
    assert "no-such-anchor" in val2[0].message


def test_validate_roster_cross_reference_target_missing(tmp_path):
    """A score-tables-ref to a file that does not exist under the roster root
    is an unresolved-cross-reference violation (the path is in-root so it is
    not a traversal — it simply has no target)."""
    _write_tree(
        tmp_path, "domain/refactoring.md", _secondary_file("ghost.md#martin-fowler")
    )
    violations, advisories = validate_roster(str(tmp_path))
    val2 = [v for v in violations if v.code == "VAL-2"]
    assert len(val2) == 1
    assert "unresolved cross-reference" in val2[0].message


def test_validate_roster_cross_reference_target_unparseable(tmp_path):
    """A score-tables-ref whose target file EXISTS under the roster root but
    fails to parse yields two violations: an `unparseable` against the broken
    target, and a VAL-2 `unresolved cross-reference` against the referencing
    entry (the unparseable file is absent from the parsed set, so the anchor
    cannot resolve)."""
    # An unterminated `roster-entry` fence makes the target unparseable.
    _write_tree(
        tmp_path,
        "domain/broken.md",
        f'## Martin Fowler\n\n{_F}roster-entry\ncanonical-name: "Martin Fowler"\n',
    )
    _write_tree(
        tmp_path,
        "domain/refactoring.md",
        _secondary_file("domain/broken.md#martin-fowler"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    assert any(
        v.kind == "unparseable" and v.file_path.endswith("broken.md")
        for v in violations
    )
    val2 = [v for v in violations if v.code == "VAL-2"]
    assert len(val2) == 1
    assert "unresolved cross-reference" in val2[0].message


def test_validate_roster_runs_per_file_checks(tmp_path):
    """validate_roster runs every validate_file check on each file — a
    single-file schema violation surfaces through the whole-roster pass."""
    _write_tree(
        tmp_path, "domain/nometa.md", "# X\n\n## Some Expert\n\n### Role\n\nprose\n"
    )
    violations, advisories = validate_roster(str(tmp_path))
    assert any(v.code == "STR-1" for v in violations)


def test_validate_roster_path_traversal_still_caught(tmp_path):
    """TC-VAL-2-03 carried — a score-tables-ref escaping the roster root is
    caught by validate_roster's per-file pass (path-traversal containment),
    and is NOT re-resolved as a cross-reference."""
    _write_tree(tmp_path, "domain/evil.md", _secondary_file("../../etc/passwd"))
    violations, advisories = validate_roster(str(tmp_path))
    traversal = [
        v for v in violations if v.code == "VAL-2" and "path traversal" in v.message
    ]
    assert len(traversal) == 1
    # The escaping ref is condemned once — not also reported as an unresolved
    # cross-reference.
    assert [
        v
        for v in violations
        if v.code == "VAL-2" and "unresolved cross-reference" in v.message
    ] == []


def test_validate_roster_no_delegated_violations(tmp_path):
    """A clean single-entry roster returns the empty tuple — no violation of
    any class, delegated or otherwise. With VAL-3/CIT-6 wired (P32-C02) and
    VAL-4 wired (P33-C02 — no on-disk index here, so the VAL-4 comparison is
    skipped), a roster with no collisions and no structural defects still
    produces no placeholder violation."""
    (tmp_path / "architecture-specialists.md").write_text(
        _primary_file("Martin Fowler", "Martin Fowler"), encoding="utf-8"
    )
    violations, advisories = validate_roster(str(tmp_path))
    # A clean roster returns the ADR-304 two-tuple of two empty tuples — no
    # blocking `Violation`, no `CollisionAdvisory`, no placeholder.
    assert violations == ()
    assert advisories == ()


def test_validate_roster_realistic_nested(tmp_path):
    """Realistic-fixture variant (TDD-3) — validate_roster over an awkward
    roster shape: a nested `domain/` subdirectory, a file with zero entries
    (valid — schema §7), and a cross-reference resolving into the nested file.
    The empty file produces no spurious violation; resolution works across the
    subdirectory."""
    _write_tree(
        tmp_path,
        "architecture-specialists.md",
        '---\ntier: "1"\nfile-id: "architecture-specialists.md"\n---\n'
        "\n# Empty Roster File\n",
    )
    _write_tree(
        tmp_path,
        "domain/refactoring.md",
        _primary_file("Martin Fowler", "Martin Fowler"),
    )
    _write_tree(
        tmp_path,
        "stack/cross-ref.md",
        _secondary_file("domain/refactoring.md#martin-fowler"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    # The empty file is valid (zero entries); no violation anchored to it.
    assert [
        v for v in violations if v.file_path.endswith("architecture-specialists.md")
    ] == []
    # The cross-reference into the nested subdirectory resolves.
    assert [v for v in violations if v.code == "VAL-2"] == []


def test_validate_roster_missing_directory_raises(tmp_path):
    """A nonexistent roster root is a programmer error — validate_roster
    raises rather than silently treating it as an empty roster."""
    with pytest.raises((NotADirectoryError, FileNotFoundError)):
        validate_roster(str(tmp_path / "no-such-dir"))


# --- P32-C02: detect_collisions wired into validate_roster (VAL-3 / CIT-6) -


def _aliased_primary_file(name: str, aliases: list[str], preferred: str) -> str:
    """A clean Tier-1 primary roster file with explicit citation-aliases and
    preferred-citation — used to drive collision detection through
    validate_roster. ``preferred`` must be a member of ``aliases`` (schema
    §4.2, enforced by validate_file's preferred-citation-member check)."""
    alias_list = ", ".join(f'"{a}"' for a in aliases)
    return f"""---
tier: "1"
file-id: "architecture-specialists.md"
---

# Architecture Specialists

## {name}

{_F}roster-entry
canonical-name: "{name}"
preferred-citation: "{preferred}"
citation-aliases: [{alias_list}]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Role prose for {name}.
"""


def test_validate_roster_alias_collision_flagged(tmp_path):
    """TC-VAL-3-01 — two primary entries in different files sharing a
    normalised alias ('Ada') surface exactly one non-blocking collision_flag
    through validate_roster. P32-C02 wires the VAL-3 seam."""
    _write_tree(
        tmp_path,
        "domain/a.md",
        _aliased_primary_file("Ada Lovelace", ["Ada Lovelace", "Ada"], "Ada Lovelace"),
    )
    _write_tree(
        tmp_path,
        "domain/b.md",
        _aliased_primary_file("Ada Byron", ["Ada Byron", "Ada"], "Ada Byron"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    val3 = [a for a in advisories if a.code == "VAL-3"]
    assert len(val3) == 1
    assert isinstance(val3[0], CollisionAdvisory)
    assert "Ada Lovelace" in val3[0].experts
    assert "Ada Byron" in val3[0].experts
    assert "Ada Lovelace" in val3[0].message
    assert "Ada Byron" in val3[0].message
    # A VAL-3 alias collision is non-blocking — it is a CollisionAdvisory in
    # element 1, never a blocking Violation in element 0 (ADR-304).
    assert [v for v in violations if v.code == "VAL-3"] == []


def test_validate_roster_no_alias_collision_clean(tmp_path):
    """TC-VAL-3-02 — distinct experts whose alias sets do not overlap produce
    no VAL-3 collision through validate_roster."""
    _write_tree(
        tmp_path,
        "domain/a.md",
        _aliased_primary_file("Grace Hopper", ["Grace Hopper", "Hopper"], "Hopper"),
    )
    _write_tree(
        tmp_path,
        "domain/b.md",
        _aliased_primary_file(
            "Edsger Dijkstra", ["Edsger Dijkstra", "Dijkstra"], "Dijkstra"
        ),
    )
    violations, advisories = validate_roster(str(tmp_path))
    assert [a for a in advisories if a.code == "VAL-3"] == []


def test_validate_roster_preferred_form_collision_blocks(tmp_path):
    """CIT-6 wired — two primary entries sharing a normalised preferred form
    ('Kay') surface a blocking schema_violation through validate_roster. The
    shared form is also a shared alias, so a non-blocking VAL-3 co-occurs
    (§4 runs both checks independently)."""
    _write_tree(
        tmp_path,
        "domain/a.md",
        _aliased_primary_file("Alan Kay", ["Alan Kay", "Kay"], "Kay"),
    )
    _write_tree(
        tmp_path,
        "domain/b.md",
        _aliased_primary_file("Mary Kay", ["Mary Kay", "Kay"], "Kay"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    cit6 = [v for v in violations if v.code == "CIT-6"]
    assert len(cit6) == 1
    # CIT-6 preferred-form collision is a blocking Violation in element 0 —
    # ADR-303 behaviour-preservation: Round-1 CIT-6 blocks (ADR-304's code
    # table listing CIT-6 under CollisionAdvisory is recorded spec drift).
    assert cit6[0].kind is ViolationKind.SCHEMA_VIOLATION
    assert "Alan Kay" in cit6[0].message
    assert "Mary Kay" in cit6[0].message
    # The shared preferred form is also a shared alias — a VAL-3 advisory
    # co-occurs in element 1.
    assert len([a for a in advisories if a.code == "VAL-3"]) == 1


def test_validate_roster_multi_file_expert_no_collision(tmp_path):
    """A multi-file expert — one primary entry plus a secondary entry sharing
    the same canonical-name (SCH-7) — produces no collision: detect_collisions
    de-duplicates by canonical name, so the repeated name is not >1 distinct
    expert."""
    _write_tree(
        tmp_path,
        "architecture-specialists.md",
        _primary_file("Martin Fowler", "Martin Fowler"),
    )
    _write_tree(
        tmp_path,
        "domain/refactoring.md",
        _secondary_file("architecture-specialists.md#martin-fowler"),
    )
    violations, advisories = validate_roster(str(tmp_path))
    assert [v for v in violations if v.code == "CIT-6"] == []
    assert [a for a in advisories if a.code == "VAL-3"] == []


# --- VAL-4 index divergence (P33-C02) --------------------------------------


def _write_tree(tmp_path: Path, rel: str, content: str) -> str:
    """Write a file at ``rel`` under ``tmp_path``, creating parent dirs.

    The nested-path counterpart of the flat ``_write`` above — VAL-4 needs
    roster files under ``domain/`` etc. and index files at the root.
    """
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)


class TestValidateRosterVal4:
    """VAL-4 (schema ADR-107): each on-disk index must match an in-memory
    regeneration from per-file source. Assertions filter to ``code == "VAL-4"``
    so the pre-existing rglob-indexes-as-roster-files noise (SR below) does not
    mask the contract under test."""

    def _domain_roster_with_index(self, tmp_path: Path) -> str:
        """Write one domain roster file and its correctly-generated index."""
        roster_path = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        index = generate_index("2a", (roster_path,), None)
        (tmp_path / "domain-specialists.md").write_text(index, encoding="utf-8")
        return roster_path

    def test_matching_index_emits_no_val4_violation(self, tmp_path):
        self._domain_roster_with_index(tmp_path)
        v4 = [v for v in validate_roster(str(tmp_path))[0] if v.code == "VAL-4"]
        assert v4 == []

    def test_stale_index_emits_blocking_val4_schema_violation(self, tmp_path):
        self._domain_roster_with_index(tmp_path)
        idx = tmp_path / "domain-specialists.md"
        idx.write_text(
            idx.read_text(encoding="utf-8").replace("Martin Fowler", "Stale Name"),
            encoding="utf-8",
        )
        v4 = [v for v in validate_roster(str(tmp_path))[0] if v.code == "VAL-4"]
        assert len(v4) == 1
        assert v4[0].kind is ViolationKind.SCHEMA_VIOLATION
        assert v4[0].message.startswith("index divergence:")
        assert v4[0].file_path.endswith("domain-specialists.md")
        # element 0 of validate_roster's two-tuple is the blocking channel —
        # a VAL-4 divergence is a blocking scaffolding Violation (ADR-304).

    def test_malformed_index_markers_emit_val4_violation(self, tmp_path):
        self._domain_roster_with_index(tmp_path)
        idx = tmp_path / "domain-specialists.md"
        idx.write_text(
            idx.read_text(encoding="utf-8").replace(MARKER_END, ""),
            encoding="utf-8",
        )
        v4 = [v for v in validate_roster(str(tmp_path))[0] if v.code == "VAL-4"]
        assert len(v4) == 1
        assert v4[0].kind == "schema_violation"
        assert "malformed" in v4[0].message

    def test_absent_index_emits_no_val4_violation(self, tmp_path):
        _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        v4 = [v for v in validate_roster(str(tmp_path))[0] if v.code == "VAL-4"]
        assert v4 == []

    def test_index_prose_with_bom_and_table_round_trips_clean(self, tmp_path):
        # realistic-fixture variant (TDD-3 — parsing domain): hand-authored
        # prose carrying a UTF-8 BOM and its own pipe-table must round-trip
        # through generate_index with no VAL-4 divergence reported
        roster_path = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        base = generate_index("2a", (roster_path,), None)
        seeded = "﻿# Domain\n\n| keep | this |\n|---|---|\n\n" + base
        index = generate_index("2a", (roster_path,), seeded)
        (tmp_path / "domain-specialists.md").write_text(index, encoding="utf-8")
        v4 = [v for v in validate_roster(str(tmp_path))[0] if v.code == "VAL-4"]
        assert v4 == []


class TestRosterFilePaths:
    """`roster_file_paths` — the shared roster-file enumeration (ADR-109 /
    STR-8): the set is keyed on TIER MEMBERSHIP — the named Tier-1 root file
    plus every `.md` within `domain/`/`stack/`/`industry/`. Non-roster
    documents co-located at the roster root (methodology references, rule
    files, the generated index files) are never enumerated."""

    def test_tier_roster_files_are_enumerated(self, tmp_path):
        a = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        b = _write_tree(tmp_path, "stack/python.md", _CLEAN_ROSTER)
        paths = roster_file_paths(str(tmp_path))
        assert set(paths) == {a, b}

    def test_the_three_index_files_are_excluded(self, tmp_path):
        roster = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        for index_name in (
            "domain-specialists.md",
            "stack-specialists.md",
            "industry-specialists.md",
        ):
            (tmp_path / index_name).write_text("# index\n", encoding="utf-8")
        paths = roster_file_paths(str(tmp_path))
        assert paths == (roster,)

    def test_a_root_level_roster_file_is_included(self, tmp_path):
        # The Tier-1 file `architecture-specialists.md` is a roster file at the
        # roster root, identified by its name (TIER_1_ROOT_FILENAME) — not by a
        # blanket glob. It must be enumerated.
        tier1 = _write(tmp_path, _CLEAN_ROSTER, "architecture-specialists.md")
        for index_name in (
            "domain-specialists.md",
            "stack-specialists.md",
            "industry-specialists.md",
        ):
            (tmp_path / index_name).write_text("# index\n", encoding="utf-8")
        assert roster_file_paths(str(tmp_path)) == (tier1,)

    def test_validate_roster_emits_no_noise_for_index_files(self, tmp_path):
        # SR-P33-C02-1 regression: a roster with one clean file plus a
        # correctly-generated index must validate completely clean. Before the
        # fix, `validate_roster` mis-validated `domain-specialists.md` as a
        # roster file and emitted a spurious STR-1 `schema_violation`.
        roster = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        index = generate_index("2a", (roster,), None)
        (tmp_path / "domain-specialists.md").write_text(index, encoding="utf-8")
        assert validate_roster(str(tmp_path)) == ((), ())

    # --- STR-8 / ADR-109: tier-membership enumeration (P36-C01) ------------

    def test_roster_file_paths_enumerates_by_tier_membership(self, tmp_path):
        # TC-STR-8-01 [EXAMPLE] — the references/ directory holds four tier
        # files plus two non-roster reference documents co-located at the
        # root. Enumeration is by tier membership: the four tier files are
        # returned; the non-roster docs are not. Before the ADR-109 rewrite,
        # the exclusion-glob included `shared-rules.md` /
        # `tufte-html-reference.md` because they are neither index files nor
        # the checklist — exactly the STR-8 defect.
        arch = _write(tmp_path, _CLEAN_ROSTER, "architecture-specialists.md")
        dom = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        stk = _write_tree(tmp_path, "stack/python.md", _CLEAN_ROSTER)
        ind = _write_tree(tmp_path, "industry/credit-risk.md", _CLEAN_ROSTER)
        _write(tmp_path, "# Shared Rules\n\nbody\n", "shared-rules.md")
        _write(tmp_path, "# Tufte\n\nbody\n", "tufte-html-reference.md")

        paths = roster_file_paths(str(tmp_path))

        assert set(paths) == {arch, dom, stk, ind}
        assert str(tmp_path / "shared-rules.md") not in paths
        assert str(tmp_path / "tufte-html-reference.md") not in paths

    def test_roster_file_paths_excludes_a_nonroster_root_md(self, tmp_path):
        # TC-STR-8-02 — a non-roster methodology reference at the references
        # root is excluded from all three consumers: the validator
        # (`roster_file_paths`), the migration tool (`_cli_relative_file_ids`),
        # and `add_expert` (`find_primary_entry`). The non-roster file is given
        # a valid primary entry for an expert: `find_primary_entry` must still
        # NOT find it, proving add_expert never scans it.
        _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        nonroster = _CLEAN_ROSTER.replace(
            'canonical-name: "Martin Fowler"',
            'canonical-name: "Decoy Expert"',
        )
        _write(tmp_path, nonroster, "wiring-matrix-rules.md")
        root = str(tmp_path)

        # The validator, the migration tool, and add_expert all enumerate the
        # roster-file set through the one `roster_file_paths` helper (ADR-109 —
        # no second enumeration); asserting the helper excludes the non-roster
        # file covers all three consumers at the shared public boundary.
        assert str(tmp_path / "wiring-matrix-rules.md") not in roster_file_paths(root)
        # add_expert's duplicate scan never reaches the non-roster file.
        assert find_primary_entry(root, "Decoy Expert") is None
        # …and still resolves a genuine roster entry.
        assert find_primary_entry(root, "Martin Fowler") is not None

    def test_roster_file_paths_includes_the_tier1_root_file(self, tmp_path):
        # TC-STR-8-03 — the Tier-1 file sits at the references root, not in a
        # tier subdirectory; it is included because it is the named Tier-1
        # file, distinguished from co-located non-roster `.md` files by name.
        arch = _write(tmp_path, _CLEAN_ROSTER, "architecture-specialists.md")
        _write(tmp_path, "# not a roster file\n", "glossary.md")
        paths = roster_file_paths(str(tmp_path))
        assert arch in paths
        assert str(tmp_path / "glossary.md") not in paths

    def test_roster_file_paths_missing_subdir_and_nontier_dir(self, tmp_path):
        # TDD-3 realistic-fixture variant — the live roster will not always
        # carry all three tier subdirectories, and unrelated directories
        # holding `.md` files sit alongside. A missing tier subdir contributes
        # nothing (no error); a non-tier directory's `.md` files are excluded.
        dom = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        # No stack/ or industry/ subdirectory at all.
        _write_tree(tmp_path, "templates/entry-template.md", "# template\n")
        _write_tree(tmp_path, "archive/old-roster.md", _CLEAN_ROSTER)
        paths = roster_file_paths(str(tmp_path))
        assert paths == (dom,)

    def test_roster_file_paths_absent_tier1_root_file(self, tmp_path):
        # The Tier-1 root file is optional, exactly as a tier subdirectory is:
        # a roster root with no `architecture-specialists.md` but populated
        # tier subdirectories enumerates the subdirectory members and is not
        # an error (ADR-109). This is the live-roster shape during migration,
        # before the Tier-1 file itself is migrated.
        dom = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        assert roster_file_paths(str(tmp_path)) == (dom,)


class TestFindPrimaryEntry:
    """`find_primary_entry` — the `validate_roster`-grade duplicate scan that
    `add_expert` (P33-C03) consumes."""

    def test_returns_the_file_of_an_existing_primary_entry(self, tmp_path):
        path = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        assert find_primary_entry(str(tmp_path), "Martin Fowler") == path

    def test_returns_none_when_the_name_is_absent(self, tmp_path):
        _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        assert find_primary_entry(str(tmp_path), "Alistair Cockburn") is None

    def test_a_secondary_entry_does_not_count_as_a_primary(self, tmp_path):
        # A secondary entry (carries `score-tables-ref`, not inline tables) is
        # a cross-reference, not the primary — `_check_canonical_name_uniqueness`
        # counts primaries only, and `find_primary_entry` mirrors that rule.
        _write_tree(
            tmp_path,
            "domain/agile.md",
            _secondary_file("architecture-specialists.md#martin-fowler"),
        )
        assert find_primary_entry(str(tmp_path), "Martin Fowler") is None

    def test_an_unparseable_roster_file_is_skipped(self, tmp_path):
        # realistic-fixture variant (TDD-3 — parsing domain): an unparseable
        # file must not crash the scan; it is skipped, consistent with
        # `_check_canonical_name_uniqueness` scanning only parsed files.
        _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
        _write_tree(tmp_path, "stack/broken.md", '---\ntier: "3"\n')
        assert find_primary_entry(str(tmp_path), "Martin Fowler").endswith(
            "refactoring.md"
        )
        assert find_primary_entry(str(tmp_path), "Nobody") is None


# --- P38-C10 — prose-slot frame checks (roster-format ADR-305, R2-RST-3) ----


def _roster_with_source_work(prose: str) -> str:
    """`_CLEAN_ROSTER` with *prose* inserted as the source-work slot — between
    the roster-entry block and the expert-score table."""
    return _CLEAN_ROSTER.replace(
        f"{_F}\n\n{_EXPERT_TABLE}", f"{_F}\n\n{prose}\n\n{_EXPERT_TABLE}", 1
    )


def test_unframed_source_work_prose_is_rejected(tmp_path):
    """A source-work slot carrying free text not led by a `**Source:**` marker
    is unframed — an R2-RST-3 schema violation (P38-C10)."""
    path = _write(tmp_path, _roster_with_source_work("Just some loose prose."), "sw.md")
    violations = validate_file(path, str(tmp_path))
    r2 = [v for v in violations if v.code == "R2-RST-3"]
    assert len(r2) == 1
    assert r2[0].kind is ViolationKind.SCHEMA_VIOLATION
    assert "source-work" in r2[0].message


def test_framed_source_work_prose_is_clean(tmp_path):
    """A source-work slot led by a `**Sources:**` marker is framed — no
    R2-RST-3 violation (P38-C10)."""
    prose = "**Sources:**\n- Fowler, *Refactoring* (2018)"
    path = _write(tmp_path, _roster_with_source_work(prose), "sw-ok.md")
    violations = validate_file(path, str(tmp_path))
    assert [v for v in violations if v.code == "R2-RST-3"] == []


def test_unframed_index_guidance_prose_is_rejected(tmp_path):
    """An index file whose pre-marker guidance prose is not led by a `# `
    H1 is unframed — an R2-RST-3 schema violation (P38-C10)."""
    roster_path = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
    index = generate_index("2a", (roster_path,), None)
    # Replace the canonical `# <title>` H1 header with unframed free text.
    unframed = index.replace(
        "# Domain Specialists — Tier 2a Reference Index",
        "Some notes about this index.",
        1,
    )
    (tmp_path / "domain-specialists.md").write_text(unframed, encoding="utf-8")
    violations = validate_roster(str(tmp_path))[0]
    r2 = [v for v in violations if v.code == "R2-RST-3"]
    assert len(r2) == 1
    assert "index guidance" in r2[0].message
    assert r2[0].file_path.endswith("domain-specialists.md")


def test_misplaced_index_guidance_after_markers_is_rejected(tmp_path):
    """Hand-authored guidance prose after the generated-table marker block is
    in the wrong position — an R2-RST-3 schema violation (P38-C10)."""
    roster_path = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
    index = generate_index("2a", (roster_path,), None)
    (tmp_path / "domain-specialists.md").write_text(
        index + "\nA stray note after the table.\n", encoding="utf-8"
    )
    violations = validate_roster(str(tmp_path))[0]
    r2 = [v for v in violations if v.code == "R2-RST-3"]
    assert len(r2) == 1
    assert "after the generated-table" in r2[0].message


def test_canonical_index_guidance_prose_is_clean(tmp_path):
    """The canonical first-creation index (a `# <title>` H1 + guidance
    sentence before the marker block) is framed — no R2-RST-3 (P38-C10)."""
    roster_path = _write_tree(tmp_path, "domain/refactoring.md", _CLEAN_ROSTER)
    index = generate_index("2a", (roster_path,), None)
    (tmp_path / "domain-specialists.md").write_text(index, encoding="utf-8")
    violations = validate_roster(str(tmp_path))[0]
    assert [v for v in violations if v.code == "R2-RST-3"] == []


# --------------------------------------------------------------------------
# P39-C03 — `start_fresh_roster` production-caller entry (ADR-106)
# --------------------------------------------------------------------------
#
# These tests pin the roster side of the production-caller seam wiring matrix
# Row 8 declares. `_format_scaffold.archive_and_start_fresh` had no production
# caller before P39-C03 — only test files referenced it. `start_fresh_roster`
# is the named production entry that routes through the helper with
# `write_fresh_roster` as the injected `Callable[[Path], None]`, mirroring the
# calibration shape (`start_fresh_calibration` + `write_fresh_calibration`).


_UNPARSEABLE_ROSTER = """\
---
tier: "2a"
file-id: "domain/x.md"
activation-signal: "x"

# Refactoring — Domain Specialist

The `---` frontmatter block is unterminated (no closing `---`).
`_roster_parser.parse` returns `ParseResult(roster_file=None, error=...)`
for this — one of its three documented unparseable branches — so
`validate_file` reports a single `ViolationKind.UNPARSEABLE` violation.
"""


def test_start_fresh_roster_archives_original_and_writes_empty_roster(tmp_path):
    """TDD-1 outside-in acceptance test (P39-C03, roster side). Given an
    unparseable roster file, `start_fresh_roster(path)` archives the original
    under a timestamped name (never deleted) and writes a freshly-serialised
    empty roster in its place; it returns the archive `Path` so the caller
    has the audit record.

    The fresh empty roster is not asserted to validate clean — an empty
    roster has no `---` frontmatter, which the validator reports as a
    `schema_violation`. The recovery posture (ADR-106) is "rename then write
    a minimal scaffold the practitioner edits"; the seam contract is the
    archive + serialiser call, not clean validation."""
    target = tmp_path / "stale.md"
    target.write_text(_UNPARSEABLE_ROSTER, encoding="utf-8")
    original_text = target.read_text(encoding="utf-8")
    # Prove the fixture is refused before we ask for the recovery path —
    # mirrors the calibration acceptance test's structure so a fixture that
    # accidentally became parseable cannot mask a regression here.
    refusal = validate_file(str(target), str(tmp_path))
    assert refusal != ()
    assert any(v.kind is ViolationKind.UNPARSEABLE for v in refusal)

    archive = start_fresh_roster(target)

    assert isinstance(archive, Path)
    assert archive.exists()
    assert archive.read_text(encoding="utf-8") == original_text  # never deleted
    assert target.exists()
    # The seam wired through the serialiser produces an empty-roster
    # rendering; the original content is gone from the target.
    assert target.read_text(encoding="utf-8") != original_text


def test_start_fresh_roster_archives_a_parseable_file_before_clobbering(tmp_path):
    """TDD-3 realistic-fixture variant (parsing domain — pre-clobber invariant).

    A *parseable* roster file at the target path is still archived before the
    fresh write; `start_fresh_roster` does not pre-check parseability, so the
    rename-first guarantee covers the "parseable-but-downstream-write-would-
    clobber" case. The original content remains recoverable from the archive
    name (LANGSEC / King — rename, never delete)."""
    target = tmp_path / "domain" / "live-roster.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_CLEAN_ROSTER, encoding="utf-8")
    original_text = target.read_text(encoding="utf-8")

    archive = start_fresh_roster(target)

    assert archive.exists()
    assert archive.read_text(encoding="utf-8") == original_text
    assert target.exists()
    assert target.read_text(encoding="utf-8") != original_text


def test_write_fresh_roster_produces_an_empty_roster(tmp_path):
    """`write_fresh_roster` (the injected ADR-106 callable) writes an empty
    roster file at the target path. The serialiser's empty-`RosterFile`
    output is the empty string, so the fresh file is zero-length — the
    minimal scaffold the start-fresh recovery posture (ADR-106) leaves for
    the practitioner to populate."""
    fresh = tmp_path / "fresh.md"
    write_fresh_roster(fresh)
    assert fresh.exists()
    assert fresh.read_text(encoding="utf-8") == ""
    # Pin the zero-length claim from the docstring: the serialiser renders
    # an empty `RosterFile` to the empty string, so the on-disk file size
    # is zero (not, e.g., trailing whitespace). Belt-and-braces with the
    # text-equality check above — the contract reads on two axes.
    assert fresh.stat().st_size == 0

