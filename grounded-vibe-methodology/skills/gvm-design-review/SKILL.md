---
name: gvm-design-review
description: Use when reviewing whether a design (data model, UI/UX, API) correctly fulfils requirements. Triggered by /gvm-design-review command, requests to review a database schema against requirements, check if a UI covers all user journeys, or verify API contracts. Also triggered by /gvm-site-survey when it identifies design concerns. Dispatches parallel defect-class panels as subagents, grounded in the project's spec-declared specialists.
---

# Design Review

## Overview

🧠 **Judgement-only** — descriptive overview prose, not a checkable step.

Reviews whether a design correctly translates requirements into a workable solution — before code is written — by dispatching parallel defect-class subagents. Each subagent scans every spec for a specific *class* of design defect, not a broad domain area. Panels are partitioned so their scanning mandates are orthogonal — minimal overlap, maximum first-pass coverage.

Where `/gvm-doc-review` checks document quality and `/gvm-code-review` checks implementation quality, `/gvm-design-review` checks **design correctness**: does the design cover every requirement? Do interface contracts align across boundaries? Is the architecture structurally sound? Can a developer actually build from this design?

This skill does not review documents for writing quality or code for implementation quality. It reviews designs for requirements coverage and expert-informed best practice.

**Pipeline position:** `/gvm-requirements` → `/gvm-test-cases` → `/gvm-tech-spec` → **`/gvm-design-review`** → `/gvm-build`

The design review sits between spec and build. The specs define the design; the design review validates it against requirements before implementation begins. It can also be triggered by `/gvm-site-survey` when diagnosing an existing codebase.

**Shared rules:** At the start of this skill, load `~/.claude/skills/gvm-design-system/references/shared-rules.md` and follow all rules throughout execution. Load `~/.claude/skills/gvm-design-system/references/expert-scoring.md` when scoring experts.

## Methodological Basis

🧠 **Judgement-only** — citations grounding the panel structure, not a checkable step.

The panel structure is grounded in published inspection research, not convention:

- **Orthogonal defect partitioning** (Laitenberger, Atkinson, Schlich & El Emam, "An experimental comparison of reading techniques for defect detection in UML design documents", Fraunhofer IESE, *Journal of Systems and Software*, 2000): Perspective-Based Reading (PBR) assigns each reviewer a non-overlapping scanning mandate. PBR teams detected 41% more unique defects than checklist-based teams at 58% lower cost per defect.
- **Quality-attribute completeness** (ISO/IEC 25010:2011, *Systems and software Quality Requirements and Evaluation — product quality model*): the panel set is audited for coverage against ISO 25010:2011's eight product-quality characteristics, the de-facto taxonomy of what a design must be good at. (The 2011 edition's characteristic names are used throughout; the 2023 revision renamed Usability → Interaction Capability and Portability → Flexibility and added Safety — the panel vocabulary tracks the 2011 names.) Every applicable characteristic maps to a panel: **Functional Suitability** → Panel A (Requirements Coverage); **Compatibility / Interoperability** → Panel B (Interface Contracts); **Maintainability** → Panel C (Structural Soundness); **Security** → Panel E. **Performance Efficiency**, **Reliability**, **Usability**, and **Portability** are covered by the conditional quality-attribute panels (below). Panel D (Implementability) sits outside 25010 by design — it is a GVM constructability addition (can a developer build from this?), the design analog of the Naming panel in code review.
- **One analysis per quality attribute, scoped by the utility tree** (Bass, Clements & Kazman, *Software Architecture in Practice*; the ATAM — Architecture Tradeoff Analysis Method): ATAM evaluates an architecture one quality attribute at a time, because a security analysis (trust boundaries, threat modelling) is a genuinely different scan from a performance analysis (latency budgets, scaling) or a maintainability analysis (coupling, conceptual integrity). Quality attributes are therefore separate panels, not one bundled "quality-attribute" mandate. Which attribute-panels run is driven by the requirements' **quality-attribute scenarios** — ATAM's utility tree: an attribute with no scenario is not architecturally significant for this system and gets no panel. The one exception is **Security**, which is always-on — every design that handles data or users has security surface, so gating its scan on "is there a security scenario?" would create the blind spot the partition exists to prevent.
- **Satisfaction of Search mitigation** (Drew, Võ & Wolfe, "The Invisible Gorilla Strikes Again", 2013): After finding one defect in a region, the probability of detecting a second drops. The fix: scan the entire artefact once per defect class rather than once for all classes. Each panel makes focused passes for its class.
- **Liberal criterion on first pass** (Signal Detection Theory, Green & Swets, 1966): Set the detection threshold low on R1 (flag borderlines), filter false positives in synthesis. This maximises recall at acceptable precision cost. R2+ raises the bar to strict.
- **Capture-recapture estimation** (Wohlin, Petersson & Aurum, adapted for software inspection): After R1, count panel overlaps to estimate the total defect population and calculate whether R2 is needed rather than guessing.

## Hard Gates

🔒 **Mechanically enforced** — rules: design-review-panels-dispatched-in-parallel, design-review-report-written, design-review-calibration-updated, design-review-verdict-present.

These steps are non-negotiable. If you skip any of them, the review output is invalid.

