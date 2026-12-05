"""`tool-sequence` built-in predicate (rule-authoring §4.1, ADR-RA-005).

Asserts that an invocation of `after_tool` (optionally constrained by
`after_arg_match.path_regex` against the tool's args) is followed within
`within_next_n_calls` by an invocation of `expected_tool` (optionally
constrained by `expected_command_match.command_regex`).

Stateless per fire (ADR-RT-001). The audit log IS the scoreboard: the
predicate consults `audit.query.iter_records` for prior records and
walks them deterministically. No in-process state crosses fires.

Pass semantics:
- `pass_kind="active"` when at least one after-tool match exists AND its
  window contains a satisfying follow-up.
- `pass_kind="vacuous"` when NO after-tool match exists in the (filtered)
  audit log — the rule trivially holds. Downstream observability
  partitions vacuous-pass from active-pass (GE-25).
- `passed=False` on the FIRST after-tool match whose window lacks a
  satisfying follow-up (deterministic; the diagnostic value of one
  named site beats a cumulative count — Brooks).

`context.args` population was closed by P4-C01b (`build_full_audit_record`
now seeds context with `dict(event.args)`). Historical records on
pre-P4-C01b audit logs may lack the `args` field — the predicate still
degrades safely (records without a path-shaped arg are treated as
non-matching) rather than crash. The 4 KB context cap referenced in
observability §5.1 is NOT yet enforced; truncation lands in a separate
forward chunk.

Per ADR-RA-006 + ADR-CC-006 + ADR-RT-015: input validation is
schema-derived. The module-level ``SCHEMA`` constant declares the
accepted keys + per-axis constraints; ``_shared.validate_config`` and
``_shared.reguard`` both derive from the same axis tuple, so the
ADR-CC-006 contract symmetry between manifest-load rejection and
evaluate-time defensive re-guard holds by construction (Fowler:
refactor away the need for the discipline check). Cross-axis
constraints (``expected_command_match`` requires ``expected_tool``;
``within_next_n_calls`` must be a non-bool int ≥ 1) layer on top of the
schema delegate in this module's ``validate_config``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.audit import query as _audit_query
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, PredicateSchema


#: Declarative config-validation contract (ADR-RT-015). Each axis maps
#: to exactly one ConfigError-raising site in both validate_config and
#: evaluate's defensive re-guard, by construction (no author discipline
#: required). See ``_shared._dispatch_axis`` for per-kind semantics.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type="tool-sequence",
    required_keys=frozenset({"after_tool", "within_next_n_calls"}),
    optional_keys=frozenset(
        {"expected_tool", "after_arg_match", "expected_command_match"}
    ),
    axes=(
        Axis(field_name="after_tool", constraint_kind="required", sub_key=None),
        Axis(field_name="after_tool", constraint_kind="tool", sub_key=None),
        Axis(
            field_name="within_next_n_calls",
            constraint_kind="required",
            sub_key=None,
        ),
        # P4-C01e-prep backfill: the P4-C01d I-3 imperative guard moves
        # into the schema via the new int-positive constraint_kind.
        # ADR-CC-006 symmetry now holds by construction for this axis;
        # the evaluate-top imperative re-guard is no longer needed.
        Axis(
            field_name="within_next_n_calls",
            constraint_kind="int-positive",
            sub_key=None,
        ),
        Axis(field_name="expected_tool", constraint_kind="tool", sub_key=None),
        Axis(
            field_name="after_arg_match",
            constraint_kind="match-block",
            sub_key="path_regex",
        ),
        Axis(
            field_name="after_arg_match",
            constraint_kind="regex",
            sub_key="path_regex",
        ),
        Axis(
            field_name="expected_command_match",
            constraint_kind="match-block",
            sub_key="command_regex",
        ),
        Axis(
            field_name="expected_command_match",
            constraint_kind="regex",
            sub_key="command_regex",
        ),
    ),
)


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive guard — raises ConfigError on missing required keys
    # AND on optional keys whose shape is invalid, even when a caller
    # bypassed validate_config (ADR-CC-006 contract symmetry, encoded
    # mechanically via _shared.reguard + SCHEMA per ADR-RT-015).
    # P4-C01e-prep backfill: the P4-C01d I-3 int-positive guard now
    # lives in the schema's "int-positive" axis on within_next_n_calls;
    # the evaluate-top imperative duplicate is gone, replaced by
    # symmetry-by-construction through reguard.
    _shared.reguard(config, schema=SCHEMA)

    after_tool: str = config["after_tool"]
    window: int = config["within_next_n_calls"]
    expected_tool: str | None = config.get("expected_tool")

    # Compile regexes once. Hunt & Thomas: don't redo work per record.
    after_arg_re = _shared.compile_match(
        config.get("after_arg_match"),
        regex_key="path_regex",
        field_name="after_arg_match",
        predicate_type="tool-sequence",
    )
    expected_cmd_re = _shared.compile_match(
        config.get("expected_command_match"),
        regex_key="command_regex",
        field_name="expected_command_match",
        predicate_type="tool-sequence",
    )

    # Materialise the session's record list once. iter_records is one-pass;
    # we need positional access (look forward from each after-tool hit).
    # acquire_lock=False per the prompt's lock-hold rationale: the runtime
    # sequences predicate-eval inside the writer's already-held window.
    records: list[dict[str, Any]] = list(
        _audit_query.iter_records(
            event.audit_path,
            session_id=event.session_id,
        )
    )

    # Audit records emitted on the observability path (P3-C07 fire CLI)
    # carry PreToolUse events only — Claude Code's hook surface raises
    # PreToolUse for every dispatch and the framework wires `fire` to that
    # matcher. PostToolUse handling lands when a separate Post matcher is
    # wired (P7-C01). Treating only PreToolUse symmetrically on both sides
    # of the sequence keeps after_tool / expected_tool semantics consistent.
    after_event_pre = f"PreToolUse:{after_tool}"
    expected_event_pre = (
        f"PreToolUse:{expected_tool}" if expected_tool is not None else None
    )

    after_matches_seen = 0
    first_unsatisfied_session_record_index: int | None = None

    for i, rec in enumerate(records):
        rec_event = rec.get("event")
        if rec_event != after_event_pre:
            continue
        if after_arg_re is not None and not _shared.args_match_path(rec, after_arg_re):
            continue

        after_matches_seen += 1
        window_slice = records[i + 1 : i + 1 + window]
        if _window_satisfied(window_slice, expected_event_pre, expected_cmd_re):
            continue
        # Unsatisfied — record the site and bail. Brooks: one named
        # site is more diagnostic than a cumulative count. The index
        # is the position within the SESSION-SCOPED record list
        # returned by iter_records, not a global call number.
        first_unsatisfied_session_record_index = i
        break

    context: dict[str, Any] = {
        "after_tool": after_tool,
        "expected_tool": expected_tool,
        "within_next_n_calls": window,
        "after_matches_seen": after_matches_seen,
        "first_unsatisfied_session_record_index": (
            first_unsatisfied_session_record_index
        ),
    }

    if first_unsatisfied_session_record_index is not None:
        reason = (
            f"after {after_tool} match at session record index "
            f"{first_unsatisfied_session_record_index}, "
            f"expected {expected_tool or '<any tool>'} "
            f"within {window} records — not observed"
        )
        return PredicateResult(passed=False, reason=reason, context=context)

    if after_matches_seen == 0:
        # Nothing to follow — vacuously true.
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="vacuous"
        )

    return PredicateResult(passed=True, reason="", context=context)


def validate_config(config: Mapping[str, Any]) -> None:
    # Schema-derived perimeter: required keys, unknown keys, per-axis
    # validation of tool strings / match blocks / regexes / int-positive
    # window. ADR-CC-006 symmetry with evaluate's reguard is mechanical
    # (both derive from SCHEMA via _shared). P4-C01e-prep backfill
    # absorbed the int-not-bool + ≥1 check into the schema's
    # "int-positive" axis on within_next_n_calls.
    _shared.validate_config(config, schema=SCHEMA)

    # Cross-axis constraint: the schema mechanism's cross_axes covers
    # must-differ + xor-one-of; the "expected_command_match requires
    # expected_tool" relation is a conditional-required pattern (X
    # requires Y if Z is present), which does not fit those kinds.
    # Keep imperative until a future schema extension adds a
    # "conditional-required" cross-axis kind.

    # R1 I-1: an `expected_command_match` filter without an `expected_tool`
    # would silently apply the command regex across every tool — rule
    # authors writing a Bash-specific command regex would think they were
    # filtering Bash and instead match anywhere. Require the explicit
    # tool when the filter is specified (McConnell: cover every schema axis).
    if "expected_command_match" in config and "expected_tool" not in config:
        raise ConfigError(
            predicate_type="tool-sequence",
            field_name="expected_tool",
            reason="required when 'expected_command_match' is set",
        )


# --- Helpers ---------------------------------------------------------


def _window_satisfied(
    records: list[dict[str, Any]],
    expected_event_pre: str | None,
    expected_cmd_re: Any,  # re.Pattern[str] | None — kept imperative for scan logic
) -> bool:
    """True iff at least one record in the window matches the expected
    tool and (if configured) command regex.

    When `expected_event_pre is None`, ANY tool invocation in the window
    counts as satisfying — the rule has only asserted that SOMETHING
    follow. The command-regex filter is still applied if configured."""
    for rec in records:
        rec_event = rec.get("event")
        if not isinstance(rec_event, str):
            continue
        if expected_event_pre is not None and rec_event != expected_event_pre:
            continue
        if expected_cmd_re is None:
            return True
        # Command-regex requires args.command (Bash shape per host adapter).
        context = rec.get("context")
        if not isinstance(context, Mapping):
            continue
        args = context.get("args")
        if not isinstance(args, Mapping):
            continue
        command = args.get("command")
        if isinstance(command, str) and expected_cmd_re.search(command):
            return True
    return False
