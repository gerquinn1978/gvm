"""Roster index generator — schema ADR-107 contract, migration ADR-306.

Generates the three roster index files (`domain-specialists.md`,
`stack-specialists.md`, `industry-specialists.md`) from per-file source.

Three entry points:

- ``generate_index`` — **pure**. Given a tier, the tier's roster file paths,
  and the current on-disk index content (or ``None``), it returns the
  recomposed index content: hand-authored guidance prose preserved, the
  marker-delimited generated table rebuilt from per-file source. It writes
  nothing.
- ``index_targets`` — **pure** discovery. Returns one ``IndexTarget`` per
  index (tier, the tier's roster files, the current on-disk content). Shared
  by ``regenerate_all`` and ``validate_roster``'s VAL-4 check so the per-tier
  file discovery has one home.
- ``regenerate_all`` — the **writer**. Walks ``index_targets``, calls
  ``generate_index`` for each, writes the result, returns the written paths.

Stdlib only (cross-cutting ADR-001). Parsing is delegated to ``_roster_parser``
(Hunt & Thomas DRY — the index is a derived view, not a second parser).

The two marker constants and the token-estimate algorithm are defined here
once so that VAL-4 (`validate_roster`, P33-C02) reuses ``generate_index``
itself and cannot drift against its own output (schema ADR-107).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from _roster_parser import parse
from _roster_schema import TIER_SUBDIRECTORIES

#: Opening marker of the generated-table region. Everything outside the two
#: markers is hand-authored prose and is never touched (ADR-306). ASCII-only
#: by design — the literal is matched as an exact substring.
MARKER_BEGIN = "<!-- GVM-ROSTER-INDEX:GENERATED-TABLE START - do not edit by hand -->"
#: Closing marker of the generated-table region.
MARKER_END = "<!-- GVM-ROSTER-INDEX:GENERATED-TABLE END -->"

#: The generated table's header rows — uniform across all three indexes
#: (ADR-107: every index's generated columns are file / experts / activation
#: signal / token estimate; the stack index is not special-cased).
_TABLE_HEADER = "| File | Experts | Activation Signal | ~Tokens |"
_TABLE_RULE = "|------|---------|-------------------|---------|"

#: The three tier indexes ``regenerate_all`` manages:
#: (roster subdirectory, index filename, tier, first-creation prose label).
_INDEXES: tuple[tuple[str, str, str, str], ...] = (
    (
        "domain",
        "domain-specialists.md",
        "2a",
        "Domain Specialists — Tier 2a Reference Index",
    ),
    (
        "stack",
        "stack-specialists.md",
        "3",
        "Stack Specialists — Tier 3 Reference Index",
    ),
    (
        "industry",
        "industry-specialists.md",
        "2b",
        "Industry Specialists — Tier 2b Reference Index",
    ),
)

# The subdir↔index-name pairing in `_INDEXES` must enumerate exactly the
# canonical tier-subdirectory set (`_roster_schema.TIER_SUBDIRECTORIES`,
# ADR-109). A divergence — a subdir added to one and not the other — would
# split the roster-file definition silently. Explicit `raise`, not `assert`
# (stripped under `python -O`), mirroring `_roster_validator._FIELD_CODE`.
if tuple(subdir for subdir, *_ in _INDEXES) != TIER_SUBDIRECTORIES:
    raise RuntimeError(
        "_INDEXES subdirs must match _roster_schema.TIER_SUBDIRECTORIES — "
        "update both when a tier subdirectory is added or removed"
    )

#: The roster tier subdirectories — the single-source set from
#: ``_roster_schema`` (ADR-109 / NFR-2). ``_roster_migrate``'s reconciliation
#: audit (P33-C04b) imports this to agree with the index generator on which
#: directories hold per-expert roster files.
ROSTER_SUBDIRS: tuple[str, ...] = TIER_SUBDIRECTORIES


def _token_estimate(path: Path) -> int:
    """STR-4 token-estimate proxy: file byte length // 4 (ADR-306).

    Computed on raw bytes, not decoded text, so VAL-4's in-memory
    regeneration and the on-disk index agree exactly.
    """
    return len(path.read_bytes()) // 4


def _cell(value: str) -> str:
    """Escape a value for safe interpolation into a Markdown table cell.

    A literal ``|`` would add a spurious column boundary and a newline would
    split the row — either silently corrupts the generated table. Both are
    neutralised so a pipe- or newline-containing ``canonical-name`` or
    ``activation-signal`` cannot shift later columns into the wrong cell.
    VAL-4 (P33-C02) calls this same ``generate_index``, so the escaping is
    applied identically on both sides of the comparison.
    """
    return value.replace("|", r"\|").replace("\r", " ").replace("\n", " ")


def _table_row(path_str: str) -> str:
    """Build one generated-table row from a single roster file.

    Raises ``ValueError`` if the file does not parse — a roster file that
    cannot be parsed must not silently vanish from the index (McConnell:
    fail loud; the migration pass validates files before regeneration).
    """
    result = parse(path_str)
    if not result.ok or result.roster_file is None:
        raise ValueError(
            f"roster file failed to parse, cannot index it: {path_str} "
            f"-- {result.error}"
        )
    roster_file = result.roster_file
    file_id = _cell(roster_file.metadata.file_id)
    experts = ", ".join(
        _cell(str(entry.fields.get("canonical-name", "")))
        for entry in roster_file.entries
    )
    signal = _cell(roster_file.metadata.activation_signal)
    tokens = _token_estimate(Path(path_str))
    return f"| {file_id} | {experts} | {signal} | {tokens} |"


def _build_table(roster_files: tuple[str, ...]) -> str:
    """Compose the full marker-delimited generated-table block."""
    rows = [_table_row(path) for path in roster_files]
    table = "\n".join([_TABLE_HEADER, _TABLE_RULE, *rows])
    return f"{MARKER_BEGIN}\n{table}\n{MARKER_END}"


def _label_for_tier(tier: str) -> str:
    """First-creation prose-header label for a tier (STR-7)."""
    for _subdir, _name, index_tier, label in _INDEXES:
        if index_tier == tier:
            return label
    return f"Tier {tier} Reference Index"


def generate_index(
    tier: str,
    roster_files: tuple[str, ...],
    current_index: str | None,
) -> str:
    """Return the recomposed index content. Pure — writes nothing.

    ``current_index`` is the existing on-disk index file's full content, or
    ``None`` when the index does not yet exist (STR-7, first creation).

    Three cases for ``current_index``:

    - ``None`` — first creation: a minimal hand-authored prose header plus the
      marker-delimited table.
    - present, exactly one of each marker, in order — only the region between
      the markers is replaced; prose before and after is byte-for-byte
      preserved (ADR-107).
    - present, no markers found — judgement call (ADR-306 is silent here): the
      whole content is treated as hand-authored prose and preserved, with the
      generated table appended after it. The pre-migration hand-maintained
      `domain-specialists.md` / `stack-specialists.md` carry a plain table and
      no markers; preserving content (never destroying hand-authored prose) is
      the conservative resolution. Surfaced as SR-P33-C01-1.

    A ``current_index`` whose marker counts are anything other than 0/0 or
    1/1, or whose closing marker precedes its opening marker, is malformed —
    the generated-table region cannot be unambiguously identified — and raises
    ``ValueError``. The region is located by exact index, not by ``split``, so
    a marker literal quoted inside hand-authored prose is caught by the count
    check rather than silently truncating the prose.
    """
    table_block = _build_table(roster_files)

    if current_index is None:
        header = (
            f"# {_label_for_tier(tier)}\n\n"
            "The table below is generated. Do not edit it by hand — edit the\n"
            "per-file roster source and regenerate.\n\n"
        )
        return f"{header}{table_block}\n"

    begin_count = current_index.count(MARKER_BEGIN)
    end_count = current_index.count(MARKER_END)

    if begin_count == 0 and end_count == 0:
        # No markers: preserve the whole content as prose, append the table.
        prose = current_index.rstrip("\n")
        return f"{prose}\n\n{table_block}\n"

    if begin_count != 1 or end_count != 1:
        raise ValueError(
            "index must carry exactly one of each table marker -- found "
            f"{begin_count} begin / {end_count} end; the generated-table "
            "region cannot be unambiguously identified"
        )

    begin_idx = current_index.index(MARKER_BEGIN)
    end_idx = current_index.index(MARKER_END)
    if end_idx < begin_idx:
        raise ValueError(
            "table markers are in reverse order (closing before opening) -- "
            "malformed; the generated-table region cannot be identified"
        )

    before = current_index[:begin_idx]
    after = current_index[end_idx + len(MARKER_END) :]
    return f"{before}{table_block}{after}"


@dataclass(frozen=True)
class IndexTarget:
    """One index file's regeneration inputs.

    Produced by :func:`index_targets`. Both ``regenerate_all`` (the writer)
    and ``validate_roster``'s VAL-4 check (a read-only comparison) consume
    these, so the per-tier file discovery has exactly one home.
    """

    index_path: str
    tier: str
    roster_files: tuple[str, ...]
    current_index: str | None


def index_targets(roster_root: str) -> tuple[IndexTarget, ...]:
    """Discover the three index regeneration targets under ``roster_root``.

    Pure — reads the three tier directories and the current index files,
    writes nothing. Returns one :class:`IndexTarget` per index in ``_INDEXES``
    order.

    Layout invariant: roster files are flat within each tier directory
    (``<roster_root>/domain/*.md`` etc. — the glob is non-recursive); the
    three generated index files live at ``<roster_root>`` itself, never
    inside a tier directory. The schema's ``file-id`` values
    (e.g. ``domain/refactoring.md``) are one level deep, which this layout
    matches. A consumer adding nested roster sub-folders, or moving an index
    file into a tier directory, breaks this invariant.
    """
    root = Path(roster_root)
    targets: list[IndexTarget] = []
    for subdir, index_name, tier, _label in _INDEXES:
        tier_dir = root / subdir
        if tier_dir.is_dir():
            roster_files = tuple(sorted(str(p) for p in tier_dir.glob("*.md")))
        else:
            roster_files = ()
        index_path = root / index_name
        current = (
            index_path.read_text(encoding="utf-8") if index_path.is_file() else None
        )
        targets.append(IndexTarget(str(index_path), tier, roster_files, current))
    return tuple(targets)


def regenerate_all(roster_root: str) -> tuple[str, ...]:
    """Regenerate all three index files under ``roster_root``.

    Reads each current index (or ``None`` if absent — STR-7 creates it) via
    :func:`index_targets`, calls ``generate_index``, writes each result.
    Returns the written paths in ``_INDEXES`` order.
    """
    written: list[str] = []
    for target in index_targets(roster_root):
        content = generate_index(target.tier, target.roster_files, target.current_index)
        Path(target.index_path).write_text(content, encoding="utf-8")
        written.append(target.index_path)
    return tuple(written)
