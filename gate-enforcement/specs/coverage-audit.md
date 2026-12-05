# Coverage Audit — Requirements ↔ Specs Traceability

**Version:** 1.0 · **Date:** 2026-05-14 · **Requirements source:** `requirements/requirements.md` (45 reqs after design-review-001 fixes 2026-05-14) · **Specs scope:** all six files under `specs/`

Maps every requirement ID to the spec section(s) addressing it. Flags zero-coverage gaps and orphan spec sections.

---

## 1. Domain 1 — Runtime Substrate (GE-1..GE-13)

| Req | Spec coverage |
|---|---|
| GE-1 Hook runtime intercepts PreToolUse / PostToolUse / Stop on Claude Code | runtime-substrate ASR-RT-1; ADR-RT-002 stage 1; ADR-RT-003 (CanonicalEvent.kind enum) |
| GE-2 Manifest loaded at skill entry; explicit opt-in/out marker required | runtime-substrate ADR-RT-008b (no implicit allow); ADR-RT-002 stage 2 (skill resolution); rule-authoring ADR-RA-002 |
| GE-3 Enforcement actions block / warn on violation | runtime-substrate ADR-RT-005 (enforcement matrix); rule-authoring ADR-RA-001 (enforcement field) |
| GE-4 Fail-closed default on predicate / enforcement exception | runtime-substrate ADR-RT-005 (matrix); ADR-RT-008b (no implicit allow) |
| GE-5 Per-rule `on_error="continue"` opt-in | runtime-substrate ADR-RT-005 row 4 + combination matrix |
| GE-6 Append-only audit log of every rule evaluation | runtime-substrate ADR-RT-011 (one-record-per-rule-evaluation); ADR-RT-006 (write semantics); observability ADR-OB-001 (schema) |
| GE-7 Predicate library covers eight common patterns | rule-authoring ADR-RA-005 (table) + §4.1..4.8 schemas |
| GE-8 Predicates implement defined pure-function signature | cross-cutting §4.3 (PredicateResult); runtime-substrate ADR-RT-004 (signature constraint); ADR-RT-008 (AST lint) |
| GE-9 Predicates unit-testable in isolation | cross-cutting §4.3; runtime-substrate ADR-RT-004 (pure-function rule); cross-cutting ADR-CC-007 (pytest) |
| GE-10 Custom predicates registrable from project-local Python | rule-authoring ADR-RA-006 |
| GE-11 Stop event runs declared exit assertions (within-skill Stop-event predicates querying audit log; distinct from cross-skill tail-checks per GE-28) | runtime-substrate §4.3 (Stop-hook exit assertions semantics); rule-authoring ADR-RA-003 (event grammar — declaration form for `event="Stop"`) |
| GE-12 Exit assertion failure surfaced with state and source pointer | runtime-substrate ADR-RT-005 (failure surface + stderr format); ADR-RT-002 stage 6 (emit_decision) |
| GE-13 Exit assertions reference accumulated audit-log state | runtime-substrate §4.3 (Stop-hook query); observability ADR-OB-002 (iter_records API) |
| GE-32 Manifest-disappearance detection (registry); explicit opt-out marker required | runtime-substrate ADR-RT-009 (registry); ADR-RT-008b (opt-out states) |
| GE-35 Global cross-cutting rules manifest (plugin-wide enforcement) | runtime-substrate ADR-RT-018 (global-manifest discovery + composition/precedence; sibling of contract-registry ADR-CS-003); implementation-guide Phase 41 / Slice K (P41-C01 discovery, P41-C02 composition, P41-C03 default-manifest+CLI, P41-C04 cross-cutting-rule migration); tests TC-GE-35-01..08 |

**Coverage:** 15/15 (Domain 1 includes GE-32 + GE-35 — see corrected totals in §6).

## 2. Domain 2 — Rule Authoring (GE-14..GE-23)

