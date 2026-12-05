# Design Proposal — Diff-Grounded Configurable Review-Panel Scope

**Status:** IMPLEMENTED across all three review skills 2026-07-11 (approved by user). The shared mechanism + four guardrails are single-sourced in `review-reference.md` § **Panel Scope Selection (REVIEW-SCOPE-1..5)** (loaded by all review skills; shared rule 29). Each skill cites those IDs and declares only its own floor + signals:
- **`/gvm-code-review`** — floor: Panel C (Logic); Panel E (Concurrency) imposed-hazard always-on. Diff signals for A/B/D + round-3+ blind duplicates.
- **`/gvm-doc-review`** — floor: Panel D (Scoring, produces the verdict) + Panel B (Traceability for pipeline / Factual Accuracy for standalone). Wider skippable set (A/C/E) — lower stakes. Document signals.
- **`/gvm-design-review`** — floor: Panel A (Requirements Coverage) + Panel C (Structural Soundness); Panel E (Security) imposed-hazard always-on. Spec signals for B/D. Composes with the existing utility-tree conditionality on the quality-attribute panels.

All three thread the scope recommendation into their dispatch Hard Gate, qualify the verdict Hard Gate when scope < full, and record scope fields in their calibration Hard Gate. code-review's original inline block was refactored to cite the shared source (removing the duplication). Model guard clean; code-review keyword test 31/31; no regressions.
**Date:** 2026-07-11
**Relates to:** `/gvm-code-review` (panels A–F + round-3+ blind dual review); `reviews/calibration.md`; shared rules 28 (user-owned triage), no-silent-skips.
**Scope note:** Independent of the model-tier proposal (`model-tier-selection.md`). Panel scope is a *coverage* choice (removing a detection method entirely = 100% miss for that defect class); model tier is a *strength* choice. Governed separately; must not be conflated.

## Problem

`/gvm-code-review` runs a fixed panel set (A References, B Contracts, C Logic, D Naming, E Concurrency, + conditional F Stub), escalating to ~10–11 concurrent subagents at round 3+ via calibrated + blind dual review. That is expensive, and a user often knows an area isn't worth reviewing (e.g. a pure-CLI change with no concurrency). The request is to let a review run fewer panels — **without** turning a narrowed review into a phantom gate (a report that reads like a full review but silently skipped a defect class).

## Expert basis

Panel deliberation, 2026-07-11 (Basili/Porter-Votta, Fagan, Gilb, Bach; Brooks, Weinberg, Parnas, Boehm; + GVM's own anti-skip rules):

- **Porter & Votta ("4 reviewers no better than 2")** argues against *redundancy within one method*, NOT against the five orthogonal methods. The five panels are an ODC-audited partition — dropping one opens a hole nothing else scans (Basili PBR). So narrowing is safe on *redundancy* (blind duplicates), risky on *orthogonal methods*.
- **Bach (risk-based):** the legitimate selector is a property of the *diff*, assessed by something competent — not a blanket "skip to save money." A keyword grep is not a competent assessor of concurrency surface (shared state hides with no visible primitive), which is exactly why the current SKILL.md keeps Panel E always-on.
- **Weinberg (human factors):** the incentive to under-scope is asymmetric — cost-now is visible, missed-defect-later isn't. That argues against frictionless free-choice skipping.
- **Boehm:** panel-skip is only a good trade when cost-of-being-wrong for that class is genuinely low *for this diff*. Skipping E on a diff touching a connection pool is textbook false economy.

## Proposed design

### 1. Non-skippable floor

- **Panel C (Logic & Completeness) can never be excluded**, at any round, by any user — it is the panel closest to the meaning of "review."
- **Panel E (Concurrency & Timing) is never auto-gated on keywords** (existing SKILL.md rationale). It may be user-excluded only via an explicit override *after* a concurrency-surface warning, with a named justification.

### 2. Skill-recommends-from-diff → user confirms/overrides (NOT free choice, NOT silent)

At the existing "present panel assignments for confirmation" step, the skill computes diff signals and proposes scope:

| Signal (mechanical, from the diff) | Recommendation |
|---|---|
| No new imports / paths / dependency-manifest lines | Panel A optional |
| No new/changed public signatures or call sites | Panel B optional |
| Pure internal refactor: no new/renamed public symbols AND no spec-file delta | Panel D optional |
| Any shared mutable state / async / lock / global touched | Panel E **mandatory** (warn if user tries to exclude) |
| Any branching/error-path change | Panel C **mandatory** (floor) |
| Prior-round finding density near zero on a panel (round 3+) | That panel's **blind duplicate** optional (the genuine Porter-Votta case) |

The user may always *add* panels back; *removing* a recommended-optional panel requires an explicit step that names the ODC defect class being dropped. C is never removable.

### 3. Four guardrails so a narrowed review is not a phantom gate

1. **Before choosing:** the skill names each excluded panel's defect class ("excluding E = skipping interleaving/serialization defects").
2. **Explicit opt-out:** removing a panel is a distinct acknowledged action naming what's dropped; never a frictionless default.
3. **In the HTML report:** an unmissable header lists *panels run* and *panels excluded + why*, and the verdict is qualified — e.g. `PASS — narrowed scope, Panel E not run` (never a bare PASS).
4. **In `reviews/calibration.md`:** scope is a structured per-round field — `panels_run`, `panels_excluded`, `exclusion_reason`, `exclusion_source` (user vs. skill-default vs. conditional-F). Any cross-round statistic that spans a scope change (capture-recapture, overlap-based severity elevation) is flagged **scope-adjusted**, not silently computed across differing scopes.

### 4. Default

**Recommended-subset-from-diff** when the skill has a diff-grounded basis; **full five-panel (+ conditional F)** when it has no basis to recommend narrowing or the user declines to review the recommendation. Never full-silent, never narrow-silent.

## Generalisation to other review skills

The *mechanism* (surface excluded classes, explicit opt-out, qualified verdict, calibration scope fields, a floor) generalises to `/gvm-doc-review` and `/gvm-design-review`, but the **floor differs per skill**: design-review's floor is its structural-integrity / data-model-fitness panel; doc-review's is traceability-to-requirements. Their stakes are lower (a skipped clarity panel is rarely a production-cost risk), so their skippable set can be wider. Non-review phases are not panel-partitioned — this proposal does not apply to them.

## What would change if approved

- `/gvm-code-review` SKILL.md: the diff-signal recommendation step, the opt-out-with-ODC-naming flow, the report-header + qualified-verdict requirement, and the non-skippable floor (C; E-with-justification).
- `reviews/calibration.md` schema: the scope fields (coordinate with the model-tier proposal's tier field — one schema change).
- `/gvm-doc-review`, `/gvm-design-review`: same mechanism, per-skill floors (phase 2, if approved).

## Open questions for the reviewer

1. Is Panel C the right (and only) hard floor, or should B also be non-skippable?
2. Should blind-duplicate skipping (round 3+, low prior density) be automatic on the density signal, or also require explicit confirmation?
3. Do you want this in code-review only first, or code-review + doc-review + design-review together?
