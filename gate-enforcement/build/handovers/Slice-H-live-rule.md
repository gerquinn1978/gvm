# Handover: Slice-H-live-rule — artefact-existence dogfood (GE-7 8/8)

## Status: Complete
## Commit: 01b4484 (Slice H rule, manifest only) + 2f9af20 (upstream expanduser fix + tests)
## Branch: dogfood/slice-h-artefact-existence

## Files Created
- `build/prompts/Slice-H-live-rule.md` — chunk prompt. Not committed (build doc).
- `build/handovers/Slice-H-live-rule.md` (this file). Not committed.

## Files Modified
- `SKILL.rules.toml` (+72 lines) — appended the 8th `[[rules]]` block
  `panic-sentinel-halts-writes` (artefact-existence, must_exist=false,
  PreToolUse:Write) with full header-comment rationale. **Committed (01b4484).**
- `src/gvm_hooks/predicates/artefact_existence.py` (+11/-6) — UPSTREAM FIX:
  `path` and `path_glob` branches now `Path(...).expanduser()`; docstring
  corrected. **Committed (2f9af20).**
- `tests/unit/test_artefact_existence.py` (+42) — two new TDD tests for
  `~`-expansion (path + path_glob). **Committed (2f9af20).**

## TDD / Tests (verified)
**TDD-1 exempted: rule-authoring + live-dogfood chunk — no production code for
the rule itself (the artefact-existence predicate shipped under P4-C03 with 34
tests). The rule's user-facing behaviour is verified by the live-fire below.**

The *upstream expanduser fix* WAS done under strict TDD (it is real production
code): two tests written first and confirmed Red (`path_glob produced no
matches: ~/*.md`), then the fix, then Green.

- `pytest tests/unit/test_artefact_existence.py` → 36 passed (was 34; +2 tilde)
- `pytest tests/unit/test_artefact_existence.py tests/unit/test_manifest.py` → 102 passed, exit 0
- Full suite (excluding `tests/stress`, which `ImportError`s on the uninstalled
  optional `hypothesis` dep — pre-existing, unrelated): **1766 passed, 11 skipped**, exit 0

## Test Command
`python3 -m gvm_hooks validate .` (manifest) + `pytest tests/unit/test_artefact_existence.py -q`

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)
Smoke command (manifest validation + behavioural live-fire from the authored config):
- `python3 -m gvm_hooks validate .`

Exit code: 0

Structural assertions verified (fixture live-fire, config round-tripped from `SKILL.rules.toml`):
- `validate` reports `8 rules`; config round-trips; `validate_config` accepts.
- NORMAL (sentinel `GVM_PANIC` absent) → `passed=True`.
- FIRING (sentinel present) → `passed=False`, reason `"path unexpectedly present: GVM_PANIC"`.
- RECOVERED (sentinel removed) → `passed=True` (no caching; re-evaluated each fire).

## Diff Summary
`SKILL.rules.toml` +72 (rule block + header comment); `artefact_existence.py`
+11/-6 (expanduser both branches + docstring); `test_artefact_existence.py` +42.

Diff budget delta: 0

(No `*SKILL.md` file touched — `SKILL.rules.toml` is the manifest, not a SKILL.md.)

## Code Review Findings
This is the Hard Gate 3 independent-review convergence record.

**Review passes:** [(1, 0)] — converged on the first pass (0 Critical / 0 Important).

