"""P41-C01 ★ Outside-in acceptance test (TC-GE-35-01/02/06) — ADR-RT-018.

The walking skeleton for the global cross-cutting rules manifest. Asserts the
full discovery → evaluate → audit chain end-to-end for a rule that lives in the
framework-shipped **global** manifest (`~/.claude/gvm/global.rules.toml`),
firing on a hook event whose cwd is under a skill that does NOT own the rule.

This is the propagation seam Phase 41 exists for: a cross-cutting rule enforces
plugin-wide, not only under its declaring skill. The non-owning skill's own
manifest declares a rule on a DIFFERENT event (PreToolUse:Read) so the per-skill
match set is empty for the PreToolUse:Write payload — proving the global rule
fires via the new global tier, not via the per-skill manifest, and that the
`registered-no-match` early-return does not short-circuit global evaluation.

Mirrors `tests/integration/test_first_live_rule.py`'s subprocess harness so the
chain is regression-guarded independently of the practitioner's environment.

Acceptance contract:
- TC-GE-35-01 — a global rule fires under a non-owning skill → audit record with
  `context["rule_source"] == "global"`.
- TC-GE-35-02 — a cwd OUTSIDE enabled_roots stays outside-enabled-roots; the
  global manifest does NOT widen the enforcement surface (no global record).
- TC-GE-35-06 (C01 portion) — an absent global manifest is benign and silent:
  the global tier contributes no rules, per-skill enforcement is unaffected,
  and no global record / stderr is emitted. The AUDITED `global-manifest-absent`
  outcome + first-seen stderr (the rest of TC-GE-35-06) is DEFERRED to P41-C03,
  when the shipped default global.rules.toml makes absence operator-caused and
  worth auditing — see specs/forward-notes.md §P41-C03.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

# A global rule on PreToolUse:Write — artefact-existence kill-switch with
# `must_exist=false` against an absent sentinel, so the predicate PASSES
# (outcome=pass, exit 0). The point of the test is the `rule_source=global`
# provenance, not a block.
_GLOBAL_MANIFEST = """\
schema_version = 1
description = "Global cross-cutting rules (test)"

[[rules]]
name = "global-write-guard"
event = "PreToolUse:Write"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "Write"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "{sentinel}"
"""

# The non-owning skill's own manifest declares a rule on PreToolUse:READ — it
# does NOT match the PreToolUse:WRITE payload, so the per-skill match set is
# empty and the global rule is the only thing that can fire.
_PER_SKILL_MANIFEST_READ_ONLY = """\
schema_version = 1
description = "Non-owning skill (test)"

[[rules]]
name = "skill-read-guard"
event = "PreToolUse:Read"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "{sentinel}"
"""

_WRITE_PAYLOAD: dict[str, object] = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Write",
    "tool_input": {"file_path": "./some-file.txt"},
    "session_id": "p41-c01-global-rules-test",
}


def _setup_fixture(
    tmp_path: Path, *, write_global_manifest: bool
) -> tuple[Path, dict[str, str]]:
    """Build playground + non-owning skill + (optionally) the global manifest.

    Returns: (skill_folder, env-overrides dict)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "non-owning-skill"
    skill_folder.mkdir(parents=True)
    sentinel = playground / "ABSENT_SENTINEL"  # never created → predicate passes

    (skill_folder / "SKILL.rules.toml").write_text(
        _PER_SKILL_MANIFEST_READ_ONLY.format(sentinel=sentinel.as_posix()),
        encoding="utf-8",
    )

    gvm = tmp_path / "gvm"
    gvm.mkdir(parents=True, exist_ok=True)
    (gvm / "config.toml").write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n',
        encoding="utf-8",
    )
    global_rules_path = gvm / "global.rules.toml"
    if write_global_manifest:
        global_rules_path.write_text(
            _GLOBAL_MANIFEST.format(sentinel=sentinel.as_posix()), encoding="utf-8"
        )

    env_overrides = {
        "GVM_CONFIG_PATH": str(gvm / "config.toml"),
        "GVM_REGISTRY_PATH": str(gvm / "registered-skills.json"),
        "GVM_AUDIT_PATH": str(gvm / "audit.jsonl"),
        "GVM_GLOBAL_RULES_PATH": str(global_rules_path),
    }
    return skill_folder, env_overrides


