"""R2-PAT-7 representative probe — STUBS.md under the pattern (P39-C01a).

This is the load-bearing test of the pattern's open/closed claim (ADR-102).
A real not-yet-covered GVM file type (STUBS.md) is brought under the
full-machine-readability pattern by authoring its `Schema` + four
`_<type>_*` modules (`_stubs_v2_schema`, `_stubs_v2_parser`,
`_stubs_v2_serialiser`, `_stubs_v2_validator`), and the probe asserts
`_format_scaffold.py` is **byte-unchanged** by the adoption.

The legacy Round-1 `_stubs_parser.py` is in active production use (HS-1,
Panel F, expiry audit) and is NOT touched by this probe — the `_stubs_v2_*`
prefix avoids the naming collision; the probe is a *parallel demonstration*,
not a replacement. Retirement of the legacy parser onto the probe is a
deferred decision recorded in the chunk handover.

Test cases:

- **TC-R2-PAT-7-01 — bring-under-pattern acceptance.** End-to-end round-trip
  through `load_stubs_v2` → `serialise` → `write_stubs_v2` → `load_stubs_v2`
  is identity-preserving, and `validate_file` returns `()` on the conforming
  fixture. The same test asserts `_format_scaffold.py`'s SHA-256 is identical
  before and after every probe module loads — the byte-unchanged claim.
- **TC-R2-PAT-7-02 — unparseable surfaces** (realistic-fixture variant,
  parsing domain). A stubs file with no `---` frontmatter is reported as
  exactly one `Violation(kind=UNPARSEABLE)` by `validate_file` — never a
  partial document, never an un-typed exception (King — parse, don't
  validate; LANGSEC).
- **Optional-`Requirement`-column rejection.** A stubs file with the
  optional `Requirement` column triggers a `COLUMN-SET` schema_violation;
  the v2 probe declares the minimal canonical column set, not the extended
  Round-1 set.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import pytest

from _format_scaffold import ViolationKind
from _stubs_v2_parser import (
    StubsV2File,
    StubV2Entry,
    load_stubs_v2,
)
from _stubs_v2_serialiser import serialise, write_stubs_v2
from _stubs_v2_validator import validate_file


_FORMAT_SCAFFOLD_PATH = (
    Path(__file__).resolve().parent / "_format_scaffold.py"
)


def _scaffold_sha256() -> str:
    return hashlib.sha256(_FORMAT_SCAFFOLD_PATH.read_bytes()).hexdigest()


# A conforming schema-1 stubs file: frontmatter, `# Stubs` H1 preamble (which
# the scaffolding discards per its preamble rule), a single `## Active Stubs`
# tabular section with the five canonical columns.
_CONFORMING_STUBS_V2 = """\
---
schema_version: 1
---
# Stubs

## Active Stubs

