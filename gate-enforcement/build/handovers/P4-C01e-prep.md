# Handover: P4-C01e-prep — Extend `PredicateSchema` with new constraint kinds (Path B)

## Status: Complete
## Commit: 681ce4e
## Branch: main

## Files Modified

- `src/gvm_hooks/predicates/_shared.py` — schema extension. Adds `_ConstraintKind` Literal values `"non-empty-string"`, `"int-positive"`, `"prefix"`; new `prefix: str | None = None` field on `Axis`; new `CrossAxis` NamedTuple + `_CrossAxisKind` Literal with `"must-differ"` + `"xor-one-of"`; new `cross_axes: tuple[CrossAxis, ...] = ()` field on `PredicateSchema`; new validators `validate_non_empty_string`, `validate_int_positive`, `validate_prefix`; new `_dispatch_cross_axis` walker; extended `_dispatch_axis` switch; bypass-hint suffix propagation in `reguard`'s per-axis try/except wrapper; cross-axis dispatch added to both `validate_config` (step 4) and `reguard` (after per-axis dispatch).
- `src/gvm_hooks/predicates/tool_sequence.py` — backfill: SCHEMA gains `Axis("within_next_n_calls", "int-positive", None)`; the P4-C01d Pass-1 I-3 imperative guard at evaluate-top removed (now schema-enforced); the imperative bool/int-positive check in validate_config's cross-axis layer removed (now in the schema axis).
- `tests/unit/test_shared.py` — extended ~280 lines: new tests for each validator (`validate_non_empty_string`, `validate_int_positive`, `validate_prefix`), schema-level `_EXT_SCHEMA` exercising all 3 new single-axis kinds through both `validate_config` and `reguard` (4 reguard tests covering int-positive/non-empty-string/prefix), `_MD_SCHEMA` + `_XOR_SCHEMA` for cross-axes through both entrypoints with field_name correctness asserts (I-2 strengthening), backwards-compat tests (`test_axis_prefix_field_defaults_to_none`, `test_schema_cross_axes_field_defaults_to_empty`), extended `_violate_axis` with branches for the 3 new kinds, `_TS_SCHEMA` synced with `tool_sequence.SCHEMA` (adds the new int-positive axis; M-3 drift fix), defensive `expected_field` simplification (only `"regex"` uses the dotted form).
- `tests/unit/test_tool_sequence.py` — `_violate_axis` extended with `"int-positive"` branch (True as canonical violator); `expected_field` computation simplified to handle all non-regex kinds uniformly; I-3 regression comment block rewritten to describe both the P4-C01d imperative-mirror fix AND the P4-C01e-prep schema backfill that replaced it (M-2 stale-comment fix).
- `specs/runtime-substrate.md` — ADR-RT-015 amendment. New row in PredicateSchema field table for `cross_axes`. Axis record description updated to 4 fields (adds `prefix`). New constraint_kind enumeration (7 values, 3 added) with semantics. New CrossAxis record description + kind enumeration.
- `specs/runtime-substrate.html` — paired HTML mirror of the same amendment.
- `specs/forward-notes.md` — appended `[consumed by P4-C01e-prep on 2026-05-23 — ...]` to the `## P4-C01e mid-chunk pause` entry. Documents which path (B) was selected and what landed.

## Files Created

- `build/prompts/P4-C01e-prep.md` — chunk prompt (Hard Gate 2).

## Tests (verified)

- Per-chunk: `test_shared.py` 92 tests (was 53; +39 new schema-extension + backwards-compat + I-1 reguard symmetry + I-2 field_name asserts).
- Full suite: 992 passed. Up from 951 prior to P4-C01e-prep. +41 net.
- Test command: `PYTHONPATH=src python3 -m pytest tests/ --ignore=tests/stress`

Acceptance test Red commit: TDD-1 exempted: internal helper, no user-facing surface change (ADR-MH-04).
Acceptance test Green commit: TDD-1 exempted: internal helper, no user-facing surface change (ADR-MH-04).

