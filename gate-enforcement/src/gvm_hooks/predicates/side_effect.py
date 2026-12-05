"""`side-effect` built-in predicate (rule-authoring §4.2, ADR-RA-005,
DR4-C15 stateless-compatible redesign).

Fires on ``PostToolUse:<after_tool>`` and decides pass/fail from
PostToolUse-time observations alone — no "before" snapshot needed. The
predicate is stateless per fire (ADR-RT-001); decisions are derived
from filesystem state (``os.stat``) and ``event.session_start_ts``.

Semantics:

- ``expected_change="created"`` — target path exists AND its
  ``os.stat().st_ctime`` is within ``within_seconds`` of
  ``event.session_start_ts``.
- ``expected_change="modified"`` — target path exists AND its
  ``os.stat().st_mtime`` falls in the closed window
  ``[session_start, session_start + within_seconds]``. Unidirectional
  (positive delta only) — mtime cannot legitimately precede session
  start for an in-session modification.
- ``expected_change="deleted"`` — target path does NOT exist. The
  absence IS the observation; ``within_seconds`` does not apply.

Honest limitation (DR4-C15): the mtime-window check cannot detect "the
tool wrote the file then immediately reverted it". For audit-level
scrutiny that fine-grained, use a ``tail_check`` (cross-skill-contracts
ADR-CS-001) with a ``content-shape`` assertion at Stop.

Symlinks are followed (``os.stat`` default): a symlink to a freshly-
written target passes ``created``; a dangling symlink reads as
non-existent (``Path.exists()`` returns False for broken symlinks) and
therefore satisfies ``deleted`` while failing ``created`` / ``modified``.
Rule authors targeting symlinked paths should be aware that resolution
happens at predicate-fire time.

``datetime.fromisoformat`` is the only ``datetime`` call used here —
permitted by ADR-RT-008 as a pure string parser. No clock reads
(``datetime.now`` / ``time.*`` are forbidden by the import-time lint).

Schema-derived validation per ADR-RT-015 — module-level ``SCHEMA``
declares accepted keys + per-axis constraints; ``_shared.validate_config``
and ``_shared.reguard`` derive from the same axis tuple, so ADR-CC-006
contract symmetry between manifest-load rejection and evaluate-time
defensive re-guard holds by construction.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, PredicateSchema


_EXPECTED_CHANGE_CHOICES: tuple[str, ...] = ("created", "modified", "deleted")


#: Declarative config-validation contract (ADR-RT-015). All four keys
#: required; per-axis constraints exhaustively cover the rejection
#: surface so ``_shared.reguard`` in ``evaluate`` mirrors
#: ``_shared.validate_config`` by construction.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type="side-effect",
    required_keys=frozenset(
        {"after_tool", "target_path_from_arg", "expected_change", "within_seconds"}
    ),
    optional_keys=frozenset(),
    axes=(
        Axis(field_name="after_tool", constraint_kind="required", sub_key=None),
        Axis(field_name="after_tool", constraint_kind="tool", sub_key=None),
        Axis(
            field_name="target_path_from_arg",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="target_path_from_arg",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(field_name="expected_change", constraint_kind="required", sub_key=None),
        Axis(
            field_name="expected_change",
            constraint_kind="enum",
            sub_key=None,
            choices=_EXPECTED_CHANGE_CHOICES,
        ),
        Axis(field_name="within_seconds", constraint_kind="required", sub_key=None),
        Axis(
            field_name="within_seconds",
            constraint_kind="int-positive",
            sub_key=None,
        ),
    ),
)


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive re-guard — raises ConfigError on any axis violation even
    # when a caller bypassed validate_config (ADR-CC-006 contract
    # symmetry, encoded mechanically via _shared.reguard + SCHEMA per
    # ADR-RT-015).
    _shared.reguard(config, schema=SCHEMA)

    target_arg: str = config["target_path_from_arg"]
    expected_change: str = config["expected_change"]
    within_seconds: int = config["within_seconds"]

    target_path = _extract_target_path(event, target_arg)
    context: dict[str, Any] = {
        "expected_change": expected_change,
        "target_path_from_arg": target_arg,
        "target_path": str(target_path) if target_path is not None else None,
        "within_seconds": within_seconds,
    }

    if target_path is None:
        # Tool fired without the named path arg — cannot evaluate.
        # Surface a deterministic non-match (block) rather than crashing;
        # the predicate author named target_path_from_arg as load-bearing
        # config, so its absence at evaluate-time is a real signal.
        return PredicateResult(
            passed=False,
            reason=(
                f"PostToolUse event has no string-valued args[{target_arg!r}] "
                f"to evaluate side-effect against"
            ),
            context=context,
        )

    session_start_epoch = _parse_session_start_epoch(event.session_start_ts)
    context["session_start_epoch"] = session_start_epoch

    exists = target_path.exists()
    context["target_exists"] = exists

    if expected_change == "deleted":
        if not exists:
            return PredicateResult(passed=True, reason="", context=context)
        return PredicateResult(
            passed=False,
            reason=(
                f"expected_change={expected_change!r} but target "
                f"{str(target_path)!r} still exists"
            ),
            context=context,
        )

    # created / modified both require the file to exist.
    if not exists:
        return PredicateResult(
            passed=False,
            reason=(
                f"expected_change={expected_change!r} but target "
                f"{str(target_path)!r} does not exist at PostToolUse time"
            ),
            context=context,
        )

    stat = os.stat(target_path)
    context["st_ctime"] = stat.st_ctime
    context["st_mtime"] = stat.st_mtime

    if expected_change == "created":
        delta = stat.st_ctime - session_start_epoch
        context["ctime_delta_seconds"] = delta
        # "within" is bidirectional with magnitude — the spec wording
        # "within within_seconds of session_start_ts" is interpreted as
        # |delta| <= within_seconds. A file whose ctime is in the future
        # (clock skew) or just past (legitimate) is admissible up to the
        # window magnitude.
        if abs(delta) <= within_seconds:
            return PredicateResult(passed=True, reason="", context=context)
        return PredicateResult(
            passed=False,
            reason=(
                f"target {str(target_path)!r} st_ctime is {delta:.3f}s from "
                f"session_start_ts; exceeds within_seconds={within_seconds}"
            ),
            context=context,
        )

    # expected_change == "modified" — enforce the same window the SCHEMA
    # demands: mtime must fall in [session_start, session_start + within_seconds].
    # Negative delta (mtime predates session) fails; positive delta beyond
    # window fails. Unidirectional (positive-only) because mtime cannot
    # legitimately precede session start for an in-session modification.
    delta = stat.st_mtime - session_start_epoch
    context["mtime_delta_seconds"] = delta
    if 0 <= delta <= within_seconds:
        return PredicateResult(passed=True, reason="", context=context)
    if delta < 0:
        return PredicateResult(
            passed=False,
            reason=(
                f"target {str(target_path)!r} st_mtime predates session_start_ts "
                f"by {-delta:.3f}s; expected_change={expected_change!r} unsatisfied"
            ),
            context=context,
        )
    return PredicateResult(
        passed=False,
        reason=(
            f"target {str(target_path)!r} st_mtime is {delta:.3f}s after "
            f"session_start_ts; exceeds within_seconds={within_seconds}"
        ),
        context=context,
    )


def validate_config(config: Mapping[str, Any]) -> None:
    # Schema-derived validation — every rejection axis declared on
    # SCHEMA above. ADR-CC-006 symmetry with evaluate's reguard path
    # holds by construction.
    _shared.validate_config(config, schema=SCHEMA)


# --- Helpers ---------------------------------------------------------


def _extract_target_path(event: CanonicalEvent, arg_name: str) -> Path | None:
    """Return the string-valued path from ``event.args[arg_name]``,
    expanded with ``Path.expanduser()``. None if the arg is missing or
    non-string (caller decides what to do with the absence)."""
    if event.args is None:
        return None
    raw = event.args.get(arg_name)
    if not isinstance(raw, str) or raw == "":
        return None
    return Path(raw).expanduser()


def _parse_session_start_epoch(session_start_ts: str) -> float:
    """Parse the ISO-8601 UTC ``session_start_ts`` string into a POSIX
    epoch float.

    Uses ``datetime.fromisoformat`` (pure parser; permitted by
    ADR-RT-008 even though ``datetime.now`` is forbidden). Behaviour:

    - Empty string raises ``ValueError`` explicitly (caller bug).
    - Single trailing ``Z`` is stripped for Python <3.11 compatibility;
      runs of multiple ``Z`` (e.g. ``...:00ZZ``) are NOT stripped — they
      fall through to ``fromisoformat`` which will raise.
    - Naive ISO strings (no offset, no ``Z``) are interpreted as UTC.
    - Offset-aware strings keep their declared offset and are converted
      to UTC via ``astimezone`` rather than silent ``replace``.
    """
    if not session_start_ts:
        raise ValueError("session_start_ts is empty")
    if session_start_ts.endswith("Z"):
        bare = session_start_ts[:-1]
    else:
        bare = session_start_ts
    parsed = datetime.fromisoformat(bare)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.timestamp()
