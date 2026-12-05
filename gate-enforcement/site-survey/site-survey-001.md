# Site Survey 001 — `gvm_hooks` Gate-Enforcement Framework

**Date:** 2026-06-04 · **Surveyor:** independent (blind) · **Skill:** /gvm-site-survey · **Scope:** whole `src/gvm_hooks/` package + `tests/` suite

---

## 1. Executive Summary

`gvm_hooks` is a **Claude Code PreToolUse/PostToolUse/Stop hook dispatcher** that mechanically enforces declarative "rules" (TOML manifests) against tool invocations, writes an append-only JSONL audit log of every decision, and fails closed on its own internal errors. The name "gate-enforcement" is accurate: the system's whole job is to turn LLM-judgement gates into mechanical, externally-enforced ones. The code is **Coherent** — a single-mind design (Brooks conceptual integrity) executed consistently across 60 source files / ~18.4k LOC, backed by a 37.3k-LOC / 124-file test suite (≈2:1 test-to-source). Architecture is a clean **8-stage pipeline** over a **parse-don't-validate type boundary** (frozen `@dataclass(slots=True)` value types with `__post_init__` invariants), a **declarative predicate-schema engine**, and a **flock-protected, fsync-durable storage layer**. The dominant risk is not defect density but **scale of accreted in-line review-scar commentary** and a few **deliberately-deferred wiring gaps** (custom predicates, signature conformance, sessions registry) that the code itself flags. Recommended entry point: **`/gvm-tech-spec`** for the next decomposition increment (the platform/decomposition work the project is already tracking), with existing `specs/` + `requirements/` as seed input. For isolated defects, `/gvm-build` is appropriate given the healthy test harness.

> **Scenario badge: COHERENT.** Six dimensions average 4.3/6. No fracture, no migration debris of consequence, no era-bound staleness.

---

## 2. Codebase Profile

| Attribute | Finding |
|---|---|
| Language / runtime | Python ≥3.11, stdlib-only (`dependencies = []` in `pyproject.toml:9`) |
| Build backend | setuptools ≥68, src-layout (`pyproject.toml:1-3,21`) |
| Dev deps | pytest, pytest-timeout, hypothesis (property/stress tests) (`pyproject.toml:11-16`) |
| Source size | 60 `.py` files, ~18,397 LOC under `src/gvm_hooks/` |
| Test size | 124 `.py` files, ~37,334 LOC under `tests/` (76 unit + 44 integration + 2 stress + conftest/helpers) |
| Largest modules | `runtime.py` (1259), `predicates/_shared.py` (1029), `predicates/lint.py` (881), `observability/cli.py` (833), `manifest.py` (704), `__main__.py` (688), `registry.py` (670) |
| Activity | 916 commits, single contributor (Gerard Quinn), ~2.5 months (2026-03-24 → 2026-06-04), active today |
| Change hotspots | `__main__.py` (20 modifying commits), `runtime.py` (18), `manifest.py` (14), `predicates/_shared.py` (10), `observability/cli.py` (10) |
| Type discipline | 53/60 files carry `from __future__ import annotations`; `.mypy_cache` present (mypy in use) |
| Lint | `.ruff_cache` + `.semgrep` present; `noqa: BLE001` used deliberately (2 swallow sites, both at documented fail-closed/fail-open boundaries) |
| Tech-debt markers | 7 real TODO/FIXME (excluding template stubs); markers are mostly forward-dependency notes, not rot |

**Structure (by concern):**

- `_types.py` — canonical frozen dataclass contracts (the type boundary).
- `runtime.py` + `__main__.py` — the 8-stage dispatch pipeline and CLI front door.
- `host_adapter/claude_code.py` — the sole owner of Claude-Code stdin field names (boundary isolation).
- `predicates/` — 10 built-in predicate modules + `_protocol.py` (structural Protocol) + `_shared.py` (declarative schema engine).
- `assertions/` + `tail_check.py` + `baselines.py` — the Stop-event "tail-check" subsystem (cross-skill contracts).
- `audit/` — writer (lock/rotate/verify/fsync), rotate, query, compress, outcomes enum.
- `registry.py`, `config.py`, `manifest.py`, `_global_rules.py` — the three independently-versioned persisted schemas + global-rules tier.
- `observability/` — status/summary/visibility/audit-query CLIs.
- `_platform.py`, `_atomic.py`, `_paths.py`, `_text.py`, `errors.py` — cross-cutting primitives.
- `migrate.py`, `precommit.py`, `new_rule.py`, `contracts.py`, `consumer_block.py`, `outside_roots.py`, `skill_resolution.py` — author-time tooling + cross-skill contract layer.

