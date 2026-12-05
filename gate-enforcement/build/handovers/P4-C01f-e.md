# Handover: P4-C01f-e — Spec-edit (close 8 ADR-RA-013 drift findings)

## Status: Complete
## Commit: a3f82d1 (Green + pass-1 fix); preceded by b6e9758 (Red)
## Branch: main

## Files Created

- `build/prompts/P4-C01f-e.md` (~70 lines)

## Files Modified

- `specs/rule-authoring.md` — §4.3 adds `path_glob` bare key + restructures with `# required` annotation; §4.4 adds 5 missing bare keys + `# required` annotation; §4.7 adds `path`/`path_glob` bare keys and removes misleading inline comment; new §4.8 `roster-validation`; new §4.9 `session-presence` (annotated); existing §4.8 `triage-bypass` renumbered to §4.10; line 473 D2 launch-precondition prose rewritten to dynamic form.
- `specs/rule-authoring.html` — parallel edits to all the above (shared rule 13 pairing).
- `tests/integration/test_cli_predicates_lint.py` — `test_predicates_lint_drift_flag_surfaces_findings` renamed and inverted to `test_predicates_lint_drift_flag_clean_on_real_tree`; `test_predicates_lint_drift_no_schema_unextractable_findings` anchor softened from `"drift-spec-section-missing" in stderr` to `"drift findings" in stdout` (count-line presence).
- `specs/forward-notes.md` — appended `[consumed by P4-C01f-d on 2026-05-23 and P4-C01f-e on 2026-05-23]` to the P4-C01f-c-followup section header (rule 24 audit trail).

## Tests (verified)

- Acceptance: `test_predicates_lint_drift_flag_clean_on_real_tree` passes (exit 0, `0 drift findings`, no drift-* codes in stderr).
- Updated P4-C01f-d test: `test_predicates_lint_drift_no_schema_unextractable_findings` passes against the post-spec-edit clean state.
- Full repo suite ex-stress: 1121 passed, 10 skipped, 1 warning. Exit code 0.

Acceptance test Red commit: b6e9758
Acceptance test Green commit: a3f82d1

## Test Command

`python -m pytest --ignore=tests/stress`

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command: `python -m gvm_hooks predicates lint --drift`
Exit code: 0

Structural assertions verified:
- stdout reports `predicates lint --drift: OK (0 drift findings)`.
- stdout reports `predicates lint: OK (0 findings)`.
- stderr `D2 skipped for:` line lists `citation-extraction, paired-file, roster-validation` — confirms D2 is active for the four annotated predicates (`tool-sequence`, `artefact-existence`, `content-shape`, `session-presence`) without raising D2 findings.

## Diff Summary

3 source files modified (2 spec + 1 test); 1 prompt + 1 handover + forward-notes amendment.

Diff budget delta: 0

## Code Review Findings

Review passes: [(1, 1), (2, 0)]

Pass 1 (1 Important):
- **specs/rule-authoring.md:473** + HTML mirror — D2 launch-precondition prose contradicted §4 reality after this chunk's annotation additions activated D2 for §4.3/§4.4/§4.9.
  Fixed: replaced static enumeration with dynamic "complement of `D2 skipped for: ...` stderr line is the single source of truth" form. HTML stale fragment also removed.

Pass 2: 0 Critical/Important findings. Confirmed D1/D2 schema alignment for §4.3, §4.4, §4.9 via empirical smoke output; D2 active for 4 of 7 registered predicates without raising findings.

## Deviations from Spec

None. The chunk implements the spec-edit scope described in the P4-C01f-c-followup forward-note plus the SCHEMA-inline-surfaced expansion (3 → 8 findings).

The chunk also surfaced (but did not resolve) a pre-existing HTML-MD divergence in §4.7: HTML escapes `${captured}` as `\$\{captured\}` (forbidden per the Interpolation contract in MD lines 613-624) and shows `within_next_n_calls = 10` vs MD `= 50`. These divergences predate this chunk and the drift detector reads MD only. Recorded in Surfaced Requirements for a future HTML-MD-resync chunk.

## Surfaced Requirements

- **HTML-MD divergence in §4.7 `citation-extraction`**: HTML pre `<code>` block carries `\$\{captured\}` (forbidden form per Interpolation contract) and `within_next_n_calls = 10` (MD says 50). The drift detector reads MD only, so this is invisible to ADR-RA-013 — it's a shared-rule-13 pairing defect detected by paired-file inspection, not by the schema-symmetry lint. Triage status: open — surface to user at next checkpoint. Recommended action: either (a) re-sync HTML to MD as a tiny cleanup chunk, or (b) build a paired-file content lint that catches block-level divergence.

## Upstream Fixes

None. P4-C01f-d's acceptance test (`test_predicates_lint_drift_no_schema_unextractable_findings`) had its positive anchor softened from a string that disappeared after this chunk (`drift-spec-section-missing`) to one that persists (count line). The anchor change is forward, not retroactive — the original commit's pass record stands; this chunk records the necessary adjustment for the post-spec-edit clean state, with rationale in the commit message.

## Notes for Downstream Chunks

The recursive-irony drift wave is closed. ADR-RA-013 detector now reports `OK (0 drift findings)` against the real tree. D2 active on 4 of 7 registered predicates (`tool-sequence`, `artefact-existence`, `content-shape`, `session-presence`); the remaining 3 (`paired-file`, `citation-extraction`, `roster-validation`) skip D2 silently per the launch precondition. Authors who want D2 coverage on those add `# required` / `# optional` trailing comments to the §4 fenced block keys in `specs/rule-authoring.md`.

The launch-precondition prose is now self-stabilising: it points at the CLI's `D2 skipped for: ...` stderr output as the single source of truth rather than enumerating the active set in prose. Future annotation additions do not require coupled prose updates.

realistic-fixture-not-applicable: pure spec-text edits closing a known dogfood drift; the ADR-RA-013 detector run IS the realistic-fixture variant — it caught and validated the exact spec/code mismatch pattern this chunk closes.

## Retrospective

The chunk delivered the planned 8-finding closure plus an unplanned D2-activation expansion (4 of 7 predicates now D2-active, up from 1). The expansion was a side-effect of using the `# required: ...` trailing-comment form for spec annotations — the parser matches trailing comments as well as standalone lines, which the chunk's author did not realise until the independent reviewer's pass-1 spotted that the D2-skipped list had shrunk.

The pass-1 prose fix replaced a static enumeration with a CLI-output-references-itself form (`feedback_single_source_contracts` pattern). This removes the requirement to keep an enumeration in sync with annotation state — the spec defers to the running tool. The whitepaper-worthy lesson: when prose narrates code state, prefer "ask the tool" to "I'll re-enumerate when state changes."

The HTML-MD divergence in §4.7 (surfaced but not fixed) is a Fagan-style audit finding the chunk noticed in passing rather than during its primary scope. Recording it as a Surfaced Requirement preserves the audit trail without expanding chunk scope (rule 25: out-of-spec discoveries are user-owned).
