"""Tests for `_roster_migrate` (P33-C04a) — the additive file transform, the
persisted migration checklist, and per-file `validate_file` integration.

Covers MIG-1 (resumable checklist), MIG-2 (additive transform — incl. the
`[PROPERTY]` test TC-MIG-2-03), MIG-4 (per-file validation), MIG-5 (schema-valid
output). Run from the `scripts/` directory: `python3 -m pytest test_roster_migrate.py`.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

pytest.importorskip(
    "hypothesis", reason="property tests require hypothesis"
)
from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from _roster_migrate import (
    ActivateResult,
    AliasProposal,
    DiscrepancyRecord,
    EntryAliasCandidates,
    EntryMigrationFields,
    FileMigrationFields,
    MigrateFileResult,
    RestoreResult,
    _set_status,
    activate,
    init_checklist,
    migrate_file,
    propose_aliases,
    read_checklist,
    restore,
    roster_migrate_cli,
    run_reconciliation_audit,
)
from _roster_validator import validate_file

# --- fixtures -------------------------------------------------------------

_EXPERT_TABLE = (
    "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
    "|-----------|-------------|---------|----------|----------|----------------|\n"
    "| 5 | 5 | 5 | 5 | 5 | Canonical |"
)
_WORK_TABLE = (
    "| Specificity | Depth | Currency | Influence | Classification |\n"
    "|-------------|-------|----------|-----------|----------------|\n"
    "| 5 | 5 | 4 | 5 | Canonical |"
)


def _old_primary_file() -> str:
    """A synthetic old-format domain file with one primary entry."""
    return (
        "# Domain Specialists — Refactoring\n\n"
        "## Martin Fowler\n\n"
        "**Source:** *Refactoring* (2nd ed.), Addison-Wesley (2018)\n\n"
        f"{_EXPERT_TABLE}\n\n"
        f"{_WORK_TABLE}\n\n"
        "**Role:** Grounds refactoring reviews — naming, code smells.\n"
    )


def _primary_entry() -> EntryMigrationFields:
    return EntryMigrationFields(
        display_heading="Martin Fowler",
        canonical_name="Martin Fowler",
        preferred_citation="Fowler",
        citation_aliases=("Fowler", "Martin Fowler"),
        classification="Canonical",
        activation_signals=("refactoring", "code smell"),
        role_old_text="**Role:** Grounds refactoring reviews — naming, code smells.",
        role_prose="Grounds refactoring reviews — naming, code smells.",
        score_tables_ref=None,
    )


def _primary_bundle() -> FileMigrationFields:
    return FileMigrationFields(
        tier="2a", activation_signal="refactoring", entries=(_primary_entry(),)
    )


def _make_old_tree(tmp_path: Path) -> tuple[str, str, str]:
    """Lay out a roster root with one old-format file. Returns
    (roster_root, file_path, staging_dir)."""
    roster_root = tmp_path / "roster"
    (roster_root / "domain").mkdir(parents=True)
    file_path = roster_root / "domain" / "refactoring.md"
    file_path.write_text(_old_primary_file(), encoding="utf-8")
    staging_dir = tmp_path / "staging"
    return str(roster_root), str(file_path), str(staging_dir)


# --- TC-MIG-5: schema-valid output ----------------------------------------


class TestMigrateFileProducesValidOutput:
    def test_migrated_file_carries_machine_readable_fields(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert "```roster-entry" in staged
        for field in (
            'canonical-name: "Martin Fowler"',
            'preferred-citation: "Fowler"',
            'tier: "2a"',
            'classification: "Canonical"',
        ):
            assert field in staged
        assert 'citation-aliases: ["Fowler", "Martin Fowler"]' in staged
        assert "### Role" in staged

    def test_migrated_file_passes_validate_file(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        assert isinstance(result, MigrateFileResult)
        assert result.violations == ()

    def test_frontmatter_prepended_with_file_id(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert staged.startswith("---\n")
        assert 'file-id: "domain/refactoring.md"' in staged
        assert 'activation-signal: "refactoring"' in staged


# --- MIG-2: additive transform --------------------------------------------


class TestAdditiveTransform:
    def test_score_tables_carried_verbatim(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert _EXPERT_TABLE in staged
        assert _WORK_TABLE in staged

    def test_source_work_prose_carried_verbatim(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert "**Source:** *Refactoring* (2nd ed.), Addison-Wesley (2018)" in staged

    def test_role_narrative_preserved_under_role_heading(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert "### Role\n\nGrounds refactoring reviews — naming, code smells." in staged
        # the old bold label is relabelled, not left as a second copy
        assert "**Role:**" not in staged

    def test_tier_1_omits_file_level_activation_signal(self, tmp_path):
        roster_root = tmp_path / "roster"
        roster_root.mkdir()
        file_path = roster_root / "architecture-specialists.md"
        file_path.write_text(
            "# Architecture Specialists\n\n"
            "## Kent Beck\n\n"
            "**Source:** *TDD*, Addison-Wesley (2002)\n\n"
            f"{_EXPERT_TABLE}\n\n{_WORK_TABLE}\n\n"
            "**Role:** TDD discipline.\n",
            encoding="utf-8",
        )
        staging_dir = tmp_path / "staging"
        entry = EntryMigrationFields(
            display_heading="Kent Beck",
            canonical_name="Kent Beck",
            preferred_citation="Beck",
            citation_aliases=("Beck", "Kent Beck"),
            classification="Canonical",
            activation_signals=("always-active",),
            role_old_text="**Role:** TDD discipline.",
            role_prose="TDD discipline.",
            score_tables_ref=None,
        )
        bundle = FileMigrationFields(
            tier="1", activation_signal=None, entries=(entry,)
        )
        result = migrate_file(
            str(file_path), bundle, str(staging_dir), str(roster_root)
        )
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert "activation-signal:" not in staged.split("---", 2)[1]
        assert result.violations == ()


# --- MIG-1: resumable checklist -------------------------------------------


class TestChecklist:
    def test_init_checklist_seeds_all_files_pending(self, tmp_path):
        staging_dir = str(tmp_path / "staging")
        ids = ("architecture-specialists.md", "domain/tdd.md", "stack/python.md")
        init_checklist(staging_dir, ids)
        status = read_checklist(staging_dir)
        assert status == dict.fromkeys(ids, "pending")

    def test_init_checklist_refuses_to_overwrite(self, tmp_path):
        staging_dir = str(tmp_path / "staging")
        init_checklist(staging_dir, ("domain/tdd.md",))
        with pytest.raises(FileExistsError):
            init_checklist(staging_dir, ("domain/tdd.md",))

    def test_migrate_file_transitions_row_to_validated(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        init_checklist(staging_dir, ("domain/refactoring.md",))
        migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        assert read_checklist(staging_dir)["domain/refactoring.md"] == "validated"

    def test_resume_reports_mix_of_validated_and_pending(self, tmp_path):
        """TC-MIG-1-01 — a resumed run sees done files as `validated`, the rest
        `pending`; the done file is not re-processed."""
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        init_checklist(
            staging_dir, ("domain/refactoring.md", "stack/python.md")
        )
        migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        status = read_checklist(staging_dir)
        assert status["domain/refactoring.md"] == "validated"
        assert status["stack/python.md"] == "pending"

    def test_migrate_file_creates_checklist_lazily(self, tmp_path):
        """`migrate_file` does not require `init_checklist` first — it upserts
        its own row so the function is independently usable."""
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        assert read_checklist(staging_dir)["domain/refactoring.md"] == "validated"


# --- MIG-4: per-file validation during the pass ---------------------------


class TestPerFileValidation:
    def test_blocking_violation_leaves_row_at_migrated(self, tmp_path):
        """A staged file with a blocking violation stays `migrated`, not
        `validated`, and the violations surface in the result."""
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        # preferred-citation not a member of citation-aliases → schema_violation
        bad_entry = EntryMigrationFields(
            display_heading="Martin Fowler",
            canonical_name="Martin Fowler",
            preferred_citation="NotAnAlias",
            citation_aliases=("Fowler", "Martin Fowler"),
            classification="Canonical",
            activation_signals=("refactoring",),
            role_old_text="**Role:** Grounds refactoring reviews — naming, code smells.",
            role_prose="Grounds refactoring reviews.",
            score_tables_ref=None,
        )
        bundle = FileMigrationFields(
            tier="2a", activation_signal="refactoring", entries=(bad_entry,)
        )
        result = migrate_file(file_path, bundle, staging_dir, roster_root)
        assert result.violations != ()
        # Every scaffolding `Violation` blocks — the closed two-kind enum has
        # no non-blocking kind (ADR-304), so a non-empty result is a refusal.
        assert read_checklist(staging_dir)["domain/refactoring.md"] == "migrated"

    def test_per_file_validation_matches_direct_validate_file(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
        direct = validate_file(result.staged_path, staging_dir)
        assert result.violations == direct


# --- error paths ----------------------------------------------------------


class TestErrorPaths:
    def test_missing_path_raises_file_not_found(self, tmp_path):
        roster_root = tmp_path / "roster"
        roster_root.mkdir()
        with pytest.raises(FileNotFoundError):
            migrate_file(
                str(roster_root / "nope.md"),
                _primary_bundle(),
                str(tmp_path / "staging"),
                str(roster_root),
            )

    def test_already_migrated_file_raises(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        Path(file_path).write_text(
            '---\ntier: "2a"\n---\n\n# already migrated\n', encoding="utf-8"
        )
        with pytest.raises(ValueError, match="frontmatter"):
            migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)

    def test_unknown_display_heading_raises(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        entry = _primary_entry()
        wrong = EntryMigrationFields(
            display_heading="Nobody Here",
            canonical_name=entry.canonical_name,
            preferred_citation=entry.preferred_citation,
            citation_aliases=entry.citation_aliases,
            classification=entry.classification,
            activation_signals=entry.activation_signals,
            role_old_text=entry.role_old_text,
            role_prose=entry.role_prose,
            score_tables_ref=None,
        )
        bundle = FileMigrationFields(
            tier="2a", activation_signal="refactoring", entries=(wrong,)
        )
        with pytest.raises(ValueError, match="heading"):
            migrate_file(file_path, bundle, staging_dir, roster_root)

    def test_unknown_role_text_raises(self, tmp_path):
        roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
        entry = _primary_entry()
        wrong = EntryMigrationFields(
            display_heading=entry.display_heading,
            canonical_name=entry.canonical_name,
            preferred_citation=entry.preferred_citation,
            citation_aliases=entry.citation_aliases,
            classification=entry.classification,
            activation_signals=entry.activation_signals,
            role_old_text="**Role:** text that is not in the file",
            role_prose=entry.role_prose,
            score_tables_ref=None,
        )
        bundle = FileMigrationFields(
            tier="2a", activation_signal="refactoring", entries=(wrong,)
        )
        with pytest.raises(ValueError, match="role"):
            migrate_file(file_path, bundle, staging_dir, roster_root)


# --- realistic-fixture variant (TDD-3 — `parsing` domain) -----------------


class TestRealisticFixture:
    def test_heterogeneous_old_file_with_secondary_entry(self, tmp_path):
        """A real-shaped old file: em-dash heading, `**Role in site survey:**`
        label, a secondary entry (`*Expert scored in …*` prose, no inline
        tables), a multi-paragraph role narrative."""
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        # the primary's score tables live in architecture-specialists.md, which
        # the secondary cross-references; that file must exist for the staged
        # roster to be coherent, but validate_file (structural) only checks
        # containment, not resolution, so a stub target file is enough here.
        (roster_root / "architecture-specialists.md").write_text(
            "# Architecture Specialists\n", encoding="utf-8"
        )
        old = (
            "# Refactoring — Domain Specialist\n\n"
            "## Martin Fowler — Refactoring & Enterprise Patterns\n\n"
            "**Sources:**\n"
            "- *Refactoring* (2nd ed.), Addison-Wesley (2018)\n"
            "- *Patterns of Enterprise Application Architecture* (2002)\n\n"
            "*Expert scored in `architecture-specialists.md`. "
            "Classification: Canonical.*\n\n"
            "**Role in site survey:** Pattern recognition — identifies which\n"
            "enterprise patterns are in use.\n\n"
            "It also detects code smells and structural drift.\n"
        )
        file_path = roster_root / "domain" / "refactoring.md"
        file_path.write_text(old, encoding="utf-8")
        staging_dir = tmp_path / "staging"
        entry = EntryMigrationFields(
            display_heading="Martin Fowler — Refactoring & Enterprise Patterns",
            canonical_name="Martin Fowler",
            preferred_citation="Fowler",
            citation_aliases=("Fowler", "Martin Fowler"),
            classification="Canonical",
            activation_signals=("refactoring", "enterprise patterns"),
            role_old_text=(
                "**Role in site survey:** Pattern recognition — identifies which\n"
                "enterprise patterns are in use.\n\n"
                "It also detects code smells and structural drift."
            ),
            role_prose=(
                "Pattern recognition — identifies which enterprise patterns are "
                "in use.\n\nIt also detects code smells and structural drift."
            ),
            score_tables_ref="architecture-specialists.md#martin-fowler",
        )
        bundle = FileMigrationFields(
            tier="2a", activation_signal="refactoring", entries=(entry,)
        )
        result = migrate_file(
            str(file_path), bundle, str(staging_dir), str(roster_root)
        )
        staged = Path(result.staged_path).read_text(encoding="utf-8")
        assert result.violations == ()
        assert 'score-tables-ref: "architecture-specialists.md#martin-fowler"' in staged
        # source-work prose carried verbatim
        assert "**Sources:**" in staged
        assert "*Patterns of Enterprise Application Architecture* (2002)" in staged
        # the multi-paragraph role narrative survives
        assert "It also detects code smells and structural drift." in staged


# --- TC-MIG-2-03 `[PROPERTY]` — additive preservation ---------------------

_safe_text = st.text(
    alphabet=st.characters(
        whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters=" "
    ),
    min_size=1,
    max_size=40,
).map(str.strip).filter(lambda s: len(s) > 0)


# An "entry spec": whether the entry is secondary (cross-references its score
# tables) or primary (inline tables), its source works, role sentences, and
# score rows. One spec is paired with one unique heading name per example.
_entry_spec = st.fixed_dictionaries(
    {
        "secondary": st.booleans(),
        "sources": st.lists(_safe_text, min_size=1, max_size=3, unique=True),
        "role_sentences": st.lists(_safe_text, min_size=1, max_size=3, unique=True),
        "expert": st.lists(
            st.integers(min_value=1, max_value=5), min_size=5, max_size=5
        ),
        "work": st.lists(
            st.integers(min_value=1, max_value=5), min_size=4, max_size=4
        ),
    }
)


@settings(max_examples=120, deadline=None)
@given(
    names=st.lists(_safe_text, min_size=1, max_size=3, unique=True),
    specs=st.lists(_entry_spec, min_size=1, max_size=3),
)
def test_additive_preservation_property(tmp_path_factory, names, specs):
    """For all pre-migration entries — across a multi-entry file with a mix of
    primary and secondary entries — every score row, every score value, every
    role-narrative sentence, and every source work present in the input is
    present in the migrated output: the transform only adds, never removes or
    alters existing content (TC-MIG-2-03)."""
    pairs = list(zip(names, specs))  # one spec per unique heading
    tmp_path = tmp_path_factory.mktemp("prop")
    roster_root = tmp_path / "roster"
    (roster_root / "domain").mkdir(parents=True)

    blocks: list[str] = ["# Domain Specialists"]
    entries: list[EntryMigrationFields] = []
    expect_rows: list[str] = []
    for name, spec in pairs:
        # the role text is prefixed with the unique heading name so each
        # `role_old_text` is unique across entries (the relabel is a
        # first-occurrence replace).
        role_text = f"{name} — " + " ".join(f"{s}." for s in spec["role_sentences"])
        source_lines = "\n".join(f"**Source:** {s}" for s in spec["sources"])
        if spec["secondary"]:
            body = (
                f"{source_lines}\n\n*Expert scored in architecture-specialists.md.*"
            )
            ref: str | None = "architecture-specialists.md#anchor"
        else:
            expert_row = (
                "| " + " | ".join(str(s) for s in spec["expert"]) + " | Canonical |"
            )
            work_row = (
                "| " + " | ".join(str(s) for s in spec["work"]) + " | Canonical |"
            )
            expect_rows += [expert_row, work_row]
            body = (
                f"{source_lines}\n\n"
                "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
                "|-----------|-------------|---------|----------|----------|----------------|\n"
                f"{expert_row}\n\n"
                "| Specificity | Depth | Currency | Influence | Classification |\n"
                "|-------------|-------|----------|-----------|----------------|\n"
                f"{work_row}"
            )
            ref = None
        blocks.append(f"## {name}\n\n{body}\n\n**Role:** {role_text}")
        entries.append(
            EntryMigrationFields(
                display_heading=name,
                canonical_name=name,
                preferred_citation=name,
                citation_aliases=(name,),
                classification="Canonical",
                activation_signals=("signal",),
                role_old_text=f"**Role:** {role_text}",
                role_prose=role_text,
                score_tables_ref=ref,
            )
        )

    old = "\n\n".join(blocks) + "\n"
    file_path = roster_root / "domain" / "x.md"
    file_path.write_text(old, encoding="utf-8")
    bundle = FileMigrationFields(
        tier="2a", activation_signal="signal", entries=tuple(entries)
    )
    result = migrate_file(
        str(file_path), bundle, str(tmp_path / "staging"), str(roster_root)
    )
    staged = Path(result.staged_path).read_text(encoding="utf-8")
    # every score row of every primary entry is carried verbatim
    for row in expect_rows:
        assert row in staged
    for name, spec in pairs:
        assert f"## {name}" in staged
        for s in spec["sources"]:
            assert f"**Source:** {s}" in staged
        for s in spec["role_sentences"]:
            assert f"{s}." in staged


# --- propose_aliases (ADR-303, MIG-6) -------------------------------------


def _old_alias_file() -> str:
    """An old-format file with a multi-author entry whose source work has a
    well-known short form (the TC-MIG-6-01 scenario)."""
    return (
        "# Architecture Specialists — Tier 1 Reference\n\n"
        "## Activation Rules\n\n"
        "Tier 1 specialists are always active.\n\n"
        "---\n\n"
        "## Andrew Hunt & David Thomas — Pragmatic Programming\n\n"
        "**Source:** *The Pragmatic Programmer* (20th anniversary ed.), "
        "Addison-Wesley (2019)\n\n"
        "**Role:** Pragmatic principles applied during review.\n\n"
        "---\n\n"
        "## Martin Fowler — Refactoring\n\n"
        "**Source:** *Refactoring* (2nd ed.), Addison-Wesley (2018)\n\n"
        "**Role:** Code smells and refactoring.\n"
    )


class TestProposeAliases:
    def test_proposes_surname_and_work_title_candidates(self, tmp_path):
        # TC-MIG-6-01 — candidate aliases are derived and presented.
        path = tmp_path / "architecture-specialists.md"
        path.write_text(_old_alias_file(), encoding="utf-8")
        proposal = propose_aliases(str(path))
        ht = next(
            e for e in proposal.entries
            if e.canonical_name == "Andrew Hunt & David Thomas"
        )
        assert "Hunt & Thomas" in ht.candidate_aliases
        assert "The Pragmatic Programmer" in ht.candidate_aliases
        assert "Pragmatic Programmer" in ht.candidate_aliases

    def test_proposal_is_data_not_a_committed_write(self, tmp_path):
        # TC-MIG-6-02 — propose_aliases writes nothing; the proposal is a plain
        # immutable value the skill recomposes before confirming.
        path = tmp_path / "architecture-specialists.md"
        original = _old_alias_file()
        path.write_text(original, encoding="utf-8")
        proposal = propose_aliases(str(path))
        assert path.read_text(encoding="utf-8") == original  # no committed write
        assert dataclasses.is_dataclass(proposal)
        assert isinstance(proposal, AliasProposal)
        for entry in proposal.entries:
            assert isinstance(entry, EntryAliasCandidates)
            assert isinstance(entry.candidate_aliases, tuple)

    def test_single_author_surname_form(self, tmp_path):
        path = tmp_path / "x.md"
        path.write_text(_old_alias_file(), encoding="utf-8")
        proposal = propose_aliases(str(path))
        fowler = next(
            e for e in proposal.entries if e.canonical_name == "Martin Fowler"
        )
        assert "Fowler" in fowler.candidate_aliases
        assert "Refactoring" in fowler.candidate_aliases

    def test_non_expert_section_excluded(self, tmp_path):
        # A heading with no **Source line is not an expert entry.
        path = tmp_path / "x.md"
        path.write_text(_old_alias_file(), encoding="utf-8")
        proposal = propose_aliases(str(path))
        names = {e.canonical_name for e in proposal.entries}
        assert "Activation Rules" not in names

    def test_canonical_name_is_first_candidate(self, tmp_path):
        path = tmp_path / "x.md"
        path.write_text(_old_alias_file(), encoding="utf-8")
        proposal = propose_aliases(str(path))
        for entry in proposal.entries:
            assert entry.candidate_aliases[0] == entry.canonical_name

    def test_missing_path_raises_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            propose_aliases(str(tmp_path / "nope.md"))

    def test_propose_aliases_realistic_heterogeneous_file(self, tmp_path):
        # TDD-3 realistic-fixture variant (parsing domain): comma-separated
        # multi-author name, an em-dash-free heading, a **Sources:** (plural)
        # line, and a source line with two italic works.
        content = (
            "# Tier 1\n\n"
            "## Bass, Clements, Kazman — Quality Attributes\n\n"
            "**Sources:** *Software Architecture in Practice* (4th ed.), "
            "Addison-Wesley (2021); *Documenting Software Architectures*, "
            "Addison-Wesley (2010)\n\n"
            "**Role:** Quality attribute scenarios.\n\n"
            "---\n\n"
            "## Kent Beck\n\n"
            "**Source:** *Test-Driven Development: By Example*, "
            "Addison-Wesley (2002)\n\n"
            "**Role:** TDD discipline.\n"
        )
        path = tmp_path / "x.md"
        path.write_text(content, encoding="utf-8")
        proposal = propose_aliases(str(path))
        names = {e.canonical_name for e in proposal.entries}
        assert names == {"Bass, Clements, Kazman", "Kent Beck"}
        bass = next(
            e for e in proposal.entries
            if e.canonical_name == "Bass, Clements, Kazman"
        )
        # both works on the plural **Sources:** line are extracted
        assert "Software Architecture in Practice" in bass.candidate_aliases
        assert "Documenting Software Architectures" in bass.candidate_aliases
        beck = next(e for e in proposal.entries if e.canonical_name == "Kent Beck")
        assert "Beck" in beck.candidate_aliases

    def test_extracts_works_from_bullet_sources(self, tmp_path):
        # C-1 regression — the real roster format lists works as bullets under
        # a label-only **Sources:** line (e.g. the Brooks entry).
        content = (
            "# Tier 1\n\n"
            "## Frederick Brooks — Conceptual Integrity\n\n"
            "**Sources:**\n"
            "- *The Mythical Man-Month*, Addison-Wesley (1975)\n"
            "- *The Design of Design*, Addison-Wesley (2010)\n\n"
            "**Role:** Conceptual integrity review.\n"
        )
        path = tmp_path / "x.md"
        path.write_text(content, encoding="utf-8")
        proposal = propose_aliases(str(path))
        brooks = next(
            e for e in proposal.entries
            if e.canonical_name == "Frederick Brooks"
        )
        assert "The Mythical Man-Month" in brooks.candidate_aliases
        assert "The Design of Design" in brooks.candidate_aliases
        assert "Mythical Man-Month" in brooks.candidate_aliases  # article stripped

    def test_collects_multiple_source_lines(self, tmp_path):
        # C-2 regression — an entry with two separate **Source: lines. The
        # second line re-opens the source block whether or not a blank line
        # closed it first, so both consecutive and blank-separated layouts
        # collect every work.
        content = (
            "# Tier 1\n\n"
            "## Some Expert — Topic\n\n"
            "**Source:** *Work One*, Publisher (2001)\n"
            "**Source:** *Work Two*, Publisher (2002)\n\n"
            "**Role:** A role.\n"
        )
        path = tmp_path / "x.md"
        path.write_text(content, encoding="utf-8")
        proposal = propose_aliases(str(path))
        entry = proposal.entries[0]
        assert "Work One" in entry.candidate_aliases
        assert "Work Two" in entry.candidate_aliases


# --- run_reconciliation_audit (ADR-304, MIG-7) ----------------------------


def _index_file(rows: tuple[str, ...]) -> str:
    """A hand-maintained index file referencing the given roster paths."""
    body = "\n".join(f"| `{r}` | Some Expert | signal | 400 |" for r in rows)
    return (
        "# Domain Specialists — Tier 2a Reference Index\n\n"
        "| File | Experts | Activation Signal | ~Tokens |\n"
        "|------|---------|-------------------|---------|\n"
        f"{body}\n"
    )


class TestReconciliationAudit:
    def test_disk_file_absent_from_index(self, tmp_path):
        # TC-MIG-7-01 — a file on disk with no index row is surfaced.
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        (roster_root / "industry").mkdir()
        (roster_root / "domain" / "tdd.md").write_text("x", encoding="utf-8")
        (roster_root / "industry" / "credit-risk.md").write_text(
            "x", encoding="utf-8"
        )
        index = roster_root / "domain-specialists.md"
        index.write_text(_index_file(("domain/tdd.md",)), encoding="utf-8")
        records = run_reconciliation_audit(str(roster_root), (str(index),))
        absent = [r for r in records if r.path == "industry/credit-risk.md"]
        assert len(absent) == 1
        assert isinstance(absent[0], DiscrepancyRecord)
        assert absent[0].direction == "disk_absent_from_index"

    def test_index_row_missing_on_disk(self, tmp_path):
        # TC-MIG-7-02 — an index row whose file is missing is surfaced.
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        (roster_root / "domain" / "tdd.md").write_text("x", encoding="utf-8")
        index = roster_root / "domain-specialists.md"
        index.write_text(
            _index_file(("domain/tdd.md", "domain/modelling.md")),
            encoding="utf-8",
        )
        records = run_reconciliation_audit(str(roster_root), (str(index),))
        missing = [r for r in records if r.path == "domain/modelling.md"]
        assert len(missing) == 1
        assert missing[0].direction == "index_missing_on_disk"
        assert missing[0].index_file.endswith("domain-specialists.md")

    def test_no_discrepancies_when_aligned(self, tmp_path):
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        (roster_root / "domain" / "tdd.md").write_text("x", encoding="utf-8")
        index = roster_root / "domain-specialists.md"
        index.write_text(_index_file(("domain/tdd.md",)), encoding="utf-8")
        records = run_reconciliation_audit(str(roster_root), (str(index),))
        assert records == ()

    def test_index_file_is_empty_for_disk_absent(self, tmp_path):
        # The audit does not decide which index a disk-absent file belongs to —
        # that resolution is skill-side (ADR-304).
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        (roster_root / "domain" / "tdd.md").write_text("x", encoding="utf-8")
        index = roster_root / "domain-specialists.md"
        index.write_text(_index_file(()), encoding="utf-8")
        records = run_reconciliation_audit(str(roster_root), (str(index),))
        absent = [r for r in records if r.direction == "disk_absent_from_index"]
        assert absent and all(r.index_file == "" for r in absent)

    def test_file_indexed_in_a_later_index_is_not_reported_missing(self, tmp_path):
        # I-2 — a file indexed in any of the index_paths is reconciled; the
        # `indexed` set accumulates across every index before the disk check.
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        (roster_root / "stack").mkdir()
        (roster_root / "domain" / "tdd.md").write_text("x", encoding="utf-8")
        (roster_root / "stack" / "python.md").write_text("x", encoding="utf-8")
        domain_index = roster_root / "domain-specialists.md"
        domain_index.write_text(_index_file(("domain/tdd.md",)), encoding="utf-8")
        stack_index = roster_root / "stack-specialists.md"
        stack_index.write_text(_index_file(("stack/python.md",)), encoding="utf-8")
        records = run_reconciliation_audit(
            str(roster_root), (str(domain_index), str(stack_index))
        )
        assert records == ()

    def test_missing_index_path_raises_file_not_found(self, tmp_path):
        # I-3 — a non-existent index path is a caller error, surfaced loudly.
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            run_reconciliation_audit(
                str(roster_root), (str(roster_root / "no-such-index.md"),)
            )


# === P33-C04c — staging activation, restore, CLI ==========================


def _migrate_one(tmp_path):
    """Lay out an old roster, migrate its single file into staging, and return
    (roster_root, staging_dir, file_id). The staged file is `validated`."""
    roster_root, file_path, staging_dir = _make_old_tree(tmp_path)
    result = migrate_file(file_path, _primary_bundle(), staging_dir, roster_root)
    assert result.violations == ()
    return roster_root, staging_dir, "domain/refactoring.md"


def _old_second_file() -> str:
    """A second synthetic old-format domain file — a non-colliding entry, so a
    two-file roster passes `validate_roster`'s SCH-1 uniqueness check."""
    return (
        "# Domain Specialists — TDD\n\n"
        "## Kent Beck\n\n"
        "**Source:** *Test-Driven Development by Example*, Addison-Wesley (2002)\n\n"
        f"{_EXPERT_TABLE}\n\n{_WORK_TABLE}\n\n"
        "**Role:** Grounds TDD discipline — red, green, refactor.\n"
    )