---

## 3. Architectural Map

**Pattern: layered pipeline + plugin registry + parse-at-boundary.** The spine is `runtime.dispatch(payload_bytes) -> int` (`runtime.py:306`), an explicit 8-stage state machine: load_config (0) → parse_invocation (1) → enabled-roots check (1.5) → resolve_skill (2) → registry lookup/auto-register (3) → load_manifest (4) → select+evaluate (5) → write_audit + emit_decision (6), plus a Stop-only tail-check stage (7) (`runtime.py:321-875`). Stage numbering is documented at the module head and matches the spec ADR anchors.

**Type boundary (Parse, Don't Validate — King; LangSec — Bratus et al.).** `_types.py` defines the entire value vocabulary as `@dataclasses.dataclass(frozen=True, slots=True)` with load-bearing `__post_init__` invariants: `PredicateResult` rejects a passing result without a `pass_kind` (`_types.py:59-73`); `RuleEvaluation` enforces exactly-one-of `{result, error}` (`_types.py:165-171`); `DispatchPlan` rejects null `event`/`config` even on direct construction (`_types.py:188-197`). The host adapter recursively deep-freezes payloads (`dict→MappingProxyType`, `list→tuple`) so no predicate can mutate input another predicate later reads (`host_adapter/claude_code.py:128-155`). Illegal states are made unrepresentable at construction, not re-checked downstream.

> Bratus et al. (LangSec): the recognizer is the spec. `host_adapter.parse` is a complete recognizer — it refuses non-conforming input (`_decode_payload`, `_require_str`, `_require_mapping` at `claude_code.py:206-245`) rather than partially processing it.

**Plugin registry.** `predicates/__init__.py:30-41` is a static dict mapping `predicate.type` strings to modules; each predicate is duck-typed against the `Predicate` Protocol (`predicates/_protocol.py:36-42`) and may be a module OR a class instance. The runtime resolves types through this registry at stage 5 (`runtime.py:222`). Insertion is alphabetical between sentinel markers for conflict-free parallel merges — an intentional convention (`predicates/__init__.py:1-11`).

**Declarative schema engine (DRY — Hunt & Thomas; refactor-away-the-check — Fowler).** Rather than each predicate re-validating config in both `validate_config` and `evaluate` (ADR-CC-006 symmetry), `predicates/_shared.py` encodes the contract once as a `PredicateSchema` of `Axis`/`CrossAxis` tuples; each predicate exports a `SCHEMA` constant and delegates (`artefact_existence.py:60-81,92,161`). The module docstring explicitly records that author discipline alone failed (a pass-2 review found 7 un-reguarded axes) and the engine replaces discipline with construction (`_shared.py:1-35`).

**Data/storage layer (Kleppmann DDIA Ch.7).** Three persisted artefacts (`registered-skills.json`, `config.toml`, `SKILL.rules.toml`) version **independently** (a deliberate anti-coupling decision, restated in `manifest.py:62-64`, `registry.py:49-54`, `config.py:37-40`). The append-only JSONL audit log is the system-of-record. The writer follows a precise concurrency recipe: open `O_RDWR|O_APPEND` → exclusive `flock` with retry (5×, 20ms backoff) → bounded TOCTOU re-stat (cap 3) for rotation races → `verify_tail` integrity scan → write → `fsync` → release (`audit/writer.py:68-137`). `verify_tail` is window-size-independent — a backwards-from-EOF scan that handles records larger than any fixed buffer (`audit/writer.py:165-268`). Atomic config/registry writes use the full durability recipe including parent-directory fsync (`_atomic.py:22-86`). Locking is platform-conditional (POSIX `fcntl.flock` / Windows `msvcrt.locking`), dispatched once at import time, with a documented Windows reader-concurrency degradation (`_platform.py:85-233`).

> Kleppmann (DDIA Ch.7): a rename is not durable until the directory entry is flushed. `_atomic.py:68-85` performs the parent-dir fsync and best-effort-swallows only the post-commit dir-fsync failure — the one place where re-raising would wrongly invite a retry.

**Boundaries & coupling (Newman / Brooks).** Boundaries are clean: the host adapter is the *only* module that knows Claude-Code wire field names (`claude_code.py:1-7`); predicates never import the runtime; the type module has no dependencies on the layers that consume it. Coupling that exists is mostly justified single-sourcing (path resolvers in `_paths.py`, outcome enum in `audit/outcomes.py`, lock-range derived from rotation threshold in `_platform.py:42-46`). `runtime.py` is the integration point and carries the most fan-in by design.

**Conventions.** Consistent throughout: typed exceptions (`errors.py` hierarchy under `GvmError`), discriminating error messages naming `path:field:expected:got`, frozen enums as module-level `frozenset`s, `noqa: BLE001` only at the two genuine fail-closed/fail-open catch-alls, every commit tagged with a chunk ID and Red/Green TDD phase. Error handling is structured and never silently swallowed except at the two documented boundaries (`runtime.py:881-883`, `runtime.py:1207-1210`).

---

## 4. Health Scorecard

| Dimension | Score (1–5) | Evidence |
|---|---|---|
| **Coherence** | 5 | Single 8-stage spine, one type vocabulary, uniform error/enum conventions; reads as one-mind design (`runtime.py`, `_types.py`). |
| **Currency** | 5 | Python 3.11 stdlib-only, `tomllib`, `slots=True` dataclasses, `is_relative_to`, PEP 475-aware locking; no dead deps, no legacy era markers. |
| **Testability** | 5 | ~2:1 test-to-source; 76 unit + 44 integration + 2 stress; property tests (hypothesis); platform code mock-testable from POSIX (`_platform.py:142-149`); pure-function predicates. |
| **Modularity** | 4 | Clean boundaries + plugin registry; but `runtime.py` (1259) and `_shared.py` (1029) are large and carry heavy in-line review history; some long functions in dispatch. |
| **Documentation** | 5 | 10 specs (architecture-overview, cross-cutting, runtime-substrate, rule-authoring, observability, cross-skill-contracts, path-glob-semantics, coverage-audit, implementation-guide, forward-notes), 40-req requirements doc, test-cases, ADR anchors threaded into every module. |
| **Dependency Health** | 5 | Zero runtime dependencies; stdlib-only by design (GE-N3). No supply-chain surface. |
| **Usability** | N/A | CLI/library, no UI. Stated explicitly per survey methodology. |

**Average (six scored): 4.83.**

---

## 5. Diagnosis

**Classification: COHERENT.** The score pattern (five 5s, one 4, no dimension below 4) is the signature of a consistent, well-executed design rather than drift or migration. Supporting evidence:

1. **One conceptual model, enforced structurally.** The parse-at-boundary type layer plus the declarative schema engine mean the design's invariants are carried by types and shared code, not by author vigilance — the textbook Coherent posture (`_types.py`, `_shared.py:1-35`).
2. **Wholesale-replacement discipline, not accretion.** Where the design evolved (P1 spikes → full implementations), modules were *replaced* via Fowler's Replace Algorithm with the old behaviour documented in the new module's docstring (`manifest.py:1-3`, `host_adapter/claude_code.py:9-14`, `audit/writer.py:6-9`). This is the opposite of fracture.
3. **Self-enforcement closure.** The framework dogfoods itself — recent commits add "pytest-after-source-edit" rules to `SKILL.rules.toml` enforcing the project's own TDD on itself (`git log`: `1438265`, `e8e89ba`). It practises what it enforces.

The one sub-5 (Modularity) reflects size, not disorder: `runtime.py` and `_shared.py` have grown large under many review rounds (R8–R30 scars are visible inline), and the dispatch function is long. This is a maintainability watch-item, not a coherence failure.

What keeps it from a trivial "all 5s": the codebase carries an unusual density of **review-scar comments** (e.g. `R10 parallel-site`, `R12-15: narrow from Exception`, `BC-1 fix-propagation`) — invaluable as provenance, but they inflate module size and raise the cognitive load of any future edit. And several real capabilities are **deferred-by-design** with the gaps flagged in code: custom-predicate loading (`custom:<dotted.path>`) is unimplemented (`manifest.py:14-17`), `inspect.signature` conformance checking is deferred to P5-C03 (`_protocol.py:13-15`), and the sessions registry for `session_start_ts` is a forward dependency (`claude_code.py:36-39,161-172`). These are coherent omissions, not migration debris — but a consumer must know they are not yet load-bearing.

---

## 6. Risk Areas

| Priority | Area | Risk | Evidence |
|---|---|---|---|
| **Important** | `runtime.py` size + dispatch length | 1259 LOC, single very long `dispatch` function with deeply nested global-tier composition; highest change frequency (18 commits). Future edits risk regression in the fail-closed exit-code aggregation. | `runtime.py:306-883`; hotspot count |
| **Important** | Deferred capabilities advertised in CLI/spec but not wired | `custom:` predicates, `inspect.signature` conformance (P5-C03), sessions registry (`session_start_ts` falls back to `iso_now()`), Stage-0 contract-registry loader returns `None`. A consumer trusting the full advertised surface could assume guarantees not yet enforced. | `manifest.py:14-17`; `_protocol.py:13-15`; `claude_code.py:161-172`; `runtime.py:330-332` |
| **Important** | Known latent registry bug deferred by user | `registry.py` schema_version lacks the bool/int guard `config.py`/`manifest.py` have; a JSON `"schema_version": true` loads as v1 (noted in project memory as deferred). | project memory `registry.py schema_version bool gap`; cross-check `config.py:40` guard vs registry loader |
| **Minor** | Review-scar comment density | Heavy inline `Rxx`/`BC-1`/`I-n` provenance inflates `_shared.py` (1029) and `runtime.py`; raises edit cognitive load. Not a defect — a maintainability tax. | pervasive, e.g. `audit/writer.py:124-131`, `runtime.py:1054-1059` |
| **Minor** | Windows lock asymmetry | Readers serialise against each other on Windows (no shared-lock equivalent in stdlib); documented but a real behavioural divergence for any Windows port. | `_platform.py:152-162` |
| **Minor** | Spec-internal contradiction absorbed in code | `O_WRONLY` vs `verify_tail` reading the same fd resolved to `O_RDWR` in code with a "spec-clarification candidate" note — code and spec have a known divergence pending a Changelog row. | `audit/writer.py:30-35` |

No **Critical** risks found: the safety-critical paths (audit durability, fail-closed exit codes, lock concurrency) are the most carefully engineered and most heavily tested parts of the system.

---

## 7. Diagnostic Experts Used

| Expert | Work | Role in this survey | Cited |
|---|---|---|---|
| Frederick Brooks | *The Mythical Man-Month* / *The Design of Design* | Conceptual-integrity lens for the Coherent classification | Yes (§3, §5) |
| Alexis King / Bratus et al. | *Parse, Don't Validate* / LangSec | Recognised the parse-at-boundary type layer + complete recognizer | Yes (§3) |
| Martin Kleppmann | *Designing Data-Intensive Applications* | Assessed the audit/atomic-write durability + concurrency story | Yes (§3) |
| Martin Fowler | *Refactoring* / PoEAA | Pattern recognition (plugin registry, Replace Algorithm, refactor-away-the-check) | Yes (§3, §5) |
| Sam Newman | *Building Microservices* | Module-boundary / coupling assessment (host adapter isolation) | Yes (§3) |
| Michael Feathers | *Working Effectively with Legacy Code* | Seam/testability assessment — found strong seams, not legacy | Yes (§4) |
| Steve McConnell | *Code Complete* | Defensive-programming / barricade evaluation | Yes (§3) |
| Hunt & Thomas | *The Pragmatic Programmer* | DRY single-sourcing assessment | Yes (§3) |

---

## 8. Expert Coverage Assessment

The existing Tier-1 GVM roster (Brooks, Fowler, McConnell, Beck, Hunt & Thomas, Bass et al., King, Bratus et al.) covers the architecture, construction-quality, and input-recognition concerns of this codebase well — unsurprising, since the codebase was built with GVM and its design vocabulary maps directly onto these experts.

**Well covered:** conceptual integrity, parse-at-boundary, plugin patterns, defensive construction, TDD discipline, durability/concurrency (Kleppmann via the data-intensive Tier-2a file), service-boundary isolation (Newman).

**Gaps / would-add:**

1. **Concurrency hazard taxonomy at the lock/TOCTOU layer.** The roster has Goetz and Lamport (Tier 1, concurrency-signal-activated) but they are not always-on. Given the flock + TOCTOU re-stat + cross-process audit serialisation, **Goetz** (*Java Concurrency in Practice* — hazard taxonomy translates to the file-lock domain) and **Lamport** (happens-before / serialisation correctness) should be explicitly activated for any future work on `audit/` or `_platform.py`.
2. **No dedicated CLI-UX expert is needed** — the CLI is a thin manual subcommand dispatcher by deliberate design (`__main__.py:8-13`); over-applying a CLI-framework expert would push against the project's stdlib-only, small-binary stance.

---

## 9. Recommended Project Experts (mandatory roster)

| Tier | Expert | Work | Why activated here | Status |
|---|---|---|---|---|
| **1 — Architecture** | Frederick Brooks | *The Design of Design* | Conceptual integrity is this codebase's defining property; any change must preserve the one-mind coherence | Existing (well-known) |
| **1 — Architecture** | Alexis King + Bratus et al. | *Parse, Don't Validate* / LangSec | The type boundary + host-adapter recognizer are the structural core; changes must keep illegal states unrepresentable | Existing (well-known) |
| **1 — Construction** | Steve McConnell | *Code Complete* | Defensive-programming/barricade discipline pervades the fail-closed paths | Existing (well-known) |
| **1 — Concurrency** | Brian Goetz | *Java Concurrency in Practice* | flock + TOCTOU + cross-process audit serialisation; activate for any `audit/` or `_platform.py` change | Existing (signal-activated → promote to active) |
| **1 — Concurrency** | Leslie Lamport | *Time, Clocks, and the Ordering of Events* | Audit-log ordering + happens-before correctness across concurrent dispatch processes | Existing (signal-activated → promote to active) |
| **2 — Domain (data)** | Martin Kleppmann | *Designing Data-Intensive Applications* | Append-only log durability, atomic writes, rotation, schema evolution across 3 independently-versioned artefacts | Existing (well-known) |
| **2 — Domain (boundaries)** | Sam Newman | *Building Microservices* | Host-adapter / predicate / runtime boundary contracts (module-as-future-service discipline) | Existing (well-known) |
| **2 — Domain (refactoring)** | Martin Fowler | *Refactoring* | `runtime.py` / `_shared.py` are extract-method candidates; Replace Algorithm already in idiomatic use | Existing (well-known) |
| **3 — Stack (Python)** | Luciano Ramalho | *Fluent Python* | dataclasses/slots, Protocols, descriptors, `MappingProxyType`, `tomllib` — idiomatic modern-Python review | Existing (in `stack/python.md`) |
| **3 — Stack (Python testing)** | Harry Percival & Bob Gregory | *Architecture Patterns with Python* | Ports/adapters + the heavy pytest/hypothesis harness; grounds the test-strategy review | Existing (in `stack/python.md`) |

No newly-invented experts required — the GVM roster already matches the stack and patterns. The only adjustment is **promoting Goetz + Lamport from signal-activated to actively-on** for the concurrency-heavy storage subsystem.

---

## 10. Route Recommendation

**Work type:** the codebase is healthy; the pending work (per the project's own forward-notes and memory) is **continued technical decomposition** — multi-system platform decomposition, retiring deferred capabilities (custom predicates, signature conformance, sessions registry), and the registry schema_version guard.

**Recommended entry point: `/gvm-tech-spec`.** This is technical remediation/extension of a healthy system, not a new user-facing feature, so tech-spec (not requirements) is the door. The rich existing `specs/` (10 documents) and `requirements/requirements.md` (40 reqs) serve directly as seed input; `specs/forward-notes.md` already enumerates the deferred decisions a new spec increment must resolve.

**Secondary routes:**
- For the single, well-understood latent fix (`registry.py` schema_version bool guard) — **`/gvm-build`** is sufficient; the harness is healthy and the fix is one parallel-site propagation of an existing guard.
- If scope/severity of the deferred-capability backlog is unclear before committing — **`/gvm-doc-review`** over `specs/forward-notes.md` + `specs/coverage-audit.md` would triage what is genuinely outstanding versus intentionally-out-of-scope.

Do **not** route to `/gvm-requirements` — there is no new user-facing capability being gathered; the system's requirements are already documented and traced.

---

## 11. Open Questions (code alone could not determine)

1. **Is the deferred backlog still intended?** Code flags `custom:` predicates, `inspect.signature` conformance (P5-C03), and the sessions registry as forward dependencies. Are these still on the roadmap, or has the project decided the current surface is the shipped surface? (Affects whether they are "gaps" or "done by exclusion".)
2. **What is the production deployment model?** The CLI wires into `~/.claude/settings.json` PreToolUse hooks (per `__main__.py:241-243`), but whether the framework runs as the global Claude Code install, per-project, or both is a packaging decision not visible in source.
3. **Has the `registry.py` schema_version bool gap been knowingly accepted long-term,** or is it a "fix next" item? Project memory says deferred; code does not say permanent.
4. **Are the 916 commits / single contributor a solo project by design,** or is multi-contributor collaboration anticipated? The dense review-scar provenance suggests AI-assisted dual-review rather than human team review — relevant to whether the scar comments should be pruned or preserved.
5. **What is the real-world concurrency profile?** Claude Code is stated to fire hooks sequentially per session (`runtime.py:462-463`), which justifies the no-in-process-lock baseline decision — but the cross-process flock machinery implies multi-process contention is expected. The actual concurrency envelope determines whether the Windows reader-serialisation degradation matters.

---

*Independent blind site survey. Every architectural claim cites a file and line read during the survey. Non-destructive: no files modified, app not run, test suite not executed.*