| Req | Spec coverage |
|---|---|
| GE-14 Mechanically-enforceable rules use (event, predicate, enforcement) schema across all rule-bearing files | rule-authoring ADR-RA-001 (TOML schema); ADR-RA-007 (rule-bearing file scope) |
| GE-15 Rules declare gated artefact / tool and failure-mode classification | rule-authoring ADR-RA-001 (per-rule keys `gated_artefact_or_tool` + `failure_mode` — DR6-C2); observability §5.1 / ADR-OB-001 (`failure_mode` carried into the audit record) |
| GE-16 Every SKILL.md has a companion rule-manifest file | rule-authoring ADR-RA-001 (SKILL.rules.toml at skill root); ADR-RA-002 (SKILL.no-rules marker); runtime-substrate ADR-RT-002 stage 2 |
| GE-17 Manifest human-readable / hand-editable / git-diff readable | cross-cutting ADR-CC-002 (TOML); rule-authoring ADR-RA-001 |
| GE-18 Per-rule manifest configuration support (predicate type, predicate-specific args, enforcement, on_error override) | rule-authoring ADR-RA-001 (per-rule key table); ADR-RA-005 (predicate-type registry) |
| GE-19 Migration script generates draft manifests from prose Hard Gates | rule-authoring ADR-RA-009 |
| GE-20 Per-skill migration report (auto / judgement / ambiguous) | rule-authoring ADR-RA-009b |
| GE-21 Rule-authoring template required for new rules | rule-authoring ADR-RA-010 |
| GE-22 Pre-commit hook flags mechanical-sounding contracts without manifest | rule-authoring ADR-RA-011 (Check 1) |
| GE-23 Pre-commit hook flags manifest entries pointing at non-existent rules | rule-authoring ADR-RA-011 (Check 2) |

**Coverage:** 10/10.

## 3. Domain 3 — Observability (GE-24..GE-27)

| Req | Spec coverage |
|---|---|
| GE-24 End-of-run summary surfaces evaluations / verdicts / actions / assertions inline at skill completion | observability ADR-OB-004 (automatic end-of-run summary; 8-step construction by `summary.py`, DR5-C6) |
| GE-25 End-of-run summary distinguishes pass-throughs (vacuous passes) from active passes | observability ADR-OB-004 step 4 (partition logic); cross-cutting §4.3 `PredicateResult.pass_kind` field (the runtime field that powers the partition) |
| GE-26 Audit-query script answers historical questions over the audit log | observability ADR-OB-002 (`iter_records` filters); ADR-OB-004 (`audit tail`, `audit grep` CLI subcommands) |
| GE-27 Drift signals: stopped-firing + degrading (with numeric thresholds) | observability ADR-OB-003 |
| GE-27a Drift threshold configurability via config.toml `[drift]` table | observability ADR-OB-003 (configurability paragraph + config.py extension) |
| GE-33 LLM-actor visibility surface (per-turn context injection of recent warn/block/error records) | observability ADR-OB-006 (decision); §4.3 (data flow); §5.5 (`visibility.collect` / `VisibilityPayload` / `VisibilityRow` contracts + `gvm-hooks visibility emit|confirm-ready` CLI); runtime-substrate ADR-RT-016 (`UserPromptSubmit` event wiring); cross-cutting §4.5 (`[visibility].lookback_duration` config key) |
| GE-34 Block-mode promotion-safety precondition (no warn→block until visibility ready) | runtime-substrate ADR-RT-017 (manifest-load guard + registry schema bump v1→v2); cross-cutting §4.5 (`[visibility].surface_ready` config key); observability §5.5 (`gvm-hooks visibility confirm-ready` is the only sanctioned path to the flag) |

**Coverage:** 7/7 (was 5/5; +GE-33 + GE-34 promoted from `requirements.md` on 2026-05-24 in response to the P6-C06-audit dogfood discovery).

## 4. Domain 4 — Cross-Skill Contracts (GE-28..GE-31, GE-36)

