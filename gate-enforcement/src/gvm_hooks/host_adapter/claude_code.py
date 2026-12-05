"""Claude Code host adapter — full implementation (P7-C01).

Owns ALL Claude-Code-specific stdin field-name knowledge (GE-N5, ADR-RT-003).
Predicates never see `hook_event_name`, `tool_name`, `tool_input`, or
`tool_response`; they receive a `CanonicalEvent` whose fields are stable
across host swaps.

Wholesale-replaces the P1-C03 stub (Fowler Replace Algorithm). The stub
allowlisted `{Read}` for PreToolUse and `{Write}` for PostToolUse; every
other tool raised `ValueError` at stage 1 and was written to the audit
log as a useless `<runtime-pre-stage-1>` error record. The Slice A
dogfood run (2026-05-16) proved that gap blocks any rule whose
`tool-sequence` predicate names a non-Read/Write `expected_tool`.

Scope of the full adapter:

- **Three canonical event kinds** — `PreToolUse`, `PostToolUse`, `Stop`.
  These are the entire `CanonicalEvent.kind` literal (ADR-RT-003). Any
  other `hook_event_name` is genuinely unmodelled and raises `ValueError`.
- **Open tool set.** `PreToolUse` / `PostToolUse` accept ANY non-empty
  `tool_name` string — `Bash`, `Edit`, `Grep`, `Agent`, and MCP tools
  (`mcp__<server>__<tool>`) whose names are dynamic. A closed allowlist
  would re-create the stub's rejection-error noise for every unlisted
  tool; rule-side `event`-string validation already happens at manifest
  load (`manifest._validate_event`). The adapter's live-parse job is to
  faithfully record whatever tool fired, not to re-litigate it.
- **Recursive freeze.** `args` and `result` are frozen at every nesting
  level — `dict` → `MappingProxyType`, `list` → `tuple`, recursively.
  This resolves the runtime-substrate §5.1 "Read-only mapping — open
  decision for P7-C01" in favour of option (a): full runtime
  immutability with no reliance on predicate good behaviour. A buggy
  predicate cannot corrupt a nested payload another predicate later
  reads. The cost is microseconds on a small dict tree — immaterial
  against the 200ms p95 PreToolUse budget.

`timestamp` on the stdin payload is read-but-discarded (DR3-C11 + DR4-C1).
`session_start_ts` falls back to `iso_now()` until the sessions-registry
resolution (DR6-C6, ADR-RT-009) is wired — that registry is still a
forward dependency.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from gvm_hooks._paths import default_audit_path, iso_now
from gvm_hooks._paths import UTF8_BOM
from gvm_hooks._types import CanonicalEvent


# The canonical event kinds — the entire `CanonicalEvent.kind` literal
# (ADR-RT-003). Toolful: `PreToolUse`, `PostToolUse`. Toolless: `Stop`,
# `UserPromptSubmit` (added per ADR-RT-016 for the LLM-actor visibility
# surface; reserved for the visibility hook — no rule evaluation in v1).
# Anything outside this union is genuinely unmodelled.
_TOOL_EVENT_KINDS: frozenset[str] = frozenset({"PreToolUse", "PostToolUse"})
_TOOLLESS_KINDS: frozenset[str] = frozenset({"Stop", "UserPromptSubmit"})
_CANONICAL_KINDS: frozenset[str] = _TOOL_EVENT_KINDS | _TOOLLESS_KINDS


def parse(stdin_bytes: bytes) -> CanonicalEvent:
    """Parse a Claude Code hook stdin payload into a `CanonicalEvent`.

    Contract (runtime-substrate §5.1): consumes a single-line JSON object;
    returns a frozen `CanonicalEvent`. Raises `ValueError` for malformed
    JSON, missing/invalid required fields, or a `hook_event_name` outside
    the three canonical kinds.
    """
    payload = _decode_payload(stdin_bytes)
    kind = _require_str(payload, "hook_event_name")

    if kind not in _CANONICAL_KINDS:
        # Notification, SessionStart, SubagentStop, PreCompact, etc. are
        # not part of the CanonicalEvent model (ADR-RT-003 — the `kind`
        # literal is exactly the three below). Extending the model is a
        # spec change, not an adapter change.
        raise ValueError(
            f"unsupported event kind: {kind!r} "
            f"(canonical kinds: {sorted(_CANONICAL_KINDS)})"
        )

    session_id = _require_str(payload, "session_id")
    session_start_ts = _resolve_session_start_ts(payload)

    if kind in _TOOLLESS_KINDS:
        # Stop carries no tool, no tool_input, no tool_response — only
        # session identification. The tool-sequence predicate consults
        # the audit log for prior PreToolUse records at this event.
        return CanonicalEvent(
            kind=kind,  # type: ignore[arg-type]  # narrowed by membership check
            tool=None,
            args=MappingProxyType({}),
            result=None,
            session_id=session_id,
            session_start_ts=session_start_ts,
            audit_path=default_audit_path(),
        )

    # PreToolUse / PostToolUse — open tool set. Any non-empty tool_name
    # string is accepted; the adapter does not allowlist.
    tool = _require_str(payload, "tool_name")
    args = _deep_freeze(_require_mapping(payload, "tool_input"))

    result: Mapping[str, Any] | None
    if kind == "PostToolUse":
        result = _deep_freeze(_require_mapping(payload, "tool_response"))
    else:
        result = None

    return CanonicalEvent(
        kind=kind,  # type: ignore[arg-type]  # narrowed by membership check above
        tool=tool,
        args=args,
        result=result,
        session_id=session_id,
        session_start_ts=session_start_ts,
        audit_path=default_audit_path(),
    )


# --- Recursive freeze -----------------------------------------------------


def _deep_freeze(value: Any) -> Any:
    """Recursively render `value` immutable.

    `dict` → `MappingProxyType` with every value deep-frozen; `list` /
    `tuple` → `tuple` with every element deep-frozen; scalars pass
    through unchanged. Resolves runtime-substrate §5.1 in favour of full
    runtime immutability (option a) — a predicate cannot mutate a nested
    payload at any depth, so no predicate can corrupt input another
    predicate later reads (McConnell — the boundary owns mutation safety).

    Cycle detection is NOT implemented: a cyclic Python object graph
    raises `RecursionError`. JSON-decoded payloads are always trees (the
    JSON grammar cannot express a cycle) and are therefore safe; only a
    synthetic in-Python caller could pass a cyclic structure, and it must
    not.
    """
    if isinstance(value, dict):
        return MappingProxyType({k: _deep_freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_deep_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        # JSON never produces a set, so this cannot fire on a decoded
        # payload — but the function's contract is "render immutable",
        # and a set passed by a synthetic/in-Python caller must not slip
        # through the scalar branch still mutable (P7-C01 Pass 1 M-1).
        return frozenset(_deep_freeze(item) for item in value)
    # str / int / float / bool / None — already immutable.
    return value


# --- Field helpers --------------------------------------------------------


def _resolve_session_start_ts(payload: dict[str, Any]) -> str:
    """Resolve `session_start_ts` from the payload's optional `timestamp`
    field, or fall back to `iso_now()` sentinel.

    Forward dependency: the full sessions-registry resolution (DR6-C6,
    ADR-RT-009 — first-hook-fire timestamp per `session_id`, persisted in
    `registered-skills.json`) is not yet wired. Until it is, accept
    `timestamp` if a host sends a usable one (synthetic fixtures, future
    hosts) and otherwise use `iso_now()`. Claude Code itself does NOT
    send a `timestamp` field on real payloads (P3-C07 dogfood,
    2026-05-15); the adapter ignores it for ordering purposes either way
    (ADR-RT-003).

    **Behaviour change from the P1-C03 stub (P7-C01, recorded per Fowler
    Replace Algorithm).** The stub RAISED `ValueError` on a present-but-
    malformed `timestamp` (empty / non-string). The full adapter falls
    back to `iso_now()` instead. Rationale: the spec (ADR-RT-003 / §5.1)
    contracts `timestamp` as "read-but-discarded" — it is not a field the
    `CanonicalEvent` model carries, and the framework's foundational
    fail-open posture (ADR-RT-001) forbids letting a cosmetic defect on a
    discarded field hard-block a Claude Code session. A malformed
    `timestamp` is not something the user can fix; raising would convert
    it into an exit-1 outage. McConnell's barricade pattern sanitises
    non-essential boundary input rather than crashing on it; Nygard's
    fail-open is decisive. Surfaced by P7-C01 Pass 1 review.
    """
    timestamp_field = payload.get("timestamp")
    if isinstance(timestamp_field, str) and timestamp_field:
        return timestamp_field
    if timestamp_field is not None:
        # Present-but-malformed (empty or non-string) is a wire-format
        # defect, not a normal payload shape — surface one advisory line
        # so the substitution is observable (CR6-2 / no-silent-allows).
        # An ABSENT `timestamp` is the normal case (Claude Code does not
        # send the field — P3-C07 dogfood) and stays silent to avoid
        # emitting a stderr line on every single hook fire.
        sys.stderr.write(
            "gvm-hooks: payload `timestamp` field malformed "
            f"({timestamp_field!r}); using iso_now() for session_start_ts\n"
        )
    # `timestamp` is a read-but-discarded field; a malformed or absent
    # value must not break parsing (ADR-RT-001 fail-open).
    return iso_now()


def _decode_payload(stdin_bytes: bytes) -> dict[str, Any]:
    if stdin_bytes.startswith(UTF8_BOM):
        stdin_bytes = stdin_bytes[len(UTF8_BOM) :]
    try:
        decoded = json.loads(stdin_bytes)
    except json.JSONDecodeError as exc:
        raise ValueError(f"malformed JSON payload: {exc.msg}") from exc
    except UnicodeDecodeError as exc:
        # `json.loads` on bytes raises UnicodeDecodeError (not
        # JSONDecodeError) when a payload carries a non-UTF-8 byte inside
        # a string value. Wrap it with the same prefix so the audit
        # `reason` is consistent with other decode failures.
        raise ValueError(f"malformed JSON payload: {exc}") from exc
    if not isinstance(decoded, dict):
        raise ValueError(f"payload must be a JSON object, got {type(decoded).__name__}")
    return decoded


def _require_str(payload: dict[str, Any], field: str) -> str:
    if field not in payload:
        raise ValueError(f"missing required field: {field!r}")
    value = payload[field]
    if not isinstance(value, str):
        raise ValueError(
            f"field {field!r} must be a string, got {type(value).__name__}"
        )
    if not value:
        raise ValueError(f"field {field!r} must be a non-empty string")
    return value


def _require_mapping(payload: dict[str, Any], field: str) -> dict[str, Any]:
    if field not in payload:
        raise ValueError(f"missing required field: {field!r}")
    value = payload[field]
    if not isinstance(value, dict):
        raise ValueError(
            f"field {field!r} must be a JSON object, got {type(value).__name__}"
        )
    return value
