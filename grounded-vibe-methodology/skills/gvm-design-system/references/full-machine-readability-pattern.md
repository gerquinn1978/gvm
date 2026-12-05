# The Full Machine-Readability Pattern

The GVM pipeline reads and writes structured markdown files — `STUBS.md`,
`calibration.md`, the expert roster, `risk-assessment.md`, and others. A skill
that consumes one of these files must be able to trust its shape. The **full
machine-readability pattern** is the single standard that makes that trust
mechanical: it defines what it means for a structured file to be
*deterministically complete and valid* (defined below), the code every
conforming file type ships, and what tooling does when a file does not conform.

This file is the standard. A maintainer brings a new file type under the
pattern by reading it. Skills cite it by name. It is prose, not code — it
states contracts; the executable form lives in each file type's own modules.

---

## Why the pattern exists

Before the pattern, each structured file was parsed ad hoc: every consumer
re-implemented its own reading of the file, each with a slightly different idea
of what counted as valid. A missing section was sometimes an error, sometimes a
silently-dropped field, sometimes a crash. Drift between a producer and a
consumer surfaced only at runtime, often far from its cause.

The pattern removes the ambiguity. One file type, one schema, one set of
artefacts, one checking surface. Every conforming file is checked by the same
generic machinery, so a structural defect is caught at the boundary with a
precise diagnosis — not absorbed and discovered later.

---

## Deterministically complete and valid

A structured file is **deterministically complete and valid** when both of the
following completeness clauses hold. Both are mandatory; a file — or a draft of
this standard — that satisfies only one is incomplete.

1. **Complete-schema clause.**
   Every section and every table column is covered by a complete mechanical schema.
   The schema names each section, fixes its order, and fixes the canonical
   column set of every table. There is no part of the file's structure that the
   schema does not describe — "deterministic" means a checker reaches one
   verdict, conforming or not, with nothing left to judgement.

2. **Prose-slot enforcement clause.**
   Free text appears only inside designated prose slots whose heading and position are themselves enforced.
   A prose slot is the schema's controlled exception to clause 1: a region where
   a human may write paragraphs the schema does not constrain. The slot's
   *frame* — its heading text and its position in the section order — is part of
   the schema and is checked. Prose is allowed only there, never as unframed
   text the schema does not account for.

Together the two clauses draw a hard line: structure is fully mechanical, prose
is fully bounded. Nothing in a conforming file falls outside both.

---

## The four-artefact rule

Every conforming file type ships **four code artefacts**. The four-artefact
rule fixes their interfaces so the scaffolding and the pipeline can rely on the
same shape regardless of file type.

| Artefact | Input | Output | Contract |
|----------|-------|--------|----------|
| **schema** | — | a `Schema` value | The single declarative definition of the file type's sections, columns, prose slots, and conditional sections. Imported by the other three. |
| **parser** | a file path | a typed model — or a typed parse-failure | Reads a conforming file into a precisely-typed model, **or** signals a structural-parse failure via one of two equivalent mechanisms: raising the scaffolding's `UnparseableFileError`, or returning a tagged-union result whose failure branch carries a typed error reason (e.g. `ParseResult(roster_file=None, error=...)`). The choice is principled: single-file consumers (e.g. `validate_file`) read more naturally with `raise UnparseableFileError`; batch-iteration consumers (e.g. `validate_roster`, which sweeps every roster file under a directory and emits one `Violation` per unparseable file without aborting the sweep) read more naturally with a `Result` tagged-union. Both satisfy parse-don't-validate equally — what is forbidden is returning a partially-populated model, returning `None` without a typed reason, or raising an un-typed exception. |
| **serialiser** | a typed model | canonical markdown text | Writes the model back to the one canonical shape. The output is hand-editable markdown and passes the validator clean. |
| **validator** | a file path | a tuple of `Violation` | The single checking surface the pipeline calls. Its single-file entry point is uniformly named `validate_file`. An empty tuple means conforming. It contains no enforcement logic. |

Three rules govern the four artefacts:

- **One schema, three consumers.** The `Schema` value is authored once. The
  parser, serialiser, and validator all reference it; none re-states the file
  type's structure.
- **Parse, don't validate.** The parser produces a precisely-typed model or it
  refuses. Downstream code receives a model in which illegal states are
  unrepresentable — it never inspects a half-built object.
- **The validator is the only seam.** The pipeline imports the validator and
  nothing else from a file-type module. The validator does not re-implement
  parsing: the scaffolding produces a generic parsed document, the generic
  checkers run against it and the `Schema`, and the validator returns the
  resulting `Violation` tuple. A file type may run its own checks after the
  generic ones, but the entry point's name and return type are fixed.

