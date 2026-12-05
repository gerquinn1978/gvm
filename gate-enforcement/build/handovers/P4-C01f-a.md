# Handover: P4-C01f-a — `gvm-hooks predicates lint` CLI scaffold (L1 + L3)

## Status: Complete
## Commit: 53b249a
## Branch: main

## Files Created
- `src/gvm_hooks/predicates/lint.py` — ADR-RA-012 lint mechanism. AST-walk
  only (no import, no execution). Exposes `lint(predicates_dir, registry)
  -> LintReport`, `Finding`, `render_report`. L1 (schema-present) +
  L3 (registry-presence) implemented; L2 deferred to P4-C01f-b. ~170 lines.
- `tests/unit/test_predicates_lint.py` — 17 unit tests covering L1 pass
  + fail variants (Assign, AnnAssign, TYPE_CHECKING block, function-scope,
  comment-only), L3 pass + fail variants (orphan, schema-missing),
  infrastructure-module exclusion (`_*`, `lint`), `Finding.render`,
  `render_report` clean/with-findings, `LintReport.exit_code` parametrize.

## Files Modified
- `src/gvm_hooks/__main__.py` — added `_cmd_predicates` handler dispatching
  `lint` action; added `predicates` to `_HANDLERS` and `_USAGE`; added
  `_PREDICATES_USAGE` for the sub-usage string. Local imports inside the
  handler preserve cold-start budget for unrelated subcommands
  (runtime-substrate ADR-RT-001).
- `src/gvm_hooks/predicates/artefact_existence.py` — **inline migration
  onto `PredicateSchema`** (see Deviations / Upstream Fixes below).
  SCHEMA constant added: required `must_exist`; non-empty-string on
  `path` and `path_glob` (when present); xor-one-of cross-axis on the
  path-form pair. `evaluate` opens with `_shared.reguard(config, schema=
  SCHEMA)`. `validate_config` opens with `_shared.validate_config(
  config, schema=SCHEMA)` then four imperative remainders: bool
  type-check on `must_exist`, traversal check, glob-metachar presence
  on `path_glob`. `_GLOB_METACHARS`, `_split_glob`, `_has_traversal`
  retained verbatim.
- `tests/integration/test_cli_predicates_lint.py` — outside-in acceptance
  tests written Red first (commit 2b6881e) then Green at this commit.
  Three tests: clean-real-tree exits 0; unknown action exits 2 + usage;
  no action exits 2 + usage.

## Tests (verified)
- Full unit + integration suite: **1088 passed, 10 skipped** (was 1068 +
  10; net +20).
- Test command: `python -m pytest --ignore=tests/stress -q`.
- Per-file: 17 lint unit tests pass; 3 CLI acceptance tests pass;
  artefact_existence pre-existing 23 tests pass (no regression after
  migration); ruff clean.

Acceptance test Red commit: **2b6881e** (`test: P4-C01f-a Red — predicates
lint CLI acceptance test [P4-C01f-a]`).
Acceptance test Green commit: **53b249a** (this commit).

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
- stdout: `predicates lint: OK (0 findings)\n` — explicit summary line
  (`feedback_no_silent_allows`: success is visible, not opaque).
- stderr: empty.
- All seven registered predicates (`artefact-existence`,
  `citation-extraction`, `content-shape`, `paired-file`,
  `roster-validation`, `session-presence`, `tool-sequence`) discovered
  and validated against L1 + L3.

