"""P34-C02 — roster-tooling integration & product-startup verification.

This is the roster-tooling **startup-verification** suite (impl-guide Phase 34,
architecture-overview §2). It builds no new product code: it exercises the
already-built P30–P34 seams end-to-end and confirms the wiring P32-C02 and
P33-C02 declared is real at the integration level — not merely unit-tested.

Five seams are verified:

1. ``validate_roster`` invokes ``detect_collisions`` (VAL-3, P32-C02).
2. ``validate_roster`` invokes ``_check_index_divergence`` (VAL-4, P33-C02).
3. the validator CLI (``validate_cli``) runs end-to-end on a real roster file.
4. the expert-addition CLI (``add_expert_cli``) runs end-to-end (TC-VAL-9).
5. ``roster_migrate_cli dry-run`` runs against the **live** ``references/``
   roster — the realistic-fixture variant (TDD-3): a 50-plus-file directory
   that co-locates non-roster reference docs with the roster tier files, a
   data shape no synthetic 2–3-file fixture reproduces (TC-MIG-1-02 +
   TC-MIG-7-01).

Tests use real files and real subprocesses — no internal mocks (TDD-2 mock
budget 0 of 1 used).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from _format_scaffold import Violation, ViolationKind
from _roster_index import regenerate_all
from _roster_migrate import roster_migrate_cli
from _roster_schema import CollisionAdvisory
from _roster_validator import validate_roster

_SCRIPTS_DIR = Path(__file__).resolve().parent
#: The live GVM expert roster — scripts/ and references/ are siblings.
_LIVE_REFERENCES = _SCRIPTS_DIR.parent / "references"

# --- New-format roster fixtures (mirror the P31/P35 validator fixtures) ----

_F = "`" * 3

# The score-table header rows below are hardcoded to match
# `_roster_schema.EXPERT_SCORE_COLUMNS` (6 headers) and `WORK_SCORE_COLUMNS`
# (5 headers). If either constant is renamed, update these fixtures in step —
# the validator checks header text (SCH-6), so a silent divergence would let
# a malformed fixture pass.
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


def _roster_file_text(
    *,
    canonical: str,
    preferred: str,
    aliases: tuple[str, ...],
    file_id: str,
    tier: str = "2a",
    classification: str = "Canonical",
    signals: tuple[str, ...] = ("refactoring",),
    role: str = "Grounds reviews of its domain.",
) -> str:
    """Render one schema-valid new-format roster file (a single primary entry).

    The shape mirrors the fixtures the P31-C01 / P35-C01 validator suites
    proved valid: ``---`` frontmatter, an ``##`` entry heading, an inline
    ``roster-entry`` block, the two score tables, then ``### Role``.
    """
    alias_list = "[" + ", ".join(f'"{a}"' for a in aliases) + "]"
    sig_list = "[" + ", ".join(f'"{s}"' for s in signals) + "]"
    return f"""---
tier: "{tier}"
file-id: "{file_id}"
activation-signal: "{signals[0]}"
---

# {canonical} — Specialist

## {canonical}

{_F}roster-entry
canonical-name: "{canonical}"
preferred-citation: "{preferred}"
citation-aliases: {alias_list}
tier: "{tier}"
classification: "{classification}"
activation-signals: {sig_list}
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