1. **DISPATCH PANELS IN PARALLEL.** YOU MUST dispatch all panels as concurrent subagents via the Agent tool — all in a single message. If you review sequentially instead of in parallel, you are not executing this skill correctly. Parallel dispatch is the core value of this skill. **Before dispatch, apply Panel Scope Selection** (see the subsection under Defect-Class Panels): recommend the general-panel set from the spec set via AskUserQuestion, naming any excluded panel's defect class; record the confirmed scope (panels_run / panels_excluded / exclusion_source). Panels A, C, and E never skip. Full is the default when the specs give no basis to narrow. (The conditional quality-attribute panels remain utility-tree-gated as before.)

2. **LOAD EXPERT REFERENCES BEFORE DISPATCH.** Read `architecture-specialists.md` and the relevant `domain/*.md` files from `~/.claude/skills/gvm-design-system/references/domain/` BEFORE writing the dispatch prompts. Load domain files selectively — see `domain-specialists.md` index for activation signals. Each panel prompt MUST include expert excerpts loaded from these files — generic descriptions are not a substitute for loaded content.

3. **WRITE HTML OUTPUT.** The review MUST produce `design-review/design-review-{NNN}.html`. Review reports are HTML-only — no paired MD is produced (shared rule 13 exception for review reports). Findings are carried forward in `reviews/calibration.md`. The HTML file must exist before presenting findings or offering next steps. DO NOT end the review without the HTML file written.

4. **UPDATE CALIBRATION.** After presenting findings, YOU MUST create or update `reviews/calibration.md`. DO NOT end the review without it. Record the panel scope (`panels_run`, `panels_excluded`, `exclusion_source`) in the round's notes (REVIEW-SCOPE-4 guardrail 4); on a full-scope review record "full scope." Flag any cross-round statistic spanning a scope change as scope-adjusted.

5. **VERDICT.** Every review must include a verdict using the design-review language from `review-reference.md` (Build from this / Build with caveats / Do not build). The verdict appears in the report and in the text presented to the user. DO NOT end a review without a verdict. **When the review ran at narrowed scope** (fewer than the full general-panel set — see Panel Scope Selection), the verdict MUST be qualified with the narrowing (e.g. "Build with caveats — narrowed scope, Panel B not run"), and the report MUST list panels run / panels excluded (+ reason). A bare verdict on a narrowed review is a phantom gate (REVIEW-SCOPE-4).

6. **USER OWNS FINDING TRIAGE (shared rule 28 — Review Finding Triage Is User-Owned).** Every Critical or Important finding emitted by panels MUST be presented to the user before any disposition is recorded. This skill MAY recommend "fix / defer / dismiss" per finding but MUST NOT decide. The Finding Quality Gate is the panels' emit threshold under R2+ strict — not a post-synthesis filter for Claude to invoke after panels return. Forbidden patterns (canonical phrasing — match shared-rules.md § 28 verbatim):

   - Recording emitted findings as "filtered under strict criterion" without user input.
   - Recording emitted findings as "deferred to v{N}.{M}.{P} hardening" without user input.
   - Bundling the verdict with the user's first sight of the finding list. Verdict comes after triage, not before.
   - Presenting a summary count that hides which findings were deferred (zero-deferred summaries are permitted).

   See shared-rules.md § 28 for the full permitted list and rationale.

## Prerequisites

🔒 **Mechanically enforced** — rules: design-review-requires-requirements, design-review-requires-a-spec.

Before dispatching panels, verify:

1. **`requirements/requirements.md` must exist.** The design review validates designs against requirements. Without requirements, there is nothing to validate against. If missing, tell the user to run `/gvm-requirements` first.
2. **`specs/` directory must contain at least one spec file.** The designs to review come from the specs. If missing, tell the user to run `/gvm-tech-spec` first.
3. **If invoked from `/gvm-site-survey`**, specs may not exist. In that case, read design artefacts directly from the codebase: schema files for data models, component trees for UI structure, route definitions for API contracts.

## Input

🧠 **Judgement-only** — invocation-mode description, not a checkable step.

One of:
- **Auto-detect** (no arguments) — scan `specs/` for all design content, dispatch the general panels A–E plus any conditional quality-attribute panels the requirements call for
- **Specific focus** — "review the data model" or "review the API contracts" — all the panels still run (they scan by defect class), but the focus narrows which spec sections are emphasised
- **Site survey referral** — `/gvm-site-survey` passes specific concerns to investigate

If invoked without arguments after `/gvm-tech-spec` completes, auto-detect design content from the specs and dispatch all panels.

## Expert Sources

🧠 **Judgement-only** — reference table, not a step.

All expert definitions live in `~/.claude/skills/gvm-design-system/references/`:

| File | Tier | When Active |
|---|---|---|
| `architecture-specialists.md` | 1 | Always |
| `domain/*.md` files | 2a | Load selectively — see `domain-specialists.md` index for activation signals. Based on which design domains are present (data modelling, UX/interaction, integration, user documentation) |
| `stack-specialists.md` (index) → `stack/*.md` | 3 | Based on the technology stack in the specs — load index for constraints, then matching per-stack files |
| `writing-reference.md` | — | For user documentation assessment (loaded by UI/UX panel) |

The project's own `specs/` (e.g., `specs/cross-cutting.md`) declare which experts were activated for that specific project and contain project-specific design principles to review against.

**Note:** The main skill does not pre-load full reference files. Each subagent receives the relevant expert excerpts in its dispatch prompt. The main skill reads `specs/cross-cutting.md` to determine which experts were declared for this project.

## Defect-Class Panels

Panels are partitioned by defect class, not by design domain (Basili: orthogonal scanning mandates maximise first-pass detection). Each panel scans **every spec** for a specific *class* of design defect — the experts are still grounded, but the scanning mandate is orthogonal. Every panel sees every spec; partitioning is by defect class, not by domain.

