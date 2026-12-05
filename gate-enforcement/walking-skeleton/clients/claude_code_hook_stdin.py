"""Client wrapper for boundary 'claude-code-hook-stdin'.

Status: wired. Exercises the host adapter against a realistic payload —
the same shape the production hook receives on stdin.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from gvm_hooks.host_adapter import claude_code  # noqa: E402


_REAL_PAYLOAD = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "/tmp/walking-skeleton-probe"},
    "session_id": "walking-skeleton-session",
    "timestamp": "2026-05-15T10:00:00Z",
}


def exercise() -> None:
    event = claude_code.parse(json.dumps(_REAL_PAYLOAD).encode("utf-8"))
    assert event.kind == "PreToolUse"
    assert event.tool == "Read"
