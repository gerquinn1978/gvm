# Build Prompt: P4-C01f-d — SCHEMA-inline (close 2 of 5 ADR-RA-013 drift findings)

## Chunk Summary

Closes findings #4 and #5 from `gvm-hooks predicates lint --drift` (per
P4-C01f-c forward-note triage). The AST-only extractor in `lint.py` refuses
non-literal `frozenset(...)` constructions (Name arg → unextractable,
BinOp BitOr → unextractable). Two predicates currently use such forms:

- `citation_extraction.py`: `required_keys=frozenset(_REQUIRED_TOP_LEVEL_KEYS)`,
  `optional_keys=frozenset(_PATH_FORM_KEYS)` — Name arg.
- `content_shape.py`: `optional_keys=_PATH_FORM_KEYS | _ASSERTION_KEYS` — BinOp.

Replace with literal `frozenset({...})` at each SCHEMA call site. Keep the
module-level tuple/frozenset aliases — they are consumed by other functions
in each module (verified: `citation_extraction.py:154`, `content_shape.py:150/230/252`).

Conceptual integrity (Brooks): the other 5 predicates use literal-set form.

## Expert Panel

| Expert | Work | Role in This Chunk |
|---|---|---|
| Brooks | Mythical Man-Month — conceptual integrity | Confirm the inline-literal form matches the other 5 predicates. |
| Beck | TDD | Red→Green via acceptance test asserting drift exit 0 on the two predicates. |
| Fowler | Refactoring | Inline-Variable-at-call-site; preserve external semantics. |
| McConnell | Code Complete | Minimise diff; touch only the SCHEMA call site. |

## Git Strategy

Current branch (main) — small refactor, no parallelism.

## Dependencies

- P4-C01f-c (commit 8899a28) — ships `--drift` flag + AST extractor.

## Deliverables

1. `tests/integration/test_cli_predicates_lint.py` — new acceptance test asserting
   `citation-extraction` and `content-shape` no longer appear with
   `drift-schema-unextractable` in stderr after the change.
   (TDD-1: written first, fails until inline edits land.)
2. `src/gvm_hooks/predicates/citation_extraction.py` — inline `required_keys`
   and `optional_keys` to literal `frozenset({...})`.
3. `src/gvm_hooks/predicates/content_shape.py` — inline `optional_keys` to
   literal `frozenset({...})` covering `_PATH_FORM_KEYS | _ASSERTION_KEYS`.

## Spec Excerpt

From `specs/rule-authoring.md` ADR-RA-013 — D1 accepted-keys symmetry check
requires extracting `SCHEMA.required_keys | optional_keys`. The AST extractor
walks `frozenset(...)` Call nodes; only literal `Set` args are extractable
(see `_extract_keyword_frozenset` in `predicates/lint.py`).

## TDD Approach

1. **Write the failing acceptance test.** Confirm the test asserts that
   `--drift` stderr no longer contains the two `drift-schema-unextractable`
   findings (count-down assertion against the current 5-finding baseline).
2. Run → confirm Red. Capture commit SHA.
3. Edit `citation_extraction.py` SCHEMA call: replace
   `frozenset(_REQUIRED_TOP_LEVEL_KEYS)` with literal set; same for
   `_PATH_FORM_KEYS`.
4. Edit `content_shape.py` SCHEMA call: replace BinOp with literal
   `frozenset({"path","path_glob","path_in_payload","must_match_regex","must_contain","must_be_valid_json","must_be_valid_toml"})`.
5. Re-run acceptance test → confirm Green.
6. Run full predicates test suite — confirm no regressions on per-predicate
   behavioural tests (the schema's runtime semantics are identical).

TDD-3 realistic-fixture: this chunk is a pure-refactor closing a known
defect surfaced by --drift; the variant the dogfood detector caught IS the
realistic fixture. Tag handover `realistic-fixture-not-applicable: pure
inline refactor of two named SCHEMA call sites; existing drift detector +
per-predicate test suite cover the surface`.

## Review Criteria

- **Conceptual integrity** (Brooks) — both edits match the literal-frozenset
  form used by `artefact_existence`, `paired_file`, `roster_validation`,
  `session_presence`, `tool_sequence`.
- **No semantic drift** (Fowler) — required/optional sets must equal what
  the prior form computed: `frozenset(_REQUIRED_TOP_LEVEL_KEYS)` produces
  `frozenset({"citation_pattern","allowed_expert_roster_path","resolver_scripts_dir","expected_log_command_match","within_next_n_calls"})`;
  `frozenset(_PATH_FORM_KEYS)` (tuple form) produces
  `frozenset({"path","path_glob","path_in_payload"})`;
  `_PATH_FORM_KEYS | _ASSERTION_KEYS` (content-shape) produces
  the union of the path-form and assertion key sets above.
- **Parallel-site sweep** (rule 26): grep for any other call sites using
  `frozenset(_NAME)` or `_A | _B` form passed to `PredicateSchema(...)`. If
  found, fix them in this chunk.
- **Surface preservation** (McConnell) — no behavioural change; existing
  per-predicate tests must pass unchanged.
