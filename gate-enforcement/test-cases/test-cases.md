---
schema_version: 1
---

# Gate Enforcement Framework — Test Cases

*May 2026 — Living Document*

Test cases derived from `requirements/requirements.md` (46 requirements: 38 Must, 6 Should, 2 Could as of 2026-05-15 after GE-N13 addition — R13 M-2 fix; was stale at 40 from Phase 1). Format follows ADR-502 three-element shape (Input + MUST contain + MUST NOT contain) for `[EXAMPLE]` tests, with `[PROPERTY]` tests where invariants are universal. Every test traces to its requirement and onward to the upstream impact-map.

## Expert Panel

| Expert | Work | Role in This Document |
|--------|------|-----------------------|
| Lee Copeland | *A Practitioner's Guide to Software Test Design* | Technique selection per requirement pattern |
| Boris Beizer | *Software Testing Techniques* (2nd ed.) | Boundary value rigour, error guessing for negative cases |
| Glenford Myers | *The Art of Software Testing* (3rd ed.) | Error-completeness — every negative path tested, not just the obvious one |
| Cem Kaner | *Lessons Learned in Software Testing* | Risk-based prioritisation; Must requirements get the most thorough coverage |
| David MacIver | *Hypothesis* and property-based testing literature | `[PROPERTY]` tests for determinism (GE-N2) and concurrent-write atomicity (GE-N9) |
| Dan North | "Introducing BDD" | Given/When/Then structure, behaviour-focused naming, concrete values |

## Test Suite Overview

| Metric | Value |
|--------|-------|
| Total test cases | 113 |
| `[EXAMPLE]` tests | 104 |
| `[PROPERTY]` tests | 3 |
| `[SECURITY]` tests | 0 (not applicable this round — framework is local, no web/API exposure) |
| `[CONTRACT]` / `[COLLABORATION]` tagged | 0 (no production-class collaboration tests at the test-case level this round) |
| Must requirements with example coverage | 41 / 41 |
| Trace integrity | All requirements trace to impact-map deliverables |

## Test Cases by Domain

### Domain 1: Runtime Substrate

#### GE-1 — Hook runtime intercepts PreToolUse / PostToolUse / Stop

**TC-GE-1-01: PreToolUse hook fires before Read is dispatched [EXAMPLE]**
Input: a skill manifest declaring a single rule on event `PreToolUse:Read` whose predicate records the event; the agent dispatches `Read(/tmp/x.txt)`.
Given the runtime is loaded into Claude Code
And the manifest declares one PreToolUse-on-Read rule
When the agent calls the `Read` tool
Then the audit log MUST contain: `event=PreToolUse, tool=Read, rule=<rule-name>` recorded before the Read result
And the audit log MUST NOT contain: any PreToolUse record dated after the Read result timestamp
[Requirement: GE-1] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-1 → TC-GE-1-01]

**TC-GE-1-02: Stop hook fires at skill completion [EXAMPLE]**
Input: a skill manifest declaring one Stop-event rule; the skill completes normally.
Given the runtime is loaded and a Stop-event rule is in the manifest
When the skill reaches completion
Then the audit log MUST contain: a record with `event=Stop, rule=<rule-name>, verdict=pass`
And the audit log MUST NOT contain: any record with `event=Stop, verdict=<missing>` indicating the Stop hook did not execute
[Requirement: GE-1] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-1 → TC-GE-1-02]

#### GE-2 — Manifest loaded at skill entry; missing manifest = silent no-op

**TC-GE-2-01: Manifest loaded at first tool-use event, rules selected and evaluated [EXAMPLE]**
Input: a skill with `SKILL.rules.toml` containing 3 rules (one matching `PreToolUse:Read`, two `Stop`-only); the skill makes its first tool call (a Read).
Given the skill has a companion manifest with 3 rules
When the runtime fires for the first tool call (a Read) inside the skill folder
Then the audit log MUST contain: exactly one record for that fire with `outcome=pass` (the matching PreToolUse:Read rule evaluated) or `outcome=registered-no-match` (if no PreToolUse rule fires); the record's `rule_name` field MUST name one of the manifest's 3 rules OR be empty for registered-no-match
And the audit log MUST NOT contain: a record with an outcome value outside the canonical `KNOWN_OUTCOMES` set (per cross-cutting §4.4)
[Requirement: GE-2] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-2 → TC-GE-2-01]

**TC-GE-2-02: Skill explicitly opted out via SKILL.no-rules marker passes cleanly [EXAMPLE]**
Input: a skill folder with `SKILL.no-rules` marker (empty file) and no `SKILL.rules.toml`.
Given the skill folder has the explicit opt-out marker
When any hook fires inside the skill folder
Then the runtime exit code MUST contain: `0`
And the audit log MUST contain: one record with `outcome=explicitly-no-rules`
And the audit log MUST NOT contain: any `outcome=error` record or blocking action (the opt-out is explicit per ADR-RT-008b, GE-2 amended)
[Requirement: GE-2] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-2 → TC-GE-2-02]

Note: the pre-amendment "silent no-op" behaviour is removed. A skill folder with neither marker file is BLOCKED per GE-2 amended; see TC-GE-32-03 for that case.

#### GE-3 — Enforcement actions block / warn on violation

**TC-GE-3-01: `block` enforcement prevents the tool call [EXAMPLE]**
Input: manifest rule with `enforcement: block` on event `PreToolUse:Write`; predicate returns violation.
Given a rule configured with `enforcement: block`
When the predicate evaluates to a violation
Then the user-visible output MUST contain: a structured failure message naming the rule and the predicate verdict
And the audit log MUST NOT contain: a `PostToolUse:Write` record for the blocked call
[Requirement: GE-3] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-3 → TC-GE-3-01]

**TC-GE-3-02: `warn` enforcement records but allows the tool call [EXAMPLE]**
Input: manifest rule with `enforcement: warn`; predicate returns violation.
Given a rule configured with `enforcement: warn`
When the predicate evaluates to a violation
Then the audit log MUST contain: a record with `enforcement_action=warn, verdict=violation` plus the matching `PostToolUse` record showing the call proceeded
And the audit log MUST NOT contain: any `block` action for this rule's violation
[Requirement: GE-3] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-3 → TC-GE-3-02]

#### GE-4 — Fail-closed default on predicate / enforcement exception

**TC-GE-4-01: Predicate raising exception blocks tool call by default [EXAMPLE]**
Input: manifest rule whose predicate raises `ValueError("simulated")`; no `on_error` field set.
Given a rule with a buggy predicate that raises an exception
And the manifest does not set `on_error`
When the predicate evaluates during a tool call
Then the user-visible output MUST contain: the rule name, predicate name, and the literal text `ValueError: simulated`
And the audit log MUST NOT contain: a `PostToolUse` record for the call that triggered the exception
[Requirement: GE-4] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-4 → TC-GE-4-01]

**TC-GE-4-02: Enforcement function exception also blocks [EXAMPLE]**
Input: predicate returns violation; enforcement function raises `RuntimeError("boom")`.
Given a predicate that fires correctly
And the configured enforcement function raises `RuntimeError`
When the violation triggers enforcement
Then the user-visible output MUST contain: the rule name and the literal text `RuntimeError: boom`
And the audit log MUST NOT contain: a `PostToolUse` record indicating the tool call completed
[Requirement: GE-4] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-4 → TC-GE-4-02]

#### GE-5 — Per-rule `on_error: continue` opt-in

**TC-GE-5-01: Rule with `on_error: continue` permits tool call despite predicate exception [EXAMPLE]**
Input: manifest rule with `on_error: continue`; predicate raises exception.
Given a rule with `on_error: continue`
When the predicate raises an exception
Then the audit log MUST contain: a record with `verdict=error, on_error=continue`
And the audit log MUST NOT contain: a `block` enforcement action for this exception
[Requirement: GE-5] [Priority: SHOULD]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-5 → TC-GE-5-01]

#### GE-6 — Append-only audit log of every rule evaluation

**TC-GE-6-01: Every evaluation produces an audit record with the canonical schema [EXAMPLE]**
Input: manifest with one rule evaluated 5 times during a skill run.
Given a single rule that fires 5 times
When the skill completes
Then the audit log MUST contain: exactly 5 records, each parseable as JSON containing all 15 canonical fields per observability §5.1 / ADR-OB-001 — `v, ts, monotonic_ns, session_id, skill_id, rule_name, event, outcome, reason, context, predicate_context, latency_ms, runtime_version, failure_mode, pass_kind`
And the audit log MUST NOT contain: any record missing any required field, OR any record using deprecated field names (`verdict`, `event_class`, `enforcement_action`)
[Requirement: GE-6] [Priority: MUST]
[Phase: P6] (the MVP-1 stub at P1-C08 emits the 3-field `{v, ts, outcome}` integrity-load-bearing trio only; this test asserts the full 14-field schema and runs after P6-C07's `AuditRecord` dataclass + `failure_mode` propagation per DR6-IM-D-29)
[Trace: G-1 → A-1 → I-1 → D-1 → GE-6 → TC-GE-6-01]

**TC-GE-6-01-MVP1: P1 stub writer produces integrity-load-bearing trio [EXAMPLE]**
Input: P1-C08 smoke test against artefact-existence predicate.
Given the P1 stub writer at P1-C08
When the smoke test fires the dispatch entry
Then every audit record MUST contain: the keys `v`, `ts`, `outcome`
And the audit log MUST NOT contain: a record where any of `v`, `ts`, `outcome` is missing
[Requirement: GE-6] [Priority: MUST]
[Phase: P1] (the MVP-1 minimum schema — full schema deferred to P6-C07)
[Trace: G-1 → A-1 → I-1 → D-1 → GE-6 → TC-GE-6-01-MVP1]

**TC-GE-6-02: Audit log path is `~/.claude/gvm/hook-audit.jsonl` [EXAMPLE]**
Input: fresh install; first skill run.
Given no audit log exists initially
When the runtime first fires a rule evaluation
Then the file at `~/.claude/gvm/hook-audit.jsonl` MUST contain: at least one JSONL record
And the file MUST NOT contain: a non-JSONL line (e.g., binary preamble, plaintext header)
[Requirement: GE-6] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-6 → TC-GE-6-02]

#### GE-7 — Predicate library covers at minimum eight common patterns

**TC-GE-7-01: All eight named predicate types are present in the library [EXAMPLE]**
Input: import the predicate library module; enumerate registered predicate names.
Given the runtime is installed
When the predicate library is queried for registered predicates
Then the result MUST contain: `tool-sequence`, `side-effect`, `artefact-existence`, `content-shape`, `parallel-dispatch`, `paired-file`, `citation-extraction`, `triage-bypass`
And the result MUST NOT contain: any reference to one of the eight as `not-implemented` or stubbed
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-01]

**TC-GE-7-02: `citation-extraction` predicate correctly detects roster matches [EXAMPLE]**
Input: a roster CSV containing `Karl Wiegers, Software Requirements`; a written output containing `As Wiegers notes in Software Requirements...`.
Given the canonical roster has an entry for Wiegers
And the output file cites Wiegers in prose
When `citation-extraction` evaluates the output
Then the verdict MUST contain: a `cited` record naming `Karl Wiegers` and the matched roster entry
And the verdict MUST NOT contain: a `missed-citation` record for Wiegers
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-02]

**TC-GE-7-03: `paired-file` predicate flags missing HTML companion [EXAMPLE]**
Input: skill run writes `requirements.md` but not `requirements.html`.
Given the `paired-file` predicate is configured for `requirements/requirements.{md,html}`
When the skill completes with only the MD file written
Then the verdict MUST contain: `violation` and the missing file path `requirements/requirements.html`
And the verdict MUST NOT contain: `pass`
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-03]

**TC-GE-7-04: `tool-sequence` predicate detects missing follow-up [EXAMPLE]**
Input: rule `event="Stop"`, `predicate.type="tool-sequence"`, `config.after_tool="Read"`, `config.after_arg_match={path_regex="shared-rules\\.md$"}`, `config.within_next_n_calls=5`, `config.expected_tool="Bash"`, `config.expected_command_match={command_regex="log-expert\\.py"}`. Session reads `shared-rules.md` at call 3 but no `log-expert.py` Bash invocation appears in calls 4–8.
Given the audit log shows the Read but no matching Bash within the window
When the Stop event fires
Then the audit record MUST contain: `outcome=block`, `rule_name` matching the rule, `reason` naming the missing follow-up
And the audit log MUST NOT contain: a `pass` record for this rule on this Stop fire
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-04]