| Req | Spec coverage |
|---|---|
| GE-28 Tail-check verifies downstream artefact contract on Stop | `specs/cross-skill-contracts.md` ADR-CS-001 (declaration), ADR-CS-002 (execution), ADR-CS-002b (baselines) |
| GE-29 Tail-check result recorded in audit log + end-of-run summary | `specs/cross-skill-contracts.md` ADR-CS-002 (audit emission), ADR-CS-006 (outcome enum extension) |
| GE-30 Contract registry declares producer/consumer artefact pairs | `specs/cross-skill-contracts.md` ADR-CS-003 (registry file format) |
| GE-31 Consuming skill blocked when upstream tail-check failed | `specs/cross-skill-contracts.md` ADR-CS-004 (consumer-block + accept-stale override) |
| GE-36 Consumer-block wait adapts to a busy (currently-running) producer | `specs/cross-skill-contracts.md` ADR-CS-007 (producer-session-started emission + busy-producer consumer matching), ADR-CS-006 (+`producer-session-started` outcome), ADR-CS-004 step 5.3 (consumer extension); `cross-cutting.md §4.4` (outcome set); `implementation-guide.md` P7-C10c + §3 wiring row; tests TC-GE-36-01..06 |

**Coverage:** 5/5 (GE-36 added 2026-06-04 — busy-producer extension of GE-31, traced to ADR-CS-007 + TC-GE-36-01..06).

## 5. Non-Functional Requirements (GE-N1..GE-N13)

| Req | Spec coverage |
|---|---|
| GE-N1 Latency ≤200ms p95 | cross-cutting §2 ASR-CC-2; runtime-substrate ASR-RT-1, ADR-RT-001 (cold-start budget) |
| GE-N2 Determinism | cross-cutting ASR-CC-1; runtime-substrate ADR-RT-004, ADR-RT-008 |
| GE-N3 Schema and manifest hand-editable in a text editor without specialised tooling | cross-cutting ADR-CC-002 (TOML chosen for hand-editability); rule-authoring ADR-RA-001 (flat per-rule schema); cross-skill-contracts ADR-CS-003 (registry hand-editability rationale) |
| GE-N4 Audit fidelity (every evaluation logged, passes included) | runtime-substrate ADR-RT-011 (one-record-per-rule-evaluation) |
| GE-N5 Host-adapter isolation (grep-verifiable) | cross-cutting ADR-CC-005 (layout); runtime-substrate ADR-RT-003 |
| GE-N6 Runtime is inspection-only; does not modify project files outside enforcement | runtime-substrate ADR-RT-002 (dispatch pipeline; stages 0, 1, 2, 5 are pure; stages 1.5, 3, 4, 6 have explicit side effects — all under `~/.claude/gvm/`); architecture-overview §1 (C4 diagram enumerates all framework-managed files under `~/.claude/gvm/`) |
| GE-N7 Audit-log integrity | cross-cutting ADR-CC-003, ADR-CC-004; runtime-substrate ADR-RT-006 |
| GE-N8 Audit-log corruption detection on append | runtime-substrate ADR-RT-006 (verify_tail) |
| GE-N9 Concurrent-write atomicity | cross-cutting ADR-CC-004; runtime-substrate ADR-RT-006 (flock window) |
| GE-N10 Config-path validation + first-seen warning | runtime-substrate ADR-RT-008c |
| GE-N11 `status --exit-on-error` active surfacing | runtime-substrate ADR-RT-012; observability ADR-OB-004 |
| GE-N12 Automatic 100 MB rotation with async gzip | observability ADR-OB-005 |
| GE-N13 Concurrent-read concurrency — shared lock for `iter_records` consumers | observability ADR-OB-002 (`acquire_lock` parameter; shared-lock semantics on POSIX via `_platform.acquire_shared_lock`); ✓ shipped P3-C04b (R13 C-4 fix — was missing from prior coverage-audit) |

**Coverage:** 13/13 (NFR section now contains GE-N1..GE-N13 after R13 C-4 fix added GE-N13; was stale at 12/12 from before requirements promotion).

## 6. Cross-Cutting Totals