**Post-convergence re-validation pass (2, 0).** Pass 1's single actionable Minor
(M1: the `artefact_existence.py` docstring falsely claimed the `path` branch
expanduser'd) was escalated by the mandatory parallel-site sweep (rule 26) into
an **out-of-chunk Important**: artefact_existence's `path`/`path_glob` branches
were the lone outliers among five path-resolving predicates — none expanded `~`,
though the docstring (and every sibling) said they should. Per rule 25 this is a
behavioural change to prior-chunk (P4-C03) code → surfaced to the user, who
authorised the code fix. Because that changed code post-convergence, a second
independent review pass re-reviewed ONLY the fix + new tests and returned
**(2, 0)** — fix correct, complete, no regression, `context["path"]` contract
change safe (sole consumer `_audit_record._to_plain` treats context as opaque),
traversal/metachar validation still coherent (raw-string check pre-expansion).

Reviewer dispatch both passes: explicit GVM expert panel
(Brooks/McConnell/Fagan/Hunt-Thomas/Freeman-Pryce), model sonnet, Finding
Quality Gate applied. Not superpowers:code-reviewer (per
feedback_use_gvm_experts_for_reviews).

## Parallel-site sweep (rule 26)
- Defect-class signature: "path-resolving predicate that does NOT `expanduser`
  the literal `path`/`path_glob` form." Searched all of `src/gvm_hooks/predicates/`
  for `expanduser`. Found: content_shape, side_effect, citation_extraction,
  roster_validation, and `_shared` ALL expanduser the path form;
  `artefact_existence` did NOT (its only expanduser was in the path_in_payload
  branch). One sibling site = the outlier itself → **fixed** (both its branches).
  No other predicate carries the defect.
- Spec parity: rule-authoring §4.3 does not mention expanduser either way, so no
  spec/HTML edit was required — the code now matches its siblings and its own
  docstring.

## Deviations from Spec (Slice H prompt) — all user-approved
1. **Scope clarification.** The impl-guide defines Slice H as the *predicate
   upgrade* (P4-C03, already shipped) and attributes GE-7 closure to it — NOT a
   live rule. The live kill-switch rule is the dogfood-completeness extension
   (the Slice B pattern), authored on explicit user instruction ("Author the
   kill-switch live rule"), not a spec requirement.
2. **Prompt said "documented, not fixed"** for the expanduser drift; the user
   then chose "Fix the code (align all predicates)", so the drift was fixed
   rather than only documented. The immutable prompt records the pre-decision
   plan (rule 8); this handover records the actual outcome.

## Surfaced Requirements
- **`~user` named-home form untested across all path-resolving predicates
  (open, pre-existing).** `Path.expanduser()` resolves `~root/...` to a named
  user's home with no `ConfigError`; no predicate test covers it, and a
  mis-typed `~user` would silently expand. Not introduced by this fix (shared by
  all five predicates). *Triage status: open — candidate for a cross-predicate
  edge-case test chunk.*
- **`failure_mode="other"` is the first manifest use of the `other` label.**
  Worth confirming the audit/observability surface renders `other` distinctly
  (it is a valid `_FAILURE_MODES` member; no special-casing observed). *Triage
  status: open — verify at next observability pass.*

## Upstream Fixes
- `src/gvm_hooks/predicates/artefact_existence.py` (P4-C03 code): `path` and
  `path_glob` branches now `expanduser()`, aligning with the four sibling
  predicates + `_shared` and making the module docstring true. P4-C03's tests
  re-run and passing (36, up from 34 with the 2 new tilde tests). Committed
  separately (2f9af20) as an atomic fix distinct from the rule.

## Notes for Downstream Chunks
- All **8 predicate types now have a live dogfood rule** (GE-7 8/8 complete in
  the dogfood sense): tool-sequence, paired-file, side-effect, content-shape,
  parallel-dispatch, triage-bypass, citation-extraction, **artefact-existence**.
- The dogfood manifest now has 8 `[[rules]]` + 1 `[[tail_check]]`.
- All path-resolving predicates now uniformly `expanduser()` the literal-path
  forms — future predicates should match (and may reuse `_shared`).
- The kill-switch is WARN-mode; promotion to block (a real halt) is Slice J and
  needs explicit user authorisation per feedback_no_silent_allows.

## Retrospective
The chunk's headline lesson repeats Slice B's: the breadcrumb framing ("upgrade
the stub") was stale — P4-C03 had already done the predicate upgrade, so the
real remaining work was a one-rule manifest authoring task. Verifying actual
repo state before trusting the breadcrumb caught it. The substantive value came
from the parallel-site sweep on a Minor docstring finding: it exposed a genuine
cross-predicate behavioural inconsistency (artefact-existence the lone non-
expanduser outlier) that a per-file review missed. The framework's own discipline
(rule 26) surfaced exactly the kind of silent divergence the framework exists to
catch — and the user-owned-triage split (rule 25) kept an out-of-chunk
behavioural change from being applied unilaterally.
