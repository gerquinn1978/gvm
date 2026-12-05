# Handover: P4-C01e-b — roster_validation partial migration onto PredicateSchema

## Status: Complete
## Commit: (pending)
## Branch: main

## Files Created
None.

## Files Modified
- `src/gvm_hooks/predicates/roster_validation.py` — SCHEMA constant (5 axes: 3
  required + 2 non-empty-string on path fields). `evaluate` defensive `_require`
  trio replaced with `_shared.reguard`. `validate_config` body for the path-field
  required/isinstance/non-empty axes replaced with `_shared.validate_config`;
  path-existence loop and `roster_globs` list-shape validation stay imperative.
  `_REQUIRED_STR_FIELDS` renamed to `_PATH_FIELDS` (M-1 from pass-1 review).
  Dead `_require` helper removed.
- `tests/unit/test_roster_validation.py` — +12 tests:
  - 10 symmetry parametrize tests (5 axes × 2 paths: validate_config + reguard)
  - 1 unknown-key rejection (validate_config path)
  - 1 unknown-key rejection (reguard path — added in pass 2 per I-1)
  Tripwire comment added to `_violate_axis` AssertionError branch (M-2).

## Tests (verified)
- 47 roster_validation tests pass (was 35; +12).
- Full unit suite: 1026 passed.
- Test command: `python -m pytest --ignore=tests/stress -q`.

Acceptance test Red/Green: TDD-1 exempted: internal helper / refactor, no
user-facing surface change (ADR-MH-04).

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)
Hard Gate 8 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

## Diff Summary
Net source: ~30 lines deleted from imperative `validate_config` body,
~32 lines added (SCHEMA declaration); `_require` helper (~15 lines) removed.
Test file: +~95 lines.

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 1), (2, 0)]`

Pass 1 (general-purpose + Fagan/Fowler/Brooks/McConnell/Beck/Python stack) found:
- **I-1 (Important)** — symmetry parametrize covered `SCHEMA.axes` but NOT the
  unknown-key rejection (which lives outside the axis tuple in `_shared.reguard`).
  A future refactor dropping the `extras` block from `reguard` would not be
  caught. **Fixed in pass 2**: added `test_evaluate_reguard_rejects_unknown_key`
  driving the reguard path with a typo'd key, asserting the bypass-hint suffix.
- **M-1 (Minor)** — `_REQUIRED_STR_FIELDS` constant name was misleading post-
  migration (now only drives the path-existence loop). **Fixed in pass 2**:
  renamed to `_PATH_FIELDS` with explanatory comment.
- **M-2 (Minor)** — `_violate_axis` AssertionError branch lacked a comment
  documenting the tripwire intent. **Fixed in pass 2**: comment added.

Pass 2: zero Critical/Important findings. Reviewer noted one pre-existing
type-hint observation on `_result_from_violations` (`tuple` not parameterised)
— pre-existing, out of scope, no action.

## Deviations from Spec
None. Partition matches the prep handover's downstream notes verbatim.

## Surfaced Requirements

**Behaviour change introduced (not a surfaced requirement — documented and
covered by tests):** `validate_config` now rejects unknown keys via
`_shared.validate_config`'s `accepted_keys` check. The legacy imperative body
silently ignored extra keys. The behaviour change aligns with
`feedback_no_silent_allows` and is covered by two new tests
(`test_validate_config_rejects_unknown_key`,
`test_evaluate_reguard_rejects_unknown_key`).

No production manifests carry extra keys for `roster-validation`
(grep `roster-validation` across `*.toml`/`*.json` confirms — only the project's
own `SKILL.rules.toml` references it and uses exactly the 3 accepted keys).

## Upstream Fixes
None.

## Notes for Downstream Chunks
- **P4-C01e-c (content_shape)**: xor-one-of cross-axes for path-form and
  assertion-kind; ~2 imperative remainders (traversal, glob-metachar).
- **P4-C01e-d (citation_extraction)**: most complex; named-group regex check
  stays imperative until a `regex-named-groups` constraint_kind is added.

## Retrospective
The partial-migration pattern (schema absorbs the simple axes, complex
remainders stay imperative below the schema call) works cleanly. The pass-1
review pointed up a genuine symmetry-test coverage gap (unknown-key only
tested on one path) that the symmetry parametrize couldn't catch because
unknown-key rejection isn't part of the axis tuple. The gap-fix surfaces
the general principle: cross-path symmetry tests must walk EVERY ConfigError
exit in `_shared.reguard`, not just the axis-derived ones. Logged as a
candidate for the gvm-hooks predicates lint CLI (P4-C01f).

TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).