| Requirement set | Count | Covered | Gap |
|---|---|---|---|
| Domain 1 Runtime | 15 (incl. GE-32, GE-35) | 15 | 0 |
| Domain 2 Authoring | 10 | 10 | 0 |
| Domain 3 Observability | 7 (incl. GE-27a, GE-33, GE-34) | 7 | 0 |
| Domain 4 Cross-skill | 5 (incl. GE-36) | 5 | 0 |
| NFRs | 13 (incl. GE-N10, GE-N11, GE-N12, GE-N13) | 13 | 0 |
| **Total** | **50** | **50** | **0** |

---

## 7. Orphan Spec Sections — resolved

The previous orphan trail (ADR-RT-008c, ADR-RT-009, ADR-RT-012 not tracing to any requirement) is closed as of the 2026-05-14 requirements promotion:

- **ADR-RT-008c** ↔ **GE-N10** (config-path validation + first-seen warning).
- **ADR-RT-009** ↔ **GE-32** (manifest-disappearance detection; registry).
- **ADR-RT-012** ↔ **GE-N11** (`status --exit-on-error` active surfacing).

Zero remaining orphans.

---

## 8. Outstanding Open Questions

| OQ | Status | Resolution |
|---|---|---|
| OQ-1 Manifest format | Resolved | TOML — cross-cutting ADR-CC-002 |
| OQ-2 Audit-log path | Resolved | `~/.claude/gvm/hook-audit.jsonl` — cross-cutting ADR-CC-003 |
| OQ-3 Skill-id discovery | Resolved | Skill folder name — cross-cutting ADR-CC-008, architecture-overview §3.1 |
| OQ-4 Predicate filesystem access | Resolved | Read-only via `path` / `path_glob` / `path_in_payload`; no `..` traversal — rule-authoring ADR-RA-007 |
| OQ-5 Self-enforcement | Resolved | Framework ships own `SKILL.rules.toml`; same runtime — architecture-overview §3.4 |
| OQ-6 Rule-bearing-file enumeration | Resolved | Any *.md under skill tree (SKILL.md + references/**/*.md) — rule-authoring ADR-RA-007 |

All 6 OQs resolved in specs.

---

## 9. Verdict

**Coverage:** 50/50 requirements traced (49 + GE-36 added 2026-06-04, traced to cross-skill-contracts ADR-CS-007 + implementation-guide P7-C10c + TC-GE-36-01..06). Zero coverage gaps. Zero orphans. All 6 open questions resolved. Design-review-001 critical and important findings have been actioned: GE-N1 latency relaxed to ≤200ms; GE-2 amended to explicit opt-in/opt-out; rotation promoted to GE-N12 (removed OOS-6); drift configurability split into GE-27a; Domain 2 (GE-19/20/21/22/23) gained ADR-RA-009/009b/010/011 in rule-authoring.md. GE-N13 (R13 C-4) and GE-33/GE-34 (2026-05-24 P6-C06-audit dogfood discovery) added to Domain 3 + NFRs.

**Recommended next step:** `/gvm-design-review` (optional) or proceed directly to `/gvm-build`.

---

## Changelog

