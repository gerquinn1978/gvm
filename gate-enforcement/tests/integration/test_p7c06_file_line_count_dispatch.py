"""P7-C06 ★ `file-line-count` tail-check acceptance test (TDD-1 outside-in).

End-to-end via subprocess dispatch with a fixture skill whose manifest
declares one ``PreToolUse:Bash`` rule (so baseline capture fires) and
one ``[[tail_check]]`` block with ``assertion.type = "file-line-count"``.

Scenarios:

1. **Happy path (``tail-check-pass``)** — PreToolUse fires with the
   artefact at baseline size B; ``output.md`` is grown by ≥3 lines
   before Stop; Stop fires; one audit record with
   ``outcome="tail-check-pass"`` is appended; dispatch exit 0.

2. **Failing path (``tail-check-fail``)** — same setup, ``output.md``
   grows by <3 lines (or shrinks); Stop fires; one audit record with
   ``outcome="tail-check-fail"`` is appended; dispatch exit 1; the
   stderr names the failing tail-check.

3. **Baseline absent at Stop — manifest-load reject** — a manifest
   declaring ``file-line-count`` with ``baseline = "session_start"``
   but no PreToolUse rule must be rejected at manifest-load (per
   §5.1 "Baseline absent at Stop" / ``manifest._check_baseline_capture_reachability``).
   The check already exists; this scenario verifies it fires for
   ``file-line-count`` now that the type is registered.

Sibling to ``test_p7c09_tail_check_dispatch.py`` (which covers
``content-shape``). Test isolation: separate session id to avoid
cross-test baseline leakage.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any


_RULE_NAME = "p7c06-noop-pretooluse-bash"
_TAIL_CHECK_NAME = "output-md-grows-by-three-lines"
_SESSION = "p7c06-file-line-count-acceptance"


def _build_manifest(*, with_pretooluse: bool = True) -> str:
    """Manifest with optional PreToolUse rule + file-line-count tail-check.

    When ``with_pretooluse=False``, the manifest declares only the
    tail-check — exercising the §5.1 reachability fail-fast.
    """
    if with_pretooluse:
        event_kind = "PreToolUse:Bash"
    else:
        # PostToolUse is NOT a baseline-capture trigger (per
        # is_baseline_capture_trigger in baselines.py — only PreToolUse).
        # Having SOME rule keeps the manifest structurally valid so the
        # baseline-reachability check is what surfaces, not the rules-
        # required check.
        event_kind = "PostToolUse:Bash"
    pretooluse_block = textwrap.dedent(
        f"""\
        [[rules]]
        name = "{_RULE_NAME}"
        event = "{event_kind}"
        enforcement = "warn"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Bash"

        [rules.predicate]
        type = "tool-sequence"

        [rules.predicate.config]
        after_tool = "Read"
        within_next_n_calls = 10
        """
    )

    tail_check_block = textwrap.dedent(
        f"""\

        [[tail_check]]
        name = "{_TAIL_CHECK_NAME}"
        artefact = "output.md"
        description = "Output must grow ≥3 lines from session start."

        [tail_check.assertion]
        type = "file-line-count"

        [tail_check.assertion.config]
        expect_growth_at_least = 3
        baseline = "session_start"
        """
    )

    header = textwrap.dedent(
        """\
        schema_version = 1
        description = "P7-C06 acceptance fixture — file-line-count tail-check."

        """
    )
    return header + pretooluse_block + tail_check_block


def _setup_fixture(
    tmp_path: Path,
    *,
    manifest_body: str,
    output_md_body: str | None = None,
) -> tuple[Path, Path, Path, Path, Path]:
    """Return (skill_folder, config, registry, audit, baselines_dir)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "p7c06-file-line-count-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(manifest_body, encoding="utf-8")
    if output_md_body is not None:
        (skill_folder / "output.md").write_text(output_md_body, encoding="utf-8")

    gvm = tmp_path / "gvm"
    gvm.mkdir(parents=True, exist_ok=True)
    config = gvm / "config.toml"
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = gvm / "registered-skills.json"
    audit = gvm / "audit.jsonl"
    audit.touch()
    baselines_dir = gvm / "baselines"
    baselines_dir.mkdir(parents=True, exist_ok=True)
    return skill_folder, config, registry, audit, baselines_dir


def _run_dispatch(
    *,
    cwd: Path,
    config_path: Path,
    registry_path: Path,
    audit_path: Path,
    baselines_dir: Path,
    payload: dict[str, object],
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env["GVM_CONFIG_PATH"] = str(config_path)
    env["GVM_REGISTRY_PATH"] = str(registry_path)
    env["GVM_AUDIT_PATH"] = str(audit_path)
    env["GVM_BASELINES_DIR"] = str(baselines_dir)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _read_audit_records(audit_path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _bash_payload() -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "log-expert.py --name=Brooks"},
        "session_id": _SESSION,
    }


