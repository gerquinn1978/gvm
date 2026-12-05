# Build Checks — Gate Enforcement Framework

Mechanical pre-commit / pre-build checks promoted from recurring review findings.

## Active checks

### BC-1 — Fix-propagation consistency (promoted R3 2026-05-14)

**Pattern observed in:** R1 (latency target, GE-2 wording, OOS-8), R2 (stage count, P4-C09 wiring matrix refs), R3 (test cases TC-GE-2-02 / 6-01 / 8-01 / 11-01 / 16-01 / N1 section header, coverage-audit Domain 3 count, architecture-overview §8 ADR counts).

**The pattern:** when a requirement body or primary ADR is amended, the change does not propagate to: (a) requirements index summaries, (b) out-of-scope cross-references, (c) test cases asserting numeric thresholds or field names, (d) architecture-overview synthesis tables, (e) coverage-audit traceability rows, (f) wiring-matrix chunk references.

**Check (to be implemented as part of P5-C07 pre-commit hook, ADR-RA-011 extension):**

For every amended requirement/ADR (detected by diff against last commit), grep for:

1. Numeric values in the requirement body (latency budgets, thresholds, sizes). Verify the same values appear in the requirements index, test cases asserting the requirement, and any synthesis table.
2. Field names introduced or renamed. Verify test cases that reference the requirement use the canonical field name (cross-check against the dataclass definition in the relevant spec).
3. File extensions / paths declared in cross-cutting ADRs. Verify test cases use the canonical extension.
4. `[REMOVED]`, `DROPPED`, `~~strikethrough~~` annotations in any artefact. Verify no surviving consumer references the removed item.
5. Section heading text matching `### GE-XX —` or `#### GE-XX —` patterns. Verify the heading matches the requirement body's threshold/wording.

**Last triggered:** R3 2026-05-14 (6 test cases, 2 coverage-audit counts, 1 architecture-overview count, 1 P5 chunk count).

**Promotion criterion satisfied:** flagged in R1, R2, R3 — 3 consecutive rounds.

### BC-2 — Test case schema-drift detector (promoted R3 2026-05-14)

**Pattern observed in:** R3 only (6 distinct tests reference non-existent fields/types/extensions: TC-GE-2-02, TC-GE-6-01, TC-GE-8-01, TC-GE-11-01, TC-GE-16-01).

**Check:** for every test case in `test-cases/test-cases.md` that asserts on a field name, type name, or file extension, verify the referenced symbol exists in the current specs. Specifically:

1. Test case asserts `AuditRecord` field name → check ADR-OB-001 schema.
2. Test case asserts predicate return type → check `PredicateResult` definition in cross-cutting §4.3.
3. Test case asserts manifest file extension → check ADR-CC-002 manifest format decision.
4. Test case asserts `outcome` value → check ADR-RT-011 outcome enum.

Mismatches surface as warnings (do not block commit; surfaced in pre-commit output).

**Last triggered:** R3 2026-05-14.

**Promotion criterion:** flagged in R3 only — promoted preemptively because the impact is high (build agents fail tests against conforming code) and the detection logic is mechanical.

### BC-4 — Canonical-source-bottoming for cross-spec amendments (promoted R11 2026-05-24)

**Pattern observed (R10 + R11):** When a spec amendment introduces a cross-reference to another spec section ("see observability §5.3" / "per cross-cutting §4.4" / "ADR-CC-006 — the canonical source"), the producer-side spec amendment must verify that the referenced section *actually contains* the canonical definition. R10 surfaced 3 instances of this pattern (MP-1 `additionalContext` envelope deferred between observability §5.5 and ADR-RT-016; MP-2 `PromotionBlockedError` referenced by ADR-RT-017 + wiring matrix as "new typed error per ADR-CC-006" but absent from ADR-CC-006; MP-3 duration grammar cross-referenced as "observability §5.3" but §5.3 is the `status --json` output schema). R11 surfaced 4 more instances (MP-R11-1 inline `KNOWN_OUTCOMES` enum drift at observability §5.1 + runtime-substrate §246; SP-R11-B1 `PromotionBlockedError` missing from ADR-RT-013 module-layout; SP-R11-B3 `lookback_duration` row self-referential dangling pointer; SP-R11-A1 coverage-audit §9 denominator drift). **Total: 7 instances across 2 rounds — well past the BC-1b precedent's "3 distinct rounds" promotion criterion.**