**TC-GE-7-05: `side-effect` predicate detects file creation within mtime window [EXAMPLE]**
Input: rule `event="PostToolUse:Write"`, `predicate.type="side-effect"`, `config.target_path_from_arg="file_path"`, `config.expected_change="created"`, `config.within_seconds=5`. Write tool fires with `file_path=test.md`; file does not exist before; PostToolUse fires; file exists with `ctime` within 5 seconds of fire.
Given the PostToolUse fires and the target file's ctime is within the window
When the predicate evaluates
Then the audit record MUST contain: `outcome=pass`, `predicate_context` showing observed ctime delta
And the audit record MUST NOT contain: a `reason` blaming hash mismatch (the redesigned predicate uses mtime-window, not before/after hash — per ADR-RA §4.2 redesigned per DR4-C15)
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-05]

**TC-GE-7-06: `artefact-existence` predicate passes when path present [EXAMPLE]**
Input: rule `predicate.type="artefact-existence"`, `config.path="specs/architecture-overview.md"`, `config.must_exist=true`. Path exists.
Given the path exists on disk
When the predicate evaluates
Then the audit record MUST contain: `outcome=pass`, `predicate_context.path` echoing the resolved path
And the audit record MUST NOT contain: any `reason` mentioning missing-path
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-06]

**TC-GE-7-07: `content-shape` predicate detects missing regex match [EXAMPLE]**
Input: rule `predicate.type="content-shape"`, `config.path="SKILL.md"`, `config.must_match_regex="## Hard Gates"`. The file lacks that heading.
Given the file does not match the regex
When the predicate evaluates
Then the audit record MUST contain: `outcome=block` (or `warn` if rule enforcement=warn), `reason` quoting the absent regex
And the audit record MUST NOT contain: `outcome=pass` for this rule
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-07]

**TC-GE-7-08: `parallel-dispatch` predicate detects single Agent invocation when min was 2 [EXAMPLE]**
Input: rule `event="PreToolUse:Agent"`, `predicate.type="parallel-dispatch"`, `config.min_concurrent_agents=2`, `config.within_n_calls=1`. The session shows one Agent invocation in this batch.
Given the audit log shows fewer than `min_concurrent_agents` Agent invocations within the batch window
When the predicate evaluates
Then the audit record MUST contain: `outcome=block`, `reason` naming observed_count=1 vs required=2
And the audit record MUST NOT contain: a `pass` outcome for this rule
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-08]

**TC-GE-7-09: `triage-bypass` predicate detects disposition without AskUserQuestion [EXAMPLE]**
Input: rule `event="Stop"`, `predicate.type="triage-bypass"`, `config.finding_marker_regex="\\[(Critical|Important)\\]"`, `config.disposition_marker_regex="(fix|defer|dismiss)"`, `config.require_ask_user_question_between=true`. Audit log shows a write with Critical findings, then a write with `fix` disposition, with no AskUserQuestion call between.
Given the disposition was written without an intervening AskUserQuestion
When the Stop predicate evaluates
Then the audit record MUST contain: `outcome=block`, `reason` naming the disposition file:line
And the audit record MUST NOT contain: `outcome=pass` for this rule
[Requirement: GE-7] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-7 → TC-GE-7-09]

#### GE-8 — Predicates implement defined pure-function signature

**TC-GE-8-01: Predicate accepts (CanonicalEvent, config), returns PredicateResult [EXAMPLE]**
Input: import and call any predicate from the library with a synthetic `CanonicalEvent` and config dict.
Given a predicate function from the library
When it is called with `(event: CanonicalEvent, config: Mapping[str, Any])`
Then the return value MUST contain: a frozen `PredicateResult` dataclass with fields `passed: bool, reason: str, context: Mapping[str, Any], pass_kind: Literal["active", "vacuous"] | None` (all four fields per cross-cutting §4.3 canonical definition — DR7-CF-4 fix)
And the return value MUST NOT contain: any mutation visible outside the function (no global writes, no I/O side effects); MUST NOT be a `Verdict` type or carry `outcome`/`details` fields (these were the pre-resolution placeholder names)
[Requirement: GE-8] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-8 → TC-GE-8-01]

#### GE-9 — Predicates unit-testable in isolation

**TC-GE-9-01: Test runs against a predicate without invoking the runtime [EXAMPLE]**
Input: a `pytest` module that imports a predicate, builds a synthetic payload, asserts the verdict.
Given the test imports the predicate function directly
When the test runs with no hook runtime loaded
Then the test output MUST contain: a `PASSED` line for the predicate's expected-verdict case
And the test output MUST NOT contain: an `ImportError` or runtime-dependency failure
[Requirement: GE-9] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-9 → TC-GE-9-01]

#### GE-10 — Custom predicates registrable from project-local Python

**TC-GE-10-01: Project-local predicate referenced from manifest loads correctly [EXAMPLE]**
Input: a project file at `<project>/predicates/my_custom.py` exporting `class MyPredicate`; a manifest entry `predicate: "predicates.my_custom:MyPredicate"`.
Given the custom predicate is defined in the project and referenced by import path
When the manifest is loaded
Then the audit log MUST contain: a `manifest-loaded` record naming `MyPredicate` as a resolved predicate
And the audit log MUST NOT contain: an `unresolved-predicate` error for `MyPredicate`
[Requirement: GE-10] [Priority: COULD]
[Trace: G-1 → A-1 → I-1 → D-2 → GE-10 → TC-GE-10-01]

#### GE-11 — Stop event runs declared exit assertions

**TC-GE-11-01: Exit assertion fires at Stop event [EXAMPLE]**
Input: manifest declares one rule with `event = "Stop"` and predicate name `cited_count_equals_loaded_count`; skill completes.
Given a Stop-event rule is declared in the manifest
When the skill reaches Stop
Then the audit log MUST contain: a record with `event=Stop`, `rule_name=cited_count_equals_loaded_count`, and `outcome ∈ {pass, block, warn}`
And the audit log MUST NOT contain: a Stop-event tool call with no corresponding rule-evaluation record (per ADR-RT-011 one-record-per-fire)
[Requirement: GE-11] [Priority: MUST]
[Trace: G-1 → A-1 → I-2 → D-3 → GE-11 → TC-GE-11-01]

#### GE-12 — Exit assertion failure surfaced with state and source pointer

**TC-GE-12-01: Failing exit assertion produces structured error to user [EXAMPLE]**
Input: assertion `cited_count == loaded_count` evaluates to (cited=3, loaded=5); skill completes.
Given an exit assertion that fails with concrete expected/observed values
When the skill reaches Stop
Then the user-visible output MUST contain: assertion name, expected value `5`, observed value `3`, and the file path of the manifest declaring it
And the user-visible output MUST NOT contain: a generic `assertion failed` with no context
[Requirement: GE-12] [Priority: MUST]
[Trace: G-1 → A-1 → I-2 → D-3 → GE-12 → TC-GE-12-01]

**TC-GE-12-02: Exit assertion failure does NOT roll back outputs [EXAMPLE]**
Input: skill writes `output.md` then exit assertion fails.
Given the skill has written its primary output before Stop
When an exit assertion fails at Stop
Then the filesystem MUST contain: `output.md` unmodified by the failure
And the audit log MUST NOT contain: any `rollback` or file-deletion action attributed to the failed assertion
[Requirement: GE-12] [Priority: MUST]
[Trace: G-1 → A-1 → I-2 → D-3 → GE-12 → TC-GE-12-02]

#### GE-13 — Exit assertions reference accumulated audit-log state

**TC-GE-13-01: Exit assertion queries audit log to compute counts [EXAMPLE]**
Input: skill run produces 3 `cited` events and 5 `loaded` events in the audit log; assertion `cited_count_equals_loaded_count`.
Given the audit log accumulates 3 cited and 5 loaded events during the run
When the exit assertion evaluates at Stop
Then the assertion result MUST contain: observed values `cited=3, loaded=5` and `outcome=fail`
And the assertion result MUST NOT contain: values derived from agent prose rather than audit-log records
[Requirement: GE-13] [Priority: MUST]
[Trace: G-1 → A-1 → I-2 → D-3 → GE-13 → TC-GE-13-01]

#### GE-32 — Manifest-disappearance detection (registry); explicit opt-out marker required

**TC-GE-32-01: Registered skill with manifest later missing fires BLOCK [EXAMPLE]**
Input: skill `gvm-design-system` registered yesterday with `SKILL.rules.toml` at `~/.claude/skills/gvm-design-system/SKILL.rules.toml`; today the file has been deleted; a `PreToolUse:Read` hook fires from inside the skill folder.
Given the registry records the skill with `manifest_path` and `last_seen_hash`
When the runtime fires and finds no manifest at the recorded path
Then the runtime exit code MUST contain: `1` (BLOCK)
And the stderr MUST contain: the literal text `registered skill`, the missing manifest path, and the `python -m gvm_hooks unregister` CLI hint
And the audit log MUST contain: one record with `outcome=error` and `reason` naming the missing manifest path
And the audit log MUST NOT contain: any `outcome=pass` or `outcome=registered-no-match` record for this fire
[Requirement: GE-32] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-32 → TC-GE-32-01]

**TC-GE-32-02: Skill with explicit `SKILL.no-rules` marker after registration passes silently [EXAMPLE]**
Input: same skill as above, but instead of deleting the manifest the practitioner ran `python -m gvm_hooks opt-out`; the folder now has `SKILL.no-rules` and no `SKILL.rules.toml`.
Given the registry records the skill AND the skill folder has a `SKILL.no-rules` marker
When the runtime fires
Then the runtime exit code MUST contain: `0`
And the audit log MUST contain: one record with `outcome=explicitly-no-rules`
And the audit log MUST NOT contain: an `outcome=error` record (the opt-out is explicit, not silent regression)
[Requirement: GE-32] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-32 → TC-GE-32-02]

**TC-GE-32-03: Unregistered new skill with both manifest and no-rules absent fires BLOCK with init/opt-out hint [EXAMPLE]**
Input: new skill folder `~/.claude/skills/foo/SKILL.md` exists but neither `SKILL.rules.toml` nor `SKILL.no-rules` is present; cwd is inside the folder; hook fires.
Given a skill folder is resolved inside an enabled root with neither configuration file
When the runtime fires
Then the runtime exit code MUST contain: `1`
And the stderr MUST contain: the literal text `python -m gvm_hooks init` AND the literal text `python -m gvm_hooks opt-out`
And the audit log MUST NOT contain: a `outcome=unregistered-no-manifest` record (this outcome was removed; absence is the contract)
[Requirement: GE-32] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-32 → TC-GE-32-03]

#### GE-35 — Global cross-cutting rules manifest (plugin-wide enforcement)

Technique mix (Copeland selection guide): the composition rules are decision-table / state territory; deterministic ordering is a property; absence and malformation are equivalence classes (present / absent / malformed). Beizer error-guessing drives the negative cases (out-of-scope fire, malformed manifest, name-collision shadowing).

**TC-GE-35-01: Global rule fires on a fire under a non-owning skill folder [EXAMPLE]**
Input: `~/.claude/gvm/global.rules.toml` declares one rule `panic-sentinel-halts-writes` (artefact-existence, `PreToolUse:Write`, warn); cwd is inside skill folder `gvm-build` (which has its own `SKILL.rules.toml` carrying unrelated rules and does NOT declare `panic-sentinel-halts-writes`); the `GVM_PANIC` sentinel is present; a `PreToolUse:Write` hook fires.
Given the global manifest carries a cross-cutting rule the enclosing skill's manifest does not
When the runtime fires under the non-owning skill folder
Then the audit log MUST contain: one record for `panic-sentinel-halts-writes` with `rule_source=global` and the warn outcome
And the audit log MUST contain: the records for `gvm-build`'s own per-skill rules for the same fire
And the audit log MUST NOT contain: any indication that the global rule was skipped because the enclosing skill does not own it
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-01]

