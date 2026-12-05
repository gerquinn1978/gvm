---
schema_version: 1
---
# Impact Map

## Goals
| ID | Statement | Metric | Target | Deadline |
|---|---|---|---|---|
| G-1 | Enforce every GVM Hard Gate, mechanically-enforceable shared rule, and other mechanical methodology contract across all skill invocations, removing rule compliance from the agent's discretion. | Gate-compliance rate across instrumented skill runs (fired-when-required + skipped-when-not) | >= 99% |  |

## Actors
| ID | Goal-ID | Name | Description |
|---|---|---|---|
| A-1 | G-1 | GVM-skill agent | The LLM agent executing a GVM skill. Primary mover for G-1 because hooks remove its discretion. |
| A-2 | G-1 | GVM skill author | The human writing or maintaining GVM skill definitions and shared rules. Defines rules in a hook-enforceable schema. |
| A-3 | G-1 | GVM practitioner | The human invoking a GVM skill on a project. Gains verifiable trust that the methodology delivers on its claims. |
| A-4 | G-1 | Downstream pipeline skill | The next skill in the GVM pipeline consuming the upstream artefact. Relies on upstream gates having fired. |

## Impacts
| ID | Actor-ID | Behavioural change | Direction |
|---|---|---|---|
| I-1 | A-1 | Decrease silent rule skipping by the agent | - |
| I-2 | A-1 | Decrease rule-recall errors driven by context-window state | - |
| I-3 | A-2 | Increase rules written in enforceable (event, predicate, enforcement) form | + |
| I-4 | A-2 | Decrease prose-only mechanical contracts in new skills | - |
| I-5 | A-3 | Increase practitioner trust in artefact claims because compliance is verifiable | + |
| I-6 | A-3 | Decrease post-hoc manual audit work to verify rule compliance | - |
| I-7 | A-4 | Decrease upstream-artefact re-validation by downstream skills | - |
| I-8 | A-4 | Decrease integration-time contract defects between adjacent skills | - |

## Deliverables
| ID | Impact-ID | Title | Type |
|---|---|---|---|
| D-1 | I-1 | Hook runtime: PreToolUse / PostToolUse / Stop dispatchers that read per-skill rule manifests and fire the configured predicate and enforcement function for each rule (AgentSpec-style three-tuple). | tool |
| D-2 | I-1 | Predicate library covering the common rule patterns: tool-sequence (X before Y), side-effect (file X must be modified), artefact-existence (file exists before AskUserQuestion), content-shape (artefact contains required block), parallel-dispatch (multiple Agent calls in same message), paired-file (MD + HTML in same run), citation-extraction (named experts in output vs roster), triage-bypass (deferred finding without preceding AskUserQuestion). | tool |
| D-3 | I-2 | End-of-skill consistency verifier: fires on Stop, runs the manifest's exit assertions (e.g., cited-count parity, calibration row appended), surfaces any mismatch to the user. Removes rule recall from agent attention. | tool |
| D-4 | I-3 | Rule schema specification in shared-rules.md: every shared rule and Hard Gate carries (event, predicate, enforcement) plus the artefact or tool it gates and the failure-mode classification. | content |
| D-5 | I-3 | Per-skill rule manifest format and discovery mechanism: each SKILL.md has a companion .rules.json (or equivalent) declaring which rules it must enforce. The runtime loads the manifest at skill entry. | tool |
| D-6 | I-3 | Migration tooling that converts existing prose Hard Gates and mechanically-enforceable shared rules into manifest entries; flags rules requiring human judgement (which stay prose). | tool |
| D-7 | I-4 | Rule-authoring template for new shared rules and Hard Gates with a required hook-spec section; the template is the only sanctioned way to add a new mechanical contract. | process |
| D-8 | I-4 | Pre-commit hook on SKILL.md changes that flags mechanical-sounding contracts (must / always / before / never) without a corresponding manifest entry. | tool |
| D-9 | I-5 | Hook-output summary surfaced to the user at end of every skill run: rules evaluated, predicates that fired, enforcement actions taken, exit assertions passed/failed. | content |
| D-10 | I-6 | Audit-query script for past sessions: 'show rule-N invocations in the last N days', 'show all gate failures by skill', 'show drift since last week'. | tool |
| D-11 | I-7 | Per-phase tail-check script bound to the manifest: verifies the artefact contract on Stop before the next skill consumes it (e.g., handover present, calibration row appended). | tool |
| D-12 | I-8 | Contract registry declaring producer/consumer artefact pairs across the pipeline; hook fires on attempt to consume a downstream artefact whose producer's exit assertions did not pass. | tool |
| D-13 | I-1 | LLM-actor visibility surface: per-turn context-injection hook that surfaces recent runtime `warn` / `block` / `error` audit records to the LLM agent before the next user-prompted turn begins. Structurally distinct from D-9 (practitioner-facing end-of-run summary) — the LLM agent is a separate actor (A-1) with a separate attention surface; without this deliverable, gates that fire are invisible to the actor who must act on them. | tool |
| D-14 | I-8 | Producer-side session-liveness signal: each producing skill emits a `producer_session_started` audit record at the first hook fire of its session. Lets a downstream consumer (D-12) distinguish "producer not running this session" (proceed after first-run tolerance) from "producer running this session but tail-check not yet complete" (extend the wait rather than time out). Structurally distinct from D-12, which is the consumer-side block on a failed or absent producer tail-check; D-14 is the producer-side liveness signal that makes the consumer's wait adaptive instead of a fixed timeout. | tool |

## Changelog
| Date | Change | Rationale |
|---|---|---|
| 2026-06-04 | Added D-14 (producer-side session-liveness signal — `producer_session_started`) under I-8. Distinct from D-12 (consumer-side block); D-14 is the producer-side emission that makes the consumer's wait adaptive. Triggered GE-36 in `requirements/requirements.md`. | Promotion of P7-C10c (busy-producer extension of the GE-31 consumer-block). P7-C10b shipped basic polling; the busy-producer distinction needs a producer-side session-start record that no code emits yet — a genuinely new mechanism, so it earns its own deliverable following the D-13 precedent. |
| 2026-05-24 | Added D-13 (LLM-actor visibility surface) under I-1. Distinct from D-9/D-10 (practitioner-facing) — closes the phantom-gate failure mode for A-1 (LLM agent). Triggered GE-33 and GE-34 in `requirements/requirements.md`. | Mid-build surfacing during P6-C06-audit: live triage-bypass rule was warning correctly on the audit log, but the LLM-actor running the build could not see the warnings in real time; only the practitioner querying `gvm-hooks audit` afterwards could. The framework was catching the phantom-gate failure mode in itself. |
| 2026-05-13 | Initial impact-map for gate-enforcement framework | Discovery output of /gvm-impact-map for the framework that enforces GVM gates mechanically. Methodology-on-itself. |
| 2026-05-13 | Refined deliverables to framework foundations rather than rule-1 instances | Practitioner feedback: original D-1/D-2/D-3 were citation-specific. Restructured around schema (D-4), runtime (D-1), predicate library (D-2), manifests (D-5), migration (D-6); rule-1 enforcement becomes a configuration within the framework, not its own deliverable. |
