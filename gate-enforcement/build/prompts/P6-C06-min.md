# Build Prompt: P6-C06-min — `status` subcommand CLI wiring

## Chunk Summary

Wire `python -m gvm_hooks status [--since DUR] [--exit-on-error] [--json]` into the runtime by:

1. Adding `src/gvm_hooks/observability/cli.py` with `status_handler(argv: list[str]) -> int`.
2. Registering `"status"` in `__main__.py`'s `_HANDLERS` dispatch table.
3. Updating `__main__.py`'s `_USAGE` string.
4. Formatting the `StatusReport` from `observability.status.main()` into human-readable stdout per ADR-RT-012 sample output, OR `--json` per observability §5.3.
5. Propagating `report.exit_code` to process exit.

This is the user-facing surface for GE-N11. Hard Gate 8 (chunk-acceptance smoke) fires.

**Scope: only `status`.** `audit` (Slice A2), `drift` (time-bound), `archives` (post-rotation) are explicitly out of scope.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Beck | TDD-1 outside-in | Acceptance test FIRST (subprocess + assert exit code + stdout contract) |
| Freeman & Pryce | GOOS | Acceptance test drives the unit tests |
| McConnell | Code Complete | Argparse boundary validation; explicit raises |
| Brooks | Conceptual integrity | Match existing `__main__.py` style (manual dispatch, no argparse dep) |
| Fagan | Author preparation | Structural evidence over narrative — Red→Green commit SHAs in handover |
| Stack — Python | Modern stdlib | `argparse` for flags inside the handler (manual dispatch chooses the handler) |

## Git Strategy

Current branch.

## Dependencies (completed chunks)

- **P6-C05** ✓ shipped — `observability/status.py:main(...) -> StatusReport`. See `build/handovers/P6-C05.md`. Two surfaced requirements (impl-guide drift on `{error,block}` and relative-path resolution) carry through.
- **P2-C05** ✓ shipped — `__main__.py` manual-dispatch pattern (no argparse at top level). The new `status` subcommand follows the same shape.

## Deliverables

1. `src/gvm_hooks/observability/cli.py` — `status_handler(argv)` + `_format_human()` + `_format_json()`
2. `src/gvm_hooks/__main__.py` — modify `_HANDLERS` to register `"status"`; update `_USAGE`
3. `src/gvm_hooks/observability/status.py` — minor extension: `StatusReport.error_records: tuple[ErrorRecordSummary, ...]` so TC-GE-N11-01's "stdout MUST contain the offending record's reason field" is satisfiable without re-querying. **Upstream Fix** — record in handover.
4. `tests/unit/test_status_cli_handler.py` — handler-level tests (argparse, formatting, --json)
5. `tests/integration/test_status_smoke.py` — Hard Gate 8 smoke: subprocess invocation of `python -m gvm_hooks status` with deterministic env var overrides

## Spec Excerpt

**Sample output (ADR-RT-012 lines 516-530):**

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

**TC-GE-N11-01 stdout contract:** "MUST contain: the count of `error` outcomes AND the offending record's `reason` field" — error records' reasons must be surfaced. Implementation: `StatusReport.error_records: tuple[ErrorRecordSummary, ...]` carries `(skill_id, rule_name, reason)` for each `error` outcome in the window.

**TC-GE-N11-02 stdout contract:** "MUST contain: the BLOCKED skill's id AND its filesystem path".

**TC-GE-N11-04 stdout contract:** "MUST contain: the broken `enabled_roots` path".

**TC-GE-N11-03 (clean):** "MUST NOT contain: any text matching `BLOCKED` or `enabled_roots_missing` with non-empty content".

**Env-var overrides** for the smoke test (per `__main__.py`/`runtime.py` conventions): `GVM_AUDIT_PATH`, `GVM_REGISTRY_PATH`, `GVM_CONFIG_PATH`. Verify each is plumbed.

**--json output shape (observability §5.3):**

```
{
  "since": "24h",
  "totals": {...outcome counts with underscored keys...},
  "blocked_skills": [{"skill_id": "...", "path": "...", "last_seen": "..."}, ...],
  "enabled_roots_missing": ["...", ...],
  "hash_drift_skills": [],
  "exit_code": 0
}
```

## Framework Reference

**Python 3.12 stdlib:**
- `argparse.ArgumentParser(prog="gvm-hooks status")` inside `status_handler` (handler-scoped, not module-level).
- `json.dumps(report_as_dict, indent=2)` for `--json`.
- `dataclasses.asdict(report)` — but `StatusReport.totals` is a `MappingProxyType` which `asdict` may not handle; convert explicitly.

**Existing project modules:**
- `gvm_hooks._paths.default_audit_path / default_registry_path / default_config_path` — env-var overrides via `GVM_AUDIT_PATH` etc.
- `gvm_hooks.observability.status.main(...)`, `StatusReport`, `BlockedSkill`.

**Existing pattern (`__main__.py:149-176`):**