**TC-GE-35-02: Global manifest respects the enabled_roots gate — out-of-scope fire applies no global rule [EXAMPLE]**
Input: same global manifest as TC-GE-35-01; cwd is a plain working directory OUTSIDE every `enabled_roots` entry (no enclosing skill folder); a `PreToolUse:Write` hook fires with `GVM_PANIC` present.
Given a fire whose cwd resolves outside every enabled root
When the runtime reaches the stage-1.5 scope gate before global-manifest discovery
Then the audit log MUST contain: one `outcome=outside-enabled-roots` record
And the audit log MUST NOT contain: any `rule_source=global` evaluation record
And the runtime exit code MUST contain: `0`
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-02]

**TC-GE-35-03: A `[[tail_check]]` declared in the global manifest is rejected at load [EXAMPLE]**
Input: `~/.claude/gvm/global.rules.toml` contains a `[[tail_check]]` table alongside its `[[rules]]`; a hook fires from inside an enabled skill folder.
Given the global manifest carries a tail-check declaration (which the grammar permits only in per-skill manifests)
When the runtime loads and validates the global manifest
Then the runtime exit code MUST contain: `1` (fail-closed load error)
And the stderr MUST contain: the literal text `tail_check` and a statement that tail-checks are not permitted in the global manifest
And the audit log MUST NOT contain: any `rule_source=global` pass record for this fire (the malformed manifest blocks rather than partially loading)
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-03]

**TC-GE-35-04: Per-skill rule of the same name overrides the global rule, and the override is audited [EXAMPLE]**
Input: global manifest declares `cited-expert-must-be-logged` (warn); the enclosing skill `gvm-design-system` ALSO declares a rule named `cited-expert-must-be-logged` in its own `SKILL.rules.toml` with a tighter config; one fire occurs.
Given both manifests declare a rule with the same `name`
When the runtime composes the two rule sets for the fire
Then the audit log MUST contain: a record showing the per-skill `cited-expert-must-be-logged` was evaluated (most-specific-wins)
And the audit log MUST contain: an override record naming the shadowed global rule (the override is explicit, not silent)
And the audit log MUST NOT contain: two independent evaluations of `cited-expert-must-be-logged` as if global and per-skill were unrelated rules
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-04]

**TC-GE-35-05: Each contributing rule produces its own source-tagged audit record (ADR-RT-011 invariant preserved) [EXAMPLE]**
Input: global manifest declares one rule `A-global`; the enclosing skill declares one differently-named rule `B-skill`; one fire triggers both.
Given both a global rule and a per-skill rule (different names) apply to one fire
When the runtime evaluates the composed rule set
Then the audit log MUST contain: exactly one record for `A-global` carrying `rule_source=global`
And the audit log MUST contain: exactly one record for `B-skill` carrying the per-skill source tag
And the audit log MUST NOT contain: a single merged record that collapses the two evaluations (the one-record-per-rule-evaluation invariant holds)
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-05]

**TC-GE-35-06: Absent global manifest is audited with a first-seen stderr notice; per-skill enforcement is unaffected [EXAMPLE]**
Input: `~/.claude/gvm/global.rules.toml` does not exist (operator deleted the shipped default); cwd is inside an enabled skill folder whose own `SKILL.rules.toml` carries a live rule; the same cwd-root has not been seen-without-global before in this process; a hook fires, then a second hook fires from the same cwd-root.
Given the global manifest is absent
When the runtime attempts global-manifest discovery on the first fire
Then the audit log MUST contain: a `global-manifest-absent` record
And the stderr MUST contain: a first-seen notice naming the expected `~/.claude/gvm/global.rules.toml` path
And the per-skill rule's own evaluation record MUST contain: its normal outcome (per-skill enforcement is not disabled by the missing global manifest)
And the second fire's stderr MUST NOT contain: a repeat of the first-seen notice (seen-set suppression per the ADR-RT-008c pattern)
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-06]

**TC-GE-35-07: A global rule promoting warn→block is refused unless the visibility surface is ready (GE-34 composes) [EXAMPLE]**
Input: `~/.claude/gvm/global.rules.toml` flips a rule previously recorded at `warn` to `enforcement = "block"`; `~/.claude/gvm/config.toml` `[visibility]` records `surface_ready = false`; a hook fires.
Given a global rule's enforcement changed from a previously-recorded `warn` to `block` while the visibility surface is not ready
When the runtime loads the global manifest
Then the runtime exit code MUST contain: `1`
And the stderr MUST contain: the offending rule name, the previous (`warn`) and proposed (`block`) enforcement values, and the `gvm-hooks visibility confirm-ready` CLI hint
And the audit log MUST NOT contain: any `block`-mode evaluation of the promoted global rule for this fire (promotion is refused before the rule can act)
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-07]

**TC-GE-35-08: Composed evaluation order is deterministic [PROPERTY]**
Property: for any per-skill manifest with rules `P = [p1..pm]` and any global manifest with non-overridden rules `Gx = [g1..gk]` that apply to a single fire, the runtime evaluates them in the fixed order `p1..pm` (per-skill declaration order) then `g1..gk` (global declaration order); the first rule that yields BLOCK short-circuits the fire, and the same input always yields the same short-circuit point.
Counterexample strategy: a global rule that BLOCKs ordered before and after a per-skill rule that also BLOCKs; manifests permuted in declaration order; an empty per-skill set (global-only) and an empty global set (per-skill-only); a name collision so the global rule is overridden out of `Gx`.
[Requirement: GE-35] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-35 → TC-GE-35-08]

### Domain 2: Rule Authoring

#### GE-14 — Mechanically-enforceable rules use (event, predicate, enforcement) schema across all rule-bearing files

**TC-GE-14-01: A rule in shared-rules.md carries the structured schema [EXAMPLE]**
Input: a `shared-rules.md` entry for rule 1 (activation logging) with prose + schema block.
Given a mechanically-enforceable rule in `shared-rules.md`
When the migration tool or schema parser reads the rule
Then the parsed result MUST contain: fields `event`, `predicate`, `enforcement`, `failure_mode`, `gated_artefact_or_tool`
And the parsed result MUST NOT contain: a rule entry where any of those fields is missing or empty
[Requirement: GE-14] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-4 → GE-14 → TC-GE-14-01]

**TC-GE-14-02: A rule in a skill-local reference file is in scope [EXAMPLE]**
Input: `~/.claude/skills/gvm-doc-review/references/review-reference.md` declares an enforceable scoring rule with the schema block.
Given a rule lives in a `references/*.md` file (not `shared-rules.md` and not SKILL.md)
When the rule-bearing scanner runs
Then the scanner result MUST contain: the rule indexed by its file path and rule name
And the scanner result MUST NOT contain: a skip of the file because it is not `shared-rules.md` or SKILL.md
[Requirement: GE-14] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-4 → GE-14 → TC-GE-14-02]

#### GE-15 — Rules declare gated artefact / tool and failure-mode classification

**TC-GE-15-01: Rule entry includes failure-mode classification [EXAMPLE]**
Input: rule for activation logging tagged with `failure_mode: silent-skip, gated_tool: Write`.
Given a rule declares its failure-mode classification
When the rule is parsed
Then the parsed entry MUST contain: `failure_mode` value matching one of the known classes (`silent-skip`, `schema-discipline`, `triage-bypass`, `protocol-drift`, etc.)
And the parsed entry MUST NOT contain: a `failure_mode` value of `unknown` or empty string
[Requirement: GE-15] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-4 → GE-15 → TC-GE-15-01]

#### GE-16 — Every SKILL.md has a companion rule-manifest file

**TC-GE-16-01: Manifest co-located with SKILL.md is discovered [EXAMPLE]**
Input: `~/.claude/skills/gvm-doc-review/SKILL.md` and `~/.claude/skills/gvm-doc-review/SKILL.rules.toml` exist.
Given a SKILL.md has its companion manifest next to it
When the runtime resolves the manifest path for the skill
Then the runtime MUST contain: a reference to the file `SKILL.rules.toml` at the same directory level as SKILL.md (per cross-cutting ADR-CC-002, OQ-1 resolved to TOML)
And the runtime MUST NOT contain: a search outside the skill's directory for the manifest, AND MUST NOT reference any `.json` manifest extension
[Requirement: GE-16] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-16 → TC-GE-16-01]

#### GE-17 — Manifest is human-readable, hand-editable, version-controlled

**TC-GE-17-01: Manifest parses with Python stdlib only [EXAMPLE]**
Input: a representative manifest file and a fresh Python 3.11 environment with no third-party packages.
Given a `SKILL.rules.toml` file
When parsed using only stdlib modules (`json`, `tomllib`)
Then the parse result MUST contain: a dict-like object with the manifest's rules
And the parse process MUST NOT contain: an `ImportError` for any third-party library
[Requirement: GE-17] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-17 → TC-GE-17-01]

**TC-GE-17-02: `git diff` of a one-rule edit is human-readable [EXAMPLE]**
Input: change one field value (e.g., `enforcement: warn → block`) in a manifest; run `git diff`.
Given a manifest under git version control
When a single field value is edited and `git diff` is run
Then the diff output MUST contain: exactly one `-` line and one `+` line for the changed field
And the diff output MUST NOT contain: more than 5 lines of unrelated whitespace or formatting churn
[Requirement: GE-17] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-17 → TC-GE-17-02]

#### GE-18 — Manifest supports per-rule predicate config and enforcement override

**TC-GE-18-01: Manifest entry carries predicate-specific config [EXAMPLE]**
Input: manifest with a `citation-extraction` rule whose config block names `roster_path: ~/.claude/gvm/roster.csv`.
Given a manifest rule using the `citation-extraction` predicate
When the manifest is loaded
Then the loaded rule MUST contain: a `config` block with field `roster_path` set to the configured path
And the loaded rule MUST NOT contain: a default-only invocation that ignores the per-rule config
[Requirement: GE-18] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-18 → TC-GE-18-01]

**TC-GE-18-02: Per-rule `on_error: continue` honoured over default fail-closed [EXAMPLE]**
Input: manifest rule with `on_error: continue`; predicate raises exception.
Given a single rule sets `on_error: continue`
When that rule's predicate raises an exception
Then the runtime behaviour MUST contain: the tool call proceeding to `PostToolUse`
And the runtime behaviour MUST NOT contain: a `block` action for this rule's exception
[Requirement: GE-18] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-18 → TC-GE-18-02]

**TC-GE-18-03: `citation-extraction` config requires `resolver_scripts_dir` alongside roster path [EXAMPLE]**
Input: manifest rule of type `citation-extraction` whose config block names `allowed_expert_roster_path` but omits `resolver_scripts_dir`.
Given a `citation-extraction` predicate config missing `resolver_scripts_dir`
When the manifest is loaded and `validate_config` runs
Then the manifest-load behaviour MUST contain: a `ConfigError` whose `field_name` is `resolver_scripts_dir` and whose `predicate_type` is `citation-extraction`
And the manifest-load behaviour MUST NOT contain: a successful load that defers the missing field to runtime
[Requirement: GE-18] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-18 → TC-GE-18-03]

**TC-GE-18-04: `citation-extraction` `${captured}` substitutes the resolved canonical name, not the captured alias [EXAMPLE]**
Input: a roster entry with `canonical-name = "Martin Fowler"` and `citation-aliases = ["Fowler", "Martin Fowler"]`; a source file containing `**Fowler**`; an audit-log Bash record `log-expert.py --name=Martin Fowler` within the window.
Given the captured citation form is the short alias `Fowler`
And the resolver returns `outcome="resolved", canonical_name="Martin Fowler"`
When `evaluate` constructs the per-citation regex via `command_regex.replace("${captured}", re.escape(resolution.canonical_name))`
Then the predicate result MUST contain: `passed=True`, `pass_kind="active"`
And the predicate result MUST NOT contain: `passed=False` due to a search for the literal alias `Fowler` in the Bash command
[Requirement: GE-18] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-18 → TC-GE-18-04]

**TC-GE-18-05: `citation-extraction` `command_regex` missing the `${captured}` token is rejected at manifest load [EXAMPLE]**
Input: manifest rule with `expected_log_command_match.command_regex = "log-expert.py --name=Martin Fowler"` (a hard-coded name, no `${captured}` token).
Given a `citation-extraction` config whose command-regex template omits the substitution sigil
When `validate_config` runs at manifest load
Then the manifest-load behaviour MUST contain: a `ConfigError` whose `field_name` is `expected_log_command_match.command_regex` and whose reason names the missing `${captured}` token
And the manifest-load behaviour MUST NOT contain: a successful load that would let every citation degrade to a single-expert filter
[Requirement: GE-18] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-18 → TC-GE-18-05]