| Date | Change |
|---|---|
| 2026-06-04 | **GE-36 traced (busy-producer extension of GE-31).** Domain 4 coverage row added: GE-36 → cross-skill-contracts ADR-CS-007 (producer-session-started emission + busy-producer consumer matching) + ADR-CS-006 (+outcome) + ADR-CS-004 step 5.3 + cross-cutting §4.4 + implementation-guide P7-C10c & §3 wiring row + tests TC-GE-36-01..06. §4 header → `(GE-28..GE-31, GE-36)`. §6 totals: Domain 4 4→5, Total 49→50. §9 Verdict 49/49→50/50. No orphans — ADR-CS-007 traces back to GE-36; GE-36 traces forward to ADR-CS-007 and TC-GE-36-01..06. The consumer side (ADR-CS-004 step 5.3 / DR5-I12) pre-existed; ADR-CS-007 supplies the previously-unspecified producer-side liveness signal. | GE-36 promoted 2026-06-04 (P7-C10c, the busy-producer remainder of GE-31) through `/gvm-requirements` → `/gvm-test-cases` → `/gvm-tech-spec` per shared rule 27; coverage re-confirmed to close the requirement↔design↔test loop. |
| 2026-05-29 | **GE-35 traced (coverage re-confirm pass).** Domain 1 coverage row added: GE-35 (global cross-cutting rules manifest) → runtime-substrate ADR-RT-018 + implementation-guide Phase 41 / Slice K (P41-C01..C04) + tests TC-GE-35-01..08. §6 totals: Domain 1 14→15, Total 48→49. §9 Verdict 48/48→49/49. No orphans introduced — ADR-RT-018 and Phase 41 each trace back to GE-35; GE-35 traces forward to both. This closes the requirement↔design↔test loop opened when GE-35 was promoted ahead of its design (the design — ADR-RT-018 + Phase 41 — was authored during the 2026-05-29 propagation scoping before GE-35 existed, matching the GE-33/34 pattern where ADRs preceded the formal requirement). |
| 2026-05-24 | **R11 confirmation re-review fix applied (SP-R11-A1 Minor).** §9 Verdict paragraph said "45/45 requirements traced" — stale by 3 (was the pre-GE-N13/GE-33/GE-34 count). The §6 totals table at 48/48 is authoritative; the §9 prose diverged. Now consistent at 48/48. | R11 Panel A — Wiegers — a coverage metric whose summary count diverges from its supporting table is not actionable; the consumer cannot know which row to trust without cross-referencing both. |
| 2026-05-24 | **GE-33 + GE-34 promoted to `requirements.md` and traced to specs.** Domain 3 coverage row extended with two new entries: GE-33 → observability ADR-OB-006 + §4.3 + §5.5 + runtime-substrate ADR-RT-016 + cross-cutting §4.5; GE-34 → runtime-substrate ADR-RT-017 + cross-cutting §4.5 + observability §5.5. Cross-Cutting Totals: 46→48 (Domain 3: 5→7). Test traceability extended: TC-GE-33-01/02/03 + TC-GE-34-01/02/03 ship in `test-cases/test-cases.md` (2026-05-24 changelog row there). No orphans introduced; every new ADR / module is referenced by at least one requirement. | P6-C06-audit dogfood discovery surfaced the LLM-as-actor visibility gap (the live triage-bypass rule was firing `warn` records invisible to the LLM agent). The framework was reproducing the phantom-gate failure mode it exists to prevent; the visibility surface closes the loop, and the block-mode promotion-safety precondition prevents the gap's worst consequence (a `block` mode rule rejecting the agent's tool call with no actionable feedback). |
| 2026-05-14 | Initial audit. 40/40 covered; 3 orphans for future promotion. |
| 2026-05-22 | Phase 9 extended (P9-C02 dispatch_e2e test migration, P9-C03 `_atomic_write` extraction) and Phase 10 added (P10-C01 reference-integrity predicate + P10-C02 self-application — both Deferred). No new requirements: P9-C02 traces to existing GE-4 (fail-closed default) + GE-5 (on_error opt-out) + GE-18 (manifest stage-4 validation per ADR-RT-010); P9-C03 is a pure DRY refactor with no new requirement (traces to P2-C04 / P2-C07's existing acceptance); P10-C01/C02 are Deferred and will trace to a new requirement when their prerequisites land — surfaced for `/gvm-requirements` next round. Coverage still 40/40 covered. |
| 2026-05-22 | Dogfood-surfaced defects allocated: P9-C04 (`verify_tail` oversize-record handling — P3-C06 followup) and P9-C05 (`fire` payload-size cap — P3-C07 followup). Both trace to existing GE-6 (audit-log durability) + ADR-RT-006 (verify_tail contract) + observability ADR-OB-001 (audit record schema). No new requirements — these are defect fixes against existing acceptance criteria. The defects were latent throughout R1–R17 because verify_tail is only exercised by `dispatch` and dispatch was only enabled on a synthetic playground until 2026-05-22. Coverage still 40/40 covered. |
