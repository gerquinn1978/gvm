# Cross-Skill Contracts Specification — Gate Enforcement Framework

**Version:** 1.0 · **Date:** 2026-05-14 · **Cross-cutting reference:** `specs/cross-cutting.md`

The producer/consumer enforcement layer between adjacent pipeline skills. Single-skill enforcement (Domains 1–3) protects each skill's own outputs; this domain protects the seams where skill N hands off to skill N+1. Closes the DR3-C7 coverage gap (GE-28, GE-29, GE-30, GE-31).

---

## Expert Panel

| Expert | Work | Role in this document |
|---|---|---|
| Michael Keeling | *Design It!* (Pragmatic 2017) | ADR-style decision capture; contract specification at seams |
| Sam Newman | *Building Microservices* (2nd ed., 2021) | Contract registry pattern; producer-consumer enforcement boundaries |
| Frederick Brooks | *MMM* / *Design of Design* | Conceptual integrity across the four domains |
| Steve McConnell | *Code Complete* (2nd ed., 2004) | Fail-fast at seams; consumer cannot trust un-validated upstream |

---

## 1. Purpose

Specifies the tail-check + contract-registry mechanism that lets a consuming skill refuse to run against an upstream artefact whose producer's exit assertions failed. Resolves the four Domain 4 requirements (GE-28, GE-29, GE-30, GE-31). Folds the previous `architecture-overview.md §3` summary into a proper domain spec with concrete contracts.

**Requirements addressed:** GE-28, GE-29, GE-30, GE-31.

---

## 2. Architecturally Significant Requirements

| ASR | Source | Architectural impact |
|---|---|---|
| ASR-CS-1 Tail-check declaration | GE-28 | Manifest schema extension: `[[rules.tail_check]]` blocks per rule |
| ASR-CS-2 Audit record of tail-check outcome | GE-29 | Audit `outcome` enum extended with `tail-check-pass` / `tail-check-fail` |
| ASR-CS-3 Contract registry (single file) | GE-30 | New file `~/.claude/gvm/contract-registry.toml` (TOML, hand-editable per GE-N6) |
| ASR-CS-4 Consumer block on upstream tail-check fail | GE-31 | Stage 3 of dispatch extended: when consuming registered upstream artefact, check the upstream tail-check result; block if `fail` and no `--accept-stale` override |

---

## 3. Design Decisions (ADRs)

### ADR-CS-001 — Tail-check declaration in `SKILL.rules.toml`

**Status:** Accepted (resolves GE-28)

**Context:** GE-28 requires the runtime to verify the artefact contract the next skill in the pipeline depends on, at Stop time. The natural author surface is the producing skill's manifest — same TOML file, hand-edited together with the rules.

**Decision:** Extend `SKILL.rules.toml` with optional top-level `[[tail_check]]` blocks. Each tail-check produces a contract-pass or contract-fail signal at Stop time. The schema declares, for each block:

| Field | Required | Purpose |
|---|---|---|
| `name` | yes | Unique within manifest; reported in audit + status. |
| `artefact` | yes | Relative-to-cwd path of the artefact whose contract is asserted. |
| `description` | no | Human-readable explanation. |
| `assertion.type` | yes | One of `file-line-count`, `content-shape`, `paired-files`, or `custom:<dotted.path>`. |
| `assertion.config` | yes | Type-specific config; validated by the assertion module's `validate_config`. |

Parsing + validation lives in the manifest schema validator (see rule-authoring.md and `gvm_hooks/_manifest.py`).

Three built-in assertion types ship in v1:

| Type | Purpose | Config keys |
|---|---|---|
| `file-line-count` | Assert file grew by ≥N lines since session start | `expect_growth_at_least: int`, `baseline: "session_start" \| "previous_value"` |
| `content-shape` | Reuse the rule-authoring `content-shape` predicate's logic | Same keys as rule-authoring §4.4 (`must_match_regex`, `must_contain`, `must_be_valid_json`, etc.) |
| `paired-files` | At Stop, glob `primary_glob` under the project root; assert every matched primary AND its derived pair (`primary.with_suffix(pair_suffix)`) both exist and are non-empty (byte size > 0). Zero matches → fail-closed. **Stateless** — reads the current filesystem, not a captured baseline (P7-C08). | `primary_glob`, `pair_suffix` (pair_suffix is dot-prefixed; no `primary_suffix` key — the glob filters the primary set). Signature exception: receives `(event, config, baselines, *, project_root: Path)` — the FULL `baselines: Mapping[str, BaselineState]` (diagnostic only; the pass/fail decision does not read it) plus the keyword-only `project_root` the glob is anchored to. Per DR5-C10 / §5.2. |

Custom tail-check types follow the same `custom:<dotted.path>` pattern as custom predicates (per rule-authoring ADR-RA-006); the assertion module exports `evaluate(event, config, baseline_state) -> AssertionResult` (optionally extended with the keyword-only `artefact: Path` parameter per §5.2) and `validate_config(config) -> None`.

**Consequences:** Tail-checks are declared per-skill, in the producing skill's manifest. The migration tool (ADR-RA-009) does NOT auto-generate tail-checks in v1 — they are author-written (the patterns are too project-specific for the 8-pattern table). The schema extension is non-breaking (manifests without `[[tail_check]]` blocks behave as before).

---

### ADR-CS-002 — Tail-check execution at Stop

**Status:** Accepted (extends GE-28 + ADR-RT-002)

**Decision:** At hook fire with `event.kind == "Stop"`, after all Stop-event rules have evaluated, the runtime walks the manifest's `[[tail_check]]` blocks. For each:

