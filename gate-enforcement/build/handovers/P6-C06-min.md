# Handover: P6-C06-min — `status` subcommand CLI wrapper

## Status: Complete
## Commit: 6aadbf4 (Green); d770ce7 (Red acceptance test)
## Branch: main

## Files Created

- `src/gvm_hooks/observability/cli.py` (~175 lines) — `status_handler(argv)`, `_format_human`, `_format_json`
- `tests/integration/test_status_smoke.py` (~270 lines) — 7 Hard Gate 8 acceptance smoke tests

## Files Modified

- `src/gvm_hooks/__main__.py` — registered `"status": status_handler` in `_HANDLERS`; added `status` line to `_USAGE`
- `src/gvm_hooks/observability/status.py` — **Upstream Fix (rule 17)**: added `ErrorRecordSummary` dataclass + `StatusReport.error_records: tuple[ErrorRecordSummary, ...]`; introduced `_aggregate()` single-pass helper that returns `(totals, error_records)`; kept `_aggregate_totals()` as a backwards-compat wrapper

## Tests (verified)

- **Count:** 40 tests (33 unit `test_status_cli.py` + 7 integration smoke `test_status_smoke.py`)
- **Verified exit code:** 0
- **Test command:** `PYTHONPATH=src python -m pytest tests/integration/test_status_smoke.py tests/unit/test_status_cli.py`
- **Parsed output:** `40 passed, 1 warning`
- **Full suite:** 549/549 (excluding stress)

**Acceptance test Red commit:** `d770ce7` — committed against the chunk's deliverable; exit 2 (unknown subcommand) on `python -m gvm_hooks status`.
**Acceptance test Green commit:** `6aadbf4` — same test now passes end-to-end via subprocess.

## Test Command

`PYTHONPATH=src python -m pytest tests/integration/test_status_smoke.py tests/unit/test_status_cli.py -v`

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

**Smoke command:** `subprocess.run([sys.executable, "-m", "gvm_hooks", "status", "--since=1h", "--exit-on-error"], env={...GVM_AUDIT_PATH, GVM_REGISTRY_PATH, GVM_CONFIG_PATH...})` in `tests/integration/test_status_smoke.py::test_status_subcommand_end_to_end_TC_GE_N11_01`.

