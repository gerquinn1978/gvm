# Runtime Substrate Specification — Gate Enforcement Framework

**Version:** 1.0 · **Date:** 2026-05-14 · **Cross-cutting reference:** `specs/cross-cutting.md`

The runtime substrate is the hook-invoked Python process that loads manifests, evaluates predicates, writes audit records, and decides block/warn/allow at every tool-call boundary.

---

## Expert Panel

| Expert | Work | Role in this document |
|---|---|---|
| Bass, Clements, Kazman | *Software Architecture in Practice* (4th ed., 2021) | Quality attribute scenarios for performance + reliability |
| George Fairbanks | *Just Enough Software Architecture* (2010) | Risk-driven depth on the concurrency-critical path |
| Steve McConnell | *Code Complete* (2nd ed., 2004) | Defensive programming on every external input |
| Robert C. Martin | *Clean Code* (2008) | Structured error handling, no swallowed errors |
| Kent Beck | *TDD: By Example* (2002) | Predicate-engine TDD discipline |
| Luciano Ramalho | *Fluent Python* (2nd ed., 2022) | Pure-functional predicate signature; pathlib for FS access |
| Harry Percival & Bob Gregory | *Architecture Patterns with Python* (2020) | Domain isolation: predicates know nothing about hooks |

---

## 1. Purpose

Specifies the hook-invoked runtime that turns a (rule manifest, hook event payload) pair into a deterministic block/warn/allow decision plus an audit-log entry. Covers GE-1..GE-13, GE-N1, GE-N2, GE-N5, GE-N7, GE-N8, GE-N9. GE-8 (predicate signature) is enforced by construction via ADR-RT-015's `PredicateSchema` mechanism. Manifest format and predicate schemas live in `rule-authoring.md`; audit-log query and drift detection live in `observability.md`.

---

## 2. Architecturally Significant Requirements

| ASR | Source | Stimulus | Response | Measure | Architectural impact |
|---|---|---|---|---|---|
| ASR-RT-1 Latency | GE-N1 | Hook fires before tool dispatch | Decision returned to host within budget | ≤200ms p95 over 1000 calls | Stdlib-only hot path; no module-level heavyweight imports; predicates pre-validated at manifest load |
| ASR-RT-2 Determinism | GE-N2 | Predicate evaluation | Same `(rule, payload)` → same outcome | 5-run identical hash check | Pure-functional predicate signature; no `time`, `random`, `socket`, `urllib` in predicates |
| ASR-RT-3 Fail-closed | GE-4, GE-5 | Predicate raises or manifest load fails | Block the tool call by default | Exit code ≠ 0 on any uncaught error | Try/except wrapping the entire dispatch; per-rule `on_error = "continue"` opt-in |
| ASR-RT-4 Concurrent atomicity | GE-N9 | N processes append to same log | All records present, no torn lines | Stress test: N=8 × M=500 → exactly 4000 valid records | `fcntl.flock(LOCK_EX)` around write+fsync |
| ASR-RT-5 Audit integrity | GE-N7, GE-N8 | Append to potentially corrupt log | Detect corruption pre-write; refuse + surface | Last-byte / last-line validation passes before lock release | `audit.writer.verify_tail()` invoked on every append |
| ASR-RT-6 Host-adapter isolation | GE-N5 | Claude-Code-specific symbols | Confined to one module | `grep -v host_adapter/` for Claude-CC symbols returns zero | Single module owns payload parsing + exit-code semantics |

---

## 3. Design Decisions (ADRs)

### ADR-RT-001 — Single-process invocation per hook event

**Status:** Accepted

**Context:** Claude Code invokes hook scripts via subprocess. Each tool call fires its registered hooks; each hook fires a separate `python -m gvm_hooks.runtime` process. GE-N1 budgets ≤200ms per call.

**Options considered:**
1. **Fresh process per call** — clean state every time. Pays Python startup (~30–60ms on macOS).
2. **Persistent daemon** — Python process pre-loaded; hook script is a thin client that talks over a UNIX socket. Cuts startup to <5ms but adds daemon lifecycle, socket protocol, crash recovery.
3. **Compiled extension** — write the runtime in Rust/Go and ship a binary. Skill authors can't extend predicates in Python.

**Decision:** Fresh process per call. Python 3.11 + stdlib-only imports + lazy predicate loading keeps cold start under 80ms on macOS M-series; with hot disk cache it drops to ~50ms. 120ms remains for manifest load + predicate eval + audit write, well inside the 200ms p95 envelope.

**Consequences:** No in-memory cache between calls. Manifest is re-parsed every invocation — measured cost ~5ms for a 200-rule manifest. If GE-N1 budget ever tightens to <100ms, revisit option 2.

**Fail-open posture (binding for the framework).** ADR-RT-001 is the canonical home for the framework's fail-open invariant — every other clause that cites "ADR-RT-001 fail-open posture" reads this subsection as the source. Stated explicitly:

- The framework MUST NOT block a Claude Code tool call or user turn because of an internal framework failure that is NOT a rule-evaluation outcome. Rule-evaluation outcomes (`block`, `warn`, `pass`, `error` per ADR-RT-005) are the only sanctioned reasons to influence the host's exit-code semantics; everything else (parse failure inside a non-rule-evaluation hook, audit corruption, lock unavailability, OSError on a non-dispatch hook path) MUST fail open: emit one-line stderr diagnostic, exit 0.
- "Fail open" means **process exit 0 at the host boundary**, not "silent". Diagnostics MUST surface to stderr; silent swallow of an internal failure violates the no-silent-failure-modes principle (Bach & Bolton: silent-true is a defect class; Fagan: entry/exit criteria require observable evidence). The invariant is "don't break Claude Code", not "don't tell the operator".
- Scope. The fail-open posture binds non-rule-evaluation paths: the visibility hook (`gvm-hooks visibility emit`, observability ADR-OB-006), summary writes (`gvm-hooks summary`, observability §5.4), and any future read-only or context-injection surface. The dispatch pipeline (ADR-RT-002 stages 0–6) is governed by ADR-RT-005's fail-closed matrix and is NOT subject to fail-open — a `block` exit on `AuditCorruptError` or `AuditLockError` is the explicit fail-closed contract there.

**Carve-out — audit-write OSError on the visibility CLI emit path (binding for `gvm-hooks visibility emit`).** The general fail-open rule above forbids silent swallow, but the original P10-C01/C03 implementation of `_safe_append` (`src/gvm_hooks/observability/cli.py`) silently swallowed `OSError` and `ValueError` on the audit-write path on the rationale that "the next fire recovers." P10-C03 review pass 3 (2026-05-25) identified this as a Critical defect class: a sustained filesystem failure (disk full, permission revocation, vanished mount) produces zero stderr signal while the visibility hook degrades to a silent no-op — operators are blind to the failure. This carve-out closes the silent branch:

| Property | Value |
|---|---|
| Scope | `gvm-hooks visibility emit` audit-write path only (`_safe_append` in `src/gvm_hooks/observability/cli.py`). Other audit-write call sites (dispatch stage 6, summary) are governed by ADR-RT-005 / observability §5.4 and are unchanged. |
| Threshold | Immediate. Any single `OSError` (or `ValueError` from record-shape / encoding) on the audit-write call MUST surface — no consecutive-failure counter, no sidecar state, no time window. The simplest signal that reaches the operator on the first failure. |
| Behaviour | One-line stderr diagnostic naming the audit path + error class + message: `gvm-hooks visibility: audit-write failed at <path>: <ErrorClass>: <message>` |
| Process exit code | 0. Preserves the host-boundary fail-open invariant — the LLM turn is never blocked by a visibility audit-write failure. The CLI's exit-code semantics on `UserPromptSubmit` MUST NOT propagate the audit-write failure as a non-zero exit because Claude Code maps non-zero on `UserPromptSubmit` to a block on the user's turn (ADR-RT-016 host-boundary semantics). |
| Existing covered branches | `AuditCorruptError` and `AuditLockError` already surface stderr + exit 0 in `_safe_append`; the carve-out only changes the previously-silent `(ValueError, OSError)` branch. |

**Rationale.** Three experts converge:
- **Bach & Bolton (silent-true defect class):** a hook that fails silently is functionally absent. The visibility surface exists to give the LLM actor a feedback channel; a silent-degraded visibility surface reproduces the phantom-gate failure mode that motivated ADR-OB-006 in the first place.
- **Fagan (entry/exit criteria, no-silent-failure-modes):** every exit path from a safety-critical hook must produce observable evidence. The framework's broader "no silent allows" principle (ADR-RT-011) applies to non-dispatch hooks via this carve-out — observability is uniform across hook kinds.
- **Keeling (contract clarity at boundaries):** the visibility hook's contract with the operator includes a stderr-surface guarantee on audit failure. Without that guarantee the operator has no way to learn that the surface they confirmed via `gvm-hooks visibility confirm-ready` has silently degraded.

**Consequences of the carve-out.** `_safe_append` on the visibility CLI emit path replaces the silent `(ValueError, OSError)` swallow with a one-line stderr write. Process exit stays 0. No new state files, no new config keys, no schema migration. Test coverage extends `tests/unit/test_visibility_cli.py` with a `monkeypatch`-on-`audit.writer.append` regression test asserting the stderr line appears AND exit code is 0 on synthetic `OSError`. P10-C04 is the build chunk that implements this; this ADR amendment is its spec authority.

---

### ADR-RT-002 — Dispatch state machine

**Status:** Accepted

**Decision:** The runtime entry point follows an eight-stage pipeline (numbered 0..6). Each stage's failure mode is named explicitly:

```
0. load_config()         # ~/.claude/gvm/config.toml read + validate (ADR-RT-008c) AND
                          # ~/.claude/gvm/contract-registry.toml read (cross-skill-contracts ADR-CS-003)
                          # under LOCK_SH; populates builder.config + builder.contracts. DR6-C4.
   ↳ schema_version unknown → exit 1 BLOCK, stderr names supported versions
   ↳ any enabled_roots entry missing on disk → exit 1 BLOCK, stderr names broken entry + `repair-config` CLI
   ↳ contract-registry.toml malformed → exit 1 BLOCK + RegistryCorruptError
   ↳ contract-registry.toml absent → builder.contracts = None (no cross-skill enforcement); proceed
   ↳ records monotonic_ns_start used by stage 6 to compute latency_ms
   ↳ stage-0 failures ROUTE THROUGH `build_error_audit_record(builder, error)` (DR6-C10):
     the fallback constructor is callable from stage 0 onward because it requires only
     `builder.monotonic_ns_start` (set at dispatch entry, before stage 0). This closes
     the stage-0 silent-audit-hole — every hook fire writes at least one audit record per matching rule (ADR-RT-011).
1. parse_invocation()    # host_adapter → CanonicalEvent
   ↳ fail = malformed payload → exit 1, BLOCK, audit "error" record via
     `build_error_audit_record(builder, error)` — a fallback constructor that does NOT
     require `event` to be populated. The function reads `builder.monotonic_ns_start`
     (always set as dispatch()'s first line) + `builder.config` (set by stage 0, may be None
     on stage-0 failures) and constructs a **full `AuditRecord`** per `observability.md §5.1` —
     every field is required; the canonical 15-field set lives there. The fallback's contract
     for the runtime-emitted record: `v` is the schema version; `ts` is the current wall-clock
     ISO-8601 UTC timestamp; `monotonic_ns` is the dispatch-entry monotonic anchor;
     `session_id` and `skill_id` carry the placeholder `<unknown-pre-stage-1>`;
     `rule_name` is `null` (per observability §5.1 — `string | None`, null for outcomes
     with no rule context); `event` carries `<runtime-pre-stage-1>`;
     `outcome` is `error`; `reason` is the error summary string; `context` carries the failing
     stage number; `predicate_context` and `latency_ms` are null; `runtime_version` is the
     framework version; `failure_mode` is `protocol-drift` (the runtime catch-all); `pass_kind`
     is null. The full schema is owned by observability §5.1 — this spec describes how the
     fallback populates each field, not the implementation. DR7-CF-1.
     The fallback path BYPASSES `builder.finalise()` (which asserts event is not None)
     and writes the record directly via `audit.writer.append()`. DR5-C2 + DR6-C10.
1.5 check_enabled_roots() # cwd-against-enabled_roots check (config already loaded in stage 0)
   ↳ cwd outside every enabled root → WRITE AUDIT RECORD via audit.writer.append(record) with
     outcome=`outside-enabled-roots`, `event=event.kind + ":" + (event.tool or "")` (the parsed
     event identity — stage 1 has run successfully by this point so `event` is populated; this
     keeps the audit record's `event` field consistent across all early-exit paths after stage 1),
     latency_ms=null (computed but the value is irrelevant here — the record still uses the
     standard append path so ADR-RT-011 one-record-per-rule-evaluation holds). Then exit 0. DR6-C21.
2. resolve_skill()       # cwd → skill_id + expected skill folder path
   ↳ fail = no enclosing skill folder under enabled root → audit `error`, exit 1 BLOCK
   ↳ skill folder has SKILL.no-rules → audit `explicitly-no-rules`, exit 0
   ↳ skill folder has neither manifest nor no-rules → audit `error`, exit 1 BLOCK with init/opt-out hint
3. check_registry()      # registered-skills.json lookup (ADR-RT-009)
   ↳ in registry + manifest missing → audit `error`, exit 1 BLOCK
   ↳ not in registry + manifest present → auto-register, continue
   ↳ in registry + hash drift → refresh registry, continue
4. load_manifest()       # parse TOML, validate schema, lint custom predicates
   ↳ fail = TOML/schema error → exit 1, BLOCK, audit "error" record
   ↳ success = update registry (auto-register or refresh last_seen_hash)
5. select + evaluate     # filter by event; foreach rule run predicate
   ↳ selection contract: a rule matches the current event iff
       (a) rule.event is bare HookKind AND matches event.kind, OR
       (b) rule.event is `HookKind:Tool` AND matches BOTH event.kind AND event.tool
       Unknown rule.event values are rejected at manifest load (stage 4), never reach stage 5.
   ↳ no rule matches event → audit `registered-no-match`, exit 0
   ↳ predicate raises → per-rule on_error
   ↳ pass → audit `pass`; fail → audit `block`/`warn` per enforcement
6. write_audit + emit_decision   # compute latency_ms = (monotonic_ns_now - monotonic_ns_start)//1_000_000
                                  # call audit.writer.append(record) (ADR-RT-006); emit exit code + stderr
   ↳ AuditCorruptError → exit 1 BLOCK, write to stderr (audit unavailable)
   ↳ AuditLockError (5x retry exhausted) → exit 1 BLOCK, write to stderr
   ↳ other filesystem error → exit 1, BLOCK
```

The pipeline is implemented in `gvm_hooks.runtime.dispatch(payload_bytes) -> int`. Stages 0–4 are mostly pure but TWO have side effects that must be acknowledged: stage 3 (`check_registry`) reads AND conditionally writes `registered-skills.json` (auto-register on first manifest load; update `last_seen_hash` on hash drift); stage 4 (`load_manifest`) confirms the registry write at success. Stage 1.5 writes an audit record on the early-exit `outside-enabled-roots` path. Stage 6 writes the audit record + stderr + emits exit code on the main path. The "pure function" framing is therefore approximate: stages 0, 1, 2, 5 are pure; stages 1.5, 3, 4, 6 have explicit side effects on named files.

Stages 0–5 progressively build a **`DispatchPlan` builder** (a mutable `dataclasses.dataclass` — not frozen) which is converted to a `DispatchPlan` frozen instance at the entry to stage 6. This resolves the prior "frozen + incremental construction" type contradiction (DR3-I15): builders are mutable; the consumed snapshot is frozen.