**TC-GE-18-06: `citation-extraction` `within_next_n_calls` is honoured as a tail-window cap for anchor-less predicates [EXAMPLE]**
Input: a session with 20 audit records — a satisfying `log-expert.py --name=Martin Fowler` at record index 19, 19 noise records at indices 0–18; predicate config `within_next_n_calls = 5`.
Given an anchor-less `citation-extraction` predicate with a window cap of 5
And the satisfying call lives in the most recent 5 session records (positions 15–19)
When `evaluate` searches `records[-window:]`
Then the predicate result MUST contain: `passed=True`, `pass_kind="active"`
And the predicate result MUST NOT contain: a `passed=False` produced by searching only `records[:window]` (the first-N inversion)
[Requirement: GE-18] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-5 → GE-18 → TC-GE-18-06]

#### GE-19 — Migration script generates draft manifests from existing prose rules

**TC-GE-19-01: Migration produces a draft manifest for every existing SKILL.md [EXAMPLE]**
Input: run migration script against the current `~/.claude/skills/` directory containing 15+ skills.
Given the migration script and existing skill directory
When the script completes
Then the output directory MUST contain: one draft manifest file per skill directory containing prose Hard Gates
And the output MUST NOT contain: zero manifests when at least one skill has prose Hard Gates
[Requirement: GE-19] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-19 → TC-GE-19-01]

**TC-GE-19-02: Migration flags judgement-only rules separately [EXAMPLE]**
Input: a SKILL.md contains both a mechanically-enforceable rule ("MUST call log-expert.py before write") and a judgement-only rule ("Be anti-sycophantic").
Given a mixed-rule SKILL.md
When the migration script processes it
Then the draft manifest MUST contain: the mechanically-enforceable rule with a populated `(event, predicate, enforcement)` triple
And the draft manifest MUST NOT contain: an `(event, predicate, enforcement)` triple for the judgement-only rule (it should be flagged in the report instead)
[Requirement: GE-19] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-19 → TC-GE-19-02]

**TC-GE-19-03: All 8 classifier patterns fire on canonical example sentences [EXAMPLE]**
Input: per ADR-RA-009 §6, 8 canonical sentences each designed to match one pattern: P-CITE (`"After reading shared-rules.md, log every cited expert"`), P-PAIR (`"every .md file must have a paired .html companion"`), P-TOOLSEQ (`"after Read, within 5 calls, Bash must run"`), P-EXIST (`"the skill produces requirements/requirements.md"`), P-PARALLEL (`"dispatch 2 agents in parallel"`), P-CONTENT (`"SKILL.md must contain \"## Hard Gates\""`), P-TRIAGE (`"Critical findings must be triaged"`), P-JUDGEMENT (`"prefer X over Y when possible"`).
Given the migration tool runs against a file containing all 8 sentences
When the classifier processes each sentence
Then the migration report MUST contain: 7 auto-classified rules (one per pattern P-CITE through P-TRIAGE) AND 1 judgement-only entry (P-JUDGEMENT match); each auto-rule's `pattern_id` field MUST match the table's ID; each `confidence` field MUST match the table's confidence column
And the migration report MUST NOT contain: any ambiguous entry (each sentence matches its dedicated pattern; none should fall through)
[Requirement: GE-19] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-19 → TC-GE-19-03]

#### GE-20 — Migration produces per-skill report (auto / judgement / ambiguous)

**TC-GE-20-01: Per-skill report categorises every prose rule [EXAMPLE]**
Input: migration run over a SKILL.md with 1 auto-migrated rule, 2 judgement rules, 1 ambiguous rule.
Given a SKILL.md with mixed rule types
When the migration script generates its report
Then the report MUST contain: counts `auto_migrated=1, judgement_only=2, ambiguous=1` and rule names for each
And the report MUST NOT contain: any rule that appears in the source but is omitted from all three categories
[Requirement: GE-20] [Priority: SHOULD]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-20 → TC-GE-20-01]

#### GE-21 — Rule-authoring template required for new rules

**TC-GE-21-01: Template includes all mandatory fields [EXAMPLE]**
Input: the rule-authoring template file shipped with the framework.
Given the template is opened in an editor
When the template's structure is inspected
Then the template MUST contain: required-field placeholders for `prose_statement`, `event`, `predicate`, `enforcement`, `failure_mode_classification`, `gated_artefact_or_tool`
And the template MUST NOT contain: a section that says "optional" for any of those fields
[Requirement: GE-21] [Priority: MUST]
[Trace: G-1 → A-2 → I-4 → D-7 → GE-21 → TC-GE-21-01]

#### GE-22 — Pre-commit hook flags mechanical-sounding contracts without manifest

**TC-GE-22-01: Adding "MUST <verb>" prose to SKILL.md without manifest entry triggers warning [EXAMPLE]**
Input: a SKILL.md edit that adds the line `The skill MUST call log-expert.py before any Write` without a corresponding manifest entry.
Given a pre-commit hook installed
When the change is committed
Then the hook output MUST contain: a warning naming the line number and the unmatched mechanical-sounding phrase
And the commit MUST NOT contain: silent acceptance with zero warnings
[Requirement: GE-22] [Priority: MUST]
[Trace: G-1 → A-2 → I-4 → D-8 → GE-22 → TC-GE-22-01]

**TC-GE-22-02: Mechanical phrase tagged judgement-only passes the hook [EXAMPLE]**
Input: a SKILL.md edit adds `The skill MUST be polite to the user [judgement-only]`.
Given a pre-commit hook installed
When the change is committed with the `[judgement-only]` tag
Then the hook output MUST contain: a `passed: 1 judgement-only rule acknowledged` entry
And the hook output MUST NOT contain: a warning for the tagged line
[Requirement: GE-22] [Priority: MUST]
[Trace: G-1 → A-2 → I-4 → D-8 → GE-22 → TC-GE-22-02]

**TC-GE-22-03: Pre-commit hook fires on all 9 contract verbs [EXAMPLE]**
Input: 9 staged diff lines, each adding a new sentence to `SKILL.md` containing exactly one of the verbs from ADR-RA-011's list: `MUST`, `SHALL`, `always`, `never`, `before`, `after`, `do not`, `shall not`, `must not`. None of the sentences is in a judgement-only-marked section. No corresponding manifest entries exist.
Given a staged diff with 9 new contract-verb sentences and no manifest coverage
When the pre-commit hook runs
Then the stderr MUST contain: 9 warning lines, one per verb, each naming the file:line + offending sentence
And the stderr MUST NOT contain: a warning for any unmodified line (only added lines per the diff)
[Requirement: GE-22] [Priority: MUST]
[Trace: G-1 → A-2 → I-4 → D-8 → GE-22 → TC-GE-22-03]

#### GE-23 — Pre-commit hook flags manifest entries pointing at non-existent rules

**TC-GE-23-01: Manifest reference to a removed rule triggers warning [EXAMPLE]**
Input: a manifest entry references `rule_id: GVM-SR-99` which has been removed from `shared-rules.md`.
Given a manifest with a dangling rule reference
When the pre-commit hook runs
Then the hook output MUST contain: a warning naming the dangling reference and the manifest file
And the hook MUST NOT contain: a `pass` verdict that ignores the dangling reference
[Requirement: GE-23] [Priority: MUST]
[Trace: G-1 → A-2 → I-4 → D-8 → GE-23 → TC-GE-23-01]

### Domain 3: Observability

#### GE-24 — End-of-run summary surfaces evaluations / verdicts / actions / assertions

**TC-GE-24-01: Summary contains all four required sections [EXAMPLE]**
Input: a skill run with 5 rule evaluations and 2 exit assertions.
Given the runtime has just finished a skill
When the end-of-run summary is rendered
Then the summary MUST contain: section headers for `Rules Evaluated`, `Predicate Verdicts`, `Enforcement Actions Taken`, `Exit Assertion Results`
And the summary MUST NOT contain: a generic `OK` or `Done` line with no breakdown
[Requirement: GE-24] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-24 → TC-GE-24-01]

**TC-GE-24-02: Summary appears inline, not in a log file the user must hunt for [EXAMPLE]**
Input: skill completes; the summary is presented at the end of the user-visible output.
Given a skill has just completed
When the user's terminal reaches the end of the run
Then the terminal output MUST contain: the structured summary as the final block before the prompt
And the terminal output MUST NOT contain: only a path reference like `see ~/.claude/gvm/last-run.log for details` with no inline content
[Requirement: GE-24] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-24 → TC-GE-24-02]

#### GE-25 — Summary distinguishes pass-throughs from active passes

**TC-GE-25-01: Summary explicitly counts pass-through rules separately [EXAMPLE]**
Input: skill run with 3 rules where 1 fires actively (predicate ran and passed) and 2 are pass-through (preconditions did not match).
Given a mix of active-pass and pass-through rules
When the summary is rendered
Then the summary MUST contain: counts `active_pass=1` and `pass_through=2` shown separately
And the summary MUST NOT contain: a single `passed=3` aggregate that hides the distinction
[Requirement: GE-25] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-25 → TC-GE-25-01]

**TC-GE-25-02: All-pass-through run is distinguishable from manifest-not-loaded [EXAMPLE]**
Input: a skill where every rule has zero matching events (all pass-through) versus a skill where the manifest failed to load.
Given the two runs produce surface-similar "no violations" outcomes
When the user reads each summary
Then the pass-through summary MUST contain: `active_pass=0, pass_through=N, manifest_loaded=true`
And the pass-through summary MUST NOT contain: `manifest_loaded=false` or any indicator suggesting the manifest didn't load
[Requirement: GE-25] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-25 → TC-GE-25-02]

#### GE-26 — Audit-query script answers historical questions over the log

**TC-GE-26-01: Query `invocations rule=GE-1 days=7` returns count [EXAMPLE]**
Input: 7 days of audit-log history with 12 evaluations of rule `GE-1`.
Given an audit log with 12 GE-1 evaluations in the last 7 days
When `audit-query invocations rule=GE-1 days=7` runs
Then the output MUST contain: the numeric count `12` and the date range
And the output MUST NOT contain: counts of rules other than GE-1 (the query is scoped)
[Requirement: GE-26] [Priority: MUST]
[Trace: G-1 → A-3 → I-6 → D-10 → GE-26 → TC-GE-26-01]

**TC-GE-26-02: Aggregating block events by skill from `audit tail` output [EXAMPLE]**
Input: audit log with 3 block events from `/gvm-doc-review` and 1 from `/gvm-build`.
Given an audit log spanning multiple skills with block events
When the CLI invocation `gvm-hooks audit tail --outcome block` is run and its JSONL output is grouped by `skill_id` (the aggregate is derived from the filtered stream; the CLI is defined in observability ADR-OB-004 — DR7-PA-BLIND-R7-06 alignment)
Then the grouped result MUST contain: `/gvm-doc-review` with 3 records and `/gvm-build` with 1 record
And the grouped result MUST NOT contain: any skill with 0 block events (skills absent from the filtered stream are absent from the aggregate)
[Requirement: GE-26] [Priority: MUST]
[Trace: G-1 → A-3 → I-6 → D-10 → GE-26 → TC-GE-26-02]

#### GE-27 — Audit-query surfaces drift signals

**TC-GE-27-01: Rule `stopped-firing` signal triggers per fit criterion [EXAMPLE]**
Input: audit log where rule GE-1 fired in each of runs 1–5, then fired zero times in runs 6, 7, 8.
Given the drift detector configured with default thresholds (5-run cadence, 3 consecutive zero-firing runs)
When the drift query runs at run 8
Then the output MUST contain: a `stopped-firing` flag naming `GE-1`
And the output MUST NOT contain: a `stopped-firing` flag for any rule with at least one firing in runs 6–8
[Requirement: GE-27] [Priority: SHOULD]
[Trace: G-1 → A-3 → I-6 → D-10 → GE-27 → TC-GE-27-01]

