# Build Prompt: P6-C06-audit — `gvm-hooks audit` subcommand (Slice A2)

## Chunk Summary

Ship the `audit` subcommand of `gvm-hooks`, closing the GE-26 audit-query gap. Operators run `gvm-hooks audit --since 7d --outcome block --skill foo` to query the audit log. Two modules per the impl-guide §3 wiring matrix:

1. `observability/audit_query.py` — pure-data logic. `main(since, outcome, skill_id, rule_name, limit) -> AuditQueryReport`. Reads via `audit.query.iter_records` with applied filters.
2. `observability/cli.py::audit_handler` — argparse + formatting. Mirrors `status_handler` shape (Brooks conceptual integrity).

Wire into `__main__.py` `_HANDLERS` dict next to `status`. Reuse `observability.status._parse_duration` for the `--since DUR` grammar (`<int>(s|m|h|d)`).

Scope is the **query subcommand only**. `audit grep`, `audit archives list/delete`, `audit tail` (as a nested sub-subcommand) are OUT of scope — they belong to later slices and are noted in `specs/forward-notes.md §P6-C06` (which remains open).

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | conceptual integrity | `audit_handler` mirrors `status_handler` shape exactly: argparse → call pure `main()` → format → return exit code. No novel CLI architecture. |
| Beck | TDD-1 outside-in | Acceptance smoke FIRST: `tests/integration/test_audit_cli_smoke.py` invokes `python -m gvm_hooks audit --since 1h --outcome block` against a seeded audit log and asserts the filter applies. Red proves the subcommand does not yet exist; Green proves end-to-end wiring. |
| Fagan | author preparation | Pre-flight defect-class checklist: argparse `--since`/`--outcome`/`--skill`/`--rule`/`--limit`/`--json` parity with the impl-guide row's stated flags; `outcome` value validated against `KNOWN_OUTCOMES` (cross-cutting §4.4) before invocation. |
| Hunt & Thomas | DRY | Reuse `_parse_duration` from `status.py` — do NOT re-implement; import directly. Same wall-clock seek path. |
| McConnell | defensive programming | A missing audit log is "no records yet", not a fault (mirrors `iter_records` contract). A malformed `--outcome` value gets a friendly error (exit 2), not a silent zero-result set. |

Tier 3 stack: Python 3.12 (argparse, dataclasses).

## Git Strategy

Current branch (`main`). Small wire chunk — single feature, two modules + test files.

## Dependencies (completed chunks)

- **P6-C05** (done — `6aadbf4`). Provides `observability/status.py::_parse_duration` (the DUR grammar). Provides the `cli.py` module + `status_handler` template.
- **P6-C05b** (done). Provides `observability/summary.py`.
- **P6-C06-min** (done — `6aadbf4`). Provides the `__main__.py` `_HANDLERS` dispatch and the `cli.py::status_handler` shape to mirror.
- **P3-C04b** (done). Provides `audit.query.iter_records` with `since_ts` + `outcome` + `skill_id` + `rule_name` filters already in-stream.

All four handovers exist. No spec-mtime divergence: the impl-guide row for P6-C06-audit landed in R13 (2026-05-15); observability §4–§5 untouched since.

## Deliverables

1. **`tests/integration/test_audit_cli_smoke.py`** (NEW, ~200 lines) — TDD-1 outside-in acceptance test. Subprocess-invokes `python -m gvm_hooks audit ...` against a seeded audit log; asserts filter application + JSON shape + exit codes.
2. **`src/gvm_hooks/observability/audit_query.py`** (NEW, ~150 lines) — pure data logic:
   - `@dataclass(frozen=True) class AuditQueryRow` — projected record summary (skill_id, rule_name, ts, outcome, reason, event)
   - `@dataclass(frozen=True) class AuditQueryReport` — `since`, `filters` dict, `rows: tuple[AuditQueryRow, ...]`, `total_matched: int`, `truncated: bool`
   - `def main(*, since: str, outcome: str | None, skill_id: str | None, rule_name: str | None, limit: int, audit_path: Path | None = None) -> AuditQueryReport`
   - Reuses `_parse_duration` from `status.py`
   - Computes `since_ts` from wall-clock now − parsed seconds (mirrors `status.py::main`)
   - Calls `iter_records(audit_path, since_ts=since_ts, outcome=outcome, skill_id=skill_id, rule_name=rule_name)`, projects each record to `AuditQueryRow`, caps at `limit`, sets `truncated=True` if cap hit
