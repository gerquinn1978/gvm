"""Single-source schema definition for the GVM expert roster format.

This module is the sole authoritative definition of the roster schema
(Round-1 cross-cutting ADR-003, NFR-2): the per-entry and file-level field
sets, the `tier`/`classification` enum value sets, the score-table canonical
column sets, the Tier-1 `always-active` activation sentinel, the roster-owned
non-blocking advisory type `CollisionAdvisory` (roster-format ADR-304), and
the roster's declarative scaffolding `Schema` value `ROSTER_SCHEMA`.

The roster adopts the scaffolding's shared `Violation` model
(`_format_scaffold.Violation`, Round-1 cross-cutting ADR-004) — P38-C09
retired the Round-1 roster-owned three-kind `RosterViolation` in favour of it. The
roster's non-blocking alias-collision signal is `CollisionAdvisory`, a
roster-owned advisory type, NOT a third `Violation.kind` (ADR-304 — keeping
the scaffolding `Violation.kind` closed at two values is what keeps
gate-enforcement's blocking contract exhaustive).

Every other roster module — `_roster_parser`, `_roster_validator`,
`_citation_resolver`, `_roster_index`, `_roster_migrate`, `_roster_add` —
imports these names and restates none of them. A schema change is a one-module
edit here plus a parser update (BC-1). Python 3 standard library only
(Round-1 cross-cutting ADR-001).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from _format_scaffold import Schema

# --- Per-entry field set (schema spec §4.2) -------------------------------

#: Fields required in every `roster-entry` block, in schema-table order.
ENTRY_REQUIRED_FIELDS: tuple[str, ...] = (
    "canonical-name",
    "preferred-citation",
    "citation-aliases",
    "tier",
    "classification",
    "activation-signals",
)

#: Field present only on a secondary multi-file entry, in place of inline
#: score tables (SCH-7).
ENTRY_CONDITIONAL_FIELD: str = "score-tables-ref"

#: The subset of ``ENTRY_REQUIRED_FIELDS`` that render as an schema-and-validation ADR-102 inline
#: list (``key: ["a", "b"]``) rather than a quoted scalar. The single source
#: for this partition: every tool that *writes* a ``roster-entry`` block
#: (``_roster_add``, ``_roster_migrate``) imports it, so a future list-valued
#: field is added here once (DRY — Hunt & Thomas; BC-1).
ENTRY_LIST_FIELDS: frozenset[str] = frozenset(
    {"citation-aliases", "activation-signals"}
)

# --- File-level frontmatter field set (schema spec §4.4) ------------------

#: Fields required in every roster file's `---` frontmatter block.
FILE_REQUIRED_FIELDS: tuple[str, ...] = ("tier", "file-id")

#: File-level loading key — required on tier 2a/2b/3 files, forbidden on
#: tier 1. Note the singular: this is a DISTINCT field from the per-entry
#: plural `activation-signals` in ``ENTRY_REQUIRED_FIELDS`` (§4.4 naming note).
FILE_CONDITIONAL_FIELD: str = "activation-signal"

#: Canonical roster schema version. Single source of truth; not embedded in
#: roster files (the validator-of-record is this module — a file that passes
#: ``validate_file`` is by definition conformant to this version). Tracked in
#: ``methodology-changelog.md`` as the audit trail. Bumped via the methodology
#: NFR-3 heuristic when a previously-accepted file would today be refused.
SCHEMA_VERSION: str = "2.6.0"

#: Canonical emission order for frontmatter fields. Both the serialiser
#: (``_roster_serialiser._frontmatter_lines``) and the migrate tool
#: (``_roster_migrate._render_frontmatter``) iterate this tuple to render
#: the ``---`` block, so they cannot drift apart. Required-field handling
#: ("emit always") vs conditional-field handling ("emit only when non-empty")
#: is the responsibility of each renderer; the order itself is shared here.
FRONTMATTER_FIELD_ORDER: tuple[str, ...] = (
    "tier",
    "file-id",
    "activation-signal",
    "column-signals",
    "strong-signals",
    "domain-name",
)

# --- Enum value sets (schema spec §4.2) -----------------------------------

#: Closed `tier` vocabulary — a tier is a field value, not a structural
#: difference (ADR-103).
TIER_VALUES: tuple[str, ...] = ("1", "2a", "2b", "3")

#: Named partition of ``TIER_VALUES`` for the file-level `activation-signal`
#: rule (STR-1): the field is forbidden on a Tier-1 file and required on every
#: indexed (2a/2b/3) file. Declared here so the validator references the
#: partition by name rather than hard-coding which tier is which (DRY — a
#: future tier is added in one place).
TIER_1_VALUE: str = "1"
INDEXED_TIER_VALUES: tuple[str, ...] = ("2a", "2b", "3")

# --- Roster-file layout (schema spec §5, ADR-109) -------------------------

#: The named Tier-1 root file. The roster's Tier-1 expert file sits at the
#: roster root alongside non-roster `.md` documents; it is a roster file by
#: NAME, not by location. `_roster_validator.roster_file_paths` includes
#: exactly this filename from the root (ADR-109 / STR-8).
TIER_1_ROOT_FILENAME: str = "architecture-specialists.md"

#: The tier subdirectories that hold per-expert roster files. The roster-file
#: set is the Tier-1 root file plus every `.md` within these directories —
#: tier membership, not a blanket directory glob (ADR-109 / STR-8). This is
#: the single source for the subdir-name set: `_roster_index` references it
#: (pairing each subdir with its index file), `_roster_validator.
#: roster_file_paths` enumerates it. Adding a fourth tier is a one-edit change.
TIER_SUBDIRECTORIES: tuple[str, ...] = ("domain", "stack", "industry")

#: Closed `classification` vocabulary, drawn from `expert-scoring.md` and kept
#: in sync with it (BC-2). This module is the validator's single source.
CLASSIFICATION_VALUES: tuple[str, ...] = (
    "Canonical",
    "Established",
    "Recognised",
    "Emerging",
    "Provisional",
)

# --- Tier-1 activation sentinel (cross-cutting ADR-003) -------------------

#: A Tier-1 entry's `activation-signals` is exactly this literal value. Named
#: here so no module hard-codes the `always-active` literal.
ALWAYS_ACTIVE_SENTINEL: tuple[str, ...] = ("always-active",)

# --- Score-table canonical column sets (schema spec §4.3, SCH-6) ----------

#: Expert-score table header row — exact and ordered. A deviation is a
#: `schema_violation`.
EXPERT_SCORE_COLUMNS: tuple[str, ...] = (
    "Authority",
    "Publication",
    "Breadth",
    "Adoption",
    "Currency",
    "Classification",
)

#: Work-score table header row — exact and ordered.
WORK_SCORE_COLUMNS: tuple[str, ...] = (
    "Specificity",
    "Depth",
    "Currency",
    "Influence",
    "Classification",
)

# --- Roster-owned non-blocking advisory type (roster-format ADR-304) ------


@dataclass(frozen=True)
class CollisionAdvisory:
    """One non-blocking roster citation-collision advisory (ADR-304).

    A collision advisory is *not* a :class:`~_format_scaffold.Violation` — it
    is advice, never a refusal. The roster adopts the scaffolding's closed
    two-kind ``Violation`` for blocking structural defects; the Round-1
    non-blocking ``collision_flag`` becomes this distinct, roster-owned type.
    Being a ``CollisionAdvisory`` *is* its "non-blocking advisory"
    classification — it deliberately carries **no ``kind`` field** and no
    blocking semantics.

    ``code`` is the stable greppable code — ``VAL-3`` (alias collision; the
    only collision class that is non-blocking). The blocking ``CIT-6``
    preferred-form collision is emitted as a scaffolding ``Violation``, not as
    a ``CollisionAdvisory`` — see ``_citation_resolver.detect_collisions``.
    ``experts`` is an **immutable tuple**, read-only: consumers iterate it,
    never mutate it.
    """

    code: str
    citation_form: str
    experts: tuple[str, ...]
    message: str


# --- Parsed-structure types (schema spec §4.1; cross-cutting §4) ----------
#
# These frozen dataclasses are the in-memory shape of a parsed roster file.
# `_roster_parser` populates them; `_roster_validator` and `_citation_resolver`
# consume them (architecture overview §2 names ``tuple[ExpertEntry]`` on the
# validator→resolver seam). They live here, beside the field-set constants and
# ``RosterViolation``, because they are shared schema types — not the private
# output type of any one consumer (Parnas: the schema module hides the format;
# NFR-2: one home for the schema's shape). The parser records raw parsed forms;
# it emits no ``RosterViolation`` — field-level checking is the validator's job.


@dataclass(frozen=True)
class FileMetadata:
    """Parsed `---` frontmatter (schema §4.4).

    ``present`` is False when the file had no `---` block at all — an absent
    block is a parse *success* (ADR-105), reported later by ``validate_file``
    as a ``schema_violation``, never by the parser as ``unparseable``.
    ``malformed_lines`` holds frontmatter lines that matched no `key: "value"`
    form, verbatim, for the validator to flag.
    """

    present: bool = False
    tier: str = ""
    file_id: str = ""
    activation_signal: str = ""
    #: Optional column-name signal list (schema §4.4 extension, v2.6.0). When
    #: at least TWO of these signals appear in a project's column set, the
    #: containing roster file is a confirmed match. Used by
    #: `/gvm-analysis`'s `_shared/domain_detect.py` industry detector for
    #: column-name dataset matching (the ≥2-of-N detection mode). Empty
    #: tuple when absent.
    column_signals: tuple[str, ...] = ()
    #: Optional high-confidence signal list (schema §4.4 extension). When
    #: any one of these signals is detected in a project's context, the
    #: containing roster file is a confirmed match — a single hit short-
    #: circuits the regular two-hit `column-signals` rule. Used by
    #: `/gvm-analysis`'s `_shared/domain_detect.py` industry detector
    #: (the ≥1-of-N detection mode). Empty tuple when absent.
    strong_signals: tuple[str, ...] = ()
    #: Optional explicit domain name (schema §4.4 extension, v2.6.0). When
    #: present, used verbatim by `/gvm-analysis`'s `_shared/domain_detect.py`
    #: as the return value for a matched industry file. Empty string when
    #: absent. Industry files MUST declare it; other tiers MAY omit.
    domain_name: str = ""
    malformed_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScoreTable:
    """A markdown score table captured verbatim — header columns and data
    rows. The validator checks ``columns`` against the canonical sets
    (``EXPERT_SCORE_COLUMNS`` / ``WORK_SCORE_COLUMNS``); the parser does not
    classify or validate the table.
    """

    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class ExpertEntry:
    """One parsed expert entry.

    ``fields`` maps each `roster-entry`-block key to its parsed value — a
    ``str`` for a quoted scalar, a ``tuple[str, ...]`` for an inline list
    (schema-and-validation ADR-102). It is a read-only ``Mapping`` (the parser supplies a
    ``MappingProxyType``) so the frozen value object cannot be mutated through
    its dict. ``metadata_present`` is False when the `##` heading carried no
    ``roster-entry`` fence at all. ``malformed_lines`` holds block lines that
    matched neither schema-and-validation ADR-102 value form. ``heading_line`` is the 1-based line
    number of the `##` heading, for violation-message anchoring.
    """

    display_heading: str
    heading_line: int
    metadata_present: bool
    fields: Mapping[str, str | tuple[str, ...]]
    malformed_lines: tuple[str, ...]
    score_tables: tuple[ScoreTable, ...]
    role_present: bool
    role_text: str
    #: Verbatim source-work prose slot — the prose between the roster-entry
    #: block and the first score table (or the Role slot for a secondary
    #: entry), stripped; "" when absent. A named, positioned slot, not a
    #: structured field (ADR-305 / audit §2). Capturing it makes the model
    #: lossless for the ADR-302 _roster_add whole-file routing (P38-C10).
    source_work_text: str = ""


@dataclass(frozen=True)
class RosterFile:
    """A successfully parsed roster file (ADR-105) — its file-level metadata,
    its file preamble, and its expert entries in document order. A file that
    parses with zero entries is valid (schema §7): an empty tuple, not a parse
    failure.

    ``preamble`` is the verbatim file-preamble prose slot — the text between
    the ``---`` frontmatter and the first ``##`` entry heading (the
    ``# <title>`` H1 and any pre-``##`` prose), stripped; "" when absent.
    A named, positioned slot (roster-format ADR-305 / audit §2). Capturing it
    makes the model lossless for the ADR-302 ``_roster_add`` whole-file
    routing (P38-C10 — closes the audit's file-preamble `gap`).
    """

    path: str
    metadata: FileMetadata
    entries: tuple[ExpertEntry, ...]
    preamble: str = ""


# --- Heading-anchor slug rule (schema ADR-106) ----------------------------
#
# The `score-tables-ref` anchor is a GitHub-Flavored-Markdown heading anchor.
# The slug rule lives here, in the schema module, so the one rule is shared by
# every tool that derives an anchor: `_roster_validator` (cross-reference
# resolution, VAL-2) reads it, and `_roster_index` / `_roster_migrate`, which
# *write* `score-tables-ref` values, write it (NFR-2 — one implementation).

#: Characters dropped from a heading before slugging — everything that is not
#: an ASCII alphanumeric, whitespace, or hyphen.
_ANCHOR_DROP_RE = re.compile(r"[^a-z0-9\s-]")

#: A run of whitespace, collapsed to a single hyphen.
_ANCHOR_SPACE_RE = re.compile(r"\s+")


def heading_anchor_slug(heading: str) -> str:
    """Derive the GFM heading-anchor slug of a `##` display heading (ADR-106).

    The rule: lowercase; drop every character that is not an ASCII
    alphanumeric, whitespace, or hyphen; collapse each whitespace run to a
    single hyphen; strip leading and trailing hyphens. ``"Martin Fowler"`` ->
    ``"martin-fowler"``; ``"Martin Fowler — Refactoring"`` ->
    ``"martin-fowler-refactoring"``. A heading with no slug-able characters
    yields the empty string — degenerate but well-defined.
    """
    lowered = heading.lower()
    cleaned = _ANCHOR_DROP_RE.sub("", lowered)
    hyphenated = _ANCHOR_SPACE_RE.sub("-", cleaned.strip())
    return hyphenated.strip("-")


# --- Roster prose-slot frame descriptors (roster-format ADR-305, R2-RST-3) ---
#
# The roster is a RECORD-based file type: its `## ` headings are repeating
# expert entries, not fixed named sections. Two of its prose regions are
# *headingless* — the file preamble sits BEFORE the first `##`, and the
# source-work prose sits INSIDE an entry body with no heading of its own. The
# scaffolding's section-keyed `Section` / `ProseSlot` checkers
# (`_format_scaffold.check_prose_slot_frames`) cannot enforce a headingless
# region: they key on `## `-level sections and consume a `ParsedDocument` from
# `parse_document`, which requires a `schema_version` frontmatter field roster
# files do not carry. So the roster's prose slots are declared HERE as
# roster-owned descriptors and enforced roster-specifically by
# `_roster_validator` — see the P38-C09 handover's documented
# structural-mismatch finding and the P38-C10 handover (user decision: author
# roster-owned descriptors; `ROSTER_SCHEMA.sections` stays empty).
#
# A prose-slot frame rule (ADR-305 / audit §2, §5): a slot, when it carries
# non-blank content, must LEAD with its `frame_pattern` — otherwise the region
# is unframed free text, the audit `gap`. The slot BODY is unconstrained.


@dataclass(frozen=True)
class ProseSlotFrame:
    """One roster prose-slot frame descriptor (ADR-305, R2-RST-3).

    ``frame_pattern`` is the regex a non-blank slot's first non-blank line must
    match to be FRAMED. ``code`` is the greppable closure code; ``message`` is
    the human-readable frame requirement. The slot body itself is free text —
    only the frame (heading / leading marker) is enforced.
    """

    name: str
    frame_pattern: re.Pattern[str]
    code: str
    message: str


#: Closure code for every roster prose-slot frame check (R2-RST-3 — the
#: requirement the P38-C10 gap closures satisfy; greppable per ADR-004).
PROSE_FRAME_CODE: str = "R2-RST-3"

#: File-preamble slot (audit §2 gap 1): the pre-`##` region must lead with a
#: `# <title>` H1.
PREAMBLE_SLOT: ProseSlotFrame = ProseSlotFrame(
    name="file preamble",
    frame_pattern=re.compile(r"^#[ \t]+\S"),
    code=PROSE_FRAME_CODE,
    message="the file preamble must lead with a '# <title>' H1",
)

#: Source-work prose slot (audit §2 gap 2): the entry-body region between the
#: roster-entry block and the first score table must lead with a `**Source:**`
#: / `**Sources:**` marker.
SOURCE_WORK_SLOT: ProseSlotFrame = ProseSlotFrame(
    name="source-work prose",
    frame_pattern=re.compile(r"^\*\*Sources?:\*\*"),
    code=PROSE_FRAME_CODE,
    message=(
        "the source-work prose must lead with a '**Source:**' or "
        "'**Sources:**' marker"
    ),
)

#: Index-guidance prose slot (audit §5 gap 3): hand-authored guidance prose in
#: an index file must lead with a `# <title>` H1.
INDEX_GUIDANCE_SLOT: ProseSlotFrame = ProseSlotFrame(
    name="index guidance prose",
    frame_pattern=re.compile(r"^#[ \t]+\S"),
    code=PROSE_FRAME_CODE,
    message="the index guidance prose must lead with a '# <title>' H1",
)


# --- The roster's declarative scaffolding Schema (roster-format ADR-303) ---
#
# ROSTER_SCHEMA is the roster file type's declarative identity — the scaffolding
# `Schema` value, named `roster`. Its `sections` tuple is **empty** and stays
# so: the roster is record-based, so the scaffolding's section-keyed generic
# checkers have no fixed sections to consume (P38-C09 documented
# structural-mismatch finding). P38-C10 closes the three `gap` rows of
# `roster-format-pattern-audit.md` via the roster-owned `ProseSlotFrame`
# descriptors above, NOT via `ROSTER_SCHEMA.sections` — see the P38-C10
# handover's recorded deviation from the `forward-notes.md §P38-C10` carried
# note (the scaffolding `Section` type cannot model a headingless prose
# region; synthetic `Section` entries no checker consumes would be dishonest).

#: The roster file type's declarative `Schema` identity (ADR-303). `sections`
#: is empty by design — the roster's prose slots are `ProseSlotFrame`
#: descriptors (above), enforced roster-specifically by `_roster_validator`.
ROSTER_SCHEMA: Schema = Schema(artefact_name="roster", sections=())
