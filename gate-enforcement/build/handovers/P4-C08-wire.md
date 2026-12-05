# Handover: P4-C08-wire — Live `triage-bypass` rule (Slice G dogfood)

## Status: Complete
## Commit: pending
## Branch: main

## Files Created

None.

## Files Modified

- `gate-enforcement/SKILL.rules.toml` — appended one `[[rules]]`
  block (`disposition-write-requires-auq-after-finding`) with
  predicate type `triage-bypass`, plus a leading comment block
  documenting motivation, surface, marker shapes, and promotion
  criteria. Net diff: +52 lines.
- `gate-enforcement/specs/forward-notes.md` — appended counter-
  evidence to the open `predicate_context` parallel-dispatch defect
  (triage-bypass surfaces context correctly, so the cap isn't
  filtering uniformly) AND a new forward note for the spec-§4.10
  unanchored-disposition-regex defect that pass-2 review surfaced.

## Tests (verified)

Existing tests for the underlying predicate (P4-C08):
- `tests/unit/test_triage_bypass.py` — 31 unit tests passing.
- `tests/integration/test_triage_bypass_dispatch.py` — 4 acceptance
  tests passing.

Full regression: **1304 unit+integration tests passing** (stress
suite collection error is pre-existing and unrelated to this chunk).

No new tests added in this chunk (config-only edit).

TDD-1 exempted: config-only edit to dogfood manifest, no new code
surface. The predicate's user-facing behaviour is fully covered by
P4-C08's acceptance tests; this chunk's user-facing surface is the
manifest file itself, and Hard Gate 8 smoke (below) exercises the
end-to-end dispatch path against the live manifest.

realistic-fixture-not-applicable: pure configuration wiring, no
input boundary owned by this chunk; the predicate's realistic-
fixture coverage lives in P4-C08's TestRealisticFixture class.

## Test Command

Two live shell smokes against the project's own `SKILL.rules.toml`:

```bash
# Bypass scenario — expected outcome=warn (warn-mode dogfood policy)
mkdir -p /tmp/gvm-smoke-p4c08wire/gvm
cat > /tmp/gvm-smoke-p4c08wire/gvm/config.toml <<EOF
schema_version = 1
enabled_roots = ["$(pwd)"]
EOF
rm -f /tmp/gvm-smoke-p4c08wire/gvm/audit.jsonl && touch /tmp/gvm-smoke-p4c08wire/gvm/audit.jsonl
python3 -c "
import json
records = [
    {'v':1,'ts':'2026-05-24T12:00:00.000Z','outcome':'pass','event':'PreToolUse:Write','session_id':'s','rule_name':'<seed>','context':{'args':{'file_path':'r.md','content':'[Critical] x'}}},
    {'v':1,'ts':'2026-05-24T12:00:01.000Z','outcome':'pass','event':'PreToolUse:Write','session_id':'s','rule_name':'<seed>','context':{'args':{'file_path':'d.md','content':'Disposition: fix'}}},
]
with open('/tmp/gvm-smoke-p4c08wire/gvm/audit.jsonl','a') as f:
    for r in records: f.write(json.dumps(r)+chr(10))
"
GVM_CONFIG_PATH=/tmp/gvm-smoke-p4c08wire/gvm/config.toml \
GVM_REGISTRY_PATH=/tmp/gvm-smoke-p4c08wire/gvm/registered-skills.json \
GVM_AUDIT_PATH=/tmp/gvm-smoke-p4c08wire/gvm/audit.jsonl \
PYTHONPATH=src python3 -m gvm_hooks dispatch <<<'{"hook_event_name":"Stop","session_id":"s"}'
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke commands: see Test Command above. Two scenarios verified:

**Scenario 1 — bypass detected (warn-mode dogfood):**
Exit code: 0 (warn does not block per dogfood policy).

Structural assertions verified end-to-end through
`gvm_hooks.runtime.dispatch`:
- Manifest loaded all 6 rules cleanly (was 5 pre-wire,
  +disposition-write-requires-auq-after-finding).
- Audit log received one new record with
  `rule_name="disposition-write-requires-auq-after-finding"`,
  `outcome="warn"`, reason `"triage bypass: disposition write at
  session record index 1 followed finding write at index 0 with
  no intervening AskUserQuestion record"`.
- `predicate_context` fully populated:
  `{finding_record_index: 0, disposition_record_index: 1,
    findings_seen_total: 1, dispositions_seen_total: 1,
    session_records_scanned: 5}` — contrast with the open
  parallel-dispatch context-surfacing defect (forward-notes
  updated with this counter-evidence).

**Scenario 2 — proper triage (active pass):**
Same setup with an intervening `PreToolUse:AskUserQuestion`
record between the finding write and the disposition write.
Exit code: 0. Audit record: `outcome=pass, pass_kind=active`,
predicate_context `{findings_seen_total: 1,
dispositions_seen_total: 1, session_records_scanned: 6}`.

**Scenario 3 — word-boundary anchor verification (pass-2 fix):**
Same finding write followed by disposition-write content
`"prefix is harmless"` — predicate yields `outcome=pass,
pass_kind=active` (no false-fire on the `fix` substring in
"prefix"). Confirms the `\b(fix|defer|dismiss)\b` anchor change
eliminates the false-positive class without breaking true-positive
detection.

## Diff Summary

```
 SKILL.rules.toml             | 52 ++++++++++++++++++++
 specs/forward-notes.md       |  4 +-
 build/prompts/P4-C08-wire.md | 91 +++++++++++++++++++++++++++++
 build/handovers/P4-C08-wire.md | 175 +++++++++++++++++++++
```

Diff budget delta: 0

(No `*SKILL.md` files touched.)

