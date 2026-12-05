"""Tests for `_roster_add` — the mechanical expert-addition tool (VAL-9).

The TC-VAL-9-01/02/03 acceptance tests come first (the outside-in tests of the
`add_expert` entry point — TDD-1 exempt as an internal library, but written and
run Red before implementation per Hard Gate 5). Unit tests for the rendering
helpers and the abort-on-invalid path follow, then the TDD-3 realistic-fixture
variants.

Run from the scripts directory:
    python3 -m pytest test_roster_add.py -q
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from _roster_add import AddExpertResult, ExpertFields, add_expert, add_expert_cli
from _roster_validator import validate_file

# --- Fixture builders -----------------------------------------------------

_TDD_FILE = """\
---
tier: "2a"
file-id: "domain/tdd.md"
activation-signal: "test-driven development"
---

# TDD — Domain Specialist

## Kent Beck

```roster-entry
canonical-name: "Kent Beck"
preferred-citation: "Beck"
citation-aliases: ["Beck", "Kent Beck"]
tier: "2a"
classification: "Canonical"
activation-signals: ["test-driven development", "tdd"]
```

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 5 | 5 | 5 | Canonical |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 4 | 5 | Canonical |

### Role

Beck grounds test-driven-development reviews.
"""

_USE_CASES_STUB = """\
---
tier: "2a"
file-id: "domain/use-cases.md"
activation-signal: "use cases"
---

