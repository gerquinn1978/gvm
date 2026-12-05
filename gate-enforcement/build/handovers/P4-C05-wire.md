# Handover: P4-C05-wire — Slice E dogfood wiring (parallel-dispatch rule)

## Status: Complete
## Commit: (pending — this wire)
## Branch: main

## Files Created

None.

## Files Modified

- `gate-enforcement/SKILL.rules.toml` — appended one `[[rules]]`
  block (`expect-parallel-agent-dispatch`) with predicate type
  `parallel-dispatch`, plus a leading comment block documenting
  motivation, self-counting note, window rationale, and promotion
  criteria. Net diff: +59 lines.

## Tests (verified)

Existing tests for the underlying predicate (P4-C05):
- `tests/unit/test_parallel_dispatch.py` — 30 unit tests passing.
- `tests/integration/test_parallel_dispatch_dispatch.py` — 4
  acceptance tests passing.

Full regression: 1255 unit+integration passing.

No new tests added in this chunk (config-only edit).

TDD-1 exempted: config-only edit to dogfood manifest, no new code
surface. The predicate's user-facing behaviour was covered by
P4-C05's acceptance tests.

## Test Command

Smoke fire that produces an active-pass record against the project's
own manifest:

```bash
mkdir -p /tmp/gvm-smoke-p4c05/gvm
cat > /tmp/gvm-smoke-p4c05/gvm/config.toml <<EOF
schema_version = 1
enabled_roots = ["$(pwd)"]

[predicates]
parallel_dispatch_batch_window_ms = 10000
EOF
rm -f /tmp/gvm-smoke-p4c05/gvm/audit.jsonl && touch /tmp/gvm-smoke-p4c05/gvm/audit.jsonl
# Seed one prior PreToolUse:Agent record 500ms in the past
python3 -c "
import json
from datetime import datetime, timezone, timedelta
now = datetime.now(timezone.utc)
prior = now - timedelta(milliseconds=500)
ts = prior.strftime('%Y-%m-%dT%H:%M:%S.') + f'{prior.microsecond // 1000:03d}Z'
rec = {'v':1,'ts':ts,'outcome':'pass','event':'PreToolUse:Agent','session_id':'smoke-cluster','rule_name':'<seed>','context':{'args':{}}}
with open('/tmp/gvm-smoke-p4c05/gvm/audit.jsonl','a') as f:
    f.write(json.dumps(rec)+'\n')
"
NOW=$(python3 -c "from datetime import datetime,timezone; print(datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z'))")
PAYLOAD=$(python3 -c "import json; print(json.dumps({'hook_event_name':'PreToolUse','tool_name':'Agent','tool_input':{'description':'smoke','prompt':'x','subagent_type':'general-purpose'},'session_id':'smoke-cluster','timestamp':'$NOW'}))")
GVM_CONFIG_PATH=/tmp/gvm-smoke-p4c05/gvm/config.toml \
GVM_REGISTRY_PATH=/tmp/gvm-smoke-p4c05/gvm/registered-skills.json \
GVM_AUDIT_PATH=/tmp/gvm-smoke-p4c05/gvm/audit.jsonl \
PYTHONPATH=src python3 -m gvm_hooks dispatch <<<"$PAYLOAD"
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command: shown above. Exit code: 0.

Structural assertions verified:
- Manifest loaded all 5 rules cleanly (was 4 pre-wire;
  +expect-parallel-agent-dispatch).
- Audit log received one new record with
  `rule_name="expect-parallel-agent-dispatch"`, `outcome="pass"`,
  `pass_kind="active"` (seeded prior at 500ms, default-overridden
  window of 10000ms).
- Single-fire mode (no prior, default 100ms window) verified earlier
  in the smoke session: produces `outcome="warn"`,
  reason `"expected >= 2 concurrent Agent dispatches in same batch
  (window_ms=100); observed cluster of 1 (self + 0 prior in-window)"`.
- Latency: well under GE-N1 200ms PreToolUse budget.

Hard Gate 8 exempted: config-only edit, no new code surface change
(ADR-MH-04). Smoke evidence above is supplementary audit-trail.

## Diff Summary

```
 SKILL.rules.toml | 59 +++++++++++++++++++++++++++++++++++++++++++++++
```

Diff budget delta: 0

