---
schema_version: 1
---

# Gate Enforcement Framework — Requirements

*May 2026 — Living Document*

Requirements for the GVM gate-enforcement framework: a hook-based runtime that mechanically enforces every GVM Hard Gate, mechanically-enforceable shared rule, and other mechanical methodology contract across all skill invocations, removing rule compliance from the LLM agent's discretion.

Traceability: every in-scope requirement carries `[impact-deliverable: D-N]` linking to the upstream impact-map at `gate-enforcement/impact-map.md`.

## Expert Panel

| Expert | Work | Role in This Document |
|--------|------|-----------------------|
| Karl Wiegers | *Software Requirements* (3rd ed.) | Requirement classification, MoSCoW prioritisation, ambiguity elimination |
| Gause & Weinberg | *Exploring Requirements* | Context-free questioning, assumption surfacing, naming-ambiguity probes |
| Jeff Patton | *User Story Mapping* | Workflow decomposition for the skill-author journey |
| Alan Cooper | *About Face* (4th ed.) | Persona discipline (one human practitioner; the LLM agent is a runtime actor, not a persona) |
| Clayton Christensen | *Competing Against Luck* | Job statement framing the methodology-discipline gap |
| Bob Moesta | *Demand-Side Sales 101* | Four forces of progress (push/pull/anxiety/habit) clarifying motivation |

## Purpose & Vision

Rules written as prose in `shared-rules.md` do not reliably constrain LLM agent behaviour. The motivating evidence is direct: in a heavy work session on 2026-05-13 the agent invoked `/gvm-doc-write` and `/gvm-doc-review` repeatedly, cited 10+ named experts in prose, and called the canonical activation-logging helper zero times. Shared rule 1 — the very first rule — was silently skipped despite being in context. The activation log captured roughly 1-3% of actual skill activity, and three different schema-discipline failures appeared across skills.

The diagnosis: rules embedded in a workflow's primary artefact production get followed (calibration.md is a workflow output, so it gets written); rules that are side-effects on top of the primary workflow get skipped (logging is a side-effect, so it gets dropped). The agent's attention is on producing the artefact, not on the audit trail. Sharper prose is not a fix — the prose was already in context.

The framework is the substrate that closes this gap. It mechanically enforces every GVM Hard Gate, mechanically-enforceable shared rule, and other mechanical methodology contract at the agent's tool-use boundary, removing rule compliance from the agent's discretion. The vision is methodology-on-itself: GVM building the enforcement layer GVM needs, with the same architecture later applicable to any autonomous AI agent system the practitioner builds.

## Target User

**Gerard** — GVM creator. Maintains 15+ GVM skills and 28 shared rules.

- *End goal:* ship methodology that delivers on its claims.
- *Experience goal:* stop second-guessing whether the agent followed rule N.
- *Life goal:* be the kind of practitioner whose published work survives independent verification.
- *Key frustration (concrete, recent):* during one session, wrote ~10 expert citations into prose and called the canonical logging helper zero times — the very rule the methodology relies on most.
- *Context:* methodology is open-source; users include Gerard plus future adopters.

The framework has a second runtime actor — the LLM agent itself (per impact-map A-1) — but that is not a Cooper persona. It is a runtime entity with non-human needs: low-latency hook dispatch, deterministic failure semantics, no spurious blocking. Its needs are captured in the Non-Functional Requirements section, not in the persona.

## Job Statement

**Job (Christensen):** When I write or maintain a GVM skill that contains mechanically-enforceable contracts, I want those contracts enforced at the agent's tool-use boundary by the runtime, so I can stop relying on the LLM's prose discipline and trust the methodology delivers what it claims.

**Four forces (Moesta):**

- *Push:* the methodology-as-written / methodology-as-executed gap is now visible enough to be embarrassing. Downstream work has stalled because the activation log behind it captured ~1-3% of real activity.
- *Pull:* AgentSpec (ICSE 2026), DSPy Assertions, and SOCpilot demonstrate the (event, predicate, enforcement) substrate works. Claude Code already provides PreToolUse, PostToolUse, and Stop hooks.
- *Anxiety:* the framework becomes ceremony that slows skill authorship rather than enforcing it; or it locks the methodology to one agent host.
- *Habit:* writing prose rules in `shared-rules.md` and trusting the agent. This is the habit the framework displaces.

The job's emotional dimension — confidence that the methodology survives scrutiny — drives more decisions than the functional dimension (mechanical enforcement). A framework that mechanically enforces but produces an audit trail no third party can verify still fails the emotional job.

## Functional Domains

(placeholder — to be written)

### Domain 1: Runtime Substrate

The runtime substrate is the execution layer at the agent's tool-use boundary. It loads per-skill rule manifests, dispatches hooks at the configured events (PreToolUse, PostToolUse, Stop), evaluates predicates, applies enforcement actions, and produces an audit trail of what fired. This domain covers D-1 (hook runtime), D-2 (predicate library), and D-3 (end-of-skill consistency verifier).

**GE-1 (Must) [impact-deliverable: D-1]:** the system shall provide a hook runtime that intercepts agent tool-use at three event classes — `PreToolUse` (before a tool call), `PostToolUse` (after a tool call), and `Stop` (skill completion) — using Claude Code's hook substrate.

**GE-2 (Must) [impact-deliverable: D-1]:** at skill entry, the runtime shall load the skill's companion rule manifest (per D-5) and resolve every rule into an executable `(event, predicate, enforcement)` triple before the first tool-use event fires. Every skill must explicitly declare its enforcement state via one of two marker files at the skill root: `SKILL.rules.toml` (opt in with rules) OR `SKILL.no-rules` (explicit opt out, intentionally no rules). A skill folder with neither file is BLOCKED — the runtime exits non-zero and surfaces a stderr message naming the two CLI commands to remediate (`gvm_hooks init` or `gvm_hooks opt-out`). Implicit opt-out by absence-of-file is not permitted; new-skill silence is the failure mode the framework exists to prevent (per GE-4 fail-closed posture; see ADR-RT-008b for the design realisation).

**GE-3 (Must) [impact-deliverable: D-1]:** when a predicate evaluates to a violation, the runtime shall execute the rule's configured enforcement action — at minimum: `block` (the tool call is prevented and a structured failure is surfaced to the agent and to the user) or `warn` (the tool call proceeds and the violation is recorded for the end-of-skill summary).

**GE-4 (Must) [impact-deliverable: D-1]:** the runtime shall fail-closed by default — if a predicate function or enforcement function raises an exception, the agent's tool call shall be blocked and the exception surfaced to the user with the offending rule name, predicate name, and stack trace.

