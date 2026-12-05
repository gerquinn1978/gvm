"""P7-C09 ★ Tail-check Stop-event executor acceptance test (TDD-1 outside-in).

End-to-end via subprocess dispatch with a fixture skill whose manifest
declares one ``PreToolUse:Bash`` rule (so a baseline-capture fire happens)
and one ``[[tail_check]]`` block targeting ``output.md`` with a
``content-shape`` assertion (``must_match_regex``).

This is the FIRST deliverable in P7-C09 (TDD-1 mandatory — user-facing
chunk; no ADR-MH-04 exemption). Unit tests fall out of this test's
structural failures (Freeman & Pryce, *Growing Object-Oriented Software,
Guided by Tests*).

Scenarios:

1. **Happy path (``tail-check-pass``)** — PreToolUse fires, baseline
   captured; ``output.md`` is written with content matching the regex;
   Stop fires, ``tail_check.run_all`` evaluates the assertion, one audit
   record with ``outcome="tail-check-pass"`` is appended; dispatch exit
   code 0; the per-session baseline file is removed by ``baselines.cleanup``.

2. **Failing path (``tail-check-fail``)** — same setup, ``output.md``
   content does NOT match the regex; Stop fires, one audit record with
   ``outcome="tail-check-fail"`` is appended; dispatch exit code 1; the
   stderr contains the failure reason.

3. **Manifest schema rejection** — a manifest with a malformed
   ``[[tail_check]]`` block (missing ``name``) is rejected at manifest-load
   with ``ManifestError`` surfaced as a non-zero exit code; covers the
   forward-note §P7-C09 #1 mandate that ``_passthrough_tail_checks``
   silent allow be replaced with structured rejection.

4. **No tail-checks declared** — a manifest with no ``[[tail_check]]``
   blocks runs the per-rule loop normally on Stop, ``run_all`` returns an
   empty tuple, no tail-check audit records are appended.

Note: the §5.1 "Baseline absent at Stop" fail-fast check (growth-style
tail-check declared without PreToolUse rule) is in place in
``manifest._check_baseline_capture_reachability`` but is not exercised
at the integration level here — Slice I ships ``content-shape`` only
(stateless), and the growth-style assertion types (``paired-files``,
``file-line-count``) are not yet registered. The check is unit-tested
directly in ``tests/unit/test_manifest_tail_check_schema.py`` against
a synthetic ``RuleManifest``. When P7-C06 / P7-C08 land, an integration
scenario can be added here.

The test drives the real ``python -m gvm_hooks dispatch`` subprocess with
``GVM_CONFIG_PATH`` / ``GVM_REGISTRY_PATH`` / ``GVM_AUDIT_PATH`` /
``GVM_BASELINES_DIR`` env-var isolation per ``_paths.py`` (no monkeypatch
into a subprocess — env vars are the only IPC).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any


_RULE_NAME = "noop-pretooluse-bash"
_TAIL_CHECK_NAME = "author-attribution-traces-to-log-expert"
_SESSION = "p7c09-tail-check-acceptance"


def _build_manifest(*, with_tail_check: bool = True) -> str:
    base = textwrap.dedent(
        f"""\
        schema_version = 1
        description = "P7-C09 acceptance fixture — PreToolUse + Stop tail-check."

        [[rules]]
        name = "{_RULE_NAME}"
        event = "PreToolUse:Bash"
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
    if with_tail_check:
        base += textwrap.dedent(
            f"""\

            [[tail_check]]
            name = "{_TAIL_CHECK_NAME}"
            artefact = "output.md"
            description = "Every [Author: <name>] line traces to a log-expert.py call."

            [tail_check.assertion]
            type = "content-shape"

            [tail_check.assertion.config]
            must_match_regex = "^\\\\[Author: [a-zA-Z][\\\\w \\\\-&]+\\\\]$"
            """
        )
    return base


