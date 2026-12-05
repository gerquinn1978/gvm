"""P41-C04 ★ Outside-in acceptance test — Slice K closure (ADR-RT-018, GE-35).

Verifies the cross-cutting dogfood-rule migration end-to-end:

- **Structural (the migration itself):** the framework-shipped default global
  manifest (`_DEFAULT_GLOBAL_RULES_TEMPLATE`, written by `init-global`) carries
  the migrated cross-cutting rules + the panic kill-switch (6 total since the
  Read-anchored shared-rule-1 variant was removed 2026-06-05) and does
  NOT carry `expect-parallel-agent-dispatch`; the per-skill
  `gate-enforcement/SKILL.rules.toml` retains ONLY `expect-parallel-agent-dispatch`
  + the `output-md-author-attribution` tail-check (none of the migrated 6, no
  panic).
- **Single-source (TDD-3 realistic-fixture):** no rule name appears in BOTH
  manifests — the duplication the migration exists to prevent (shared rule 29).
- **Live-fire (cross-cutting proven):** with the shipped default bootstrapped, a
  migrated cross-cutting rule (`write-must-actually-produce-file`) fires under a
  SECOND, non-gate-enforcement skill dir with `rule_source=global`.
- **Project-local scoping:** under that second skill dir, no
  `expect-parallel-agent-dispatch` record appears — the retained rule is neither
  global nor in the foreign skill's manifest, so it fires only under gate-enforcement.

Mirrors the C01/C03 subprocess harness.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from gvm_hooks._global_rules import bootstrap_global_rules, load_global_rules
from gvm_hooks.manifest import load_manifest

_REPO_SKILL_MANIFEST = Path(__file__).resolve().parents[2] / "SKILL.rules.toml"
_SRC = str(Path(__file__).resolve().parents[2] / "src")

# shared rule 1's Read-anchored variant (`log-expert-after-expert-reference-read`)
# was removed from the global manifest on 2026-06-05 — it false-fired on every
# non-pipeline session (Read ≠ grounding). Its citation-level sibling
# (`cited-expert-must-be-logged`) remains and carries shared rule 1.
_MIGRATED_TO_GLOBAL = {
    "cited-expert-must-be-logged",
    "disposition-write-requires-auq-after-finding",
    "write-must-actually-produce-file",
    "specs-md-must-have-html-companion",
    "specs-md-must-have-changelog-section",
}
_PANIC = "panic-sentinel-halts-writes"
_PROJECT_LOCAL = "expect-parallel-agent-dispatch"

# Second (non-gate-enforcement) skill: a Read-only per-skill rule that does NOT
# match the PostToolUse:Write / PreToolUse:Agent payloads below, so anything
# that fires comes from the GLOBAL tier (or, for parallel-dispatch, from nowhere).
_FOREIGN_SKILL_MANIFEST = """\
schema_version = 1
description = "Foreign (non-gate-enforcement) skill (test)"

