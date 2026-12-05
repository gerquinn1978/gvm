# Roster Format — Full-Machine-Readability Pattern Audit

**Artefact type:** tracked audit (roster-format-002 ADR-301, R2-RST-1).
**Audits:** the Round-1 expert-roster file format (`roster-format-*` specs,
built P30–P36) against the full-machine-readability pattern
(`roster-format-002-pattern-and-scaffolding.md`).
**Produced by:** build chunk P38-C07. **Consumed by:** P38-C09, P38-C10.

This file is a committed, diffable decision record (Keeling). It is
re-runnable: a future roster-format change is audited by updating these rows.
The roster domain is **complete when no row below is classified `gap`**
(ADR-301, R2-RST-2, TC-R2-RST-2-02).

## How to read this audit

Every roster section and every table column is enumerated below — exhaustively.
An omitted section or column is itself an audit defect, not an implicit pass
(R2-RST-1). Each row carries the four ADR-301 / §4.2 fields:

- **Section / column** — the roster element being classified.
- **Classification** — one of:
  - `under-schema` — a mechanical validator check already enforces this element
    (presence, format, value set, or cardinality).
  - `enforced-frame-prose` — the element is a prose slot whose *heading and
    position* are validated; the prose body itself is unconstrained free text.
  - `gap` — the element is not yet mechanically enforced. Every `gap` row must
    be closed before the roster domain is complete.
- **Closed under** — for a `gap` row, the R2-RST-2 closure pointer (the chunk
  that closes it); empty otherwise.
- **Estimated closure cost** — for a `gap` row, `trivial` / `moderate` /
  `complex`; empty otherwise. P38-C10's INVEST split rule reads this field
  (implementation-guide P38-C10): more than three `gap` rows triggers a split.

The "enforcement basis" prose under each group cites the Round-1 requirement ID
and the `_roster_validator.py` check that grounds each `under-schema` / `gap`
classification — the table itself carries only the four ADR-301 fields.

## 1. File-level `---` frontmatter (schema §4.4, STR-1)