**GE-5 (Should) [impact-deliverable: D-1]:** individual rules in the manifest shall be able to opt into fail-open behaviour via an explicit `on_error: continue` field. When set, a predicate or enforcement exception is logged but does not block the tool call. The default (omitted field) is fail-closed.

**GE-6 (Must) [impact-deliverable: D-1]:** the runtime shall record every rule evaluation — rule name, event class, tool name, predicate verdict (pass / violation / error), enforcement action taken, timestamp — to an append-only audit log at a known path (e.g. `~/.claude/gvm/hook-audit.jsonl`). This log is the substrate the observability domain consumes.

**GE-7 (Must) [impact-deliverable: D-2]:** the system shall provide a library of reusable predicate types covering at minimum the common rule patterns identified in the impact-map: `tool-sequence` (X must precede Y), `side-effect` (file X must be modified during the run), `artefact-existence` (file X exists at the time of event Y), `content-shape` (artefact contains required block / regex match), `parallel-dispatch` (multiple Agent calls in the same message), `paired-file` (MD + HTML in the same run), `citation-extraction` (named experts in output cross-checked against the canonical roster), and `triage-bypass` (deferred finding without preceding `AskUserQuestion`). The eight named patterns are the floor; additional built-in predicates may be added, and project-local custom predicates extend the library further (per GE-10).

**GE-8 (Must) [impact-deliverable: D-2]:** every predicate in the library shall implement a single defined signature accepting (a) the hook event payload provided by the runtime and (b) the rule's configuration block from the manifest, and returning a structured verdict (pass / violation with named offending data). Predicates are pure functions — no global state, no side effects beyond returning the verdict.

**GE-9 (Must) [impact-deliverable: D-2]:** every predicate in the library shall be unit-testable in isolation without invoking the runtime — the predicate accepts a synthetic event payload constructed by the test and returns a verdict the test can assert against.

**GE-10 (Could) [impact-deliverable: D-2]:** the system shall allow a project to register custom predicates from a project-local Python module without modifying the library. Custom predicates implement the same signature as built-in predicates and are referenced from the manifest by their import path.

**GE-11 (Must) [impact-deliverable: D-3]:** at the `Stop` event, the runtime shall execute the manifest's declared exit assertions (e.g., `cited count must equal loaded count`, `paired-file MD + HTML both written`, `calibration row appended`). Exit assertions are a distinct rule type from per-event predicates because they evaluate accumulated state across the entire run, not a single tool call.

**GE-12 (Must) [impact-deliverable: D-3]:** when an exit assertion fails, the runtime shall surface the failure to the user with the assertion name, the expected condition, the observed state, and a pointer to the manifest file declaring the assertion. Failure does not roll back the skill's outputs — they are already written; the failure is the signal that the next skill in the pipeline cannot trust the upstream artefact.

**GE-13 (Must) [impact-deliverable: D-3]:** exit assertions shall be able to reference state accumulated during the skill run via the audit log (GE-6). This is how a `cited count == loaded count` assertion works: the verifier queries the run's audit entries, not the agent's prose.

**GE-32 (Must) [impact-deliverable: D-1]:** the runtime shall detect when a previously-loaded manifest has been removed, renamed, or otherwise become unreadable, and fail-closed on subsequent invocations of that skill. A skill must explicitly opt out of enforcement (by replacing its manifest with a marker file declaring "no rules") rather than implicitly opt out by deleting the manifest. Fit criterion: the runtime maintains a registry recording every skill that has ever loaded a manifest; on hook fire, if a registered skill's manifest is missing at the recorded path, the runtime BLOCKs the tool call with a stderr message naming the registry record, the expected manifest path, and the explicit CLI command for intentional removal. This closes the silent-regression failure mode where a moved or deleted manifest would otherwise downgrade enforcement to opt-out without notice (the exact compounding-failure mode the framework exists to prevent, per GE-4).

**GE-35 (Must) [impact-deliverable: D-1, D-5]: Global cross-cutting rules manifest (plugin-wide enforcement).** Some rules are *cross-cutting* — they express a discipline binding every GVM skill, not one skill's artefacts. Shared rule 1 (`cited-expert-must-be-logged`) is the canonical case; an operator panic kill-switch is another. The per-skill manifest-loading model (GE-2) loads exactly one manifest per hook fire — the `SKILL.rules.toml` in the skill folder enclosing the working directory — so a cross-cutting rule authored in one skill's manifest does not fire when the working directory is under a sibling skill. The system shall provide a single, framework-owned **global rules manifest** that the runtime loads *in addition to* the per-skill manifest and evaluates against the same hook events, so cross-cutting rules enforce wherever the framework is active without being duplicated into every skill's manifest — extending the single-source manifest posture of GE-16/GE-17 from per-skill universality to cross-cutting universality. Fit criteria:

- (a) **Discovery.** The runtime shall load a framework-owned global rules manifest from a fixed path under the GVM home (`~/.claude/gvm/global.rules.toml`), once per hook fire, *after* the in-scope / skill-folder resolution (GE-2 and the `enabled_roots` gate). The global manifest widens *which rules apply within already-enforced directories*, never the enforcement surface itself — a session outside every enabled root stays out of scope.
- (b) **Grammar reuse.** The global manifest shall use the same manifest grammar as `SKILL.rules.toml` (GE-17, GE-18) — the same predicate types, event classes, and enforcement modes — and carry per-event rule entries only. Cross-skill producer/consumer exit-assertions remain the contract registry's responsibility (Domain 4, D-12); a tail-check declaration in the global manifest shall be rejected at load.
- (c) **Composition.** When both manifests contribute rules to a fire, each rule shall be evaluated and recorded as its own audit entry (GE-6), with global-manifest records tagged by source. A per-skill rule whose name collides with a global rule shall override it (most-specific-wins), and the override shall be recorded — never silently shadowed. Evaluation order shall be deterministic (per-skill rules, then non-overridden global rules) because order is observable for fail-closed short-circuit (GE-3, GE-4).
- (d) **Absence and malformation.** Absence of the global manifest shall be an explicit, audited state with a first-seen stderr notice (no silent allow, per the GE-4 fail-closed posture); a malformed global manifest shall fail-closed.
- (e) **Promotion safety.** Promotion of any global rule from `warn` to `block` shall remain subject to the block-mode promotion-safety precondition (GE-34).

This closes the propagation gap surfaced at dogfood completion: the eight live dogfood rules enforce only under gate-enforcement's own folder, so making cross-cutting disciplines enforce plugin-wide would otherwise require duplicating one rule set across every skill's manifest — the single-source violation the framework's own discipline (shared rule 29) exists to prevent. *(Design realisation: runtime-substrate ADR-RT-018; build decomposition: implementation-guide Phase 41 / Slice K.)*

