"""Hard Gate 8 acceptance smoke for end-of-run summary on Stop — P6-C05b.

TDD-1 outside-in: this test is the FIRST deliverable. Red proves the Stop
event currently emits no structured summary block; Green proves the chunk
delivered the GE-24 + GE-25 contract end-to-end.

The summary surface is `sys.stderr` (per ADR-OB-004 §4.2 — Claude Code's
hook integration surfaces stderr inline at skill completion). Each test
invokes `python -m gvm_hooks dispatch` via subprocess with a Stop payload
and asserts the four required section headers + the
`active_pass`/`pass_through` distinction appear on stderr.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"


def _now_iso() -> str:
    """Wall-clock ISO-8601 UTC with ms precision. Matches audit-record wire format."""
    n = datetime.now(timezone.utc)
    return n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Construct playground, skill folder, config, registry, audit paths.

    Returns (skill_folder, config_path, registry_path, audit_path).
    The skill folder has SKILL.no-rules so dispatch on Stop hits the
    `explicitly-no-rules` post-stage1 path — which is the path Slice A
    actually exercises until a Stop rule is authored.
    """
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "summary-smoke"
    skill_folder.mkdir(parents=True)
    # SKILL.no-rules marker so dispatch reaches stage 2 and emits
    # outcome=explicitly-no-rules (a post-stage-1 path that still has
    # event built — required for the summary to fire on Stop).
    (skill_folder / "SKILL.no-rules").write_text("", encoding="utf-8")
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    return skill_folder, config, registry, audit


def _write_audit_records(audit: Path, records: list[dict]) -> None:
    audit.parent.mkdir(parents=True, exist_ok=True)
    with audit.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _pass_record(
    *,
    session_id: str,
    pass_kind: str | None,
    skill_id: str = "summary-smoke",
    rule_name: str = "rule-a",
    latency_ms: int = 25,
) -> dict:
    return {
        "v": 1,
        "ts": _now_iso(),
        "monotonic_ns": 1_000_000_000,
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event": "PreToolUse:Read",
        "outcome": "pass",
        "reason": "",
        "context": {},
        "predicate_context": None,
        "latency_ms": latency_ms,
        "runtime_version": "0.1.0",
        "failure_mode": "protocol-drift",
        "pass_kind": pass_kind,
    }


