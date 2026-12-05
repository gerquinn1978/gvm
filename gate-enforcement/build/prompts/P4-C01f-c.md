# Build Prompt: P4-C01f-c — `predicates lint --drift` (D1 + D2)

## Chunk Summary

Third and final slice of P4-C01f. Adds ADR-RA-013 spec/code drift
detector as `--drift` opt-in flag on the existing `gvm-hooks predicates
lint` CLI from P4-C01f-a/b.

Two checks:

- **D1 — Accepted keys equal.** For each registered predicate, the set
  of TOML keys in the spec §4 fenced block MUST equal
  `SCHEMA.required_keys | SCHEMA.optional_keys`. Extra on either side →
  finding.
- **D2 — Required/optional alignment.** A §4 key annotated
  `# required` (colon-tolerant `# required: prose`) MUST appear in
  `SCHEMA.required_keys`; `# optional` MUST appear in
  `SCHEMA.optional_keys`. Annotation grammar:
  `^\s*#\s*(required|optional)\b(:.*)?$`. Predicates whose §4 block
  carries no annotations skip D2 silently with a one-line stderr note
  (per ADR-RA-013 launch precondition; as of 2026-05-23 only §4.1
  `tool-sequence` is annotated).

Per `feedback_no_silent_allows`: registered predicates whose spec §4
subsection is absent emit `drift-spec-section-missing`, not a silent
pass.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | *Mythical Man-Month* | Conceptual integrity — third slice integrates with the existing CLI subcommand wire format |
| Fagan | Software inspection | D1/D2 are the mechanical inspection for spec/code drift |
| Fowler | *Refactoring* | Drift detection codifies the §4↔SCHEMA single-source invariant |
| McConnell | *Code Complete* | Markdown parsing without external libs; AST extraction extends P4-C01f-b patterns |
| Beck | TDD | Outside-in acceptance test (real tree --drift exit code) + synthetic-fixture unit tests |
| Freeman & Pryce | *GOOS* | Subprocess-driven acceptance test |
| Hunt & Thomas | DRY | Reuse `_module_has_schema`, `_find_module_schema_call`, and existing AST helpers |
| Python stack | re, ast, pathlib | Regex annotation parser; AST `frozenset({...})` literal extraction |

## Git Strategy

Current branch.

## Dependencies

- P4-C01f-a (53b249a) — `predicates lint` CLI + L1 + L3.
- P4-C01f-b (afd6ec8) — L2 bijection + AST extraction infrastructure.

## Spec Excerpt

**ADR-RA-013 (rule-authoring.md §3.13).** D1 and D2 quoted verbatim
above. Composes with ADR-RA-012: same CLI subcommand, opt-in flag
adds spec-file IO that the symmetry check does not need.

**Spec §4 structure.** Anchor: `## 4. Predicate Library — Config
Schemas` (line 485). Subsections `### 4.N <predicate-type>` (lines 489,
504, 527, 537, 548, 558, 570, 616). Each carries a fenced ```toml ...
``` block with `[rules.predicate.config]` keys. Only §4.1 `tool-
sequence` carries `# required:` / `# optional:` annotations on every
key (D2 active). §4.2..§4.8 lack annotations → D2 skips with stderr
note.

**Real-tree expectation.** D1 will surface drift findings on the
current codebase:
- `session-presence` and `roster-validation` are registered in
  `predicates/__init__.py::REGISTRY` but have NO §4 subsection →
  `drift-spec-section-missing` for each.
- `artefact-existence` SCHEMA includes `path_glob` (optional) but
  §4.3's fenced block only declares `path` and `must_exist` →
  `drift-extra-key-code: path_glob`.
- `content-shape` SCHEMA includes `path_glob`, `path_in_payload`,
  `must_contain`, `must_be_valid_json`, `must_be_valid_toml` not in
  §4.4's fenced block → multiple `drift-extra-key-code`.
- `citation-extraction` SCHEMA may have keys not in §4.7's primary
  fenced block (the §4.7 field-table describes additional keys; D1
  reads the FENCED BLOCK only, per ADR-RA-013).

These findings are the dogfood signal — the framework catches its own
drift. Surface to user post-build for triage (do NOT silently fix in
this chunk).

## TDD Approach

User-facing chunk (CLI surface change). TDD-1 applies.