def _build_malformed_tail_check_manifest() -> str:
    """Manifest with a [[tail_check]] block missing the required `name` field."""
    return textwrap.dedent(
        """\
        schema_version = 1
        description = "Malformed tail_check fixture."

        [[rules]]
        name = "noop"
        event = "PreToolUse:Bash"
        enforcement = "warn"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Bash"

        [rules.predicate]
        type = "tool-sequence"

        [rules.predicate.config]
        after_tool = "Read"
        within_next_n_calls = 10

        [[tail_check]]
        # name field deliberately omitted — schema rejection target.
        artefact = "output.md"

        [tail_check.assertion]
        type = "content-shape"

        [tail_check.assertion.config]
        must_contain = "anything"
        """
    )


def _setup_fixture(
    tmp_path: Path,
    *,
    manifest_body: str,
    output_md_body: str | None = None,
) -> tuple[Path, Path, Path, Path, Path]:
    """Return (skill_folder, config, registry, audit, baselines_dir)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "p7c09-tail-check-test"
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
# Scenario 1: Happy path — tail-check-pass
# ---------------------------------------------------------------------------


def test_stop_tail_check_passes_when_content_matches(tmp_path: Path) -> None:
    """Outside-in: PreToolUse → baseline captured → Stop → tail-check-pass."""
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_manifest(with_tail_check=True),
        output_md_body="[Author: Brooks]\n",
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
    baseline_files = list(baselines_dir.glob(f"*-{_SESSION}.json"))
    assert len(baseline_files) == 1, (
        f"expected one baseline file after PreToolUse; got {baseline_files!r}"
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
        f"Stop fire failed: rc={stop_result.returncode} "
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
    context = record.get("context", {})
    assert context.get("artefact") == "output.md", (
        f"ADR-CS-002 step 4: context.artefact MUST be 'output.md'; got {context!r}"
    )
    assert context.get("tail_check_name") == _TAIL_CHECK_NAME, (
        f"context.tail_check_name MUST equal the spec's name; got {context!r}"
    )
    assert not baseline_files[0].exists(), (
        "baselines.cleanup should have removed the per-session baseline file at end of Stop"
    )


# ---------------------------------------------------------------------------
# Scenario 2: Failing path — tail-check-fail
# ---------------------------------------------------------------------------


def test_stop_tail_check_fails_when_content_does_not_match(tmp_path: Path) -> None:
    """When output.md content does not match the regex, exit 1 + tail-check-fail."""
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_manifest(with_tail_check=True),
        output_md_body="no author line here\n",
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
# Scenario 3: Malformed [[tail_check]] schema rejection
# ---------------------------------------------------------------------------


def test_manifest_load_rejects_tail_check_missing_required_field(
    tmp_path: Path,
) -> None:
    """Replaces P2-C02's _passthrough silent allow (forward-note §P7-C09 #1)."""
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_malformed_tail_check_manifest(),
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_bash_payload(),
    )
    assert result.returncode != 0, (
        "manifest with malformed [[tail_check]] block must be rejected at manifest-load"
    )
    stderr_text = result.stderr.decode("utf-8", "replace")
    # The exact message wording is a McConnell deterministic-error contract;
    # accept any phrasing that names the field.
    assert "name" in stderr_text.lower(), (
        f"stderr should name the missing 'name' field; got {stderr_text!r}"
    )


# ---------------------------------------------------------------------------
# Scenario 4: No tail-checks declared — run_all returns empty tuple
# ---------------------------------------------------------------------------


def test_stop_with_no_tail_checks_emits_no_tail_check_records(tmp_path: Path) -> None:
    """Manifest with zero [[tail_check]] blocks: Stop fires cleanly."""
    skill_folder, config, registry, audit, baselines_dir = _setup_fixture(
        tmp_path,
        manifest_body=_build_manifest(with_tail_check=False),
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

    stop_result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        baselines_dir=baselines_dir,
        payload=_stop_payload(),
    )
    assert stop_result.returncode == 0, (
        f"Stop with no tail-checks should exit 0; got {stop_result.returncode}; "
        f"stderr={stop_result.stderr.decode('utf-8', 'replace')!r}"
    )

    records = _read_audit_records(audit)
    tail_check_records = [
        r for r in records if r.get("outcome", "").startswith("tail-check")
    ]
    assert tail_check_records == [], (
        f"no tail-check records expected when manifest declares none; got {tail_check_records!r}"
    )
