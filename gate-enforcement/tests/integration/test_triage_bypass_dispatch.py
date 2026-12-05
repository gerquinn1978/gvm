"""P4-C08 ★ `triage-bypass` predicate acceptance test (TDD-1 outside-in).

End-to-end via subprocess dispatch with a `Stop` event against a fixture
skill whose manifest declares a `triage-bypass` rule. The predicate
scans the session's audit log for finding-marker writes, disposition-
marker writes, and intervening `PreToolUse:AskUserQuestion` records.

Four scenarios (shared rule 28 — Review Finding Triage Is User-Owned):

1. **Bypass detected (block).** Finding write → disposition write with
   no `AskUserQuestion` between → `outcome=block`, exit 1.
2. **Proper triage (active).** Finding write → `AskUserQuestion` →
   disposition write → `outcome=pass`, `pass_kind=active`.
3. **No findings (vacuous).** Empty session → vacuous pass.
4. **Gate disabled by rule author (vacuous).** Same bypass shape as
   scenario 1 but `require_ask_user_question_between = false` → vacuous
   pass. The rule author has explicitly disabled the triage requirement.

TDD-1: this acceptance test is the FIRST deliverable in P4-C08.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_RULE_NAME = "triage-bypass-blocks-disposition-without-auq"
_SESSION = "triage-bypass-acceptance"


def _iso(ts: datetime) -> str:
    """ISO-8601 UTC with ms precision and trailing Z, matching iso_now()."""
    return ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z"


def _build_manifest(
    *,
    require_auq: bool = True,
    arg_path_denylist: list[str] | None = None,
    finding_marker_proximity_regex: str | None = None,
    proximity_window_chars: int | None = None,
) -> str:
    extras = ""
    if arg_path_denylist is not None:
        toml_list = "[" + ", ".join(f'"{p}"' for p in arg_path_denylist) + "]"
        extras += f"        arg_path_denylist = {toml_list}\n"
    if finding_marker_proximity_regex is not None:
        extras += (
            f'        finding_marker_proximity_regex = '
            f'"{finding_marker_proximity_regex}"\n'
        )
    if proximity_window_chars is not None:
        extras += f"        proximity_window_chars = {proximity_window_chars}\n"
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "Disposition writes must be preceded by AskUserQuestion when findings present"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "Stop"
        enforcement = "block"
        failure_mode = "triage-bypass"
        gated_artefact_or_tool = "review-disposition"

        [rules.predicate]
        type = "triage-bypass"

        [rules.predicate.config]
        finding_marker_regex = "\\\\[(Critical|Important)\\\\]"
        disposition_marker_regex = "(fix|defer|dismiss)"
        require_ask_user_question_between = {str(require_auq).lower()}
{extras}        """
    )


