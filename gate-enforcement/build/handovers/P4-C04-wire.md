# Handover: P4-C04-wire — Slice D dogfood wiring (content-shape rule)

## Status: Complete
## Commit: b4ae7b1
## Branch: main

## Files Created

None.

## Files Modified

- `SKILL.rules.toml` — appended one `[[rules]]` block
  (`specs-md-must-have-changelog-section`) with predicate type
  `content-shape`, plus a leading comment block documenting the
  deviation from the impl-guide Slice D template (Hard Gates →
  Changelog; SKILL.md → specs/[!f]*.md). Net diff: +50 lines.

Shipped in the same commit as P4-C02-wire (b4ae7b1) per user
authorisation to batch both wirings.

## Tests (verified)

Existing tests for the underlying predicate (P4-C04):
- `tests/unit/test_content_shape.py` — unit tests passing.
- Content-shape integration tests under `tests/integration/`
  passing.

No new tests added in this chunk (config-only edit).

TDD-1 exempted: config-only edit to dogfood manifest, no new code
surface. The predicate's user-facing behaviour was covered by
P4-C04's acceptance tests.

## Test Command

Smoke (Stop event dispatch against the project's own manifest):

```bash
NOW=$(python3 -c "from datetime import datetime,timezone; print(datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z'))")
PAYLOAD=$(python3 -c "import json; print(json.dumps({'hook_event_name':'Stop','session_id':'smoke-2rules','timestamp':'$NOW'}))")
GVM_CONFIG_PATH=/tmp/gvm-smoke-2rules/gvm/config.toml \
GVM_REGISTRY_PATH=/tmp/gvm-smoke-2rules/gvm/registered-skills.json \
GVM_AUDIT_PATH=/tmp/gvm-smoke-2rules/gvm/audit.jsonl \
PYTHONPATH=src python3 -m gvm_hooks dispatch <<<"$PAYLOAD"
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command: `python3 -m gvm_hooks dispatch` with the `Stop`
payload shown above, against the project's own `SKILL.rules.toml`
(now including `specs-md-must-have-changelog-section`).

Exit code: 0

Structural assertions verified:
- Audit log received one record with
  `rule_name="specs-md-must-have-changelog-section"`,
  `outcome="pass"`, `pass_kind="active"` — the glob
  `specs/[!f]*.md` matched all current specs except
  `forward-notes.md`, and every matched file contains
  `## Changelog` (verified independently via
  `grep -L "^## Changelog" specs/*.md` returning only
  `specs/forward-notes.md`).
- End-of-run summary reports `active_pass=2, pass_through=2,
  warn=0, block=0, error=0` across all 4 rules.
- Total dispatch latency: 1ms (well under the GE-N1 200ms
  PreToolUse budget; Stop budget is more lax).

Hard Gate 8 exempted: config-only edit, no new code surface
change (ADR-MH-04). Smoke evidence above is supplementary
audit-trail.

## Diff Summary

Same commit (b4ae7b1) as P4-C02-wire; combined diff is
`SKILL.rules.toml` | 97 +++++++. Per-rule attribution:
- P4-C02-wire (side-effect): ~47 lines
- P4-C04-wire (content-shape): ~50 lines

Diff budget delta: 0

(No `*SKILL.md` files touched.)

## Code Review Findings

Review passes: [(1, 0)]

Clean on first review pass — no findings; pass_log: [(1, 0)].

Same authorised shortcut as P4-C02-wire: user picked "Config edit
+ smoke pass" via AskUserQuestion. Self-review checklist applied
to the TOML block and found no defects.

The narrowing decision (impl-guide template "SKILL.md must have
## Hard Gates" → dogfood-rule "specs/[!f]*.md must have ## Changelog")
was made during self-review when the executor verified that this
project has no SKILL.md (`find . -maxdepth 3 -name SKILL.md`
returned empty). The deviation is recorded in the prompt + this
handover's "Deviations from Spec" section.

## Deviations from Spec

**Deviation from impl-guide §2.2 Slice D template.**

Template rule: "Every `SKILL.md` written must contain `## Hard
Gates` section."

Shipped rule: "Every `specs/[!f]*.md` (excluding `forward-notes.md`)
must contain `## Changelog` at Stop."

Rationale: The gate-enforcement project has no SKILL.md (verified
by `find . -maxdepth 3 -name SKILL.md` returning empty — this
project is a plugin distributed as `gvm-hooks`, not a Claude
skill). Applying the template literally would create a perpetually
vacuous rule — the exact failure mode that the prior
`log-expert-after-shared-rules` rule exhibited (22 consecutive
vacuous passes, 0 active) before its 2026-05-23 anchor redesign.
The narrowed rule targets a real on-this-project invariant
(shared rule 22 Changelog discipline) so dogfood produces
informative `pass_kind=active` records, not noise.

The original impl-guide template still stands for projects that
DO have SKILL.md files — it remains the canonical "Slice D
shape" for distribution.

## Surfaced Requirements

**Tighter glob exclusion mechanism for content-shape.**

The bracket-exclusion `specs/[!f]*.md` works today but is brittle:
any future spec whose filename starts with `f` would be silently
excluded. A robust solution would add an `exclude_glob` config key
to `content-shape` so the inclusion + exclusion can be expressed
without filename-prefix coupling. Triage status: **open** —
awaiting first prompt at next checkpoint. Not promoted to
`requirements.md` yet because the workaround is functional and
the impact is bounded (one project, one known excluded file).

## Upstream Fixes

None.

## Notes for Downstream Chunks

- **Companion to P4-C02-wire** (same commit b4ae7b1). The two
  wirings should be considered together for promotion review.
- **Promotion criterion for this rule**: after one full
  `/gvm-tech-spec` round completes producing/editing specs, with
  this rule logging `outcome=pass`, `pass_kind=active` and no
  false positives. Then surface the warn→block promotion question.
- **Bracket-exclusion fragility** (see Surfaced Requirements): if
  this project ever gains a `specs/f*.md` file, the rule will
  silently exclude it. A future chunk could add an `exclude_glob`
  config key to `content-shape` and replace the bracket trick
  with explicit exclusion.

## Retrospective

What worked:
- The narrowing decision (template SKILL.md → real-on-this-project
  invariant) caught what would otherwise have been a vacuous-pass
  rule. The previous 22-vacuous-pass failure mode of
  `log-expert-after-shared-rules` was the inciting evidence; the
  pattern is now visible and avoidable at wiring time.
- One-record-per-match behaviour was better than expected. The
  ADR-RA-007 comment "predicate fires once per match" suggested
  N audit records per Stop (one per spec). Empirically it produced
  one aggregate record — verified in the smoke output. Either the
  ADR comment is over-stated or the predicate aggregates; worth
  documenting in a future round of code review on this predicate.

What was harder:
- Glob exclusion of forward-notes.md is brittle (see Surfaced
  Requirements). The bracket trick is a workaround, not a
  contract-level fix.
- Like P4-C02-wire, the ADR-MH-04 exemption required user
  authorisation. Lesson is the same: config-tier chunks deserve
  an AskUserQuestion checkpoint to confirm the shortcut.
