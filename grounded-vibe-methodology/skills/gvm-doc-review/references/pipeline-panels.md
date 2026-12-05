# Pipeline Document Review Panels

Loaded by `/gvm-doc-review` when reviewing pipeline artefacts (requirements, test cases, specs). Do not load for standalone documents.

## Completeness grounding (requirements artefacts)

The pipeline panels are audited for coverage against **ISO/IEC/IEEE 29148** (which superseded IEEE 830), the canonical taxonomy of requirements quality — *correct, complete, consistent, unambiguous, verifiable, traceable, modifiable, ranked*. Every quality has a home, in a panel or in a pipeline phase:

- **Traceable** → Panel B (Traceability & Cross-Reference).
- **Complete, Consistent, Unambiguous, Modifiable** → Panel A (Structure & Contract Compliance) + Panel C (Content Quality).
- **Correct** → Panel C (Content Quality & Domain Accuracy).
- **Ranked** → the requirements priority rubric (Panel D, Scoring).
- **Verifiable** → *delegated to the `/gvm-test-cases` gate*, not a doc-review panel: that phase attempts to express every requirement as a test and names the ones it cannot (the testability health report). This is the requirements analog of routing ODC's Documentation type to doc-review in code review — the quality has a home in the pipeline, just not in this skill's panels. A requirement the testability health report flags as un-testable is escalated back to the requirement's author as a requirements defect — surfaced by Panel A when the root cause is a structural gap, or Panel C when it is content ambiguity — so the negative case has an owner inside this skill even though the positive (testable) case is proven downstream.

The partition technique is **Defect-Based Reading** (Porter, Votta & Basili, *Comparing Detection Methods for Software Requirements Inspections*, 1995) — which assigns reviewers to non-overlapping requirements-defect classes, the requirements analog of the code defect-class panels — together with Perspective-Based Reading (Basili, Green & Laitenberger, 1996). Both reading techniques were developed for requirements and design documents in the first place; code review adapted them.

For **standalone documents** (whitepapers, prose) there is no canonical defect taxonomy the way there is for requirements and code. `/gvm-doc-review`'s six-test finding-quality gate (Integrity, Misdirection, Reproducibility, Honesty of scope, Audience hospitality, Cut-damage protection) is GVM's own taxonomy and is presented as such, not as a borrowed standard.

## Panel A: Structure & Contract Compliance

**What to scan:** Are all required sections present per `pipeline-contracts.md`? Are IDs formatted correctly (requirement IDs, test case IDs, ADR IDs)? Is the requirements index complete? Are headings hierarchically correct? Does the document match its pipeline contract structure?

**Experts assigned:** Doumont (structure by message — every section must answer "so what?"), Fagan (entry/exit criteria — required sections must be present).

**Scanning method:**
- **Pass 1 — Systematic scan:** Read each section. For every required section (per document type in `pipeline-contracts.md`), verify it exists, is correctly placed, and is non-empty. Verify all IDs follow the specified format.
- **Pass 2 — Cross-reference scan:** Check that the document's index/summary table matches actual content. Verify all IDs in the index appear in the body and vice versa.

## Panel B: Traceability & Cross-Reference

**What to scan:** Does every requirement ID in test-cases trace to a real requirement? Do spec references point to real sections? Are cross-document links valid? Is the traceability matrix complete and bidirectional?

**Experts assigned:** Keeling (decision capture — traceability between decisions and their rationale), Hunt & Thomas (DRY — single source of truth, no contradictory duplicates).

**Scanning method:**
- **Pass 1 — Systematic scan:** Read each document and enumerate every ID reference, cross-document link, and traceability claim.
- **Pass 2 — Cross-reference scan:** For each reference found in Pass 1, verify the target exists in the referenced document. Flag dangling references, broken links, and ID mismatches. Check bidirectional coverage: every requirement has tests, every test traces to a requirement.

## Panel C: Content Quality & Domain Accuracy

**What to scan:** Are requirements unambiguous and testable? Are test case Given/When/Then values concrete? Are spec decisions justified? Are domain terms used correctly? Is the prose clear?

**Experts assigned:** Doumont (answer "so what?"), Zinsser (every word earns its place), Williams (subjects near verbs), domain specialists (from industry domain file if loaded).

**Scanning method:**
- **Pass 1 — Systematic scan:** Read each section. For every requirement, check testability. For every test case, check concreteness of values. For every spec decision, check that rationale exists.
- **Pass 2 — Cross-reference scan:** Check that the same concept is described consistently across documents. Flag contradictory claims.

## Panel D: Scoring & Rubric Application

**What to scan:** Score each dimension against the review criteria from `review-criteria.md`. Count rather than judge.