def _second_bundle() -> FileMigrationFields:
    entry = EntryMigrationFields(
        display_heading="Kent Beck",
        canonical_name="Kent Beck",
        preferred_citation="Beck",
        citation_aliases=("Beck", "Kent Beck"),
        classification="Canonical",
        activation_signals=("tdd", "test-first"),
        role_old_text="**Role:** Grounds TDD discipline — red, green, refactor.",
        role_prose="Grounds TDD discipline — red, green, refactor.",
        score_tables_ref=None,
    )
    return FileMigrationFields(
        tier="2a", activation_signal="tdd", entries=(entry,)
    )


def _migrate_two(tmp_path):
    """Migrate two non-colliding files into staging; return (roster_root,
    staging_dir, [file_ids]). Both staged files are `validated`."""
    roster_root = tmp_path / "roster"
    (roster_root / "domain").mkdir(parents=True)
    staging_dir = tmp_path / "staging"
    first = roster_root / "domain" / "refactoring.md"
    first.write_text(_old_primary_file(), encoding="utf-8")
    migrate_file(str(first), _primary_bundle(), str(staging_dir), str(roster_root))
    second = roster_root / "domain" / "tdd.md"
    second.write_text(_old_second_file(), encoding="utf-8")
    migrate_file(str(second), _second_bundle(), str(staging_dir), str(roster_root))
    return str(roster_root), str(staging_dir), [
        "domain/refactoring.md",
        "domain/tdd.md",
    ]