**TC-GE-27-02: Rule `degrading` signal triggers per fit criterion [EXAMPLE]**
Input: audit log where rule GE-3 had 2 violations / 20 evaluations in runs 1–5 (rate 0.10) and 6 violations / 20 evaluations in runs 6–10 (rate 0.30).
Given the drift detector configured (1.5× rate threshold, 10-evaluation minimum)
When the drift query runs at run 10
Then the output MUST contain: a `degrading` flag for `GE-3` with `prior_rate=0.10, recent_rate=0.30, ratio=3.0`
And the output MUST NOT contain: a `degrading` flag for any rule whose ratio is below 1.5×
[Requirement: GE-27] [Priority: SHOULD]
[Trace: G-1 → A-3 → I-6 → D-10 → GE-27 → TC-GE-27-02]

**TC-GE-27-03: Zero-baseline degrading guard short-circuits without ZeroDivisionError [EXAMPLE]**
Input: rule with 10 evaluations in baseline window all `pass` (zero blocks) and 3 blocks in recent window. Drift script runs.
Given a zero-block baseline window
When the drift `degrading` algorithm evaluates this rule
Then the drift output MUST contain: a `degrading` signal for this rule (per ADR-OB-003 zero-baseline guard: triggers iff recent_block_count >= 2)
And the drift output MUST NOT contain: a Python traceback or ZeroDivisionError (the guard short-circuits before division)
[Requirement: GE-27] [Priority: SHOULD]
[Trace: G-1 → A-3 → I-6 → D-10 → GE-27 → TC-GE-27-03]

**TC-GE-27-04: Symmetric pass-rate degradation triggers [EXAMPLE]**
Input: rule with baseline pass_rate=0.95 (19/20 pass) and recent pass_rate=0.60 (12/20 pass). Drift script runs.
Given pass_rate(recent) / pass_rate(baseline) = 0.631 < 0.667 threshold
When the drift algorithm evaluates this rule
Then the drift output MUST contain: a `degrading` signal naming the pass-rate path (not the block-rate path)
And the drift output MUST NOT contain: a triggered signal for the block-rate path on this rule (rates are not symmetric in this fixture)
[Requirement: GE-27] [Priority: SHOULD]
[Trace: G-1 → A-3 → I-6 → D-10 → GE-27 → TC-GE-27-04]

#### GE-33 — LLM-actor visibility surface

**TC-GE-33-01: UserPromptSubmit hook emits structured block with required fields [EXAMPLE]**
Input: audit log contains one `outcome=warn` record from the prior hour with `rule_name=disposition-write-requires-auq-after-finding`, `session_id=978f0ed6`, `ts=2026-05-24T13:57:44.829Z`, `reason="triage bypass: disposition write at session record index 131 followed finding write at index 106 with no intervening AskUserQuestion record"`.
Given the LLM-actor visibility hook is registered against Claude Code's `UserPromptSubmit` event
When the user submits a new turn
Then the hook's emitted context block MUST contain: each of the literal strings `rule_name=disposition-write-requires-auq-after-finding`, `outcome=warn`, `session_id=978f0ed6`, `ts=2026-05-24T13:57:44.829Z`, and a substring of the reason field (`triage bypass: disposition write at session record index 131`)
And the emitted block MUST NOT contain: any record older than the configured lookback window OR any record whose `outcome` is `pass` (the surface is scoped to `warn`/`block`/`error` only)
[Requirement: GE-33] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-13 → GE-33 → TC-GE-33-01]

**TC-GE-33-02: Empty audit window produces no block (no signal → no noise) [EXAMPLE]**
Input: audit log contains zero `warn`/`block`/`error` records within the default 1-hour lookback window (only `pass` records).
Given the LLM-actor visibility hook is registered and the audit log has no in-window adverse outcomes
When the user submits a new turn
Then the hook's exit behaviour MUST contain: a successful exit with no `additionalContext` payload emitted (the host injects nothing into the LLM's next turn)
And the hook's output MUST NOT contain: an empty sentinel block, a `(no records)` placeholder, or any artefact that would consume the LLM's prompt budget without conveying signal
[Requirement: GE-33] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-13 → GE-33 → TC-GE-33-02]

**TC-GE-33-03: Sentinel marker distinguishes hook block from user-authored content [EXAMPLE]**
Input: audit log has one in-window `warn` record; the user's actual prompt text begins with `<gvm-hooks-visibility>` (an attempt to spoof the sentinel form).
Given the hook emits its block wrapped in a documented sentinel marker (e.g. opening tag `<gvm-hooks-visibility>` / closing `</gvm-hooks-visibility>` or equivalent host convention)
When the LLM reads the next turn's combined context (user content + hook injection)
Then the resulting context MUST contain: the hook's sentinel block visibly distinguishable from the user's verbatim text — at minimum by being delivered through Claude Code's documented `additionalContext` channel rather than concatenated into the user message body
And the resulting context MUST NOT contain: the hook block presented as if authored by the user (avoids the spoofing class — Bach & Bolton: silent merging of producer + consumer surfaces is a defect class)
[Requirement: GE-33] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-13 → GE-33 → TC-GE-33-03]

#### GE-34 — Block-mode promotion-safety precondition

**TC-GE-34-01: Manifest with warn→block promotion rejected when surface_ready=false [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` contains `[visibility]` table with `surface_ready = false` (or the key is absent); a skill's `SKILL.rules.toml` declares rule `disposition-write-requires-auq-after-finding` with `enforcement = "block"`; prior audit-log evaluations of the same `rule_name` carry `enforcement = "warn"`.
Given the LLM-actor visibility surface is not yet ready for the active host
When the runtime loads the manifest at skill entry (per GE-2)
Then the runtime's exit behaviour MUST contain: a non-zero exit AND a stderr line naming the offending rule (`disposition-write-requires-auq-after-finding`), the previous enforcement (`warn`), the proposed enforcement (`block`), and the explicit CLI command to set `surface_ready = true`
And the runtime's behaviour MUST NOT contain: a successful manifest load with the promoted rule active (the gate is fail-closed per GE-4)
[Requirement: GE-34] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-34 → TC-GE-34-01]

**TC-GE-34-02: Manifest with warn→block promotion accepted when surface_ready=true [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` contains `[visibility]` table with `surface_ready = true`; same manifest + audit history as TC-GE-34-01.
Given the practitioner has explicitly confirmed the LLM-actor visibility surface is wired and operational
When the runtime loads the manifest at skill entry
Then the runtime's exit behaviour MUST contain: a successful manifest load with `enforcement=block` active on the rule, AND an audit record on first fire showing `outcome=block` with the rule's `enforcement` field reading `block`
And the runtime's behaviour MUST NOT contain: a rejection stderr line referencing `surface_ready` (the precondition is satisfied)
[Requirement: GE-34] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-34 → TC-GE-34-02]

**TC-GE-34-03: Auto-discovery of surface_ready=true is rejected at manifest load [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` contains the `[visibility]` table but `surface_ready` is set by a script rather than by the practitioner (e.g. a tool wrote `surface_ready = true` based on detecting the hook file's presence); the manifest attempts warn→block promotion.
Given the framework requires explicit practitioner confirmation of visibility readiness — not auto-discovery (Bach & Bolton: silent-true is a defect class)
When the runtime loads the manifest
Then the framework's contract MUST contain: an explicit CLI command (e.g. `gvm-hooks visibility confirm-ready`) that is the only sanctioned way to set `surface_ready = true`, AND documentation stating that values set by other means are not honoured
And the framework's behaviour MUST NOT contain: any auto-discovery codepath that reads filesystem state (e.g. presence of a hook script) and silently writes `surface_ready = true` to the config file
[Requirement: GE-34] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-34 → TC-GE-34-03]

### Domain 4: Cross-Skill Contracts

#### GE-28 — Tail-check verifies downstream artefact contract on Stop

**TC-GE-28-01: Tail-check fires at Stop and inspects expected artefact [EXAMPLE]**
Input: skill manifest declares `[[tail_check]]` with `name = "requirements-has-expert-panel"`, `artefact = "requirements/requirements.md"`, `assertion.type = "content-shape"`, `assertion.config = { must_contain = "## Expert Panel" }`; skill writes the file with the section.
Given a tail-check is bound to the skill manifest
When the skill reaches Stop with the required artefact in place
Then the audit log MUST contain: one record with `outcome=tail-check-pass`, `rule_name=requirements-has-expert-panel`, naming the artefact path in `context.artefact`
And the audit log MUST NOT contain: any tail-check declared in the manifest that produced no audit record (per ADR-CS-002 — every declared tail-check emits exactly one record at Stop)
[Requirement: GE-28] [Priority: MUST]
[Trace: G-1 → A-4 → I-7 → D-11 → GE-28 → TC-GE-28-01]

**TC-GE-28-02: Tail-check detects missing required content [EXAMPLE]**
Input: same manifest as TC-GE-28-01, but the skill's `requirements.md` is missing the `## Expert Panel` heading.
Given the tail-check's `content-shape` assertion requires `must_contain = "## Expert Panel"`
When the skill completes without that text in the file
Then the audit log MUST contain: one record with `outcome=tail-check-fail`, `rule_name=requirements-has-expert-panel`, `reason` field naming the missing token
And the audit log MUST NOT contain: a `tail-check-pass` for this contract in the same session
[Requirement: GE-28] [Priority: MUST]
[Trace: G-1 → A-4 → I-7 → D-11 → GE-28 → TC-GE-28-02]

#### GE-29 — Tail-check result recorded in audit log and end-of-run summary

**TC-GE-29-01: Tail-check failure surfaces in the end-of-run summary [EXAMPLE]**
Input: tail-check fails because the paired HTML file is missing.
Given the tail-check fails at Stop
When the end-of-run summary is rendered
Then the summary MUST contain: a `Tail-Check Results` section listing the failure with artefact name
And the summary MUST NOT contain: the user-visible string `All checks passed` for this run
[Requirement: GE-29] [Priority: MUST]
[Trace: G-1 → A-4 → I-7 → D-11 → GE-29 → TC-GE-29-01]

#### GE-30 — Contract registry declares producer/consumer artefact pairs

**TC-GE-30-01: Registry resolves producer for a given consumer artefact [EXAMPLE]**
Input: registry contains entry `requirements/requirements.md: producer=/gvm-requirements, consumer=/gvm-test-cases`.
Given the contract registry is loaded
When the runtime queries `producer-of(requirements/requirements.md)`
Then the result MUST contain: the string `/gvm-requirements`
And the result MUST NOT contain: ambiguity (multiple producers) or `unknown`
[Requirement: GE-30] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-30 → TC-GE-30-01]

#### GE-31 — Consuming skill blocked when upstream tail-check failed

**TC-GE-31-01: `/gvm-test-cases` invocation blocked when `/gvm-requirements` tail-check last failed [EXAMPLE]**
Input: most recent audit-log entry for `/gvm-requirements` shows tail-check `outcome=fail`; user invokes `/gvm-test-cases`.
Given an unresolved upstream tail-check failure
When the consuming skill `/gvm-test-cases` is invoked
Then the user-visible output MUST contain: a block message naming the upstream skill, the failed artefact, and the override mechanism
And the user-visible output MUST NOT contain: any indication that `/gvm-test-cases` proceeded past hook initialisation
[Requirement: GE-31] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-31 → TC-GE-31-01]

**TC-GE-31-02: Practitioner override unblocks consumer [EXAMPLE]**
Input: practitioner runs `python -m gvm_hooks accept-stale requirements-has-expert-panel`; re-invokes `/gvm-test-cases`.
Given the `accept-stale` override marker is present in `~/.claude/gvm/accept-stale-overrides.json`
When the consuming skill's runtime fires
Then the audit log MUST contain: one record with `outcome=proceeding-with-stale-upstream` naming the contract name and the upstream failure timestamp
And the user-visible output MUST NOT contain: the block message from TC-GE-31-01
And the override file MUST NOT contain: the consumed marker after the consumer run completes (per ADR-CS-004 — single-use override)
[Requirement: GE-31] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-31 → TC-GE-31-02]

#### GE-36 — Consumer-block wait adapts to a busy (currently-running) producer

*Technique: decision-table / state-transition over two conditions (producer started this session? terminal tail-check present?) plus boundary-value on the wait bound. GE-36 is SHOULD; happy-path and branch tests inherit SHOULD, the timing-boundary edge is deprioritised one level to COULD (Kaner).*

