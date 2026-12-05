# Handover: P4-C01e-d — citation_extraction partial migration onto PredicateSchema

## Status: Complete
## Commit: (pending)
## Branch: main

## Files Created
None.

## Files Modified
- `src/gvm_hooks/predicates/citation_extraction.py` — SCHEMA constant
  (13 axes: 5 required + 5 non-empty-string on string-typed required keys
  + match-block on `expected_log_command_match` + int-positive on
  `within_next_n_calls` + 3 non-empty-string on the three optional
  path-form keys; 1 cross_axis xor-one-of on the path-form keys id
  `"path-form"`). `evaluate`'s 6-raise defensive prelude collapsed to
  one `_shared.reguard(config, schema=SCHEMA)` call. `validate_config`'s
  ~140-line imperative body replaced by `_shared.validate_config(config,
  schema=SCHEMA)` followed by four imperative remainders:
  1. command_regex sub_key presence inside the match block
  2. ${captured} substitution-token presence
  3. command_regex post-substitution compilability
  4. citation_pattern compilability + exactly-one-capture-group
  `_KNOWN_CONFIG_KEYS` constant deleted (derived via `SCHEMA.accepted_keys`).
- `tests/unit/test_citation_extraction.py` — +27 tests:
  - axis-symmetry parametrize × 2 paths over `SCHEMA.axes` (13 active runs
    on `validate_config`, 13 on `evaluate-via-reguard`, 2 skips per path
    for path/path_glob absent from base = 4 skips total)
  - cross-axis xor parametrize × 2 paths × 2 variants (zero / duplicate) = 4
  - unknown-key on the reguard path = 1
  Tripwire comment on `_violate_axis` AssertionError branch.

## Tests (verified)
- 50 citation_extraction tests pass + 4 skips (axes whose field is not
  in base config — by design); was 23 pre-migration; net +27.
- Full unit suite: 1068 passed, 10 skipped (was 1041 + 6; +27 expected
  with skips +4 = matches 10).
- Test command: `python -m pytest --ignore=tests/stress -q`.

Acceptance test Red/Green: TDD-1 exempted: internal helper / refactor,
no user-facing surface change (ADR-MH-04).

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)
Hard Gate 8 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

## Diff Summary
Net source: ~140 lines deleted from imperative `validate_config` body
and ~20 lines from evaluate's defensive prelude; ~115 lines added (SCHEMA
declaration + 4-step imperative tail). `_KNOWN_CONFIG_KEYS` constant
removed (~10 lines).
Test file: +~180 lines.

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 0)]`

Pass 1 (general-purpose + Fagan/Fowler/Brooks/McConnell/Beck/Hunt-Thomas/Python stack):
zero Critical/Important findings. Reviewer verified all seven criteria:
ADR-CC-006 symmetry across 13 axes + 1 cross_axis on both paths
(including the new `match-block` and `int-positive` constraint_kinds
not exercised in sister predicates); wire-format invariance against
the 23 pre-existing tests; all twelve enumerated error paths reachable
(unknown-key, all 5 required, empty strings, non-mapping ELCM,
command_regex sub_key missing/non-string/missing-token/non-compilable,
within_next_n_calls non-int/bool/zero/negative, citation_pattern
non-compilable / wrong group count, path-form xor zero/duplicate);
bypass-hint suffix preserved across new axis kinds; imperative-remainder
ordering safe (schema required-key pass raises before remainders read
the fields); parallel-site consistency across all four sister
migrations; 4 skips justified (non-empty-string axes for `path` and
`path_glob` × 2 paths, both absent from a base config that uses
`path_in_payload`).

The clean pass-1 confirms the partial-migration pattern is now mature.
P4-C01e-b and P4-C01e-c each surfaced one new cell of the cross-path
symmetry matrix in pass-1 review; this chunk shipped those cells from
the start (cross-axis × {zero, duplicate} × {validate, reguard} +
unknown-key on both paths).

## Deviations from Spec
None. Partition matches the P4-C01e-prep handover's downstream note
(named-group regex check stays imperative until a `regex-named-groups`
constraint_kind is added — this chunk does not add it). The four
imperative remainders are the residue after the schema absorbs the
structural subset.

## Surfaced Requirements

**Behaviour additions (not surfaced requirements — documented and
covered by tests):**
1. Unknown-key rejection now fires on the reguard path (legacy evaluate
   body did NOT check unknown keys at all — silent allow per
   `feedback_no_silent_allows`).
2. xor-one-of cross-axis violations now emit `field_name="path-form"`
   (CrossAxis.id) instead of the legacy "path / path_glob /
   path_in_payload" composite string (for zero-form case) or the
   second-key name (for duplicate-form case). Pre-existing tests do not
   assert on `field_name`, so wire format invariance holds.

No production manifests carry extra keys for `citation-extraction`
(SKILL.rules.toml references it with exactly the canonical key set).

## Upstream Fixes
None.

## Notes for Downstream Chunks

**P4-C01e fan-out complete.** Six predicates were the target inventory;
five are now migrated onto the schema mechanism (tool_sequence,
session_presence, paired_file, roster_validation, content_shape,
citation_extraction). The artefact_existence predicate was migrated in
P4-C01d prior to the fan-out and is the original schema consumer.

**P4-C01f (predicates lint CLI) candidate detectors** (consolidated
across the fan-out's surfaced gaps):
1. Cross-path symmetry walk: for every predicate's SCHEMA, verify
   `validate_config` and `reguard` raise on every cell of
   `SCHEMA.axes ∪ SCHEMA.cross_axes ∪ {unknown-key}` ×
   `{relevant violation variants for each constraint_kind}`.
2. Constraint-kind exhaustiveness: every constraint_kind a predicate
   uses must appear in its symmetry-test helper (`_violate_axis`)
   tripwire branch. A missing branch is a silent-skip risk.
3. SCHEMA.accepted_keys vs declared `_KNOWN_CONFIG_KEYS`: any module
   declaring both is a redundancy candidate; the schema is the single
   source of truth.

**Future schema-vocabulary extensions surfaced by the fan-out** (not
required now, recorded for future planners):
- `regex-named-groups` constraint_kind (citation_extraction's
  citation_pattern check enforces exactly-1-group; an analogous check
  for named-group regex was deferred).
- `enum` constraint_kind (content_shape's `on_missing_file` check is
  imperative for lack of one).
- `bool-true-only` constraint_kind (content_shape's
  must_be_valid_json/toml checks).
- `regex-with-substitution` constraint_kind that supports a token-
  placeholder check + post-substitution compile (citation_extraction's
  command_regex check is imperative for lack of this).

## Retrospective

Final migration in the fan-out shipped clean on pass-1 — the natural
endpoint of a pattern that surfaced one new cell of the cross-path
symmetry matrix in each of its first two iterations (b: unknown-key on
reguard; c: cross-axis xor-duplicate on reguard). By the fourth
iteration the symmetry matrix was fully enumerated and the helper
(`_violate_axis` + the 5 parametrize tests) ported without surfacing
new gaps.

This is the v2.1.0 "Fowler refactor away the need for author discipline"
pattern in microcosm: P4-C01c-style imperative `validate_config` bodies
forced authors to manually mirror the rejection axes in `evaluate`'s
reguard (and one always drifted — P4-C01c pass-2 review found 7 such
axes). The schema mechanism turns that discipline into a single SCHEMA
constant that drives both paths by construction. Six predicates ×
~80-line imperative bodies → six predicates × ~30-line SCHEMA
declarations + targeted imperative remainders for cross-tree concerns.

TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).