3. **`src/gvm_hooks/observability/cli.py`** (MODIFIED, +~120 lines) — append `audit_handler(argv)` mirroring `status_handler`:
   - argparse: `--since` (default `24h`), `--outcome`, `--skill`, `--rule`, `--limit` (default 50), `--json`
   - Validates `--outcome` against `KNOWN_OUTCOMES` if provided
   - Calls `audit_query.main(...)`; catches `ValueError` from `_parse_duration` → exit 2
   - Adds `_format_audit_human(report)` and `_format_audit_json(report)` helpers
4. **`src/gvm_hooks/__main__.py`** (MODIFIED, +2 lines) — import `audit_handler`; add `"audit": audit_handler` to `_HANDLERS`; add usage line.
5. **`tests/unit/test_audit_query.py`** (NEW, ~250 lines) — covers `_parse_duration` reuse contract, `main()` for happy-path + each filter applied + `limit`/`truncated` semantics + empty/missing-audit-log + realistic-fixture variant.
6. **`tests/unit/test_audit_cli.py`** (NEW, ~150 lines) — covers `audit_handler` argparse parsing, invalid-outcome rejection, JSON output shape, exit codes.

## Spec Excerpt

### Impl-guide §2.2 Slice A2 (P6-C06-audit row)

> **P6-C06-audit** — the `audit` subcommand of `observability/cli.py`. Reads via `audit.query.iter_records` with `since_ts` + outcome/skill filters; outputs human-readable or `--json` form per observability ADR-OB-004 §4.2. Per HG7 the duration grammar is named in observability §5.3 (`DUR = <int>(s|m|h|d)`).

Coverage: **GE-26** (audit-query script — full surface: last-N-days, by-skill, trend).

### Wiring matrix row (impl-guide §3)

> `gvm_hooks.observability.cli.audit_handler` (CLI surface) | `observability.audit_query.main`, argparse | P6-C06-audit (Slice A2) — `audit` subcommand wiring | Slice A2 live verification — operator runs `gvm-hooks audit --since 7d --outcome block --skill foo` against accumulated audit log; TC-GE-26-01.

### observability.md §4.4 (CLI subcommands)

Note: the spec table lists `audit tail` as a nested form. The impl-guide's Slice A2 row uses a flatter form (`gvm-hooks audit --since 7d --outcome block --skill foo`). This chunk ships the flatter form per the impl-guide row, which is the source of truth for the slice. `audit grep` / `audit archives` remain forward-noted at `specs/forward-notes.md §P6-C06` — out of scope.

### observability.md §4.2 (status report data flow — pattern)

```
gvm-hooks status
  ├─▶ audit.query.iter_records(since=24h)
  ├─▶ ...
  ├─▶ aggregate by outcome
  └─▶ format report + exit code
```

`audit` follows the same pattern: `iter_records` → project → format → exit code.

### observability.md §5.2 (iter_records return shape)

A generator of records (currently `dict[str, Any]` per v1 contract; P6-C07 will switch to `AuditRecord`). Already filters in-stream by `since_ts`, `outcome`, `skill_id`, `rule_name`, `event_filter`, `session_id`.

### cross-cutting.md §4.4 (KNOWN_OUTCOMES)

The audit-record `outcome` field is one of: `pass`, `warn`, `block`, `error`, `outside-enabled-roots`, `registered-no-match`, `explicitly-no-rules`. `--outcome` accepts these literal strings; reject anything else with a friendly CLI error.

## Carried Notes from Prior Chunks

None for P6-C06-audit specifically. `specs/forward-notes.md §P6-C06` covers `audit archives list/delete` — out of scope for this chunk, note remains open. Handover MUST NOT mark it consumed.

## Framework Reference

- `argparse.ArgumentParser` — same pattern as `status_handler` (Python 3.12 stdlib). Reuse `parser.parse_args(argv)` + the `SystemExit` catch idiom from `cli.py` lines 67–77.
- `gvm_hooks.audit.query.iter_records(audit_path, *, acquire_lock=False, since_ts=..., outcome=..., skill_id=..., rule_name=...)` — keyword-only after `audit_path`. Returns generator. Pass `acquire_lock=False` (operator-CLI default per §5.2 / DR6-C11).
- `gvm_hooks.observability.status._parse_duration(value) -> int` — returns seconds; raises `ValueError` on grammar violation.
- `gvm_hooks._paths.default_audit_path()` — default fallback when `audit_path` arg omitted (mirrors `status.main` lines 270-290).
- `datetime.now(timezone.utc) - timedelta(seconds=parsed)` then `.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"` — wall-clock ISO formatter pattern (matches `test_status_smoke._now_iso`).

## TDD Approach

User-facing surface = `python -m gvm_hooks audit ...`. TDD-1 applies.