### Panel A: Requirements Coverage

🧠 **Judgement-only** — panel scanning mandate — evaluated by the LLM panel.

**What to scan:** Every requirement in `requirements/requirements.md`. Does the design address it? Are there requirements with no corresponding design element? Are there design elements with no tracing requirement?

**Experts assigned:** Wiegers (requirements traceability — every requirement must trace to a design element and back), Cohn (INVEST — is every chunk independently implementable from this design?).

**Scanning method:**

**Pass 1 — Systematic scan:** Walk through every MUST and SHOULD requirement. For each, locate the spec section(s) that address it. Record: Covered / Partial / Missing. For partial coverage, state what is missing.

**Pass 2 — Cross-reference scan:** Walk through every design element in the specs. For each, locate the requirement it traces to. Flag orphan design elements — spec content with no tracing requirement (scope creep or undocumented requirement). Check that every requirement chunk is INVEST-compliant: Independent, Negotiable, Valuable, Estimable, Small, Testable.

**Boundary with Panel C Pass 3 (Wiegers — traceability is to design, not to code):** a requirement that traces to a contract (field table, ADR, numbered sequence) + a named code module IS covered. Do NOT flag a requirement as Missing or Partial merely because the spec lacks executable detail (dataclass body, regex literal, algorithm pseudocode) — that detail belongs in code (see `/gvm-tech-spec` Hard Gate 7) and surfaces during code review, not design review. "Covered" = the spec contains the decision and the contract; "Missing" = the requirement has no design element pointing at it at all.

### Panel B: Interface Contracts

🧠 **Judgement-only** — panel scanning mandate — evaluated by the LLM panel.

**What to scan:** Every boundary where two components exchange data — API shapes between producer and consumer, data model fields vs the UI that displays them, error response shapes, schema constraints vs business rules.

**Experts assigned:** Keeling (interface contracts — decisions at boundaries must be captured and consistent), Newman (service boundaries — where to draw the lines and what crosses them), Kleppmann (data-intensive contracts — schema evolution, encoding, compatibility — where applicable).

**Scanning method:**

**Pass 1 — Systematic scan:** For each API endpoint, data transfer shape, or integration point in the specs, verify: do field names, types, nesting, and required/optional markers match between producer and consumer? Do error response shapes follow a consistent contract? Do schema constraints (NOT NULL, unique, foreign key) match the business rules in the requirements?

**Pass 2 — Cross-reference scan:** Trace data flows across spec boundaries. Does the backend response shape match what the frontend consumes? Does the database schema support every field the API promises? Are there fields the UI displays that no API provides? Flag every mismatch — these are the bugs that survive to runtime.

**Boundary with Panel C Pass 3 (Keeling — contract clarity is shape + types + optionality, not language-level definition):** a contract is satisfied by a markdown field table (`Field | Type | Required | Description`) optionally paired with a shape-illustrating JSON example ≤15 lines with placeholder values (per `/gvm-tech-spec` Hard Gate 7 and Phase 3 domain-spec structure §5 — API Boundary Contracts / Key Rule 16). Do NOT flag a contract as a Panel B gap because it lacks `@dataclass` / Pydantic / Zod / TypeScript-interface / Go-struct syntax, default-value initialisers, or longer / populated JSON fixtures — those belong in code (Panel C Pass 3 will flag them as over-specification if present). A field table IS the contract; an executable schema definition is not.

### Panel C: Structural Soundness

🧠 **Judgement-only** — panel scanning mandate — evaluated by the LLM panel.

**What to scan:** The architecture's internal consistency — dependency direction, state management, transaction/consistency boundaries, modularity, and conceptual integrity. *(The quality attributes themselves — security, performance, reliability, usability, portability — are scanned by Panel E and the conditional quality-attribute panels. This panel maps to ISO 25010 **Maintainability**: is the structure sound and coherent?)*

**Experts assigned:** Fowler (patterns — are the structural patterns applied correctly and consistently?), Brooks (conceptual integrity — does the design feel like one mind designed it?), Fairbanks (risk-driven — are the architecturally significant, risky parts designed with sufficient thoroughness, or hand-waved?). *(Bass, Clements & Kazman ground the quality-attribute panels, E and the conditional set, not this one.)*

**Scanning method:**

**Pass 1 — Systematic scan:** For each component, module, or service in the specs, check: are dependencies acyclic? Is state managed in one place or scattered? Are transaction boundaries explicit? Does each component have a single responsibility? Is the structure modular, with each concern owned in one place rather than scattered?

**Pass 2 — Cross-reference scan:** Trace across specs for structural consistency. Do the same patterns appear everywhere, or does each spec invent its own approach? Are there circular dependencies between specs? Does the design hold together as one coherent structure, or does each spec invent its own approach? Flag any risky area (concurrency, distributed state, complex workflows) that lacks detailed design.

**Pass 3 — Over-specification scan (decision/implementation boundary, `HG7-READ`).** Pass 3 is the consumer side of the Hard Gate 7 producer/consumer pair (per shared rule 29). The six forbidden categories (`HG7-CAT-1` … `HG7-CAT-6`), detector heuristics, and exemption mechanisms are defined ONCE in `~/.claude/skills/gvm-design-system/references/hard-gate-7-rules.md`. Load that file at the start of the design-review session; do not restate the rules here.