### Domain 2: Rule Authoring

The authoring domain is how a human creates, declares, and onboards rules into the runtime. It covers the rule schema (D-4), the per-skill manifest format that wires rules to skills (D-5), bulk migration of existing prose Hard Gates (D-6), the new-rule template that gates new authoring (D-7), and a pre-commit guard that flags mechanical-sounding contracts written without an enforceable counterpart (D-8).

**GE-14 (Must) [impact-deliverable: D-4]:** every mechanically-enforceable rule shall be expressed using a structured `(event, predicate, enforcement)` schema in addition to its prose statement, regardless of which file declares it. Rule-bearing files include — non-exhaustively — `shared-rules.md`, every skill's SKILL.md (Hard Gates and skill-local rules), and skill-local reference files under `~/.claude/skills/*/references/` (e.g., `review-reference.md`, `ebt-boundaries-defaults.md`, scoring methodology files). The prose explains why; the schema is what the runtime executes. Rules requiring human judgement remain prose-only and are tagged as such.

**GE-15 (Must) [impact-deliverable: D-4]:** every enforceable rule entry shall declare the artefact or tool it gates and the failure-mode classification (e.g., `silent-skip`, `schema-discipline`, `triage-bypass`). The classification is the audit-trail label that ties a runtime violation back to a methodology failure mode.

**GE-16 (Must) [impact-deliverable: D-5]:** every SKILL.md shall have a companion rule-manifest file (e.g., `<skill>.rules.json` or `.rules.toml`) declaring which rules the runtime must enforce when the skill executes — drawn from any rule-bearing file in scope (per GE-14): shared rules, skill-local Hard Gates, or rules declared in reference files the skill loads. The runtime loads the manifest at skill entry (per GE-2). The manifest is the per-skill universality mechanism: every skill enforces explicitly, no implicit defaults.

**GE-17 (Must) [impact-deliverable: D-5]:** the manifest format shall be human-readable, hand-editable, version-controlled alongside SKILL.md, and parseable by the runtime without custom tooling beyond the standard library. Fit criteria: (a) parseable using only the Python standard library — no third-party schema parser or external dependency required; (b) a reviewer can edit a manifest directly in a text editor without a generator or GUI; (c) `git diff` of a manifest change is human-readable text (no binary blobs, no whitespace-only churn introduced by auto-formatters). Manifests are reviewed in pull requests like any other source file.

**GE-18 (Must) [impact-deliverable: D-5]:** the manifest shall support per-rule configuration: which predicate type to apply, predicate-specific arguments (e.g., the canonical roster path AND the resolver-scripts directory for `citation-extraction`, the required block regex for `content-shape`), the enforcement action (`block` / `warn`), and the optional `on_error` override (per GE-5). For `citation-extraction` specifically (added 2026-05-22, P4-C07 build): predicate config carries (a) `allowed_expert_roster_path` — the directory of roster `.md` files, (b) `resolver_scripts_dir` — the directory containing the canonical `_roster_parser.py` + `_citation_resolver.py` modules imported lazily on first evaluation (mirrors P35-C01 `roster-validation`'s ADR-402 cross-tree-import pattern), (c) `expected_log_command_match.command_regex` — a Bash-command template containing the `${captured}` substitution token replaced at runtime with the resolved canonical expert name (not the raw captured alias; the roster's `citation-aliases` field bridges prose-short-form to log-canonical-form), and (d) `within_next_n_calls` — an upper safety cap on the session-record search window, applied as a tail window for anchor-less predicates.

**GE-19 (Must) [impact-deliverable: D-6]:** the system shall provide a migration script that scans every rule-bearing file in scope (per GE-14) — shared-rules.md, every SKILL.md, and skill-local reference files — identifies prose Hard Gates and rule references that are mechanically enforceable, and generates a draft manifest for each skill. The script flags rules requiring human judgement as not-migrate-candidates (they remain prose-only).

**GE-20 (Should) [impact-deliverable: D-6]:** the migration script shall produce a per-skill report listing (a) Hard Gates auto-migrated, (b) Hard Gates flagged as judgement-only, (c) ambiguous Hard Gates requiring human disambiguation. The report is the audit trail of the migration pass — it shows what the framework can and cannot enforce mechanically across the existing skill corpus.

**GE-21 (Must) [impact-deliverable: D-7]:** the system shall provide a rule-authoring template — a structured form (markdown skeleton or interactive prompt) that any new shared rule or Hard Gate must use. The template requires the prose statement, the `(event, predicate, enforcement)` triple if mechanically enforceable, the failure-mode classification, and the artefact or tool gated. Rules added without using the template are flagged by the pre-commit hook (GE-22).

**GE-22 (Must) [impact-deliverable: D-8]:** a pre-commit hook on changes to any rule-bearing file (per GE-14: shared-rules.md, any SKILL.md, any skill-local reference file under `~/.claude/skills/*/references/`) shall scan the diff for mechanical-sounding contract language (`must`, `always`, `before`, `never`, `do not`) and verify each match either has a corresponding manifest entry or is explicitly tagged as judgement-only. Matches without either are surfaced as commit-time warnings, not silent acceptances.

**GE-23 (Must) [impact-deliverable: D-8]:** the pre-commit hook shall also verify that any rule referenced in a manifest exists in one of the rule-bearing files (per GE-14): shared-rules.md, the relevant SKILL.md, or a skill-local reference file. No manifest entries pointing at nothing.

### Domain 3: Observability

The observability domain converts the audit log produced by the runtime (GE-6) into something the practitioner and the methodology itself can act on. Two surfaces: end-of-run summaries that arrive at the moment of decision (D-9), and a queryable historical record for retrospective analysis and methodology improvement (D-10).

**GE-24 (Must) [impact-deliverable: D-9]:** at the end of every skill run, the runtime shall surface a structured summary to the user containing (a) rules evaluated, (b) predicate verdicts (pass / violation), (c) enforcement actions taken (block / warn / no-op), (d) exit assertion results (pass / fail). The summary is shown inline at skill completion, not buried in a log file the practitioner must hunt for.

**GE-25 (Must) [impact-deliverable: D-9]:** the end-of-run summary shall distinguish between expected pass-throughs (rules whose preconditions did not fire) and active passes (rules that fired and the agent satisfied). A summary that hides "no rules fired" by treating it as success is indistinguishable from a runtime that did not load the manifest at all.

**GE-26 (Must) [impact-deliverable: D-10]:** the system shall provide an audit-query script that answers historical questions over the audit log: "show rule-N invocations in the last N days", "show all enforcement-action `block` events by skill", "show the trend of violations by skill over time". The script reads the audit log directly — no database required.

