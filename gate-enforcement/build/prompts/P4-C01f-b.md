# Build Prompt: P4-C01f-b — `predicates lint` L2 bijection check

## Chunk Summary

Second slice of P4-C01f. Implements ADR-RA-012 **L2 (Symmetry
invariant)** on the existing `gvm-hooks predicates lint` CLI from
P4-C01f-a. `--drift` (D1/D2) still deferred to P4-C01f-c.

L2 asserts a bijection between the predicate's `SCHEMA.axes` field-name
set and the `ConfigError`-raising sites inside `evaluate`. Two regimes:

1. **Schema-delegation regime (dominant pattern).** `evaluate` calls
   `_shared.reguard(config, schema=SCHEMA)` once. Per-axis raises live
   inside `_shared.reguard`, not in the predicate's `evaluate` body.
   Bijection holds by construction; L2 passes for this regime
   automatically. All 7 currently-shipped predicates use this regime
   (after P4-C01f-a's `artefact_existence` migration).
2. **Hand-coded regime.** `evaluate` does NOT delegate to
   `_shared.reguard`. The bijection rule then applies literally: the
   set of `Axis.field_name` values in `SCHEMA.axes` MUST equal the set
   of `field_name` kwargs on `raise ConfigError(...)` statements
   lexically inside `evaluate`. Mismatch (missing site, extra site,
   field-name divergence) → fail.

The lint stays AST-only. Schema-axis extraction reads the
`PredicateSchema(...)` constructor kwargs from the module-scope
`SCHEMA` assignment.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | *Mythical Man-Month* | Conceptual integrity — wire format and check_id partition extends P4-C01f-a |
| Fagan | Software inspection | L2 is the mechanical inspection for ADR-CC-006 contract symmetry |
| Fowler | *Refactoring* | The bijection codifies the refactor's invariant |
| McConnell | *Code Complete* | AST extraction simplicity; no eval, no exec |
| Beck | TDD | Outside-in test exercises real lint on real tree; unit tests fall out |
| Freeman & Pryce | *GOOS* | Subprocess-driven acceptance test |
| Hunt & Thomas | DRY | Reuse `_module_has_schema` infrastructure; share AST parse |
| Python stack | ast module | `ast.Assign`/`ast.AnnAssign` of `SCHEMA`; `ast.Call`/`ast.keyword` extraction; `ast.walk` of `FunctionDef` for `Raise(Call(ConfigError))` |

## Git Strategy

Current branch.

## Dependencies

P4-C01f-a (53b249a + 6aa9607). All 7 predicates carry `SCHEMA` and use
the schema-delegation regime.

## Spec Excerpt

**ADR-RA-012 §L2 (rule-authoring.md):**

> **Check L2 — Symmetry invariant.** "Axis" is the canonical `Axis`
> record defined in runtime-substrate ADR-RT-015: a `(field_name,
> constraint_kind, sub_key)` tuple where `constraint_kind ∈ {"required",
> "tool", "match-block", "regex"}`. L2 asserts a **bijection** between
> the schema's declared axis set (`SCHEMA.axes`) and the set of
> `ConfigError`-raising sites inside the predicate's `evaluate`
> function. The bijection rule: each `Axis` tuple maps to exactly one
> `ConfigError` raise statement whose `field_name` argument equals the
> axis `field_name` (or `f"{field_name}.{sub_key}"` for nested-key
> axes). Mismatch (missing site, extra site, or wrong `field_name`) →
> fail; the lint reports the asymmetric axis with file:line.

**Schema-delegation interpretation (P4-C01f-b decision).** The
canonical pattern after the P4-C01e-* fan-out delegates ALL per-axis
raises to `_shared.reguard`. Lexically inside `evaluate`, there are
zero `ConfigError` raises for schema-covered axes. A naive literal
read of ADR-RA-012 L2 would fail every shipped predicate.
Interpretation: the bijection rule applies to predicates that bypass
the schema mechanism (hand-coded `raise ConfigError` inside
`evaluate`). When `evaluate` calls `_shared.reguard(config, schema=...)`
once at the entry, the bijection holds by construction; L2 passes for
that predicate automatically. This is the `project_mechanical_refactor_pattern`
endpoint: the schema mechanism removes the *need* for the symmetry
check, and L2 catches authors who bypass it.

This interpretation is documented in the lint module docstring as the
schema-delegation exemption and recorded as a Deviation from Spec in
the handover so future readers can challenge.

## TDD Approach

User-facing chunk (CLI surface change — L2 extends `predicates lint`
behaviour). TDD-1 applies.

1. **Outside-in acceptance test (FIRST deliverable).** Extend
   `tests/integration/test_cli_predicates_lint.py` with a new test:
   `test_predicates_lint_l2_clean_against_real_tree` — assert the real
   tree's `predicates lint` exit code is still 0 after L2 lands. (The
   pre-existing clean test continues to assert exit 0 — but L2 is now
   active, so the assertion meaning strengthens.)
   Add a fixture-mode test in `tests/unit/test_predicates_lint.py`
   exercising the hand-coded bypass scenario via a synthetic predicate
   tree. The acceptance change is "L2 is active; real tree still
   clean". Confirm Red? No — the test passes trivially before L2 is
   added because L2 is a no-op. So the TDD signal lives in the unit
   tests (synthetic-tree failure cases).

