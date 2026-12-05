# Build Prompt: P4-C04-wire — Slice D dogfood wiring (content-shape rule)

## Chunk Summary

Wires the `content-shape` predicate (shipped in P4-C04) into the
gate-enforcement project's own `SKILL.rules.toml` as the live rule
`specs-md-must-have-changelog-section`. This is the slice-completion
step of Slice D per `specs/implementation-guide.md` §2.2 — the
predicate code shipped earlier; this chunk closes the loop by making
the rule live in dogfood.

The impl guide's Slice D template rule was "every SKILL.md written
must contain `## Hard Gates`", but the gate-enforcement project has
no SKILL.md (it's a plugin, not a Claude skill). The rule is narrowed
to a real invariant on THIS project: every spec under `specs/` (except
the deliberately unstructured `forward-notes.md`) must contain
`## Changelog` per shared rule 22.

**ADR-MH-04 exemption claimed.** Pure config edit, no new code, no
test surface change. Predicate behaviour covered by P4-C04 tests.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | *Mythical Man-Month* | Conceptual integrity: rule wording matches predicate contract (`path_glob` + `must_contain`). |
| Fowler | *Refactoring* | Intention-revealing names: `specs-md-must-have-changelog-section` says what fails when it fires. |
| Fagan | Software Inspection | Author preparation: the dogfood deviation from the impl-guide template (Hard Gates → Changelog, SKILL.md → specs/) is recorded here for audit. |

## Git Strategy

Same commit as Slice F wiring (`b4ae7b1`). User authorised batching
both in one config-edit pass.

## Dependencies (completed chunks)

- **P4-C04** — `content-shape` predicate with three path forms per
  ADR-RA-007 (`path`, `path_glob`, `path_in_payload`) and four
  assertion kinds (`must_match_regex`, `must_contain`,
  `must_be_valid_json`, `must_be_valid_toml`).
- **Shared rule 22** (Changelog discipline) — establishes that every
  spec carries a Changelog table. Verified: only `forward-notes.md`
  lacks one (intentional per shared rule 24).

## Deliverables

- `SKILL.rules.toml` — append one `[[rules]]` block plus its
  predicate config. Single file modified.

## Spec Excerpt

**From `specs/rule-authoring.md` §4.4:**

```toml
[rules.predicate.config]
on_missing_file = "fail"                     # required
path_glob = "docs/*.md"                      # one of three path forms
must_contain = "Hard Gates"                  # one of four assertions
```

`path_glob` resolves at predicate eval time via `pathlib.Path.cwd()
.glob(pattern)`. The predicate fires once per match (Brooks
first-fail diagnostic per ADR-RA-007).

**From `specs/implementation-guide.md` §2.2 Slice D:**

> "Every `SKILL.md` written must contain `## Hard Gates` section.
> Required parts: P4-C04 (content-shape predicate). GE-7 (4/8:
> content-shape)."

## Rule shape decision (deviation from impl-guide template)

The impl-guide template targets SKILL.md files. This project has
no SKILL.md — it's a plugin (the SKILL.md files it gates against
live in `../grounded-vibe-methodology/skills/*/`, outside this
project's `enabled_roots`). Applying the template literally would
produce a perpetually-vacuous rule (same failure mode as the
original `log-expert-after-shared-rules` rule that produced 22
consecutive vacuous passes — see SKILL.rules.toml comment block
on 2026-05-23 anchor redesign).

Narrowed to a real invariant on this project:

- **glob**: `specs/[!f]*.md` — excludes `forward-notes.md` which is
  deliberately free-form per shared rule 24. Bracket exclusion is
  brittle if a future spec starts with `f`; acceptable trade-off
  vs perpetual vacuous warns.
- **assertion**: `must_contain = "## Changelog"` — bare-substring
  match (cheaper than regex, and the section header is unambiguous).
- **on_missing_file**: `skip` — glob expansion already filters to
  extant files; the `skip` keeps the predicate harmless if a file
  vanishes between expansion and read.
- **event**: `Stop` — runs once per session at end, evaluates all
  matched files; aggregates to one audit record per match.
- **enforcement**: warn + on_error=continue + failure_mode=
  coverage-gap.

## TDD Approach

**Hard Gate 8 exempted: config-only edit** (ADR-MH-04). Predicate
behaviour covered by `tests/unit/test_content_shape.py` + the
content-shape integration tests under `tests/integration/`. The
dogfood-specific smoke runs the dispatcher with a synthetic `Stop`
payload against the project manifest and asserts the new rule fires
`outcome=pass`, `pass_kind=active` because all currently-extant
specs (matched by the glob) contain `## Changelog`.

## Review Criteria

ADR-MH-04 exemption + user-authorised shortcut (same AskUserQuestion
as P4-C02-wire). Self-review checklist applied:

- References: predicate type `content-shape` resolves; `path_glob`
  schema accepted by `predicates/content_shape.py::_validate_config`.
- Contracts: assertion key + value pair (`must_contain`) is one of
  the four valid forms.
- Completeness: `on_missing_file` provided (required field).
- Naming: `specs-md-must-have-changelog-section` follows
  ADR-RA-008. Deviation from impl-guide template (Hard Gates →
  Changelog, SKILL.md → specs/) recorded above.