# --- TC-MIG-3-01 — outside-in acceptance test (TDD-1, written first) -------


class TestActivateAcceptance:
    def test_cli_activate_migrates_live_roster_end_to_end(self, tmp_path):
        # The user-facing surface: migrate every file into staging, then run
        # the CLI `activate` subcommand. The live roster file must transition
        # to the new `---` frontmatter format and the command must exit 0.
        roster_root, staging_dir, file_id = _migrate_one(tmp_path)
        live = Path(roster_root) / file_id
        assert not live.read_text(encoding="utf-8").startswith("---\n")

        rc = roster_migrate_cli(["activate", roster_root, staging_dir])

        assert rc == 0
        assert live.read_text(encoding="utf-8").startswith("---\n")
        assert "```roster-entry" in live.read_text(encoding="utf-8")


# --- TC-MIG-3-01/02 — activate gate + batch swap --------------------------


class TestActivate:
    def test_activate_returns_activated_on_clean_gate(self, tmp_path):
        roster_root, staging_dir, _ = _migrate_one(tmp_path)
        result = activate(staging_dir, roster_root)
        assert isinstance(result, ActivateResult)
        assert result.status == "activated"
        assert result.violations == ()

    def test_gate_blocks_on_unvalidated_file(self, tmp_path):
        # A `migrated` (not `validated`) row blocks the gate; the live roster
        # is untouched (TC-MIG-3-02).
        roster_root, staging_dir, file_id = _migrate_one(tmp_path)
        live_before = (Path(roster_root) / file_id).read_text(encoding="utf-8")
        _set_status(staging_dir, file_id, "migrated")
        result = activate(staging_dir, roster_root)
        assert result.status == "refused"
        assert any(v.code == "MIG-3" for v in result.violations)
        assert (Path(roster_root) / file_id).read_text(encoding="utf-8") == live_before

    def test_gate_blocks_on_whole_roster_violation(self, tmp_path):
        # Two staged files share a canonical name — each passes per-file
        # `validate_file` but `validate_roster` flags the cross-file SCH-1
        # collision; the activation gate refuses on it (TC-MIG-3-02).
        roster_root = tmp_path / "roster"
        (roster_root / "domain").mkdir(parents=True)
        staging_dir = tmp_path / "staging"
        for name in ("refactoring.md", "patterns.md"):
            fpath = roster_root / "domain" / name
            fpath.write_text(_old_primary_file(), encoding="utf-8")
            migrate_file(str(fpath), _primary_bundle(), str(staging_dir), str(roster_root))
        result = activate(str(staging_dir), str(roster_root))
        assert result.status == "refused"
        # Every scaffolding `Violation` blocks (closed two-kind enum, ADR-304) —
        # a non-empty violation tuple is itself the refusal.
        assert result.violations

    def test_missing_checklist_raises_file_not_found(self, tmp_path):
        staging = tmp_path / "empty-staging"
        staging.mkdir()
        with pytest.raises(FileNotFoundError):
            activate(str(staging), str(tmp_path))

    def test_empty_checklist_is_refused(self, tmp_path):
        staging = tmp_path / "staging"
        init_checklist(str(staging), ())
        result = activate(str(staging), str(tmp_path))
        assert result.status == "refused"
        assert any(v.code == "MIG-3" for v in result.violations)

    def test_backup_is_populated_before_the_swap(self, tmp_path):
        roster_root, staging_dir, file_id = _migrate_one(tmp_path)
        old_live = (Path(roster_root) / file_id).read_text(encoding="utf-8")
        activate(staging_dir, roster_root)
        backup = Path(staging_dir) / "backup" / file_id
        assert backup.is_file()
        assert backup.read_text(encoding="utf-8") == old_live

    def test_activate_refuses_on_topology_divergence(self, tmp_path):
        # Realistic-fixture variant (TDD-3 — parsing/migration domain): the
        # staged set diverges from the checklist. An extra staged roster file
        # that no checklist row names is an STR-6 topology refusal.
        roster_root, staging_dir, _ = _migrate_one(tmp_path)
        stray = Path(staging_dir) / "domain" / "stray.md"
        stray.write_text("# rogue staged file\n", encoding="utf-8")
        result = activate(staging_dir, roster_root)
        assert result.status == "refused"
        assert any(
            v.code == "STR-6" and v.file_path == "domain/stray.md"
            for v in result.violations
        )

    def test_activate_ignores_a_preexisting_backup_subtree(self, tmp_path):
        # I-2 regression: a `backup/` subtree inside the staging area (left by
        # a prior activate) is a non-roster staging artefact — neither the
        # STR-6 topology check nor gate-3 `validate_roster` may enumerate it.
        roster_root, staging_dir, _ = _migrate_one(tmp_path)
        rogue = Path(staging_dir) / "backup" / "domain" / "old.md"
        rogue.parent.mkdir(parents=True)
        rogue.write_text(
            "# stale backup file, not a roster file\n", encoding="utf-8"
        )
        result = activate(staging_dir, roster_root)
        assert result.status == "activated"

    def test_activate_swaps_every_file_in_a_multi_file_batch(self, tmp_path):
        # The batch loop with N > 1: every checklist file is backed up and
        # swapped, not just the first.
        roster_root, staging_dir, file_ids = _migrate_two(tmp_path)
        result = activate(staging_dir, roster_root)
        assert result.status == "activated"
        for file_id in file_ids:
            live = Path(roster_root) / file_id
            assert live.read_text(encoding="utf-8").startswith("---\n")
            assert (Path(staging_dir) / "backup" / file_id).is_file()

    def test_batch_swap_failure_raises_and_names_restore(self, tmp_path, monkeypatch):
        # A mid-batch os.replace failure leaves the live roster half-migrated;
        # activate must raise loudly and name `restore` so recovery from the
        # backup is never silently lost (ADR-302 — reversibility is designed).
        import _roster_migrate

        roster_root, staging_dir, _ = _migrate_two(tmp_path)
        real_replace = _roster_migrate.os.replace
        calls: list[str] = []

        def flaky_replace(src, dst):
            calls.append(str(dst))
            if len(calls) == 2:
                raise OSError("simulated cross-device swap failure")
            return real_replace(src, dst)

        monkeypatch.setattr(_roster_migrate.os, "replace", flaky_replace)
        with pytest.raises(RuntimeError, match="restore"):
            activate(staging_dir, roster_root)
        # the live roster is exactly half-migrated — the first file was
        # swapped, the second was not; this is the state `restore` recovers.
        first = Path(roster_root) / "domain" / "refactoring.md"
        second = Path(roster_root) / "domain" / "tdd.md"
        assert first.read_text(encoding="utf-8").startswith("---\n")
        assert not second.read_text(encoding="utf-8").startswith("---\n")
        # the backup survives the failure — recovery is possible
        assert (Path(staging_dir) / "backup" / "domain" / "refactoring.md").is_file()