def _run_dispatch(
    *,
    cwd: Path,
    config_path: Path,
    registry_path: Path,
    audit_path: Path,
    payload: dict[str, object],
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env["GVM_CONFIG_PATH"] = str(config_path)
    env["GVM_REGISTRY_PATH"] = str(registry_path)
    env["GVM_AUDIT_PATH"] = str(audit_path)
    env["PYTHONPATH"] = str(SRC)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


# --- TC-GE-24-01 — Four section headers present on Stop -----------------


def test_summary_emitted_on_stop_event_TC_GE_24_01(tmp_path: Path) -> None:
    """Stop event triggers structured stderr summary with all four sections."""
    skill, config, registry, audit = _setup_fixture(tmp_path)
    session = "summary-smoke-01"
    # Pre-seed one active-pass record from earlier in the session so
    # the summary has something to count beyond the Stop event itself.
    _write_audit_records(
        audit,
        [_pass_record(session_id=session, pass_kind="active")],
    )
    payload = {"hook_event_name": "Stop", "session_id": session}
    result = _run_dispatch(
        cwd=skill,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    stderr = result.stderr.decode("utf-8", "replace")
    # Four required section headers per TC-GE-24-01.
    assert "Rules Evaluated" in stderr, f"missing Rules Evaluated header; stderr={stderr!r}"
    assert "Predicate Verdicts" in stderr, f"missing Predicate Verdicts header; stderr={stderr!r}"
    assert "Enforcement Actions Taken" in stderr, (
        f"missing Enforcement Actions Taken header; stderr={stderr!r}"
    )
    assert "Exit Assertion Results" in stderr, (
        f"missing Exit Assertion Results header; stderr={stderr!r}"
    )
    # Negative contract (TC-GE-24-01 line 542 verbatim): summary MUST NOT
    # collapse to a generic 'OK' or 'Done' line with no breakdown. Anchor
    # on a full-line pattern so a regression that prints OK/Done as the
    # sole content of any line is caught (Pass 1 I-2 fix — replaced a
    # tautological always-pass assertion with a whole-block regex).
    assert not re.search(r"(?m)^\s*(OK|Done)\s*$", stderr), (
        f"summary regressed to a bare OK/Done line; stderr={stderr!r}"
    )
    # active_pass / pass_through partition visible.
    assert "active_pass" in stderr, f"missing active_pass count; stderr={stderr!r}"
    assert "pass_through" in stderr, f"missing pass_through count; stderr={stderr!r}"


# --- TC-GE-25-01 — Active-pass vs pass-through distinction --------------


def test_summary_distinguishes_active_pass_from_pass_through_TC_GE_25_01(
    tmp_path: Path,
) -> None:
    """Mix of active-pass and pass-through records → counted separately."""
    skill, config, registry, audit = _setup_fixture(tmp_path)
    session = "summary-smoke-25-01"
    _write_audit_records(
        audit,
        [
            _pass_record(session_id=session, pass_kind="active"),
            _pass_record(session_id=session, pass_kind="vacuous"),
            _pass_record(session_id=session, pass_kind="vacuous"),
        ],
    )
    payload = {"hook_event_name": "Stop", "session_id": session}
    result = _run_dispatch(
        cwd=skill,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    stderr = result.stderr.decode("utf-8", "replace")
    assert "active_pass=1" in stderr, f"expected active_pass=1; stderr={stderr!r}"
    assert "pass_through=2" in stderr, f"expected pass_through=2; stderr={stderr!r}"
    # Negative contract per TC-GE-25-01: MUST NOT collapse to passed=3.
    assert "passed=3" not in stderr, (
        f"summary regressed to aggregate passed= count; stderr={stderr!r}"
    )


# --- R13 I-5 — Section headers always present, zero-count when empty ----


def test_summary_section_headers_present_when_no_tail_checks_R13_I_5(
    tmp_path: Path,
) -> None:
    """Slice A — no tail-check records → headers still emit with zero counts."""
    skill, config, registry, audit = _setup_fixture(tmp_path)
    session = "summary-smoke-r13-i5"
    _write_audit_records(
        audit, [_pass_record(session_id=session, pass_kind="active")]
    )
    payload = {"hook_event_name": "Stop", "session_id": session}
    result = _run_dispatch(
        cwd=skill,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    stderr = result.stderr.decode("utf-8", "replace")
    # Tail-check section header present even though no tail-check records exist.
    assert "Exit Assertion Results" in stderr, (
        f"R13 I-5: Exit Assertion Results header MUST appear with zero count "
        f"when no tail-check records exist; stderr={stderr!r}"
    )
    assert "Enforcement Actions Taken" in stderr


# --- TC-GE-24-02 — Inline, not a log-file pointer -----------------------


def test_summary_inline_not_log_file_reference_TC_GE_24_02(tmp_path: Path) -> None:
    """Summary body is inline content, not a `see ~/.claude/gvm/last-run.log`-style pointer."""
    skill, config, registry, audit = _setup_fixture(tmp_path)
    session = "summary-smoke-24-02"
    _write_audit_records(
        audit, [_pass_record(session_id=session, pass_kind="active")]
    )
    payload = {"hook_event_name": "Stop", "session_id": session}
    result = _run_dispatch(
        cwd=skill,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=payload,
    )
    stderr = result.stderr.decode("utf-8", "replace")
    # Negative contract per TC-GE-24-02: MUST NOT point at a log file
    # without inline content. Two independent positive assertions —
    # avoids the always-pass disjunction-with-negation pattern from
    # P6-C06-min Pass 1 I-1 (Pass 1 I-1 fix here).
    assert "see ~/.claude/gvm/last-run.log" not in stderr, (
        f"summary regressed to a log-file pointer; stderr={stderr!r}"
    )
    assert "for details" not in stderr, (
        f"summary contains 'for details' phrasing — possible log-pointer "
        f"regression; stderr={stderr!r}"
    )
    # Positive: the structured block IS present inline.
    assert "Rules Evaluated" in stderr, (
        f"summary inline structured block missing; stderr={stderr!r}"
    )
