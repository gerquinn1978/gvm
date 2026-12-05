# Handover: P4-C01f-c — `predicates lint --drift` (D1 + D2)

## Status: Complete
## Commit: c1f31c9 (chunk tip; feat at f9a1e04)
## Branch: main

## Files Created
- `build/prompts/P4-C01f-c.md` — chunk prompt.

## Files Modified
- `src/gvm_hooks/predicates/lint.py` — added the D1/D2 drift detector:
  `SpecSection`, `DriftReport`, `KeyAnnotation` literal, the
  annotation regex `_ANNOTATION_RE`, the §4 anchor/subsection/fence
  patterns, `_strip_inline_comment` (quote-aware splitter),
  `_parse_fenced_toml_block`, `_parse_spec_section_4`,
  `_extract_keyword_frozenset`, `_extract_schema_accepted_keys`,
  `_d1_check`, `_d2_check`, `drift_lint`, `render_drift_report`. New
  imports: `re`, `types`, `Literal`, `Mapping`.
- `src/gvm_hooks/__main__.py` — extended `_cmd_predicates` with
  `--drift` flag parsing (rejects unknown flags with exit 2 + usage),
  added `_resolve_spec_path` helper, extended `_PREDICATES_USAGE`.
- `tests/unit/test_predicates_lint.py` — +17 D1/D2 unit tests
  including parser, AST extractor, D1 happy-path + 3 failure modes,
  D2 happy-path + 2 mismatch modes, D2 silent-skip, colon-tolerance,
  unextractable schema, realistic-mixed-fixture (TDD-3), 3 render
  tests, and pass-1/pass-2 regression tests (M-4, M-5, M-1 covered,
  N-1 hyphenated-key parser test).
- `tests/integration/test_cli_predicates_lint.py` — +2 acceptance
  tests (`--drift` surfaces findings; unknown flag exits 2). Module
  docstring updated to cover ADR-RA-013.

## Tests (verified)
- Full unit + integration suite: **1120 passed, 10 skipped** (was
  1096; net +24: +20 lint unit tests + +2 lint integration tests +
  +2 pass-1/pass-2 follow-on tests).
- 53 lint-suite tests pass (17 L1/L3 + 8 L2 + 5 integration + 23 D1/D2).
- Test command: `python -m pytest --ignore=tests/stress -q`.

Acceptance test Red commit: **ecd2c7a** (`test: P4-C01f-c Red —
--drift acceptance tests [P4-C01f-c]`).
Acceptance test Green commit: **f9a1e04** (`feat: P4-C01f-c —
predicates lint --drift D1/D2 [P4-C01f-c]`).

