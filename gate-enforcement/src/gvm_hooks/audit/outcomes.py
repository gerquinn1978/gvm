"""Canonical audit-record outcome enum + field-name set — single source of truth.

Per cross-cutting §4.4 (KNOWN_OUTCOMES) and observability §5.1 (the 15
audit-record fields). Every consumer MUST import these symbols rather than
re-declare values. The sets are `frozenset[str]` so they are hashable,
immutable, and cheap to import. Wire format for outcomes is kebab-case
lowercase.

Code-review I-10: `AUDIT_RECORD_FIELDS` was previously inlined as
`_EXPECTED_KEYS` in two test files; centralising here removes the
single-source-contract drift risk.
"""

KNOWN_OUTCOMES: frozenset[str] = frozenset(
    {
        "pass",
        "block",
        "warn",
        "error",
        "outside-enabled-roots",
        "explicitly-no-rules",
        "registered-no-match",
        "tail-check-pass",
        "tail-check-fail",
        "tail-check-not-yet-run",
        "proceeding-with-stale-upstream",
        # P7-C10c (cross-skill-contracts ADR-CS-007, GE-36) — a registry
        # PRODUCER skill emits this once per session at its first hook fire as a
        # liveness signal. Informational + exit-0 (never blocks the fire); the
        # consumer's polling-wait reads its presence to distinguish a producer
        # that is merely mid-session (extend the wait) from one that is absent
        # (first-run tolerance). Carries predicate_context.producer_session_started.
        "producer-session-started",
        # Slice J — visibility hook (ADR-OB-006 + ADR-RT-016).
        # Preserves ADR-RT-011 "one audit record per UserPromptSubmit fire"
        # invariant: `visibility-emitted` when rows present (additionalContext
        # injected); `visibility-empty` when not.
        "visibility-emitted",
        "visibility-empty",
        # Slice K (ADR-RT-018 §5, P41-C02) — a global rule whose `name`
        # collides with a per-skill rule is SUPPRESSED (per-skill wins,
        # most-specific-wins); the suppression emits ONE audited record with
        # this outcome instead of an evaluation record (never silently
        # shadowed). Exit-0: the per-skill rule of the same name still
        # evaluates and carries enforcement.
        "global-rule-overridden",
        # Slice K (ADR-RT-018 §4, P41-C03) — the framework-shipped default
        # global.rules.toml is absent (operator deleted it). Audited + a
        # first-seen-per-cwd-root stderr warning (ADR-RT-008c seen-set
        # pattern), NOT a silent allow: per-skill enforcement is unaffected
        # and the fire proceeds (exit-0) because absence is operator-caused
        # and recorded, not silently ignored. The shipped default (this
        # chunk) is what makes absence meaningful — before it existed, absence
        # was the universal benign state (C01).
        "global-manifest-absent",
    }
)


# 15 canonical audit-record fields per observability \u00a75.1. Tests +
# `_audit_record.py` MUST import this rather than redeclare \u2014 a drift
# between two declarations would silently mask schema bugs.
AUDIT_RECORD_FIELDS: frozenset[str] = frozenset(
    {
        "v",
        "ts",
        "monotonic_ns",
        "session_id",
        "skill_id",
        "rule_name",
        "event",
        "outcome",
        "reason",
        "context",
        "predicate_context",
        "latency_ms",
        "runtime_version",
        "failure_mode",
        "pass_kind",
    }
)


# verify_tail step 7 — the integrity-load-bearing trio every audit-record
# line MUST carry. A subset of AUDIT_RECORD_FIELDS, ordered (tuple, not
# set) because verify_tail's discriminator emits "shape:missing-<field>"
# for the FIRST missing field in iteration order (P3-C06 R11 A-2).
# Declared here rather than in audit/writer.py so the spec contract
# (ADR-RT-006 step 7) lives in the single-source enums module alongside
# AUDIT_RECORD_FIELDS and KNOWN_OUTCOMES.
REQUIRED_TAIL_FIELDS: tuple[str, ...] = ("v", "ts", "outcome")
assert set(REQUIRED_TAIL_FIELDS) <= AUDIT_RECORD_FIELDS, (
    f"REQUIRED_TAIL_FIELDS drift: {set(REQUIRED_TAIL_FIELDS) - AUDIT_RECORD_FIELDS} "
    f"not in AUDIT_RECORD_FIELDS (single-source-contract violation)"
)


def is_known_outcome(value: str) -> bool:
    return value in KNOWN_OUTCOMES
