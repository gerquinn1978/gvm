# Build Prompt: P4-C01f-a — `gvm-hooks predicates lint` CLI scaffold (L1 + L3)

## Chunk Summary

First slice of P4-C01f. Lands the `gvm-hooks predicates lint` CLI subcommand
scaffold and implements ADR-RA-012 checks **L1 (Schema present)** and
**L3 (Registry presence)**. L2 (bijection axes ↔ ConfigError raise sites)
deferred to P4-C01f-b; `--drift` (D1/D2) deferred to P4-C01f-c.

Deliverables:
- `src/gvm_hooks/predicates/lint.py` — AST-walk lint module exposing
  `lint(predicates_dir: Path, registry: dict[str, Any]) -> LintReport`.
- `src/gvm_hooks/__main__.py` — new `predicates` subcommand handler
  `_cmd_predicates(argv)` dispatching to `lint`. Usage string extended.
- `tests/unit/test_predicates_lint.py` — unit tests for L1 + L3 success +
  failure paths.
- `tests/acceptance/test_predicates_lint_cli.py` — outside-in acceptance
  test (TDD-1) exercising `python -m gvm_hooks predicates lint` end-to-end
  against the real predicates tree.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | *The Mythical Man-Month* | Conceptual integrity — the CLI must mirror existing subcommand patterns (`_cmd_*` handler + `_HANDLERS` dict) |
| Fagan | Software inspection | L1/L3 are mechanical inspections — the lint is the formal-inspection backstop for schema-present invariant |
| Beck | TDD | Outside-in acceptance test first; unit tests fall out |
| Freeman & Pryce | *Growing OO Software, Guided by Tests* | Acceptance test specifies user-visible CLI behaviour |
| McConnell | *Code Complete* | AST walk simplicity — no import, no execution |
| Hunt & Thomas | *Pragmatic Programmer* | DRY — lint reuses `REGISTRY` (`predicates/__init__.py`) as the registry source of truth |
| Python stack | ast module idioms | `ast.parse` + `ast.walk` for module-scope `Assign` nodes named `SCHEMA` |

## Git Strategy

Current branch.

## Dependencies

P4-C01e-d (final fan-out chunk; all six predicates carry `SCHEMA`).

## Spec Excerpt

**ADR-RA-012 (rule-authoring.md §6):**

> A CLI subcommand `gvm-hooks predicates lint` runs three checks against
> every predicate module in `src/gvm_hooks/predicates/`:
>
> - **L1 — Schema present.** Every predicate module exports a
>   `PredicateSchema` instance under the canonical attribute name
>   `SCHEMA` at module scope. Modules without a `SCHEMA` attribute fail L1.
> - **L2 — Symmetry invariant.** [deferred to P4-C01f-b]
> - **L3 — Registry presence.** Every predicate registered in
>   `predicates/__init__.py::REGISTRY` MUST have a `SCHEMA` attribute
>   (composes with L1).
>
> The lint reads each predicate module via Python AST walk only (no
> import, no execution). The lint never executes module code. The lint
> reports failures as `predicate-type:axis-name: <reason>` with severity
> Critical (blocks CI).

**Failure-mode policy:** Blocks, not warnings. Any L1/L3 failure → exit
code 1; clean run → exit code 0. Output format: one finding per line on
stderr, summary on stdout.

## TDD Approach

User-facing chunk (CLI). TDD-1 applies — acceptance test first.

1. **Outside-in acceptance test (FIRST deliverable).**
   `tests/acceptance/test_predicates_lint_cli.py`: invoke
   `python -m gvm_hooks predicates lint` via `subprocess.run`. Assert
   exit code 0 against the real `src/gvm_hooks/predicates/` tree (all
   six predicates carry `SCHEMA`; registry consistent). Run → confirm
   **Red** (subcommand not yet wired). Capture Red SHA.
2. Add minimal CLI subcommand returning 0 (no checks yet) — acceptance
   test transitions Red → ... still Red (because checks fail downstream
   on bare scaffold). Refine.
3. Unit tests for `lint()` covering:
   - L1 pass: temp dir with one fake predicate module exporting `SCHEMA`
   - L1 fail: temp dir with module missing `SCHEMA` → finding with
     `predicate-type:schema-missing: <reason>` shape
   - L3 pass: registry keys all map to modules with `SCHEMA`
   - L3 fail: registry referencing a module without `SCHEMA`
   - Both passes return `LintReport(findings=[], exit_code=0)`
4. Implement `lint(predicates_dir, registry)`:
   - For each `.py` file in `predicates_dir` excluding `_*.py` and
     `__init__.py`: parse via `ast.parse`, walk module-scope for
     `Assign` to a `Name` target equal to `"SCHEMA"`; absence → L1 finding.
   - For each key in `registry`: derive expected module name from key
     (`"tool-sequence"` → `tool_sequence`); check module's parsed AST
     has `SCHEMA`; absence → L3 finding.
5. Wire `_cmd_predicates` handler. Dispatch `argv[0] == "lint"` only;
   reject other actions with usage error.
6. Run acceptance test → confirm **Green**. Capture Green SHA.

**Realistic-fixture variant (TDD-3).** Domain: parsing / static analysis.
Realistic shapes:
- A predicate file whose `SCHEMA = ...` assignment is inside an
  `if TYPE_CHECKING:` block (must NOT count as present — only true
  module-scope unconditional assigns satisfy L1).
- A predicate file with `SCHEMA: PredicateSchema = PredicateSchema(...)`
  (annotated assignment, `ast.AnnAssign` not `ast.Assign`) — MUST count
  as present.
- A predicate file with comment-only `# SCHEMA = ...` — must NOT count.

Cover all three in `test_predicates_lint.py::TestRealisticFixtures`.

## Hard Gate 8 — Acceptance smoke

Smoke command:
```
python -m gvm_hooks predicates lint
```

Structural assertions:
- Exit code 0 against the real predicates tree
- stdout contains `OK` or `0 findings` summary line
- stderr empty on success

## Review Criteria

- L1 implementation uses `ast.parse` + walk module-scope only (no import,
  no execution) — per ADR-RA-012 explicit constraint.
- AnnAssign and Assign both recognised as SCHEMA presence (don't miss
  the annotated form — every shipped predicate uses `SCHEMA: PredicateSchema = ...`).
- L3 derives module names mechanically from registry keys (`-` → `_`).
- Findings format matches ADR-RA-012 (`predicate-type:axis-name: <reason>`).
- Exit code 1 on any finding, 0 otherwise.
- Subcommand dispatch matches existing `_HANDLERS` pattern (Brooks
  conceptual integrity).
- Acceptance test runs the real binary via subprocess, not the in-process
  `_main` function (Freeman & Pryce — test the boundary the user crosses).
- No silent allows per `feedback_no_silent_allows`: unknown action under
  `predicates` subcommand → exit 2 + usage to stderr.
- Tests cover both Assign and AnnAssign forms; `if TYPE_CHECKING:` block
  excluded; comments excluded.