**GE-27 (Should) [impact-deliverable: D-10]:** the audit-query script shall surface drift signals: a rule whose evaluation count drops from a previously-established cadence (fit criterion: rule fired at least once per run in the prior 5 runs but has fired zero times in the last 3 consecutive runs — flag as `stopped-firing`), or a rule whose violation rate rises (fit criterion: violation rate in the last 5 runs is at least 1.5× the rate of the preceding 5 runs, with at least 10 evaluations in each window — flag as `degrading`). The thresholds are conservative starting values.

**GE-27a (Could) [impact-deliverable: D-10]: Drift threshold configurability.** Drift signal thresholds (the 5-run cadence, the 3 zero-firing window, the 1.5× rate ratio, the 10-evaluation minimum) shall be readable from `~/.claude/gvm/config.toml` keys under a `[drift]` table; absent keys fall back to the defaults stated in GE-27. The practitioner can tune false-positive rate without code changes.

**GE-33 (Must) [impact-deliverable: D-13]: LLM-actor visibility surface.** The framework's actor model names two actors: the human practitioner (A-2) and the LLM agent (A-1). Existing observability deliverables (D-9 end-of-run summary, D-10 audit-query) surface state to the practitioner. The LLM actor — the actor that issues the gated tool calls — sees the audit log only by explicitly querying it via tool use, which means `warn`, `block`, and `error` outcomes from the runtime's own rules are invisible to the LLM in real time. A gate the actor cannot see is structurally equivalent to no gate at all (the phantom-gate failure mode the framework exists to prevent — I-1). The system shall provide a per-turn context-injection surface that makes recent runtime outcomes visible to the LLM agent before it acts. Fit criterion: a hook bound to the agent host's per-turn context event (e.g. Claude Code `UserPromptSubmit`) shall, on every user turn, read the audit log for `warn`, `block`, and `error` outcomes within a configurable lookback window (default 1 hour, configurable via `~/.claude/gvm/config.toml` `[visibility]` table key `lookback_duration` using the existing duration grammar `<int>(s|m|h|d)`), format them as a structured context block via the host's documented context-injection mechanism, and emit the block so it is visible to the LLM on its next turn. The block shall name `rule_name`, `outcome`, `session_id`, `ts`, and `reason` per surfaced record, and be wrapped in a sentinel marker that distinguishes it from user-authored content. Empty windows produce no block — no signal → no prompt bloat.

**GE-34 (Must) [impact-deliverable: D-1]: Block-mode promotion-safety precondition.** The enforcement lifecycle promotes rules from `warn` to `block` as accumulated active-pass evidence justifies (per the dogfood policy in `SKILL.rules.toml`). Promotion to `block` rejects the gated tool call outright — without the LLM-actor visibility surface (GE-33), a `block` outcome reaches the LLM only as a tool error stripped of its methodological context (rule name, reason, source manifest), giving the actor no way to self-correct, retry intelligently, or surface a coherent message to the practitioner. No rule shall be promoted from `warn` to `block` in any skill's manifest until the LLM-actor visibility surface is operational for the active host environment. Fit criterion: the manifest-load path (GE-2) shall reject any manifest whose `enforcement = "block"` value was previously `enforcement = "warn"` for the same `rule_name` unless `~/.claude/gvm/config.toml` records `[visibility]` table key `surface_ready = true` for the active host. The flag is set explicitly by the practitioner after verifying the visibility surface is wired — never auto-discovered (Bach & Bolton: silent-true is a defect class). On rejection, the runtime surfaces a stderr message naming the offending rule, the previous and proposed enforcement values, and the explicit CLI command to set the readiness flag.

### Domain 4: Cross-Skill Contracts

The cross-skill domain enforces the producer/consumer contracts between adjacent pipeline phases. The single-skill enforcement domains (1, 2, 3) protect each skill's own outputs; this domain protects the seams where skill N hands off to skill N+1. Without it, a downstream skill would have to re-validate every upstream artefact, or trust an artefact whose producer's exit assertions silently failed.

**GE-28 (Must) [impact-deliverable: D-11]:** the system shall provide a tail-check script bound to each skill's manifest that, on `Stop`, verifies the artefact contract the next skill in the pipeline depends on (e.g., handover present, calibration row appended, paired MD + HTML both written, expected sections present in the output document). Tail-checks are the artefact-shape equivalent of unit tests at the pipeline seam.

**GE-29 (Must) [impact-deliverable: D-11]:** the tail-check shall produce a contract-pass / contract-fail signal that is recorded in the audit log (GE-6) and surfaced in the end-of-skill summary (GE-24). A contract-fail does not roll back the skill; it marks the artefact as not-trusted-by-downstream, which the contract registry (GE-30) consumes.

**GE-30 (Should) [impact-deliverable: D-12]:** the system shall maintain a contract registry declaring producer/consumer artefact pairs across the pipeline (e.g., `/gvm-requirements` produces `requirements/requirements.md`; `/gvm-test-cases` consumes it). The registry is a single file the runtime reads.

**GE-31 (Should) [impact-deliverable: D-12]:** when a skill is invoked that consumes an upstream artefact, the runtime shall consult the contract registry, locate the upstream skill's last tail-check result for that artefact, and block the consuming skill if the upstream tail-check failed and was not explicitly overridden by the practitioner. This is the cross-skill equivalent of fail-closed (GE-4) at the pipeline seam.

**GE-36 (Should) [impact-deliverable: D-12, D-14]:** the consumer-block wait (GE-31) shall distinguish a producer that is *not running this session* from a producer that is *running but has not yet completed its tail-check*, and adapt its wait accordingly. To make the distinction observable, each producing skill shall emit a `producer_session_started` audit record at the first hook fire of its session, carrying the producer's `skill_id`. When the runtime is blocked pending an upstream producer's tail-check and observes **no** `producer_session_started` for that producer this session, it shall proceed under the existing basic first-run tolerance (GE-31) without extending the wait; when it observes a `producer_session_started` for that producer with no terminal tail-check result yet, it shall extend its wait deadline by the configured `wait_extend_for_busy_producer_ms` budget rather than proceeding or blocking. If, after the extension elapses, the producer's tail-check still has not completed, the runtime shall record a `tail-check-not-yet-run` audit outcome, surface a producer-busy warning to stderr, and then apply the GE-31 fail-closed disposition. Fit criterion: a consumer invoked while its producer is mid-run waits up to `wait_timeout_ms + wait_extend_for_busy_producer_ms` before it stops waiting, not the bare `wait_timeout_ms`; a consumer whose producer is absent this session is unaffected by the extension and behaves exactly as GE-31 basic polling. The polling-wait interval is excluded from the GE-N1 dispatch-latency budget (documented QA-scenario exception, architecture-overview §5), consistent with the basic-polling wait already shipped for GE-31.

