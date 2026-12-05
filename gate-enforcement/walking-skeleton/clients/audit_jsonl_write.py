"""Client wrapper for boundary 'audit-jsonl-write'.

Status: wired. Exercises the audit writer with a real fd write to a
tmp file, then reads it back — proves the JSONL append path end-to-end.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from gvm_hooks.audit import writer as audit_writer  # noqa: E402


def exercise() -> None:
    with tempfile.TemporaryDirectory(prefix="ws-audit-") as tmp:
        path = Path(tmp) / "audit.jsonl"
        record = {"v": 1, "ts": "2026-05-15T10:00:00.000Z", "outcome": "pass"}
        audit_writer.append(record, audit_path=path)
        line = path.read_text(encoding="utf-8").strip()
        assert json.loads(line) == record
