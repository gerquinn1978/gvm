"""Global `specs/*.md ↔ specs/*.html` pairing rule acceptance test
(originated P4-C06b; updated for Phase 42 / ADR-PG-003+004).

The rule `specs-md-must-have-html-companion` lives in the framework's GLOBAL
manifest (migrated in P41-C04). This test pins the GLOBAL DEFAULT
(`_global_rules._DEFAULT_GLOBAL_RULES_TEMPLATE`) plus its end-to-end behaviour.

The rule fires on Stop and scans the session's PreToolUse:Write records.
Each `specs/*.md` Write (matched by the arg-match glob) is an anchor; it must
have a companion `specs/*.html` Write within the window or the rule warns.

CRITICAL integration contract (the reason this acceptance test exists): the
host (Claude Code) records Write `file_path` as an ABSOLUTE path, and
`paired-file` matches the canonical `primary_arg_glob` key against that raw
string (arg-match mode — unlike `content-shape`/`artefact-existence`, whose
`path_glob` is a cwd-relative filesystem glob). Since Phase 42 the arg-match
matcher is RELATIVE-TOLERANT and segment-anchored (ADR-PG-003): a bare
`specs/*.md` matches `/Users/.../gate-enforcement/specs/foo.md` at the
`/specs/` boundary — no leading `*/` is needed (the former P4-C06b
"silently dead relative glob" trap is structurally gone; the `*/`-prefix
workaround it forced is retired). The template uses the canonical
`primary_arg_glob` key (`primary_path_glob` is its deprecated alias,
ADR-PG-004). These tests seed ABSOLUTE paths — the real host shape — so a
regression that broke relative-tolerant matching would flip the warn case to
a (wrong) vacuous pass and fail here.

Warn-mode semantics (runtime ADR-RT-005): a failing predicate under
`enforcement="warn"` writes `outcome="warn"` and exits 0 (advisory, surfaced
on stderr, non-blocking). A passing/vacuous predicate writes `outcome="pass"`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

_RULE_NAME = "specs-md-must-have-html-companion"
_SESSION = "specs-pairing-acceptance"

#: The project root whose live SKILL.rules.toml carries the wired rule.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: The glob the live rule uses. Since P42 the arg-match matcher is
#: relative-tolerant (ADR-PG-003), so a bare relative `specs/*.md` matches the
#: host's absolute Write paths at the `/specs/` boundary — no leading `*/`.
_EXPECTED_GLOB = "specs/*.md"


def _build_manifest() -> str:
    """Fixture manifest mirroring the LIVE rule exactly (warn-mode, glob)."""
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "specs/*.md must have a specs/*.html companion (warn)"

        [[rules]]
        name = "{_RULE_NAME}"
        event = "Stop"
        enforcement = "warn"
        on_error = "continue"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "specs/*.md"

        [rules.predicate]
        type = "paired-file"

        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 20
        primary_arg_glob = "{_EXPECTED_GLOB}"
        """
    )


def _seed_write_record(*, audit_path: Path, file_path: str, record_index: int) -> None:
    record = {
        "v": 1,
        "ts": f"2026-06-01T10:00:{record_index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION,
        "rule_name": "<observability-only>",
        "context": {"args": {"file_path": file_path}},
    }
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