```python
def _cmd_dispatch(argv: list[str]) -> int:
    if argv:
        sys.stderr.write("usage: ...\n")
        return 2
    payload_bytes = sys.stdin.buffer.read()
    return runtime_dispatch(payload_bytes)
```

Manual dispatch; subcommand handler returns int exit code. Match this shape — wire `status` similarly, with argparse INSIDE the handler.

## TDD Approach

**TDD-1 — user-facing chunk, outside-in acceptance test FIRST.**

1. **Acceptance test (RED first):** `tests/integration/test_status_smoke.py:test_status_subcommand_end_to_end_TC_GE_N11_01`. Construct a temporary audit log with one `error` record + 5 `pass` records. Set `GVM_AUDIT_PATH`, `GVM_REGISTRY_PATH`, `GVM_CONFIG_PATH` env vars. Run `subprocess.run([sys.executable, "-m", "gvm_hooks", "status", "--since=1h", "--exit-on-error"], env=..., capture_output=True)`. Assert:
   - `returncode == 1`
   - `b"error" in stdout AND b"manifest corrupt" in stdout` (the offending record's reason)
   - `b"pass" in stdout` (clean outcomes shown)
   - Capture RED commit SHA.
2. **Acceptance test transitions to GREEN** after the handler + status.py extension + `__main__.py` wiring all land. Capture GREEN commit SHA.

**Unit tests (handler-level):**
- `status_handler([])` returns 0 + prints human-readable output (defaults applied).
- `status_handler(["--since=24h"])` — `since` propagated.
- `status_handler(["--since=24h", "--exit-on-error"])` — exit_on_error propagated.
- `status_handler(["--json"])` — output is valid JSON matching §5.3 shape.
- `status_handler(["--bad-flag"])` — argparse error, returns 2.
- `status_handler(["--since=garbage"])` — duration parse error surfaces as exit code 2, stderr names "duration".
- `_format_human()` includes "BLOCKED" line iff `blocked_skills` non-empty (TC-GE-N11-03 negative case).
- `_format_human()` does NOT print `BLOCKED` section when `blocked_skills == ()`.
- `_format_human()` includes `enabled_roots_missing` paths when non-empty.
- `_format_human()` formats `since` echo `(last 24h)` from `--since=24h`.
- TC-GE-N11-02 unit: handler output includes BLOCKED skill's id AND path.
- TC-GE-N11-04 unit: handler output includes broken enabled_roots path.
- **Realistic-fixture variant (TDD-3 — API domain shape):** very long `reason` field (~4KB) in error record displays without crashing.

**status.py extension:**
- Add `ErrorRecordSummary` frozen dataclass: `(skill_id: str | None, rule_name: str | None, reason: str)`.
- Add `StatusReport.error_records: tuple[ErrorRecordSummary, ...] = ()`.
- Modify `_aggregate_totals` to ALSO collect error records' summaries (single pass).
- Update existing tests: `report.error_records` is `()` for clean cases, populated for error cases.

## Review Criteria (for Self-Review Loop)

**Tier 1:**
- Brooks conceptual integrity: handler matches existing `_cmd_*` shape in `__main__.py`
- McConnell defensive boundary: argparse errors return 2 (not 1); duration errors return 2
- Beck Red-Green-Refactor: acceptance test demonstrably Red then Green, both SHAs recorded
- Hunt & Thomas: DRY — the formatting helpers are pure functions, easily testable

**Tier 3 (Python):**
- `argparse` per Python 3.12 (no `add_argument_group` for a 3-flag CLI)
- `subprocess.run(..., capture_output=True, text=False)` then `assert b"..." in result.stdout` (avoid locale-dependent encoding)
- `pytest.parametrize` for the multiple flag combinations
- `monkeypatch.setenv` for env var injection in unit tests; explicit `env=` for subprocess

**Active build checks:**
- BC-1 fix-propagation (parallel-site sweep after any fix)
- Single-source contracts (rule 29): hyphen-key form `outside-enabled-roots` displayed in human output; underscored form `outside_enabled_roots` in JSON output

**Hard Gate 8 (chunk-acceptance smoke):**
- Smoke command: `python -m gvm_hooks status --since=1h --exit-on-error` against the integration test fixture
- Structural assertions: exit code matches expected; stdout contains the asserted substrings; stderr clean on happy path
- Smoke runs in `tests/integration/test_status_smoke.py` as the acceptance test itself

## Acceptance Criteria

- Acceptance test transitions Red → Green; both commit SHAs recorded.
- All unit tests pass.
- `python -m gvm_hooks status --help` produces a sensible usage block.
- `python -m gvm_hooks status --json` produces parseable JSON matching §5.3.
- TC-GE-N11-01..04 stdout contracts satisfied.
- Independent review converges (final pass_log tuple is `(N, 0)`).
- Hard Gate 8 smoke passes (exit code recorded in handover).
- Handover recorded with Upstream Fixes section naming the `status.py` extension.
