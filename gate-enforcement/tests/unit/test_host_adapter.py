"""Tests for `gvm_hooks.host_adapter.claude_code` — full parse (P7-C01).

The full adapter covers the three canonical event kinds (PreToolUse,
PostToolUse, Stop) with an OPEN tool set — any non-empty `tool_name`
parses, including MCP tools with dynamic names. Only a `hook_event_name`
outside the three canonical kinds is rejected.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.host_adapter.claude_code import parse


# --- Helpers --------------------------------------------------------------


def _pretooluse_read_payload(**overrides):
    base = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": "/tmp/foo.txt"},
        "session_id": "sess-abc",
        "timestamp": "2026-05-14T12:00:00.000Z",
    }
    base.update(overrides)
    return base


def _posttooluse_write_payload(**overrides):
    base = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": "/tmp/bar.txt", "content": "hello"},
        "tool_response": {"success": True},
        "session_id": "sess-xyz",
        "timestamp": "2026-05-14T12:05:00.000Z",
    }
    base.update(overrides)
    return base


def _encode(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


# --- Happy paths ----------------------------------------------------------


def test_parse_pretooluse_read_round_trip():
    payload = _pretooluse_read_payload()
    event = parse(_encode(payload))

    assert isinstance(event, CanonicalEvent)
    assert event.kind == "PreToolUse"
    assert event.tool == "Read"
    assert dict(event.args) == {"file_path": "/tmp/foo.txt"}
    assert event.result is None
    assert event.session_id == "sess-abc"
    # Full adapter (P7-C01): session_start_ts is taken from stdin's
    # timestamp field when present, with an iso_now() fallback otherwise.
    assert event.session_start_ts == "2026-05-14T12:00:00.000Z"
    assert event.audit_path == Path.home() / ".claude" / "gvm" / "hook-audit.jsonl"


def test_parse_posttooluse_write_round_trip():
    payload = _posttooluse_write_payload()
    event = parse(_encode(payload))

    assert event.kind == "PostToolUse"
    assert event.tool == "Write"
    assert dict(event.args) == {"file_path": "/tmp/bar.txt", "content": "hello"}
    assert event.result == {"success": True}
    assert event.session_id == "sess-xyz"
    assert event.session_start_ts == "2026-05-14T12:05:00.000Z"
    assert event.audit_path == Path.home() / ".claude" / "gvm" / "hook-audit.jsonl"


def test_parse_ignores_extra_top_level_fields():
    payload = _pretooluse_read_payload(cwd="/some/dir", transcript_path="/tmp/t.jsonl")
    event = parse(_encode(payload))
    assert event.kind == "PreToolUse"


# --- Malformed input ------------------------------------------------------


def test_parse_rejects_malformed_json():
    with pytest.raises(ValueError, match="malformed"):
        parse(b'{"hook_event_name": "PreToolU')  # truncated


@pytest.mark.parametrize(
    "payload_bytes",
    [
        b'["not", "an", "object"]',  # JSON array
        b"42",  # JSON integer
        b"null",  # JSON null
        b'"a string"',  # JSON string
        b"true",  # JSON boolean
    ],
)
def test_parse_rejects_non_object_top_level_json(payload_bytes):
    """Realistic-fixture mandate (TDD-3, parsing domain): a parsing
    component must reject every non-object top-level JSON shape, not just
    the array case. The `not isinstance(decoded, dict)` guard is a single
    line — a refactor could break one variant while the array test passes."""
    with pytest.raises(ValueError, match="object"):
        parse(payload_bytes)


def test_parse_rejects_non_utf8_bytes_in_payload_value():
    """Realistic-fixture mandate (TDD-3, mixed encodings): bytes that form
    a valid JSON structure but carry a non-UTF-8 byte (0xe9) inside a
    string value make `json.loads` raise `UnicodeDecodeError`. The adapter
    wraps it as a `ValueError` with the `malformed JSON payload:` prefix so
    the audit `reason` is consistent with other decode failures."""
    with pytest.raises(ValueError, match="malformed JSON payload"):
        parse(b'{"hook_event_name": "PreToolUse\xe9", "session_id": "x"}')


def test_parse_rejects_missing_hook_event_name():
    payload = _pretooluse_read_payload()
    del payload["hook_event_name"]
    with pytest.raises(ValueError, match="hook_event_name"):
        parse(_encode(payload))


def test_parse_rejects_missing_tool_name_for_pretooluse():
    payload = _pretooluse_read_payload()
    del payload["tool_name"]
    with pytest.raises(ValueError, match="tool_name"):
        parse(_encode(payload))


def test_parse_rejects_missing_session_id():
    payload = _pretooluse_read_payload()
    del payload["session_id"]
    with pytest.raises(ValueError, match="session_id"):
        parse(_encode(payload))


def test_parse_accepts_missing_timestamp_falls_back_to_sentinel():
    """Bug fix surfaced by P3-C07 dogfood: real Claude Code PreToolUse
    payloads do NOT carry a `timestamp` field. The full adapter (P7-C01)
    falls back to an `iso_now()` sentinel when the field is absent.
    `timestamp` is read-but-not-carried on `CanonicalEvent` (ADR-RT-003 /
    DR3-C11)."""
    payload = _pretooluse_read_payload()
    del payload["timestamp"]
    event = parse(_encode(payload))
    # The sentinel is an ISO-8601 UTC string with ms precision; assert
    # the shape rather than the value (the value is wall-clock-now).
    assert isinstance(event.session_start_ts, str)
    assert event.session_start_ts.endswith("Z")
    assert "T" in event.session_start_ts


def test_parse_rejects_non_string_session_id():
    payload = _pretooluse_read_payload(session_id=12345)
    with pytest.raises(ValueError, match="session_id"):
        parse(_encode(payload))


def test_parse_rejects_non_object_tool_input():
    payload = _pretooluse_read_payload(tool_input="not a dict")
    with pytest.raises(ValueError, match="tool_input"):
        parse(_encode(payload))


def test_parse_rejects_missing_tool_input_for_pretooluse():
    payload = _pretooluse_read_payload()
    del payload["tool_input"]
    with pytest.raises(ValueError, match="tool_input"):
        parse(_encode(payload))


def test_parse_rejects_missing_tool_name_for_posttooluse():
    payload = _posttooluse_write_payload()
    del payload["tool_name"]
    with pytest.raises(ValueError, match="tool_name"):
        parse(_encode(payload))


def test_parse_rejects_missing_tool_input_for_posttooluse():
    payload = _posttooluse_write_payload()
    del payload["tool_input"]
    with pytest.raises(ValueError, match="tool_input"):
        parse(_encode(payload))


def test_parse_rejects_missing_tool_response_for_posttooluse():
    payload = _posttooluse_write_payload()
    del payload["tool_response"]
    with pytest.raises(ValueError, match="tool_response"):
        parse(_encode(payload))


# --- Open tool set + Stop + unsupported-kind rejection (P7-C01 full adapter)


def test_parse_accepts_stop_event_R13_C1():
    """R13 C-1 fix — Slice A's tool-sequence rule fires on `event = "Stop"`.
    The full adapter (P7-C01) handles Stop payloads (no tool, no tool_input,
    no tool_response). Event kinds outside the three canonical kinds
    (Notification, SessionStart, etc.) are rejected — see
    test_parse_rejects_unknown_event_kind."""
    payload = {
        "hook_event_name": "Stop",
        "session_id": "sess-stop-1",
        "timestamp": "2026-05-15T12:00:00.000Z",
    }
    event = parse(_encode(payload))

    assert event.kind == "Stop"
    assert event.tool is None
    assert dict(event.args) == {}
    assert event.result is None
    assert event.session_id == "sess-stop-1"
    assert event.session_start_ts == "2026-05-15T12:00:00.000Z"


def test_parse_accepts_stop_event_without_timestamp_R13_C1():
    """Stop payloads without `timestamp` fall back to iso_now() sentinel —
    same convention as PreToolUse (P3-C07 dogfood lesson)."""
    payload = {
        "hook_event_name": "Stop",
        "session_id": "sess-stop-2",
    }
    event = parse(_encode(payload))

    assert event.kind == "Stop"
    assert event.session_id == "sess-stop-2"
    # session_start_ts populated via iso_now sentinel — non-empty string
    assert isinstance(event.session_start_ts, str)
    assert event.session_start_ts.endswith("Z")


def test_parse_rejects_unknown_event_kind():
    payload = _pretooluse_read_payload(hook_event_name="Notification")
    with pytest.raises(ValueError, match="unsupported event"):
        parse(_encode(payload))


# --- UserPromptSubmit (P10-C01, ADR-RT-016) ---------------------------


def test_parse_accepts_user_prompt_submit_as_toolless_event():
    """ADR-RT-016 — `UserPromptSubmit` joins `Stop` in `_TOOLLESS_KINDS`.
    The dispatch state machine reserves this event for the LLM-visibility
    hook (no rule evaluation in v1)."""
    payload = {
        "hook_event_name": "UserPromptSubmit",
        "session_id": "sess-ups-1",
        "timestamp": "2026-05-24T10:00:00.000Z",
    }
    event = parse(_encode(payload))

    assert event.kind == "UserPromptSubmit"
    assert event.tool is None
    assert dict(event.args) == {}
    assert event.result is None
    assert event.session_id == "sess-ups-1"
    assert event.session_start_ts == "2026-05-24T10:00:00.000Z"


def test_parse_accepts_user_prompt_submit_without_timestamp():
    """Same fallback path as Stop: iso_now() sentinel when timestamp absent."""
    payload = {
        "hook_event_name": "UserPromptSubmit",
        "session_id": "sess-ups-2",
    }
    event = parse(_encode(payload))

    assert event.kind == "UserPromptSubmit"
    assert event.session_id == "sess-ups-2"
    assert isinstance(event.session_start_ts, str)
    assert "T" in event.session_start_ts
    assert event.session_start_ts.endswith("Z")


def test_parse_accepts_arbitrary_pretooluse_tool_P7_C01():
    """The tool set is open (P7-C01) — Bash, the tool the Slice A
    dogfood proved the stub rejected, now round-trips cleanly."""
    payload = _pretooluse_read_payload(
        tool_name="Bash", tool_input={"command": "log-expert.py --name=Fowler"}
    )
    event = parse(_encode(payload))
    assert event.kind == "PreToolUse"
    assert event.tool == "Bash"
    assert event.args["command"] == "log-expert.py --name=Fowler"


def test_parse_accepts_mcp_style_tool_name_P7_C01():
    """MCP tools carry dynamic names (`mcp__<server>__<tool>`); a closed
    allowlist could never enumerate them. The adapter records whatever
    fired."""
    payload = _pretooluse_read_payload(
        tool_name="mcp__claude_ai_Atlassian__getJiraIssue",
        tool_input={"issueKey": "ABC-123"},
    )
    event = parse(_encode(payload))
    assert event.tool == "mcp__claude_ai_Atlassian__getJiraIssue"


def test_parse_accepts_arbitrary_posttooluse_tool_P7_C01():
    payload = _posttooluse_write_payload(
        tool_name="Edit", tool_input={"file_path": "/tmp/x.py"}
    )
    event = parse(_encode(payload))
    assert event.kind == "PostToolUse"
    assert event.tool == "Edit"


def test_parse_rejects_empty_tool_name():
    payload = _pretooluse_read_payload(tool_name="")
    with pytest.raises(ValueError, match="non-empty"):
        parse(_encode(payload))


def test_parse_rejects_non_string_tool_name():
    payload = _pretooluse_read_payload(tool_name=123)
    with pytest.raises(ValueError, match="must be a string"):
        parse(_encode(payload))


# --- Realistic-fixture variant (TDD-3 — parsing domain) ------------------


def test_parse_accepts_utf8_bom_prefix():
    """UTF-8 BOM at start of stream — common when payloads cross OS boundaries."""
    payload = _pretooluse_read_payload()
    encoded = b"\xef\xbb\xbf" + _encode(payload)
    event = parse(encoded)
    assert event.kind == "PreToolUse"


def test_parse_accepts_trailing_whitespace():
    payload = _pretooluse_read_payload()
    encoded = _encode(payload) + b"\n\n  \t"
    event = parse(encoded)
    assert event.kind == "PreToolUse"


def test_parse_handles_very_long_file_path():
    long_path = "/tmp/" + "a" * 4000 + ".txt"
    payload = _pretooluse_read_payload(tool_input={"file_path": long_path})
    event = parse(_encode(payload))
    assert event.args["file_path"] == long_path


def test_parse_returns_read_only_args():
    """Predicates must not be able to mutate the parsed payload (McConnell —
    defensive at the boundary; adapter owns mutation safety)."""
    event = parse(_encode(_pretooluse_read_payload()))
    with pytest.raises(TypeError):
        event.args["file_path"] = "/etc/passwd"  # type: ignore[index]


def test_parse_returns_read_only_result():
    event = parse(_encode(_posttooluse_write_payload()))
    assert event.result is not None
    with pytest.raises(TypeError):
        event.result["success"] = False  # type: ignore[index]


def test_parse_rejects_empty_session_id():
    """Empty required string fields are rejected at the parse boundary
    (defensive: empty session_id would corrupt audit-record correlation)."""
    payload = _pretooluse_read_payload(session_id="")
    with pytest.raises(ValueError, match="session_id"):
        parse(_encode(payload))


def test_parse_empty_timestamp_falls_back_to_sentinel_P7_C01():
    """A present-but-malformed `timestamp` falls back to the `iso_now()`
    sentinel rather than raising (P7-C01 behaviour change from the stub).

    `timestamp` is a read-but-discarded field (ADR-RT-003 / §5.1) — the
    `CanonicalEvent` model does not carry it. Per the framework's
    fail-open posture (ADR-RT-001), a cosmetic defect on a discarded
    field MUST NOT hard-block a Claude Code session. The stub raised
    here; the full adapter sanitises (McConnell barricade / Nygard
    fail-open). Surfaced by P7-C01 Pass 1 review."""
    payload = _pretooluse_read_payload(timestamp="")
    event = parse(_encode(payload))
    assert event.kind == "PreToolUse"
    # Fallback produced a usable ISO-8601 UTC string, not the empty input.
    # Assert the shape the spec guarantees for `session_start_ts`
    # (ADR-RT-003 — "ISO-8601 UTC string"), mirroring the missing-
    # timestamp test, so a format regression in `iso_now()` is caught.
    assert event.session_start_ts != ""
    assert "T" in event.session_start_ts
    assert event.session_start_ts.endswith("Z")


def test_parse_non_string_timestamp_falls_back_to_sentinel_P7_C01():
    """Non-string `timestamp` (a wire-format defect) also falls back
    rather than raising — same rationale as the empty-string case."""
    payload = _pretooluse_read_payload(timestamp=1747000000)
    event = parse(_encode(payload))
    assert event.session_start_ts != ""
    assert "T" in event.session_start_ts
    assert event.session_start_ts.endswith("Z")


def test_malformed_timestamp_emits_stderr_advisory_CR6_2(capsys):
    """CR6-2 fix — a present-but-malformed `timestamp` falls back silently
    in value but emits one stderr advisory so the substitution is
    observable (no-silent-allows). An ABSENT timestamp is the normal case
    and stays silent — emitting on every hook fire would be noise."""
    parse(_encode(_pretooluse_read_payload(timestamp="")))
    assert "timestamp` field malformed" in capsys.readouterr().err

    parse(_encode(_pretooluse_read_payload(timestamp=1747000000)))
    assert "timestamp` field malformed" in capsys.readouterr().err

    payload = _pretooluse_read_payload()
    del payload["timestamp"]
    parse(_encode(payload))
    assert capsys.readouterr().err == ""  # absent → silent


def test_parse_rejects_empty_bytes():
    with pytest.raises(ValueError, match="malformed"):
        parse(b"")