**Root cause:** Incremental spec amendments don't bottom out in a single source of truth. Two specs cross-reference each other ("see other spec"); neither contains the actual definition. The defect class is structurally distinct from BC-1 (which is about *rename propagation* — a value changes and sibling sites carry the old value). BC-4 is about *forward references to undefined content* — a pointer to a section that doesn't have what the pointer claims.

**Check (mechanical pre-commit — extends `_text` parser into a cross-reference resolver):**

When a spec commit modifies a `*.md` file in `specs/`, grep the diff for cross-reference patterns:

1. **Inline section references:** `\b(see|per|in|under|reference[d]?)\s+[A-Za-z_-]+\.(md|html)\s+(§|section|ADR)` — e.g. "see cross-cutting.md §4.5", "per ADR-CC-006".
2. **Bare section references:** `(observability|cross-cutting|runtime-substrate|rule-authoring|implementation-guide|coverage-audit)\s+(§|ADR-)\s*[A-Z0-9.-]+` — e.g. "observability §5.3", "ADR-RT-016".
3. **For each cross-reference**: locate the referenced section in the target spec. Verify the section CONTAINS the definition the pointer claims:
   - If the pointer claims a "canonical" definition: the section must contain a definition-style heading or a field table or a numbered specification (not just a forward reference to yet another section).
   - If the pointer claims a "shape" / "schema" / "contract": the section must contain a field table, signature, or structured contract.
   - If the pointer claims a "value" / "enumeration" / "constant": the section must contain the value or enumeration verbatim (not just describe it).

   If the referenced section is just a further pointer ("see X" → "see Y" → ...), flag as a dangling-reference defect.

4. **Self-referential check:** when an amendment within section X adds a sibling reference back to section X (e.g. observability §5.5 referencing observability §5.3), verify the referenced subsection actually contains the claimed content. R11 SP-R11-B3's pattern: §4.5 declared the canonical grammar in its own canonical-grammar subsection, but the key-table 10 lines above still pointed at "§5.3" — the within-section sweep was incomplete.

**Severity:** Important on first detection (pre-commit warning). Critical if the referenced section is missing entirely.

**Implementation home:** the same pre-commit hook that ships BC-1, BC-1b, BC-3 (P5-C07 currently Could-priority). Until then, BC-4 is enforced by reviewer discipline: when amending a spec to add a cross-reference, the reviewer grep-verifies the target section contains the referenced definition.

**Composes with HG7 (`HG7-READ`)** producer-side mandate in `/gvm-tech-spec`: HG7 catches code-in-spec; BC-4 catches reference-to-empty-spec. Both are about the contract surface being complete, but they catch different defect classes.

**Last triggered:** R11 (2026-05-24).

**Promotion criterion satisfied:** 7 instances across 2 rounds (R10 + R11). The R10 calibration entry named BC-4 as a promotion candidate; R11 confirmed recurrence with multi-panel evidence (MP-R11-1 was 2-panel-confirmed). Automatic promotion per the BC-1b precedent ("3 distinct rounds" trigger satisfied by 7 instances across 2 rounds, with the multi-panel R11 evidence demonstrating the pattern is observable by orthogonal panels).

---

### BC-5 — Impl-guide phase-numbering collision scan (promoted R11 2026-05-24)

**Pattern observed (R10):** When `/gvm-tech-spec` Phase 5 (implementation-guide write) selects a phase number per the phase-numbering collision detection rule, the existing rule reads `build/handovers/*.md` to determine the highest in-use phase number — but does NOT read the existing impl-guide for `### Phase N` headings. R10 surfaced this when Slice J was authored as Phase 10 (collision-detection saw `build/handovers/` highest = P9, so picked P10) — but the impl-guide already contained a deferred `### Phase 10 — Self-host milestone` section with chunk IDs P10-C01, P10-C02. The collision was not caught until R10's Panel A surfaced it; resolution required renumbering the deferred phase to Phase 11.

**Root cause:** Collision detection looked at only one source (built handovers) when the impl-guide itself is a second source of phase declarations.

**Check (mechanical at impl-guide write time — `/gvm-tech-spec` Phase 5):**

Before assigning a phase number to a new phase, scan BOTH:

