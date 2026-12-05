# Observability Specification — Gate Enforcement Framework

**Version:** 1.0 · **Date:** 2026-05-14 · **Cross-cutting reference:** `specs/cross-cutting.md` · **Producer:** `specs/runtime-substrate.md`

The audit-log schema, query API, drift-signal computation, and the operator-facing CLI that surfaces enforcement state.

---

## Expert Panel

| Expert | Work | Role in this document |
|---|---|---|
| Bass, Clements, Kazman | *Software Architecture in Practice* (4th ed., 2021) | Observability as a quality attribute; measurable response |
| Steve McConnell | *Code Complete* (2nd ed., 2004) | Log records as defensive artefacts; fail-loud surfaces |
| Robert C. Martin | *Clean Code* (2008) | Intention-revealing record fields; no swallowed signal |
| Luciano Ramalho | *Fluent Python* (2nd ed., 2022) | Streaming JSONL iteration; no whole-file loads |
| Andrew Hunt & David Thomas | *Pragmatic Programmer* (Addison-Wesley 2019) | One source of truth (the audit log); CLI as the surface |

---

## 1. Purpose

Specifies the audit log file format, the streaming query API consumed by Stop-hook predicates, the drift-signal heuristics for GE-27, and the `gvm-hooks` CLI surface (`audit`, `status`, `drift`). The audit log is the single source of truth for post-hoc analysis; every other observability feature reads from it.

Requirements addressed: GE-11, GE-12, GE-13, GE-24, GE-25, GE-26, GE-27, GE-N7, GE-N8, GE-N9.

---

## 2. Architecturally Significant Requirements

| ASR | Source | Architectural impact |
|---|---|---|
| ASR-OB-1 One-record-per-rule-evaluation | ADR-RT-011 (runtime) | Every audit record carries enough context for Stop-hook predicates AND drift detection AND status reporting — no separate logs. P4-C06c amendment: a multi-rule fire produces one record per matching rule, all sharing the same `session_id` / `event` for correlation. |
| ASR-OB-2 Streaming reads | GE-N1, GE-13 | Predicates query via streaming iterator; no whole-file loads; the file may grow to ≥100 MB |
| ASR-OB-3 Schema evolution | GE-15 (manifest version applies here too) | Audit record schema is versioned (`v` field); readers tolerate unknown fields; writers never remove fields |
| ASR-OB-4 Drift signals defined | GE-27 | Numeric thresholds: 5-run cadence with 3 zero-firing → `stopped-firing`; 1.5× rate change over 5+5 windows with ≥10 evaluations → `degrading` |
| ASR-OB-5 Active surfacing | ADR-RT-012 | `gvm-hooks status --exit-on-error` exits non-zero so CI fails on degradation |

---

## 3. Design Decisions (ADRs)

### ADR-OB-001 — Audit record schema

**Status:** Accepted