## Diff Summary
- `lint.py`: +169 lines (new).
- `test_predicates_lint.py`: +200 lines (new).
- `test_cli_predicates_lint.py`: +66 lines (new, committed in 2b6881e).
- `__main__.py`: +29 / -1 net (subcommand + usage).
- `artefact_existence.py`: +59 / -52 (~50% rewrite; net +7).

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 1), (2, 1), (3, 0)]`

Pass 1 (general-purpose + Brooks/Fagan/Fowler/McConnell/Beck/Hunt-Thomas/
Freeman-Pryce/Python stack): 1 Important (I-1) + 3 Minor.
- **I-1 (Important)** — stale module docstring said "six shipped
  predicates" + spec deviation on test file location (prompt named
  `tests/acceptance/test_predicates_lint_cli.py`; project convention is
  `tests/integration/test_cli_*.py`). Fixed: docstring updated; file
  location kept (project convention), recorded as Deviation below.
- **M-1 (Minor)** — `check_id="registry-orphan"` overloaded for both
  missing-module and schemaless-module cases. Fixed: split into
  `registry-orphan` (missing file) vs `registry-schema-missing` (file
  present, SCHEMA absent). Distinct check_ids let machine consumers
  branch on check_id alone without parsing reason text.
- **M-2 + M-3** — reviewer carried explicit "no action required" / "leave
  as-is" qualifiers; kept per `feedback_fix_all_findings`.

Parallel-site sweep: grepped `registry-orphan` + `registry-schema-missing`
across the codebase; references only in `lint.py` (definition) and
`test_predicates_lint.py` (assertion). Clean.

Pass 2: 1 Important (I-1 partial fix — function-level docstring still
said "six") + 1 Minor (`Finding` docstring omitted `registry-schema-
missing` after the split).
- Important fixed: function docstring updated to "seven registered
  predicates".
- Minor fixed: `Finding` docstring enumerated all three L1+L3 check_ids
  with one-line glosses.

Pass 3: 0 Critical, 0 Important. Two Minors carried explicit reviewer
"no fix required" qualifiers (chunk-numbering precision in a comment;
`registry: dict[str, Any]` type annotation tightening). Convergence
confirmed.

## Deviations from Spec
- **Test file location.** The chunk prompt named the outside-in
  acceptance test `tests/acceptance/test_predicates_lint_cli.py`. The
  project has no `tests/acceptance/` directory; all existing
  subprocess-driven outside-in CLI tests live in `tests/integration/`
  (e.g. `test_cli_init_opt_out.py`, `test_cli_enable.py`,
  `test_cli_repair_config.py`). The delivered file matches that
  convention: `tests/integration/test_cli_predicates_lint.py`. Pass-1
  reviewer surfaced the discrepancy; per Brooks (conceptual integrity),
  the project convention is the load-bearing constraint, not the
  prompt's literal path. Recorded here for P4-C01f-b/c authors.

## Surfaced Requirements
**SR-1 (promoted to in-chunk migration).** `artefact_existence.py` was
not migrated to the `PredicateSchema` mechanism, contrary to the
P4-C01e-d handover's claim ("The artefact_existence predicate was
migrated in P4-C01d prior to the fan-out and is the original schema
consumer"). The handover claim was false; verified by grep — no SCHEMA
constant, no `_shared` import, full imperative `validate_config`.
**Status: promoted — migrated inline in this chunk** per user triage
("Migrate artefact_existence inline in P4-C01f-a"). The mechanical
backstop (this lint) caught the gap that author discipline missed — the
exact `project_mechanical_refactor_pattern` the chunk is grounded in.
Wire-format invariance verified by the 23 pre-existing
`test_artefact_existence` tests passing unchanged.

## Upstream Fixes
**artefact_existence.py migration (the SR-1 promotion above).** Counts
as an Upstream Fix per rule 17: a defect from the P4-C01e fan-out's
scope was discovered while building this chunk; rather than retroactively
amend P4-C01d's handover, the fix lives here. P4-C01e-d's handover line
("artefact_existence was migrated in P4-C01d") remains an immutable
historical record (rule 8: never overwrite handovers) and is contradicted
by this chunk's record. Future readers should treat this handover as the
authoritative source on artefact_existence's schema migration.

Pre-existing tests re-run after migration: 23 tests for
artefact_existence all passing; no regression.

## Notes for Downstream Chunks

**P4-C01f-b (L2 — bijection check)** — the next slice. Implementing
notes:
1. L2 asserts a bijection between `SCHEMA.axes` and `ConfigError`-raising
   sites inside the predicate's `evaluate` function. Per ADR-RA-012, the
   axis-name slot in the wire format becomes a real axis name (not a
   check ID). Replace the L1/L3 `check_id` partition with axis-name +
   asymmetry kind (`unmatched-axis` / `extra-raise` / `field-name-
   mismatch`).
2. To stay AST-only: walk the `SCHEMA = ...` Assign/AnnAssign node and
   extract `Axis(field_name=..., constraint_kind=..., sub_key=...)`
   constructor calls. Walk the `evaluate` function definition for
   `Raise` nodes whose value is a `ConfigError(...)` call. Match by
   `field_name` keyword argument.
3. `_shared.reguard` is a function call inside `evaluate`. Its
   `ConfigError` raises live in `_shared.py`, not in the per-predicate
   module. The lint must NOT walk into `_shared.py` looking for raises;
   the schema/reguard contract is by-construction. Only count raises
   that appear lexically inside the predicate's own `evaluate`
   function. (For migrated predicates that delegate entirely to
   `_shared.reguard`, the count of in-evaluate raises is 0; the
   bijection then requires `SCHEMA.axes == ()` — which is false. The L2
   check needs a "predicate uses _shared.reguard" branch that treats
   the schema's axes as satisfied by-construction without per-axis
   raise sites in evaluate. Document this in the lint as the
   schema-delegation exemption.)
4. The `registry-schema-missing` check_id introduced by pass-1 M-1
   forward-compatibly partitions L1 and L3 wire format. L2 should
   follow the same partition: distinct `check_id` per asymmetry kind,
   not a single "bijection-fail" overload.

**P4-C01f-c (--drift — D1/D2)** — the third slice:
1. D1 reads §4 fenced TOML blocks from `specs/rule-authoring.md`. Parse
   with `tomllib` (Python 3.11+, already required by the project) on
   the fenced-block contents.
2. D2's annotation grammar is `^\s*#\s*(required|optional)\b(:.*)?$` —
   colon-tolerant. The §4.1 `tool-sequence` block already carries
   annotations in the colon form; §4.2..§4.7 currently carry none and
   D2 skips them with a stderr note. Lint authors must implement the
   silent-skip-with-note branch faithfully.