**Producer-side exemption awareness (`HG7-READ-EXEMPT`).** Pass 3 honours both exemption mechanisms from the canonical source:
- `HG7-EX-KEEP` markers (block-level or inline-hit-id form): properly-rationaled Keep markers demote a hit to `[BORDERLINE]` and surface the rationale to the reviewer for challenge. Empty rationale fires normally.
- `HG7-EX-LEGACY` Changelog row: when the spec's Changelog acknowledges legacy status, blocks present at the acknowledged baseline are demoted; blocks added or modified since fire normally per the `HG7-MIGRATION` diff rule.

**Severity rules per round** (specific to Pass 3, not in the canonical source — these are read-side calibration choices):
- **R1 (liberal):** every hit is `[BORDERLINE]` — passed through the borderline filter in synthesis.
- **R2+ (strict):** a hit fires as **Important** only when **observable drift** is present:
  - *Post-build phases (code module exists):* embedded constant value differs from the code value; dataclass/Pydantic/Zod field is absent in the named module; regex doesn't match its prose description.
  - *Pre-build phases (no code module yet):* intra-spec contradiction only — a constant referenced with two different values across specs, or prose contract directly contradicting the embedded block in the same spec.

  Pure presence without drift stays `[BORDERLINE]` in R2+ regardless of phase — Hard Gate 7 already refused on write; read-side promotion requires consumer-FAIL evidence per the Criteria-by-Round strict rule.

For each finding, recommend the contract-level replacement: "Replace the embedded definition with a one-line reference to `<module>` and describe the contract (inputs, outputs, error modes)." Rationale (7-expert consensus — Fairbanks, Brooks, McConnell, Fowler, Hunt & Thomas, Bass & Kazman, Keeling): code in markdown cannot be compile-checked. Every spec-defect class observed across 5 dual-review rounds of the gate-enforcement project (regex escape bugs, attribute-not-on-dataclass, constant drift across specs) was an instance of executable content trapped in prose. The lighter intervention is moving content out, not building a markdown linter.

### Panel D: Implementability

🧠 **Judgement-only** — panel scanning mandate — evaluated by the LLM panel.

**What to scan:** Whether a developer can actually build from this design without guessing. Clarity of abstractions, specificity of specifications, alignment with the tech stack's capabilities.

**Experts assigned:** McConnell (construction clarity — is the design specified to the level where a developer can code without ambiguity?), Hunt & Thomas (tracer bullets — does the design support thin vertical slices that can be built and validated incrementally?), stack specialists (does the design match what the chosen tech stack can actually do?).

**Scanning method:**

**Pass 1 — Systematic scan:** For each design element in the specs, ask: given the named code modules + the contract (field table, ADR, numbered sequence) + the inputs / outputs / error modes, could a developer implement this without inventing decisions? Are data types specified or left vague? Are edge cases defined or deferred? Are there abstractions that sound clear but have no concrete specification? Flag any spec section where a builder would be forced to guess a *decision* (which library? what error mode? what algorithm class?). Do NOT flag a spec because it lacks an *implementation* (executable code, regex literal, full signature) — that is Panel C Pass 3 territory and code lives in code.

**Pass 2 — Cross-reference scan:** Trace the design against the tech stack declared in the specs. Does the design assume capabilities the stack does not have? Does it fight the stack's conventions? Can the design be built in thin vertical slices (tracer bullets), or does it require building everything before anything works? Flag any design that requires a big-bang integration.

**Boundary with Panel C Pass 3:** "could a developer implement this without asking clarifying questions?" means the **contract, sequence, and decision** must be unambiguous — not that the spec must contain executable code. A contract-level spec is sufficient when: (a) the algorithm is described in numbered prose steps, (b) the inputs/outputs/raises are stated, (c) the named code module that owns the implementation is referenced. If those three are present, do NOT flag the spec as ambiguous merely because it lacks Python bodies, regex literals, or magic-number constants. Ambiguity = "the contract itself is missing or contradictory"; ambiguity ≠ "the implementation is not pre-written in markdown".

**Pass 3 — MVP-1 compliance scan:** Check whether the design supports MVP-1 (Minimum Viable Product first ordering). Does the design admit a thin end-to-end vertical slice that delivers user-visible value as the first chunk? Or does it force a horizontal build order — all data layer first, then all service layer, then all UI — that defers user-visible behaviour to the final phase? Flag designs that structurally prevent MVP-1, since `/gvm-tech-spec` Phase 5 will refuse to sequence chunks against them and `/gvm-build` Hard Gate 9 will refuse to start. Exemption is permitted for the four named project shapes (`library`, `refactor`, `performance-driven`, `fully-specified`) — confirm the design declares one if MVP-1 cannot be satisfied. Horizontal architectural consistency across slices is required and is NOT a violation; the rule is about the build *sequence*, not the design *shape*.

### Panel E: Security

🧠 **Judgement-only** — panel scanning mandate — evaluated by the LLM panel.

**What to scan:** Every trust boundary, authentication and authorisation decision, data-exposure surface, and input-handling point in the design. Are trust boundaries explicit? Is authentication and authorisation designed rather than assumed? Is sensitive data classified, and its handling — encryption at rest and in transit, retention, access control — specified? For each boundary, are the STRIDE threat categories considered: spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege?

**ISO 25010 characteristic:** Security (confidentiality, integrity, authenticity, accountability, non-repudiation).

**Experts assigned:** the security specialists from `~/.claude/skills/gvm-design-system/references/domain/security.md` (threat modelling, OWASP secure-design principles, least privilege, defence in depth). Load that file before dispatch.

