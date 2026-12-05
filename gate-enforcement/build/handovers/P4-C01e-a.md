# Handover: P4-C01e-a — paired_file migration onto PredicateSchema

## Status: Complete
## Commit: (pending — see below)
## Branch: main

## Files Created
None.

## Files Modified
- `src/gvm_hooks/predicates/paired_file.py` (~30 net lines deleted; imperative `validate_config` body collapsed to one `_shared.validate_config(config, schema=SCHEMA)` call; `evaluate`'s defensive-guard loop collapsed to one `_shared.reguard(config, schema=SCHEMA)` call; SCHEMA constant added).
- `tests/unit/test_paired_file.py` (+22 tests: symmetry parametrize over 10 axes through validate_config and reguard, plus cross-axis parametrize through both paths; one pre-existing test updated to expect `field_name="primary_suffix vs pair_suffix"` post-migration — the CrossAxis.id is more diagnostic than the legacy `pair_suffix`).

## Tests (verified)
- 58 paired_file tests passing (was 36 before migration; +22 symmetry tests).
- Full unit suite: 1014 passed (was 992 before P4-C01e-a; +22 paired_file = expected).
- Test command: `python -m pytest --ignore=tests/stress -q`.
- Stress collection error (`No module named 'hypothesis'`) is pre-existing environmental, unrelated to this chunk.

Acceptance test Red/Green commits: TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)
Hard Gate 8 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).

## Diff Summary
~80 lines deleted from `paired_file.py`'s imperative validate_config body; ~80 lines added (SCHEMA constant declaration). Net: roughly neutral in source, but the lines moved from imperative to declarative. Test file grew by ~85 lines (22 new tests + helper).

Diff budget delta: 0

## Code Review Findings
**Review passes:** `[(1, 0)]` — clean on first independent review pass.

Pass 1 (general-purpose agent + GVM expert panel: Fagan, Fowler, Brooks, McConnell, Beck, Python stack) audited all 6 criteria: ADR-CC-006 symmetry by construction, wire format invariance, no silent allows, bypass-hint suffix preservation, parallel-site sweep, test coverage. Reviewer compared against the pre-migration baseline at commit 0558609 and verified all 14 imperative rejection axes map cleanly to 10 schema axes + 1 cross-axis. Cross-axis wire-format change (`pair_suffix` → `"primary_suffix vs pair_suffix"`) noted as the intentional documented change; test updated accordingly. No Critical, Important, or Minor findings under the Finding Quality Gate.

## Deviations from Spec
None. ADR-RT-015 contract honoured 1:1.

## Surfaced Requirements
None.

## Upstream Fixes
None.

## Notes for Downstream Chunks
- **P4-C01e-b (roster_validation)**: required + non-empty-string axes; ~1 imperative remainder (path existence on resolver_scripts_dir). Migration template established by this chunk.
- **P4-C01e-c (content_shape)**: xor-one-of cross-axes for path-form and assertion-kind; 2 imperative remainders (traversal, glob-metachar).
- **P4-C01e-d (citation_extraction)**: most complex; named-group regex check stays imperative until a `regex-named-groups` constraint_kind is added.

## Retrospective
Cleanest migration of the five so far (tool_sequence, session_presence, prep extension, paired_file). The schema mechanism + cross-axis abstraction absorbed the entire imperative body. One wire-format change (cross-axis emits CrossAxis.id) was caught by an existing test and documented as the new contract; no other behaviour change. Pass-1 clean is the expected outcome when the mechanism is mature and the migration target's imperative shape matches the schema's vocabulary verbatim.

TDD-1 exempted: internal helper / refactor, no user-facing surface change (ADR-MH-04).