1. **Outside-in acceptance test (FIRST deliverable).** Extend
   `tests/integration/test_cli_predicates_lint.py`:
   - `test_predicates_lint_drift_flag_surfaces_findings` — invoke
     `predicates lint --drift` against the real tree, assert exit != 0
     (real-tree drift exists today), assert stderr names at least
     `drift-spec-section-missing` for `session-presence` and
     `drift-extra-key-code` for `artefact-existence:path_glob`.
   - `test_predicates_lint_drift_unknown_flag_exits_usage_error` —
     `predicates lint --bogus` exits 2.
   - The pre-existing `test_predicates_lint_real_tree_exits_clean`
     remains untouched (without `--drift` still exits 0).

2. **Unit tests for D1/D2** (`tests/unit/test_predicates_lint.py`):
   - **D1 pass:** synthetic predicate; §4 fenced block keys = SCHEMA
     accepted keys → no drift finding.
   - **D1 fail extra-key-spec:** spec fenced block has a key the
     SCHEMA does not declare → `drift-extra-key-spec: <key>`.
   - **D1 fail extra-key-code:** SCHEMA declares a key absent from §4
     fenced block → `drift-extra-key-code: <key>`.
   - **D1 fail spec-section-missing:** registered predicate has no §4
     subsection → `drift-spec-section-missing: <predicate>`.
   - **D2 pass:** §4 annotations match SCHEMA required/optional sets.
   - **D2 fail required-mismatch:** key annotated `# required` in spec
     but in `SCHEMA.optional_keys` → `drift-required-mismatch: <key>`.
   - **D2 fail optional-mismatch:** key annotated `# optional` in spec
     but in `SCHEMA.required_keys` → `drift-optional-mismatch: <key>`.
   - **D2 silent skip:** §4 fenced block carries no annotations → no
     D2 findings; stderr note emitted (assert via captured `LintReport`
     `d2_skipped_predicates` field).
   - **D2 colon-tolerant grammar:** `# required: prose form` and
     `# required` (bare) both recognised.
   - **Realistic-fixture (TDD-3, parsing domain):** spec markdown
     with two §4 subsections, annotations mixing colon and bare forms,
     blank lines inside fenced block, comment-only lines. Parser must
     handle all without crash.

3. **Implementation in `lint.py`:**
   - `_parse_spec_section_4(spec_path: Path) -> dict[str, SpecSection]`
     — locate the `## 4. Predicate Library` anchor, walk
     `### 4.N <predicate-type>` headers, capture the next ```toml ...
     ``` fenced block per subsection. `SpecSection` = dataclass with
     `predicate_type`, `keys: dict[str, KeyAnnotation]`,
     `has_annotations: bool`.
   - `_parse_fenced_toml_block(lines) -> dict[str, KeyAnnotation]` —
     parse `key = value  # required: prose` lines via the line-level
     annotation grammar `^\s*#\s*(required|optional)\b(:.*)?$`. Apply
     to the inline trailing comment portion of each `key = value` line
     (the `# required` form appears AFTER the value, not on its own
     line). `KeyAnnotation` = enum-like literal {`required`,
     `optional`, `unannotated`}.
   - `_extract_schema_accepted_keys(tree) -> tuple[KeySets, bool]` —
     extract `required_keys=frozenset({...})` and
     `optional_keys=frozenset({...})` from the module-scope `SCHEMA =
     PredicateSchema(...)` call. AST-only. Mirrors
     `_extract_axes_field_names` from P4-C01f-b.
   - `_d1_check(spec_keys, schema_required, schema_optional,
     predicate_type) -> Iterable[Finding]` — set comparisons.
   - `_d2_check(spec_annotations, schema_required, schema_optional,
     predicate_type) -> Iterable[Finding]` — per-annotated-key check.
     Returns empty iterator when `has_annotations=False`; the caller
     records the skip.
   - `drift_lint(predicates_dir, registry, spec_path) -> DriftReport`
     — orchestrates D1+D2. `DriftReport` carries `findings: tuple[...]`
     plus `d2_skipped_predicates: tuple[str, ...]` (for stderr note +
     test assertions).

