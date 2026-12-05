"""Structural validator for the GVM expert roster format.

`validate_file` is the single-file structural-validation entry point — the
gate-enforcement hook's NFR-1 hot path (schema ADR-104). `validate_cli` is a
thin command-line wrapper over it.

P30-C03 built the walking skeleton (MVP-1): the parse step plus the per-entry
**required-field** schema checks. **P31-C01** completes `validate_file` with the
remaining single-file structural checks (schema §4.5):

- the file-level `---` metadata block — presence, required fields, malformed
  lines, the `tier` vocabulary, and the `activation-signal` tier rule (STR-1);
- score-table canonical column sets on a primary entry (SCH-6);
- `score-tables-ref` syntax + ADR-106 path-traversal containment — the VAL-2
  `[SECURITY]` surface — and the primary-vs-secondary score-table rule (SCH-7);
- the `### Role` slot, present and non-empty (SCH-8).

`validate_roster` is the whole-roster entry point: it runs the per-file
checks on every file, then the cross-file checks. **P31-C02** added
canonical-name uniqueness (SCH-1) and `score-tables-ref` cross-reference
resolution (VAL-2). **P32-C02** wires the ADR-204 collision checks — alias
collision (VAL-3) and preferred-form collision (CIT-6) — via
`_citation_resolver.detect_collisions`. **P33-C02** wires VAL-4 index-vs-source
divergence via `_roster_index.generate_index` (`_check_index_divergence`); no
deferred seams remain. **P33-C03** adds `roster_file_paths` (the shared
roster-file enumeration) and `find_primary_entry` (the `validate_roster`-grade
duplicate scan consumed by `_roster_add.add_expert`). **P36-C01** rewrites
`roster_file_paths` to enumerate by tier membership — the named Tier-1 root
file plus the `domain/`/`stack/`/`industry/` members — never a directory glob
(schema ADR-109 / STR-8). Python 3 stdlib only (cross-cutting ADR-001).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

from _citation_resolver import detect_collisions
from _format_scaffold import Violation, ViolationKind, archive_and_start_fresh
from _roster_index import MARKER_BEGIN, MARKER_END, generate_index, index_targets
from _roster_parser import parse
from _roster_schema import (
    CLASSIFICATION_VALUES,
    ENTRY_CONDITIONAL_FIELD,
    ENTRY_LIST_FIELDS,
    ENTRY_REQUIRED_FIELDS,
    EXPERT_SCORE_COLUMNS,
    INDEX_GUIDANCE_SLOT,
    INDEXED_TIER_VALUES,
    PREAMBLE_SLOT,
    SOURCE_WORK_SLOT,
    TIER_1_ROOT_FILENAME,
    TIER_1_VALUE,
    TIER_SUBDIRECTORIES,
    TIER_VALUES,
    WORK_SCORE_COLUMNS,
    CollisionAdvisory,
    ExpertEntry,
    FileMetadata,
    ProseSlotFrame,
    RosterFile,
    heading_anchor_slug,
)

#: Greppable requirement code per required field (cross-cutting ADR-004 ``code``).
_FIELD_CODE: dict[str, str] = {
    "canonical-name": "SCH-1",
    "preferred-citation": "CIT-1",
    "citation-aliases": "SCH-2",
    "tier": "SCH-3",
    "classification": "SCH-4",
    "activation-signals": "SCH-5",
}

#: Greppable codes for violation classes that are not a single missing field.
#: Kept distinct from the per-field `_FIELD_CODE` values (cross-cutting ADR-004:
#: `code` is a stable greppable tag) so a consumer can grep one violation class
#: without catching another. The P31-C01 codes (`STR-1`, `SCH-6`, `SCH-7`,
#: `VAL-2`, `SCH-8`) continue the requirement-ID-as-`code` convention.
_CODE_NO_BLOCK: str = "SCH-NOBLOCK"
_CODE_MALFORMED_LINE: str = "SCH-PARSE"
_CODE_FILE_METADATA: str = "STR-1"
_CODE_SCORE_COLUMNS: str = "SCH-6"
_CODE_REF: str = "SCH-7"
_CODE_PATH_TRAVERSAL: str = "VAL-2"
_CODE_ROLE: str = "SCH-8"
_CODE_SCORE_CARDINALITY: str = "SCH-10"

# `_FIELD_CODE` must name a code for every required field. A schema evolution
# that adds a field to `ENTRY_REQUIRED_FIELDS` (a different module) without
# updating this map would otherwise turn a missing-field check into a
# `KeyError`, breaking `validate_file`'s no-raise contract (schema §5). This
# is an explicit `raise`, not an `assert` — the guard must hold even under
# `python -O`, where `assert` is stripped.
if frozenset(_FIELD_CODE) != frozenset(ENTRY_REQUIRED_FIELDS):
    raise RuntimeError(
        "_FIELD_CODE must cover exactly ENTRY_REQUIRED_FIELDS — update it "
        "when a required field is added or removed"
    )


def _sv(code: str, path: str, location: str, message: str) -> Violation:
    """Construct a ``schema_violation`` scaffolding :class:`Violation` — the
    kind every roster structural check emits (ADR-304 — the roster adopts the
    shared two-kind violation model)."""
    return Violation(
        kind=ViolationKind.SCHEMA_VIOLATION,
        code=code,
        file_path=path,
        location=location,
        message=message,
    )


def _frame_violation(
    slot: ProseSlotFrame, text: str, path: str, location: str
) -> Violation | None:
    """Check one roster prose slot's *frame* (roster-format ADR-305, R2-RST-3).

    A prose slot, when it carries non-blank content, must LEAD with its frame
    marker (``slot.frame_pattern`` — a ``# <title>`` H1, a ``**Source:**``
    marker). A non-blank slot whose first non-blank line does not match the
    marker is *unframed free text* — the audit `gap` P38-C10 closes — and
    yields one ``schema_violation`` carrying ``slot.code`` (``R2-RST-3``). An
    empty slot is clean: there is no free text to misframe.

    The slot *body* is never inspected — only the frame (audit §2/§5: the prose
    beneath the marker is unconstrained free text).
    """
    stripped = text.strip()
    if not stripped:
        return None
    first_line = stripped.splitlines()[0]
    if slot.frame_pattern.match(first_line):
        return None
    return _sv(
        slot.code,
        path,
        location,
        f"unframed {slot.name} in '{path}': {slot.message}",
    )


def validate_file(
    path: str | os.PathLike[str],
    roster_root: str | os.PathLike[str] | None = None,
) -> tuple[Violation, ...]:
    """Validate one roster file's structure (schema ADR-104, §4.5).

    Returns a tuple of scaffolding :class:`Violation` — empty when the file is
    clean. This is the R2-PAT-6 / ADR-002 uniform gate-enforcement seam; the
    signature accepts a single positional ``path`` like the calibration and
    stubs-v2 seams, so a polymorphic gate-enforcement dispatcher can call any
    format's ``validate_file(path)`` without special-casing the roster.

    ``roster_root`` is the roster root directory: the ADR-106 path-traversal
    containment check resolves each ``score-tables-ref`` file part relative to
    it and rejects any path that escapes it. When omitted, it defaults to
    ``Path(path).parent`` — the canonical single-file behaviour that mirrors
    the CLI's existing derivation. Callers performing a multi-file roster
    validation must supply ``roster_root`` explicitly.

    Never raises on a validation failure; failures are returned as violations.
    A nonexistent ``path`` raises ``FileNotFoundError`` (propagated from
    ``parse``) — that is a programmer error, not a validation outcome.
    """
    path = str(path)
    if roster_root is None:
        roster_root = str(Path(path).parent)
    else:
        roster_root = str(roster_root)
    result = parse(path)
    if not result.ok:
        # A file that did not parse yields exactly one `unparseable`
        # violation — no field-level checks run on it (schema ADR-105).
        return (
            Violation(
                kind=ViolationKind.UNPARSEABLE,
                code="VAL-1",
                file_path=path,
                message=result.error or "file could not be parsed",
            ),
        )

    if result.roster_file is None:
        # Unreachable — `result.ok` is True here, which is defined as
        # `roster_file is not None`. Explicit (not `assert`, which `-O`
        # strips) so the no-raise contract holds under every interpreter flag.
        return ()

    return tuple(_check_parsed(result.roster_file, path, roster_root))


def _check_parsed(
    roster_file: RosterFile, path: str, roster_root: str
) -> list[Violation]:
    """Run the single-file structural checks over an already-parsed roster
    file — the file-metadata block plus every per-entry check.

    Factored out of ``validate_file`` so ``validate_roster`` can parse each
    file exactly once and run the same per-file checks against the parsed
    structure (schema §4.5 — ``validate_roster`` does not re-read files per
    check). ``validate_file``'s observable behaviour is unchanged.
    """
    violations: list[Violation] = list(
        _check_file_metadata(roster_file.metadata, path)
    )
    # R2-RST-3 — the file-preamble prose-slot frame (roster-format ADR-305,
    # P38-C10): a non-blank preamble must lead with a `# <title>` H1.
    preamble_violation = _frame_violation(PREAMBLE_SLOT, roster_file.preamble, path, "")
    if preamble_violation is not None:
        violations.append(preamble_violation)
    for entry in roster_file.entries:
        violations.extend(_check_entry(entry, path, roster_root))
    return violations


def roster_file_paths(roster_root: str) -> tuple[str, ...]:
    """Enumerate the roster files under ``roster_root`` by **tier membership**
    (schema ADR-109 / STR-8).

    A roster file is defined by what it *is* — a tier member — not by where it
    sits. The set is exactly:

    - the named **Tier-1 root file** (``_roster_schema.TIER_1_ROOT_FILENAME``),
      when it exists at the roster root; plus
    - every ``*.md`` directly within each **tier subdirectory**
      (``_roster_schema.TIER_SUBDIRECTORIES`` — ``domain/``, ``stack/``,
      ``industry/``).

    Everything else co-located at the roster root — methodology references,
    design-system shells, rule files, the three generated index files, the
    migration checklist — is **not** a roster file and is never enumerated.
    Because enumeration is by *inclusion*, a co-located non-roster ``.md``
    cannot leak in. The earlier exclusion-glob (``rglob("*.md")`` minus a fixed
    exclusion list) wrongly enumerated every such document — STR-8, surfaced by
    the P34-C02 live-roster dry-run that seeded ~19 non-roster files.

    This is the **single** roster-file enumeration: :func:`validate_roster`,
    :func:`find_primary_entry` (the ``add_expert`` duplicate scan), and
    ``_roster_migrate`` all consume it. It works identically on the live roster
    root and on a migration staging directory — the staging area mirrors the
    roster layout (schema §5), so its ``backup/`` subtree and checklist file,
    being neither the Tier-1 file nor a tier subdirectory, fall outside the set
    structurally, with no explicit exclusion rule.

    The per-tier glob is **non-recursive** — roster files are flat within each
    tier directory, the layout ``_roster_index.index_targets`` discovers (also
    a non-recursive ``glob``). A missing tier subdirectory contributes nothing
    and is not an error. Results are sorted lexicographically by full path so
    ``validate_roster``'s per-file violation order is deterministic. Pure —
    reads no file content.
    """
    root = Path(roster_root)
    paths: list[str] = []
    tier_1_file = root / TIER_1_ROOT_FILENAME
    if tier_1_file.is_file():
        paths.append(str(tier_1_file))
    for subdir in TIER_SUBDIRECTORIES:
        tier_dir = root / subdir
        if tier_dir.is_dir():
            paths.extend(str(p) for p in tier_dir.glob("*.md"))
    return tuple(sorted(paths))


def find_primary_entry(roster_root: str, canonical_name: str) -> str | None:
    """Return the path of the roster file holding the existing **primary**
    entry whose ``canonical-name`` equals ``canonical_name``, or ``None``.

    The ``validate_roster``-grade duplicate scan that ``add_expert`` (P33-C03,
    VAL-9, migration ADR-305) runs before any write. It enumerates via
    :func:`roster_file_paths`, parses each file, and scans **primary** entries
    only — an entry carrying ``score-tables-ref`` is a secondary
    cross-reference, not the primary, so it is not the duplicate target. This
    mirrors :func:`_check_canonical_name_uniqueness`, which counts primary
    entries only. An unparseable file is skipped — a canonical name cannot be
    extracted from it, and the cross-file uniqueness check likewise scans only
    successfully-parsed files.
    """
    for path in roster_file_paths(roster_root):
        result = parse(path)
        if not result.ok or result.roster_file is None:
            continue
        for entry in result.roster_file.entries:
            if ENTRY_CONDITIONAL_FIELD in entry.fields:
                continue  # secondary entry — a cross-reference, not a primary
            if entry.fields.get("canonical-name") == canonical_name:
                return path
    return None


def validate_roster(
    roster_root: str,
) -> tuple[tuple[Violation, ...], tuple[CollisionAdvisory, ...]]:
    """Validate a whole roster directory (schema ADR-104, §4.5, §5).

    Enumerates the roster files under ``roster_root`` via
    :func:`roster_file_paths` (tier membership, ADR-109 — the generated index
    files and other co-located non-roster documents are not tier members and
    are never enumerated), runs the single-file structural checks on each
    (via :func:`_check_parsed`), then runs the structural **cross-file**
    checks: ``canonical-name`` uniqueness (SCH-1) and ``score-tables-ref``
    cross-reference resolution (VAL-2).

    The collision checks — VAL-3 alias-collision and CIT-6 preferred-form
    collision — are delegated to ``_citation_resolver.detect_collisions`` over
    the roster's flattened entries (P32-C02). VAL-4 index divergence is
    delegated to ``_check_index_divergence``, which regenerates each index via
    ``_roster_index.generate_index`` and compares it to the on-disk content
    (P33-C02).

    **Return shape (ADR-304).** ``validate_roster`` returns the two-tuple
    ``(blocking_violations, collision_advisories)``: element 0 is the blocking
    scaffolding :class:`Violation` tuple (the per-file structural checks,
    SCH-1, VAL-2, VAL-4, and the blocking CIT-6 preferred-form collision);
    element 1 is the non-blocking :class:`CollisionAdvisory` tuple (the VAL-3
    alias collisions). Gate-enforcement blocks on element 0; element 1 is
    reported, never blocks. ``validate_roster`` is not the gate-enforcement
    seam (``validate_file`` is), so this return-shape change does not touch the
    seam contract.

    A ``roster_root`` that is not an existing directory is a programmer error
    (the §5 ``validate_file`` ``FileNotFoundError`` precedent) — it raises
    ``NotADirectoryError`` rather than being silently treated as an empty
    roster.
    """
    root = Path(roster_root)
    if not root.is_dir():
        raise NotADirectoryError(f"roster root is not a directory: {roster_root}")

    violations: list[Violation] = []
    parsed: list[tuple[str, RosterFile]] = []
    for path_str in roster_file_paths(roster_root):
        result = parse(path_str)
        if not result.ok:
            violations.append(
                Violation(
                    kind=ViolationKind.UNPARSEABLE,
                    code="VAL-1",
                    file_path=path_str,
                    message=result.error or "file could not be parsed",
                )
            )
            continue
        if result.roster_file is None:
            continue  # unreachable — `result.ok` implies `roster_file`
        violations.extend(_check_parsed(result.roster_file, path_str, roster_root))
        parsed.append((path_str, result.roster_file))

    violations.extend(_check_canonical_name_uniqueness(parsed))
    violations.extend(_check_cross_references(parsed, roster_root))
    # VAL-3 alias-collision + CIT-6 preferred-form collision (ADR-204/ADR-304) —
    # run over every parsed entry across the whole roster. detect_collisions
    # takes tuple[ExpertEntry] (citation §5), so flatten the per-file parsed
    # set. It returns the two-tuple (blocking CIT-6 Violations, non-blocking
    # VAL-3 advisories): CIT-6 joins the blocking channel, VAL-3 the advisory
    # channel.
    all_entries = tuple(
        entry for _, roster_file in parsed for entry in roster_file.entries
    )
    collision_violations, collision_advisories = detect_collisions(all_entries)
    violations.extend(collision_violations)
    # VAL-4 index-vs-source divergence (schema ADR-107) — wired P33-C02.
    violations.extend(_check_index_divergence(roster_root))
    # R2-RST-3 index-guidance prose-slot frame (roster-format ADR-305) — P38-C10.
    violations.extend(_check_index_guidance_frames(roster_root))
    return tuple(violations), tuple(collision_advisories)


def _check_index_guidance_frames(roster_root: str) -> list[Violation]:
    """R2-RST-3 (roster-format ADR-305, audit §5, P38-C10): an index file's
    hand-authored guidance prose must be FRAMED — led by a ``# <title>`` H1
    and positioned BEFORE the generated-table marker block.

    For each on-disk index, the guidance prose is the content before
    ``MARKER_BEGIN``; a non-blank region not led by a ``# `` H1 is unframed
    free text. Non-blank content after ``MARKER_END`` is guidance prose in the
    wrong position. An index that does not exist, has no markers, or carries a
    malformed marker pair is skipped here — ``_check_index_divergence`` (VAL-4)
    owns the malformed-marker finding, and a marker-relative frame check cannot
    run without a locatable marker block.
    """
    violations: list[Violation] = []
    for target in index_targets(roster_root):
        content = target.current_index
        if content is None:
            continue
        if content.count(MARKER_BEGIN) != 1 or content.count(MARKER_END) != 1:
            continue  # absent / malformed markers — VAL-4's finding, not this
        begin_idx = content.index(MARKER_BEGIN)
        end_idx = content.index(MARKER_END)
        if end_idx < begin_idx:
            continue  # reverse-order markers — VAL-4's finding
        before = content[:begin_idx]
        after = content[end_idx + len(MARKER_END) :]
        guidance_violation = _frame_violation(
            INDEX_GUIDANCE_SLOT, before, target.index_path, ""
        )
        if guidance_violation is not None:
            violations.append(guidance_violation)
        if after.strip():
            violations.append(
                _sv(
                    INDEX_GUIDANCE_SLOT.code,
                    target.index_path,
                    "",
                    f"misplaced index guidance prose in '{target.index_path}': "
                    "hand-authored prose appears after the generated-table "
                    "marker block — index guidance prose belongs before it",
                )
            )
    return violations


def _check_index_divergence(roster_root: str) -> list[Violation]:
    """VAL-4 (schema ADR-107): each on-disk index must match per-file source.

    For each index, regenerates the content with the same
    ``_roster_index.generate_index`` the generator uses — so VAL-4 cannot drift
    against its own output — and compares it to the on-disk content. A
    divergence, or a malformed marker pair on the on-disk index, is a blocking
    ``schema_violation`` with code ``VAL-4``. An index file that does not exist
    yet (STR-7 first creation) yields no violation: VAL-4 is a comparison check
    and there is nothing on disk to compare against.
    """
    violations: list[Violation] = []
    for target in index_targets(roster_root):
        if target.current_index is None:
            # VAL-4 is a comparison check — with no on-disk index there is
            # nothing to compare. Skip before regenerating (avoids parsing
            # every roster file for a result that would be discarded).
            continue
        try:
            regenerated = generate_index(
                target.tier, target.roster_files, target.current_index
            )
        except ValueError as exc:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code="VAL-4",
                    file_path=target.index_path,
                    message=f"index malformed, cannot verify: {exc}",
                )
            )
            continue
        if target.current_index != regenerated:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code="VAL-4",
                    file_path=target.index_path,
                    message=(
                        "index divergence: on-disk index does not match the "
                        "table regenerated from per-file source"
                    ),
                )
            )
    return violations


def _check_canonical_name_uniqueness(
    parsed: list[tuple[str, RosterFile]],
) -> list[Violation]:
    """SCH-1 — a `canonical-name` may back at most one **primary** entry across
    the whole roster.

    A multi-file expert legitimately repeats its `canonical-name`: one primary
    entry plus one or more secondary entries that cross-reference it (SCH-7).
    So the duplicate check counts **primary** entries only (those with no
    `score-tables-ref`) — two primary entries sharing a name is the genuine
    SCH-1 collision; a primary-plus-secondary repeat is the valid multi-file
    case. (See the P31-C02 handover: this reconciles the flat SCH-1 "unique
    across the roster" wording with the SCH-7 multi-file design.)
    """
    primary_sites: dict[str, list[tuple[str, str]]] = {}
    for path, roster_file in parsed:
        for entry in roster_file.entries:
            if ENTRY_CONDITIONAL_FIELD in entry.fields:
                continue  # secondary entry — a cross-reference, not a primary
            name = entry.fields.get("canonical-name")
            if isinstance(name, str) and name:
                primary_sites.setdefault(name, []).append((path, entry.display_heading))

    out: list[Violation] = []
    for name, sites in primary_sites.items():
        if len(sites) > 1:
            where = "; ".join(f"{p} ('{loc}')" for p, loc in sites)
            out.append(
                _sv(
                    "SCH-1",
                    sites[0][0],
                    sites[0][1],
                    f"duplicate canonical-name '{name}' — declared by "
                    f"{len(sites)} primary entries: {where}",
                )
            )
    return out


def _check_cross_references(
    parsed: list[tuple[str, RosterFile]], roster_root: str
) -> list[Violation]:
    """VAL-2 (cross-file half) — every `score-tables-ref` resolves to a real
    `##` heading anchor in its target file.

    The per-file pass (`_check_ref_value`) has already rejected refs that are
    malformed or escape the roster root; only refs that passed those checks
    reach resolution, so a defect is reported once, not twice.
    """
    root = Path(roster_root).resolve()
    # Index parsed files by their resolved absolute path for target lookup.
    by_resolved: dict[str, RosterFile] = {
        str(Path(path).resolve()): roster_file for path, roster_file in parsed
    }

    out: list[Violation] = []
    for path, roster_file in parsed:
        for entry in roster_file.entries:
            ref = entry.fields.get(ENTRY_CONDITIONAL_FIELD)
            if not isinstance(ref, str):
                continue
            before, sep, anchor = ref.partition("#")
            if sep == "" or before == "" or anchor == "" or "#" in anchor:
                continue  # malformed syntax — already flagged by the per-file pass
            if not _path_contained(before, roster_root):
                continue  # path traversal — already flagged by the per-file pass

            target = by_resolved.get(str((root / before).resolve()))
            if target is None:
                out.append(
                    _sv(
                        _CODE_PATH_TRAVERSAL,
                        path,
                        entry.display_heading,
                        f"unresolved cross-reference: {ref} — target file not "
                        f"found or did not parse under the roster root",
                    )
                )
                continue
            slugs = {heading_anchor_slug(e.display_heading) for e in target.entries}
            if anchor not in slugs:
                out.append(
                    _sv(
                        _CODE_PATH_TRAVERSAL,
                        path,
                        entry.display_heading,
                        f"unresolved cross-reference: {ref} — no heading in the "
                        f"target file has the anchor '{anchor}'",
                    )
                )
    return out


def _check_file_metadata(metadata: FileMetadata, path: str) -> list[Violation]:
    """Validate the file-level `---` metadata block (STR-1, schema §4.4).

    An absent block is a ``schema_violation``, not ``unparseable`` — the file
    parsed; it just lacks the block (ADR-105). The violations are whole-file:
    ``location`` is empty.
    """
    if not metadata.present:
        return [
            _sv(
                _CODE_FILE_METADATA,
                path,
                "",
                f"file-level metadata block missing in '{path}'",
            )
        ]

    out: list[Violation] = []

    # A frontmatter line that matched no `key: "value"` form — captured by the
    # parser, reported here (never silently skipped).
    for line in metadata.malformed_lines:
        out.append(
            _sv(
                _CODE_FILE_METADATA,
                path,
                "",
                f"malformed file-metadata line in '{path}': {line.strip()}",
            )
        )

    # FILE_REQUIRED_FIELDS = (tier, file-id): both required when present.
    if not metadata.tier:
        out.append(
            _sv(
                _CODE_FILE_METADATA,
                path,
                "",
                f"required file-metadata field 'tier' missing in '{path}'",
            )
        )
    if not metadata.file_id:
        out.append(
            _sv(
                _CODE_FILE_METADATA,
                path,
                "",
                f"required file-metadata field 'file-id' missing in '{path}'",
            )
        )

    # `tier` vocabulary, then the `activation-signal` tier rule. The rule is
    # only meaningful against a valid tier — a missing or out-of-vocabulary
    # tier already has its own finding, so we do not also emit a spurious
    # activation-signal finding off a garbage tier (Fagan: every path defined).
    if metadata.tier and metadata.tier not in TIER_VALUES:
        out.append(
            _sv(
                _CODE_FILE_METADATA,
                path,
                "",
                f"file-metadata tier value '{metadata.tier}' in '{path}' is "
                f"not one of {list(TIER_VALUES)}",
            )
        )
    elif metadata.tier:
        # `activation_signal` is "" when the field is absent. A present but
        # empty-valued field cannot be distinguished from absent at the
        # parser's current granularity — see the P31-C01 handover note.
        has_signal = metadata.activation_signal != ""
        if metadata.tier == TIER_1_VALUE and has_signal:
            out.append(
                _sv(
                    _CODE_FILE_METADATA,
                    path,
                    "",
                    f"activation-signal not permitted on a Tier 1 file '{path}'",
                )
            )
        elif metadata.tier in INDEXED_TIER_VALUES and not has_signal:
            out.append(
                _sv(
                    _CODE_FILE_METADATA,
                    path,
                    "",
                    f"required file-metadata field 'activation-signal' "
                    f"missing on Tier {metadata.tier} file '{path}'",
                )
            )

    return out


def _check_entry(
    entry: ExpertEntry, path: str, roster_root: str
) -> list[Violation]:
    """Run the per-entry structural schema checks on one parsed entry —
    required fields (P30-C03), score tables / `score-tables-ref` (SCH-6/SCH-7/
    VAL-2), and the `### Role` slot (SCH-8)."""
    loc = entry.display_heading

    def violation(code: str, message: str) -> Violation:
        return _sv(code, path, loc, message)

    # No roster-entry block at all — there are no fields to check further. The
    # score-table / Role checks below also depend on the block, so a no-block
    # entry yields exactly this one violation.
    if not entry.metadata_present:
        return [violation(_CODE_NO_BLOCK, f"entry '{loc}' has no roster-entry block")]

    out: list[Violation] = []

    # A line that matched neither ADR-102 value form (ADR-102: never silently
    # skipped — the parser captured it, the validator reports it).
    for line in entry.malformed_lines:
        out.append(
            violation(
                _CODE_MALFORMED_LINE,
                f"malformed metadata line in entry '{loc}': {line.strip()}",
            )
        )

    # Required-field presence and shape (a list field must parse to a tuple,
    # a scalar field to a str).
    for field in ENTRY_REQUIRED_FIELDS:
        code = _FIELD_CODE[field]
        if field not in entry.fields:
            out.append(
                violation(code, f"required field '{field}' missing on entry '{loc}'")
            )
            continue
        value = entry.fields[field]
        if field in ENTRY_LIST_FIELDS and not isinstance(value, tuple):
            out.append(
                violation(
                    code,
                    f"field '{field}' on entry '{loc}' must be an inline list",
                )
            )
        elif field not in ENTRY_LIST_FIELDS and not isinstance(value, str):
            out.append(
                violation(
                    code,
                    f"field '{field}' on entry '{loc}' must be a quoted scalar",
                )
            )

    out.extend(_check_field_values(entry, loc, violation))
    out.extend(_check_score_tables(entry, loc, path, roster_root))
    out.extend(_check_role(entry, loc, path))
    # R2-RST-3 — the source-work prose-slot frame (roster-format ADR-305,
    # P38-C10): a non-blank source-work slot must lead with a `**Source:**`
    # marker, else it is unframed free text in the entry body.
    source_work_violation = _frame_violation(
        SOURCE_WORK_SLOT, entry.source_work_text, path, loc
    )
    if source_work_violation is not None:
        out.append(source_work_violation)
    return out


def _check_field_values(
    entry: ExpertEntry,
    loc: str,
    violation: Callable[[str, str], Violation],
) -> list[Violation]:
    """Value-level checks on fields that are present and correctly shaped —
    enum vocabularies, non-empty `citation-aliases`, `preferred-citation`
    membership (CIT-1)."""
    out: list[Violation] = []
    fields = entry.fields

    tier = fields.get("tier")
    if isinstance(tier, str) and tier not in TIER_VALUES:
        out.append(
            violation(
                "SCH-3",
                f"tier value '{tier}' on entry '{loc}' is not one of "
                f"{list(TIER_VALUES)}",
            )
        )

    classification = fields.get("classification")
    if isinstance(classification, str) and classification not in CLASSIFICATION_VALUES:
        out.append(
            violation(
                "SCH-4",
                f"classification value '{classification}' on entry '{loc}' "
                f"is not one of {list(CLASSIFICATION_VALUES)}",
            )
        )

    aliases = fields.get("citation-aliases")
    if isinstance(aliases, tuple) and len(aliases) == 0:
        out.append(
            violation("SCH-2", f"citation-aliases must be non-empty on entry '{loc}'")
        )

    preferred = fields.get("preferred-citation")
    if (
        isinstance(preferred, str)
        and isinstance(aliases, tuple)
        and len(aliases) > 0
        and preferred not in aliases
    ):
        out.append(
            violation(
                "CIT-1",
                f"preferred-citation '{preferred}' is not a member of "
                f"citation-aliases on entry '{loc}'",
            )
        )

    return out


def _check_score_tables(
    entry: ExpertEntry, loc: str, path: str, roster_root: str
) -> list[Violation]:
    """SCH-7 / SCH-6 / SCH-10 / VAL-2 — the score-table structure of one entry.

    An entry is **secondary** iff it carries ``score-tables-ref``; otherwise
    **primary** (schema §4.2). A secondary entry references the primary file's
    tables and MUST NOT restate them; a primary entry carries them inline. Each
    table's column set must be canonical (SCH-6, §4.3), and the entry must
    carry exactly one expert-score table and one or more work-score tables —
    the cardinality check (SCH-10, ADR-108). The cardinality check composes
    with the column check: a table matching neither canonical set is a SCH-6
    violation and is not counted toward either cardinality bucket.
    """
    out: list[Violation] = []
    is_secondary = ENTRY_CONDITIONAL_FIELD in entry.fields

    if is_secondary:
        ref = entry.fields[ENTRY_CONDITIONAL_FIELD]
        if not isinstance(ref, str):
            out.append(
                _sv(
                    _CODE_REF,
                    path,
                    loc,
                    f"field '{ENTRY_CONDITIONAL_FIELD}' on entry '{loc}' must "
                    f"be a quoted scalar",
                )
            )
        else:
            out.extend(_check_ref_value(ref, loc, path, roster_root))
        # A secondary entry must not also carry inline tables (SCH-7,
        # TC-SCH-7-02 — duplicated tables on a multi-file expert).
        if entry.score_tables:
            out.append(
                _sv(
                    _CODE_REF,
                    path,
                    loc,
                    f"entry '{loc}' carries 'score-tables-ref' and "
                    f"{len(entry.score_tables)} inline score table(s) — a "
                    f"secondary multi-file entry must carry one or the other, "
                    f"not both (duplicated tables)",
                )
            )
        return out

    # Primary entry: it must carry score tables (neither inline tables nor a
    # `score-tables-ref` is invalid — schema §4.2), and each table's column
    # set must be canonical (SCH-6).
    if not entry.score_tables:
        out.append(
            _sv(
                _CODE_REF,
                path,
                loc,
                f"primary entry '{loc}' has neither inline score tables nor a "
                f"'score-tables-ref' — a primary entry must carry its score "
                f"tables inline",
            )
        )
        return out
    for table in entry.score_tables:
        out.extend(_check_score_table(table.columns, loc, path))

    # SCH-10 cardinality (ADR-108): a primary entry carries exactly one
    # expert-score table and one or more work-score tables — one per cited
    # work. A table is classified by an exact match against a §4.3 canonical
    # column set; a table matching neither is already a SCH-6 violation above
    # and is not counted toward either bucket. The check composes with — does
    # not replace — the column check.
    expert_count = sum(
        1 for t in entry.score_tables if t.columns == EXPERT_SCORE_COLUMNS
    )
    work_count = sum(
        1 for t in entry.score_tables if t.columns == WORK_SCORE_COLUMNS
    )
    if expert_count != 1:
        out.append(
            _sv(
                _CODE_SCORE_CARDINALITY,
                path,
                loc,
                f"primary entry '{loc}' carries {expert_count} expert-score "
                f"tables, expected exactly one",
            )
        )
    if work_count < 1:
        out.append(
            _sv(
                _CODE_SCORE_CARDINALITY,
                path,
                loc,
                f"primary entry '{loc}' carries no work-score table, expected "
                f"at least one — one per cited work",
            )
        )
    return out


def _check_ref_value(
    ref: str, loc: str, path: str, roster_root: str
) -> list[Violation]:
    """Validate one `score-tables-ref` value: ADR-106 path-traversal
    containment first, then `file#anchor` syntax.

    Per ADR-106 the containment check runs **before** any syntax judgement and
    **before any file read** — the file part is everything up to the first
    ``#``. ``validate_file`` never opens the target; anchor *resolution* is a
    `validate_roster` check (P31-C02).
    """
    file_part = ref.split("#", 1)[0]
    if not _path_contained(file_part, roster_root):
        # The whole `ref` value is named in the message (TC-VAL-2-03).
        return [_sv(_CODE_PATH_TRAVERSAL, path, loc, f"path traversal rejected: {ref}")]

    # Syntax: exactly one '#', with a non-empty file part and a non-empty
    # anchor part. Anchor *resolution* against the target file is P31-C02.
    before, sep, after = ref.partition("#")
    if sep == "" or before == "" or after == "" or "#" in after:
        return [
            _sv(
                _CODE_REF,
                path,
                loc,
                f"score-tables-ref '{ref}' on entry '{loc}' is not a valid "
                f"'file#anchor' reference",
            )
        ]
    return []


def _path_contained(file_part: str, roster_root: str) -> bool:
    """True iff ``file_part``, resolved relative to ``roster_root``, stays
    within ``roster_root`` (ADR-106 / OWASP path-traversal containment).

    Both operands are canonicalised with ``Path.resolve`` before the
    containment test so the comparison is canonical-vs-canonical — resolving
    only one side gives false results. ``resolve`` does not read the target
    file, so containment is decided before any file access.

    A path that cannot be canonicalised at all (an embedded NUL, an
    over-length path) is treated as **not contained** — safe by default
    (OWASP: a path that resists canonicalisation is not trusted), and the
    no-raise contract of ``validate_file`` (schema §5) is preserved.
    """
    try:
        root = Path(roster_root).resolve()
        candidate = (root / file_part).resolve()
        candidate.relative_to(root)
    except (ValueError, OSError):
        return False
    return True


def _check_score_table(
    columns: tuple[str, ...], loc: str, path: str
) -> list[Violation]:
    """Check one score table's header columns against the canonical sets
    (SCH-6, schema §4.3). A table that matches neither set exactly is a
    ``schema_violation`` naming the deviation — both non-canonical and missing
    columns."""
    if columns == EXPERT_SCORE_COLUMNS or columns == WORK_SCORE_COLUMNS:
        return []

    # Classify the table by which canonical set it overlaps more — so the
    # message names the right reference set (TC-SCH-6-02 names non-canonical
    # columns against the expert set; TC-SCH-6-04 names the missing column
    # against the work set). A tie defaults to the expert-score set.
    expert_overlap = len(set(columns) & set(EXPERT_SCORE_COLUMNS))
    work_overlap = len(set(columns) & set(WORK_SCORE_COLUMNS))
    if work_overlap > expert_overlap:
        canonical, kind = WORK_SCORE_COLUMNS, "work-score"
    else:
        canonical, kind = EXPERT_SCORE_COLUMNS, "expert-score"

    non_canonical = [c for c in columns if c not in canonical]
    missing = [c for c in canonical if c not in columns]
    detail: list[str] = []
    if non_canonical:
        detail.append(f"non-canonical columns {non_canonical}")
    if missing:
        detail.append(f"missing columns {missing}")

    return [
        _sv(
            _CODE_SCORE_COLUMNS,
            path,
            loc,
            f"{kind} table on entry '{loc}' has a non-canonical column set: "
            + "; ".join(detail),
        )
    ]


def _check_role(entry: ExpertEntry, loc: str, path: str) -> list[Violation]:
    """SCH-8 — the `### Role` slot is present and non-empty on every entry,
    primary and secondary alike (schema §4.2)."""
    if not entry.role_present:
        return [
            _sv(
                _CODE_ROLE,
                path,
                loc,
                f"entry '{loc}' has no '### Role' narrative slot",
            )
        ]
    if entry.role_text.strip() == "":
        return [
            _sv(
                _CODE_ROLE,
                path,
                loc,
                f"entry '{loc}' has an empty '### Role' narrative slot",
            )
        ]
    return []


def validate_cli(argv: list[str]) -> int:
    """Validate a roster file from the command line.

    Prints one line per violation and returns an exit code: ``0`` when the
    file is clean, ``1`` when ``validate_file`` reports any violation. Every
    kind in the scaffolding's closed two-value model blocks (ADR-304), so a
    single-file result is "clean" or "blocked" — there is no non-blocking
    single-file outcome (collision advisories are a whole-roster concern
    surfaced only by ``validate_roster``).
    """
    parser = argparse.ArgumentParser(
        prog="validate-roster",
        description="Validate a GVM expert-roster file's structure.",
    )
    parser.add_argument("path", help="path to the roster file to validate")
    parser.add_argument(
        "--roster-root",
        default=None,
        help="roster root directory (defaults to the file's parent)",
    )
    args = parser.parse_args(argv)

    roster_root = args.roster_root or str(Path(args.path).resolve().parent)
    try:
        violations = validate_file(args.path, roster_root)
    except FileNotFoundError:
        # The library `validate_file` raises on a missing path (schema §5);
        # the CLI boundary turns that into a clean error line + exit 1 rather
        # than letting a raw traceback reach the user or the hook.
        print(f"[error] roster file not found: {args.path}")
        return 1

    if not violations:
        print(f"OK: {args.path} — no violations")
        return 0

    for v in violations:
        where = f" ({v.location})" if v.location else ""
        print(f"[{v.kind.value}] {v.code} {v.file_path}{where}: {v.message}")
    # Every scaffolding `Violation` blocks — the closed two-kind model has no
    # non-blocking kind (ADR-304), so the violation count is the blocking count.
    print(f"{len(violations)} violation(s), all blocking")
    return 1


# --------------------------------------------------------------------------
# Verify-and-refuse archive-and-start-fresh wiring (ADR-106)
# --------------------------------------------------------------------------


def write_fresh_roster(path: str | os.PathLike[str]) -> None:
    """Write a fresh, minimal roster file at *path*.

    The injected ``Callable[[Path], None]`` for the scaffolding's
    :func:`_format_scaffold.archive_and_start_fresh` (ADR-106) — the roster
    file type's "write a fresh file" step of the verify-and-refuse start-fresh
    recovery path. Mirrors :func:`_calibration_validator.write_fresh_calibration`
    (same shape, same single-callable interface) so the helper sees a uniform
    seam across formats.

    The fresh file is an empty roster — no ``---`` frontmatter, no entries.
    The serialiser renders an empty :class:`RosterFile` to the empty string,
    so the target ends up zero-length. The recovery posture (ADR-106) is
    "archive then leave a minimal scaffold the practitioner edits"; the fresh
    roster is intentionally not asserted to validate clean (an empty roster
    has no frontmatter, which the validator reports as a ``schema_violation``).

    The ``_roster_serialiser`` / ``_roster_schema`` imports are function-local
    by design — :func:`validate_file`, the gate-enforcement seam, consumes only
    ``_roster_parser`` and ``_format_scaffold``. The start-fresh recovery path
    is a distinct entry point that legitimately needs the serialiser; the
    local import confines that dependency to this function and keeps the
    ``validate_file`` seam clean (the same in-function-import discipline
    :func:`_calibration_validator.write_fresh_calibration` uses).
    """
    from _roster_schema import FileMetadata as _FileMetadata
    from _roster_schema import RosterFile as _RosterFile
    from _roster_serialiser import write_roster

    fresh = _RosterFile(
        path=str(path),
        metadata=_FileMetadata(present=False),
        entries=(),
        preamble="",
    )
    write_roster(path, fresh)


def start_fresh_roster(path: str | os.PathLike[str]) -> Path:
    """Verify-and-refuse archive-and-start-fresh entry for roster files
    (ADR-106) — the named production caller wiring-matrix Row 8 declares.

    Routes the destructive start-fresh path through the scaffolding's
    :func:`_format_scaffold.archive_and_start_fresh` helper with
    :func:`write_fresh_roster` as the injected ``write_fresh`` callable.
    The existing file at *path* is renamed to a timestamped archive (never
    deleted — the rename-first invariant the helper guarantees), then a fresh
    empty roster is written at the original location. Returns the
    :class:`Path` to the archive so the caller has the audit record.

    *verify* is intentionally **not** passed (the helper default ``None`` —
    the no-op recovery path). The fresh roster is an empty file with no
    ``---`` frontmatter, which :func:`validate_file` would flag as a
    ``schema_violation``; that is the documented end-state per ADR-106 ("a
    minimal scaffold the practitioner edits"), not a defect to refuse. The
    calibration sibling does pass ``verify`` because a fresh calibration
    *is* expected to validate clean — the two formats diverge on what
    "minimal acceptable" means.

    Invoked only on the practitioner's explicit choice of the start-fresh
    recovery path — tooling never auto-starts-fresh. A missing target file
    propagates :class:`FileNotFoundError` from the helper; if
    :func:`write_fresh_roster` raises, the helper does not roll back the
    archive (the original is intact under the archive name).
    """
    return archive_and_start_fresh(path, write_fresh_roster)


if __name__ == "__main__":
    sys.exit(validate_cli(sys.argv[1:]))
