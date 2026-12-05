# Handover: P4-C01f-b — `predicates lint` L2 bijection check

## Status: Complete
## Commit: afd6ec8
## Branch: main

## Files Created
None.

## Files Modified
- `src/gvm_hooks/predicates/lint.py` — added L2 AST machinery:
  `_find_module_schema_call`, `_extract_axes_field_names`,
  `_find_evaluate_fn`, `_evaluate_uses_reguard`,
  `_extract_raised_field_names`, `_l2_check`. Wired into `lint()` after
  L1 and before L3 with `has_schema` carried in to avoid double parse.
  `Finding` docstring extended with full L2 vocabulary (missing-raise,
  extra-raise, schema-unextractable). `_module_has_schema` refactored
  to accept `ast.Module` (pass-1 M-1 fix).
- `tests/unit/test_predicates_lint.py` — +8 L2 tests:
  schema-delegation real-tree pass; hand-coded exact bijection; extra-
  raise fail; missing-raise fail; wrong field_name (both raises fire);
  sub_key composition (`elcm.cmd`); schema-unextractable via factory
  call; evaluate-missing silently skipped.
- `tests/integration/test_cli_predicates_lint.py` — docstrings updated
  to name L1 + L2 + L3 (pass-1 I-3 fix).

## Tests (verified)
- Full unit + integration suite: **1096 passed, 10 skipped** (was 1088 +
  10; net +8).
- 28 lint-suite tests pass (17 L1/L3 + 8 L2 + 3 acceptance).
- Test command: `python -m pytest --ignore=tests/stress -q`.

Acceptance test Red commit: **bfa425c** (`test: P4-C01f-b Red — L2
bijection failure cases [P4-C01f-b]`).
Acceptance test Green commit: **afd6ec8** (this commit).

## Test Command
```
python -m pytest tests/unit/test_predicates_lint.py tests/integration/test_cli_predicates_lint.py -v
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command:
```
PYTHONPATH=src python -m gvm_hooks predicates lint
```

Exit code: 0

Structural assertions verified:
- stdout: `predicates lint: OK (0 findings)\n`.
- stderr: empty.
- All 7 predicates pass L1 + L2 + L3.
- L2 schema-delegation regime confirmed across the real tree (all
  predicates call `_shared.reguard` once at the top of `evaluate`).

## Diff Summary
- `lint.py`: +~150 / -10 (L2 machinery + docstring extension + M-1
  refactor).
- `test_predicates_lint.py`: +~140 / -27 (8 new tests, 2 dead-constant
  removals from pass-1 I-2).
- `test_cli_predicates_lint.py`: docstring-only updates.

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 3), (2, 0)]`

Pass 1 (general-purpose + Brooks/Fagan/Fowler/McConnell/Beck/Hunt-Thomas/
Freeman-Pryce/Python stack): 0 Critical, 3 Important, 4 Minor.
- **I-1 (Important)** — missing "wrong field_name" test enumerated in
  prompt's TDD spec. Fixed: added `test_l2_handcoded_wrong_field_name_emits_both`.
- **I-2 (Important)** — dead module-level constants
  `_L2_SCHEMA_DELEGATING` + `_L2_HANDCODED_EXACT_BIJECTION` in test
  file (latent correctness trap — both used `SCHEMA = object()` rather
  than `PredicateSchema(...)` Call). Fixed: deleted both.
- **I-3 (Important)** — integration test docstring not updated per
  TDD-1 spec; L2 active in lint() but acceptance scope invisible.
  Fixed: module + function docstrings updated to name L1+L2+L3.
- **M-1 (Minor)** — double AST parse: `lint()` parsed source then
  `_module_has_schema(source)` parsed it again. Fixed: refactored
  `_module_has_schema` to accept `ast.Module`.
- **M-2 (Minor)** — `_evaluate_uses_reguard` matches any callable named
  `reguard`, not specifically `_shared.reguard`. Documented as
  deliberate design choice in the helper's docstring with rationale
  (bare-import support, future namespace rename tolerance, Fagan
  inspection as the false-positive backstop).
- **M-3 + M-4** — reviewer carried explicit "accept current behaviour"
  qualifier; kept per `feedback_fix_all_findings`.

Parallel-site sweep: grepped `_module_has_schema` (2 refs only:
definition + caller). Grepped `_evaluate_uses_reguard` documentation
pattern (no sibling functions with similarly-broad AST matches lacking
rationale). Clean.

Pass 2: 0 Critical, 0 Important. All pass-1 fixes verified correct.
Converged.

## Deviations from Spec

