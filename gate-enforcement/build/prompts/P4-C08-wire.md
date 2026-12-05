# Build Prompt: P4-C08-wire — Live `triage-bypass` rule (dogfood)

## Chunk Summary

Wire the just-built `triage-bypass` predicate (P4-C08) into the plugin's own `SKILL.rules.toml` as a 6th live rule. Enforces shared rule 28 against the GVM workflow itself: when a Write introduces a `[Critical]` or `[Important]` finding marker into a review report, no subsequent Write may carry a `fix`/`defer`/`dismiss` disposition until an `AskUserQuestion` has been recorded in the session.

WARN mode initially (no real session blocking) — the wire chunk is observability + dogfood evidence, not enforcement promotion. Promotion to `block` waits for accumulated active-pass evidence per the standing dogfood policy.

## Expert Panel

| Expert | Work | Role in This Chunk |
|--------|------|--------------------|
| Brooks | conceptual integrity | Live-rule scope mirrors the 5 existing rules — same wire shape (manifest block + acceptance smoke), no novel TOML structure. |
| Beck | TDD | Acceptance smoke FIRST. Red proof = pre-wire manifest has 5 rules; Green proof = post-wire manifest has 6 rules AND dispatch produces an audit record naming `triage-bypass-disposition-requires-auq`. |
| Fagan | author preparation | Verify the new manifest block matches the schema of the 5 existing blocks (failure_mode, on_error, gated_artefact_or_tool, description, predicate.type, config keys) before dispatch. |

## Git Strategy

Current branch (main). Small wire chunk.

## Dependencies (completed chunks)

- **P4-C08** (predicate itself) — Green at `7735656`. REGISTRY contains `"triage-bypass"`.

## Deliverables

1. `tests/integration/test_skill_rules_triage_bypass_wire.py` (NEW, ~150 lines) — acceptance smoke that dispatches a synthetic Stop event against the plugin's actual `SKILL.rules.toml` and verifies the new rule fires.
2. `SKILL.rules.toml` (modified) — append `[[rules]]` block for `triage-bypass-disposition-requires-auq` (WARN mode).

## Spec Excerpt

### rule-authoring.md §4.10 (predicate config recap)

```toml
[rules.predicate.config]
finding_marker_regex = "\\[(Critical|Important)\\]"
disposition_marker_regex = "(fix|defer|dismiss)"
require_ask_user_question_between = true
```

### shared rule 28 (Review Finding Triage Is User-Owned)

Every Critical or Important finding emitted by review panels MUST be presented to the user before any disposition is recorded. The triage-bypass predicate enforces this mechanically against the session audit log.

### Existing dogfood policy (from SKILL.rules.toml header)

WARN-mode only: the framework observes and reports but does not block real `/gvm-build` / `/gvm-tech-spec` / `/gvm-code-review` work while we verify the gate behaves as designed. Promotion to `block` requires accumulated `pass_kind=active` evidence.

## Framework Reference

- `gvm_hooks/manifest.py::load_manifest` — parses `SKILL.rules.toml`. Five existing rules already load via this path; the new 6th block uses the same schema.
- `gvm_hooks/runtime/dispatch.py` — the entry point exercised by `python -m gvm_hooks dispatch`. Reads stdin JSON, parses via host adapter, runs the manifest, writes one audit record per rule fire.
- Existing acceptance integration tests use the `_run_dispatch(...)` pattern (subprocess + `GVM_CONFIG_PATH` / `GVM_REGISTRY_PATH` / `GVM_AUDIT_PATH` env vars + `PYTHONPATH=src`).

## TDD Approach

User-facing surface = the manifest itself + the dispatch behaviour it produces. TDD-1 applies.

1. **Write the failing acceptance smoke first.** Test asserts: dispatch with a Stop payload, against an audit log seeded with a finding-write + disposition-write but no AUQ, produces an audit record with `rule_name="triage-bypass-disposition-requires-auq"` and a non-pass outcome (warn-mode → `outcome=warn` per the existing dogfood rules' wire shape, not `block`).
2. Confirm Red — initially the rule doesn't exist in the manifest so no audit record bears that rule_name.
3. Add the `[[rules]]` block to `SKILL.rules.toml`.
4. Run smoke → Green.
5. Full regression.

**TDD-3 (realistic-fixture).** The wire chunk's deliverable is configuration + a smoke test, not parsing or data analysis. The predicate itself already carries the realistic-fixture variants (P4-C08). This wire chunk claims `realistic-fixture-not-applicable: pure configuration wiring, no input boundary owned by this chunk`.

## Review Criteria

- **Brooks (conceptual integrity)**: the new manifest block uses identical structure to the 5 existing blocks (event, enforcement, on_error, failure_mode, gated_artefact_or_tool, description, predicate.type, predicate.config). Any divergence flagged.
- **Fagan defect-class checklist**:
  - **References**: regex strings escape `[` and `]` correctly for both finding and disposition markers; predicate type matches REGISTRY key `triage-bypass` verbatim.
  - **Contracts**: `event = "Stop"` (per spec §4.10 trigger list); config keys match the predicate's SCHEMA accepted_keys exactly.
  - **Completeness**: rule has all 5 required top-level fields (name, event, enforcement, on_error, failure_mode); description names the standing requirement it enforces.
  - **Naming**: rule name uses kebab-case matching the existing convention; description references shared rule 28.
- **No silent allows**: enforcement=warn is justified by the WARN-MODE DOGFOOD policy in the file header (no rule promotes to block without active-pass evidence).
- **Smoke wire shape**: the test exercises end-to-end through `python -m gvm_hooks dispatch` — not a unit test of the predicate (that's covered by P4-C08) but proof the rule fires correctly through the live manifest path.

## Known patterns to avoid

- Don't promote to `block` mode in this chunk — the standing dogfood policy requires active-pass evidence first.
- Don't double-escape regex characters; TOML strings already handle the backslash. Match the existing rule patterns (e.g., `path_regex = "gvm-design-system/references/((architecture..."`) for escaping conventions.
- Don't add new SKILL.md content claiming the gate is enforced — `disclosure_is_not_implementation` discipline: WARN mode is observe, not enforce.