{role}
"""


def _write_roster_file(roster_root: Path, rel_path: str, text: str) -> Path:
    """Write ``text`` to ``roster_root / rel_path``, creating parent dirs."""
    target = roster_root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


# --- Seam 1: validate_roster → detect_collisions (VAL-3, P32-C02) ----------


def test_validate_roster_invokes_collision_seam(tmp_path) -> None:
    """``validate_roster`` runs ``detect_collisions``: two primary entries that
    share a citation-alias produce a VAL-3 ``CollisionAdvisory`` in the
    non-blocking advisory channel — element 1 of the two-tuple (ADR-304,
    TC-VAL-3-01)."""
    _write_roster_file(
        tmp_path,
        "domain/refactoring.md",
        _roster_file_text(
            canonical="Martin Fowler",
            preferred="Fowler",
            aliases=("Fowler", "shared-alias"),
            file_id="domain/refactoring.md",
        ),
    )
    _write_roster_file(
        tmp_path,
        "domain/testing.md",
        _roster_file_text(
            canonical="Kent Beck",
            preferred="Beck",
            aliases=("Beck", "shared-alias"),
            file_id="domain/testing.md",
        ),
    )

    violations, advisories = validate_roster(str(tmp_path))

    collisions = [a for a in advisories if a.code == "VAL-3"]
    assert collisions, (
        "validate_roster did not invoke detect_collisions — no VAL-3 "
        f"CollisionAdvisory in advisory channel {[a.code for a in advisories]}"
    )
    # A VAL-3 alias collision is non-blocking by construction: it surfaces as a
    # CollisionAdvisory in element 1, never as a Violation in element 0.
    assert all(isinstance(a, CollisionAdvisory) for a in collisions)
    assert [v for v in violations if v.code == "VAL-3"] == []


def test_validate_roster_no_false_collision(tmp_path) -> None:
    """Disjoint alias sets produce no collision report (TC-VAL-3-02) — the
    seam runs but stays silent when there is nothing to flag."""
    _write_roster_file(
        tmp_path,
        "domain/refactoring.md",
        _roster_file_text(
            canonical="Martin Fowler",
            preferred="Fowler",
            aliases=("Fowler", "Martin Fowler"),
            file_id="domain/refactoring.md",
        ),
    )
    _write_roster_file(
        tmp_path,
        "domain/testing.md",
        _roster_file_text(
            canonical="Kent Beck",
            preferred="Beck",
            aliases=("Beck", "Kent Beck"),
            file_id="domain/testing.md",
        ),
    )

    violations, advisories = validate_roster(str(tmp_path))

    assert not [a for a in advisories if a.code == "VAL-3"], (
        f"unexpected VAL-3 collision on a disjoint roster: {advisories}"
    )


# --- Seam 2: validate_roster → _check_index_divergence (VAL-4, P33-C02) ----


def test_validate_roster_invokes_index_divergence_seam(tmp_path) -> None:
    """``validate_roster`` runs ``_check_index_divergence``: a correct index is
    generated, then a roster file is added so the on-disk index is stale —
    ``validate_roster`` emits a VAL-4 ``schema_violation``."""
    _write_roster_file(
        tmp_path,
        "domain/refactoring.md",
        _roster_file_text(
            canonical="Martin Fowler",
            preferred="Fowler",
            aliases=("Fowler",),
            file_id="domain/refactoring.md",
        ),
    )
    # Generate the indexes so the on-disk domain index is correct *now*.
    regenerate_all(str(tmp_path))

    # Add a second roster file — the on-disk domain index is now stale.
    _write_roster_file(
        tmp_path,
        "domain/testing.md",
        _roster_file_text(
            canonical="Kent Beck",
            preferred="Beck",
            aliases=("Beck",),
            file_id="domain/testing.md",
        ),
    )

    violations, advisories = validate_roster(str(tmp_path))

    val4 = [
        v
        for v in violations
        if v.code == "VAL-4" and v.kind is ViolationKind.SCHEMA_VIOLATION
    ]
    assert val4, (
        "validate_roster did not invoke _check_index_divergence — no VAL-4 "
        f"schema_violation for the stale index in {[v.code for v in violations]}"
    )
    # element 0 of the two-tuple is the blocking channel — a VAL-4 divergence
    # is a blocking scaffolding Violation (ADR-304).
    assert all(isinstance(v, Violation) for v in val4)


# --- Seam 3: the validator CLI end-to-end (subprocess) ---------------------


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a roster CLI as a real subprocess from the scripts/ directory."""
    return subprocess.run(
        [sys.executable, *argv],
        cwd=_SCRIPTS_DIR,
        capture_output=True,
        text=True,
        check=False,
    )


def test_validator_cli_end_to_end_clean(tmp_path) -> None:
    """``python _roster_validator.py <clean-file>`` exits 0 with an ``OK:``
    line — the validator CLI runs end-to-end on a real roster file."""
    target = _write_roster_file(
        tmp_path,
        "domain/refactoring.md",
        _roster_file_text(
            canonical="Martin Fowler",
            preferred="Fowler",
            aliases=("Fowler",),
            file_id="domain/refactoring.md",
        ),
    )

    result = _run(["_roster_validator.py", str(target)])

    assert result.returncode == 0, (
        f"validator CLI exit {result.returncode}; stderr={result.stderr}"
    )
    assert "OK:" in result.stdout, result.stdout


def test_validator_cli_end_to_end_with_violation(tmp_path) -> None:
    """A roster file missing its ``---`` frontmatter block is a blocking
    ``schema_violation`` — the validator CLI exits 1 and prints the finding."""
    target = _write_roster_file(
        tmp_path,
        "domain/refactoring.md",
        "# No frontmatter — STR-1 blocking violation\n\nbody\n",
    )

    result = _run(["_roster_validator.py", str(target)])

    assert result.returncode == 1, (
        f"validator CLI should exit 1 on a blocking violation; "
        f"got {result.returncode}, stdout={result.stdout}"
    )
    assert "schema_violation" in result.stdout, result.stdout


# --- Seam 4: the expert-addition CLI end-to-end (TC-VAL-9) -----------------


def _write_fields_bundle(path: Path, canonical: str) -> Path:
    """Write a JSON ExpertFields bundle (a primary entry) for add_expert_cli."""
    surname = canonical.split()[-1]
    bundle = {
        "canonical_name": canonical,
        # preferred_citation is the surname; it MUST appear in citation_aliases
        # (schema §4.2), so the alias list below includes `surname`.
        "preferred_citation": surname,
        "citation_aliases": [surname, canonical],
        "tier": "2a",
        "classification": "Established",
        "activation_signals": ["use cases"],
        "role_prose": f"{canonical} grounds reviews of the use-cases domain.",
        "expert_score_row": [4, 4, 4, 4, 4],
        "work_score_row": [4, 4, 4, 4],
    }
    path.write_text(json.dumps(bundle), encoding="utf-8")
    return path