def _run_dispatch(
    *, cwd: Path, env_overrides: dict[str, str], payload: dict[str, object]
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env.update(env_overrides)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _read_audit_records(audit_path: Path) -> list[dict]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_global_rule_fires_under_non_owning_skill(tmp_path: Path) -> None:
    """TC-GE-35-01: the global rule fires on PreToolUse:Write under a skill that
    declares no matching rule → an audit record tagged rule_source=global."""
    skill_folder, env = _setup_fixture(tmp_path, write_global_manifest=True)
    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=_WRITE_PAYLOAD)

    assert result.returncode == 0, (
        f"expected exit 0 (global rule passes), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    records = _read_audit_records(Path(env["GVM_AUDIT_PATH"]))
    global_records = [
        r for r in records if r.get("context", {}).get("rule_source") == "global"
    ]
    assert len(global_records) == 1, (
        f"expected exactly one rule_source=global record, got {len(global_records)}; "
        f"all records={records!r}"
    )
    rec = global_records[0]
    assert rec["rule_name"] == "global-write-guard", rec
    assert rec["outcome"] == "pass", rec
    # The per-skill manifest matched nothing (its rule is Read-only); the global
    # rule is the ONLY evaluation, so registered-no-match must NOT be written.
    assert not any(r["outcome"] == "registered-no-match" for r in records), (
        f"registered-no-match must not short-circuit/coexist when a global rule "
        f"matched; records={records!r}"
    )


def test_outside_enabled_roots_does_not_fire_global(tmp_path: Path) -> None:
    """TC-GE-35-02: a cwd outside enabled_roots stays outside-enabled-roots and
    the global manifest does NOT widen the enforcement surface."""
    _skill_folder, env = _setup_fixture(tmp_path, write_global_manifest=True)
    # tmp_path is a parent of playground; enabled_roots = [<tmp>/playground].
    result = _run_dispatch(cwd=tmp_path, env_overrides=env, payload=_WRITE_PAYLOAD)

    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    records = _read_audit_records(Path(env["GVM_AUDIT_PATH"]))
    assert [r["outcome"] for r in records] == ["outside-enabled-roots"], records
    assert not any(
        r.get("context", {}).get("rule_source") == "global" for r in records
    ), f"global rule must not fire outside enabled_roots; records={records!r}"


def test_absent_global_manifest_is_audited_not_silent(tmp_path: Path) -> None:
    """TC-GE-35-06 (C03 behaviour, superseding C01's benign-silent contract):
    once the framework ships a default, an absent global manifest is audited
    (`global-manifest-absent`) + a first-seen stderr — NOT silent. Per-skill
    enforcement is still unaffected (its own 'pass' record is present) and the
    fire proceeds exit 0 (absence is operator-caused, not a silent allow). The
    full first-seen/repeat-silent + init-global pointer is asserted end-to-end
    in tests/integration/test_global_rules_cli.py."""
    skill_folder, env = _setup_fixture(tmp_path, write_global_manifest=False)
    # Use a payload that the per-skill (Read) rule matches, so this dispatch
    # emits BOTH a per-skill `pass` record AND the global-tier absent record —
    # we then assert both are present (membership, not order).
    read_payload = dict(_WRITE_PAYLOAD)
    read_payload["tool_name"] = "Read"
    read_payload["hook_event_name"] = "PreToolUse"

    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=read_payload)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")

    records = _read_audit_records(Path(env["GVM_AUDIT_PATH"]))
    outcomes = [r["outcome"] for r in records]
    # The per-skill rule still fires (pass) AND the global tier audits absence —
    # both records coexist; absence did not suppress per-skill enforcement.
    assert "pass" in outcomes, outcomes
    absent = [r for r in records if r["outcome"] == "global-manifest-absent"]
    assert len(absent) == 1, (
        f"absent global manifest must be audited exactly once (C03); "
        f"outcomes={outcomes!r}"
    )
    # The absent record is a global-TIER event → tagged rule_source="global"
    # so audit consumers filtering the global tier enumerate absence too
    # (review R27 M-1). It carries no `rule` (manifest-level, not an evaluation).
    assert absent[0].get("context", {}).get("rule_source") == "global", absent[0]
    stderr = result.stderr.decode("utf-8", "replace")
    assert "global.rules.toml" in stderr and "init-global" in stderr, (
        f"C03 warns (first-seen) about an absent global manifest; stderr={stderr!r}"
    )


