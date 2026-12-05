# Build Prompt: P4-C02-wire — Slice F dogfood wiring (side-effect rule)

## Chunk Summary

Wires the `side-effect` predicate (shipped in P4-C02) into the
gate-enforcement project's own `SKILL.rules.toml` as the live rule
`write-must-actually-produce-file`. This is the slice-completion step
of Slice F per `specs/implementation-guide.md` §2.2 — the predicate
code shipped in P4-C02; this chunk closes the loop by making the rule
live in dogfood.

**ADR-MH-04 exemption claimed (recorded in handover).** This chunk
ships zero new code — pure config edit to one TOML file. No new
test surface, no module boundary, no user-facing CLI change. The
predicate's behaviour was covered by P4-C02's unit + integration
tests (1222 passing post-code-review-011); the only new artefact
here is the dogfood manifest entry.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | *Mythical Man-Month* | Conceptual integrity: rule wording must match the predicate's stated contract (`expected_change="modified"` semantics from rule-authoring §4.2). |
| McConnell | *Code Complete* | Defensive defaults: warn / on_error=continue as first-dogfood-pass posture per existing manifest precedent (rules 1 + 2). |
| Fagan | Software Inspection | Author preparation: prompt + handover record the wiring decision and smoke evidence so future reviewers can audit. |

## Git Strategy

Current branch (`main`). Single-file edit; no need for a feature
branch or worktree.

## Dependencies (completed chunks)

- **P4-C02** (`build/handovers/P4-C02.md`) — shipped the `side-effect`
  predicate with stateless-redesign semantics (DR4-C15). Three modes:
  `created` (ctime within `within_seconds` of session_start_ts),
  `modified` (mtime ≥ session_start_ts AND delta ≤ within_seconds —
  the post-I-3 fix from code-review-011), `deleted` (file absent).
- **P1-C03 + extension** — host adapter parses `PostToolUse:Write`
  events with `session_start_ts` resolution. Required because the
  rule fires on `event = "PostToolUse:Write"` and the predicate
  reads `event.session_start_ts`.
- **Code-review-011** (`code-review/code-review-011.html`) — closed
  6 Important + 8 Minor findings on P4-C02 (I-3 was the
  `modified`-mode semantics fix). Verified the predicate is
  production-ready before dogfood wiring.

## Deliverables

- `SKILL.rules.toml` — append one `[[rules]]` block plus its
  predicate config. Single file modified, no new files.

## Spec Excerpt

**From `specs/rule-authoring.md` §4.2:**

```toml
[rules.predicate.config]
after_tool = "Write"
target_path_from_arg = "file_path"
expected_change = "modified"
within_seconds = 5
```

`modified` mode: pass iff target exists AND
`0 <= (mtime - session_start_ts) <= within_seconds` (post-I-3
semantics — see P4-C02 handover § Code Review Findings).

**From `specs/implementation-guide.md` §2.2 Slice F:**

> "After Write of `file_path`, verify the file actually exists on
> disk with `ctime` near session start. Required parts: P4-C02
> (side-effect predicate). GE-7 (6/8: side-effect)."

## Rule shape decision

- `expected_change`: chose **`modified`** (not `created`). Created
  would false-fire on every Edit of an existing file. Modified
  passes for both create-new and edit-existing under stateless
  PostToolUse semantics.
- `within_seconds`: chose **3600** (1 hour). Sessions can run
  long; legitimate writes late in a 45-minute session must pass.
  Tighten only after dogfood data shows the tail is unused.
- `enforcement`: **warn** + `on_error: continue` per the existing
  manifest's first-dogfood-pass convention.
- `failure_mode`: **contract-drift** — file-on-disk vs
  file-as-claimed is the contract being asserted.

## TDD Approach

**Hard Gate 8 exempted: config-only edit, no new code surface
change** (ADR-MH-04). The predicate's behaviour is already covered
by:

- `tests/unit/test_side_effect.py` — 11 unit tests including 6
  added in code-review-011 fix-pass (negative boundary, upper
  boundary, empty session_start_ts, naive-ISO tz fallback,
  single-Z strip semantics, non-UTC offset).
- `tests/integration/test_side_effect_dispatch.py` — 4 acceptance
  tests including the M-4 `modified`-mode end-to-end fixture
  added during code-review-011.

The dogfood-specific smoke runs the dispatcher with a synthetic
`PostToolUse:Write` payload against the gate-enforcement project's
own manifest and asserts the new rule fires `outcome=pass`,
`pass_kind=active`.

## Review Criteria

**ADR-MH-04 exemption + the user explicitly authorised the
config-edit shortcut** (per AskUserQuestion answered "Config edit +
smoke pass (Recommended)" before edit). Independent-review
convergence loop NOT executed. Self-review checklist applied to
the TOML block:

- References: predicate type string `side-effect` resolves to the
  registered predicate (verified via manifest schema load).
- Contracts: config keys (`after_tool`, `target_path_from_arg`,
  `expected_change`, `within_seconds`) match the schema enforced
  by `predicates/side_effect.py::_validate_config`.
- Completeness: warn-mode + on_error=continue + failure_mode
  follow existing rule precedent in same file.
- Naming: `write-must-actually-produce-file` follows ADR-RA-008
  (`<subject>-<verb>-<object>`, kebab-case).
