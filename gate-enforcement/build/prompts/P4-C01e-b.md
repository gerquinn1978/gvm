# Build Prompt: P4-C01e-b — roster_validation migration onto PredicateSchema

## Chunk Summary

Migrate `predicates/roster_validation.py` partial onto `PredicateSchema` mechanism.
Schema absorbs required-key + non-empty-string axes for `resolver_scripts_dir`
and `roster_root`. The path-existence check on those two stays imperative
(filesystem checks aren't a schema constraint_kind). The `roster_globs` list
validation stays fully imperative (no list-of-strings constraint_kind).

ADR-MH-04 exempt — internal refactor, no user-facing surface change.

## Expert Panel

Brooks (conceptual integrity), Fowler (Refactoring), McConnell (Code Complete —
defensive guard partition), Fagan (inspection), Beck (TDD). Python stack.

## Git Strategy

Current branch.

## Dependencies

P4-C01e-a (`build/handovers/P4-C01e-a.md`) — migration template established.
P4-C01e-prep — extended schema vocabulary.

## Deliverables

- `src/gvm_hooks/predicates/roster_validation.py` — add SCHEMA, refactor
  `validate_config` and `evaluate` to delegate the schema-covered axes;
  retain imperative path-existence + roster_globs validation.
- `tests/unit/test_roster_validation.py` — extend with symmetry-derivation
  parametrize tests for the SCHEMA axes (validate_config + reguard).

## Spec Excerpt

ADR-RT-015 (PredicateSchema). Partial migration is documented by the prep
handover's Notes for Downstream Chunks: "required + non-empty-string on
resolver_scripts_dir/roster_root + 1 imperative path-existence check."

## TDD Approach

TDD-1 exempted (ADR-MH-04).

1. Define SCHEMA with 5 axes (3 required + 2 non-empty-string on the path fields).
2. Replace evaluate's `_require` calls for the schema-covered keys with
   `_shared.reguard(config, schema=SCHEMA)`.
3. Replace validate_config's required-key + isinstance + non-empty body for
   `resolver_scripts_dir` and `roster_root` with `_shared.validate_config(...)`;
   keep imperative path-existence after the schema call.
4. Keep imperative roster_globs validation (list shape) as-is.
5. Run existing tests; add symmetry-derivation parametrize.

## Hard Gate 8

Hard Gate 8 exempted (ADR-MH-04).

## Review Criteria

- ADR-CC-006 symmetry by construction for the schema-covered axes
- Wire format invariance for the migrated axes (tests use substring `match` —
  flexible to small reason-text changes like "must not be empty" → "must be non-empty")
- No silent allows; new behaviour: unknown-key rejection now fires (was missing)
- Bypass-hint suffix preservation on reguard path
- Parallel-site sweep
- Imperative roster_globs validation untouched and still fires correctly
- Existing path-existence check still runs after the schema call (imperative)