def test_add_expert_cli_end_to_end(tmp_path) -> None:
    """``python _roster_add.py <bundle> <tier-file> <root>`` adds an expert to
    a real roster file and regenerates the affected index (TC-VAL-9-01/03)."""
    tier_file = _write_roster_file(
        tmp_path,
        "domain/use-cases.md",
        _roster_file_text(
            canonical="Ivar Jacobson",
            preferred="Jacobson",
            aliases=("Jacobson",),
            file_id="domain/use-cases.md",
            signals=("use cases",),
        ),
    )
    bundle = _write_fields_bundle(tmp_path / "fields.json", "Alistair Cockburn")

    result = _run(["_roster_add.py", str(bundle), str(tier_file), str(tmp_path)])

    assert result.returncode == 0, (
        f"add_expert CLI exit {result.returncode}; stderr={result.stderr}"
    )
    assert "added:" in result.stdout, result.stdout
    assert 'canonical-name: "Alistair Cockburn"' in tier_file.read_text(
        encoding="utf-8"
    ), "the new entry was not written to the tier file"
    index_text = (tmp_path / "domain-specialists.md").read_text(encoding="utf-8")
    assert "Alistair Cockburn" in index_text, (
        "the affected index was not regenerated (TC-VAL-9-03)"
    )


def test_add_expert_cli_rejects_duplicate(tmp_path) -> None:
    """Re-adding the same canonical name is rejected — exit 1, ``rejected:``
    line, no duplicate entry (TC-VAL-9-02)."""
    tier_file = _write_roster_file(
        tmp_path,
        "domain/use-cases.md",
        _roster_file_text(
            canonical="Ivar Jacobson",
            preferred="Jacobson",
            aliases=("Jacobson",),
            file_id="domain/use-cases.md",
            signals=("use cases",),
        ),
    )
    bundle = _write_fields_bundle(tmp_path / "fields.json", "Ivar Jacobson")

    result = _run(["_roster_add.py", str(bundle), str(tier_file), str(tmp_path)])

    assert result.returncode == 1, (
        f"duplicate add should exit 1; got {result.returncode}, stdout={result.stdout}"
    )
    assert "rejected:" in result.stdout, result.stdout
    occurrences = tier_file.read_text(encoding="utf-8").count(
        'canonical-name: "Ivar Jacobson"'
    )
    assert occurrences == 1, (
        f"a duplicate entry was created — {occurrences} occurrences"
    )


# --- Seam 5: migration dry-run against the LIVE roster (TDD-3 realistic) ---


def test_migration_dry_run_against_live_references_roster(tmp_path, capsys) -> None:
    """Headline / realistic-fixture variant (TDD-3): ``roster_migrate_cli
    dry-run`` over the real ``references/`` directory produces a seeded
    checklist and a reconciliation-audit result, exit 0 (TC-MIG-1-02 +
    TC-MIG-7-01).

    The live ``references/`` directory is the realistic fixture — 50-plus
    markdown files co-locating non-roster reference docs with the roster tier
    files, a shape no synthetic fixture reproduces.
    """
    assert _LIVE_REFERENCES.is_dir(), (
        f"live roster directory not found: {_LIVE_REFERENCES}"
    )
    staging = tmp_path / "dryrun-staging"

    exit_code = roster_migrate_cli(
        ["dry-run", str(_LIVE_REFERENCES), "--staging", str(staging)]
    )

    # readouterr() clears the buffer — take both streams in one call so an
    # error printed to stderr is visible in the assertion messages below.
    captured = capsys.readouterr()
    out, err = captured.out, captured.err

    assert exit_code == 0, (
        f"dry-run against the live roster exited {exit_code}; "
        f"stdout={out!r} stderr={err!r}"
    )

    seeded = re.search(r"checklist seeded with (\d+) roster file", out)
    assert seeded, f"no seeded-checklist summary line; stdout={out!r} stderr={err!r}"
    # Pin the intent: the live roster genuinely has files — a zero-file dry-run
    # would be a silent no-op that still exits 0.
    assert int(seeded.group(1)) > 0, "the dry-run seeded an empty checklist"
    assert "  pending  " in out, "no per-file pending line in the checklist"
    assert "Reconciliation audit:" in out, "no reconciliation-audit result line"

    # The checklist file was actually written into staging (TC-MIG-1-02 —
    # per-file status is recorded, not merely printed).
    checklist = staging / "roster-migration-checklist.md"
    assert checklist.is_file(), "the dry-run did not write the checklist file"
    assert "pending" in checklist.read_text(encoding="utf-8")
