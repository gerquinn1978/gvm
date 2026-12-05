# EBT Contract/Collaboration Lint — Producer/Consumer Contract (Single-Source)

This file is the canonical source of the EBT lint contract per shared rule 29. `/gvm-test-cases` Phase 4 (producer, pre-build) and `/gvm-code-review` Panel B (consumer, post-implementation backstop) both load this file at session start and reference its IDs (`EBT-LINT-API`, `EBT-LINT-KINDS`, `EBT-LINT-SCOPE`, `EBT-LINT-SEVERITY`, `EBT-LINT-BOUNDARIES`, `EBT-LINT-CALLERS`). Neither skill restates the rule text locally.

**Rule name.** EBT CONTRACT / COLLABORATION LINT — ONE HEURISTIC, TWO CALLERS.

**Rationale.** Rainsberger (*Integrated Tests Are A Scam*): patching HTTP transport in the consumer turns a contract test into a tautology that re-tests the mock. Metz (*POODR* Ch. 9): mocks belong at object boundaries, not inside the system under test. Freeman & Pryce (*GOOS*): internal mocks hide protocol drift — the seam the mock pretends to verify is the seam the test silently bypasses. The same heuristic is invoked pre-build (test-cases Phase 4) and post-implementation (code-review Panel B); divergence between callers is a structural bug.

## EBT-LINT-API — Helper interface

Both callers invoke the shared helper at `~/.claude/skills/gvm-design-system/scripts/_ebt_contract_lint.py`:

1. **Source-root detection** — `_ebt_contract_lint.detect_source_root(test_file_path, stack)`:
   - Python: walks parents looking for `pyproject.toml` / `setup.py`.
   - TypeScript: reads `tsconfig.json` `rootDir`.
   - Go: walks parents looking for `go.mod`.
   - Returns `None` if detection fails. The caller MUST pass `None` forward (fail-closed: any non-allowlisted import is treated as internal).

2. **Lint invocation** — `_ebt_contract_lint.lint(test_file_path, ebt_boundaries_path, source_root, stack)`:
   - Returns `list[LintViolation]`. Each `LintViolation` has fields `kind` and `file_line`.
   - `ebt_boundaries_path` is `<project_root>/.ebt-boundaries` or `None` (see `EBT-LINT-BOUNDARIES`).

3. **Audit report composition (test-cases only)** — `AuditReport` from `_ebt_validator` is `frozen=True`. The caller composes the populated report via `dataclasses.replace(report, rainsberger_violations=tuple(...), metz_violations=tuple(...), mock_budget_violations=tuple(...))`.

## EBT-LINT-KINDS — The three violation kinds

`LintViolation.kind` takes one of exactly three values. Both callers MUST handle all three:

- **`rainsberger`** — HTTP transport patched in the consumer (e.g., `patch("requests.get")`, `vi.mock("axios")`, raw URL outside `httptest.New`). The test pretends to verify a contract while re-testing the mock. **Recommended fix:** replace with a contract test against a real fake server (e.g. `responses`, `nock`, `httptest.Server`), or retag as `[COLLABORATION]` if the boundary is genuinely internal.

- **`metz`** — internal-class mock inside a `[CONTRACT]`-tagged test. The mock target is a class that lives inside `source_root` (not in `.ebt-boundaries` and not in stack defaults). **Recommended fix:** instantiate the real production class from the DI root downward, or extend the project's `.ebt-boundaries` allowlist if the dependency is legitimately external from this project's perspective.

- **`mock-budget`** — TDD-2 violation: more than one mock in a single test, OR a mock target that is an internal class rather than an external boundary (per the canonical allowlist in `/gvm-build` SKILL.md § TDD-2). Internal mocks hide protocol drift. **Recommended fix:** collapse to one external-boundary mock, or instantiate the real internal class. Wrapper-as-SUT exemption (ADR-MH-02) applies when the test's class under test IS the wrapper around the external module.

## EBT-LINT-SCOPE — Scope rule

The lint runs against **every test file** in scope of the caller, regardless of tag. Specifically:

- `[CONTRACT]`-tagged tests — in scope.
- `[COLLABORATION]`-tagged tests — in scope.
- Untagged tests — in scope.

