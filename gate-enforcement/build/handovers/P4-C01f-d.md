# Handover: P4-C01f-d — SCHEMA-inline (close 2 of 5 ADR-RA-013 drift findings)

## Status: Complete
## Commit: 8a74821 (Green + pass-1 fix); preceded by b75bd20 (Red)
## Branch: main

## Files Created

- `build/prompts/P4-C01f-d.md` (~80 lines)

## Files Modified

- `src/gvm_hooks/predicates/citation_extraction.py` — SCHEMA call site
  (lines ~89-101): inlined `required_keys` and `optional_keys` to literal
  `frozenset({...})`. Removed dead `_REQUIRED_TOP_LEVEL_KEYS` constant
  (no remaining consumers after the inline).
- `src/gvm_hooks/predicates/content_shape.py` — SCHEMA call site
  (line ~94): replaced `optional_keys=_PATH_FORM_KEYS | _ASSERTION_KEYS`
  (BinOp BitOr) with literal `frozenset({...})` covering the union of
  both alias sets. Module-level aliases retained (still consumed by
  `evaluate`).
- `tests/integration/test_cli_predicates_lint.py` — appended
  `test_predicates_lint_drift_no_schema_unextractable_findings`. Asserts
  positive anchor (`drift-spec-section-missing` still present) +
  absence of `drift-schema-unextractable` overall + per-predicate.
- `specs/forward-notes.md` — appended `### SCHEMA-inline chunk landed`
  subsection documenting the 7 newly-surfaced `drift-extra-key-code`
  findings (recursive-irony second wave) and the updated spec-edit
  scope (from 3 → 8 findings).

## Tests (verified)

- Acceptance test (this chunk): `test_predicates_lint_drift_no_schema_unextractable_findings` passes.
- Full predicates suite: passes (no regressions in per-predicate behaviour — schema runtime semantics identical to pre-inline).
- Full repo test suite ex-stress: 1121 passed, 10 skipped, 1 warning. Exit code 0.
- Pre-existing collection error in `tests/stress/test_audit_concurrency.py` is unrelated (verified via `git stash`).

Acceptance test Red commit: b75bd20
Acceptance test Green commit: 8a74821

## Test Command

`python -m pytest --ignore=tests/stress`

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command: `python -m gvm_hooks predicates lint --drift`
Exit code: 1 (expected — 10 drift findings remain pending the spec-edit chunk)

Structural assertions verified:
- `drift-schema-unextractable` does NOT appear in stderr for `citation-extraction`
  or `content-shape` (this chunk's contract).
- `drift-spec-section-missing` and `drift-extra-key-code` continue to appear
  (positive anchor — confirms the detector ran).
- Both schemas now reachable by AST extractor: 7 new `drift-extra-key-code`
  findings surfaced as a result, documented as the spec-edit chunk's expanded
  scope in `specs/forward-notes.md`.

## Diff Summary

3 source files modified; 1 prompt + 1 handover + forward-notes appended.

Diff budget delta: 0

## Code Review Findings

Review passes: [(1, 2), (2, 0)]

Pass 1 (2 Important):
- **citation_extraction.py:69-75** — `_REQUIRED_TOP_LEVEL_KEYS` dead after inline.
  Fixed: deleted the alias.
- **test_cli_predicates_lint.py (new test)** — absence-only assertions; could
  silently pass on empty stderr from a crashed `--drift` run.
  Fixed: added positive anchor `assert "drift-spec-section-missing" in stderr`.

Pass 2: 0 Critical/Important findings. Confirmed semantic equivalence on
all three inlined literals; parallel-site sweep clean across all 7
PredicateSchema call sites; content_shape.py comment block (lines 84-90)
describes contract not literal, no drift introduced by inlining.

## Deviations from Spec

None. The inline change preserves SCHEMA's runtime semantics (verified by
the per-predicate test suite).

## Surfaced Requirements

None new at the requirements layer. The SCHEMA-inline surfaced 7 additional
drift findings (recursive-irony second wave) which fall under the existing
spec-edit chunk's scope; documented in `specs/forward-notes.md` as scope
expansion (3 → 8 findings) rather than new requirements.

## Upstream Fixes

None. No modification to prior-chunk handovers; the original P4-C01f-c
handover stands and its forward-note section is amended forward, not
retroactively edited.

## Notes for Downstream Chunks

The spec-edit chunk (P4-C01f-e candidate) now has expanded scope per the
updated forward-note section. Recommended single change set:

1. Update `specs/rule-authoring.md` §4.3 `artefact-existence` — add
   `path_glob` bare-key line.
2. Update `specs/rule-authoring.md` §4.7 `citation-extraction` — add
   `path` and `path_glob` bare-key lines; remove the misleading
   `# or path_glob` inline comment on the existing `path` line.
3. Add new §4.X `content-shape` subsection — required `on_missing_file`,
   optional `path`/`path_glob`/`path_in_payload`/`must_match_regex`/
   `must_contain`/`must_be_valid_json`/`must_be_valid_toml`.
4. Add new §4.X `roster-validation` subsection — required
   `resolver_scripts_dir`/`roster_root`/`roster_globs`; no optional keys.
5. Add new §4.X `session-presence` subsection — required `anchor_tool`/
   `expected_tool`; optional `anchor_arg_match`/`expected_command_match`.
6. Co-edit `test_predicates_lint_drift_flag_surfaces_findings` to invert
   from "asserts findings" to "asserts clean" (`exit code 0`,
   `0 drift finding(s)` on stdout).

Run `python -m gvm_hooks predicates lint --drift` as the smoke; must
return exit 0 and report `0 drift finding(s)` on stdout.

realistic-fixture-not-applicable: pure inline refactor of two named SCHEMA
call sites; the dogfood detector itself IS the realistic-fixture variant —
it caught the very defect class this chunk closes. Per-predicate behavioural
test suites (unchanged) cover the runtime semantic surface.

## Retrospective

The chunk was small but the SCHEMA-inline opened up 7 previously-hidden
drift findings — second-wave recursive irony. The forward-note was amended
in the same chunk (rather than parking for the spec-edit chunk to
discover) so the next chunk's scope is unambiguous before it starts.

The independent review caught two Important issues (dead constant + weak
test) that the author missed: the dead-code grep was easy to verify after
the fact but the test-strengthening was a non-obvious improvement (positive
anchor against silent regression). Both fixes folded into the same Green
commit.