1. Load the assertion type's module (`gvm_hooks.assertions.<type>`).
2. Capture the `baseline_state` (the recorded value at the start of the session for this artefact — see ADR-CS-002b below).
3. Call `evaluate(event, tail_check.assertion.config, baseline_state)` (with the additional keyword-only `artefact: Path` argument when the module's `evaluate` declares it — see §5.2 dispatch rule) → `AssertionResult(passed: bool, reason: str, observed: Any)`.
4. Emit one audit record per tail-check with new outcome values:
   - `tail-check-pass` if `passed` is True;
   - `tail-check-fail` if False.

   The audit-record `context` field is constructed by `_tail_check.py` from the `TailCheckResult` as: `{"artefact": str(result.artefact), "tail_check_name": result.tail_check_name, "observed": result.observed}`. The `context.artefact` key is mandatory (TC-GE-28-01 asserts it). The 4 KB `context` size bound (ADR-OB-001) applies — large `observed` mappings are truncated with the truncation-marker convention used elsewhere.
5. Exit code is 0 if all tail-checks pass; 1 if ANY fail (per GE-29, "tail-check fail is recorded but does not roll back outputs" — the failure surfaces the artefact as not-trusted-by-downstream but the producing skill's run completes).

**Consequences:** Stop-hook latency is bounded by the number of tail-check assertions. **The Stop-fire latency budget is 2000ms p95** (per architecture-overview §5 / DR6-IM-C-09 — a separate ceiling from GE-N1's 200ms per-PreToolUse/PostToolUse budget; Stop fires once per Claude Code session, not per tool call). Heavy tail-checks have ~2 seconds of headroom; document expected per-assertion cost (≈ file-stat + line-count for `file-line-count`; ≈ regex match for `content-shape`; ≈ glob expansion + multi-file stat for `paired-files`) so authors stay well within the budget. DR7-PA-BLIND-R7-05.

---

### ADR-CS-002b — Baseline-state capture for tail-checks

**Status:** Accepted (supports ADR-CS-002)

**Context:** `file-line-count` and similar growth-style assertions need a "before" value. Stateless per-fire processes can't carry state in-memory.

**Decision:** Baseline values are written to `~/.claude/gvm/baselines/<skill_id>-<session_id>.json` at the first hook fire of a session (PreToolUse on any tool). The file is a `BaselineFile` value (§5.1) — header fields `session_id`, `skill_id`, `captured_at`, plus a `baselines` mapping of POSIX-form relative path → `BaselineState`. Read/write helpers live in `gvm_hooks/_baselines.py`.

The baseline file is written atomically (temp sibling + atomic rename), once per session, and deleted at Stop after all tail-checks have read it. The set of paths to baseline is the union of every `[[tail_check]].artefact` in the manifest, plus every `[[tail_check]].assertion.config.path*` field, plus every glob expansion of `primary_glob`-shaped fields (per §5.1 glob-expansion rule). Bounded; cheap. Skills whose first hook fire would be Stop (and which declare growth-style assertions) are rejected at manifest-load per §5.1 — there is no runtime fallback for that case.

**Consequences:** Adds a small file per session. The cleanup-at-Stop is best-effort; orphaned baseline files (from a session that exited abnormally) age out via the operator's `gvm-hooks baselines clean --older-than 7d` CLI affordance.

---

### ADR-CS-003 — Contract registry file format

**Status:** Accepted (resolves GE-30)

**Context:** GE-30 requires a registry declaring producer/consumer artefact pairs across the pipeline. A consuming skill reads this registry at startup to know which upstream artefacts it depends on.

**Decision:** `~/.claude/gvm/contract-registry.toml` is a TOML document with a top-level `schema_version` integer and an array of `[[contract]]` tables. Each `[[contract]]` entry has the following fields:

| Field | Required | Purpose |
|---|---|---|
| `name` | yes | Unique contract identifier; cross-referenced from `[[tail_check]].name` declarations. |
| `producer` | yes | `skill_id` of the producing skill. |
| `artefact` | yes | Relative path of the artefact produced — **POSIX form (forward slashes)**, no trailing slash. Authors editing the registry on Windows must use forward slashes; the validator normalises before storage. DR7-NEW-B-06. |
| `consumers` | yes | List of `skill_id` strings that consume this artefact. |
| `description` | no | Human-readable explanation of the contract. |

Parsing + validation lives in `gvm_hooks/_contracts.py`.

The registry is hand-edited (per GE-N3 hand-editability + GE-17 manifest readability — note: previously this cited GE-N6 erroneously, that is operational safety not editability; corrected per DR4-I14). The framework ships with a default registry covering the GVM pipeline's well-known producer/consumer pairs (one entry per pipeline seam). Practitioners extend it for project-specific contracts.

**Concurrency / atomicity (DR4-I9):** runtime reads of `contract-registry.toml` acquire a shared `_platform` flock (`LOCK_SH` on POSIX; equivalent on Windows) for the duration of the read; the file is parsed via `tomllib`; lock released. Writes via the `gvm-hooks enable / contracts list / contracts validate` CLI use an exclusive flock + atomic rename from `.tmp` sibling, same pattern as the registry writer (ADR-RT-009). `accept-stale-overrides.json` has the same exclusive-lock + atomic-rename pattern — the consume-and-remove cycle in ADR-CS-004 is `flock(LOCK_EX) → read → identify override → write filtered set to .tmp → atomic rename → unlock`. Two concurrent consumers cannot both consume the same override: whichever process acquires the lock first observes and consumes the marker, the second observes the post-consumption state.

**Loaded once at dispatch entry by `contracts.py` module; cached in the `DispatchPlan` as `contracts: ContractRegistry` for downstream stages.**

**Consequences:** The registry is operator-facing — adding a new skill or a new artefact contract requires a registry edit. Acceptable: the registry changes rarely. The default registry ships with the framework so practitioners using only stock GVM skills get cross-skill enforcement out of the box.

---

### ADR-CS-004 — Consumer-side block on upstream tail-check failure

**Status:** Accepted (resolves GE-31)

**Context:** GE-31 requires the runtime to block a consuming skill if the upstream tail-check failed. This is the cross-skill equivalent of fail-closed at the pipeline seam.

**Decision:** Extend dispatch stage 3 (registry check). After registry lookup completes, if the current skill is listed in `consumers` for any contract:

1. Identify the producer skill from the contract registry.
2. Query the audit log for the most recent `tail-check-pass` or `tail-check-fail` outcome whose `skill_id == producer` AND `context.tail_check_name == contract.name`. **(Corrected 2026-06-03, P7-C10a Finding A.)** The producer's tail-check record carries `rule_name = None` ("tail-checks are not rules" — `_tail_check.py`) and puts the contract-linkage name in `context.tail_check_name` (see §2 capture-shape note and §5.1 `TailCheckResult.tail_check_name`, which copies `TailCheckSpec.name`; `Contract.name` cross-references the same `[[tail_check]].name` per §5.3). An earlier draft of this step said `rule_name == contract.name`; that field is `None` on the shipped producer record, so a consumer-block keyed on it would never match and would silently fail-open. Because `tail_check_name` is nested inside `context`, the runtime filters `skill_id == producer` (the audit query's top-level filter) and matches `context.tail_check_name` in the consumer.
3. If the most recent result is `tail-check-fail`: exit 1 BLOCK, stderr message:

   ```
   gvm-hooks: cannot run skill <consumer> — upstream skill <producer> last produced
              artefact <artefact> with a failing tail-check (<contract.name>) at <ts>.
              Either re-run <producer> until tail-check passes, or override with:
                python -m gvm_hooks accept-stale <contract.name>
              (the override marks the next consumer run as proceeding-with-stale-upstream
              and writes an audit record so the decision is reviewable).
   ```

4. If `tail-check-pass`: proceed to stage 4.
5. If no tail-check result exists yet for this contract, **wait for the producer** before deciding (DR4-C14 — closes the concurrent-dispatch silent-failure mode). The polling-wait algorithm is implemented in `gvm_hooks/_polling.py` and proceeds as follows:
   1. Poll the audit log on a configurable cadence. **The canonical default values + operator-facing key names are defined ONCE in `runtime-substrate.md` ADR-RT-008b under the `[contracts]` config table** (shared rule 29); `_polling.py` imports the same constants via `gvm_hooks.config`. Do NOT restate the numeric defaults here. Each poll iteration also performs a lock-free existence check for the consumer's `accept-stale` override file (`accept-stale-overrides.json`); the existence check requires no lock because the CLI's atomic rename (LOCK_EX inside `_contracts.py`) makes the file visible atomically — a check that observes the file is guaranteed to observe a fully-written file, never a partial state. If observed during the wait, the loop exits immediately by consuming the override (which acquires the exclusive lock at that point, per ADR-CS-003) and emitting `proceeding-with-stale-upstream`. The operator's mid-wait CLI action takes effect within one poll iteration rather than waiting for the deadline. The lock-ordering invariant (runtime-substrate ADR-RT-006) is preserved: the existence check holds no lock; the consume-and-remove acquires the contract-registry lock (position 1) within the polling loop, which is acceptable because the audit LOCK_SH is not held during the existence check (it is acquired per iteration and released between iterations). DR7-D-04.
   2. Each poll reads only records appended since the previous poll's high-water-mark `monotonic_ns`, via the audit reader's incremental-seek API. Cost is bounded.
   3. **Producer-busy distinction (DR5-I12):** at the first hook fire of every producing skill's session, the producer writes a session-started audit record carrying `predicate_context.producer_session_started = true` and the producer's `skill_id`. The consumer's polling loop distinguishes:
      - **No record at all** for `(producer skill_id, contract.name)` → genuinely first-run; timeout to `tail-check-not-yet-run` is correct.
      - **`producer_session_started` record present but no `tail-check-pass`/`tail-check-fail` yet** → producer is mid-session. Consumer EXTENDS its poll deadline by a configurable busy-producer extension (default in the tens-of-seconds range). At second timeout, audit `outcome=tail-check-not-yet-run` AND stderr-warn that the producer was busy.
   4. Decision outcomes:
      - Producer's `tail-check-pass` record appears within deadline → consumer proceeds normally.
      - Producer's `tail-check-fail` record appears → BLOCK per step 3 (or consume `accept-stale` override per step 4).
      - Deadline elapses with no producer record → first-run tolerance fires: audit `outcome=tail-check-not-yet-run`, consumer proceeds. This preserves the original behaviour for genuinely-first-run cases (CI startup, new pipeline installation) while closing the concurrent-execution gap for the common case.

   **GE-N1 latency carve-out (DR5-C9):** when the polling-wait is active (consumer in stage 3 awaiting upstream producer), the GE-N1 200ms p95 budget is SUSPENDED for that fire. The upper bound is the sum of the wait deadline and the busy-producer extension. This is documented in architecture-overview §5 QA scenarios as an explicit exception. Trade-off: the consumer is already paused waiting on a contract, so cross-skill enforcement (correctness) wins over single-fire latency (responsiveness) when the two conflict.

   **Why polling, not subscription:** the audit log is the single source of truth. A separate IPC channel would duplicate state and create a second consistency surface. The chosen poll cadence is well under the human-perception threshold for cross-skill latency.

   **Disable via CLI:** `gvm-hooks accept-stale <contract.name>` works the same as for `tail-check-fail` — the override marker pre-consumes the wait and proceeds immediately.

**The `accept-stale` override** is a per-contract CLI flag that writes a single-use marker into the registry (`~/.claude/gvm/accept-stale-overrides.json`). Marker shape is defined canonically in §5.1 `AcceptStaleOverride` (fields: `contract_name`, `captured_at`, `expires_at`). It is consumed by the next consumer run OR auto-purged at `expires_at` (default 24h), whichever comes first. This makes overrides explicit, audit-trail visible, AND time-bounded (no silent permanent-allow path — DR6-C13).

**Consequences:** New audit `outcome` values added by this spec — `tail-check-pass`, `tail-check-fail`, `tail-check-not-yet-run`, `proceeding-with-stale-upstream` (4 values) — extending the audit-record enum. **The canonical count and full enumeration live in `cross-cutting.md §4.4 KNOWN_OUTCOMES`** (shared rule 29 — never restate the count here; consumers import from there). The override mechanism is the explicit-decision surface; it does NOT silently allow stale upstreams (matches the no-silent-failures posture from R1).

---

### ADR-CS-005 — Module layout extension

**Status:** Accepted

Extends ADR-RT-013 module layout. New modules under `src/gvm_hooks/`:

| Module | Responsibility |
|---|---|
| `_contracts.py` | `contract-registry.toml` read + cache (ADR-CS-003); concurrency primitives. |
| `_tail_check.py` | tail-check execution at Stop (ADR-CS-002). |
| `_polling.py` | consumer-side polling-wait state machine + config defaults (ADR-CS-004). |
| `_assertions/__init__.py` | registry mapping assertion-type → module. |
| `_assertions/file_line_count.py` | `file-line-count` assertion. |
| `_assertions/content_shape.py` | `content-shape` assertion (may share helpers with the predicate of the same name). |
| `_assertions/paired_files.py` | `paired-files` assertion. |
| `_baselines.py` | baseline-state capture, read, and cleanup (ADR-CS-002b). |

New CLI subcommands:
- `accept-stale <contract_name>` — one-shot override (ADR-CS-004)
- `baselines clean --older-than <duration>` — operator hygiene (ADR-CS-002b)
- `contracts list` — print the registry contents
- `contracts validate` — author-time check that the registry is well-formed

---

### ADR-CS-006 — Audit record outcome enum extension

**Status:** Accepted (extends ADR-OB-001)

Adds four new `outcome` values to the audit-record enum. The canonical enumeration + total count lives in **`cross-cutting.md §4.4 KNOWN_OUTCOMES`** (shared rule 29); this ADR adds entries and defers the count to that section.

| `outcome` | When | Exit code |
|---|---|---|
| `tail-check-pass` | Stop fire; tail-check assertion passed | 0 |
| `tail-check-fail` | Stop fire; tail-check assertion failed | 1 (per GE-29: the producer's run completes but the artefact is marked not-trusted) |
| `tail-check-not-yet-run` | Consumer skill fires but upstream has not yet run a tail-check for this contract | 0 (first-run tolerance) |
| `proceeding-with-stale-upstream` | Consumer ran after consuming an `accept-stale` override marker (ADR-CS-004) | 0 |
| `producer-session-started` | First hook fire of a producing skill's session — the busy-producer liveness signal (ADR-CS-007, GE-36) | 0 (informational; never blocks the fire) |

These extend ADR-OB-001's enum and are added to `cross-cutting.md §4.4 KNOWN_OUTCOMES`. The new values are recognised by `verify_tail` step 7 (shape validation includes outcome enum check). (`producer-session-started` was added by ADR-CS-007 / GE-36 after the original four.)

---

### ADR-CS-007 — Producer-side `producer-session-started` emission (busy-producer distinction)

**Status:** Accepted (resolves GE-36; supplies the producer half of ADR-CS-004 step 5.3)

**Context:** ADR-CS-004 step 5.3 (DR5-I12) specifies the *consumer* behaviour for a producer that is mid-session — extend the poll deadline by `wait_extend_for_busy_producer_ms` rather than time out to `tail-check-not-yet-run`. That distinction depends on a producer-side liveness signal that no chunk has yet emitted: P7-C10b shipped the consumer-block basic polling (GE-31) and left `wait_extend_for_busy_producer_ms` validated-but-inert (the key is range-checked in `config.ContractsConfig` but no code reads it; see `build/handovers/P7-C10b.md`). Without the producer signal the consumer cannot tell "producer never ran this session" (proceed under first-run tolerance) from "producer is running right now but has not finished its tail-check" (wait longer). GE-36 closes that gap. This is the new producer-side deliverable; the consumer side is already designed in ADR-CS-004.

**Decision:**

1. **Who emits.** Only a skill that appears as a `producer` for at least one contract in the registry (ADR-CS-003) emits the signal. Non-producer skills do not — this bounds the emission to the skills a consumer-block could ever wait on. Producer-membership is read from the stage-0 contract registry already loaded into the dispatch plan (P7-C10b), so no extra read is introduced.

2. **When emitted.** At the **first hook fire of the producer's session**, mirroring the once-per-session baseline-capture seam (ADR-CS-002b / P7-C09 `runtime._maybe_capture_baselines`). The emission is co-located with that seam so there is a single first-fire detection point per session.

3. **Once-per-session guard (session-sentinel file).** A per-session sentinel marks "already emitted", so the record is written exactly once even though the dispatcher fires many times per session (acceptance: TC-GE-36-05). The sentinel path and shape:

   | Aspect | Value |
   |---|---|
   | Path | `~/.claude/gvm/sessions/<skill_id>-<session_id>.started` (resolver default; env override `GVM_SESSIONS_DIR`, sibling of `GVM_ACCEPT_STALE_OVERRIDES_PATH`) |
   | Shape | small JSON: `skill_id`, `session_id`, `captured_at` (ISO-8601 UTC) — same envelope discipline as `BaselineFile` (§5.1) |
   | Write | atomic temp-sibling + atomic rename, once per session |
   | Guard | first fire observes the sentinel absent → emit the audit record, then create the sentinel; subsequent fires observe it present → skip. Mirrors P7-C09's `baselines.read() is None` guard, generalised from growth-assertion skills to all registry producers (the baseline file only exists for skills declaring growth-style tail-checks, so it cannot be the guard for producers in general). |
   | Cleanup | deleted at Stop after tail-checks have read what they need, alongside the baseline file; `gvm-hooks baselines clean --older-than <dur>` also prunes stale sentinels (re-purposed cleaner, same as the sessions registry in ADR-RT-009). |

4. **Record shape.** A normal audit record with `outcome = producer-session-started` (exit 0, informational — it never blocks a fire), top-level `skill_id` = the producer, and `predicate_context.producer_session_started = true`. The new outcome value is added to the canonical set in **`cross-cutting.md §4.4 KNOWN_OUTCOMES`** (shared rule 29) and to ADR-CS-006's table. Emitting it never changes the fire's own block/warn/allow verdict — it is an additive informational record on the same fire (ADR-RT-011 one-record-per-rule is preserved: this is a runtime-emitted record, not a rule evaluation, carrying its own outcome).

5. **Consumer matching rule (refines ADR-CS-004 step 5.3).** During the polling-wait, the consumer classifies the producer as **busy** for a contract iff the producer's most-recent `producer-session-started` record appears **later in the audit log** than its most-recent terminal tail-check (`tail-check-pass` / `tail-check-fail`) whose `context.tail_check_name == contract.name` — i.e. the producer opened a session it has not yet closed with a terminal tail-check. Ordering is by audit-log append position (the polling loop's existing `monotonic_ns` high-water-mark, ADR-CS-004 step 5.2), NOT wall-clock — determinism (GE-N2) is preserved, no clock comparison is introduced. Three cases:
   - **No `producer-session-started` at all** → not busy; basic first-run tolerance applies unchanged (timeout → `tail-check-not-yet-run`, no extension).
   - **`producer-session-started` later than the last terminal tail-check** → busy; extend the deadline once by `wait_extend_for_busy_producer_ms`.
   - **A terminal tail-check later than the last `producer-session-started`** → the session already closed; treat by its terminal outcome (pass → proceed, fail → block per step 3).

   At the extended deadline with still no terminal tail-check, the consumer audits `outcome = tail-check-not-yet-run` AND emits a producer-busy warning to stderr (naming the upstream skill), then applies the GE-31 fail-closed disposition (TC-GE-36-04).

6. **Lock ordering.** The sentinel file sits **outside** the three ordered resources (contract-registry → registry → audit, ADR-RT-006), exactly like the `accept-stale` override store (P7-C10b): its atomic write acquires no ordered lock and must not nest inside the registry/audit lock window. The `producer-session-started` audit append uses the normal audit writer (ordered-resource position 3).

**Consequences:** One new `outcome` value (`producer-session-started`) added to `cross-cutting.md §4.4` (shared rule 29 — never restate the count here). A new sessions-sentinel directory under `~/.claude/gvm/sessions/`, cleaned at Stop and by the existing `baselines clean` cleaner. The producer emission is additive and never alters a fire's verdict, so it cannot regress the producer's own enforcement. The `wait_extend_for_busy_producer_ms` config key (already validated since P7-C10b) becomes consumed. GE-N1: the producer emission is a once-per-session O(1) sentinel-stat + one audit append on the first fire only; it stays inside the 200 ms budget (it is not the polling-wait, which is the documented carve-out).

---

## 4. Component Design

### 4.1 Tail-check execution flow

```
Stop hook fires
       │
       ▼
runtime.dispatch enters stage 5 (rules evaluation as usual)
       │
       ▼
After all rules evaluated, tail_check.run_all(manifest, event, baselines) is invoked
       │
       ▼
For each [[tail_check]] in manifest:
   ├── load assertions.<type> module
   ├── read baseline from baselines.json
   ├── call evaluate(event, config, baseline_state[, artefact=...])
   └── append audit record (outcome=tail-check-pass | tail-check-fail)
       │
       ▼
Determine exit code: 0 if all pass, 1 if any fail
       │
       ▼
baselines.cleanup(skill_id, session_id)   # remove the session's baseline file
                                          # WRAPPED IN try/finally (DR4-I10): even if any tail-check
                                          # assertion raises, cleanup still runs. Pattern:
                                          #   try: results = run_all(...)
                                          #   finally: baselines.cleanup(...)
                                          # If cleanup itself raises (rare — file already gone), log a
                                          # stderr warning but do NOT propagate; the cleanup is
                                          # best-effort, and `baselines clean --older-than 7d` is the
                                          # operator's safety net for orphaned files.
       │
       ▼
emit_decision (stage 6 standard path)
```

### 4.2 Consumer-block flow (extends stage 3)

```
Stage 3 enters: load registry, look up current skill_id
       │
       ▼
For each contract where current skill is in consumers:
   ├── identify producer
   ├── audit.query for most-recent tail-check outcome by (producer, contract.name)
   ├── if outcome == tail-check-fail:
   │       check accept-stale override
   │       if present: consume the override (delete), audit "proceeding-with-stale-upstream", continue
   │       if absent: BLOCK, exit 1
   ├── if outcome == tail-check-pass: continue
   └── if no terminal tail-check yet:
           run polling-wait (ADR-CS-004 step 5; GE-N1 budget suspended)
           ├── producer's tail-check-pass appears → continue
           ├── producer's tail-check-fail appears → recurse into the fail branch above
           ├── accept-stale override appears mid-wait → consume + continue
           ├── busy producer (producer-session-started later than last terminal
           │      tail-check; ADR-CS-007) → extend deadline once by
           │      wait_extend_for_busy_producer_ms
           │        ├── terminal tail-check appears within extension → handle as above
           │        └── extension elapses → audit "tail-check-not-yet-run"
           │               + stderr producer-busy warning → fail-closed (GE-31)
           └── deadline elapses, no producer-session-started → audit
                  "tail-check-not-yet-run", continue (first-run tolerance)
       │
       ▼
proceed to stage 4 (normal manifest load)
```

---

## 5. API Boundary Contracts

### 5.1 Domain types

The implementation declares immutable value types for each contract shape below. Concrete declarations: `AssertionResult` lives in `gvm_hooks/_types.py` (alongside `PredicateResult` and `CanonicalEvent`); `TailCheckResult`, `Contract`, and `ContractRegistry` live in `gvm_hooks/_tail_check.py` and `gvm_hooks/_contracts.py`. `AssertionResult` is placed in `_types.py` rather than `_tail_check.py` to avoid a circular import — assertion modules construct `AssertionResult`, so the type must be importable without dragging the `_tail_check.py` orchestrator (which itself imports the assertions package) into every assertion module. This spec describes the field-level contract only.

**`AssertionSpec`** — parsed from `[[tail_check]].assertion`:

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `type` | string | no | One of `file-line-count`, `content-shape`, `paired-files`, or `custom:<dotted.path>`. |
| `config` | mapping | no | Type-specific config; validated by the assertion module's `validate_config`. |

**`TailCheckSpec`** — one per `[[tail_check]]` block; added as a field on `RuleManifest` (cross-cutting.md §4.1):

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `name` | string | no | Unique within manifest; reported in audit and status. |
| `artefact` | path | no | Relative-to-cwd path of the artefact whose contract is asserted. |
| `description` | string | yes | Human-readable explanation. |
| `assertion` | `AssertionSpec` | no | The assertion to evaluate at Stop. |

**`AssertionResult`** — returned by an assertion module's `evaluate`:

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `passed` | bool | no | Whether the assertion held. |
| `reason` | string | no | Human-readable explanation; surfaced in audit `reason`. |
| `observed` | mapping | yes (defaults empty) | Structured observations (e.g. before/after line counts). |

**`TailCheckResult`** — one per `[[tail_check]]`, produced by lifting `AssertionResult`:

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `tail_check_name` | string | no | Copy of `TailCheckSpec.name`. |
| `artefact` | path | no | Copy of `TailCheckSpec.artefact`. |
| `passed` | bool | no | Copy of `AssertionResult.passed`. |
| `reason` | string | no | Copy of `AssertionResult.reason`. |
| `observed` | mapping | yes (defaults empty) | Copied verbatim from `AssertionResult.observed`. **Optionality matches `AssertionResult.observed`**: when the source returns no observed mapping, the lift produces `observed={}` (never `None`). DR6-C13. |

**`BaselineFile`** — top-level wire format of `~/.claude/gvm/baselines/<skill_id>-<session_id>.json` (DR3-C10 / DR4-C16 / DR6-C5):

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `session_id` | string | no | Session identity. |
| `skill_id` | string | no | Producer skill. |
| `captured_at` | string | no | ISO-8601 UTC, millisecond precision, suffixed `Z`; matches `AuditRecord.ts` pattern. Per-file (the session-start anchor used by `baseline="session_start"` assertions). |
| `baselines` | mapping (POSIX-form relative path → `BaselineState`) | no | Per-artefact recorded state. |

**`BaselineState`** — per-artefact entry inside `BaselineFile.baselines`. Distinct type from the file header so the "file did not exist at baseline" case has a clean representation:

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `existed` | bool | no | `True` iff the artefact existed at baseline-capture time. When `False`, `line_count` and `file_hash` are `None`. |
| `line_count` | int \| None | no | Recorded line count; `None` when `existed=False`. |
| `file_hash` | string \| None | no | sha256 hex; `None` when `existed=False`. |

**Baseline capture scope (P7-C08 correction):** `runtime._maybe_capture_baselines` captures one `BaselineState` per `TailCheckSpec.artefact` at first-PreToolUse — it does NOT expand assertion-config glob keys (`primary_glob`, `path*`). An earlier draft of this section claimed `_baselines.py` expanded config glob keys at capture; that was never implemented, and no shipped assertion needs it. `paired-files` (the only assertion with a config glob) is **stateless** — it globs the project root at Stop and stats the current files, so it requires no pre-captured glob expansion. If a future growth-style assertion needs per-match baselines, the capture artefact list (`runtime._maybe_capture_baselines`) is the single extension point.

**Baseline absent at Stop (Stop-only skills):** if a skill's first hook fire is a `Stop` event (no PreToolUse fires preceded it) AND the manifest declares `[[tail_check]]` blocks that require a baseline (`file-line-count` with `baseline="session_start"`), the runtime rejects this at manifest-load time (stage 4) with a `ConfigError`: "manifest declares growth-style tail-check `<name>` but no PreToolUse rule precedes it; baseline cannot be captured." This is a fail-fast configuration check, not a runtime fallback (per ADR-RT-010 fail-fast discipline). `content-shape` and `paired-files` are stateless and exempt from this check (P7-C08).

**`AcceptStaleOverride`** — single-use marker; consumed and removed on the next consumer run that observes a matching upstream failure (DR5-C11):

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `contract_name` | string | no | The `Contract.name` being overridden. |
| `captured_at` | string | no | ISO-8601 UTC of when the practitioner ran `accept-stale`. |
| `expires_at` | string | yes (default: 24h after `captured_at`) | ISO-8601 UTC deadline. Override is single-use AND time-bounded — consumed on the first matching consumer fire OR auto-purged after `expires_at`, whichever comes first. This replaces the prior `expires_after_session_id` field which created a silent-permanent-allow path when no consumer ran (DR6-C13). The `gvm-hooks status` CLI surfaces overrides whose `expires_at` is approaching as a degradation signal. |

**Baseline-key path normalisation (DR5-I9):** the baselines mapping passed to the tail-check runner and to assertion modules uses POSIX-form relative-path keys derived from each `TailCheckSpec.artefact`. The writer normalises before insert; readers normalise before lookup. Absolute paths MUST NOT be used as keys (the same artefact must hash identically regardless of cwd absolutisation). Normalisation is performed inside `_baselines.py`; callers receive an already-normalised mapping.

### 5.2 Tail-check runner contract

`gvm_hooks/_tail_check.py` exposes a `run_all` entry point that, given the current `RuleManifest`, the canonical hook `event`, and the session's `BaselineFile.baselines` mapping, evaluates every `TailCheckSpec` in `manifest.tail_checks` and returns one `TailCheckResult` per check.

**Dispatch rule (handles the `paired-files` signature exception):** for each spec, `run_all` loads the named assertion module and inspects its `evaluate` signature via `inspect.signature`. Assertion modules declare their baseline-shape requirement via a module-level constant `BASELINE_SHAPE: Literal["single", "full-mapping"]`. The dispatcher passes:

- `BASELINE_SHAPE = "single"` (the default for `file-line-count`, `content-shape`, and the custom-predicate convention) → `evaluate(event, config, baseline_state, *, artefact: Path)` with a single `BaselineState` looked up by the spec's normalised `artefact` path. The keyword-only `artefact: Path` parameter is detected by the dispatcher via `inspect.signature` and supplied for assertions that need to read the artefact's current content at Stop (`content-shape`; `file-line-count` if it computes the current line count rather than relying solely on `baseline_state.line_count`). `BaselineState` intentionally carries only `existed` / `line_count` / `file_hash` — not the path — so assertions that need the path receive it as a kwarg. Modules whose `evaluate` does not declare `artefact` (signature contains only the three positional parameters) are dispatched without the kwarg; modules that declare it receive it.
- `BASELINE_SHAPE = "full-mapping"` (used by `paired_files.py`) → `evaluate(event, config, baselines, *, project_root: Path)` with the entire `Mapping[str, BaselineState]` — POSIX-form relative-path string keys per the DR5-I9 normalisation rule (§5.1 above) — PLUS the keyword-only `project_root` (amended 2026-06-02, P7-C08). `paired-files` globs `project_root` at Stop and stats the current files, so it is anchored to `project_root` (already a `_dispatch` parameter) rather than `Path.cwd()`. The `baselines` mapping is passed for diagnostic `observed` context only; the pass/fail decision reads the current filesystem, not `baselines`. `paired_files` is the sole full-mapping module, so `project_root` is passed unconditionally (no `inspect.signature` gating, unlike the single-shape `artefact` kwarg).

Each call's return is a `AssertionResult`; the dispatcher lifts it to `TailCheckResult` (per §5.1 lift rule), preserving `observed` (defaulting to `{}` when source omits it).

### 5.3 Contract-registry contract

`gvm_hooks/_contracts.py` exposes a loader that reads `~/.claude/gvm/contract-registry.toml` (path overridable for tests) and returns a `ContractRegistry` value. The registry exposes:

| Member | Purpose |
|---|---|
| `schema_version` | Integer; currently `1`. |
| `contracts` | Immutable sequence of `Contract` values. |
| `for_consumer(skill_id)` | All contracts where `skill_id` appears in `consumers`. |
| `for_producer(skill_id)` | All contracts where `skill_id` equals `producer`. |
| `for_artefact(path)` | Optional contract whose `artefact` matches `path` (POSIX-form relative). Returns `None` if no contract owns the path. **Both sides are normalised before comparison** — the caller's argument and the registry entry's `artefact` field are run through `_baselines.py`'s POSIX-form normaliser (forward slashes, no trailing slash, case-preserving on POSIX, case-insensitive on Windows) before lookup. Windows builders writing the registry with backslashes do not cause silent lookup-miss. DR6-C9 + DR7-NEW-B-06. |

**`Contract`** — one entry in the registry (canonical field-level definition; DR7-CF-5):

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `name` | string | no | Unique contract identifier; cross-referenced from `[[tail_check]].name` declarations. |
| `producer` | string | no | `skill_id` of the producing skill. |
| `artefact` | path (POSIX-form relative) | no | Path of the artefact produced. Normalised before storage. |
| `consumers` | tuple of string | no | Tuple of `skill_id` strings that consume this artefact. |
| `description` | string | yes | Human-readable explanation. |

**`ContractRegistry`** — value type returned by `gvm_hooks/_contracts.py`'s loader. Field-level definition (DR7-CF-5):

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `schema_version` | int | no | Currently `1`. |
| `contracts` | tuple of `Contract` | no | All registered contracts. |

Plus the API methods (read-only access to the contract set) listed above.

---

## 6. Integration Points

| With | Direction | Mechanism |
|---|---|---|
| `rule-authoring.md` (manifest) | inbound | `[[tail_check]]` blocks parsed by extended manifest schema validator |
| `runtime-substrate.md` (dispatch) | inbound | stage 3 consults consumer-block; stage 5+ runs tail_check.run_all |
| `observability.md` (audit) | outbound | this domain's `outcome` values (ADR-CS-006 + ADR-CS-007, canonical set in `cross-cutting.md §4.4`) appended via audit.writer.append |
| Operator | inbound (file edit) | `~/.claude/gvm/contract-registry.toml`; `accept-stale` CLI |

---

## 7. Error Handling & Edge Cases

| Scenario | Behaviour |
|---|---|
| Manifest has `[[tail_check]]` but no Stop event ever fires (e.g., session crash) | Baseline file remains; orphaned. Cleaned by `baselines clean --older-than 7d`. |
| Contract registry missing | exit 0 with audit `outcome=tail-check-not-yet-run` (the framework ships with a default registry; truly missing means the operator deleted it — treated as "no cross-skill enforcement configured") |
| Contract registry malformed (TOML parse error) | exit 1 BLOCK at first hook fire of session; same posture as malformed manifest (ADR-RT-010) |
| Tail-check assertion type unknown | rejected at manifest load (stage 4) — same posture as unknown predicate type |
| Consumer skill runs but producer has never run | audit `tail-check-not-yet-run`; consumer proceeds (first-run tolerance) |
| Override `accept-stale` exists but consumer never runs | Override auto-purges at `expires_at` (default 24h after creation per §5.1); `gvm-hooks status` surfaces approaching expiries. No silent permanent-allow path. |

---

## 8. Testing Strategy

| Concern | Tests |
|---|---|
| Tail-check declaration parses | TC-GE-28-* |
| Tail-check executes at Stop and produces audit record | TC-GE-28-* + TC-GE-29-* |
| `tail-check-fail` outcome recorded | TC-GE-29-* |
| Contract registry parses | TC-GE-30-* |
| Consumer blocks when upstream tail-check failed | TC-GE-31-* |
| `accept-stale` override consumed once | TC-GE-31-* |
| First-run tolerance (no prior tail-check) | TC-GE-31-* |
| Producer emits `producer-session-started` once per session on first hook fire | TC-GE-36-05 |
| Busy producer (session-started, no terminal tail-check) extends the consumer wait | TC-GE-36-01, TC-GE-36-02 |
| Absent producer falls back to first-run tolerance, no extension | TC-GE-36-03 |
| Extension elapses → `tail-check-not-yet-run` + producer-busy stderr + fail-closed | TC-GE-36-04 |
| Busy-producer wait bounded by `wait_timeout_ms + wait_extend_for_busy_producer_ms` | TC-GE-36-06 |

---

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-06-04 | **ADR-CS-007 added — producer-side `producer-session-started` emission (resolves GE-36, the busy-producer remainder of GE-31).** Supplies the producer half of ADR-CS-004 step 5.3, which P7-C10b left unimplemented (consumer basic-polling shipped; `wait_extend_for_busy_producer_ms` validated-but-inert). Decisions: (a) only registry `producer` skills emit, read from the stage-0 contract registry already on the dispatch plan — bounds the cost; (b) once-per-session **session-sentinel file** `~/.claude/gvm/sessions/<skill_id>-<session_id>.started` (env `GVM_SESSIONS_DIR`) co-located with the P7-C09 baseline-capture first-fire seam, generalising the `baselines.read() is None` guard to all producers (baseline files only exist for growth-assertion skills) — chosen over an audit-log self-query (per-fire scan cost) and over wiring the not-yet-built sessions-registry insert (DR6-C6 scope creep); (c) record shape `outcome=producer-session-started` (exit 0, informational, never blocks the fire) + `predicate_context.producer_session_started=true` + producer `skill_id`; (d) consumer **busy** classification = most-recent `producer-session-started` appears later in the audit log than the most-recent terminal tail-check for the contract (log-order, not wall-clock — GE-N2 determinism preserved); (e) sentinel sits outside the three ordered locks (ADR-RT-006), like the accept-stale override store. Extends ADR-CS-006 (+1 outcome) and `cross-cutting.md §4.4 KNOWN_OUTCOMES`; §4.2 flow + §8 testing updated (TC-GE-36-01..06). Companion edits: `cross-cutting.md §4.4`, `runtime-substrate.md` ADR-RT-008b (`wait_extend_for_busy_producer_ms` now consumed), `implementation-guide.md` (P7-C10c ready + wiring-matrix producer row). | GE-36 promoted to `requirements.md` 2026-06-04 (P7-C10c, per shared rule 27) → `/gvm-test-cases` (TC-GE-36-01..06) → this `/gvm-tech-spec` row. The consumer side was already designed (ADR-CS-004 step 5.3 / DR5-I12); the gap was the producer-side liveness signal that no chunk emitted. Scoped update over full regeneration (user decision 2026-06-04) — GE-36 is a bounded extension of an approved design. |
| 2026-05-14 | Initial draft | Closes DR3-C7 — GE-28/29/30/31 had no substantive spec coverage prior to this. Promoted from one-paragraph architecture-overview §3 to a full domain spec. |
| 2026-05-25 | §5.1 declarations-location amendment + §5.2 `BASELINE_SHAPE = "single"` signature extension | Surfaced by P7-C07 (`assertions/content_shape`). (a) `AssertionResult` lives in `gvm_hooks/_types.py` rather than `gvm_hooks/_tail_check.py` to avoid a circular import (assertion modules construct `AssertionResult`; placing it in the orchestrator module would force every assertion to depend on the orchestrator). (b) The "single" baseline-shape signature is extended to `evaluate(event, config, baseline_state, *, artefact: Path)`; the keyword-only `artefact` is discovered by the dispatcher via `inspect.signature` (the mechanism §5.2 already mandated for the `paired-files` exception) and supplied to assertions that need to read the artefact's current content. `BaselineState` carries `existed`/`line_count`/`file_hash` but not the path, so a kwarg is the minimal extension. Both amendments are text-only; no design churn. |
| 2026-06-03 | **ADR-CS-004 consumer-block DECISION CORE shipped (P7-C10a, GE-31).** Implemented `gvm_hooks/consumer_block.py`: `AcceptStaleOverride` value type (§5.1); `ContractOutcome`/`ContractDecision`/`ConsumerBlockDecision` result types; pure `decide()` (the four ADR-CS-004 terminal cases + block-if-ANY); `most_recent_tail_check_outcome` (audit query via `iter_records`, `acquire_lock=True`, last terminal record wins); override-store `load_overrides`/`find_override`/`consume_override` (flock LOCK_EX + re-stat-after-lock TOCTOU defence + atomic rename). Added `_paths.default_accept_stale_overrides_path()` (`GVM_ACCEPT_STALE_OVERRIDES_PATH`). **Deliberately EXCLUDES** the live dispatch stage-3 wiring, the `_polling.py` wait state machine, and the `accept-stale` CLI — all deferred to **P7-C10b** (the loader-vs-wiring split mirrors P7-C04). Decisions recorded against the spec: (a) **module named `consumer_block.py` not ADR-CS-005's `_contracts.py`** — same de-facto no-underscore sibling convention as `contracts.py`; consumer-block is a distinct responsibility from the registry loader; (b) override-store envelope `{"schema_version":1,"overrides":[<AcceptStaleOverride>...]}` (§5.1 defines only the marker; absent file → empty, mirrors P7-C04); (c) **malformed override store → fail-safe DENY + loud stderr warning** (never silently GRANTs — the override only relaxes a block, so denying keeps the gate closed); (d) uncomputable override expiry → DENY (closes the DR6-C13 silent-permanent-allow hole even for a malformed timestamp); (e) `evaluate()` is READ-ONLY (reports `PROCEED_STALE_OVERRIDE` but does not consume — consumption is the wiring chunk's job at the actual proceed point). Code-review converged pass_log [(1,3),(2,0)]. **Follow-up fix (commit ff2b438, while scoping P7-C10b — Finding A):** `most_recent_tail_check_outcome` had keyed on the top-level `rule_name` field, but the shipped producer writes `rule_name = None` and the linkage name in `context.tail_check_name`; the query now filters `skill_id` + matches `context.tail_check_name` (see §4.2 step 2 correction). Test fixtures were corrected from the mental-model shape to the real producer record shape (a TDD-3 realistic-fixture miss). | The decision logic is fully testable in isolation; the blocking gate in the dispatch hot path is a deliberate runtime-behaviour change reserved for P7-C10b. The `_polling.py` state machine, stage-3 wiring, and `accept-stale` CLI remain for P7-C10b. |
| 2026-06-03 | **§5.3 contract-registry loader shipped (P7-C04, GE-30).** Implemented `gvm_hooks/contracts.py` per §5.3: `Contract` + `ContractRegistry` value types, `load()` (shared-flock'd `tomllib` read, `for_consumer`/`for_producer`/`for_artefact`). Decisions recorded against the spec: (a) module named `contracts.py` not `_contracts.py` — matches the de-facto sibling convention (`tail_check.py`/`baselines.py`/`manifest.py`; the spec's `_*` prefix was never followed) and the wiring matrix `gvm_hooks.contracts.load`; (b) absent registry → empty `ContractRegistry(schema_version=1, contracts=())` — a benign lookup default, NOT an enforcement bypass (the fail-closed gate is P7-C10); (c) duplicate contract `name` rejected at load (enforces the §5.3 "unique" guarantee); (d) `schema_version` excludes `bool` (a `True` value must not load as version 1); (e) reused `RegistryCorruptError` (its docstring already named `contract-registry.toml`). Code-review converged pass_log [(1,3),(2,2),(3,0)]. | Spec §5.3 was implementable as written; these are the boundary decisions the field-level table left open. The default-registry shipping, `contracts list/validate` CLI, and dispatch wiring remain for P7-C10 / follow-on chunks. |
| 2026-06-02 | **§5 paired-files row + §5.1 capture-scope note + §5.1 baseline-absent note + §5.2 full-mapping signature — paired-files reads the current FS at Stop (stateless).** §5 row: glob `primary_glob` under project root, assert each primary + derived pair (`with_suffix(pair_suffix)`) exist + non-empty, zero-match fail-closed. §5.1 capture note rewritten: capture stores one `BaselineState` per `TailCheckSpec.artefact` only — config glob keys are NOT expanded at capture (the earlier claim was never implemented). §5.1 baseline-absent note: paired-files removed from the baseline-required list (stateless). §5.2 full-mapping signature gains keyword-only `project_root: Path`. Code: `manifest._GROWTH_STYLE_ASSERTION_TYPES` drops `paired-files`; `tail_check._dispatch` full-mapping branch threads `project_root`. | Surfaced by P7-C08 (`assertions/paired_files`). The §5.1 draft assumed `_baselines.py` expanded `primary_glob` at capture so the assertion could read `baselines`; `runtime._maybe_capture_baselines` never did this (captures only `spec.artefact`), so the baseline data the assertion was specified to read never existed. User-approved resolution (2026-06-02): read the current filesystem at Stop. Anchoring to `project_root` (not `Path.cwd()`) avoids working-directory global state (McConnell). | Surfaced by code-review-012 (P7-C09 third pass; 2-panel confirmed: Contracts + Naming). The §5.1 DR5-I9 path-normalisation rule already mandates POSIX-form relative-path **string** keys (writer normalises before insert, readers normalise before lookup); the §5.1 paired-files row and §5.2 full-mapping rule contradicted that with `Mapping[Path, ...]`. Implementation has always used `Mapping[str, BaselineState]` (see `baselines.BaselineFile.baselines`, `runtime._run_tail_checks`, `tail_check.run_all`). Spec edit only — no code change. |