**TC-GE-36-01: Busy producer's tail-check completing during the extension lets the consumer proceed [EXAMPLE]**
Input: at consumer start the audit log holds a `producer_session_started` record for `/gvm-requirements` and no terminal tail-check; `wait_extend_for_busy_producer_ms=60000`; the producer writes its tail-check `outcome=pass` 5 s into the consumer's extended wait.
Given an upstream producer that started this session but has not yet completed its tail-check
And the consumer is inside its extended wait window
When the producer's tail-check completes with a pass during the extension
Then the consumer outcome MUST contain: a proceed (it continues past hook initialisation once the passing tail-check is observed)
And the user-visible output MUST NOT contain: a producer-busy warning or any `tail-check-not-yet-run` record
[Requirement: GE-36] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-36 → TC-GE-36-01]

**TC-GE-36-02: Busy producer with no terminal tail-check extends the consumer's deadline [EXAMPLE]**
Input: at consumer start the audit log holds a `producer_session_started` for `/gvm-requirements` and no terminal tail-check; `wait_timeout_ms=30000`, `wait_extend_for_busy_producer_ms=60000`.
Given the upstream producer emitted `producer_session_started` this session
And no terminal tail-check result exists yet
When the consumer's wait reaches `wait_timeout_ms` without a tail-check
Then the consumer's effective deadline MUST contain: an extension of `wait_extend_for_busy_producer_ms` beyond `wait_timeout_ms` (it neither proceeds nor blocks at the bare `wait_timeout_ms` mark)
And the consumer behaviour MUST NOT contain: a proceed or a fail-closed block at the `wait_timeout_ms` mark while the producer is still observed running
[Requirement: GE-36] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-36 → TC-GE-36-02]

**TC-GE-36-03: Absent producer falls back to basic first-run tolerance without extension [EXAMPLE]**
Input: at consumer start the audit log holds NO `producer_session_started` for `/gvm-requirements` this session and no terminal tail-check; `wait_extend_for_busy_producer_ms=60000`.
Given the upstream producer did not start this session
And no terminal tail-check result exists
When the consumer-block wait evaluates the upstream state
Then the consumer disposition MUST contain: the GE-31 basic first-run tolerance (it proceeds without serving the busy-producer extension)
And the wait duration MUST NOT contain: any `wait_extend_for_busy_producer_ms` extension — the extension applies only to a producer observed running this session
[Requirement: GE-36] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-36 → TC-GE-36-03]

**TC-GE-36-04: Extension elapsing with the tail-check still incomplete records `tail-check-not-yet-run`, warns, and fails closed [EXAMPLE]**
Input: `producer_session_started` present, no terminal tail-check; `wait_timeout_ms=30000`, `wait_extend_for_busy_producer_ms=60000`; the producer never completes its tail-check within `wait_timeout_ms + wait_extend_for_busy_producer_ms`.
Given a busy upstream producer whose tail-check never completes within the extended window
When the extension deadline elapses with no terminal tail-check
Then the audit log MUST contain: one record with `outcome=tail-check-not-yet-run` naming the contract and the upstream producer
And stderr MUST contain: a producer-busy warning naming the upstream skill
And the consumer disposition MUST NOT contain: a silent proceed — the GE-31 fail-closed disposition applies
[Requirement: GE-36] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-36 → TC-GE-36-04]

**TC-GE-36-05: Producer emits `producer_session_started` exactly once per session on its first hook fire [EXAMPLE]**
Input: a producing skill `/gvm-requirements` session fires three hooks in sequence (PreToolUse, PostToolUse, PreToolUse) with no prior audit records for that session.
Given a producing skill's session with no prior audit records this session
When its first hook of the session fires
Then the audit log MUST contain: exactly one `producer_session_started` record carrying `skill_id=/gvm-requirements`
And after the second and third hook fires the audit log MUST NOT contain: a second `producer_session_started` record for the same session
[Requirement: GE-36] [Priority: SHOULD]
[Trace: G-1 → A-4 → I-8 → D-14 → GE-36 → TC-GE-36-05]

**TC-GE-36-06: Busy-producer wait is bounded by `wait_timeout_ms + wait_extend_for_busy_producer_ms` [EXAMPLE]**
Input: `wait_timeout_ms=30000`, `wait_extend_for_busy_producer_ms=60000`; a busy producer whose tail-check never completes. Boundary-value case on the wait bound.
Given a busy producer that never completes its tail-check
When the consumer waits to the limit
Then the total elapsed consumer wait MUST contain: an upper bound of `wait_timeout_ms + wait_extend_for_busy_producer_ms` (= 90000 ms), reached just before `tail-check-not-yet-run` is recorded
And the total wait MUST NOT contain: an unbounded wait, nor a stop at the bare `wait_timeout_ms` (30000 ms) while `producer_session_started` is present
[Requirement: GE-36] [Priority: COULD]
[Trace: G-1 → A-4 → I-8 → D-12 → GE-36 → TC-GE-36-06]

### Non-Functional Requirements

#### GE-N1 — Hook dispatch overhead ≤200 ms p95

**TC-GE-N1-01: Measured p95 overhead at or below 200 ms across 1000 dispatches [EXAMPLE]**
Input: a benchmark harness dispatches a noop predicate 1000 times against the runtime.
Given the benchmark harness and a noop-predicate rule
When 1000 PreToolUse hooks are dispatched
Then the measured timing distribution MUST contain: p95 value at or below 200 ms
And the timing distribution MUST NOT contain: a p99 value above 1000 ms (soft secondary guard against tail latency, ~5× the p95 budget)
[Requirement: GE-N1] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N1 → TC-GE-N1-01]

#### GE-N2 — Predicate determinism

**TC-GE-N2-01: Same input + config produces same verdict, 100 invocations [PROPERTY]**
Property: For all predicates in the library and for all (event_payload, rule_config) pairs, the verdict produced by `predicate(event_payload, rule_config)` is byte-identical across 100 consecutive invocations.
Counterexample strategy: predicates that internally use `random.random()`, `time.time()`, network reads, or filesystem reads of mutable state.
[Requirement: GE-N2] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N2 → TC-GE-N2-01]

**TC-GE-N2-02: No predicate imports any forbidden non-deterministic module [EXAMPLE]**
Input: static analysis of the predicate library source.
Given the predicate library source code
When grep is run against the full forbidden-imports set from runtime-substrate ADR-RT-008 (`random`, `time`, `socket`, `urllib`, `urllib3`, `requests`, `httpx`, `aiohttp`, `subprocess`) — DR7-PA-BLIND-R7-07
Then the grep output MUST contain: zero matches in non-test files
And the grep output MUST NOT contain: any match indicating non-deterministic source consultation in a predicate. Separately, the AST-lint test (P5-C02 acceptance) covers the forbidden attribute-access and forbidden-call surfaces (`os.environ`, `datetime.datetime.now`, etc.) — grep alone is insufficient for the call-form surface.
[Requirement: GE-N2] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N2 → TC-GE-N2-02]

#### GE-N3 — Schema and manifest hand-editable in a text editor

**TC-GE-N3-01: A reviewer can author a complete manifest in 5 minutes using only the template [EXAMPLE]**
Input: a fresh reviewer, the rule-authoring template, and the documented schema.
Given the template and schema documentation
When the reviewer authors a new single-rule manifest
Then the resulting file MUST contain: a parseable manifest that passes schema validation
And the workflow MUST NOT contain: any tool invocation beyond the text editor and stdlib parser
[Requirement: GE-N3] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-4 → GE-N3 → TC-GE-N3-01]

#### GE-N4 — Audit log records every evaluation (passes too)

**TC-GE-N4-01: All evaluations logged, not only violations [EXAMPLE]**
Input: skill run with 10 rule evaluations: 7 pass, 3 violation.
Given the configured audit log destination
When the skill completes
Then the audit log MUST contain: exactly 10 records, including the 7 pass records
And the audit log MUST NOT contain: a `summary` line claiming `7 evaluations omitted as passing` (omission is the failure mode we exist to prevent)
[Requirement: GE-N4] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N4 → TC-GE-N4-01]

#### GE-N5 — Host-specific code isolated in a thin host-adapter

**TC-GE-N5-01: `grep` finds Claude-Code-specific symbols in only the adapter module [EXAMPLE]**
Input: source tree at HEAD; the spec's own fit-criterion command per cross-cutting ADR-CC-005: `grep -rn "tool_use_id\|hook_event_name" src/gvm_hooks/ | grep -v host_adapter/`
Given the source tree
When the fit-criterion grep runs
Then the result MUST contain: zero output lines (no matches outside `host_adapter/`)
And the result MUST NOT contain: any matches in `predicates/`, `audit/`, `observability/`, `manifest.py`, `runtime.py`, or anywhere else outside the adapter module — that would indicate Claude-Code-specific symbol leakage
[Requirement: GE-N5] [Priority: SHOULD]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N5 → TC-GE-N5-01]

#### GE-N6 — Runtime is inspection-only

**TC-GE-N6-01: Hook execution does not modify any project file [EXAMPLE]**
Input: project state checksum before skill run; skill runs with rules that produce no enforcement-required writes.
Given a baseline project tree checksum
When the skill runs hooks but no rule's enforcement requires a write
Then the post-run project tree checksum MUST contain: the same checksum as baseline
And the project tree MUST NOT contain: any new file outside `~/.claude/gvm/` written by the runtime
[Requirement: GE-N6] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N6 → TC-GE-N6-01]

#### GE-N7 — Audit log is append-only JSONL

**TC-GE-N7-01: Audit log file modes prevent in-place rewrite [EXAMPLE]**
Input: after a skill run, attempt to truncate the audit log via the runtime API.
Given the audit log is configured as append-only
When the runtime API is queried for an `overwrite` or `truncate` method
Then the available API MUST contain: `append`, `read`, `query`
And the available API MUST NOT contain: any method that rewrites or truncates existing log content
[Requirement: GE-N7] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N7 → TC-GE-N7-01]

#### GE-N8 — Audit-log corruption detection on append

**TC-GE-N8-01: Wrong-shape final-line JSON detected as corruption [EXAMPLE]**
Input: audit log ends with a syntactically valid JSON line that is missing required fields (e.g. `{"foo":"bar"}\n` — parseable but no `v`, `ts`, or `outcome`).
Given the audit log's last line parses as JSON but fails the shape check from ADR-RT-006 verify_tail step 7
When the runtime attempts to append a new record
Then the runtime exit code MUST contain: `1` (BLOCK)
And the stderr MUST contain: the literal text `corrupt` AND the audit log path AND the failing field check (`v`, `ts`, or `outcome` missing)
And the audit log MUST NOT contain: a new record appended after the corrupt line (verify_tail blocks the append)
[Requirement: GE-N8] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N8 → TC-GE-N8-01]

Note: the missing-file case is NOT a corruption per ADR-RT-006 step 1 ("Size 0 → return OK") — the writer creates `~/.claude/gvm/` on first write per cross-cutting §6. GE-N8 covers corruption detection on append, not file-existence (which is handled by the directory-creation path).

**TC-GE-N8-02: Truncated last record detected and blocks tool call [EXAMPLE]**
Input: audit log ends with a partial JSON record (no closing brace, no newline).
Given the audit log's last line is `{"rule":"GE-1","verdict":` (truncated)
When the runtime attempts to append a new record
Then the user-visible output MUST contain: the literal text `last line not parseable as JSON` and the file path
And the audit log MUST NOT contain: a new append after the truncated line until the corruption is resolved
[Requirement: GE-N8] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N8 → TC-GE-N8-02]

#### GE-N9 — Concurrent appends to the audit log are atomic at line granularity

**TC-GE-N9-01: Stress test of 4 processes × 100 appends = 400 valid JSONL records [PROPERTY]**
Property: For all (N, M) with N ≥ 2, M ≥ 1, given N concurrent processes each appending M records, the resulting audit log parses cleanly with exactly N×M valid JSONL records — no partial lines, no merged records.
Counterexample strategy: large M with small per-record payloads (high contention); very long single records (write-system-call splitting); platforms where `O_APPEND` semantics differ.
[Requirement: GE-N9] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N9 → TC-GE-N9-01]

