# Handover: P4-C01f-f — HTML §4.7 resync (fenced block + prose body)

## Status: Complete
## Commit: 8 commits since P4-C01f-e a3f82d1 → P4-C01f-f (HEAD)
## Branch: main

## Files Created
- `build/prompts/P4-C01f-f.md`

## Files Modified
- `specs/rule-authoring.html` — §4.7 fenced TOML block resync to MD (added `resolver_scripts_dir`; replaced `\$\{captured\}` with literal `${captured}`; updated `within_next_n_calls = 10` → `50`); ported the four normative subsections from MD §4.7 (Config schema table, Resolution semantics, Interpolation contract table, Window semantics).

## Tests (verified)
- Full repo suite ex-stress: 1121 passed, 10 skipped, 1 warning. Exit code 0.
- Drift detector: `predicates lint --drift` → exit 0, `OK (0 drift findings)`.

TDD-1 exempted: pure HTML/MD pairing fix — no behavioural surface change; HTML is mirroring existing MD §4.7 content (verified by token-for-token equivalence on the ported prose; difflib ratio 1.0000).

## Test Command
`python -m pytest --ignore=tests/stress`

## Hard Gate 8 (chunk-acceptance smoke — GATE-1)

Smoke command: `python -m gvm_hooks predicates lint --drift`
Exit code: 0

Structural assertions verified:
- stdout reports `OK (0 drift findings)` (regression check — MD §4.7 unchanged).
- HTML §4.7 fenced TOML block contains 9 expected bare keys including `resolver_scripts_dir` and `${captured}` literal substitution sigil.
- HTML §4.7 prose contains Config schema `<table>` (6 rows), Resolution semantics `<ul>` (3 outcomes), Interpolation contract `<table>` (7 properties), Window semantics `<p>`.

Hard Gate 8 exempted: pure HTML mirror — no user-facing code surface; the drift-detector smoke is the regression check.

## Diff Summary
`specs/rule-authoring.html` +87 lines (fenced-block 3-key adjust + 53-line prose port).

Diff budget delta: 0

## Code Review Findings

Review passes: [(1, 2), (2, 0)]

Pass 1 (2 Important):
- **specs/rule-authoring.html §4.7 prose body** — missing the four normative MD §4.7 subsections (Config schema, Resolution semantics, Interpolation contract, Window semantics). User-triaged disposition: "Fix HTML §4.7 prose body now". Fixed: ported all four subsections in this chunk.
- **specs/rule-authoring.html §4.x prose-body parallel-sweep gap** — reviewer flagged the sweep only checked fenced blocks. User-triaged disposition: out of scope for this chunk. Surfaced as new open requirement (see below).

Pass 2: 0 Critical/Important. token-for-token equivalence between MD §4.7 prose body and HTML §4.7 prose body verified by `difflib.SequenceMatcher` ratio 1.0000.

## Deviations from Spec
None.

## Surfaced Requirements

- **HTML/MD prose-body parity across §4.x (and possibly other sections)** — Pass-1 reviewer surfaced that the parallel-site sweep only checked fenced TOML blocks. Prose-body drift may exist in non-§4.7 sections. The drift detector reads fenced blocks only, so this is invisible to ADR-RA-013. Triage status: open — awaiting user decision. Recommended action: either (a) a follow-on chunk that diffs MD vs HTML at section-body granularity across the whole spec suite, or (b) a paired-file content-equivalence lint (deferred earlier as a separate option) that catches divergence as a defect class.

## Upstream Fixes
None. P4-C01f-e's Surfaced Requirement is now closed.

## Notes for Downstream Chunks

The drift wave is fully closed. MD §4.7 ↔ HTML §4.7 are byte-equivalent (modulo HTML markup); the four normative subsections appear in both. Future MD/HTML pairing drift may exist in other sections — see Surfaced Requirements.

realistic-fixture-not-applicable: pure HTML mirror; no test surface.

## Retrospective

The chunk grew from "1-line fix three values" to "port 53 lines of prose tables" when the reviewer surfaced that the prose body was diverged too. The user's scope-expansion call was the right one — partial parity (fenced block clean, prose missing) would have left an audit trail that "the spec drift is closed" while the binding interpolation-contract prose was absent from the HTML twin.

Pattern worth flagging: paired-file drift compounds. The fenced-block fix in P4-C01f-e (which removed `\$\{captured\}` from the HTML example) would have been incoherent if the HTML had retained the prose rule "MUST NOT escape as `\$\{captured\}`" while the fenced block did escape — but the HTML didn't have that prose rule, so the example silently violated a spec rule that only existed in MD. The full prose port closes that gap; the broader gap (any other §4.x with this shape) is now surfaced for downstream triage.