| Path | Reason | Real-provider Plan | Owner | Expiry |
|------|--------|--------------------|-------|--------|
| stubs/parking.py | mock parking provider until DVLA wired | swap for RealDvlaProvider once contract signed | gerard | 2026-09-30 |
| walking-skeleton/stubs/auth.py | placeholder auth before OAuth lands | replace with OauthClient after IdP integration | gerard | 2026-12-31 |
"""


def test_tc_r2_pat_7_01_bring_stubs_under_pattern_and_scaffold_byte_unchanged(
    tmp_path,
):
    """TC-R2-PAT-7-01 — the R2-PAT-7 acceptance test.

    STUBS.md is brought under the pattern by the four probe modules. The
    end-to-end round-trip is identity-preserving, `validate_file` returns
    `()`, and the SHA-256 of `_format_scaffold.py` on disk is identical
    before and after the probe round-trip — i.e. no probe module wrote to
    the scaffolding file during the test run.

    This is a *necessary* condition for the ADR-102 open/closed claim, not
    a sufficient proof of it: a probe that import-time monkey-patched the
    scaffolding's behaviour without writing to disk would pass this test
    cleanly. The narrower, mechanically-verifiable property the test pins
    is "no probe code mutates `_format_scaffold.py` on disk during a
    full-pattern round-trip"; the broader open/closed property relies on
    static review of the probe modules' imports (they read from
    `_format_scaffold`, they do not re-define its symbols)."""
    scaffold_before = _scaffold_sha256()

    target = tmp_path / "STUBS.md"
    target.write_text(_CONFORMING_STUBS_V2, encoding="utf-8")

    # validate_file (the gate-enforcement seam, mirroring calibration / roster)
    # returns empty on a conforming file.
    violations = validate_file(target)
    assert violations == ()

    # Parse → typed model.
    loaded = load_stubs_v2(target)
    assert isinstance(loaded, StubsV2File)
    assert loaded.schema_version == 1
    assert len(loaded.entries) == 2
    first = loaded.entries[0]
    assert isinstance(first, StubV2Entry)
    assert first.path == "stubs/parking.py"
    assert first.owner == "gerard"
    assert first.expiry == dt.date(2026, 9, 30)

    # Round-trip: serialise(loaded) yields markdown the parser reads back
    # equal to `loaded`. This is the four-artefact rule's correctness contract.
    out_path = tmp_path / "round-tripped.md"
    write_stubs_v2(out_path, loaded)
    re_loaded = load_stubs_v2(out_path)
    assert re_loaded.entries == loaded.entries
    assert re_loaded.schema_version == loaded.schema_version

    # And the validator stays clean on the round-tripped file.
    assert validate_file(out_path) == ()

    # The load-bearing assertion: _format_scaffold.py was not mutated by
    # any module import / call in the round-trip above.
    scaffold_after = _scaffold_sha256()
    assert scaffold_before == scaffold_after, (
        "_format_scaffold.py SHA-256 changed during the probe — R2-PAT-7 "
        "open/closed claim violated"
    )


def test_tc_r2_pat_7_02_unparseable_stubs_surfaces_one_typed_violation(tmp_path):
    """TC-R2-PAT-7-02 — realistic-fixture variant (parsing domain).

    A stubs file with no `---` frontmatter is reported as exactly one
    `Violation(kind=UNPARSEABLE)` by `validate_file` — never a partial
    document, never an un-typed exception (King — parse, don't validate;
    LANGSEC)."""
    target = tmp_path / "STUBS.md"
    target.write_text(
        "# Stubs\n\n## Active Stubs\n\nNo frontmatter, no table.\n",
        encoding="utf-8",
    )
    violations = validate_file(target)
    assert len(violations) == 1
    assert violations[0].kind is ViolationKind.UNPARSEABLE


def test_tc_r2_pat_7_03_extra_requirement_column_is_a_schema_violation(tmp_path):
    """The v2 probe declares the minimal canonical column set (no
    `Requirement`). A stubs file with the optional column triggers a
    `COLUMN-SET` schema_violation — the table column-set checker (P38-C01)
    catches the deviance.

    This is *not* an assertion that the Round-1 extended column shape is
    wrong; it pins the probe's deliberate scope choice (the probe models the
    closed minimal set; extending `ColumnSet` to support optional columns is
    a separate scaffolding feature, not a file-type adoption deliverable)."""
    body = (
        "---\nschema_version: 1\n---\n"
        "# Stubs\n\n## Active Stubs\n\n"
        "| Path | Reason | Real-provider Plan | Owner | Expiry | Requirement |\n"
        "|------|--------|--------------------|-------|--------|-------------|\n"
        "| stubs/p.py | r | plan | g | 2026-09-30 | GS-2 |\n"
    )
    target = tmp_path / "STUBS.md"
    target.write_text(body, encoding="utf-8")
    violations = validate_file(target)
    assert violations != ()
    assert any(v.code == "COLUMN-SET" for v in violations)


def test_tc_r2_pat_7_04_path_prefix_violation_is_a_schema_violation(tmp_path):
    """The stubs-specific check the scaffolding cannot express — every
    `Path` cell must begin with one of the recognised PATH_PREFIXES
    (`stubs/`, `walking-skeleton/stubs/`). A row outside the namespace
    yields a `schema_violation`."""
    body = (
        "---\nschema_version: 1\n---\n"
        "# Stubs\n\n## Active Stubs\n\n"
        "| Path | Reason | Real-provider Plan | Owner | Expiry |\n"
        "|------|--------|--------------------|-------|--------|\n"
        "| providers/mock.py | r | plan | g | 2026-09-30 |\n"
    )
    target = tmp_path / "STUBS.md"
    target.write_text(body, encoding="utf-8")
    violations = validate_file(target)
    assert violations != ()
    assert any("path prefix" in v.message.lower() for v in violations)


def test_truncated_row_is_a_schema_violation_not_silent_pass(tmp_path):
    """Pinned by P39-C01a review pass 1: a data row with fewer cells than
    the canonical column count must be a `schema_violation` from
    `validate_file`, not a silent pass. Without this check the validator
    would return `()` on a file `load_stubs_v2` raises on — a
    parser/validator divergence McConnell flags (fail loud at every
    boundary)."""
    body = (
        "---\nschema_version: 1\n---\n"
        "# Stubs\n\n## Active Stubs\n\n"
        "| Path | Reason | Real-provider Plan | Owner | Expiry |\n"
        "|------|--------|--------------------|-------|--------|\n"
        "| stubs/short.py | only three cells |\n"
    )
    target = tmp_path / "STUBS.md"
    target.write_text(body, encoding="utf-8")
    violations = validate_file(target)
    assert violations != ()
    assert any(v.code == "STUBS-V2-ROW-ARITY" for v in violations)


def test_load_stubs_v2_returns_empty_entries_on_deviant_header(tmp_path):
    """When the Active Stubs section's header columns deviate from the
    canonical set (e.g. an extra `Requirement` column), `load_stubs_v2`
    stands down and returns `entries=()` (parse-don't-validate). The
    structural violation is the validator's job, not the parser's. F-11
    direct-coverage pin for the otherwise validator-only branch."""
    body = (
        "---\nschema_version: 1\n---\n"
        "# Stubs\n\n## Active Stubs\n\n"
        "| Path | Reason | Real-provider Plan | Owner | Expiry | Requirement |\n"
        "|------|--------|--------------------|-------|--------|-------------|\n"
        "| stubs/p.py | r | plan | g | 2099-01-01 | REQ-1 |\n"
    )
    target = tmp_path / "STUBS.md"
    target.write_text(body, encoding="utf-8")
    loaded = load_stubs_v2(target)
    assert loaded.entries == ()


def test_serialise_refuses_cell_break_character_in_path(tmp_path):
    """`serialise` refuses any free-string entry field containing `|` or a
    line-boundary character (F-02 / R2-PAT-8 LANGSEC guard). A `path` with
    `|` would emit a syntactically broken table row that `load_stubs_v2`
    would refuse on read-back — refusing at write time is the
    parse-don't-validate posture."""
    from _stubs_v2_parser import StubV2Entry, StubsV2File
    from _stubs_v2_serialiser import SerialiseError

    bad = StubsV2File(
        schema_version=1,
        entries=(
            StubV2Entry(
                path="stubs/p|q.py",  # pipe in a free-string field
                reason="r",
                real_provider_plan="plan",
                owner="g",
                expiry=dt.date(2099, 1, 1),
            ),
        ),
    )
    with pytest.raises(SerialiseError):
        serialise(bad)


def test_load_stubs_v2_raises_typed_error_on_unparseable_expiry(tmp_path):
    """An expiry cell that is not ISO-8601 raises `StubsV2ParseError` from
    `load_stubs_v2` — the file structurally parses but a typed cell does
    not, which is a parser-level concern, distinct from the structural
    `UnparseableFileError`."""
    from _stubs_v2_parser import StubsV2ParseError

    body = (
        "---\nschema_version: 1\n---\n"
        "# Stubs\n\n## Active Stubs\n\n"
        "| Path | Reason | Real-provider Plan | Owner | Expiry |\n"
        "|------|--------|--------------------|-------|--------|\n"
        "| stubs/p.py | r | plan | g | not-a-date |\n"
    )
    target = tmp_path / "STUBS.md"
    target.write_text(body, encoding="utf-8")
    with pytest.raises(StubsV2ParseError):
        load_stubs_v2(target)