**Decision:** One JSON object per line, terminated by `\n`. Fields:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `v` | int | yes | Record schema version. Currently `1`. |
| `ts` | string (ISO-8601 UTC, ms precision) | yes | Wall-clock at append. Used by humans only. |
| `monotonic_ns` | int | yes | Per-process monotonic ns at record creation. Used for ordering within a session. |
| `session_id` | string | yes | Opaque from host adapter; correlates pre/post for one tool call. Empty string for post-stage-1 events where the host provides no session context; the placeholder `<unknown-pre-stage-1>` for records emitted BEFORE stage 1 (parse failure, stage-0 config error) — per runtime-substrate.md line 89. |
| `skill_id` | string \| null | yes | Resolved skill. `null` for `outside-enabled-roots` (post-stage-1; no skill resolved). For records emitted BEFORE stage 1 (parse failure, stage-0 config error), the placeholder `<unknown-pre-stage-1>` appears as a STRING (not null) — sibling-rule mirroring `session_id` per runtime-substrate.md line 89. A consumer filtering "no skill resolved" MUST union `skill_id IS NULL` with `skill_id = '<unknown-pre-stage-1>'`. |
| `rule_name` | string \| null | yes | Rule that fired (null for outcomes with no rule context). |
| `event` | string | yes | Canonical event string from manifest (`PreToolUse:Read`, `Stop`, etc.). For runtime-emitted records that fail before stage 1 the value is the `<runtime-pre-stage-1>` placeholder; post-stage-1 records always carry the real event identity. (See §5.1 for the canonical schema.) |
| `outcome` | string | yes | One of the values in `KNOWN_OUTCOMES` (**cross-cutting.md §4.4 — the canonical and complete source; consult that section for the current enumeration**). R11 MP-R11-1 fix: previously this row carried an inline 11-value list that drifted when R10 added `visibility-emitted` + `visibility-empty`; the inline list has been removed to prevent recurrence. |
| `reason` | string | yes | Human-readable reason. May be empty for `pass`. |
| `context` | object | yes | Event-derived structured data: tool name, args summary, predicate-config snapshot. **Per-field cap (P9-C05 — 2026-05-22):** string-valued fields enumerated in `_PAYLOAD_FIELD_CAPS` (currently `content`, `old_string`, `new_string`, `stdout`, `stderr`) are individually bounded to `_FIRE_ARG_PAYLOAD_CAP_BYTES = 4096` (4 KB) of UTF-8. When the byte-length exceeds the cap, the field value is replaced with the tamper-evident sentinel `{"_truncated": true, "_size_bytes": <N>, "_sha256": "<64-hex>"}` — original size + content fingerprint are preserved; the bulk is discarded. Fields not in the table are not capped (the cap is opt-in per field, matching the tool_input shapes that have produced oversize records in the field). Distinct from the optional `predicate_context` field which carries predicate-derived data. |
| `latency_ms` | int \| null | yes (always emitted) | End-to-end runtime latency for this fire. Always emitted (key present) for stable JSON shape; populated as a non-null integer for `pass`/`block`/`warn`/`error`; emitted as JSON `null` for `outside-enabled-roots` (the runtime exits before stage 6's timing point). Consumers parsing raw JSON MUST check for `null`, not key absence. **Producer contract:** the `dispatch()` entry function records `monotonic_ns_start = time.monotonic_ns()` and stores it on the `DispatchPlan` (runtime-substrate §4.2). Stage 6 reads `plan.monotonic_ns_start` and computes `latency_ms = (time.monotonic_ns() - plan.monotonic_ns_start) // 1_000_000` just before invoking `audit.writer.append(record)`. For the `outside-enabled-roots` short-circuit path, stage 6 is not reached and the field is serialised as `null`. |
| `predicate_context` | object | no | Predicate-derived data, keyed-by-`rule_name`. Shape: `{rule_name: dict, rule_name: dict, ...}` — NOT a flat dict (see runtime-substrate §4.2 collapse rule). For single-rule fires this is `{<sole rule name>: <PredicateResult.context dict>}`. For multi-rule fires the field carries one entry per rule whose predicate produced a non-empty context. Empty / `null` if no rule contributed. Consumers parsing this field MUST treat the top-level dict keys as rule names, not as data keys. **Whole-object cap with collapse rule (P9-C06 — 2026-05-22):** bounded to `_FIRE_ARG_PAYLOAD_CAP_BYTES = 4096` (4 KB) of canonical JSON. Enforcement is a four-step cap-and-collapse algorithm specified in runtime-substrate §4.4: (1) measure; (2) per-entry list-field truncation (reuses the P9-C05 sentinel shape for over-cap string fields, plus a list-tail marker for over-cap list fields); (3) drop low-priority rule entries (vacuous-pass first, then active-pass, then fail-context kept longest); (4) whole-object fallback sentinel if a single retained failure entry still exceeds the cap. The 4 KB ceiling on both `context` and `predicate_context` keeps the per-record JSON size below ~10 KB and composes with P9-C04's window-independent `verify_tail`. |
| `runtime_version` | string | yes | `gvm-hooks` package version (e.g. `"0.1.0"`). Used for cross-version analysis. |
| `failure_mode` | string | yes | Carried from `Rule.failure_mode` (rule-authoring ADR-RA-001) so the audit trail self-describes which methodology failure mode this rule guards against. Enumerated values match the rule-authoring set. For runtime-emitted records (no rule context) the value is `"protocol-drift"` (the catch-all for runtime errors). DR6-C2 / GE-15. |
| `pass_kind` | string \| null | yes | Carried from `PredicateResult.pass_kind` (cross-cutting §4.3) for the GE-25 partition. Enum `{active, vacuous}` when `outcome=pass`; `null` for non-pass outcomes. Powers `summary.py`'s active-pass vs pass-through split (ADR-OB-004 step 4 — DR7-PD7-C01 fix). For runtime-emitted records the value is `null`. |

**Consequences:** Records are denormalised — every line carries enough context to interpret it in isolation. No joins. Adding a field requires a `v` bump only if the field's absence changes existing reader behaviour. Removing a field is forbidden in v1 → v2 transitions; deprecate by stopping writes, keep readers tolerant of historical presence.

---

### ADR-OB-002 — Streaming query API

**Status:** Accepted

**Decision:** `gvm_hooks.audit.query.iter_records(audit_path, **filters)` returns a generator. Filters are applied in-stream (no buffer-then-filter). The exact signature lives in `gvm_hooks/audit/query.py`; the contract here describes the accepted filters:

| Filter (keyword-only) | Type | Purpose |
|---|---|---|
| `since_ts` | datetime, optional | Wall-clock lower bound, applied in-stream (string comparison). See tail-seek note below. |
| `since_monotonic_ns` | int, optional | Preferred tail-window seek hint when within a single session. |
| `session_id` | str, optional | Restrict to one session. |
| `skill_id` | str, optional | Restrict to one resolved skill. |
| `rule_name` | str, optional | Restrict to one rule. |
| `event_filter` | str, optional | Restrict by event string. Renamed from `event` per DR3-I10 to avoid shadowing the `AuditRecord.event` field. |
| `outcome` | str, optional | Restrict by outcome value. |

Return value: an iterator of `AuditRecord` (§5.1). Implementation: open file, read line-by-line, parse each as JSON, yield matching `AuditRecord`. Malformed JSON lines are logged to stderr and skipped (this is read-time; integrity is enforced at write-time by GE-N8 — a malformed line here means the file was corrupted by something other than the writer; surface it but don't crash the query).

**Locking (DR6-C11):** callers from the dispatch hot path (consumer-block polling at stage 3, Stop-event predicates at stage 5) MUST pass `acquire_lock=True`; `iter_records` then acquires a shared flock (`LOCK_SH`) on the audit-log file for the duration of iteration. This synchronises with the audit writer's exclusive lock + rotation rename (ADR-RT-006 step 3 / ADR-OB-005 rotation), preventing the silent-empty-read pathology where a poll mid-rotation observes zero records and the consumer-block proceeds with first-run tolerance against an artefact that actually has prior tail-check records. Operator-CLI callers (`gvm-hooks audit tail`, `status`, `drift`) where stale-by-one-record reads are acceptable pass `acquire_lock=False` (the default) for zero contention with the writer. The lock-ordering invariant (runtime-substrate ADR-RT-006) requires this read-lock to be released before any subsequent registry or audit-write lock acquisition.

**Tail-window optimisation (DR3-I16):** wall-clock `ts` is NOT monotonically increasing across concurrent writers (two processes can interleave appends with skewed clocks). The tail-seek uses `since_monotonic_ns` for the seek hint AND filters by `ts` in-stream:

- Caller passes `since_monotonic_ns` when they have a session-scoped reference point (e.g., Stop-hook predicates pass the session's start `monotonic_ns`).
- Reader seeks to end-of-file, then scans backward in fixed-size blocks (the same 64 KB window used by `verify_tail` — runtime-substrate ADR-RT-006 step 2 — defined as a named constant in the implementation module). For each block: split on `\n`, treat the first segment as a possible split record that is held in a continuation buffer and prepended to the next block read, parse each complete line as JSON, and locate the first record whose `monotonic_ns` is below the seek anchor. Termination: either the seek-anchor record is found, or the file's start is reached (full scan). DR7-D-02 — algorithm contract; implementation lives in `audit/query.py`.
- `since_ts` (wall-clock) is then applied as an in-stream filter on top — a record with `monotonic_ns ≥ since_monotonic_ns` is yielded only if its `ts` also passes the wall-clock predicate.
- For callers with only `since_ts` and no monotonic reference (e.g., the `status` CLI's `--since 1h`), the seek falls back to a binary search over wall-clock that tolerates up to 60 seconds of skew (the reader pages backward an extra 60s margin to absorb out-of-order writes). Budget: ≤20ms for `since_ts=now-1h` on a 100 MB log (the wall-clock fallback is slower than the monotonic_ns path).

**Consequences:** No file-size limit on the audit log for query correctness; only a performance ceiling. Stop-hook predicates can query large historical windows without GE-N1 budget impact (Stop fires once per Claude Code session, not per tool call).

---

### ADR-OB-003 — Drift signals

**Status:** Accepted (resolves GE-27 fit criterion)

**Context:** GE-27 requires the framework to detect rules that have stopped firing or whose pass/fail rates have shifted. The requirements doc fixed numeric thresholds; this ADR specifies the algorithm.

**Decision:** Two signals, computed per `(skill_id, rule_name)` pair from the audit log:

**Session-grouping rule (applies to both signals).** Records are grouped by `session_id` for partitioning. When `session_id` is empty OR equals the pre-stage-1 placeholder `<unknown-pre-stage-1>` (allowed by ADR-OB-001 — empty for Stop events or runtime-emitted records without a host session context; placeholder for records emitted before stage 1, per runtime-substrate.md line 89), records fall back to grouping by `date(ts)` (UTC calendar day). This ensures the drift partition is total even for the degenerate-key cases.

**Signal 1 — `stopped-firing`:**

- Cadence window: 5 most recent sessions (per the grouping rule) where the rule's `event` fired at all (any outcome).
- Trigger: 3 consecutive sessions in that window where the rule had zero evaluations (no `pass`/`block`/`warn`/`error` record with `rule_name=<rule>`).
- The trailing-zero pattern means the rule was once active and has gone quiet — a regression candidate.

**Signal 2 — `degrading`:**

- Rate windows: split the last `2N` evaluations of the rule into `N` recent + `N` baseline, where `N = max(5, floor(total_evaluations / 4))` and the rule has ≥10 total evaluations.
- Trigger: `block_rate(recent) / block_rate(baseline) > 1.5` AND `recent` window has ≥2 blocks (avoid false positives from zero-baseline jumps).
- **Zero-baseline guard (DR3-C17):** if `block_rate(baseline) == 0`, the ratio is undefined. The signal is treated as triggered iff `recent` has ≥2 blocks (semantically: a rule that wasn't blocking but now is, is "degrading"). Any implementation MUST short-circuit on the zero-baseline case before dividing, so no division by zero is ever evaluated. Module reference: the aggregation lives in `gvm_hooks/observability/drift.py`; the threshold constants are read from `[drift]` (below).
- Symmetric trigger: same ratio applied to `pass_rate(recent) / pass_rate(baseline)` going DOWN (`< 0.667`). Same zero-baseline guard: if `pass_rate(baseline) == 0`, no trigger (can't degrade pass-rate from zero).

**Both signals are heuristics, not guarantees.** They surface candidates for review, not definitive failures. Output via `gvm-hooks drift` lists each signal with the data window that triggered it.

**Consequences:** Drift detection is implemented as a pure function over `iter_records` output — no separate state. Re-running drift produces the same answer given the same audit log (determinism).

**v1 configurability (GE-27a, fix per DR5-C7):** all four threshold constants are readable from `~/.claude/gvm/config.toml` under a `[drift]` table:

```toml
[drift]
stopped_firing_cadence_window = 5      # default 5 — sessions in the cadence window
stopped_firing_zero_runs      = 3      # default 3 — consecutive zero-firing sessions to trigger `stopped-firing`
degrading_rate_ratio          = 1.5    # default 1.5 — recent/baseline block-rate ratio to trigger `degrading`
degrading_min_evaluations     = 10     # default 10 — minimum total evaluations before degrading applies
```

`config.py` reads `[drift]` keys via `tomllib.load(...)["drift"]` with `.get(key, default)` for each; missing keys fall back to the v1 default. Unknown keys under `[drift]` are rejected at config load (same `schema_version` posture as the rest of `config.toml`). Drift authors can now tune false-positive rate without code changes.

---

### ADR-OB-004 — CLI surface AND automatic end-of-run summary

**Status:** Accepted

**Automatic end-of-run summary (DR5-C6 — closes GE-24 gap):** On `event.kind == "Stop"`, after all Stop-event rules and tail-checks have evaluated and stage 6 has emitted the dispatch decision, the runtime writes a structured end-of-run summary to **stderr** (visible in Claude Code's output to the practitioner — not buried in a log). Construction is performed by `gvm_hooks/observability/summary.py` from the session's audit records, in numbered steps:

1. Filter audit records for the session by `session_id`.
2. Emit a header line naming `skill_id` and `session_id`.
3. Count rules evaluated, then count outcomes: `pass`, `warn`, `block`, `error`.
4. Within `pass`, partition into `pass-through` and `active-pass` per the GE-25 distinction by reading the audit record's top-level `pass_kind` field (populated by stage 6 from `PredicateResult.pass_kind` per the runtime-substrate §4.2 propagation rule; DR7-PD7-C01). `pass_kind="vacuous"` → pass-through bucket; `pass_kind="active"` → active-pass bucket. Records with `pass_kind=null` are non-pass and not included in this partition.
5. Count tail-check outcomes (`tail-check-pass`, `tail-check-fail`, `tail-check-not-yet-run`).
6. Count exit-assertion outcomes (pass / fail).
7. Sum `latency_ms` across the session to produce a duration line.
8. Write the assembled multi-line summary to stderr before exit.

The summary is written verbatim to stderr by stage 6 BEFORE exit. Claude Code's hook integration surfaces stderr to the practitioner inline at skill completion — satisfying GE-24's "shown inline at skill completion, not buried in a log file." A practitioner who wants historical analysis still uses the `status` CLI (below); the summary is the at-fire visibility surface.

**CLI subcommands:** `python -m gvm_hooks <subcommand>` (or installed entry point `gvm-hooks <subcommand>`):

| Subcommand | Purpose | Notes |
|---|---|---|
| `dispatch` | Hook entry point. Reads stdin payload. | Wired into Claude Code's `~/.claude/settings.json` hooks block. |
| `validate <skill_path>` | Author-time manifest validation. | Runs stages 1.5–4 without firing. Exit 0 iff clean. (ADR-RT-010) |
| `init <skill_path>` | Scaffold `SKILL.rules.toml` stub. | (ADR-RT-008b, ADR-RA-002) |
| `opt-out <skill_path>` | Create `SKILL.no-rules` marker. | (ADR-RT-008b) |
| `register <skill_path>` | Force-register a skill without firing. | Operator convenience; auto-register is the default path. |
| `unregister <skill_id>` | Remove a registry entry. | Intentional skill removal. |
| `enable <path>` | Add a path to `enabled_roots`. | Edits `~/.claude/gvm/config.toml`. |
| `repair-config` | Remove broken `enabled_roots` entries with confirmation. | (ADR-RT-008c) |
| `audit tail [--lines N] [--outcome X] [--rule R] [--skill S] [--since DUR]` | Stream the audit log with filters. | Default: last 50 lines. |
| `audit grep <pattern>` | Substring search across audit `reason` and `context` fields. | Streaming. |
| `status [--since DUR] [--exit-on-error]` | Summary report. | Non-zero exit on any of: (a) error outcome in window, (b) BLOCKED-state skill, (c) missing enabled_roots entry. (ADR-RT-012, matches GE-N11 verbatim) |
| `drift [--skill S] [--since DUR]` | Run drift signals and report. | (ADR-OB-003) |
| `audit archives list` | List rotated archive files with size + time range. | (ADR-OB-005) |
| `audit archives delete <archive>` | Remove one archive (confirms unless `--force`). | (ADR-OB-005) |
| `audit archives delete-older-than <dur>` | Bulk delete archives older than duration. | (ADR-OB-005) |

**Consequences:** No flag is mandatory except where called out. Output formats default to human-readable; `--json` flag on every read subcommand emits one JSON object per record for piping.

---

### ADR-OB-005 — Automatic log rotation at 100 MB with async gzip archive

**Status:** Accepted

**Context:** Deferring rotation to the operator violates the fail-loud posture — practitioners forget, the log grows silently, disk pressure eventually surfaces as an audit-write error. Better to handle rotation inside the runtime where it can be made invisible.

**Decision:** Three components.

**(1) Trigger.** On every audit append, inside the existing `flock` window (ADR-RT-006), the writer calls `os.stat(audit_path).st_size`. If ≥ 100 MB (`AUDIT_ROTATE_THRESHOLD_BYTES = 100 * 1024 * 1024`), rotate before the write.

**(2) Synchronous rotation step.** Within the lock window:

```
1. ts = now-as-YYYYMMDD-HHMMSS
2. os.rename(audit_path, audit_path.parent / f"hook-audit-{ts}.jsonl")
3. open audit_path with O_WRONLY|O_CREAT|O_EXCL, mode 0600  # fresh empty file
4. release lock at the end of the normal write flow
```

The rename + create are inode-level atomic operations on the same filesystem. They complete in microseconds — no measurable impact on the GE-N1 200ms budget. The next concurrent writer (waiting on flock) sees the new empty file.

**(3) Asynchronous compression.** Immediately after rotation (before the writer releases the lock), the writer spawns a detached background subprocess via `_platform.spawn_detached` (POSIX: `start_new_session=True`; Windows: `CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS`). The spawn is wrapped in a `try/except OSError`: if it raises (resource limits, restricted environment, Python interpreter not on PATH), the writer logs a single-line warning to stderr (`gvm-hooks: rotation completed but background compress failed: <error>; archive <path> remains uncompressed`) and continues normally. The rotation itself (rename + create) has already succeeded; compression is best-effort. The exception is caught at the writer boundary and does NOT propagate to `audit.writer.append`'s declared raises (`AuditCorruptError`, `AuditLockError`). The lock is released normally by the writer's existing `try/finally` block.

```
python -m gvm_hooks.audit._compress <archive_path>
```

This process: reads `hook-audit-<ts>.jsonl`, writes `hook-audit-<ts>.jsonl.gz` via `gzip.open(..., 'wb', compresslevel=6)`, fsync, then `os.unlink` the uncompressed file. If it crashes, the operator finds an uncompressed `.jsonl` archive next time they run `gvm-hooks audit archives` — no data loss, runtime unaffected.

**(4) Archive format.** `.jsonl.gz` — single-file gzip, stdlib only. Streaming-readable via `gzip.open(path, 'rt')` with the same line iterator as plain JSONL. Standard logrotate convention; operators who want a zip container can re-package manually. Stdlib `zipfile` would require a different read code path; rejected for that reason.

**(5) Read across archives.** `iter_records(..., include_archives: bool = False)` extends the query API. When True, the reader iterates `hook-audit*.jsonl*` in chronological order (sort by filename), transparently decoding `.jsonl.gz` files. Defaults differ by caller:

- Stop-hook predicates: `False` (current log only — historical archives are out of scope for runtime decisions).
- `gvm-hooks audit grep`, `status --since` with long durations, `drift`: `True`.

**(6) Archive management CLI.** `gvm-hooks audit archives` subcommand:
- `list` — list archives with size and time range.
- `delete <archive>` — remove a specific archive (with confirmation prompt unless `--force`).
- `delete-older-than <duration>` — bulk delete (with confirmation).

Default retention: none. The framework does not auto-delete archives; operators decide.

**Consequences:**

- New module: `gvm_hooks/audit/rotate.py` (synchronous step) + `gvm_hooks/audit/_compress.py` (background entry point).
- The 100 MB threshold is a constant in v1; configurable via `~/.claude/gvm/config.toml` if practitioners ask in v2.
- A pathological case: multiple concurrent appends each see size ≥ 100 MB before rotation completes. Mitigation: the rename inside flock means only the first writer through the gate sees the over-threshold file; subsequent writers see the fresh empty file. No double-rotation possible.
- Archives are git-ignored by default (the framework's own `.gitignore` template adds `hook-audit-*.jsonl*`).
- Disk usage: at ~100 MB/archive uncompressed and ~10× compression typical for JSONL (gzip on small repeated-structure JSON), ~10 MB per archive at rest. A heavy user accumulating 50 archives = ~500 MB — reasonable.

---

### ADR-OB-006 — LLM-actor visibility surface (UserPromptSubmit hook)

**Status:** Accepted

**Context:** GE-33 — the framework's existing observability surfaces (end-of-run summary, `status` CLI, `audit` CLI) serve the human practitioner (A-2/A-3). The LLM agent (A-1) is the actor that issues the gated tool calls; without a surface that injects recent `warn` / `block` / `error` outcomes into its turn, the agent cannot self-correct in real time. The P6-C06-audit dogfood discovery showed this concretely: the live triage-bypass rule fired `warn` correctly, but the LLM running the build only learned about the warn when the practitioner queried `gvm-hooks audit` and pointed it out. A gate the actor cannot see is structurally equivalent to no gate at all (the phantom-gate failure mode I-1). GE-34 additionally requires that no rule promote from `warn` to `block` until this surface is operational, because a `block` outcome stripped of methodological context cannot be acted on coherently.

**Options Considered:**

1. **stderr from end-of-run summary (status quo).** GE-24's summary writes to stderr at `Stop`. Claude Code surfaces stderr to the practitioner, but the next LLM turn starts with a fresh context — stderr from a prior Stop does not appear in the agent's prompt unless the agent explicitly reads it. Rejected: the visibility loop never closes for the LLM actor.
2. **Pre-tool-use injection (block-mode only).** Block outcomes reach the LLM as tool errors. Sufficient for promoted rules, but does not address warn-mode rules whose entire purpose is to inform without blocking. Rejected: misses the most important case (the framework's standing dogfood policy ships every rule in warn first).
3. **Per-turn context injection via `UserPromptSubmit`.** A hook bound to Claude Code's per-turn context-injection event reads the audit log for in-window adverse outcomes and emits them as a structured block via the host's documented `additionalContext` mechanism. The block appears in the LLM's next turn alongside the user's content but distinguishable from it (sentinel marker / channel separation). **Accepted.**

**Decision:** The runtime ships a per-turn LLM-actor visibility hook bound to `UserPromptSubmit`. The hook's pure-data entry point is `gvm_hooks.observability.visibility.collect(now)`, which returns a `VisibilityPayload`. The CLI shim `gvm-hooks visibility emit` adapts the payload to the host adapter's per-turn context-injection contract. The host adapter (`gvm_hooks.host_adapter.claude_code.parse`) is extended to accept `UserPromptSubmit` per runtime-substrate ADR-RT-016. The lookback window and host-readiness gate live in `~/.claude/gvm/config.toml`'s `[visibility]` table per cross-cutting §4.1.

**Consequences:**

- New module: `gvm_hooks/observability/visibility.py`. Consumes `audit.query.iter_records` (via `since_ts` + `outcome` filters; same shared-lock semantics as `status`/`audit`).
- The hook is read-only — no audit-log writes, no enforcement. A failure in the hook MUST fail open (ADR-RT-001 — don't break Claude Code): on `OSError` or `AuditLockError`, log a single-line stderr diagnostic and exit 0 with no `additionalContext`.
- Empty windows MUST produce no `additionalContext` payload — no signal → no prompt bloat. The framework declines to compete for the LLM's attention when it has nothing to say.
- Block content MUST be wrapped in a sentinel marker (named in §5.5 below) that is distinguishable from user-authored content. Per `feedback_no_silent_allows` and the spoofing defect class, the runtime MUST emit through the host's documented `additionalContext` channel — never by concatenating into the user message body.
- GE-34's manifest-load `surface_ready` guard is enforced in `runtime-substrate.md` ADR-RT-017; the readiness flag MUST be set explicitly by the practitioner via `gvm-hooks visibility confirm-ready` (§5.5) and MUST NOT be auto-discovered (Bach & Bolton: silent-true is a defect class).

---

## 4. Component Design

### 4.1 Module layout (extends `runtime-substrate.md` ADR-RT-013)

```
src/gvm_hooks/
├── audit/
│   ├── writer.py           # append (ADR-RT-006)
│   ├── query.py            # iter_records, include_archives (ADR-OB-002, OB-005)
│   ├── rotate.py           # 100 MB threshold + sync rename (ADR-OB-005)
│   └── _compress.py        # background gzip entry point (ADR-OB-005)
└── observability/
    ├── __init__.py
    ├── drift.py            # signal computation
    ├── status.py           # status report + exit code logic
    ├── summary.py          # end-of-run summary on Stop (ADR-OB-004 + §5.4) — R13 M-4 fix
    ├── audit_query.py      # `audit` subcommand pure-data logic (P6-C06-audit)
    ├── visibility.py       # LLM-actor visibility hook entry + confirm-ready CLI (ADR-OB-006, GE-33/34)
    └── cli.py              # all `audit` / `status` / `drift` / `visibility` subcommand handlers
```

`cli.py` consumes only `audit.query.iter_records`, `registry.read`, and `config.read`. It does not import predicate modules. The `visibility.py` module is additionally consumed by the host-adapter's `UserPromptSubmit` event handler (runtime-substrate ADR-RT-016) and by the manifest-load `surface_ready` guard (runtime-substrate ADR-RT-017).

### 4.2 Status report data flow

```
gvm-hooks status
  ├─▶ audit.query.iter_records(since=24h)
  ├─▶ registry.read()  →  skills + their states
  ├─▶ config.read()    →  enabled_roots
  ├─▶ aggregate by outcome
  ├─▶ aggregate by skill_id (BLOCKED detection)
  ├─▶ check enabled_roots paths exist on disk
  └─▶ format report + exit code
```

Cost: O(records in window). For a 24h window with ~10k records, ≤200ms — well under any interactive threshold.

### 4.3 LLM-actor visibility data flow (ADR-OB-006)

```
host UserPromptSubmit event
  ├─▶ host_adapter.claude_code.parse(stdin)   # ADR-RT-016 — extends _CANONICAL_KINDS
  ├─▶ visibility.collect(now)
  │     ├─▶ config.read()                    # [visibility].lookback_duration
  │     ├─▶ audit.query.iter_records(
  │     │     since_ts=now − lookback_duration,
  │     │     outcome ∈ {warn, block, error})
  │     ├─▶ project records → VisibilityRow tuple
  │     └─▶ wrap in VisibilityPayload (with sentinel marker)
  └─▶ host_adapter emit additionalContext       # via Claude Code hook output contract
                                                # empty payload → no emission (no signal → no noise)
```

Cost: O(records in window). The default `lookback_duration` is 1 hour; for ~100 records typical in an active session ≤50 ms — bounded below the GE-N1 200 ms ceiling. `acquire_lock=False` (operator-CLI default; the hook is read-only and tolerates one-record-stale reads).

The hook is **fail-open** (ADR-RT-001 — don't break Claude Code). A failure (audit corruption, lock unavailable, OSError) emits one line of stderr diagnostic and exits 0 with no `additionalContext` — degrading silently to the pre-visibility state, never blocking the practitioner's turn.

---

## 5. API Boundary Contracts

### 5.1 `AuditRecord` schema

The runtime constructs a frozen value object whose fields are below. The dataclass declaration lives in `gvm_hooks/audit/_record.py`; this section is the contract.

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `v` | int | no | Schema version (currently `1`). Matches ADR-OB-001 `v`. |
| `ts` | str | no | Pre-serialised ISO-8601 UTC string with ms precision (e.g. `"2026-05-14T10:30:00.123Z"`). Stored as `str`, not `datetime`, so `json.dumps` never sees a `datetime` (DR3-C10). The writer formats wall-clock via the stdlib UTC formatter BEFORE constructing the record. |
| `monotonic_ns` | int | no | Per-process monotonic ns at record creation. Used for ordering within a session and as the tail-seek hint. |
| `session_id` | str | no | Opaque from host adapter. Empty string for post-stage-1 events with no session; `<unknown-pre-stage-1>` for records emitted before stage 1 (parse failure, stage-0 config error). |
| `skill_id` | str \| None | no (nullable) | Resolved skill. `None` for `outside-enabled-roots` (post-stage-1; no skill resolved). For records emitted BEFORE stage 1, carries the string `<unknown-pre-stage-1>` (sibling-rule mirroring `session_id`); a consumer treating "no skill resolved" must union both forms. |
| `rule_name` | str \| None | no (nullable) | Rule that fired (`None` for outcomes with no rule context). |
| `event` | str | no | Canonical event string (`HookKind` or `HookKind:Tool`). For runtime-emitted records that fail BEFORE stage 1 (parse failure, stage-0 config error), the value is the literal `<runtime-pre-stage-1>` placeholder; post-stage-1 records always carry the real event identity. |
| `outcome` | str | no | One of `KNOWN_OUTCOMES` (cross-cutting.md §4.4). |
| `reason` | str | no | Human-readable reason; may be empty for `pass`. |
| `context` | Mapping[str, Any] | no | Event-derived structured data, bounded to 4 KB. Includes the rule's `gated_artefact_or_tool` value under key `context.gated_artefact_or_tool` (per cross-cutting §4.1 `Rule`; DR7-CF-8). |
| `predicate_context` | Mapping[str, Any] \| None | no (nullable) | Predicate-derived data, keyed by `rule_name` (see ADR-OB-001). `None` when no rule contributed. |
| `latency_ms` | int \| None | no (nullable) | End-to-end latency in ms. Always emitted; `None` only for the `outside-enabled-roots` short-circuit. |
| `runtime_version` | str | no | `gvm-hooks` package version. |
| `failure_mode` | str | no | Carried from `Rule.failure_mode` (rule-authoring ADR-RA-001) — enumerated string. Runtime-emitted records use `"protocol-drift"`. DR6-C2. |
| `pass_kind` | str \| None | no (nullable) | Carried from `PredicateResult.pass_kind`. `"active"` / `"vacuous"` for `outcome=pass`; `None` otherwise. Powers GE-25 summary partition (DR7-PD7-C01). |

### 5.2 `iter_records` return shape

A generator of `AuditRecord`. Lazy; closes the underlying file when exhausted or when the consumer calls `.close()`. Safe to interrupt mid-iteration.

### 5.1b `audit.writer.append` contract

Defined in `gvm_hooks/audit/writer.py`. Contract:

1. **Input.** A fully-built `AuditRecord` value (§5.1). No dict, no kwargs.
2. **Effect.** Atomic JSONL append under `flock` (ADR-RT-006). Within the same lock window, the writer delegates to `audit.rotate.maybe_rotate` when the file size meets the rotation threshold (ADR-OB-005).
3. **Return.** None.
4. **Raises.** `AuditCorruptError` (tail-verification detected an invalid last line); `AuditLockError` (lock acquisition failed after the configured retries).
5. **Serialisation.** Record fields are converted to a plain mapping and emitted as one line of JSON terminated by `\n`. The `ts` field is already an ISO-8601 string, so the JSON encoder never sees a `datetime`.

Producer is `runtime.dispatch` stage 6.

### 5.3 `status` output JSON (when `--json` is passed)

Top-level object. Field shapes (not a fixture — values shown as JSON types):

| Field | Type | Purpose |
|---|---|---|
| `since` | string | Echo of the `--since` duration argument. |
| `totals` | object | Counts keyed by outcome name. Keys are the values of `KNOWN_OUTCOMES` (cross-cutting.md §4.4) with hyphens transliterated to underscores for JSON identifier hygiene. Each value is a non-negative integer. |
| `blocked_skills` | array of object | One entry per skill currently in BLOCKED state. Each entry has `skill_id` (string), `path` (string), `last_seen` (ISO-8601 string). |
| `enabled_roots_missing` | array of string | `enabled_roots` entries that no longer resolve on disk. |
| `hash_drift_skills` | array of string | Skill IDs whose recorded manifest hash no longer matches. |
| `exit_code` | int | Mirrors the process exit code, for callers that capture stdout. |

Serialiser: `gvm_hooks/observability/status.py`.

### 5.4 `write_end_of_run_summary` contract (R13 C-5 fix)

The end-of-run summary's API boundary, named here so the wiring matrix in `specs/implementation-guide.md` §3 has a declared signature to point at (Hard Gate 6).

| Property | Value |
|---|---|
| Module | `gvm_hooks/observability/summary.py` |
| Public callable | `write_end_of_run_summary(session_id: str) -> None` |
| Inputs | `session_id` from the dispatching `CanonicalEvent.session_id` |
| Side effect | Writes one human-readable structured summary block to `sys.stderr` |
| Reads | `audit.query.iter_records(audit_path, session_id=session_id)` over the just-closed session's records |
| Raises | Best-effort fail-open — catches `OSError` (filesystem-edge), logs single-line stderr diagnostic, returns. Per ADR-RT-001 (don't break Claude Code) |
| Call site | `runtime.dispatch` end of stage 6, gated by `if event.kind == "Stop"`. Invoked AFTER `audit.writer.append(record)` (so the Stop record is visible to the summary's own `iter_records` call) and BEFORE `sys.exit` (so the operator sees the summary in the Claude Code stop output) |
| `pass_kind` partition | Reads each record's top-level `pass_kind` field (cross-cutting §4.3) and partitions: `pass_kind == "active"` → active-pass bucket; `pass_kind == "vacuous"` → pass-through bucket; null + outcome=pass on a runtime-emitted record → pass-through |
| Absent tail-checks | When the session has no tail-check records (Slice A — pre-P7-C09), summary steps 5 and 6 emit section headers with zero counts. Section headers are always present per TC-GE-24-01. R13 I-5 fix |
| Wire-shape interim | Reads `iter_records` as `dict[str, Any]` (its v1 return shape per §5.2). When P6-C07 ships the `AuditRecord` dataclass refactor, this module switches to reading the typed surface (P6-C07 is demand-driven; first consumer is this module per impl-guide §3 wiring matrix) |

### 5.5 LLM-actor visibility contracts (ADR-OB-006)

**`visibility.collect(now)` — pure-data entry point.** Lives in `gvm_hooks/observability/visibility.py`. Reads config + audit log; returns a frozen `VisibilityPayload`. Side-effect-free.

| Property | Value |
|---|---|
| Module | `gvm_hooks/observability/visibility.py` |
| Public callable | `visibility.collect(now: datetime) -> VisibilityPayload` |
| Inputs | `now` — timezone-aware UTC datetime (testability hook; defaults to wall clock when None) |
| Reads | `config.read()` (for `[visibility].lookback_duration`), `audit.query.iter_records` (with `since_ts`, `outcome ∈ {warn, block, error}`, `acquire_lock=False`) |
| Returns | A `VisibilityPayload` (see below) |
| Raises | Best-effort fail-open — `OSError` and `AuditLockError` caught, logged one-line to stderr, function returns an empty `VisibilityPayload` (per ADR-RT-001) |

**`VisibilityPayload` contract.** Frozen dataclass declared in `gvm_hooks/observability/visibility.py`; this section is the contract.

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `lookback_duration` | str | no | Echo of the configured duration (e.g. `"1h"`, `"24h"`); the canonical duration grammar lives in **cross-cutting §4.5** (R10 MP-3 fix — prior reference to "observability §5.3" was a dangling pointer; §5.3 is the `status --json` output shape, not a grammar definition). |
| `rows` | tuple of `VisibilityRow` | no | One per surfaced record. Empty tuple when no in-window adverse outcomes — signals the hook to emit no `additionalContext` payload. |
| `truncated` | bool | no | True iff the in-window count exceeded an internal cap (default 50 rows) — same `truncated` semantics as `AuditQueryReport` (§5 audit_query). |
| `total_matched` | int | no | Count before the cap is applied. Always ≥ `len(rows)`. |

**`VisibilityRow` shape.** Projection of `AuditRecord` to the fields the LLM actor needs to act on. Drops fields that bloat the prompt without informing decisions (`latency_ms`, `runtime_version`, `context`, `predicate_context`, `monotonic_ns`).

| Field | Type | Optional | Purpose |
|---|---|---|---|
| `ts` | str | no | ISO-8601 UTC string (wire format from §5.1). |
| `session_id` | str | no | Session that produced the record. The LLM uses this to discriminate its own session from prior sessions. |
| `skill_id` | str \| None | no (nullable) | Resolved skill or `None` for `outside-enabled-roots`. |
| `rule_name` | str \| None | no (nullable) | Rule that fired. |
| `outcome` | str | no | Values are a subset of `KNOWN_OUTCOMES` (cross-cutting §4.4): specifically `{warn, block, error}` — the filter applied in `visibility.collect` guarantees only these three values appear in production rows. Consumers building synthetic test fixtures MUST restrict `outcome` to this set (R10 Panel B Minor fix). |
| `reason` | str | no | The audit record's `reason` field verbatim. |

**`gvm-hooks visibility` CLI subcommand surface (extends ADR-OB-004 §4.4).** Two sub-subcommands; per cross-cutting §4.4 `KNOWN_OUTCOMES`-style closure, the set is fixed at the spec level — adding a third is a spec change.

| Sub-subcommand | Effect | Exit codes |
|---|---|---|
| `gvm-hooks visibility emit` | Read `VisibilityPayload` via `visibility.collect`; format the sentinel-wrapped payload body (see "Sentinel marker" below); print to stdout a single JSON object matching the **Claude Code `UserPromptSubmit` hook output contract**: `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "<sentinel-wrapped payload string>"}}` (R10 MP-1 fix — 3-panel-confirmed Critical: prior text "see runtime-substrate ADR-RT-016" did not bottom out in an envelope contract). The `additionalContext` value is the sentinel-wrapped block as a single string. Empty payload → exit 0 with no stdout (no `additionalContext` payload at all; the host injects nothing). | 0 always (fail-open per ADR-RT-001). |
| `gvm-hooks visibility confirm-ready` | Set `[visibility].surface_ready = true` in `~/.claude/gvm/config.toml` via the `config.write_config_keys` API (cross-cutting §4.5 `config.write` contract — uses `_atomic.atomic_write_bytes`, no `tomli-w` runtime dep). Prompts the practitioner to confirm the visibility hook is wired and the `UserPromptSubmit` event is reaching the runtime (e.g. by checking that one prior session has emitted a `visibility.emit` audit record). The only sanctioned way to set the flag — explicit practitioner action, never auto-discovery (GE-34 / Bach & Bolton: silent-true is a defect class). **Idempotency note (R11 SP-R11-B4 fix — separates argparse from already-set):** callers implementing idempotent setup scripts (e.g. CI bootstrap) should treat exit codes 0 AND 3 (already-set) as success; exit 1 indicates a filesystem failure (actionable); exit 2 indicates a CLI usage error (argparse-level — e.g. typo'd flag) and should NOT be silently treated as success even by idempotent callers (R11 SP-R11-B4 fix: previously exit 2 was double-purposed for both argparse-error AND already-set, which made idempotent scripts inadvertently tolerant of their own misconfiguration). | 0 on successful write; 2 on argparse / CLI-usage error (caller has a bug); 3 on already-set (idempotent no-op); 1 on filesystem write failure. |

**Sentinel marker.** The `visibility emit` block sent to the host MUST be wrapped in a documented sentinel form that distinguishes it from user-authored content. The framework's convention is the literal opening tag `<gvm-hooks-visibility>` and closing tag `</gvm-hooks-visibility>` around the payload body — chosen because Claude Code's `additionalContext` channel is itself the structural separator (per Claude Code hook contract); the sentinel tags are a defensive secondary marker for any consumer that flattens channels. The tag form is the same canonical convention as cross-cutting §4.6 (sentinel-marker discipline).

---

## 6. Integration Points

| With | Direction | Contract |
|---|---|---|
| `runtime-substrate.md` (writer) | inbound | JSONL append per record schema |
| Stop-hook predicates | inbound (read) | `audit.query.iter_records` |
| `rule-authoring.md` (citation-extraction, etc.) | inbound (read) | Same query API |
| Operator (human via CLI) | inbound | `gvm-hooks audit | status | drift | visibility confirm-ready` |
| CI (`status --exit-on-error`) | inbound | Exit code |
| LLM agent (A-1) | outbound (read) | `gvm-hooks visibility emit` → host `additionalContext` channel (ADR-OB-006 / runtime-substrate ADR-RT-016) |
| Manifest-load path | inbound (read) | `[visibility].surface_ready` flag read by ADR-RT-017's promotion guard |

---

## 7. Error Handling & Edge Cases

| Scenario | Behaviour |
|---|---|
| Audit log missing | Read returns empty iterator; `status` reports no records and exits 0 (no error to surface) |
| Audit log has malformed line mid-stream | Stderr warning, skip that line, continue iteration |
| `since_ts` later than every record | Empty iterator; `status` exits 0 |
| Drift requested for a rule with <10 evaluations | Drift output: "insufficient data for <rule>; need ≥10 evaluations" — not an error |
| `status --exit-on-error` with zero errors | Exit 0 |
| `status --exit-on-error` with N error outcomes | Exit 1; output names the error records |
| `enabled_roots` entry no longer exists | `status` lists it under `enabled_roots_missing`; exit 1 with `--exit-on-error` |
| `visibility emit` with audit log missing | `visibility.collect` returns empty `VisibilityPayload`; CLI emits no `additionalContext` and exits 0 (fail-open per ADR-RT-001) |
| `visibility emit` with audit lock unavailable | One-line stderr diagnostic; CLI emits no `additionalContext` and exits 0 (fail-open) |
| `visibility emit` with empty in-window match set | CLI exits 0 with no stdout (no signal → no noise; ADR-OB-006) |
| `visibility confirm-ready` invoked when flag already true | Exit 3 (R11 SP-R11-B4 fix — separated from argparse exit 2) with stderr noting the flag is already set; no-op on the config file |

---

## 8. Testing Strategy

| Concern | Tests |
|---|---|
| Record schema round-trip (write then read) | TC-GE-12-* |
| Streaming reader handles large file without OOM | TC-GE-11-* |
| Rotation fires at 100 MB threshold | TC-GE-26-* |
| Concurrent writes during rotation produce no torn lines | TC-GE-N9-* |
| Read across `.jsonl` + `.jsonl.gz` archives | TC-GE-11-* |
| Background gzip crash recovery (uncompressed archive readable) | TC-GE-N8-* |
| `since_ts` tail-window optimisation | TC-GE-N1-* (perf) |
| Malformed line skipped, others read | TC-GE-N8-* |
| Drift `stopped-firing` threshold | TC-GE-27-* |
| Drift `degrading` threshold | TC-GE-27-* |
| `status --exit-on-error` on clean log | TC-GE-24-* |
| `status --exit-on-error` on log with errors | TC-GE-24-* |
| BLOCKED-skill detection in status | TC-GE-25-* |
| LLM-actor visibility hook emits structured block on UserPromptSubmit | TC-GE-33-01 |
| Empty in-window match produces no `additionalContext` payload | TC-GE-33-02 |
| Sentinel marker / `additionalContext` channel distinguishes hook block from user content | TC-GE-33-03 |
| `visibility confirm-ready` is the only sanctioned path to `surface_ready = true` | TC-GE-34-03 |

---

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-05-24 | **R11 confirmation re-review fixes applied (2 Important + 1 Minor).** (1) MP-R11-1 (multi-panel B+C confirmed): §5.1 `outcome` field row inline 11-value enumeration removed — it had drifted from cross-cutting §4.4 when R10 added `visibility-emitted`/`visibility-empty`; row now points exclusively at the canonical source. Same fix applied at runtime-substrate ADR-RT-006 step 7. (2) SP-R11-B4 (Minor): `confirm-ready` exit-code 2 conflation split — exit 2 now means CLI usage / argparse error (do NOT swallow); exit 3 is the new "already-set" idempotent no-op; CI scripts treating "0 + 2 as success" was a footgun. §7 error-handling table row updated. Paired HTML sibling updated. | R11 confirmation re-review (2026-05-24): R10 fix-propagation gaps. MP-R11-1 was 2-panel-confirmed (Panels B + C) and is the exact BC-1 fix-propagation pattern named as a promotion candidate in R10's calibration entry — recurrence motivates BC-4 promotion. |
| 2026-05-24 | **R10 design-review fixes applied to ADR-OB-006 / §5.5.** (1) `gvm-hooks visibility emit` row in §5.5 CLI table extended with the full Claude Code `UserPromptSubmit` hook output envelope: `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "<sentinel-wrapped payload>"}}` — closes R10 MP-1 (3-panel-confirmed Critical: stdout JSON envelope was undeclared; prior text deferred to ADR-RT-016 which deferred back to §5.5). (2) `gvm-hooks visibility confirm-ready` row points at cross-cutting §4.5's `config.write` contract for the write path; adds idempotency note (exit 0 + 2 are both success for setup-script callers — closes R10 Panel B Minor). (3) `VisibilityPayload.lookback_duration` and `VisibilityRow.outcome` field rows now cite cross-cutting §4.5 (canonical duration grammar) and §4.4 (`KNOWN_OUTCOMES`) — closes R10 MP-3 + Panel B Minor. Paired HTML sibling updated. | R10 design review 2026-05-24: 2 Critical + 11 Important + 14 Minor across 4 panels; user disposition "Fix all". |
| 2026-05-24 | **Added ADR-OB-006 (LLM-actor visibility surface) + §4.3 data flow + §5.5 contracts (`visibility.collect`, `VisibilityPayload`, `VisibilityRow`, `gvm-hooks visibility emit|confirm-ready` CLI surface) + integration row for LLM agent (A-1) + error-handling rows + testing-strategy rows for TC-GE-33-* and TC-GE-34-03. Module layout (§4.1) extended with `visibility.py` and `audit_query.py`. Paired HTML sibling updated.** | GE-33 + GE-34 promoted to `requirements.md` on 2026-05-24 in response to the P6-C06-audit dogfood discovery (the live triage-bypass rule was firing `warn` correctly but invisibly to the LLM actor — the framework was reproducing the phantom-gate failure mode it exists to prevent). The visibility surface closes the LLM-as-actor feedback loop; GE-34's safety guard prevents block-mode promotion before the loop is operational. Manifest-load enforcement of GE-34 lives in runtime-substrate ADR-RT-017 (this spec defines the read side of the flag; the runtime defines the gate side). |
| 2026-05-22 | **§5.1 `predicate_context` row tightened — points at runtime-substrate §4.4 cap-and-collapse algorithm (P9-C06).** Original prose described a 4 KB bound and collapse rule but had no enforcement chunk. New wording names the four-step algorithm explicitly and lists the sentinel variants. Paired HTML sibling updated in the same row. | P9-C05 R1 M-2 audit found two predicates with unbounded list shapes; the bound cannot remain advisory. Decision captured in runtime-substrate ADR-RT-014. |
| 2026-05-22 | **§5.1 `context` row updated — per-field cap via `_PAYLOAD_FIELD_CAPS` (P9-C05).** Original prose said "Bounded to 4 KB (truncated with marker if longer)" without specifying the design. New wording names the table, the constant, the sentinel shape, and the opt-in-per-field contract. Paired HTML sibling updated. | BC-1b concept-grep parallel-site sweep during P9-C05 caught the spec/code drift; fixed at point of discovery rather than parked. |
| 2026-05-14 | Initial draft | Defines audit record v=1 schema, streaming query API, drift heuristics, CLI surface |
