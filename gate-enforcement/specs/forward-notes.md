# Forward Notes

> **HTML pairing exemption:** this file is build-internal communication
> between chunks (per gvm-build SKILL.md rule 24), not a user-facing
> spec. No paired `forward-notes.html` is produced. R10 M-6.



Cross-chunk notes from completed chunks addressed to specific future chunks. `/gvm-build` reads this file at GENERATE PROMPT time and includes any section matching the current chunk's ID under the prompt's `## Carried Notes from Prior Chunks` heading.

**Conventions:**
- One `## P{X}-C{XX}` section per future chunk that has carried notes.
- Multiple notes accumulate under the same section (append-only).
- Each note: short title, written-by chunk + ISO date, content or pointer to a spec ADR.
- After a future chunk consumes a note, the chunk's handover records the consumption; the note here is marked `[consumed by P{X}-C{XX} on YYYY-MM-DD]` rather than deleted — audit trail preserved.

---

## P3-C05

### Concurrency-edge shapes carried from P3-C04 (rotation)
**Written by:** P3-C04 — 2026-05-15
**[consumed by P3-C05 on 2026-05-15]**

P3-C04 ships rotation as a pure in-lock atomic helper. Its `realistic-fixture-not-applicable` rationale claimed that concurrency edges around rotation are P3-C05's stress-test scope. The specific shapes P3-C05 should exercise:

1. **Two appends both seeing pre-rotation size.** Per ADR-OB-005 part (1), the "rename inside flock" invariant guarantees only the first writer through the gate rotates; subsequent writers see the fresh empty file. The stress test (8 processes × 500 records) at the rotation threshold should observe exactly ONE archive sibling per crossing — not N siblings if N processes each independently rotated.
2. **Rotation under contention.** A process holding the write lock at threshold-1 bytes appends one record that pushes size over threshold AND triggers `maybe_rotate` AND closes the lock AND yields to a contending process. The contending process should land on the fresh empty file. Assertion: no records lost between the archive and the live log.
3. **Same-second double rotation.** P3-C04 added `_resolve_archive_path` with `-N` suffix to handle this. Stress test should exercise it by deliberately rotating two adjacent intervals in <1s and asserting both archives exist (one as `hook-audit-<ts>.jsonl`, one as `hook-audit-<ts>-1.jsonl`).