## Non-Functional Requirements

These NFRs apply across all four domains. The runtime actor (A-1, the LLM agent) is most sensitive to performance and determinism; the human practitioner (A-2) is most sensitive to maintainability and audit fidelity.

**GE-N1 (Must) [impact-deliverable: D-1]: Performance.** Hook dispatch overhead added by the runtime shall be ≤200 ms p95 per intercepted tool call. Measurement: end-to-end wall-clock from hook entry to hook exit, excluding the predicate's own compute (which is the rule author's budget, not the runtime's). Cold-start cost for a fresh Python 3.11 process is ~50–80 ms on POSIX hardware (M-series macOS / modern Linux); the remaining ~120 ms covers manifest load, predicate evaluation, audit-log lock+verify+fsync. Above 200 ms p95, the agent's perceived responsiveness degrades and the framework risks adoption resistance.

**GE-N2 (Must) [impact-deliverable: D-1]: Determinism.** A predicate evaluated against the same event payload and the same manifest configuration shall produce the same verdict on every invocation. No predicate may consult network state, system clock, or random number generator. Determinism is what makes the audit log replay-correct: a violation logged today must be reproducible tomorrow.

**GE-N3 (Must) [impact-deliverable: D-4]: Maintainability.** The rule schema and manifest format shall be hand-editable by a human reviewer in a text editor without specialised tooling. A manifest that requires a GUI or generator to edit defeats the version-control review path.

**GE-N4 (Must) [impact-deliverable: D-6]: Audit fidelity.** The audit log shall record every rule evaluation regardless of verdict — passes, violations, and errors. A log that only records violations cannot answer "did rule N fire at all?" — which is the diagnostic question that motivated the framework. **Exception:** when the audit log itself is the failure surface (corrupt log per ADR-RT-006 verify_tail or lock-acquisition exhaustion per ADR-RT-007), the runtime cannot append to it; the error is surfaced to stderr instead. The absence of an audit record is itself the signal — observable via the next status check or the next successful tool call. DR7-PA-BLIND-R7-01.

**GE-N5 (Should) [impact-deliverable: D-1]: Portability foundation.** Although this round targets Claude Code only (per Constraint C-1), the runtime shall keep host-specific code isolated. Fit criterion: every Claude-Code-specific symbol — hook event-payload field names, hook registration syntax, host process IPC details — appears in exactly one module (the host adapter); no other module imports anything Claude-Code-specific. Verifiable by `grep` against the codebase. A future port to another agent host (Copilot CLI, MCP-based runtime, custom agent) is then an extension (add a second adapter) rather than a rewrite.

**GE-N6 (Must) [impact-deliverable: D-1]: Operational safety.** The runtime shall not modify the user's project files except where a rule's enforcement explicitly requires it (e.g., appending to the audit log, writing a violation marker). The runtime is an inspection layer, not a refactoring layer.

**GE-N7 (Must) [impact-deliverable: D-6]: Audit-log integrity.** The audit log shall be append-only and human-readable (JSONL). Append-only is essential to replay correctness — a log a process can rewrite is a log that can erase its own evidence of failure. Rotation, archival, and retention policies remain out of scope this round (OOS-6); the practitioner manages the log file with standard shell tools.

**GE-N8 (Must) [impact-deliverable: D-6]: Audit-log corruption detection.** On append, the runtime shall verify the audit log is structurally valid (file exists at the expected path, last line ends in a newline, last record is parseable JSON). If any check fails, the runtime shall refuse the append, surface the corruption to the user with the file path and the failing check, and block the current tool call (fail-closed per GE-4). Appending to a corrupted audit log silently is the exact failure mode the framework exists to prevent — a methodology rule's enforcement record cannot rest on a log the runtime didn't notice was broken.

**GE-N9 (Must) [impact-deliverable: D-6]: Concurrent-write atomicity.** When two skill invocations run concurrently (two terminals, two Claude Code sessions, parallel subagent dispatch) and both attempt to append to the same audit log, writes shall be atomic at line granularity. Two records may interleave between lines but never within a line. Fit criterion: under a stress test of N concurrent processes each appending M records, the resulting log parses cleanly with exactly N×M valid JSONL records, no partial lines, no merged records.

**GE-N10 (Must) [impact-deliverable: D-1]: Configuration path validation + first-seen warning.** Framework configuration that references filesystem paths (the `enabled_roots` list declaring which directory trees enforcement applies to) shall be validated on every hook fire; if any referenced path no longer exists or is unreadable, the runtime BLOCKs with a clear stderr message and a CLI affordance for repair. Additionally, the first time any new cwd-root produces an "outside scope" outcome, the runtime shall surface a one-time stderr warning naming the path and the CLI command to enable it; subsequent fires from the same cwd-root are quiet (recorded in a per-host registry). Fit criterion: deleting an `enabled_roots` entry surfaces a BLOCK at the next hook fire, not at the operator's next manual log inspection; a new project directory produces exactly one stderr warning per cwd-root, then quiet. This closes two silent-failure modes: (a) path drift downgrading enforcement coverage without notice, (b) a practitioner working in an unfamiliar directory assuming the framework is enforcing when it is not.

**GE-N12 (Must) [impact-deliverable: D-6]: Automatic audit-log rotation.** When the audit log reaches 100 MB, the runtime shall atomically rename it (inside the same `flock` window as a normal append) to `hook-audit-<YYYYMMDD-HHMMSS>.jsonl`, create a fresh empty audit file, and spawn a detached background subprocess to compress the rotated archive to `hook-audit-<YYYYMMDD-HHMMSS>.jsonl.gz`. The synchronous rename + create must complete within the GE-N1 latency budget (~µs scale). The background compression must not delay any subsequent hook fire. If the background compressor crashes, the operator must find an uncompressed `.jsonl` archive that remains readable by the streaming reader; no data loss. Replaces and removes OOS-6.

**GE-N13 (Must) [impact-deliverable: D-6]: Concurrent-read concurrency for audit-log consumers.** When multiple Stop-hook predicates, drift computations, or status queries iterate the audit log concurrently, the read paths shall not serialise against each other. Writers (single `append`) still hold an exclusive lock; readers (`iter_records`) hold a shared lock that admits other shared-lock holders but blocks exclusive-lock acquisition. Fit criterion: N concurrent `iter_records(acquire_lock=True)` calls complete in time proportional to one scan, not N × scan; a concurrent writer's `acquire_exclusive_lock` blocks until every reader's shared lock is released. Closes the latency cliff the v1 LOCK_EX-for-readers shape would produce when Phase 4 citation-extraction + P6 drift + P7 tail-check fire on the same Stop event. Surfaced by P3-C04b R1 review pass; promoted at user direction 2026-05-15.