3. The `--drift` flag is opt-in; without it the symmetry check (L1–L3
   + L2) runs alone. CI-pin location TBD when CI lands.

**P4-C01e-d handover correction record.** The P4-C01e-d handover claim
that artefact_existence was migrated in P4-C01d is now contradicted by
this handover. Future readers / future site-survey runs should treat
this chunk's record as authoritative. No retroactive edit (rule 8).

## Retrospective
The lint mechanism's first dogfood run caught the exact failure class it
exists to prevent: a predicate that bypassed the schema mechanism while
the surrounding work assumed it had been migrated. This is the
`project_mechanical_refactor_pattern` lesson in microcosm: LLM (the
P4-C01e-d author) judged the migration complete; mechanical check (the
new lint) enforced the truth. The compaction summary inherited the false
claim from the P4-C01e-d handover narrative; the lint did not inherit
the narrative, only the code.

Three review passes for a relatively small chunk reflects the same
cadence as the P4-C01e fan-out (b: [(1,1),(2,0)]; c: [(1,1),(2,0)];
d: [(1,0)]). Each pass surfaced one tractable Important — pass-1 was
the spec-deviation / stale-docstring blend; pass-2 was a partial-fix
gap (parallel-site grep would have caught it had it been the
function-docstring rule, but the I-1 grep target was the module
docstring). The pass-2 partial fix is the second instance this
session of the same defect class — a candidate for future mechanical
detection (e.g. test-file-wide stale-numeric-count detector).

TDD-1 satisfied: outside-in acceptance test (`test_predicates_lint_real_tree_exits_clean`)
was the first deliverable in `tests/integration/test_cli_predicates_lint.py`,
committed Red at 2b6881e, transitioned Green at 53b249a.

TDD-3 satisfied: parsing-domain realistic-fixture variants present —
`if TYPE_CHECKING:` scope, comment-only `SCHEMA`, function-scope
`SCHEMA` — each MUST NOT count as present; tests assert that.
