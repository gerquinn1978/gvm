"""CLI surface for observability subcommands — P6-C06-min.

Slice A scope: only the `status` subcommand. `audit` (Slice A2),
`drift` (time-bound), and `archives` (post-rotation) land in later slices.

Per `__main__.py`'s manual-dispatch convention (Brooks conceptual integrity):
argparse is used INSIDE this handler to parse the per-subcommand flags;
the top-level dispatch in `__main__.py` remains a plain dict.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from datetime import datetime, timezone
from typing import Any

from gvm_hooks import __version__
from gvm_hooks._audit_record import (
    _PRE_STAGE_1_PLACEHOLDER,
    _RUNTIME_EVENT_PLACEHOLDER,
    _RUNTIME_FAILURE_MODE,
)
from gvm_hooks._paths import UTF8_BOM, default_audit_path, default_config_path
from gvm_hooks.audit import writer as _audit_writer
from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES
from gvm_hooks.config import write_config_keys
from gvm_hooks.errors import (
    AuditCorruptError,
    AuditLockError,
    ConfigError,
)
from gvm_hooks.host_adapter.claude_code import parse as _parse_claude_code
from gvm_hooks.observability.audit_query import (
    AuditQueryReport,
    main as audit_query_main,
)
from gvm_hooks.observability.status import StatusReport, main as status_main
from gvm_hooks.observability.visibility import (
    VisibilityPayload,
    collect as _visibility_collect,
)
from gvm_hooks.manifest import load_manifest as _load_manifest
from gvm_hooks._global_rules import load_global_rules as _load_global_rules
from gvm_hooks._paths import default_global_rules_path as _default_global_rules_path
from gvm_hooks.errors import ManifestError as _ManifestError
from gvm_hooks.skill_resolution import (
    SKILL_NO_RULES_FILENAME,
    SKILL_RULES_FILENAME,
)
from pathlib import Path as _Path


# --- Visibility sub-subcommand --------------------------------------------

_VISIBILITY_SENTINEL_OPEN = "<gvm-hooks-visibility>"
_VISIBILITY_SENTINEL_CLOSE = "</gvm-hooks-visibility>"
_VISIBILITY_USAGE = (
    "usage: python -m gvm_hooks visibility <action>\n"
    "actions:\n"
    "  emit             read UserPromptSubmit payload from stdin; emit "
    "additionalContext envelope\n"
    "  confirm-ready    set [visibility].surface_ready = true in "
    "~/.claude/gvm/config.toml\n"
)


def visibility_handler(argv: list[str]) -> int:
    """`python -m gvm_hooks visibility <action>` dispatcher.

    Two actions per observability §5.5:

    - ``emit`` — UserPromptSubmit hook entry. Reads the host payload from
      stdin, calls ``visibility.collect``, writes ONE audit record per
      invocation (ADR-RT-011 invariant exception — ``visibility-emitted``
      when rows present, ``visibility-empty`` when not), and prints the
      Claude Code hook envelope on stdout iff the payload is non-empty.
      Fail-open (ADR-RT-001): always exit 0; one-line stderr diagnostic
      on internal failure.
    - ``confirm-ready`` — operator action. Sets ``[visibility].surface_ready
      = true`` via ``config.write_config_keys``. The SOLE sanctioned path
      to the flag (Bach & Bolton: silent-true is a defect class — no
      auto-discovery). Exit codes per observability §5.5: 0 wrote, 2
      argparse misuse, 3 idempotent no-op (already-set), 1 filesystem
      failure.

    Returns:
        See per-action contracts above.
    """
    if len(argv) < 1:
        sys.stderr.write(_VISIBILITY_USAGE)
        return 2
    action = argv[0]
    if action == "emit":
        return _visibility_emit(argv[1:])
    if action == "confirm-ready":
        return _visibility_confirm_ready(argv[1:])
    sys.stderr.write(f"error: unknown visibility action {action!r}\n")
    sys.stderr.write(_VISIBILITY_USAGE)
    return 2


def _visibility_emit(argv: list[str]) -> int:
    """`visibility emit` — UserPromptSubmit hook entry.

    Fail-open posture (ADR-RT-001): every failure path exits 0 so the
    practitioner's turn is never blocked. One-line stderr diagnostic on
    each non-trivial failure so operators are not flying blind.

    Best-effort audit-record write: a stdin parse failure (the host
    invoked us with garbage) still writes a ``visibility-empty`` record
    so the per-fire invariant holds even when collect did not run.
    """
    if argv:
        sys.stderr.write("usage: python -m gvm_hooks visibility emit\n")
        return 2

    stdin_bytes = sys.stdin.buffer.read()
    monotonic_start = time.monotonic_ns()

    try:
        event = _parse_claude_code(stdin_bytes)
        session_id = event.session_id
        event_string = event.kind
        audit_path = event.audit_path
    except ValueError as exc:
        # Stdin garbage — record a visibility-empty audit row against the
        # default audit path so the per-fire invariant survives, then
        # exit 0 silently (don't break Claude Code).
        #
        # Per observability §5.1, records emitted BEFORE stage 1 (parse
        # failure / stage-0 config error) carry the literal placeholders
        # `<unknown-pre-stage-1>` / `<runtime-pre-stage-1>` so consumers
        # filtering on the canonical pre-stage-1 sentinel observe these
        # records too. Pass-2 MIN-P2-1.
        _log_fail_open("emit:parse", exc)
        record = _build_visibility_record(
            outcome="visibility-empty",
            reason=f"stdin parse failure: {exc}",
            session_id=_PRE_STAGE_1_PLACEHOLDER,
            event_string=_RUNTIME_EVENT_PLACEHOLDER,
            monotonic_start=monotonic_start,
            skill_id=_PRE_STAGE_1_PLACEHOLDER,
        )
        _safe_append(record, default_audit_path())
        return 0

    payload = _visibility_collect(audit_path=audit_path)

    if payload.rows:
        outcome = "visibility-emitted"
        body = _format_visibility_body(payload)
        envelope = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": body,
            }
        }
        sys.stdout.write(json.dumps(envelope) + "\n")
        reason = (
            f"surfaced {len(payload.rows)} of {payload.total_matched} "
            f"in-window adverse records (lookback={payload.lookback_duration})"
        )
    else:
        outcome = "visibility-empty"
        reason = f"no in-window adverse records (lookback={payload.lookback_duration})"

    record = _build_visibility_record(
        outcome=outcome,
        reason=reason,
        session_id=session_id,
        event_string=event_string,
        monotonic_start=monotonic_start,
    )
    _safe_append(record, audit_path)
    return 0


def _visibility_confirm_ready(argv: list[str]) -> int:
    """`visibility confirm-ready` — operator-only setter for surface_ready.

    Per observability §5.5 R11 SP-R11-B4 fix: exit 3 (idempotent no-op)
    is distinct from exit 2 (argparse / CLI usage) so idempotent setup
    scripts (CI bootstrap) can tell "already done" from "I typo'd a flag".
    """
    if argv:
        sys.stderr.write("usage: python -m gvm_hooks visibility confirm-ready\n")
        return 2

    config_path = default_config_path()

    # Idempotent-check pre-write. Use a lightweight TOML read rather
    # than the full `load_config` validator — `confirm-ready` is an
    # operator action that must succeed even when unrelated config
    # fields (e.g. `enabled_roots`) are not yet populated. The write
    # path uses `write_config_keys` which performs its own parse and
    # surfaces ConfigError on malformed input.
    if config_path.exists():
        try:
            raw = config_path.read_bytes()
        except OSError as exc:
            sys.stderr.write(f"error: cannot read {config_path}: {exc}\n")
            return 1
        if raw.startswith(UTF8_BOM):
            raw = raw[len(UTF8_BOM) :]
        try:
            doc = tomllib.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            sys.stderr.write(f"error: {config_path}: cannot parse: {exc}\n")
            return 1
        existing = doc.get("visibility", {})
        if isinstance(existing, dict) and existing.get("surface_ready") is True:
            sys.stderr.write(
                f"[visibility].surface_ready is already true in {config_path}; no-op\n"
            )
            return 3

    try:
        write_config_keys(
            {"surface_ready": True}, "visibility", config_path=config_path
        )
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    except OSError as exc:
        sys.stderr.write(f"error: cannot write {config_path}: {exc}\n")
        return 1

    sys.stdout.write(f"set [visibility].surface_ready = true in {config_path}\n")
    return 0


def _format_visibility_body(payload: VisibilityPayload) -> str:
    """Render the sentinel-wrapped block embedded in `additionalContext`.

    One row per line, key=value form so the LLM can grep on field names
    directly. Truncation surfaced as a trailing line so the LLM knows
    the surface was capped (TC-GE-33-01 requires the projected fields
    to appear; the explicit `key=` prefix satisfies the literal-string
    assertion).
    """
    lines: list[str] = [_VISIBILITY_SENTINEL_OPEN]
    lines.append(
        f"recent adverse records (lookback={payload.lookback_duration}, "
        f"showing {len(payload.rows)} of {payload.total_matched}):"
    )
    for row in payload.rows:
        lines.append(
            f"  ts={row.ts} outcome={row.outcome} "
            f"skill_id={row.skill_id or '<none>'} "
            f"rule_name={row.rule_name or '<none>'} "
            f"session_id={row.session_id} reason={row.reason}"
        )
    if payload.truncated:
        hidden = payload.total_matched - len(payload.rows)
        lines.append(
            f"  ({hidden} additional records hidden; cap is applied "
            f"per observability §5.5)"
        )
    lines.append(_VISIBILITY_SENTINEL_CLOSE)
    return "\n".join(lines)


def _build_visibility_record(
    *,
    outcome: str,
    reason: str,
    session_id: str | None,
    event_string: str,
    monotonic_start: int,
    skill_id: str | None = None,
) -> dict[str, Any]:
    """Hand-build a 15-field audit record for the CLI emit path.

    The CLI runs outside the dispatch pipeline so there is no
    DispatchPlanBuilder; we build the record directly. The shape matches
    AUDIT_RECORD_FIELDS (audit/outcomes.py) — the writer's module-load
    self-check would fault if we drifted.

    `monotonic_ns` mirrors the canonical pattern at
    `_audit_record.build_full_audit_record` — fresh sample at
    record-construction time (end-of-fire). Combined with `latency_ms`,
    a consumer can reconstruct start. The fresh sample is captured
    ONCE and reused for `latency_ms` so the two fields agree by
    construction (pass-1 IMP-1: a separate sample would yield
    `monotonic_ns - monotonic_start ≠ latency_ms * 1_000_000`).
    """
    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
    monotonic_end = time.monotonic_ns()
    elapsed_ms = (monotonic_end - monotonic_start) // 1_000_000
    return {
        "v": 1,
        "ts": ts,
        "monotonic_ns": monotonic_end,
        "session_id": session_id
        if session_id is not None
        else _PRE_STAGE_1_PLACEHOLDER,
        "skill_id": skill_id,
        "rule_name": None,
        "event": event_string,
        "outcome": outcome,
        "reason": reason,
        "context": {},
        "predicate_context": None,
        "latency_ms": int(elapsed_ms),
        "runtime_version": __version__,
        # CLI emit has no rule context — `protocol-drift` is the canonical
        # failure_mode for runtime-emitted records per observability §5.1
        # (matches `_audit_record._RUNTIME_FAILURE_MODE`). Pass-2 MIN-P2-1.
        "failure_mode": _RUNTIME_FAILURE_MODE,
        "pass_kind": None,
    }


def _safe_append(record: dict, audit_path: Any) -> None:
    """Best-effort audit-write — every failure mode surfaces on stderr.

    The visibility hook fires on every UserPromptSubmit; a sustained
    write failure that broke the host would defeat the entire surface.
    Per ADR-RT-001 § Carve-out (amended 2026-05-27), every failure
    branch — including the previously-silent ``(ValueError, OSError)``
    branch — MUST surface a one-line stderr diagnostic naming the audit
    path and error class. Process exit stays 0 (host-boundary fail-open
    invariant); operators are no longer flying blind on filesystem-edge
    failures (disk full, permission revoked, vanished mount).
    """
    try:
        _audit_writer.append(record, audit_path=audit_path)
    except AuditCorruptError as exc:
        sys.stderr.write(
            f"gvm-hooks visibility: audit corrupt at {audit_path}: {exc}\n"
        )
    except AuditLockError as exc:
        sys.stderr.write(f"gvm-hooks visibility: audit unavailable: {exc}\n")
    except (ValueError, OSError) as exc:
        # ADR-RT-001 § Carve-out mandates a ONE-line stderr diagnostic.
        # libc-derived OSError messages can embed newlines (errno context);
        # flatten before interpolation so the contract holds structurally
        # rather than depending on the upstream raiser's message shape.
        # R23 IMP-C-1 fix.
        msg = str(exc).replace("\n", " ").replace("\r", " ")
        sys.stderr.write(
            f"gvm-hooks visibility: audit-write failed at "
            f"{audit_path}: {type(exc).__name__}: {msg}\n"
        )


def _log_fail_open(scope: str, exc: object) -> None:
    sys.stderr.write(f"gvm-hooks visibility ({scope}): fail-open: {exc}\n")


# --- Public handler ------------------------------------------------------


def status_handler(argv: list[str]) -> int:
    """`python -m gvm_hooks status` entry point.

    Parses `--since DUR`, `--exit-on-error`, `--json`; calls
    `observability.status.main()`; prints the formatted report; returns the
    report's exit code.

    Returns:
        0 on clean status (or when `--exit-on-error` is omitted).
        1 when `--exit-on-error` AND any of the three conditions trip.
        2 on argparse error or duration-grammar error (POSIX convention for
          misuse — separate from the data-driven exit-1).
    """
    parser = argparse.ArgumentParser(
        prog="python -m gvm_hooks status",
        description=(
            "Summarise the gvm-hooks runtime state — outcome counts, BLOCKED "
            "skills, missing enabled_roots. Exit 1 with --exit-on-error if "
            "any of the three conditions trip (error in window, BLOCKED "
            "skill, missing enabled_root). See observability ADR-OB-004 §4.2."
        ),
        add_help=True,
    )
    parser.add_argument(
        "--since",
        default="24h",
        help=(
            "Duration window for audit-log aggregation. "
            "Grammar: <positive int><s|m|h|d>. Default: 24h."
        ),
    )
    parser.add_argument(
        "--exit-on-error",
        action="store_true",
        help="Return exit code 1 when any error condition is detected (CI mode).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of human-readable lines.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse raises SystemExit(2) for usage errors and SystemExit(0)
        # for `--help`. Preserve the int contract; coerce defensively in
        # case a future argparse version passes a string code.
        code = exc.code
        if isinstance(code, int):
            return code
        if code is None:
            return 2
        return 2

    try:
        report = status_main(since=args.since, exit_on_error=args.exit_on_error)
    except ValueError as exc:
        # Duration grammar violation (`_parse_duration`) — surfaces here.
        sys.stderr.write(f"error: {exc}\n")
        return 2

    if args.json:
        sys.stdout.write(_format_json(report))
    else:
        sys.stdout.write(_format_human(report))
    return report.exit_code


# --- Formatting helpers --------------------------------------------------


def _format_human(report: StatusReport) -> str:
    """Render the report per ADR-RT-012 sample output.

    Hyphenated outcome names (e.g. `outside-enabled-roots`) are displayed
    in their human form even though `totals` stores them underscored —
    `_human_label` is the back-translation. The display preserves the
    hyphenated form because that is what audit records carry on the wire.
    """
    lines: list[str] = []
    lines.append(f"gvm-hooks status (last {report.since})")

    totals = report.totals
    rules_evaluated = (
        totals.get("pass", 0)
        + totals.get("warn", 0)
        + totals.get("block", 0)
        + totals.get("error", 0)
    )
    lines.append(f"  rules evaluated:   {rules_evaluated}")
    lines.append(f"  pass:              {totals.get('pass', 0)}")
    lines.append(f"  warn:              {totals.get('warn', 0)}")
    lines.append(f"  block:             {totals.get('block', 0)}")
    lines.append(f"  error:             {totals.get('error', 0)}")
    lines.append(f"  outside-enabled-roots: {totals.get('outside_enabled_roots', 0)}")
    lines.append(f"  registered-no-match: {totals.get('registered_no_match', 0)}")
    lines.append(f"  explicitly-no-rules: {totals.get('explicitly_no_rules', 0)}")
    # P41-C03 (forward-notes §P41-C03 Minor-1): surface the global-tier outcomes
    # in the human totals — `--json` already carried them. (visibility-emitted /
    # visibility-empty remain JSON-only by the same pre-existing pattern; left
    # for a dedicated observability pass to avoid expanding this chunk further.)
    lines.append(f"  global-rule-overridden: {totals.get('global_rule_overridden', 0)}")
    lines.append(f"  global-manifest-absent: {totals.get('global_manifest_absent', 0)}")

    # TC-GE-N11-01: surface offending error records' reason fields.
    if report.error_records:
        lines.append("  error records:")
        for err in report.error_records:
            skill = err.skill_id or "<unknown-skill>"
            rule = err.rule_name or "<no-rule>"
            lines.append(f"    └── [{skill} / {rule}] {err.reason}")

    # TC-GE-N11-02: BLOCKED-state skills line — only emit when non-empty
    # (TC-GE-N11-03 negative-case: clean output MUST NOT contain BLOCKED
    # content). Zero-count form is suppressed entirely.
    if report.blocked_skills:
        lines.append(
            f"  skills in BLOCKED state (missing both files): "
            f"{len(report.blocked_skills)}"
        )
        for blocked in report.blocked_skills:
            lines.append(
                f"    └── {blocked.skill_id}  {blocked.path}  "
                f"(last seen {blocked.last_seen})"
            )

    # TC-GE-N11-04: enabled_roots_missing — only emit when non-empty.
    if report.enabled_roots_missing:
        lines.append("  enabled_roots entries missing on disk:")
        for path in report.enabled_roots_missing:
            lines.append(f"    └── {path}")

    # P41-C03 (ADR-RT-018 §6): global rules manifest presence + active overrides.
    gr = report.global_rules
    if gr.present:
        lines.append(f"  global rules manifest: present ({gr.rule_count} rules)")
        for name in gr.rule_names:
            lines.append(f"    └── {name}")
        if gr.active_overrides:
            lines.append("  global rules overridden by a per-skill rule:")
            for name in gr.active_overrides:
                lines.append(f"    └── {name}")
    else:
        lines.append(
            "  global rules manifest: absent "
            "(run `python -m gvm_hooks init-global` to restore the default)"
        )

    lines.append("")
    lines.append(f"Exit code: {report.exit_code}")
    return "\n".join(lines) + "\n"


def audit_handler(argv: list[str]) -> int:
    """`python -m gvm_hooks audit` entry point — Slice A2 (GE-26).

    Parses `--since DUR`, `--outcome X`, `--skill S`, `--rule R`, `--limit N`,
    `--json`; calls `observability.audit_query.main()`; prints the formatted
    report; returns the report's exit code.

    Returns:
        0 on successful query (regardless of how many rows matched — the
          subcommand is read-only and never decides enforcement). Unlike
          `status_handler`, there is no `--exit-on-error` flag and no
          three-condition exit (ADR-RT-012): `audit` is informational only.
        2 on argparse error, duration-grammar error, or unknown `--outcome`
          value (POSIX convention for CLI misuse).
    """
    parser = argparse.ArgumentParser(
        prog="python -m gvm_hooks audit",
        description=(
            "Query the gvm-hooks audit log with --since / --outcome / --skill "
            "/ --rule filters. Read-only — does not decide enforcement. See "
            "observability ADR-OB-002 (query API) + ADR-OB-004 §4.2 (CLI)."
        ),
        add_help=True,
    )
    parser.add_argument(
        "--since",
        default="24h",
        help=(
            "Duration window for the query (wall-clock lower bound). "
            "Grammar: <positive int><s|m|h|d>. Default: 24h."
        ),
    )
    parser.add_argument(
        "--outcome",
        default=None,
        help=(
            f"Filter to records whose outcome matches exactly. One of "
            f"{sorted(KNOWN_OUTCOMES)}."
        ),
    )
    parser.add_argument(
        "--skill",
        dest="skill_id",
        default=None,
        help="Filter to records whose skill_id matches exactly.",
    )
    parser.add_argument(
        "--rule",
        dest="rule_name",
        default=None,
        help="Filter to records whose rule_name matches exactly.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum rows to return (default 50). total_matched is always full.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of human-readable lines.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse uses SystemExit(2) for usage errors, SystemExit(0) for
        # --help. Mirrors status_handler's defensive int-coerce.
        code = exc.code
        if isinstance(code, int):
            return code
        if code is None:
            return 2
        return 2

    # Validate --outcome at the CLI boundary so misuse produces a friendly
    # message (not a stack trace). audit_query.main() also guards as a
    # defence-in-depth boundary for programmatic callers.
    if args.outcome is not None and args.outcome not in KNOWN_OUTCOMES:
        sys.stderr.write(
            f"error: unknown outcome {args.outcome!r}; "
            f"must be one of {sorted(KNOWN_OUTCOMES)}\n"
        )
        return 2

    if args.limit < 1:
        sys.stderr.write(f"error: --limit must be >= 1, got {args.limit}\n")
        return 2

    try:
        report = audit_query_main(
            since=args.since,
            outcome=args.outcome,
            skill_id=args.skill_id,
            rule_name=args.rule_name,
            limit=args.limit,
        )
    except ValueError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    if args.json:
        sys.stdout.write(_format_audit_json(report))
    else:
        sys.stdout.write(_format_audit_human(report))
    return 0


def _format_audit_human(report: AuditQueryReport) -> str:
    """Render the audit report as human-readable lines.

    Header carries the `since` window and the active filters. Each row
    is one line: `[ts] outcome  skill_id/rule_name  reason`. Truncation
    is surfaced as a trailing line so the operator knows to re-run.
    """
    lines: list[str] = []
    active_filters = [f"{k}={v}" for k, v in report.filters.items() if v is not None]
    filter_str = " ".join(active_filters) if active_filters else "(none)"
    lines.append(f"gvm-hooks audit (last {report.since}, filters: {filter_str})")
    lines.append(f"  matched: {report.total_matched}; showing: {len(report.rows)}")
    lines.append("")

    for row in report.rows:
        skill = row.skill_id or "<unknown-skill>"
        rule = row.rule_name or "<no-rule>"
        reason = row.reason if row.reason else "(no reason)"
        lines.append(f"  [{row.ts}] {row.outcome}  {skill}/{rule}  {reason}")

    if report.truncated:
        lines.append("")
        lines.append(
            f"  (truncated — {report.total_matched - len(report.rows)} additional "
            f"records hidden; re-run with a larger --limit or tighter --since)"
        )
    lines.append("")
    return "\n".join(lines) + "\n"


def _format_audit_json(report: AuditQueryReport) -> str:
    """Emit the audit report as JSON.

    Top-level keys: `since`, `filters`, `rows`, `total_matched`, `truncated`.
    Row shape mirrors `AuditQueryRow` field-for-field.
    """
    payload: dict[str, Any] = {
        "since": report.since,
        "filters": {k: v for k, v in report.filters.items()},
        "rows": [
            {
                "ts": row.ts,
                "session_id": row.session_id,
                "skill_id": row.skill_id,
                "rule_name": row.rule_name,
                "event": row.event,
                "outcome": row.outcome,
                "reason": row.reason,
            }
            for row in report.rows
        ],
        "total_matched": report.total_matched,
        "truncated": report.truncated,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _format_json(report: StatusReport) -> str:
    """Emit the JSON shape from observability §5.3."""
    payload: dict[str, Any] = {
        "since": report.since,
        "totals": dict(report.totals),
        "blocked_skills": [
            {
                "skill_id": b.skill_id,
                "path": b.path,
                "last_seen": b.last_seen,
            }
            for b in report.blocked_skills
        ],
        "enabled_roots_missing": list(report.enabled_roots_missing),
        "hash_drift_skills": list(report.hash_drift_skills),
        "error_records": [
            {
                "skill_id": e.skill_id,
                "rule_name": e.rule_name,
                "reason": e.reason,
            }
            for e in report.error_records
        ],
        # P41-C03 (ADR-RT-018 §6): global rules manifest presence + overrides.
        "global_rules": {
            "present": report.global_rules.present,
            "rule_count": report.global_rules.rule_count,
            "rule_names": list(report.global_rules.rule_names),
            "active_overrides": list(report.global_rules.active_overrides),
        },
        "exit_code": report.exit_code,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


# --- validate subcommand --------------------------------------------------
# P5-C04 / ADR-RT-010 + ADR-OB-004. Author-time manifest validation. Runs
# stage 4 of the dispatch load path (parse + schema + rule validation) without
# firing any hook. Exit 0 iff the manifest would load cleanly in production.


_VALIDATE_USAGE = "usage: python -m gvm_hooks validate <skill_path>\n"


def validate_handler(argv: list[str]) -> int:
    """`validate <skill_path>` — author-time manifest validation.

    Validates the per-skill manifest AND (per ADR-RT-018 §6) the
    framework-shipped global manifest. The global tier is checked on every
    path that reaches a clean per-skill state — opt-out marker present, or a
    loaded per-skill manifest. A malformed global manifest fails the whole
    validate (exit 1) even when the per-skill side is clean, because it would
    fail closed at dispatch; the per-skill `OK:` line is therefore emitted only
    once the global tier is known clean (no contradictory OK-on-stdout +
    exit-1; review R27 I-1). An absent global manifest is not a failure.

    Returns:
        0 — per-skill manifest loaded cleanly (or opt-out marker present)
            AND the global manifest is valid or absent.
        1 — per-skill manifest could not be loaded (any reason),
            OR the global manifest is present but malformed (ADR-RT-018 §6).
        2 — usage error (missing argv).
    """
    if len(argv) != 1:
        sys.stderr.write(_VALIDATE_USAGE)
        return 2

    skill_path = _Path(argv[0])

    if not skill_path.exists():
        sys.stderr.write(f"error: {skill_path}: skill path does not exist\n")
        return 1
    if not skill_path.is_dir():
        sys.stderr.write(f"error: {skill_path}: not a directory\n")
        return 1

    no_rules_marker = skill_path / SKILL_NO_RULES_FILENAME
    manifest_file = skill_path / SKILL_RULES_FILENAME

    if no_rules_marker.is_file():
        # Opt-out is a valid state per ADR-RT-008b. The global tier is still
        # validated "in addition" (ADR-RT-018 §6) — an opted-out skill must not
        # mask a malformed global manifest (review R27 I-1).
        global_code = _validate_global_manifest()
        if global_code == 0:
            sys.stdout.write(
                f"OK: {skill_path} is opted out ({SKILL_NO_RULES_FILENAME})\n"
            )
        return global_code

    if not manifest_file.is_file():
        sys.stderr.write(
            f"error: {skill_path}: no {SKILL_RULES_FILENAME} and no "
            f"{SKILL_NO_RULES_FILENAME} marker. Run `gvm-hooks init "
            f"{skill_path}` or `gvm-hooks opt-out {skill_path}`.\n"
        )
        return 1

    skill_id = skill_path.name
    try:
        manifest = _load_manifest(manifest_file, skill_id=skill_id)
    except FileNotFoundError as exc:
        # Shouldn't reach here given the is_file check above; defensive.
        sys.stderr.write(f"error: {exc}\n")
        return 1
    except Exception as exc:
        # ManifestError + any other validation failure surface here.
        # No traceback — author-friendly error.
        sys.stderr.write(f"error: {exc}\n")
        return 1

    rule_count = len(manifest.rules)

    # ADR-RT-018 §6: validate the framework-shipped global manifest in addition
    # to the per-skill one. A malformed global manifest fails the validate even
    # when the skill is clean (it would fail-closed at dispatch); an absent one
    # is not a failure (the operator may not have run init-global yet). The
    # per-skill OK line is emitted ONLY when the global tier is clean, so the
    # process never exits 1 with an "OK: validated" line already on stdout
    # (review R27 I-1).
    global_code = _validate_global_manifest()
    if global_code == 0:
        sys.stdout.write(
            f"OK: {skill_path} validated "
            f"(schema_version={manifest.schema_version}, {rule_count} rules)\n"
        )
    return global_code


def _validate_global_manifest() -> int:
    """Validate + report the global rules manifest (ADR-RT-018 §6).

    Prints one stdout line; returns 0 (valid OR absent) or 1 (malformed).
    Absent is not a failure — the operator may not have run `init-global`.
    """
    path = _default_global_rules_path()
    if not path.exists():
        sys.stdout.write(
            f"global rules manifest {path}: absent "
            f"(run `python -m gvm_hooks init-global` to create the default)\n"
        )
        return 0
    try:
        manifest = _load_global_rules(path)
    except _ManifestError as exc:
        sys.stderr.write(f"error: global rules manifest {path}: {exc}\n")
        return 1
    if manifest is None:  # raced deletion
        sys.stdout.write(f"global rules manifest {path}: absent\n")
        return 0
    sys.stdout.write(
        f"OK: global rules manifest {path} validated "
        f"(schema_version={manifest.schema_version}, {len(manifest.rules)} rules)\n"
    )
    return 0