**L2 schema-delegation regime extends ADR-RA-012's literal text.**
ADR-RA-012 §L2 says "L2 asserts a bijection between the schema's
declared axis set (`SCHEMA.axes`) and the set of `ConfigError`-raising
sites inside the predicate's `evaluate` function." A literal reading
would fail every shipped predicate, because the canonical post-fan-out
pattern delegates all per-axis raises to `_shared.reguard` — there are
zero lexical `raise ConfigError` statements inside any shipped
`evaluate`. P4-C01f-b interprets the rule as applying to the
**hand-coded regime** only (predicates that bypass the schema
mechanism). The **schema-delegation regime** is recognised as
satisfying the bijection by construction. This interpretation is
consistent with ADR-RT-015's premise that the schema mechanism removes
the *need* for the symmetry check (the rule is the lint's bypass-
detection backstop, not the everyday case).

Recorded here so future readers can challenge. If a reviewer concludes
the literal reading should prevail, the `_evaluate_uses_reguard` branch
in `_l2_check` is the single deletion point and every shipped
predicate would then need explicit per-axis raises in `evaluate` —
defeating the purpose of P4-C01d's refactor.

## Surfaced Requirements
None.

## Upstream Fixes
None this chunk. P4-C01f-a's artefact_existence migration is now
implicitly covered by L2 — confirmed via the real-tree pass test.

## Notes for Downstream Chunks

**P4-C01f-c (--drift D1/D2)** — the final slice. Implementation notes:
1. `--drift` is an opt-in flag on the existing `predicates lint`
   subcommand. The default (no flag) runs L1+L2+L3 only.
2. D1 reads spec §4 fenced TOML blocks from
   `specs/rule-authoring.md` and compares the set of TOML keys against
   `SCHEMA.required_keys | SCHEMA.optional_keys` (i.e. `accepted_keys`).
3. D2 reads `# required` / `# optional` annotations on individual TOML
   keys (colon-tolerant grammar: `^\s*#\s*(required|optional)\b(:.*)?$`)
   and compares against `SCHEMA.required_keys` / `SCHEMA.optional_keys`.
4. D2 launch precondition: predicates whose §4 block carries no
   annotations skip D2 silently with a one-line stderr note. As of
   2026-05-23 only §4.1 (`tool-sequence`) carries annotations; §4.2..§4.7
   are skipped.
5. AST extraction for D1: the schema's `required_keys` and
   `optional_keys` kwargs are `frozenset({...})` calls — extract the
   string-literal elements. Same pattern as `_extract_axes_field_names`
   but simpler.
6. Locate spec §4 by anchor `## 4. Predicate Library — Config Schemas`
   then walk forward parsing `### 4.N <predicate-type>` headers and
   the next `\`\`\`toml ... \`\`\`` fenced block under each.
7. Per `feedback_no_silent_allows`: when `--drift` is set and a spec
   §4 subsection is missing for a registered predicate, emit
   `drift:spec-section-missing` rather than silently passing.
8. Wire format check_ids: `drift-extra-key-spec`, `drift-extra-key-code`,
   `drift-required-mismatch`, `drift-optional-mismatch`, `drift-spec-
   section-missing`.

**Schema-unextractable check_id is the safe-harbour for future
non-literal schemas.** If a predicate ever wants to build SCHEMA
programmatically (e.g. via a helper factory for a family of related
predicates), the lint will surface `schema-unextractable` rather than
silently failing the bijection. Future authors can then either inline
the literal or extend the lint to handle the new construction pattern
— surfaced not silenced.

## Retrospective

L2 is the heart of P4-C01f. Two design decisions shaped the slice:
1. **Schema-delegation regime.** Choosing to recognise
   `_shared.reguard(config, schema=SCHEMA)` as satisfying the
   bijection by construction was the only practical interpretation
   given the post-fan-out codebase. The alternative — re-introducing
   per-axis raises in every `evaluate` body — would have undone
   P4-C01d/e's entire premise. This is a meaningful extension of the
   ADR-RA-012 text; recorded as a Deviation so reviewers can
   challenge.
2. **`schema-unextractable` over silent pass.** When the AST extractor
   cannot statically resolve `axes=(...)`, the safe-harbour is a
   surfaced finding, not a pass. `feedback_no_silent_allows` is the
   governing rule.

Pass-1 produced three Important findings — higher than recent fan-out
slices. Two were spec-fidelity gaps (TDD spec enumerated a test that
wasn't written; TDD-1 spec named a docstring update that wasn't done).
One was a latent correctness trap in test fixtures (dead constants
that, if revived by a future author, would produce silently-wrong
behaviour). The pattern: when the prompt is precise about what tests
and docs to include, the chunk-author's adherence is the load-bearing
discipline — and pass-1's Fagan inspection caught the discipline gap.

The pass-1 fixes were small and tractable; pass-2 converged immediately.
This is the natural shape when the convergence loop is run in good
faith rather than truncated after pass-1.

TDD-1 satisfied: the L2 failure-case unit tests were written first,
committed Red at bfa425c, and transitioned Green at afd6ec8.
Acceptance signal at the integration level: the real-tree clean test
continues to pass with L2 active.

TDD-3 satisfied: parsing-domain realistic-fixture variants present —
sub_key composition (`elcm.cmd`); schema-unextractable via factory
call. Both branches of the L2 machinery covered.
