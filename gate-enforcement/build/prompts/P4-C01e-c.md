# Build Prompt: P4-C01e-c — content_shape migration onto PredicateSchema

## Chunk Summary

Migrate `predicates/content_shape.py` partial onto `PredicateSchema` mechanism.
Schema absorbs:
- `required` on `on_missing_file`
- `non-empty-string` on the three path-form keys (`path`, `path_glob`, `path_in_payload`)
- `non-empty-string` on the two string-valued assertion keys (`must_match_regex`, `must_contain`)
- `xor-one-of(path, path_glob, path_in_payload)` — id `"path-form"`
- `xor-one-of(must_match_regex, must_contain, must_be_valid_json, must_be_valid_toml)` — id `"assertion-kind"`

Imperative remainders (no constraint_kind covers them):
1. Traversal check on `path` / `path_glob` (no `..`).
2. Glob-metachar check on `path_glob` (must contain one of `* ? [`).
3. Regex compilability on `must_match_regex` (the existing `regex` axis kind requires a sub_key inside a match block; here the value is a flat string).
4. JSON/TOML bool-True check (must be `bool`, must not be `False`).
5. `on_missing_file` enum check (one of `fail` / `skip`).

ADR-MH-04 exempt — internal refactor, no user-facing surface change.

## Expert Panel

Brooks (conceptual integrity), Fowler (Refactoring), McConnell (Code Complete —
defensive guard partition), Fagan (inspection), Beck (TDD). Python stack.

## Git Strategy

Current branch.

## Dependencies

P4-C01e-a (paired_file template), P4-C01e-b (roster_validation partial-migration pattern), P4-C01e-prep (xor-one-of + non-empty-string + cross_axes).

## Deliverables

- `src/gvm_hooks/predicates/content_shape.py` — add SCHEMA, refactor
  `evaluate` defensive guard trio onto `_shared.reguard`, refactor
  `validate_config` schema-covered axes onto `_shared.validate_config`,
  retain imperative remainders 1–5 above.
- `tests/unit/test_content_shape.py` — extend with symmetry-derivation
  parametrize tests for the SCHEMA axes + cross_axes (validate_config +
  reguard) + unknown-key rejection symmetry on BOTH paths (closes the
  gap P4-C01e-b surfaced).

## Spec Excerpt

ADR-RT-015 (PredicateSchema). P4-C01e-prep handover downstream notes:
"xor-one-of('path','path_glob','path_in_payload') + xor-one-of(four
assertion keys) + 2 imperative remainders (traversal, glob-metachar)."
P4-C01e-b confirmed: also need a third imperative remainder for regex
compilability and a fourth for JSON/TOML bool-True (the assertion values
are not all strings).

## TDD Approach

TDD-1 exempted (ADR-MH-04).

1. Define SCHEMA with axes (1 required + 3 non-empty-string on path-form +
   2 non-empty-string on string-assertion) and cross_axes (2 xor-one-of).
2. Replace evaluate's three `ConfigError` defensive raises with a single
   `_shared.reguard(config, schema=SCHEMA)` call at the top.
3. Replace validate_config's body:
   - schema call first (covers required, unknown-key, non-empty-string axes, xor cross-axes)
   - then imperative remainders in this order:
     a. Path-form traversal + glob-metachar (only fires on whichever path key is present; the schema's xor + non-empty already passed)
     b. Regex compilability on `must_match_regex` (only when present)
     c. JSON/TOML bool check on `must_be_valid_json` / `must_be_valid_toml` (only when present)
     d. `on_missing_file` enum check (one of `fail` / `skip`)
4. Run existing tests; add symmetry parametrize for SCHEMA.axes + SCHEMA.cross_axes
   through both validate_config and reguard paths, plus unknown-key on both paths.

## Hard Gate 8

Hard Gate 8 exempted (ADR-MH-04).

## Review Criteria

- ADR-CC-006 symmetry by construction for the schema-covered axes (incl. xor)
- Wire format invariance for the migrated axes — existing tests must still pass with at most documented field_name changes (xor-one-of emits CrossAxis.id `"path-form"` / `"assertion-kind"` instead of legacy verbose strings; document any wire change)
- No silent allows; new behaviour: unknown-key rejection now fires on the reguard path too
- Bypass-hint suffix preservation on reguard path
- Parallel-site sweep across the four already-migrated predicates
- Imperative remainders (traversal / glob-metachar / regex-compile / JSON-TOML-bool / on_missing enum) untouched and still fire correctly
- Cross-axis xor fires AFTER per-axis non-empty-string (more specific errors surface first)