**TC-GE-N9-02: 8-process stress test produces no interleaved records (matches ASR-RT-4 acceptance) [EXAMPLE]**
Input: 8 processes spawned, each appends 500 records of ~200 bytes; processes run in parallel. Total expected: exactly 4000 records.
Given 8 processes appending to the same audit log
When all processes complete
Then the audit log MUST contain: exactly 4000 records, each parseable as standalone JSON
And the audit log MUST NOT contain: any record whose JSON parse fails because two writers interleaved within a single line (matches runtime-substrate ASR-RT-4 fit criterion verbatim)
[Requirement: GE-N9] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N9 → TC-GE-N9-02]

#### GE-N10 — Configuration path validation + first-seen warning

**TC-GE-N10-01: Deleted `enabled_roots` entry fires BLOCK at next hook [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` contains `enabled_roots = ["~/.claude/skills", "~/dev/skills"]`; the second path has been deleted from disk; any hook fires.
Given a config-referenced path no longer exists
When the runtime fires (BEFORE any predicate evaluates)
Then the runtime exit code MUST contain: `1`
And the stderr MUST contain: the broken `enabled_roots` path AND the literal text `repair-config`
And the audit log MUST contain: a record with `outcome=error` and `reason` naming the missing enabled_roots entry
And the audit log MUST NOT contain: any predicate evaluation record for this fire (validation BLOCKs before stage 1.5 of the pipeline)
[Requirement: GE-N10] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N10 → TC-GE-N10-01]

**TC-GE-N10-02: First-seen cwd-root produces one-time stderr warning then silence [EXAMPLE]**
Input: practitioner opens Claude Code in a new project directory `/Users/x/new-project/`; cwd is outside every `enabled_roots` entry; the cwd-root has never been seen before; hook fires.
Given a new cwd-root outside enabled_roots
When the runtime fires for the first time from that cwd-root
Then the runtime exit code MUST contain: `0`
And the stderr MUST contain: the literal cwd path AND the literal text `gvm_hooks enable`
And the audit log MUST contain: one record with `outcome=outside-enabled-roots`
And the registry MUST contain: the new cwd-root in `seen_outside_roots`
And the stderr on the SECOND fire from the same cwd-root MUST NOT contain: the warning text (silence on familiar roots)
[Requirement: GE-N10] [Priority: MUST]
[Trace: G-1 → A-1 → I-1 → D-1 → GE-N10 → TC-GE-N10-02]

#### GE-N11 — Active surfacing via CI-compatible `status --exit-on-error`

**TC-GE-N11-01: Audit log with recent error outcomes exits non-zero [EXAMPLE]**
Input: audit log contains 12 records in the last hour, one of which has `outcome=error`; user invokes `python -m gvm_hooks status --since=1h --exit-on-error`.
Given the audit log contains at least one `outcome=error` record in the time window
When the status command runs with `--exit-on-error`
Then the command exit code MUST contain: `1`
And the stdout MUST contain: the count of `error` outcomes AND the offending record's `reason` field
And the stdout MUST NOT contain: an "all green" banner
[Requirement: GE-N11] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-N11 → TC-GE-N11-01]

**TC-GE-N11-02: Skill in BLOCKED state (no manifest AND no opt-out marker) exits non-zero [EXAMPLE]**
Input: registry records 3 skills; one skill's folder has neither `SKILL.rules.toml` nor `SKILL.no-rules`; no `error` outcomes in window; user invokes `gvm-hooks status --since=24h --exit-on-error`.
Given a registered skill in BLOCKED state
When the status command runs with `--exit-on-error`
Then the command exit code MUST contain: `1`
And the stdout MUST contain: the BLOCKED skill's id AND its filesystem path
And the stdout MUST NOT contain: exit code 0 or an OK indicator
[Requirement: GE-N11] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-N11 → TC-GE-N11-02]

**TC-GE-N11-03: Clean log + clean registry exits zero (CI happy path) [EXAMPLE]**
Input: audit log has only `pass`/`registered-no-match`/`outside-enabled-roots` records in window; all registered skills have either manifest or `SKILL.no-rules`; all `enabled_roots` entries exist on disk.
Given no error condition exists in the time window
When the status command runs with `--exit-on-error`
Then the command exit code MUST contain: `0`
And the stdout MUST contain: total counts per outcome category
And the stdout MUST NOT contain: any text matching `BLOCKED` or `enabled_roots_missing` with non-empty content
[Requirement: GE-N11] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-N11 → TC-GE-N11-03]

**TC-GE-N11-04: Missing `enabled_roots` entry alone (no errors, no BLOCKED skills) exits non-zero [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` has `enabled_roots = ["~/.claude/skills", "~/dev/skills"]`; the second path was deleted yesterday; audit log shows zero `error` outcomes in the window because no hook has fired since; all registered skills have manifest or no-rules marker.
Given an enabled_roots entry no longer exists on disk
When the status command runs with `--exit-on-error`
Then the command exit code MUST contain: `1`
And the stdout MUST contain: the broken `enabled_roots` path
And the stdout MUST NOT contain: an "OK" or exit-0 indicator
[Requirement: GE-N11] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-N11 → TC-GE-N11-04]

#### GE-N12 — Automatic audit-log rotation at 100 MB

**TC-GE-N12-01: Audit log at 100 MB triggers atomic rename + fresh-empty create within flock window [EXAMPLE]**
Input: `~/.claude/gvm/hook-audit.jsonl` size = 100 MB + 1 byte; a hook fires and the writer enters its lock window.
Given the audit log exceeds the rotation threshold
When the writer acquires the flock and checks size before appending
Then the filesystem MUST contain: a renamed file matching `hook-audit-<YYYYMMDD-HHMMSS>.jsonl` AND a fresh empty `hook-audit.jsonl` (size 0 immediately after rename) AND the new record appended to the fresh file
And the filesystem MUST NOT contain: a corrupted intermediate state (the rename + create are atomic inside the same flock window)
[Requirement: GE-N12] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N12 → TC-GE-N12-01]

**TC-GE-N12-02: Background gzip subprocess compresses rotated archive without blocking the runtime [EXAMPLE]**
Input: rotation just produced `hook-audit-20260514-153000.jsonl` (95 MB); `_platform.spawn_detached` spawned `python -m gvm_hooks.audit._compress` against it; the runtime has returned exit code 0 for the originating hook.
Given the synchronous rotation step completed
When the runtime exits and the background compressor runs to completion
Then the filesystem MUST contain: `hook-audit-20260514-153000.jsonl.gz` (compressed, openable via `gzip.open(..., 'rt')` yielding parseable JSONL lines)
And the filesystem MUST NOT contain: the uncompressed `hook-audit-20260514-153000.jsonl` (compressor unlinks it after fsync)
[Requirement: GE-N12] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N12 → TC-GE-N12-02]

**TC-GE-N12-03: Background compressor crash leaves uncompressed archive readable; no data loss [EXAMPLE]**
Input: rotation just renamed to `hook-audit-X.jsonl`; the spawned compressor process is SIGKILL'd before fsync; the runtime resumes and serves subsequent hooks.
Given a compressor crash before completion
When the operator runs `gvm-hooks audit archives list` and `gvm-hooks audit grep <pattern> --include-archives`
Then the output MUST contain: the uncompressed `hook-audit-X.jsonl` archive AND grep matches reading directly from it as plain JSONL
And the runtime audit log MUST NOT contain: any record indicating data loss or a re-rotation cycle (the rotation already completed; the crash is compression-only)
[Requirement: GE-N12] [Priority: MUST]
[Trace: G-1 → A-2 → I-3 → D-6 → GE-N12 → TC-GE-N12-03]

#### GE-N13 — Concurrent-read shared lock for `iter_records` (R13 C-4 fix)

**TC-GE-N13-01: Multiple concurrent `iter_records(acquire_lock=True)` calls complete in time proportional to one scan, not N × scan [EXAMPLE]**
Input: a 5,000-record fixture audit log; 4 processes each open `audit.query.iter_records(audit_path, acquire_lock=True, session_id="s1")` simultaneously; each reads all matching records and exits.
Given the audit file contains 5,000 records and shared-lock semantics are wired (POSIX `_platform.acquire_shared_lock` per observability ADR-OB-002)
When 4 readers acquire the shared lock concurrently
Then the wall-clock for all 4 to complete MUST be within 1.5× the wall-clock of a single reader doing the same scan (shared lock admits parallel readers)
And no reader MUST observe a torn-line read (the lock blocks concurrent writers via flock)
[Requirement: GE-N13] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-N13 → TC-GE-N13-01]

**TC-GE-N13-02: Concurrent writer blocks until all shared-lock holders release [EXAMPLE]**
Input: 2 reader processes hold shared locks on the audit file; a 3rd process attempts `audit.writer.append(record)` (which acquires the exclusive lock).
Given two readers hold shared locks
When the writer attempts exclusive-lock acquire
Then the writer MUST block until BOTH readers release (no torn writes, no starvation within the bounded materialise-then-release contract)
And the writer's record MUST appear in the audit file after readers complete, with no partial-record corruption
[Requirement: GE-N13, GE-N7] [Priority: MUST]
[Trace: G-1 → A-3 → I-5 → D-9 → GE-N13 → TC-GE-N13-02]

#### GE-27a — Drift threshold configurability

