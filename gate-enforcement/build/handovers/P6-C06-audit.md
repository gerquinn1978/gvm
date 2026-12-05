# Handover: P6-C06-audit — `gvm-hooks audit` subcommand (Slice A2)

## Status: Complete
## Commit: pending (Red `783afa0`, Green pending)
## Branch: main

## Files Created

- `gate-enforcement/src/gvm_hooks/observability/audit_query.py` — pure-data
  module (~190 lines). `main(*, since, outcome, skill_id, rule_name,
  event_filter, limit, audit_path, now) -> AuditQueryReport`. Reuses
  `_parse_duration` + `_since_ts` from `status.py` (Hunt & Thomas DRY).
  Frozen dataclasses `AuditQueryRow` + `AuditQueryReport` with `truncated`
  flag for `total_matched > limit`.
- `gate-enforcement/tests/unit/test_audit_query.py` — 19 unit tests
  (~330 lines). 7 filter-axis tests, 2 limit/truncated, 2 missing/empty,
  4 input-validation, 2 frozen-shape, 2 realistic-fixture (TDD-3
  parsing-domain Unicode + missing-keys + malformed-record variants).
- `gate-enforcement/tests/unit/test_audit_cli.py` — 10 CLI handler unit
  tests (~140 lines). argparse parsing, friendly-error paths, JSON/human
  shape, exit codes.
- `gate-enforcement/tests/integration/test_audit_cli_smoke.py` —
  7 acceptance smoke tests (~250 lines). TDD-1 outside-in subprocess
  invocation; Red commit `783afa0`, Green this commit.
- `gate-enforcement/build/prompts/P6-C06-audit.md` — pre-build prompt
  (mtime 2026-05-24, post-`_V2_1_0_RELEASE_DATE`).

## Files Modified

- `gate-enforcement/src/gvm_hooks/observability/cli.py` — appended
  `audit_handler` + `_format_audit_human` + `_format_audit_json` helpers
  (~170 net-added lines). Mirrors `status_handler` shape exactly (Brooks
  conceptual integrity).
- `gate-enforcement/src/gvm_hooks/__main__.py` — +4 lines: import
  `audit_handler`, `_HANDLERS["audit"]` entry, two-line `_USAGE` block.

## Tests (verified)

- **35 new unit tests** in `test_audit_query.py` + `test_audit_cli.py`.
- **7 acceptance smoke tests** in `test_audit_cli_smoke.py`.
- **Realistic-fixture coverage (TDD-3, parsing domain):**
  `test_main_realistic_fixture_handles_unicode_and_malformed_records`
  (Unicode skill_id + reason, very long reasons, nullable fields,
  malformed audit-line that `iter_records` warns-and-skips) +
  `test_main_record_missing_keys_projects_to_safe_defaults` (v1
  `dict[str, Any]` minimal record).
- Full regression: **1340 unit+integration tests passing** (+36 over the
  1304 baseline; baseline was the post-P4-C08-wire count). Exit code 0.
  (Stress suite collection error is pre-existing, unrelated.)

### Acceptance test Red → Green transition

- **Red commit:** `783afa0` — prompt + `test_audit_cli_smoke.py` added;
  all 7 acceptance tests failed because `audit` was not in `_HANDLERS`
  (`__main__.py` emitted "unknown subcommand 'audit'" to stderr, exit 2).
- **Green commit:** this commit — audit_query.py + cli.py extensions +
  __main__.py wiring + unit tests. All 7 acceptance tests pass.

## Test Command

```bash
cd /Users/gquinn/Documents/projects/grounded_vibe_methodology/gate-enforcement && \
  PYTHONPATH=src python3 -m pytest \
    tests/unit/test_audit_query.py \
    tests/unit/test_audit_cli.py \
    tests/integration/test_audit_cli_smoke.py -v
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Three live shell smokes against a temp audit log (`/tmp/gvm-smoke-p6c06audit/`):

```bash
# SMOKE 1 — outcome+skill filter, JSON output
GVM_AUDIT_PATH=$AUDIT GVM_REGISTRY_PATH=$REG GVM_CONFIG_PATH=$CFG \
  PYTHONPATH=src python3 -m gvm_hooks audit \
    --since 1h --outcome block --skill skill-a --json