**Scanning method:** threat-modelling analysis, not structural analysis. A security flaw lives at a trust boundary or on a data-exposure path, which Panel C's structural-soundness scan does not specifically trace. Panel E enumerates every trust boundary and data-exposure surface and, for each, asks what an adversary could do and whether the design stops them.

**Always-on.** Panel E runs every round alongside A–D. Every design that handles data or users has security surface; gating the scan on a pre-check for "does this have security risk?" would create exactly the blind spot the orthogonal-panel structure exists to prevent. A design with little security surface simply produces few findings.

### Conditional Quality-Attribute Panels (ATAM utility-tree driven)

🧠 **Judgement-only** — panel-dispatch rationale — evaluated by the LLM, not trace-checkable.

When the requirements carry quality-attribute scenarios for an attribute, a dedicated panel for that attribute is dispatched in parallel with A–E. Which panels run is decided by the requirements' utility tree (ATAM), not by guesswork — an attribute the system has no scenario for is not architecturally significant and gets no panel.

**Why these are conditional but Security (Panel E) is not.** Security and code-review's concurrency panel are *always-on* because their hazard is imposed by the environment independent of intent: an adversary creates the security scenario whether or not a requirement names it (every input is an attack surface), so absence of a scenario does *not* mean absence of risk. The four attributes below are *purpose-driven* — they matter only to the degree the system's purpose demands them, and a system with no scenario for them genuinely has no architecturally significant concern there. The dividing line is **imposed hazard → always-on; purpose-driven attribute → conditional.** Two backstops cover the false-negative case (a scenario that *should* have existed but the requirements omitted): upstream, `/gvm-doc-review` audits requirements against ISO 29148's *complete* and *ranked* criteria; in this skill, Panel C's risk-driven lens (Fairbanks) flags a design whose hot path or critical failure mode is hand-waved with no scenario behind it — itself a finding that a scenario was missed.

Each panel below lists the concrete trigger that dispatches it. The trigger may be satisfied by an explicit requirements scenario *or* by a design feature that creates the concern even where no scenario was written (the Fairbanks backstop above).

- **Performance Efficiency** — latency and throughput budgets, resource use, caching and scaling strategy, the cost of the hot paths (Bass, Clements & Kazman — performance tactics). ISO 25010 Performance Efficiency.
  *Trigger:* requirements state a latency budget, throughput target, resource/cost ceiling, or scaling requirement (concurrent-user count, data-volume growth) — or the design introduces a hot path, high-volume data flow, or caching layer. *Skipped:* low-traffic or internal tools with no quantified performance need.
- **Reliability** — fault tolerance, recovery and retry design, availability targets, graceful degradation, the behaviour of every failure path (Bass, Clements & Kazman — availability tactics). ISO 25010 Reliability.
  *Trigger:* requirements state an availability/uptime SLA, a fault-tolerance or recovery requirement, or a data-durability guarantee — or the design carries a failure mode with business impact (payments, persistence, distributed coordination). *Skipped:* throwaway or stateless tools with no availability target.
- **Usability** — interaction design, error prevention and recovery, accessibility, and whether the design makes the common task easy (where the system has a user interface). ISO 25010 Usability.
  *Trigger:* the system has a human-facing surface — a UI, an end-user CLI, or a developer-facing API shipped as a product. *Skipped:* headless services or internal pipelines with no human interaction surface.
- **Portability** — adaptability across environments, installability, replaceability, and the coupling to platform-, runtime-, or vendor-specific surfaces that a target-environment change would force a rework of (Bass, Clements & Kazman — portability/modifiability tactics). ISO 25010 Portability.
  *Trigger:* requirements call for multiple target environments (OS, browser, cloud), vendor-independence, or an explicit migration or installability requirement. *Skipped:* single-target deployments.

Each conditional panel uses the same two-pass method (systematic scan of the design against the attribute's scenarios, then a cross-reference scan for consistency) and the same severity-by-round criteria as A–E.

### Panel Scope Selection (spec-grounded, opt-out)

The conditional quality-attribute panels above are already scoped by the ATAM utility tree (an attribute with no scenario gets no panel) — that mechanism is unchanged. Panel Scope Selection governs the *general* panels A–E: a design review MAY narrow them, under the shared mechanism and four guardrails in `review-reference.md` § **Panel Scope Selection (REVIEW-SCOPE-1..5)** — recommend from the spec set, user confirms, qualified verdict, auditable calibration; never free-choice, never silent.

**Non-skippable floor:**
- **Panel A (Requirements Coverage) never skips** — "does the design fulfil the requirements?" is the design review's reason to exist (the analog of code-review's Logic floor).
- **Panel C (Structural Soundness) never skips** — a design whose internal consistency (dependency direction, state/consistency boundaries, conceptual integrity) is unreviewed is not a design review.
- **Panel E (Security)** is the imposed-hazard always-on panel (REVIEW-SCOPE-3): never keyword-gated, excluded only by explicit override with a stated justification after a security-surface warning.

**Spec signals → recommendation** (recommend a panel *optional* only when the spec set shows no surface — REVIEW-SCOPE-2):

| Signal absent in the specs | Panel recommended optional |
|---|---|
| No cross-service / frontend-backend / external-API boundary in any spec (a self-contained single-process design) | B Interface Contracts |
| A pure data-model or config design with no novel construction surface (no new build/tooling/runtime path a developer must stand up) | D Implementability |

Panels A, C, and E are never listed optional. When naming an excluded panel to the user (guardrail 1), give the defect class it owns ("excluding B = cross-boundary interface-contract defects; excluding D = constructability defects").

