# Build Prompt: P4-C01f-e — Spec-edit (close remaining 8 ADR-RA-013 drift findings)

## Chunk Summary

Closes the 8 drift findings remaining after P4-C01f-d:
- §4.3 `artefact-existence`: add `path_glob` bare-key line.
- §4.4 `content-shape`: add `path_glob`, `path_in_payload`, `must_contain`, `must_be_valid_json`, `must_be_valid_toml` bare-key lines.
- §4.7 `citation-extraction`: add `path` + `path_glob` bare-key lines; remove misleading `# or path / path_glob` inline comment.
- Insert §4.8 `roster-validation` (new) — required `resolver_scripts_dir`, `roster_root`, `roster_globs`; no optional keys.
- Insert §4.9 `session-presence` (new) — required `anchor_tool`, `expected_tool`; optional `anchor_arg_match`, `expected_command_match`.
- Renumber existing §4.8 `triage-bypass` → §4.10.
- Co-edit `test_predicates_lint_drift_flag_surfaces_findings`: invert from "asserts findings exist" to "asserts clean" (exit 0 + `0 drift finding(s)`).

## Expert Panel

| Expert | Work | Role in This Chunk |
|---|---|---|
| Brooks | Conceptual integrity | New §4.8/§4.9 subsections must match §4.6/§4.7 structure (fenced TOML + brief prose). |
| McConnell | Code Complete | Bare-key form is the contract (parsed by detector); prose comments are not parsed — surface this in the spec edits. |
| Fagan | Inspection | Spec changes are spec edits; rule 26 parallel-site sweep covers paired HTML if it exists, and the impl-guide row. |
| Beck | TDD | Acceptance test inverts after spec lands. |

## Carried Notes from Prior Chunks

From `specs/forward-notes.md` §P4-C01f-c-followup and the SCHEMA-inline subsection (P4-C01f-d). Resolution order: spec edits first, then acceptance-test invert, then smoke verification (`exit 0` + `0 drift finding(s)`).

## Git Strategy

Current branch (main).

## Dependencies

- P4-C01f-c (commit 8899a28) — drift detector.
- P4-C01f-d (commit 8a74821) — SCHEMA-inline (surfaced the 7 additional extra-key findings).

## Deliverables

1. `tests/integration/test_cli_predicates_lint.py` — invert `test_predicates_lint_drift_flag_surfaces_findings` (TDD-1: written first, fails until spec lands).
2. `specs/rule-authoring.md` — §4.3, §4.4, §4.7 bare-key additions; insert §4.8 `roster-validation`, §4.9 `session-presence`; renumber `triage-bypass` to §4.10.
3. `specs/rule-authoring.html` — mirror the same edits (parallel-site sweep — rule 26).

## Source-of-Truth Schemas (verified from code)

**roster-validation** (`src/gvm_hooks/predicates/roster_validation.py`):
- required: `resolver_scripts_dir`, `roster_root`, `roster_globs`
- optional: none

**session-presence** (`src/gvm_hooks/predicates/session_presence.py`):
- required: `anchor_tool`, `expected_tool`
- optional: `anchor_arg_match`, `expected_command_match`

## TDD Approach

1. Invert the acceptance test (Red — it should now expect exit 0 / 0 findings).
2. Run → confirm Red.
3. Edit `specs/rule-authoring.md` §4.3, §4.4, §4.7, add §4.8/§4.9, renumber §4.8→§4.10.
4. Mirror edits in `specs/rule-authoring.html`.
5. Run acceptance test → confirm Green.
6. Smoke: `python -m gvm_hooks predicates lint --drift` returns exit 0, stdout `0 drift finding(s)`.

TDD-3 realistic-fixture: pure spec edit closing a known drift; the dogfood detector IS the realistic fixture. Tag handover `realistic-fixture-not-applicable: spec-text edits; covered by the drift detector smoke and the inverted acceptance test`.

## Review Criteria

- **Bare-key form is the contract**: detector reads `^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=` inside the fenced TOML block. Prose comments (`# or path_glob`) are NOT parsed. Every key in SCHEMA.accepted_keys must appear as a bare key line.
- **Conceptual integrity** (Brooks): new §4.8/§4.9 subsections match §4.6/§4.7 structure — fenced TOML block + brief prose.
- **Parallel-site sweep** (rule 26): grep `specs/rule-authoring.md` AND `specs/rule-authoring.html` for `triage-bypass` references — the renumbering must propagate. Grep for `### 4.8` cross-references elsewhere in specs.
- **HTML/MD consistency** (shared rule 13): HTML and MD must stay paired. Every MD edit needs a mirrored HTML edit.
- **Smoke verification**: drift detector must return 0 findings AND exit 0 after the spec edits.