**Exit code:** 0 (the acceptance test's outer pytest run; the subprocess returned 1 as asserted for the error-in-window scenario).

**Structural assertions verified:**
- TC-GE-N11-01: `returncode == 1` AND `b"error" in stdout` AND `b"manifest corrupt at line 7" in stdout` AND `b"pass" in stdout`
- TC-GE-N11-02: `returncode == 1` AND `b"blocked-skill" in stdout` AND `blocked_folder.as_posix().encode() in stdout`
- TC-GE-N11-03: `returncode == 0` AND `b"BLOCKED" not in stdout`
- TC-GE-N11-04: `returncode == 1` AND missing root path in stdout
- `--json`: returncode 0; JSON parseable; required keys (`since`, `totals`, `blocked_skills`, `enabled_roots_missing`, `hash_drift_skills`, `error_records`, `exit_code`) present
- Bad duration: exit 2 + stderr contains `b"duration"`
- Unknown flag: exit 2 + stderr contains `b"usage"` or `b"unrecognized"`

**Live dogfood:** `python -m gvm_hooks status --since=24h` against the user's real `~/.claude/gvm/hook-audit.jsonl` returned a full report showing 897 records / 1 pass / 1 block / 895 errors / 406 outside-enabled-roots / 412 registered-no-match — the framework's primary diagnostic surface is now usable end-to-end.

## Diff Summary

`git diff --stat HEAD~2..HEAD`:
```
 src/gvm_hooks/__main__.py                        |   3 +-
 src/gvm_hooks/observability/cli.py               | 184 +++++++++++++++++++++++
 src/gvm_hooks/observability/status.py            |  49 ++++++-
 tests/integration/test_status_smoke.py           | 264 +++++++++++++++++++++++++++++
 build/prompts/P6-C06-min.md                      | 153 +++++++++++++++++
 5 files changed, 651 insertions(+), 2 deletions(-)
```

Diff budget delta: 0

## Code Review Findings

**Review passes:** `[(1, 2), (2, 0)]` — converged.

### Pass 1 findings (2 Important + 1 Minor — all fixed)

- **I-1** (`test_status_smoke.py:test_status_subcommand_clean_exits_zero_TC_GE_N11_03`) — Tautological negative assertion. The disjunction `b"BLOCKED state" not in stdout OR b"BLOCKED state (missing both files): 0" in stdout` would pass even if the formatter regressed to emit a zero-count BLOCKED line. Identified by Beck (TDD discipline) + Fagan (defect-class checklist: test that doesn't catch the contract it claims to enforce). Fixed: replaced with `b"BLOCKED" not in result.stdout` matching TC-GE-N11-03 verbatim.
- **I-2** (`test_status_smoke.py:test_status_subcommand_unknown_flag`) — Test asserted exit 2 but never inspected stderr; a silent-exit-2 regression would pass. Identified by McConnell defensive-test-at-boundary. Fixed: added stderr assertion.
- **M-1** (`cli.py:status_handler` SystemExit branch) — `int(exc.code)` could theoretically raise on a string code from a future argparse. Fixed with explicit `isinstance(code, int)` branching covering int / None / other.

### Pass 2 (0 Critical/Important — convergence)

Fresh-eyes pass verified all fixes landed. Reviewed exit-code disjointness (argparse 0/2 vs data-driven 0/1 vs duration ValueError → 2 — three surfaces correctly partitioned), env-var plumbing (`_paths.default_*()` reads `GVM_AUDIT_PATH` etc., handler passes nothing → defaults invoked), JSON shape vs §5.3 (all keys + sort_keys for stable diffs). No new findings.

### Parallel-site sweep (shared rule 26)

- I-1's tautological-disjunction pattern: grepped `tests/` for `not in result.stdout or .* in result.stdout` — no sibling sites.
- I-2's missing-stderr-assertion-on-exit-2 pattern: grepped `tests/` for `returncode == 2` lacking `stderr` assertions — only `test_status_subcommand_bad_duration` had it and was already asserting stderr correctly. No fixes needed.

## Deviations from Spec

None on contract. The `status.py` extension (adding `error_records` field) is documented as an Upstream Fix per rule 17; the v2-style backward-compat wrapper `_aggregate_totals` preserves the original P6-C05 surface for downstream consumers.

## Surfaced Requirements

None new.

The two open Surfaced Requirements from P6-C05 carry forward:
1. **Impl-guide drift on condition (a) outcome set** — open; still awaiting triage.
2. **Relative-path resolution in `enabled_roots`** — open; still awaiting triage.

## Upstream Fixes

**Modified P6-C05's `status.py`** to add `ErrorRecordSummary` dataclass and `StatusReport.error_records` field. Single-pass `_aggregate()` helper introduced; `_aggregate_totals()` kept as backwards-compat wrapper so the 33 P6-C05 unit tests remain unchanged. All P6-C05 tests re-run and passing (33/33). Rationale: TC-GE-N11-01's "stdout MUST contain the offending record's reason field" required the CLI to access error-record reasons; carrying them in `StatusReport` was structurally cleaner than re-querying the audit log in the handler.

## Notes for Downstream Chunks

**For P6-C05b (end-of-run summary on Stop):**
- `_aggregate()` is a useful pattern (single-pass over `iter_records`). For per-session summary, you'll want a similar helper that takes `session_id` and partitions by `pass_kind` per observability §5.4.
- The `StatusReport.error_records` shape gives a reference for how to surface failure-context summaries — `summary.py` may want an equivalent `ErrorRecordSummary`-like type for its stderr block.

**For P6-C06-audit (Slice A2):**
- The `cli.py` module already exists. Add `audit_handler(argv: list[str]) -> int` alongside `status_handler` and a single argparse subparser-or-sub-handler block.
- The handler should call into `audit.query.iter_records` with `--since DUR` (reuse `status._parse_duration`) and `--outcome` / `--skill` filters.

**For any future CLI subcommand:**
- Follow the manual-dispatch convention in `__main__.py` — register in `_HANDLERS`, update `_USAGE`, put argparse inside the handler. Pattern is consistent across `_cmd_*` and `status_handler`.

## Retrospective

**What went well:**
- TDD-1 RED-commit-first discipline produced a structurally honest audit trail. The Red SHA (`d770ce7`) literally proves the user-facing surface didn't exist; the Green SHA (`6aadbf4`) proves the chunk delivered it. This is the kind of evidence Beck Red-Green-Refactor + Fagan author preparation are designed to produce.
- The integration smoke test caught a real wall-clock timing bug (hardcoded `ts="2026-05-15T12:00:00Z"` fell outside `--since=1h` from the subprocess's real-time `now()`) — the kind of bug a unit test with injected `now=` would have missed entirely. Outside-in acceptance testing earned its keep.
- Live dogfood at the end was the proof of conceptual integrity (Brooks): the user's real audit log produced a usable report on first invocation. 895 error records surfaced — a diagnostic signal that previously required hand-grepping JSONL.

**What was harder than expected:**
- Pass 1's I-1 (tautological negative assertion) was a Fagan defect-class instance — a test that LOOKS like it enforces the negative contract but doesn't. The fix was trivial; the lesson is that negative-case assertions deserve extra scrutiny because they're easy to write in a form that always-passes.

**Lessons:**
- For acceptance tests that subprocess into the CLI, wall-clock-relative fixture data is the right default. Hardcoded timestamps in subprocess tests are a TDD-3 realistic-fixture-variant trap waiting to happen.
- Upstream fixes (rule 17) work cleanly when the modified module exposes BOTH the old and new surface — the backwards-compat wrapper for `_aggregate_totals` cost 3 lines and zero downstream churn.