def _setup_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "specs-pairing-test"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(_build_manifest(), encoding="utf-8")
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
    env["PYTHONPATH"] = str(_PROJECT_ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _read_last_audit_record(audit_path: Path) -> dict:
    lines = [
        line
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert lines, f"audit log is empty: {audit_path}"
    return json.loads(lines[-1])


_STOP_PAYLOAD: dict[str, object] = {"hook_event_name": "Stop", "session_id": _SESSION}

#: Absolute paths — the real host shape (see module docstring).
_ABS = "/Users/dev/projects/gate-enforcement"


def test_unpaired_specs_md_absolute_path_warns_exits_zero(tmp_path: Path) -> None:
    """An ABSOLUTE specs/*.md write with no companion .html → warn, exit 0.

    This is the integration-gap regression pin: the glob `*/specs/*.md` MUST
    match the absolute path. A relative glob `specs/*.md` would not match,
    yielding 0 anchors → vacuous pass → this assertion would fail.
    """
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_write_record(
        audit_path=audit, file_path=f"{_ABS}/specs/rule-authoring.md", record_index=1
    )
    # Three subsequent non-companion writes close the window unsatisfied.
    _seed_write_record(audit_path=audit, file_path=f"{_ABS}/notes.txt", record_index=2)
    _seed_write_record(
        audit_path=audit, file_path=f"{_ABS}/build/handovers/x.md", record_index=3
    )
    _seed_write_record(audit_path=audit, file_path=f"{_ABS}/readme.md", record_index=4)

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0, (
        f"warn-mode is non-blocking → expected exit 0, got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    record = _read_last_audit_record(audit)
    assert record["rule_name"] == _RULE_NAME
    assert record["outcome"] == "warn", (
        f"absolute specs/*.md with no companion must WARN (proves the glob "
        f"matched the absolute path); got {record['outcome']!r}; record={record!r}"
    )
    reason = record.get("reason", "")
    assert f"{_ABS}/specs/rule-authoring.html" in reason, (
        f"reason must name the missing companion path; got {reason!r}"
    )


def test_paired_specs_md_html_absolute_passes(tmp_path: Path) -> None:
    """ABSOLUTE specs/*.md followed by its specs/*.html companion → pass."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_write_record(
        audit_path=audit, file_path=f"{_ABS}/specs/rule-authoring.md", record_index=1
    )
    _seed_write_record(
        audit_path=audit, file_path=f"{_ABS}/specs/rule-authoring.html", record_index=2
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass", (
        f"paired specs files must pass; got {record['outcome']!r}; record={record!r}"
    )


def test_non_specs_md_outside_glob_is_not_an_anchor(tmp_path: Path) -> None:
    """A build/**/*.md write (no /specs/ component) is NOT an anchor → the
    rule does not warn on the project's own MD-only handovers/prompts.

    Without the glob scope, gate-enforcement's many unpaired build/*.md
    writes would warn every session. This pins that the glob excludes them:
    0 anchors → vacuous pass → outcome=pass."""
    skill_folder, config, registry, audit = _setup_fixture(tmp_path)
    _seed_write_record(
        audit_path=audit,
        file_path=f"{_ABS}/build/handovers/P4-C06b.md",
        record_index=1,
    )
    _seed_write_record(
        audit_path=audit, file_path=f"{_ABS}/build/prompts/P4-C06b.md", record_index=2
    )

    result = _run_dispatch(
        cwd=skill_folder,
        config_path=config,
        registry_path=registry,
        audit_path=audit,
        payload=_STOP_PAYLOAD,
    )
    assert result.returncode == 0
    record = _read_last_audit_record(audit)
    assert record["outcome"] == "pass", (
        f"build/**/*.md is outside */specs/*.md → no anchor → pass; "
        f"got {record['outcome']!r}; record={record!r}"
    )


def test_global_default_pairing_rule_has_relative_tolerant_glob() -> None:
    """The shipped GLOBAL default template carries the pairing rule under the
    canonical `primary_arg_glob` key (P42-C02 rename) with the bare relative
    `specs/*.md` value. ADR-PG-003 makes that relative glob fire against the
    host's absolute paths, so the former `*/`-prefixed form is no longer
    required — but the rule MUST still carry the glob (a missing glob would
    revert to "every .md is an anchor").
    """
    from gvm_hooks import _global_rules

    doc = tomllib.loads(_global_rules._DEFAULT_GLOBAL_RULES_TEMPLATE)
    rules = doc.get("rules", [])
    matching = [r for r in rules if r.get("name") == _RULE_NAME]
    assert matching, (
        f"global default must contain a rule named {_RULE_NAME!r}; "
        f"found rules: {[r.get('name') for r in rules]}"
    )
    rule = matching[0]
    assert rule["event"] == "Stop"
    assert rule["enforcement"] == "warn"
    assert rule["predicate"]["type"] == "paired-file"
    cfg = rule["predicate"]["config"]
    assert cfg["primary_arg_glob"] == _EXPECTED_GLOB, (
        f"global pairing rule glob must be {_EXPECTED_GLOB!r} under the "
        f"canonical key (ADR-PG-004); got {cfg.get('primary_arg_glob')!r}"
    )
    assert "primary_path_glob" not in cfg, (
        "shipped template must use the canonical key, not the deprecated alias"
    )
    # Pin the window the fixture mirrors (review M-1): the behaviour fixture
    # hardcodes within_next_n_writes=20; if the template's value drifts, this
    # surfaces it here rather than letting the fixture silently diverge.
    assert cfg["within_next_n_writes"] == 20, (
        f"global pairing rule window changed to {cfg.get('within_next_n_writes')!r}; "
        f"update the fixture in _build_manifest() to match"
    )


def test_global_default_bootstraps_and_loads(tmp_path: Path) -> None:
    """The corrected default template bootstraps and loads without error —
    proves the edited template is valid TOML and a loadable manifest, not just
    a string that parses (P4-C06b regression guard for the global default)."""
    from gvm_hooks import _global_rules

    target = tmp_path / "global.rules.toml"
    wrote = _global_rules.bootstrap_global_rules(target)
    assert wrote is True
    manifest = _global_rules.load_global_rules(target)
    assert manifest is not None, "corrected global default must load as a manifest"
    names = [r.name for r in manifest.rules]
    assert _RULE_NAME in names