[[rules]]
name = "foreign-read-guard"
event = "PreToolUse:Read"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "ABSENT"
"""


def _read_records(audit_path: Path) -> list[dict]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# --- Structural: the migration itself ------------------------------------


def test_default_template_carries_migrated_cross_cutting_rules(tmp_path: Path) -> None:
    """The shipped default global manifest carries the 5 migrated rules + panic
    (6 total), [[rules]]-only, and NOT the project-local rule. (Was 6+panic=7
    until the Read-anchored shared-rule-1 variant was removed 2026-06-05. The
    8 pairing-generalisation rules briefly added here in the 2026-07 GE-22 pass
    were retired once every producing skill gained its own per-skill pairing
    rule — the contract now lives with the producing skill, Parnas.)"""
    global_path = tmp_path / "global.rules.toml"
    bootstrap_global_rules(global_path)
    manifest = load_global_rules(global_path)
    assert manifest is not None
    names = {r.name for r in manifest.rules}
    assert _MIGRATED_TO_GLOBAL <= names, (
        f"default template missing migrated rules: {_MIGRATED_TO_GLOBAL - names}"
    )
    assert _PANIC in names, names
    assert _PROJECT_LOCAL not in names, (
        f"{_PROJECT_LOCAL!r} must stay project-local, not in the global default"
    )
    assert "log-expert-after-expert-reference-read" not in names, (
        "the Read-anchored shared-rule-1 variant was removed from global "
        "(false-fired on non-pipeline sessions); only the citation-level "
        "sibling carries shared rule 1 globally"
    )
    assert len(names) == 6, (
        f"expected 6 global rules, got {len(names)}: {sorted(names)}"
    )
    assert not manifest.tail_checks, "global manifest is [[rules]]-only (ADR-RT-018 §2)"


def test_per_skill_manifest_retains_only_project_local(tmp_path: Path) -> None:
    """gate-enforcement/SKILL.rules.toml carries ONLY project-local rules — the
    migrated cross-cutting six and the panic copy are gone. Asserted as the
    migration INVARIANT (representative project-local rule present; migrated
    + panic absent) rather than an exact whitelist: new legitimately
    project-local rules (e.g. the P7-C03 self-dogfood pytest-after-source-edit
    pair) may be added over time without re-violating the single-source contract."""
    manifest = load_manifest(_REPO_SKILL_MANIFEST, skill_id="gate-enforcement")
    names = {r.name for r in manifest.rules}
    assert _PROJECT_LOCAL in names, (
        f"representative project-local rule {_PROJECT_LOCAL!r} must remain; got {sorted(names)}"
    )
    assert _PANIC not in names, "panic per-skill copy must be removed (single-source)"
    assert _MIGRATED_TO_GLOBAL.isdisjoint(names), (
        f"migrated rules must be gone from the per-skill manifest: "
        f"{_MIGRATED_TO_GLOBAL & names}"
    )
    tail_names = {tc.name for tc in manifest.tail_checks}
    assert tail_names == {"output-md-author-attribution"}, tail_names


def test_no_rule_name_appears_in_both_manifests(tmp_path: Path) -> None:
    """TDD-3 realistic-fixture / single-source invariant (shared rule 29): the
    failure the migration exists to prevent is a rule living in BOTH manifests
    (where composition would override+audit it under gate-enforcement). The
    happy-path 'I moved it' mental model misses a half-completed move."""
    global_path = tmp_path / "global.rules.toml"
    bootstrap_global_rules(global_path)
    global_names = {r.name for r in load_global_rules(global_path).rules}
    per_skill_names = {
        r.name
        for r in load_manifest(_REPO_SKILL_MANIFEST, skill_id="gate-enforcement").rules
    }
    assert global_names.isdisjoint(per_skill_names), (
        f"rule(s) in BOTH manifests (single-source violation): "
        f"{global_names & per_skill_names}"
    )


# --- Live-fire: cross-cutting rule fires under a foreign skill ------------


def _setup_foreign(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "foreign-skill"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _FOREIGN_SKILL_MANIFEST, encoding="utf-8"
    )
    gvm = tmp_path / "gvm"
    gvm.mkdir(parents=True, exist_ok=True)
    (gvm / "config.toml").write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    global_path = gvm / "global.rules.toml"
    bootstrap_global_rules(global_path)  # the shipped default, post-migration
    env = os.environ.copy()
    env.update(
        {
            "GVM_CONFIG_PATH": str(gvm / "config.toml"),
            "GVM_REGISTRY_PATH": str(gvm / "registered-skills.json"),
            "GVM_AUDIT_PATH": str(gvm / "audit.jsonl"),
            "GVM_GLOBAL_RULES_PATH": str(global_path),
            "PYTHONPATH": _SRC,
        }
    )
    return skill_folder, gvm, env


def _dispatch(
    env: dict[str, str], cwd: Path, payload: dict
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def test_migrated_cross_cutting_rule_fires_under_foreign_skill(tmp_path: Path) -> None:
    """A migrated cross-cutting rule (write-must-actually-produce-file) fires under
    a non-gate-enforcement skill dir → rule_source=global. Proves the migration
    achieves plugin-wide enforcement (per-slice success criterion (b))."""
    skill_folder, gvm, env = _setup_foreign(tmp_path)
    target = skill_folder / "produced.txt"
    target.write_text("exists", encoding="utf-8")  # side-effect predicate passes
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
        "tool_response": {},
        "session_id": "p41-c04-foreign",
    }
    result = _dispatch(env, skill_folder, payload)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    records = _read_records(Path(env["GVM_AUDIT_PATH"]))
    fired = [
        r
        for r in records
        if r["rule_name"] == "write-must-actually-produce-file"
        and r.get("context", {}).get("rule_source") == "global"
    ]
    assert len(fired) == 1, (
        f"migrated cross-cutting rule must fire under a foreign skill with "
        f"rule_source=global; records={records!r}"
    )


def test_project_local_rule_does_not_fire_under_foreign_skill(tmp_path: Path) -> None:
    """expect-parallel-agent-dispatch is project-local: under a foreign skill dir
    (whose per-skill manifest lacks it, and it's not global) no such record
    appears — it fires only under gate-enforcement."""
    skill_folder, gvm, env = _setup_foreign(tmp_path)
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": {"description": "x"},
        "session_id": "p41-c04-foreign-agent",
    }
    result = _dispatch(env, skill_folder, payload)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    records = _read_records(Path(env["GVM_AUDIT_PATH"]))
    assert not any(r["rule_name"] == _PROJECT_LOCAL for r in records), (
        f"{_PROJECT_LOCAL!r} must NOT fire under a foreign skill (project-local); "
        f"records={records!r}"
    )