def _stop_payload() -> dict[str, object]:
    return {
        "hook_event_name": "Stop",
        "session_id": _SESSION,
    }


# ---------------------------------------------------------------------------
# Scenario 1: Happy path — file grows by ≥3 lines → tail-check-pass
# ---------------------------------------------------------------------------


def test_stop_tail_check_passes_when_file_grew_by_required_lines(
    tmp_path: Path,
) -> None:
    """PreToolUse captures baseline (1 line); Stop sees 4 lines → growth=3 → pass."""
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_manifest(with_pretooluse=True),
        output_md_body="line one\n",
    )

    pre_result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_bash_payload(),
    )
    assert pre_result.returncode == 0, (
        f"PreToolUse fire failed: rc={pre_result.returncode} "
        f"stderr={pre_result.stderr.decode('utf-8', 'replace')!r}"
    )

    # Grow the file by 3 lines (1 → 4 lines).
    (skill_folder / "output.md").write_text(
        "line one\nline two\nline three\nline four\n",
        encoding="utf-8",
    )

    stop_result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_stop_payload(),
    )
    assert stop_result.returncode == 0, (
        f"Stop should exit 0 on tail-check-pass; got {stop_result.returncode}; "
        f"stderr={stop_result.stderr.decode('utf-8', 'replace')!r}"
    )

    records = _read_audit_records(audit)
    tail_check_records = [
        r for r in records if r.get("outcome", "").startswith("tail-check")
    ]
    assert len(tail_check_records) == 1, (
        f"expected exactly one tail-check audit record; got {tail_check_records!r}"
    )
    record = tail_check_records[0]
    assert record["outcome"] == "tail-check-pass", (
        f"expected outcome=tail-check-pass; got {record['outcome']!r}; record={record!r}"
    )
    observed = record.get("context", {}).get("observed", {})
    assert observed.get("baseline_line_count") == 1, (
        f"observed.baseline_line_count must echo capture-time value (1); got {observed!r}"
    )
    assert observed.get("current_line_count") == 4, (
        f"observed.current_line_count must echo Stop-time value (4); got {observed!r}"
    )
    assert observed.get("growth") == 3, (
        f"observed.growth must equal current - baseline (3); got {observed!r}"
    )


# ---------------------------------------------------------------------------
# Scenario 2: Failing path — file grows by <3 lines → tail-check-fail
# ---------------------------------------------------------------------------


def test_stop_tail_check_fails_when_growth_below_threshold(tmp_path: Path) -> None:
    """Baseline=1 line, Stop=2 lines → growth=1 < 3 → fail, exit 1."""
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_manifest(with_pretooluse=True),
        output_md_body="line one\n",
    )

    pre_result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_bash_payload(),
    )
    assert pre_result.returncode == 0

    # Grow by only 1 line (below the threshold of 3).
    (skill_folder / "output.md").write_text("line one\nline two\n", encoding="utf-8")

    stop_result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_stop_payload(),
    )
    assert stop_result.returncode == 1, (
        f"expected exit 1 on tail-check-fail; got {stop_result.returncode}; "
        f"stderr={stop_result.stderr.decode('utf-8', 'replace')!r}"
    )

    records = _read_audit_records(audit)
    tail_check_records = [
        r for r in records if r.get("outcome", "").startswith("tail-check")
    ]
    assert len(tail_check_records) == 1
    assert tail_check_records[0]["outcome"] == "tail-check-fail"

    stderr_text = stop_result.stderr.decode("utf-8", "replace")
    assert _TAIL_CHECK_NAME in stderr_text, (
        f"stderr should name the failing tail-check; got {stderr_text!r}"
    )


# ---------------------------------------------------------------------------
# Scenario 3: Baseline absent at Stop — manifest-load reject
# ---------------------------------------------------------------------------


def test_manifest_load_rejects_file_line_count_without_pretooluse_rule(
    tmp_path: Path,
) -> None:
    """§5.1 fail-fast: growth-style tail-check requires a baseline-capture trigger.

    The check already exists for any type in ``_GROWTH_STYLE_ASSERTION_TYPES``;
    this scenario verifies it fires for ``file-line-count`` once the type
    is registered.
    """
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_manifest(with_pretooluse=False),
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_stop_payload(),
    )
    assert result.returncode != 0, (
        "manifest declaring file-line-count without PreToolUse rule must be rejected"
    )
    stderr_text = result.stderr.decode("utf-8", "replace").lower()
    assert "baseline" in stderr_text or "pretooluse" in stderr_text, (
        f"stderr should diagnose the baseline-capture gap; got {stderr_text!r}"
    )