## Code Review Findings

**Review passes:** `[(1, 0), (2, 0), (3, 0)]`

All three passes returned 0 Critical/Important findings. Hard Gate 3
convergence was achieved on pass 1; passes 2 and 3 were quality
polishing to fix Minor findings per `feedback_fix_all_findings`.

Pass-1 (Sonnet, GVM expert panel: Fagan / Brooks / Hunt & Thomas /
McConnell):
- **1 Minor**: rule name `triage-bypass-disposition-requires-auq`
  used predicate-type-as-subject rather than ADR-RA-008's
  subject-verb-object convention. Recommended renaming.
- **Fix**: renamed to `disposition-write-requires-auq-after-finding`
  (subject=`disposition-write`, verb=`requires`, object=
  `auq-after-finding`). Smoke re-verified.

Pass-2 (Sonnet, same panel, post-rename):
- **1 Minor (McConnell — Hunt & Thomas)**: `disposition_marker_regex
  = "(fix|defer|dismiss)"` was unanchored — would false-fire on
  `prefix`, `fixing`, `unfixable` etc. in ordinary prose.
- **Fix**: changed to `\b(fix|defer|dismiss)\b` with inline comment
  documenting the rationale. Live smoke verified true-positive
  preservation (`Disposition: fix` → warn) AND false-positive
  elimination (`prefix is harmless` → pass_kind=active).

Pass-3 (Sonnet, same panel, post-anchor-fix):
- **1 Minor (Fagan)**: comment referenced spec §4.10 without the
  reviewer being able to verify the section number. (The reference
  IS accurate — earlier work in this chunk confirmed §4.10 contains
  the triage-bypass spec.)
- **Fix**: refactored the comment to match the reviewer's
  recommended phrasing — behavioural rationale first, spec
  reference still present but as supplementary context, plus a
  forward-note pointer for the spec-example tightening.

**Parallel-site sweep (rule 26).** After the rename, grepped the
codebase for `triage-bypass-disposition` — found 3 occurrences in
`build/prompts/P4-C08-wire.md` (immutable historical record per
rule 8; left unchanged). No other parallel sites.

After the word-anchor fix, grepped for sibling unanchored regex in
`SKILL.rules.toml` — the `finding_marker_regex` is bracket-anchored
(`\[(Critical|Important)\]`), so the defect class doesn't recur
within the file. The spec §4.10 example IS unanchored — surfaced as
a forward-note rather than fixed in-flight (out-of-spec scope per
rule 25).

## Deviations from Spec

None for the predicate config schema — every field matches §4.10
exactly. The rule name follows ADR-RA-008 (subject-verb-object).
The regex anchors are tighter than §4.10's example (the spec
example is a schema demo, the rule is production).

## Surfaced Requirements

None new this chunk. Two existing surfaced items were updated in
`specs/forward-notes.md` with new evidence:

1. **Parallel-dispatch `predicate_context` surfacing defect** —
   counter-evidence added: triage-bypass surfaces its context
   fully, so the cap function isn't filtering uniformly. The
   defect is parallel-dispatch-specific.
2. **Spec §4.10 unanchored disposition regex** — new forward
   note. Recommended target: next docs-cleanup pass or rolled
   into a §4 spec-examples audit.

## Upstream Fixes

None.

## Notes for Downstream Chunks

- **6/6 dogfood rules live now.** GE-7 closed structurally (8/8
  predicates), and 6 of those 8 are wired live as dogfood rules
  (tool-sequence, paired-file, side-effect, content-shape,
  parallel-dispatch, triage-bypass). Remaining predicates
  (`artefact-existence`, `session-presence`, `citation-extraction`,
  `roster-validation`) are production-ready in the REGISTRY but
  not yet wired against the gate-enforcement project's own
  workflow.
- **Promotion-to-block discipline now needs an audit-window
  monitoring step.** Six warn-mode rules accumulating active-pass
  evidence; an explicit audit pass (review the audit log for the
  past 7 days, find rules with `pass_kind=active` rates > 0 and
  no unexpected warns, present each to the user for promotion
  decision) is the natural next step before Slice I.
- **The promotion-readiness audit IS itself the candidate for
  Slice A2** (P6-C06-audit subcommand) — `gvm-hooks audit` would
  produce the per-rule warn/active-pass tally that the
  promotion decision needs. Slice A2 was already on the
  deploy-blocker queue; this chunk's "6 rules in warn, now what"
  question makes it next-most-valuable after Slice I.

## Retrospective

What worked:
- The wire chunk's smoke ran end-to-end through the live manifest
  on the first try. The predicate's REGISTRY entry from P4-C08
  was complete and correct, so the only new artefact was 52
  lines of TOML.
- Pass-2 finding (word-boundary regex) was a genuinely useful
  catch — `fix` substring matching is exactly the kind of
  silent false-positive class that erodes trust in a dogfood
  rule over time. The reviewer earned its keep.
- Counter-evidence on the open parallel-dispatch context-
  surfacing defect arrived for free: this chunk's smoke output
  showed full predicate_context, narrowing the suspect from
  "global cap function" to "parallel-dispatch context shape".

What was harder:
- Naming. Mirroring `expect-parallel-agent-dispatch`'s predicate-
  type-as-subject form felt natural, but ADR-RA-008's subject-
  verb-object convention is the right authoring discipline.
  Convention drift across rule names is something the predicate-
  lint subcommand could enforce mechanically in a future chunk.
- The spec-example tightening defect-class (unanchored regex
  examples in spec fenced blocks) is a class, not an instance.
  Grepping the other §4.x fenced blocks for similar exposure
  would be worthwhile work for the §4 spec-examples audit chunk.