### Expert Assignment Rules

1. Each expert is assigned to exactly one panel based on the primary defect class their framework addresses.
2. The panel assignment determines what the expert scans for — an expert assigned to Panel B (Contracts) applies their framework to interface contract verification, not to general quality.
3. If the project declares domain or stack specialists not covered by panels A–E or the conditional quality-attribute panels, create a supplementary panel with a clear defect-class mandate (not "review for [domain] quality" — specify what class of defect to scan for).

## Criteria by Round

Detection threshold varies by round (Green & Swets, Signal Detection Theory: liberal criterion maximises recall on early passes):

**Round 1 (no calibration):** Liberal threshold. Flag anything that *might* be an issue, including borderline cases. Tag borderline findings as `[BORDERLINE]`. False positives are filtered during synthesis — the cost of a false positive is low (one extra finding to review), the cost of a false negative is high (missed defect propagates downstream). The goal is maximum recall.

**Round 2+ (calibration exists):** Strict threshold. Only findings where a consumer would FAIL or an executor would take WRONG ACTION. Apply the Finding Quality Gate from `review-reference.md`. The first pass caught the bulk; now the signal-to-noise ratio matters more than coverage.

## Process

🔒 **Mechanically enforced** — rules: design-review-process-panels-dispatched-in-parallel.

```
0. BOOTSTRAP — per shared rule 14, verify ~/.claude/gvm/ exists before writing output.

1. RESOLVE SCOPE
   ├── Read specs/*.md to identify all design content
   ├── If invoked with a specific focus (e.g., "review the data model"),
   │   note the focus but still dispatch the general panels A–E (plus applicable quality-attribute panels) — they scan by defect class, not domain
   ├── If invoked from /gvm-site-survey, read the survey report for specific concerns
   └── If no design content found in specs, tell the user

2. SELECT DEPTH (via AskUserQuestion)
   ├── "Quick scan" — expert panels still run but focus on requirements coverage
   └── "Full review" — coverage plus deep best-practice audit, scores, cross-panel themes

3. ASSIGN EXPERTS TO PANELS
   ├── Read the project's specs/cross-cutting.md to see which experts are declared
   ├── Read relevant domain specs for their declared specialists
   ├── Load expert reference files (architecture-specialists, relevant domain/, relevant stack/)
   ├── Assign each loaded expert to exactly one panel (A/B/C/D/E) based on their primary defect class
   ├── If any domain has no expert coverage → expert discovery per shared rule 2
   ├── If the project declares specialists not covered by A–E → create a supplementary panel with specific defect-class mandate
   └── Present panel assignments to user for confirmation

4. LOAD CONTEXT
   ├── Bootstrap GVM home directory per shared rule 14
   ├── Read requirements/requirements.md
   ├── Read test-cases/test-cases.md if it exists
   ├── Read ALL spec files — every panel sees every spec (partitioning is by defect class, not by domain)
   ├── Read ~/.claude/skills/gvm-design-system/references/review-reference.md (assessment methodology)
   ├── Read ~/.claude/skills/gvm-design-system/references/writing-reference.md (report writing quality — per shared rule 5)
   ├── Read reviews/calibration.md if it exists (project-level calibration)
   │   ├── Determine round number from COMPLETED score history rows (rows with a non-empty verdict field). Rows missing a verdict are partial (session crashed before UPDATE CALIBRATION) — do not count. Per `CAL-PROC-1` legacy-schema handling: if the file has no Verdict column at all, treat existing rows as completed with verdict=unknown.
   │   ├── If 2+ completed prior rows → dual review applies (shared rule 16). A partial row does not satisfy the trigger.
   │   └── Set criteria: R1 = liberal, R2+ = strict (see Criteria by Round)
   ├── Read reviews/build-checks.md if it exists. Active checks are used to update 'Last triggered' during the calibration update step.
   ├── Load relevant expert sections from gvm-design-system/references/
   ├── Load industry domain file if applicable
   └── Log all loaded experts to activation CSV (per shared rule 1)

5. DISPATCH PARALLEL PANELS
   ├── Use the Agent tool to dispatch the general panels A, B, C, D, E plus any conditional quality-attribute panels (Performance / Reliability / Usability / Portability) the requirements' utility tree calls for — ALL IN PARALLEL
   ├── Each agent prompt includes:
   │   ├── Defect class mandate: "You scan for [class]. Do NOT scan for [other classes]."
   │   ├── Expert identities assigned to this panel (names + works — excerpted from canonical reference)
   │   ├── ALL spec files (every panel sees every spec — partitioning is by defect class, not by domain)
   │   ├── Requirements (full)
   │   ├── Test cases (if available)
   │   ├── Criteria: "Liberal — flag borderlines as [BORDERLINE]" (R1) or "Strict — consumer FAIL only" (R2+)
   │   ├── Scanning instruction: "Make two passes through every spec:
   │   │     Pass 1: Systematic scan — read each spec section by section for your defect class
   │   │     Pass 2: Cross-reference scan — trace across specs and against requirements for your defect class"
   │   ├── Depth mode (quick scan or full review)
   │   └── Project calibration data (if available)
   ├── Use the **MEDIUM-demand** tier for panel agents (rule 22)
   └── DUAL REVIEW (round 3+ per shared rule 16):
       ├── Dispatch a second set of panels IN PARALLEL with the calibrated panels
       ├── Blind panels receive the same specs, requirements, experts, and defect-class mandates
       ├── Blind panels do NOT receive calibration data, anchors, or resolved findings
       ├── **READ-VERIFICATION MANDATE** (every blind and calibrated panel prompt MUST include):
       │   • "You MUST read every input file listed below using the Read tool before writing any finding.
       │     Your report opens with a `## Files Read` section listing each file with its byte count as
       │     returned by Read. If you skip this section or cite a file you didn't read, the synthesis
       │     step will discard your findings as unverifiable."
       │   • "Every finding MUST cite a specific `file.md:line` and quote the offending text verbatim.
       │     Findings without line-anchored citations are treated as noise."
       │   └── Rationale: a panel that did not read its inputs can hallucinate plausible-sounding
       │       findings against spec text that was fixed in an earlier round. Requiring verbatim
       │       quotes and a read manifest makes hallucination detection mechanical rather than manual.
       └── Both sets complete before synthesis

