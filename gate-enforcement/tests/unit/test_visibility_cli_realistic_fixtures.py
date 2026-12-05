"""TDD-3 realistic-fixture variant for `visibility_handler emit` — P10-C03.

Per `/gvm-build` SKILL.md §TDD-3 catalogue, this chunk's domain is
**parsing** (the emit handler parses host stdin payload). The shapes the
engineer's synthetic happy-path mental model does NOT anticipate:

- malformed JSON on stdin (truncated, trailing comma, single-quote)
- mixed encodings (UTF-8 BOM, embedded Latin-1 bytes)
- missing required fields (no `session_id`, no `hook_event_name`)
- very long stdin payloads (cap-and-collapse vs unbounded read)
- empty stdin (zero bytes)

Every path MUST fail-open (exit 0) per ADR-RT-001 (don't break Claude
Code) AND MUST write exactly one audit record per fire (ADR-RT-011
invariant exception) so operators are not flying blind on host garbage.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from gvm_hooks.observability.cli import visibility_handler


@pytest.fixture
def env_paths(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills_root"
    skills_root.mkdir(exist_ok=True)
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f'schema_version = 1\nenabled_roots = ["{skills_root.as_posix()}"]\n',
        encoding="utf-8",
    )
    audit = tmp_path / "hook-audit.jsonl"
    monkeypatch.setenv("GVM_CONFIG_PATH", cfg.as_posix())
    monkeypatch.setenv("GVM_AUDIT_PATH", audit.as_posix())
    monkeypatch.setenv(
        "GVM_REGISTRY_PATH", (tmp_path / "registered-skills.json").as_posix()
    )
    return {"config": cfg, "audit": audit, "tmp": tmp_path}


class _StdinBytes:
    def __init__(self, data: bytes) -> None:
        self.buffer = io.BytesIO(data)


def _audit_outcomes(audit_path: Path) -> list[str]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)["outcome"]
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def _expect_fail_open_visibility_empty(rc, capsys, audit_path):
    """Every realistic-fixture path: exit 0, no envelope on stdout, one
    visibility-empty record written for the invariant."""
    assert rc == 0
    assert capsys.readouterr().out == ""
    outcomes = _audit_outcomes(audit_path)
    assert outcomes == ["visibility-empty"]


def test_emit_malformed_json_truncated(env_paths, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "stdin", _StdinBytes(b'{"hook_event_name": "UserPromptSubmit"')
    )
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_parse_failure_record_uses_pre_stage_1_sentinels(
    env_paths, monkeypatch, capsys
):
    """Pass-2 MIN-P2-1: parse-failure path MUST carry the canonical
    pre-stage-1 sentinels (`<unknown-pre-stage-1>` for session_id +
    skill_id; `<runtime-pre-stage-1>` for event; `protocol-drift` for
    failure_mode) per observability §5.1, so consumers filtering on the
    pre-stage-1 sentinel observe these records too."""
    monkeypatch.setattr(
        sys, "stdin", _StdinBytes(b"not valid json at all")
    )
    rc = visibility_handler(["emit"])
    assert rc == 0
    lines = [
        json.loads(ln)
        for ln in env_paths["audit"].read_text(encoding="utf-8").splitlines()
        if ln
    ]
    assert len(lines) == 1
    rec = lines[0]
    assert rec["session_id"] == "<unknown-pre-stage-1>"
    assert rec["skill_id"] == "<unknown-pre-stage-1>"
    assert rec["event"] == "<runtime-pre-stage-1>"
    assert rec["failure_mode"] == "protocol-drift"


def test_emit_malformed_json_trailing_comma(env_paths, monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "stdin",
        _StdinBytes(
            b'{"hook_event_name": "UserPromptSubmit", "session_id": "x",}'
        ),
    )
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_missing_session_id_field(env_paths, monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "stdin",
        _StdinBytes(b'{"hook_event_name": "UserPromptSubmit"}'),
    )
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_missing_hook_event_name_field(env_paths, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "stdin", _StdinBytes(b'{"session_id": "x"}')
    )
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_unsupported_event_kind(env_paths, monkeypatch, capsys):
    # `Notification` is a real Claude Code hook event but not in
    # `_CANONICAL_KINDS` — host adapter raises ValueError.
    monkeypatch.setattr(
        sys,
        "stdin",
        _StdinBytes(
            b'{"hook_event_name": "Notification", "session_id": "x"}'
        ),
    )
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_empty_stdin(env_paths, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", _StdinBytes(b""))
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_non_utf8_bytes_in_payload(env_paths, monkeypatch, capsys):
    # Latin-1 0xE9 in the middle of the JSON — JSON parse fails
    # (decode-then-load) before reaching the validator.
    monkeypatch.setattr(
        sys,
        "stdin",
        _StdinBytes(
            b'{"hook_event_name": "UserPromptSubmit", "session_id": "caf\xe9"}'
        ),
    )
    rc = visibility_handler(["emit"])
    _expect_fail_open_visibility_empty(rc, capsys, env_paths["audit"])


def test_emit_with_utf8_bom(env_paths, monkeypatch, capsys):
    # UTF-8 BOM prefix — strict JSON parsers reject; host adapter raises.
    bom_payload = (
        b"\xef\xbb\xbf"
        + b'{"hook_event_name": "UserPromptSubmit", "session_id": "x"}'
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(bom_payload))
    rc = visibility_handler(["emit"])
    # BOM-prefixed payload may either fail to parse (visibility-empty)
    # OR be accepted (visibility-empty too, because no audit data).
    # Either way: fail-open + invariant intact + no envelope.
    assert rc == 0
    assert capsys.readouterr().out == ""
    outcomes = _audit_outcomes(env_paths["audit"])
    assert outcomes == ["visibility-empty"]


def test_emit_very_long_stdin_payload(env_paths, monkeypatch, capsys):
    # Pathological 1 MiB payload — must not OOM, must not hang.
    huge = (
        b'{"hook_event_name": "UserPromptSubmit", "session_id": "'
        + b"x" * (1024 * 1024)
        + b'"}'
    )
    monkeypatch.setattr(sys, "stdin", _StdinBytes(huge))
    rc = visibility_handler(["emit"])
    # Parses successfully; audit log empty so visibility-empty.
    assert rc == 0
    assert capsys.readouterr().out == ""
    outcomes = _audit_outcomes(env_paths["audit"])
    assert outcomes == ["visibility-empty"]
