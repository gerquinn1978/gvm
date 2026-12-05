# Handover: Slice-B-live-rule — citation-extraction dogfood (GE-7 2/8)

## Status: Complete
## Commit: 40f6e29 (branch `dogfood/slice-b-citation-rule`; manifest only — spec docs left uncommitted per commit-scope rule)
## Branch: dogfood/slice-b-citation-rule

## Files Created
- `build/handovers/Slice-B-live-rule.md` (this file)

## Files Modified
- `SKILL.rules.toml` (+~70 lines) — appended the `[[rules]]` block `cited-expert-must-be-logged` (7th rule) with a full header-comment rationale. **Committed.**
- `specs/implementation-guide.md` — Slice B row updated to "live rule shipped"; fixed the `--name=` → positional parallel site. **Not committed** (spec doc).
- `specs/implementation-guide.html` — paired companion of the Slice B row (dogfood paired-file rule). **Not committed.**
- `specs/forward-notes.md` — added "Live-rule propagation to the shipped plugin manifest (post-dogfood)" section recording the user's deferral decision + the cross-skill-ownership open question. **Not committed.**

## TDD / Tests (verified)
**TDD-1 exempted: rule-authoring + live-dogfood chunk — no production code written (the `citation-extraction` predicate it activates shipped under P4-C07 with 23 tests). The user-facing behaviour is verified by the live-fire below, not a new acceptance test.**

Regression check (predicate + manifest unchanged in behaviour):
- `pytest tests/unit/test_citation_extraction.py -q` → 50 passed, 4 skipped, exit 0
- `pytest tests/unit/test_activation_tracking_manifest.py test_validate_handler.py test_manifest.py -q` → 80 passed, exit 0

## Test Command
`python3 -m gvm_hooks validate .` (manifest validation; exit 0 iff clean)

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)
Smoke command (manifest validation + behavioural live-fire driven from the authored manifest config):
- `python3 -m gvm_hooks validate .`

Exit code: 0

Structural assertions verified (fixture live-fire, config loaded from `SKILL.rules.toml`):
- ACTIVE: a doc with a panel row `| Frederick Brooks | *MMM* |` + a matching positional `log-expert.py … "Frederick Brooks" …` audit record → `passed=True, pass_kind="active"`, `citations_seen=1` (the `**Note:**` line in the same doc was correctly NOT counted).
- REAL-ASSERTION proof: same doc, no matching log record → `passed=False` (not always-pass).
- NEGATIVE CONTROL: a `**Note:**` / `**Important**`-only doc → `passed=True, pass_kind="vacuous"` (no false-fail).
- `validate` reports `7 rules`; config round-trips: `citation_pattern` has exactly 1 capture group; `command_regex` contains `${captured}` and compiles after substitution.

## Diff Summary
`git diff --stat` (committed): `SKILL.rules.toml` +~70 lines (rule block + header comment).

Diff budget delta: 0

## Code Review Findings
This is the Hard Gate 3 independent-review convergence record.

**Review passes:** [(1, 1), (2, 0)]