6. SYNTHESISE RESULTS
   ├── Collect findings from all panels
   ├── Deduplicate (same issue found by multiple panels — keep most specific fix)
   ├── Filter [BORDERLINE] findings (R1 only):
   │   ├── Apply the consumer impact test to each borderline finding
   │   ├── Keep findings that pass; discard findings that fail
   │   ├── Record the filter ratio (borderlines kept / borderlines total) for calibration
   │   └── A borderline that multiple panels independently flagged is promoted to confirmed
   ├── Cross-reference themes (issues that span multiple panels)
   ├── Elevate severity if 2+ panels independently flagged the same issue
   ├── CAPTURE-RECAPTURE ESTIMATION (R1 only):
   │   ├── Count overlapping findings between panel pairs
   │   ├── For panels i and j with n_i and n_j findings and m_ij shared:
   │   │   estimated total = (n_i × n_j) / m_ij (Lincoln-Petersen)
   │   ├── Average across panel pairs for robustness
   │   ├── Compare: unique findings found vs estimated total
   │   ├── Report: "Estimated N total defects; found M unique (coverage: M/N)"
   │   ├── If coverage < 80%: recommend R2
   │   └── If coverage >= 80%: R2 is optional (note in report)
   │   (Wohlin, Petersson & Aurum: capture-recapture adapted for software inspection)
   ├── DUAL REVIEW RECONCILIATION (round 3+ per shared rule 16):
   │   ├── **HALLUCINATION CHECK (first step)**: for each panel, verify:
   │   │   • The panel's report contains a `## Files Read` section listing inputs with byte counts
   │   │   • A sample (at least 3 findings) is spot-checked by grepping the quoted spec text against
   │   │     the actual spec file. If the quote is not present verbatim (allowing for minor whitespace),
   │   │     the panel is flagged as unreliable and ALL its findings are held pending manual review.
   │   │   • If `tool_uses` count is observable (from the task notification): flag any panel with
   │   │     tool_uses ≤ 2 as suspect — it almost certainly did not read all input files.
   │   ├── Classify each blind panel finding as: new, confirmed, regression, rediscovered, or noise
   │   ├── Merge new findings and regressions into the consolidated report
   │   └── Tag merged findings with their blind-review origin
   └── Prioritise: Critical > Important > Minor > Suggestion

7. WRITE REPORT
   ├── Output HTML only to design-review/design-review-{NNN}.html (no paired MD — shared rule 13 exception for review reports)
   ├── Scan for existing files and increment (never overwrite)
   ├── Load tufte-html-reference.md AND tufte-review-components.md before first HTML write
   ├── **HTML generation:** Dispatch the HTML report generation as a **LOW-demand** subagent (rule 22). Per shared rule 22.
   ├── Log cited experts to activation CSV (per shared rule 1)
   └── Report contains all sections from the Output structure below

8. PRESENT CONSOLIDATED REVIEW
   ├── Summary table: panels run, findings per severity, capture-recapture estimate (R1)
   ├── Requirements coverage matrix: requirement ID → design coverage (Covered / Partial / Missing)
   ├── Cross-cutting themes
   ├── Critical findings (must fix) with spec location and fix
   ├── Important findings (should fix)
   ├── Minor + suggestions (grouped)
   ├── Borderline filter results (R1): how many kept, how many discarded, filter ratio
   ├── Per-panel detail
   └── Score per defect class (0-10) with rubric anchors (full review only)

9. OFFER NEXT STEPS (via AskUserQuestion)
   ├── "Fix design gaps in specs before building"
   ├── "Proceed to build — gaps are acceptable"
   ├── "Run /gvm-doc-review on the updated specs"
   └── "Re-run site survey to check if fixes resolved the concerns"

   Regardless of which option the user selects, run step 10 (UPDATE CALIBRATION)
   before executing their choice. Calibration update is mandatory after every review.

10. UPDATE CALIBRATION — Run `CAL-PROCEDURE` from
   `~/.claude/skills/gvm-design-system/references/pipeline-contracts.md`
   with `type=design` (shared rule 29 — calibration contract is single-sourced).
   Steps `CAL-PROC-1` through `CAL-PROC-9` apply; `CAL-PROC-3` (R1 metrics)
   only on round 1, `CAL-PROC-8` (dual-review metadata) only on round 3+.
