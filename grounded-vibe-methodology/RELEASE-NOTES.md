# v3.0.0 — 2026-07-04

A major release on two fronts: the methodology tightens (design review is now a required, blocking phase), and the gate-enforcement hooks framework — mechanical rule enforcement underneath the skills — ships as a working, cross-platform companion, including Windows support landed and reviewed this cycle.

**Why a major version:** three changes require action from existing users. `/gvm-build` now refuses to start without a cleared design review (record a waiver for the narrow exempt cases); calibration files on schema v1 need the provided `gvm_migrate_calibration` migration; expert-roster files were migrated to schema v2.6.0.

## Breaking changes

- **Design review is a required, blocking phase.** `/gvm-build` Hard Gate 10 (DR-1) refuses a build whose design review is missing, unresolved on Criticals, or verdicted "Do not build". Narrow waiver via the literal handover marker `Design review waived: <reason>` (single-function, config-only, doc-only changes). Six pipeline entry points de-optionalised to match.
- **Calibration schema v2.** `reviews/calibration.md` moves to a seven-section schema with a dedicated parser/serialiser/validator. Migrate with `python -m gvm_migrate_calibration reviews/calibration.md`; the migration verifies its output and refuses false success. Legacy-consumer retirement is tracked and deferred.
- **Roster schema v2.6.0.** 33 expert reference files + 3 indexes migrated (structural, cross-file, collision, and citation-resolution checks now validated mechanically). `_roster_migrate` provides the additive transform + alias proposal + staged activation path.

## What's New

### Gate-enforcement framework (gvm_hooks) — net-new since v2.2.0

The entire framework was built in this window: an 8-stage dispatch pipeline behind Claude Code hooks that evaluates declarative rule manifests (`SKILL.rules.toml` + a global manifest) and enforces them mechanically — closing the phantom-gate / self-enforcement gap where the model policing a rule is the model that benefits from skipping it.

- **Predicate library** (all eight predicate types live): tool-sequence, session-presence, content-shape, paired-file, side-effect, parallel-dispatch, citation-extraction, triage-bypass, artefact-existence (including the panic kill-switch that halts writes), roster-validation — on a shared `PredicateSchema` mechanism (ADR-MH-04) with a predicates-lint CLI.
- **Audit trail**: append-only JSONL with fsync + lock + tail verification, typed corruption/lock errors, bounded retries (ADR-RT-007), 100 MB rotation with detached compression, streaming queries.
- **Global cross-cutting rules** (Phase 41): per-skill wins over global, audited; `init-global` bootstrap; validate/status CLI.
- **Cross-skill contracts** (GE-30/31): stage-0 contract registry load, consumer-block gate, single-use `accept-stale` override CLI, busy-producer wait-extend.
- **Coverage**: 49/49 Must-priority requirements traced (`specs/coverage-audit.md`); review cadence R1–R34 (dual calibrated+blind panels); 2,129 unit/integration tests green.

### Windows support for gvm_hooks (this cycle)

The framework previously died at import on Windows (`import fcntl`). The port replaces the POSIX-only pieces with platform strategies, reviewed as Code Review 018 / round R34 (dual 11-panel; as-found "Do not merge" with 3 Critical groups; all findings fixed test-first in-round and re-verified by four focused panels; final verdict **Merge (post-fix)**):

- Registry locking migrated onto the `_platform` abstraction; a repo-wide conformance test now forbids `fcntl`/`msvcrt` imports outside `_platform.py`.
- **Sidecar mutation locks** on Windows (`<name>.lock`) for the skill registry and override store — `msvcrt` locks are mandatory and `os.replace` fails on open handles, so the data file stays handle-free during atomic replaces (ADR-CC-004 mutation-lock strategy).
- **Copy-truncate rotation** on Windows through the writer's lock-owner fd (ADR-OB-005 step 2a); POSIX keeps the rename strategy.
- **Single-handle locked reads** everywhere (`audit/query`, `contracts`, `_global_rules` — the latter found by review, with `load_manifest` gaining a `raw=` bytes parameter); `O_BINARY` guards on all Windows-live raw `os.open` sites; bounded retry on Windows sharing violations in `atomic_write_bytes`; `AuditLockError` widened to `(GvmError, OSError)` so platform-lock diagnostics reach existing handlers.
- Notable review mechanics: the two concurrency panels returned contradictory verdicts on `FILE_SHARE_DELETE` semantics; resolved against CPython source (`Modules/_io/fileio.c`) — the blind panel was right, and two Criticals stood that a single-pass review would have shipped as "verified clean".
- Known gaps, recorded: no real-Windows CI leg yet (GE-N9 concurrency on Windows is verified by simulation + inspection only); one pre-existing flaky stress test (`test_rotation_under_contention_loses_no_records`, ~1 in 4 full-suite runs on clean HEAD) surfaced for triage, out of scope for this cycle.

### Skill and methodology changes

- **`/gvm-doc-review` Panel E — AI-Speak & Register**: mechanical literal-sweep + by-ear pass for machine-prose tics (antithesis constructions, discourse padding, hype adjectives, meta-framing), on standalone documents and the prose fields of pipeline artefacts. Panel A gains a self-consistency scan (does the document meet the standard it sets?); Panel B gains tooling-claim verification.
- **`/gvm-design-review`**: quality-attribute panels re-grounded in ISO/IEC 25010:2011 × ATAM; conditional Security panel added.
- **`/gvm-requirements`**: paired `risk-assessment.html` emitted alongside the markdown (shared rule 13).
- **`/gvm-status`**: reports the plugin version as its first line.
- **Expert rosters**: safety-engineering domain added (Shingo, Leveson); discovery persistence unified through `_roster_add`; `add_expert_cli`; self-scoring language narrowed to avoid overstating the methodology's own rigour.

## Fixes

- Windows port fixes as above (Code Review 018/R34: 3 Critical, 9 Important, 6 Minor — all fixed and re-verified in-round).
- `gvm_migrate_calibration` hardened to verify output and refuse false success.
- Williams *Style* edition year and *Lessons Learned* year corrected in rosters.
- Stray `skills/code-review/` output artefact removed from the plugin tree.

## Known Issues

- Pre-existing flaky stress test under cross-test contention (see above) — pending triage.
- Spec HTML companions for the three amended gate-enforcement specs are pending regeneration (changelog rows note this).
- No Windows CI leg; a real-Windows smoke run of `python -m gvm_hooks status` + one hook fire is the outstanding verification step.
- Deprecated arg-match/lint key renames carry soft-compat aliases (warn, not fail) — not breaking by design.

## Quality Summary

- Code review: **Merge (post-fix)** — code-review-018 (R34, dual calibrated+blind, 11 panels), all findings closed in-round.
- Design review: **Build with caveats** — design-review-012 (most recent).
- Build verification: **Demo-ready (operator) · Ship-ready (mechanical)** — test-006. Operator cap reflects material risks (no external users, Windows untested on real hardware, bus-factor 1), unchanged this cycle except Windows portability moving from "untested/broken" to "ported, simulation-verified".
- Test status: 2,129 unit/integration passing (11 skipped), 5 stress passing (1 pre-existing flake surfaced), ruff clean, mypy unchanged (7 pre-existing errors in untouched files).

---

*Developed using the Grounded Vibe Methodology*
