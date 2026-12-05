---
schema_version: 1
---

# Requirements Health Report — Gate Enforcement Framework

Date: 2026-05-13. Source: `requirements/requirements.md` (38 requirements: 27 Must, 8 Should, 1 Could).

## Summary

Most requirements are concretely testable. Six issues surfaced — three weak fit-criteria, two missing-coverage gaps that should become new requirements, one ambiguity in the predicate library scope. No inconsistencies between requirements. No implementation-detail-as-requirement violations beyond intentional ones (GE-7's eight named predicate types is the contract, not an implementation choice).

## Issues

### Weak fit-criteria (3)

**H-1 — GE-17 "human-readable, hand-editable" lacks fit criterion.** Suggested criteria: (a) parseable with Python stdlib only — no third-party schema parser required; (b) any reviewer can edit a manifest in `vim` or `code` without a generator; (c) `git diff` of a manifest change is human-readable (no binary blobs, no auto-reformatting churn). Without these, "human-readable" is unfalsifiable.

**H-2 — GE-27 "drift signals" heuristic is undefined.** The requirement says "a rule that fires consistently then stops firing" and "violation rate rises across consecutive runs". Both need numeric thresholds: how many consecutive runs without firing = "stopped"? What rate change = "rises"? Without thresholds the script can't decide.

**H-3 — GE-N5 "thin host-adapter" is subjective.** Proposed fit criterion: every Claude-Code-specific symbol (hook event payload field names, hook registration syntax) appears in a single module; no other module imports anything Claude-Code-specific. Verifiable by `grep`.

### Missing coverage (2 — should become new requirements)

**H-4 — Audit log corruption / missing file.** No requirement covers what happens if `~/.claude/gvm/hook-audit.jsonl` is missing, truncated, or contains malformed JSONL when the runtime tries to append. Given the no-fail / compounding posture, this is load-bearing — the audit log being corrupted means GE-13 (exit assertions querying audit state) silently fails. Suggested new requirement: GE-32 (Must) — runtime detects corrupted audit log on append, refuses to append-blind, surfaces to user.

**H-5 — Concurrency.** No requirement covers two skill runs executing simultaneously (two terminals, two Claude Code sessions) writing to the same audit log. Append-only JSONL with line-buffered writes mostly handles this, but "mostly" is not a no-fail guarantee. Suggested new requirement: GE-33 (Must) — audit-log writes are atomic at line granularity; concurrent writes do not interleave within a line.

### Predicate library scope ambiguity (1)

**H-6 — GE-7 enumerates eight predicate types as if exhaustive.** The wording is "shall provide a library of reusable predicate types covering the common rule patterns identified in the impact-map: [eight names]". Reading this strictly, no other predicate types are required. But the rule-bearing-file enumeration in GE-14 is non-exhaustive ("non-exhaustively") — the predicate library probably should be too, with the eight named as the floor. Recommend reword: "...covering at minimum the common rule patterns..." plus an extension path (which GE-10's custom predicates already provides).

## Acknowledged from prior runs

None — first run.
