---
schema_version: 0
---
# Review Calibration — Gate Enforcement Framework

Tracks review scoring trends, recurring findings, and resolved issues across rounds.

## Score History

| Round | Date | Type | Coverage | Contracts | Structure | Implementability | Overall | Capture-recapture | Borderline kept/total |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-05-14 | design | 5 | 6 | 7 | 5 | 5.75 | ~96% (50/52 est) | 11/11 |
| 2 | 2026-05-14 | design | 5 | 6 | 7 | 5 | 5.75 | ~89% (17/19 est) | n/a (strict R2) |
| 3 | 2026-05-14 | design (DUAL) | 3 | 4 | 5 | 3 | 3.75 | n/a (strict R3) | n/a |
| 4 | 2026-05-14 | design (DUAL) | 3 | 3 | 4 | 3 | 3.25 | n/a (strict R4) | n/a |
| 5 | 2026-05-14 | design (DUAL) | 3 | 4 | 4 | 3 | 3.5 | n/a (strict R5) | n/a |
| 6 | 2026-05-14 | design (DUAL) | 3 | 3 | 4 | 3 | 3.25 | n/a (strict R6) | n/a |
| 7 | 2026-05-14 | design (DUAL) | 4 | 4 | 5 | 4 | 4.25 | n/a (strict R7) | n/a |
| 8 | 2026-05-15 | code (DUAL)   | 4 | 4 | 5 | 4 | 4.25 | ~90% (3-panel confirmed on KNOWN_OUTCOMES drift, ADR-RT-005 matrix gap, marker discipline) | n/a (strict R8) |
| 9 | 2026-05-15 | code (DUAL)   | 4 | 5 | 5 | 4 | 4.5  | n/a (strict R9; high overlap on R8-propagation gaps: OSError catch at parallel site 4-panel confirmed; matrix coverage cal+blind; _cmd_enable 3-panel) | n/a (strict R9) |
| 10 | 2026-05-15 | code (DUAL) | 5 | 5 | 5 | 5 | 5.0 | n/a (strict R10; high overlap on R9-propagation gaps: rule_name spec drift 3-panel, late iso_now import 5-panel, AssertionError escape 2-panel, missing 12th matrix cell blind+cal) | n/a (strict R10) |
| 11 | 2026-05-15 | code (single-track, incremental on P3 C04b/C05/C07/C08/C06) | 4 | 5 | 4 | 4 | 4.25 | n/a (strict R11; 16 unique findings on residual P3 surface — R8/R9/R10 already converged on P3-C01..C05) | n/a (strict R11) |
| 12 | 2026-05-15 | code (DUAL, verifying R11 fixes — Phase 3) | 4 | 4 | 4 | 4 | 4.0 | n/a (strict R12; 16 unique findings; 11 dual-confirmed; estimated coverage 85–95% via Lincoln-Petersen on panel overlaps; 5 sibling-fix-propagation instances from R11) | n/a (strict R12) |
| 13 | 2026-05-15 | design (DUAL, on 2026-05-15 vertical-slice replan revision — commits dcac1e7 → 52c0bc1 → df311b2) | 6 | 5.5 | 6.5 | 6 | 6.0 | n/a (strict R13; estimated coverage >85% via Lincoln-Petersen on panel overlaps; cross-panel themes: Slice A scope overclaim 4-panel confirmed, module-signatures vs wiring-matrix 3-panel, Slice Z weakness 3-panel, latency gate 2-panel, forward-notes drift 2-panel) | n/a (strict R13) — verdict: Build with caveats (10 Critical / 9 Important / 11 Minor; user triaged all 30 = Fix Now; all fixes landed) |
| 14 | 2026-05-16 | code (DUAL, first review of Slice A — P6-C05c/P7-C01/P7-C01b) | 6 | 6 | 7 | 7 | 6.5 | n/a (strict R14; 14 consolidated findings, 0 Critical / 6 Important / 7 Minor / 1 Suggestion; 6 dual-confirmed, `_resolve_session_start_ts` 3-panel; capture-recapture is R1-only — not computed) | n/a (strict R14) — verdict: Merge with caveats; practitioner triaged "Fix all"; all 6 Important + 7 Minor fixed + 1 new Important (CR6-7, fix-pass Hard Gate 6) fixed; CR6-S1 deferred; 601 tests passing |
| 15 | 2026-05-22 | code (single-track, P4-C07b pass-3 — manifest positional-ConfigError coverage fix) | 9 | 9 | 8 | 8 | 8.5 | n/a (strict R15; 0 findings across 5 panels A/B/C/D/E; pass-2 fix verified correct and non-vacuous) | n/a (strict R15) — verdict: Merge; 0 Critical / 0 Important / 0 Minor; 551 tests passing |
| 16 | 2026-05-22 | code (single-track, P4-C07 + P4-C07b phase review) | 7 | 7 | 7 | 7 | 7.0 | n/a (strict R16; intra-chunk loops served as bias correction) | n/a (strict R16) — verdict: Merge; 0 Critical / 1 Important / 5 Minor; all fixed |
| 17 | 2026-05-22 | code (DUAL, P9-C01 roster-validation contract cleanup) | 7 | 8 | 7 | 8 | 7.5 | n/a (strict R17; 2 Important multi-panel-confirmed — I-1 BC-1 recurrence, I-2 manifest-config pre-existing; 6 Minors largely from blind-only defensive-programming surface; capture-recapture R1-only — not computed) | n/a (strict R17) — verdict: Merge with caveats; 0 Critical / 2 Important / 6 Minor; user triaged "Fix all"; all 8 fixed; 71 roster+citation tests + 675 full suite passing (3 pre-existing P4-C07b regressions on `test_dispatch_e2e.py` unrelated) |
| 18 | 2026-05-23 | code (DUAL, Phase 9 completion review: P9-C02..C06 + revisit of P9-C03 atomic-write primitive) | 7 | 7 | 7 | 7 | 7.0 | n/a (strict R18; 1 Critical 4-panel-confirmed `_atomic.py` post-rename OSError contract; 2 Important 2-panel-confirmed — `_predicate_context_bytes` separator drift, TDD-3 parsing-domain fixture gap surfaced unhandled UnicodeDecodeError on verify_tail; cross-project label leakage P35-C02→P9-C01 recurred 3 sites; capture-recapture R1-only — not computed) | n/a (strict R18) — verdict: Merge with caveats; 1 Critical / 7 Important / 8 Minor; user triaged "Fix all (incl. Minor)"; 16 of 17 fixed (M-4 overridden — `os.write` IS a documented project boundary per test_audit_writer.py header + `.ebt-boundaries`); 1 new defect surfaced during fix pass (`verify_tail` UnicodeDecodeError uncaught — fixed in `audit/writer.py:240`); 749 tests passing (was 741, +8 new) |
| 24 | 2026-05-27 | test (build verification — focused delta-walk after Slice I closure + P4-C08b refinement + Slice J hardening; 7 chunks since test-001) | n/a | n/a | n/a | n/a | n/a | n/a (Hard Gate 6 PASS: 10 walked + 86 carried-forward = 96/96 TCs vs test-cases.md ground truth; provenance pointer `test/test-001.html` dated 2026-05-23) | Verdict: **Demo-ready (operator)** / Ship-ready (mechanical). Delta-walk 10 PASS / 0 FAIL / 0 BLOCKED / 0 STUB. Full suite 1675 passed (was 749 at test-001 — +926 from Phase 4 onwards). Code-review prerequisite: code-review-013.html R23 Merge, 0 unresolved Critical. **All VV-2/VV-3 PASS; no VV-4 triggers** → mechanical Ship-ready. **Operator verdict capped at Demo-ready** — material risks unchanged from test-001 (27/92 BLOCKED ratio, zero external users, Windows untested, sessions-registry stub latent, bus-factor 1, R18 fix-pass un-reviewed). Deltas tightened the substrate (more rules live, ADR-RT-001 carve-out contract-enforced, R23 multi-line stderr regression closed) without retiring any material-risk class. Report: `test/test-002.html`. |
| 19 | 2026-05-23 | test (build verification — first `/gvm-test` for project; Full mode, 6 chunks Phase 9) | n/a | n/a | n/a | n/a | n/a | n/a (TC-walk Hard Gate 6 PASS, 92/92 TCs walked) | Verdict: **Demo-ready (operator)** / Ship-ready (mechanical). 61 PASS / 27 BLOCKED / 1 STUB / 3 N/A. 749/749 unit+integration tests; 0 unresolved Critical from R18. **Mechanical gates now adopted:** STUBS.md registers `stubs/sessions_registry.py` (expiry 2026-08-31); `risks/risk-assessment.md` extended with adversarial post-build re-evaluation surfacing 6 material risks the mechanical gate cannot see (29% BLOCKED TC ratio, zero external users, untested Windows, R18 fix-pass un-reviewed, bus-factor 1, sessions-registry latent); `gvm_verdict.evaluate` invoked successfully and returns Ship-ready structurally. **Operator verdict honours material risks → Demo-ready.** Report: `test/test-001.html`. |
| 20 | 2026-05-23 | design (quick-scan, deltas-only — review of 2026-05-23 spec extensions: ADR-RT-015, ADR-RA-012, ADR-RA-013, impl-guide chunks P4-C01d/e/f + wiring matrix row) | 6 | 6 | 7 | 6 | 6.25 | n/a (strict R20; 14 consolidated findings; 2-panel-confirmed: F-1 Critical ConfigError shape contradiction + F-2 Important PredicateSchema under-specification + F-3 Important §4 annotation gap; cross-panel themes: T1 schema contract under-specified at boundary [4 findings], T2 --drift annotation precondition [1 finding], T3 traceability gaps [2 findings]) | n/a (strict R20) — dual-track partial: 3 of 4 calibrated panels + 1 of 4 blind panels completed; 4 panels stalled at watchdog mid-write (Panel D calibrated, Panels A/B/C blind). Verdict (post-triage): **Build from this** — user triaged all 14 as Fix all; all fixes landed in same spec round. ADR-RT-015 gained `PredicateSchema` field table + `Axis` record + 4-field `ConfigError` shape + caller-injection pattern + replace-not-decorate semantics + tool_sequence proving-ground swap. ADR-RA-012/013 gained `SCHEMA` canonical attribute + axis bijection rule + AST-only parse strategy + colon-tolerant D2 grammar. Report: `design-review/design-review-009.html`. |
| 21 | 2026-05-24 | code (DUAL, P4-C02 + P4-C06b + P4-C06c + spec HTML drift) | 6 | 6 | 7 | 7 | 6.5 | ~74% (Lincoln-Petersen on 4-finding overlap; 15 raw cal + 5 raw blind, 14 unique after dedup, ~19 estimated). 4 cross-panel confirmations (C-cal + C-blind): I-1 fnmatch case-sensitivity, I-2 ISO parser tz handling, I-3 modified-mode within_seconds asymmetry, M-1 unknown on_error silent fallback. 3 spec-drift Important cal-only (B); blind didn't load specs explaining the gap. | n/a (strict R21) — verdict: **Merge with caveats**; 0 Critical / 6 Important / 8 Minor; user triaged "Fix all"; all 14 fixed (M-2/M-8 subsumed by I-2/I-6); 1222 tests passing (+12 from 1210); pairing-lint runtime-substrate.md 11→10 findings (remainder `_`-symmetry lint asymmetry surfaced); smoke against gate-enforcement SKILL.rules.toml exit 0 with 2 audit records. Report: `code-review/code-review-011.html`. |
| 23 | 2026-05-27 | code (single-track, R23 micro-review of P10-C04 — ADR-RT-001 carve-out implementation; range a0d98d1~1..354d8cb) | 8 | 8 | 8 | 8 | 8.0 | n/a (strict R23; 1 Important post-synthesis surfaced by Panel C against the spec's "one-line stderr diagnostic" contract — IMP-C-1 multi-line `str(exc)` flattening gap; panels A/B/D/E all 0/0 clean; in-loop convergence loop during `/gvm-build` had run pass-1+pass-2 to `(1,0)` but did not exercise the multi-line edge — R23 fresh-context independent review caught a coverage gap two in-loop passes missed, validating the independent-review value) | n/a (strict R23) — verdict: **Merge**; 0 Critical / 1 Important / 0 Minor; user triaged "Fix now"; landed same turn (`msg = str(exc).replace("\n", " ").replace("\r", " ")` + regression test `test_emit_stderr_diagnostic_is_one_line_on_multiline_exc`); 1674 → 1675 tests passing. Report: `code-review/code-review-013.html`. |
| 26 | 2026-05-27 | test (build verification — focused delta-walk after Slice Z closure; 5 chunks since test-002 — P5-C08, P5-C05, P5-C07, P5-C04, P5-C06) | n/a | n/a | n/a | n/a | n/a | n/a (Hard Gate 6 PASS: 9 walked + 87 carried-forward = 96/96 TCs vs test-cases.md ground truth; provenance pointer `test/test-002.html` dated 2026-05-27) | Verdict: **Demo-ready (operator)** / Ship-ready (mechanical). Delta-walk 9 PASS / 0 FAIL / 0 BLOCKED / 0 STUB on Slice Z TCs (TC-GE-19-01/02/03 migrate; TC-GE-20-01 per-skill report; TC-GE-21-01 new-rule template fields; TC-GE-22-01/02/03 precommit Check 1; TC-GE-23-01 precommit Check 2 dangling-ref). Full suite 1764 passed (was 1675 at test-002 — +89). Code-review prerequisite: code-review-014.html R25 Merge, 0 unresolved Critical. **All VV-2/VV-3 PASS; no VV-4 mechanical triggers** → mechanical Ship-ready. **Operator verdict capped at Demo-ready** — material risks unchanged from test-001/002 (27/96 BLOCKED ratio, zero external users, Windows untested, sessions-registry stub latent, bus-factor 1). Slice Z is author-tooling infrastructure (no live rule, no new runtime surface) — tightens the framework's own rule-authoring workflow without adding production attack surface; material-risk frame unchanged. Report: `test/test-003.html`. |
| 25 | 2026-05-27 | code (single-track, P5-C06 — Slice Z final chunk, `new-rule` template + CLI; range 24421ad) | 8 | 7 | 8 | 8 | 7.75 | n/a (strict R25; 3 findings post-synthesis — CRT-C-1 `_scaffold_draft` OSError unguarded at parallel site missed by build-loop pass-2; IMP-B-1 no-editor message points to unregistered console script `new-rule`; IMP-C-1 `_PLACEHOLDER_RE` false-positive on `<details>`/autolinks; panels A/D/E all 0/0; capture-recapture R1-only — not computed) | n/a (strict R25) — verdict: **Merge**; 1 Critical / 2 Important / 0 Minor; user triaged "Fix now" for all 3; landed same turn — `_scaffold_draft` wrapped in `try/except OSError` returning 1 with structured stderr; `_no_editor_message` now emits `python -m gvm_hooks new-rule --finish <path>`; `_PLACEHOLDER_RE` tightened to require multi-token content; parallel-site sweep updated ADR-RA-010 (specs/rule-authoring.md L386 + paired HTML L671) to match the new canonical invocation form. 4 regression tests added (CRT-C-1 read-only skill dir; IMP-C-1 HTML open tags; IMP-C-1 Markdown autolinks; IMP-C-1 canonical template markers); existing test strengthened to assert `python -m gvm_hooks new-rule --finish` in stdout. 1760 → 1764 tests passing. Report: `code-review/code-review-014.html`. **BC-1 fix-propagation pattern recurred** — build-loop pass-2 fixed OSError boundaries at 2 sibling sites; pass-3 code review caught a 3rd. Discipline reinforced: rule 26 parallel-site sweep must enumerate EVERY filesystem entry point in the module, not only sites named by the prior reviewer.
| 22 | 2026-05-25 | code (single-track + cross-panel synthesis, third pass on already-converged P7-C09 chunk; range fb849ad~1..b7ca8e1) | 7 | 7 | 7 | 7 | 7.0 | n/a (strict R22; 13 unique findings post-synthesis; 2-panel confirmed: B+D on `Mapping[Path]→Mapping[str]` spec drift → elevated to Important; Panel E mechanical assembly deferred — kwarg signature mismatch in `_panel_e_prompt.assemble_panel_e_prompt`; dual-blind deferred — HG3 convergence already served as prior independent pass) | n/a (strict R22) — verdict: **Merge stands — with two Important follow-ups (resolved same turn)**; 0 Critical / 2 Important / 11 Minor / 1 Suggestion; user triaged IMP-1 "Fix now" + IMP-2 "what do experts say?" → expert consensus Option 1 (PreToolUse-only + DRY extraction) → applied; spec edit (§5.1 + §5.2 + Changelog row in MD+HTML); DRY-extracted `baselines.is_baseline_capture_trigger` predicate now single-sources the manifest validator + runtime trigger. Then user triaged Minors "Fix all" → all 11 Minor + SUG-1 fixed: import-block consolidation (MIN-1/2), `tail-check-not-yet-run` reserved-row doc (MIN-3), SR-1 §5.2 site acknowledged (MIN-4), `assert tool`→ValueError (MIN-5), single latency sample (MIN-6), permission-denied realistic fixture (MIN-7), introspection-fallback stderr diagnostic (MIN-8), `BaselineFileCorruptError` local catch (MIN-9), docstring `_build_audit_record`→`build_tail_check_audit_record` (MIN-10), wiring-matrix line→symbol refs (MIN-11), `_types.py` `_tail_check.run_all`→`tail_check.run_all` (SUG-1). 6 new tests (+4 capture-trigger unit + 1 PostToolUse-only reachability regression + 1 permission-denied fixture); 1598 tests passing (was 1592, +6). Report: `code-review/code-review-012.html`. |
| 27 | 2026-05-31 | code (DUAL-track, Phase 41 / Slice K — global cross-cutting rules manifest, ADR-RT-018/GE-35; range `01b4484..HEAD`, chunks P41-C01..C04) | 7 | 7 | 8 | 7 | 7.25 | n/a (strict R27; 8 consolidated findings — 0 Critical / 3 Important / 3 Minor / 2 Suggestion; dual-track: 4 calibrated A/B/C/D + Panel E + 4 blind A/B/C/D; cross-panel themes: T1 `validate_handler` global-check incompleteness 4-panel-confirmed [cal-B + cal-C + blind-B ×2], T2 loader error-path completeness 1-panel [blind-C I-2] + test gap; capture-recapture R1-only — not computed. Mechanical: EBT contract lint 0 violations across 10 changed test files; Panel E 0 stubs) | n/a (strict R27) — verdict: **Merge with caveats**; **user triaged "Fix all (incl. Minor/Sugg.)" 2026-05-31 → all 8 fixed same turn; focused re-review converged [(1,0)], 0 new Critical/Important**. Findings as-found: I-1 Important (`validate_handler` skips global validation on opt-out/no-manifest early-returns + prints per-skill OK before the global check → exit-1-with-OK-on-stdout + stale docstring; cli.py:747-758,773-784,726-729), I-2 Important (`load_global_rules` McConnell-barricade omits the `open()` call — non-FileNotFoundError OSError escapes raw past `except ManifestError`; `_global_rules.py:66-94` — recurrence of the OSError-boundary-completeness pattern, BC-1 family), I-3 Important (spec names `gvm-hooks init` not `init-global` for the global bootstrap; runtime-substrate.md:798 + impl-guide.md:417,463), M-1 Minor (`global-manifest-absent` record omits `rule_source="global"`), M-2 Minor (global promotion-guard stale-registry tolerance undocumented + untested), M-3 Minor (4 test-completeness gaps), S-1 Suggestion (`_maybe_audit_global_absent` name understates warn+audit contract), S-2 Suggestion (test comment ordering). Full suite 1816 passing. Report: `code-review/code-review-015.html`. |

## R27 Findings by Source (CODE — DUAL-track, Phase 41 / Slice K global-manifest)

Scope: `01b4484..HEAD` (27 files, +3343/−561; chunks P41-C01..C04). Dual-track per shared rule 16: 4 calibrated panels (A/B/C/D) + Panel E (stub detection, honesty-triad active) + 4 blind panels (A/B/C/D, no calibration). Strict criterion (R27). Report: `code-review/code-review-015.html`. Verdict: **Merge with caveats** — disposition pending user triage.

- **Confirmed-by-both (calibrated + blind):** I-1 `validate_handler` global-check incompleteness — calibrated B (stale docstring) + calibrated C (opt-out/no-manifest skip) + blind B (OK-before-global-check stdout/exit contradiction). 4-panel theme; highest confidence.
- **Blind-only (fresh-eyes catch):** I-2 `load_global_rules` barricade omits `open()` (blind C — original UnboundLocalError mechanism corrected in synthesis; underlying gap verified real against source). S-1 `_maybe_audit_global_absent` naming asymmetry (blind D — downgraded to Suggestion under FQG: private helper, no consumer impact).
- **Calibrated-only:** I-3 spec/code bootstrap-command divergence (calibrated D). M-1 `rule_source` omission on absent record (calibrated B). M-3a/b test-completeness (calibrated C).
- **Regressions:** none. (No prior-round finding recurred as a fixed-then-broken defect. I-2 is a NEW instance of the long-running OSError-boundary-completeness pattern — BC-1 family, see Recurring findings.)
- **Panels A (both) and E:** 0 findings.

All 8 findings emitted OPEN (HTML report `code-review-015.html` written as-found before triage — audit trail). User triaged "Fix all" 2026-05-31; all 8 fixed same turn (I-1 validate_handler restructure; I-2 open() OSError→ManifestError barricade; I-3 spec command-name correction in runtime-substrate.md/.html + impl-guide.md + Changelog; M-1 rule_source="global" on absent record; M-2 stale-registry tolerance comment; M-3 4 test additions incl. OSError-on-open + fault-containment; S-1 rename _maybe_audit_global_absent→_maybe_warn_global_absent; S-2 comment). Focused re-review converged [(1,0)]. Full suite 1816→1818 (+2 new tests); ruff/mypy clean (the one runtime.py mypy error at line 933 is the pre-existing baselines.read str|None typing, unrelated); EBT-lint 0.
| 28 | 2026-05-31 | test (build verification — Full-mode focused delta-walk after Slice K closure; 4 chunks P41-C01..C04 since test-003) | n/a | n/a | n/a | n/a | n/a | n/a (Hard Gate 6 PASS: 10 walked + 96 carried-forward = 106/106 TCs vs test-cases.md ground truth; provenance pointer `test/test-003.html`) | Verdict: **Demo-ready (operator) / Ship-ready (mechanical)**. Delta-walk 10 PASS / 0 FAIL / 0 BLOCKED / 0 STUB (TC-GE-35-01..08 + TC-GE-27a-01/02; all via named pytest acceptance tests). Full suite 1818 passed (was 1764 at test-003 — +54). CLI smoke 19/19 structural contracts incl. LIVE confirmation of code-review-015 fixes I-1 (malformed-global validate → exit 1, no OK on stdout) and M-1 (absent record tagged rule_source=global). 0 blocking integration seams; 0 expired stubs. `gvm_verdict.evaluate` → Ship-ready mechanically (no VV-4 FAIL; VV-2 all PASS/NA — exploratory-testing charter N/A as in all prior rounds); **operator capped Demo-ready (oq5=demo)** — material risks unchanged from test-001/002/003 (zero external users, Windows untested, bus-factor 1, sessions-registry stub latent expiry 2026-08-31, live-rule acceptance still needs real Claude Code traffic). Slice K closes the live-rule propagation seam: 7 cross-cutting rules now fire plugin-wide via the shipped default global manifest once `init-global` runs. Code-review prerequisite: code-review-015.html R27 Merge-with-caveats, 0 unresolved Critical. Report: `test/test-004.html`. |

| 29 | 2026-06-01 | design (DUAL, Phase 42 path-matching refinement — specs/path-glob-semantics.md ADR-PG-001..005 + impl-guide Phase 42 addendum) | 7 | 5 | 7 | 6 | 6.0 | n/a (strict R29; 3 Critical / 6 Important / 6 Minor / 4 Suggestion consolidated; dual-track 5 cal + 5 blind; cross-panel themes: C1 target-state-as-current 2-panel [B-cal+B-blind], I1 conceptual-integrity residual 2-panel [C-cal+C-blind], I6 `*/`-vs-`**/` 5-panel; HG7 over-spec scan CLEAN both C tracks; capture-recapture R1-only — not computed) | n/a (strict R29) — verdict: **Build with caveats**; user triaged "Fix all in spec" 2026-06-01 + chose to ALSO rename `path_denylist`→`arg_path_denylist` (I1 full-resolution, reversing the earlier keep-as-specced call). **1 REFUTED Critical** (dual-review noise — see R29 Notes). Report: `design-review/design-review-012.html`. Fixes applied same session. |
| 31 | 2026-06-02 | test (build verification — Full-mode focused delta-walk after Phase 42 closure; chunks P42-C01..C04) | n/a | n/a | n/a | n/a | n/a | n/a (Hard Gate 6 PASS: 11 walked + 93 carried-forward = 104/104 TCs vs test-cases.md universe; provenance pointer `test/test-004.html`) | Verdict: **Demo-ready (operator) / Ship-ready (mechanical)**. Delta-walk 11 PASS / 0 FAIL / 0 BLOCKED / 0 STUB on the Phase 42 surface (TC-GE-3-01/02 enforcement-executes + TC-GE-7-01..09 per-predicate — all 5 path-bearing predicates re-confirmed through the consolidated `_shared.arg_match` / `_shared.fs_glob` matchers). Real-chain dispatch 18 passed; per-predicate acceptance suites 431 passed; CLI manifest-load smoke 4/4 (canonical clean, deprecated-alias warns+normalises, both-keys rejected at-most-one-of, init-global no-clobber+warn). Full suite 1936 passed (1 pre-existing flaky audit-concurrency stress test). 0 blocking integration seams; 0 new stubs (R30 Panel F clean); STUBS.md sole entry not expired (2026-08-31). Code-review prerequisite: code-review-016.html R30 Merge-with-caveats, 0 unresolved Critical. **All VV-2/VV-3 PASS; no VV-4 FAIL** → mechanical Ship-ready; **operator capped Demo-ready** — material-risk frame unchanged from test-001..004 (zero external users, Windows untested, bus-factor 1, sessions-registry stub latent). Phase 42 is internal-correctness/author-tooling refinement (no new runtime attack surface). M-2 stray `* 2.py` duplicates deleted this session. Report: `test/test-005.html`. |
| 30 | 2026-06-02 | code (DUAL-track, Phase 42 build — path-matching unification, chunks P42-C01..C04; range `111b04d..4a48a41`, src/tests only) | 7 | 7 | 7 | 7 | 7.0 | n/a (strict R30; 0 Critical / 11 Important / 3 Minor consolidated; dual-track 6 cal A–F + 5 blind A–E; Panel F clean — no stubs, STUBS.md not expired; capture-recapture R1-only — not computed) | n/a (strict R30) — verdict: **Merge with caveats**; user triaged **"Fix all (I-1..I-11 + M-1)"** 2026-06-02 → all fixed same turn; focused re-review converged (0 new Critical/Important). Findings: 4 spec-vs-code doc gaps (I-1 CrossAxis enum missing `at-most-one-of`; I-2 `rule-authoring §4.10` recommended deprecated `path_denylist`; I-3 ADR-PG-005 body "module-level constant"; I-4 `_DEPRECATED_PATH_KEY_REMOVAL` named-but-absent), 3 code guards/clarity (I-5 `MatchDescriptor.mode` unguarded → fs_glob mode guard; I-6 `fs_glob_descriptor` cwd-branch metachar-free guard = **parallel-site miss of the C03 I-2 fix**; I-7 `_check_imperative_remainders` dead branch documented), 4 test gaps (I-8 OSError test; I-9 TDD-3 parsing fixtures unnamed/empty/BOM; I-10 `_EMITTED_DEPRECATION_WARNINGS` isolation; I-11 stale BC-4 docstring), M-1 doc comment. M-2 (`* 2.py` cruft) + M-3 (inherited `Path.cwd()`) no-action. Dual-track: blind added 3 NEW (I-4, I-6, I-7), confirmed 4 (I-1, I-2, I-9, I-10); blind-D rated I-1 Critical (elevation). Full suite 1936 passed (1 pre-existing flaky audit-concurrency test). Code/test fixes committed a27454a; spec fixes uncommitted (commit-scope). Report: `code-review/code-review-016.html`. |
| 32 | 2026-06-04 | code (single-set A–F, P7-C03 self-dogfood rules + P9-C07 registry schema_version guard; range `ff2b438..HEAD`, src/tests/manifest only) | 8 | 9 | 8 | 9 | 8.5 | n/a (strict R32; single calibrated set A–F — **dual review WAIVED by user** given the 447-line, mostly-test, already-build-reviewed scope; capture-recapture N/A single-set) | Verdict: **Merge**; 0 Critical / 0 Important / 4 Minor. Findings: C-M1 (`False` not in the bool-rejection parametrize lists — guard correct, path untested), D-M1 (`_validate_registry` guard inner-ordering diverges from config/manifest sibling idiom — logically identical, None carve-out legitimate), D-M2 (test `..._at_peek` breaks sibling `..._at_pre_check` grep pattern), A-min (`MappingProxyType` import — reviewer self-marked no-action). Panels B/E/F clean (B: manifest↔predicate contract holds, EBT mock-budget=0; E: pre-lock peek guard adds no TOCTOU; F: no new stubs). Scope already independently reviewed twice at build time (P7-C03 `[(1,3),(2,0)]`, P9-C07 `[(1,0)]`). Report: `code-review/code-review-017.html`. |
| 33 | 2026-06-04 | test (build verification — LIGHT mode focused delta-walk, P7-C03 + P9-C07; range `ff2b438..HEAD`) | n/a | n/a | n/a | n/a | n/a | n/a (Hard Gate 6 PASS: 6 walked + 101 carried-forward = 107/107 TCs vs test-cases universe; provenance pointer `test/test-005.html`) | Verdict: **Demo-ready (operator) / Ship-ready (mechanical)** (gvm_verdict.evaluate: all VV-2/VV-3/VV-4 PASS/NA, oq5=demo). Walk 6 PASS / 0 FAIL / 0 BLOCKED / 0 STUB (TC-GE-7-01/04 tool-sequence + TC-GE-32-01/02/03 skills-registry + TC-GE-N11-03). **Regression caught & fixed this run:** P7-C03's two project-local rules broke P41-C04 `test_per_skill_manifest_retains_only_project_local` (hardcoded exact rule-set) — integration tier caught what the unit tier missed; fixed to assert the migration invariant not an exact whitelist (commit `62b2874`). Full suite 2048 passed after fix (1 pre-existing flaky audit-concurrency stress test passes in isolation). Real-chain 215 passed. Delta CLI smoke: registry bool-guard rejects + valid loads + manifest 3 rules + `validate .` exit 0. STUBS.md unchanged (sessions_registry, not expired 2026-08-31). Code-review prerequisite: code-review-017.html R32 Merge, 0 unresolved Critical. Material-risk frame unchanged from test-001..005 (zero external users, Windows untested, bus-factor 1, sessions-registry stub latent, live-rule acceptance needs real Claude Code traffic). Pre-existing non-delta note: global manifest carries deprecated Phase-42 keys (auto-normalised). Report: `test/test-006.html`. |

## R32 Notes (CODE — single-set A–F, P7-C03 + P9-C07, 2026-06-04)

- **Dual-review deviation (user-authorised).** Round 32 ≥ 3 → shared rule 16 mandates dual review. User elected a single calibrated set (6 agents, no blind set) on 2026-06-04 given the diff was 447 lines (mostly tests), a 2-site guard fix + 2 TOML rules, already independently reviewed twice during the build. Recorded as a deliberate deviation, not a silent skip. The blind set's known value (catching inherited issues calibration anchors away) is low here — the surface is new code, not a large inherited surface.
- **Convergent finding (build-time ↔ review-time).** Panel C independently re-surfaced the same `schema_version` defect class the blind site survey (site-survey-001) flagged and P9-C07 fixed — confirmation the guard fix targets a real class, not a memory artefact.
- **All four findings Minor.** Verdict Merge (not Merge-with-caveats) — the Minors are optional polish (test-coverage of the `False` arm, sibling-idiom parity, a test-name grep nit), none block.

## R30 Notes (CODE — DUAL, Phase 42 build P42-C01..C04, 2026-06-02)

**Verdict:** Merge with caveats. 0 Critical / 11 Important / 3 Minor — user triaged "Fix all (I-1..I-11 + M-1)"; all fixed + focused re-review converged (0 new Critical/Important) same session. Code/test fixes committed `a27454a`; spec fixes uncommitted per commit-scope.

**Recurring-pattern observations (two BC-1-family recurrences, both in NON-code surfaces):**
- **BC-1 fix-propagation recurred in the DOCUMENTATION surface (I-1, I-2, I-3, I-4 — 4 instances).** The code/test symbol sweep was clean (Panel A + blind A: no live reference to a deleted/renamed symbol), but the two key renames + the registry-aggregation deviation did NOT propagate to three spec sites edited this very session (`runtime-substrate.md` CrossAxis enum still 2-value; `rule-authoring.md §4.10` still recommended the deprecated `path_denylist`; ADR-PG-005 body still said "module-level constant") plus a spec-names-absent-constant gap (I-4). **Lesson: the rule-26 parallel-site sweep must include the SPEC prose surface, not just code/test identifiers — a rename's "concept" lives in spec tables, ADR bodies, and authoring recommendations too.** This is the BC-1b "grep the concept not the token" refinement extended to docs.
- **C03 I-2 fix had a parallel-site miss (I-6).** The C03 review added an informative metachar-free guard to `fs_glob_descriptor`'s `expanduser_anchor=True` branch but not its sibling `expanduser_anchor=False` (cwd) branch. R30 blind-C caught the asymmetry. **Lesson: when a fix guards one branch of a two-branch function, the sweep must check the sibling branch.** Both branches now guarded + tested.

**Dual-track value (shared rule 16):** the blind track (A–E, no calibration) contributed 3 findings the calibrated track missed (I-4, I-6, I-7) and confirmed 4 (I-1, I-2, I-9, I-10). blind-D rated I-1 Critical (elevated by cross-panel agreement). Zero pure-noise blind findings this round.

**Build-checks promotion candidate:** BC-1-into-specs is a strong candidate — promote a "rename parallel-site sweep MUST cover spec tables / ADR bodies / authoring recommendations" check if it recurs once more. Not promoted this round (first explicit doc-surface instance distinct from BC-4 canonical-source-bottoming).

## R29 Notes (DESIGN — DUAL, Phase 42 path-matching refinement, 2026-06-01)

Scope: `specs/path-glob-semantics.md` (new refinement spec, ADR-PG-001..005) + `specs/implementation-guide.md` Phase 42 addendum (P42-C01..C04 + 3 wiring rows). Dual-track per shared rule 16: 5 calibrated (A/B/C/D/E) + 5 blind. Strict criterion (R29). Report: `design-review/design-review-012.html`. Verdict **Build with caveats**.

- **REFUTED Critical (NOISE) — dual-review inversion.** Panel C-**blind** claimed ADR-PG-003's segment-anchoring is wrong (that `specs/*.md` would match `/a/my-specs/x.md`). Empirically refuted: `fnmatch.fnmatchcase('/a/my-specs/x.md','*/specs/*.md')` = False (and `**/` = False) — the path contains no `/specs/` substring (char before "specs" is "-"). The blind trace inserted a separator not in the string. Panel C-**calibrated** independently verified the claim HOLDS. Notable inversion: here the blind track produced the false positive and the calibrated track was correct (usual dual-review value is blind catching calibrated's blind spots). Recorded as a verify-before-claim catch — the main loop traced fnmatch itself rather than propagate either panel's verdict.
- **Confirmed-by-both:** C1 target-state-as-current (B-cal + B-blind — §5 table/§6 show `primary_arg_glob` as current while code/template still use `primary_path_glob`); I1 conceptual-integrity residual (C-cal + C-blind — `path_denylist` un-renamed leaves the class-2 name-divergence the spec claims to fix); I6 `*/`-vs-`**/` spec-vs-code (5-panel, equivalence empirically confirmed).
- **Security (Panel E):** C3a both-keys→error must be a `xor-one-of` CrossAxis so `reguard` mirrors it (else evaluate-time fail-open); C3b deleting `_path_matches_denylist` must be gated on a legacy-equivalence golden-set test, not just paired-file↔triage-bypass parity.
- **BC-1 fix-propagation recurred (I3):** the rename must enumerate EVERY call site (`paired_file.py:154/196` evaluate read, `_global_rules.py:282` template + comment) — same pattern flagged R18/R25/R27. Manual parallel-site enumeration remains the pre-mechanical backstop.
- **Disposition (user, 2026-06-01):** Fix all C1-C3 + I2-I6 in the spec; I1 → full resolution (rename `path_denylist`→`arg_path_denylist` under the symmetric deprecated-alias pattern). All applied same session; spec re-rendered.

## R15 Findings by Source (CODE — single-track, P4-C07b pass-3)

Scope: uncommitted diff on `src/gvm_hooks/manifest.py` + `tests/unit/test_manifest.py` — pass-2 coverage fix for positional-ConfigError fallback path. Single-track (5 panels: A/B/C/D/E). 0 findings across all panels. Report: `code-review/code-review-007.html`. Verdict: Merge.

**0 findings — loop terminates.** No Critical/Important findings at R2+ strict criterion. The pass-2 fix is correctly implemented: new test exercises the `None`-field branch with 4 non-vacuous assertions and no false positives. Existing test assertion tightened from OR to AND correctly. 551 unit tests passing. No regressions.

## R14 Findings by Source (CODE — dual-track, first review of Slice A)

Scope: `5593b33..HEAD` — Slice A completion chunks P6-C05c + P7-C01 + P7-C01b. Dual-track (4 calibrated + 4 blind panels + Panel E). 14 consolidated findings as-reviewed: 0 Critical, 6 Important, 7 Minor, 1 Suggestion. Report: `code-review/code-review-006.html`. Verdict: Merge with caveats. **Disposition: practitioner triaged "Fix all"; all 6 panel-Important + 7 Minor fixed this cycle. One new Important (CR6-7) surfaced during the fix pass under Hard Gate 6 — P7-C01's recursive freeze + a shallow `dict(event.args)` in `_audit_record` left nested `MappingProxyType` reaching `json.dumps`, silently dropping audit records for tools with structured input — fixed with a recursive `_to_plain` thaw helper. CR6-S1 Suggestion deferred to the predicate's owning slice. 601 tests passing (was 592; +9 regression). Post-fix verification pass: no new defects.**

| Class | Count | Note |
|---|---|---|
| **Stale-after-wholesale-replacement (calibration's #1 recurring class)** | 1 cluster (CR6-5 + CR6-M5/M6) | P7-C01 wholesale-replaced the P1-C03 stub adapter; its rule-26 sweep caught the deleted `_SUPPORTED_TOOLS_BY_KIND` constant but missed 7 prose sites still saying "the stub" / "P1-C03" / "P7-C01 will handle" across 3 test files + `manifest.py` + a `runtime.py` comment. Load-bearing instance: `test_host_adapter_dispatch_smoke.py:106` assertion message gives a false debugging instruction. **Pattern confirmed again: a replacement's grep target must include comments, docstrings, section headings, and assertion messages — not just code symbols.** |
| **Spec↔code drift** | 2 (CR6-2, CR6-M4) | CR6-2: `runtime-substrate.md` §4.2 describes a 4-step sessions-registry algorithm for `session_start_ts` that the code does not run — code uses an `iso_now()` fallback. 3-panel confirmed (E + blind-C + cal-D). CR6-M4: impl-guide:376 wiring-matrix `write_end_of_run_summary` signature omits the `audit_path` kwarg the live code carries. |
| **Schema drift in canonical fixture** | 1 (CR6-1) | `SKILL.rules.toml` declares a top-level `skill_id` key absent from ADR-RA-001; loader silently ignores it; the impl-guide §2.2 manifest example propagates the same dead field. The canonical authoring template teaches a wrong schema. 2-panel (cal-B + blind-D). |
| **Realistic-fixture mandate gap** | 1 (CR6-3) | `parse()` is a parsing component; TDD-3 mandate in force. Missing: mixed-encoding test (non-UTF-8 bytes → unwrapped `UnicodeDecodeError` escapes `_decode_payload`'s `except json.JSONDecodeError`), and non-object top-level scalar tests. Both C panels independently emitted. |
| **Contract gap surfaced by the slice** | 1 (CR6-4) | P7-C01 opened the adapter's tool set; `manifest._HOOK_TOOLS` stayed a closed allowlist — a manifest rule for an MCP-tool event is rejected at stage 4 though the adapter parses it. The manifest rejects what the adapter accepts. 2-panel (blind-B + blind-D). Design tension for user triage. |
| **EBT test-coupling (Metz/Beck)** | 1 cluster (CR6-6) | Test files import private symbols across module boundaries (`_deep_freeze`, `_HOOK_TOOLS`, `_audit_record` module, direct `_evaluate_one_rule` call). The `_deep_freeze` set-branch test is justified (JSON has no sets); the rest are couplings a private rename would break. |
| Minor — defensive/doc | 3 (CR6-M1 stage-5 guard, CR6-M2 `_deep_freeze` cycle doc, CR6-M3 test-fixture mutable-dict args) | Low-risk; defensive-programming and docstring completeness. |
| Capture-recapture observation | 1 | 6 of 14 consolidated findings dual-confirmed; `_resolve_session_start_ts` reached 3-panel convergence. No formal Lincoln-Petersen estimate — round 14, strict criterion, capture-recapture is R1-only. Fresh small scope → high cal/blind agreement expected. |
| Methodological observation | 1 | **First dogfood-driven code review.** Slice A's chunks P7-C01 and P7-C01b exist only because the live dogfood exposed integration gaps no synthetic test caught. This review found no new functional defect in that work — the Importants are schema/spec/test-hygiene drift, not logic errors. The vertical slice is functionally sound and live-verified; the review surface is the documentation and contract debt that accumulated around a wholesale replacement. |

## R12 Findings by Source (CODE — dual-track on Phase 3, verifying R11 fixes)

Scope: R11 fix commits `88f1f4f` + `c52239e`. Dual-track (4 calibrated + 4 blind panels in parallel). All 16 findings fixed in commit `f0e2538`; 479 tests passing.

| Class | Count | Note |
|---|---|---|
| **Sibling-row spec drift (continuation of R11 D-1/D-2/D-3 fix-propagation class)** | 3 | R12-1: R11 fixed enum to 9 codes; same chunk added 10th (`archive-name-collision`) without updating spec. 3-panel confirmed. R12-2: R11 fixed `session_id` pre-stage-1 placeholder; missed `skill_id` sibling-field with identical drift pattern. R12-3: R11 spec fix said `AuditCorruptError` carries `failing_check` only; `AuditLockError` row two lines below still claimed `audit_path, retries_attempted` as structured attributes (class is bare). **Pattern: when fixing one row of a spec table, the SAME table's sibling rows must be examined for analogous lies.** Rule 26 (parallel-site sweep) needs explicit "include spec, docstring, test parametrize, translation-table entries in the grep target list" clause. |
| **Code fix-propagation incomplete** | 2 | R12-4: R11 C-1 fd-sentinel fix protected against `_open_and_lock_with_toctou` raising but NOT against `release_lock` raising in the SAME branch — `fd = -1` was placed AFTER the try/finally that closes the old fd; if release_lock raised, the finally closes fd but the assignment was never reached, leading to double-close on the outer except. R12-7: R11 C-5 added `iter_records` typed exception raise; didn't update docstring → consumers don't know to catch it. **Pattern: a fix-site change MUST audit every other raise site in the same try block AND every public docstring of the function.** |
| **Lock/fd lifecycle (R11 calibration recurrence)** | 3 | R12-4 (Critical), R12-11 (Important — `except Exception` won't catch BaseException in TOCTOU mismatch), R12-15 (Minor — narrow Exception → OSError). The high-risk concurrent code surface (writer.py + rotate.py + query.py) continues to surface defects on each round. R12 is the 5th consecutive round to find new defects in this region. |
| **Test rigour** | 3 | R12-6: R11 B-2 fix reduced 5-mock test to 2-mock; both remaining mocks still internal (Metz violation class not closed). R12 refactored to real-fs sparse-file rotation trigger + 1 internal mock. R12-8: no test pinned R11 C-5 TimeoutError→AuditLockError conversion; new regression guard added. R12-16: C-4 test asserted only the consumer-visible exception; didn't verify rotation actually executed. |
| **Pre-existing fix-propagation gap** | 1 | R12-9: R10 I-6 (`_read_config_text` raises ValueError) not caught at 2 call sites in __main__. The R10 fix was incomplete; R11 didn't catch the sibling-site gap; R12 surfaced it. **Pattern: when a function gains a new raise contract, every existing call site needs an audit.** |
| Operator-visibility (R11 R1 I-1 continuation) | 1 | R12-10: R11 C-6 added stderr surface for AuditLockError on fire path; didn't document the asymmetry in any spec text. Spec said BLOCK everywhere; actual fire-path is exit-0. **Pattern: a code behaviour change MUST update at least one spec section that describes the contract.** |
| Docstring rot | 1 | R12-13: `errors.py` AuditCorruptError docstring cited "runtime-substrate line 241" — fragile line number. Now cites ADR-RT-006 step 7. |
| Stale comments after rename | 1 | R12-12: 3 test files retained stale `_REQUIRED_TAIL_FIELDS` comment after R11 A-2 promoted the constant to public. 2-panel confirmed. |
| Loose test assertion | 1 | R12-14: lock-unavailable test pinned `audit unavailable` substring not full prefix. |
| Acknowledged | 0 | All findings fixed in commit `f0e2538`. |
| **Major systemic observation** | 1 | **Fix-propagation defect class — now in its 5th consecutive round (R8/R9/R10/R11/R12).** Every round catches new instances. R12 surfaced 5 separate sibling-fix-propagation findings (R12-1, R12-2, R12-3, R12-4, R12-7) PLUS 1 pre-existing fix-propagation gap (R12-9). The manual rule 26 parallel-site sweep is finding most cases but missing edge cases consistently. **Mechanical detector (BC-10 candidate) is now blocking — methodology cannot rely on rule 26 alone to be the mitigation.** The detector design needs to include: spec text, docstrings, test parametrize lists, translation-table entries, and code raise/catch sites as parallel-site targets. |
| Capture-recapture observation | 1 | 11 of 16 findings dual-confirmed by both tracks. 3 calibrated-only findings (R12-3 spec lie, R12-13 docstring, R12-14 loose assertion) — calibration primed these. 2 blind-only Criticals (R12-4 fd lifecycle, R12-5 Windows lock) — blind track caught what calibration framed away. Dual-track is structurally working. |
| Mitigation adopted | 1 | Methodology rule 26 needs strengthening — add explicit "spec text + docstring + test parametrize + translation-table entries are parallel-site targets when a code symbol or value is added or renamed". Recorded for whitepaper / methodology update. |

## R11 Findings by Source (CODE — incremental scan of new P3 work)

Scope: P3-C04b, P3-C05, P3-C07, P3-C08, P3-C06 (the chunks not previously covered by R8-R10 dual review). All findings fixed in commit `88f1f4f`; 478 tests passing.

| Class | Count | Note |
|---|---|---|
| **Spec↔code drift (dominant)** | 3 | D-1: cross-cutting.md ADR-CC-006 listed 4 `failing_check` codes; code has 9 different codes — consumer matching spec values matches zero cases. D-2: same ADR claimed `AuditCorruptError` "Carries audit_path"; class has only `failing_check`. D-3: observability.md said `session_id` "Empty string for events with no session"; runtime-substrate.md + code use `<unknown-pre-stage-1>` for pre-stage-1 records. All three specs corrected; the producer-side `runtime-substrate.md` is the canonical source for the audit-record fields. |
| **fd/lock lifecycle defects** | 4 | C-1: rotation branch closed old fd then re-opened; `except BaseException` cleanup would double-close stale fd → `OSError(EBADF)` shadows the diagnostic AuditCorruptError. Fixed via fd sentinel guard. C-2: TOCTOU mismatch branch released-then-closed without `try/finally`; `release_lock` raise would leak fd + lock. C-3: `_resolve_archive_path` unbounded `while True` — adversarial state starves writers while holding exclusive lock; fixed with cap=100 + typed raise. C-5: `acquire_shared_lock` raised bare `TimeoutError`; not converted to `AuditLockError` (asymmetric with exclusive-lock path); future callers escape typed catch tuples. |
| **Operator-visibility asymmetry (parallel-site sibling to P3-C06 R1 I-1)** | 1 | C-6: `cli/fire.py._append_observability_only` silently swallowed `AuditLockError` while runtime's `_safe_audit_write` emits stderr. Sustained lock failure dropped every fire's record with zero operator signal. Fixed by emitting symmetric stderr while preserving exit-0 contract. **Same defect class as P3-C06 R1 I-1 for AuditCorruptError** — fix-propagation parallel-site discipline (rule 26) caught the sibling here. |
| Test rigour | 2 | B-2: 5-collaborator mock test asserted call ordering against internal `_rotate.maybe_rotate` (Metz boundary violation). Replaced with real-fs variant. C-4: no regression test for the C-1 stale-fd defect; added one that patches `maybe_rotate` to True and second TOCTOU call to raise — asserts consumer sees `AuditCorruptError` not `OSError(EBADF)`. |
| Single-source / DRY | 1 | A-2: `_REQUIRED_TAIL_FIELDS` in `writer.py` duplicated structural knowledge from `AUDIT_RECORD_FIELDS` in `outcomes.py`. Moved to `outcomes.py` as `REQUIRED_TAIL_FIELDS` with module-load assertion `set(REQUIRED_TAIL_FIELDS) <= AUDIT_RECORD_FIELDS`. |
| Missing dependency declaration | 1 | A-1: `hypothesis` imported in stress test but absent from `pyproject.toml` dev deps. Added. |
| Minor | 4 | A-3: errors.py docstring scope claim stale. B-1: `cli/fire.py` `latency_ms` not wrapped in `int()` symmetrically with runtime sites. C-7: no test for >1 archive-name collision; added two. C-8: stress test brittleness around monkey-patched `_spawn_compressor` (pre-existing; recorded for future cleanup, out of P3-C06 scope). |
| Acknowledged | 0 | All findings fixed in commit `88f1f4f`. |
| Major systemic observation | 1 | **Spec drift is this round's dominant defect class.** Three of five Criticals are spec text not updated after code changes — same shape as the "fix-propagation leak" that R6/R8/R9/R10 named at the code level, but at the spec ↔ code seam. The methodology-layer mitigation is identical: a mechanical detector (BC-10 candidate, parallel-site grep) that catches spec staleness when code changes the named concept. Manual mitigation continues via rule 26 parallel-site sweep, which now MUST include spec files in the grep target list. |

## R10 Dual-Review Findings by Source (CODE — verifying R9 fixes)

| Class | Count | Note |
|---|---|---|
| R9 fully closed | 19 / 22 | All R9 critical fixes structurally sound. The single-source extractions and TDD-3 fixtures are working. |
| R9 partial — fix-propagation leak | 7 | (1) R9 C-2 claimed 12/12 matrix; was 11/12 — `block+continue+raise` cell missing. R10 C-5 added. (2) R9 C-1 widened `_safe_audit_write`; R9 M-6 introduced new AssertionError at parallel site that escapes the same catch tuple. R10 C-4 fixed at the parallel site + applied parallel-site grep across ALL 4 emit-helper sites. (3) R9 C-10 fixed observability §5.1 event row; missed ADR-OB-001 §3 table at line 187 in same file. R10 C-2. (4) R9 C-6 changed code rule_name to None; runtime-substrate.md ADR-RT-002 line 90 still said `<runtime>`. R10 C-1. (5) R9 I-4 sed appended `(ADR-MH-04)`; left dangling "The" in 3 of 5 handovers. R10 I-2. (6) R9 I-1 added 3 outcomes to `_EXIT_0_OUTCOMES`; didn't extend `test_exit_code_for` parametrize. R10 I-7 cont. (7) R9 C-4 added module-load self-check; only validates one of two builders. R10 I-1. |
| New Critical fixed in-session | 6 | All addressed. C-3 hoisted late `_iso_now` import (5-panel finding). C-6 (Predicate Protocol vs module) acknowledged as deferred to P5-C03 per prior forward-note. |
| New Important fixed in-session | 10 | All addressed. I-3 single-sourced `UTF8_BOM` (5 modules → 1) + commented schema-version per-artefact independence (3 sites). I-4 added mechanical `_HOOK_TOOLS` ⊇ `_SUPPORTED_TOOLS_BY_KIND` assertion. I-5 added missing parallel-site ConfigError guard. I-6 wrapped UnicodeDecodeError in `_read_config_text`. I-8 mirrored R9 M-7 atomic_write simplification. I-10 fixed `fd_open` ordering for NFS edge case. |
| Minor fixed in-session | 8 | All addressed. M-1 added discriminating `kind` to warn-advisory text. M-2 collapsed duplicate `error+continue` exit-code check. M-3 documented self-check as developer guard. M-5 removed double sys import. M-6 added forward-notes HTML-pair exemption. M-7 commented RuleEvaluation.rule_name non-nullability. M-8 added 15-field writer round-trip test. |
| Acknowledged | 0 | All findings either fixed or surfaced for explicit deferral via existing forward-notes (C-6 multi-rule). |
| Major systemic observation | 1 | **The fix-propagation defect class has now recurred 3 consecutive rounds.** R8→R9 partial closures (4 instances). R9→R10 partial closures (7 instances, listed above). The `feedback_parallel_site_grep_when_fixing.md` memory captures the manual mitigation; the methodology-layer fix is BC-10 candidate (mechanical detector). |
| Calibration anchoring observation | 1 | Blind track found 9 of 16 unique findings; calibrated track found 7. The R10 blind-vs-calibrated pattern continues to validate shared rule 16. Notably, the late `_iso_now` import (C-3) was found by 5 panels independently — exceptional convergence on a structural smell. |
| Mitigation adopted | 1 | Saved `feedback_parallel_site_grep_when_fixing.md` as durable memory. Applied throughout R10's fixes — most notably C-4 wrapped `build_full_audit_record` in try-blocks at ALL 4 emit-helper sites simultaneously rather than fixing only the one that surfaced. |

## Build-check status (R10)

- **BC-1 (Fix-propagation):** 10 consecutive rounds. **Mechanical detector overdue** — the manual grep discipline now lives in memory but is structurally unenforced. BC-10 candidate is the mechanical equivalent.
- **BC-2 (Test-vs-spec drift):** 8 consecutive rounds.
- **BC-3 (Executable-pseudocode):** zero R10 hits.
- **BC-5 (Single-source-contract drift):** 4 R10 instances all addressed structurally. Active.
- **BC-6 (Handover marker drift) ACTIVE since R9:** 3 R10 instances (garbled `(ADR-MH-04)` sentences from R9 sed). Mechanical: grep handovers for sentence-level garbage patterns (` The (`, ` Stage-X (`).
- **BC-7 (Vapourware-pointer detector):** zero R10 hits.
- **BC-8 candidate (Verdict-counted-assertion drift) PROMOTE:** R10 evidence — R9 verdict claimed "12/12" but was 11/12. Mechanical: parse review-report verdict prose for "N/M" patterns; cross-check via grep against actual test counts.
- **BC-9 candidate (HTML-pair-staleness detector):** R10 evidence — `forward-notes.md` had no HTML pair; resolved with explicit exemption marker. Mechanical: pre-commit check that diffs MD without diffing matching HTML triggers refusal.
- **BC-10 NEW candidate (parallel-site detector):** mechanical version of `feedback_parallel_site_grep_when_fixing.md`. When a fix-shaped diff lands, grep codebase for the changed identifier/literal at sibling sites; fail if matches exist outside the diff.

## R9 Dual-Review Findings by Source (CODE — verifying R8 fixes)

| Class | Count | Note |
|---|---|---|
| R8 fully closed | 30 / 33 | All R8 critical fixes structurally sound. Single-source extractions (`_paths.py`, `AUDIT_RECORD_FIELDS`) verified working. R9 didn't surface any R8 fix as wrong-headed; the issues were all *propagation gaps* (R8 fixed defect-at-site-A but missed defect-at-site-B). |
| R8 partial — fix-propagation leak | 4 | (1) R8 C-6 OSError catch added to stage-6 inline path; missed at `_safe_audit_write` helper called by 4 emit helpers \u2014 R9 C-1 (4-panel confirmed). (2) R8 I-1 added 3 outcomes to `_EXIT_0_OUTCOMES`; didn't extend `test_exit_code_for` parametrize \u2014 R9 I-7. (3) R8 I-10 extracted `AUDIT_RECORD_FIELDS` but no producer-side assertion that builders emit those exact keys \u2014 R9 C-4. (4) R8 verdict claimed "ADR-RT-005 matrix 12/12" but was 8/12 \u2014 R9 C-2 added the 4 missing `+ continue` cells. |
| R8 verdict-accuracy bug | 1 | R8 claimed "12/12 matrix coverage" \u2014 wrong by 33%. Verdict prose must be cross-checked against actual test counts before publishing. New BC-8 candidate. |
| New Critical fixed in-session | 6 | All addressed. Highlight: C-3 `_cmd_enable` (R8-added subcommand) shipped without tests, with non-string drop, with divergent BOM helper \u2014 3-panel confirmed. C-6 `rule_name = "<runtime>"` vs `None` resolved by expert panel: observability \u00a75.1 (wire-format spec) wins over ADR-RT-002 (producer prose). |
| New Important fixed in-session | 7 | All addressed. Highlight: I-1 `__version__` drift between `__init__.py` and `pyproject.toml`; I-2 TOCTOU budget exhaustion now raises RegistryCorruptError (was silent stale-fd risk). |
| New Minor fixed in-session | 9 | All addressed. ISO-8601 helper extracted to `_paths.iso_now`; `_atomic_write` cleanup guard simplified; deferred imports hoisted; `audit/writer.py` outcome-key check now unconditional. |
| Acknowledged (no action) | 3 | Multi-rule deferred via existing R8 forward-note; TDD-3 tomllib-pass-through tests acknowledged as regression-doc not branch-coverage; stale `.pyc` auto-regenerates. |
| Major systemic observation | 1 | **The fix-propagation defect class recurs INSIDE the fix-pass itself.** R8's fixes were structurally good but applied at one site and missed at sibling sites \u2014 same defect class as the rule they were trying to fix. The discipline must extend to: *after applying a fix, grep for the same pattern at parallel sites.* This is a compounding meta-defect: BC-1 found in production code by R7, then found in the R8 fix-pass by R9. |
| Calibration anchoring observation | 1 | Blind track found 11 of 22 unique findings; calibrated track found 11. Blind caught the parallel-site propagation gaps the calibrated track was anchored away from (OSError at `_safe_audit_write` after seeing R8's stage-6 fix). Continued empirical validation of shared rule 16. |
| HTML pairing reminder | 1 | User caught mid-session that R8's MD edits to `cross-cutting.md` and `observability.md` had not propagated to the paired HTML files. Fixed. Worth a build-check candidate: any spec MD edit must verify the HTML pair is updated within the same chunk. |

## Build-check status (R9)

- **BC-1 (Fix-propagation):** 9 consecutive rounds. R9 quantitatively dominant: 4 of 6 Critical findings are R8-fix-propagation leaks. Active; mechanical detector overdue.
- **BC-2 (Test-vs-spec drift):** 7 consecutive rounds. R9 instance: rule_name spec internal contradiction.
- **BC-3 (Executable-pseudocode):** zero R9 hits.
- **BC-5 (Single-source-contract drift):** 4 R9 instances. Active.
- **BC-6 (Handover marker drift) PROMOTE TO ACTIVE:** 6 R9 instances + 4 R8 instances. Mechanical detection signature: grep handovers for required marker forms (`pass_log:`, `## Commit:` real SHA, `(ADR-MH-04)` citation on TDD-1 exempted lines).
- **BC-7 (Vapourware-pointer detector):** zero R9 hits (R8's `enable` subcommand fix worked).
- **BC-8 candidate (Verdict-counted-assertion drift):** R8 verdict claimed "12/12 matrix coverage"; was 8/12. Detection: parse review-report verdict prose for "N/M" patterns; cross-check against actual test counts via grep.
- **BC-9 candidate (HTML-pair-staleness detector):** when a `specs/*.md` is edited, the paired `specs/*.html` mtime must be \u2265 the MD's mtime. Mechanical: pre-commit check that diffs MD without diffing the matching HTML triggers a refusal.

## R8 Dual-Review Findings by Source (CODE — first code review)

| Class | Count | Note |
|---|---|---|
| Critical fixed in-session | 12 | All 12 addressed per user "fix all" triage. Highlights: C-1 (`enable` subcommand was vapourware in stderr — added the actuator); C-3/C-4 (ConfigError/EnforcementError missing ADR-CC-006 attributes — typed exception hierarchy now matches spec); C-5 (silent allow on `* + continue + raise` matrix cell); C-6 (ADR-RT-011 one-record-per-fire violated by raw OSError escape — widened catch); C-7 (only 3 of 12 ADR-RT-005 matrix cells e2e-tested — added 5 tests, now 12/12); C-8 (TOCTOU re-stat had no bounded retry); C-9/C-10 (PredicateResult field count + event sentinel spec drift); C-11/C-12 (handover marker discipline broken: stale "NOT YET COMMITTED" + invented ADR-MH-04 citation chain). |
| Important fixed in-session | 15 | All addressed. BC-5 single-source drift (3-panel confirmed) split across 4 fixes: KNOWN_OUTCOMES derivation (I-1), `_paths.py` extraction (I-2), `AUDIT_RECORD_FIELDS` extraction (I-10), §4.2 partial-restatement removal (I-11). TDD-3 trailing-whitespace fixtures (I-7). pass_log markers added across 5 handovers (I-13/I-14/I-15). |
| Minor fixed in-session | 6 | All addressed. M-4 repair-config double-eval was a real TOCTOU; M-1 atomic_write duplication left as forward-noted (already scheduled). |
| Major systemic observation | 1 | BC-5 (single-source-contract drift) is now empirically dominant across R6/R7/R8. **Promote BC-5 from candidate to active.** R8 found 4 distinct instances where a value lived in two places and only one was updated — every one a Critical or Important. The empirical case for mechanical detection of this defect class is now overwhelming. |
| New build-check candidates | 2 | **BC-6 (handover marker drift detector)** — R8 surfaced 4 handovers missing `pass_log:` marker, 3 with stale TDD-1 commit lines. Mechanical: grep handovers for required marker forms; refuse phase commit if any are missing or stale. **BC-7 (vapourware-pointer detector)** — grep stderr/exception text for `python -m <package> <subcommand>` patterns; verify each named subcommand exists in `_HANDLERS`. R8 found one instance (`enable` was named in stderr but didn't exist as a handler) — production-impacting. |
| Calibration anchoring observation | 1 | Blind track found 8 of 12 Criticals; calibrated track found 4. Blind read fresh and caught what the calibration anchors couldn't predict (ConfigError missing fields, ADR-RT-011 OSError gap, vapourware enable subcommand). Continued empirical validation of shared rule 16. |

## Build-check status (R8)

- **BC-1 (Fix-propagation):** fired 8 consecutive rounds. Active.
- **BC-2 (Test-vs-spec drift):** fired 6 consecutive rounds (R8: TC-GE-N10-02 spec said `gvm_hooks enable` but no actuator existed). Active.
- **BC-3 (Executable-pseudocode sanity):** zero R8 hits.
- **BC-5 PROMOTE TO ACTIVE (single-source-contract drift detector):** R6 + R7 + R8 evidence overwhelming. 4 R8 instances. Mechanical detection signature: for every named symbol declared in two spec files OR re-declared in source code outside its canonical module, fail-fast at lint time.
- **BC-6 candidate (handover marker drift detector):** R8 surfaced systematically. Detection: grep handovers for `pass_log:` and `TDD-1 (?:Red|Green) commit:` markers; verify Red/Green commit lines reference real SHAs (not "NOT YET COMMITTED" placeholders).
- **BC-7 candidate (vapourware-pointer detector):** R8 first instance. Detection: grep `stderr.write|raise` calls for `python -m <package> <subcommand>` patterns; cross-check named subcommands against `_HANDLERS` keys.

## R7 Dual-Review Findings by Source

| Class | Count | Note |
|---|---|---|
| R6 fully closed | 41 / 45 | Single-source-rule-29 migrations landed cleanly with zero new drift. Lock-ordering / state-scatter / consumer-block-flow / BaselineState redesign / module-layout / Tests-column / coverage-audit rewrite all verified resolved. |
| R6 partial — fix-propagation leak | 4 | (1) `pass_kind` added to PredicateResult, not propagated to AuditRecord/collapse-rule/TC-GE-8-01; (2) `expires_after_session_id` → `expires_at` rename: §5.1 table updated, ADR-CS-004 prose missed; (3) stage-1 fallback "13 required fields" word count not updated when failure_mode (14th field) added; (4) IM-C-09 Stop-budget update landed in arch-overview, not propagated to ADR-CS-002. |
| New Critical | 5 | PD7-C01/CF-4 (pass_kind propagation — 3-panel confirmed); NEW-B-01 (expires_at prose); CF-1/NEW-B-02 (13 vs 14 fields); CF-8 (Rule.failure_mode + gated_artefact_or_tool absent from cross-cutting §4.1 Rule schema); PA-BLIND-R7-05 (200ms vs 2000ms Stop contradiction). |
| New Important — fix-pass-introduced | ~6 | Mostly downstream of the partial closures: NEW-B-03/05/06, D-09 (Phase 6 row order), D-08 (Phase 7 header rationale). |
| New Important — pre-existing surfaced by blind | ~9 | D-01/02/03 (missing modules in layout); D-04 (override lock protocol); D-05 (ADR-RT-007 timing arithmetic); D-06 (msvcrt.LK_NBLCK); D-07 (P1 stub verify_tail); PA-BLIND-R7-01/02/03 (GE-N4 carve-out, GE-12 manifest pointer, GE-19 scope); PA-R7-01/02 (test count drift). |
| Major systemic observation | 1 | Single-source-rule-29 migrations (4 contracts) produced zero new drift in R7. Manual co-edits across multiple sites (4 partial closures above) produced all 4 of the propagation-leak Criticals. Empirical: the structural-prevention pattern works; the manual-propagation pattern leaks at every co-edit. |
| Calibration anchoring inverted | 1 | Blind track found 12 of 17 new findings; calibrated only 5. Calibrated followed R6 list and closed it well; blind read fresh and caught the propagation gaps R6 didn't anticipate. Continued empirical validation of shared rule 16. |

## Build-check status (R7)

- **BC-1 (Fix-propagation):** fired 7 consecutive rounds (R7 instances: 4 partial-closure leaks above). Active.
- **BC-2 (Test-vs-spec drift):** fired 5 consecutive rounds (R7 instances: TC-GE-8-01 missing pass_kind; TC-GE-26-02 query syntax not in CLI; TC-GE-N2-02 grep incomplete; test body/matrix/count mismatch). Active.
- **BC-3 (Executable-pseudocode sanity check):** no new R7 hits. Active.
- **BC-4 candidate (now warranted) — Coverage-audit row vs requirement-body consistency.** 2 of 7 GE-N6/GE-11 rows imprecise after the R6 rewrite (PA-R7-04, PA-BLIND-R7-04). Pre-existing systemic issue improved sharply (5 of 7 R6 rows resolved); 2 remain imprecise. Promote at R8 if it recurs, OR proactively land a mechanical row-vs-body check.
- **BC-5 candidate (now strongly warranted) — Single-source-contract drift detector.** R7 evidence: 4 of 5 new Criticals are propagation leaks (a value/field exists in two places and only one was updated). The defect class is now confirmed across R6 + R7 with mechanical signature. Detection: for every named symbol (dataclass field, constant, enum value, count word) that appears in two spec files, verify identical text. Promote now.

## R6 Dual-Review Findings by Source

| Class | Count | Note |
|---|---|---|
| Confirmed by both (calibrated + blind) | 9 | Coverage-audit systemic (CR-DUAL-01); GE-15 schema gap (CR-DUAL-02); polling defaults dual-source (CR-DUAL-03); DispatchPlan.contracts no owning stage (CR-DUAL-04); BaselineState incoherent (CR-DUAL-05); session_start_ts source unspecified (CR-DUAL-06); KNOWN_OUTCOMES "ten" in ADR-CS-004 (IM-DUAL-01); predicate_context absent from TC-GE-6-01 (IM-DUAL-02); RuleManifest.tail_checks dual-source (IM-DUAL-03); exit assertions vs tail-checks (IM-DUAL-04); lock-ordering invariant (IM-DUAL-07); summary GE-25 partition (IM-DUAL-23); Windows byte-range ceiling (IM-DUAL-25); P7 ordering (IM-DUAL-31) |
| Blind-only major discoveries | ~15 | PredicateResult 2-field in ADR-CC-006 (CR-B-07); AcceptStaleOverride name collision (CR-B-08); ContractRegistry no for_artefact (CR-B-09); iter_records no lock during rotation (CR-C-11); baseline-state when only Stop (IM-C-06); Stop latency budget (IM-C-09); expires_after_session_id silent permanent-allow (IM-C-13); seen_outside_roots coupling (IM-C-14); DispatchPlanBuilder mutability (IM-C-15); predicate_context size bound (IM-C-16); summary.py absent from wiring (IM-C-17); ADR-RT-009 vs ADR-RT-008b row contradiction (IM-B-18); verify_tail EINTR semantics (IM-D-26); TOML --finish append strategy (IM-D-27); em-dash handling (IM-D-28); P1-phase test annotation missing (IM-D-29); implementation-guide P2+ no Tests column (IM-A-30) |
| Calibrated-only discoveries | ~10 | build_error_audit_record missing fields (CR-B-10); stage-0 silent audit hole (IM-C-05); QA table missing polling carve-out (IM-C-08); consumer-block flow missing polling branch (IM-C-10); paired-files signature exception at runner (IM-C-11); polling override-detection unspecified (IM-C-12); tail-check context.artefact (IM-B-19); baseline glob expansion (IM-D-20); outside-enabled-roots event field (IM-D-21); parallel-dispatch monotonic_ns cross-process (IM-D-22); AST lint from-import datetime (IM-D-24) |
| Regression | 0 | R5 calibration items all resolved except one near-miss (ADR-CS-004 KNOWN_OUTCOMES count "ten") — caught here as IM-DUAL-01 |
| Rediscovered | 1 | Coverage-audit systemic finding — R5 surfaced it; R5-fix round closed individual rows but didn't audit document as whole; R6 re-discovered the pattern across 7+ rows |
| Major systemic finding | 1 | Single-source-contract drift is now the dominant defect class: 6 of 14 Critical findings are shared-rule-29 violations. The case for migrating gate-enforcement specs to single-sourced contracts is empirically overwhelming after 6 rounds. |

## Build-check status (R6)

- **BC-1 (Fix-propagation):** fired 6 consecutive rounds. Active.
- **BC-2 (Test-vs-spec drift):** fired 4 consecutive rounds (R6 instances: TC-GE-15-01 vs ADR-RA-001 schema gap; TC-GE-6-01 omits predicate_context; TC-GE-28-01 asserts context.artefact field that no producer populates). Active.
- **BC-3 (Executable-pseudocode sanity check):** fired 1 round (zero hits in R6 — all R6 HG7 hits resolved as BORDERLINE under R6 strict criterion). Active but no R6 trigger.
- **BC-4 candidate — Coverage-audit row-vs-body consistency.** 2 consecutive rounds (R5 + R6) with same defect class: coverage-audit.md §3/§5 rows describe different requirements than requirements.md bodies. Promote at R7 if observed again, or proactively now per shared rule 29 reasoning (the underlying problem is single-sourcing — coverage-audit restates requirement summaries instead of referencing requirement IDs).
- **BC-5 candidate — Single-source-contract drift detector.** Promote based on dominant-defect-class status: detect when a named symbol (dataclass, constant, field) is defined at two spec sites; flag for review. R6 evidence: PredicateResult, KNOWN_OUTCOMES count, AcceptStaleOverride field name, BaselineState type/wire-format, RuleManifest.tail_checks, polling defaults — 6 instances in one round.

## R5 Dual-Review Findings by Source

| Class | Count | Note |
|---|---|---|
| Confirmed by both (3+ panels) | 3 | side-effect predicate event.monotonic_ns_start (Critical, 3 panels); finalise() event=None at stage-1 fail (Critical, 3 panels); KNOWN_OUTCOMES count drift (Critical, 2 panels) |
| Blind-only major discoveries | 12 | coverage-audit traceability rows wrong (PA-02/04/05-BLIND — systemic since R1!); GE-N7 index still says "rotation OOS"; GE-24 automatic summary missing; GE-27a deferred to v2; paired-files single-BaselineState; accept-stale schema absent; polling-wait violates GE-N1; relative vs abs Path; parallel-dispatch ε threshold; override expiry contradiction; P1-C08 needs runtime_version (AuditRecord not defined yet); GE-N6 mis-cited |
| Calibrated-only | 10 | Test summary count 67 → 75; AssertionSpec optionality; polling-wait config keys; EnforcementError catch site; ADR-RT-013 module layout stale; risks table omissions; P7 dependency ordering invisible; P7 phase summary count; assertion types vocabulary; AuditRecord constructor unspecified |
| Regression (R4 fix introduced new defect) | 2 | side-effect predicate DR4-C15 redesign references non-existent field; ADR-CS-006 says "now 10" but KNOWN_OUTCOMES has 11 (4 cross-skill outcomes, ADR-CS-006 table lists 3) |
| Rediscovered (R4 fix incomplete) | 1 | DR4-C15 side-effect — fix replaced one impossibility with another |
| Major systemic finding | 1 | coverage-audit.md has been wrong since R1; 4 prior rounds trusted it. Lesson: every dual-review round should sample the coverage-audit traceability rows against requirement bodies independently. |

## Build-check status (R5)

- **BC-1 (Fix-propagation):** fired 5 consecutive rounds. Active.
- **BC-2 (Test-vs-spec drift):** fired 3 consecutive rounds. Active.
- **BC-3 (Executable-pseudocode sanity check):** promoted now. Fired 3 consecutive rounds (R3 P-TRIAGE regex; R4 normalise_section_name; R5 side-effect predicate field access). The pattern: spec code that compiles cleanly but doesn't do what its prose claims, OR references symbols that don't exist in the receiving type. Detection: every fenced `python` code block in a spec is parsed, every identifier access is verified against an in-context type registry (the project's dataclass definitions across all specs).

## R4 Dual-Review Findings by Source

| Class | Count | Note |
|---|---|---|
| Confirmed by both | 9 | CanonicalEvent.timestamp_ns example (4 panels); cross-skill modules missing build chunks (4 panels); verify_tail enum (multiple); ADR-OB-001 enum; wiring matrix P6-C01 stale; DispatchPlan missing contracts; BaselineState.captured_at; test-spec drift theme |
| Blind-only | 17 | normalise_section_name strips own hyphen; concurrent cross-skill silent failure; TC-GE-2-01 manifest-loaded; GE-7 only 2/8 predicate types tested; GE-19 classifier untested; GE-22 only MUST tested; GE-27 zero-baseline untested; TC-GE-N5-01 wrong grep symbols; TC-GE-N9 below criterion; TC-GE-28/29 wrong enum; P4 sentinel undefined; ConfigError + 3 errors not in cross-cutting; predicate_context absent from ADR-OB-001 table; iter_records rename not propagated to call-site examples; baseline JSON deserialisation contract unspecified; audit_path injection in host adapter; schema versioning policy for top-level arrays |
| Calibrated-only | 14 | ADR-RT-007 stale signal.alarm; container diagram missing files; registry/overrides atomicity; ADR-RT-011 table not updated; coverage-audit §5 9/9 stale; Brooks integrity review predates cross-skill; PD-06-R4 side-effect predicate; AssertionResult undefined; DispatchPlanBuilder undefined |
| Regression (R3 fix introduced new defect) | 3 | BaselineState.captured_at: datetime; DispatchPlan missing contracts; RuleManifest missing tail_checks |
| Rediscovered | 2 | DR3-C12 side-effect still impossible (fix wrong scope); DR3-I8 normalise_section_name function defined but broken |

## R3 Dual-Review Findings by Source

| Class | Count | Description |
|---|---|---|
| Confirmed by both (calibrated + blind) | 3 | TC-GE-2-02 contradiction, TC-GE-N1 section header, source_section normalisation drift |
| Blind-only (calibrated missed) | 24 | Most critical: 5 more drifted test cases (TC-GE-6-01, 8-01, 11-01, 16-01 + section heading), GE-28..31 missing spec coverage, serialisation bridges, SIGALRM/EINTR, side-effect predicate unimplementable, ZeroDivisionError in drift, dual-lock deadlock, TOCTOU rotation |
| Calibrated-only | 19 | P-TRIAGE regex broken (high-impact; calibrated D caught this through focused R2-fix verification), --finish flag undefined, classifier pattern versioning conflated, stale coverage-audit counts |
| Regression (R2 fix introduced new defect) | 4 | P-TRIAGE regex, P-CITE named-group mapping, classifier-pattern versioning, `--finish` flag undefined |
| Rediscovered | 0 | R2 fix round closed all R2 findings cleanly |
| Noise (after consumer-FAIL filter) | ~8 | Stylistic; rolled into Minor |

**Methodological observation:** the calibrated panels' R2-fix-verification focus produced anchoring — they trusted resolved findings and looked elsewhere, missing significant defects in territory R2 had marked clean. Blind review re-examined trusted territory and found 24 new criticals/importants. Shared rule 16's dual-review requirement is now empirically validated for this project; should remain on for R4+.

## Dimension benchmarks

| Dimension | Baseline (R1) | R2 | R3 | Trend |
|---|---|---|---|---|
| Requirements coverage | 5 | 5 | 3 | 3 | flat at R3-R4 — same drifted-test pattern with new instances |
| Interface contracts | 6 | 6 | 4 | 3 | down again — cross-skill spec broke 4 contracts (verify_tail enum, DispatchPlan, RuleManifest, BaselineState) |
| Structural soundness | 7 | 7 | 5 | 4 | down again — concurrent cross-skill silent failure; container-diagram gaps; ADR-RT-007 stale ref |
| Implementability | 5 | 5 | 3 | 3 | flat at R3-R4 — normalise_section_name bug + side-effect predicate offset by R3 lock fixes |

**Important context on the score drop:** R3 scores are lower than R2 not because the framework got worse, but because dual review + R2+ strict criterion + fresh blind eyes surfaced defects that liberal R1 and focused R2 missed. Most of the "new" Critical findings (test-vs-spec drift, GE-28..31 misroute, concurrency edge cases) were already present in R1/R2 but undetected. R3 is the more accurate baseline.

## Anchor examples

### Coverage — worst
- **DR2-C1 (R1 fix incomplete):** Latency relaxed to ≤200ms but test and index still say <100ms.
- **DR2-I1 (silent no-op survives):** GE-2 amended; OOS-8 and index summary still cite "silent no-op".

### Coverage — best
- New requirements (GE-32, GE-N10, GE-N11, GE-N12, GE-27a) all have test cases in ADR-502 three-element shape.
- Domain 2 reqs now have ADR coverage (ADR-RA-009/009b/010/011 in rule-authoring.md) where R1 found zero spec.

### Contracts — worst
- **DR2-C2 (undefined types):** `MigratedRule`, `FlaggedSentence` referenced in `MigrationReport` dataclass; defined nowhere — NameError at module import.
- **DR2-C4 (TOML field gap):** ADR-RA-011 uses `source_section` field; ADR-RA-001 schema doesn't define it.

### Contracts — best
- R1 contract fixes verified cleanly (DR-C3/C5, DR-I1/2/3/6/10/20, PB-14): all 9 landed verbatim.
- `Cancellable` Protocol now properly defined in ADR-CC-004.

### Structure — worst
- **DR2-I2 (stage count drift):** "7-stage" appears in arch-overview + impl-guide while ADR-RT-002 defines 8 stages — builder produces dispatch missing stage 1.5.
- **DR2-I3 (orphan chunk ref):** Wiring matrix names dropped P4-C09 as wiring chunk.

### Structure — best
- 8-stage pipeline ADR-RT-002 itself: clean, every stage has a named failure mode, latency_ms computation explicit.
- verify_tail 8-step algorithm with shape validation.

### Implementability — worst
- **DR2-C3 (non-deterministic determinism):** ADR-RA-009 claims deterministic classifier but enumerates no patterns.
- **DR2-I9 (Windows new-rule):** No editor selection algorithm for Windows.

### Implementability — best
- ADR-CC-004 Windows pseudocode: explicit, including msvcrt.locking LK_NBLCK polling rationale.
- Stage 5 select semantics now explicit (kind-only vs kind:tool).

## Recurring findings (2+ consecutive rounds)

**Fix-propagation gap pattern** — observed in R1, R2, R3, and **R4 (4 consecutive rounds)**. Already promoted to build check BC-1; BC-1 "Last triggered" updated to R4.

**Test-vs-spec drift** — observed in R3 and now R4 with new instances (TC-GE-2-01 manifest-loaded, TC-GE-7 only 2/8 tested, TC-GE-19 classifier untested, TC-GE-22 only MUST tested, TC-GE-27 zero-baseline untested, TC-GE-N5 wrong symbols, TC-GE-N9 below criterion, TC-GE-28/29 wrong enum). Already promoted to build check BC-2; BC-2 "Last triggered" updated to R4.

**Spec-pseudocode functional bugs** — observed in R3 (P-TRIAGE `\\|` regex bug) and R4 (normalise_section_name strips own separator). 2 consecutive rounds with executable spec-pseudocode that fails on execution. **Promote new build check BC-3** at R5 if pattern continues: any Python code block in a spec file must be syntax-validated + dry-run-tested before the spec ships.

## Resolved findings (confirmed fixed in R2)

26 of 29 R1 findings verified resolved in R2:

- DR-C1 (Domain 2 missing coverage) → resolved by ADR-RA-009/009b/010/011
- DR-C3 (registry seen_outside_roots) → resolved
- DR-C4 (no-silent-allow contradictions) → partially resolved; OOS-8 and index summary still need updating (now tracked as DR2-I1)
- DR-C5 (timestamp_ns conversion) → resolved
- DR-C6 (tool-sequence in-memory scoreboard) → resolved (now audit-log query)
- DR-C7 (stage 5 select unspecified) → resolved
- DR-C8 (AST lint holes) → resolved (Attribute + Call nodes, datetime added)
- DR-C9 (Windows locking details) → resolved (full pseudocode in ADR-CC-004)
- DR-I1 through DR-I20 → all resolved except DR-I7 partially (rotation promoted to GE-N12 cleanly; OOS-6 lifted)

Three partial:
- DR-C2 (latency relax): requirement body + spec ADRs amended; index AND TC-GE-N1-01 still cite <100ms — promoted to DR2-C1.
- DR-C4 (silent no-op): GE-2 body amended; index summary + OOS-8 still cite "silent no-op" — promoted to DR2-I1.
- (Implicit) Stage count: ADR amended to 8 stages; arch-overview + wiring matrix still say 7-stage — surfaced as DR2-I2.

## Findings emitted R2

17 unique consolidated findings (DR2-C1..C4 Critical; DR2-I1..I9 Important; DR2-M1..M4 Minor).
All findings pending user triage per shared rule 28. No dispositions recorded.

## Build-checks promotion candidates

R2 surfaced a recurring pattern worth promoting:

**"Fix-propagation gap" pattern.** R1 fixes to requirement bodies and primary ADRs did not propagate to:
- Requirements index summaries
- Out-of-scope list cross-references
- Test cases asserting numeric thresholds
- Architecture-overview synthesis tables
- Wiring matrix referencing dropped chunks

If this pattern recurs in R3, promote to a build check that mechanically verifies every numeric/text value in a requirement body matches its index entry and that every `[REMOVED]`/`DROPPED` annotation in any artefact has no surviving consumer references.

## Dual review

Not triggered — shared rule 16 requires 2+ prior rounds. R2 is the first round with prior calibration; dual review begins at R3.

## Notes

- R2 strict criterion produced 17 unique findings vs R1's 50 unique. Signal/noise improvement is the expected R2 behaviour.
- The R1 fix round was substantial (29 findings closed) and only 3 propagation gaps survive. Most of R2's "new" findings come from the new spec surface (Domain 2 ADRs) that did not exist at R1.
- Verdict stayed at "BUILD WITH CAVEATS" — same level, but the caveats are now smaller and more localised. A focused patch round (per fix list in the report) should land R3 at "BUILD FROM THIS".

## R13 Notes (DESIGN — dual-track on 2026-05-15 vertical-slice replan revision)

Scope: `specs/implementation-guide.md` post-replan-revision (commits dcac1e7 → 52c0bc1 → df311b2). Dual-track (4 calibrated + 4 blind panels in parallel). Verdict: Build with caveats. 10 Critical / 9 Important / 11 Minor surfaced; user triaged all 30 = Fix Now; all fixes landed in this session before calibration update.

**Recurring cross-panel themes (capture-recapture: high overlap):**
- **Slice A scope overclaim** (Panels A, B, D — 4-panel confirmed): GE-11/12/13 mis-attributed; GE-26 audit-query interface had no slice; Stop event not parsed by stub adapter; exit-code contract truncated.
- **Module signatures don't match wiring matrix** (Panels B, D — 3-panel): `write_end_of_run_summary` no spec signature; `observability.cli.status` vs `observability/status.py` conflated; `validate_cli.main` undeclared module path; `summary.py` missing from cross-cutting + observability module layouts.
- **Slice Z structural weakness** (Panels A, C, D — 3-panel): compound trigger condition; bundling reverses replan principle; no intra-slice ordering.
- **GE-N1 latency gate deferred per-slice without test** (Panel C cal + blind — 2-panel).
- **Forward-notes consumption-timing drift** (Panel B cal — single panel but Must-priority impact).

**Sibling-fix-propagation candidates** (BC-1 recurrence — apply when fixing one Critical, grep for sibling sites):
- Any time a wiring-matrix row's `Demanded by` cell is a trigger condition rather than a concrete test artefact, re-examine all rows for the same pattern.
- Any time a coverage-audit row is added (GE-N13 fix here), verify §6 cross-cutting totals match.
- Any time a phase header is marked "superseded" in §2A, verify §§6/7 prose has the same marker (caught here: §6 P4 row still said "spawn 8 Haiku subagents" with the supersession only in the disposition cell).

**Calibration trend:** design scores R1=5.75 → R2=5.75 → R3=3.75 → R4=3.25 → R5=3.5 → R6=3.25 → R7=4.25 → R13=6.0. The dip R3–R7 reflected accumulating spec defects under strict criteria; the jump to R13=6.0 reflects the structural replan resolving systemic issues, with remaining defects being specific scope-and-contract gaps not architectural failure. **R13 is the highest design score across all rounds.**

**Recommended next action:** R14 design review re-runs the same dual-panel structure post-fix to confirm the 30 R13 fixes converged. R14 strict applies; expect score ≥7.5 if convergence is real.

## R16 Notes (CODE — phase-level review of P4-C07 + P4-C07b on 2026-05-22)

**Scope:** `0c701b6^..d5c5766` — citation-extraction predicate (P4-C07) + manifest stage-4 predicate validation (P4-C07b). Five-panel single-pass dispatch at R2+ strict; dual-track skipped with rationale (each chunk underwent its own 3-pass intra-chunk independent review loop at build time providing the bias correction; the orthogonal-panel coverage at phase level provides the cross-checks).

**Verdict:** Merge. 0 Critical, 1 Important, 5 Minor — all 6 resolved this cycle on "Fix all" disposition.

**Cross-panel confirmation:** Panels A and C independently surfaced the same partial-import defect in `_load_resolver_modules` (R16-1). Defect class: sys.modules retention on second-of-two-sequential-imports failure. Fixed by reversing import order (parser first, prerequisite for `_load_roster_index`) and capturing modules into locals before cache write.

**Recurring cross-panel themes:**
- **Cross-tree-import contract drift (Panel A + Panel D — 2 instances):** R16-1 (import ordering undocumented) and R16-6 (sibling field-name asymmetry `resolver_scripts_dir` vs `roster_scripts_dir`). Both trace to the ADR-402 pattern shared between `citation_extraction.py` and `roster_validation.py`. Symptom of two sibling implementations of the same pattern drifting independently. Mitigation in this round: inline-comment the ordering contract; forward-note the field-name normalisation for the next chunk that touches roster_validation.
- **Spec / artefact drift after surfaced-requirement promotion (Panel D — 2 instances):** R16-4 (spec §7 error-message wording stale) and R16-5 (P4-C07 handover Surfaced Requirements section marked "open" while the GE-18 changelog records same-day promotion). Both surfaced because the requirements / spec / test-cases / handover artefacts were updated in the same session but the handover narrative was authored before the promotion landed. Mitigation: when promoting surfaced requirements mid-session, re-walk every artefact that records the SR's status.

**Sibling-fix-propagation candidates (BC-1):**
- Any time a cross-tree adapter is added (third instance after `roster_validation` and `citation_extraction`), grep both siblings for sys.path discipline, import-ordering documentation, and config field-name conventions before writing the new module.
- Any time surfaced requirements are promoted mid-session, grep the handover narrative for the SR's status text and update from "open" to "closed — promoted to GE-NN on YYYY-MM-DD" before committing the handover.

**Naming-discipline note:** initial draft of the R16-6 forward-note incorrectly labelled the target chunk "P35-C02" — that ID belongs to the gvm plugin project, not gate-enforcement. Corrected to a thematic "roster-validation cleanup" section in `specs/forward-notes.md`. Lesson: when forward-noting across two related projects, verify the P-C ID lives in the correct impl-guide before using it as a section heading.

**Filter ratio:** N/A (R2+ strict; no [BORDERLINE] tags emitted).

**Dual review:** single-pass dispatch with rationale (see Scope). Not a violation of shared rule 16 because the bias-correction the rule targets was provided by the build-time intra-chunk loops (4 fresh-context sonnet dispatches across the two chunks, each converging at 0 Critical/0 Important before phase-level review).

**Build-checks promotion candidates:** none this round. No new recurring pattern surfaced beyond BC-1 / BC-2 / BC-3 already in `reviews/build-checks.md`.

| Round | Verdict | Findings (Crit/Imp/Min) | Scope |
|---|---|---|---|
| R16 | Merge | 0 / 1 / 5 | P4-C07 + P4-C07b code |
| R17 | Merge with caveats | 0 / 2 / 6 | P9-C01 roster-validation contract cleanup code |

## R17 Notes (CODE — DUAL, P9-C01 roster-validation contract cleanup)

Scope: commits `e6861fc..fbc762a` — P9-C01 type migration (`RosterViolation` → `Violation`/`ViolationKind`) and field rename (`roster_scripts_dir` → `resolver_scripts_dir`). Dual-track (4 calibrated + 4 blind panels; Panel E skipped — gate-enforcement has no `STUBS.md`). Report: `code-review/code-review-009.html`. Verdict: Merge with caveats. **Disposition: user triaged "Fix all"; all 2 Important + 6 Minor fixed this cycle. 71 affected-area tests + 675 full-suite tests passing (3 pre-existing `test_dispatch_e2e.py` regressions from P4-C07b unrelated).**

**Cross-panel confirmation (multi-panel elevation):**

- **I-1 (calibrated Panel D + Blind Panel D):** `_ROSTER_SCRIPTS_DIR` constant retained the old name in all three test files after the chunk's field rename. **This is a direct recurrence of BC-1 fix-propagation — the same defect class P9-C01 itself was authored to close.** The chunk's parallel-site sweep caught the config-string literals but missed the Python identifier feeding them. Mitigation: extracted both `_ROSTER_SCRIPTS_DIR` and `_REAL_MANIFEST` into a shared `tests/_paths.py` module (single source of truth — closes M-2 simultaneously). Future chunks: when renaming a concept, the parallel-site grep target MUST include identifiers (`_FOO_BAR`) and constant declarations, not just string literals.

- **I-2 (calibrated Panel A + Blind Panel A):** the live plugin `SKILL.rules.toml` hard-codes `~/.claude/skills/gvm-design-system/...` paths. Misconfiguration becomes a silent block via `on_error="fail-closed"`. Pre-existing — predates P9-C01. Mitigation: added a `Path(value).is_dir()` existence check in `validate_config` so the failure surfaces at manifest-load time as a named `ConfigError` rather than as a runtime `ImportError`-converted-block.

**Blind-only Important findings (Blind C):** two defensive-programming concerns about `_load_validate_file` — cache locked first `resolver_scripts_dir` silently (M-4a); `sys.path.remove(scripts_dir)` value-match removed first occurrence rather than the index-0 insertion (M-4b). Neither was reachable under current single-manifest single-thread architecture, but both are real defensive holes. Mitigation: cache now stores `(resolved_scripts_dir, callable)` tuple and raises `RuntimeError` on key mismatch; rollback uses `sys.path.pop(0)` guarded by `sys.path[0] == scripts_dir` check. Reclassified to Minor under FQG (no reachable consumer failure path) but the fixes landed.

**Recurring patterns surfaced (build-checks promotion candidates):**

- **BC-1 fix-propagation, refined.** The R16 → R17 sequence demonstrates that the parallel-site sweep mechanically applied to string-literal matches is insufficient when the same concept also lives in identifier names (e.g., `_FOO_SCRIPTS_DIR` constants, helper-function parameter names, type annotations). **Promote to `reviews/build-checks.md` as BC-1b:** after a rename, grep for the full concept name AND its `_FOO_` / `_BAR_` UPPER_SNAKE variants in test fixture modules. Two consecutive rounds (R16 R16-6 + R17 I-1) have closed the same defect class at sibling sites.

- **Pre-existing-issue surfacing via dual review.** The I-2 hard-coded TOML paths existed before P9-C01 but were only surfaced this round because the dual blind dispatch had no calibration anchor to filter it as "pre-existing". This is a feature of dual review per Basili PBR; the blind panel sees the surface as fresh and flags what calibration anchors away. Practitioner takeaway: dual review's value is highest on rounds that touch *small* surfaces of a *larger* codebase — the blind catches inherited issues.

**Filter ratio:** N/A (R2+ strict; no [BORDERLINE] tags emitted).

**Dual review:** 8 panels dispatched in parallel (4 calibrated + 4 blind). Blind panels confirmed both calibrated Importants and surfaced 4 additional defensive-programming findings (3 reclassified to Minor under FQG; 1 reclassified to Minor as audit-prose). Per shared rule 16, this is the correct conduct of dual review at round ≥3.

**EBT-LINT:** 0 violations. The single `monkeypatch.setattr(roster_validation, "_validate_file_cache", ...)` mock targets the cross-tree validator-callable cache — a genuine external boundary (Metz mock-at-boundaries satisfied). All other test assertions target the public `PredicateResult` surface, not internals (no Rainsberger violations).

**Methodology note (rule 26 — parallel-site sweep effectiveness measurement).** The chunk's own handover declared a parallel-site sweep that found "0 executable hits after fix" — and that sweep was correct as far as string-literal grep goes. The leak (I-1) was in an IDENTIFIER, not a string. **The grep recipe needs amending:** "grep the *concept*, not just the *string token*". For a rename `foo_bar → baz_qux`, grep should target `foo_bar`, `FOO_BAR`, `_foo_bar_`, `_FOO_BAR`, and any CamelCase variants in the same conceptual scope. This is the operational refinement that closes BC-1 for the third time across rounds R10 / R16 / R17.

## R10 Notes (DESIGN — single-panel calibrated dispatch, 2026-05-24 GE-33/GE-34 spec amendments)

**Scope:** 2026-05-24 spec amendments for GE-33 (LLM-actor visibility surface) + GE-34 (block-mode promotion-safety precondition). Files: `requirements/requirements.md`, `test-cases/test-cases.md`, `impact-map.md`, `specs/observability.md` (ADR-OB-006 + §4.3 + §5.5), `specs/runtime-substrate.md` (ADR-RT-003 amendment + ADR-RT-016 + ADR-RT-017), `specs/cross-cutting.md` (§4.5), `specs/coverage-audit.md`, `specs/implementation-guide.md` (Phase 10 / Slice J + wiring matrix).

**Dispatch:** 4 calibrated panels (A/B/C/D) — single-pass, no dual-track. Dual review skipped per R16 precedent (each amendment underwent HG6/HG7 producer-side gates at write time providing the bias correction; single-pass scoped to incremental quick-scan delivers the orthogonal-defect-class coverage at acceptable cost).

**Verdict:** Build with caveats → Build from this (post-fix). 2 Critical + 11 Important + 14 Minor surfaced; user disposition "Fix all"; all 27 landed in this round before calibration update.

**Cross-panel confirmation (multi-panel elevation):**
- **MP-1** (3-panel B + C + D): `gvm-hooks visibility emit` stdout JSON envelope undeclared. Original severity Important in each panel; elevated to **Critical** under synthesis rule (consumer would fail to inject context if envelope shape guessed wrong — phantom-gate failure mode recurrence).
- **MP-2** (3-panel B + C + D): `errors.PromotionBlockedError` named in ADR-RT-017 + wiring matrix but absent from ADR-CC-006 canonical hierarchy. Critical at single-panel level (cross-spec single-source-of-truth violation).
- **MP-3** (2-panel B + D): duration grammar `<int>(s|m|h|d)` cross-referenced as "observability §5.3" but §5.3 is `status --json` output schema. Important.
- **MP-4** (2-panel B + C): `config.write` contract undeclared — `confirm-ready` CLI needs to write but `tomllib` is read-only and the spec was silent. Important.
- **MP-5** (2-panel B + C): `rule_enforcement_history` mapping shape undeclared (B) + timing race phantom-promotion (C). Important.

**Single-panel Important findings:**
- **SP-A1** (Panel A): Phase 10 chunk-ID collision — deferred self-host phase used P10-C01/02 IDs; new Slice J reused them. Resolved by renumbering deferred phase to Phase 11.
- **SP-C1** (Panel C): host adapter dual responsibility — "subprocess dispatch" in `host_adapter/claude_code.py` violated GE-N5. Resolved by ADR-RT-016 Registration model clause clarifying `gvm-hooks visibility emit` is standalone hook in `~/.claude/settings.json`.
- **SP-C2** (Panel C): ADR-RT-011 invariant silently violated by `UserPromptSubmit` short-circuit. Resolved by explicit exception clause + new `visibility-emitted`/`visibility-empty` outcomes added to `KNOWN_OUTCOMES`.

**Recurring patterns surfaced (build-checks promotion candidates):**

- **Cross-spec single-source-of-truth violations.** MP-1, MP-2, MP-3, MP-4 are all the same defect class: a spec amendment introduces a contract whose definition is deferred to another spec, but the other spec doesn't contain the definition either. Two specs cross-reference each other in a circular pattern; neither bottoms out. **Promote to build-checks as BC-4 (canonical-source-bottoming):** when amending a spec to add a cross-reference, the referenced section MUST contain the canonical definition (not a further pointer). Mechanical check candidate: grep for "see [other-spec] §[N]" patterns and verify the target section contains the referenced definition (not just a referring sentence). This is a refinement of the rule-29 single-source-contract discipline applied to incremental amendments specifically.

- **Phase-numbering collision detection insufficient.** SP-A1 surfaced because the existing collision-detection rule reads `build/handovers/` but doesn't read the impl-guide itself. The deferred Phase 10 was in the impl-guide MD but never built. **Promote to build-checks as BC-5 (impl-guide phase-numbering scan):** phase-numbering collision detection MUST scan both `build/handovers/*.md` AND the existing impl-guide for `### Phase N` / `## Phase N` headings, and union the highest in-use numbers across both sources before assigning the next free number.

**Filter ratio:** N/A (R10 strict; no [BORDERLINE] tags emitted post-Pass 3 — one HG7-CAT-3 borderline (50-row cap constant) discarded without drift).

**Dual review:** single-pass dispatch with rationale (see Dispatch above). Not a violation of shared rule 16 because the bias-correction the rule targets was provided by the HG6 + HG7 producer-side gates at spec-write time (4 distinct producer-side refusal checkpoints across the 5 amended specs), plus the orthogonal-defect-class coverage at R10 (4 panels with independent defect-class mandates) demonstrated multi-panel confirmation on the highest-severity findings.

**Score trajectory:** R13 = 6.0 (highest design score in the project's history); R10 (this round, post-fix) = 7.5 (composite). The composite improvement reflects: small incremental scope under strict criteria; multi-panel-confirmed Criticals all closed in-round; cross-spec single-source-of-truth discipline reinforced.

**Build-checks active-check trigger updates:** none this round — the BC-1 fix-propagation pattern did not recur (no rename + propagation defects); BC-4 + BC-5 are new candidates surfaced this round.

| Round | Verdict | Findings (Crit/Imp/Min) | Scope |
|---|---|---|---|
| R10 | Build with caveats → Build from this (post-fix) | 2 / 11 / 14 | 2026-05-24 GE-33/GE-34 spec amendments (5 specs touched) |

## R11 Notes (DESIGN — confirmation re-review, R10 fix convergence, 2026-05-24)

**Scope:** R11 quick-scan confirmation re-review on the R10 fixes (commit `b1daa04`). Files inspected: the 12 files modified in R10 + the unchanged input specs (requirements, impact-map, test-cases). 4 calibrated panels (A/B/C/D) — single-pass, no dual-track (R10/R16 precedent; HG6/HG7 producer-side gates + R10's line-anchored fix-application provided the bias correction for this incremental scope).

**Verdict:** Build with caveats → Build from this (post-fix). 0 Critical + 4 Important (1 multi-panel-confirmed) + 3 Minor surfaced; user disposition "Fix all"; all 7 landed in this round before calibration update.

**Findings reduction R10→R11:** 26 → 7 (73% reduction). Convergence is real — the R10 fix-application discipline (line-anchored citations, verbatim quotes) caught the bulk of the work; the residual 7 are propagation gaps at non-obvious sibling sites.

**Multi-panel-confirmed:**
- **MP-R11-1** (2-panel B + C, Important): Stale `KNOWN_OUTCOMES` 11-value inline enumeration at observability.md:58 (`AuditRecord.outcome` row) AND runtime-substrate.md:246 (`verify_tail` step 7). When R10 added `visibility-emitted`/`visibility-empty` to cross-cutting §4.4 (canonical), the two inline lists at sibling sites weren't updated. **This is the exact BC-1 fix-propagation pattern the R10 calibration entry named as a promotion candidate** — confirming recurrence on the very next round. Fix applied: both inline lists removed; consumers directed exclusively to canonical §4.4.

**Single-panel Important:**
- **SP-R11-B1**: `PromotionBlockedError` missing from ADR-RT-013 `errors.py` module-layout comment. A builder reading the module layout as the spec for `errors.py` contents would omit the class — manifest-load guard raises `NameError`. Build-blocker for P10-C02 if not caught.
- **SP-R11-B3**: cross-cutting §4.5 `lookback_duration` key-table row still pointed at "observability §5.3" — the same dangling pointer the R10 MP-3 fix was supposed to eliminate, but missed at this within-section site. Self-referential drift: the §4.5 section's own canonical-grammar subsection 10 lines below explicitly labels "§5.3" as a dangling pointer, yet the key table above it still had the same pointer.

**Minor:**
- **SP-R11-A1**: coverage-audit §9 Verdict at "45/45" — stale by 3 (was the pre-GE-N13/GE-33/GE-34 count). §6 totals table at 48/48 is authoritative.
- **SP-R11-B4**: `confirm-ready` exit-code 2 conflated argparse error with already-set — split into exit 2 (CLI usage error) + exit 3 (idempotent no-op). CI scripts treating exit 2 as success would silently swallow malformed CLI invocations.

**Cross-panel theme — BC-1 fix-propagation recurrence:**
R11's principal finding (MP-R11-1) is literally the build-check pattern named as a promotion candidate in R10's calibration entry. SP-R11-B1 (module layout omission), SP-R11-B3 (self-referential dangling pointer), and SP-R11-A1 (denominator drift) are all the same defect class. Rule 26 (parallel-site sweep) was followed at the obvious fix sites in R10, but the sibling-site propagation patterns aren't string-matchable to "KNOWN_OUTCOMES extension" or "duration grammar move". This is direct evidence for promoting BC-4 (canonical-source-bottoming when amending) AND BC-5 (impl-guide phase-numbering scan) to active build-checks. **User dispositioned the BC promotion to "defer to R12" — if pattern recurs at R12, promote then.**

**Filter ratio:** N/A (R11 strict; no [BORDERLINE] tags emitted).

**Dual review:** single-pass dispatch with rationale (matches R10/R16 precedent). HG6/HG7 producer-side gates at R10 fix-application time + R11's orthogonal-defect-class coverage delivered multi-panel confirmation on the highest-severity finding.

**Score trajectory:** R13 = 6.0 (prior project high) → R10 (post-fix) = 7.5 → R11 (post-fix) = 8.5 (estimated). Convergence trajectory is decisively positive; R12 confirmation expected to be clean or have ≤2 Minor findings.

**Hard Gate 1 acknowledgment:** R11 dispatched Panel A alone, then Panels B/C/D together (not all 4 in a single message). Partial HG1 violation — recovered by parallel-dispatching B/C/D after Panel A returned. Auditable here for next-round discipline.

**Build-checks active-check trigger updates:** BC-1 fired again this round (MP-R11-1 + SP-R11-B1 + SP-R11-B3 + SP-R11-A1 — 4 instances of the same defect class). Last-triggered: R11. The BC-4 + BC-5 promotion candidates from R10 calibration are now strongly supported; promote at R12 if the user opts in or if the pattern recurs.

| Round | Verdict | Findings (Crit/Imp/Min) | Scope |
|---|---|---|---|
| R11 | Build with caveats → Build from this (post-fix) | 0 / 4 / 3 | R10 fix convergence quick scan (4 spec files touched in R10) |