# Use Cases — Domain Specialist
"""


def _make_tree(tmp_path: Path) -> str:
    """Build a minimal two-file roster: `domain/tdd.md` (Kent Beck, primary)
    and the empty stub `domain/use-cases.md`. Returns the roster root."""
    domain = tmp_path / "domain"
    domain.mkdir()
    (domain / "tdd.md").write_text(_TDD_FILE, encoding="utf-8")
    (domain / "use-cases.md").write_text(_USE_CASES_STUB, encoding="utf-8")
    return str(tmp_path)


def _cockburn() -> ExpertFields:
    """A schema-valid primary-entry addition (TC-VAL-9-01 input)."""
    return ExpertFields(
        canonical_name="Alistair Cockburn",
        preferred_citation="Cockburn",
        citation_aliases=("Cockburn", "Alistair Cockburn"),
        tier="2a",
        classification="Established",
        activation_signals=("use cases", "crystal methods"),
        role_prose="Cockburn grounds use-case and lightweight-method reviews.",
        expert_score_row=(4, 4, 4, 3, 4),
        work_score_row=(4, 4, 3, 4),
        score_tables_ref=None,
    )


# --- TC-VAL-9-01: schema-valid entry + index regeneration -----------------


class TestAddExpertSchemaValid:
    def test_add_produces_a_schema_valid_entry_in_the_tier_file(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")

        result = add_expert(_cockburn(), tier_file, root)

        assert isinstance(result, AddExpertResult)
        assert result.status == "added"
        assert result.existing_file is None
        assert result.violations == ()
        # The new entry is on disk and the whole tier file validates clean.
        assert validate_file(tier_file, root) == ()
        assert "Alistair Cockburn" in Path(tier_file).read_text(encoding="utf-8")

    def test_added_entry_carries_both_score_tables_with_canonical_columns(
        self, tmp_path
    ):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        add_expert(_cockburn(), tier_file, root)
        text = Path(tier_file).read_text(encoding="utf-8")
        assert "| Authority | Publication | Breadth | Adoption | Currency |" in text
        assert "| Specificity | Depth | Currency | Influence |" in text
        assert "### Role" in text


# --- TC-VAL-9-02: duplicate rejection -------------------------------------


class TestAddExpertDuplicateRejection:
    def test_duplicate_canonical_name_is_rejected_naming_the_existing_file(
        self, tmp_path
    ):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        dup = ExpertFields(
            canonical_name="Kent Beck",
            preferred_citation="Beck",
            citation_aliases=("Beck", "Kent Beck"),
            tier="2a",
            classification="Canonical",
            activation_signals=("tdd",),
            role_prose="A second Kent Beck — must be rejected.",
            expert_score_row=(5, 5, 5, 5, 5),
            work_score_row=(5, 5, 5, 5),
            score_tables_ref=None,
        )

        result = add_expert(dup, tier_file, root)

        assert result.status == "rejected"
        assert result.existing_file is not None
        assert result.existing_file.endswith("tdd.md")
        # The rejection conveys the existing entry (TC-VAL-9-02 message shape).
        assert any(
            "Kent Beck" in v.message and "tdd.md" in v.message
            for v in result.violations
        )

    def test_a_rejected_add_has_zero_filesystem_side_effects(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        before = Path(tier_file).read_text(encoding="utf-8")
        dup = ExpertFields(
            canonical_name="Kent Beck",
            preferred_citation="Beck",
            citation_aliases=("Beck",),
            tier="2a",
            classification="Canonical",
            activation_signals=("tdd",),
            role_prose="duplicate",
            expert_score_row=(5, 5, 5, 5, 5),
            work_score_row=(5, 5, 5, 5),
            score_tables_ref=None,
        )
        add_expert(dup, tier_file, root)
        assert Path(tier_file).read_text(encoding="utf-8") == before
        # The index file was never created either.
        assert not (tmp_path / "domain-specialists.md").exists()


# --- TC-VAL-9-03: index regeneration --------------------------------------


class TestAddExpertIndexRegeneration:
    def test_affected_index_contains_a_row_for_the_added_expert(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        add_expert(_cockburn(), tier_file, root)
        index = tmp_path / "domain-specialists.md"
        assert index.is_file()
        index_text = index.read_text(encoding="utf-8")
        assert "Alistair Cockburn" in index_text
        assert "domain/use-cases.md" in index_text

    def test_only_the_affected_tier_index_is_written(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        add_expert(_cockburn(), tier_file, root)
        # tier 2a -> domain-specialists.md only; the other two indexes have no
        # tier directory and are not touched.
        assert (tmp_path / "domain-specialists.md").is_file()
        assert not (tmp_path / "stack-specialists.md").exists()
        assert not (tmp_path / "industry-specialists.md").exists()


# --- Abort-on-invalid -----------------------------------------------------


class TestAddExpertAbortsOnInvalidEntry:
    def test_an_entry_that_fails_validation_aborts_the_write(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        before = Path(tier_file).read_text(encoding="utf-8")
        # classification not in the closed vocabulary -> schema_violation.
        invalid = ExpertFields(
            canonical_name="Grady Booch",
            preferred_citation="Booch",
            citation_aliases=("Booch",),
            tier="2a",
            classification="LegendaryGuru",
            activation_signals=("ooad",),
            role_prose="Booch.",
            expert_score_row=(4, 4, 4, 4, 4),
            work_score_row=(4, 4, 4, 4),
            score_tables_ref=None,
        )
        result = add_expert(invalid, tier_file, root)
        assert result.status == "rejected"
        assert result.violations != ()
        # Write aborted: tier file restored exactly.
        assert Path(tier_file).read_text(encoding="utf-8") == before

    def test_tier_file_that_does_not_exist_raises(self, tmp_path):
        root = _make_tree(tmp_path)
        with pytest.raises(FileNotFoundError):
            add_expert(_cockburn(), str(tmp_path / "domain" / "missing.md"), root)


# --- TDD-3 realistic-fixture variants (domain: parsing) -------------------


class TestAddExpertRealisticFixtures:
    def test_duplicate_scan_skips_an_unparseable_roster_file(self, tmp_path):
        """An unparseable file elsewhere in the roster must not crash the
        duplicate scan — `find_primary_entry` skips it, the add succeeds."""
        root = _make_tree(tmp_path)
        stack = tmp_path / "stack"
        stack.mkdir()
        # Unterminated frontmatter fence -> parse failure.
        (stack / "broken.md").write_text('---\ntier: "3"\n', encoding="utf-8")
        tier_file = str(tmp_path / "domain" / "use-cases.md")

        result = add_expert(_cockburn(), tier_file, root)

        assert result.status == "added"

    def test_add_with_a_pipe_in_the_canonical_name(self, tmp_path):
        """A `|` in a field value: the roster-entry block tolerates it (no
        escape needed inside the fenced block) and the regenerated index cell
        escapes it — the add still succeeds and validates clean."""
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        piped = ExpertFields(
            canonical_name="A|B Researcher",
            preferred_citation="A|B",
            citation_aliases=("A|B",),
            tier="2a",
            classification="Recognised",
            activation_signals=("split testing",),
            role_prose="Edge-case expert.",
            expert_score_row=(3, 3, 3, 3, 3),
            work_score_row=(3, 3, 3, 3),
            score_tables_ref=None,
        )
        result = add_expert(piped, tier_file, root)
        assert result.status == "added"
        assert validate_file(tier_file, root) == ()
        index_text = (tmp_path / "domain-specialists.md").read_text(encoding="utf-8")
        # The index cell escapes the pipe so the column count is preserved.
        assert r"A\|B Researcher" in index_text


# --- Malformed-bundle programmer errors -----------------------------------


class TestAddExpertMalformedBundle:
    """A malformed `ExpertFields` violates the migration §5 contract — a
    programmer error, so `add_expert` raises `ValueError` (it does not return
    a rejection)."""

    def test_neither_score_rows_nor_ref_raises(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bad = ExpertFields(
            canonical_name="Nobody",
            preferred_citation="Nobody",
            citation_aliases=("Nobody",),
            tier="2a",
            classification="Emerging",
            activation_signals=("x",),
            role_prose="r",
            expert_score_row=None,
            work_score_row=None,
            score_tables_ref=None,
        )
        with pytest.raises(ValueError, match="exactly one"):
            add_expert(bad, tier_file, root)

    def test_wrong_length_expert_score_row_raises(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bad = ExpertFields(
            canonical_name="Nobody",
            preferred_citation="Nobody",
            citation_aliases=("Nobody",),
            tier="2a",
            classification="Emerging",
            activation_signals=("x",),
            role_prose="r",
            expert_score_row=(4, 4, 4, 4),  # 4 values — must be 5
            work_score_row=(4, 4, 3, 4),
            score_tables_ref=None,
        )
        with pytest.raises(ValueError, match="expert_score_row"):
            add_expert(bad, tier_file, root)

    def test_wrong_length_work_score_row_raises(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bad = ExpertFields(
            canonical_name="Nobody",
            preferred_citation="Nobody",
            citation_aliases=("Nobody",),
            tier="2a",
            classification="Emerging",
            activation_signals=("x",),
            role_prose="r",
            expert_score_row=(4, 4, 4, 4, 4),
            work_score_row=(4, 4, 3),  # 3 values — must be 4
            score_tables_ref=None,
        )
        with pytest.raises(ValueError, match="work_score_row"):
            add_expert(bad, tier_file, root)


# === P34-C01: add_expert_cli — the surface the /gvm-experts skill invokes ==


def _fields_bundle() -> dict:
    """A schema-valid primary-entry field bundle (the JSON shape the
    /gvm-experts skill assembles and the CLI consumes)."""
    return {
        "canonical_name": "Alistair Cockburn",
        "preferred_citation": "Cockburn",
        "citation_aliases": ["Cockburn", "Alistair Cockburn"],
        "tier": "2a",
        "classification": "Established",
        "activation_signals": ["use cases", "crystal methods"],
        "role_prose": "Cockburn grounds use-case and lightweight-method reviews.",
        "expert_score_row": [4, 4, 4, 3, 4],
        "work_score_row": [4, 4, 3, 4],
    }


def _write_bundle(tmp_path: Path, bundle: dict, name: str = "fields.json") -> str:
    """Write `bundle` to `<tmp_path>/<name>` as JSON; return the path."""
    path = tmp_path / name
    path.write_text(json.dumps(bundle), encoding="utf-8")
    return str(path)


# --- TC-VAL-9-via-skill: outside-in acceptance test -----------------------


class TestAddExpertCliAcceptance:
    def test_cli_adds_an_expert_end_to_end(self, tmp_path):
        """Adding an expert through the CLI yields a schema-valid entry in the
        tier file and a regenerated index naming the new expert — the
        behaviour the /gvm-experts skill delivers (migration §6, D-2)."""
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        fields_json = _write_bundle(tmp_path, _fields_bundle())

        exit_code = add_expert_cli([fields_json, tier_file, root])

        assert exit_code == 0
        tier_text = Path(tier_file).read_text(encoding="utf-8")
        assert "Alistair Cockburn" in tier_text
        # Schema-valid by construction: the whole tier file validates clean.
        assert validate_file(tier_file, root) == ()
        # The affected index was regenerated and names the new expert.
        index = tmp_path / "domain-specialists.md"
        assert index.is_file()
        assert "Alistair Cockburn" in index.read_text(encoding="utf-8")


# --- CLI exit-code contract ----------------------------------------------


class TestAddExpertCli:
    def test_duplicate_canonical_name_exits_1(self, tmp_path, capsys):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bundle = _fields_bundle()
        bundle["canonical_name"] = "Kent Beck"  # already in domain/tdd.md
        fields_json = _write_bundle(tmp_path, bundle)

        assert add_expert_cli([fields_json, tier_file, root]) == 1
        # The rejection is printed to stdout — the channel the skill reads to
        # distinguish a rejection from a usage-error diagnostic.
        captured = capsys.readouterr()
        assert "rejected:" in captured.out
        assert captured.err == ""

    def test_entry_failing_validation_exits_1(self, tmp_path, capsys):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bundle = _fields_bundle()
        bundle["classification"] = "LegendaryGuru"  # not in the closed vocab
        fields_json = _write_bundle(tmp_path, bundle)

        assert add_expert_cli([fields_json, tier_file, root]) == 1
        captured = capsys.readouterr()
        assert "rejected:" in captured.out
        assert captured.err == ""

    def test_secondary_entry_with_score_tables_ref_exits_0(self, tmp_path, capsys):
        """A secondary multi-file entry carries `score_tables_ref` and no
        inline score rows (SCH-7) — the CLI must build and add it (exit 0).
        `validate_file` checks the `file#anchor` syntax + path containment;
        anchor resolution is a `validate_roster`-level check, so the add
        succeeds against a syntactically valid ref."""
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bundle = _fields_bundle()
        del bundle["expert_score_row"]
        del bundle["work_score_row"]
        bundle["score_tables_ref"] = "domain/tdd.md#kent-beck"
        fields_json = _write_bundle(tmp_path, bundle)

        assert add_expert_cli([fields_json, tier_file, root]) == 0
        assert validate_file(tier_file, root) == ()
        # The success confirmation goes to stdout, not stderr.
        captured = capsys.readouterr()
        assert "added:" in captured.out
        assert captured.err == ""

    def test_malformed_json_exits_2(self, tmp_path, capsys):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bad = tmp_path / "bad.json"
        bad.write_text("{not valid json", encoding="utf-8")

        assert add_expert_cli([str(bad), tier_file, root]) == 2
        # A usage error is printed to stderr, not stdout.
        captured = capsys.readouterr()
        assert "error:" in captured.err
        assert captured.out == ""

    def test_unreadable_fields_file_exits_2(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        missing = str(tmp_path / "no-such-bundle.json")

        assert add_expert_cli([missing, tier_file, root]) == 2

    def test_missing_required_key_exits_2(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bundle = _fields_bundle()
        del bundle["role_prose"]
        fields_json = _write_bundle(tmp_path, bundle)

        assert add_expert_cli([fields_json, tier_file, root]) == 2

    def test_non_object_bundle_exits_2(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        fields_json = _write_bundle(tmp_path, ["not", "an", "object"])

        assert add_expert_cli([fields_json, tier_file, root]) == 2

    def test_missing_tier_file_exits_2(self, tmp_path):
        root = _make_tree(tmp_path)
        fields_json = _write_bundle(tmp_path, _fields_bundle())
        missing_tier = str(tmp_path / "domain" / "missing.md")

        assert add_expert_cli([fields_json, missing_tier, root]) == 2

    def test_malformed_bundle_both_rows_and_ref_exits_2(self, tmp_path):
        """Both score rows AND score_tables_ref set violates the §5 mutual
        exclusion — `add_expert._check_bundle` raises `ValueError`; the CLI
        surfaces it as a usage error (exit 2), not a rejection."""
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bundle = _fields_bundle()
        bundle["score_tables_ref"] = "domain/tdd.md#kent-beck"
        fields_json = _write_bundle(tmp_path, bundle)

        assert add_expert_cli([fields_json, tier_file, root]) == 2

    def test_wrong_argument_count_exits_2(self, tmp_path):
        # argparse rejects the missing positional before any roster access.
        fields_json = _write_bundle(tmp_path, _fields_bundle())
        # Missing the roster_root positional.
        assert add_expert_cli([fields_json, str(tmp_path)]) == 2

    def test_rejected_add_leaves_the_tier_file_untouched(self, tmp_path):
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        before = Path(tier_file).read_text(encoding="utf-8")
        bundle = _fields_bundle()
        bundle["canonical_name"] = "Kent Beck"
        fields_json = _write_bundle(tmp_path, bundle)

        add_expert_cli([fields_json, tier_file, root])

        assert Path(tier_file).read_text(encoding="utf-8") == before


# --- TDD-3 realistic-fixture variant (domain: parsing — JSON input edge) --


class TestAddExpertCliRealisticFixtures:
    def test_cli_adds_an_expert_with_unicode_and_multiline_prose(self, tmp_path):
        """A real field bundle carries non-ASCII names and multi-line role
        prose — the JSON-decode → ExpertFields → add_expert path must preserve
        both and still produce a schema-valid entry."""
        root = _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "use-cases.md")
        bundle = _fields_bundle()
        bundle["canonical_name"] = "José Müller-Aragón"
        bundle["preferred_citation"] = "Müller-Aragón"
        bundle["citation_aliases"] = ["Müller-Aragón", "J. Müller"]
        bundle["role_prose"] = (
            "Müller-Aragón grounds café-façade interaction reviews.\n"
            "A second line of role prose, to exercise multi-line text."
        )
        fields_json = _write_bundle(tmp_path, bundle)

        exit_code = add_expert_cli([fields_json, tier_file, root])

        assert exit_code == 0
        tier_text = Path(tier_file).read_text(encoding="utf-8")
        assert "José Müller-Aragón" in tier_text
        assert validate_file(tier_file, root) == ()


# --- P38-C10 — ADR-302 routing through `_roster_serialiser` ----------------


class TestAddExpertRoutesThroughSerialiser:
    """ADR-302: `add_expert` parses the tier file into a `RosterFile`, appends
    the new `ExpertEntry`, and `_roster_serialiser.serialise` renders the whole
    file. The headline property is *preamble preservation* — a whole-file
    serialise that dropped the preamble would silently delete the `# <title>`
    H1 from every tier file it touched (the gap P38-C10 closes)."""

    def test_add_expert_preserves_the_file_preamble(self, tmp_path):
        """`_TDD_FILE` carries a `# TDD — Domain Specialist` preamble. After
        the routed add, the file still leads with it — the model is
        preamble-lossless, so the whole-file serialise round-trips it."""
        _make_tree(tmp_path)
        tier_file = str(tmp_path / "domain" / "tdd.md")
        result = add_expert(_cockburn(), tier_file, str(tmp_path))
        assert result.status == "added"
        tier_text = Path(tier_file).read_text(encoding="utf-8")
        assert "# TDD — Domain Specialist" in tier_text
        # both the pre-existing and the new expert survive the whole-file
        # re-serialise, and the result still validates clean.
        assert "Kent Beck" in tier_text
        assert "Alistair Cockburn" in tier_text
        assert validate_file(tier_file, str(tmp_path)) == ()

    def test_add_expert_rejects_an_unparseable_tier_file(self, tmp_path):
        """An unparseable tier file cannot be re-serialised — `add_expert`
        rejects, surfacing the `unparseable` violation; the file is
        untouched."""
        domain = tmp_path / "domain"
        domain.mkdir()
        broken = domain / "use-cases.md"
        # An unterminated `roster-entry` fence — an unparseable file.
        broken_text = '---\ntier: "2a"\nfile-id: "domain/use-cases.md"\n'
        broken_text += 'activation-signal: "use cases"\n---\n\n## X\n\n'
        broken_text += '```roster-entry\ncanonical-name: "X"\n'
        broken.write_text(broken_text, encoding="utf-8")
        result = add_expert(_cockburn(), str(broken), str(tmp_path))
        assert result.status == "rejected"
        assert any(v.kind == "unparseable" for v in result.violations)
        assert broken.read_text(encoding="utf-8") == broken_text

    def test_add_expert_rejects_when_serialise_refuses(self, tmp_path):
        """A tier file whose existing entry carries a malformed `roster-entry`
        line cannot round-trip — `serialise` raises `SerialiseError`;
        `add_expert` returns a `rejected` result and leaves the file
        untouched (forward-notes §P38-C10)."""
        domain = tmp_path / "domain"
        domain.mkdir()
        tier = domain / "use-cases.md"
        # A malformed block line (`bad line here` matches no ADR-102 value
        # form) — the file parses (ADR-105) but `serialise` refuses the
        # non-canonical model.
        malformed = (
            '---\ntier: "2a"\nfile-id: "domain/use-cases.md"\n'
            'activation-signal: "use cases"\n---\n\n'
            "# Use Cases — Domain Specialist\n\n## Existing\n\n"
            "```roster-entry\n"
            'canonical-name: "Existing"\n'
            "bad line here\n"
            "```\n\n### Role\n\nprose.\n"
        )
        tier.write_text(malformed, encoding="utf-8")
        result = add_expert(_cockburn(), str(tier), str(tmp_path))
        assert result.status == "rejected"
        assert any(v.code == "R2-RST-4" for v in result.violations)
        assert tier.read_text(encoding="utf-8") == malformed
