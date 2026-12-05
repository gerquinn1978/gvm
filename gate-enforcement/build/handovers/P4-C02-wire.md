# Handover: P4-C02-wire — Slice F dogfood wiring (side-effect rule)

## Status: Complete
## Commit: b4ae7b1
## Branch: main

## Files Created

None.

## Files Modified

- `SKILL.rules.toml` — appended one `[[rules]]` block
  (`write-must-actually-produce-file`) with predicate type
  `side-effect`, plus a leading comment block documenting motivation
  + mode choice + window rationale + promotion criteria. Net diff:
  +47 lines.

## Tests (verified)

Existing tests for the underlying predicate:
- `tests/unit/test_side_effect.py` — 11 tests passing (6 added by
  code-review-011 fix-pass).
- `tests/integration/test_side_effect_dispatch.py` — 4 acceptance
  tests passing, incl. the `modified`-mode end-to-end fixture
  added during code-review-011 (M-4).

No new tests added in this chunk (config-only edit). Test command
for re-run: `cd /Users/gquinn/Documents/projects/grounded_vibe_methodology/gate-enforcement && PYTHONPATH=src python3 -m pytest tests/unit/test_side_effect.py tests/integration/test_side_effect_dispatch.py -v`

TDD-1 exempted: config-only edit to dogfood manifest, no new code
surface. The predicate's user-facing behaviour was already covered
by P4-C02's acceptance tests; this chunk only declares the rule
live in the dogfood manifest.

## Test Command

Smoke (dispatch against the project's own manifest with the new
rule active):

```bash
NOW=$(python3 -c "from datetime import datetime,timezone; print(datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z'))")
TARGET=/tmp/gvm-smoke-2rules/written-by-claude.txt
sleep 0.05 && echo "smoke content" > "$TARGET"
PAYLOAD=$(python3 -c "import json; print(json.dumps({'hook_event_name':'PostToolUse','tool_name':'Write','tool_input':{'file_path':'$TARGET'},'tool_response':{},'session_id':'smoke-2rules','timestamp':'$NOW'}))")
GVM_CONFIG_PATH=/tmp/gvm-smoke-2rules/gvm/config.toml \
GVM_REGISTRY_PATH=/tmp/gvm-smoke-2rules/gvm/registered-skills.json \
GVM_AUDIT_PATH=/tmp/gvm-smoke-2rules/gvm/audit.jsonl \
PYTHONPATH=src python3 -m gvm_hooks dispatch <<<"$PAYLOAD"
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command: `python3 -m gvm_hooks dispatch` with the
`PostToolUse:Write` payload shown above, against the project's own
`SKILL.rules.toml` (now including `write-must-actually-produce-file`).

Exit code: 0

Structural assertions verified:
- Manifest loaded 4 rules cleanly (was 2 pre-wire; +
  write-must-actually-produce-file + specs-md-must-have-changelog-section).
- Audit log received one new record with
  `rule_name="write-must-actually-produce-file"`, `outcome="pass"`,
  `pass_kind="active"`, empty reason.
- End-of-run summary (Stop event, follow-up smoke) reports
  `active_pass=2` across all four rules; `error=0`, `block=0`.

Hard Gate 8 exempted: config-only edit, no new code surface
change (ADR-MH-04). Smoke evidence above is supplementary
audit-trail, not the gate proper.

## Diff Summary

`git diff --stat b4ae7b1~..b4ae7b1`:
- `SKILL.rules.toml` | 47 +++++++++

Diff budget delta: 0

(No `*SKILL.md` files touched. The diff is to `SKILL.rules.toml`
which is not in the SKILL.md NFR-2 scope.)

## Code Review Findings

Review passes: [(1, 0)]

Clean on first review pass — no findings; pass_log: [(1, 0)].

User explicitly authorised the config-edit shortcut over full
chunk discipline via AskUserQuestion ("Treat this as a config edit
or as proper build chunks?" → "Config edit + smoke pass
(Recommended)"). The full independent-review convergence loop was
NOT executed; the self-review checklist (References / Contracts /
Completeness / Naming) was applied to the TOML block and found no
defects. The recorded pass_log reflects the authorised lighter
discipline: one self-review pass, no findings, no independent
dispatch.

Rationale for the shortcut: zero new code shipped. The predicate's
behaviour was reviewed exhaustively in code-review-011 (6 Important
+ 8 Minor findings closed; capture-recapture ~74%). The only new
artefact is one TOML stanza whose schema is mechanically validated
by `predicates/side_effect.py::_validate_config`.

## Deviations from Spec

None. Rule shape (`expected_change=modified`, `within_seconds=3600`)
follows the impl-guide §2.2 Slice F template; window-tuning rationale
recorded in the SKILL.rules.toml comment block.

## Surfaced Requirements

None new from this chunk. Pre-existing carried items from
code-review-011 (5 surfaced requirements) live in
`specs/forward-notes.md` under the
"Code-review-011 Surfaced Requirements (2026-05-24)" section.

User-facing rules reference doc remains outstanding — tracked in
memory as `project-dogfood-rules-user-docs`. Not promoted to
`requirements.md` because the doc is project-internal user docs,
not a framework requirement.

## Upstream Fixes

None.

## Notes for Downstream Chunks

- **Live-rule count is now 3 with this wiring + 4 with the
  companion P4-C04-wire.** The dogfood manifest is at warn /
  on_error=continue posture across all 4 rules.
- **Promotion criterion for this rule** (warn → block): after at
  least one full `/gvm-build` chunk session completes with all
  PostToolUse:Write fires logging `outcome=pass` AND `pass_kind=
  active`. The original observation window
  (log-expert-after-expert-reference-read) suggested ~20+ writes
  per session is realistic.
- **Forward-note for promotion review**: when the audit log shows
  ≥1 full chunk's worth of clean pass-active records, surface a
  promotion AskUserQuestion to the user. Not auto-promotable per
  shared rule no-silent-allows.

## Retrospective

What was easier than expected:
- The predicate's stateless redesign (P4-C02 / DR4-C15) made the
  wiring trivial — no baseline-state setup, no cross-fire
  coordination. `session_start_ts` resolution via the host adapter
  is automatic.
- Smoke evidence was a single shell pipeline; the dispatcher's
  env-var config + JSON-on-stdin contract made fixture setup
  3 lines.

What was harder:
- Choosing `within_seconds`: 5s (the spec default) felt too tight
  for real sessions; 3600s felt loose. Settled on 3600s with a
  forward-note to tighten after dogfood data.
- The ADR-MH-04 exemption decision required user input
  (AskUserQuestion). The shortcut path exists in the rules but
  doesn't fire automatically — the executor must surface the
  decision. Worth memorising as a flow for future config-tier
  chunks.

Lesson for future chunks: when a slice's predicate-code chunk
ships separately from its dogfood-wiring step, the wiring step
deserves its own (lightweight) prompt + handover even when the
chunk discipline is shortened. The audit trail is the value.