A file type missing any of the four artefacts is non-conforming.

---

## Round-trip stability

The parser and serialiser are inverses. Parsing a file, serialising the model,
and parsing the result again yields a model equivalent to the first:
`parse(serialise(parse(file)))` equals `parse(file)`.

The contract is equivalence of *models*, not byte-equality of files. The typed
model is lossless with respect to the canonical shape — it captures every
section, row, column value, and prose-slot body the serialiser needs. It does
not capture cosmetic incidentals of a hand-edited file (extra blank lines,
alternative table spacing); the first parse normalises those away. Any field a
hand-editor can set that the serialiser would silently drop is a
model-losslessness defect.

---

## The verify-and-refuse rule

Non-conforming input is never silently treated as conforming. The
**verify-and-refuse** rule is a posture, not a single function: any tool that
would *write* or *stamp* a structured file — a `schema_version` migration, a
serialiser overwriting an existing file — first runs the validator and refuses
on any violation.

This rule and parse-don't-validate operate on different objects and do not
conflict. Parse-don't-validate governs the *in-memory typed model* — once a
file is parsed, the model cannot represent an illegal state. Verify-and-refuse
governs the *file on disk* before a destructive write: the file a migration is
about to stamp, or the file a serialiser is about to overwrite, may be a
hand-edited artefact that no longer conforms. The validator runs on that
existing file so a non-conforming file is never silently clobbered.

On refusal the tool reports the validator's structured violations — each names
the offending section, column, or prose-slot frame — and offers the
practitioner two recovery paths. Tooling never chooses between them and never
starts fresh on its own:

1. **Fix manually and re-validate.** The default, lightest path. The
   practitioner edits the file to address the reported violations and re-runs
   the tool. A file that now conforms is accepted. This is the proportionate
   response when the file is substantially sound and a violation or two needs
   correcting — a precise diagnosis usually puts a conforming file one or two
   edits away.

2. **Archive-and-start-fresh.** For a file too broken to repair by hand. A
   shared scaffolding helper renames the existing file to a non-colliding
   archive name (atomically, via `os.replace`), then writes a fresh
   schema-conforming file from the file type's serialiser. The original content
   is always recoverable from the archive.

**Rename, never delete** is the non-negotiable safety property. A maintainer's
hand-authored work is never destroyed by tooling, whether they repair the file
or choose to start fresh. There is no universal legacy converter — legacy files
vary too much to convert blindly; the practitioner is always in the loop.

---

## How a new file type adopts the pattern

A new file type **adopts the pattern** by authoring a `Schema` value and four
modules — it never edits the shared scaffolding. The scaffolding is open for
extension, closed for modification: the extension point is the `Schema` value,
and adding a value does not require changing the code that consumes it.

To bring a new file type under the pattern:

1. **Author the `Schema`.** Describe the file type's sections in order, the
   canonical column set of each table, the prose slots (heading and position),
   and any conditional sections. This single value is the file type's
   structural definition.
2. **Write the parser** — file path to typed model. Signal structural parse
   failure via one of the two equivalent mechanisms defined in the
   four-artefact table: raise `UnparseableFileError` (fits single-file
   consumers) or return a tagged-union result whose failure branch carries a
   typed error reason (fits batch-iteration consumers).
3. **Write the serialiser** — typed model to canonical markdown, hand-editable
   and validator-clean.
4. **Write the validator** — exposing `validate_file`, delegating structure
   checks to the scaffolding's generic checkers against the `Schema`.
5. **Confirm round-trip stability** with a property test over adversarial
   inputs (empty conditional sections, special characters in prose, unicode).
6. **Register the schema version** in `_schema.py`'s `CURRENT_SCHEMA_VERSIONS`.

If the new file type needs a structural *kind* the scaffolding's descriptor
types cannot express, that is a scaffolding change — but an additive one (a new
descriptor variant), and it is the signal that the descriptor set was
incomplete. Adoption that requires editing an existing generic checker is a
violation of the pattern, not a use of it.

---

## See also

- `_format_scaffold.py` — the shared scaffolding: descriptor types, generic
  checkers, `Violation`, `UnparseableFileError`, and the archive-and-start-fresh
  helper.
- `_schema.py` — frontmatter and `schema_version` handling, which the
  scaffolding builds on rather than replaces.
- `pipeline-contracts.md` — the per-phase artefact contracts; structured files
  conforming to this pattern are the machine-readable side of those contracts.
