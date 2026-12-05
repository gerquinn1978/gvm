"""P4-C06c ★ multi-rule fan-out acceptance test.

Asserts that a single dispatch fire evaluates EVERY matching rule (not
just `matches[0]`) and writes one audit record per evaluation.

The runtime comment at runtime.py:307-311 has promised since P4 began:
"First-match wins for now (multi-rule fan-out semantics land alongside
P4 predicates)". This chunk delivers it.

Without this chunk, a manifest with two Stop rules silently drops the
second rule on every fire — discovered when wiring
`specs-md-must-have-html-companion` into `gate-enforcement/SKILL.rules.toml`
alongside the pre-existing `log-expert-after-expert-reference-read`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


_SESSION = "multi-rule-fanout"


def _setup_fixture(tmp_path: Path, manifest_body: str) -> tuple[Path, Path, Path, Path]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "multi-rule-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(manifest_body, encoding="utf-8")
    config = tmp_path / "gvm" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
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


def _read_records(audit_path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


_TWO_PASS_MANIFEST = textwrap.dedent(
    """\
    schema_version = 1
    description = "Two Stop rules; both should evaluate."

    [[rules]]
    name = "rule-a-paired-file-vacuous"
    event = "Stop"
    enforcement = "warn"
    on_error = "continue"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "rule-a"
    description = "paired-file with a glob that matches nothing in this session — vacuous pass."

    [rules.predicate]
    type = "paired-file"

    [rules.predicate.config]
    primary_path_arg = "file_path"
    primary_arg_glob = "specs/*.md"
    primary_suffix = ".md"
    pair_suffix = ".html"
    within_next_n_writes = 5

    [[rules]]
    name = "rule-b-paired-file-vacuous"
    event = "Stop"
    enforcement = "warn"
    on_error = "continue"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "rule-b"
    description = "Second paired-file with a different glob — also vacuous pass."

    [rules.predicate]
    type = "paired-file"

    [rules.predicate.config]
    primary_path_arg = "file_path"
    primary_arg_glob = "build/handovers/*.md"
    primary_suffix = ".md"
    pair_suffix = ".html"
    within_next_n_writes = 5
    """
)


_PASS_AND_BLOCK_MANIFEST = textwrap.dedent(
    """\
    schema_version = 1

    [[rules]]
    name = "rule-passing"
    event = "Stop"
    enforcement = "warn"
    on_error = "continue"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "rule-passing"

    [rules.predicate]
    type = "paired-file"

    [rules.predicate.config]
    primary_path_arg = "file_path"
    primary_arg_glob = "specs/*.md"
    primary_suffix = ".md"
    pair_suffix = ".html"
    within_next_n_writes = 5

    [[rules]]
    name = "rule-blocking"
    event = "Stop"
    enforcement = "block"
    on_error = "fail-closed"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "rule-blocking"
    description = "artefact-existence on a path that does not exist — guaranteed active fail."

    [rules.predicate]
    type = "artefact-existence"

    [rules.predicate.config]
    must_exist = true
    path = "/tmp/this-path-genuinely-does-not-exist-multi-rule-fanout-test"
    """
)


_STOP_PAYLOAD: dict[str, object] = {
    "hook_event_name": "Stop",
    "session_id": _SESSION,
    "timestamp": "2026-05-24T12:00:00Z",
}


def test_multi_rule_both_pass_writes_two_audit_records(tmp_path: Path) -> None:
    """Two Stop rules, both pass → TWO audit records (one per rule),
    exit 0. Today this fails: only one record appears."""
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, _TWO_PASS_MANIFEST
    )
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"both rules pass → exit 0; got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    records = _read_records(audit)
    rule_names = sorted(r["rule_name"] for r in records if r.get("rule_name"))
    assert rule_names == [
        "rule-a-paired-file-vacuous",
        "rule-b-paired-file-vacuous",
    ], f"expected both rules' records; got {rule_names!r}; all_records={records!r}"


def test_multi_rule_pass_and_block_aggregates_exit_one(tmp_path: Path) -> None:
    """One passing + one blocking rule → 2 audit records, aggregate exit
    1 (block dominates). The passing rule's outcome must NOT be tainted
    by the blocking rule — they're independent evaluations."""
    skill_folder, config, registry, audit = _setup_fixture(
        tmp_path, _PASS_AND_BLOCK_MANIFEST
    )
    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 1, (
        f"block dominates → exit 1; got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    records = _read_records(audit)
    records_by_rule = {r["rule_name"]: r for r in records if r.get("rule_name")}
    assert set(records_by_rule) == {"rule-passing", "rule-blocking"}, (
        f"expected both rules' records; got {sorted(records_by_rule)!r}"
    )
    assert records_by_rule["rule-passing"]["outcome"] == "pass"
    assert records_by_rule["rule-blocking"]["outcome"] == "block"