## Test Command

```
PYTHONPATH=src python3 -m pytest tests/unit/test_shared.py tests/unit/test_tool_sequence.py -v
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Hard Gate 8 exempted: ADR-MH-04 internal helper / refactor — no user-facing surface change. The schema extension is exercised by the new unit tests + by `tool_sequence` (the int-positive backfill consumer). External behaviour preserved by construction (backwards-compatible defaults on both `Axis.prefix` and `PredicateSchema.cross_axes`); the audit trail is the regression-suite pass.

## Diff Summary

```
build/prompts/P4-C01e-prep.md                 | 105 +++++
specs/runtime-substrate.html                  |  10 +-
specs/runtime-substrate.md                    |  20 +-
src/gvm_hooks/predicates/_shared.py           | 252 ++++++++++-
src/gvm_hooks/predicates/tool_sequence.py     |  40 +-
tests/unit/test_shared.py                     | 281 ++++++++++++-
tests/unit/test_tool_sequence.py              |  21 +-
7 files changed, 673 insertions(+), 91 deletions(-)
```

Diff budget delta: 0 (no SKILL.md changes).

## Code Review Findings

**Review passes:** `[(1, 2), (2, 0)]`.

### Pass 1 — 0 Critical, 2 Important, 3 Minor (all fixed)

**I-1 (Important — reguard symmetry not parametrised for `non-empty-string`/`prefix`).** `_violate_axis` in `test_shared.py` raised `AssertionError` on those kinds; the parametrised reguard symmetry test only exercised `_TS_SCHEMA`'s axes (which include `int-positive` after M-3 sync but not the other two new kinds). Consumer impact: a regression that silently removed `non-empty-string` or `prefix` dispatch from `reguard` would not be caught by the test suite. **Resolved by:** adding branches to `_violate_axis` for the 3 new kinds + adding 2 targeted reguard tests (`test_reguard_rejects_empty_string_axis_with_bypass_hint`, `test_reguard_rejects_bad_prefix_axis_with_bypass_hint`) exercising those axes through `_EXT_SCHEMA`. Expert framework: Fagan (defect-class completeness).

**I-2 (Important — `validate_config` docstring omits step 4; cross-axis reguard tests don't assert field_name).** The cross-axis dispatch step was added to `validate_config` and `reguard` but the docstring was not updated; a reader would not know cross-axes existed or where they ran in the order. Separately, the cross-axis reguard tests asserted only `"validate_config not called"` in the reason — not the `field_name`, so a regression mis-naming the raised field would pass silently. Consumer impact: predicate authors using the schema mechanism would not know cross-axes exist or that they run after per-axis dispatch; mis-named cross-axis errors would survive test coverage. **Resolved by:** adding step 4 to `validate_config` docstring (including the rationale for the "cross-axes after per-axis" ordering); adding `assert exc.value.field_name == "a vs b"` to `test_must_differ_reguard_with_bypass_hint` and `assert exc.value.field_name == "p|q|r"` to `test_xor_one_of_reguard_with_bypass_hint`. Expert framework: Fagan (contracts) + Brooks (conceptual integrity — the docstring is the contract statement).

**M-1 (Minor — CrossAxis partial-presence semantics undocumented).** When only one of the named `field_names` is present in config, the `must-differ` pairwise loop has nothing to compare and silently passes. For the canonical `paired_file` use case (both fields required), partial-presence is unreachable; for future optional-field must-differ usages, the silent-pass would surprise. **Resolved by:** extending the `CrossAxis` docstring with the partial-presence semantics block documenting the equality-when-both-present contract and pointing future predicate authors to pair with a required-key axis or xor-one-of when joint-presence is needed.

**M-2 (Minor — stale I-3 regression comment in `test_tool_sequence.py`).** The comment block above the 3 I-3 regression tests described the P4-C01d Pass-1 imperative-mirror fix ("re-guards at the top of `evaluate` AFTER `_shared.reguard` returns") as the current mechanism. After the P4-C01e-prep backfill, the actual mechanism is the schema's int-positive axis through reguard. **Resolved by:** rewriting the comment to describe both layers (P4-C01d imperative fix, P4-C01e-prep schema backfill that replaced it) and the tests' enduring role as regression coverage regardless of which mechanism enforces the constraint.

**M-3 (Minor — `_TS_SCHEMA` in `test_shared.py` stale).** After the `tool_sequence.SCHEMA` backfill added the int-positive axis, the in-test mirror was 8 axes vs the real schema's 9. The test_shared.py parametrise tests using `_TS_SCHEMA` were silently missing coverage of the int-positive axis through the shared module's entrypoints (coverage existed via `test_tool_sequence.py`'s parametrise over the real `tool_sequence.SCHEMA`, but the cross-mirror drift was a maintenance hazard). **Resolved by:** adding the int-positive axis to `_TS_SCHEMA` + drift-warning comment noting the mirror must stay in sync.

### Pass 2 — 0 Critical, 0 Important, 2 Minor (both polish, fixed)

**M-1 (Pass 2) — `_violate_axis` non-empty-string/prefix branches are dead code in current parametrise.** No correctness gap (targeted coverage exists via `_EXT_SCHEMA`), but future authors might assume the parametrise exercises those branches. **Resolved by:** comment annotations on each branch noting current unreachability + intent (future _TS_SCHEMA extensions can rely on the helper).

**M-2 (Pass 2) — orphaned I-2 comment displaced from its referent.** A Pass-1 comment about reguard symmetry sat ~230 lines from its referent test. **Resolved by:** moving the comment to immediately above `test_each_non_required_axis_raises_in_reguard`.

## Deviations from Spec

None. The schema extension is additive — existing predicates (`tool_sequence`, `session_presence`) need no schema changes; their schemas remain valid under the extended `_ConstraintKind` Literal (the new values are added, not replaced). The `tool_sequence` backfill is an *opportunistic* improvement enabled by the extension, not a deviation: removing the imperative I-3 guard and replacing it with the schema axis preserves external behaviour exactly (verified by the 3 I-3 regression tests still passing).

The spec amendment to ADR-RT-015 is documented as additive in the `.md` and `.html` versions; the `cross_axes` field carries a `no (default ())` Required column entry making the backwards-compat explicit.

## Surfaced Requirements

**S-3 (open) — conditional-required cross-axis kind.** `tool_sequence` still carries one imperative cross-axis check after this chunk: `expected_command_match` requires `expected_tool` (X requires Y when Z is present). This is a conditional-required pattern that doesn't fit `must-differ` or `xor-one-of`. A future schema extension could add a `"conditional-required"` cross-axis kind. Recommendation: defer to a later prep chunk if/when a second predicate needs the same pattern; do not add now to one-off scope.

**S-4 (open) — schema extension audit of paired_file/content_shape/citation_extraction validation surfaces.** Before P4-C01e fan-out resumes, audit each remaining predicate's `validate_config` to enumerate which axes the extended schema absorbs vs which stay imperative. The forward-note in `specs/forward-notes.md` ("P4-C01e mid-chunk pause") already lists the rough mapping; the per-predicate audit can sharpen it before the migration prompts are written.

## Upstream Fixes

`tool_sequence.py` validate_config + evaluate had imperative int-positive guards (P4-C01d I-3 fix) that this chunk's backfill removes. The change is upward-compatible (same external behaviour; same ConfigError shape); the 3 I-3 regression tests in `test_tool_sequence.py` were updated only through the `_violate_axis` helper extension and `expected_field` simplification — assertion text and behaviour unchanged.

## Notes for Downstream Chunks

**For P4-C01e fan-out (paired_file + roster_validation + content_shape + citation_extraction):**

- **paired_file** — required-keys + `non-empty-string` on `primary_path_arg`/`primary_suffix`/`pair_suffix` + `prefix=.` on `primary_suffix`/`pair_suffix` + `int-positive` on `within_next_n_writes` + `CrossAxis("primary_suffix","pair_suffix"), kind="must-differ", id="primary_suffix vs pair_suffix"`. Estimated imperative-layer remainder after migration: ~zero. Should be a clean schema-driven migration.
- **roster_validation** — required-keys + `non-empty-string` on `resolver_scripts_dir`/`roster_root` + (optionally non-empty `collision_advisory_path`) + path existence on `resolver_scripts_dir` (path-existence stays imperative; no schema kind for filesystem checks). Imperative-layer remainder: 1 check (path existence).
- **content_shape** — `xor-one-of("path","path_glob","path_in_payload")` + `xor-one-of("must_match_regex","must_contain","must_be_valid_json","must_be_valid_toml")` + traversal-check on `path`/`path_glob` (stays imperative; no schema kind for "no `..` traversal") + glob-metachar check on `path_glob` (stays imperative). Imperative-layer remainder: 2 checks (traversal, glob-metachar).
- **citation_extraction** — most complex; multiple regex blocks + chunk-form validation + named-group regex requirements. Schema absorbs the structural validation; the named-group regex check stays imperative until a `"regex-named-groups"` constraint_kind is added. Imperative-layer remainder: 2-4 checks depending on how lossy we accept the migration.

**For each fan-out chunk:** the existing predicate's symmetry-derivation parametrise pattern from `tool_sequence` and `session_presence` is the template. Walk the predicate's SCHEMA.axes through both `validate_config` and `reguard`; walk any `cross_axes` through both; assert the field_name shape per axis kind (regex → dotted `field.sub_key`; everything else → bare `field_name`; cross-axis → `id` string).

**For P4-C01f (`gvm-hooks predicates lint` CLI):** the ADR-RA-012 L2 bijection check now must walk axes AND cross_axes. The lint's symbol-table walker should recognise both Axis and CrossAxis as schema-declared rejection sites.

## Retrospective

**What went better than expected.** Pass 1 surfaced 2 Important findings (I-1, I-2), both genuine test-coverage gaps that the schema extension introduced. The fix discipline from P4-C01d held: surfaced via independent review pass, fixed in pass-2 prep, regression tests added that would catch the same defect class next time. The dogfood enrolment was live this whole chunk — Layer 3 ran for every Bash invocation in the build session and produced no false-positives on tool_sequence (the proving ground; the predicate I was actively refactoring).

**What was harder than expected.** The bypass-hint suffix propagation in `reguard` was non-obvious. The initial P4-C01d implementation set the suffix at the required-key raise site directly; this chunk needed to also append it on the per-axis `_dispatch_axis` raises (the per-axis dispatch doesn't know about bypass-hint, so the suffix had to be added by the `reguard` walker via try/except + re-raise). The 3 I-3 regression tests in `test_tool_sequence.py` caught the regression instantly — but only because they had been added in P4-C01d as I-3 regression coverage. Without those tests, the suffix loss would have shipped silently and surfaced as a downstream diagnostic regression. **The I-3 regression tests are now serving a wider purpose than their original scope**: they're the canonical anchor for "the bypass-hint suffix is preserved across mechanism changes." Worth keeping the comment block (M-2 rewrite) explicit about this.

**What would I do differently.** I should have surfaced the Path A/B decision via AskUserQuestion EARLIER in P4-C01e — at the start, before any migration work began. Instead, I migrated session_presence first then surfaced the question — committing one predicate as an "intermediate state" inside a multi-predicate chunk. The user's "no silent deferral" instruction caught this just in time. The discipline-improving lesson: when a chunk's spec scope spans N items and the user-decision shows up at item M < N, pause BEFORE item 1, not after item M. The forward-note from `specs/forward-notes.md` "P4-C01e mid-chunk pause" is the audit trail; the lesson for future chunks is to recognise the scope-decision shape at prompt-writing time, not at execution time.

TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).