**GE-N11 (Must) [impact-deliverable: D-9]: Active surfacing via CI-compatible status command.** The framework shall provide a `status` CLI subcommand that, given a `--exit-on-error` flag and a time-window argument, exits non-zero if (a) any `error` outcome appears in the audit log within the window, OR (b) any registered skill is in a BLOCKED state (missing both manifest and explicit no-rules marker), OR (c) any `enabled_roots` entry is missing on disk. Fit criterion: the command is suitable for invocation in CI pipelines, pre-commit hooks, and shell startup scripts; a non-zero exit fails the surrounding workflow, surfacing degradation without requiring manual audit-log inspection. This extends GE-25 (status report on framework health) from a passive read surface to an active assertion the practitioner can wire into their workflow — necessary because audit-log records are passive (operators don't habitually read them), and silent degradation defeats the framework's enforcement purpose.

## Assumptions

- **A-1.** Claude Code's `PreToolUse`, `PostToolUse`, and `Stop` hook substrate is stable enough across versions that the runtime can target it without per-version adapters. If Claude Code introduces a breaking change, the host-adapter module (per GE-N5) absorbs it.
- **A-2.** Every methodology rule the framework needs to enforce is expressible as a deterministic predicate over the hook event payload plus optional file-system reads (no network, no LLM-as-judge needed for this round). LLM-as-judge predicates are an explicit later-round consideration.
- **A-3.** The user's environment has Python 3 available — consistent with existing GVM scripts in `~/.claude/skills/gvm-design-system/scripts/`. No additional runtime is introduced.
- **A-4.** The audit log lives on local disk under `~/.claude/gvm/`. Remote shipping, dashboards, or multi-machine aggregation is out of scope.
- **A-5.** A skill's identity at runtime can be reliably determined from the prompt context or `.claude/settings.json` metadata (this is an implementation question; the assumption is that some mechanism exists).
- **A-6.** The practitioner accepts the trade-off that fail-closed defaults will occasionally block legitimate actions during the framework's own development, in exchange for never silently allowing a methodology violation through (per the failure-mode answer recorded in the discovery session).

## Constraints

- **C-1.** Target host this round is Claude Code only. Multi-host portability is deferred to a later round; the host-adapter module (GE-N5) keeps the door open.
- **C-2.** Implementation language is Python 3 + standard library. Third-party packages are permitted only where the standard library cannot reasonably cover the need.
- **C-3.** No external services (no database, no message queue, no remote API). The runtime, audit log, and query script all run locally against local files.
- **C-4.** The framework must coexist with the existing GVM skill installation under `~/.claude/skills/` and the existing GVM data directory under `~/.claude/gvm/`. It must not require restructuring either.
- **C-5.** The framework must not require any modification to the LLM agent itself — it operates entirely at the hook substrate the agent host already provides.

## Out of Scope

Items explicitly deferred or excluded from this round of requirements. Each is a candidate for a future round, not a permanent exclusion unless noted.

- **OOS-1.** Multi-host runtimes (Copilot CLI, Cursor, generic MCP). Foundation kept open via GE-N5; actual ports deferred.
- **OOS-2.** LLM-as-judge predicates (predicates that delegate the decision to a separate LLM call). Deterministic Python predicates only this round.
- **OOS-3.** Auto-remediation — the runtime flags and blocks; it does not auto-fix violations.
- **OOS-4.** Remote audit-log aggregation, dashboards, multi-machine roll-up. Audit log is local-disk-only.
- **OOS-5.** Per-user or multi-tenant audit-log separation. The framework runs in a single user's local environment.
- ~~**OOS-6.** Audit-log rotation, archival, and retention policies.~~ — **Lifted 2026-05-14 by GE-N12.** Rotation is now in-scope and automatic at 100 MB with async gzip compression.
- **OOS-7.** A graphical UI for manifest authoring. Manifests are text files edited in the practitioner's editor of choice (per GE-N3).
- **OOS-8.** Backward-compatibility shims for skills that pre-date this framework. Pre-framework skills must explicitly opt in (write `SKILL.rules.toml`) or opt out (write `SKILL.no-rules`); a skill folder with neither file is BLOCKED at every hook fire until remediated (per amended GE-2 and ADR-RT-008b). Migration to manifested form is the path forward; the `migrate` CLI (ADR-RA-009) scaffolds the draft manifest.

## Open Questions

All six open questions raised in the initial requirements round were resolved during `/gvm-tech-spec` (2026-05-14). Each is recorded below with the resolving spec section. New open questions would appear here in future rounds.

| OQ | Resolution | Source |
|---|---|---|
| OQ-1 — Manifest format | **TOML.** Stdlib `tomllib` (3.11+); comments + nested tables survive hand-editing; established convention via `pyproject.toml`. | `specs/cross-cutting.md` ADR-CC-002 |
| OQ-2 — Audit-log path | **Single global file** `~/.claude/gvm/hook-audit.jsonl`. | `specs/cross-cutting.md` ADR-CC-003 |
| OQ-3 — Skill-id discovery | Runtime walks parent directories from cwd until it finds a folder containing `SKILL.md`, `SKILL.rules.toml`, or `SKILL.no-rules`. That folder's basename is the skill id. | `specs/architecture-overview.md` §3.1; `specs/cross-cutting.md` ADR-CC-008 |
| OQ-4 — Predicate filesystem access | **Read-only**, sandboxed to cwd + `~/.claude/gvm/` via three explicit config forms (`path` / `path_glob` / `path_in_payload`); no `..` traversal. | `specs/rule-authoring.md` ADR-RA-007 |
| OQ-5 — Self-enforcement | **Yes** — framework ships its own `SKILL.rules.toml` evaluated by the same runtime (dogfood). | `specs/architecture-overview.md` §3.4 |
| OQ-6 — Rule-bearing file enumeration | Any `*.md` under the skill directory tree, addressable via `path_glob` (typically `SKILL.md` and `references/**/*.md`). The migration script is OOS for v1; explicit enumeration not needed since rules target files by glob. | `specs/rule-authoring.md` ADR-RA-007 |

## Requirements Index

| ID | Domain | Summary | Priority |
|----|--------|---------|----------|
| GE-1 | Runtime | Hook runtime intercepts PreToolUse / PostToolUse / Stop on Claude Code | Must |
| GE-2 | Runtime | Manifest loaded at skill entry; neither SKILL.rules.toml nor SKILL.no-rules marker = BLOCK | Must |
| GE-3 | Runtime | Enforcement actions block / warn on violation | Must |
| GE-4 | Runtime | Fail-closed default on predicate / enforcement exception | Must |
| GE-5 | Runtime | Per-rule `on_error: continue` opt-in | Should |
| GE-6 | Runtime | Append-only audit log of every rule evaluation | Must |
| GE-7 | Runtime | Predicate library covers eight common patterns | Must |
| GE-8 | Runtime | Predicates implement defined pure-function signature | Must |
| GE-9 | Runtime | Predicates unit-testable in isolation | Must |
| GE-10 | Runtime | Custom predicates registrable from project-local Python | Could |
| GE-11 | Runtime | Stop event runs declared exit assertions | Must |
| GE-12 | Runtime | Exit assertion failure surfaced with state and source pointer | Must |
| GE-13 | Runtime | Exit assertions reference accumulated audit-log state | Must |
| GE-32 | Runtime | Manifest-disappearance detection (registry); explicit opt-out marker required | Must |
| GE-35 | Runtime | Global cross-cutting rules manifest — framework-owned, loaded alongside per-skill manifest for plugin-wide enforcement | Must |
| GE-14 | Authoring | Mechanically-enforceable rules use (event, predicate, enforcement) schema across all rule-bearing files | Must |
| GE-15 | Authoring | Rules declare gated artefact / tool and failure-mode classification | Must |
| GE-16 | Authoring | Every SKILL.md has a companion rule-manifest file | Must |
| GE-17 | Authoring | Manifest is human-readable, hand-editable, version-controlled | Must |
| GE-18 | Authoring | Manifest supports per-rule predicate config and enforcement override | Must |
| GE-19 | Authoring | Migration script generates draft manifests from existing prose rules | Must |
| GE-20 | Authoring | Migration produces per-skill report (auto / judgement / ambiguous) | Should |
| GE-21 | Authoring | Rule-authoring template required for new rules | Must |
| GE-22 | Authoring | Pre-commit hook flags mechanical-sounding contracts without manifest | Must |
| GE-23 | Authoring | Pre-commit hook flags manifest entries pointing at non-existent rules | Must |
| GE-24 | Observability | End-of-run summary surfaces evaluations / verdicts / actions / assertions | Must |
| GE-25 | Observability | Summary distinguishes pass-throughs from active passes | Must |
| GE-26 | Observability | Audit-query script answers historical questions over the log | Must |
| GE-27 | Observability | Audit-query surfaces drift signals | Should |
| GE-27a | Observability | Drift thresholds configurable via config.toml `[drift]` table | Could |
| GE-33 | Observability | LLM-actor visibility surface: per-turn context injection of recent warn/block/error records | Must |
| GE-34 | Observability | Block-mode promotion-safety precondition: visibility surface must be ready before any rule promotes warn→block | Must |
| GE-28 | Cross-skill | Tail-check verifies downstream artefact contract on Stop | Must |
| GE-29 | Cross-skill | Tail-check result recorded in audit log and end-of-run summary | Must |
| GE-30 | Cross-skill | Contract registry declares producer/consumer artefact pairs | Should |
| GE-31 | Cross-skill | Consuming skill blocked when upstream tail-check failed | Should |
| GE-36 | Cross-skill | Consumer-block wait adapts to a busy (currently-running) producer via `producer_session_started` | Should |
| GE-N1 | NFR | Hook dispatch overhead ≤200 ms p95 | Must |
| GE-N2 | NFR | Predicate determinism (no clock / network / RNG) | Must |
| GE-N3 | NFR | Schema and manifest hand-editable in a text editor | Must |
| GE-N4 | NFR | Audit log records every evaluation (passes too, not only violations) | Must |
| GE-N5 | NFR | Host-specific code isolated in a thin host-adapter | Should |
| GE-N6 | NFR | Runtime is inspection-only; does not modify project files outside enforcement | Must |
| GE-N7 | NFR | Audit log is append-only JSONL (integrity); rotation in scope via GE-N12 | Must |
| GE-N8 | NFR | Runtime detects audit-log corruption on append; fail-closed | Must |
| GE-N9 | NFR | Concurrent appends to the audit log are atomic at line granularity | Must |
| GE-N13 | NFR | Concurrent-read concurrency — shared lock for `iter_records` consumers | Must |
| GE-N10 | NFR | Config-path validation on every fire + first-seen stderr warning for new cwd-roots | Must |
| GE-N11 | NFR | `status --exit-on-error` CLI subcommand for active CI-compatible surfacing | Must |
| GE-N12 | NFR | Automatic 100 MB log rotation with async gzip; replaces OOS-6 | Must |

## Priority Model

| Level | Meaning |
|-------|---------|
| **Must** | Non-negotiable. The framework fails its purpose without this. |
| **Should** | Expected behaviour. Omit only with explicit justification. |
| **Could** | Desirable enhancement. Include if effort is low. |
| **Won't** | Explicitly deferred to a future round (see Out of Scope). |

## Changelog

| Date | Change | Rationale |
|------|--------|-----------|
| 2026-06-04 | Added **GE-36** (Should, D-12 + D-14) to Domain 4: the consumer-block wait adapts to a busy (currently-running) producer — producing skills emit a `producer_session_started` audit record on first hook fire, and the consumer extends its wait by `wait_extend_for_busy_producer_ms` when the producer is mid-run rather than timing out. Added matching deliverable **D-14** (producer-side session-liveness signal) under I-8 in `impact-map.md`. Index row added in the Cross-skill group; total now **50 requirements**. | Promotion of P7-C10c (the busy-producer remainder of GE-31), per shared rule 27. P7-C10b (2026-06-04) shipped GE-31 basic polling and left `wait_extend_for_busy_producer_ms` validated-but-inert plus the `_polling.wait_for_upstream` deadline seam; the busy-producer distinction was deferred because no code emits `producer_session_started` — a genuinely new producer-side mechanism. Framed as its own GE-NN rather than acceptance criteria on GE-31 (the producer emission is new capability, not a clarification of the existing block), at user direction. Should, matching parent GE-31: it prevents a consumer from racing a concurrently-running producer, a correctness refinement at the seam rather than a cosmetic optimisation. |
| 2026-05-29 | Added **GE-35** (global cross-cutting rules manifest — plugin-wide enforcement, Must, D-1 + D-5) to Domain 1 (Runtime Substrate), continuing the GE-NN sequence. Index row added in the Runtime group; total now **49 requirements**. | Dogfood-completion surfacing, promoted through the full pipeline per shared rule 27 (matching the GE-33/34 precedent). With the dogfood spine complete (GE-7 8/8 — all eight predicate types have a live warn-mode rule in `gate-enforcement/SKILL.rules.toml`), the deferred "enforce everywhere the plugin installs" work was scoped in `/gvm-tech-spec` (2026-05-29). The scoping found the per-skill manifest-loading model (GE-2) fires a cross-cutting rule only when the working directory is under the skill whose manifest carries it — so shared rule 1 and the other cross-cutting disciplines do NOT enforce plugin-wide. User chose the global-manifest design (ADR-RT-018) over per-skill duplication (the latter being the single-source/DRY violation shared rule 29 exists to prevent), then directed that the propagation be backed by a formal requirement before `/gvm-build` executes Phase 41 — this entry is that requirement. Must per the framework's core purpose (a discipline that enforces only under one skill is not "universal enforcement"). |
| 2026-05-24 | Added **GE-33** (LLM-actor visibility surface, Must, D-13) and **GE-34** (block-mode promotion-safety precondition, Must, D-1) to Domain 3. Added matching deliverable **D-13** to `impact-map.md`. Total now **48 requirements** (per coverage-audit §6 reconciled count; prior 45 was a stale count from R5 — see coverage-audit changelog). | Mid-build surfacing during P6-C06-audit (`gvm-hooks audit` query CLI). The live triage-bypass rule shipped in P4-C08-wire was firing `warn` correctly on the audit log; the practitioner could see them via `gvm-hooks audit`, but the LLM actor executing the build could not see them in real time — only post-hoc when the practitioner pointed them out. The framework was reproducing the phantom-gate failure mode it exists to prevent: a gate that fires but is invisible to the actor required to act on it. The original requirement set scoped observability to the practitioner surface (GE-24/25/26 — end-of-run summary + status CLI + audit query); the LLM-as-actor visibility loop was structurally missing. GE-34 closes the safety gap: promoting any rule to `block` mode before LLM visibility exists would hard-fail the agent's tool calls with no actionable feedback. Both Must per `feedback_user_decides_triage` + the user's explicit "the whole point of a structured approach" directive (2026-05-15). |
| 2026-05-14 | Design-review fixes (round 1): amended GE-N1 latency target from <100ms to ≤200ms (acknowledges Python fresh-process cold-start arithmetic in ADR-RT-001); amended GE-2 to state the explicit opt-in/out file contract (SKILL.rules.toml OR SKILL.no-rules; neither = BLOCK), removing the "silent no-op" contradiction; added GE-27a (Could) splitting the drift-threshold configurability clause from GE-27; added GE-N12 (Must, automatic 100 MB rotation with async gzip); lifted OOS-6. Total now 45 requirements (33 Must / 8 Should / 2 Could). | Design review 001 critical findings DR-C2, DR-C4 (GE-2 prong), DR-I7, DR-I14. Three user-confirmed decisions: relax latency target rather than redesign for daemon; promote both rotation and drift-config; write the missing Domain 2 ADRs. |
| 2026-05-14 | Tech-spec-derived requirements promotion: added GE-32 (manifest-disappearance detection, Must), GE-N10 (config-path validation + first-seen warning, Must), GE-N11 (`status --exit-on-error` active surfacing, Must). All six open questions OQ-1..OQ-6 marked Resolved with their resolving spec ADR references. Total then 43 requirements (32 Must / 8 Should / 1 Could). | `/gvm-tech-spec` coverage audit surfaced three orphan ADRs (RT-008c, RT-009, RT-012) that addressed real failure modes raised by the practitioner during spec review ("I want no silent failures") but had no upstream requirement. Promoted now per shared rule 27 to give the build phase explicit acceptance criteria. |
| 2026-05-14 | Health-report fixes: tightened fit criteria on GE-17 / GE-27 / GE-N5; reworded GE-7 with "at minimum"; added GE-N8 (audit-log corruption detection, Must) and GE-N9 (concurrent-write atomicity, Must). | `/gvm-test-cases` Phase 1 health report H-1…H-6. Two were missing-coverage gaps under the no-fail / compounding lens; the rest were weak fit-criteria the test phase would have had to invent values for. |
| 2026-05-22 | Amended GE-18 (citation-extraction predicate config). Promoted three surfaced requirements from P4-C07 build handover: (a) `resolver_scripts_dir` is a required config field beyond §4.7's published schema (mirrors P35-C01 `roster-validation`'s cross-tree-import pattern); (b) `${captured}` substitution uses the resolved canonical name from the roster, not the raw captured alias (citations in prose use short forms, activation logs record canonical, `citation-aliases` bridges); (c) `within_next_n_calls` is honoured as an upper safety cap applied as a tail window for anchor-less predicates. Matching spec amendments in `rule-authoring.md` §4.7. | P4-C07 build surfaced three deviations between the published §4.7 schema and the working contract needed to make activation tracking function end-to-end. Per shared rule 27 the deviations are promoted as acceptance criteria on GE-18 rather than parked in handover surfaced-requirements. |
| 2026-05-15 | Added GE-N13 (concurrent-read concurrency — shared lock for `iter_records`, Must). | Surfaced by P3-C04b GVM-expert review pass 1 finding I2; clarified during user-directed late-cycle audit (mid-P3-C04b). Spec text in ADR-OB-002 + DR6-C11 had already implied read concurrency; v1 exclusive-lock-for-readers would produce a latency cliff under Phase 4 + P6 + P7 concurrent Stop-hook predicates. Promoted at user direction. |
| 2026-05-13 | Priority pass under no-fail / compounding-failure lens — 13 requirements promoted (9 Should→Must, 1 Could→Must, 2 Could→Should, 1 Could→Must with rewrite). GE-N7 reframed as audit-log integrity (Must) with rotation explicitly OOS-6. | Practitioner instruction: "Due to the no fail and compounding nature of anything going wrong with this please consider the shoulds and coulds in the requirements in case they would be better as musts." Anything that, if absent, allows silent skip / undetectable drift / cross-skill compounding was promoted. |
| 2026-05-13 | Finalised: 4 functional domains (31 requirements), 7 NFRs, 6 open questions | Phase 5 finalize: IM-4 / RA-3 / IM-6 gates clean; rule-bearing-file scope broadened beyond `shared-rules.md` per practitioner correction |
| 2026-05-13 | Initial scaffold + Expert Panel | Discovery output of `/gvm-requirements` against `gate-enforcement/impact-map.md` |

---

*Developed using the Grounded Vibe Methodology*
