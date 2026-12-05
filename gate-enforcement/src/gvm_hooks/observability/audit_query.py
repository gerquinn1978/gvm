"""Pure-data logic for the `gvm-hooks audit` subcommand — P6-C06-audit (Slice A2).

Mirrors `observability.status` shape:

    `status_handler`  (CLI surface)  ──▶  `status.main`     (pure data)
    `audit_handler`   (CLI surface)  ──▶  `audit_query.main` (pure data — this module)

`main()` parses the duration, computes the wall-clock cutoff, calls
`audit.query.iter_records` with the in-stream filters, projects each yielded
record to an `AuditQueryRow`, and caps the result at `limit` records (oldest-
to-newest stream order — caps the tail of the time-ordered window).

Per observability ADR-OB-002, `iter_records` already applies `since_ts`,
`outcome`, `skill_id`, `rule_name` filters in-stream — no post-hoc filtering
required here. The projection step exists only to (a) bound row memory by
discarding unused fields (e.g. `context`, `predicate_context`, `latency_ms`)
and (b) freeze the wire-format row shape for JSON serialisation.

Coverage: GE-26 (audit-query script — last-N-days, by-skill, trend).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from gvm_hooks._paths import default_audit_path
from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES
from gvm_hooks.audit.query import iter_records
from gvm_hooks.observability.status import _parse_duration, _since_ts


__all__ = [
    "AuditQueryRow",
    "AuditQueryReport",
    "main",
]


# Default row cap (matches observability §4.4 `audit tail`'s 50-line default).
_DEFAULT_LIMIT = 50


@dataclass(frozen=True)
class AuditQueryRow:
    """Projected audit-record summary, immutable, JSON-serialisable.

    A subset of `AuditRecord` (observability §5.1) chosen for operator-facing
    display. Fields that bloat the wire format (`context`, `predicate_context`,
    `latency_ms`, `runtime_version`, `failure_mode`, `pass_kind`) are dropped
    here; operators wanting the full record stream the raw audit log directly.
    """

    ts: str
    session_id: str
    skill_id: str | None
    rule_name: str | None
    event: str
    outcome: str
    reason: str


@dataclass(frozen=True)
class AuditQueryReport:
    """Frozen result of an `audit` query.

    `total_matched` is the count BEFORE the `limit` cap is applied; `truncated`
    is True iff `total_matched > len(rows)`. Operators reading a truncated
    report know to re-run with a tighter `--since` window or a larger `--limit`.
    """

    since: str
    filters: Mapping[str, str | None]
    rows: tuple[AuditQueryRow, ...]
    total_matched: int
    truncated: bool


def main(
    *,
    since: str = "24h",
    outcome: str | None = None,
    skill_id: str | None = None,
    rule_name: str | None = None,
    event_filter: str | None = None,
    limit: int = _DEFAULT_LIMIT,
    audit_path: Path | None = None,
    now: datetime | None = None,
) -> AuditQueryReport:
    """Query the audit log; return a frozen projection of matching records.

    Args:
        since: Duration string per the grammar (`30s` / `30m` / `24h` / `7d`).
            Default `"24h"`. Raises `ValueError` on invalid grammar.
        outcome: Optional filter against `KNOWN_OUTCOMES`. The CLI handler
            rejects unknown values before reaching `main`; the assert here is
            a defensive-programming boundary for direct programmatic callers.
        skill_id: Optional exact-match filter on `audit-record.skill_id`.
        rule_name: Optional exact-match filter on `audit-record.rule_name`.
        event_filter: Optional exact-match filter on `audit-record.event`
            (mirrors `iter_records`'s `event_filter` axis). Pure-data API
            parity — no CLI flag in this slice; later slices may add one.
        limit: Maximum number of rows to materialise into the report. Records
            beyond the cap are counted in `total_matched` but not returned.
            Must be a positive integer.
        audit_path: Override for `_paths.default_audit_path()` (testability).
        now: Override for `datetime.now(timezone.utc)` (deterministic tests).

    Returns:
        A frozen `AuditQueryReport`.

    Raises:
        ValueError: `since` doesn't match the duration grammar, OR `outcome`
            is provided but not in `KNOWN_OUTCOMES`, OR `limit < 1`.
    """
    seconds = _parse_duration(since)
    if limit < 1:
        raise ValueError(f"limit must be >= 1, got {limit}")
    if outcome is not None and outcome not in KNOWN_OUTCOMES:
        # Boundary guard — the CLI handler should have caught this, but
        # programmatic callers must also be defended (McConnell).
        raise ValueError(
            f"outcome {outcome!r} not in KNOWN_OUTCOMES "
            f"(expected one of {sorted(KNOWN_OUTCOMES)})"
        )

    now_dt = now if now is not None else datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        raise ValueError("`now` must be timezone-aware UTC, got naive datetime")
    since_ts = _since_ts(now_dt, seconds)

    resolved_audit = audit_path if audit_path is not None else default_audit_path()

    filters: dict[str, str | None] = {
        "outcome": outcome,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event_filter": event_filter,
    }

    rows: list[AuditQueryRow] = []
    total_matched = 0
    for record in iter_records(
        resolved_audit,
        since_ts=since_ts,
        outcome=outcome,
        skill_id=skill_id,
        rule_name=rule_name,
        event_filter=event_filter,
    ):
        total_matched += 1
        if len(rows) < limit:
            rows.append(_project(record))

    truncated = total_matched > len(rows)

    return AuditQueryReport(
        since=since,
        filters=MappingProxyType(filters),
        rows=tuple(rows),
        total_matched=total_matched,
        truncated=truncated,
    )


def _project(record: Mapping[str, Any]) -> AuditQueryRow:
    """Project a raw audit-record dict (`iter_records` v1 yield shape) to a row.

    Defensive against missing keys — the v1 shape is `dict[str, Any]` per
    ADR-OB-002 §5.2; consumers MUST tolerate missing-key forms until P6-C07
    swaps in the `AuditRecord` typed surface. Missing required keys fall back
    to empty strings; missing nullable keys fall back to `None`.
    """
    return AuditQueryRow(
        ts=_str_or_empty(record.get("ts")),
        session_id=_str_or_empty(record.get("session_id")),
        skill_id=_str_or_none(record.get("skill_id")),
        rule_name=_str_or_none(record.get("rule_name")),
        event=_str_or_empty(record.get("event")),
        outcome=_str_or_empty(record.get("outcome")),
        reason=_str_or_empty(record.get("reason")),
    )


def _str_or_empty(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) else None