```

## Integration with Site Survey

When `/gvm-site-survey` identifies design concerns in an existing codebase, it can recommend `/gvm-design-review` with specific focus areas. When invoked with a site survey referral, the design review:

1. Reads the site survey report for the specific concerns
2. Dispatches the general defect-class panels A–E plus any conditional quality-attribute panels (defect classes apply regardless of the concern's domain)
3. For existing codebases without formal specs, reads code artefacts directly: schema files for data models, component trees for UI structure, route definitions for API contracts
4. Reports back with explicit reference to the survey findings: "The site survey flagged X. This review confirms/contradicts the concern."

## Output

🧠 **Judgement-only** — report structure and content instructions, not trace-checkable steps.

Produces an HTML-only report (no paired MD):

```
design-review/design-review-001.html
design-review/design-review-002.html
...
```

Scan for existing files and increment. Use the Read tool to load both `~/.claude/skills/gvm-design-system/references/tufte-html-reference.md` (core) and `~/.claude/skills/gvm-design-system/references/tufte-review-components.md` (verdict + score card + issues) before the first HTML write.

**Report structure:**

0. **Verdict** — Build from this / Build with caveats / Do not build (per review-reference.md). Positioned before the Executive Summary.
1. **Executive Summary** — panels run, overall coverage, critical gaps, capture-recapture estimate (R1)
2. **Requirements Coverage Matrix** — every requirement ID mapped to design coverage status (from Panel A)
3. **Panel A Findings: Requirements Coverage** — requirement-by-requirement traceability, orphan design elements, INVEST compliance
4. **Panel B Findings: Interface Contracts** — contract mismatches, schema-business rule alignment, error contract consistency
5. **Panel C Findings: Structural Soundness** — dependency cycles, state management, modularity, conceptual integrity
6. **Panel D Findings: Implementability** — ambiguous specs, tech stack mismatches, vertical slice feasibility
7. **Panel E Findings: Security** — trust boundaries, authentication/authorisation, data exposure, STRIDE coverage
8. **Conditional Quality-Attribute Findings** — performance, reliability, usability, and/or portability, whichever the requirements' utility tree dispatched
9. **Cross-Panel Themes** — issues that span multiple panels (elevate severity for multi-panel findings)
10. **Borderline Filter Results** (R1 only) — how many kept, how many discarded, filter ratio
11. **Scores** — per defect class, 0-10 with rubric anchors and concrete deductions (full review only)
12. **What Prevents a Higher Score** — per `review-reference.md`, state each sub-10 dimension gap. Placement: after scores, before expert panel.

## Severity Definitions

| Severity | Meaning |
|---|---|
| **Critical** | Requirement has no design representation at all — cannot be built from this design |
| **Important** | Design partially covers requirement but with gaps — buildable but incomplete |
| **Minor** | Design covers requirement but violates expert best practice — functional but suboptimal |
| **Suggestion** | Alternative approach that would improve the design — not a gap |
| **[BORDERLINE]** | R1 only. Might be an issue — flagged for synthesis filtering. Converted to a severity or discarded during step 6. |

## Key Rules

🧠 **Judgement-only** — methodology principles, not trace-checkable steps.

1. **Parallel dispatch is the point** — panels run as concurrent subagents, all dispatched in a single message.
2. **Panels are orthogonal by defect class, not by domain** — each panel scans for a specific class of defect across ALL specs. No two panels scan for the same class (Basili: orthogonal mandates maximise unique findings).
3. **Every panel sees every spec** — partitioning is by defect class, not by domain. A spec with both a requirements gap and a contract mismatch is found by Panel A and Panel B respectively.
4. **Named experts activate deeper knowledge** — experts are assigned to the panel whose defect class matches their primary framework. The expert is still grounded; the mandate is orthogonal.
5. **Two passes per panel** — systematic scan (spec by spec) then cross-reference scan (trace across specs and against requirements). This mitigates the satisfaction-of-search effect (Drew & Wolfe: scanning for one class at a time prevents premature termination).
6. **Liberal R1, strict R2+** — R1 uses a low detection threshold to maximise recall (Green & Swets: liberal criterion). R2+ applies the Finding Quality Gate (consumer FAIL only).
7. **Capture-recapture after R1** — estimate remaining defect population from panel overlaps (Wohlin: Lincoln-Petersen estimator). This converts "should we do R2?" from a guess into a calculation.
8. **Requirements are the standard** — the design is reviewed against requirements, not against abstract best practice. A design that violates an expert principle but correctly implements the requirements is noted as a suggestion, not a critical finding.
9. **Coverage matrix is mandatory** — every design review must produce a requirement-by-requirement coverage check. The user should see at a glance which requirements have design coverage and which don't.
10. **Existing codebases work without specs** — when invoked after a site survey, the review reads code artefacts directly (schema files, component trees, route definitions) instead of spec documents.
11. **Experts who find should fix** — per shared rule 3. Design gaps identified by a panel should be resolved using the same experts' principles.
12. **Expert discovery for uncovered domains** — per shared rule 2.
13. **HTML-only output** — per shared rule 13 exception for review reports. No paired MD is produced — findings are carried forward in `reviews/calibration.md`.
14. **Synthesise, don't just aggregate** — identify cross-panel themes, elevate severity for multi-panel findings.
15. **Depth is the user's choice** (Fairbanks: risk-proportional ceremony). On invocation, offer depth via AskUserQuestion:
    - **Quick scan** — expert panels still run but focus on requirements coverage: does every requirement have design representation? Experts assess the coverage through their lens but do not audit best practice in depth. Produces a coverage matrix with expert-informed gap identification. Good for a sanity check before build.
    - **Full review** — coverage matrix plus deep expert best-practice audit across all defect classes. Parallel panel dispatch with full checklists. Scores, findings, cross-panel themes. Good for pre-build quality gate or post-site-survey deep dive.
    Both modes use experts — the difference is depth, not whether experts participate.
