"""Pure-data entry for the LLM-actor visibility surface — P10-C01 (Slice J).

Implements `visibility.collect(now) -> VisibilityPayload` per observability
ADR-OB-006 / §5.5. Reads the audit log for in-window `warn` / `block` / `error`
records and projects them into a frozen `VisibilityPayload` for the CLI emit
handler (P10-C03) to wrap into the `UserPromptSubmit` `additionalContext`
envelope.

**Side-effect-free.** Per §5.5: the audit-record write for `visibility-emitted`
/ `visibility-empty` outcomes is owned by the CLI emit handler in P10-C03; this
function returns pure data only. (ADR-RT-016 line 705's "collect before exit"
phrasing describes the umbrella collect-then-emit flow.)

**Fail-open.** Per ADR-RT-001: `OSError`, `AuditLockError`, and `ConfigError`
caught at the boundary; one-line stderr diagnostic; empty payload returned. The
visibility hook NEVER breaks Claude Code.

Coverage: GE-33 (LLM-actor visibility surface) — partial; CLI surface + audit
write live in P10-C03.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from gvm_hooks._paths import default_audit_path, default_config_path
from gvm_hooks.audit.query import iter_records
from gvm_hooks.config import load_config
from gvm_hooks.errors import AuditLockError, ConfigError
from gvm_hooks.observability.status import _parse_duration, _since_ts


__all__ = [
    "VisibilityPayload",
    "VisibilityRow",
    "collect",
]


# Default lookback when [visibility].lookback_duration is absent from config.
_DEFAULT_LOOKBACK = "1h"

# Internal row cap — same magnitude as audit_query's default. The cap protects
# the LLM's context budget; surfacing >50 simultaneous warn/block/error events
# would drown the actor in noise even if every row were genuinely actionable.
_ROW_CAP = 50

# Outcomes the visibility surface projects. KNOWN_OUTCOMES carries more values;
# the LLM actor only needs to see adverse outcomes (warn/block/error). Pass-
# through and runtime-classification outcomes don't change agent behaviour.
_SURFACED_OUTCOMES: frozenset[str] = frozenset({"warn", "block", "error"})


@dataclass(frozen=True)
class VisibilityRow:
    """Projection of `AuditRecord` to the fields the LLM actor needs to act on.

    Drops fields that bloat the prompt without informing decisions
    (`latency_ms`, `runtime_version`, `context`, `predicate_context`,
    `monotonic_ns`). Field shape per observability §5.5.
    """

    ts: str
    session_id: str
    skill_id: str | None
    rule_name: str | None
    outcome: str
    reason: str


@dataclass(frozen=True)
class VisibilityPayload:
    """Frozen result of `visibility.collect`.

    `total_matched` is the count BEFORE the row cap is applied; `truncated`
    is True iff `total_matched > len(rows)`. Empty `rows` tuple signals the
    CLI emit handler to inject no `additionalContext`.
    """

    lookback_duration: str
    rows: tuple[VisibilityRow, ...]
    truncated: bool
    total_matched: int


def collect(
    *,
    now: datetime | None = None,
    audit_path: Path | None = None,
    config_path: Path | None = None,
) -> VisibilityPayload:
    """Project recent adverse audit records into a `VisibilityPayload`.

    Args:
        now: Override for `datetime.now(timezone.utc)` (deterministic tests).
            Must be timezone-aware UTC when provided.
        audit_path: Override for `_paths.default_audit_path()` (testability).
        config_path: Override for `_paths.default_config_path()` (testability).

    Returns:
        A frozen `VisibilityPayload`. Empty on any of: missing audit file,
        empty in-window matches, fail-open exception path.

    Raises:
        Nothing. This is a fail-open boundary (ADR-RT-001) — every error is
        logged one-line to stderr and the function returns an empty payload.
        A naive (non-timezone-aware) `now` is treated as fail-open: stderr
        diagnostic + empty payload (rather than propagating ValueError into
        the visibility hook).
    """
    resolved_config = config_path if config_path is not None else default_config_path()
    resolved_audit = audit_path if audit_path is not None else default_audit_path()

    lookback = _DEFAULT_LOOKBACK
    try:
        cfg = load_config(resolved_config)
        configured = cfg.visibility.get("lookback_duration")
        if isinstance(configured, str) and configured:
            lookback = configured
    except (ConfigError, OSError) as exc:
        # OSError covers FileNotFoundError (config absent on fresh installs)
        # and any other filesystem fault. ConfigError covers malformed
        # `[visibility].lookback_duration` (config.py::_validate_visibility
        # enforces the canonical duration grammar at load time per
        # cross-cutting §4.5). Fail-open in every case.
        _log_fail_open("config", exc)
        return _empty_payload(lookback)

    # `lookback` is now guaranteed to match the canonical grammar: either
    # the validated config value, or the `_DEFAULT_LOOKBACK = "1h"` constant.
    # `_parse_duration` cannot raise here — the upstream config validator
    # provides the invariant. No fail-open branch needed.
    seconds = _parse_duration(lookback)

    now_dt = now if now is not None else datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        _log_fail_open("now", "must be timezone-aware UTC")
        return _empty_payload(lookback)

    since_ts = _since_ts(now_dt, seconds)

    rows: list[VisibilityRow] = []
    total_matched = 0
    try:
        for record in iter_records(
            resolved_audit,
            acquire_lock=False,
            since_ts=since_ts,
        ):
            outcome = record.get("outcome")
            if not isinstance(outcome, str) or outcome not in _SURFACED_OUTCOMES:
                continue
            total_matched += 1
            if len(rows) < _ROW_CAP:
                rows.append(_project(record))
    except (OSError, AuditLockError) as exc:
        _log_fail_open("audit", exc)
        return _empty_payload(lookback)

    return VisibilityPayload(
        lookback_duration=lookback,
        rows=tuple(rows),
        truncated=total_matched > len(rows),
        total_matched=total_matched,
    )


def _project(record: Mapping[str, Any]) -> VisibilityRow:
    """Project a raw audit-record dict to a `VisibilityRow`.

    Defensive against missing keys — the v1 `iter_records` yield shape is
    `dict[str, Any]` per ADR-OB-002 §5.2; consumers MUST tolerate missing-key
    forms until P6-C07 swaps in the typed `AuditRecord` surface. Missing
    required string keys fall back to empty strings; missing nullable keys
    fall back to `None`.
    """
    return VisibilityRow(
        ts=_str_or_empty(record.get("ts")),
        session_id=_str_or_empty(record.get("session_id")),
        skill_id=_str_or_none(record.get("skill_id")),
        rule_name=_str_or_none(record.get("rule_name")),
        outcome=_str_or_empty(record.get("outcome")),
        reason=_str_or_empty(record.get("reason")),
    )


def _str_or_empty(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _empty_payload(lookback: str) -> VisibilityPayload:
    return VisibilityPayload(
        lookback_duration=lookback,
        rows=(),
        truncated=False,
        total_matched=0,
    )


def _log_fail_open(source: str, detail: Any) -> None:
    """Single-line stderr diagnostic per ADR-RT-001 fail-open posture."""
    print(
        f"gvm-hooks visibility: fail-open ({source}): {detail}",
        file=sys.stderr,
    )