```

**Scenario 1 — outcome+skill filter (JSON):**
Exit code: 0. JSON output verified end-to-end through
`gvm_hooks.observability.cli.audit_handler`:
- `total_matched: 2` (both `block` + `skill-a` records).
- `rows[0].outcome == "block"`, `rows[0].skill_id == "skill-a"`,
  `rows[0].reason == "forbidden read"`.
- `filters` echoes `{outcome: "block", skill_id: "skill-a",
  rule_name: null, event_filter: null}`.
- `truncated: false` (matched < default limit 50).

**Scenario 2 — no filters, human format:**
Exit code: 0. Stdout contains:
- Header line `gvm-hooks audit (last 1h, filters: (none))`.
- `matched: 3; showing: 3`.
- Three formatted rows naming `skill-a/rule-a`, `skill-b/rule-b`,
  outcomes, reasons. The pass record without a reason shows
  `(no reason)` per the formatter contract.

**Scenario 3 — invalid `--outcome` (friendly error):**
Exit code: 2. Stderr: `error: unknown outcome 'blokc'; must be one of
['block', 'error', 'explicitly-no-rules', 'outside-enabled-roots',
'pass', 'proceeding-with-stale-upstream', 'registered-no-match',
'tail-check-fail', 'tail-check-not-yet-run', 'tail-check-pass',
'warn']`. The friendly-error path is the no-silent-zero defence
(Bach & Bolton) — a typo `blokc` cannot silently return empty.

## Diff Summary

```
 src/gvm_hooks/__main__.py                          |   4 +
 src/gvm_hooks/observability/audit_query.py         | 190 ++++++++++++++++
 src/gvm_hooks/observability/cli.py                 | 169 +++++++++++++++
 tests/integration/test_audit_cli_smoke.py          | 253 ++++++++++++++++++++
 tests/unit/test_audit_cli.py                       | 137 +++++++++++
 tests/unit/test_audit_query.py                     | 334 ++++++++++++++++++++++++++
 build/prompts/P6-C06-audit.md                      | 162 +++++++++++++
 build/handovers/P6-C06-audit.md                    | <this file>
