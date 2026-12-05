# Cross-Cutting Specification — Gate Enforcement Framework

**Version:** 1.0 · **Date:** 2026-05-14 · **Source requirements:** `requirements/requirements.md` (40 reqs: 29 Must / 8 Should / 1 Could)

This spec defines the technology stack, project structure, and conventions every domain spec depends on. Read this first.

---

## Expert Panel

| Expert | Work | Role in this document |
|---|---|---|
| Luciano Ramalho | *Fluent Python* (2nd ed., O'Reilly 2022) | Pythonic patterns; data model; type hints |
| Harry Percival & Bob Gregory | *Architecture Patterns with Python* (O'Reilly 2020) | Repository/service layer; domain isolation |
| Steve McConnell | *Code Complete* (2nd ed., MS Press 2004) | Defensive programming; intention-revealing names |
| Robert C. Martin | *Clean Code* (Prentice Hall 2008) | Function size, error handling discipline |
| Andrew Hunt & David Thomas | *The Pragmatic Programmer* (Addison-Wesley 2019) | DRY, no hardcoded paths/secrets |
| Michael Keeling | *Design It!* (Pragmatic 2017) | ADR format |
| Kent Beck | *Test-Driven Development: By Example* (Addison-Wesley 2002) | Test-first |

---

## 1. Purpose

Defines decisions that cut across all four domain specs (runtime-substrate, rule-authoring, observability, architecture-overview). Domain specs reference this document by section number rather than restating.

**Requirements addressed:** GE-N1 (≤200ms p95), GE-N2 (deterministic), GE-N3 (no third-party deps for predicates), GE-N5 (host-adapter isolation), GE-N6 (skill-author entry point), GE-N7 (audit-log integrity), GE-N8 (corruption detection), GE-N9 (concurrent atomicity).

---

## 2. Architecturally Significant Requirements (cross-cutting)

| ASR | Source | Stimulus | Response | Architectural impact |
|---|---|---|---|---|
| ASR-CC-1 Determinism | GE-N2 | Predicate evaluation | Same input → same output, no clock/RNG/network | No third-party predicate deps; pure-functional predicate signature |
| ASR-CC-2 Latency | GE-N1 | Hook fires before tool dispatch | Total runtime overhead ≤200ms p95 per call | Stdlib-only hot path; no heavyweight imports inside predicates |
| ASR-CC-3 Audit integrity | GE-N7, GE-N8, GE-N9 | Concurrent appends to JSONL log | Atomic line-granularity writes; corruption detected on append | OS-level file-locking primitive (`fcntl.flock`); structural validation before append |
| ASR-CC-4 Host-adapter isolation | GE-N5 | Future migration to non-Claude-Code host | Claude-Code-specific symbols confined to one module | Single `host_adapter/claude_code.py` module; grep-verifiable boundary |

---

## 3. Design Decisions (ADRs)

### ADR-CC-001 — Language: Python 3.11+

**Status:** Accepted

**Context:** Claude Code's hook system invokes user-supplied scripts via shell. The runtime needs (a) JSONL append/read, (b) TOML parsing, (c) cross-platform file locking, (d) predicate evaluation. GE-N3 requires no third-party dependencies on the predicate path.

**Options considered:**
1. **Python 3.11+** — `tomllib` (stdlib, 3.11+), `json`, `fcntl`, `pathlib`. Universal on macOS/Linux dev machines. Hook script invoked as `python -m gvm_hooks.runtime`.
2. **Bash + jq** — minimal install but jq is a third-party dep, predicate language would be string-only, no test framework.
3. **Go** — single binary, stdlib JSON, but build/distribution adds friction; skill authors writing predicates in Go is hostile to GE-23 (custom predicates).

**Decision:** Python 3.11+. `tomllib` lands in 3.11 stdlib so manifest parsing requires zero dependencies. Practitioners writing custom predicates use the same language they already use to author skills.

**Consequences:** Sets the floor at Python 3.11 — older Python users must upgrade. `pyproject.toml` declares `requires-python = ">=3.11"`. CI runs against 3.11, 3.12, 3.13.

---

### ADR-CC-002 — Manifest format: TOML

**Status:** Accepted (resolves OQ-1)

**Context:** Three requirements jointly constrain the format:

- **GE-17** — parseable with Python stdlib only; hand-editable; git-diff readable.
- **GE-N3** — no third-party dependencies on the predicate (load) path.
- **GE-N6** — skill authors edit manifests by hand without a generator. This is the deciding criterion among formats that survive GE-17 + GE-N3.

**Options considered:**
1. **TOML** — stdlib `tomllib` (3.11+), comments survive in source, trailing commas tolerated, native arrays + nested tables for predicate config, line-oriented git diffs. Established hand-edited config format in Python (`pyproject.toml`) and Rust (`Cargo.toml`) — skill authors already know it.
2. **JSON** — stdlib but no comments; trailing-comma errors hostile to hand-editing; `"event": "PreToolUse:Read"` syntax becomes a sea of quotes and braces under predicate config nesting. Fails GE-N6 even though it passes GE-17 + GE-N3.
3. **ConfigParser (INI)** — stdlib but too flat. `tool_sequence` predicate needs a list of tool names plus a temporal-ordering config; INI sections don't nest natively. Fails GE-N6 on structural fit.
4. **YAML** — `pyyaml` is third-party (violates GE-N3); whitespace-sensitive errors confuse hand-editors.

**Decision:** TOML. Manifest filename: `SKILL.rules.toml` at the skill root.

**Consequences:** Schema enforced by hand-rolled validator (no Pydantic — GE-N3). Parse errors must surface line numbers (`tomllib` raises `TOMLDecodeError` with positions). `tomllib` is read-only in 3.11 stdlib — manifests cannot be programmatically mutated by the runtime without adding `tomli-w` (third-party, dev-time only). Accepted: manifests are authored by hand, not generated.

---

### ADR-CC-003 — Audit log format: append-only JSONL at `~/.claude/gvm/hook-audit.jsonl`

**Status:** Accepted (resolves OQ-2)

**Context:** GE-N7/N8/N9 require integrity-checked, atomically-appended audit records. GE-13 requires Stop hook to query audit state. GE-24..27 require post-hoc analysis.

**Options considered:**
1. **JSONL** — one record per line, line-oriented locking, `tail`/`grep` friendly, stdlib `json` for read/write.
2. **SQLite** — query power but binary file (hostile to git/grep), additional file-locking semantics, overkill for append+scan workload.
3. **CSV** — fragile under nested structure (predicate context).

**Decision:** JSONL at `~/.claude/gvm/hook-audit.jsonl`. Each line: a single JSON object terminated by `\n`. Schema defined in `observability.md` §4.

**Consequences:** Concurrent writes need OS-level locking (ADR-CC-004). Corruption detection means inspecting the last byte of the file before append (must be `\n` or file empty). Log rotation is OOS for v1.

---

### ADR-CC-004 — Concurrency primitive: platform-conditional stdlib locking

**Status:** Accepted

**Context:** GE-N9 requires line-granularity atomicity under concurrent writers (two terminals, parallel subagents). POSIX `O_APPEND` alone does not guarantee atomicity for writes >PIPE_BUF (4096 bytes). Practitioners run macOS, Linux, AND Windows; all three must be supported (no `fcntl` on Windows).

**Options considered:**
1. **Platform-conditional stdlib (`fcntl.flock` on POSIX, `msvcrt.locking` on Windows)** — both are stdlib; both provide exclusive locks. Wrapped behind a `_platform` module so callers see one helper.
2. **Per-record lockfile** — separate `.lock` file with `O_CREAT|O_EXCL`. Cross-platform but adds inode churn and stale-lock recovery complexity.
3. **`O_APPEND` only** — relies on writes ≤PIPE_BUF. Predicate context can exceed 4096 bytes; insufficient.
4. **Third-party `portalocker`** — clean cross-platform API but violates GE-N3 (no third-party deps).

**Decision:** Option 1. New module `gvm_hooks/_platform.py` exposes a four-function surface plus a `Cancellable` protocol. Each function dispatches on `sys.platform` at import time (not per call — branch decided once). All four use stdlib only.

| Symbol | Kind | Purpose |
|---|---|---|
| `Cancellable` | Protocol | Single method `cancel()` returning `None`; returned by `set_timeout` so callers can abort a pending callback. |
| `acquire_exclusive_lock` | function | Takes an open file descriptor; blocks until the exclusive lock is held; raises `TimeoutError` once the platform-specific poll deadline elapses. |
| `release_lock` | function | Takes a file descriptor; releases the previously-acquired exclusive lock. |
| `set_timeout` | function | Takes a duration (seconds) and a zero-arg callback; schedules the callback on a background timer and returns a `Cancellable`. |
| `spawn_detached` | function | Takes an argv list; spawns a fully detached child process with stdio redirected to the null device. |

**POSIX implementation (DR3-C13 — non-blocking + poll, NOT signal-interrupt):**

Why not `signal.alarm` / `signal.setitimer`: PEP 475 (Python 3.5+) makes most blocking syscalls auto-retry on EINTR. On Linux, `fcntl.flock` is among the retried calls — a `SIGALRM` interrupt does NOT actually return control to the caller; the kernel retries the lock acquisition transparently. The `setitimer` callback fires in the signal handler but the main thread stays blocked in `flock` until the lock holder releases. Solution: use non-blocking lock acquisition plus a poll loop, same shape as the Windows path.

Contract for the POSIX path (implementation lives in `gvm_hooks/_platform.py`):

- `acquire_exclusive_lock` calls `fcntl.flock` in non-blocking exclusive mode inside a poll loop. On `BlockingIOError`, it sleeps for a short interval and retries until a monotonic deadline elapses, at which point it raises `TimeoutError`. The poll-deadline and poll-interval values are module-level constants defined in `_platform.py`; they are not magic numbers in the spec.
- `release_lock` calls `fcntl.flock` with the unlock flag.
- `set_timeout` wraps a daemon `threading.Timer` in a small adapter exposing `cancel()`; the timer cancels the polling loop indirectly by letting the deadline check raise `TimeoutError`, never by interrupting a blocking syscall.
- `spawn_detached` invokes `subprocess.Popen` with `start_new_session=True`, `close_fds=True`, and all three stdio streams redirected to the null device.

**Windows implementation:**

Contract for the Windows path (implementation lives in `gvm_hooks/_platform.py`):

- `acquire_exclusive_lock` uses `msvcrt`'s non-blocking byte-range lock variant over a fixed range starting at offset 0. Range length, safety margin, poll deadline, and poll interval are named constants in `_platform.py`; the lock-range length is twice the rotation threshold (per DR6-IM-DUAL-25, giving substantial headroom over `AUDIT_ROTATE_THRESHOLD_BYTES` defined in observability ADR-OB-005). Before acquiring, the function checks that the current file size is below the lock range minus the safety margin; if not, it raises `AuditLockError` naming the rotation threshold — this invariant catches a misconfigured or missing rotation step (without it, appends past the lock range would silently lose the concurrency guarantee). The non-blocking-mode constant name + integer value live in `_platform.py` (DR7-D-06 — no spec-level code; the implementation file is the canonical source).
- `release_lock` seeks to offset 0 and calls `msvcrt.locking` with the unlock flag over the same range.
- `set_timeout` matches the POSIX shape: daemon `threading.Timer` with a `cancel()` adapter.
- `spawn_detached` invokes `subprocess.Popen` with the Windows-only `creationflags` combining `DETACHED_PROCESS` and `CREATE_NEW_PROCESS_GROUP`, plus `close_fds=True` and stdio redirected to the null device. The `creationflags` kwarg is Windows-only — passing it on POSIX raises `TypeError`, which is why the dispatch happens at import time.

**Why the Windows lock path polls.** `msvcrt.locking` in blocking mode blocks for up to 10 seconds with internal C-level retry, NOT interruptible by `threading.Timer` (the Timer callback runs in a separate thread but the main thread is blocked in the C call). Polling the non-blocking variant plus sleep gives us cooperative timeout. The same `set_timeout`/`Cancellable` API still works on top because the runtime's outer retry logic in ADR-RT-007 sits above `acquire_exclusive_lock`.

**Consequences:** Three-OS support (macOS, Linux, Windows). CI matrix expands accordingly. Network-mounted home directories (NFS on POSIX, SMB on Windows) remain unsupported: advisory locks degrade silently in both. Document this as a known limitation and add a startup check that refuses to run if `~/.claude` is detected as a network mount (planned v1 check).

---

### ADR-CC-005 — Project structure

**Status:** Accepted

**Decision:**

```
gvm-hooks/                        # repo root
├── pyproject.toml                # python>=3.11, no runtime deps
├── src/gvm_hooks/
│   ├── __init__.py
│   ├── runtime.py                # entry: hook invocation
│   ├── manifest.py               # TOML load + schema validation
│   ├── predicates/               # predicate library
│   │   ├── __init__.py
│   │   ├── tool_sequence.py
│   │   ├── side_effect.py
│   │   ├── artefact_existence.py
│   │   ├── content_shape.py
│   │   ├── parallel_dispatch.py
│   │   ├── paired_file.py
│   │   ├── citation_extraction.py
│   │   └── triage_bypass.py
│   ├── audit/                    # JSONL writer + reader
│   │   ├── writer.py             # atomic append, integrity check
│   │   └── query.py              # exit-assertion API
│   ├── host_adapter/             # ALL Claude-Code-specific symbols
│   │   └── claude_code.py        # hook payload parsing, registration
│   ├── observability/
│   │   ├── drift.py
│   │   ├── status.py          # status report + exit code (R13 M-3 fix — was omitted)
│   │   ├── summary.py         # end-of-run summary on Stop (ADR-OB-004; R13 M-3 fix)
│   │   └── cli.py
│   └── cross_skill/
│       └── discovery.py          # SKILL.rules.toml enumeration
├── tests/
│   ├── unit/
│   ├── integration/
│   └── stress/                   # GE-N9 concurrent-write tests
└── SKILL.rules.toml              # framework's own manifest (self-enforcement)
```

**Consequences:** `host_adapter/claude_code.py` is the ONLY module that imports or references Claude-Code hook payload field names. GE-N5 fit criterion is grep-verifiable: `grep -rn "tool_use_id\|hook_event_name" src/gvm_hooks/ | grep -v host_adapter/` MUST return zero matches.

---

### ADR-CC-006 — Error model

**Status:** Accepted

**Decision:** Two exception classes, both in `gvm_hooks.errors`:

**Complete error hierarchy (single source of truth for `errors.py`):**

- `GvmError(Exception)` — base class for all framework errors. Never raised directly; subclasses only.
- `ManifestError(GvmError)` — parse failure, schema violation, unknown predicate type. Surfaced at manifest load time, not at hook fire. Carries `path`, `line`, `column` from `tomllib`.
- `ConfigError(ManifestError)` — raised by a predicate's `validate_config(config)` when a rule's predicate-config block is malformed (wrong type, missing required key, value out of range). Subclass of `ManifestError` so the stage-4 caller's existing `except ManifestError` catches it cleanly. Carries `rule_name`, `predicate_type`, `field_name`, `reason`. Per DR3-I9 / PB-06-BLIND.
- `EnforcementError(GvmError)` — predicate evaluation failure or rule violation. Carries `rule_name`, `event`, `context_snapshot`. Behaviour at hook fire: fail-closed by default (block tool); per-rule `on_error = "continue"` opt-in surfaces a warning and proceeds.
- `AuditCorruptError(GvmError)` — `verify_tail()` (ADR-RT-006) or `audit.rotate._resolve_archive_path()` detected an invalid audit-log tail OR an unrecoverable rotation state. Carries **only** `failing_check` ∈ {`read-failed`, `missing-trailing-newline`, `json-decode`, `shape`, `shape:missing-v`, `shape:missing-ts`, `shape:missing-outcome`, `unknown-outcome`, `rotation-churn`, `archive-name-collision`}. The audit path is supplied by the call site as a separate argument when emitting the operator-facing stderr line via `_audit_stderr.format_audit_corrupt_stderr(exc, audit_path)` (single-source translation table, P3-C06). Triggers fail-closed BLOCK + stderr surface on the dispatch path; observability-only stderr (still exit 0) on the `fire` path.
- `AuditLockError(GvmError)` — exclusive-lock acquisition exceeded `_LOCK_RETRY_MAX_ATTEMPTS × LOCK_POLL_DEADLINE_SEC` (ADR-RT-007), OR shared-lock acquisition exceeded its deadline (P3-C06 R11 C-5 — `audit.query.iter_records(acquire_lock=True)` converts `TimeoutError → AuditLockError` so consumers see the same typed exception across both lock kinds). Bare `GvmError` subclass — the `audit_path` and retry-count context are embedded in the exception message string (`f"could not acquire {exclusive|shared} lock on {audit_path} after {N} attempts"`), NOT as typed attributes. On the dispatch path: triggers fail-closed BLOCK + stderr. On the `fire` path (P3-C06 R11 C-6): emits `gvm-hooks: audit unavailable: {exc}\n` to stderr and stays exit 0 to preserve the don't-break-Claude-Code contract — the operator sees the diagnostic; Claude Code does not see a failure code.
- `RegistryCorruptError(GvmError)` — `registered-skills.json` is malformed or has duplicate skill_id (ADR-RT-009). Carries `registry_path`, `failing_check`. Triggers fail-closed BLOCK.
- `PromotionBlockedError(ManifestError)` — raised at manifest-load stage 4 when a rule's `enforcement = "block"` follows a previously-recorded `"warn"` for the same `(skill_id, rule_name)` pair AND `~/.claude/gvm/config.toml`'s `[visibility].surface_ready` is not `true` (runtime-substrate ADR-RT-017 / GE-34). Subclass of `ManifestError` so the stage-4 caller's existing `except ManifestError` catches it cleanly (same pattern as `ConfigError`). Carries `rule_name`, `skill_id`, `prior_enforcement` (`"warn"`), `proposed_enforcement` (`"block"`), `manifest_path`. Triggers fail-closed BLOCK + stderr surface naming the offending rule and the CLI remediation command (`gvm-hooks visibility confirm-ready`).

Predicates themselves do NOT raise. They return a `PredicateResult` value (canonical definition: cross-cutting §4.3 — 4 fields: `passed`, `reason`, `context`, `pass_kind`). The runtime translates `passed=False` into either block-or-warn per the rule's `enforcement` field.

**Consequences:** Per Clean Code Ch. 7 — no swallowed errors. Per Code Complete Ch. 8 — fail at startup (manifest load) if anything is wrong; fail-closed at runtime.

---

### ADR-CC-007 — Testing approach: pytest + TDD

**Status:** Accepted

**Decision:** `pytest` plus first-party `pytest-*` plugins as needed for testing discipline (declared in `pyproject.toml [project.optional-dependencies] dev`). The constraint is on the **runtime** dependency surface — `[project] dependencies = []`, stdlib only — not on dev tooling. Dev-time additions are limited to the pytest ecosystem (e.g. `pytest-timeout` for stress-test deadlines, `pytest-xdist` if parallel test execution is needed later). Tests organised by Phase-Chunk: `tests/unit/test_<module>.py`, `tests/integration/test_<phase>.py`, `tests/stress/test_concurrent_writes.py` for the GE-N9 stress test.

Per Beck and Percival — write the failing test before the implementation. Per Metz — test the public API of each module, mock at boundaries (`fcntl`, file system) only when the test would otherwise be too slow or non-deterministic.

**Consequences:** Predicate library is the easiest TDD target (pure functions). Hook integration needs subprocess-level integration tests against a fake hook payload (fixture in `tests/fixtures/`). GE-N1 (≤200ms p95) is verified by a benchmark test under `tests/stress/`.

---

### ADR-CC-008 — Naming and conventions

**Status:** Accepted

**Decision:**

- **Modules:** snake_case, singular (`predicate.py` not `predicates.py` — but the directory is plural).
- **Predicate types:** snake_case in TOML (`tool-sequence` becomes `tool_sequence` module). Manifest type strings use kebab-case for hand-editability.
- **Rule IDs:** the rule's `name` field in TOML is free text but must be unique within a skill. The runtime composes a global ID as `{skill_id}/{rule_name}`.
- **Skill ID:** the directory name of the skill (resolves OQ-3). Discovered by `cross_skill/discovery.py` walking up from each `SKILL.rules.toml` to its containing directory.

---

### ADR-CC-009 — Methodology ADR citations (ADR-MH-*)

**Status:** Accepted

**Context:** Build handovers carry exemption markers (e.g. `TDD-1 exempted: <reason> (ADR-MH-04)`, `Hard Gate 8 exempted: ...`) that cite ADRs of the form `ADR-MH-NN`. These are **methodology ADRs** \u2014 they live in the GVM build skill (`gvm-build/SKILL.md`), not in this project's `specs/` tree. The MH prefix means "Methodology Helper" and namespaces them away from project-local ADRs (`ADR-CC-*`, `ADR-RT-*`, `ADR-RA-*`, `ADR-OB-*`, `ADR-CS-*`).

**Decision:** Authorities for the most-cited methodology ADRs:

| ADR | Subject | Source |
|---|---|---|
| ADR-MH-02 | Wrapper-as-SUT exemption (TDD-2 mock-budget) | `gvm-build/SKILL.md` \u00a7 TDD-2 |
| ADR-MH-03 | `.cross-chunk-seams` severity escalation (TDD-2) | `gvm-build/SKILL.md` \u00a7 TDD-2 |
| ADR-MH-04 | Pure-internal-helper exemption (TDD-1 + Hard Gate 8) | `gvm-build/SKILL.md` \u00a7\u00a7 Hard Gates 5 + 8 |

**Consequences:** A reviewer who cannot find `ADR-MH-04` by greppping `specs/` should consult `gvm-build/SKILL.md`. This ADR exists so the citation chain in handovers does not look broken. New methodology ADR citations should be added to the table above when first used.

---

## 4. Data Contracts (cross-cutting)

### 4.1 Manifest type (parsed from `SKILL.rules.toml`)

Three frozen value types defined in `gvm_hooks.manifest`. Constructed by the TOML loader; consumed by the runtime dispatcher and predicate library.

**`RuleManifest`** — top-level parsed manifest.

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `skill_id` | string | no | Derived from the manifest's containing directory. |
| `schema_version` | integer | no | Currently `1`. |
| `rules` | tuple of `Rule` | no | Rules declared by the skill. |
| `tail_checks` | tuple of `TailCheckSpec` | yes (default empty) | Tail-check assertions consumed by `tail_check.run_all` at Stop. **`TailCheckSpec` is defined canonically in `cross-skill-contracts.md §5.1`** — fields and semantics live there (shared rule 29). |

**`Rule`** — one declared rule.

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `name` | string | no | Unique within the manifest. |
| `event` | string | no | Hook event the rule binds to (e.g. `PreToolUse:Read`, `Stop`). |
| `predicate` | `PredicateSpec` | no | Predicate type plus its config. |
| `enforcement` | enum {`block`, `warn`} | no | What the runtime does when the predicate fails. |
| `on_error` | enum {`fail-closed`, `continue`} | yes (default `fail-closed`) | Behaviour when the predicate itself raises. |
| `failure_mode` | string | no | Methodology failure classification (`silent-skip`, `schema-discipline`, `triage-bypass`, `protocol-drift`, `attribution-loss`, `contract-drift`, `coverage-gap`, `other`). Carried into `AuditRecord.failure_mode` at stage 6 for audit-trail grouping. Per GE-15 + rule-authoring ADR-RA-001. DR7-CF-8. |
| `gated_artefact_or_tool` | string | no | Names the artefact or tool this rule gates (e.g. `shared-rules.md`, `Bash`, `*`). Surfaced verbatim in `AuditRecord.context.gated_artefact_or_tool` at stage 6 (NOT a top-level audit field — it lives inside `context` to avoid bloating the schema). Per GE-15. DR7-CF-8. |
| `description` | string | yes | Surfaced in stderr when the rule blocks/warns. |
| `source_section` | string | yes | Pre-commit-hook traceability tag — normalised section name correlating the rule to its rule-bearing-file source per rule-authoring ADR-RA-001. |

**`PredicateSpec`** — predicate identity and configuration.

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `type` | string | no | One of GE-7's eight built-in predicate types, or `custom:<dotted.path>`. |
| `config` | mapping (string → any) | no | Predicate-type-specific config; validated by the predicate module's `validate_config`. |

### 4.2 Audit record (one JSON object per line)

**Canonical schema lives in `observability.md` §5.1 (15 fields).** Per shared rule 29, every consumer reads observability §5.1 directly; this section does NOT restate the schema. Any change to the audit-record shape must be made in observability §5.1 first; cross-cutting just points at it.

### 4.3 PredicateResult — canonical type (single source of truth)

Frozen value type returned by every predicate. Defined in `gvm_hooks._types` (re-exported from `gvm_hooks.predicates`). Every other spec MUST reference this section rather than restating field names or counts (shared rule 29).

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `passed` | boolean | no | `True` iff the predicate's contract is satisfied. |
| `reason` | string | no | Human-readable reason; required even on pass, to support drift analysis. |
| `context` | mapping (string → any) | yes (default empty) | Predicate-specific evidence captured for the audit record. **Bounded to 4 KB** (per ADR-OB-001 truncation rule); large evidence is summarised. |
| `pass_kind` | enum {`active`, `vacuous`} | yes (default `active` when `passed=True`; ignored when `passed=False`) | GE-25 distinction. `active` = predicate's precondition fired and the agent satisfied it. `vacuous` = no precondition matched (e.g., a tool-sequence predicate against an event whose tool isn't in the window). Surfaced in the end-of-run summary as "active passes" vs "pass-throughs" (ADR-OB-004 step 4). |

### 4.4 `KNOWN_OUTCOMES` — canonical audit-record outcome enum (single source of truth)

The canonical immutable set lives in `gvm_hooks.audit.outcomes` (module name `KNOWN_OUTCOMES`). Every consumer of the audit `outcome` field MUST import this set rather than re-declaring values:

- `audit.writer.verify_tail` step 7 (integrity check)
- `observability` ADR-OB-001 schema validator
- `runtime.dispatch` stage 6 (record construction)
- `audit.query.iter_records` (filter validation)
- `drift.py` (degrading / stopped-firing computation)
- `status.py` (totals counters)

| Outcome value | Source | Meaning |
|---|---|---|
| `pass` | runtime-substrate ADR-RT-011 | Rule selected; predicate passed. |
| `block` | runtime-substrate ADR-RT-011 | Rule selected; predicate failed and enforcement = block. |
| `warn` | runtime-substrate ADR-RT-011 | Rule selected; predicate failed and enforcement = warn. |
| `error` | runtime-substrate ADR-RT-011 | Any error path (manifest, predicate, registry, audit, lock, config). |
| `outside-enabled-roots` | runtime-substrate ADR-RT-011 | Stage 1.5 short-circuit. |
| `explicitly-no-rules` | runtime-substrate ADR-RT-011 | Stage 2 `SKILL.no-rules` marker. |
| `registered-no-match` | runtime-substrate ADR-RT-011 | Stage 5: no rule matched the event. |
| `tail-check-pass` | cross-skill-contracts ADR-CS-006 | Stop fire; tail-check assertion passed. |
| `tail-check-fail` | cross-skill-contracts ADR-CS-006 | Stop fire; tail-check assertion failed. |
| `tail-check-not-yet-run` | cross-skill-contracts ADR-CS-006 | Consumer fired before producer had run any tail-check. |
| `proceeding-with-stale-upstream` | cross-skill-contracts ADR-CS-006 | Consumer ran with `accept-stale` override consumed. |
| `producer-session-started` | cross-skill-contracts ADR-CS-007 | First hook fire of a producing skill's session — busy-producer liveness signal (GE-36). Informational; exit 0; never blocks the fire. |
| `visibility-emitted` | observability ADR-OB-006 + runtime-substrate ADR-RT-016 | `UserPromptSubmit` fire; `gvm-hooks visibility emit` surfaced ≥1 recent `warn`/`block`/`error` record to the LLM via `additionalContext`. R10 SP-C2 fix — preserves the ADR-RT-011 "one audit record per fire" invariant for reserved event kinds. |
| `visibility-empty` | observability ADR-OB-006 + runtime-substrate ADR-RT-016 | `UserPromptSubmit` fire; lookback window contained no in-scope records; no `additionalContext` injected. R10 SP-C2 fix. |

**Rule:** any spec extending the enum (e.g., a future Domain 5 adding new outcomes) MUST update this set in cross-cutting.md §4.4. The extending ADR cross-references this section and lists its additions; downstream consumers automatically pick them up.

**Wire format:** every value is the kebab-case JSON string written to the audit log's `outcome` field verbatim. Underscored variants in JSON keys (e.g., `outside_enabled_roots` in `status --json` totals) are JSON key normalisations of these wire values; the conversion is `value.replace("-", "_")`.

### 4.5 `~/.claude/gvm/config.toml` schema — `[visibility]` table (LLM-actor visibility surface)

The `[visibility]` table configures the LLM-actor visibility surface (GE-33 + GE-34). The table is OPTIONAL; absent keys fall back to the defaults stated below. Loader contract lives in `gvm_hooks/config.py`; this section is the schema.

| Key | Type | Default | Purpose |
|---|---|---|---|
| `lookback_duration` | string (duration grammar) | `"1h"` | Time window for the visibility hook's audit-log scan. Grammar: see **Canonical duration grammar** subsection below in this same §4.5 (R11 SP-R11-B3 fix — prior in-row reference to "observability §5.3" was the dangling pointer the MP-3 fix was meant to eliminate; §5.3 is the `status --json` output schema, not the grammar definition). Values exceeding 7 days SHOULD be rejected at load time (the visibility surface is a short-term feedback loop, not a long-term audit query). |
| `surface_ready` | boolean | `false` | Practitioner-confirmed flag declaring that the LLM-visibility hook is wired and operational for the active host. ONLY `gvm-hooks visibility confirm-ready` (observability §5.5) MAY set this to `true`; any other path (manual edit, scripted write) is functionally honoured but represents a discipline gap — the framework's manifest-load guard (runtime-substrate ADR-RT-017) reads the value verbatim and trusts it. The contract is enforced socially via the CLI; the field's defect class (silent-true) is documented as a known authoring hazard. |

**Loader behaviour:**

- Absent `[visibility]` table → both keys take their defaults (`lookback_duration="1h"`, `surface_ready=false`).
- Absent individual key → that key takes its default; the other key is honoured.
- Malformed `lookback_duration` (does not match the **canonical duration grammar** declared below) → loader raises `ConfigError` at startup; the manifest-load path exits 1 with a stderr message naming the offending key (per ADR-RT-005 fail-closed posture).
- `surface_ready` set to a non-boolean (e.g. `"true"` quoted as a string) → same `ConfigError` treatment.

**Canonical duration grammar (DRY — single source of truth, R10 MP-3 fix):** `<int>(s|m|h|d)` where the integer part is a positive integer (`[1-9]\d*` — no leading zero, no decimal, no negative, no zero) and the unit suffix is one of `s` (seconds), `m` (minutes), `h` (hours), `d` (days). Examples: `30s`, `30m`, `24h`, `7d`. Rejected: `0h` (zero quantity), `1.5h` (decimal), `30 m` (whitespace), `30M` (uppercase), `1h30m` (compound), `infinity`. Consumers MUST cite this section rather than other locations: prior cross-references to "observability §5.3" or "ADR-OB-004 `--since DUR` row" are dangling pointers (§5.3 defines the `status --json` output schema; the ADR-OB-004 row uses the grammar but does not define it). Canonical grammar lives here.

**`config.write` contract (R10 MP-4 fix):** the runtime needs to write `[visibility].surface_ready = true` from the `gvm-hooks visibility confirm-ready` CLI (observability §5.5). Per ADR-CC-002, `tomllib` is read-only in stdlib; programmatic mutation requires either (a) a third-party writer (`tomli-w`) or (b) structured string assembly. The framework's existing `gvm-hooks enable` precedent uses structured string assembly via `_atomic.atomic_write_bytes` (P9-C03) — read the existing file, parse with `tomllib`, mutate in memory, serialise back as a TOML string, write atomically. **Decision (binding for the `[visibility]` table writes — and for any future runtime config-mutation CLI):** use the established `_atomic.atomic_write_bytes` pattern; do NOT add `tomli-w` as a runtime dependency (cross-cutting ADR-CC-001 zero-runtime-deps constraint). The writer module is `gvm_hooks/config.py::write_config_keys(keys: Mapping[str, Any], section: str) -> None`; the implementation owns: (1) read + parse existing config via `tomllib`; (2) apply key mutations under the named `[section]`; (3) re-serialise full document as TOML string via structured assembly (table headers preserved, key ordering preserved within sections, comments dropped — acknowledged limitation); (4) atomic write via `atomic_write_bytes(config_path, body, mode=0o600)`. Atomicity: temp-file write + `os.rename` (POSIX atomic). Locking: NOT under `flock` — config writes are operator-initiated, single-process, infrequent (one write per `confirm-ready` invocation); two concurrent operators is not a use case (Reinertsen flow). Error surface: `ConfigError` on parse/serialise failure; `OSError` on filesystem failure (both propagate to the CLI handler, which surfaces stderr + exit 1). The "drop comments" limitation is acceptable for now — users hand-edit comments back if needed; future v2 could adopt `tomlkit` (a comment-preserving third-party parser) as a dev-time dep if comment preservation becomes load-bearing.

**Consequences:**

- The `[visibility]` table is the single source of truth for visibility-hook configuration. Observability ADR-OB-006 references this section; runtime-substrate ADR-RT-017 reads `surface_ready` from this table.
- The canonical duration grammar in this section replaces all prior dangling cross-references in observability §5.3 / ADR-OB-004 (R10 MP-3 fix).
- The `config.write` contract in this section is the single source of truth for runtime config mutation; future config-writing CLIs (e.g. `gvm-hooks set <key> <value>`) extend the same `write_config_keys` API rather than introducing parallel write paths.
- Adding future visibility configuration (e.g. lookback override per host, sentinel-tag override) extends this table per the same loader contract.

---

## 5. Integration Points

| Boundary | Direction | Contract |
|---|---|---|
| Claude Code hooks → runtime | inbound | Hook payload JSON on stdin; exit code controls block/allow |
| runtime → audit log | outbound | JSONL append via `audit.writer` |
| runtime → predicates | inbound (function call) | `PredicateResult` |
| skill author → manifest | authoring | TOML file at skill root |
| observability CLI → audit log | inbound (read) | Stream-parse JSONL |

---

## 6. Error Handling & Edge Cases

- **Skill folder with no `SKILL.rules.toml` AND no `SKILL.no-rules` marker:** runtime exits 1 BLOCK; stderr names both CLI fixes (`gvm_hooks init` or `gvm_hooks opt-out`). Per ADR-RT-008b — implicit opt-in by absence-of-file is forbidden. See runtime-substrate spec §3 ADR-RT-008b for the full state table.
- **Malformed manifest:** runtime exits 1 with full `tomllib` error to stderr. Hook is BLOCKED (manifest error is a programmer error, not a runtime drift).
- **Predicate raises:** caught by runtime; treated as `EnforcementError`. Per-rule `on_error` decides block vs continue.
- **Audit log corrupt:** GE-N8 — refuse append, surface to user, BLOCK the tool call (fail-closed; the audit is load-bearing for GE-13 exit assertions).
- **Audit log lock contention:** retry up to 5× with 10ms backoff; then BLOCK with explicit error. (Should never happen in practice; safety net.)
- **Audit dir missing:** create `~/.claude/gvm/` with mode 0700 on first write. Log creation at info level.

---

## 7. Testing Strategy

| Concern | Test class | Tests reference |
|---|---|---|
| Manifest load + schema | unit | TC-GE-14-*, TC-GE-15-*, TC-GE-17-* |
| Predicate library (each type) | unit | TC-GE-7-*, TC-GE-8-* |
| Hook payload parsing | unit (host_adapter) | TC-GE-N5-* |
| Fail-closed end-to-end | integration | TC-GE-4-*, TC-GE-5-* |
| Concurrent-write atomicity | stress | TC-GE-N9-01 |
| Latency | benchmark | TC-GE-N1-* |

---

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-05-24 | **R11 confirmation re-review fix applied (SP-R11-B3 Important).** §4.5 `lookback_duration` key-table row's "Grammar" cell still pointed at "observability §5.3" even though the §4.5 canonical-grammar subsection 10 lines below explicitly labels that pointer as dangling — the MP-3 fix missed this self-referential row. **Fix:** row now points to the canonical-grammar subsection below in the same §4.5. Paired HTML sibling updated. | R11 design review (2026-05-24) — Panel B isolated the residual dangling pointer that R10's MP-3 fix did not catch. The cross-spec fix-propagation pattern recurred at a within-section site, motivating the BC-4 promotion in this round. |
| 2026-05-24 | **R10 design-review fixes applied (Critical + Important + Minor — "Fix all").** (1) ADR-CC-006 hierarchy extended with **`PromotionBlockedError(ManifestError)`** — closes MP-2 (3-panel-confirmed Critical: error class was named in ADR-RT-017 + wiring matrix but missing from the canonical hierarchy). (2) §4.5 extended with **Canonical duration grammar** subsection — closes MP-3 (2-panel-confirmed Important: `<int>(s|m|h|d)` was cross-referenced as "observability §5.3" but §5.3 is the `status --json` output shape; grammar now lives canonically here). (3) §4.5 extended with **`config.write` contract** — closes MP-4 (2-panel-confirmed Important: the `confirm-ready` CLI needs to write `surface_ready=true` but `tomllib` is read-only; the spec was silent on the write strategy). Decision: structured string assembly + `_atomic.atomic_write_bytes`, no `tomli-w` runtime dep. New module function: `gvm_hooks/config.py::write_config_keys(keys, section)`. | R10 design review surfaced 2 Critical + 11 Important + 14 Minor findings across 4 panels; user disposition "Fix all". Fixes landed in this round before calibration update. |
| 2026-05-24 | **§4.5 added — `[visibility]` table in `~/.claude/gvm/config.toml`: `lookback_duration` (default `1h`) + `surface_ready` (default `false`).** The table is the single source of truth for LLM-actor visibility configuration; observability ADR-OB-006 and runtime-substrate ADR-RT-017 reference this section. Paired HTML sibling updated. | GE-33 + GE-34 promoted to `requirements.md` on 2026-05-24. The config keys named in those requirements need a canonical home in the cross-cutting config schema, not buried in observability or runtime specs (Hunt & Thomas: single source of truth). |
| 2026-05-14 | Initial draft | Resolves OQ-1, OQ-2 from requirements; sets stack and conventions for all domain specs |
| 2026-05-14 | ADR-CC-007 amended — pytest-ecosystem plugins permitted as dev deps (SR-P1-C01-01) | Original "only pytest" rule was over-restrictive: dev tooling for testing discipline (timeouts, parallelism) belongs in the pytest ecosystem and should be added as needed. The hard constraint is **zero runtime dependencies** (`[project] dependencies = []`), not "single dev dep". Closes surfaced requirement from P1-C01. |