Neither caller may narrow the scope to `[CONTRACT]`-only. The `mock-budget` kind in particular surfaces violations regardless of tag, because TDD-2 (per `/gvm-build` SKILL.md § TDD-2) applies to all test files. The v2.0.x prose's `[CONTRACT]`-only scope was a coverage gap that this rule closes.

**Caller-specific scope window:**
- `/gvm-test-cases` Phase 4 — every test file under the project's test root.
- `/gvm-code-review` Panel B — every test file in the chunk diff (changed files only).

## EBT-LINT-SEVERITY — Default Important; `.cross-chunk-seams` escalates to Critical

Default severity for every violation kind is **Important** — these are test-design defects that mask product behaviour, not cosmetic issues. The practitioner judges fix priority.

**Critical escalation (ADR-MH-03).** If the mock target appears in the project's `<project_root>/.cross-chunk-seams` allowlist file, severity escalates to **Critical** — these are the cross-chunk protocols whose drift would break production wiring (Freeman & Pryce protocol-drift defect class). The `.cross-chunk-seams` file is opt-in: when absent, escalation does not fire and severity stays at default. When present, the caller promotes matching findings to Critical before emitting.

Escalation applies to all three kinds (most relevant to `metz` and `mock-budget`, but `rainsberger` can also escalate when the HTTP boundary is named in `.cross-chunk-seams`).

## EBT-LINT-BOUNDARIES — Boundary patterns

Boundary patterns are loaded from `<project_root>/.ebt-boundaries`. When the file is missing, the lint falls back to stack defaults from `~/.claude/skills/gvm-design-system/references/ebt-boundaries-defaults.md`. The fallback is automatic — callers pass `None` for `ebt_boundaries_path` and the helper handles it.

Project-side allowlist extension is via editing `.ebt-boundaries`; never via duplicating boundary patterns into either skill file.

## EBT-LINT-CALLERS — Producer and consumer mandates

### Producer side (`/gvm-test-cases` Phase 4)

Pre-build, per ADR-503 / ADR-504 / ADR-508. For every test file under the project's test root:

1. Detect stack (Python / TypeScript / Go) from `specs/cross-cutting.md` or extension.
2. Compute source root per `EBT-LINT-API` step 1.
3. Resolve `ebt_boundaries_path` per `EBT-LINT-BOUNDARIES`.
4. Call `lint()` per `EBT-LINT-API` step 2.
5. Compose the audit report per `EBT-LINT-API` step 3 — populate `rainsberger_violations`, `metz_violations`, AND `mock_budget_violations`.
6. Surface violations to the user with severity per `EBT-LINT-SEVERITY` (apply `.cross-chunk-seams` escalation before surfacing).

### Consumer side (`/gvm-code-review` Panel B)

Post-implementation backstop, per ADR-503 / ADR-504 / ADR-508. When the changed file set includes test files:

1. Detect stack (Python / TypeScript / Go).
2. Resolve `ebt_boundaries_path` per `EBT-LINT-BOUNDARIES`.
3. For each changed test file, compute source root per `EBT-LINT-API` step 1.
4. Call `lint()` per `EBT-LINT-API` step 2.
5. Emit each violation as a Panel B finding using the canonical six-field shape (Expert, Severity, File:Line, Issue, Spec Reference, Fix). Expert assignment:
   - `kind="rainsberger"` → **Rainsberger** (*Integrated Tests Are A Scam*).
   - `kind="metz"` → **Metz** (*POODR* Ch. 9).
   - `kind="mock-budget"` → **Metz** (*POODR* Ch. 9 — mocks belong at object boundaries).
6. Apply severity per `EBT-LINT-SEVERITY` (default Important; `.cross-chunk-seams` escalates to Critical).
7. Panel B is an independent backstop — no cross-skill deduplication. After emitting, surface a synthesis note: "If any of the above EBT violations were already addressed during `/gvm-test-cases` Phase 4, annotate the relevant finding's `Fix` column with `[acknowledged via /gvm-test-cases Phase 4]` before closing the review." Detection is the user's responsibility.

## Drift-resistance note

The contract surface (helper API, three kinds, scope, severity, boundary lookup) lives in the helper code (`_ebt_contract_lint.py`) and in this file. Adding a new violation kind requires editing both — both callers then handle it via the same return-value enumeration. Adding a kind in only one caller silently drops violations on the other side (the failure mode this rule fixes: `mock-budget` was added to code-review without being added to test-cases).