1. `build/handovers/*.md` — extract every `P{N}-C{XX}` ID; record the highest `N`.
2. The existing `specs/implementation-guide.md` (and any `*-implementation-guide-*.md` siblings) — extract every `### Phase N` / `## Phase N` heading AND every `P{N}-C{XX}` chunk ID; record the highest `N`.

Union the two sets. New phase number MUST be `max(union) + 1`. Record the chosen base phase number in the impl-guide's Changelog with rationale ("Starts at P{N} — collision-scanned `build/handovers/` (highest = P{M}) + impl-guide (highest = P{K}); next free is P{N}").

**Severity:** Important on detection. Critical if the collision goes uncaught and a build chunk is dispatched against the wrong P-C ID.

**Implementation home:** `/gvm-tech-spec` Phase 5 (impl-guide write time). The collision-scan logic is one new function: `find_highest_phase_number_in_impl_guide(impl_guide_path)`. Composes with the existing `find_highest_phase_number_in_handovers(handovers_dir)`.

**Composes with rule 8 (immutable handovers and prompts)** — the existing pattern preserves committed artefacts as historical records; BC-5 prevents the prospective collision before it lands in a handover.

**Last triggered:** R10 (2026-05-24).

**Promotion criterion satisfied:** 1 instance, single-panel (Panel A). Promotion preemptive (matches BC-2 precedent — promoted in a single round because the impact is high: a builder navigating to the wrong P-C ID builds the wrong module, and the detection logic is mechanical). R10's calibration entry named BC-5 as a promotion candidate; the impact-asymmetry argument applies (silent collision → wrong build chunk → wasted work).

---

## R11 promotion (2026-05-24): BC-4 + BC-5 active

**BC-4 — Canonical-source-bottoming.** Promoted R11 with 7 instances across 2 rounds of evidence (R10 + R11). The R10 calibration entry named the candidate; R11's recurrence with multi-panel confirmation (MP-R11-1: 2-panel B + C) satisfies the promotion criterion. Active check; enforced by reviewer discipline until P5-C07 pre-commit hook lands.

**BC-5 — Impl-guide phase-numbering collision scan.** Promoted R11 preemptively (single-round detection, but high-impact failure mode + mechanical detection). The R10 SP-A1 finding (Phase 10 collision with deferred self-host milestone) is the motivating evidence. Implementation home: `/gvm-tech-spec` Phase 5.

**Discipline reflection (auditable for future rounds).** R11 surfaced the BC-1 fix-propagation pattern recurrence (3rd round of evidence for the canonical-source-bottoming defect class spanning R10 + R11). The promotion criterion was met at the moment R11's findings landed; deferring to user disposition is not the discipline — automatic promotion is, with user ratification at the calibration step. Promotion is now retroactive to R11 with rationale documented.

## Retired checks

(None — first build-checks file.)

## R4 update (2026-05-14)

**BC-1 (Fix-propagation consistency):** Last triggered R4. Now fired 4 consecutive rounds. Active.

**BC-2 (Test-vs-spec drift):** Last triggered R4. Fired 2 consecutive rounds. Active.

**BC-3 candidate — Executable-pseudocode sanity check.** Pattern observed in R3 (P-TRIAGE regex `(critical\|important)` literal-pipe bug → silent zero-match) and R4 (normalise_section_name strips its own hyphen separator via `category.startswith("P")`). Both are spec pseudocode that compiles cleanly but doesn't do what the prose claims. Promote at R5 if observed again. Detection: every fenced `python` code block in a spec file is `python -c "..."` smoke-tested for syntax AND given a small fixture to dry-run. Failures surface as warnings at spec-commit time.

## R5 promotion (2026-05-14): BC-3 active

**BC-3 — Executable-pseudocode sanity check** (promoted R5; 3 consecutive rounds of executable-pseudocode bugs):

- R3 finding: P-TRIAGE regex `(critical\|important)` — literal pipe, silent zero-match
- R4 finding: `normalise_section_name` strips its own hyphen separator
- R5 finding: `side-effect` predicate references `event.monotonic_ns_start` which doesn't exist on `CanonicalEvent`

**Check:** every Python code block (```python ... ```) in any spec file is parsed via `ast.parse()`. For each `Attribute` access (e.g., `event.monotonic_ns_start`), the receiver type is looked up in the project's dataclass inventory; the attribute must exist on the inferred type. For each function call, the call must reference either a stdlib symbol, a project-defined function, or be tagged as a literal example. Hits surface as warnings at spec-commit time.