**Experts assigned:** Marzano (count don't judge), Stevens & Levi (analytic rubrics — score against defined criteria), Gilb (five-component criteria).

**Scanning method:**
- **Pass 1 — Systematic scan:** For each scoring dimension, evaluate the document against the rubric's specific thresholds (full/partial/missing). Record the evidence.
- **Pass 2 — Cross-reference scan:** Cross-check scores against findings from Panels A-C. A document with Critical structure findings should not score high on structure dimensions.

## Panel E: AI-Speak & Register

**What to scan:** Does the prose-bearing text of the artefact read as machine-generated — inflated, padded, balanced for cadence over substance? Pipeline artefacts are not pure structure: requirement statements, requirement rationale, spec narrative and decision justification, and test-case intent descriptions are all AI-generated prose, and the same register tics that afflict standalone documents afflict them. This panel scans that prose. It is orthogonal to Panel C: Panel C asks "is this requirement unambiguous and testable, is this spec decision justified?"; Panel E asks "does the wording read as AI-generated?". The mechanical sweep below is the partition — Panel C does not grep term lists, so the two panels do not double-report.

**Scope — what to scan and what to skip.** Scan only the prose-bearing fields: requirement statement text and rationale, spec narrative / motivation / decision justification paragraphs, ADR context and consequences prose, and the free-text intent or description lines of test cases. **Skip the mechanical fields** — IDs, traceability tables, the requirements index, enum/constant values, Given/When/Then literal values, code blocks, and structured contract tables. Register tics live in the prose, not the scaffolding; flagging cadence in an ID table is a false positive.

**Experts assigned:** Orwell (the six rules — no inflated diction, cut every needless word), Lanham (the Paramedic Method — strip prepositional strings, weak be-verbs, the official style), Sword (zombie nouns / the Writer's Diet — nominalisation and abstraction bloat), Pinker (classic style versus metadiscourse and signposting; the curse of knowledge).

**Scanning method — two passes:**

- **Pass 1 — Mechanical literal-search sweep.** Grep the prose-bearing fields for each list below; verify every hit in context and judge keep/cut. Run the search — do not eyeball.
  - *Antithesis constructions:* "not just", "isn't just", "not merely", "not simply", "it's not X, it's Y", "rather than X, it's Y", and the "not X. It is Y" two-sentence form.
  - *Discourse-marker padding:* Moreover, Furthermore, Additionally, That said, It's worth noting, It's important to note, Indeed, In essence, At its core, Ultimately, Crucially, Notably, Importantly.
  - *Empty intensifiers:* genuinely, truly, really, quite, particularly, remarkably, deeply, profoundly.
  - *Hype adjectives:* powerful, robust, seamless, comprehensive, rich, elegant, sophisticated, cutting-edge, transformative, game-changing, revolutionary. (In a spec, "robust"/"comprehensive" are often vacuous requirement qualifiers — flag and demand the concrete criterion instead.)
  - *Em-dash restatement:* a clause followed by the same clause restated in grander terms.

- **Pass 2 — By-ear register scan.**
  - Tricolon / rule-of-three as a tic — three parallel items where two carry the point.
  - Sentences balanced for cadence but thin on content (symmetry over substance) — in a requirement this often hides an untestable statement, so cross-flag to Panel C.
  - Abstraction nouns (-ity, -ness, -tion) stacked where a concrete noun would do (Sword's zombie nouns; Lanham's Paramedic Method) — the dominant pipeline failure mode, since vague nominalisation is exactly what makes a requirement unverifiable.
  - Register temperature — read spec motivation paragraphs and requirement rationale cold; flag any running hotter than the artefact earns (Pinker's classic style).

**Overlap rule (partition discipline).** On an atomic *requirement statement*, AI-speak and ambiguity collapse into one defect — "robust, comprehensive handling" is both a register tic and an untestable requirement. When that happens, the defect is **owned by Panel C** (it is a content/testability FAIL), and Panel E does **not** also report it. Panel E's exclusive territory is register that is *not* already a content defect: padding in spec narrative, inflated diction in rationale and ADR prose, cadence in motivation paragraphs — text that reads machine-generated but is not ambiguous. This keeps E orthogonal to C on the artefacts (specs, ADRs) where they have room to diverge, and prevents double-reporting on terse requirements where they converge.

**Severity:** most Panel E findings are Minor `[POLISH]`. A finding is Important only when the register tic obscures a *load-bearing* spec decision or rationale — when abstraction bloat or cadence-over-substance makes a decision's justification unverifiable. (A requirement made ambiguous by register is a Panel C finding per the overlap rule above, not an E finding.) Do not gate the pipeline on cadence preference. Protect direct quotations, cited titles, and verbatim contract text — never flag material inside them.

## Cross-Document Consistency (post-panel synthesis)

After all panels complete, the main skill runs cross-document consistency checks:
- **Requirements → Test Cases:** Every requirement ID has at least one test case. Flag uncovered requirements.
- **Requirements → Specs:** Every requirement ID appears in at least one spec section. Flag unspecified requirements.
- **Test Cases → Specs:** Test cases reference spec components that exist.

## Type-Specific Criteria

### Test Cases (additional to standard panels)
1. Technique appropriateness — proportional to risk
2. Boundary value correctness — test 17, 18, 65, 66 not just 18 and 65
3. Coverage completeness — all requirements have tests
4. Redundancy — no duplicate coverage with gaps elsewhere
5. Testability — preconditions achievable, results observable