(No `*SKILL.md` files touched. The diff is to `SKILL.rules.toml`
which is not in the SKILL.md NFR-2 scope.)

## Code Review Findings

**Review passes:** `[(1, 0)]`

Clean on first review pass — no findings.

User explicitly authorised the config-edit shortcut over full chunk
discipline via AskUserQuestion in the prior session ("Config edit +
smoke pass (Recommended)"). Self-review checklist applied to the
TOML block found no defects.

Rationale for the shortcut: zero new code shipped. The predicate's
behaviour was reviewed exhaustively in P4-C05's 3-pass independent
review convergence loop (2 Important + 4 Minor closed across passes
1 and 2; pass 3 clean). The only new artefact is one TOML stanza
whose schema is mechanically validated by
`predicates/parallel_dispatch.py::SCHEMA` + `_shared.validate_config`.

## Deviations from Spec

None. Rule shape matches `specs/rule-authoring.md` §4.5 +
`specs/implementation-guide.md` §2.2 Slice E template exactly:

- `event = "PreToolUse:Agent"` (Slice E template event).
- `min_concurrent_agents = 2` (Slice E template default; the
  spec example uses N=2).
- `within_n_calls = 50` (upper safety cap; the spec example uses
  `within_n_calls = 1` for "same Agent batch", but per
  P4-C05's interpretation gap the per-rule field is the upper
  safety cap on session records scanned — not the temporal window
  — and 50 leaves headroom while keeping the linear scan cheap).

## Surfaced Requirements

**`predicate_context` not surfaced in audit record for active-pass
parallel-dispatch fires.** During smoke, the audit record's
`predicate_context` showed `cluster_size=None, window_ms=None,
priors_in_session=None` even though the predicate's `context` dict
populates those fields. The audit-record builder's
`cap_predicate_context` may be filtering them. Triage status:
**open** — needs investigation; not P4-C05-wire's defect but
surfaced during its smoke. Candidate chunk: audit-record context-
shape pass (or this is the existing-design — verify against
observability §5.1 spec).

User-facing rules reference doc remains outstanding — tracked in
memory as `project-dogfood-rules-user-docs`. Now must cover **5**
live rules.

## Upstream Fixes

None.

## Notes for Downstream Chunks

- **Live-rule count is now 5.** All warn / on_error=continue posture.
- **Promotion criterion for this rule** (warn → block):
  - At least one full `/gvm-code-review` panel session (4-Agent
    parallel dispatch) produces ≥1 `outcome=pass`, `pass_kind=active`
    record for this rule.
  - The "first fire of batch always blocks" issue (see self-counting
    note in the TOML comment) is either accepted (warn-mode absorbs
    the noise) or addressed via a "first-of-batch exemption"
    predicate-config field. Promotion to block likely needs the
    exemption; warn-mode is shippable as-is.
- **`predicate_context` surfacing.** The Surfaced Requirement above
  is the bigger downstream item — without surfaced context, the
  audit log's debug value for this rule is reduced (the human
  reader sees outcome+reason but not the cluster size or window
  the predicate actually saw).
- **Operator-tunable docs.** `[predicates]
  parallel_dispatch_batch_window_ms` is undocumented in any
  user-facing reference. Must be covered by the outstanding
  user-facing rules reference doc.

## Retrospective

What worked:
- The Slice E wiring template lifted cleanly from impl-guide §2.2.
  No on-this-project narrowing was needed (unlike Slice D which
  had to pivot from SKILL.md→specs/ because this project has no
  SKILL.md).
- The smoke confirmed both warn (no cluster) AND active-pass
  (seeded cluster) paths in one session. The seeded prior + widened
  window + 500ms offset pattern from P4-C05's pass-2 acceptance-
  test fix carried over directly to the smoke recipe.

What was harder:
- `predicate_context` not surfacing in the audit record was an
  unexpected smoke finding (surfaced requirement above). Not
  fatal — the wiring is sound — but reduces post-hoc debug value
  for this rule until investigated.
- Default 100ms window is genuinely tight for sequential subprocess
  fires (the natural smoke pattern). Smoke needed the
  `[predicates]` table override to demonstrate active pass. In a
  real `/gvm-code-review` session, the panel dispatch happens
  within ~10ms intra-batch and the 100ms default is the right
  number — but smoke can't replicate that timing from shell
  invocations.