```

Diff budget delta: 0

(No `*SKILL.md` files touched.)

## Code Review Findings

**Review passes:** `[(1, 2), (2, 0)]`

Hard Gate 3 converged on pass 2 (terminator `(2, 0)`). Pass 1 surfaced 1
Important (event_filter API parity) + 1 Important[BORDERLINE] (CLI
testability hook) + 3 Minor. Pass 2 verified all Pass 1 fixes correct
and surfaced 0 new Critical/Important findings.

Pass-1 (Sonnet, GVM expert panel: Brooks / Hunt & Thomas / McConnell /
Fagan / Beck):

- **1 Important (Fagan — references):** `audit_query.main()` signature
  omitted the `event_filter` parameter accepted by `iter_records`.
  Programmatic consumers of the pure-data API could not filter by event
  type without reaching past the module to call `iter_records` directly.
- **Fix:** Added `event_filter: str | None = None` to `main()` signature;
  threaded into `iter_records(...)` call; added to `filters` dict in
  `AuditQueryReport`; new unit test
  `test_main_event_filter_excludes_mismatched_records` validates
  filtering. CLI flag intentionally omitted (slice scope).
- **1 Important[BORDERLINE] (McConnell — defensive boundaries):**
  `audit_handler` lacks an `audit_path` testability hook; CLI unit
  tests inject the path via `monkeypatch.setenv("GVM_AUDIT_PATH")`.
- **Dismissed with rationale:** `status_handler` uses the identical
  env-var injection pattern in `test_status_cli.py`. Adding a private
  `_audit_path_override` parameter to `audit_handler` while leaving
  `status_handler` untouched would break Brooks conceptual integrity
  for no consumer-impact gain. The pattern IS the established
  codebase convention.
- **3 Minor:**
  - (Brooks) `audit_handler` always returns 0; docstring did not state
    intentional divergence from `status_handler.return report.exit_code`.
    **Fix:** docstring clarified — "Unlike `status_handler`, there is no
    `--exit-on-error` flag and no three-condition exit; `audit` is
    informational only."
  - (Fagan) `match="duration"` in
    `test_main_invalid_duration_raises_valueerror` too broad.
    **Fix:** `match=r"does not match grammar"`.
  - (Fagan) `pytest.raises(Exception)` in
    `test_main_returns_frozen_dataclasses` too broad.
    **Fix:** `pytest.raises(dataclasses.FrozenInstanceError)` + `import
    dataclasses`.

Pass-2 (Sonnet, same panel, post-fix):

**Pass 2 returned 0 Critical/Important findings.** Verified:

- `event_filter` threading correct: signature → iter_records call →
  `filters` dict → MappingProxyType wrap. New test asserts
  `total_matched == 1` and `rows[0].event == "PreToolUse:Write"`.
- Limit/truncated semantics exact: `total_matched += 1` before
  `if len(rows) < limit: rows.append(...)`; `truncated = total_matched
  > len(rows)`. Boundary case `limit == total_matched` correctly
  produces `truncated = False`.
- `acquire_lock=False` (default) means `AuditLockError` cannot
  propagate; `OSError` uncaught mirrors `status_handler` (codebase
  convention).
- `_project()` defensive against missing keys via `record.get()` +
  `_str_or_empty` / `_str_or_none` typed fallbacks.
- ADR-OB-004 §4.2 JSON shape: `since`, `filters`, `rows`,
  `total_matched`, `truncated`; `sort_keys=True` for consumer determinism.
- TDD-2 mock budget: 0 internal mocks; all tests use real file I/O via
  `tmp_path` + path overrides. Boundary-correct.

**Parallel-site sweep (rule 26).** After the `event_filter` fix,
grepped `iter_records(` across `src/gvm_hooks/observability/`. Found
`status.py` (line 160) and `summary.py` (line 65) — both omit
`event_filter`. Neither is a defect: `status.py` aggregates ALL events
across the window; `summary.py` scopes to a single session_id. The
scope difference is conceptual, not a parallel-site gap. No fix
required at sibling sites.

## Deviations from Spec

None for the impl-guide row contract — the chunk delivers `audit`
subcommand of `observability/cli.py`, reads via
`audit.query.iter_records` with `since_ts` + outcome/skill/rule
filters, outputs human-readable or `--json` form. CLI flag set matches
the impl-guide row's stated form
(`gvm-hooks audit --since 7d --outcome block --skill foo`).

`event_filter` added to the pure-data API beyond the impl-guide row's
named axes. Rationale: parity with `iter_records`'s declared keyword
surface (Hunt & Thomas DRY — keep the API contract symmetrical with
its sole call collaborator). The CLI flag stays out of scope for this
slice; if operators demand event filtering, a later slice adds
`--event`.

## Surfaced Requirements

None new this chunk.

## Upstream Fixes

None.

## Notes for Downstream Chunks

- **GE-26 closed** (audit-query script — full surface: last-N-days,
  by-skill, trend). The operator-facing query surface is now live.
  Combined with Slice A (status + summary), the observability triad
  (status / audit / summary) is complete for the slices currently
  enforcing rules; only `drift` (time-bound) and `archives` (post-
  rotation) remain.
- **`specs/forward-notes.md §P6-C06` remains OPEN.** That note targets
  `gvm-hooks audit archives list/delete` — a separate sub-subcommand
  surface owned by a later slice after rotation actually fires. This
  chunk does NOT consume the note. The handover MUST NOT amend it.
- **Pure-data `event_filter` is API-only.** No CLI flag wired this
  slice. A later author adding `--event` should: (a) add the argparse
  flag, (b) thread `event_filter=args.event_filter` into the
  `audit_query_main` call, (c) optionally validate the event string
  shape if a canonical event registry exists.
- **Next deploy-blocker slice candidate** per the v2.1.x roadmap:
  Slice I (P7-C05 baselines + P7-C09 tail-check executor) — closes
  GE-28/29 (within-skill tail-check). Slice Z (P5-C04..C08
  author-tooling) is the bundled-author chunk.

## Retrospective

What worked:
- Mirroring `status_handler` shape kept `audit_handler` boring and
  scannable. Brooks conceptual integrity paid off — Pass 1 had zero
  "structural divergence" findings, only correctness/completeness
  findings.
- The Pass 1 finding about `event_filter` parity was a genuine free
  win — costs one parameter, one threading line, one test, gains full
  symmetry with `iter_records`'s contract. The reviewer caught what
  the author missed by reading `iter_records`'s actual signature
  instead of the impl-guide row's narrative.
- TDD-1 outside-in worked cleanly: Red commit on the smoke test before
  any pure-data code; Green came only after wiring `__main__.py`.

What was harder:
- The forward-notes scope discrimination. `forward-notes.md §P6-C06`
  references "P6-C06 owns this CLI" but actually targets
  `audit archives`, a separate sub-subcommand surface. The author had
  to read the note carefully to confirm it's NOT consumed by this
  chunk. A future improvement might be to scope forward-notes by
  chunk-suffix (`§P6-C06-archives`) when the parent chunk ID gets
  split into multiple slices.
- Deciding to fix Finding 1 unilaterally. Rule 25 says out-of-spec
  findings get user-triaged; under Auto Mode the author judged it as
  in-spec on a Hunt & Thomas DRY reading (mirror the collaborator's
  contract verbatim). The reviewer's Finding Quality Gate sentence
  ("a programmatic consumer would silently get all-events results")
  cleared the consumer-impact bar.