# A global manifest whose rule BLOCKS: artefact-existence with must_exist=true
# against an absent sentinel → predicate fails → outcome=block → exit 1. Guards
# that global evaluations join the exit-code aggregation (the highest-stakes
# property for a gate framework: a global block must not silently allow).
_GLOBAL_MANIFEST_BLOCKING = """\
schema_version = 1

[[rules]]
name = "global-write-block"
event = "PreToolUse:Write"
enforcement = "block"
failure_mode = "other"
gated_artefact_or_tool = "Write"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "{sentinel}"
"""


def test_global_block_rule_exits_one(tmp_path: Path) -> None:
    """A blocking global rule under a non-owning skill exits 1 (global
    evaluations join _aggregate_exit_code) and names the global manifest in
    stderr. Regression guard for the fail-closed exit-code wiring."""
    skill_folder, env = _setup_fixture(tmp_path, write_global_manifest=True)
    # Overwrite the (passing) global manifest with a blocking one. The sentinel
    # path stays absent, so must_exist=true fails → block.
    Path(env["GVM_GLOBAL_RULES_PATH"]).write_text(
        _GLOBAL_MANIFEST_BLOCKING.format(
            sentinel=(tmp_path / "playground" / "ABSENT_SENTINEL").as_posix()
        ),
        encoding="utf-8",
    )
    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=_WRITE_PAYLOAD)

    assert result.returncode == 1, (
        f"a blocking global rule must exit 1; got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    records = _read_audit_records(Path(env["GVM_AUDIT_PATH"]))
    block_records = [
        r
        for r in records
        if r.get("context", {}).get("rule_source") == "global"
        and r["outcome"] == "block"
    ]
    assert len(block_records) == 1, f"expected one global block record; {records!r}"
    stderr = result.stderr.decode("utf-8", "replace")
    # Bind to the actual manifest path (not just the suffix) so a regression
    # that emits the wrong path is caught.
    assert "global-write-block" in stderr and env["GVM_GLOBAL_RULES_PATH"] in stderr, (
        stderr
    )


def test_malformed_global_manifest_fails_closed(tmp_path: Path) -> None:
    """A global manifest declaring a [[tail_check]] (global tier is
    [[rules]]-only, ADR-RT-018 §2) → ManifestError → dispatch fail-closes
    (exit 1, stderr names the global manifest). Regression guard for the
    config-load rejection path end-to-end."""
    skill_folder, env = _setup_fixture(tmp_path, write_global_manifest=True)
    Path(env["GVM_GLOBAL_RULES_PATH"]).write_text(
        _GLOBAL_MANIFEST.format(
            sentinel=(tmp_path / "playground" / "ABSENT_SENTINEL").as_posix()
        )
        + (
            "\n[[tail_check]]\n"
            'name = "x"\n'
            'artefact = "out.md"\n'
            "[tail_check.assertion]\n"
            'type = "content-shape"\n'
            "[tail_check.assertion.config]\n"
            'must_contain = "[Author:"\n'
        ),
        encoding="utf-8",
    )
    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=_WRITE_PAYLOAD)

    assert result.returncode == 1, (
        f"malformed global manifest must fail closed (exit 1); "
        f"got {result.returncode}; stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    stderr = result.stderr.decode("utf-8", "replace")
    assert "global rules manifest" in stderr, stderr