1. **FIRST DELIVERABLE: `tests/integration/test_audit_cli_smoke.py`.** Outside-in acceptance test.
   - Seed a temp audit log with three records: one `outcome=block skill_id=skill-a`, one `outcome=pass skill_id=skill-a`, one `outcome=block skill_id=skill-b`.
   - Subprocess: `python -m gvm_hooks audit --since 1h --outcome block --skill skill-a --json`
   - Assert exit code 0, parse stdout JSON, assert exactly one row matching skill-a + block.
   - Second subprocess: `--since 1h --outcome block --json` (no skill filter) → 2 rows.
   - Third subprocess: `--since 1h` (no filters) → 3 rows.
2. Confirm Red — `audit` subcommand doesn't exist in `_HANDLERS`; subprocess emits "unknown subcommand" stderr + exit 2.
3. Unit tests (per deliverable):
   - `test_audit_query.py::test_main_no_filters_returns_all` (synthetic happy-path)
   - `test_audit_query.py::test_main_outcome_filter_excludes_mismatch`
   - `test_audit_query.py::test_main_skill_id_filter_excludes_mismatch`
   - `test_audit_query.py::test_main_rule_name_filter_excludes_mismatch`
   - `test_audit_query.py::test_main_limit_caps_rows_and_sets_truncated`
   - `test_audit_query.py::test_main_missing_audit_log_returns_empty_report`
   - `test_audit_query.py::test_main_invalid_duration_raises_valueerror`
   - **`test_audit_query.py::test_main_with_realistic_fixture_handles_unicode_and_malformed_records`** (TDD-3 parsing-domain realistic-fixture variant — Unicode reasons, very long reason strings, records with missing fields)
   - `test_audit_cli.py::test_handler_unknown_outcome_returns_exit_2`
   - `test_audit_cli.py::test_handler_json_output_shape`
   - `test_audit_cli.py::test_handler_human_output_includes_header_and_rows`
4. Implement until all unit tests pass.
5. Re-run smoke → Green. Capture Red + Green SHAs in handover.
6. Full regression: `tests/unit tests/integration`.

**TDD-2 mock budget.** No mocks expected. `audit.query.iter_records` reads a real on-disk file; tests seed real fixtures via `tmp_path`.

**TDD-3 realistic-fixture.** Parsing domain — applies. Variant covers Unicode in `reason`/`skill_id`, very long strings, records with missing optional fields (`rule_name=None`, `predicate_context` absent).

## Review Criteria

**Loaded experts (Architecture Tier 1 + Stack Tier 3):**

- **Brooks** — `audit_handler` mirrors `status_handler` argparse + format + return pattern verbatim. Any divergence is flagged.
- **Hunt & Thomas (DRY)** — `_parse_duration` is imported from `status`, not re-implemented. Any duplicate seconds-arithmetic is flagged.
- **McConnell (defensive)** — missing audit file = empty report (not crash). Invalid `--outcome` = friendly error (not stack trace). Invalid `--since` = friendly error (existing pattern via `_parse_duration`).
- **Fagan defect-class checklist:**
  - References: `_parse_duration` import resolves; `iter_records` keyword args match v1 signature; `KNOWN_OUTCOMES` imported from canonical location.
  - Contracts: `AuditQueryReport.rows` is `tuple` (immutable, mirrors `StatusReport.error_records`); `total_matched` includes pre-limit count.
  - Completeness: all five filter axes (`since`, `outcome`, `skill_id`, `rule_name`, `limit`) tested; missing-file and empty-result paths covered.
  - Naming: `audit_handler` matches the wiring-matrix row; `audit_query` matches the wiring-matrix row's module name; flags use kebab-case (`--exit-on-error` precedent).
- **Beck (TDD-1)** — acceptance smoke is the first deliverable; Red commit precedes Green commit.
- **No-silent-allows discipline (`feedback_no_silent_allows`):** the `audit` subcommand is read-only — no exit-0 enforcement decision to surface. Exit codes: 0 (clean), 2 (CLI misuse). No silent paths.

## Known patterns to avoid

- **Do not re-implement `_parse_duration`.** Import it from `status.py`. The grammar is locked across both subcommands; divergence is a Hunt & Thomas DRY violation.
- **Do not introduce `audit tail` as a nested subcommand.** The Slice A2 row uses flat form (`gvm-hooks audit --since ...`); the nested `audit tail` form in observability §4.4 is for a later slice that will own the spec disambiguation.
- **Do not consume `specs/forward-notes.md §P6-C06`.** That note targets `audit archives list/delete`, which is out of scope. The note stays open.
- **Do not skip `--outcome` validation.** A typo like `--outcome blokc` must produce a friendly error, not silently return zero rows (Bach & Bolton: silent-zero is a defect class).
- **Do not bump `predicate_context` cap or touch any P9-* artefact.** This chunk is observability CLI only.