These three shapes were deferred from P3-C04's TDD-3 realistic-fixture variant; P3-C05's concurrent stress test is the right venue for OS-level concurrency assertions (unit tests can't usefully simulate). Re-read this note when planning P3-C05's stress harness — these shapes should be parametrised cases, not afterthoughts.

---

## P6-C02

### `include_archives` should ignore `acquire_lock` for archive iteration
**Written by:** P3-C04b — 2026-05-15

P3-C04b ships `iter_records(audit_path, *, acquire_lock=False, ...)`. The lock keyword controls whether the live audit log is read under flock. P6-C02 extends the API with `include_archives: bool = False` to transparently iterate `hook-audit*.jsonl*` (including `.jsonl.gz` archives).

**Design recommendation:** for archive files (`.jsonl` and `.jsonl.gz` siblings), `acquire_lock` should be IGNORED — archives are immutable by definition (the rotation step renamed away from the live path and the compressor never re-opens). Acquiring a lock on an archive is pointless work and risks confusing future maintainers who might think archives are mutable.

Suggested shape:
```python
def iter_records(audit_path, *, acquire_lock=False, include_archives=False, ...):
    if acquire_lock and include_archives:
        # Lock applies only to the live audit_path; archives iterate
        # without lock since they are immutable post-rotation.
        ...
```

Document the asymmetry in the docstring + add a test asserting `acquire_lock=True, include_archives=True` does NOT call `_platform.acquire_exclusive_lock` for each archive file (only for the live log).

---

## P6-C06

### `gvm-hooks audit archives list` CLI is the operator-facing archive inspection surface
**Written by:** P3-C04 — 2026-05-15

P3-C04's `audit/_compress.py` docstring soft-references `gvm-hooks audit archives list` as the operator's archive-inspection command. P6-C06 owns this CLI per the impl-guide row. When P6-C06 lands, it should:

1. Implement `gvm-hooks audit archives list` to enumerate `hook-audit*.jsonl*` siblings of the live audit log, showing path + size + time range.
2. Distinguish uncompressed (`.jsonl`) from compressed (`.jsonl.gz`) so operators can spot archives whose async compression failed — those are the visibility surface for the `_compress` spawn-failure stderr warning that P3-C04 emits.
3. Add `delete <archive>` and `delete-older-than <duration>` per ADR-OB-005 part (6) with confirmation prompts unless `--force`.

The reference to this CLI in `_compress.py`'s docstring is the audit trail proving the forward dependency exists; P6-C06's handover should close out this note with `[consumed by P6-C06 on YYYY-MM-DD]`.

---

## P6-C07

### `iter_records` should yield `AuditRecord` instances after the frozen dataclass ships
**Written by:** P3-C04b — 2026-05-15

P3-C04b's `audit/query.py::iter_records` yields `dict[str, Any]` in v1 because the `AuditRecord` frozen dataclass does not yet exist. ADR-OB-002 §5.1 names `AuditRecord` as the documented return type. P6-C07 ships the dataclass.

**Refactor target:**
1. Import `AuditRecord` from `gvm_hooks.audit._record`.
2. In `iter_records` (both the materialise-under-lock and streaming paths), project the parsed dict into `AuditRecord(**record)` before yielding. Unknown fields (Kleppmann forward-compat) need to be tolerated — either via `dataclass(slots=False, kw_only=True)` with `__init_subclass__`-style ignore, or via an explicit `{k: v for k, v in record.items() if k in AUDIT_RECORD_FIELDS}` projection.
3. Update the type annotation: `Iterator[dict[str, Any]]` → `Iterator[AuditRecord]`.
4. Update all P4 / P6 / P7 consumers that currently access record fields via `record["k"]` to use `record.k` attribute access. Mechanical rewrite via search-and-replace per consumer module.
5. Update `test_query.py` assertions from `out[0]["rule_name"]` to `out[0].rule_name` (or keep both shapes via `dataclasses.asdict` for one-off compatibility).

The v1 dict yield is documented in `query.py`'s module docstring with a pointer to this forward-note. When P6-C07 lands, this note is consumed and the docstring stub removed in the same chunk.

---

## P7-C01

### Deep-vs-shallow freeze of `args` / `result` mappings
**Written by:** P1-C03 — 2026-05-14
**[consumed by P7-C01 on 2026-05-16 — resolved in favour of option (a), recursive freeze. `host_adapter.claude_code._deep_freeze` wraps every `dict` in `MappingProxyType`, converts every `list`/`tuple` to a `tuple`, and every `set` to a `frozenset`, recursively. Rationale: full runtime immutability with no reliance on predicate good behaviour; the microsecond cost is immaterial against the 200ms p95 PreToolUse budget. Covered by `tests/unit/test_host_adapter_deep_freeze.py`.]**

The P1-C03 stub enforces "read-only mapping" (runtime-substrate §4.1 line 151) via `types.MappingProxyType` applied SHALLOWLY to the top-level dict. Sufficient because the stub's supported payloads (`PreToolUse:Read`, `PostToolUse:Write`) are flat dicts with no nested mutable structure.

P7-C01 must decide before adding tools with nested payloads (e.g. `Edit`'s `tool_input.edits` is a list of dicts; predicates could mutate inner dicts under shallow freeze):

(a) **Recursive freeze** — walk the dict tree, wrap each level in `MappingProxyType`. Full runtime immutability. Costs: small perf hit per parse, code complexity.

(b) **Shallow freeze + behavioural contract** — trust ADR-RT-004's "predicates MUST NOT mutate" rule. Cheaper. Risk: a buggy predicate silently corrupts a nested payload that other predicates later read.

Full rationale and the spec-ambiguity discussion is in `specs/runtime-substrate.md` §5.1 ("Read-only mapping — open decision for P7-C01"). This forward note is the pointer; the spec section is the canonical content.

---

## P3-C02

### TOCTOU re-stat loop hardening for high-contention audit writer
**Written by:** P2-C04 — 2026-05-15

P2-C04's `_with_exclusive_lock` (`src/gvm_hooks/registry.py`) implements the DR3-C16 TOCTOU re-stat as a single check after lock acquisition: if the open `fd`'s inode no longer matches the on-disk file (rotation between `os.open` and `flock` acquisition), close + re-open + re-lock once. After the re-open, no further re-stat is performed.

The registry sees low write contention (one write per session-start + one per skill auto-register + one per first-seen-cwd-root), so a SECOND rotation in the brief window between the re-open and the re-lock is astronomically unlikely. The audit writer (which P3-C02 wholesale-replaces) faces fundamentally higher write contention — every hook fire from every concurrent skill produces an append. P3-C02 should evaluate whether to:

1. Lift `_with_exclusive_lock` from `registry.py` verbatim (acceptable if audit-writer rotation is rare).
2. Generalise the TOCTOU check into a small bounded loop (2–3 iterations) that re-stats after each re-open, raising `AuditCorruptError` if the cap is hit. The cap prevents infinite-loop-on-pathological-contention.

The single-check vs. bounded-loop choice is a load-shape decision; P2-C04's reviewer surfaced it as an Important finding at registry scale, but defer-to-audit-writer was the correct call per shared rule 25 (the spec text says "re-stat", not "loop"). The seam is `_with_exclusive_lock`; modify there if option 2 is chosen, or copy-with-modification if the registry's single-check is correct for it.

---

## Slice B — Dispatch-core hardening (re-targeted from P5-C03 per R13 I-6)

### `predicate.type` registry-based existence check [consumed by P4-C07b on 2026-05-22]
**Written by:** P2-C02 — 2026-05-15; **re-targeted to Slice B by R13 design review I-6 fix (2026-05-15)** because the original P5-C03 target is Could-priority (custom-predicate loader) while the underlying need is Must-level (stage-4 mandate). Slice B adds the `citation-extraction` predicate via P4-C07; the predicate registry will be live by then, and `manifest._validate_predicate` is the natural integration point.

P2-C02's manifest validator enforces only that `predicate.type` is a non-empty string (see `_validate_predicate` in `manifest.py`). The full ADR-RT-010 stage-4 mandate ("Each rule's `predicate.type` is a registered type") and the "Predicate config matches the predicate's schema (each predicate exports `validate_config(config) -> None`)" row both require the predicate registry. Slice B should:

1. Add a registry-lookup call inside `manifest._validate_predicate` that raises `ManifestError(rule, "unknown predicate type {type!r}")` when the type isn't registered.
2. Call the registered predicate's `validate_config(config)` after the type check; wrap any raise in `ManifestError(rule, "predicate config invalid: {exc}")`.

Both checks are spec-mandated and currently absent — silent acceptance of unknown predicate types means the rule reaches dispatch where stage 5 will raise a `KeyError` with no rule context. **Slice B closes the gap as part of its predicate-introduction wiring.**

---

## P7-C09

### Top-level `[[tail_check]]` shape check + internal schema [consumed by P7-C09 on 2026-05-25 — `_parse_tail_checks` raises ManifestError on non-list top-level; per-block schema (name / artefact / description / assertion) layered on top; `_check_baseline_capture_reachability` fires §5.1 ConfigError fail-fast for growth-style tail-checks without preceding PreToolUse rule]
**Written by:** P2-C02 — 2026-05-15

P2-C02's `_passthrough_tail_checks` silently coerces non-list `tail_check` values to `()` (e.g. `tail_check = "scalar"` returns no tail-checks rather than raising). This is a silent allow on a malformed top-level field. P7-C09 should:

1. Replace the silent `return ()` with `raise ManifestError(path, "'tail_check' must be an array of inline tables; got {type(raw).__name__}")`.
2. Layer the per-block schema validation (`name`, `artefact`, `description`, `assertion`) on top, per cross-skill-contracts §5.1 `TailCheckSpec`.
3. Implement the fail-fast configuration check from cross-skill-contracts: "manifest declares growth-style tail-check but no PreToolUse rule precedes it" → `ConfigError`.

### `baselines.capture` concurrent-write serialisation contract [consumed by P7-C09 on 2026-05-25 — once-per-session guard implemented in `runtime._maybe_capture_baselines` via `baselines.read() is None` predicate; in-process locking deferred per Claude Code sequential-fire process model (one process per fire), revisit if concurrent hooks ship]
**Written by:** P7-C05 — 2026-05-25

`baselines.capture` does NOT take an `fcntl.flock` around the atomic write. Two concurrent calls with the same `(skill_id, session_id)` would race on the temp-rename. The current contract assumes the dispatcher (P7-C09) calls `capture` exactly once per session at first-PreToolUse — that serialisation is P7-C09's responsibility. When wiring P7-C09: either (a) verify Claude Code never fires two PreToolUse events concurrently for the same session (then the assumption holds), or (b) wrap `capture` in `_platform.acquire_exclusive_lock` on a sibling `.lock` file matching `registry.py`'s precedent. `baselines.capture` docstring already records this assumption.

### `_paths` HOME-at-import uniformity pass
**Written by:** P7-C05 — 2026-05-25 (minor — pass-1 M-7 deferral)

`_paths._GVM_DIR` is bound at import time. Test suites that monkeypatch `HOME` mid-process get stale values from production code. No current consumer failure (all current callers honour env-var overrides first), but worth a future helper-uniformity pass that re-evaluates `Path.home()` on every call. Defer to a generic `_paths` cleanup chunk — out of scope for P7-C05 / P7-C09.

### `content_shape.evaluate` keyword-only `artefact: Path` signature extension [consumed by /gvm-tech-spec on 2026-05-25 — §5.2 amended to declare the kwarg + `inspect.signature` discovery rule; Changelog row added]
**Written by:** P7-C07 — 2026-05-25

`gvm_hooks/assertions/content_shape.py::evaluate` declares the signature `evaluate(event, config, baseline_state, *, artefact: Path) -> AssertionResult`. Cross-skill-contracts §5.2's "BASELINE_SHAPE = single → evaluate(event, config, baseline_state)" is incomplete for assertions that READ artefact content — `BaselineState` only carries `existed` / `line_count` / `file_hash`, not the path itself, so the assertion module cannot call `Path.read_bytes()` without the path being injected.

**P7-C09 contract (the orchestrator MUST respect):**
1. Use `inspect.signature(module.evaluate).parameters` to detect the keyword-only `artefact` parameter. If present, pass `artefact=normalised_artefact_path` (already POSIX-normalised by `baselines.normalise_artefact_path`).
2. For `BASELINE_SHAPE = "single"` assertion modules that do NOT declare the kwarg (e.g. potentially `file_line_count.py` which can read line count from `BaselineState` alone — though see (3) below), do not pass `artefact`; call `evaluate(event, config, baseline_state)`.
3. P7-C06 (`file_line_count`) when it lands: decide whether the line-count assertion also wants the artefact path (likely yes — it needs to read the CURRENT line count of the file at Stop, not the baseline). If yes, it MUST declare the same keyword-only signature for consistency.

**`paired_files.py` (P7-C08) is unaffected** — it uses `BASELINE_SHAPE = "full-mapping"` and receives `(event, config, baselines)` with the full mapping; the path keys are inside `baselines` directly. `[consumed by P7-C08 on 2026-06-02 — premise SUPERSEDED: capture (runtime._maybe_capture_baselines) only stores spec.artefact, never expands config glob keys, so the path keys are NOT inside baselines. Resolution: paired-files reads the current FS at Stop (stateless); signature gains keyword-only project_root. See cross-skill-contracts.md Changelog 2026-06-02.]`

**Surfaced for `/gvm-tech-spec`:** §5.2 needs amendment. Two options the spec amendment must choose between:
- (a) Add the keyword-only `artefact: Path` parameter to the §5.2 single-shape signature row as a documented extension; explain why (BaselineState lacks the path).
- (b) Move the path into `BaselineState` itself (would ripple to P7-C05 wire format — breaking change, not preferred).

P7-C07 chose (a) and locked it with `test_evaluate_has_keyword_only_artefact_param` in `tests/unit/test_assertions_content_shape.py`. Surfaced via P7-C07 handover "Surfaced Requirements".

### AssertionResult lives in `_types.py`, not `_tail_check.py` [consumed by /gvm-tech-spec on 2026-05-25 — §5.1 declarations-location amended; circular-import rationale captured]
**Written by:** P7-C07 — 2026-05-25

Cross-skill-contracts §5.1 says "Concrete declarations live in `gvm_hooks/_contracts.py` and `gvm_hooks/_tail_check.py`". P7-C07 placed `AssertionResult` in `gvm_hooks/_types.py` alongside `PredicateResult` and `CanonicalEvent` to avoid a circular-import risk (assertion modules import `AssertionResult` to construct it; placing it in `_tail_check.py` would force `_tail_check.py` to be importable by every assertion module, against the orchestrator-owns-assertions topology). P7-C09 should still own `TailCheckResult` (the lift) in `_tail_check.py` per spec.

Surfaced for `/gvm-tech-spec`: §5.1 row mention should read "Concrete declarations: `AssertionResult` in `gvm_hooks/_types.py`; `TailCheckResult`, `ContractRegistry`, `Contract` in `gvm_hooks/_tail_check.py` and `gvm_hooks/_contracts.py`."

---

## P2-C08

### `Stop:Tool` event grammar — currently accepted, should be rejected per ADR-RA-003 [consumed by P2-C08 on 2026-05-15 — Stop:<Tool> rejection added to manifest validator per ADR-RA-003 option 1]
**Written by:** P2-C02 — 2026-05-15

P2-C02's `_validate_event` accepts `Stop:Read` (because `Stop` is in `_HOOK_KINDS` and `Read` is in `_HOOK_TOOLS`). Per ADR-RA-003: "`<HookKind>` alone — fires for every event of that kind. Used when the rule cares about the kind, not the specific tool. Example: `Stop` (no tool argument)" — `Stop` should not carry a tool component.

Either:
- (preferred) P2-C02's validator adds the explicit rejection — surface to user as a 1-line `if kind == "Stop" and len(parts) == 2: raise ManifestError(...)` patch when P2-C08 is built.
- Or P2-C08's stage-1 host-adapter rejects `Stop:<Tool>` rules at evaluation time.

Surface to user when P2-C08 is being built; default recommendation: add to `_validate_event`.

---

## self-application

### Use gate-enforcement to enforce its own methodology rules
**Written by:** R10 code review session — 2026-05-15

Once the framework ships its first non-stub predicate set (Phase 4) plus
the dynamic predicate registry (P5-C03), the plugin source tree itself
becomes a candidate for gate-enforcement coverage. The convergence is
elegant: the GVM plugin lives at
`~/Documents/projects/grounded_vibe_methodology/grounded-vibe-methodology/skills/`
as a tree of skill folders, each with a `SKILL.md`. That is exactly the
shape gate-enforcement consumes — we register the plugin's `skills/` as
an `enabled_root` and author `SKILL.rules.toml` files inside each gvm
skill directory.

**The rule we'd most want to enforce mechanically: BC-1 fix-propagation
(parallel-site sweep).** This is the defect class that recurred 3
consecutive review rounds (R8 → R9 → R10) of dual review on
gate-enforcement itself. R10 promoted it to a methodology rule
(`gvm-build/SKILL.md` rule 26) but the rule is currently human-enforced.
A mechanical version would gate every commit / edit on the plugin tree.

**Sketch of the rule (target manifest):**
```toml
# ~/Documents/projects/grounded_vibe_methodology/grounded-vibe-methodology/skills/gvm-build/SKILL.rules.toml
schema_version = 1
description = "Self-application: gate-enforcement enforces gvm-build's own methodology rules"

[[rules]]
name = "parallel-site-sweep-on-fix"
event = "PostToolUse:Edit"
enforcement = "block"
on_error = "fail-closed"
failure_mode = "silent-skip"
gated_artefact_or_tool = "Edit"
description = "Per gvm-build SKILL.md rule 26: every fix must include a parallel-site sweep."

[rules.predicate]
type = "diff-pattern-with-sibling-search"  # custom predicate; doesn't exist yet

[rules.predicate.config]
fix_signature_patterns = ["fix:", "C-\\d+", "I-\\d+", "M-\\d+"]
sweep_targets = ["src/", "tests/", "specs/"]
exempt_marker = "parallel-site-not-applicable:"
```

**Blockers (in order of resolution):**

1. **No predicate set yet.** The framework currently has only
   `artefact-existence`. The `parallel-site-sweep-on-fix` rule needs a
   `diff-pattern-with-sibling-search` predicate (or compose multiple
   simpler predicates: a diff-shape matcher + a grep-for-identifier
   matcher). These land in Phase 4 (P4-Cxx).
2. **No dynamic predicate registry yet.** Custom predicates require
   P5-C03's registry-existence + per-predicate `validate_config`.
3. **Multi-rule semantics undefined.** The plugin tree has many skills;
   each skill's `SKILL.rules.toml` will likely declare multiple rules.
   Multi-rule fan-out is itself deferred to P5-C03 per the existing
   forward-note here at `## P5-C03`.

**The right time to consume this note: after P4 + P5-C03 land.** At
that point: (a) write the `SKILL.rules.toml` for `gvm-build/` first
(BC-1 enforcement is the highest-value rule), (b) measure whether the
mechanical gate catches the next R-round's fix-propagation leaks before
the dual review does, (c) extend to the other gvm skills incrementally.

**Why this matters beyond the technical convergence:** the GVM whitepaper
already names "the methodology eats its own dog food" as a
case-study-in-progress (memory `project_plugin_case_study.md`). The
self-application instance demonstrates the full feedback loop: the
methodology surfaces a defect class three rounds running → the
methodology rule formalises the discipline → the framework the
methodology built mechanically enforces the rule on the methodology's
own source. Three layers of dog-fooding in one mechanism. Worth a
section in the case study and the whitepaper when it lands.

**Related forward-notes (composition opportunity):**
- `## P5-C03 — Multi-rule fan-out semantics for stage 5` (this file).
- `## P5-C03 — `predicate.type` registry-based existence check` (this
  file).
- `## P7-C01 — Deep-vs-shallow freeze of `args` / `result` mappings`
  (this file) — only relevant if the diff-pattern predicate inspects
  payload context.

A single milestone "self-host" chunk could consume all of these
together once Phase 4-5 ships.

---

## cleanup

### Factor `_atomic_write` into a shared `gvm_hooks/_atomic.py` helper
**Written by:** P2-C07 — 2026-05-15

Both `src/gvm_hooks/registry.py::_atomic_write` (P2-C04) and
`src/gvm_hooks/__main__.py::_atomic_write_text` (P2-C07) implement
the same lock-write-fsync-rename-fsyncdir pattern (Kleppmann *DDIA*
Ch. 7). The duplication was surfaced by Hunt & Thomas DRY in
P2-C07's review; the implementations were aligned at that point but
not extracted (out-of-spec generalisation per shared rule 25 —
defer the helper extraction to a dedicated cleanup chunk rather
than expand P2-C07's surface area).

A future cleanup chunk should:
1. Create `src/gvm_hooks/_atomic.py` exposing
   `atomic_write_bytes(path: Path, body: bytes, *, mode: int = 0o600) -> None`.
2. Replace `registry._atomic_write` and `__main__._atomic_write_text`
   bodies with thin wrappers that serialise then call the shared
   primitive.
3. Update tests if needed (probably not — both helpers are
   internal).

Pure refactor with no behaviour change. The two existing
implementations are now functionally equivalent in their durability
guarantees, so the extraction is mechanical rather than risky.

---

## P5-C03

### Multi-rule fan-out semantics for stage 5
**Written by:** P2-C08 — 2026-05-15
**[consumed by P4-C06c on 2026-05-24 — runtime now evaluates ALL matches; ADR-RT-011 amended to "one record per rule evaluation" rather than "one aggregate per fire" (the forward-note's option 1). Precedence implemented: `block > error-fail-closed > warn > error-continue > pass`. Acceptance tests at `tests/integration/test_multi_rule_dispatch.py` cover pass+pass and pass+block (the canonical pairs); single-rule manifests are unchanged (1 record = same wire as before). See `build/handovers/P4-C06c.md`. Note: chunk landed via P4-C06b/c rather than P5-C03 because the immediate dogfood need was wiring `specs-md-must-have-html-companion` alongside the existing `log-expert-after-expert-reference-read`; both Stop rules now fire correctly on the gate-enforcement project's own manifest.]**

P2-C08's `runtime._select_matching_rules` returns every matching rule
but `dispatch()` only evaluates the FIRST match (`rule = matches[0]`).
ADR-RT-002 stage 5 says "foreach rule run predicate", but combined with
ADR-RT-011 "one record per fire" the spec is genuinely ambiguous about
multi-rule semantics: should every matching rule produce its own audit
record (conflicts with the one-per-fire rule), or should rules be
aggregated into one record with strictest-outcome-wins precedence?

User triage 2026-05-15: defer to P5-C03 alongside the predicate
registry work (P5-C03 already adds stage-4 hardening per the existing
forward note; multi-rule semantics fit naturally at the same seam).
For P2-C08, first-match-wins is documented in `runtime.py` and the
acceptance test only uses single-rule manifests so no consumer breaks.

P5-C03 should:
1. Add an ADR clarifying multi-rule semantics (recommended:
   strictest-wins precedence with `block` > `warn` > `error` > `pass`,
   one aggregate audit record per fire honouring ADR-RT-011).
2. Replace `rule = matches[0]` in `runtime.dispatch` with a loop
   that evaluates every match and aggregates per the precedence ADR.
3. Add tests for: two-rule pass+pass, two-rule pass+block (block wins),
   two-rule block+warn (block wins), two-rule warn+pass (warn wins),
   two-rule error+block (block wins per fail-closed default).

---

## P3-C03

### Retry-loop insertion seam in `audit/writer.append`
**Written by:** P3-C02 — 2026-05-15
**[consumed by P3-C03 on 2026-05-15 — retry-loop shipped per the recommended `_acquire_with_retry` shape; 5× retry with 20ms backoff per ADR-RT-007; tests `test_append_retries_on_timeout` and `test_append_raises_audit_lock_error_after_5_retries` landed in `test_audit_writer.py`. P3-C02's `test_append_converts_timeout_to_audit_lock_error` updated to assert conversion after 5 retries. See `build/handovers/P3-C03.md`.]**

P3-C02 converts a single `TimeoutError` from `_platform.acquire_exclusive_lock` into `AuditLockError` at `src/gvm_hooks/audit/writer.py::_open_and_lock_with_toctou`. P3-C03 adds the 5× retry with 20ms backoff per ADR-RT-007.

**Recommended insertion shape:** factor `_acquire_with_retry(fd)` as a private helper that wraps the bare `_platform.acquire_exclusive_lock(fd)` call inside the TOCTOU loop. The helper catches `TimeoutError`, sleeps 20ms, retries up to 5×, and on the final failure raises `AuditLockError` with `audit_path` in the message. The TOCTOU loop calls the helper; everything else (TOCTOU re-stat, verify_tail, write, fsync, release) stays put.

Tests to add in `tests/unit/test_audit_writer.py`:
- `test_append_retries_on_timeout` — patch `_platform.acquire_exclusive_lock` to raise TimeoutError twice then succeed; assert audit record written and acquire called 3×.
- `test_append_raises_audit_lock_error_after_5_retries` — patch to raise TimeoutError 5×; assert `AuditLockError` raised with audit_path; assert no fd leak.

The existing test `test_append_converts_timeout_to_audit_lock_error` from P3-C02 will need to be updated (currently asserts immediate conversion; after P3-C03 it should assert conversion after 5 retries).

---

## P3-C04

### `AUDIT_ROTATE_THRESHOLD_BYTES` single-source migration
**Written by:** P3-C01 — 2026-05-15
**[consumed by P3-C04 on 2026-05-15 — `AUDIT_ROTATE_THRESHOLD_BYTES` declared canonically in `src/gvm_hooks/audit/rotate.py`; `_platform.py`'s local `_AUDIT_ROTATE_THRESHOLD_BYTES_LOCAL` removed in favour of the imported constant; `_WIN_LOCK_RANGE_LENGTH_BYTES = AUDIT_ROTATE_THRESHOLD_BYTES * 2` re-derived from the import; `test_win_lock_range_is_double_rotation_threshold` asserts against the imported constant; parallel-site sweep confirmed no other `100 * 1024 * 1024` declaration for this purpose. See `build/handovers/P3-C04.md` (commit `169be6c`).]**

P3-C01's `src/gvm_hooks/_platform.py` declares `_AUDIT_ROTATE_THRESHOLD_BYTES_LOCAL = 100 * 1024 * 1024` locally because P3-C04 (`audit/rotate.py` — the canonical home for the constant per observability ADR-OB-005) is not yet built.

When P3-C04 lands:

1. Add `AUDIT_ROTATE_THRESHOLD_BYTES = 100 * 1024 * 1024` to `src/gvm_hooks/audit/rotate.py` as the canonical declaration.
2. In `src/gvm_hooks/_platform.py`: delete `_AUDIT_ROTATE_THRESHOLD_BYTES_LOCAL`, add `from gvm_hooks.audit.rotate import AUDIT_ROTATE_THRESHOLD_BYTES`, and re-derive `_WIN_LOCK_RANGE_LENGTH_BYTES = AUDIT_ROTATE_THRESHOLD_BYTES * 2` from the imported constant.
3. Update `tests/unit/test_platform.py::test_win_lock_range_is_double_rotation_threshold` to assert against the imported constant instead of the literal.
4. Verify no other module declares `100 * 1024 * 1024` for this purpose (rule 26 parallel-site sweep — grep `100 \* 1024 \* 1024` across `src/` and `specs/`).

This is a Hunt & Thomas DRY closure; the single-source invariant is asserted in the test (`_WIN_LOCK_RANGE_LENGTH_BYTES == 2 * 100 * 1024 * 1024`) — failure mode is silent drift if rotation threshold changes in one place but not the other.

---

## P9-C01 — roster-validation contract cleanup

**[consumed by P9-C01 on 2026-05-22]**

### Two coupled items consumed by P9-C01
**Written by:** P4-C07 build session — 2026-05-22; **augmented by** R16 /gvm-code-review Panel D — 2026-05-22; **allocated P9-C01** on 2026-05-22 (added to `specs/implementation-guide.md` § Phase 9 — Maintenance / contract migration, on the active queue); **consumed by P9-C01** on 2026-05-22 — field rename `roster_scripts_dir → resolver_scripts_dir` applied to `roster_validation.py`, both test files, the gvm-plugin `SKILL.rules.toml` manifest, and the integration test; `Violation`/`ViolationKind` migration applied to predicate `_result_from_violations` + `_violation_data` and to the unit tests' block-kind-mapping cases (collision-only test deleted since collisions no longer appear in `validate_file`'s return).

**Naming note.** Earlier drafts of this section referenced "P35-C02" — that label belongs to the **gvm plugin** project (`grounded-vibe-methodology/skills/...`), not to gate-enforcement. P9-C01 is the gate-enforcement chunk that owns this clean-up.

### Item 1 — Field-name normalisation: `resolver_scripts_dir` / `roster_scripts_dir`

`citation_extraction.py` (shipped by gate-enforcement P4-C07) uses `resolver_scripts_dir`; `roster_validation.py` (shipped earlier in gate-enforcement) uses `roster_scripts_dir`. Both name the same conceptual field — the directory containing the cross-tree-imported gvm-design-system scripts (ADR-402 pattern). Both are internally consistent within their respective predicates and specs, but the asymmetry will surprise any skill author who consults one predicate's config when authoring a manifest for the other (Brooks: one concept, one name).

Three options:
1. **[ADOPTED by P9-C01 on 2026-05-22]** Adopt `resolver_scripts_dir` everywhere (citation-extraction's name; matches the broader "resolver" framing now that the citation-resolver lives in the same scripts directory).
2. ~~Adopt `roster_scripts_dir` everywhere~~ **[rejected — option 1 adopted by P9-C01]** (roster-validation's name; matches the original ADR-402 naming).
3. ~~Adopt a neutral `scripts_dir`~~ **[rejected — option 1 adopted by P9-C01]** (drops both prefixes; relies on the predicate-type context for disambiguation).

**Recommendation:** option 1 (`resolver_scripts_dir`). The scripts directory contains both the parser and the resolver; "resolver" is the broader umbrella term. The clean-up chunk must update `roster_validation.py`, its tests, the spec section that documents the field, and the corresponding requirement / test-case rows.

### Item 2 — roster-validation contract drift after v2.6.0 roster schema migration

The v2.6.0 roster schema migration (completed before this gate-enforcement
build session) retired the roster-owned `RosterViolation` three-kind type
in favour of the scaffolding-owned `Violation` (closed-enum kind:
`UNPARSEABLE` / `SCHEMA_VIOLATION`) plus a separate non-blocking
`CollisionAdvisory` type. Two artefacts in the gate-enforcement project
still encode the pre-migration contract and break:

1. **`tests/unit/test_roster_validation.py` + `tests/unit/test_roster_validation_manifest.py`** — import `RosterViolation` from `_roster_schema` (no longer exists) and construct it with `kind="collision_flag"` / `"schema_violation"` / `"unparseable"` (string literals; the new `ViolationKind` is an enum). Test collection fails with `ImportError: cannot import name 'RosterViolation' from '_roster_schema'` and the entire `tests/unit/test_roster_validation*` suite cannot run. Workaround in the interim: `pytest --ignore=tests/unit/test_roster_validation.py --ignore=tests/unit/test_roster_validation_manifest.py`.

2. **`src/gvm_hooks/predicates/roster_validation.py:230, 231, 244`** — `_result_from_violations` reads `v.blocks` on each violation to partition blocking vs non-blocking. `Violation` (the new scaffolding type) has NO `.blocks` attribute. The predicate will raise `AttributeError` at runtime the first time `validate_file` returns any violation — currently masked because the tests cannot collect and exercise this path. ADR-405's behaviour ("collision_flag passes, schema_violation / unparseable blocks") is still the correct intent, but the implementation must derive it from `kind in (ViolationKind.UNPARSEABLE, ViolationKind.SCHEMA_VIOLATION)` and treat collisions via the separate `CollisionAdvisory` channel returned by `detect_collisions`.

**What the clean-up chunk needs to do.**

- Update `roster_validation.py` to consume `tuple[Violation, ...]` from `validate_file` (currently the return type) instead of the legacy `tuple[RosterViolation, ...]`. Replace `v.blocks` with `v.kind in (ViolationKind.UNPARSEABLE, ViolationKind.SCHEMA_VIOLATION)` (or import a helper if one is added scaffolding-side). Since both new kinds block, the partition simplifies to "all returned violations block" — collisions are no longer in the validator's return value.
- Decide how the predicate surfaces collisions: either (a) call `_citation_resolver.detect_collisions(entries)` directly when collisions matter for the gate, or (b) accept that collisions are activation-time gated and the per-file validator does not need to re-surface them. Most natural answer: (b), aligned with the v2.6.0 atomic-activation gate that already ran CIT-6 detection.
- Update `_violation_data` to emit the new shape (`kind` is now an enum, not a string — serialise as `.value`).
- Rewrite `tests/unit/test_roster_validation.py` + `test_roster_validation_manifest.py` against the new types: import `Violation` and `ViolationKind` from `_format_scaffold` (not `_roster_schema`); construct with `kind=ViolationKind.SCHEMA_VIOLATION` etc.; drop the `collision_flag` test case (now lives in a separate `CollisionAdvisory` test if collisions are surfaced).
- Add an integration test asserting the new contract end-to-end on a real `validate_file` invocation, so a future scaffolding-side rename does not regress silently.

**Scope of the chunk.**

This is a parallel-site cleanup — single defect class (roster-owned types retired) appearing in 4 files (one predicate, two tests, and any spec text that still names `RosterViolation`). Grep `specs/` + `src/` + `tests/` for `RosterViolation` before declaring complete. Estimated effort: 30–60 minutes including the rewrite of ~150 test lines.

**Why this is a separate chunk, not a P4-C07 bonus.**

The roster-validation contract was owned by the gate-enforcement chunk that originally shipped `roster_validation.py` (predates the chunk-naming convention used here); P4-C07 only consumes the resolver/parser, not the validator. Folding the cleanup into P4-C07's handover would mix two concerns (citation-extraction wiring + roster-validation contract migration) and conflate the test-suite restoration with the activation-tracking deliverable. Distinct chunk keeps audit trail clean and lets the reviewer focus on the cross-tree contract drift in isolation.

---

## P9-C02

### `test_dispatch_e2e.py` migration to eager-rejection contract (ADR-RT-010 stage-4)
**Written by:** R17 /gvm-code-review session — 2026-05-22; **surfaced as upstream issue by** P9-C01 handover — 2026-05-22.

**Pre-existing defect inherited via P4-C07b.** Three integration tests in `tests/integration/test_dispatch_e2e.py` (`test_on_error_continue_records_error_but_exits_0`, `test_matrix_warn_continue_raise`, `test_matrix_block_continue_raise`) provoke `on_error="continue"` swallow paths by authoring a manifest with `type = "definitely-not-a-real-predicate-type"` and asserting that dispatch exits 0 with the rule's `on_error` policy swallowing the error.

That assertion was correct against the v1 manifest contract (unknown predicate type → deferred to runtime → swallow). P4-C07b's stage-4 hardening (`specs/forward-notes.md` § "Slice B — Dispatch-core hardening", marker `[consumed by P4-C07b on 2026-05-22]`) made `_validate_predicate` reject unknown predicate types **eagerly at manifest-load time** per ADR-RT-010. The 3 tests now fail at load with `ManifestError: ... unknown predicate type 'definitely-not-a-real-predicate-type'; registered types: ['artefact-existence', 'citation-extraction', 'roster-validation', 'tool-sequence']` — never reaching dispatch.

**Migration scope.** The `on_error="continue"` swallow path is a real contract (GE-5 — fail-closed default with per-rule opt-out). The tests should continue to verify it. But the *provocation* must change to a failure shape that survives manifest load and reaches dispatch. Two complementary changes:

1. **Replace the unknown-type provocation with a registered-predicate-runtime-failure provocation.** Author a manifest using a registered predicate (e.g., `artefact-existence`) whose `evaluate` raises at runtime. The runtime failure (not the load failure) is what `on_error="continue"` is contractually responsible for. Options:
   - Register a sentinel `_BoomPredicate` in the test module via `REGISTRY[...]` monkeypatch; its `evaluate` raises `RuntimeError("simulated dispatch-time failure")`. (Mirrors P9-C01's `test_evaluate_propagates_unexpected_validate_file_exception` pattern.)
   - Or use `artefact-existence` against a path that triggers an `OSError` (e.g., permission-denied), if the test environment can manufacture one reliably across platforms.
   - The first option is more portable.

2. **Add a positive test that the eager-rejection contract is enforced at dispatch level too.** Currently only `tests/unit/test_manifest.py::test_load_manifest_rejects_unregistered_predicate_type` covers the eager-rejection contract at unit scope. An integration-level assertion (manifest load via `python -m gvm_hooks dispatch` subprocess → confirm non-zero exit + `ManifestError` on stderr + audit record NOT written) locks the contract end-to-end and prevents a future regression that defers unknown-type rejection back to runtime.

**Out of scope for P9-C02.** Other manifest-stage-N hardening tasks (e.g., predicate-config schema enforcement beyond stage-4) are already specced via `ADR-RT-010` and tested at unit scope. P9-C02's scope is bounded to the 3 specific failing tests + the positive contract test.

**Why a separate chunk.** P4-C07b shipped the eager-rejection contract but did not migrate the consumers — `test_dispatch_e2e.py` was authored before P4-C07b's hardening and the breakage was not surfaced until R17 dual review caught the 3-test regression cluster. Folding the fix into P4-C07b retroactively would mix the producer-side contract change (already shipped) with the consumer-side test migration (pending) and obscure the audit trail. The chunk is small (3 tests rewritten + 1 added) but distinct.

**Recommended review experts:** Keeling (interface-contract migration evidence), Beck (test alignment with the new contract), Fagan (post-fix verification that the eager-rejection path still has a test covering it after the rewrite).

---

## P9-C03

### `_atomic_write` shared-helper extraction
**[consumed by P9-C03 on 2026-05-23]**
**Written by:** /gvm-tech-spec session — 2026-05-22; **promotes the existing `## cleanup` forward-note** (written 2026-05-15 by P2-C07 review) into a named active chunk per user directive ("convert queued to Active or confirm Deferred").

The canonical scope lives in `specs/forward-notes.md` § "cleanup" — see that section for the full 3-step recipe (create `src/gvm_hooks/_atomic.py`; replace both call sites; mechanical refactor with no behaviour change). This section is the chunk's named placeholder; the design content is the existing cleanup note, unchanged.

**Acceptance criteria:**
1. New file `src/gvm_hooks/_atomic.py` exposing `atomic_write_bytes(path: Path, body: bytes, *, mode: int = 0o600) -> None`.
2. `registry._atomic_write` and `__main__._atomic_write_text` become thin wrappers (serialise → call shared primitive).
3. All existing tests for both call sites still pass (Hunt & Thomas DRY: behaviour invariant).
4. Optional: a new unit test for the shared primitive's durability guarantees (lock + fsync + rename + fsyncdir), if it adds coverage the call-site tests don't already provide.

**TDD-1 status.** Pure refactor with no user-facing surface change → ADR-MH-04 exemption (`TDD-1 exempted: pure refactor — covered by P2-C04 and P2-C07's acceptance tests against the existing helpers`).

**Hard Gate 8 status.** Internal-helper extraction with no smoke surface → ADR-MH-04 exemption (`Hard Gate 8 exempted: pure refactor — internal helper extraction with no user-facing surface change`).

---

## P4-C07

### RESOLVED 2026-05-22 — `citation-extraction` predicate unblocked
**Written by:** /gvm-build session — 2026-05-16
**Resolved by:** roster migration session — 2026-05-22

**Resolution.** GVM expert roster migrated to canonical schema v2.6.0
(33 files across architecture/ domain/ industry/ stack/). Each expert now
declared in a fenced ```roster-entry``` block with `canonical-name`,
`preferred-citation`, and `citation-aliases: [...]` fields. Canonical
parser (`_roster_parser.parse`) and citation resolver
(`_citation_resolver.build_index` / `resolve` / `detect_collisions` /
`scan_prose_corpus`, 92 tests passing) shipped in `gvm-design-system/scripts/`.
Atomic activation completed; CIT-6 collision detection wired into the
validator at activation time. Resume steps 1 (P4-C07 prompt Open Question 1
updated) complete on 2026-05-22.

**Historical context below — preserved for audit trail.**
**[consumed by P4-C07 on 2026-05-22]**



The P4-C07 build prompt (`build/prompts/P4-C07.md`) is written and complete,
but **execution is paused**. P4-C07 cannot proceed until the expert roster
has a standardised, machine-readable format the `citation-extraction`
predicate can read as a contract.

**Why blocked.** §4.7 names `allowed_expert_roster_path` as a *directory*
(`~/.claude/skills/gvm-design-system/references`) but never defines how
expert names are extracted from it. The prompt's Open Question 1 flagged
this. Investigation during the build session found the gap is structural,
not cosmetic: roster files carry *canonical* expert names in `## Name —
topic` headings (`## Andrew Hunt & David Thomas — …`) while citations in
GVM docs use *short* forms (`**Hunt & Thomas**`). Heading text ≠ citation
form, so no heading-parse heuristic can map citations to roster experts.
A structured per-file roster declaration carrying accepted citation
aliases is required.

**Scope.** The roster files are **GVM-plugin artefacts**
(`grounded-vibe-methodology/skills/gvm-design-system/references/`), NOT
gate-enforcement project files. The standardisation is therefore NOT a
gate-enforcement build chunk — it is a separate GVM-plugin work item,
being taken through `/gvm-requirements` in the plugin directory. It must
preserve the three-tier expert model (Tier 1 architecture / Tier 2a
domain / Tier 3 stack — multiple files by design; a single flat roster
is rejected).

**To resume P4-C07.** Once the roster has a standardised format:
1. Update `build/prompts/P4-C07.md` Open Question 1 → resolved, naming
   the new roster format + extraction rule.
2. Re-run `/gvm-build`; it detects the P4-C07 prompt (no handover) and
   resumes at EXECUTE CHUNK.
3. P4-C07b (the `manifest._validate_predicate` stage-4 hardening — see
   the `## Slice B — Dispatch-core hardening` note above) follows P4-C07.

---

## verify-tail oversize-record handling (P3-C06 followup — surfaced by dogfood 2026-05-22)

**Written by:** dogfood session — 2026-05-22; **inciting event:** first dispatch invocation against the production audit log after switching on `enabled_roots = [...gate-enforcement]`.

**Defect.** `src/gvm_hooks/audit/writer.py::verify_tail` reads the last `_VERIFY_TAIL_WINDOW_BYTES = 65536` (64 KB) of the audit log and splits on `b"\n"` to find the last record. The implicit assumption — *the last record fits inside the verify window* — is violated when any single record exceeds 64 KB. In production this happens routinely: P3-C07's `fire` hook writes the full `tool_input` as the audit record's `args` payload, and `PostToolUse:Write` events that wrote a large file (HTML report, generated artefact) produce single records up to ~74 KB. When such a record is the last write, verify_tail's 64 KB window starts MID-LINE; `buf.split(b"\n")` returns an opening fragment plus the trailing portion of the giant record; the "last line" segment is a JSON fragment (e.g., `\n          }\n        }\n      }\n\n      window.addEventListener(\"scroll\", onScroll, { passive: true });\n      onScroll();\n    })();\n  </script>\n</body>\n</html>\n"}},...rest...}`); `json.loads(fragment)` raises `JSONDecodeError`; verify_tail raises `AuditCorruptError(failing_check="json-decode")`; dispatch fails closed.

The defect is silent under observability-only operation (`fire` doesn't call verify_tail) and surfaces ONLY when `dispatch` is enabled on an `enabled_root` whose audit log has accumulated any single oversize record. The production audit at `~/.claude/gvm/hook-audit.jsonl` had been in this state for an unknown period — the corrupt log was rotated to `~/.claude/gvm/hook-audit.corrupt-2026-05-22.jsonl` for evidence.

**Three viable fix shapes.**

1. **Read backwards from EOF for the actual last newline.** Open the file, seek to EOF, read backwards in chunks until a `b"\n"` boundary preceding non-newline bytes is found, take everything after that newline as the last line. Window-size-independent. Implementation cost: ~30 lines + tests. Preferred per Kleppmann *DDIA* Ch. 7 (durability checks must be data-shape-independent).
2. **Cap record size at write time.** Reject `audit.writer.append` calls where `len(json_serialised) > _MAX_RECORD_BYTES` (e.g., 32 KB). Truncate the offending field (`args.content`, `result.stdout`, etc.) with a sentinel marker `"<truncated at N bytes>"`. Cheaper but loses information.
3. **Both — defence in depth.** Apply (2) at write time to keep records small, AND apply (1) at read time as the durability backstop for any legacy oversize records already on disk.

**Recommendation.** Option 3. The write-time cap (2) is cheap and prevents the defect class going forward; the read-time fix (1) is the structural correctness fix that handles legacy data and any future cases where a record genuinely needs to be large (e.g., audit records carrying a multi-KB error context).

**Audit-trail.** When this is fixed, the rotated `hook-audit.corrupt-2026-05-22.jsonl` is the regression-test fixture — the fix's acceptance test should successfully verify_tail against it.

---

## fire payload-size cap (P3-C07 followup — surfaced by dogfood 2026-05-22)

**Written by:** dogfood session — 2026-05-22.

**Issue.** P3-C07's `fire` hook (`src/gvm_hooks/cli/fire.py`) writes the entire `tool_input` and `tool_response` payloads into the audit record's `args` and `result` fields verbatim. For `PostToolUse:Write` events on large files, the `args.content` field carries the full file body — tens or hundreds of KB per record. Cumulative consequences:

1. **Audit log size grows linearly with file edits**, not linearly with tool calls. A 100-line edit produces a small record; a 100 KB HTML write produces a 100 KB record. After a few days of work the audit log was 9.3 MB across only 7,672 records.
2. **Verify-tail defect (above) is triggered routinely** because the maximum record size is unbounded.
3. **Privacy footprint.** Every file Claude writes is mirrored into the audit log, including any sensitive content the file carries. The audit log is the framework's compliance surface; uncapped payload mirroring expands that surface unnecessarily.

**Fix shape.** Cap the audit record's payload fields at write time:

- `args.content` → if present and > `_FIRE_ARG_PAYLOAD_CAP_BYTES` (suggest 4096 — 4 KB), replace with `{"_truncated": true, "_size_bytes": N, "_sha256": "<hash>"}` (preserve a tamper-evident reference, discard the bulk).
- Same for `result.stdout` / `result.stderr` / any other field a tool might fill with a large blob.
- Cap behaviour configured per-field in a `_PAYLOAD_FIELD_CAPS` constants table so future tools can be added without touching the cap logic.

**Composes with verify-tail fix.** With both fixes in place, the audit log becomes structurally bounded per-record (4 KB hard ceiling on truncatable fields → records stay under ~8 KB typical) AND verify-tail remains robust against any legacy or genuinely-oversize record. This closes the defect class: the audit log invariant becomes *every record fits in a single read*.

[consumed by P9-C05 on 2026-05-22]

---

## predicate_context 4 KB collapse-rule enforcement (surfaced by P9-C05 R1 M-2)

**Written by:** P9-C05 review pass-1 — 2026-05-22.

**Issue.** `specs/observability.md:62` claims `predicate_context` is "Bounded to 4 KB total (same cap as `context`, DR6-C16)" and describes a collapse rule that drops lowest-priority entries first (passed=True dropped before passed=False). Neither this rule nor the 4 KB bound is enforced by `build_full_audit_record` — line 187's `predicate_context = {rule_name: _to_plain(result.context)}` passes through unconditionally.

**Out of P9-C05 scope.** P9-C05's contract was `context.args` per-field caps; `predicate_context` was explicitly out-of-scope per the chunk's spec excerpt and the reviewer flagged it as a pre-existing spec/code divergence.

**Fix shape (forward).** Either:
- (a) Enforce: thread `_apply_payload_caps` into `predicate_context` builder + add the collapse rule (drop passed=True rule entries first when over-cap). Generalise `_PAYLOAD_FIELD_CAPS` to also cover predicate-context field names if they have known oversize shapes.
- (b) Relax the spec: change observability.md:62 wording from "Bounded to 4 KB total" to "Will be bounded — see DR6-C16". Pick this option ONLY if predicate.evaluate's output is structurally bounded already (worth checking — most predicates carry small counts/booleans).

**Recommended path.** Option (b) is the right starting move — audit `predicate.evaluate` output shapes across all registered predicates first, then decide whether enforcement is needed. If outputs are bounded by construction, the spec relax is the structural fix; if any predicate can produce unbounded output, option (a) becomes mandatory.

**Sequencing.** Not blocking. Picks up after the current P9 round completes (P9-C02 dispatch_e2e migration + P9-C03 atomic-write extraction).

**Audit outcome (2026-05-22).** Audit run across the four registered predicates. Findings: `tool-sequence` and `roster-validation` bounded by construction; `artefact-existence` (`matches` list) and `citation-extraction` (`source_paths` list) carry unbounded list shapes. Conclusion: option (b)'s diagnosis reversed the recommendation to option (a) — but as cap-and-collapse rather than per-field-only, since the spec at observability.md:62 already promised a collapse rule that per-field capping does not deliver. Allocated as **P9-C06** in `specs/implementation-guide.md`; algorithm specified in runtime-substrate §4.4; decision captured in ADR-RT-014.

[consumed by P9-C06 on 2026-05-22]

---

## reference-integrity predicate

### A "reference-resolves-against-registry" predicate — generalises `citation-extraction`
**Written by:** /gvm-test-cases + methodology session — 2026-05-16

A future gate-enforcement chunk should add a predicate that extracts a
**cross-reference pattern** from prose and verifies each reference
**resolves against a registry**. Flag (or block) any reference that does
not resolve.

**Why this is one predicate, not two.** It is structurally identical to
P4-C07's `citation-extraction`: extract a citation pattern → resolve
against a registry → flag unresolved. Only the registry differs.
`citation-extraction` resolves `**Hunt & Thomas**` against the expert
roster. The new instance resolves `per shared rule 29` against the
`## N.` headings of `shared-rules.md`. They are plausibly **one
generalised predicate** parameterised by (citation regex, registry
source) — worth weighing during P4-C07 design: building the general
form once may be cheaper than two near-identical predicates.

**Motivating defect.** Shared rule 29 ("single-source cross-artefact
contracts") was cited by 6 SKILLs and 4 reference files (`per shared
rule 29`) but was never written into `shared-rules.md` — a dangling
reference that survived undetected for an extended period. It surfaced
only by accident during the 2026-05-16 roster-format requirements
session. No mechanical check existed for the reference-resolution
invariant. (Rule 29 has since been authored; rule 30 added alongside.)

**Design — hook AND batch, like the roster validator (VAL-7 of the
roster-format requirements).** A hook firing on `Write`/`Edit` catches a
practitioner *introducing* a dangling reference during a Claude session.
It does **not** catch a *standing* omission — rule 29 was referenced for
a long time with nothing editing the citing files. So the predicate
logic must also be invokable as a **batch / whole-corpus check** that
re-verifies every reference each run (CI, or an on-demand sweep). Build
the resolution logic once as a library; expose it both as a hook
predicate and as a batch entry point.

**Scope of registries to cover (extensible):**
- `per shared rule N` → `shared-rules.md` `## N.` headings.
- Expert citations → roster (this is P4-C07 itself).
- Plausible future: ADR IDs, `HG7-*` / `WM-*` / `MVP1-*` / `EBT-LINT-*`
  contract-clause IDs (per shared rule 29's single-source contracts).

**Sequencing.** This is a new chunk, after the current gate-enforcement
work — not a queue-jump. It composes with P4-C07 (shared/generalised
predicate) and with the `## self-application` note above (registering
the plugin `skills/` tree as an `enabled_root` is what lets this
predicate police the methodology's own cross-references). A single
"self-host" milestone could consume P4-C07, this note, and
`## self-application` together.

---

# 2026-05-23 expert sweep — best-practice convergence backlog

> **Provenance.** All entries below were surfaced during a single
> expert-sweep session on 2026-05-23, applying Brooks / McConnell /
> Beck / Fagan / Fairbanks / Hunt & Thomas / Nygard / Bach & Bolton /
> Brown / Fowler / Martin against the gate-enforcement project as a
> whole — not against any one chunk. Entries are organised
> thematically rather than per-chunk because most do not yet bind to a
> specific future chunk; the design step needed for each is recorded
> as the "next step" line.
>
> **Cross-reference to the originating session:** the sweep was
> triggered after pass-2 review of P4-C01c found that ADR-CC-006
> contract symmetry held against 7 axes but only after explicit
> reviewer enumeration. The user asked: "do a quick sweep on what we
> have built and are building with the experts in this space and see
> if we have gotten anything wrong or missed anything." The findings
> below are the answer.

---

## ADR-CC-006 mechanical symmetry linter

**[promoted to chunks P4-C01d/e/f + rule-authoring ADR-RA-012 by /gvm-tech-spec on 2026-05-23. The declarative-PredicateSchema route from this note's "alternatively" paragraph was selected — runtime-substrate ADR-RT-015 enforces ADR-CC-006 symmetry by construction; ADR-RA-012's `gvm-hooks predicates lint` is the CI-time invariant cross-check on the schema layer. Awaiting build to mark fully consumed.]**

**Written by:** sweep — 2026-05-23.

**Theme.** Predicate ecosystem hygiene / mechanical-refactor pattern.

**Issue.** ADR-CC-006 (`validate_config` + `evaluate` re-guard
symmetry) is currently enforced only by author discipline + reviewer
catches. P4-C01c pass-2 review found 7 axes that needed re-guarding
in `evaluate`; pass-1 had only enumerated 1 of the 7. Each predicate
author has to remember every axis their own `validate_config`
checks, and re-guard them all in `evaluate`. This is the silent-skip
failure mode the framework exists to prevent (Fagan), applied to
the framework itself (recursive irony — see separate entry below).

**Recommended next step.** Build a mechanical linter that, for each
predicate module, parses `validate_config`'s rejection axes
(via AST or via a declarative schema each predicate exposes) and
asserts each axis has a matching re-guard in `evaluate`. The linter
is a CI check + a `gvm-hooks predicates lint` subcommand. Aligns
with `project_mechanical_refactor_pattern` (LLM judges, mechanical
code enforces).

**Sequencing.** High leverage — closes the entire defect class. Best
done before further predicates land. Alternatively: ship a
`predicates/_shared.py::PredicateSchema` declarative validator and
have every predicate derive both `validate_config` and the
`evaluate` re-guard from one schema definition. The declarative
route eliminates the entire failure mode by construction rather
than detecting it after the fact (Fowler — refactor to remove the
need for the check). Recommend the declarative route.

**Logged by:** Brooks (conceptual integrity — one shared concept
shouldn't be re-implemented per module), Fagan (exit criteria
mechanical), `feedback_no_silent_allows`.

---

## `predicates/_shared.py` DRY extraction (rule of three exceeded)

**[promoted to chunks P4-C01d (introduces `_shared.py` + first consumer `session_presence`) + P4-C01e (migrates remaining five predicates) by /gvm-tech-spec on 2026-05-23. Promoted in conjunction with the symmetry-linter note — extracted as part of the declarative `PredicateSchema` mechanism (runtime-substrate ADR-RT-015), not as standalone imperative helpers. Awaiting build to mark fully consumed.]** **[consumed by P4-C01d on 2026-05-23 — `predicates/_shared.py` shipped with `PredicateSchema` dataclass, `Axis` NamedTuple, the 5 named validators (validate_tool, validate_match_block, compile_match, resolve_source_paths, args_match_path), and canonical `_RECOGNISED_TOOLS`. Proving-ground consumer was `tool_sequence` (not `session_presence`); the original spec text's "session_presence" naming was corrected during /gvm-design-review R20 via Fairbanks risk-driven proving-ground choice. Remaining 5 predicates migrate in P4-C01e.]**

**Written by:** sweep — 2026-05-23.

**Theme.** Predicate ecosystem hygiene.

**Issue.** Five predicates (`tool_sequence`, `citation_extraction`,
`content_shape`, `paired_file`, `session_presence`) each carry
their own copies of:

- `_validate_tool` (frozenset membership check)
- `_validate_match_block` (Mapping + regex compilability)
- `_compile_match` (regex compile with degrade semantics)
- `_resolve_source_paths` (path / path_glob / path_in_payload form)
- `_args_match_path` (search context.args for path-shaped key)

Logged in P4-C04 handover (§ "DRY pressure mounting") and P4-C01c
handover. Hunt & Thomas rule of three is met **and exceeded**.

**Recommended next step.** Extract a `predicates/_shared.py` module
with the shared helpers. Each predicate then imports from
`_shared` rather than carrying its own copy. Pair this with the
declarative `PredicateSchema` from the symmetry-linter entry above
— extracting helpers without also fixing the underlying symmetry
gap would lock in the current handwritten pattern.

**Sequencing.** Should land **before** the next new predicate
module to avoid further duplication. A chunk-sized piece — name
it provisionally `P9-DRY` (P9-class per the existing handover
forward-notes; promote to a numbered slot when the implementation
guide is next refreshed).

**Logged by:** Hunt & Thomas, Fowler (Replace Algorithm),
McConnell (single responsibility).

---

## `tool_sequence` parallel-site fix-propagation

**[promoted to chunk P4-C01e by /gvm-tech-spec on 2026-05-23. Rolled into the `_shared.py` extraction per this note's "Sequencing" recommendation — the `tool_sequence` migration onto `PredicateSchema` (runtime-substrate ADR-RT-015) IS the parallel-site fix; the 7 axes get re-guarded by schema construction. Awaiting build to mark fully consumed.]** **[consumed by P4-C01d on 2026-05-23 — proving-ground choice was retargeted from P4-C01e to P4-C01d during /gvm-design-review R20 (Fairbanks risk-driven: isolate the riskiest migration as the proving ground, not the five-predicate fan-out). `tool_sequence` now derives its 8 ConfigError raise sites from `SCHEMA.axes` via `_shared.validate_config` (manifest-load path) and `_shared.reguard` (evaluate defensive backstop) — ADR-CC-006 symmetry holds by construction. Pass-1 review I-3 surfaced + fixed an additional symmetry gap on the imperative type-coercion layer (`within_next_n_calls` bool/non-int/<1 now re-guarded at evaluate top, not validate_config only).]**

**Written by:** sweep — 2026-05-23.

**Theme.** Predicate ecosystem hygiene.

**Issue.** Per `feedback_parallel_site_grep_when_fixing`: after fixing
a Critical/Important defect, grep the codebase for the same
defect-class pattern at sibling sites. P4-C01c pass-1 reviewer
explicitly flagged that `tool_sequence` has the same defects
session_presence was fixed against:

- Implicit `pass_kind` default on active-pass return
  (sister at `tool_sequence.py:172`)
- Silent-degrade on `re.error` in `_compile_match`
  (sister at `tool_sequence.py:294-313`)
- Missing re-guards on unrecognised-tool / unknown-key / match-block
  shape axes in `evaluate`

`session_presence` was fixed across all of these; `tool_sequence`
was left as-is to keep P4-C01c scope tight. Per
`feedback_parallel_site_grep_when_fixing` this should not survive
indefinitely.

**Recommended next step.** A small mechanical chunk —
`P4-C01-symmetry-backport` or similar — that ports the
session_presence pass-2 fixes onto `tool_sequence`. Pairs naturally
with `_shared.py` extraction: extract the shared helpers AS the
fix.

**Sequencing.** Either standalone or rolled into the `_shared.py`
extraction. The latter is cleaner.

**Logged by:** `feedback_parallel_site_grep_when_fixing`, Fagan
(silent skips at sibling sites are silent skips).

---

## Vacuous-pass operability surface

**Written by:** sweep — 2026-05-23.

**Theme.** Operability / Nygard diagnosability.

**Issue.** The `pass_kind = active / vacuous` partition is well-
modelled per-predicate (PredicateResult, audit record, end-of-run
summary). But at the **rule-deployment level**, there is no
surface that says: "rule X has produced N consecutive vacuous
passes over M sessions — is its trigger condition achievable in
practice?" This session found 22 vacuous passes across a single
session for `log-expert-after-shared-rules` masking a real
methodology defect (shared-rules.md never being Read by skills).
The framework correctly recorded the vacuous-ness; nothing
surfaced the pattern.

**Recommended next step.** Extend `gvm-hooks status` (or add a new
`gvm-hooks rules health` subcommand) to compute per-rule:

- Total firings, active-pass count, vacuous-pass count, block count.
- Ratio `vacuous / total` and `active / total`.
- A health classifier: a rule that is 100% vacuous over ≥N firings
  has a structurally-unsatisfiable trigger and warrants a stderr
  warning at the next dispatch (or a CI signal).

This is a session-aggregating read; no predicate changes needed.

**Sequencing.** Useful once a second live rule ships. Highest
value if it can be wired into the same `status` surface
practitioners already use.

**Logged by:** Nygard (operational diagnosability), Fagan
(structural-unsatisfiability is a silent skip class).

---

## `enabled_roots` workspace-scoping mismatch

**Written by:** sweep — 2026-05-23.

**Theme.** Dogfood evidence pipeline / Fairbanks risk-mismatch.

**Issue.** The 2026-05-23 session found the audit-hook had been
active for ~14 hours and recorded zero non-vacuous active passes —
not because the rule was wrong, but because `enabled_roots` was
scoped to the `gate-enforcement` subdirectory only, while most
GVM-skill activity happens from the workspace root. The project
could not generate evidence for its own rule's correctness
because of its own scoping decisions.

**Fixed in-session.** Workspace root added to `~/.claude/gvm/
config.toml` enabled_roots. Stale `gvm-dogfood-playground` entry
also flagged for removal.

**Open observation.** The scoping mechanism is binary (in vs out)
at the project level. Two refinements worth weighing:

1. **Stale-entry detection.** A `gvm-hooks repair-config` extension
   that flags enabled_roots entries pointing at directories that
   have not seen tool events for N days. Currently entries
   accumulate without cleanup.
2. **Sub-directory exclusion within an enabled root** (e.g., a
   `disabled_subpaths` list excluding `node_modules/`,
   `dist/`, `.venv/`). Currently rules fire on every Stop event
   inside an enabled root regardless of activity locus. Not
   urgent for the current rule set but linear in cost as rules
   grow.

**Recommended next step.** Both are small enhancements to the
config tooling. Park as `gvm-hooks config-hygiene` chunk if more
than one project's enabled_roots starts drifting.

**Logged by:** Fairbanks (risk-proportional — the highest-value
validation paths were the ones structurally excluded), Brown (C4
system context — the boundary between in-scope and out-of-scope
needs a hygiene surface).

---

## Recursive irony — spec/code drift in the dogfood project

**[promoted to chunk P4-C01f + rule-authoring ADR-RA-013 by /gvm-tech-spec on 2026-05-23. The spec/code drift detector becomes the `--drift` flag of `gvm-hooks predicates lint`; it composes with the symmetry check (ADR-RA-012) on the same AST parse pass per this note's "Sequencing" recommendation. Awaiting build to mark fully consumed.]**

**Written by:** sweep — 2026-05-23.

**Theme.** Methodology self-application.

**Issue.** P4-C01c pass-1 reviewer found the chunk's prompt
declared a 4-key XOR config schema; the implementation shipped a
2-key both-optional schema. Reconciled in pass-1 by amending the
prompt. **The gate-enforcement project — built to mechanically
prevent spec/code drift — exhibited the exact failure mode it
exists to prevent.** This is the highest-priority dogfood signal
of the session.

**Implication.** The current build process catches drift by
reviewer judgement (a pass-1 finding). The framework's whole
premise is that reviewer judgement should be backstopped by
mechanical checks. So: where does the spec/code drift detector
itself live?

**Recommended next step.** Add a chunk for a **spec/code contract
diff** check — a CI step (or pre-commit hook, ties to P5-C07)
that, for each predicate module, compares `validate_config`'s
accepted-keys set against the schema documented in the chunk's
prompt + `rule-authoring.md`. Drift → CI fail. Combines naturally
with the ADR-CC-006 symmetry linter above (both checks operate
on `validate_config`'s axes).

**Sequencing.** Pairs with the symmetry linter (same parse pass on
`validate_config`). Best built together as a single linter pass
with multiple checks.

**Logged by:** Hunt & Thomas (DRY across specs and code),
Fagan (silent skips are silent skips at every level), case-study
relevance (this is concrete dogfood evidence for the whitepaper).

---

## Manifest rule-name uniqueness check

**Written by:** sweep — 2026-05-23.

**Theme.** Schema validation gap.

**Issue.** `validate_manifest` may not enforce that rule names are
unique within a `SKILL.rules.toml`. Two rules with the same `name`
would either overwrite each other in the audit record (since
audit records are keyed by `rule_name`) or produce undefined
ordering. Worth a quick check — if missing, add the validation +
a test.

**Recommended next step.** Check `src/gvm_hooks/manifest.py` for
uniqueness enforcement on `name`. If absent, add it with a
ConfigError carrying both offending positions for diagnosability
(Nygard).

**Sequencing.** Small chunk or pickup-item — could roll into the
`_shared.py` chunk or the symmetry-linter chunk if either is
already touching manifest validation.

**Logged by:** McConnell (defensive — cover every schema axis),
Brooks (one name, one concept).

---

## Predicate catalogue gaps

**Written by:** sweep — 2026-05-23.

**Theme.** Catalogue completeness against actual disciplines.

**Issue.** The original 8-predicate catalogue (P4-C01..C08) plus
the new `session-presence` (P4-C01c) covers most current rule
shapes. But three shapes plausibly belong in the catalogue and
have no current home:

1. **Rate-aggregation.** "No more than N events of kind X per
   unit time." E.g., "no more than 10 Bash invocations per
   minute" for runaway-loop detection. None of the current
   predicates handle this — they all answer presence/sequence
   questions, not rate questions.

2. **Negative-presence.** "Expected tool MUST NOT have been
   called." `session_presence` is the positive case. The
   inverse — "if condition X, then tool Y MUST NOT have been
   invoked" — is structurally similar but disjoint in
   semantics. Use case: "if a deploy was attempted, no SSH
   commands to production should appear in the same session."

3. **Cross-rule composition.** "Rule X must fire before rule
   Y." Implicit in predicate ordering today; no explicit
   dependency. Needed if rule outcomes become inputs to other
   rules (currently they don't — each rule reads the audit log
   independently).

**Recommended next step.** Run a brief use-case audit against the
GVM skill catalogue — which methodology disciplines would
benefit from each predicate type? If a discipline maps to a
catalogue gap, that's the trigger to schedule. Otherwise, hold.

**Sequencing.** Hold until a concrete dogfood rule needs one of
these shapes. Adding speculatively violates Fairbanks risk-
proportional (depth proportional to demand).

**Logged by:** Brooks (catalogue conceptual integrity), Fairbanks
(no speculative depth).

---

## Acceptance-test in-process harness

**Written by:** sweep — 2026-05-23.

**Theme.** Test architecture / Beck / Freeman & Pryce.

**Issue.** All current predicate acceptance tests use subprocess
dispatch (`python3 -m gvm_hooks dispatch`) — ~50ms per scenario.
At 5 predicates × 4 scenarios that is already ~1 second; the
curve is linear in rule count. Beck and Freeman & Pryce both
favour outside-in acceptance tests, but the subprocess
indirection is buying less per ms than the unit suite once the
codebase grows. The dispatch path is the **structural** boundary
worth integration-testing; the subprocess hop is incidental.

**Recommended next step.** Add an in-process acceptance-test
harness: instantiate the dispatch pipeline directly (call
`runtime.dispatch` with a constructed `CanonicalEvent`), assert
on the returned exit code / audit-record fields. Preserve the
outside-in shape. Migrate existing subprocess acceptance tests
incrementally — leave the subprocess variant as a smoke for the
CLI surface (one test per predicate is enough for that).

**Sequencing.** Not urgent. Worth doing before predicate count
doubles.

**Logged by:** Beck (outside-in still applies), Freeman & Pryce
(GOOS — boundary, not subprocess, is what we want to assert
on), Fairbanks (cost-proportional).

---

## `gvm-hooks predicates list` discoverability surface

**Written by:** sweep — 2026-05-23.

**Theme.** Rule-author UX.

**Issue.** A rule author writing a new `SKILL.rules.toml` discovers
the available predicate types only by reading source or hitting
the "unknown predicate type" error at load time. No CLI surface
lists the available types and their config schemas.

**Recommended next step.** Add `gvm-hooks predicates list` (one-
line summary per predicate) and `gvm-hooks predicates describe
<name>` (config schema + example block). The descriptor source
is the declarative `PredicateSchema` from the symmetry-linter
entry — kill three birds.

**Sequencing.** Pairs with the declarative `PredicateSchema`
work. Cheap once that lands.

**Logged by:** Brown (C4 — practitioner-facing surface), Nygard
(operational discoverability).

---

## Reason-string contract / convention

**Written by:** sweep — 2026-05-23.

**Theme.** Operability / Nygard.

**Issue.** Reason strings across predicates vary in quality and
shape. Some include exact paths + missing patterns (good);
others use placeholders or repr-escape regexes (less practitioner-
friendly). No documented contract for what a `PredicateResult.
reason` field should contain when `passed=False`.

**Recommended next step.** Add a `## Reason string contract`
section to `specs/rule-authoring.md` capturing:

- MUST name the specific site (path, regex pattern, session
  record index) that triggered the failure.
- MUST NOT contain Python repr quotes for user-visible regexes;
  use backtick-wrapping or unquoted forms instead.
- MUST be one sentence, copy-pasteable into a Slack message
  without further editing (Nygard's "fail loud" principle).
- SHOULD include enough context that the practitioner does not
  need to read the audit record body to act.

Then add a convention test that scans every predicate's failing
test-case reason string against the contract (heuristic; not a
full parser).

**Sequencing.** Low cost; do before promoting the dogfood manifest
rules from WARN to BLOCK (block-mode users see reasons; warn-mode
hides them).

**Logged by:** Nygard, Zinsser (sentence-level craft on
practitioner-visible strings), McConnell (every output is a
contract).

---

## Stale `enabled_roots` warning emission

**Written by:** sweep — 2026-05-23.

**Theme.** Operability.

**Issue.** `outside_roots.py` ships a "one-time stderr warning"
when cwd is outside every enabled root. During the 2026-05-23
session, many such events were recorded in the audit log but no
user-visible warning was observed. Either: (a) the warning fired
once and was missed; (b) the one-time suppression is too
aggressive; (c) the warning surface does not reach the user
(Claude Code may suppress stderr from hooks).

**Recommended next step.** Three diagnostic actions:
1. Confirm whether Claude Code's PreToolUse/Stop hook surfaces
   propagate stderr to the user.
2. If yes — re-evaluate the "one-time" suppression. A reminder
   every N sessions or N events would balance noise vs awareness.
3. If no — add the warning to the `gvm-hooks status` output so
   `/gvm-status` invocations surface it.

**Sequencing.** Action 1 is a five-minute diagnostic; actions 2/3
follow from its result.

**Logged by:** Nygard (the warning has to actually warn),
McConnell (defensive — silent suppression is a silent allow).

---

## Sweep meta-note — promotion criteria for these entries

**Written by:** sweep — 2026-05-23.

These 12 entries are observations. None is yet a chunk. Per
`feedback_promote_dont_park`, parking observations as "open —
awaiting triage at next checkpoint" is silent deferral wearing a
triage label. The promotion criterion for each entry:

- **Symmetry linter / `_shared.py` extraction / `tool_sequence`
  parallel-site fix** — promote together as one chunk before the
  next new predicate module lands. Highest leverage.
- **Recursive-irony spec/code diff** — pairs with the symmetry
  linter; same chunk.
- **Rule-name uniqueness** — opportunistic; pick up alongside any
  manifest-validation touch.
- **Vacuous-pass operability surface** — promote when a second
  live dogfood rule ships (currently one rule live).
- **Reason-string contract** — promote before WARN→BLOCK
  promotion of any dogfood rule.
- **`enabled_roots` workspace-scoping warning** — pick up after
  the 5-minute diagnostic in action 1 above.
- **Predicate catalogue gaps (rate / negative / composition)** —
  hold; promote when a concrete rule needs each.
- **In-process acceptance-test harness / predicates-list CLI** —
  hold; promote when predicate count doubles or first external
  rule author appears.

Re-read this sweep at the start of the next planning checkpoint
(end of Phase 4 closeout is a natural moment) and decide which
items have shifted bands.

## P4-C01e mid-chunk pause — 4 predicates not yet migrated + schema-extension scope question

**Written by:** P4-C01e (mid-chunk) — 2026-05-23.

**Status:** P4-C01e in progress. `session_presence` migration shipped (replace-not-decorate; 8-axis schema; existing 47 unit + 4 integration tests + the new symmetry derivations green). The 4 remaining predicates (`paired_file`, `roster_validation`, `content_shape`, `citation_extraction`) are NOT YET migrated. Pause is deliberate, not silent — see decision point below.

**Parallel-site fix landed on `_shared.reguard` during this work.** The original P4-C01d implementation of `reguard` omitted unknown-key rejection on the rationale that "the manifest loader already caught it" — but that reasoning only holds when `validate_config` was actually called, and the whole point of `reguard` is the bypass case where it was not. `session_presence`'s existing test `test_evaluate_unknown_key_raises_config_error` correctly demanded the symmetric guard (a typo'd optional key like `anchor_arg_matcher` for `anchor_arg_match` silently widens the filter to "match anything" — exact `feedback_no_silent_allows` failure mode). Fixed by mirroring unknown-key rejection in `reguard` itself; closes session_presence AND the latent `tool_sequence` parallel site by construction. Regression test: `test_reguard_rejects_unknown_key_with_bypass_hint` in `tests/unit/test_shared.py`. **Audit trail:** the P4-C01d migration shipped a latent parallel-site gap that the P4-C01e fan-out caught — exact `feedback_parallel_site_grep_when_fixing` precedent, structural fix at the shared module rather than per-predicate.

**Decision point — schema-extension scope question (S-1 from P4-C01d handover).** The 4 remaining predicates have validation axes the current `constraint_kind` enum does not cover:

| Predicate | Axes the schema can't express |
|---|---|
| `paired_file` | non-empty string (`primary_path_arg`, `primary_suffix`, `pair_suffix`), prefix check (`primary_suffix` and `pair_suffix` start with `.`), must-differ (`primary_suffix != pair_suffix`), int-positive + not-bool (`within_next_n_writes`) |
| `roster_validation` | non-empty string (`resolver_scripts_dir`, `roster_root`), optional non-empty string (`collision_advisory_path` if present), path existence (`resolver_scripts_dir` must be a real dir) |
| `content_shape` | path-form XOR (`path` XOR `path_glob` XOR `path_in_payload`), assertion-kind XOR (`must_match_regex` XOR `must_contain` XOR `must_be_valid_json` XOR `must_be_valid_toml`), traversal check (no `..` escape), glob-metachar check (`path_glob` must contain a glob metachar) |
| `citation_extraction` | non-empty source-paths shape, citation grammar (multiple regex blocks), per-chunk-form validation, named-group regex requirements |

Two paths forward:

**Path A — accept imperative-mirror discipline per I-3 lesson.** Each predicate's `validate_config` schema-delegates the structural axes (required-presence, tool-membership, match-block, regex-compilability) and layers everything else imperative. The imperative layer ALSO mirrors at the top of `evaluate` after `_shared.reguard` returns. Pro: small per-predicate diff; no new shared mechanism; ships fast. Con: the I-3 mirror discipline becomes per-predicate boilerplate; the duplication the schema mechanism was supposed to eliminate re-emerges for ~4-12 constraints per predicate. The "type-coercion stays imperative" rule from ADR-RT-015 widens to encompass non-empty-string + prefix-check + must-differ + XOR + traversal-check — at that point the constraint_kind enum is a small minority of actual validation surface, and ADR-CC-006 symmetry-by-construction holds only for that minority.

**Path B — extend the schema first, then migrate.** Add new `constraint_kind` values to `_shared.py` covering the recurring patterns above. Candidates from the table:

- `"non-empty-string"` — required+string+non-empty (covers `primary_path_arg`, `primary_suffix`, `pair_suffix`, `resolver_scripts_dir`, `roster_root`).
- `"prefix"` — string starts with a configured literal (covers `primary_suffix`/`pair_suffix` `.`-prefix check; could parameterise the prefix in the `Axis` record).
- `"int-positive"` — int (rejecting bool) ≥ 1 (covers `within_next_n_calls`, `within_next_n_writes`).
- `"path-form-xor"` — cross-axis (one of N keys must be present, exactly one) — would absorb `content_shape`'s path-form XOR + assertion-kind XOR. Requires cross-axis Axis records, not single-axis.
- `"must-differ"` — pairwise inequality between two named fields. Cross-axis like XOR.

Pro: collapses ~80% of the remaining imperative layer into declarative axes; ADR-CC-006 symmetry-by-construction extends to most of each predicate's surface; sets the template for the lint CLI in P4-C01f. Con: spec-level change to ADR-RT-015 (new constraint_kind values + Axis record shape extension for cross-axis kinds); new chunk required (P4-C01d-bis or amendment); P4-C01e is then a clean fan-out migration.

**Recommendation.** Path B if the user wants the case-study evidence to show "the framework's design absorbed the failure mode by construction"; Path A if the user wants Phase 4 closure faster and accepts the I-3 mirror discipline as the operational practice. Either way, the choice belongs to the user.

**Items to surface for user triage:**

1. Decide Path A vs Path B for the remaining 4 predicates.
2. If Path B: confirm scope of new constraint_kinds (which of the 5 candidates ship; whether the cross-axis kinds land in this round or a follow-up).
3. If Path A: confirm that each predicate's `validate_config` symmetry tests must parametrise over BOTH the schema axes AND the imperative-cross-axis-layer raise sites (rule 25 — out-of-spec surface; the user should approve the rule before the chunk lands).

**Until decided, P4-C01e is NOT complete.** session_presence ships as a clean intermediate state — its tests pass, its migration is structurally complete, but the chunk's spec (`specs/implementation-guide.md` row P4-C01e) lists all 5 predicates and is not satisfied by 1 of 5. Treat session_presence as a partial deliverable awaiting the Path A/B decision before the remaining 4 migrate.

**[consumed by P4-C01e-prep on 2026-05-23 — user chose Path B (extend schema first). P4-C01e-prep landed: 3 new single-axis constraint_kinds (non-empty-string, int-positive, prefix) + CrossAxis record + cross_axes field + 2 cross-axis kinds (must-differ, xor-one-of) + bypass-hint suffix propagation in reguard + ADR-RT-015 amendment + tool_sequence backfill (int-positive axis replaces the P4-C01d I-3 imperative guard). P4-C01e fan-out for the 4 remaining predicates (paired_file, roster_validation, content_shape, citation_extraction) is now unblocked — most of their imperative validation surface is absorbed by the extended schema.]**

---

## P4-C01f-c-followup — triage of 5 ADR-RA-013 drift findings (2026-05-23) [consumed by P4-C01f-d on 2026-05-23 and P4-C01f-e on 2026-05-23]

**Written by:** P4-C01f-c (commit 8899a28) on 2026-05-23.
**For:** the next two follow-on chunks closing the recursive-irony
drift (spec-edit chunk + SCHEMA-inline chunk).

P4-C01f-c shipped `gvm-hooks predicates lint --drift` (ADR-RA-013) and
surfaced 5 findings against the real tree. User triage on 2026-05-23
selected the following dispositions:

### Spec-edit chunk (closes 3 of 5)

1. **`artefact-existence:drift-extra-key-code: path_glob`** —
   *Update `specs/rule-authoring.md` §4.3.* Add
   `path_glob = "..."  # optional` to the fenced TOML block; remove
   the misleading `# or path_glob` prose comment on the `path = "..."`
   line. The fenced block is the contract per ADR-RA-013; the inline
   prose comment is not parsed.
2. **`roster-validation:drift-spec-section-missing`** —
   *Add §4.X subsection to `specs/rule-authoring.md`* documenting
   `roster-validation`'s config schema. Match §4.1's annotation style
   (`# required` / `# optional` per key) if D2 coverage is desired.
   Source-of-truth: `src/gvm_hooks/predicates/roster_validation.py`
   SCHEMA — required: `resolver_scripts_dir`, `roster_root`,
   `roster_globs`; no optional keys.
3. **`session-presence:drift-spec-section-missing`** —
   *Add §4.X subsection to `specs/rule-authoring.md`* documenting
   `session-presence`'s config schema. Source-of-truth:
   `src/gvm_hooks/predicates/session_presence.py` SCHEMA — required:
   `anchor_tool`, `expected_tool`; optional: `anchor_arg_match`,
   `expected_command_match`.

   Section numbering: insert after current §4.7 `citation-extraction`
   as §4.8 `roster-validation` and §4.9 `session-presence`; bump
   current §4.8 `triage-bypass` to §4.10. (Author choice; the lint
   reads by predicate-type key, not by §4.N ordering.)

   **Co-edit reminder:** the integration test
   `tests/integration/test_cli_predicates_lint.py::test_predicates_lint_drift_flag_surfaces_findings`
   asserts the literal strings `drift-spec-section-missing` AND
   `session-presence` AND `drift-extra-key-code` AND `path_glob` in
   stderr. When all three spec edits land AND the SCHEMA-inline chunk
   below lands, all 5 findings will be resolved and this test will
   need updating — replace the existence-asserts with the inverse
   (real-tree `--drift` returns exit 0 / OK).

### SCHEMA-inline chunk (closes 2 of 5)

4. **`citation-extraction:drift-schema-unextractable`** —
   *Inline frozenset literal in
   `src/gvm_hooks/predicates/citation_extraction.py`.* Current form:
   `required_keys=frozenset(_REQUIRED_TOP_LEVEL_KEYS)` and
   `optional_keys=frozenset(_PATH_FORM_KEYS)`. Replace with the
   literal sets at the SCHEMA assignment site. The other 5 predicates
   use literal `frozenset({"k1", "k2"})` form; conceptual integrity
   (Brooks) favours matching them.

5. **`content-shape:drift-schema-unextractable`** —
   *Inline frozenset literal in
   `src/gvm_hooks/predicates/content_shape.py`.* Current form:
   `optional_keys=_PATH_FORM_KEYS | _ASSERTION_KEYS` (BinOp BitOr).
   Replace with `optional_keys=frozenset({...full set...})`. The
   intermediate aliases can stay if they're used elsewhere in the
   module (verify before removing).

### Resolution order

Either chunk can ship first; they are independent. The acceptance
test will continue to pass after the SCHEMA-inline chunk (the literal
strings `session-presence` + `path_glob` still appear in stderr from
the unresolved spec-edit findings). After the spec-edit chunk, the
acceptance test will need updating — see co-edit reminder above. The
cleanest sequence: SCHEMA-inline chunk first (smaller blast radius),
then spec-edit chunk (which also updates the acceptance test in the
same change set to invert from "asserts findings" to "asserts
clean").

### SCHEMA-inline chunk landed (2026-05-23, P4-C01f-d) — newly-surfaced drift

P4-C01f-d (commit 8a74821) inlined the literals. Findings #4 + #5
resolved as expected. The newly-readable schemas surfaced 7 additional
`drift-extra-key-code` findings that were previously hidden behind the
unextractable status — these are NOT regressions, they are
recursive-irony dogfood signals that were always present in the
spec/code gap:

- `citation-extraction:drift-extra-key-code: path` — spec §4.7 fenced
  block lists `path = "<glob>"` in prose but the TOML key is absent
  from the actual fence (the value is hyphen-prefixed, not bare
  `path = ...`). Verify the §4.7 fenced block lists `path` as a bare
  key when fixing.
- `citation-extraction:drift-extra-key-code: path_glob` — §4.7 fenced
  block does not list `path_glob`. Add it as the documented
  alternative path-form.
- `content-shape:drift-extra-key-code: must_be_valid_json` — §4 must
  acquire a `content-shape` subsection listing all 7 optional keys
  (`path`, `path_glob`, `path_in_payload`, `must_match_regex`,
  `must_contain`, `must_be_valid_json`, `must_be_valid_toml`) plus the
  required `on_missing_file`. The spec currently has no content-shape
  subsection at all — drift-spec-section-missing did not fire because
  the spec walker matched a stray header somewhere; verify via
  `python -m gvm_hooks predicates lint --drift` after the spec edit.
- `content-shape:drift-extra-key-code: must_be_valid_toml`,
  `must_contain`, `path_glob`, `path_in_payload` — same root cause as
  above; covered by adding the content-shape §4 subsection in full.

**Updated spec-edit chunk scope** (was 3 findings, now 8): §4.3
`artefact-existence` add `path_glob`; §4.7 `citation-extraction` add
`path` + `path_glob` bare-key lines (and remove the misleading
`# or path_glob` prose comment); add new §4.X `content-shape`
subsection listing required `on_missing_file` and all 7 optional keys;
add new §4.X subsections for `roster-validation` and
`session-presence`.

**Smoke after spec-edit lands:** `python -m gvm_hooks predicates lint
--drift` must report 0 drift findings AND exit 0. The acceptance test
inverts from "asserts findings" to "asserts clean" in the same chunk
(per co-edit reminder above).

## Code-review-011 Surfaced Requirements (2026-05-24)

Surfaced during the dual-review pass at the end of the P4-C02 / P4-C06b / P4-C06c / spec-HTML-drift session. Each is a Surfaced Requirement (shared rule 27) carried forward rather than fixed in-flight because each requires its own chunk-sized scope decision. Carrier report: `code-review/code-review-011.html`.

- **Pairing-lint `_`-symmetry asymmetry between MD and HTML normalisers** — the MD-side regex `_MD_FORMAT_RE` strips `_` from inline code; the HTML-side `_strip_html` does not strip `_` from text content. Result: identifiers containing underscores (e.g. `tool_input`, `session_start_ts`) can normalise differently on each side and surface as false-positive drift findings. Candidate chunk: predicate-lint normaliser parity pass. Reproduce by greenfield-running `python3 -m gvm_hooks pairing lint specs/runtime-substrate.md` after restoring an underscore-containing identifier discrepancy.

- **Changelog body drift in 4 specs** — the HTML Changelog tables for `runtime-substrate.html`, `observability.html`, `coverage-audit.html`, `architecture-overview.html` were not co-updated with their MD Changelog rows during P4-C06c. The 22c3de3 drift-fix pass addressed structural header wrapping and high-value semantic drift (GE-N9→GE-N13, ADR-RT-011 propagation) but did NOT bulk-sync Changelog table bodies. Candidate chunk: Changelog-MD↔HTML bulk-sync, possibly mechanised as a dedicated pairing-lint subrule (`drift-changelog-row-body`).

- **`side-effect.unidirectional_window` option** (carried from P4-C02 handover) — modified-mode currently enforces `0 <= delta <= within_seconds` (the symmetric window post-I-3 fix). Rule authors may want to express "modified within N seconds AFTER session start, no upper bound" or vice versa. Candidate chunk: optional `direction = "after" | "before" | "either"` config field with `"either"` as default for backwards compatibility.

- **`citation-extraction` + `roster-validation` D2-skipped predicates** (carried from P4-C02 handover) — two predicates whose D2 (drift-detection) acceptance branch was skipped during P4-C02. Candidate chunk: D2 backfill pass after the spec-edit chunk surfaced in the P4-C01f-d branch above (drift detector needs the §4 subsections those predicates currently lack).

- **`specs-md-must-have-html-companion` rule promotion from warn → block** (carried from P4-C06c handover) — currently enforces at `warn`; promotion to `block` is appropriate once (a) the rule has been live in `warn` long enough that the audit log shows zero unexpected fires across a representative session sample, and (b) the practitioner has reviewed any false-positive evidence. Promotion decision needs explicit user authorisation per `feedback_no_silent_allows`. Candidate trigger: when the gate-enforcement project itself reaches 0 warn-fires for this rule across a 7-day audit window.

- **`_read_window_ms` DRY with config.toml loader** (carried from P4-C05 code-review pass-1 Minor #5) — `parallel_dispatch.py::_read_window_ms` re-implements the BOM-strip + UTF-8-decode + `tomllib.loads` + `[predicates]`-table-lookup sequence that the registry/config loader (`gvm_hooks/config.py::load_config`) already performs. Future config-loader hardening (schema versioning, error-shape changes) will not propagate to the predicate's local reader. Candidate chunk: extract `_shared.read_predicates_table(config_path) -> Mapping[str, Any] | None` helper, or extend `config.py::Config` with a pass-through `predicates: Mapping[str, Any]` field (mirroring the existing `drift` pass-through) and have the predicate read from `event.config` once that's wired into the predicate-eval signature. Out of scope for P4-C05 (would expand `config.py`'s contract surface mid-chunk); recommended deferral target: P4-C05-followup or rolled into the next `[predicates]`-table-consuming chunk (likely Slice G / triage-bypass when it lands a similar operator-tunable). Triage status: **open** — awaiting first prompt at next checkpoint.

- **`predicate_context` not surfaced in audit record for active-pass `parallel-dispatch` fires** (carried from P4-C05-wire smoke) — during the P4-C05-wire smoke against the project's own manifest, an `outcome=pass, pass_kind=active` audit record showed `predicate_context: cluster_size=None, window_ms=None, prior_agent_records_in_session=None` even though the predicate's `evaluate()` populates those fields in the returned `PredicateResult.context`. Suspected cause: `_audit_record.cap_predicate_context` may be filtering or capping the parallel-dispatch context shape. Reduces post-hoc debug value of the live rule — operators reading the audit log see outcome+reason but not the cluster size or window the predicate observed. Triage status: **open**. Candidate chunk: audit-record context-shape investigation; not in any known slice queue. Reproduce via P4-C05-wire handover's Test Command (the seeded-prior-then-fire smoke recipe). **Counter-evidence (2026-05-24, P4-C08-wire smoke):** the new `triage-bypass` rule's audit record DOES surface full `predicate_context` (`finding_record_index`, `disposition_record_index`, `findings_seen_total`, `dispositions_seen_total`, `session_records_scanned`). So `_audit_record.cap_predicate_context` is not filtering uniformly — the defect is specific to `parallel-dispatch`'s context shape, not a global cap. Investigation should focus on the parallel-dispatch context fields' typing or naming, not the cap function.

- **Spec §4.10 `triage-bypass` example uses unanchored `disposition_marker_regex`** (surfaced by P4-C08-wire pass-2 review, 2026-05-24) — [consumed by P4-C08b on 2026-05-25 — §4.10 example updated to `\b(fix|defer|dismiss)\b` in MD + HTML; field-table prose explicitly states authors MUST use word-anchored form] — the rule-authoring.md §4.10 fenced config block shows `disposition_marker_regex = "(fix|defer|dismiss)"`. Unanchored, this matches `fix` inside `prefix`, `fixing`, `unfixable` etc. — producing false-positive triage-bypass fires on ordinary prose. The live rule `disposition-write-requires-auq-after-finding` uses the word-anchored `\b(fix|defer|dismiss)\b` form. Candidate chunk: spec-§4.10 example tightening — update both MD and HTML to show the anchored form, with a sentence noting that anchors are the production-grade form (the bare regex is a schema demonstration). Triage status: **open**. Out of scope for P4-C08-wire per rule 16 (spec edit is a separate concern); recommended target: next docs-cleanup pass or rolled into a §4 spec-examples audit.

## P10-C03 — visibility CLI surface (forward notes from P10-C01 + P10-C02) [consumed by P10-C03 on 2026-05-25]

**`config.write_config_keys` is the ONLY path that sets `[visibility].surface_ready = true`** (P10-C02, 2026-05-25). P10-C02 shipped the manifest-load guard that reads the flag; P10-C03 must ship the `gvm-hooks visibility confirm-ready` CLI that writes it. Per cross-cutting §4.5 `config.write` contract + observability §5.5 idempotency note:
- Use `gvm_hooks/config.py::write_config_keys(keys, section)` — structured TOML string assembly + `_atomic.atomic_write_bytes`; NO `tomli-w` runtime dep (R10 MP-4 fix).
- Per `feedback_no_silent_allows` (Bach & Bolton: silent-true is a defect class), the runtime MUST NOT auto-discover this flag — `gvm-hooks visibility confirm-ready` is the SOLE caller.
- Exit codes per observability §5.5: `0` on successful write; `2` on argparse / CLI-usage error (caller bug); `3` on already-set (idempotent no-op — `surface_ready` already `true`); `1` on filesystem write failure. Idempotent setup-script callers should treat 0 AND 3 as success; 2 must NOT be silently tolerated (was a separate-codes R11 SP-R11-B4 fix).
- The validator (`_validate_visibility` in config.py — shipped in P10-C01, hardened in P10-C01 pass-1) requires `surface_ready: bool`, not the string `"true"`. Write as TOML boolean literal.

**The promotion guard consumes `surface_ready` via `Config.visibility.get("surface_ready", False)`** (P10-C02 wired at `manifest.py::check_promotion_guard`). Absent key or `false` → guard refuses promotions. The CLI `confirm-ready` flow is the operator's mechanism to unblock warn→block promotions after the visibility hook is operational.

---

## P10-C03 — visibility CLI surface (forward notes from P10-C01) [consumed by P10-C03 on 2026-05-25 — see P10-C03 handover Retrospective for OS-1 / OS-3 disposition]

**`collect` is side-effect-free; CLI emit owns the audit-record write** (P10-C01 spec-resolution, 2026-05-24). Observability §5.5 contract row for `visibility.collect` reads "Side effects: NONE". ADR-RT-016 line 705's "the two new outcomes are recorded by `visibility.collect` before exit (write-through `audit.writer.append`)" is umbrella collect-then-emit prose, not a contract row on `collect` itself. P10-C03's `gvm-hooks visibility emit` CLI handler therefore MUST own:
(a) calling `visibility.collect(now=...)`,
(b) writing one audit record per invocation via `audit.writer.append` — `outcome=visibility-emitted` when `payload.rows` is non-empty, `outcome=visibility-empty` otherwise — to preserve the ADR-RT-011 invariant exception (every UserPromptSubmit fire writes ONE audit record),
(c) emitting the stdout JSON envelope `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "<sentinel-wrapped payload string>"}}` ONLY when `payload.rows` is non-empty (empty payload → no stdout, no `additionalContext` injection, per §5.5 row).

The sentinel marker is `<gvm-hooks-visibility>...</gvm-hooks-visibility>` per observability §5.5.

**Refactor `iter_records` monkeypatch in test_visibility.py to a real fixture** (OS-3, deferred from P10-C01 review pass 1, 2026-05-24). The two fail-open tests (`test_fail_open_on_oserror_returns_empty_payload`, `test_fail_open_on_audit_lock_error_returns_empty_payload`) monkeypatch `gvm_hooks.observability.visibility.iter_records`. The build prompt explicitly disallowed mocking `iter_records` (TDD-2: internal collaborator, not external boundary). The wrapper-as-SUT exemption (ADR-MH-02) is only partially defensible since `iter_records` is an internal module. Convert the OSError test to a real fixture using `audit_path.chmod(0o000)` on POSIX (the `AuditLockError` test is harder to force naturally — consider whether the coverage is still needed once the CLI emit handler's own fail-open path is tested directly). Out of scope for P10-C01 (would expand the chunk mid-review); recommended target: P10-C03 or a follow-up test-refactor pass.

**Add `slots=True` to `VisibilityPayload` and `VisibilityRow`** (OS-1, deferred from P10-C01 review pass 1, 2026-05-24). The two dataclasses in `observability/visibility.py` use `@dataclass(frozen=True)` without `slots=True`. `status.py` uses `slots=True` for all three of its public dataclasses; `audit_query.py` does not (the precedent P10-C01 mirrored). The omission is not a correctness defect — `frozen=True` provides the immutability contract. `slots=True` adds memory efficiency. Recommended target: rolled into a future observability dataclass uniformity pass (likely after P10-C03 ships and the full set of visibility-related types is in tree, so the cleanup can sweep them all in one chunk).

## P10-C04

**SURFACE-P3-1: `_safe_append` silent OSError swallow on visibility CLI emit path** (deferred from P10-C03 review pass 3, 2026-05-25). User triage 2026-05-25: fix in P10-C04 follow-up with stderr surface + non-zero exit code on persistent OSError. **Blocker:** requires `/gvm-tech-spec` amendment to ADR-RT-001 (fail-open posture) defining a carve-out for audit-write OSError. Open design questions for the spec amendment: (a) what threshold counts as "persistent" (immediate / N-consecutive via sidecar counter / time-windowed)? (b) does the carve-out apply only to the visibility CLI emit path or to every audit-write site (`_safe_append` is shared)? (c) does the non-zero exit code propagate up the host hook contract (Claude Code treats non-zero on `UserPromptSubmit` as block)? Recommended sequencing: run `/gvm-tech-spec` first to amend ADR-RT-001 and add the carve-out semantics, then build P10-C04 against the amended spec. Do NOT build P10-C04 against the current ADR-RT-001 — it would be a direct spec violation.

[blocker resolved by ADR-RT-001 amendment on 2026-05-26 — see `specs/runtime-substrate.md` Changelog 2026-05-26 row. User decisions on the three open questions: (a) immediate threshold (single occurrence, no sidecar); (b) visibility CLI emit only (narrow scope); (c) exit 0 at host boundary (no `UserPromptSubmit`-block propagation). P10-C04 may now build against the amended ADR.]

[consumed by P10-C04 on 2026-05-27 — handover `build/handovers/P10-C04.md`, commits a0d98d1 (Red) → 75dd905 (Green) → 1184941 (pass-1 fix) → 354d8cb (handover). pass_log [(1, 1), (2, 0)]. Parallel-site sweep surfaced 6 sibling silent-OSError sites, all explicitly out-of-scope under ADR-RT-001 narrow scope clause; future-opportunity if visibility degradation is observed at any of them.]

---

## Predicate refinement candidates (post-P7-C09 dogfood)

[consumed by P4-C08b on 2026-05-25 — scoped into the impl guide as a backward-compatible schema extension; rule-authoring.md §4.10 amended with path_denylist + finding_marker_proximity_regex + proximity_window_chars. Build executes the chunk.]

### `triage-bypass` finding-marker regex over-broad
**Written by:** P7-C09 dogfood — 2026-05-25

The framework's own `disposition-write-requires-auq-after-finding` rule fired warn on the P7-C09 build session. Investigation: the finding-marker regex `\[(Critical|Important)\]` matched a Write that contained the *literal tokens* in process documentation (the chunk prompt referencing the convergence-loop discipline) — NOT an actual review finding. Then any later Write containing the word `fix` (commit messages, test names like `test_*_fix_*`, code comments) tripped the disposition match, producing a false-positive warn.

**The regex catches:**
- Real review findings carrying `[Critical]` / `[Important]` severity tags. ✓
- Chunk prompts documenting "convergence loop: pass-1 reports `[Critical|Important]` count". ✗ False positive.
- Process documentation discussing finding markers. ✗ False positive.

**Refinement candidates:**
- (a) Require `[Critical]` / `[Important]` adjacent to additional structure (e.g. a `Severity:` line, or a `File:Line` pointer within N characters).
- (b) Match `Severity: (Critical|Important)` instead of `[(Critical|Important)]` — review-report shape, not bracket-token shape.
- (c) Whitelist file paths: skip Writes to `build/prompts/*` and `specs/*` (process docs that legitimately reference markers).
- (d) Combine (a) + (c).

**Severity:** Important — false-positive warns on every build session that touches process docs erodes signal-to-noise. WARN-mode prevents blocking but the rule's value depreciates as the false-positive rate climbs.

**Owner:** triage-bypass predicate refinement chunk (not yet scoped). Surface for `/gvm-tech-spec` reconciliation when the next predicate-refinement slice is planned.

---

## Live-rule propagation to the shipped plugin manifest (post-dogfood)

**Written by:** Slice-B-live-rule — 2026-05-29

The seven live rules (incl. `cited-expert-must-be-logged`, shipped this chunk) exist ONLY in `gate-enforcement/SKILL.rules.toml` (the dogfood manifest, enforcing on the 3 enabled roots). The shipped plugin manifest `grounded-vibe-methodology/skills/gvm-design-system/SKILL.rules.toml` carries only the VAL-6 roster-validation gate. So shared rule 1 (and the other dogfood disciplines) are NOT yet "enforced everywhere the plugin installs."

**Decision (user, 2026-05-29):** propagation to the shipped plugin is DEFERRED until the dogfood runs to the end — "we will wire up after we have dogfooded to the end." Do not propagate live rules into the shipped manifest piecemeal.

**Open design question for the wire-up step:** a cross-skill rule like `cited-expert-must-be-logged` (shared rule 1 applies to ALL skills, not just gvm-design-system) needs an owning manifest. The only shipped manifest today is `gvm-design-system`'s, scoped to roster validation. The wire-up must decide whether cross-cutting activation/citation rules live in `gvm-design-system`'s manifest (loaded by all skills) or a new top-level/plugin-root manifest. Resolve at propagation time.

**Runtime-constraint finding (2026-05-29, scoping pass — sharpens the question above).** The premise "gvm-design-system's manifest is loaded by all skills" is FALSE. `runtime.py` stage 2 (`resolve_skill_folder(cwd, enabled_roots)`, lines 317–342) loads exactly ONE manifest per hook fire: `skill_folder / "SKILL.rules.toml"`, where `skill_folder` is the enclosing skill folder of the **cwd** at fire time. There is no global / plugin-root manifest mechanism. So a cross-skill rule fires only when cwd sits under the skill whose manifest carries it — gvm-design-system's manifest does NOT apply when cwd is under gvm-build's folder. The question is therefore a hard architectural fork:
  - **Option A — per-skill duplication.** Author the cross-cutting rules into every gvm skill's `SKILL.rules.toml`. Authoring-only (no runtime change), but duplicates one rule set across ~15 manifests → the single-source/DRY violation GVM itself preaches against ([[feedback_single_source_contracts]]); needs a single-source generation mechanism to manage drift.
  - **Option B — runtime global-manifest support.** Extend manifest discovery so the runtime ALSO loads a plugin-root manifest applying to all skills, alongside the per-skill one. Single-source, but a new manifest-discovery CONTRACT — runtime ADR + spec change + tests, not config authoring.
**User decision (2026-05-29):** scope A-vs-B in `/gvm-tech-spec` (did not pre-commit to either). The tech-spec pass produces the ADR + impl-guide chunks; `/gvm-build` then executes them.

**RESOLVED (2026-05-29, /gvm-tech-spec pass).** User chose **Option B (global manifest)**. Scoping finding that decided it: Option B is **not** a novel contract class — it is a sibling of `contract-registry.toml` (ADR-CS-003), which already ships a framework-owned, GVM-home-resident, cross-skill default file loaded at dispatch entry. Cost is one cached read + one composition step; the entire manifest grammar (predicates/events/schema) is reused. Option A (per-skill duplication across ~15 manifests) was rejected as the single-source/DRY violation shared rule 29 + [[feedback_single_source_contracts]] exist to prevent.
- **Written:** `runtime-substrate.md` **ADR-RT-018** (+ paired HTML) — location `~/.claude/gvm/global.rules.toml`, `[[rules]]`-only, discovery after the stage-1.5 enabled_roots gate (surface unchanged), absent-file audited + first-seen stderr (no silent allow), composition = name-override (per-skill wins, audited) + deterministic per-skill-then-global order + `rule_source`-tagged ADR-RT-011 records + ADR-RT-017 promotion guard composes.
- **Written:** `implementation-guide.md` **Phase 41 / Slice K** (MD only — impl-guide.html deferred per the documented 2026-05-22 MD-source-of-truth pattern): P41-C01 discovery walking skeleton (MVP-1) → {P41-C02 composition, P41-C03 default-manifest+CLI} parallel → P41-C04 cross-cutting-rule migration + plugin-wide live verification (integration closure). §3 wiring matrix gained 3 producer rows. Phase number P41 = max-in-use(P40)+1.
- **Migration plan (P41-C04):** split the 8 dogfood rules into cross-cutting (→ shipped default `global.rules.toml`) vs project-local (stay in `gate-enforcement/SKILL.rules.toml`). `cited-expert-must-be-logged` migrates but stays warn until D2 clears.

**TRACEABILITY GATE (user decision 2026-05-29):** this propagation is to be backed by a **formal `GE-NN` requirement**, run through the full pipeline per shared rule 27 — `/gvm-requirements` → `/gvm-test-cases` → `/gvm-tech-spec` coverage re-confirm — **matching the GE-33/GE-34 precedent**. ADR-RT-018 + Phase 41 are the design those steps validate against (the design was authored ahead of the requirement, as the GE-33/34 ADRs were). **`/gvm-build` does NOT pick up Phase 41 until the GE-NN requirement + TC-GE-NN-* test cases exist.** NEXT: run `/gvm-requirements` to add the global-manifest-propagation requirement (Domain: cross-skill enforcement / shared-rule-1 universality).

**Additional gate for THIS rule specifically:** even after the dogfood completes, `cited-expert-must-be-logged` cannot promote to block until D2 clears — a real enabled-root session must emit a CAPTURED `log-expert.py` Bash call producing `pass_kind="active"` (0/3566 such records in the audit on ship date). See `build/handovers/Slice-B-live-rule.md` § D2.

**Owner:** the post-dogfood plugin-wire-up step (not yet scoped). Surface for `/gvm-tech-spec` when that milestone is planned.

---

## P41-C03

### Absent-global-manifest handling deferred from P41-C01 (audit outcome + first-seen stderr + seen-set)
**Written by:** P41-C01 — 2026-05-29 — **[consumed by P41-C03 on 2026-05-30]** (all 4 pieces built: `global-manifest-absent` in KNOWN_OUTCOMES + `_EXIT_0_OUTCOMES`; registry `seen_global_absent` + `mark_global_absent`; dispatch `_maybe_audit_global_absent`, once-per-cwd-root; TC-GE-35-06 absent acceptance. The ~26-test blast radius was handled by an autouse conftest isolation fixture, NOT per-test edits — see `build/handovers/P41-C03.md` Deviation 2. `test_outcomes.py` count now 15.)

**What was deferred and why.** The impl-guide P41-C01 row and ADR-RT-018 §4 specify that an absent global manifest yields an audited `global-manifest-absent` outcome + a first-seen stderr warning (ADR-RT-008c seen-set pattern, once per cwd-root). P41-C01 implemented this, but it broke ~26 existing per-skill dispatch e2e tests and would write a `global-manifest-absent` record + stderr line on **every** real fire — because **C01 lands before C03 ships the default `global.rules.toml`**, so absence is the *universal* state, not "the operator deleted the shipped default." You cannot meaningfully warn "you deleted the default" before a default exists.

**Decision (user, 2026-05-29).** Defer the absent-audit + first-seen-stderr to **P41-C03** (the chunk that ships + bootstraps the default global manifest). In C01, an absent global manifest is **benign and silent** — the global tier contributes no rules, exactly as the absent contract registry is handled silently today (ADR-CS-003; `runtime.dispatch` sets `builder.contracts = None` at stage 0). This is the parallel-site-consistent posture (rule 26). It is **not** a silent-allow ([[feedback_no_silent_allows]]): absence adds zero rules, so per-skill enforcement is unchanged — nothing that was gated becomes ungated. The C01 acceptance test `tests/integration/test_global_rules_dispatch.py::test_absent_global_manifest_is_benign_and_silent` locks in benign-silent absence (no global record, no stderr).

**What P41-C03 must build (the deferred pieces — land them WITH the default-manifest bootstrap so absence becomes operator-caused and meaningful):**
1. Add `"global-manifest-absent"` to `KNOWN_OUTCOMES` (`audit/outcomes.py`) AND to `runtime._EXIT_0_OUTCOMES` (exit-0 outcome; the `_EXIT_0_OUTCOMES <= KNOWN_OUTCOMES` assertion must still hold). Update `tests/unit/test_outcomes.py` member-count (now pins **14** after P41-C02 added `global-rule-overridden`; adding `global-manifest-absent` makes it 15 — rename the `test_known_outcomes_has_exactly_fourteen_members` test accordingly) + exact-set assertions.
2. Add the registry seen-set: a `seen_global_absent: tuple[str, ...]` field on `Registry` (sibling of `seen_outside_roots`; tolerant `doc.get(..., [])` load so no schema-version bump) + a `mark_global_absent(path, *, cwd_root) -> bool` mirroring `mark_outside_root` exactly + validator + `empty()` + empty-doc default. Unit tests: first-seen True→False, tolerant load of a pre-field registry, non-string rejection.
3. In `runtime.dispatch`, when `load_global_rules` returns `None`, call a `_maybe_audit_global_absent(...)` helper (reuse `outside_roots.compute_cwd_root` for the cwd-root key; `registry.mark_global_absent` for first-seen; `build_full_audit_record(outcome="global-manifest-absent", rule=None, result=None)` + `_safe_audit_write`; a `python -m gvm_hooks init`-pointing stderr line on first-seen only). Brooks fault-containment: a seen-set/audit failure must not crash dispatch (per-skill enforcement already ran).
4. Restore the absent-path portion of **TC-GE-35-06** acceptance: with the default shipped then deleted, first fire from a cwd-root → one `global-manifest-absent` record + first-seen stderr; subsequent fires from the same cwd-root silent.

A working reference implementation of all four pieces was written in P41-C01 and reverted in the same chunk (git history on branch `dogfood/P41-C01-global-rules` — the commit reverting the absent-handling) — C03 can lift it largely verbatim, re-attaching it to the default-manifest bootstrap.

**Spec-deviation note.** This defers part of the impl-guide P41-C01 row text to C03. Recorded as a Deviation from Spec in `build/handovers/P41-C01.md`. The impl-guide P41-C01 row should be amended (or a Changelog row added) at the next `/gvm-tech-spec` touch to read "absent → benign-silent (audit + first-seen stderr deferred to P41-C03)."

### `global-rule-overridden` absent from the CLI human-readable totals breakdown
**Written by:** P41-C02 — 2026-05-30 — **[consumed by P41-C03 on 2026-05-30]** (`_format_human` now prints both `global-rule-overridden` and `global-manifest-absent` totals lines. `visibility-emitted`/`visibility-empty` remain JSON-only — left for a dedicated observability pass, noted inline in `_format_human`.)

**What & why.** P41-C02 added the `global-rule-overridden` outcome (an overridden global rule's audited suppression record). The `gvm-hooks status` **human-readable** totals breakdown (`observability/cli.py` ~line 447) hard-codes the outcome rows it prints (pass / warn / block / error / outside-enabled-roots / registered-no-match / explicitly-no-rules) and so does NOT show a count for `global-rule-overridden`. The **`--json` export** (`dict(report.totals)`) DOES include it, so no data is lost — only the human summary omits it. This is the same pre-existing display pattern that already omits `visibility-emitted` / `visibility-empty`, so it is *consistent*, not a regression.

**Decision (user, 2026-05-30 — independent-review Minor-1 triage, rule 25 out-of-spec).** **Defer** to a future observability chunk. C02's spec surface (ADR-RT-018 §5 composition/precedence) does not include CLI display; adding a totals row would expand C02's surface. P41-C03 builds the validate/status CLI surface — natural consumer. If picked up: add a `global-rule-overridden` line to the human totals in `observability/cli.py`, and consider whether `visibility-emitted`/`visibility-empty` should be surfaced in the same pass (the same gap). Low priority — `--json` already carries the count for any operator who needs it.

## P41-C04

### Revisit globalising `expect-parallel-agent-dispatch` once the first-fire-of-batch-exempt refinement ships
**Written by:** P41-C04 — 2026-05-31
**[CLOSED by /gvm-tech-spec on 2026-06-01 — globalisation REJECTED, not deferred. Expert panel (Brooks, Bass et al., Keeling, Fairbanks, Hunt & Thomas) + the live audit log found this note's premise incomplete on two counts. (1) Premise-not-universal: "agent dispatch ought to be parallel" is true only for panel-dispatch skill contracts, not plugin-wide; `/gvm-build`'s solo review loop dispatches single agents BY DESIGN, so a global rule asserts a premise false in most contexts. (2) cwd-scope ≠ running-skill: per ADR-RT-018:787 / dispatch stage 2, `skill_id` is the cwd-enclosing folder, NOT the running skill, and the host payload exposes no running-skill signal — so there is no scope axis meaning "while a panel skill executes," and relocating the rule to the panel skills' own manifests would fire only when their SOURCE is edited, never when they RUN. The "first-fire-of-batch exempt" refinement DID ship (rule-authoring ADR-RA-014, realised as a `vacuous` pass on the session's first Agent fire — no `pass_kind` enum change) but it is NECESSARY-NOT-SUFFICIENT for globalisation. The rule STAYS in `gate-enforcement/SKILL.rules.toml` as a deliberate project-local panel-dispatch opt-in; `gate-enforcement/SKILL.rules.toml` therefore retains this rule PLUS the `output-md-author-attribution` tail-check (it does NOT reduce to the tail-check alone, as this note originally projected). Empirical note: across 414 live `PreToolUse:Agent` records the rule has 0 pass/warn/block — near-dormant; the refinement is correctness-oriented, not noise reduction. Canonical record: rule-authoring ADR-RA-014; runtime-substrate ADR-RT-018 Consequences cross-ref.]**

**What & why.** P41-C04 migrated the cross-cutting subset of the 8 dogfood rules into the shipped default global manifest (7 rules now fire plugin-wide). One rule was deliberately HELD project-local: `expect-parallel-agent-dispatch`. Its INTENT is cross-cutting (panel-dispatch parallelism is a discipline in `/gvm-code-review`, `/gvm-design-review`, `/gvm-doc-review` — Hard Gate 1 in each), so on intent it belongs global. But its predicate warns on ANY `PreToolUse:Agent` that is not part of a `>=2` concurrent batch — so a legitimate SINGLE-agent dispatch (e.g. `/gvm-build`'s own review loop dispatches one review agent) warns. As a GLOBAL rule that would emit warn noise on every single-agent dispatch across EVERY project, diluting the framework's warn signal-to-noise plugin-wide. The rule's own comment (and ADR self-counting note) already records that promotion-to-block needs a "first fire of batch is exempt" extension.

**Decision (user, 2026-05-31 — C04 classification, rule 25).** "Leave it but make a note so we come back to it." Keep `expect-parallel-agent-dispatch` in `gate-enforcement/SKILL.rules.toml` (project-local) for now.

**When to revisit / what the future chunk must build:** once the predicate gains a "first-fire-of-batch exempt" (or equivalent single-dispatch-tolerant) refinement so it no longer warns on legitimate single-agent dispatch, migrate it into the default `global.rules.toml` template (`_global_rules._DEFAULT_GLOBAL_RULES_TEMPLATE`) and remove it from `gate-enforcement/SKILL.rules.toml` (single-source, shared rule 29 — same Move pattern P41-C04 used for the other 6). At that point all 8 dogfood rules (the 7 already-global + this one) are plugin-wide and `gate-enforcement/SKILL.rules.toml` holds only the `output-md-author-attribution` tail-check (which can never be global — ADR-RT-018 §2 `[[rules]]`-only).

## P42-C04

### Reconcile the `xor-one-of` → `at-most-one-of` spec-wording deviation in path-glob-semantics.md
**Written by:** P42-C02 — 2026-06-02
**What & why.** ADR-PG-004 §3 / §7 prescribe a **`xor-one-of`** `CrossAxis` for the both-keys-present guard. P42-C02 implemented a NEW **`at-most-one-of`** kind instead, because the project's existing `xor-one-of` means *exactly one present* (zero raises) and is load-bearing for the fs-glob path-form constraints (`artefact_existence` / `content_shape` / `citation_extraction`, where one form is genuinely required). The arg-match deprecation pair is **optional** — a glob-less rule is the legacy default — so a literal `xor-one-of` would reject every glob-less `paired-file` / `triage-bypass` rule (a large regression). `at-most-one-of` (0 or 1 → pass; 2+ → raise) satisfies the spec's *actual* requirement (§3): a declarative, `reguard`-mirrored both-keys guard. Recorded as a Deviation from Spec in `build/handovers/P42-C02.md` (user-approved 2026-06-02; expert-grounded: Brooks/McConnell/Anderson/Fowler).
**What C04 (doc-supersession) must do:** when superseding `rule-authoring.md` §4.6 and touching `path-glob-semantics.md`, amend ADR-PG-004 §3/§7 wording from "`xor-one-of`" to "`at-most-one-of`" (and add a Changelog row), so the spec matches the shipped mechanism. Cross-ref `_shared.CrossAxis` kind `at-most-one-of`. `[consumed by P42-C04 on 2026-06-02 — ADR-PG-004 §3/§7 + §8 reconciled to `at-most-one-of` with rationale; Changelog row added; verified `_shared._CrossAxisKind` includes `at-most-one-of`]`

### Broaden the deprecated-key detector to fire on the KEY regardless of glob shape
**Written by:** P42-C02 — 2026-06-02
**What & why.** P42-C02 repurposed `detect_stale_paired_globs` + the `init-global` warning surface (`__main__.py`) so the operator guidance is "rename `primary_path_glob` → `primary_arg_glob`" (the silently-dead premise is gone post-ADR-PG-003), rather than the obsolete "add `*/`". BUT the detector's **firing heuristic was left unchanged**: it still fires only on `paired-file` rules whose `primary_path_glob` value is *relative* (first char a literal). Consequences left for C04: (1) a deprecated `primary_path_glob` with an absolute-prefixed value (`*/specs/*.md`) gets NO init-global rename nudge (only the load-time deprecation warning); (2) the `triage-bypass` deprecated key `path_denylist` has NO init-global detector at all. `test_global_stale_glob_warning.py::test_init_global_no_warning_when_glob_is_already_correct` pins the relative-only firing as the current (interim) contract.
**What C04 (ADR-PG-005 detector retirement) must do:** replace `detect_stale_paired_globs` with the general **deprecated-key detector** (`detect_deprecated_keys`, wiring-matrix row at impl-guide §3) that fires on ANY deprecated key (`primary_path_glob`, `path_denylist`) in ANY rule regardless of glob shape, via the module-level deprecated-key map; rewrite `test_global_stale_glob_warning.py` → `test_global_deprecated_key_warning.py` and retire `test_stale_glob_detector.py`'s relative-only assertions; record `_DEPRECATED_PATH_KEY_REMOVAL` in `runtime-substrate.md`. The two predicate-module `DEPRECATED_KEYS` constants (`paired_file.DEPRECATED_KEYS`, `triage_bypass.DEPRECATED_KEYS`) are the single source the new detector's map should derive from (shared rule 29). `[consumed by P42-C04 on 2026-06-02 — `detect_deprecated_keys` aggregates both predicate `DEPRECATED_KEYS` maps via `predicates.REGISTRY` (single-source; deviation from the ADR's literal "module-level constant" — see P42-C04 handover); `test_global_stale_glob_warning.py`→`test_global_deprecated_key_warning.py`, `test_stale_glob_detector.py`→`test_deprecated_key_detector.py`; `_DEPRECATED_PATH_KEY_REMOVAL` recorded in runtime-substrate.md (commit 4a48a41)]`

### `_resolve_source_paths` consolidation onto `_shared.resolve_source_paths`
**Written by:** P42-C03 — 2026-06-02
**What & why.** `_shared.resolve_source_paths` (the path-form resolver) was specced (its own docstring) to be the single home that `content_shape._resolve_source_paths` and `citation_extraction._resolve_source_paths` migrate onto "in P4-C01e" — but that migration never landed; both predicates still carry functionally-identical private copies. P42-C03's pass-2 independent review surfaced this (M-NEW-1/M-NEW-2). C03 corrected the false "migrated in P4-C01e" docstring claim and routed `_shared.resolve_source_paths`'s `path_glob` branch through `_shared.fs_glob` (so the shared helper is fs-glob-consolidated), but did **not** perform the full migration: it is path-*form* resolution (path / path_glob / path_in_payload precedence), broader than C03's fs-glob (ADR-PG-002) scope. **Return-type mismatch to reconcile:** `_shared.resolve_source_paths` returns `tuple[Path, ...]`; the two private copies return `list[Path]`; `artefact_existence` stringifies to `list[str]`. A mechanical lift must reconcile the tuple-vs-list return shape at the call sites (or change the shared helper to `list[Path]`). **Candidate owner:** P42-C04 (doc-supersession + integration closure) or a dedicated cleanup chunk — not blocking; the private copies are correct, just duplicated. `[NOT consumed by P42-C04 on 2026-06-02 — evaluated and deferred: full `_resolve_source_paths` path-*form* migration (path / path_glob / path_in_payload precedence + tuple-vs-list return reconciliation) is broader than ADR-PG-005's detector-retirement scope. Remains OPEN for a dedicated cleanup chunk; note left active.]`

## P7-C10b

### Consumer-block WIRING — basic-polling scope (decided 2026-06-03, after P7-C10a) [consumed by P7-C10b on 2026-06-04]
**Written by:** P7-C10a — 2026-06-03
**Status when written:** P7-C10a (decision core) shipped — `gvm_hooks/consumer_block.py` (commit b009563) + Finding-A fix (commit ff2b438). P7-C10b is the wiring half; the user approved BASIC-polling scope and deferring the busy-producer machinery (Finding C below).

**What P7-C10b must build (four deliverables):**
1. **`config.py` `[contracts]` defaults** (runtime-substrate ADR-RT-008b): add `wait_poll_interval_ms` (250) and `wait_timeout_ms` (30000). Do NOT add `wait_extend_for_busy_producer_ms` yet — it belongs to the deferred busy-producer extension (Finding C). Follow the existing `[drift]`/`[visibility]` sub-config pattern in `config.py` (Mapping field + `_validate_*`).
2. **`_polling.py` — BASIC polling-wait only**: on a `NOT_YET_RUN` (no terminal record yet), re-call `consumer_block.most_recent_tail_check_outcome` on a `wait_poll_interval_ms` cadence until either a terminal outcome appears OR `wait_timeout_ms` elapses (→ first-run tolerance, `tail-check-not-yet-run`). Each poll iteration ALSO does a lock-free existence check of the override store; if a matching override appears mid-wait, consume it + proceed (`proceeding-with-stale-upstream`). **NO busy-producer extension** (that is Finding C / P7-C10c).
3. **Stage-3 wiring into `runtime.dispatch`**: after the registry check (stage 3), call `consumer_block.evaluate(registry, consumer=skill_id, ...)`. If `decision.blocked` → exit 1 with `decision.block_message` + audit the block. For each `PROCEED_STALE_OVERRIDE` decision → `consume_override(...)` AT the proceed point + emit `proceeding-with-stale-upstream`. For `NOT_YET_RUN` → run the `_polling.py` wait then re-decide; on timeout emit `tail-check-not-yet-run` and proceed (first-run tolerance). **GE-N1 carve-out (DR5-C9):** suspend the 200ms p95 budget while the polling-wait is active.
4. **`accept-stale <contract_name>` CLI subcommand**: writes a single-use `AcceptStaleOverride` marker into the override store (exclusive flock + atomic rename, the WRITE counterpart of `consumer_block.consume_override`). Reuse `_paths.default_accept_stale_overrides_path()`.

**Linkage (Finding A/B — already fixed in P7-C10a):** the producer↔consumer linkage is `skill_id == producer` AND `context.tail_check_name == contract.name` (NOT `rule_name`, which is `None` on producer tail-check records). `consumer_block.most_recent_tail_check_outcome` already implements this; spec §4.2 step 2 corrected.

**Lock-ordering (runtime-substrate ADR-RT-006):** the order is contract-registry → registry → audit. `consumer_block.most_recent_tail_check_outcome` takes the audit shared lock (released before yielding). `consume_override` takes the override-store exclusive lock — which is NOT one of the three ordered resources, so the wiring MUST ensure the consume is not nested inside a registry/audit lock window (ADR-CS-004 holds none during the lock-free existence check). `contracts.load` (registry shared lock) happens at stage 3 before the audit query.

**Hard Gate 8 APPLIES to P7-C10b** (unlike the P7-C10a library exemption): the `accept-stale` CLI is a user-facing surface — the chunk owes a smoke that invokes `python -m gvm_hooks accept-stale <contract>` and asserts the override marker is written.

### Finding C — busy-producer extension DEFERRED (producer_session_started does not exist) [consumed by P7-C10c on 2026-06-05]
**Written by:** P7-C10a — 2026-06-03
**Consumed by P7-C10c (2026-06-05):** producer-side emission shipped as `runtime` Stage 4.6 (`_maybe_emit_producer_session_started`, gated on registry-producer membership, once-per-session via `_session_marker` sentinel); the `producer-session-started` outcome is registered in `KNOWN_OUTCOMES`; the consumer extends its deadline once via `wait_extend_for_busy_producer_ms` (`_polling.PollOutcome.TIMEOUT_BUSY`). NEW deferral surfaced: the sessions-orphan sweep (ADR-CS-007 decision 3) rides with the not-yet-built `baselines clean --older-than` CLI cleaner — add `sessions/*.started` pruning alongside `baselines/*.json` when that operator cleaner is built (symmetric with the already-deferred baselines orphan-pruning; the Stop cleanup handles the normal per-session case).
**What & why.** ADR-CS-004 step 5.3 (DR5-I12) specifies a busy-producer distinction: the consumer's polling-wait should EXTEND its deadline by `wait_extend_for_busy_producer_ms` when a `producer_session_started` audit record (carrying `predicate_context.producer_session_started = true`) is present but no terminal tail-check has appeared yet. **No code emits `producer_session_started`** — grep of `src/gvm_hooks/*.py` finds zero emission sites. Building the busy-producer extension therefore requires ALSO adding producer-side `producer_session_started` emission to the runtime/host-adapter (at the first hook fire of every producing skill's session). The user (2026-06-03) approved building P7-C10b as basic-polling WITHOUT this, and deferring the busy-producer extension + the `producer_session_started` emission + the `wait_extend_for_busy_producer_ms` config key to a follow-on chunk (**P7-C10c**). Basic-polling preserves correctness (first-run tolerance after `wait_timeout_ms`); it only loses the producer-busy deadline extension, which degrades to "consumer may time out to first-run tolerance while a slow producer is still mid-session" — acceptable for the first wiring increment.

## P7-C03

### Cross-directory / prefix-transformed companion derivation — surfaced requirement
**Written by:** P7-C03 — 2026-06-04
**Status when written:** P7-C03 (framework self-dogfood `pytest-after-source-edit` rules) shipped — `SKILL.rules.toml` two warn-mode tool-sequence rules + `tests/unit/test_self_dogfood_manifest.py` (commits e8e89ba Red → 1438265 Green → a653f69 review fixes). Review converged `pass_log [(1,3),(2,0)]`.

**What & why (surfaced requirement, NOT yet promoted).** The strongest form of the framework's §5 Test Co-location discipline — *every `src/gvm_hooks/<X>.py` must be paired with `tests/unit/test_<X>.py`* (exact file pairing) — is **not expressible by any shipped predicate**:
- **`paired-file`** derives the companion by literal suffix-swap only: `expected_pair = primary_path[:-len(primary_suffix)] + pair_suffix` (`predicates/paired_file.py:250`). It preserves the stem AND the directory. Test co-location needs to change the directory (`src/gvm_hooks/` → `tests/unit/`) AND add a `test_` basename prefix — neither is a suffix swap.
- **`tool-sequence`** constrains the expected side only by tool-name and an optional Bash *command* regex (`expected_command_match.command_regex`); it has **no expected-side path filter** and no back-reference from the trigger path to the expected path (`predicates/tool_sequence.py` SCHEMA — `optional_keys = {expected_tool, after_arg_match, expected_command_match}`).

P7-C03 therefore shipped the zero-new-code `pytest-after-source-edit` form (after a `src/gvm_hooks/*.py` Write/Edit, expect a Bash `pytest` within 50 calls), which captures the TDD-discipline core ("don't touch source without exercising the suite") but **not** exact per-module pairing.

**The capability gap (what a future chunk would build).** Either:
1. **`paired-file` companion path-template** — an optional `pair_path_template` deriving the companion from the primary via a named-capture regex substitution, e.g. `^(?P<root>.*/)src/gvm_hooks/(?P<mod>.+)\.py$` → `\g<root>tests/unit/test_\g<mod>.py`. Cleanest fit — `paired-file` is already the companion-file predicate; the gap is purely its suffix-swap-only derivation. Must carry a byte-for-byte regression guard for the existing suffix-swap behaviour and re-use `_shared.arg_match` for the anchor semantics. OR
2. **`tool-sequence` expected-arg path filter + back-reference** — add `expected_arg_match.path_regex` (symmetric to `after_arg_match`) plus a `{stem}`-style back-reference binding the expected path to the trigger path. Broader change; affects every tool-sequence rule.

**Triage status:** open — awaiting promotion to `requirements/requirements.md` at the next BUILD SUMMARY / triage checkpoint per shared rule 27. Candidate owner: a dedicated predicate-enhancement chunk (NOT lifted here — out of P7-C03's zero-new-code slice scope; user chose the expressible form on 2026-06-04). Recorded as a deliberate capability gap, not a silent omission.

## dogfood-2026-06-05

### Re-home the Read-anchored shared-rule-1 proxy into grounding pipeline skills
**Written by:** live-enforcement dogfood — 2026-06-05
**Status when written:** `log-expert-after-expert-reference-read` REMOVED from the global manifest template (`_global_rules.py`) and from the installed `~/.claude/gvm/global.rules.toml` (re-synced via the new `init-global --force`). Migration test updated (5 migrated + panic = 6 global). The citation-level sibling `cited-expert-must-be-logged` remains and carries shared rule 1 globally.

**What & why.** Turning live enforcement on surfaced that the Read-anchored variant false-fired on every Stop of a NON-pipeline session: its anchor is a bare `Read` of an expert-reference file, which cannot distinguish *grounding* (owes a `log-expert.py` call) from *inspection* (does not). At global scope it therefore flagged ordinary build/debug sessions — including gate-enforcement's own — as activation-logging violations. Worse, a single early unsatisfied Read re-warned on every subsequent Stop for the rest of the session (the unsatisfied anchor never leaves the scan window). Removing it from global is correct: the citation rule covers the real failure (cite an expert without logging) and self-limits to genuine grounding outputs.

**The gap left.** The Read proxy uniquely caught one case the citation rule misses: an expert-grounded output that does NOT emit a `| Name | *Work* |` panel table (e.g. prose-only grounding). To restore that coverage WITHOUT the false-positive, the rule must fire only where the session is known to be grounding — i.e. inside the grounding pipeline skills' own `SKILL.rules.toml` manifests (`gvm-doc-write`, `gvm-code-review`, `gvm-design-review`, `gvm-doc-review`, `gvm-requirements`, …). None of those ships a manifest today. It must NOT return to global, and must NOT land in any project that also runs non-grounding sessions (gate-enforcement included — it is a skill dir, so a project-local copy would re-introduce exactly this false positive on build sessions).

**Triage status:** open — candidate owner: a chunk that introduces per-skill `SKILL.rules.toml` manifests for the grounding pipeline skills. Recorded as a deliberate, scoped coverage trade-off (kill a cross-session false positive now; restore the edge-case coverage when there is a manifest with the right jurisdiction), not a silent omission.
