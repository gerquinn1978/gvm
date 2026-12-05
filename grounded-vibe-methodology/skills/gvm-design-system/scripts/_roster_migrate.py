"""Additive file transform + persisted checklist for the roster migration
(P33-C04a — migration-and-tooling ADR-301; MIG-1, MIG-2, MIG-4, MIG-5).

``migrate_file`` is a **pure additive renderer**: given a caller-supplied
``FileMigrationFields`` bundle, it transforms one old-format roster file into
the standardised new format and writes it to a staging area. The transform is
add-only — it prepends the file-level ``---`` frontmatter, inserts a
``roster-entry`` block under each ``##`` heading, and labels the role slot
``### Role``. Existing score tables, source-work prose, and role narrative are
carried through verbatim (the role slot's ``**Role:**`` bold label is the one
sanctioned relabel — ADR-301 "label the role slot"; the narrative sentences are
untouched, so the TC-MIG-2-03 additive-preservation property holds).

The caller (the migration skill / P33-C04b) owns the messy extraction of field
values from heterogeneous old-format prose and supplies them as the bundle;
this module does no prose-derivation guessing (build-session decision,
2026-05-17 — deviates from migration §5, which named ``confirmed_aliases:
AliasProposal`` as the parameter; see the P33-C04a handover).

The migration is checklist-tracked: ``init_checklist`` seeds every file at
``pending``; ``migrate_file`` transitions a file's row ``pending`` →
``migrated`` (transform staged) → ``validated`` (per-file ``validate_file``
clean). A blocking validation leaves the row at ``migrated``. A resumed run
reads the checklist and skips ``validated`` files.

``propose_aliases`` (P33-C04b — ADR-303) derives candidate citation aliases per
entry from an old-format file and returns them as an :class:`AliasProposal` for
the migration skill to confirm via ``AskUserQuestion``; ``run_reconciliation_audit``
(P33-C04b — ADR-304) compares roster files on disk against the hand-maintained
index files in both directions. Both are pure return-to-skill functions — they
compute and return; neither calls ``AskUserQuestion`` (not a Python callable) nor
stdlib ``input()``.

``activate`` / ``restore`` / ``roster_migrate_cli`` (P33-C04c — ADR-302, MIG-3)
add the staging area's gated batch activation, its backup-based rollback, and
the user-facing migration CLI. ``activate`` performs the validation gate and
the atomic per-file swap of exactly the checklist's roster files; index
regeneration is the CLI orchestrator's closing step (build-session judgement
call, 2026-05-17 — SR-P33-C04c-1; see the P33-C04c handover). Python 3 standard
library only (cross-cutting ADR-001).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from _format_scaffold import Violation, ViolationKind
from _roster_index import ROSTER_SUBDIRS, index_targets, regenerate_all
from _roster_schema import (
    ENTRY_LIST_FIELDS,
    ENTRY_REQUIRED_FIELDS,
    INDEXED_TIER_VALUES,
    TIER_1_VALUE,
)
from _roster_validator import roster_file_paths, validate_file, validate_roster

#: The persisted checklist file, inside the staging area (ADR-301). A
#: non-roster staging artefact: ``_roster_validator.roster_file_paths``
#: enumerates by tier membership (ADR-109), so the checklist — sitting at the
#: staging root, neither the Tier-1 file nor under a tier subdirectory — is
#: excluded structurally, with no explicit exclusion rule.
CHECKLIST_NAME = "roster-migration-checklist.md"

#: The backup subdirectory ``activate`` creates inside the staging area before
#: the batch swap (ADR-302); ``restore`` reads it back over the live roster.
#: Like the checklist, a non-roster staging artefact: ``backup`` is not one of
#: the tier subdirectories, so ``roster_file_paths`` (ADR-109 tier-membership
#: enumeration) excludes the backup subtree structurally.
BACKUP_DIRNAME = "backup"


# --- input + output contracts (migration §5, field-bundle design) ---------


@dataclass(frozen=True)
class EntryMigrationFields:
    """The per-entry field bundle for the additive transform.

    ``display_heading`` is the verbatim text after ``## `` — the exact-match
    locate key for inserting the ``roster-entry`` block. ``role_old_text`` is
    the verbatim role-slot text in the old file (the exact-match locate key for
    the role relabel); ``role_prose`` is the narrative rendered under the new
    ``### Role`` heading. ``score_tables_ref`` is set for a secondary entry and
    ``None`` for a primary entry (which keeps its inline score tables).
    """

    display_heading: str
    canonical_name: str
    preferred_citation: str
    citation_aliases: tuple[str, ...]
    classification: str
    activation_signals: tuple[str, ...]
    role_old_text: str
    role_prose: str
    score_tables_ref: str | None


@dataclass(frozen=True)
class FileMigrationFields:
    """The file-level bundle: the file's tier, its file-level
    ``activation-signal`` (``None`` for a tier-1 file, on which the field is
    forbidden — schema §4.4), an optional file-level ``strong-signals`` list
    (high-confidence single-hit confirmation; used by `/gvm-analysis` industry
    detection — schema §4.4 extension), and the per-entry bundles in document
    order.
    """

    tier: Literal["1", "2a", "2b", "3"]
    activation_signal: str | None
    entries: tuple[EntryMigrationFields, ...]
    column_signals: tuple[str, ...] = ()
    strong_signals: tuple[str, ...] = ()
    domain_name: str = ""


@dataclass(frozen=True)
class MigrateFileResult:
    """The outcome of a ``migrate_file`` call (migration §5).

    ``staged_path`` is the path written under the staging area;
    ``violations`` is the per-file ``validate_file`` result — empty when the
    staged file is clean.
    """

    staged_path: str
    violations: tuple[Violation, ...]


# --- rendering (the additive transform's add-only parts) ------------------


def _check_file_fields(fields: FileMigrationFields) -> None:
    """Reject a malformed ``FileMigrationFields`` — a tier-1 file MUST NOT
    carry a file-level ``activation-signal`` and a tier-2a/2b/3 file MUST
    (schema §4.4). A malformed bundle is a caller (programmer) error, so this
    raises ``ValueError`` rather than producing an invalid staged file.
    """
    if fields.tier == TIER_1_VALUE and fields.activation_signal is not None:
        raise ValueError(
            "FileMigrationFields is malformed: activation_signal must be None "
            "for a tier-1 file (the field is forbidden on tier 1, schema §4.4)"
        )
    if fields.tier in INDEXED_TIER_VALUES and fields.activation_signal is None:
        raise ValueError(
            "FileMigrationFields is malformed: activation_signal is required "
            f"for a tier-{fields.tier} file (schema §4.4)"
        )


def _render_frontmatter(fields: FileMigrationFields, file_id: str) -> str:
    """Render the file-level ``---`` frontmatter (schema §4.4). The
    ``activation-signal`` line is omitted entirely for a tier-1 file. The
    optional ``strong-signals`` list (schema §4.4 extension) is emitted only
    when non-empty.
    """
    # Field-emission order below MUST match `FRONTMATTER_FIELD_ORDER` in
    # `_roster_schema` and the serialiser's `_frontmatter_lines`. The three
    # renderers are kept in lockstep by convention — there is no runtime
    # check (a structural extraction is overkill for six fields). If you
    # reorder here, update the constant AND the serialiser in lockstep.
    lines = ["---", f'tier: "{fields.tier}"', f'file-id: "{file_id}"']
    if fields.tier != TIER_1_VALUE:
        lines.append(f'activation-signal: "{fields.activation_signal}"')
    if fields.column_signals:
        items = ", ".join(f'"{s}"' for s in fields.column_signals)
        lines.append(f"column-signals: [{items}]")
    if fields.strong_signals:
        items = ", ".join(f'"{s}"' for s in fields.strong_signals)
        lines.append(f"strong-signals: [{items}]")
    if fields.domain_name:
        lines.append(f'domain-name: "{fields.domain_name}"')
    lines.append("---")
    return "\n".join(lines) + "\n"


def _render_entry_block(entry: EntryMigrationFields, tier: str) -> str:
    """Render the fenced ``roster-entry`` block (ADR-101 / ADR-102).

    Required fields are emitted in ``ENTRY_REQUIRED_FIELDS`` order; a secondary
    entry additionally carries ``score-tables-ref``. The format — ``key:
    "value"`` scalars, ``key: ["a", "b"]`` inline lists — is byte-identical to
    ``_roster_add._render_entry_block``: both tools build the one schema's
    block (Brooks — conceptual integrity). A value containing a ``"`` cannot be
    represented (ADR-102 has no escape); it renders an unparseable line that the
    post-write ``validate_file`` catches, so the migrate is reported as failed
    rather than silently corrupting the file.
    """
    scalars = {
        "canonical-name": entry.canonical_name,
        "preferred-citation": entry.preferred_citation,
        "tier": tier,
        "classification": entry.classification,
    }
    lists = {
        "citation-aliases": entry.citation_aliases,
        "activation-signals": entry.activation_signals,
    }
    lines = ["```roster-entry"]
    for name in ENTRY_REQUIRED_FIELDS:
        if name in ENTRY_LIST_FIELDS:
            items = ", ".join(f'"{item}"' for item in lists[name])
            lines.append(f"{name}: [{items}]")
        else:
            lines.append(f'{name}: "{scalars[name]}"')
    if entry.score_tables_ref is not None:
        lines.append(f'score-tables-ref: "{entry.score_tables_ref}"')
    lines.append("```")
    return "\n".join(lines)


# --- checklist (ADR-301 — persisted, resumable) ---------------------------


def _checklist_path(staging_dir: str) -> Path:
    return Path(staging_dir) / CHECKLIST_NAME


def _write_checklist(staging_dir: str, status: dict[str, str]) -> None:
    """Write the ``| File | Status |`` markdown table to the staging area."""
    path = _checklist_path(staging_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["| File | Status |", "|------|--------|"]
    lines += [f"| {file_id} | {state} |" for file_id, state in status.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def init_checklist(staging_dir: str, file_ids: tuple[str, ...]) -> None:
    """Create the migration checklist, seeding every ``file_id`` at ``pending``.

    Refuses (raises ``FileExistsError``) if the checklist already exists — a
    resumed run must read the existing checklist, never re-seed it and lose the
    recorded progress (Cohn — the checklist is the resumable unit of work).
    """
    if _checklist_path(staging_dir).is_file():
        raise FileExistsError(
            f"migration checklist already exists: {_checklist_path(staging_dir)}"
        )
    _write_checklist(staging_dir, dict.fromkeys(file_ids, "pending"))


def read_checklist(staging_dir: str) -> dict[str, str]:
    """Return ``{file-id: status}`` from the persisted checklist, in document
    order. An absent checklist yields an empty mapping (a run that has not been
    seeded yet — ``migrate_file`` creates the checklist lazily).
    """
    path = _checklist_path(staging_dir)
    if not path.is_file():
        return {}
    status: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) != 2:
            continue
        file_id, state = cells
        if file_id == "File" or set(file_id) <= {"-"}:
            continue  # header row / separator row
        status[file_id] = state
    return status


def _set_status(staging_dir: str, file_id: str, state: str) -> None:
    """Upsert one checklist row — ``migrate_file`` creates the checklist
    lazily, so the function is usable without a prior ``init_checklist``."""
    status = read_checklist(staging_dir)
    status[file_id] = state
    _write_checklist(staging_dir, status)


# --- the additive transform -----------------------------------------------


def _transform(content: str, fields: FileMigrationFields, file_id: str) -> str:
    """Apply the add-only transform to one file's content (ADR-301 step 2).

    Inserts the ``roster-entry`` block after each ``## <display_heading>`` line
    (exact line match), relabels each entry's role slot to ``### Role`` (exact
    substring match — never a heuristic), and prepends the file frontmatter.
    Raises ``ValueError`` if a ``display_heading`` or ``role_old_text`` is not
    found verbatim — the bundle does not match the file (McConnell — fail loudly).
    """
    lines = content.split("\n")
    for entry in fields.entries:
        heading = f"## {entry.display_heading}"
        try:
            idx = lines.index(heading)
        except ValueError:
            raise ValueError(
                f"display heading not found verbatim in {file_id}: {heading!r}"
            ) from None
        block = ["", *_render_entry_block(entry, fields.tier).split("\n")]
        lines[idx + 1 : idx + 1] = block

    body = "\n".join(lines)
    for entry in fields.entries:
        if entry.role_old_text not in body:
            raise ValueError(
                f"role text not found verbatim in {file_id}: "
                f"{entry.role_old_text!r}"
            )
        body = body.replace(
            entry.role_old_text, f"### Role\n\n{entry.role_prose}", 1
        )

    return _render_frontmatter(fields, file_id) + "\n" + body


def migrate_file(
    path: str,
    fields: FileMigrationFields,
    staging_dir: str,
    roster_root: str,
) -> MigrateFileResult:
    """Additively migrate the old-format file at ``path`` to the new format.

    Writes the transformed file to ``<staging_dir>/<file-id>``, runs
    ``validate_file`` on it, updates the checklist row (``migrated`` after the
    write, ``validated`` once per-file validation is clean — a blocking
    violation leaves the row at ``migrated``), and returns a
    :class:`MigrateFileResult`.

    Raises ``FileNotFoundError`` if ``path`` does not exist, and ``ValueError``
    if the file already carries ``---`` frontmatter (already migrated, or not
    an old-format file), if ``path`` lies outside ``roster_root``, if ``fields``
    is malformed, or if a bundle entry's ``display_heading`` / ``role_old_text``
    is not found verbatim — all caller (programmer) errors, not validation
    outcomes.
    """
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(f"roster file does not exist: {path}")
    _check_file_fields(fields)

    content = src.read_text(encoding="utf-8")
    if content.startswith("---\n") or content.startswith("---\r\n"):
        raise ValueError(
            f"file already carries --- frontmatter (already migrated?): {path}"
        )

    try:
        file_id = src.resolve().relative_to(Path(roster_root).resolve()).as_posix()
    except ValueError:
        raise ValueError(
            f"roster file {path} is not located under roster_root {roster_root}"
        ) from None
    new_content = _transform(content, fields, file_id)

    staged = Path(staging_dir) / file_id
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_text(new_content, encoding="utf-8")
    _set_status(staging_dir, file_id, "migrated")

    violations = validate_file(str(staged), staging_dir)
    # Every scaffolding `Violation` blocks (closed two-kind model, ADR-304) —
    # a clean (empty) `validate_file` result advances the file to `validated`.
    if not violations:
        _set_status(staging_dir, file_id, "validated")

    return MigrateFileResult(staged_path=str(staged), violations=violations)


# --- alias proposal (ADR-303, MIG-6) --------------------------------------


@dataclass(frozen=True)
class EntryAliasCandidates:
    """The mechanically-derived candidate alias set for one old-format entry.

    ``canonical_name`` is the entry's heading text (the part before any ``—``
    descriptor); ``candidate_aliases`` is the ordered, de-duplicated candidate
    set the practitioner reviews. This module never writes the set to a file —
    the skill confirms it first (ADR-303 — alias sets are not finalised
    mechanically).
    """

    canonical_name: str
    candidate_aliases: tuple[str, ...]


@dataclass(frozen=True)
class AliasProposal:
    """The per-file alias proposal returned by :func:`propose_aliases` (ADR-303).

    ``path`` is the old-format file the candidates were derived from; ``entries``
    holds one :class:`EntryAliasCandidates` per expert entry in document order.
    The proposal is a plain immutable value — the skill issues the
    ``AskUserQuestion``, edits the candidate set, and passes the confirmed
    aliases on to ``migrate_file``.
    """

    path: str
    entries: tuple[EntryAliasCandidates, ...]


#: Heading line of an entry (``## Name — Descriptor``). ``### Role`` and the
#: file's ``# Title`` do not match — only level-2 headings.
_HEADING_RE = re.compile(r"^## (.+?)\s*$")
#: The ``**Source:**`` / ``**Sources:**`` line; group 1 is the content after
#: the bold label (matching the label first keeps it out of italic extraction).
_SOURCE_RE = re.compile(r"^\*\*Sources?:\*\*\s*(.*)$")
#: An italic span — a source-work title on a ``**Source:**`` line.
_ITALIC_RE = re.compile(r"\*([^*]+)\*")
#: A leading article, stripped to produce a work-title short form.
_ARTICLE_RE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)


def _surname_form(canonical_name: str) -> str:
    """Derive the surname citation form from a canonical name.

    Multi-author names joined by `` & `` yield each author's last whitespace
    token joined by `` & `` (``Andrew Hunt & David Thomas`` → ``Hunt & Thomas``).
    A comma-separated author list carries no `` & `` separator, so it yields the
    last token only — a partial candidate the practitioner completes (ADR-303 —
    the alias judgement is the human's).
    """
    parts = [p.strip() for p in canonical_name.split(" & ")]
    surnames = [p.split()[-1] for p in parts if p.split()]
    return " & ".join(surnames)


def _entry_alias_candidates(
    canonical_name: str, source_block: str
) -> EntryAliasCandidates:
    """Build the candidate alias set for one entry (ADR-303 mechanical derivation).

    ``source_block`` is the entry's whole source block — the ``**Source:**`` /
    ``**Sources:**`` line plus any bullet/continuation lines beneath it (the
    real roster format lists multiple works as bullets under a label-only
    ``**Sources:**`` line — e.g. the Brooks entry in ``architecture-specialists.md``).

    Candidates, in order: the canonical name, the surname form, each source-work
    title (every ``*italic*`` span in the block), and each title with a leading
    article stripped. Idiomatic forms the literature offers no rule for (e.g.
    ``Pragmatic Programmers``) are the practitioner's to add at confirmation —
    the tool does not guess them (Fowler — anti-bloat; ADR-303 — human judgement).
    """
    candidates = [canonical_name, _surname_form(canonical_name)]
    for work in _ITALIC_RE.findall(source_block):
        title = work.strip()
        candidates.append(title)
        short = _ARTICLE_RE.sub("", title).strip()
        if short and short != title:
            candidates.append(short)
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return EntryAliasCandidates(canonical_name, tuple(ordered))


def propose_aliases(path: str) -> AliasProposal:
    """Derive candidate citation aliases for every entry in an old-format file.

    Scans the file for level-2 headings; a heading is an expert entry only when
    its section carries a ``**Source:**`` / ``**Sources:**`` line (a non-expert
    section such as ``## Activation Rules`` has none and is skipped). For each
    expert entry the candidate set is derived from the canonical name and every
    source-work title in the entry's source block.

    The source block is the ``**Source``/``**Sources`` line plus the contiguous
    non-blank lines beneath it — the real roster format lists works as bullets
    under a label-only ``**Sources:**`` line, and an entry may carry more than
    one ``**Source`` line; the whole block is collected so no work title is lost.

    Pure — reads ``path`` and writes nothing (ADR-303 — the candidate set is
    returned for confirmation, never committed). Raises ``FileNotFoundError`` if
    ``path`` does not exist.
    """
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(f"roster file does not exist: {path}")
    lines = src.read_text(encoding="utf-8").split("\n")

    entries: list[EntryAliasCandidates] = []
    i = 0
    while i < len(lines):
        heading = _HEADING_RE.match(lines[i])
        if heading is None:
            i += 1
            continue
        canonical = heading.group(1).split(" — ", 1)[0].strip()
        source_lines: list[str] = []
        in_source_block = False
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            line = lines[j]
            source = _SOURCE_RE.match(line)
            if source is not None:
                # A **Source/**Sources line opens (or extends) the block. A
                # label-only line carries no inline text — don't append the
                # empty group; the works follow on the bullet lines beneath.
                in_source_block = True
                if source.group(1):
                    source_lines.append(source.group(1))
            elif in_source_block:
                # Contiguous non-blank lines beneath the label (bullet works)
                # belong to the block; the first blank line closes it.
                if line.strip() == "":
                    in_source_block = False
                else:
                    source_lines.append(line)
            j += 1
        if source_lines:
            entries.append(
                _entry_alias_candidates(canonical, "\n".join(source_lines))
            )
        i = j

    return AliasProposal(path=str(src), entries=tuple(entries))


# --- reconciliation audit (ADR-304, MIG-7) --------------------------------


@dataclass(frozen=True)
class DiscrepancyRecord:
    """One disk-vs-index discrepancy from :func:`run_reconciliation_audit`.

    ``direction`` says which side the file is on; ``path`` is the
    roster-root-relative posix path of the file. ``index_file`` names the index
    carrying the stale row for ``index_missing_on_disk``; for
    ``disk_absent_from_index`` it is the empty string — the file is in *no*
    index, so choosing which index it belongs to is the skill's resolution
    decision (ADR-304 — resolution is skill-side).
    """

    direction: Literal["disk_absent_from_index", "index_missing_on_disk"]
    path: str
    index_file: str


#: A backtick-wrapped ``*.md`` reference in a hand-maintained index file.
_INDEX_REF_RE = re.compile(r"`([^`]+\.md)`")


def _disk_roster_files(roster_root: str) -> set[str]:
    """The per-expert roster files on disk, as roster-root-relative posix paths.

    Directory discovery is delegated to ``_roster_index.index_targets`` so the
    reconciliation audit and the index generator agree on the per-tier layout
    (DRY — ``index_targets`` is the one home for the ``domain/`` / ``stack/`` /
    ``industry/`` glob).
    """
    root = Path(roster_root).resolve()
    found: set[str] = set()
    for target in index_targets(roster_root):
        for abs_path in target.roster_files:
            found.add(Path(abs_path).resolve().relative_to(root).as_posix())
    return found


def _parse_index_refs(index_path: str) -> set[str]:
    """The roster-file references in one hand-maintained index file.

    A reference is a backtick-wrapped ``*.md`` path whose first component is a
    known roster tier subdirectory (:data:`_roster_schema.TIER_SUBDIRECTORIES`,
    the ADR-109 single source — re-exported as ``_roster_index.ROSTER_SUBDIRS``).
    Backtick spans that are not roster references — e.g. the
    ``domain/{filename}.md`` loading-instruction template — are skipped.
    """
    text = Path(index_path).read_text(encoding="utf-8")
    refs: set[str] = set()
    for raw in _INDEX_REF_RE.findall(text):
        ref = raw.strip()
        if "{" in ref or "}" in ref or "/" not in ref:
            continue
        if ref.split("/", 1)[0] in ROSTER_SUBDIRS:
            refs.add(ref)
    return refs


def run_reconciliation_audit(
    roster_root: str, index_paths: tuple[str, ...]
) -> tuple[DiscrepancyRecord, ...]:
    """Compare roster files on disk against the hand-maintained index files.

    Bidirectional (ADR-304): a roster file present on disk with no row in any
    index is reported ``disk_absent_from_index``; an index row whose file is
    absent on disk is reported ``index_missing_on_disk``. The audit returns the
    full discrepancy list and stops — there is no apply-resolution step; the
    skill resolves each discrepancy with the practitioner (ADR-304). It never
    silently drops a discrepancy.

    ``index_paths`` is the set of hand-maintained index files to compare
    against; each is read and parsed for its backtick-wrapped roster references.
    Raises ``FileNotFoundError`` if an ``index_paths`` entry does not exist —
    a caller error, surfaced loudly rather than silently skipped (McConnell).
    """
    disk = _disk_roster_files(roster_root)
    indexed: set[str] = set()
    records: list[DiscrepancyRecord] = []

    for index_path in index_paths:
        refs = _parse_index_refs(index_path)
        indexed |= refs
        for ref in sorted(refs):
            if ref not in disk:
                records.append(
                    DiscrepancyRecord(
                        "index_missing_on_disk", ref, str(index_path)
                    )
                )

    for disk_file in sorted(disk):
        if disk_file not in indexed:
            records.append(
                DiscrepancyRecord("disk_absent_from_index", disk_file, "")
            )

    return tuple(records)


# --- staging activation + restore (ADR-302, MIG-3) ------------------------


@dataclass(frozen=True)
class ActivateResult:
    """The outcome of an :func:`activate` call (migration §5).

    ``status`` is ``"activated"`` when the gate passed and the batch swap
    completed, or ``"refused"`` when the gate blocked. ``violations`` carries
    the blocking violations on a refusal and is empty on an activation. A
    failed gate is an expected outcome, not a programmer error — ``activate``
    returns the refusal rather than raising (§5).
    """

    status: Literal["activated", "refused"]
    violations: tuple[Violation, ...]


@dataclass(frozen=True)
class RestoreResult:
    """The outcome of a :func:`restore` call (migration §5).

    ``status`` is ``"restored"`` when every backup file was copied back, or
    ``"failed"`` on a partial restore. ``restored_files`` lists the live-roster
    paths successfully copied back — on a partial restore it carries the paths
    copied *before* the failure, never an empty tuple, so the practitioner sees
    the accurate half-restored state. ``failure_reason`` names the file that
    failed (set on ``"failed"``, ``None`` on ``"restored"``).
    """

    status: Literal["restored", "failed"]
    restored_files: tuple[str, ...]
    failure_reason: str | None


def _topology_violations(
    staging_dir: str, checklist: dict[str, str]
) -> list[Violation]:
    """STR-6 topology check: the staged roster-file set must equal the
    checklist's file set exactly — no missing, no extra, no moved file.

    The staged roster files are enumerated by ``roster_file_paths`` (the one
    roster-file enumeration — tier membership, ADR-109), so a staged index
    file or the checklist, being neither the Tier-1 file nor under a tier
    subdirectory, is not mis-counted as an extra roster file. A divergence is
    a blocking ``schema_violation`` naming the path (ADR-302 — a mismatch is
    an activation refusal).
    """
    staging = Path(staging_dir).resolve()
    staged = {
        Path(p).resolve().relative_to(staging).as_posix()
        for p in roster_file_paths(staging_dir)
    }
    expected = set(checklist)
    violations: list[Violation] = []
    for file_id in sorted(expected - staged):
        violations.append(
            Violation(
                kind=ViolationKind.SCHEMA_VIOLATION,
                code="STR-6",
                file_path=file_id,
                message=(
                    "checklist file is missing from the staging area "
                    "(topology divergence, STR-6)"
                ),
            )
        )
    for file_id in sorted(staged - expected):
        violations.append(
            Violation(
                kind=ViolationKind.SCHEMA_VIOLATION,
                code="STR-6",
                file_path=file_id,
                message=(
                    "staged roster file is not in the migration checklist "
                    "(topology divergence, STR-6)"
                ),
            )
        )
    return violations


def activate(staging_dir: str, roster_root: str) -> ActivateResult:
    """Validation-gated batch activation of the staged roster (ADR-302, MIG-3).

    The gate has three parts and any failure refuses activation, leaving the
    live roster untouched:

    1. Every file in the checklist is ``validated`` (a ``migrated`` or
       ``pending`` row blocks — TC-MIG-3-02).
    2. The staged roster-file set matches the checklist set exactly (STR-6
       topology preservation).
    3. ``validate_roster`` over the staging directory returns no blocking
       violation.

    On a passing gate, ``activate`` copies every live file it is about to
    replace into ``<staging_dir>/backup/`` (created here, no caller parameter)
    and then replaces every live file from staging in one ``os.replace``-per-
    file batch. Index regeneration is the caller's closing step, not
    ``activate``'s (SR-P33-C04c-1).

    Raises ``FileNotFoundError`` if the staging area carries no migration
    checklist — a caller error, surfaced loudly (the ``migrate_file``
    precedent). A failed *gate* is an expected outcome and is *returned*, not
    raised. A failed *batch swap* (an ``os.replace`` ``OSError`` part way
    through) is different — it leaves the live roster half-migrated, so it
    raises ``RuntimeError`` with a message naming the backup and ``restore``;
    the backup is intact (it is written before the first swap), so recovery is
    always possible.
    """
    checklist_path = _checklist_path(staging_dir)
    if not checklist_path.is_file():
        raise FileNotFoundError(
            f"no migration checklist in the staging area: {checklist_path}"
        )
    checklist = read_checklist(staging_dir)
    if not checklist:
        return ActivateResult(
            status="refused",
            violations=(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code="MIG-3",
                    file_path=str(checklist_path),
                    message="migration checklist is empty — nothing to activate",
                ),
            ),
        )

    # Gate 1 — every checklist row must be `validated`.
    unvalidated = tuple(
        Violation(
            kind=ViolationKind.SCHEMA_VIOLATION,
            code="MIG-3",
            file_path=file_id,
            message=(
                f"file is not validated (status={state}); the activation "
                "gate refuses until every file is validated"
            ),
        )
        for file_id, state in checklist.items()
        if state != "validated"
    )
    if unvalidated:
        return ActivateResult(status="refused", violations=unvalidated)

    # Gate 2 — STR-6 topology preservation.
    topology = _topology_violations(staging_dir, checklist)
    if topology:
        return ActivateResult(status="refused", violations=tuple(topology))

    # Gate 3 — whole-roster validation over the staged files. validate_roster
    # returns the ADR-304 two-tuple (blocking Violations, non-blocking
    # CollisionAdvisories); the activation gate blocks on element 0 only — a
    # VAL-3 alias-collision advisory is reported, never a refusal. Every
    # scaffolding Violation in element 0 blocks (closed two-kind model).
    staged_violations, _staged_advisories = validate_roster(staging_dir)
    if staged_violations:
        return ActivateResult(status="refused", violations=staged_violations)

    # Backup — copy every live file about to be replaced (ADR-302). A file-id
    # with no live counterpart (an STR-7 first-creation index would be one;
    # checklist files always have a live counterpart) is simply not backed up.
    backup_root = Path(staging_dir) / BACKUP_DIRNAME
    for file_id in checklist:
        live = Path(roster_root) / file_id
        if live.is_file():
            dest = backup_root / file_id
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(live, dest)

    # Batch swap — one `os.replace` per file, atomic per file (ADR-302). The
    # *batch* is not atomic: if a swap fails part way through, the live roster
    # is half-migrated. The backup populated above is the recovery source — a
    # mid-batch failure raises with a message naming `restore` so the caller
    # is never left with a silently half-migrated roster and no recovery path
    # (McConnell — fail loud; ADR-302 — reversibility is a designed mechanism).
    swapped = 0
    for file_id in checklist:
        staged = Path(staging_dir) / file_id
        live = Path(roster_root) / file_id
        try:
            live.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged, live)
        except OSError as exc:
            raise RuntimeError(
                f"batch swap failed at {file_id} after replacing {swapped} "
                "file(s) — the live roster is half-migrated. Roll it back with "
                f"`restore` from the backup at {backup_root}: {exc}"
            ) from exc
        swapped += 1

    return ActivateResult(status="activated", violations=())


def restore(staging_dir: str, roster_root: str) -> RestoreResult:
    """Roll a completed activation back from the backup (ADR-302, TC-MIG-3-03).

    Copies every file under ``<staging_dir>/backup/`` back over the live
    roster, mirroring relative paths. The backup is the recovery source
    ``activate`` populated immediately before its batch swap.

    A multi-file restore is not atomic (``shutil.copy2`` is per-file). On a
    partial restore — an exception part way through — ``restore`` returns
    ``status="failed"``, ``restored_files`` carrying the paths copied back
    *before* the failure, and ``failure_reason`` naming the file that failed.
    An absent backup directory is itself a ``"failed"`` outcome.
    """
    backup_root = Path(staging_dir) / BACKUP_DIRNAME
    if not backup_root.is_dir():
        return RestoreResult(
            status="failed",
            restored_files=(),
            failure_reason=f"no backup directory to restore from: {backup_root}",
        )

    restored: list[str] = []
    for backup_file in sorted(backup_root.rglob("*.md")):
        rel = backup_file.relative_to(backup_root)
        live = Path(roster_root) / rel
        try:
            live.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_file, live)
        except OSError as exc:
            return RestoreResult(
                status="failed",
                restored_files=tuple(restored),
                failure_reason=f"failed to restore {rel.as_posix()}: {exc}",
            )
        restored.append(str(live))

    return RestoreResult(
        status="restored", restored_files=tuple(restored), failure_reason=None
    )


# --- CLI (roster_migrate_cli — wiring chunk P33-C04c) ---------------------


def _cli_relative_file_ids(roster_root: str) -> tuple[str, ...]:
    """The roster files under ``roster_root`` as roster-root-relative posix
    paths — the seed set for the dry-run checklist."""
    root = Path(roster_root).resolve()
    return tuple(
        Path(p).resolve().relative_to(root).as_posix()
        for p in roster_file_paths(roster_root)
    )


def _run_dry_run(roster_root: str, staging: str | None) -> int:
    """`dry-run` subcommand: seed a `pending` checklist for the live roster and
    run the reconciliation audit. The live roster is never written."""
    if not Path(roster_root).is_dir():
        print(
            f"[error] roster root is not a directory: {roster_root}",
            file=sys.stderr,
        )
        return 2
    staging_dir = staging or tempfile.mkdtemp(prefix="roster-migrate-dryrun-")
    file_ids = _cli_relative_file_ids(roster_root)
    try:
        init_checklist(staging_dir, file_ids)
    except FileExistsError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2
    index_paths = tuple(
        t.index_path
        for t in index_targets(roster_root)
        if Path(t.index_path).is_file()
    )
    discrepancies = run_reconciliation_audit(roster_root, index_paths)

    print(
        f"Migration dry-run: checklist seeded with {len(file_ids)} roster "
        f"file(s), all pending ({_checklist_path(staging_dir)})."
    )
    for file_id in file_ids:
        print(f"  pending  {file_id}")
    print(f"Reconciliation audit: {len(discrepancies)} discrepancy(ies).")
    for record in discrepancies:
        print(f"  {record.direction}: {record.path}")
    return 0


def _run_activate(roster_root: str, staging_dir: str) -> int:
    """`activate` subcommand: gated batch activation, then regenerate the live
    indexes (the orchestrator's closing step — SR-P33-C04c-1)."""
    try:
        result = activate(staging_dir, roster_root)
    except (FileNotFoundError, NotADirectoryError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        # A mid-batch swap failure — the live roster is half-migrated. The
        # message already names `restore` and the backup path; surface it and
        # exit non-zero (not exit 2 — this is not a caller error, the roster
        # state has changed and needs the documented rollback).
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    if result.status == "refused":
        print(
            f"Activation refused: {len(result.violations)} blocking "
            "violation(s); the live roster is untouched.",
            file=sys.stderr,
        )
        for v in result.violations:
            print(f"  [{v.code}] {v.file_path}: {v.message}", file=sys.stderr)
        return 1

    written = regenerate_all(roster_root)
    print(
        f"Activation complete: the live roster is migrated and "
        f"{len(written)} index file(s) regenerated."
    )
    return 0


def _run_restore(roster_root: str, staging_dir: str) -> int:
    """`restore` subcommand: roll a completed activation back from backup."""
    result = restore(staging_dir, roster_root)
    if result.status == "failed":
        print(f"Restore failed: {result.failure_reason}", file=sys.stderr)
        print(
            f"  {len(result.restored_files)} file(s) were restored before "
            "the failure.",
            file=sys.stderr,
        )
        return 1
    print(
        f"Restore complete: {len(result.restored_files)} file(s) rolled back "
        "to their pre-activation content."
    )
    return 0


def roster_migrate_cli(argv: list[str]) -> int:
    """The user-facing roster-migration command (wiring chunk P33-C04c).

    Three subcommands — the interactive transform pass itself cannot run from a
    plain CLI (ADR-303: per-expert alias confirmation needs ``AskUserQuestion``,
    not a Python callable), so the CLI's runnable surface is the non-interactive
    steps:

    - ``dry-run <roster_root> [--staging DIR]`` — preview: seed a `pending`
      checklist for the live roster and run the reconciliation audit. Exit 0.
    - ``activate <roster_root> <staging_dir>`` — gated batch activation of a
      staged roster, then live-index regeneration. Exit 0 on activation, 1 on a
      refused gate *or* a mid-batch swap failure (the message names ``restore``
      for rollback), 2 on a caller error (missing checklist / bad root).
    - ``restore <roster_root> <staging_dir>`` — roll a completed activation
      back from backup. Exit 0 on restore, 1 on a (partial) failure.

    The CLI argument contract is a build-session decision — migration §5 names
    no ``roster_migrate_cli`` signature (SR-P33-C04c-2).
    """
    parser = argparse.ArgumentParser(
        prog="roster-migrate",
        description=(
            "Roster migration tool — dry-run preview, gated activation, and "
            "backup restore for the three-tier roster (MIG-3, ADR-302)."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_dry = sub.add_parser(
        "dry-run", help="seed a pending checklist + run the reconciliation audit"
    )
    p_dry.add_argument("roster_root", help="the live roster directory")
    p_dry.add_argument(
        "--staging",
        help="staging directory for the seeded checklist (default: a temp dir)",
    )

    p_act = sub.add_parser(
        "activate", help="gated batch activation of a staged roster"
    )
    p_act.add_argument("roster_root", help="the live roster directory")
    p_act.add_argument("staging_dir", help="the staging directory to activate")

    p_res = sub.add_parser(
        "restore", help="roll a completed activation back from its backup"
    )
    p_res.add_argument("roster_root", help="the live roster directory")
    p_res.add_argument("staging_dir", help="the staging directory holding the backup")

    args = parser.parse_args(argv)

    if args.command == "dry-run":
        return _run_dry_run(args.roster_root, args.staging)
    if args.command == "activate":
        return _run_activate(args.roster_root, args.staging_dir)
    if args.command == "restore":
        return _run_restore(args.roster_root, args.staging_dir)
    # Unreachable — argparse's `required=True` rejects any other subcommand
    # before this point; the explicit guard means a future fourth subcommand
    # is not silently routed to `restore` (McConnell — no implicit fallthrough).
    raise AssertionError(f"unhandled subcommand: {args.command}")


if __name__ == "__main__":
    sys.exit(roster_migrate_cli(sys.argv[1:]))