## Test Command
```
python -m pytest tests/unit/test_predicates_lint.py tests/integration/test_cli_predicates_lint.py -v
```

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Two smoke invocations (both required by the chunk's contract):

Smoke A (drift inert):
```
PYTHONPATH=src python -m gvm_hooks predicates lint
```
Exit code: 0
Stdout contains: `predicates lint: OK (0 findings)`.

Smoke B (drift active):
```
PYTHONPATH=src python -m gvm_hooks predicates lint --drift
```
Exit code: 1
Stdout contains: `predicates lint --drift: 5 drift finding(s)`.
Stderr contains (verified literal substrings):
- `artefact-existence:drift-extra-key-code: ... 'path_glob' ...`
- `citation-extraction:drift-schema-unextractable: ... not a literal frozenset({...}) ...`
- `content-shape:drift-schema-unextractable: ... not a literal frozenset({...}) ...`
- `roster-validation:drift-spec-section-missing: ...`
- `session-presence:drift-spec-section-missing: ...`
- `D2 skipped for: artefact-existence, paired-file (no \`# required\` / \`# optional\` annotations ...)`

Both contracts hold. The non-zero exit on Smoke B IS the documented
acceptance outcome (recursive-irony dogfood signal — the framework
catches its own drift). The handover treats five surfaced findings as
Surfaced Requirements rather than chunk-internal defects.

## Diff Summary
- `lint.py`: +~290 / -1 (D1/D2 machinery; pass-1 M-1/M-3 + pass-2 N-2
  refactors).
- `__main__.py`: +~50 / -10 (flag parsing, spec path resolver,
  drift wiring).
- `test_predicates_lint.py`: +~330 / -1 (23 new tests across parser,
  extractor, D1/D2 surfaces, and regression coverage).
- `test_cli_predicates_lint.py`: +~30 (2 acceptance tests, docstring).

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 0), (2, 0)]` for Critical/Important.

Pass 1 (general-purpose with full GVM expert panel — Brooks, Fagan,
Fowler, McConnell, Beck, Freeman & Pryce, Hunt & Thomas, Python
stack): 0 Critical, 0 Important, 5 Minor.

Per `feedback_fix_all_findings` (no "no action" qualifiers on any
Minor in pass 1), all 5 fixed:
- **M-1 (Minor)** — `drift-schema-unextractable` reason text
  misleading when SCHEMA absent entirely (L1 territory). Fixed:
  `drift_lint` now checks `_module_has_schema(tree)` first and
  silently skips drift for that predicate; L1's `schema-missing`
  covers. New test `test_d1_skips_drift_extraction_when_schema_absent`
  pins the behaviour.
- **M-2 (Minor)** — `_TOML_KEY_RE` excluded hyphens in TOML bare keys
  (latent false-positive: a future `path-glob` spec key would be
  silently dropped, producing a false `drift-extra-key-code`). Fixed:
  added `-` to the character class.
- **M-3 (Minor)** — `SpecSection(frozen=True)` held a mutable dict.
  Fixed: `keys: Mapping[str, KeyAnnotation]` wrapped in
  `types.MappingProxyType` at construction in `_parse_spec_section_4`.
- **M-4 (Minor)** — missing test for "subsection header present, no
  fenced block" branch. Fixed: added
  `test_d1_subsection_present_but_no_fenced_block` which proves the
  case surfaces as `drift-spec-section-missing` AND parser doesn't
  bleed across subsections (proven via a second predicate that does
  have a fence block, which remains clean).
- **M-5 (Minor)** — missing test for "spec anchor missing entirely"
  branch. Fixed: added `test_d1_spec_anchor_missing`.

Parallel-site sweep on pass-1 fixes: grepped `frozenset()` usages
across `lint.py` (4 hits: 3 in `_extract_keyword_frozenset` return
paths + 1 in `_extract_schema_accepted_keys` initial return — all
intentional empty-set returns, not bugs). Grepped `_TOML_KEY_RE`
references (2: definition + use). Grepped `MappingProxyType` (1: the
new usage). Clean.

Pass 2 (same panel; verification of M-1..M-5 + fresh scan): 0
Critical, 0 Important. Three Minor (N-1 hyphenated-key test gap,
N-2 CRLF-survival risk in subsection regex, N-3 ambiguous
exit-code attribution in dual-report output) and one explicit
nitpick (N-4 unused variable).

Triage:
- **N-1 (Minor)** — fixed: added
  `test_parse_fenced_toml_block_hyphenated_bare_key` to pin the M-2
  regex extension against regression.
- **N-2 (Minor)** — fixed: `_parse_spec_section_4` now strips `\r`
  per-line up front via `lines = [ln.rstrip("\r") for ln in
  text.split("\n")]` so CRLF spec files parse identically to LF
  files. Defensive fix — the repo is LF today.
- **N-3 (Minor)** — reviewer explicitly noted "the logic is sound"
  and the concern is UX-only; the current output already
  distinguishes the two summary lines via prefix (`predicates lint:`
  vs `predicates lint --drift:`). Per `feedback_fix_all_findings`
  the reviewer's "logic is sound" + "borderline Minor/Nitpick"
  language qualifies as a no-action signal. Kept current behaviour.
- **N-4 (Nitpick)** — explicit "below quality gate" /
  "no functional defect" reviewer language. Skipped per
  `feedback_fix_all_findings`.

Pass 2 convergence verified: the Critical/Important count stayed at
0 across both passes. Hard Gate 3's terminal condition (zero
Critical/Important) was met by pass 1 itself; the additional fixes
were `feedback_fix_all_findings` discipline, not gate enforcement.

## Deviations from Spec

**None this chunk** — the L2 schema-delegation regime extension
(recorded in P4-C01f-b's handover) carries forward unchanged. D1/D2
implement ADR-RA-013 literally; the spec's "as of 2026-05-23 only
§4.1 carries annotations; §4.2..§4.7 are skipped" launch precondition
is honoured by the `DriftReport.d2_skipped_predicates` field (today:
`artefact-existence, paired-file` — tool-sequence is fully annotated;
the unextractable trio and the missing-section pair short-circuit
before D2 runs).

## Surfaced Requirements

Five surfaced findings from Smoke B against the real tree.
**Triage status: open — awaiting user disposition.** These ARE the
chunk's deliverable in the dogfood sense (the recursive-irony
defect class the framework was built to catch), but each requires a
follow-on chunk for resolution. Per shared rule 27, surfaced ⇒ user
decides whether to promote to `requirements/requirements.md` or
route to a forward-note channel.

1. **`artefact-existence:drift-extra-key-code: path_glob`** —
   `artefact_existence.py` SCHEMA includes `path_glob` in optional
   keys; spec §4.3's fenced block declares only `path` + `must_exist`
   (with a prose `# or path_glob` inline note). Triage options:
   - update §4.3 fenced block to include `path_glob` (lock-step the
     spec to the code; the prose `# or` comment is misleading);
   - remove `path_glob` from the SCHEMA (only `path` form supported
     — but tests/runtime may depend on `path_glob`, must verify);
   - add an HG7-EX-KEEP marker explaining the deliberate divergence.