# --- TC-MIG-3-03 — backup + restore ---------------------------------------


class TestRestore:
    def test_restore_rolls_a_completed_activation_back(self, tmp_path):
        roster_root, staging_dir, file_id = _migrate_one(tmp_path)
        old_live = (Path(roster_root) / file_id).read_text(encoding="utf-8")
        activate(staging_dir, roster_root)
        assert (Path(roster_root) / file_id).read_text(encoding="utf-8") != old_live
        result = restore(staging_dir, roster_root)
        assert isinstance(result, RestoreResult)
        assert result.status == "restored"
        assert result.failure_reason is None
        assert (Path(roster_root) / file_id).read_text(encoding="utf-8") == old_live

    def test_restore_rolls_back_every_file_in_a_multi_file_batch(self, tmp_path):
        roster_root, staging_dir, file_ids = _migrate_two(tmp_path)
        old_live = {
            fid: (Path(roster_root) / fid).read_text(encoding="utf-8")
            for fid in file_ids
        }
        activate(staging_dir, roster_root)
        result = restore(staging_dir, roster_root)
        assert result.status == "restored"
        assert len(result.restored_files) == 2
        for fid in file_ids:
            assert (Path(roster_root) / fid).read_text(encoding="utf-8") == old_live[fid]

    def test_restore_without_backup_fails(self, tmp_path):
        roster_root, staging_dir, _ = _migrate_one(tmp_path)
        result = restore(staging_dir, roster_root)
        assert result.status == "failed"
        assert result.restored_files == ()
        assert result.failure_reason is not None

    def test_partial_restore_reports_the_half_restored_state(self, tmp_path):
        # Realistic-fixture variant (TDD-3): a restore that fails part way
        # through must return the files it *did* restore, not a bare failure.
        roster_root = tmp_path / "roster"
        roster_root.mkdir()
        staging_dir = tmp_path / "staging"
        backup = staging_dir / "backup"
        for rel in ("aaa/x.md", "zzz/y.md"):
            src = backup / rel
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_text("backup content\n", encoding="utf-8")
        # A *file* sits where `zzz/y.md`'s parent directory must be created —
        # `live.parent.mkdir` raises FileExistsError on the second copy, so the
        # restore fails after the first (`aaa/x.md`) has already succeeded.
        (roster_root / "zzz").write_text("not a directory\n", encoding="utf-8")
        result = restore(str(staging_dir), str(roster_root))
        assert result.status == "failed"
        assert len(result.restored_files) == 1
        assert "zzz/y.md" in result.failure_reason