**Enforcement basis.** `_roster_validator.py` runs the STR-1 file-metadata
check: the `---` block must be present and well-formed, `tier` must hold a value
in `{1, 2a, 2b, 3}`, and `activation-signal` must be present iff
`tier ∈ {2a, 2b, 3}` and absent on a Tier-1 file. `file-id` presence is checked
against `FILE_REQUIRED_FIELDS`; its *value* (that the recorded path equals the
file's actual roster-root-relative location) is not cross-checked — a sound
sub-property, but one Round-1 leaves to convention, noted here for completeness,
not raised as a separate `gap` row (the `file-id` element is enforced).

| Section / column | Classification | Closed under | Estimated closure cost |
|------------------|----------------|--------------|------------------------|
| `---` frontmatter block (presence + well-formedness) | under-schema | | |
| `tier` (frontmatter field) | under-schema | | |
| `file-id` (frontmatter field) | under-schema | | |
| `activation-signal` (frontmatter field, conditional) | under-schema | | |

## 2. Per-entry structure (schema §4.1, ADR-101)

**Enforcement basis.** The parser walks `##` headings and reads the
` ```roster-entry ``` ` fence under each; a `##` heading with no `roster-entry`
block is a `schema_violation` (ADR-101). An unterminated `roster-entry` fence is
`unparseable` (ADR-105). The `### Role` slot is validated present-and-non-empty
by SCH-8 — heading and position enforced, prose body free. Two free-text regions
have **no** designated frame: the file preamble (the `# <title>` H1 and any text
before the first `##`) and the source-work prose (the `**Source(s):**` lines and
work-title text MIG-2 retains verbatim in the entry body between the `##`
heading and the score tables). Per ADR-305, free text outside a designated slot
is a `gap`.

| Section / column | Classification | Closed under | Estimated closure cost |
|------------------|----------------|--------------|------------------------|
| File preamble (`# <title>` H1 + any pre-`##` text) | enforced-frame-prose | | |
| `## <display heading>` entry heading (entry boundary) | under-schema | | |
| Source-work prose (`**Source(s):**` + work-title text, MIG-2) | enforced-frame-prose | | |
| ` ```roster-entry ``` ` fenced block (presence + fence integrity) | under-schema | | |
| `### Role` slot | enforced-frame-prose | | |

**Closed by P38-C10 (R2-RST-3).** Both prose regions were `gap` rows in the
P38-C07 audit; P38-C10 closed them. The file preamble is captured verbatim into
`RosterFile.preamble` and `_roster_validator` enforces its frame — a non-blank
preamble must lead with a `# <title>` H1 (code `R2-RST-3`). The source-work
prose is captured verbatim into `ExpertEntry.source_work_text` (a named,
positioned slot between the `roster-entry` block and the first score table) and
`_roster_validator` enforces its frame — a non-blank slot must lead with a
`**Source:**` marker. Both are now `enforced-frame-prose`: heading/position
validated, body free text — no structured source-work field was introduced
(the schema deliberately does not relocate or structure source-work prose —
schema §4.1, MIG-2). The roster's prose-slot frames are roster-owned
`ProseSlotFrame` descriptors in `_roster_schema` (`ROSTER_SCHEMA.sections` stays
empty — the scaffolding's section-keyed checkers cannot model a headingless
prose region; see the P38-C10 handover's recorded deviation).

## 3. `roster-entry` block fields (schema §4.2)

**Enforcement basis.** `_roster_validator.py` checks every required field is
present and correctly formed: `canonical-name` (SCH-1, also primary-entry
uniqueness), `preferred-citation` (CIT-1, must be a member of
`citation-aliases`), `citation-aliases` (SCH-2, non-empty inline list), `tier`
(SCH-3, value set), `classification` (SCH-4, value set), `activation-signals`
(SCH-5, inline list; the `always-active` sentinel on Tier 1). The conditional
`score-tables-ref` is checked for syntax and ADR-106 path-traversal containment
(SCH-7 / VAL-2).

| Section / column | Classification | Closed under | Estimated closure cost |
|------------------|----------------|--------------|------------------------|
| `canonical-name` | under-schema | | |
| `preferred-citation` | under-schema | | |
| `citation-aliases` | under-schema | | |
| `tier` (entry field) | under-schema | | |
| `classification` | under-schema | | |
| `activation-signals` (entry field) | under-schema | | |
| `score-tables-ref` (conditional) | under-schema | | |

## 4. Score tables and their columns (schema §4.3, SCH-6 / SCH-10)

**Enforcement basis.** `_roster_validator.py` classifies each table by header
and enforces canonical column sets (SCH-6) and cardinality (SCH-10): a primary
entry carries exactly one expert-score table and one or more work-score tables.
A header deviating from the canonical ordered set for its type is a
`schema_violation` naming the offending columns. Each column below is therefore
individually under-schema — a missing, extra, or renamed column is mechanically
caught.

| Section / column | Classification | Closed under | Estimated closure cost |
|------------------|----------------|--------------|------------------------|
| Expert-score table (presence + SCH-10 cardinality) | under-schema | | |
| Expert-score column — `Authority` | under-schema | | |
| Expert-score column — `Publication` | under-schema | | |
| Expert-score column — `Breadth` | under-schema | | |
| Expert-score column — `Adoption` | under-schema | | |
| Expert-score column — `Currency` | under-schema | | |
| Expert-score column — `Classification` | under-schema | | |
| Work-score table (presence + SCH-10 cardinality) | under-schema | | |
| Work-score column — `Specificity` | under-schema | | |
| Work-score column — `Depth` | under-schema | | |
| Work-score column — `Currency` | under-schema | | |
| Work-score column — `Influence` | under-schema | | |
| Work-score column — `Classification` | under-schema | | |

## 5. Index files (schema ADR-107)

**Enforcement basis.** A per-tier index file carries a marker-delimited
generated table (`<!-- GVM-ROSTER-INDEX:GENERATED-TABLE … -->`) produced by
`_roster_index.generate_index`. `validate_roster`'s VAL-4 check regenerates each
index from per-file source and emits a `schema_violation` on any divergence —
so the generated table and its four columns are under-schema (a hand-edit that
deviates from canonical generation is mechanically caught). The hand-authored
**guidance prose** preserved around the generated table (STR-3) is *preserved*
by `_roster_index` but its heading and position are not frame-validated — a
`gap` per ADR-305.

| Section / column | Classification | Closed under | Estimated closure cost |
|------------------|----------------|--------------|------------------------|
| Generated index table (marker-delimited block) | under-schema | | |
| Index-table column — `File` | under-schema | | |
| Index-table column — `Experts` | under-schema | | |
| Index-table column — `Activation Signal` | under-schema | | |
| Index-table column — `~Tokens` | under-schema | | |
| Index guidance prose (STR-3, hand-authored, around the generated table) | enforced-frame-prose | | |

**Closed by P38-C10 (R2-RST-3).** This was a `gap` row in the P38-C07 audit.
`_roster_validator._check_index_guidance_frames` enforces the guidance region's
frame: a non-blank pre-marker region must lead with a `# <title>` H1, and no
hand-authored prose may appear after the generated-table marker block (guidance
prose belongs before it). Heading and position are validated; the prose body
stays free text — `enforced-frame-prose`.

## 6. Roster-reading code paths (R2-RST-6, ADR-305)

ADR-305 requires the audit additionally enumerate every code path that reads a
roster file and confirm each *recognises* (validates / parses to a typed
outcome) the file before processing it. A path that consumes a roster without
recognising it would be a `gap`. All five roster modules recognise before
processing — there is **no path-level gap**:

| Code path | Recognise-before-process | Evidence |
|-----------|--------------------------|----------|
| `_roster_parser.parse` | yes | Is the recogniser — returns a typed `ParseResult` whose `unparseable` outcome is distinct from a schema violation (ADR-105). |
| `_roster_validator.validate_file` / `validate_roster` / `find_primary_entry` | yes | Is the validator — full LANGSEC recognition is its purpose. `find_primary_entry` (the `validate_roster`-grade duplicate scan `_roster_add` consumes) `parse`s each file enumerated by `roster_file_paths` and skips one it cannot parse. |
| `_roster_index.regenerate_all` / `generate_index` / `_table_row` | yes | `_table_row` calls `parse()` and raises `ValueError` on a non-parseable file ("fail loud" — a roster file that cannot be parsed must not silently vanish from the index); `regenerate_all` and `generate_index` reach `parse` through `_table_row`. |
| `_roster_add.add_expert` | yes | Calls `find_primary_entry` (the `validate_roster`-grade duplicate scan, which parses each file) before the write and `validate_file` on the result after; any violation aborts the write. |
| `_roster_migrate.migrate_file` | yes | `migrate_file` stages the transform (`migrated` status), then per-file `validate_file` advances a file that validates to `validated`; a resumed run reads the checklist and skips files already `validated`. |

**Re-confirmed by P38-C10.** After the P38-C09 ADR-303 refactor and the
P38-C10 ADR-302 routing, all five paths still recognise before processing — in
particular `_roster_add.add_expert`, now routed through `_roster_serialiser`,
`parse`s the tier file into a `RosterFile` before the whole-file serialise and
runs `validate_file` on the result (an unparseable tier file is rejected
untouched). No path-level closure work is outstanding.

## 7. Summary

- **Total rows:** 35 section/column rows (§1: 4, §2: 5, §3: 7, §4: 13, §5: 6)
  + 5 roster-reading code paths.
- **`under-schema`:** 31 rows. Round-1's roster format mechanically enforces
  its frontmatter, entry fields, score tables and columns, and the generated
  index tables.
- **`enforced-frame-prose`:** 4 rows — the `### Role` slot (SCH-8), the file
  preamble, the source-work prose, and the index guidance prose (the last
  three closed by P38-C10, R2-RST-3).
- **`gap`:** 0 rows. The three P38-C07 `gap` rows — file preamble, source-work
  prose, index guidance prose — were closed by P38-C10. **The roster domain is
  complete** (ADR-301, R2-RST-2, TC-R2-RST-2-02).
- **Roster-reading paths:** 5 enumerated, all recognise before processing — no
  path-level gap; re-confirmed after the P38-C10 routing.

**P38-C10 closure (history).** The P38-C07 audit found three `gap` rows — the
P38-C10 INVEST split rule triggers a split only above three, so P38-C10 closed
all three as a single chunk (no `complex` gap, no roster-reading-path closure
outstanding). All three were prose-frame closures: the file preamble, the
source-work prose, and the index guidance prose were each captured verbatim and
given a roster-owned `ProseSlotFrame` whose frame `_roster_validator` enforces
(code `R2-RST-3`) — they are now `enforced-frame-prose`.