**Consequences:** Unit tests cover stages 1–4 with no I/O. Integration tests cover stage 5 + audit write. Stress tests target stage 5's `fcntl` semantics.

---

### ADR-RT-003 — `CanonicalEvent` insulates predicates from Claude Code

**Status:** Accepted

**Context:** GE-N5 mandates host-adapter isolation. Predicates receive a normalised event shape that names nothing Claude-Code-specific.

**Decision:** `CanonicalEvent` is a frozen dataclass defined in `gvm_hooks/_types.py`. Its fields:

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `kind` | string literal: `PreToolUse` \| `PostToolUse` \| `Stop` \| `UserPromptSubmit` | no | hook event kind. The `UserPromptSubmit` variant added 2026-05-24 per ADR-RT-016 to support GE-33's LLM-actor visibility surface; it is toolless (sibling to `Stop`). |
| `tool` | string | yes (None for Stop) | tool name |
| `args` | read-only mapping | no | tool input args |
| `result` | read-only mapping | yes (PostToolUse only) | tool output |
| `session_id` | string | no | opaque; correlates pre/post for one call |
| `session_start_ts` | ISO-8601 UTC string | no | wall-clock at the FIRST hook fire of this session (immutable); captured by the host adapter from the registry's session-tracking table. Predicates may use this as a stable session anchor for time-bounded checks WITHOUT calling `time.*` (which the AST lint forbids). DR5-C1. **Implementation status (R14 CR6-2): NOT YET WIRED.** The sessions-registry lookup (ADR-RT-009 below) is a forward dependency (DR6-C6). The current adapter (`_resolve_session_start_ts`) reads the payload `timestamp` when present and otherwise falls back to `iso_now()` per the ADR-RT-001 fail-open posture — so `session_start_ts` is NOT yet stable across multiple fires of the same `session_id`. Do not rely on cross-fire stability until the lookup is wired. |
| `audit_path` | filesystem path | no | where to query prior records (read-only) |

**NOTE — no `timestamp_ns` field (DR3-C11 + DR4-C1):** exposing monotonic_ns to predicates would bypass ADR-RT-008's AST lint via dataclass attribute access. Predicates that need wall-clock ordering use audit-log records' `ts` / `monotonic_ns` via `audit.query.iter_records(event.audit_path, since_monotonic_ns=...)`. The runtime's own latency measurement uses `DispatchPlanBuilder.monotonic_ns_start` (set by `dispatch()` entry, not visible to predicates).

`host_adapter.claude_code.parse(stdin_bytes) -> CanonicalEvent` is the ONLY function that knows Claude Code's payload field names. Swapping in a different host means writing one new adapter module; no predicate or rule changes.

**Timestamp handling (no field on CanonicalEvent — DR3-C11 + DR4-C1):** the Claude Code stdin payload contains a wall-clock ISO-8601 string in field `"timestamp"`. The adapter IGNORES this field. `CanonicalEvent` does NOT carry a timestamp field (predicates have no legitimate need for one; exposing one would bypass the AST lint via attribute access). The runtime's own timing — used for `latency_ms` — is captured by the `dispatch()` entry function on `DispatchPlanBuilder.monotonic_ns_start` (cross-cutting.md §4.4 / runtime-substrate §4.2). The audit writer (stage 6) formats wall-clock via `datetime.now(timezone.utc).isoformat(timespec="milliseconds") + "Z"` to populate the audit record's `ts` field (pre-serialised string, per observability.md §5.1). Predicates needing temporal ordering across past records query the audit log via `audit.query.iter_records(event.audit_path, since_monotonic_ns=...)`.

**Consequences:** Adding hook events (e.g. `Notification`, `SessionStart`) means extending the `kind` literal and `parse` function. Predicates that don't recognise a `kind` skip rather than crash (per GE-5). The 2026-05-24 extension to add `UserPromptSubmit` follows this contract verbatim — see ADR-RT-016 for the wiring details and `_TOOLLESS_KINDS` extension. Future extensions follow the same path.

---

### ADR-RT-004 — Predicate signature: pure function, dataclass result

**Status:** Accepted