2. **`citation-extraction:drift-schema-unextractable`** —
   `citation_extraction.py` uses `frozenset(_REQUIRED_TOP_LEVEL_KEYS)`
   (Name arg) which the AST extractor refuses. Triage: inline the
   literal frozenset at the SCHEMA site OR extend the AST extractor
   to follow module-scope `_NAME = {...}` assignments. Recommendation:
   inline (simpler, matches Brooks conceptual integrity with the
   other 5 predicates).
3. **`content-shape:drift-schema-unextractable`** — `content_shape.py`
   uses `_PATH_FORM_KEYS | _ASSERTION_KEYS` (BinOp BitOr of two Name
   nodes). Same triage as #2 — inlining is the lighter lift.
4. **`roster-validation:drift-spec-section-missing`** — registered
   predicate has no §4 subsection. Triage: add §4.X subsection to
   `specs/rule-authoring.md` documenting the config schema OR keep
   the predicate registered without spec entry and add an
   HG7-EX-LEGACY Changelog row.
5. **`session-presence:drift-spec-section-missing`** — same shape
   as #4. Triage: same options.

These five findings are the inciting evidence ADR-RA-013 was
authored to capture. The chunk's contract was "ship the detector",
not "fix the drift" — but per the user's standing instruction
("Make sure you don't defer anything without informing in the
forward note"), each is recorded here as `open — awaiting triage at
next checkpoint`. Forward-note channel suitable: these are
post-P4-C01f decisions that downstream chunks will consume.

## Upstream Fixes

None this chunk. The drift detector is purely additive; no prior
chunk's code or tests were modified for correctness reasons. The
detector's findings against existing predicates are documented
above as Surfaced Requirements rather than as upstream fixes — the
chunk's contract is to detect drift, not to resolve it.

## Notes for Downstream Chunks

**P4-C01f closure** — this slice completes the P4-C01f fan-out:
- P4-C01f-a: L1 + L3 + CLI scaffold + artefact_existence migration.
- P4-C01f-b: L2 bijection.
- P4-C01f-c: D1 + D2 spec/code drift (this chunk).

ADR-RA-012 and ADR-RA-013 are now both fully implemented as
mechanical CI checks. The CI wiring (Makefile / GitHub-Actions YAML)
is the next concern; per ADR-RA-013 "CI-pin location: the
convention will be fixed when P4-C01f wires the lint into CI" — but
this chunk did NOT touch CI configuration (no Makefile or CI YAML in
scope today). The CI-pin work is a separate downstream chunk; until
it ships, the `--drift` flag is run manually.

**Schema-unextractable triage chunks (followup).** Two of the five
surfaced findings (`citation-extraction`, `content-shape`) require
inlining the frozenset literals. These are mechanical edits with
existing test coverage at the predicate level. A single chunk could
batch both.

**Spec §4 sync chunks (followup).** Three of the five findings
(`artefact-existence:path_glob`, plus the two `drift-spec-section-
missing` entries) require spec markdown edits. These are author-
discipline edits, not code; recommend a single `/gvm-tech-spec`-
adjacent chunk to update §4.

**No CI-pin yet.** Until the lint is wired into CI, the `--drift`
flag is a manual hygiene check. The acceptance test in
`test_cli_predicates_lint.py` keeps the surface honest in pytest
runs — if any of the 5 surfaced findings are resolved (the lint
finding count drops), the acceptance test will still pass as long
as the literal substrings asserted today still appear (`session-
presence` drift-spec-section-missing AND `path_glob` drift-extra-
key-code). When all 5 drift findings are resolved, the acceptance
test will need updating — that future chunk's prompt should mention
the test as a co-edit target.

## Retrospective

D1/D2 are the textbook `project_mechanical_refactor_pattern`
endpoint: an LLM (or human) judges spec/code consistency; the
mechanical check enforces it. The dogfood signal validated the
investment: the framework — built to prevent silent spec/code drift —
exhibited exactly that drift in 5 places. Running the lint surfaces
each instance with file:line precision; the next sweep can resolve
them mechanically.

Two design decisions shaped the slice:
1. **D1/D2 are best-effort under unextractable schemas.** Three of
   the seven registered predicates have non-literal SCHEMA
   constructions today (two `frozenset(_NAME)`, one BinOp). The
   choice was: extend the extractor to handle Name args + BinOp
   (more code, more cases to maintain), or surface
   `drift-schema-unextractable` and let the SCHEMA author inline
   the literal. The second path was chosen (lighter code, surfaces
   over silent partial-pass per `feedback_no_silent_allows`). Two
   downstream chunks of mechanical inlining close the gap.
2. **Section-missing emits a finding, not a stderr warning.**
   `feedback_no_silent_allows` is the governing rule. Registered
   predicates without §4 documentation are not a soft style
   violation — they are a drift-class defect. The exit code
   reflects this.

Pass 1 produced 0 Critical, 0 Important, 5 Minor — strong evidence
that the convergence-loop discipline (separate Phase 1 author
self-review + Phase 2 independent review) catches what the author
misses without leaking into Critical/Important territory. Pass 2
verified all 5 fixes and surfaced 3 fresh Minors + 1 nitpick; 2
of the 3 Minors got mechanical fixes, 1 was reviewer-qualified
no-action.

TDD-1 satisfied: the `--drift` acceptance tests were written before
the implementation; Red at ecd2c7a, Green at f9a1e04. The Red→Green
transition is recorded in the handover and verifiable via `git log`.

TDD-3 satisfied: the parsing-domain realistic-fixture variant
(`test_drift_realistic_mixed_fixture`) exercises the parser against
a mixed annotation form (colon + bare), multiple subsections, blank
lines, comment-only lines, and `##` inside a string value. The
hyphenated-key parser test (added in pass-2 N-1) is an additional
realistic-fixture entry. The CRLF-tolerance refactor (pass-2 N-2)
is a defensive measure; no test exercises it today (would require
writing a `\r\n` fixture file, which would be unusual for a Python
project — left as future hardening if a Windows contributor surfaces
the case).
