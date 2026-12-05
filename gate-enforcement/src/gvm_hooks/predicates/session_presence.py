"""`session-presence` built-in predicate (hook-integration ADR-401).

Asserts that within a single session, at least one anchor record
(invocation of `anchor_tool`, optionally constrained by
`anchor_arg_match.path_regex`) is accompanied by at least one
expected record (invocation of `expected_tool`, optionally constrained
by `expected_command_match.command_regex`). The two scans are
independent — the expected record may precede the anchor — because
session-level co-presence is what the rule asserts, not temporal
ordering. For ordered semantics, `tool-sequence` is the right
predicate.

Stateless per fire (ADR-RT-001). The audit log IS the scoreboard:
the predicate consults `audit.query.iter_records` for prior records
and tallies them. No in-process state crosses fires.

Pass semantics:
- `pass_kind="active"` — at least one anchor match AND at least one
  expected match within the session.
- `pass_kind="vacuous"` — no anchor matches in the session (rule
  trivially holds; GE-25 partitions vacuous-pass from active-pass).
- `passed=False` — at least one anchor match BUT no expected match
  within the session.

Per ADR-RA-006 + ADR-CC-006 + ADR-RT-015: input validation is
schema-derived. The module-level ``SCHEMA`` constant declares the
accepted keys + per-axis constraints; ``_shared.validate_config`` and
``_shared.reguard`` both derive from the same axis tuple, so the
ADR-CC-006 contract symmetry between manifest-load rejection and
evaluate-time defensive re-guard holds by construction (Fowler:
refactor away the need for the discipline check). No cross-axis
constraints — all 8 axes fit the schema's 4 constraint_kinds cleanly.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.audit import query as _audit_query
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, PredicateSchema


#: Declarative config-validation contract (ADR-RT-015). Eight axes:
#: anchor_tool + expected_tool each get a required-presence axis + a
#: tool-membership axis; the two match blocks each get a shape axis +
#: a regex-compilability axis. ADR-CC-006 symmetry between
#: validate_config and evaluate's reguard holds by construction.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type="session-presence",
    required_keys=frozenset({"anchor_tool", "expected_tool"}),
    optional_keys=frozenset({"anchor_arg_match", "expected_command_match"}),
    axes=(
        Axis(field_name="anchor_tool", constraint_kind="required", sub_key=None),
        Axis(field_name="anchor_tool", constraint_kind="tool", sub_key=None),
        Axis(field_name="expected_tool", constraint_kind="required", sub_key=None),
        Axis(field_name="expected_tool", constraint_kind="tool", sub_key=None),
        Axis(
            field_name="anchor_arg_match",
            constraint_kind="match-block",
            sub_key="path_regex",
        ),
        Axis(
            field_name="anchor_arg_match",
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
    # Defensive re-guard — raises ConfigError on missing required keys
    # AND on optional keys whose shape/regex is invalid, even when a
    # caller bypassed validate_config (ADR-CC-006 contract symmetry,
    # encoded mechanically via _shared.reguard + SCHEMA per ADR-RT-015).
    # No cross-axis constraints to mirror on top of reguard — all 8
    # axes fit the schema cleanly.
    _shared.reguard(config, schema=SCHEMA)

    anchor_tool: str = config["anchor_tool"]
    expected_tool: str = config["expected_tool"]

    anchor_arg_re = _shared.compile_match(
        config.get("anchor_arg_match"),
        regex_key="path_regex",
        field_name="anchor_arg_match",
        predicate_type="session-presence",
    )
    expected_cmd_re = _shared.compile_match(
        config.get("expected_command_match"),
        regex_key="command_regex",
        field_name="expected_command_match",
        predicate_type="session-presence",
    )

    # iter_records is called without acquire_lock=True: the runtime sequences
    # predicate-eval inside the writer's already-held window, so this read
    # does not need its own lock acquisition (mirrors tool_sequence per
    # ADR-RT-001 lock-hold rationale).
    records: list[dict[str, Any]] = list(
        _audit_query.iter_records(
            event.audit_path,
            session_id=event.session_id,
        )
    )

    anchor_event_pre = f"PreToolUse:{anchor_tool}"
    expected_event_pre = f"PreToolUse:{expected_tool}"

    # Two independent scans — order does not matter.
    anchor_matches_seen = 0
    first_anchor_session_record_index: int | None = None
    expected_matches_seen = 0

    for i, rec in enumerate(records):
        rec_event = rec.get("event")
        if rec_event == anchor_event_pre and _record_matches_anchor(
            rec, anchor_arg_re
        ):
            anchor_matches_seen += 1
            if first_anchor_session_record_index is None:
                first_anchor_session_record_index = i
        if rec_event == expected_event_pre and _record_matches_expected(
            rec, expected_cmd_re
        ):
            expected_matches_seen += 1

    context: dict[str, Any] = {
        "anchor_tool": anchor_tool,
        "expected_tool": expected_tool,
        "anchor_matches_seen": anchor_matches_seen,
        "expected_matches_seen": expected_matches_seen,
        "first_anchor_session_record_index": first_anchor_session_record_index,
    }

    if anchor_matches_seen == 0:
        # Nothing to enforce — vacuously true.
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="vacuous"
        )

    if expected_matches_seen == 0:
        # Reason string distinguishes filtered-expected from any-expected so
        # the practitioner sees a coherent diagnostic.
        if expected_cmd_re is not None:
            filter_clause = f" matching {expected_cmd_re.pattern!r}"
        else:
            filter_clause = ""
        reason = (
            f"anchor {anchor_tool} match observed at session record index "
            f"{first_anchor_session_record_index}, "
            f"but no {expected_tool} invocation{filter_clause} "
            f"occurred in the session"
        )
        return PredicateResult(passed=False, reason=reason, context=context)

    return PredicateResult(
        passed=True, reason="", context=context, pass_kind="active"
    )


def validate_config(config: Mapping[str, Any]) -> None:
    # Schema-derived perimeter covers all 8 axes (required keys,
    # unknown keys, tool-membership, match-block shape, regex
    # compilability). ADR-CC-006 symmetry with evaluate's reguard is
    # mechanical (both derive from SCHEMA via _shared). No cross-axis
    # constraints to layer on top.
    _shared.validate_config(config, schema=SCHEMA)


# --- Helpers ---------------------------------------------------------


def _record_matches_anchor(
    record: Mapping[str, Any],
    path_re: Any,  # re.Pattern[str] | None — duck-typed for clarity
) -> bool:
    """True iff record matches the anchor filter.

    If `path_re` is None (no anchor_arg_match configured), any record
    of the anchor_tool kind matches. Otherwise delegates to
    `_shared.args_match_path` for the canonical path-arg search.
    """
    if path_re is None:
        return True
    return _shared.args_match_path(record, path_re)


def _record_matches_expected(
    record: Mapping[str, Any],
    command_re: Any,  # re.Pattern[str] | None
) -> bool:
    """True iff record matches the expected filter.

    If `command_re` is None, any record of the expected_tool kind
    matches. Otherwise the record's context.args.command must be a
    string that `command_re.search` matches. This is Bash-shape
    specific (per host adapter); `_shared.args_match_path` searches
    path-shaped keys, not command keys.
    """
    if command_re is None:
        return True
    context = record.get("context")
    if not isinstance(context, Mapping):
        return False
    args = context.get("args")
    if not isinstance(args, Mapping):
        return False
    command = args.get("command")
    return isinstance(command, str) and bool(command_re.search(command))
