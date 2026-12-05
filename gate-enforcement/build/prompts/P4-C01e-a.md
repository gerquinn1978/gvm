# Build Prompt: P4-C01e-a — paired_file migration onto PredicateSchema

## Chunk Summary

Migrate `predicates/paired_file.py` from imperative `validate_config` body
to declarative `PredicateSchema` (ADR-RT-015), using the extended
constraint_kinds + CrossAxis mechanism delivered by P4-C01e-prep.

Pure internal refactor: external wire format (raised `ConfigError` field
names + reason text) preserved by axis-by-axis equivalence with the prior
imperative body. ADR-MH-04 applies — internal helper / refactor, no
user-facing surface change.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | *The Mythical Man-Month* | Conceptual integrity — the migrated module matches the tool_sequence / session_presence migration shape verbatim |
| Fowler | *Refactoring* | Refactor away the need for ADR-CC-006 author discipline by encoding it in the schema |
| McConnell | *Code Complete* | Schema axes cover every imperative rejection axis 1:1 |
| Fagan | Software inspection | Defect-class checklist on the migrated symmetry tests |
| Beck | *TDD by Example* | Existing 96+ `test_paired_file.py` tests are the safety net; behaviour preserved |

Python stack: PEP 484 typing, dataclasses, NamedTuple.

## Git Strategy

Current branch (sequential refactor inside P4-C01e fan-out).

## Dependencies (completed chunks)

- **P4-C01d** (`build/handovers/P4-C01d.md`) — delivered `_shared.PredicateSchema` and the
  4 base constraint_kinds; `tool_sequence` migrated.
- **P4-C01e (partial)** (`78211e0`) — `session_presence` migrated; `_shared.reguard`
  unknown-key parallel-site fix landed.
- **P4-C01e-prep** (`build/handovers/P4-C01e-prep.md`) — extended `_shared.py` with
  `non-empty-string` / `int-positive` / `prefix` constraint_kinds + `CrossAxis`
  (`must-differ`, `xor-one-of`). `tool_sequence` int-positive backfill landed.

## Deliverables

- `src/gvm_hooks/predicates/paired_file.py` — SCHEMA constant + body replacements.
- `tests/unit/test_paired_file.py` — extend with symmetry-derivation parametrise
  walking SCHEMA.axes through both `validate_config` and `reguard`, plus
  cross_axes parametrise for the `must-differ` axis.

## Spec Excerpt

`specs/runtime-substrate.md` ADR-RT-015 (PredicateSchema) is the contract; the
schema enumerated below maps each imperative axis 1:1 to a declarative `Axis`
or `CrossAxis`. Wire format invariant per ADR-CC-006 contract symmetry.

## TDD Approach

TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

1. Define `SCHEMA: PredicateSchema = PredicateSchema(...)` with:
   - `predicate_type="paired-file"`
   - `required_keys = frozenset({"primary_path_arg", "primary_suffix", "pair_suffix", "within_next_n_writes"})`
   - `optional_keys = frozenset()`
   - `axes` = 10 axes (4 required + 3 non-empty-string + 2 prefix + 1 int-positive)
   - `cross_axes = (CrossAxis(("primary_suffix","pair_suffix"), "must-differ", "primary_suffix vs pair_suffix"),)`
2. Replace `evaluate()` defensive guard loop with `_shared.reguard(config, schema=SCHEMA)`.
3. Replace `validate_config()` body with `_shared.validate_config(config, schema=SCHEMA)`.
4. Run `pytest tests/unit/test_paired_file.py` → ensure all existing tests pass.
5. Add symmetry-derivation parametrise: each axis walked through both paths;
   each cross_axis walked through both paths.
6. Run full test suite to confirm no regression.

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Hard Gate 8 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

## Review Criteria (for Self-Review Loop)

- **ADR-CC-006 symmetry**: every imperative rejection axis in the old body has
  a corresponding declarative axis in SCHEMA. Grep the old body for every
  `raise ConfigError(...)` site; each one MUST map to a SCHEMA axis or cross-axis.
- **Wire format invariance**: `field_name` and `reason` text raised by SCHEMA
  walk match the old imperative wire format for the same input. Cross-check
  via the existing `test_paired_file.py` tests — they encode the contract.
- **No silent allows** (`feedback_no_silent_allows`): every exit path through
  the schema walk must either raise or return; no accidental fall-through.
- **Parallel-site sweep** (`feedback_parallel_site_grep_when_fixing`): after the
  migration, grep `paired_file.py` for any residual imperative validation code
  that the schema should subsume.
- **Bypass-hint suffix preserved**: the `reguard` path appends the suffix; tests
  verify that the bypass-path reason text contains `(validate_config not called?)`.
