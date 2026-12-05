# Build Prompt: P4-C01e-d — citation_extraction migration onto PredicateSchema

## Chunk Summary

Migrate `predicates/citation_extraction.py` partial onto the
`PredicateSchema` mechanism. Final predicate in the P4-C01e fan-out.

Schema absorbs:
- 5 `required` axes: `citation_pattern`, `allowed_expert_roster_path`,
  `resolver_scripts_dir`, `expected_log_command_match`,
  `within_next_n_calls`.
- 5 `non-empty-string` axes on `citation_pattern`,
  `allowed_expert_roster_path`, `resolver_scripts_dir`, and the three
  path-form keys (when present).
- 1 `match-block` axis on `expected_log_command_match` with
  sub_key=`command_regex` (enforces mapping shape + command_regex
  string-typed when present).
- 1 `int-positive` axis on `within_next_n_calls`.
- 1 `xor-one-of` cross-axis on the three path-form keys, id `"path-form"`.

Imperative remainders (no constraint_kind covers them):
1. `expected_log_command_match.command_regex` REQUIRED-presence (match-block
   axis only enforces shape when sub_key is present; here the sub_key is
   structurally required).
2. `${captured}` substitution-token presence check on command_regex.
3. command_regex post-substitution compilability (the raw template contains
   `${captured}` which is not valid regex — schema `regex` axis cannot run
   the substitution).
4. citation_pattern compilability + exactly-one-capture-group check (no
   `regex-one-group` constraint_kind exists).

ADR-MH-04 exempt — internal refactor, no user-facing surface change.

## Expert Panel

Brooks (conceptual integrity), Fowler (Refactoring), McConnell (Code Complete),
Fagan (inspection), Beck (TDD), Hunt & Thomas (DRY). Python stack.

## Git Strategy

Current branch.

## Dependencies

P4-C01e-a, P4-C01e-b, P4-C01e-c, P4-C01e-prep.

## Deliverables

- `src/gvm_hooks/predicates/citation_extraction.py` — SCHEMA constant;
  `evaluate`'s defensive guard loop replaced with `_shared.reguard`;
  `validate_config`'s required/unknown/path-form/structural-axis body
  replaced with `_shared.validate_config` + the four imperative
  remainders above.
- `tests/unit/test_citation_extraction.py` — symmetry parametrize tests
  for SCHEMA.axes + SCHEMA.cross_axes through validate_config AND reguard
  paths, plus unknown-key reguard symmetry.

## Spec Excerpt

ADR-RT-015 (PredicateSchema). P4-C01e-prep handover downstream notes:
"named-group regex check stays imperative until a `regex-named-groups`
constraint_kind is added." This chunk does not add that constraint_kind —
the imperative checks stay.

## TDD Approach

TDD-1 exempted (ADR-MH-04).

1. Define SCHEMA with required + non-empty-string + match-block +
   int-positive + xor-one-of cross-axis.
2. Replace evaluate's required-key + path-form defensive raises with
   `_shared.reguard(config, schema=SCHEMA)`.
3. Replace validate_config's body with `_shared.validate_config(config, schema=SCHEMA)`
   plus four imperative remainders (command_regex presence + token + post-sub
   compile + citation_pattern compile + capture-group count).
4. Run existing tests; add symmetry parametrize.

## Hard Gate 8

Hard Gate 8 exempted (ADR-MH-04).

## Review Criteria

- ADR-CC-006 symmetry by construction for all schema-covered axes
- Wire format invariance for migrated axes (pre-existing tests must pass; document any change)
- No silent allows; unknown-key rejection symmetric on both paths
- Bypass-hint suffix preservation on reguard
- Parallel-site sweep across the four already-migrated predicates
- Imperative remainders fire AFTER the schema call (citation_pattern compile-check, command_regex token + sub + compile, command_regex sub_key presence inside match block)
- Symmetry tests cover unknown-key AND xor-cross-axis on BOTH paths AND BOTH variants (zero + duplicate)
