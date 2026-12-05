# Wiring Matrix — Producer/Consumer Contract (Single-Source)

This file is the canonical source of the wiring-matrix contract per shared rule 29. `/gvm-tech-spec` Hard Gate 6 (producer, write-side — refuses the impl-guide write) and `/gvm-build` Hard Gate 7 (consumer, read-side — refuses phase completion) both load this file at session start and reference its IDs (`WM-COLS`, `WM-RULE`, `WM-GATE-2`, `WM-REFUSE-EMPTY`, `WM-EXEMPT-FORM`, `WM-MISSING-COL`, `WM-FORMAT-EXAMPLE`, `WM-WRITE`, `WM-READ-PRECHECK`, `WM-AUDIT-GREP`, `WM-INVERSE-AUDIT`). Neither skill restates the rule text locally.

**Rule name.** WIRING MATRIX IS THE INTEGRATION CONTRACT.

**Rationale.** v2.0.0 wiring bugs (P19 chart producer, P20 aggregation): modules existed with green unit tests, but no consumer chunk imported them. The wiring matrix is the structural fix — every built module must trace to (a) an entry point that consumes it, (b) a chunk that wires the call site, and (c) a consumer chunk whose failing acceptance test demanded it (Feathers, *Working Effectively with Legacy Code*; Freeman & Pryce, *Growing Object-Oriented Software, Guided by Tests*).

## WM-COLS — Four-column schema

Every implementation guide MUST contain a "Wiring matrix" section immediately after the dependency matrix and critical path. The matrix has exactly four columns:

| Column | Meaning |
|---|---|
| **Entry point** | Every CLI/HTTP entrypoint and orchestration shell named in the architecture spec |
| **Consumed modules** | Every internal module the entry point invokes after its inputs are loaded — named at the function call site |
| **Wiring chunk** | The chunk ID that owns the call site |
| **Demanded by** | The chunk ID whose failing acceptance test demanded the producer module — the consumer side of the seam |

## WM-RULE — The failure mode prevented

The matrix prevents the failure mode where Phase 3/4 chunks build modules in isolation, Phase 6 chunks build templates that consume their output, and no chunk owns the entry-point body that connects the two. A module-building chunk is silently dead code if no wiring chunk consumes its output; a template that reads a `findings.json` key is silently empty if no wiring chunk populates that key.

## WM-GATE-2 — Consumer-demands-producer sub-rule

Every producer module row MUST name the consumer chunk whose failing test demanded its existence. The "Demanded by" column is the audit trail proving the producer was outside-in driven (Freeman & Pryce GOOS) rather than speculatively built. A row whose `Demanded by` column is empty signals a producer with no demonstrated consumer — exactly the v2.0.0 wiring-bug shape.

## WM-REFUSE-EMPTY — Refusal on empty cells

Before writing the implementation guide, enumerate every `_shared/*` (or equivalent) module declared in the architecture spec. For each module, identify (a) which entry point would consume it, (b) which chunk wires the call site, AND (c) which chunk's failing acceptance test demanded the module.

**Refusal rule:** an empty `Wiring chunk` cell OR an empty `Demanded by` cell (without a properly-formed `WM-EXEMPT-FORM`) refuses the impl-guide write. Silent passthrough on empty cells is forbidden. The matrix is the audit trail proving every built module has a path to the running product AND a consumer that demanded it.

## WM-EXEMPT-FORM — Literal exemption marker

A row may claim exemption via the literal in-cell form placed in the `Demanded by` column:

```
Demanded by: <exemption-reason> — rationale: <why-no-consumer-demanded-it>
```

Example: `Demanded by: internal helper, no consumer demanded — rationale: shared utility used by other _shared modules`.

**Fagan rule:** an exemption without rationale (empty text after `rationale:`) is treated as an empty cell and refuses the gate (author preparation: exemptions without rationale are silent skips). Reviewers can challenge the rationale during code review — the rationale is the audit trail.

## WM-MISSING-COL — Missing-column branch

A wiring matrix that lacks the `Demanded by` column header entirely (e.g. a three-column matrix carried over from a pre-GATE-2 impl guide) is treated as if every producer row has an empty `Demanded by` cell — the gate refuses the impl-guide write immediately. The practitioner must add the column with explicit chunk IDs or exemption-with-rationale per row before the gate clears. Schema mismatch is not a silent-pass condition.

## WM-FORMAT-EXAMPLE — Canonical example

