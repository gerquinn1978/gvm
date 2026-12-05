"""P3-C06 ★ Audit-corruption acceptance suite (TC-GE-N8-01 / TC-GE-N8-02).

Drives `python -m gvm_hooks dispatch` via subprocess against a
pre-corrupted audit log and asserts the user-facing contract:

- exit code 1 (BLOCK) on any corrupt tail
- stderr names the audit log path
- stderr identifies the failing field (missing `v`, `ts`, or `outcome`)
- stderr contains the literal phrase `last line not parseable as JSON`
  for the truncated-record case
- the audit log is NOT appended to after corruption is detected

These tests close the `Demanded by` cell for `audit.writer.append` in
the wiring matrix — the seam shipped in P3-C02 is consumed here by an
end-to-end test that proves the dispatch CLI's stderr surface honours
TC-GE-N8.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_PAYLOAD: dict[str, object] = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Read",
    "tool_input": {"file_path": "./some-file.txt"},
    "session_id": "audit-corruption-test",
}


def _manifest(name: str = "noop-passthrough") -> str:
    """A minimal rule whose predicate always passes so dispatch reaches
    stage 6 (audit write). The artefact-existence predicate with
    must_exist=false against a non-existent path is the simplest pass.
    """
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "audit-corruption acceptance"

        [[rules]]
        name = "{name}"
        event = "PreToolUse:Read"
        enforcement = "block"
        failure_mode = "schema-discipline"
        gated_artefact_or_tool = "Read"

        [rules.predicate]
        type = "artefact-existence"

        [rules.predicate.config]
        must_exist = false
        path = "/nonexistent/path/that/should/not/exist/p3c06"
        """
    )


def _setup(
    tmp_path: Path, *, corrupt_tail_bytes: bytes
) -> tuple[Path, Path, Path, Path]:
    """Build playground + skill folder + config + pre-corrupted audit.

    Returns (skill_folder, config, registry, audit_path).
    """
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "audit-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(_manifest(), encoding="utf-8")

    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    # Pre-write the corrupt tail BEFORE dispatch runs.
    audit.write_bytes(corrupt_tail_bytes)
    return skill_folder, config, registry, audit


def _run_dispatch(
    *,
    cwd: Path,
    config_path: Path,
    registry_path: Path,
    audit_path: Path,
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env["GVM_CONFIG_PATH"] = str(config_path)
    env["GVM_REGISTRY_PATH"] = str(registry_path)
    env["GVM_AUDIT_PATH"] = str(audit_path)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(_PAYLOAD).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def test_dispatch_blocks_with_shape_corruption_TC_GE_N8_01(tmp_path: Path) -> None:
    """TC-GE-N8-01: last line parses as JSON but is missing `outcome`.

    Exit 1, stderr names the audit path and the missing field, audit is
    not appended."""
    # Syntactically-valid JSON, missing the `outcome` field (also missing
    # other required fields, but `v` and `ts` are present so the
    # first-missing-wins discriminator should land on `outcome`).
    corrupt = b'{"v":1,"ts":"2026-05-15T00:00:00Z"}\n'
    skill_folder, config, registry, audit = _setup(tmp_path, corrupt_tail_bytes=corrupt)
    initial_line_count = len(audit.read_bytes().splitlines())

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
    )

    stderr = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 1, (
        f"expected exit 1 (BLOCK) on audit corruption; got {result.returncode}; "
        f"stderr={stderr!r}"
    )
    assert "corrupt" in stderr, f"stderr must contain 'corrupt'; got {stderr!r}"
    assert str(audit) in stderr, (
        f"stderr must contain audit path {audit!s}; got {stderr!r}"
    )
    assert "outcome" in stderr, (
        f"stderr must name the missing field 'outcome'; got {stderr!r}"
    )
    final_line_count = len(audit.read_bytes().splitlines())
    assert final_line_count == initial_line_count, (
        f"audit MUST NOT be appended after corruption; "
        f"initial={initial_line_count}, final={final_line_count}"
    )


def test_dispatch_blocks_with_truncated_last_line_TC_GE_N8_02(tmp_path: Path) -> None:
    """TC-GE-N8-02: last line is a partial JSON record (no closing brace,
    no newline). stderr MUST contain the literal phrase
    `last line not parseable as JSON` and the file path."""
    corrupt = b'{"rule":"GE-1","verdict":'
    skill_folder, config, registry, audit = _setup(tmp_path, corrupt_tail_bytes=corrupt)
    initial_bytes = audit.read_bytes()

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
    )

    stderr = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 1, (
        f"expected exit 1 on truncated tail; got {result.returncode}; stderr={stderr!r}"
    )
    assert "last line not parseable as JSON" in stderr, (
        f"stderr must contain the literal phrase 'last line not parseable as JSON'; "
        f"got {stderr!r}"
    )
    assert str(audit) in stderr, (
        f"stderr must contain audit path {audit!s}; got {stderr!r}"
    )
    final_bytes = audit.read_bytes()
    assert final_bytes == initial_bytes, (
        "audit bytes MUST NOT change after truncated-tail detection; "
        f"initial={initial_bytes!r}, final={final_bytes!r}"
    )


def test_dispatch_blocks_with_missing_v_field(tmp_path: Path) -> None:
    """Discriminator variant: when `v` is missing, stderr names 'v'.

    First-missing-wins per `audit.outcomes.REQUIRED_TAIL_FIELDS = ("v", "ts", "outcome")`
    order — `v` is checked first so it surfaces even when `ts` and
    `outcome` are also absent."""
    corrupt = b'{"ts":"2026-05-15T00:00:00Z","outcome":"pass"}\n'
    skill_folder, config, registry, audit = _setup(tmp_path, corrupt_tail_bytes=corrupt)

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
    )

    stderr = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 1
    # Pin the literal contract phrase from `_AUDIT_CORRUPT_PHRASES`. A
    # disjunction of fuzzy substrings would silently accept a future
    # phrase rewrite that drops the field name (P3-C06 R1 I-3).
    assert "missing required field 'v'" in stderr, (
        f"stderr must contain the literal phrase \"missing required field 'v'\"; "
        f"got {stderr!r}"
    )


def test_dispatch_blocks_with_missing_ts_field(tmp_path: Path) -> None:
    """Discriminator variant: `v` present, `ts` missing → stderr names 'ts'.

    Asserts the exact contract phrase (P3-C06 R1 I-3 fix)."""
    corrupt = b'{"v":1,"outcome":"pass"}\n'
    skill_folder, config, registry, audit = _setup(tmp_path, corrupt_tail_bytes=corrupt)

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
    )

    stderr = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 1
    assert "missing required field 'ts'" in stderr, (
        f"stderr must contain the literal phrase \"missing required field 'ts'\"; "
        f"got {stderr!r}"
    )
