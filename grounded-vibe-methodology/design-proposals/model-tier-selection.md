# Design Proposal — Pipeline-Wide Cognitive-Demand Model Tiers (Decouple Skills from Hardcoded Models)

**Status:** IMPLEMENTED 2026-07-11 (rule 22 rewritten; 25 dispatch-form sites across 14 skills converted to tier references; mechanical guard `check_no_hardcoded_models.py` + tests shipped, all green). Open questions below resolved by two expert panels (config-architecture: Parnas/Beck/Fowler/Hunt-Thomas/Nygard; GVM-integrity: Brooks/Weinberg/Liskov) — resolutions recorded inline.
**Date:** 2026-07-11
**Relates to:** shared rule 22 (Cost-Optimized Model Selection); shared rule 29 (single-source contracts); every subagent-dispatching skill.
**Scope note:** Pipeline-wide — this is NOT a review feature and is unrelated to the panel-scope proposal (`configurable-review-panel-scope.md`). It concerns how *every* skill in the pipeline names the model it dispatches.

## Problem

The pipeline hardcodes specific model names in skill prose: **26 inline references** (`14 × model: haiku`, `12 × model: sonnet`, plus "primary model" mentions) spread across **13 skills**, each cross-referencing rule 22. That is a single-source violation (rule 29): the "which model for this kind of task" decision is duplicated in 26 places rather than living once.

Consequences:
- **Maintenance hazard.** When a model is renamed/retired, or a better model ships, 26 sites must change. (The plugin already talks about generic "haiku/sonnet/opus"; any drift toward version-pinned names would rot faster.)
- **No user control.** A user who wants everything on the strongest model (quality) or everything cheap (cost) has no single lever — the choice is baked into skill instructions.
- **Coupling.** Skills encode a *cost/capability policy* (which model) when all they should encode is a *task property* (how much reasoning this step needs).

## Proposed design — declare demand, resolve to model once

### 1. Three cognitive-demand tiers (the abstraction skills use)

Skills stop naming models. Each subagent dispatch declares the task's demand:

| Tier | Meaning | Example tasks (from current usage) |
|---|---|---|
| **HIGH** | Architectural judgement, subtle logic, novel synthesis | greenfield requirements, tech-spec design, review synthesis, complex builds (3+ chunks), strategy docs, expert scoring |
| **MEDIUM** | Bounded reasoning over given structure | review panels, simple builds (≤2 chunks), seed-based requirements, dual-review subagents, newsletters/training/status |
| **LOW** | Mechanical transform of structured input | HTML-from-MD generation, activation/citation logging, calibration/changelog updates, format conversion, file scanning |

These are exactly the three bands rule 22 already documents — the change is to make the *tier* the thing skills reference, not the model name.

### 2. One user-editable mapping (the single source)

Rule 22 becomes the canonical `tier → model` table, and the mapping is user-overridable in one place (e.g. `~/.claude/gvm/model-config.toml`):

```toml
# Default mapping — reproduces today's behaviour exactly.
high   = "opus"      # or the session's primary model
medium = "sonnet"
low    = "haiku"
```

A user who wants maximum quality sets all three to their strongest model; a cost-minimiser sets them low. Absent the file, the defaults above apply — **so nothing changes unless the user opts to remap.**

### 3. Skills reference the tier

Every inline `model: haiku` / `model: sonnet` becomes a tier reference:

> *Before:* "Dispatch HTML generation as a Haiku subagent (`model: haiku`)."
> *After:* "Dispatch HTML generation as a **LOW-demand** subagent (resolve the model via rule 22 / model-config)."

The executing agent resolves the tier to a model at dispatch. Because the mapping lives in rule 22 (loaded on every skill invocation via shared-rules), resolution is a single hop.

## Honest assessment (recorded, not hidden)

- **Value is real but modest.** The default mapping equals today's behaviour, so the immediate win is DRY (one decision, not 26) + optional user control + resilience to model renames — not a capability change.
- **Caveat: LLM-executed indirection.** A literal `model: haiku` is maximally deterministic; a "LOW-demand, resolve via rule 22" instruction adds a lookup the agent must perform. Mitigation: keep the mapping in rule 22 (always in context) and state the default inline in the tier table so resolution never requires reading an absent config.
- **Do NOT over-granulate.** Three pipeline-wide tiers is the right grain. Per-skill, per-panel, or per-task model config is overhead that re-introduces the very duplication this proposal removes. Rejected.

## What would change if approved

- **Rule 22:** becomes the canonical `tier → model` mapping + the "user override via model-config" mechanism; keep the current per-task guidance but re-expressed as *which tier* each task type is.
- **13 skills:** replace the 26 inline `model: X` references with tier references. Mechanical, low-risk (default mapping preserves behaviour).
- **Optional:** a `~/.claude/gvm/model-config.toml` reader + a mechanical check (GE-style) that no skill re-hardcodes a model name (prevents regression of the single-source contract).

## Resolved decisions (two expert panels, 2026-07-11)

1. **Config location → dedicated `~/.claude/gvm/model-config.toml`.** Panels split; tie-breaker: the file is optional (absence = defaults), so Nygard's partial-presence objection to a second file doesn't bite, leaving the dedicated-file case standing (Parnas: different change axis than audit/activation config; Weinberg: filename discoverability; single-source made structural not just conventional).
2. **Mechanical guard → BUILT.** Unanimous. YAGNI doesn't apply (drift is demonstrated by the 25 existing sites, not hypothetical); a prose-only convention is a textbook phantom gate; this is GVM's own "LLM judges, mechanical enforces" pattern. Shipped as `check_no_hardcoded_models.py` (grep-scoped to the `model: <name>` dispatch form; the tier table in rule 22 is a reference file, not scanned) + `test_real_skills_have_no_hardcoded_models` as the standing CI gate.
3. **HIGH → the session's primary model** (not a named "opus"). Unanimous. Parnas/Liskov: don't leak the implementation at the seam the tier hides; Nygard: survives model renames. Fallback = the `high` value in model-config (default `opus`) only when the primary model can't be introspected.
4. **Three tiers.** Unanimous. A fourth band is premature generality (Beck/Fowler) and multiplies every future author's classification cost (Weinberg) for no demonstrated need.

## Remaining (optional) follow-ups

- Seed `~/.claude/gvm/model-config.toml.example` during rule-14 bootstrap (documents the override without forcing a file).
- Wire `check_no_hardcoded_models.py` into a repo pre-commit hook / CI step (today the pytest integration test is the enforcement).