def _seed_write_record(
    *,
    audit_path: Path,
    content: str,
    file_path: str = "review.md",
) -> None:
    """Append a PreToolUse:Write record carrying author-supplied content."""
    record = {
        "v": 1,
        "ts": _iso(datetime.now(timezone.utc)),
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {"file_path": file_path, "content": content}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _seed_auq_record(*, audit_path: Path) -> None:
    """Append a PreToolUse:AskUserQuestion record."""
    record = {
        "v": 1,
        "ts": _iso(datetime.now(timezone.utc)),
        "outcome": "pass",
        "event": "PreToolUse:AskUserQuestion",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _setup_fixture(
    tmp_path: Path,
    *,
    require_auq: bool = True,
    arg_path_denylist: list[str] | None = None,
    finding_marker_proximity_regex: str | None = None,
    proximity_window_chars: int | None = None,
) -> tuple[Path, Path, Path, Path]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "triage-bypass-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _build_manifest(
            require_auq=require_auq,
            arg_path_denylist=arg_path_denylist,
            finding_marker_proximity_regex=finding_marker_proximity_regex,
            proximity_window_chars=proximity_window_chars,
        ),
        encoding="utf-8",
    )
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        (
            f"schema_version = 1\n"
            f'enabled_roots = ["{playground.as_posix()}"]\n'
        ),
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.touch()
    return skill_folder, config, registry, audit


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
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _read_last_audit_record(audit_path: Path) -> dict[str, Any]:
    lines = [
        line
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert lines, f"audit log is empty: {audit_path}"
    return json.loads(lines[-1])


_STOP_PAYLOAD: dict[str, object] = {
    "hook_event_name": "Stop",
    "session_id": _SESSION,
}


def test_triage_bypass_disposition_without_auq_blocks(tmp_path: Path) -> None:
    """Finding write → disposition write, no AUQ between → block (exit 1)."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_write_record(
        audit_path=audit,
        content="[Critical] missing test coverage at line 42",
        file_path="reviews/code-review-001.md",
    )
    _seed_write_record(
        audit_path=audit,
        content="Disposition: fix at HEAD",
        file_path="reviews/disposition.md",
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 1, (
        f"expected exit 1 (block), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["rule_name"] == _RULE_NAME
    assert record["outcome"] == "block", (
        f"expected outcome=block, got {record['outcome']!r}; record={record!r}"
    )
    reason = record.get("reason", "")
    assert "triage" in reason.lower() or "askuserquestion" in reason.lower() or "auq" in reason.lower(), (
        f"expected reason to name the triage gap; got {reason!r}"
    )


def test_triage_bypass_with_auq_between_passes_active(tmp_path: Path) -> None:
    """Finding → AUQ → disposition → active pass (exit 0)."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_write_record(
        audit_path=audit,
        content="[Important] confusing variable name in user.py",
        file_path="reviews/code-review-002.md",
    )
    _seed_auq_record(audit_path=audit)
    _seed_write_record(
        audit_path=audit,
        content="Disposition: defer to v1.2.0",
        file_path="reviews/disposition.md",
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "active", (
        f"expected pass_kind=active, got {record.get('pass_kind')!r}; record={record!r}"
    )


def test_triage_bypass_no_findings_in_session_is_vacuous(tmp_path: Path) -> None:
    """Empty session (no finding writes) → vacuous pass."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "vacuous", (
        f"expected pass_kind=vacuous, got {record.get('pass_kind')!r}; record={record!r}"
    )


def test_triage_bypass_gate_disabled_by_author_is_vacuous(
    tmp_path: Path,
) -> None:
    """`require_ask_user_question_between=false` disables the gate → vacuous.

    Same bypass shape as the first test (finding → disposition without
    AUQ), but the rule author has explicitly disabled the requirement.
    """
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, require_auq=False
    )
    _seed_write_record(
        audit_path=audit,
        content="[Critical] gate disabled by rule",
        file_path="reviews/code-review-003.md",
    )
    _seed_write_record(
        audit_path=audit,
        content="Disposition: fix",
        file_path="reviews/disposition.md",
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (pass), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "vacuous", (
        f"expected pass_kind=vacuous, got {record.get('pass_kind')!r}; record={record!r}"
    )


# --- P4-C08b — arg_path_denylist refinement (TDD-1 acceptance test) ----------


def test_finding_in_denied_path_does_not_fire_triage_bypass(
    tmp_path: Path,
) -> None:
    """P4-C08b: when ``arg_path_denylist`` matches the finding-marker write's
    artefact path, the finding is NOT counted — so a subsequent disposition
    write does not trigger a triage-bypass block. The Brooks structural fix
    encodes "this artefact is a review report being acted on" by path, not
    by substring presence.

    Live-dogfood evidence (2026-05-25): a Write to ``build/prompts/P7-C09.md``
    containing the literal token ``[Critical]`` (as documentation of the
    review-convergence loop) fired the rule warn; a subsequent commit
    message or test name containing the word ``fix`` tripped the disposition
    half. Path-scoping is the structural cure.
    """
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path,
        arg_path_denylist=["build/prompts/**", "specs/**"],
    )
    _seed_write_record(
        audit_path=audit,
        content=(
            "# Build Prompt: P7-C09\n"
            "Review pass-1 reports [Critical] / [Important] count; "
            "the convergence loop iterates until 0."
        ),
        file_path="build/prompts/P7-C09.md",
    )
    _seed_write_record(
        audit_path=audit,
        content="def test_fix_dispatch(): pass  # the fix lands here",
        file_path="src/x.py",
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (denied-path finding ignored → vacuous pass), "
        f"got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["rule_name"] == _RULE_NAME
    assert record["outcome"] == "pass", (
        f"expected outcome=pass, got {record['outcome']!r}; record={record!r}"
    )
    assert record["pass_kind"] == "vacuous", (
        f"expected pass_kind=vacuous (no countable findings), "
        f"got {record.get('pass_kind')!r}; record={record!r}"
    )


def test_proximity_regex_out_of_window_finding_does_not_block(
    tmp_path: Path,
) -> None:
    """P4-C08b: a finding-marker match without a proximity-regex match
    within the configured window is NOT counted, so a subsequent
    disposition write does not trigger triage-bypass.

    Integration coverage for the proximity-regex + proximity-window
    fields end-to-end (TOML → manifest → evaluate seam). Confirms the
    plumbing matches the unit-test logic.
    """
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path,
        finding_marker_proximity_regex="Severity:",
        proximity_window_chars=50,
    )
    far_filler = "x" * 500
    _seed_write_record(
        audit_path=audit,
        content=f"[Critical] solo bracket token\n{far_filler}\nSeverity: x",
        file_path="reviews/x.md",
    )
    _seed_write_record(
        audit_path=audit,
        content="Will fix at HEAD",
        file_path="src/x.py",
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"expected exit 0 (proximity not within window → finding ignored), "
        f"got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "vacuous"