# --- roster_migrate_cli ---------------------------------------------------


class TestRosterMigrateCli:
    def test_dry_run_reports_checklist_and_audit(self, tmp_path, capsys):
        roster_root, _, _ = _make_old_tree(tmp_path)
        staging = tmp_path / "dry-staging"
        rc = roster_migrate_cli(["dry-run", roster_root, "--staging", str(staging)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "dry-run" in out
        assert "pending" in out
        assert "Reconciliation audit" in out
        assert read_checklist(str(staging))  # checklist was seeded

    def test_activate_subcommand_refused_exits_1(self, tmp_path, capsys):
        roster_root, staging_dir, file_id = _migrate_one(tmp_path)
        _set_status(staging_dir, file_id, "migrated")
        rc = roster_migrate_cli(["activate", roster_root, staging_dir])
        assert rc == 1
        assert "refused" in capsys.readouterr().err

    def test_activate_subcommand_missing_checklist_exits_2(self, tmp_path, capsys):
        roster_root, _, _ = _make_old_tree(tmp_path)
        empty = tmp_path / "no-checklist"
        empty.mkdir()
        rc = roster_migrate_cli(["activate", roster_root, str(empty)])
        assert rc == 2
        assert "[error]" in capsys.readouterr().err

    def test_restore_subcommand_rolls_back(self, tmp_path):
        roster_root, staging_dir, file_id = _migrate_one(tmp_path)
        old_live = (Path(roster_root) / file_id).read_text(encoding="utf-8")
        roster_migrate_cli(["activate", roster_root, staging_dir])
        rc = roster_migrate_cli(["restore", roster_root, staging_dir])
        assert rc == 0
        assert (Path(roster_root) / file_id).read_text(encoding="utf-8") == old_live

    def test_restore_subcommand_without_backup_exits_1(self, tmp_path, capsys):
        roster_root, staging_dir, _ = _migrate_one(tmp_path)
        rc = roster_migrate_cli(["restore", roster_root, staging_dir])
        assert rc == 1
        assert "failed" in capsys.readouterr().err