**Last triggered:** R5. Active.

**Build-check meta-update:** BC-1 fired 5 consecutive rounds; BC-2 fired 3; BC-3 newly promoted. The growing list of build-checks is itself a signal that the framework's manual review depth is exceeding what manual reviews can sustain. The intervention is to ship the checks (which is what this framework is for).

## R17 promotion (2026-05-22): BC-1b active

**BC-1b — Parallel-site sweep across identifier variants** (promoted R17 — refinement of BC-1; same defect class, narrower grep recipe):

**Pattern observed in:** R10 (rule_name spec drift surfaced via 3-panel), R16 (R16-6 sibling field-name asymmetry `roster_scripts_dir` vs `resolver_scripts_dir`), R17 (I-1 `_ROSTER_SCRIPTS_DIR` constant retaining the old name in 4 test files after P9-C01's field rename).

**The refinement.** BC-1's mechanical recipe greps for the *string-literal token* of the renamed/changed concept. That recipe catches:
- Config-string literals (`"foo_bar"` → `"baz_qux"`)
- Spec text mentioning the concept
- Test fixture strings
- Comment references

That recipe MISSES:
- Python identifier names (`_FOO_BAR` UPPER_SNAKE constants, `foo_bar` snake_case helpers, `FooBar` CamelCase classes)
- Type-annotation-only references that carry the concept name as a token
- Test module-level constants whose VALUE is fed into a renamed config field — the value-string gets updated; the binding-identifier does not

In R17 I-1, the chunk's own parallel-site sweep was correctly run for the string-literal `roster_scripts_dir → resolver_scripts_dir`. It found 0 executable hits. But the *Python identifier* `_ROSTER_SCRIPTS_DIR` (the constant declared in 4 test files whose value was being passed into the now-renamed config field) was not grepped — same concept, different grammatical form. R17's dual review surfaced the leak; calibrated Panel D + Blind Panel D both flagged it.

**Check (extension to BC-1's recipe — same Tier-1, mechanical pre-commit).**

When BC-1 detects a rename of concept `foo_bar` to `baz_qux`, also grep for the following variants across `src/`, `tests/`, `specs/`, `requirements/`, `test-cases/`:

| Variant | Form | Example |
|---|---|---|
| Snake-case identifier | `foo_bar` (lowercase) | function/variable names |
| UPPER_SNAKE_CASE | `FOO_BAR` | constants |
| Underscored identifier | `_foo_bar` / `_FOO_BAR_` | private/module-scope names |
| CamelCase | `FooBar` | class names |
| Hyphenated | `foo-bar` | spec/doc text or kebab-case file names |
| Plural | `foo_bars` / `FOO_BARS` / `FooBars` | collection names |

For each variant found at an executable site (Python source, test files), default to FIX (rename in place); reviewers may exempt with an inline comment `# parallel-site-not-applicable: <rationale>` per shared rule 26's exemption mechanism.

**Why this matters beyond BC-1.** BC-1's promotion criterion was 3 consecutive rounds (R1/R2/R3). BC-1b's evidence base is **3 distinct rounds across an 8-round span** (R10, R16, R17) — the defect class has the staying power of a structural problem, not a one-off mental-model slip. R10 closed it for one concept; R16 surfaced it for the next concept's sibling site; R17 surfaced it again in identifier-vs-string-literal grammatical form. Mechanical detection beats human discipline at this defect class because the surface area scales with codebase size and renaming frequency, neither of which the human reviewer can hold in working memory.

**Last triggered:** R17 2026-05-22. Active.

**Implementation home (forward pointer).** The mechanical implementation belongs to P5-C07 (pre-commit hook, currently Could-priority deferral). Until then, BC-1b is enforced by reviewer discipline: when applying a fix that BC-1 would trigger on, ALSO run the variant grep recipe above before declaring the fix complete.

**Composes with self-application (P10-C02).** When the gvm-build SKILL.md rule 26 is promoted to mechanical enforcement (Phase 10 — currently Deferred), BC-1b's variant-grep recipe is the canonical detection logic the rule's predicate runs. The two are the same rule at different layers of enforcement (BC-1b is the pre-commit check; rule 26 is the post-commit gate-enforcement hook).