- **Pass 1 (1 Important, 2 Minor):**
  - *Important (Brooks/Hunt-Thomas)* — citation_pattern charset excluded commas, so a comma-form canonical (`| Bass, Clements, Kazman | *…* |`) produced a silent **vacuous** pass — the rule's own `failure_mode=silent-skip`. **Fixed:** widened charset to `[A-Z][A-Za-z.,&'\- ]+?`. Correction to the reviewer's rationale (verified independently): the comma-form is **unregistered** (only the `Bass et al.` alias resolves), so the widening converts a silent vacuous pass into a **visible `unregistered` warn** — the on-purpose behaviour. Re-tested: live-fire still PASS; no false-fail on valid rows. Surfaced pass-1.
  - *Minor (McConnell)* — `command_regex`'s two `\S+` positionals assume single-token skill+phase; a phase shell-quoted with a space would false-fail. **Documented** in the comment (the `.*?` loosening was rejected — it risks a false-PASS by matching the name in another call's work field). Surfaced pass-1.
  - *Minor (Brooks)* — an italic header `| Expert | *Work* |` would capture "Expert" → unregistered false-fail. **Documented** (the ≥2-token fix was rejected — it would drop the legitimate single-surname `| Brooks |` form). Surfaced pass-1.
- **Pass 2 (0 Critical/Important):** all three dispositions verified correct; comma widening confirmed to introduce no false-fail on legitimate rows; TOML escaping + conceptual integrity confirmed. Converged.

Reviewer dispatch: GVM expert panel (Brooks/McConnell/Fagan/Hunt-Thomas + Freeman-Pryce), model sonnet, Finding Quality Gate applied. Not superpowers:code-reviewer.

## Parallel-site sweep (rule 26)
- Defect-class signature 1: the fictional `--name=` flag (D1). Searched `SKILL.rules.toml`, `specs/implementation-guide.md`, `.html`. Sibling rule `log-expert-after-expert-reference-read` uses only `log-expert\.py` (no name) — not affected. The impl-guide Slice B intent text carried `--name=<expert>` — **fixed** to positional in both `.md` and `.html`.
- Defect-class signature 2: citation_pattern is unique to this rule (no other rule uses `citation-extraction`) — no sibling sites.

## Deviations from Spec (Slice B prompt) — all user-approved
1. **citation_pattern** = expert-panel table-row form, NOT the prompt's `\*\*name\*\*\s*\(\*`. Evidence: the bold-paren form matched 0 panel rows repo-wide (specs/handovers/reviews/code-review all 0); it occurs only incidentally in 2 prompt files' prose. The prompt's form would fire vacuous forever.
2. **Anchor** = `PostToolUse:Write` + `path_in_payload`, NOT `Stop` + `path_glob`. Stop+glob rescans the whole standing tree each session → guaranteed false-fail surface. Per-Write scopes to the session-fresh file.
3. **command_regex (D1)** = positional form `log-expert\.py\s+\S+\s+\S+\s+["']?${captured}`, NOT the prompt's `--name=${captured}`. The real `log-expert.py` CLI is positional (`<skill> <phase> <expert> <work> <class> <tier> <event>`); there is no `--name=` flag. Verified: the prompt's regex does not match a real invocation.

## Surfaced Requirements
- **D2 — activation-logging capture gap (open, refined).** On ship date the audit held 0 of 3566 `PreToolUse:Bash` records with a real `log-expert.py` invocation. **Refinement (same session):** after this chunk logged its review panel via positional `log-expert.py` in this enabled root, those calls WERE captured in the audit (≥3 `Slice-B-live-rule` log-expert records observed). So the gap was NOT structural — the capture path works in enabled roots; the historical zero reflects that prior activation logging happened in non-enabled roots / pre-dispatch sessions. **What still blocks a real `pass_kind="active"`:** co-occurrence in ONE session — captured `log-expert.py` calls AND a Write of a citation-bearing doc naming those same experts within `within_next_n_calls`. Not yet observed end-to-end (only via fixture). The rule MUST stay warn-only until that real active pass is recorded. *Triage status: open — dogfood-completion gate.* Relates to: shared rule 1 enforcement, GE-1.
- **Plugin propagation (deferred).** The 7 live rules exist only in the dogfood manifest; the shipped plugin manifest (`gvm-design-system/SKILL.rules.toml`) carries only VAL-6. User decision 2026-05-29: "we will wire up after we have dogfooded to the end." Open design question: which manifest owns a cross-skill rule. Recorded in `specs/forward-notes.md`. *Triage status: deferred — post-dogfood.*

## Upstream Fixes
- `specs/implementation-guide.md` + `.html`: corrected the Slice B intent text from `log-expert.py --name=<expert>` to the positional form (D1 parallel-site). Not a prior chunk's handover; no tests to re-run.

## Notes for Downstream Chunks
- The expert-panel **table-row** form `| Name | *Work* |` is the canonical GVM citation site for the citation-extraction predicate — not inline bold. Future citation-style rules should target it.
- `log-expert.py` is **positional**; any rule matching its invocations must not assume a `--name=` flag.
- The dogfood manifest now has 7 `[[rules]]` + 1 `[[tail_check]]`.

## Retrospective
Harder than expected: the prompt prescribed three things that didn't match reality (citation pattern, anchor, and the `--name=` flag), each of which would have produced a rule that looks authored but can never fire a real active pass. The dogfood discipline (grounding the design in actual repo citation forms + the real `log-expert.py` CLI + the audit-log contents) caught all three before commit. The deepest finding (D2 — real log-expert.py calls absent from the audit) is itself the kind of silent-skip the rule exists to catch, and it now gates promotion honestly rather than being papered over by a passing fixture.