2. **Unit tests for L2 (`tests/unit/test_predicates_lint.py`):**
   - **Schema-delegation pass:** synthetic predicate whose `evaluate`
     calls `_shared.reguard(config, schema=SCHEMA)` once. L2 passes.
   - **Hand-coded pass (exact bijection):** synthetic predicate with
     `SCHEMA = PredicateSchema(axes=(Axis(field_name="a", ...),))` and
     `evaluate` containing exactly one
     `raise ConfigError(field_name="a", ...)`.
   - **Hand-coded fail — extra raise:** schema declares axis `a`;
     evaluate raises on `a` AND `b`. L2 finding `extra-raise:b`.
   - **Hand-coded fail — missing raise:** schema declares axes `a` and
     `b`; evaluate raises on `a` only. L2 finding `missing-raise:b`.
   - **Hand-coded fail — wrong field_name:** schema declares axis `a`;
     evaluate raises with `field_name="x"`. L2 finding `extra-raise:x`
     + `missing-raise:a`.
   - **Realistic-fixture variant (TDD-3 — parsing domain):**
     - Schema declares an axis whose `sub_key` is non-None (e.g.
       `Axis(field_name="elcm", constraint_kind="match-block",
       sub_key="command_regex")`); the bijection then looks for a
       hand-coded raise with `field_name="elcm.command_regex"`.
     - `SCHEMA` assigned via call chain that the AST extractor can't
       resolve (e.g. via a factory function call) — extractor returns
       an "axes-unextractable" sentinel; L2 emits
       `schema-unextractable` rather than silently passing.

3. **AST extraction module (`lint.py`):**
   - `_extract_schema_axes(tree) -> tuple[FrozenSet[str], bool]`
     returns `(axis_field_names, extractable_ok)`. Walks
     module-scope `SCHEMA = PredicateSchema(...)` (Assign or
     AnnAssign); finds the `axes=...` keyword argument; if it's a
     tuple of `Axis(field_name="...", sub_key=...)` Call nodes,
     extracts the field_name string-literal and (when present)
     `sub_key` string-literal. Returns the set of
     `field_name` (or `f"{field_name}.{sub_key}"` when sub_key is a
     non-`None` string). If any axis-construction node is not a
     literal Call with string-literal kwargs, return
     `(frozenset(), False)` and emit `schema-unextractable`.
   - `_evaluate_function(tree) -> ast.FunctionDef | None` — find the
     module-scope `def evaluate(...)`. Absence is L1-territory; L2
     skips when `evaluate` is missing.
   - `_uses_schema_delegation(eval_fn) -> bool` — walk `eval_fn.body`
     for a `Call` to `_shared.reguard` or `reguard` (qualified or
     unqualified). Either form counts (some predicates import
     `reguard` directly).
   - `_extract_raised_field_names(eval_fn) -> frozenset[str]` — walk
     `eval_fn` for `Raise(Call(name=ConfigError, ...))` nodes; extract
     the `field_name` keyword's string-literal value. Skip raises
     whose `field_name` is not a string literal (rare; would surface
     as bijection mismatch later).
   - `_l2_check(tree)` orchestrates: extract axes; find evaluate;
     check delegation; if delegating → pass; if hand-coded → set
     comparison.

4. Wire L2 into the existing `lint()` function. Findings interleave
   with L1+L3.

5. Re-run the smoke: `python -m gvm_hooks predicates lint` MUST still
   exit 0 against the real tree.

## Hard Gate 8 — Acceptance smoke

Smoke command:
```
PYTHONPATH=src python -m gvm_hooks predicates lint
```

Structural assertions:
- Exit code 0 against the real 7-predicate tree (all delegate via
  `_shared.reguard` — L2 passes by construction).
- stdout summary line still emits `OK (0 findings)`.
- stderr empty.

## Review Criteria

- AST-only — no import of predicate modules.
- Schema-delegation regime correctly identified — false negatives here
  (missing the reguard call) would cause spurious L2 fails on shipped
  predicates.
- `sub_key` correctly composed into the axis-name slot (`f"{field_name}.{sub_key}"`)
  for match-block axes.
- `schema-unextractable` finding emitted when the schema's `axes`
  kwarg cannot be statically extracted (not silently passed —
  `feedback_no_silent_allows`).
- Wire format check_ids: `missing-raise` / `extra-raise` /
  `schema-unextractable` — partitioned along the natural fault lines
  per the M-1 pattern from P4-C01f-a pass-1 (distinct check_id per
  fault class, not a single overload).
- Parallel-site sweep when fixing any defect: grep the full
  predicates tree for the same pattern.
- Tests cover both regimes; the synthetic hand-coded fixture is
  necessary because no shipped predicate exercises that branch.
- TDD-3 realistic-fixture variants present (sub_key axes;
  unextractable schema).