4. **Wire into `__main__.py`:**
   - Parse `--drift` flag in `_cmd_predicates`. Position-agnostic:
     `predicates lint --drift`. Unknown flags → exit 2 + usage.
   - When `--drift` is set: locate `specs/rule-authoring.md` (look up
     from `Path(__file__).resolve()` to the project root). Run
     `drift_lint` AFTER the existing L1+L2+L3 lint; merge findings.
   - Spec-path resolution: walk up from the gvm_hooks package dir
     until a directory containing both `src/gvm_hooks/` and
     `specs/rule-authoring.md` is found. If not found, emit a clear
     stderr error and exit 1 (do NOT silently degrade — per
     `feedback_no_silent_allows`).

5. **Hard Gate 8 smoke.** Two invocations:
   - `PYTHONPATH=src python -m gvm_hooks predicates lint` (no flag) →
     exit 0 (existing smoke; --drift code path inert).
   - `PYTHONPATH=src python -m gvm_hooks predicates lint --drift` →
     exit != 0 with documented findings. The non-zero exit IS the
     expected smoke outcome on the dogfood project; the contract is
     "findings surface" not "no findings exist". Document literal
     stderr substrings asserted in the smoke.

## Hard Gate 8 — Acceptance smoke

Smoke commands:

```
PYTHONPATH=src python -m gvm_hooks predicates lint
PYTHONPATH=src python -m gvm_hooks predicates lint --drift
```

Structural assertions:

- First invocation: exit 0; stdout contains `OK (0 findings)`.
- Second invocation: exit != 0; stderr contains at minimum:
  - `drift-spec-section-missing` for `session-presence`
  - `drift-spec-section-missing` for `roster-validation`
  - `drift-extra-key-code` for `artefact-existence:path_glob`
- stderr `D2 skipped` note present for non-§4.1 predicates that lack
  annotations.

## Review Criteria

- **AST-only, regex-only — no markdown library, no execution.**
  Markdown parsing is line-level state machine (find header, find
  fence, capture until close-fence). Annotation grammar is the
  documented regex; no fancier parser needed.
- **D1 reads the FENCED BLOCK keys only**, not field-table prose or
  inline `# or X` comments. The spec authoring contract per ADR-RA-013
  is the fenced block; the table is human-readable supplementary doc.
- **`re.escape` not relevant here** — D1/D2 do not interpolate
  user-provided strings into regex; the only regex is the static
  annotation grammar.
- **AST extractor for `frozenset({...})`** must handle:
  - `frozenset({"a", "b"})` — Call(Name "frozenset") with one Set arg.
  - `frozenset(_REQUIRED_TOP_LEVEL_KEYS)` — Call with Name arg →
    unextractable; emit `drift-schema-unextractable` (composes with
    P4-C01f-b's check_id).
  - `frozenset()` — empty, valid.
  - `_PATH_FORM_KEYS | _ASSERTION_KEYS` — BinOp(BitOr) with Name
    operands → unextractable.
- **D2 silent-skip is logged**, not invisible — emitted as a one-line
  stderr note alongside the findings AND recorded in
  `DriftReport.d2_skipped_predicates`. Tests assert the recorded list.
- **Parallel-site sweep on every fix** (rule 26). After fixing any
  finding, grep for the same defect class at sibling sites in lint.py,
  __main__.py, and tests.
- **TDD-1 outside-in acceptance test first.** Red→Green commits both
  recorded.
- **TDD-3 realistic-fixture variant** — the multi-subsection mixed-
  annotation spec fixture covers the parsing-domain edge cases.
- **check_id partition** (per P4-C01f-a M-1 pattern): each fault class
  gets a distinct check_id. Vocabulary for this chunk:
  - `drift-spec-section-missing` — registered, no §4 subsection.
  - `drift-extra-key-spec` — key in spec block, not in SCHEMA accepted.
  - `drift-extra-key-code` — key in SCHEMA accepted, not in spec block.
  - `drift-required-mismatch` — `# required` annotation; SCHEMA says
    optional.
  - `drift-optional-mismatch` — `# optional` annotation; SCHEMA says
    required.
  - `drift-schema-unextractable` — required/optional keys cannot be
    statically extracted.
- **No fixes to surfaced real-tree drift in this chunk.** The chunk's
  contract is "ship the detector". Real findings on artefact-existence,
  content-shape, citation-extraction, session-presence, roster-
  validation surface to user post-build for triage (separate
  chunks/forward-notes will resolve).