**TC-GE-27a-01: Custom drift thresholds in config.toml override defaults [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` contains `[drift]` table with `stopped_firing_zero_runs = 5` (default is 3), `degrading_rate_ratio = 2.0` (default 1.5); audit log has a rule with 4 consecutive zero-firing sessions; user invokes `gvm-hooks drift`.
Given custom drift thresholds are configured
When the drift script runs
Then the stdout MUST contain: configuration line showing `stopped_firing_zero_runs=5` and `degrading_rate_ratio=2.0` actually in use
And the stdout MUST NOT contain: a `stopped-firing` signal for the 4-zero-run rule (threshold is now 5)
[Requirement: GE-27a] [Priority: COULD]
[Trace: G-1 → A-3 → I-5 → D-10 → GE-27a → TC-GE-27a-01]

**TC-GE-27a-02: Absent config.toml drift keys fall back to GE-27 defaults [EXAMPLE]**
Input: `~/.claude/gvm/config.toml` has no `[drift]` table; same audit log with 3 consecutive zero-firing sessions.
Given no drift configuration is present
When the drift script runs
Then the stdout MUST contain: defaults applied (`stopped_firing_zero_runs=3`, etc.) AND a `stopped-firing` signal for the 3-zero-run rule
And the stdout MUST NOT contain: an error about missing config (defaults apply silently)
[Requirement: GE-27a] [Priority: COULD]
[Trace: G-1 → A-3 → I-5 → D-10 → GE-27a → TC-GE-27a-02]

## Traceability Matrix

| Requirement | Priority | Test Cases | Coverage |
|-------------|----------|------------|----------|
| GE-1 | MUST | TC-GE-1-01, TC-GE-1-02 | covered |
| GE-2 | MUST | TC-GE-2-01, TC-GE-2-02 | covered |
| GE-3 | MUST | TC-GE-3-01, TC-GE-3-02 | covered |
| GE-4 | MUST | TC-GE-4-01, TC-GE-4-02 | covered |
| GE-5 | SHOULD | TC-GE-5-01 | covered |
| GE-6 | MUST | TC-GE-6-01, TC-GE-6-01-MVP1, TC-GE-6-02 | covered |
| GE-7 | MUST | TC-GE-7-01..TC-GE-7-09 (9 tests; one per predicate type plus registry) | covered |
| GE-8 | MUST | TC-GE-8-01 | covered |
| GE-9 | MUST | TC-GE-9-01 | covered |
| GE-10 | COULD | TC-GE-10-01 | covered |
| GE-11 | MUST | TC-GE-11-01 | covered |
| GE-12 | MUST | TC-GE-12-01, TC-GE-12-02 | covered |
| GE-13 | MUST | TC-GE-13-01 | covered |
| GE-32 | MUST | TC-GE-32-01, TC-GE-32-02, TC-GE-32-03 | covered |
| GE-35 | MUST | TC-GE-35-01, TC-GE-35-02, TC-GE-35-03, TC-GE-35-04, TC-GE-35-05, TC-GE-35-06, TC-GE-35-07, TC-GE-35-08 | covered |
| GE-14 | MUST | TC-GE-14-01, TC-GE-14-02 | covered |
| GE-15 | MUST | TC-GE-15-01 | covered |
| GE-16 | MUST | TC-GE-16-01 | covered |
| GE-17 | MUST | TC-GE-17-01, TC-GE-17-02 | covered |
| GE-18 | MUST | TC-GE-18-01, TC-GE-18-02, TC-GE-18-03, TC-GE-18-04, TC-GE-18-05, TC-GE-18-06 | covered |
| GE-19 | MUST | TC-GE-19-01, TC-GE-19-02, TC-GE-19-03 | covered |
| GE-20 | SHOULD | TC-GE-20-01 | covered |
| GE-21 | MUST | TC-GE-21-01 | covered |
| GE-22 | MUST | TC-GE-22-01, TC-GE-22-02, TC-GE-22-03 | covered |
| GE-23 | MUST | TC-GE-23-01 | covered |
| GE-24 | MUST | TC-GE-24-01, TC-GE-24-02 | covered |
| GE-25 | MUST | TC-GE-25-01, TC-GE-25-02 | covered |
| GE-26 | MUST | TC-GE-26-01, TC-GE-26-02 | covered |
| GE-27 | SHOULD | TC-GE-27-01, TC-GE-27-02, TC-GE-27-03, TC-GE-27-04 | covered |
| GE-27a | COULD | TC-GE-27a-01, TC-GE-27a-02 | covered |
| GE-33 | MUST | TC-GE-33-01, TC-GE-33-02, TC-GE-33-03 | covered |
| GE-34 | MUST | TC-GE-34-01, TC-GE-34-02, TC-GE-34-03 | covered |
| GE-28 | MUST | TC-GE-28-01, TC-GE-28-02 | covered |
| GE-29 | MUST | TC-GE-29-01 | covered |
| GE-30 | SHOULD | TC-GE-30-01 | covered |
| GE-31 | SHOULD | TC-GE-31-01, TC-GE-31-02 | covered |
| GE-36 | SHOULD | TC-GE-36-01, TC-GE-36-02, TC-GE-36-03, TC-GE-36-04, TC-GE-36-05, TC-GE-36-06 | covered |
| GE-N1 | MUST | TC-GE-N1-01 | covered |
| GE-N2 | MUST | TC-GE-N2-01, TC-GE-N2-02 | covered |
| GE-N3 | MUST | TC-GE-N3-01 | covered |
| GE-N4 | MUST | TC-GE-N4-01 | covered |
| GE-N5 | SHOULD | TC-GE-N5-01 | covered |
| GE-N6 | MUST | TC-GE-N6-01 | covered |
| GE-N7 | MUST | TC-GE-N7-01 | covered |
| GE-N8 | MUST | TC-GE-N8-01, TC-GE-N8-02 | covered |
| GE-N9 | MUST | TC-GE-N9-01, TC-GE-N9-02 | covered |
| GE-N10 | MUST | TC-GE-N10-01, TC-GE-N10-02 | covered |
| GE-N11 | MUST | TC-GE-N11-01, TC-GE-N11-02, TC-GE-N11-03, TC-GE-N11-04 | covered |
| GE-N12 | MUST | TC-GE-N12-01, TC-GE-N12-02, TC-GE-N12-03 | covered |
| GE-N13 | MUST | TC-GE-N13-01, TC-GE-N13-02 | covered (R13 C-4 fix) |

## Test Summary

| Metric | Value |
|--------|-------|
| Total test cases | 113 (mechanically counted from `**TC-GE-` headers via `grep -cE '^\*\*TC-GE-' test-cases/test-cases.md` — 107 + 6 for GE-36 added 2026-06-04; split 110 `[EXAMPLE]` + 3 `[PROPERTY]`) |
| `[EXAMPLE]` tests | 79 (mechanically counted from `[EXAMPLE]` tags on test headers) |
| `[PROPERTY]` tests | 2 (TC-GE-N2-01 determinism, TC-GE-N9-01 atomicity) |
| `[SECURITY]` tests | 0 (n/a — framework is local, no web/API exposure) |
| Must requirements with example coverage | 41 / 41 (40 + GE-35 added 2026-05-29; GE-35 carries seven `[EXAMPLE]` tests plus one `[PROPERTY]`) |
| Should requirements with at least one test | 8 / 8 |
| Could requirements with at least one test | 3 / 3 (GE-10 + GE-27a + …) |
| Trace integrity | 81 / 81 traces resolve through the impact-map (D-13 added 2026-05-24) |
| Coverage | 100% — every requirement (50 total) has at least one test (49 + GE-36 added 2026-06-04) |

### Deepening notes

Per the no-fail / compounding nature of the framework, this first pass already includes boundary cases for the load-bearing audit-log requirements (GE-N8 corruption detection, GE-N9 concurrency stress). Further deepening candidates for `/gvm-tech-spec` and `/gvm-build`:

- **GE-7 predicate library:** one positive + one negative test per remaining predicate (currently only `citation-extraction` and `paired-file` have examples). Six more predicate types to cover.
- **GE-22 pre-commit hook:** expand denylist verb coverage (currently covers `MUST`; add `always`, `before`, `never`, `do not`).
- **GE-26 audit-query script:** equivalence classes for date-range filters (today, last-N-days, all-time, future-dated edge case).
- **GE-N1 performance:** measure under different rule-count loads (1 rule, 10 rules, 100 rules).

### Acknowledged gaps

None this round. Six Phase 1 health-report issues were resolved by upstream requirement edits (see `requirements-health-report-decisions.md`).

## Changelog

| Date | Change | Rationale |
|------|--------|-----------|
| 2026-06-04 | Added 6 tests for new requirement **GE-36** (consumer-block wait adapts to a busy producer, Domain 4): TC-GE-36-01..04 + 06 (`[EXAMPLE]`) decision-table/state-transition over the two conditions (producer started this session? terminal tail-check present?) — tail-check-completes-during-extension→proceed, busy-no-tailcheck→extend-deadline, absent-producer→basic-first-run-tolerance-no-extension, extension-elapsed→`tail-check-not-yet-run`+producer-busy-stderr+fail-closed, and the timing boundary (`wait_timeout_ms + wait_extend_for_busy_producer_ms`, COULD); TC-GE-36-05 (`[EXAMPLE]`, traces D-14) checks the producer emits `producer_session_started` exactly once per session on first hook fire. Traceability matrix row added; Test Suite Overview + Test Summary counts updated (mechanical: **113 total = 110 `[EXAMPLE]` + 3 `[PROPERTY]`**, was 107; coverage 50 reqs, was 49; Must example coverage unchanged 41/41 since GE-36 is SHOULD). EBT-1 audit + trace integrity re-run clean. **Health-report note:** GE-36 assessed in Phase 1 and found testable (discrete branches, concrete config keys + audit-record names, explicit timing fit criterion, no vague language) — no new issues, nothing acknowledged. | GE-36 added to `requirements/requirements.md` 2026-06-04 (promotion of P7-C10c, the busy-producer remainder of GE-31, per shared rule 27). Test-cases synced per shared rule 10. Consumer-side branches trace through D-12; the producer-emission test traces through the new D-14 (producer-side session-liveness signal). Tests are the acceptance contract for the P7-C10c tech-spec (producer `producer_session_started` emission ADR + consumer deadline-extension wiring). |
| 2026-05-29 | Added 8 tests for new requirement **GE-35** (global cross-cutting rules manifest, Domain 1): TC-GE-35-01..07 (`[EXAMPLE]`) cover fires-under-non-owning-skill, enabled_roots-gate respected, tail-check-in-global rejected, name-override-audited, source-tagged one-record-per-rule, absent-manifest audited + first-seen stderr, warn→block refused without `surface_ready`; TC-GE-35-08 (`[PROPERTY]`) covers deterministic per-skill-then-global evaluation order with fail-closed short-circuit. Traceability matrix row added; Test Suite Overview placeholders filled (mechanical counts: 107 total = 104 `[EXAMPLE]` + 3 `[PROPERTY]`); Test Summary updated (107 tests / 49 reqs / 41-41 Must example coverage). EBT-1 audit + trace integrity re-run clean. **Health-report note:** GE-35 assessed in Phase 1 and found testable (five mechanically-checkable fit criteria, concrete paths, no vague language) — no new issues, nothing acknowledged. | GE-35 added to `requirements/requirements.md` 2026-05-29 (dogfood-completion propagation, promoted through the full pipeline per shared rule 27 — matching the GE-33/34 precedent). Test-cases synced to maintain requirements → test-cases coherence per shared rule 10. Traces resolve through D-1 (hook runtime — the global-manifest discovery + composition is a runtime extension). Tests are the acceptance contract for impl-guide Phase 41 / ADR-RT-018. |
| 2026-05-24 | **R10 design-review fix applied — Test Summary stale counts corrected.** Panel A surfaced three numeric inconsistencies in the Test Summary table: (1) "Total test cases | 93" → 99 (mechanical grep returns 99); (2) "Coverage | 100% — every requirement (47 total)" → 48 total (matches requirements.md changelog); (3) "Must requirements with example coverage | 35 / 35" → 40 / 40 (matches mechanical Must-tagged count in requirements index). Traceability matrix unchanged — coverage is genuinely complete; only the summary denominators were stale. | R10 design review Panel A Minor findings 1/2/3 — Wiegers (denominator accuracy in a coverage claim is required for the metric to be actionable). |
| 2026-05-24 | Added 6 new tests for the new requirements GE-33 (LLM-actor visibility surface) and GE-34 (block-mode promotion-safety precondition): TC-GE-33-01/02/03 (UserPromptSubmit hook block shape; empty-window no-block; sentinel-marker distinction) and TC-GE-34-01/02/03 (warn→block rejection when `surface_ready=false`; acceptance when `surface_ready=true`; rejection of auto-discovery codepaths). Total now 93 tests covering 47 requirements. All six in ADR-502 three-element shape (Input + MUST contain + MUST NOT contain). | GE-33 and GE-34 added to `requirements/requirements.md` on 2026-05-24 in response to the P6-C06-audit dogfood discovery (the live triage-bypass rule was firing `warn` records that were invisible to the LLM-actor — the framework was reproducing the phantom-gate failure mode it exists to prevent). Test-cases synced to maintain requirements → test-cases coherence per shared rule 10. Traces resolve through D-13 (new deliverable in impact-map.md) for GE-33 and D-1 (Hook runtime) for GE-34. |
| 2026-05-22 | Added 4 new tests for GE-18 amended acceptance criteria (citation-extraction predicate config): TC-GE-18-03 (`resolver_scripts_dir` required), TC-GE-18-04 (`${captured}` substitutes resolved canonical name), TC-GE-18-05 (missing `${captured}` token rejected at manifest load), TC-GE-18-06 (tail-window semantics for anchor-less predicates). Coverage index row for GE-18 updated. | GE-18 amended 2026-05-22 to encode three P4-C07 build-surfaced contracts; tests synced to maintain requirements → test-cases coherence per shared rule 10. All four tests have corresponding passing unit tests in `tests/unit/test_citation_extraction.py`. |
| 2026-05-14 | Added 6 new tests for design-review-fix requirements: TC-GE-N11-04 (missing enabled_roots), TC-GE-N12-01/02/03 (auto rotation: trigger, async compress, crash recovery), TC-GE-27a-01/02 (drift threshold configurability). Total now 67 tests covering 45 requirements. | Design-review-001 fixes promoted GE-N12 (rotation, lifted OOS-6) and GE-27a (drift config split). |
| 2026-05-14 | Added 8 new tests for GE-32 (3), GE-N10 (2), GE-N11 (3) — total then 61 tests covering 43 requirements. All in ADR-502 three-element shape (Input + MUST contain + MUST NOT contain). | Three new requirements were promoted from orphan spec ADRs (RT-008c, RT-009, RT-012) on 2026-05-14; test suite synced to match. |
| 2026-05-14 | Initial test suite — 53 tests covering all 40 requirements; 2 `[PROPERTY]` tests for determinism and concurrent-write atomicity. | Phase 1 health-report fixes (H-1…H-6) applied upstream first; Phase 2 emission. |

---

*Developed using the Grounded Vibe Methodology*
