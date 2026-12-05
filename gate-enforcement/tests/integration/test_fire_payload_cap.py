"""TDD-1 acceptance test for P9-C05 — `fire` payload-size cap.

Drives `fire.main` end-to-end with a Write-shaped payload carrying an
oversize `tool_input.content`; reads the appended audit record back from
the JSONL file and asserts the tamper-evident truncation sentinel shape.

This is the outside-in user-facing acceptance test (Freeman & Pryce,
GOOS): it specifies the chunk's contract at the CLI surface, not at the
internal helper.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks.cli.fire import main as fire_main


def _read_records(audit_path: Path) -> list[dict[str, Any]]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def test_fire_truncates_oversize_write_content_to_sentinel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance: a PreToolUse:Write payload with 10 KB of content
    lands in the audit log with the `content` field replaced by the
    tamper-evident sentinel {_truncated, _size_bytes, _sha256}."""
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))

    oversize_content = "A" * 10_240  # 10 KB ASCII — bytes == codepoints
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {
            "file_path": "/tmp/some-large-file.txt",
            "content": oversize_content,
        },
        "session_id": "acceptance-test-session",
        "timestamp": "2026-05-22T12:00:00Z",
    }

    rc = fire_main(json.dumps(payload).encode("utf-8"))

    assert rc == 0
    records = _read_records(audit_path)
    assert len(records) == 1
    record = records[0]

    content_field = record["context"]["args"]["content"]
    assert isinstance(content_field, dict), (
        f"expected sentinel dict, got {type(content_field).__name__}"
    )
    assert content_field["_truncated"] is True
    assert content_field["_size_bytes"] == 10_240
    expected_hash = hashlib.sha256(oversize_content.encode("utf-8")).hexdigest()
    assert content_field["_sha256"] == expected_hash
    assert len(content_field["_sha256"]) == 64


def test_fire_passes_through_under_cap_content_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance: a PreToolUse:Write payload with small content lands
    verbatim in the audit log — no sentinel, no surprise truncation."""
    audit_path = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_AUDIT_PATH", str(audit_path))

    small_content = "hello, world"
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {
            "file_path": "/tmp/small-file.txt",
            "content": small_content,
        },
        "session_id": "acceptance-test-session",
        "timestamp": "2026-05-22T12:00:00Z",
    }

    rc = fire_main(json.dumps(payload).encode("utf-8"))

    assert rc == 0
    records = _read_records(audit_path)
    assert len(records) == 1
    assert records[0]["context"]["args"]["content"] == small_content
