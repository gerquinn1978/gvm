# Handover: P4-C01e-c — content_shape partial migration onto PredicateSchema

## Status: Complete
## Commit: (pending)
## Branch: main

## Files Created
None.

## Files Modified
- `src/gvm_hooks/predicates/content_shape.py` — SCHEMA constant (6 axes:
  1 required on `on_missing_file` + 5 non-empty-string on the three
  path-form keys and the two string-valued assertion keys; 2 cross_axes:
  `xor-one-of` on path-form id `"path-form"` and `xor-one-of` on
  assertion-kind id `"assertion-kind"`). `evaluate`'s three defensive
  `ConfigError` raises replaced with one `_shared.reguard(config, schema=SCHEMA)`
  call. `validate_config`'s ~120-line imperative body replaced with
  `_shared.validate_config(config, schema=SCHEMA)` followed by five
  imperative remainders (traversal / glob-metachar / regex compilability /
  JSON-TOML bool / on_missing_file enum). `_KNOWN_CONFIG_KEYS` constant
  removed (derived from SCHEMA via `accepted_keys`).
- `tests/unit/test_content_shape.py` — +15 tests:
  - 2 symmetry parametrize (axis × {validate_config, reguard}, walking the 3
    non-skipped axes per path = 6 active runs each + skips)
  - 4 cross-axis parametrize (xor × {validate_config, reguard} × {missing,
    duplicate} = 4 test functions, 2 instances each = 8 active runs)
  - 1 unknown-key on reguard path (closes the gap identified in P4-C01e-b)
  Tripwire comment on `_violate_axis` AssertionError branch.

## Tests (verified)
- 64 content_shape tests pass + 6 skips (parametrize axes whose field is
  not in base config — by design); was 49 pre-migration; net +15.
- Full unit suite: 1041 passed, 6 skipped (was 1026; +15 expected = match).
- Test command: `python -m pytest --ignore=tests/stress -q`.

Acceptance test Red/Green: TDD-1 exempted: internal helper / refactor,
no user-facing surface change (ADR-MH-04).

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)
Hard Gate 8 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

## Diff Summary
Net source: ~140 lines removed from imperative `validate_config` body and
~30 lines from evaluate's defensive prelude; ~70 lines added (SCHEMA
declaration + 5-step imperative tail). `_KNOWN_CONFIG_KEYS` constant
removed (~3 lines).
Test file: +~140 lines.

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 1), (2, 0)]`

Pass 1 (general-purpose + Fagan/Fowler/Brooks/McConnell/Beck/Hunt-Thomas/Python stack) found:
- **I-1 (Important)** — reguard-path cross-axis symmetry tests covered
  only the "zero fields present" xor variant; the "two-or-more present"
  variant had a validate_config test but no reguard counterpart. Sister
  predicate paired_file pairs both directions for must-differ; the
  content_shape coverage was one cell short of the full
  `cross_axes × (validate|reguard) × (zero|duplicate)` matrix. The runtime
  mechanism was correct (shared `_dispatch_cross_axis` with `bypass_hint=True`
  is exercised through paired_file), but the predicate-local symmetry
  surface had a gap. **Fixed in pass 2**: added
  `test_evaluate_reguard_cross_axis_xor_duplicate` parametrized over
  `SCHEMA.cross_axes` to complete the 8-case symmetry matrix.

Pass 2: zero Critical/Important findings. Reviewer verified the pass-1
fix is correct and the symmetry matrix is now complete; all eight cases
covered (axis × (validate|reguard) and cross_axis × (validate|reguard) ×
(zero|duplicate)).

## Deviations from Spec
None. Partition matches the P4-C01e-prep handover's downstream notes,
extended with one additional imperative remainder (must_match_regex
compilability) that the prep handover did not enumerate but was
mechanically necessary — the existing `regex` axis kind requires a
`sub_key` for a nested match block, and content_shape's
`must_match_regex` is a flat top-level string. Documented in the
content_shape `validate_config` docstring.

## Surfaced Requirements

**Behaviour additions (not surfaced requirements — documented and
covered by tests):**
1. Unknown-key rejection now fires on the reguard path (legacy evaluate
   body silently ignored extras). Aligned with `feedback_no_silent_allows`.
2. xor-one-of cross-axis violations now emit `field_name="path-form"` or
   `field_name="assertion-kind"` (CrossAxis.id) instead of the legacy
   verbose strings (`"path / path_glob / path_in_payload"` etc.).
   Pre-existing tests use substring matching on `match=` rather than
   exact `field_name` equality, so all 49 prior tests pass unchanged.

No production manifests carry extra keys for `content-shape` (grep
across `*.toml`/`*.json` — the project's `SKILL.rules.toml` does not
reference `content-shape` directly).

## Upstream Fixes
None.

## Notes for Downstream Chunks
- **P4-C01e-d (citation_extraction)**: most complex remaining predicate.
  Schema can absorb structural axes (required-key partition, non-empty-string
  on path forms, regex axes for chunk-form match blocks) but the named-group
  regex check (the regex MUST capture specific named groups) stays imperative
  until a `regex-named-groups` constraint_kind is added. Likely 3-4 imperative
  remainders.
- **P4-C01f (predicates lint CLI)**: the candidate-detector pattern surfaced
  by P4-C01e-b is now reinforced by P4-C01e-c — every reviewer-flagged
  symmetry gap to date has been a cross-path test coverage gap (validate
  has it, reguard doesn't, or vice versa). The lint should walk
  `SCHEMA.axes ∪ SCHEMA.cross_axes ∪ {unknown-key}` and verify both
  `validate_config` and `reguard` raise on each.

## Retrospective
Third partial migration in the fan-out; pattern is mature. The pass-1
gap on `xor-duplicate-via-reguard` is the same defect class as
P4-C01e-b's `unknown-key-via-reguard` gap: "the reguard path has its own
ConfigError-raising sites that the parametrize-over-SCHEMA.axes loop does
not reach" because cross_axes and unknown-key live outside the
per-axis tuple. Each migration in this fan-out has surfaced one such
cell, suggesting the cross-path-coverage matrix is the natural
mechanical-detector candidate for the P4-C01f predicates lint CLI:
`SCHEMA.axes ∪ SCHEMA.cross_axes ∪ {unknown-key}` × `{validate, reguard}`
× `{relevant violation variants}`.

The fan-out's three-of-four predicates migrated (tool_sequence,
session_presence, paired_file, roster_validation, content_shape — five
of six) confirms the partial-migration partition is stable. Schema
absorbs structural axes; cross-tree I/O, regex compilation, enum
membership, and bool-true-only checks stay imperative below the schema
call. No constraint_kind extensions added in this chunk.

TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).
