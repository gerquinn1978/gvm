"""Mechanical expert-addition tool for the GVM expert roster (VAL-9).

``add_expert`` adds one new expert to a roster tier file (migration ADR-305).
It is the tool the ``/gvm-experts`` skill (P34-C01) and the ``roster-assembly``
process call instead of guiding hand-authoring — so a roster write is
schema-valid by construction and the index is regenerated with no manual edit.

The four steps (ADR-305):

1. **Duplicate check first.** A whole-roster, ``validate_roster``-grade
   canonical-name scan (``_roster_validator.find_primary_entry``). If the name
   already backs a primary entry, the add is **rejected** — naming the existing
   entry's file — and **nothing is written**.
2. **Construct + route through the serialiser (ADR-302).** ``add_expert``
   parses the tier file into a ``RosterFile``, builds the new ``ExpertEntry``
   from the field bundle, appends it to the model, and
   ``_roster_serialiser.serialise`` renders the **whole file** — one canonical
   rendering path, no ad-hoc per-entry string building (Hunt & Thomas: DRY).
   An unparseable tier file cannot be re-serialised and is rejected untouched;
   ``serialise`` raising ``SerialiseError`` (a non-round-trippable model
   value) is likewise a clean ``rejected`` outcome, the file untouched —
   nothing is written before ``serialise`` succeeds.
3. **Write + validate.** The serialised file is written, then
   ``validate_file`` runs on the result; any violation **aborts** the write —
   the tier file is restored byte-for-byte (McConnell: never a half-written
   state).
4. **Regenerate the affected index** via ``_roster_index.generate_index`` so
   the added expert appears in the relevant index (STR-5).

``add_expert`` **returns** a refusal (a duplicate, a failed validation) rather
than raising — those are expected outcomes. A missing tier file and a malformed
``ExpertFields`` bundle are programmer errors and raise. Python 3 standard
library only (cross-cutting ADR-001).

``add_expert_cli`` (P34-C01) is the CLI surface the ``/gvm-experts`` skill
invokes via Bash (migration §6, integration D-2): it reads a JSON field bundle,
builds an ``ExpertFields``, and calls ``add_expert``. The skill cannot call a
Python function directly, so the CLI is the seam — it mirrors the in-module CLI
convention of ``validate_cli`` / ``roster_migrate_cli`` / ``val8_scan_cli``.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from _format_scaffold import Violation, ViolationKind
from _roster_index import generate_index, index_targets
from _roster_parser import parse
from _roster_schema import (
    EXPERT_SCORE_COLUMNS,
    WORK_SCORE_COLUMNS,
    ExpertEntry,
    ScoreTable,
)
from _roster_serialiser import SerialiseError, serialise
from _roster_validator import find_primary_entry, validate_file


@dataclass(frozen=True)
class ExpertFields:
    """The new-expert input bundle ``add_expert`` consumes (migration §5).

    Assembled by a different chunk (P34-C01, the ``/gvm-experts`` skill) than
    the one that consumes it (P33-C03) — the contract is single-sourced in the
    migration-and-tooling spec §5. Exactly one of (``expert_score_row`` +
    ``work_score_row``) or ``score_tables_ref`` is non-``None``: a **primary**
    entry carries the two inline score rows, a **secondary** multi-file entry
    carries the cross-reference instead.
    """

    canonical_name: str
    preferred_citation: str
    citation_aliases: tuple[str, ...]
    tier: Literal["1", "2a", "2b", "3"]
    classification: str
    activation_signals: tuple[str, ...]
    role_prose: str
    expert_score_row: tuple[int, int, int, int, int] | None
    work_score_row: tuple[int, int, int, int] | None
    score_tables_ref: str | None


@dataclass(frozen=True)
class AddExpertResult:
    """The outcome of an ``add_expert`` call (migration §5).

    ``status`` is ``"added"`` on success, ``"rejected"`` when the duplicate
    check refuses the add or a post-write validation aborts it.
    ``existing_file`` names the file holding the duplicate primary entry — set
    only on a duplicate rejection. ``violations`` carries the scaffolding
    ``Violation``s: the single VAL-9 duplicate violation on a duplicate
    rejection, the ``validate_file`` output on a validation abort, empty on
    success.
    """

    status: Literal["added", "rejected"]
    existing_file: str | None
    violations: tuple[Violation, ...]


# --- Entry construction (ADR-305 step 2) ----------------------------------
#
# `_entry_from_fields` builds the typed `ExpertEntry` model from an
# `ExpertFields` bundle; `add_expert` appends it to the parsed `RosterFile`
# and `_roster_serialiser.serialise` renders the whole file (ADR-302 — one
# canonical rendering path, no ad-hoc per-entry string building). The
# `roster-entry` block field order and the score-table column sets are the
# serialiser's / `_roster_schema`'s concern; this function only assembles the
# model values (Brooks — one schema source, no drift).


def _entry_from_fields(fields: ExpertFields) -> ExpertEntry:
    """Build the typed :class:`ExpertEntry` model for a new expert (ADR-302).

    The display heading is the bare ``canonical_name`` — ``ExpertFields``
    carries no separate heading text, the validator does not constrain heading
    text, and the index row derives from ``canonical-name`` not the heading.

    A **primary** entry (no ``score_tables_ref``) carries the two inline score
    tables, each a header + a single data row: the numeric score values
    followed by the ``classification`` cell (the ``Classification`` column is
    the last of every canonical set, schema §4.3). A **secondary** entry
    carries ``score-tables-ref`` in its block and no inline tables.
    ``add_expert`` runs ``_check_bundle`` before this, so for a primary entry
    both score rows are present (not ``None``). A freshly-added expert has no
    source-work prose, so ``source_work_text`` is empty.
    """
    block: dict[str, str | tuple[str, ...]] = {
        "canonical-name": fields.canonical_name,
        "preferred-citation": fields.preferred_citation,
        "citation-aliases": fields.citation_aliases,
        "tier": fields.tier,
        "classification": fields.classification,
        "activation-signals": fields.activation_signals,
    }
    score_tables: tuple[ScoreTable, ...] = ()
    if fields.score_tables_ref is not None:
        block["score-tables-ref"] = fields.score_tables_ref
    else:
        # Primary entry — `add_expert` runs `_check_bundle` before this, which
        # guarantees both score rows are present (not None) whenever
        # `score_tables_ref` is None, so the two iterations below are safe.
        expert_row = tuple(str(v) for v in fields.expert_score_row or ()) + (
            fields.classification,
        )
        work_row = tuple(str(v) for v in fields.work_score_row or ()) + (
            fields.classification,
        )
        score_tables = (
            ScoreTable(columns=EXPERT_SCORE_COLUMNS, rows=(expert_row,)),
            ScoreTable(columns=WORK_SCORE_COLUMNS, rows=(work_row,)),
        )
    return ExpertEntry(
        display_heading=fields.canonical_name,
        heading_line=0,
        metadata_present=True,
        fields=MappingProxyType(block),
        malformed_lines=(),
        score_tables=score_tables,
        role_present=True,
        role_text=fields.role_prose,
        source_work_text="",
    )


def _check_bundle(fields: ExpertFields) -> None:
    """Reject a malformed ``ExpertFields`` — exactly one of the two inline
    score rows (both, for a primary) or ``score_tables_ref`` (for a secondary)
    must be supplied (migration §5). A malformed bundle is a programmer error
    (the caller violated the §5 contract), so this raises ``ValueError`` rather
    than returning a rejection.
    """
    has_rows = fields.expert_score_row is not None and fields.work_score_row is not None
    has_ref = fields.score_tables_ref is not None
    if has_rows == has_ref:
        raise ValueError(
            "ExpertFields is malformed: supply exactly one of (expert_score_row "
            "AND work_score_row) for a primary entry, or score_tables_ref for a "
            "secondary entry"
        )

    # Arity: a primary entry's two inline score rows carry one numeric cell per
    # canonical column except the trailing `Classification` column (which is
    # rendered from the `classification` field). A wrong-length row would
    # render a data row misaligned with its header — and `validate_file` checks
    # only the column HEADER set (SCH-6), not data-row cell counts, so the
    # misalignment would ship silently inside a `status="added"` result.
    # Enforce the §5 arity here; the expected lengths derive from the canonical
    # column sets so they cannot drift (Brooks — one schema source).
    if has_rows:
        expected_expert = len(EXPERT_SCORE_COLUMNS) - 1
        expected_work = len(WORK_SCORE_COLUMNS) - 1
        if len(fields.expert_score_row) != expected_expert:
            raise ValueError(
                f"ExpertFields is malformed: expert_score_row must have "
                f"{expected_expert} numeric values (one per canonical column "
                f"except Classification), got {len(fields.expert_score_row)}"
            )
        if len(fields.work_score_row) != expected_work:
            raise ValueError(
                f"ExpertFields is malformed: work_score_row must have "
                f"{expected_work} numeric values (one per canonical column "
                f"except Classification), got {len(fields.work_score_row)}"
            )


def _regenerate_affected_index(roster_root: str, tier: str) -> None:
    """Regenerate the one index whose tier matches ``tier`` (ADR-306 step 4).

    Reuses ``index_targets`` + ``generate_index`` so the table format is never
    re-implemented. Any ``tier`` reaching here has already passed the post-write
    ``validate_file`` SCH-3 enum check — an out-of-vocabulary tier aborts the
    add before this function is called — so the only no-match case is Tier 1
    (``architecture-specialists.md``): always-active and not indexed, no
    ``IndexTarget`` carries tier ``"1"``, so a Tier-1 addition regenerates
    nothing, which is correct.
    """
    for target in index_targets(roster_root):
        if target.tier == tier:
            content = generate_index(
                target.tier, target.roster_files, target.current_index
            )
            Path(target.index_path).write_text(content, encoding="utf-8")
            return


def add_expert(
    entry_fields: ExpertFields, tier_file: str, roster_root: str
) -> AddExpertResult:
    """Add one expert to ``tier_file`` (migration ADR-305, VAL-9).

    See the module docstring for the four steps. Returns an
    :class:`AddExpertResult`; raises ``FileNotFoundError`` if ``tier_file``
    does not exist and ``ValueError`` if ``entry_fields`` is malformed — both
    programmer errors, not validation outcomes.
    """
    tier_path = Path(tier_file)
    if not tier_path.is_file():
        raise FileNotFoundError(f"tier file does not exist: {tier_file}")
    _check_bundle(entry_fields)

    # Step 1 — duplicate check, before any write. A rejected add has zero
    # filesystem side effects.
    existing = find_primary_entry(roster_root, entry_fields.canonical_name)
    if existing is not None:
        return AddExpertResult(
            status="rejected",
            existing_file=existing,
            violations=(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code="VAL-9",
                    file_path=existing,
                    message=(
                        f'canonical name "{entry_fields.canonical_name}" '
                        f"already exists in {existing}"
                    ),
                ),
            ),
        )

    # Steps 2 + 3 — construct, write, validate (ADR-302 routing). `add_expert`
    # parses the tier file into a `RosterFile`, appends the new `ExpertEntry`,
    # and `_roster_serialiser.serialise` renders the WHOLE file — one canonical
    # rendering path, no ad-hoc per-entry string building. `validate_file`
    # then validates the result; any violation (the new entry's, or a
    # pre-existing one) aborts the add — the tier file is restored verbatim.
    original = tier_path.read_text(encoding="utf-8")

    parse_result = parse(tier_file)
    if not parse_result.ok or parse_result.roster_file is None:
        # The tier file is unparseable — it cannot be safely re-serialised.
        # Surface the `unparseable` violation; the file is untouched (nothing
        # has been written). `validate_file` produces exactly that violation.
        return AddExpertResult(
            status="rejected",
            existing_file=None,
            violations=validate_file(tier_file, roster_root),
        )

    updated = replace(
        parse_result.roster_file,
        entries=(
            *parse_result.roster_file.entries,
            _entry_from_fields(entry_fields),
        ),
    )
    try:
        new_content = serialise(updated)
    except SerialiseError as exc:
        # A model value (the new entry's, or a pre-existing entry the parser
        # captured as a malformed / non-round-trippable line) cannot be
        # rendered to canonical markdown. Nothing has been written — the tier
        # file is untouched — so this is a clean `rejected` outcome, not an
        # unhandled exception (forward-notes §P38-C10).
        return AddExpertResult(
            status="rejected",
            existing_file=None,
            violations=(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code="R2-RST-4",
                    file_path=tier_file,
                    message=f"cannot serialise the updated roster file: {exc}",
                ),
            ),
        )

    tier_path.write_text(new_content, encoding="utf-8")
    try:
        violations = validate_file(tier_file, roster_root)
    except Exception:
        # `validate_file` *raising* (rather than returning violations) is a bug
        # in the validator or an OS-level surprise (e.g. a concurrent delete
        # racing the write) — both outside `add_expert`'s declared contract
        # (which raises only `FileNotFoundError` / `ValueError`). The McConnell
        # guarantee, never a half-written tier file, must hold on the exception
        # path too: restore the original content, then re-raise so the bug
        # surfaces loudly at the CLI rather than being silently downgraded to
        # a `rejected` outcome. The CLI's outer `except (FileNotFoundError,
        # ValueError)` will not catch this re-raise — that is the intended
        # behaviour; an unexpected exception belongs in the traceback, not in
        # a normal error-message branch.
        tier_path.write_text(original, encoding="utf-8")
        raise
    if violations:
        tier_path.write_text(original, encoding="utf-8")  # abort — no half-state
        return AddExpertResult(
            status="rejected", existing_file=None, violations=violations
        )

    # Step 4 — regenerate the one affected index (STR-5).
    _regenerate_affected_index(roster_root, entry_fields.tier)
    return AddExpertResult(status="added", existing_file=None, violations=())


# --- CLI surface (P34-C01, migration §6 D-2) ------------------------------
#
# `add_expert_cli` is the seam between the `/gvm-experts` skill (markdown) and
# `add_expert` (a Python function). The skill assembles the new expert's fields
# into a JSON bundle and invokes this CLI via Bash. The bundle's keys mirror the
# `ExpertFields` field names; the mutual-exclusion and score-row-arity checks
# are NOT repeated here — they live in `add_expert`'s `_check_bundle` (DRY).

_REQUIRED_BUNDLE_KEYS = (
    "canonical_name",
    "preferred_citation",
    "citation_aliases",
    "tier",
    "classification",
    "activation_signals",
    "role_prose",
)


def _fields_from_bundle(bundle: dict[str, object]) -> ExpertFields:
    """Build an :class:`ExpertFields` from a parsed JSON field bundle.

    Validates that the seven always-required keys are present and that the
    list-valued and score-row fields have the JSON-array shape the contract
    requires, raising ``ValueError`` (a programmer error — the skill assembled
    a malformed bundle) with a message naming the offending key. Coerces JSON
    arrays to tuples. The mutually-exclusive score-row / `score_tables_ref`
    rule is left to ``add_expert._check_bundle``.
    """
    missing = [k for k in _REQUIRED_BUNDLE_KEYS if k not in bundle]
    if missing:
        raise ValueError(
            f"field bundle is missing required key(s): {', '.join(missing)}"
        )

    def _req_str(key: str) -> str:
        raw = bundle[key]
        if not isinstance(raw, str):
            raise ValueError(f"field '{key}' must be a JSON string")
        return raw

    def _str_tuple(key: str) -> tuple[str, ...]:
        raw = bundle[key]
        if not isinstance(raw, list):
            raise ValueError(f"field '{key}' must be a JSON array")
        # Reject non-string elements rather than `str()`-coercing them: a JSON
        # number in a list field is a malformed bundle, and a silent coercion
        # would write a semantically wrong alias / signal into the entry.
        if any(not isinstance(v, str) for v in raw):
            raise ValueError(f"field '{key}' must contain only JSON strings")
        return tuple(raw)

    def _opt_int_row(key: str) -> tuple[int, ...] | None:
        raw = bundle.get(key)
        if raw is None:
            return None
        if not isinstance(raw, list):
            raise ValueError(f"field '{key}' must be a JSON array of integers")
        try:
            return tuple(int(v) for v in raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"field '{key}' must contain only integers"
            ) from exc

    # Every scalar string field is type-checked the same way (not silently
    # `str()`-coerced) so a JSON number / array in any of them fails fast at
    # parse time with a clear message rather than downstream as a cryptic
    # `schema_violation` (or, for a list, a Python-repr written to the entry).
    ref = bundle.get("score_tables_ref")
    if ref is not None and not isinstance(ref, str):
        raise ValueError("field 'score_tables_ref' must be a JSON string")
    return ExpertFields(
        canonical_name=_req_str("canonical_name"),
        preferred_citation=_req_str("preferred_citation"),
        citation_aliases=_str_tuple("citation_aliases"),
        tier=_req_str("tier"),  # value validated downstream by validate_file SCH-3
        classification=_req_str("classification"),
        activation_signals=_str_tuple("activation_signals"),
        role_prose=_req_str("role_prose"),
        expert_score_row=_opt_int_row("expert_score_row"),
        work_score_row=_opt_int_row("work_score_row"),
        score_tables_ref=ref,
    )


def add_expert_cli(argv: list[str]) -> int:
    """CLI entry point for ``add_expert`` — the surface ``/gvm-experts`` invokes.

    Usage: ``add_expert_cli <fields_json> <tier_file> <roster_root>``. Reads the
    JSON field bundle at ``<fields_json>``, builds an :class:`ExpertFields`, and
    calls :func:`add_expert`. Exit codes:

    * ``0`` — the expert was added; the affected index was regenerated.
    * ``1`` — the add was rejected: a duplicate canonical name, or the
      constructed entry failed validation. The rejection is printed to stdout.
    * ``2`` — a usage error: bad argument count, an unreadable / malformed
      ``<fields_json>``, a missing required field, a missing tier file, or a
      malformed field bundle. The diagnostic is printed to stderr.
    """
    parser = argparse.ArgumentParser(
        prog="add_expert_cli",
        description="Add one expert to a GVM roster tier file (VAL-9).",
    )
    parser.add_argument("fields_json", help="path to the JSON field bundle")
    parser.add_argument("tier_file", help="path to the target roster tier file")
    parser.add_argument("roster_root", help="path to the roster root directory")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse exits 2 on a usage error, 0 on --help; surface as a return
        # rather than propagating, so a caller gets a plain int.
        return exc.code if isinstance(exc.code, int) else 2

    try:
        raw = Path(args.fields_json).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read field bundle: {exc}", file=sys.stderr)
        return 2
    try:
        bundle = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"error: field bundle is not valid JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(bundle, dict):
        print("error: field bundle must be a JSON object", file=sys.stderr)
        return 2

    try:
        fields = _fields_from_bundle(bundle)
        result = add_expert(fields, args.tier_file, args.roster_root)
    except (FileNotFoundError, ValueError) as exc:
        # Both are programmer errors per ADR-305 / §5 — a missing tier file or
        # a malformed bundle — distinct from the validation outcomes below.
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if result.status == "added":
        print(
            f"added: {fields.canonical_name} → {args.tier_file}; "
            "index regenerated"
        )
        return 0
    # status == "rejected" — the only other AddExpertResult.status value.
    if result.existing_file is not None:
        # Duplicate: the contract guarantees one VAL-9 violation carrying the
        # existing-entry message; fall back to `existing_file` if the violation
        # tuple is ever empty, so a contract regression cannot crash the CLI.
        msg = (
            result.violations[0].message
            if result.violations
            else f"canonical name already exists in {result.existing_file}"
        )
        print(f"rejected: {msg}")
    else:
        # Validation abort: surface every violation so the practitioner can fix.
        print(f"rejected: {len(result.violations)} validation violation(s):")
        for v in result.violations:
            print(f"  {v.code} {v.file_path}: {v.message}")
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(add_expert_cli(sys.argv[1:]))