```
| Entry point | Consumed modules | Wiring chunk | Demanded by |
|---|---|---|---|
| `analyse.main` | `_shared.io.load`, `_shared.stats.compute_per_column`, `_shared.outliers.compute`, ... | P16-C01 | P16-C02 (engine acceptance test) |
| `render_report.main` | `_shared.methodology.aggregate_appendix`, `_shared.bundle.write_manifest` | P6-C04c, P6-C07 | P6-C08 (bundle smoke test) |
| `_shared.utils.path_helpers` | (internal helper — consumed by `_shared.io.load`) | P16-C01 | Demanded by: internal helper, no consumer demanded — rationale: shared utility used by other _shared modules |
```

The third row shows the exemption-marker shape. A row whose `Demanded by` column carries an explicit chunk ID OR a properly-formed `WM-EXEMPT-FORM` passes the gate; only empty cells trigger refusal.

## WM-WRITE — Producer-side mandate (`/gvm-tech-spec` Hard Gate 6)

The producer enforces at impl-guide *write* time. Before writing the implementation guide, `/gvm-tech-spec` MUST:

1. Enumerate every `_shared/*` (or equivalent) module from the architecture spec.
2. Construct the four-column matrix per `WM-COLS`.
3. Verify each producer row has non-empty `Wiring chunk` and `Demanded by` cells per `WM-REFUSE-EMPTY`, OR carries a properly-formed `WM-EXEMPT-FORM`.
4. Refuse the impl-guide write if any row fails — surface the failing row(s) and the refusal reason.

## WM-READ-PRECHECK — Consumer-side precheck (`/gvm-build` before each phase)

The consumer enforces at impl-guide *read* time, before generating any chunk prompt in a phase. `/gvm-build` MUST:

1. Locate the "Wiring matrix" section in `specs/implementation-guide.md`. If missing, stop and tell the user to re-run `/gvm-tech-spec` — the impl guide is structurally invalid.
2. If the matrix has any row whose `Wiring chunk` column is empty, surface via AskUserQuestion before proceeding: the matrix declares a module consumed but no chunk owns the call site. The practitioner either fixes the impl guide or explicitly accepts building with a known dead-code module.
3. Do not silently proceed past a hole in the matrix.

## WM-AUDIT-GREP — Row-grep audit after each phase

After every phase finishes, `/gvm-build` audits the wiring matrix against the chunks just completed. For each row where `Wiring chunk` names a chunk in the just-completed phase: open the chunk's handover and the actual source file it modified, then grep the entry-point file for an import/call of the named module.

Mechanical grep: for each `(entry_point, module)` in the matrix, run

```
grep -E "import (\.\.)?{module_name}|from .* import.*{module_name}" {entry_point_file}
grep -E "{module_name}\.\w+\s*\(" {entry_point_file}
```

Both must return at least one hit. If either is empty, the wiring chunk did not deliver its declared seam — flag as a phase-completion blocker. Acceptance is by code, not by the chunk's claim.

## WM-INVERSE-AUDIT — Inverse audit (every built module is matrix-tracked)

`WM-AUDIT-GREP` catches matrix entries whose declared seam was not delivered. It does NOT catch the inverse failure mode: a module that was built but never written into the matrix.

Run `_module_audit.audit(project_root)` from `gvm-build/scripts/_module_audit.py` after the row-grep audit. **`project_root` is the *target project being built*, not the gvm-build skill directory** — a naive interpretation that passes the gvm-build directory itself silently nullifies the gate.

Concrete invocation:

```bash
python -c "
import sys
sys.path.insert(0, '<path-to-gvm-build>/scripts')
from pathlib import Path
from _module_audit import audit
errs = audit(Path('<target-project-root>'))
for e in errs: print(f'UNWIRED: {e.module_name} -> {e.path}')
sys.exit(1 if errs else 0)
"
```

The function enumerates every built module under `scripts/_shared/*.py` (configurable via `module_globs=`) and compares the set against module references in the wiring matrix's table rows. Any built module whose stem does not appear in the matrix and is not in the project's `.module-allowlist` surfaces as `UnwiredModuleError(module_name, path)`. A non-zero exit code is a phase-completion blocker. Fix options:

- Add a wiring-chunk row that owns the consumer call site, and re-run.
- If the module is a legitimate internal helper (consumed by other `_shared` modules or by CLI wrappers, not by an entry point), add its stem to `<project_root>/.module-allowlist` with a one-line `#`-prefixed rationale.
- If the module is genuinely dead code, delete it.

Both `WM-AUDIT-GREP` and `WM-INVERSE-AUDIT` must pass before phase completion.

## Naming clarifications

- This is **`/gvm-tech-spec` Hard Gate 6** (producer side, write-time refusal) and **`/gvm-build` Hard Gate 7** (consumer side, read-time + phase-completion refusal). The two halves enforce the same matrix from opposite ends.
- The unrelated `/gvm-tech-spec` Hard Gate 7 is the **code-in-spec** gate (`HG7-*` IDs in `hard-gate-7-rules.md`) — a different gate in a different skill.
