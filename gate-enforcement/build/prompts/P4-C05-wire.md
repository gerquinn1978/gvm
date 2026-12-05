# Build Prompt: P4-C05-wire — Slice E dogfood wiring (parallel-dispatch rule)

## Chunk Summary

Wires the `parallel-dispatch` predicate (shipped in P4-C05) into the
gate-enforcement project's own `SKILL.rules.toml` as the live rule
`expect-parallel-agent-dispatch`. Slice-completion step of Slice E
per `specs/implementation-guide.md` §2.2: the predicate code shipped
earlier; this chunk closes the loop by declaring the live rule.

Rule shape: `event = "PreToolUse:Agent"`,
`enforcement = "warn"`, `on_error = "continue"`,
`failure_mode = "coverage-gap"`,
`min_concurrent_agents = 2`, `within_n_calls = 50`.

**ADR-MH-04 exemption claimed** (config-only edit; no new code
surface; predicate behaviour covered exhaustively by P4-C05's
30 unit + 4 integration tests).

## Expert Panel

| Expert | Work | Role in This Chunk |
|---|---|---|
| Brooks | *Mythical Man-Month* | Conceptual integrity: rule wording matches the predicate's stated contract (`PreToolUse:Agent` + cluster ≥ 2 within wall-clock window). |
| McConnell | *Code Complete* | Defensive defaults: warn / on_error=continue / failure_mode=coverage-gap as first-dogfood-pass posture per existing manifest precedent (rules 1-4). |
| Fagan | Software Inspection | Author preparation: prompt + handover record the wiring decision; deviation rationale + promotion criteria for the audit trail. |

## Git Strategy

Current branch (`main`). Single-file edit.

## Dependencies (completed chunks)

- **P4-C05** (`build/handovers/P4-C05.md`) — shipped the
  `parallel-dispatch` predicate. 30 unit + 4 integration tests
  passing. Review converged at pass-3 (0 findings).
- **P1-C03 + Stop-event extension** — host adapter emits
  `PreToolUse:Agent` records with `ts`, `session_id`.
- **P3-C04 / P3-C04b** — `audit.query.iter_records` with
  `session_id` filter (consumed by predicate).

## Carried Notes from Prior Chunks

None for P4-C05-wire (the `_read_window_ms` DRY forward-note targets
a future `[predicates]`-consumer chunk, not this wiring chunk).

## Deliverables

- `gate-enforcement/SKILL.rules.toml` — append one `[[rules]]` block
  plus its predicate config and a leading comment block. Single file
  modified. No new files.

## Spec Excerpt

**From `specs/implementation-guide.md` §2.2 Slice E:**

> When an Agent is dispatched, expect ≥ N concurrent Agent
> invocations in the same batch. Required parts: P4-C05
> (parallel-dispatch predicate). GE-7 (5/8: parallel-dispatch).

**From `specs/rule-authoring.md` §4.5:**

```toml
[rules.predicate.config]
min_concurrent_agents = 2
within_n_calls = 1                           # 1 = same Agent batch
```

## Rule shape decision

- **`min_concurrent_agents = 2`** — the Slice E template default.
  Two concurrent Agent calls = a real parallel dispatch (not just
  a sequential pair). The framework uses 4-Agent parallel dispatch
  during `/gvm-code-review` panels — easily satisfies the threshold
  on at least one fire per batch.
- **`within_n_calls = 50`** — generous upper safety cap on session
  records searched (mirrors `citation-extraction` window semantics).
  Real sessions can accumulate hundreds of audit records; the
  predicate scans the tail-N records for clustering. 50 is
  comfortably above any plausible parallel-batch size (the
  framework's largest known parallel dispatch is 8 agents) while
  bounded enough to keep the linear scan cheap.
- **Window** (`[predicates] parallel_dispatch_batch_window_ms`):
  global default 100ms — operator-tunable per `~/.claude/gvm/config.toml`,
  not declared per-rule. The default suits Claude Code's observed
  ~10ms intra-batch dispatch latency with a 10x safety margin.
- **`enforcement = "warn"`** + `on_error = "continue"` — first
  dogfood-pass posture matching rules 1-4 in this file.
- **`failure_mode = "coverage-gap"`** — when the framework runs a
  panel that should be parallel but isn't, the gap between the
  enforcement model ("panels MUST run in parallel" per
  `/gvm-code-review` Hard Gate 1) and the observed behaviour IS the
  coverage gap.

## Self-counting note (carry from P4-C05 retrospective)

The predicate's anchor "now" is `iso_now()` at predicate-eval time.
The currently-firing event's audit record is NOT yet in the audit
log when PreToolUse predicates run (the writer holds the lock; the
predicate reads first). The predicate counts self as 1 and adds
prior in-window Agent records. Practically: a batch of N parallel
Agent dispatches produces N hook fires, each running its predicate
independently:
- Fire #1: 0 priors, cluster = 1 → block (won't satisfy threshold 2).
- Fire #2: 1 prior, cluster = 2 → active pass.
- Fire #3+: ≥2 priors → active pass.

So a batch of 2 produces one block + one active. A batch of 3+
produces one block + N-1 actives. The rule's purpose is to
**confirm parallelism HAPPENED** at least once per session — which
the active fires do; the leading block fire is the cost of stateless
detection. Acceptable for warn-mode; revisit on the warn→block
promotion decision.

## TDD Approach

**Hard Gate 8 exempted: config-only edit, no new code surface
change** (ADR-MH-04). Predicate behaviour covered by P4-C05's
30 unit + 4 integration tests. The wiring-specific smoke runs the
dispatcher with a synthetic `PreToolUse:Agent` payload against the
project's own manifest and asserts the new rule fires.

## Review Criteria (Self-Review Loop)

Same authorised shortcut as P4-C02-wire and P4-C04-wire (config-only
edits ride the user-authorised "Config edit + smoke pass" shortcut
established in the prior session). Self-review checklist applied to
the new TOML block:

- **References:** predicate type `parallel-dispatch` resolves to the
  registered predicate (now in REGISTRY at v0.x post-P4-C05).
- **Contracts:** config keys (`min_concurrent_agents`,
  `within_n_calls`) match the schema enforced by
  `predicates/parallel_dispatch.py::SCHEMA`.
- **Completeness:** warn-mode + on_error=continue + failure_mode
  follow existing rule precedent in this file.
- **Naming:** `expect-parallel-agent-dispatch` follows ADR-RA-008
  (`<subject>-<verb>-<object>`, kebab-case).

## Notes for downstream

- **Live-rule count is now 5 with this wiring.** All warn /
  on_error=continue posture.
- **Promotion criterion** (warn → block): observe at least one full
  `/gvm-code-review` panel session (4 simultaneous Agent dispatches)
  producing ≥1 `outcome=pass`, `pass_kind=active` audit record for
  this rule. Not auto-promotable per shared rule no-silent-allows.
- **Outstanding user-facing rules doc** (memory
  `project_dogfood_rules_user_docs`) — must now cover all 5 live
  rules.