**Decision:** Every predicate is a callable whose contract is: takes a `CanonicalEvent` and a config mapping; returns a frozen `PredicateResult`. The `Predicate` type alias is defined in `gvm_hooks/_types.py`. The first argument is the canonical event; the second is the predicate's config (validated at manifest load). Predicates MUST NOT:
- import or call any symbol on the forbidden list in **ADR-RT-008 (the authoritative list)**. ADR-RT-008 enumerates: forbidden imports (`time`, `random`, `socket`, `urllib`, `urllib3`, `requests`, `httpx`, `aiohttp`, `subprocess`, `datetime`), forbidden attribute accesses (`os.environ`, `os.getenv`, `os.urandom`), and forbidden function calls (`time.time`, `time.monotonic`, `time.monotonic_ns`, `random.*`). The lint walks `Import` / `ImportFrom` / `Attribute` / `Call` AST nodes. This list is enforced at manifest load.
- read environment variables (covered by ADR-RT-008's `os.environ` / `os.getenv` rules)
- write to disk (read-only access to `audit_path` and the current working directory only)

**Consequences:** Custom predicates (GE-10/GE-23) are imported by dotted path at manifest load. Import-time lint rejects predicates that violate the forbidden-import list. The lint is a static check against the predicate module's `ast` parse — see ADR-RT-008.

---

### ADR-RT-005 — Fail-closed semantics

**Status:** Accepted

**Context:** GE-4 makes fail-closed the default. GE-5 permits per-rule opt-out via `on_error = "continue"`.

**Decision:** Failure modes and their effects:

| Failure | Default behaviour | Opt-out | Audit record |
|---|---|---|---|
| Malformed hook payload | exit 1 (block) | none — host error | `outcome="error"`, reason=parse trace |
| Manifest TOML error | exit 1 (block) | none — programmer error | `outcome="error"`, reason=tomllib msg + line |
| Manifest schema violation | exit 1 (block) | none — programmer error | `outcome="error"`, reason=field + expected type |
| Predicate raises | per-rule `on_error` | `on_error="continue"` → exit 0, warn | `outcome="error"`, reason=exception summary |
| Audit log corrupt | exit 1 (block) | none — integrity is load-bearing | written to stderr only (cannot write audit) |
| Audit log lock timeout (5× retry) | exit 1 (block) | none | written to stderr only |

Exit codes: `0` = allow / warn-recorded; `1` = block. Block-with-reason text is written to stderr; Claude Code surfaces stderr to the user.

**Consequences:** Skill authors who legitimately need a predicate to be advisory (drift signal experiments, telemetry-only rules) set `enforcement = "warn"` AND/OR `on_error = "continue"`. The combination matrix is:

| `enforcement` | `on_error` | Pass result | Fail result | Predicate raises |
|---|---|---|---|---|
| block | fail-closed | exit 0 | exit 1 | exit 1 |
| block | continue | exit 0 | exit 1 | exit 0 (warn) |
| warn | fail-closed | exit 0 | exit 0 (warn) | exit 1 |
| warn | continue | exit 0 | exit 0 (warn) | exit 0 (warn) |

---

### ADR-RT-006 — Audit writer: lock-write-fsync-unlock

**Status:** Accepted

**Context:** GE-N9 requires line-granularity atomicity under N concurrent writers. GE-N7/N8 require integrity detection.

**Decision:** The audit writer's append sequence:

```
1. Open audit file with O_RDWR|O_CREAT|O_APPEND, mode 0600 → fd_initial
2. _platform.acquire_exclusive_lock(fd_initial)  # POSIX: fcntl.flock + poll; Windows: msvcrt.locking + poll
3. TOCTOU-recheck: compare os.fstat(fd_initial).st_ino against os.stat(audit_path).st_ino
   ↳ if different: rotation happened while we were blocked. Close fd_initial.
     Re-open audit_path → fd. Re-acquire lock on fd. Loop until inodes match
     (bounded by LOCK_POLL_DEADLINE_SEC to prevent pathological rotation churn).
4. verify_tail(fd)                       # GE-N8 corruption check
   ↳ if corrupt: release, close, raise AuditCorruptError
5. write(record_bytes + b"\n")           # single write() syscall
6. os.fsync(fd)                          # durable before unlock
7. _platform.release_lock(fd)
8. close(fd)
```

**Step 3 rationale (DR3-C16):** Between `open()` and `acquire_exclusive_lock()`, another process holding the lock may rotate the file. Our `fd` then points to the now-renamed archive file. Writing to it appends to the archive, not the live log. The inode comparison after lock acquisition detects this and re-opens.

**Lock-ordering invariant (DR3-C15 + DR6-C26):** the framework has three independently-lockable resources: (1) the contract-registry shared lock (`contract-registry.toml` LOCK_SH at stage 0; LOCK_EX for CLI writes), (2) the registry exclusive lock (`registered-skills.json` at stage 3 AND host-adapter `session_start_ts` write), (3) the audit exclusive lock (`hook-audit.jsonl` at stage 6 AND during `iter_records` reads from the dispatch path, LOCK_SH). A single process MUST acquire+release these in the fixed order **contract-registry → registry → audit** when more than one is needed. The dispatch pipeline structurally enforces this: stage 0 (contract-registry), stage 3 (registry), stage 6 (audit) — each stage releases before the next acquires. No code path nests the locks. This eliminates the cross-process deadlock-by-acquisition-order risk for all three lockable surfaces. Any new code path that touches more than one of these MUST honour the same order.

`verify_tail()` algorithm (R13 M-11 fix — prose-only; the canonical implementation lives in `src/gvm_hooks/audit/writer.py::verify_tail`. P9-C04 — 2026-05-22 — replaced the legacy single-syscall 64 KB window with a backwards-from-EOF newline scan that handles records of arbitrary size; the original window assumption was violated by `fire`-written PostToolUse:Write records mirroring large file bodies into `args.content`):

1. Stat the open file descriptor for size. Size 0 → return OK (fresh file).
2. Read the file's last byte. If it is not `\n` → **raise `AuditCorruptError(failing_check="missing-trailing-newline")`** (an incomplete prior write, caught before any backwards scan).
3. Backwards-scan from `size - 1` (skipping the trailing newline) in `_BACKWARDS_SCAN_CHUNK_BYTES` (4 KB) chunks via `_read_last_line_bytes(fd, size)`. Each chunk is searched right-to-left (`bytes.rfind(b"\n")`) for the newline that bounds the start of the last line; when found, the last line is the bytes after that newline plus any chunks already accumulated. If the scan reaches byte 0 without finding a prior newline, the entire file content (minus the trailing newline) is the last line. **Window-size-independent.**
4. On `EINTR`, retry the read once. Persistent EINTR or any other I/O failure → **raise `AuditCorruptError(failing_check="read-failed")`** (the function never returns a "corrupt" sentinel value; corruption is always raised). The caller (`audit.writer.append`) catches `AuditCorruptError` and exits 1 BLOCK with the stderr surface. Clarifies DR6-IM-D-26.
5. If `_read_last_line_bytes` returns empty (the file is one bare `\n` or a run of empty lines) → **raise `AuditCorruptError(failing_check="missing-trailing-newline")`** (same corruption mode as the legacy "no non-empty segments" branch).
6. Parse the last line as JSON. JSON parse failure → corrupt (`failing_check="json-decode"`).
7. Validate record shape: the parsed object MUST be a dict containing required fields `v`, `ts`, `outcome` (the integrity-load-bearing trio). The `outcome` value MUST be in the canonical `KNOWN_OUTCOMES` set defined in cross-cutting.md §4.4 (consult that section for the complete current enumeration — R11 MP-R11-1 fix removed the inline list to prevent recurrence of the drift that R10 introduced when `visibility-emitted` + `visibility-empty` were added). A syntactically-valid JSON line with the wrong shape (a bare string, an object missing `outcome`, or an `outcome` value not in `KNOWN_OUTCOMES`) → corrupt. Catches foreign-process appends. The single source of truth for this set lives in cross-cutting.md so any enum extension updates verify_tail automatically.
8. Otherwise OK.

The record bytes are produced as a single UTF-8 JSON encoding with no whitespace separators and no buffered-writer indirection — one call, no partial writes.

**Consequences:** `write()` of a JSONL line ≤ PIPE_BUF (4096 bytes) is already atomic on POSIX under O_APPEND. The flock buys atomicity for lines > 4 KB (rare in practice, but predicate context can carry tool args). The fsync trades ~1ms per write for durability — accepted on the GE-N1 budget.

---

### ADR-RT-007 — Lock contention retry policy

**Status:** Accepted

**Decision (DR7-D-05 reconciled):** Exclusive lock acquisition uses non-blocking acquire + poll on both POSIX and Windows (per DR3-C13, cross-cutting ADR-CC-004). There is ONE deadline mechanism, not two. The non-blocking poll loop (`_platform.acquire_exclusive_lock`) is responsible for the entire acquisition attempt and uses a single internal deadline `LOCK_POLL_DEADLINE_SEC` (defined as a named constant in `_platform.py`, default 500ms). On deadline expiry the poll loop raises `TimeoutError`.

This ADR's outer retry catches `TimeoutError` and retries up to 5× with 20ms backoff between attempts. After 5 failures, raise `AuditLockError`, exit 1 (block). Worst-case wall-clock = 5 × 500ms + 4 × 20ms ≈ 2.58s before the user sees the BLOCK. The prior text referenced a 100ms `set_timeout` outer wrapper using `threading.Timer`; that mechanism is removed because `threading.Timer` cannot interrupt blocking C calls in the main thread (its callback fires on a daemon thread and the main thread keeps polling), making the outer 100ms a no-op against the inner 500ms loop. The inner deadline is the only deadline.

Rationale: under expected load (≤10 concurrent skill invocations × predicate write rate of 1 record per call) contention is microseconds. The retry is a safety net against pathological cases (a stuck process holding a lock).

**Consequences:** A truly stuck lock blocks the tool call rather than corrupting the audit. The user sees a clear error message naming the audit path.

---

### ADR-RT-008 — Import-time lint for forbidden predicate imports

**Status:** Accepted

**Context:** ADR-RT-004 forbids non-deterministic imports. Enforcing this at manifest load (not at predicate evaluation) catches violations once per skill session rather than per call.

**Decision:** On manifest load, for each `custom:<dotted.path>` predicate:

1. `importlib.util.find_spec()` to locate the module.
2. Read the source file, `ast.parse()` it.
3. Walk the AST collecting **both `Import`/`ImportFrom` AND `Attribute` AND `Call` nodes** (the `os.environ` and `datetime.datetime.now` cases are attribute/call expressions, not imports — a pure import-walker has a hole there).
4. **Forbidden imports** (reject on `Import` / `ImportFrom`): `time`, `random`, `socket`, `urllib`, `urllib3`, `requests`, `httpx`, `aiohttp`, `subprocess`. **`datetime` is PERMITTED** (DR5-C1 carve-out) but only for parsing `event.session_start_ts` and `event.audit_path`-sourced strings into deterministic epoch values; the lint additionally forbids calling `datetime.datetime.now()`, `datetime.date.today()`, or any other clock-reading call via the rule below.
5. **Forbidden attribute accesses** (reject on `Attribute`): `os.environ`, `os.getenv`, `os.urandom`. Detection: an `ast.Attribute` node whose `value` is an `ast.Name(id="os")` and whose `attr` matches the list.
6. **Forbidden function calls** (reject on `Call`): `time.time`, `time.monotonic`, `time.monotonic_ns`, `random.*`, **`datetime.datetime.now`**, **`datetime.date.today`**, **`datetime.datetime.utcnow`**. (Catches the case where a predicate writes `from time import monotonic_ns` then calls `monotonic_ns()`, OR `from datetime import datetime` then `datetime.now()`.) `datetime.fromisoformat` IS permitted as it is a pure string parser. **Alias-tracking rule (DR6-IM-D-24):** the lint first walks every `ImportFrom` node and builds an alias table mapping the imported local name to its origin (e.g. `from datetime import datetime as dt` → `{"dt": "datetime.datetime"}`; `from datetime import datetime` → `{"datetime": "datetime.datetime"}`). Then, when matching forbidden calls, the lint resolves `Attribute(value=Name(id=X), attr=method)` against the alias table so a call like `datetime.now()` (where `datetime` is the bound local name) resolves to `datetime.datetime.now` and triggers the rule. Bare `Name` calls (`now()`) without an `Attribute` chain are not aliasable to a forbidden call and are not flagged. Star-imports (`from datetime import *`) are also flagged separately under rule 4 (the forbidden-import list) because they bypass alias tracking entirely.
7. Built-in predicates (the eight named in GE-7) are pre-vetted at framework-build time and skip the lint.

**Acknowledged escape hatches:** a determined author can dynamically import a forbidden module via `__import__("time")` or `importlib.import_module("time")`. These are flagged by rule 6 (they are `Call` nodes). A truly determined author can bypass with metaprogramming — the framework targets accidental nondeterminism per Code Complete Ch. 8, not adversarial circumvention.

**Consequences:** A skill author writing a custom predicate that needs the current time learns at manifest load, not at the first hook fire. The error message names the line of the offending import and the forbidden symbol. A determined author can monkey-patch around the lint at runtime — the framework does not chase malicious authors; the lint targets accidental nondeterminism (Code Complete Ch. 8 — defensive programming against the honest mistake, not the adversary).

---

### ADR-RT-008b — Explicit opt-in/opt-out: no implicit-allow paths

**Status:** Accepted (replaces the prior "skill not in registry → silent allow" path)

**Context:** Treating "no manifest" as legitimate opt-out conflates "I deliberately have no rules" with "I forgot to write a manifest" with "my manifest got deleted". The framework must force the author to make the choice explicit. Implicit silence is the failure mode the user explicitly rejects.

**Decision:** Two opt-in/opt-out states, both file-based and explicit:

- **`SKILL.rules.toml`** at the skill root → opt in to enforcement; runtime loads + evaluates.
- **`SKILL.no-rules`** at the skill root (empty file) → explicit opt-out; runtime records `outcome=explicitly-no-rules` and exits 0.

A skill folder with **neither** file = `outcome=error`, exit 1 BLOCK, stderr message:

```
gvm-hooks: skill <id> at <path> has no SKILL.rules.toml and no SKILL.no-rules marker.
Choose one explicitly:
  python -m gvm_hooks init <skill_path>            # scaffold an empty manifest
  python -m gvm_hooks opt-out <skill_path>         # create SKILL.no-rules
```

The `init` and `opt-out` CLI commands are part of the `gvm_hooks` module surface (joining `dispatch`, `validate`, `register`, `unregister`, `status`).

**Path scoping (replaces the silent `no-skill-context` outcome):** A new file `~/.claude/gvm/config.toml`:

```toml
schema_version = 1
enabled_roots = ["~/.claude/skills"]   # default — see ADR-RT-008c

[drift]                                 # per GE-27a / observability ADR-OB-003
stopped_firing_cadence_window = 5
stopped_firing_zero_runs      = 3
degrading_rate_ratio          = 1.5
degrading_min_evaluations     = 10

[contracts]                             # per cross-skill-contracts ADR-CS-004 — DR5-I1
wait_poll_interval_ms                = 250    # poll cadence inside the consumer-block wait
wait_timeout_ms                      = 30000  # first-pass timeout to `tail-check-not-yet-run`
wait_extend_for_busy_producer_ms     = 60000  # additional wait when producer-busy is detected (consumed since GE-36 / cross-skill-contracts ADR-CS-007; validated-but-inert in P7-C10b)

[predicates]                            # per rule-authoring §4 — DR5-I10
parallel_dispatch_batch_window_ms    = 100    # monotonic_ns delta below this = "same batch"
```

Unknown top-level keys reject at config-load (same `schema_version` posture as manifests). Each sub-table is read by its owning module (`contracts.py`, `drift.py`, `predicates/parallel_dispatch.py`).

On hook fire, before stage 2:

| Cwd location | Action |
|---|---|
| Outside every `enabled_roots` entry | audit `outside-enabled-roots`, exit 0 (documented out-of-scope) |
| Inside an enabled root, no enclosing skill folder | audit `error`, exit 1 BLOCK ("cwd is under enabled root <r> but no skill folder resolved") |
| Inside an enabled root, skill folder resolved | proceed to stage 2 |

The default `enabled_roots = ["~/.claude/skills"]` means general Claude Code sessions outside skill dirs are explicitly out-of-scope by config — not silently ignored. Adding a new directory to `enabled_roots` is a deliberate one-line edit.

**Consequences:**

- The `unregistered-no-manifest` outcome is **removed** — it cannot occur. A skill is in one of three explicit states: rules, no-rules-marker, or BLOCKED.
- `outside-enabled-roots` is documented as the only legitimate quiet path; it is quiet by explicit user configuration, not by absence-of-decision.
- New-skill ceremony cost: one CLI command (`init` or `opt-out`) when the skill is created. Acceptable; matches the explicit-choice posture.
- The `gvm-hooks status` CLI surfaces the count of skills currently in BLOCKED state ("missing both files") so the practitioner sees configuration drift at a glance.

---

### ADR-RT-008c — Hardening `outside-enabled-roots`: first-seen warning + startup validation

**Status:** Accepted

**Context:** Even with explicit `enabled_roots`, two failure modes survive: (a) practitioner working in an unfamiliar new directory assumes the framework is enforcing globally and gets nothing — silent under-coverage; (b) `enabled_roots` entry is moved/deleted and every fire under the old path now matches `outside-enabled-roots`, silently disabling the framework.

**Decision — two changes:**

**(1) First-seen-cwd-root stderr warning.** The registry gains a `seen_outside_roots: tuple[str, ...]` field tracking cwd-roots that have produced `outside-enabled-roots`. A "cwd-root" is the first three path segments of cwd (`/Users/x/foo` from `/Users/x/foo/bar/baz`) — a coarse-enough granularity that you don't get spammed inside one project, fine-enough that a new `/Users/x/dev/` project warns separately from `/Users/x/Documents/` work.

On `outside-enabled-roots` outcome:

- Cwd-root NOT in `seen_outside_roots` → write stderr line: `gvm-hooks: cwd <root> is outside enabled_roots; framework not enforcing here. Run \`python -m gvm_hooks enable <root>\` if this was unintentional.` Add the cwd-root to the set.
- Cwd-root IN `seen_outside_roots` → no stderr line; just the audit record.

The exit code stays 0 in both cases — Claude Code is told to proceed. The stderr line is informational; the user sees it in the Claude Code output the first time and can choose to act.

**(2) Startup validation of `enabled_roots`.** On every hook fire, immediately after reading `~/.claude/gvm/config.toml` and before stage 1.5, the runtime checks: every entry in `enabled_roots` must (a) exist as a directory on disk, (b) be readable. If any entry fails:

- exit 1 BLOCK
- audit `outcome=error`
- stderr: `gvm-hooks: enabled_roots entry <path> not found or unreadable. Edit ~/.claude/gvm/config.toml or run \`python -m gvm_hooks repair-config\`.`

This catches the "skills directory moved" failure at the very next tool call, not whenever the practitioner happens to look at the audit log.

**Consequences:**

- A new project directory produces ONE stderr warning, then quiet. The user can choose to enable the path or ignore it. Either way, they made an explicit decision after seeing the warning.
- A deleted `enabled_roots` entry blocks every tool call until fixed. Loud failure, immediately visible. (This is a recoverable failure; `repair-config` removes broken entries with confirmation.)
- The startup validation cost is one `os.path.isdir` call per `enabled_roots` entry per hook fire. With typical 1-3 entries, sub-millisecond — negligible against the GE-N1 200ms budget.
- The first-seen check is one set membership test against `seen_outside_roots`. O(1).

---

### ADR-RT-009 — Manifest-disappearance detection via auto-registration

**Status:** Accepted

**Context:** A naive "no manifest → exit 0" rule cannot distinguish a skill that legitimately has no rules from a skill whose manifest was deleted, renamed, or path-broken. The second case is silent regression — the exact compounding-failure mode the framework exists to prevent (GE-4 fail-closed posture).

**Decision:** Maintain `~/.claude/gvm/registered-skills.json`:

```json
{
  "schema_version": 1,
  "skills": {
    "<skill_id>": {
      "manifest_path": "<absolute path>",
      "last_seen_hash": "<sha256 hex of manifest bytes>",
      "first_registered_ts": "<ISO-8601>",
      "last_seen_ts": "<ISO-8601>"
    }
  },
  "sessions": {
    "<session_id>": "<ISO-8601 UTC ms-precision Z-suffixed>"
  },
  "seen_outside_roots": ["/Users/practitioner/Documents", "/Users/practitioner/dev"]
}
```

The top-level `sessions` mapping records the first-hook-fire timestamp per `session_id`. The host adapter (ADR-RT-003) populates `CanonicalEvent.session_start_ts` by: (a) acquiring the registry exclusive lock, (b) looking up `sessions[session_id]`, (c) if absent, inserting `datetime.now(timezone.utc).isoformat(timespec="milliseconds") + "Z"` and persisting via the standard write-fsync sequence, (d) returning the value. Subsequent fires for the same `session_id` read the previously-recorded value. **Implementation status (R14 CR6-2): this four-step algorithm is NOT YET WIRED** — a forward dependency (DR6-C6). The current `_resolve_session_start_ts` in `host_adapter/claude_code.py` reads the payload `timestamp` when present and otherwise returns `iso_now()`; it does not touch the registry or the `sessions` table. The lock-ordering invariant's "host-adapter `session_start_ts` write" clause therefore describes the target design, not current behaviour. Entries are pruned when `gvm-hooks baselines clean --older-than <dur>` runs (re-purposed for both baseline files and stale session entries) — sessions whose entry is older than the prune window AND have no recent audit records are removed. DR6-C6.

The top-level `seen_outside_roots` array carries cwd-roots that have produced an `outside-enabled-roots` outcome (per ADR-RT-008c first-seen warning logic). It is a registry-level field (not per-skill) because cwd-roots are an observability concern not bound to any single skill. Co-locating it in the registry file (rather than a separate `seen-outside-roots.json`) lets both fields share the same `flock` lock window, avoiding a second per-fire lock acquisition. The lock target is the registry file itself (mode 0600), same lock-write-fsync-unlock sequence as the audit writer in ADR-RT-006. **Side-effect of intentional registry reset:** deleting `registered-skills.json` clears not only the registered-skill set but also `seen_outside_roots` (re-fires first-seen warnings on next sessions) AND `sessions` (the next fire of any pre-existing session_id captures a fresh `session_start_ts` for that session). Document this in the recovery playbook. DR6-C14.

On hook fire, after `host_adapter.parse` produces a `CanonicalEvent`, the runtime resolves the skill_id from the working directory's nearest enclosing skill folder (the same lookup used by `manifest.load`). Then:

| Registry state | Manifest state | Action |
|---|---|---|
| Skill NOT in registry | Manifest present, loads | Add to registry, evaluate rules, exit normally |
| Skill NOT in registry | No manifest, has `SKILL.no-rules` | Add to registry as opted-out; audit `outcome=explicitly-no-rules`, exit 0 |
| Skill NOT in registry | Neither manifest nor `SKILL.no-rules` | **fail-closed per ADR-RT-008b**: exit 1 BLOCK with `init`/`opt-out` hint. (Previous "exit 0, debug log only" row was stale — DR6-C18.) |
| Skill IN registry | Manifest present, hash unchanged | Evaluate rules; update `last_seen_ts` |
| Skill IN registry | Manifest present, hash changed | Evaluate rules; update `last_seen_hash` + `last_seen_ts` (manifests are edited normally) |
| Skill IN registry | No manifest at recorded path | **fail-closed**: exit 1, BLOCK, stderr `gvm-hooks: registered skill "<id>" missing manifest at <path> (last seen <ts>). Run \`python -m gvm_hooks unregister <id>\` if removal was intentional.` |

The registry file is written under the same `flock`-protected pattern as the audit log (ADR-RT-006) — concurrent skill invocations cannot interleave registry mutations.

Provide a `python -m gvm_hooks unregister <skill_id>` CLI command for intentional removals. (Auto-registration is the default path; the CLI is the safety valve.)

**Consequences:** A new skill needs zero ceremony — write a manifest, the first hook fire registers it. A removed skill needs one CLI invocation. A corrupted registry file (same failure shape as audit corruption) → fail-closed with `RegistryCorruptError`, surface the path to the user. The registry is essential state; deleting it loses the "previously seen" set and silently downgrades back to opt-in behaviour — document this as a known recovery path (intentional reset).

---

### ADR-RT-010 — Fail-fast discipline across the load path

**Status:** Accepted

**Context:** McConnell *Code Complete* Ch. 8 — defensive programming demands errors surface at the earliest moment they are detectable. The framework's load path has several distinct failure surfaces; each must fail at the first stage that has enough information to detect it, not be deferred to the hot path.

**Decision:** The following invariants are enforced at the named stage. Each is named explicitly so reviewers can spot regressions where a check drifts later in the pipeline.

| Check | Earliest detection stage | Failure mode |
|---|---|---|
| Manifest file exists at expected path | Stage 3 (registry) for registered skills; never for unregistered | exit 1 BLOCK (registered) / exit 0 (unregistered) |
| TOML is syntactically valid | Stage 4 (`tomllib.load`) | exit 1 BLOCK with `path:line:col` |
| Required top-level fields present (`schema_version`, `rules`) | Stage 4 (schema validator, after parse) | exit 1 BLOCK with field name |
| `schema_version` matches a supported version | Stage 4 (schema validator) | exit 1 BLOCK; reject unknown versions explicitly, do not "best effort" |
| Each rule's `event` is a recognised event string | Stage 4 (schema validator) — NOT deferred to dispatch | exit 1 BLOCK with rule name + event |
| Each rule's `predicate.type` is a registered type | Stage 4 (schema validator) | exit 1 BLOCK with rule name + type |
| Predicate config matches the predicate's schema | Stage 4 — each predicate exports `validate_config(config) -> None`; runtime calls this for every rule on load | exit 1 BLOCK with rule name + offending field |
| Custom predicate module is importable | Stage 4 — `importlib.util.find_spec` runs before lint | exit 1 BLOCK with import error |
| Custom predicate module imports no forbidden symbols | Stage 4 — AST lint (ADR-RT-008) | exit 1 BLOCK with file:line + symbol |
| Registry JSON is well-formed | Stage 3 first read of session | exit 1 BLOCK; `RegistryCorruptError` |
| Two registered skills claim the same `skill_id` | Stage 3 — registry maintains uniqueness invariant on every write | exit 1 BLOCK at the second registration |
| Audit log tail is intact | Stage 5 per-write (`verify_tail`) — NOT deferrable; another process could corrupt between calls | exit 1 BLOCK; `AuditCorruptError` |

**Authoring-time validation:** Provide `python -m gvm_hooks validate <skill_path>` — runs the entire load path (stages 2–4) without firing any hook. Skill authors invoke this before pushing changes; CI invokes it on every commit. The intent is to move every error surface back from "first hook fire" to "before manifest changes are even committed". The validate command exits 0 only if the manifest would load cleanly in production.

**Anti-pattern explicitly rejected:** "Best-effort" recovery from invalid manifest state. If a rule references an unknown predicate type, the runtime does NOT silently skip the rule and evaluate the rest. It rejects the entire manifest. Partial loads hide errors; the framework's purpose is precisely the opposite.

**Consequences:** The validate command is mandatory dev-time tooling, not optional. Documentation must lead with "run validate before committing". CI templates for skill authors include a validate step. The cost is one CLI command per change; the benefit is that no error makes it to runtime that could have been caught at author time.

---

### ADR-RT-011 — One-record-per-rule-evaluation audit invariant (no silent allows)

**Status:** Accepted (P4-C06c amendment, 2026-05-24 — supersedes the original "one record per fire" wording when multiple rules match a single event)

**Context:** Several legitimate paths produced exit 0 with no audit record: skill not opted in, no enclosing skill folder, no rules selected for the current event. Each is a correct outcome, but together they leave the operator unable to distinguish "framework is alive and working" from "framework is silently dead". The framework's purpose is mechanical enforcement; an invisible runtime is the worst-of-both: practitioners assume coverage that does not exist.

The original ADR specified "one audit record per fire" under the assumption that at most one rule would match any given event. P4-C06c lifted that assumption (the runtime evaluates ALL matching rules per fire, not just `matches[0]`). The successor contract makes the unit of audit the rule evaluation, not the fire.

**Decision:** **Every hook fire writes one audit record per matching rule evaluated.** A fire with zero matches produces one synthetic record (`outcome=registered-no-match`); a fire with N matches produces N records keyed by their respective `rule_name`. The `outcome` field carries one of the values below. `pass` / `block` / `warn` / `error` were already specified; the four no-rule / synthetic variants close the silent-allow gaps.

For the common case of single-rule manifests, behaviour is unchanged (one match = one record = "one per fire"). The amendment only widens the contract — no prior single-rule test changes semantics.

| `outcome` | Stage | Meaning | Exit code |
|---|---|---|---|
| `outside-enabled-roots` | 1.5 | Cwd outside `~/.claude/gvm/config.toml` `enabled_roots` (explicit user config) | 0 |
| `explicitly-no-rules` | 2 | Skill folder has `SKILL.no-rules` marker (explicit opt-out) | 0 |
| `registered-no-match` | 5 | Manifest loaded, evaluated, no rule matched this event | 0 |
| `pass` | 5 | One rule evaluation passed (one record per passing rule) | 0 |
| `warn` | 5 | One rule evaluation warned (one record per warning rule) | 0 |
| `block` | 5 | One rule evaluation blocked (one record per blocking rule); dispatch exit code is the aggregate (see precedence table below) | 1 |
| `error` | any | Cwd inside enabled root but no skill resolves; skill missing both manifest AND no-rules marker; manifest/registry/audit corruption; predicate exception (per-rule `on_error` decides the exit-code contribution); lock-timeout | 0 or 1† |
| `tail-check-pass` | 5+ (Stop only) | Tail-check assertion passed at Stop (cross-skill-contracts ADR-CS-002) | 0 |
| `tail-check-fail` | 5+ (Stop only) | Tail-check assertion failed at Stop | 1 |
| `tail-check-not-yet-run` | 3 (consumer-block check) | Consumer skill fired but upstream producer has run no tail-check for this contract yet (first-run tolerance) | 0 |
| `proceeding-with-stale-upstream` | 3 | Consumer ran with `accept-stale` override consumed (ADR-CS-004) | 0 |

† `error` exit code splits on the per-rule `on_error` policy: `on_error="continue"` contributes precedence-level `error-continue` (exit 0 if it is the worst outcome); `on_error="fail-closed"` contributes `error-fail-closed` (exit 1 if it is the worst outcome). The audit record's `outcome` field is `error` either way; the policy distinction lives in `rule.on_error` and is collapsed into the aggregator.

**Multi-rule aggregate exit-code precedence (P4-C06c).** When a fire produces N rule evaluations, the dispatch exit code is determined by the worst precedence level across all evaluations:

| Precedence level | Source outcome | Exit-code contribution |
|---|---|---|
| 0 | `pass` | 0 |
| 1 | `error` + `on_error="continue"` | 0 (advisory) |
| 2 | `warn` | 0 (advisory) |
| 3 | `error` + `on_error="fail-closed"` | 1 |
| 4 | `block` | 1 |

The dispatch exit code is `1 iff the worst evaluation reaches level 3 or higher`, else `0`. A fire that has one `warn` and one `block` exits 1 (block wins); one `pass` and one `warn` exits 0 (warn is advisory); one `block` and one `error+continue` exits 1 (block wins). The runtime authority is `_OUTCOME_PRECEDENCE` in `gvm_hooks/runtime.py`.

The canonical outcome set is `cross-cutting.md §4.4 KNOWN_OUTCOMES`; extending it requires updating that single source. `error-continue` and `error-fail-closed` are aggregator-internal precedence keys, NOT audit-record outcomes — they never appear in the `outcome` field of a record.

The `unregistered-no-manifest` outcome from earlier drafts is **removed** — see ADR-RT-008b. There is no longer any "implicit allow by absence of file" path.

The audit record is written by stage 6 (`emit_decision`) regardless of stage outcome. For `error` outcomes where the audit log itself is the failure surface, the record is written to stderr instead and the user sees the failure at the next tool call (Claude Code surfaces stderr).

**Consequences:**

- **No silent failure modes remain.** Every observable behaviour produces an audit record. Coverage gaps (skills running without rules) become greppable: `gvm-hooks audit tail --outcome unregistered-no-manifest`.
- Audit volume increases — every tool call adds ~N lines (~500–800 bytes each in practice; `predicate_context` + `context.args` dominate the per-record payload), where N is the number of rules matching the fire's event. Post-P4-C06c amendment: a fire matching 3 rules emits 3 records, not 1. For typical manifests (1-3 rules per event), the per-fire delta is small; document expected growth and recommend `> 100 MB` as the manual-rotation trigger.
- The `gvm-hooks status` CLI command (added alongside `validate` and `unregister`) summarises the last N hook fires by `outcome`, giving practitioners a one-glance view of "is the runtime alive and what is it doing?".
- A practitioner whose framework is silently broken (registry deleted, manifest moved, runtime not in PATH) sees the absence of records on `gvm-hooks audit tail` — the silence itself becomes the signal, because the invariant is "there should be one per fire".

**Rejected alternative:** Log only on `block`/`warn`/`error`. This was the previous behaviour and is the source of the silent-failure problem. Practitioners cannot distinguish a runtime that is correctly evaluating zero-rule events from a runtime that has crashed.

---

### ADR-RT-012 — Active surfacing via `gvm-hooks status`

**Status:** Accepted

**Context:** Audit records are passive — a practitioner has to look at them. The framework needs an active surface that fails loudly when the framework itself is in a degraded state, so CI / pre-commit hooks / startup scripts can detect drift without manual log inspection.

**Decision:** `python -m gvm_hooks status [--since=DURATION] [--exit-on-error]` reads the audit log and reports:

```
gvm-hooks status (last 24h)
  rules evaluated:   12,341
  pass:              12,289 (99.6%)
  warn:                   0
  block:                 47
  error:                  5      ← non-zero count
  outside-enabled-roots: 8,902
  explicitly-no-rules:   12 skills (showed at least one event)
  skills in BLOCKED state (missing both files): 1
    └── /Users/x/.claude/skills/foo  (last seen 2026-05-13)
  registered skills with manifest hash drift since: none

Exit code: 1   (--exit-on-error: any 'error' outcome OR any BLOCKED-state skill OR any missing enabled_roots entry)
```

Exit code 0 iff ALL of: (a) zero `error` outcomes since `--since` (default 24h), (b) zero skills in BLOCKED state (registered but missing both manifest and `SKILL.no-rules`), (c) every `enabled_roots` entry exists and is readable on disk. Otherwise exit 1. The three conditions match GE-N11 verbatim and are tested by TC-GE-N11-01/02/03 + the new TC-GE-N11-04 (missing enabled_roots).

CI integration: `gvm-hooks status --since=1h --exit-on-error` as a step. If the framework has been degrading, the build fails — the practitioner cannot ignore the audit log.

**Consequences:** Closes the "audit log is just another silent file" gap. Practitioners get an active assertion they can wire into their workflow. The status command itself uses the same fail-closed posture: if the audit log is corrupt, status exits 1 and surfaces the corruption.

---

### ADR-RT-013 — Module layout

**Status:** Accepted

```
src/gvm_hooks/
├── __main__.py             # CLI: dispatch | validate | init | opt-out | enable | repair-config | register | unregister | status | migrate | new-rule | precommit | install-precommit | predicates (lint --drift) — ADR-RA-012/013
├── config.py               # ~/.claude/gvm/config.toml read (enabled_roots) (ADR-RT-008b)
├── _platform.py            # POSIX/Windows dispatch for lock/timeout/spawn (ADR-CC-004)
├── runtime.py              # dispatch() entry point
├── manifest.py             # load + validate TOML
├── validate_cli.py         # `python -m gvm_hooks validate <skill>` (ADR-RT-010)
├── migrate.py              # `python -m gvm_hooks migrate <skill>` — scan prose, emit draft manifest + report (ADR-RA-009, ADR-RA-009b)
├── new_rule.py             # `python -m gvm_hooks new-rule <skill>` — scaffold rule from template (ADR-RA-010)
├── precommit.py            # `python -m gvm_hooks precommit` + `install-precommit` — pre-commit hook for contract-shaped prose (ADR-RA-011)
├── templates/rule-template.md   # rule-authoring template shipped with framework (ADR-RA-010)
├── registry.py             # registered-skills.json read/write + auto-register (ADR-RT-009)
├── errors.py               # GvmError, ManifestError, ConfigError(ManifestError), EnforcementError, AuditCorruptError, AuditLockError, RegistryCorruptError, PromotionBlockedError(ManifestError) (R11 SP-R11-B1 fix — was missing from this layout comment when R10 added the class to ADR-CC-006)
├── predicates/__init__.py  # registry: type-string → Callable
├── predicates/_protocol.py # canonical Predicate type protocol + evaluate signature (rule-authoring ADR-RA-006 — DR7-D-01)
├── predicates/_shared.py   # PredicateSchema + shared validators (validate_tool, validate_match_block, compile_match, resolve_source_paths, args_match_path); _RECOGNISED_TOOLS canonical constant (ADR-RT-015)
├── predicates/_lint.py     # ast-based import lint (ADR-RT-008)
├── _audit_record.py        # full-schema audit-record builders: build_full_audit_record, build_error_audit_record, cap_predicate_context (P2-C08, P9-C05, P9-C06); module-private constants PREDICATE_CONTEXT_OVERSIZE_REASON, _PAYLOAD_FIELD_CAPS, _LIST_FIELD_CAPS — distinct from `audit/_record.py` (future demand-driven typed dataclass, P6-C07)
├── audit/_record.py        # AuditRecord frozen dataclass (observability §5.1) — RESERVED for P6-C07 (typed dataclass form). Until P6-C07 lands, full-schema record construction lives in top-level `_audit_record.py` (R10 I-6).
├── audit/outcomes.py       # KNOWN_OUTCOMES canonical immutable set (cross-cutting §4.4 — DR7-D-03)
├── audit/writer.py         # append() with flock+fsync (ADR-RT-006, RT-007)
├── audit/query.py          # read iterator for exit assertions; LOCK_SH on dispatch path (DR6-C11)
├── host_adapter/claude_code.py  # parse(stdin) → CanonicalEvent  (ADR-RT-003)
├── contracts.py            # contract-registry.toml read + cache; AcceptStaleOverride logic; consumer-block at stage 3 (cross-skill-contracts ADR-CS-003, ADR-CS-004)
├── tail_check.py           # run_all() at Stop; lifts AssertionResult → TailCheckResult (cross-skill-contracts ADR-CS-002)
├── baselines.py            # capture/read/cleanup baselines/<skill>-<session>.json (cross-skill-contracts ADR-CS-002b)
├── assertions/__init__.py  # registry: assertion-type → module
├── assertions/file_line_count.py
├── assertions/content_shape.py
├── assertions/paired_files.py     # SIGNATURE EXCEPTION: receives full baselines mapping (DR5-C10)
├── _text.py                # normalise_section_name (rule-authoring ADR-RA-001 canonical impl)
├── observability/summary.py # automatic end-of-run summary on Stop (observability ADR-OB-004 / DR5-C6)
└── _types.py               # CanonicalEvent, DispatchPlan, PredicateResult, Rule, RuleManifest, AcceptStaleOverride, BaselineFile, BaselineState, AssertionResult, TailCheckResult, TailCheckSpec, AssertionSpec, Contract, ContractRegistry
```

`runtime.py` has only stdlib imports. `manifest.py` imports `tomllib`. `predicates/*` are loaded lazily (the runtime imports the predicate module only when a rule references that type).

### ADR-RT-014 — `predicate_context` bound is structural, not advisory (P9-C06)

**Status:** Accepted (2026-05-22).

**Context.** Observability §5.1 declared a 4 KB bound on `predicate_context` from project inception (DR6-C16) but no chunk enforced it. P9-C05's review surfaced this as a pre-existing spec/code divergence. A subsequent audit across all registered predicates (`tool-sequence`, `artefact-existence`, `citation-extraction`, `roster-validation`) found that two of the four — `artefact-existence` and `citation-extraction` — carry unbounded list shapes (`matches`, `source_paths`) in their `PredicateResult.context`. Broad globs or large source-file scans plausibly produce predicate contexts exceeding 4 KB. The bound therefore cannot remain advisory.

**Options.**

1. **Relax the spec to "best effort".** Change observability §5.1 wording to "typically bounded to 4 KB". No code change. Pro: zero implementation cost. Con: dishonest audit trail — the spec describes durability the system does not actually provide. Reviewers, downstream consumers, and `verify_tail`'s 64 KB window assumption all depend on the bound being real.

2. **Per-field cap in `_PAYLOAD_FIELD_CAPS` only.** Extend P9-C05's helper to cover the list-shaped fields (`matches`, `source_paths`). Pro: minimal new code; reuses P9-C05's sentinel shape. Con: cannot bound the whole-object size — a future predicate could ship a single large unnamed field. Spec at observability.md:62 explicitly describes a *collapse rule* over multi-rule fires; per-field capping does not implement collapse.

3. **Cap-and-collapse algorithm (selected).** Four-step sequence (§4.4): measure → per-entry truncation → collapse rule entries by priority → whole-object fallback sentinel. Composes with P9-C05's per-field helper (step 2) and matches the collapse-rule design already in the spec. The fallback (step 4) guarantees the bound is structural regardless of input pathology (Kleppmann, DDIA Ch. 11 — cap-and-shed under bounded memory; Fagan — every exit path has a defined post-condition).

**Decision.** Option 3.

**Consequences.**

- The cap constant (`_FIRE_ARG_PAYLOAD_CAP_BYTES`) is now shared across two distinct enforcement sites (`context.args` per-field, `predicate_context` whole-object). DRY (Hunt & Thomas): one constant, two helpers, one cap.
- Multi-rule fires gain a new metadata key `_collapsed_rules` when step 3 activates. Consumers iterating `predicate_context` keys MUST skip metadata keys (any key prefixed `_`) when treating remaining keys as rule names.
- The four sentinel variants share the `_truncated: true` discriminator (with `_list_truncated` for the list-tail marker — see §4.4 sentinel-shape locality table). A consumer that reads any field value `v` may check `isinstance(v, dict) and v.get("_truncated") is True` once and handle all variants uniformly.
- Algorithm is pure; replay determinism is preserved.
- Verify_tail's bounded-record-size invariant is now structural, not statistical. P9-C04 + P9-C05 + P9-C06 jointly close the dogfood-surfaced defect class.

**Supersedes:** none. Original observability.md:62 prose described the collapse rule but had no enforcement chunk.

### ADR-RT-015 — `predicates/_shared.py` + declarative `PredicateSchema` mechanism

**Status:** Accepted (2026-05-23). Encodes GE-8 (predicate signature contract) and GE-N2 (determinism) by construction.

**Context.** Five predicates (`tool_sequence`, `citation_extraction`, `content_shape`, `paired_file`, `session_presence`) each carry their own copies of common validators: tool-string membership, match-block shape, regex compilability, path/path_glob/path_in_payload resolution, args-context path matching. Hunt & Thomas rule of three is met *and exceeded*. Independently, ADR-CC-006 requires `validate_config` and `evaluate` to re-guard the same rejection axes (so a caller bypassing `validate_config` gets a typed `ConfigError`, not a silent vacuous pass). Author discipline + reviewer catches enforce this today; P4-C01c pass-2 review found 7 axes that needed re-guarding in `evaluate` when pass-1 had enumerated only 1. The symmetry-gap is a defect *class*, not a single bug — every new predicate inherits the risk.

**Options.**

1. **Imperative `_shared.py` only.** Extract the duplicated helpers as-is. Each predicate still hand-writes its `validate_config` and matching `evaluate` re-guards. Pro: minimal blast radius; one chunk closes the DRY pressure. Con: leaves the symmetry-gap defect class intact — every future predicate author still must remember every axis their own `validate_config` checks and re-guard them all in `evaluate`. The class persists.

2. **Declarative `PredicateSchema` (selected).** Each predicate declares a `PredicateSchema` instance describing its accepted keys, types, and constraints (tool-string, match-block, regex). `validate_config(config, schema)` and `evaluate`'s defensive re-guard layer both derive from the schema by construction (Fowler: refactor to remove the *need* for the check). The shared module exposes the schema dataclass + the derivation primitives + the per-axis validators imperative-mode predicates can still call individually. Pro: eliminates the failure mode by construction; ADR-CC-006 symmetry holds mechanically rather than by discipline; future predicates declare the schema once. Con: bigger refactor; 6-predicate migration; introduces a new abstraction (schema dataclass) the codebase must learn.

3. **Status quo + lint-only.** Keep duplicated helpers; ship a mechanical lint (ADR-RA-012) that asserts symmetry post-hoc. Pro: smallest code change. Con: detects after the fact rather than preventing by construction; leaves DRY pressure unresolved.

**Decision.** Option 2.

**`PredicateSchema` contract (boundary form).** The dataclass lives in `predicates/_shared.py`. Field table:

| Field | Type | Required | Purpose |
|---|---|---|---|
| `predicate_type` | `str` | yes | Predicate-type string (`"tool-sequence"`, `"session-presence"`, ...) — used in `ConfigError.predicate_type`. |
| `required_keys` | `frozenset[str]` | yes | Config keys whose absence raises `ConfigError(field_name=<key>, reason="missing required key")`. |
| `optional_keys` | `frozenset[str]` | yes | Config keys whose absence is legal. Union of `required_keys` and `optional_keys` is the accepted-keys set; any extra key in config raises `ConfigError`. |
| `axes` | `tuple[Axis, ...]` | yes | Ordered tuple of `Axis` records (see below). Each axis maps to exactly one `ConfigError`-raising site in the derived `validate_config` AND in the `evaluate` re-guard layer. The set of axes IS the symmetry-invariant set ADR-RA-012 L2 checks. |
| `cross_axes` | `tuple[CrossAxis, ...]` | no (default `()`) | Cross-field constraints walked AFTER per-`Axis` dispatch (P4-C01e-prep extension). Each `CrossAxis` maps to exactly one `ConfigError`-raising site in both `validate_config` and `reguard`. Backwards-compatible: schemas declared before the extension (`tool_sequence`, `session_presence`) omit this field and the schema mechanism treats it as empty. |

**`Axis` record.** Enumerated record with five fields: `field_name: str` (the config key the axis guards), `constraint_kind: Literal[...]` (the validation category — see enumeration below), `sub_key: str | None` (for `"match-block"` and `"regex"` axes, the sub-key being guarded; e.g. `"path_regex"` inside `anchor_arg_match`), `prefix: str | None = None` (for `"prefix"` axes, the literal the value must start with; default `None`, ignored for other kinds), and `choices: tuple[str, ...] | None = None` (for `"enum"` axes, the permitted string values; default `None`, ignored for other kinds). The `(field_name, constraint_kind, sub_key, prefix, choices)` tuple is the canonical axis identifier ADR-RA-012 L2 compares — every field is identity-distinguishing.

**`constraint_kind` enumeration.** Eight values: four core, three added by P4-C01e-prep (Path B), one added by P4-C02 (Slice F):

- `"required"` — `field_name` must be present in config.
- `"tool"` — `config[field_name]` must be a string in `_RECOGNISED_TOOLS`.
- `"match-block"` — `config[field_name]` must be a `Mapping`; if it contains the key named by `sub_key`, that sub-value must be a string.
- `"regex"` — `config[field_name][sub_key]` must be a string compilable as a Python regex.
- `"non-empty-string"` (P4-C01e-prep) — `config[field_name]` must be a non-empty string. Covers `paired_file.primary_path_arg`, `paired_file.primary_suffix`, `paired_file.pair_suffix`, `roster_validation.resolver_scripts_dir`, `roster_validation.roster_root`.
- `"int-positive"` (P4-C01e-prep) — `config[field_name]` must be an int (rejecting `bool` as a subclass) ≥ 1. Backfills the P4-C01d I-3 imperative guard for `tool_sequence.within_next_n_calls` into the schema; covers `paired_file.within_next_n_writes`.
- `"prefix"` (P4-C01e-prep) — `config[field_name]` must be a string starting with the literal in the axis's `prefix` field. Covers `paired_file.primary_suffix`/`pair_suffix` `.`-prefix check.
- `"enum"` (P4-C02) — `config[field_name]` must be a string equal to one of the literals in the axis's `choices` tuple. Covers `side_effect.expected_change ∈ {"created", "modified", "deleted"}`.

**`CrossAxis` record (P4-C01e-prep; `at-most-one-of` added P42-C02).** A rejection axis that spans two or more named config fields, distinct from `Axis` because the constraint cannot be evaluated against a single field in isolation. Three fields: `field_names: tuple[str, ...]` (the fields the constraint references), `kind: Literal["must-differ", "xor-one-of", "at-most-one-of"]` (the cross-axis constraint category), `id: str` (the short identifier surfaced in the raised `ConfigError.field_name` — e.g. `"primary_suffix vs pair_suffix"` for must-differ, `"path|path_glob|path_in_payload"` for xor-one-of).

**`CrossAxis` kind enumeration.** Three values:

- `"must-differ"` — every pair of named fields in `field_names` must hold pairwise-distinct values. Equality between any two raises. Covers `paired_file` `primary_suffix != pair_suffix`.
- `"xor-one-of"` — **exactly one** of the named fields must be present in config. Zero or more-than-one raises. Covers `content_shape` path-form XOR (`path` XOR `path_glob` XOR `path_in_payload`) and assertion-kind XOR (`must_match_regex` XOR `must_contain` XOR `must_be_valid_json` XOR `must_be_valid_toml`).
- `"at-most-one-of"` — **zero or one** of the named fields may be present. Two or more raises; zero passes. Added P42-C02 (path-glob-semantics ADR-PG-004 §3) for the deprecated-alias guard on optional-but-mutually-exclusive pairs — `paired_file` (`primary_arg_glob`, `primary_path_glob`) and `triage_bypass` (`arg_path_denylist`, `path_denylist`) — where the field is optional (a glob-less / denylist-less rule is the legacy default), so `xor-one-of` (which rejects zero) would be wrong.

**Exposed attribute.** Every predicate module exports its schema as the module-level constant `SCHEMA: PredicateSchema = PredicateSchema(...)`. This is the canonical attribute name ADR-RA-012 L1/L3 looks up.

**Consequences.**

- A new `predicates/_shared.py` module is added to the module layout (ADR-RT-013) carrying: (a) the `PredicateSchema` dataclass + the `Axis` record + the schema-derivation primitives, (b) the named shared validators (`validate_tool`, `validate_match_block`, `compile_match`, `resolve_source_paths`, `args_match_path`), (c) the canonical `_RECOGNISED_TOOLS` constant (currently re-declared per predicate).
- All six existing predicate modules migrate to consume `_shared.py`. **Migration semantics: replace, not decorate.** Each predicate's existing imperative `validate_config` body is removed; the canonical entry becomes a one-line delegate to `_shared.validate_config(config, schema=SCHEMA)`. The `evaluate` re-guards collapse into a single helper call `_shared.reguard(config, schema=SCHEMA)` invoked once at the top of `evaluate`.
- **The migration IS the parallel-site fix for `tool_sequence`** — porting `tool_sequence` onto the schema mechanism closes the 7-axis ADR-CC-006 gaps that `session_presence` was fixed against (`feedback_parallel_site_grep_when_fixing`).
- The schema mechanism is *declarative for the symmetry layer, imperative for the predicate logic*. A predicate's `evaluate` body still hand-writes its scan and pass-kind logic; only the input-validation perimeter is schema-derived. **Authoring decision rule:** if the check gates whether `evaluate` runs at all (rejects the config before any scanning), it belongs in the schema. If it changes how `evaluate` runs (drives scan logic, pass-kind selection), it stays imperative. Mixed cases (e.g. a missing optional key that downgrades scan to "skip all records") go in the imperative path — schema validation must not encode scan semantics.
- A `ConfigError` raised by the schema layer carries the same four-field shape as the existing hand-written `ConfigError` raises (per ADR-CC-006): `rule_name`, `predicate_type`, `field_name`, `reason`. **Caller-injection pattern:** the schema layer raises with `rule_name=None` (the schema does not know which rule instance triggered it; `None` is the constructor default and the semantically honest "unknown" value rather than the empty string). The manifest-load wrapper (`manifest.py::load`) catches the schema-raised `ConfigError` and re-raises as a `ManifestError` whose f-string interpolates the current rule's `name` directly into the message text. Wire-format invariance for downstream consumers (stage-4 error surface, test assertions) that read the rendered message string is preserved; consumers introspecting the raw `ConfigError.rule_name` field on a schema raise must accept `None`.
- `session_presence`'s pass-2 `_compile_match` behaviour (raise `ConfigError` on `re.error`, not silently degrade) becomes the canonical behaviour for all predicates via the shared `compile_match`. This is a *behaviour change* for `tool_sequence` (which previously returned `None` on malformed regex) — but `validate_config` already rejects malformed regex before `evaluate` runs, so the change is a defensive backstop, not a user-visible semantic shift.
- The lint mechanism in ADR-RA-012 becomes a *cross-check* on the schema layer rather than the sole enforcement surface. Schema correctness is enforced at runtime; the lint is a CI-time invariant check.
- ADR-RT-013's module layout updates: `predicates/_shared.py` is named alongside `predicates/_protocol.py` and `predicates/_lint.py`. The `__main__.py` subcommand list extends with `predicates` (carrying the `lint` subcommand and `--drift` flag per ADR-RA-012/013).

**Migration shape.** Three chunks (P4-C01d / P4-C01e / P4-C01f — see implementation-guide §2A Phase 4). **Proving-ground choice: `tool_sequence`** lands together with the schema dataclass in P4-C01d (Fairbanks risk-driven: `tool_sequence` carries three named parallel-site defects per forward-note; isolating the riskiest migration as the proving ground exposes schema edge-cases on the controlled isolation rather than on the five-predicate batch). The remaining five predicates (`session_presence` ✓-already-fixed, `citation_extraction`, `content_shape`, `paired_file`, `roster_validation`) migrate in P4-C01e — including `session_presence` and the two Done predicates (`content_shape` / `paired_file`), because `_shared.py` did not exist when they shipped and they carry their own hand-written copies of the validators. The lint CLI ships as the third chunk (P4-C01f).

**Supersedes:** none. ADR-CC-006 (cross-cutting error model) remains the canonical statement of the typed-error contract; this ADR is the enforcement-by-construction mechanism for the contract-symmetry sub-rule.

---

### ADR-RT-016 — `UserPromptSubmit` event wiring for LLM-actor visibility

**Status:** Accepted

**Context:** GE-33 requires a per-turn context-injection surface that makes recent runtime `warn` / `block` / `error` outcomes visible to the LLM agent before it acts. Observability ADR-OB-006 names the surface and the data flow; this ADR specifies the runtime-side wiring — how the existing dispatcher and host adapter accommodate the new event kind without breaking the three existing kinds.

**Decision:** The host adapter (`gvm_hooks.host_adapter.claude_code.parse`) accepts a fourth canonical kind: `UserPromptSubmit`. Wiring follows the existing toolless-event pattern (`Stop`):

- `_TOOLLESS_KINDS` (the frozenset declared in `host_adapter/claude_code.py`) is extended to include `UserPromptSubmit` alongside `Stop`. `_CANONICAL_KINDS` (the union of toolful + toolless) extends mechanically.
- `parse(stdin_bytes)` returns a `CanonicalEvent` with `kind="UserPromptSubmit"`, `tool=None`, `args={}` (empty mapping — toolless), `result=None`, `session_id` from the payload, `session_start_ts` resolved by `_resolve_session_start_ts` (same path as `Stop`), `audit_path` from the registry path resolver.
- The dispatch state machine (ADR-RT-002) does NOT evaluate manifest rules for `UserPromptSubmit` events in v1. The event is reserved for the LLM-visibility hook; rules CAN be bound to it in a later release if a use case emerges (e.g. a rule that gates prompts containing forbidden content). Until then, the manifest schema (rule-authoring ADR-RA-001 `Rule.event`) treats `UserPromptSubmit` as a legal-but-unused value and the loader warns if a rule binds to it ("no enforcement path exists for UserPromptSubmit in v1").

**Registration model (R10 SP-C1 + D Minor 5 fix — clarifies "subprocess" ambiguity):** `gvm-hooks visibility emit` is registered DIRECTLY in `~/.claude/settings.json` as the `UserPromptSubmit` hook command — Claude Code invokes it as its own standalone process. `gvm-hooks visibility emit` does NOT go through `gvm_hooks.runtime.dispatch`; it does NOT enter the 8-stage pipeline (ADR-RT-002). The host adapter's `parse` function still recognises `UserPromptSubmit` payloads for completeness (so that if a future use case routes `UserPromptSubmit` through `dispatch`, the adapter can return a valid `CanonicalEvent`), but in v1 the production data-flow is: Claude Code → `gvm-hooks visibility emit` → exit (single process; observability §4.3). This preserves `host_adapter/claude_code.py`'s single responsibility (payload parsing only — no dispatch / subprocess-spawn behaviour); the GE-N5 grep-verifiable boundary remains intact. The earlier ADR text saying "the host adapter's `UserPromptSubmit` handler invokes this CLI directly (subprocess)" is corrected here — there is no internal subprocess; the CLI is the registered hook entry point.

**ADR-RT-011 invariant exception (R10 SP-C2 fix — closes the silent-exemption gap):** ADR-RT-011 ("every hook fire writes one audit record per matching rule, including pass-through outcomes") is hereby extended with an explicit exception clause for reserved event kinds that do NOT enter the rule-dispatch pipeline. `UserPromptSubmit` fires write ONE audit record per invocation via `gvm-hooks visibility emit` (NOT zero records): `outcome=visibility-emitted` when at least one row was surfaced; `outcome=visibility-empty` when the lookback window was empty. Both are added to `KNOWN_OUTCOMES` (cross-cutting §4.4) in the same R10 amendment cycle. Rationale: the "no silent failure modes" invariant applies uniformly — the visibility hook must be observable in `gvm-hooks status` and `gvm-hooks audit` just like any other hook fire. The two new outcomes are recorded by `visibility.collect` before exit (write-through `audit.writer.append` per the standard path).

**Consequences:**

- One-line extension to `_TOOLLESS_KINDS`; no change to predicate code; no change to the `CanonicalEvent` schema beyond the literal type widening already recorded in ADR-RT-003.
- Latency budget: GE-N1's ≤200 ms p95 applies; the visibility hook's typical cost is ≤50 ms (audit query against a 1-hour window with ~100 records). The hook MUST NOT acquire the audit-log exclusive lock — it uses `acquire_lock=False` (operator-CLI default per observability §5.2). Concurrent writers are not starved.
- Fail-open posture (ADR-RT-001 — don't break Claude Code): a parse failure, audit corruption, or lock unavailability inside the visibility hook emits one line of stderr diagnostic and exits 0 with no `additionalContext`. The runtime never blocks a user turn because of a visibility-surface error. **Audit-write OSError on this hook's emit path is governed by the explicit carve-out in ADR-RT-001** ("Carve-out — audit-write OSError on the visibility CLI emit path"): immediate stderr surface, exit 0 preserved, no silent swallow. P10-C04 implements; the carve-out is the spec authority.
- Future events (e.g. `Notification`, `SessionStart`, `SubagentStop`) follow the same wiring shape — extend `_TOOLLESS_KINDS` or `_TOOL_EVENT_KINDS`, document the dispatch decision (rule-bound vs reserved), specify the call site.

---

### ADR-RT-017 — Manifest-load `surface_ready` guard for warn→block promotion

**Status:** Accepted

**Context:** GE-34 requires that no rule promote from `warn` to `block` mode in any skill's manifest until the LLM-actor visibility surface (GE-33 / ADR-OB-006) is operational. Without the visibility surface, a `block` outcome reaches the LLM only as a tool error stripped of methodological context — the rule name, the predicate's reason, the manifest path are all absent. The agent has no way to self-correct, retry coherently, or surface a useful message to the practitioner. The guard prevents the agent's experience from regressing relative to the (already-suboptimal but at least non-blocking) `warn` mode.

**Decision:** At manifest-load time (stage 4 of the dispatch state machine, ADR-RT-002 — `load_manifest`), the runtime enforces a transition guard for any rule whose `enforcement = "block"` value differs from its prior recorded enforcement. The guard reads `~/.claude/gvm/config.toml` `[visibility]` table's `surface_ready` key (cross-cutting §4.1 — `false` by default; `true` only after `gvm-hooks visibility confirm-ready` writes it):

- **Prior enforcement tracking.** The runtime maintains a per-rule enforcement history in the existing skills-registry (`~/.claude/gvm/registered-skills.json`) — extending the per-skill entry's schema to include a `rule_enforcement_history` mapping. Schema bump: `schema_version` increments from 1 to 2; a v1 registry migrates lazily on first read (`migrate_registry_v1_to_v2` populates `rule_enforcement_history` as an empty mapping `{}` for every existing skill; existing rules' first `block` is treated as the initial state, not a promotion, on the first v2 load — see Migration clause below).

  **`rule_enforcement_history` field shape (R10 MP-5 fix — explicit field table):**

  | Field | Type | Optional | Purpose |
  |---|---|---|---|
  | `rule_enforcement_history` | object (JSON) | no — but defaults to empty object `{}` when no rules have ever been evaluated under this skill | Maps each `rule_name` (string) to the last-successfully-evaluated `enforcement` literal (one of `"warn"` / `"block"`). Absent key for a `rule_name` means no prior evaluation has been recorded — read via `.get(rule_name, None)` with `None` interpreted as "no prior history" (initial-state rule per the Promotion detection clause). Never `null`; never absent at the per-skill-entry level. Initial value on v1→v2 migration: `{}`. |

- **Promotion detection.** When `load_manifest` parses a rule with `enforcement = "block"`, it looks up the prior recorded enforcement for the same `(skill_id, rule_name)` pair via `rule_enforcement_history.get(rule_name)`. If the prior recorded value was `"warn"`, this is a promotion. (A first-time `block` rule with no prior recorded enforcement is NOT a promotion — initial-state rules are exempt; the framework cannot retroactively gate authoring decisions made before the guard existed.)
- **Guard fires.** On promotion detection, the runtime reads `[visibility].surface_ready` from `DispatchPlanBuilder.config` (the stage-0 cached `load_config()` value — NOT a second filesystem read; R10 Panel C Minor fix — eliminates the stage-4 config re-read ambiguity). If the value is `false` or the key is absent, the runtime REFUSES the manifest load by raising `errors.PromotionBlockedError` (cross-cutting ADR-CC-006):
  - Stderr: a single message naming the offending rule (`rule_name`), the skill (`skill_id`), the prior enforcement (`warn`), the proposed enforcement (`block`), the manifest path, and the explicit CLI command to remediate (`gvm-hooks visibility confirm-ready`).
  - Audit log: one record with `outcome=block`, `reason=warn→block promotion blocked: visibility surface not ready (GE-34)`, `failure_mode=protocol-drift`.
  - Exit code: 1 (fail-closed per ADR-RT-005).
- **Guard passes.** If `surface_ready = true`, the manifest load proceeds normally. The `rule_enforcement_history` is updated **after the first successful stage-6 audit-write for the rule under the new enforcement** — NOT after stage-4 manifest-load success (R10 MP-5 fix — closes the phantom-promotion timing race). Mechanism: the runtime maintains a `pending_promotion` set keyed by `(skill_id, rule_name)` in the dispatch context; entries are added when stage-4 admits a promoted rule, and the post-stage-6 audit-write commit cycle (after a successful `audit.writer.append`) drains the pending set into `rule_enforcement_history` via the same registry-write path the migration uses. If stage 5 or 6 fail for any rule still in the pending set, that rule's history is NOT advanced — the next manifest load sees the prior enforcement and the guard fires again. This ties enforcement-history advancement to observable evaluation evidence rather than to load-time admission.
- **No auto-discovery.** The `surface_ready` flag is set EXCLUSIVELY by `gvm-hooks visibility confirm-ready` (observability §5.5; cross-cutting §4.5 `config.write` contract). The runtime MUST NOT auto-set the flag based on filesystem heuristics (e.g. detecting the presence of a hook script). Per `feedback_no_silent_allows` and the GE-34 fit criterion: silent-true is a defect class.

**Migration clause.** v1 → v2 registry migration treats every rule's existing `enforcement` as the "prior recorded" value on first v2 read. Practical consequence: rules already at `block` in any skill's manifest at v2 cutover are grandfathered (no promotion event fires; their initial state IS `block`). Rules at `warn` get `warn` recorded as their prior state, so the next manifest load that flips them to `block` triggers the guard. The migration runs once per machine; subsequent loads use the v2 schema directly.

**Migration lock discipline (R10 Panel C Minor fix).** The migration rewrite MUST execute within the stage-3 registry-lock window (`flock` exclusive on `registered-skills.json` per ADR-RT-009's existing write pattern). Two concurrent processes both detecting a v1 registry serialise on the flock; the second waits for the first to complete and then sees a v2 registry (no double-migration, no torn write).

**Migration idempotency (R10 Panel D Minor fix).** `migrate_registry_v1_to_v2(registry_path)` is idempotent: when called on a registry whose `schema_version` is already `2` (or higher), the function reads the version field, returns without writing, and acquires no lock. This is the explicit no-op contract for the v2-already-migrated path; the flock-protected migration path applies only when `schema_version < 2`.

**Consequences:**

- One new dispatch-stage hook in `load_manifest` (the promotion-detection check). The check is O(rules-in-manifest); for typical 5–10-rule manifests, the overhead is negligible (<1 ms).
- Schema bump on `registered-skills.json` from `schema_version=1` to `schema_version=2`. The registry loader detects v1 and runs `migrate_registry_v1_to_v2` in place. The migration is idempotent and fail-closed: if the rewrite fails (filesystem error, write race), the loader exits 1 with stderr naming the failure (per ADR-RT-005).
- Composes with ADR-RT-008b (explicit opt-in/opt-out): a skill that opts out via `SKILL.no-rules` has no rules to promote; the guard is a no-op for that skill. A skill that has rules but no visibility-readiness flag MUST set the flag before promoting any rule — there is no "block without visibility" path.
- The guard composes with `feedback_no_silent_allows`: every exit-0 path through manifest-load requires either (a) no promotion, (b) `surface_ready=true`, or (c) explicit author opt-out (the rule itself reverting to `warn`). There is no silent-allow path.
- A future v3 release MAY extend the guard to track promotion direction in both directions (block→warn demotion records the demotion in the history; useful for audit but not for safety). v2 only tracks warn→block.

---

### ADR-RT-018 — Global cross-cutting rules manifest (plugin-wide enforcement)

**Status:** Accepted (resolves the live-rule propagation fork — forward-notes "Live-rule propagation to the shipped plugin manifest"; user decision 2026-05-29 selecting Option B over per-skill duplication)

**Requirement:** GE-35 (global cross-cutting rules manifest — plugin-wide enforcement, Must). Acceptance tests: TC-GE-35-01..08. This ADR is the design realisation of GE-35's five fit criteria (discovery-after-the-enabled_roots-gate, grammar reuse, composition/precedence, absence-and-malformation, promotion safety); the build decomposition is implementation-guide Phase 41 / Slice K.

**Context:** Some rules are *cross-cutting* — they express a discipline that applies to **every** GVM skill, not to one skill's artefacts. Shared rule 1 (cited-expert-must-be-logged) is the canonical example: the citation/activation discipline binds all skills that cite experts, not just `gvm-design-system`. The operator panic kill-switch (`panic-sentinel-halts-writes`) is another: an emergency Write-halt should apply wherever the operator is working, not only under the dogfood skill.

The manifest-discovery contract (ADR-RT-008b, dispatch stage 2) loads **exactly one** manifest per hook fire — `SKILL.rules.toml` in the skill folder enclosing cwd. A rule therefore enforces only when cwd sits under the skill whose manifest carries it. The eight live dogfood rules live solely in `gate-enforcement/SKILL.rules.toml`; they do not fire when cwd is under any other skill. There is no mechanism by which one manifest's rules reach a sibling skill.

Two ways to close the gap were weighed:

- **Per-skill duplication** — author the cross-cutting rules into every skill's `SKILL.rules.toml`. Authoring-only (no runtime change), but it restates one rule set across every shipped skill manifest. This is the single-source/DRY violation shared rule 29 and `feedback_single_source_contracts` exist to prevent (Hunt & Thomas: knowledge has one authoritative representation), and it requires a generation/sync mechanism purely to manage the drift it creates. Rejected.
- **Global manifest (chosen)** — a framework-owned manifest, loaded *in addition to* the per-skill manifest and composed with it before evaluation. Single-source by construction.

The global manifest is **not a novel concept class.** It is a sibling of `contract-registry.toml` (ADR-CS-003): a framework-shipped, GVM-home-resident, globally-scoped file read at dispatch entry under the same shared-lock / `tomllib` / `schema_version` posture, shipping a default so stock installs get cross-cutting enforcement out of the box. Brooks (conceptual integrity): keeping cross-cutting rules as one framework-owned concept, parallel to the registry, coheres with the existing model; ~15 replicated copies would not.

**Decision:** Introduce a second manifest tier — the **global rules manifest** — discovered and evaluated alongside the per-skill manifest.

1. **Location & ownership.** `~/.claude/gvm/global.rules.toml`, sibling to `config.toml` and `contract-registry.toml` under the GVM home. GVM home (not plugin-install root) is chosen because it is the established global-config location, is bootstrapped by shared rule 14, and is install-layout-independent. The framework ships a default global manifest written by `gvm-hooks init-global` (a dedicated subcommand — the plain `gvm-hooks init` scaffolds a per-skill `SKILL.rules.toml` only), exactly as ADR-CS-003 ships a default registry.

2. **Grammar reuse — no new predicate or schema work.** The global manifest uses the **same manifest grammar** as `SKILL.rules.toml` (`manifest.py`): the same `[[rules]]` block, event grammar, predicate types, enforcement modes, and `on_error` semantics. This is what makes Option B cheap — the entire rule/predicate machinery is reused; only *discovery* and *composition* are new. Scope restriction: the global manifest carries **`[[rules]]` only**. `[[tail_check]]` declarations remain per-skill (cross-skill producer/consumer enforcement is the contract registry's job, ADR-CS-003/004) — a `[[tail_check]]` in the global manifest is a config-load rejection.

3. **Discovery.** A loader module (sibling to `_contracts.py` — e.g. `gvm_hooks/_global_rules.py`) reads the global manifest once at dispatch entry, acquires a shared `_platform` lock for the read (same pattern as ADR-CS-003), validates `schema_version` and grammar via the existing manifest validator, and caches the result on the `DispatchPlan` (e.g. `global_rules: Manifest | None`). Discovery runs after the stage-1.5 `enabled_roots` / skill-folder gate, so **the global manifest does not widen the enforcement surface**: rules apply only on fires already in-scope (cwd inside an enabled root with a resolved skill folder). A general session outside every enabled root stays out-of-scope (ADR-RT-008b unchanged).

4. **Absence is explicit and audited — no silent allow.** The framework ships the default, so absence means the operator deleted it. Mirroring ADR-CS-003's missing-registry posture and honouring `feedback_no_silent_allows`: a missing `global.rules.toml` yields a distinct audit outcome (e.g. `global-manifest-absent`) and a **first-seen stderr warning** (reusing the ADR-RT-008c seen-set pattern so the warning is emitted once per cwd-root, not every fire). Per-skill enforcement is unaffected; the fire proceeds (exit 0) because the absence is operator-caused and audited, not silent. A malformed global manifest is fail-closed (exit 1 BLOCK, stderr names the file) like any other manifest load failure (ADR-RT-005).

5. **Composition & precedence (the one genuinely new design surface).** When both manifests contribute rules to a fire:
   - **Both rule sets evaluate.** Each rule — per-skill or global — produces its own audit record. The one-record-per-rule-evaluation invariant (ADR-RT-011) is preserved; global-rule records are tagged with their source (e.g. `rule_source = "global"`) so the audit distinguishes them.
   - **Identity & override by `name`.** Rules are keyed by `name`. If a per-skill manifest defines a rule whose `name` collides with a global rule, the **per-skill rule wins** (most-specific-wins) and the override is recorded in the audit — never silently shadowed. Rationale: a skill can deliberately tighten, relax, or opt out of a global rule, and the decision stays visible.
   - **Deterministic order.** Per-skill rules evaluate first (in manifest declaration order), then non-overridden global rules (in global-manifest declaration order). Order is observable for fail-closed short-circuit (the first BLOCK halts the fire), so it is fixed by contract, not left to load order.
   - **Promotion guard composes.** A global rule moving warn→block passes through the same ADR-RT-017 `surface_ready` guard. Enforcement-history keys must include the manifest source so a global rule and a same-named (pre-override) per-skill rule do not share one history entry.

6. **CLI surface.** `gvm-hooks validate` validates the global manifest in addition to the per-skill one; `gvm-hooks status` reports the global manifest's presence, rule count, and any name-overrides currently in effect, so the operator sees the composed enforcement at a glance.

**Consequences:**

- **One new dispatch read + one composition step.** Discovery is one extra cached file read at dispatch entry (negligible against the GE-N1 200 ms p95 budget, same cost class as the registry read). Composition is O(per-skill rules + global rules) per fire.
- **Single-source achieved.** The cross-cutting rule set has one authoritative representation (`global.rules.toml`); no generation/sync mechanism is needed, and shared rule 29 / `feedback_single_source_contracts` is satisfied by construction rather than by discipline.
- **Migration of the dogfood rules.** The cross-cutting subset of the eight live dogfood rules migrates from `gate-enforcement/SKILL.rules.toml` into the shipped default `global.rules.toml`. Project-specific dogfood rules (those that gate gate-enforcement's own artefacts) stay in the per-skill manifest. The split — which of the eight are genuinely cross-cutting vs project-local — is resolved at migration time (impl-guide Phase 41).
- **Per-rule promotion gates still apply.** `cited-expert-must-be-logged` cannot promote to block in the global manifest until its D2 gate clears (a real enabled-root session emitting a captured `log-expert.py` call with `pass_kind="active"`) — see `build/handovers/Slice-B-live-rule.md` § D2. Global residence does not bypass ADR-RT-017.
- **Audit-outcome enum extension.** A new outcome (`global-manifest-absent`) joins the enum. Per shared rule 29 the canonical enumeration lives in `cross-cutting.md §4.4 KNOWN_OUTCOMES`; this ADR records the addition, it does not restate the full list.
- **No new predicate types, no new event kinds, no schema bump to `SKILL.rules.toml`.** The global manifest is the existing manifest grammar in a new, framework-owned location.
- **Deprecated arg-match key removal window (`_DEPRECATED_PATH_KEY_REMOVAL`, not yet declared in code).** The symmetric arg-match key rename (path-glob-semantics ADR-PG-004: `primary_path_glob`→`primary_arg_glob`, `path_denylist`→`arg_path_denylist`) keeps each deprecated key honoured-with-warning during an open deprecation window. **No code constant exists yet.** The window's eventual close is to be governed by a release-gated constant (planned name `_DEPRECATED_PATH_KEY_REMOVAL`, an ISO-date string consistent with the framework's distributed self-versioning release-date constants); that constant **and** the at/after-date validation-rejection path are deferred to the future removal-release chunk — neither is built today. Until then the deprecated keys are normalised-with-warning at manifest load (`manifest._validate_predicate`) and surfaced at `init-global` (`_global_rules.detect_deprecated_keys`, ADR-PG-005, P42-C04). The detector is single-source: it aggregates each predicate's own `DEPRECATED_KEYS` map via `predicates.REGISTRY` rather than restating the mapping (shared rule 29).
- **Not every dogfood rule is globalisable.** `expect-parallel-agent-dispatch` was held back from the migration and, after review (rule-authoring ADR-RA-014, 2026-06-01), is deliberately NOT globalised — on two grounds: its premise ("agent dispatch ought to be parallel") holds only for panel-dispatch skill contracts, not plugin-wide; and because `skill_id` is cwd-derived (stage 2, §787), no scope axis can mean "while a panel skill executes." It stays in `gate-enforcement/SKILL.rules.toml` as a project-local opt-in. Do not re-attempt to migrate it without first resolving the running-skill scope gap.

---

## 4. Component Design

### 4.1 Dispatch flow (sequence)

```
┌──────────────┐   stdin   ┌──────────────┐
│ Claude Code  │──────────▶│ host_adapter │
└──────────────┘           │  .parse()    │
        ▲                  └──────┬───────┘
   exit │                         │ CanonicalEvent
   code │                         ▼
        │                  ┌──────────────┐
        │                  │  manifest    │
        │                  │   .load()    │
        │                  └──────┬───────┘
        │                         │ RuleManifest
        │                         ▼
        │                  ┌──────────────┐
        │                  │   select +   │
        │                  │  evaluate    │ ◀── predicates/{type}.py
        │                  └──────┬───────┘
        │                         │ DispatchPlan
        │                         ▼
        │                  ┌──────────────┐
        │                  │  audit/      │ ───▶ ~/.claude/gvm/hook-audit.jsonl
        │                  │  writer      │
        │                  └──────┬───────┘
        │                         │ outcome
        └─────────────────────────┘
```

### 4.2 `DispatchPlan` dataclass

`DispatchPlan` and its mutable builder `DispatchPlanBuilder` live in `gvm_hooks/_types.py`. `RuleEvaluation` is the per-rule result aggregated inside the plan. The mutable builder is populated incrementally by stages 0..5; stage 6 converts it to the frozen `DispatchPlan` snapshot.

**`RuleEvaluation` fields (frozen):**

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `rule_name` | string | no | rule identifier from manifest |
| `skill_id` | string | no | owning skill |
| `enforcement` | enum: `block` \| `warn` | no | from manifest |
| `on_error` | enum: `fail-closed` \| `continue` | no | from manifest |
| `result` | PredicateResult | yes (None if predicate raised) | predicate outcome |
| `error` | string | yes (set iff result is None) | exception summary |

**`DispatchPlan` fields (frozen snapshot consumed by stage 6):**

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `event` | CanonicalEvent | no | the hook event being dispatched |
| `evaluations` | tuple of RuleEvaluation | no | one entry per matched rule |
| `decision` | enum: `allow` \| `warn` \| `block` | no | overall outcome for stderr surfacing |
| `reasons` | tuple of string | no | stderr lines for blocked/warned rules |
| `monotonic_ns_start` | int | no | set by `dispatch()` entry before stage 0; consumed by stage 6 for `latency_ms` (ADR-OB-001) |
| `config` | Config | no | loaded by stage 0; used by stage 1.5 (enabled_roots) and stage 6 (audit path resolution) |
| `contracts` | ContractRegistry | yes (None when no registry file exists) | loaded by stage 0; consumed by stage 3 (consumer-block, ADR-CS-004) |
| `skill_id` | string | yes (None for `outside-enabled-roots` path) | resolved by stage 2 |
| `manifest_path` | path | yes (None until stage 4 succeeds) | populated by stage 4 (`load_manifest`) alongside the loaded manifest. Consumed by stage 6 for the GE-12 manifest-pointer requirement: the stderr surface for block/warn outcomes includes this path so the user can navigate to the declaring rule. DR7-PA-BLIND-R7-02. |

**`DispatchPlanBuilder` (mutable, internal to stages 0..5):** carries the same fields as `DispatchPlan` but with mutable container types (list instead of tuple) and all fields optional with sentinel defaults. Its `finalise()` method asserts the load-bearing invariants (event populated by stage 1, config populated by stage 0) and constructs the frozen `DispatchPlan` snapshot. Implementation in `gvm_hooks/_types.py`.

**`monotonic_ns_start` is a constructor-required field on `DispatchPlanBuilder`** (per DR6-IM-C-15): `DispatchPlanBuilder(monotonic_ns_start: int)` — no default, no sentinel. The `dispatch()` entry function constructs the builder as its first line with `time.monotonic_ns()` already captured. No subsequent stage has write access to this field (private `_monotonic_ns_start` + read-only `@property`). This eliminates the silent-clobber risk: a stage-2 bug that mutates `_monotonic_ns_start` is a Python `AttributeError` at lint/test time, not a corrupted `latency_ms` at audit time.

The decision rule: `block` if ANY evaluation's effective outcome is `block`; else `warn` if any is `warn`; else `allow`.

**`monotonic_ns_start` lifecycle:** the `dispatch()` entry function captures `time.monotonic_ns()` as its very first line and stores it on the mutable builder. Stages 0..5 mutate the builder. Stage 6 finalises to the frozen snapshot, then computes `latency_ms = (now_monotonic_ns - plan.monotonic_ns_start) // 1_000_000` just before invoking `audit.writer.append`. The builder/snapshot split avoids the type contradiction of mutating a frozen dataclass.

**`predicate_context` collapse rule (multi-rule fires):** when `plan.evaluations` has more than one entry, stage 6 builds the audit record's `predicate_context` field as a mapping from `rule_name` to a copy of that evaluation's predicate context. An evaluation whose predicate raised (`result is None`) contributes no entry; an evaluation whose predicate returned an empty context contributes no entry; if every evaluation produces nothing, the field is `None`. Implementation in `gvm_hooks/runtime.py`.

**`pass_kind` propagation rule (DR7-PD7-C01):** stage 6 carries each rule evaluation's `pass_kind` (a field of `PredicateResult` per cross-cutting §4.3) onto the audit record's top-level `pass_kind` field. For a single-rule fire this is the sole evaluation's value (`active` or `vacuous`). For a multi-rule fire the field resolves to `vacuous` only when every contributing rule with a passing predicate reported `vacuous`; otherwise `active` (any active satisfaction wins). For non-pass outcomes (`block`, `warn`, `error`, runtime-emitted records) the field is null. The contract guarantees `summary.py`'s GE-25 partition is a single field read against the audit log — no re-run of predicates required. Implementation lives in `gvm_hooks/runtime.py`.

### 4.3 Stop-hook exit assertions (GE-13)

On `kind == "Stop"`, predicates may query prior audit records by reading `event.audit_path`. Predicates use `audit.query.iter_records(audit_path, session_id=None, since_ts=None)` — a streaming JSONL reader (no whole-file load). Records older than the current session are visible; the query is responsible for filtering by `session_id` if scope matters.

### 4.4 `predicate_context` cap-and-collapse algorithm (P9-C06)

**Purpose.** Enforce the `_FIRE_ARG_PAYLOAD_CAP_BYTES = 4096` (4 KB) whole-object bound on `predicate_context` declared in observability §5.1. The bound exists because the P9-C05 audit confirmed two registered predicates carry potentially-unbounded list shapes in their `PredicateResult.context`:

| Predicate | Shape | Risk |
|---|---|---|
| `artefact-existence` | `{"path_glob": str, "matches": list[Path]}` | Unbounded — broad globs over large trees produce thousands of paths. |
| `citation-extraction` | `{"source_paths": list[str], "citations_seen": int}` on pass | Soft-bounded by scan scope — 100s of files plausible. |

`tool-sequence` and `roster-validation` are bounded by construction (≤ scalars / per-file violation counts).

**Algorithm (sequence — stops at the first step whose post-condition is met).**

1. **Measure unchanged.** Canonical-JSON-serialise the input `predicate_context` dict (UTF-8, no extra whitespace, key-sorted within each entry for determinism). If `len(encoded) ≤ _FIRE_ARG_PAYLOAD_CAP_BYTES`, return the input as-is.

2. **Per-entry field truncation.** For each rule's inner context dict, apply the per-field cap helper:
   - String-valued fields named in `_PAYLOAD_FIELD_CAPS` (the P9-C05 table) → P9-C05's tamper-evident sentinel `{"_truncated": true, "_size_bytes": N, "_sha256": "<hex>"}` when over the per-field cap.
   - List-valued fields named in `_LIST_FIELD_CAPS` (new table introduced by P9-C06; initial entries `matches`, `source_paths`, `violations`) → truncate the list to the first K items where K is the largest integer for which the encoded list still fits its per-field cap, then append the **list-tail marker** as the final list element: `{"_list_truncated": true, "_total_items": M, "_kept_items": K, "_sha256_of_dropped_tail_json": "<hex>"}`.
   Re-measure the whole-object size. If now ≤ cap, return.

3. **Collapse rule entries by priority.** Order entries by a deterministic collapse-priority key derived from the evaluation each entry came from:
   - **Priority 0 (dropped first):** `passed=True` AND `pass_kind == "vacuous"` — the predicate matched nothing meaningful; its context carries the least audit information.
   - **Priority 1:** `passed=True` AND `pass_kind == "active"` — useful but inferable from the `outcome` field.
   - **Priority 2 (kept longest):** `passed=False` — failure context is what downstream consumers most need.
   - **Tie-break:** alphabetical by `rule_name` (reproducibility for audit replay).

   Drop one entry at a time, lowest priority first. After each drop, re-measure. When ≤ cap, return with a top-level summary marker added alongside the kept entries: `"_collapsed_rules": [<dropped rule names in drop order>]`. Consumers reading the dropped-rule list MUST treat it as a metadata key, NOT a rule name.

4. **Whole-object fallback sentinel.** If after dropping every droppable entry (i.e., only the single highest-priority entry remains) the predicate_context still exceeds the cap, replace the entire predicate_context with: `{"_truncated": true, "_size_bytes": <N>, "_sha256": "<hex>", "_reason": "predicate-context-oversize-after-collapse"}`. This is the structural guarantee: no record can exceed the cap regardless of input pathology (Kleppmann, DDIA Ch. 11 — cap-and-shed under bounded memory).

**Determinism contract.** Steps 1–4 are pure functions of (predicate_context_input, evaluations_priority_signal, cap_constant). Two replays of the same dispatch produce byte-identical audit records. The cap-and-collapse function MUST NOT consult wall-clock time, random state, or any external resource.

**Sentinel-shape locality (Brooks conceptual integrity).** All four sentinel variants share the `_truncated: true` discriminator on their containing object (except the list-tail marker, which uses `_list_truncated` to remain distinguishable when nested inside a value position rather than replacing one), but their further keys differ by collapse stage:

| Variant | Where applied | Keys |
|---|---|---|
| Per-field string sentinel (P9-C05) | Inside an entry's context dict | `_truncated`, `_size_bytes`, `_sha256` |
| List-tail marker (P9-C06 step 2) | Appended to a truncated list | `_list_truncated`, `_total_items`, `_kept_items`, `_sha256_of_dropped_tail_json` |
| Collapsed-rules marker (P9-C06 step 3) | Top-level of `predicate_context` | `_collapsed_rules` (list[str]) |
| Whole-object fallback (P9-C06 step 4) | Replaces the entire `predicate_context` | `_truncated`, `_size_bytes`, `_sha256`, `_reason` |

The fallback's `_reason` key disambiguates it from a P9-C05 per-field sentinel that might appear at the same level in `context.args` — readers do not need to track parent context to distinguish them.

**Caller contract.** The runtime's stage-6 finaliser (current implementation: `gvm_hooks/runtime.py`'s `predicate_context` builder per §4.2) invokes the cap-and-collapse function as the last transformation before the audit record is built. The priority signal for step 3 is derived from the `RuleEvaluation.result` tuple (the `passed` and `pass_kind` fields of `PredicateResult` — cross-cutting §4.3). Implementation module: `src/gvm_hooks/_audit_record.py` (extends the existing P9-C05 helpers).

**Test surface (informative, not normative — TC IDs added by `/gvm-test-cases`).** Behavioural cases the implementation must exercise: (a) under-cap input returns unchanged; (b) single oversize list field collapses via step 2 only; (c) two-rule multi-fire where one is `passed=True/vacuous` triggers step 3 with that rule dropped; (d) all-failed multi-rule fire where every entry is high-priority triggers step 3 with alphabetical tie-break; (e) single-entry pathological-payload case triggers step 4 fallback; (f) determinism — same inputs twice → same output byte-for-byte.

---

## 5. API Boundary Contracts

### 5.1 `host_adapter.claude_code.parse(stdin_bytes: bytes) -> CanonicalEvent`

Contract: consumes the Claude-Code stdin payload (a single-line JSON object containing `hook_event_name`, `tool_name`, `tool_input`, `session_id`, and a `timestamp` field that the adapter ignores per ADR-RT-003) and returns a `CanonicalEvent`. The field mapping is:

| stdin field | CanonicalEvent field |
|---|---|
| `hook_event_name` | `kind` |
| `tool_name` | `tool` (None for Stop) |
| `tool_input` | `args` |
| `tool_response` (PostToolUse only) | `result` |
| `session_id` | `session_id` |
| (host-adapter resolves) | `session_start_ts` |
| (host-adapter resolves to `~/.claude/gvm/hook-audit.jsonl`) | `audit_path` |

`timestamp` is read but discarded (DR3-C11 + DR4-C1). Implementation in `gvm_hooks/host_adapter/claude_code.py`.

**"Read-only mapping" — RESOLVED by P7-C01 (2026-05-16).** §4.1 line 151 lists `args` as a "read-only mapping". The P1-C03 stub enforced this via `types.MappingProxyType` applied SHALLOWLY to the top-level dict — sufficient only while the stub's supported payloads (`PreToolUse:Read`, `PostToolUse:Write`) were flat. P7-C01 (full adapter, all tools) resolved the choice in favour of **option (a) — recursive freeze**. `host_adapter.claude_code._deep_freeze` walks the parsed payload tree and wraps every `dict` in `MappingProxyType`, converts every `list`/`tuple` to a `tuple`, and every `set` to a `frozenset`, recursively. This gives full runtime immutability with no reliance on predicate good behaviour (option b's residual risk: a buggy predicate silently corrupting a nested payload another predicate later reads). The microsecond cost is immaterial against the 200ms p95 PreToolUse budget. Covered by `tests/unit/test_host_adapter_deep_freeze.py`.

### 5.2 Audit record JSON shape

See `observability.md` §4 for the full schema. Producer is `audit.writer.append`; consumers are `audit.query.iter_records`, `observability.cli`, and Stop-hook predicates.

---

## 6. Integration Points

| With | Direction | Mechanism |
|---|---|---|
| Claude Code hook system | inbound | stdin JSON payload; exit code |
| `rule-authoring.md` (manifest) | inbound | TOML file at skill root |
| `observability.md` (audit log) | outbound | JSONL append |
| Custom predicates (GE-10, GE-23) | inbound | dotted-path import + signature contract |

---

## 7. Error Handling & Edge Cases

| Scenario | Behaviour |
|---|---|
| Hook fires, cwd outside enabled_roots, cwd-root not seen before | exit 0, audit `outside-enabled-roots`, **stderr warning naming the path** (ADR-RT-008c) |
| Hook fires, cwd outside enabled_roots, cwd-root already seen | exit 0, audit `outside-enabled-roots`, no stderr (ADR-RT-008c) |
| Hook fires, an `enabled_roots` entry no longer exists on disk | exit 1 BLOCK, audit `error`, stderr names broken entry + `repair-config` (ADR-RT-008c) |
| Hook fires, cwd inside enabled root but no skill folder resolves | exit 1 BLOCK, audit `outcome=error` (ADR-RT-008b) |
| Hook fires, skill folder has SKILL.no-rules marker | exit 0, audit `outcome=explicitly-no-rules` (ADR-RT-008b) |
| Hook fires, skill folder has neither manifest nor no-rules marker | exit 1 BLOCK, audit `outcome=error`, stderr names both CLI fixes (ADR-RT-008b) |
| Hook fires, skill IN registry, no manifest at recorded path | exit 1 BLOCK, audit record `outcome=error`, stderr names path + last-seen timestamp (ADR-RT-009) |
| Hook fires, skill IN registry, manifest hash changed | evaluate rules; update registry `last_seen_hash` |
| Hook fires, manifest loaded, no rule matches this event | exit 0, audit record `outcome=registered-no-match` (ADR-RT-011) |
| Predicate config invalid for type | rejected at manifest load (exit 1 on first hook of session) |
| Predicate returns malformed `PredicateResult` (not a dataclass) | treated as exception → ADR-RT-005 row 4 |
| Audit log directory does not exist | writer creates `~/.claude/gvm/` with mode 0700, logs creation |
| Audit log has malformed final line | `verify_tail` returns corrupt → `AuditCorruptError` → exit 1 |
| Stop hook fires but session never wrote a PreToolUse record | exit assertions over an empty filter → predicate decides (per its config) |

---

## 8. Testing Strategy

| Concern | Tests |
|---|---|
| `parse_invocation` shape | TC-GE-1-01, TC-GE-N5-01 |
| Manifest load happy path | TC-GE-14-01, TC-GE-17-01 |
| Manifest load failure surfaces line | TC-GE-15-01 |
| Predicate dispatch | TC-GE-7-*, TC-GE-8-* |
| Fail-closed default | TC-GE-4-01 |
| `on_error="continue"` opt-out | TC-GE-5-01 |
| Audit append (single writer) | TC-GE-12-01 |
| Concurrent atomicity | TC-GE-N9-01 (stress: 8 × 500) |
| Audit corruption detection | TC-GE-N8-01 (inject torn line) |
| Stop-hook assertion query | TC-GE-13-01 |
| Latency benchmark | TC-GE-N1-01 (cold and warm) |
| Determinism | TC-GE-N2-01 (5-run hash stability) |

---

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-06-01 | **ADR-RT-018 Consequences: added a bullet recording that `expect-parallel-agent-dispatch` is deliberately NOT globalised.** Cross-references rule-authoring ADR-RA-014. Names the two grounds (premise-not-universal; cwd-scope ≠ running-skill) and warns against re-attempting migration without resolving the running-skill scope gap. Paired HTML sibling updated. | `/gvm-tech-spec` session 2026-06-01. The ADR-RT-018 migration narrative said the cross-cutting/project-local split is "resolved at migration time (Phase 41)" but did not record that one rule was found non-globalisable on principle. Single-source pointer so a future reader does not re-open the closed §P41-C04 question. |
| 2026-05-31 | **ADR-RT-018 §1 bootstrap-command corrected: `gvm-hooks init-global`, not `gvm-hooks init`.** The §1 prose said the default global manifest is "written at `gvm-hooks init` / bootstrap"; the implementation ships a dedicated `init-global` subcommand and the plain `init` scaffolds a per-skill `SKILL.rules.toml` only. Prose now names `init-global` and disambiguates from `init`. Paired HTML sibling updated. | Code Review 015 (R27, Slice K) finding I-3 (Brooks, conceptual integrity): an operator following the spec to install the global manifest would run `gvm-hooks init`, get no global manifest written, and then see `global-manifest-absent` records with no spec-sourced remedy. Spec↔code one-name-per-concept restored. |
| 2026-05-29 | **ADR-RT-018 requirement backlink added (coverage re-confirm).** ADR-RT-018 now names its source requirement (GE-35) and acceptance tests (TC-GE-35-01..08) directly under the Status line, closing the spec→requirement reverse trace. | `/gvm-tech-spec` coverage re-confirm pass after GE-35 + TC-GE-35 were promoted through the full pipeline (shared rule 27). ADR-RT-018 was authored 2026-05-29 ahead of the formal requirement; this backlink completes the requirement↔design↔test loop. |
| 2026-05-29 | **ADR-RT-018 added — global cross-cutting rules manifest (`~/.claude/gvm/global.rules.toml`).** Second manifest tier discovered + composed alongside the per-skill `SKILL.rules.toml`: framework-shipped sibling of `contract-registry.toml`, reuses the existing manifest grammar (no new predicate/schema/event work), `[[rules]]`-only, name-keyed override (per-skill wins, audited), deterministic per-skill-then-global evaluation order, ADR-RT-011 one-record invariant preserved with `rule_source` tag, ADR-RT-017 promotion guard composes, absent-file path audited + first-seen stderr (no silent allow). Paired HTML sibling updated. | Resolves the live-rule propagation fork (forward-notes "Live-rule propagation to the shipped plugin manifest"). User decision 2026-05-29 selected Option B (global manifest) over Option A (per-skill duplication across ~15 manifests), the latter being the single-source/DRY violation shared rule 29 + `feedback_single_source_contracts` exist to prevent. Scoping found Option B is a sibling of the existing ADR-CS-003 registry, not a novel contract class — cost is one cached read + one composition step. Impl-guide Phase 41 executes; migration of the cross-cutting subset of the 8 dogfood rules into the shipped default resolved there. |
| 2026-05-26 | **ADR-RT-001 amended — explicit fail-open posture clause + audit-write OSError carve-out for the visibility CLI emit path.** The fail-open invariant, previously implicit and cited by other clauses as "ADR-RT-001 fail-open posture", is now stated explicitly as a binding subsection of ADR-RT-001. A new carve-out subsection defines: scope = `gvm-hooks visibility emit` only; threshold = immediate (single occurrence); behaviour = one-line stderr diagnostic; process exit code = 0 (host-boundary fail-open preserved). ADR-RT-016 bullet updated to cross-reference the carve-out. Paired HTML sibling updated. | P10-C03 review pass 3 (2026-05-25) surfaced `_safe_append`'s silent `OSError`/`ValueError` swallow as a Critical defect class — silent visibility degradation reproduces the phantom-gate failure mode ADR-OB-006 exists to prevent. User triage 2026-05-25 deferred fix to P10-C04 pending this spec amendment. User decisions 2026-05-26 (open questions a/b/c from `specs/forward-notes.md` §P10-C04): (a) immediate threshold, no sidecar; (b) visibility CLI emit only (narrow scope); (c) exit 0 at host boundary (no `UserPromptSubmit`-block propagation). P10-C04 may now build against the amended ADR. |
| 2026-05-24 | **R11 confirmation re-review fixes applied (1 Important + 1 Important).** (1) SP-R11-B1: ADR-RT-013 module-layout comment for `errors.py` extended with `PromotionBlockedError(ManifestError)` — the R10 ADR-CC-006 addition was not propagated to this layout row; a builder reading the module layout as the spec for `errors.py` contents would omit the class and the manifest-load guard would raise `NameError`. (2) MP-R11-1 (multi-panel B+C confirmed): ADR-RT-006 step 7 inline `KNOWN_OUTCOMES` enumeration removed — drift from cross-cutting §4.4 after R10's visibility-outcome additions; step 7 now points exclusively at the canonical source. Paired HTML sibling updated. | R11 confirmation re-review (2026-05-24): R10 fix-propagation gaps at non-obvious sibling sites. The module-layout comment is the canonical "what goes in this file" spec — missing the new class there is a build-blocker for P10-C02. Multi-panel-confirmed enum drift recurrence motivates BC-4 promotion. |
| 2026-05-24 | **R10 design-review fixes applied (single-panel + multi-panel-confirmed).** ADR-RT-016 amended: (a) new **Registration model** clause — `gvm-hooks visibility emit` is the standalone hook registered in `~/.claude/settings.json`, NOT a subprocess spawned from `runtime.dispatch`; the host adapter's `parse` retains its single responsibility (closes R10 SP-C1 + D Minor 5 — 2-panel-confirmed ambiguity that violated GE-N5 host-adapter isolation). (b) New **ADR-RT-011 invariant exception** clause — the visibility hook writes ONE audit record per fire (`outcome=visibility-emitted` or `outcome=visibility-empty`), preserving "no silent failure modes" uniformly (closes R10 SP-C2 — the invariant was silently exempted). ADR-RT-017 amended: (a) explicit `rule_enforcement_history` field table (closes R10 MP-5 shape gap — 2-panel-confirmed Important); (b) timing fix — history advances on first successful stage-6 audit-write for the rule, NOT on stage-4 load success (closes R10 MP-5 phantom-promotion race); (c) `pending_promotion` set mechanism added; (d) config re-read disambiguated — guard reads from `DispatchPlanBuilder.config` (the stage-0 cached value), not a fresh filesystem read (closes R10 Panel C Minor); (e) migration lock discipline made explicit — `flock` on `registered-skills.json` during the v1→v2 rewrite (closes R10 Panel C Minor); (f) migration idempotency contract — `migrate_registry_v1_to_v2` is a no-op on v2-or-higher registries (closes R10 Panel D Minor). Paired HTML sibling updated. | R10 design review 2026-05-24: 2 Critical + 11 Important + 14 Minor across 4 panels; user disposition "Fix all". |
| 2026-05-24 | **ADR-RT-003 amended (`CanonicalEvent.kind` literal extended to include `UserPromptSubmit`); ADR-RT-016 added — UserPromptSubmit event wiring for LLM-actor visibility; ADR-RT-017 added — manifest-load `surface_ready` guard for warn→block promotion (GE-34).** Host adapter's `_TOOLLESS_KINDS` extended; dispatch state machine reserves the new kind for the visibility hook (no rule evaluation in v1); manifest-load gains a per-rule enforcement-history check + `surface_ready` precondition; registry schema bumps v1→v2 with idempotent migration. Paired HTML sibling updated. | GE-33 + GE-34 promoted to `requirements.md` on 2026-05-24 in response to the P6-C06-audit dogfood discovery (the live triage-bypass rule was firing `warn` correctly but invisibly to the LLM actor — the framework was reproducing the phantom-gate failure mode it exists to prevent). ADR-RT-003 explicitly anticipated this extension shape (its Consequences clause: "Adding hook events... means extending the `kind` literal and `parse` function"); ADR-RT-016/017 follow that path verbatim. Observability ADR-OB-006 owns the visibility surface itself; this spec owns only the runtime-side wiring + the manifest-load guard. |
| 2026-05-23 | **ADR-RT-015 added — `predicates/_shared.py` + declarative `PredicateSchema` mechanism.** ADR-RT-013 module layout updated with the new `predicates/_shared.py` row. The schema-derivation approach enforces ADR-CC-006 contract symmetry by construction (Fowler: refactor away the check). Migration shape: 3 chunks (P4-C01d/e/f) — schema + session_presence migration → remaining 5 predicates (the parallel-site fix for tool_sequence is consumed here) → lint CLI. Consumes forward-notes entries `## ADR-CC-006 mechanical symmetry linter`, `## predicates/_shared.py DRY extraction`, `## tool_sequence parallel-site fix-propagation` (all 2026-05-23). | P4-C01c pass-2 review found 7 axes that needed re-guarding in `evaluate` when pass-1 had enumerated only 1; symmetry-gap is a defect class, not a single bug. Expert panel (Brooks/Hunt-Thomas/Fowler/McConnell/Fagan) unanimously recommended the declarative route in the 2026-05-23 expert sweep. |
| 2026-05-22 | **§4.4 added — `predicate_context` cap-and-collapse algorithm; ADR-RT-014 added — decision captured (P9-C06).** Four-step sequence: measure → per-entry field truncation (reuses P9-C05's `_PAYLOAD_FIELD_CAPS` for strings + new `_LIST_FIELD_CAPS` for lists) → collapse rule entries by priority (vacuous-pass first, fail-context kept longest, alphabetical tie-break) → whole-object fallback sentinel. Same cap constant as P9-C05; algorithm is pure and replay-deterministic. Paired HTML siblings updated. | P9-C05 R1 M-2 audit found two predicates with unbounded list shapes; the 4 KB bound declared in observability §5.1 cannot remain advisory. Cap-and-collapse chosen over per-field-only because the spec already promised a collapse rule. |
| 2026-05-14 | Initial draft | Defines dispatch state machine, atomic audit-writer contract, fail-closed matrix |
| 2026-05-15 | ADR-RT-006 step 1: open flags clarified to `O_RDWR\|O_CREAT\|O_APPEND` (was `O_WRONLY\|O_CREAT\|O_APPEND`) | Spec-internal contradiction surfaced by P3-C02 pass-1 review: step 4 calls `verify_tail(fd)` which reads from the same fd, requiring read permission. `O_APPEND` preserves the append semantics; mode 0600 unchanged. |
