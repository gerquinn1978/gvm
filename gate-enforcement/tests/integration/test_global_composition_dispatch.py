"""P41-C02 ★ Outside-in acceptance test (TC-GE-35-04/05/07) — ADR-RT-018 §5.

Composition & precedence layered onto the two-tier evaluation P41-C01 delivered.
C01 evaluates ALL per-skill matches then ALL global matches with no dedup. C02
adds identity/override (per-skill wins, audited), the one-record-per-rule
invariant under both the evaluated and overridden paths, and promotion-guard
composition for the global tier.

Mirrors `tests/integration/test_global_rules_dispatch.py`'s subprocess harness
so the chain is regression-guarded independently of the practitioner's
environment.

Acceptance contract:
- TC-GE-35-04 — a global rule whose name collides with a per-skill rule is
  SUPPRESSED (per-skill wins, most-specific-wins); the suppression is AUDITED
  via a `global-rule-overridden` record naming the rule — never silently
  shadowed.
- TC-GE-35-05 — one-record-per-rule (ADR-RT-011) holds under BOTH paths: a
  fired global rule emits exactly one `rule_source=global` evaluation record; an
  overridden global emits exactly one `global-rule-overridden` record.
- TC-GE-35-07 — a global manifest with a warn→block promotion and `surface_ready`
  not set fail-closes the dispatch (PromotionBlockedError → exit 1, stderr names
  the global manifest), exactly as a per-skill promotion does (ADR-RT-017).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

# Per-skill manifest: declares `shared-guard` (collides with the global one) on
# PreToolUse:Write so it MATCHES this event and evaluates, plus proves the
# per-skill rule of that name is authoritative. artefact-existence,
# must_exist=false against an absent sentinel → predicate passes.
_PER_SKILL_MANIFEST = """\
schema_version = 1
description = "Owning skill declares shared-guard (test)"

[[rules]]
name = "shared-guard"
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

# Global manifest: `shared-guard` collides with the per-skill rule → overridden;
# `global-only-guard` has no collision → evaluates. Both on PreToolUse:Write.
_GLOBAL_MANIFEST = """\
schema_version = 1
description = "Global cross-cutting rules (test)"

[[rules]]
name = "shared-guard"
event = "PreToolUse:Write"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "Write"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "{sentinel}"

[[rules]]
name = "global-only-guard"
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

_WRITE_PAYLOAD: dict[str, object] = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Write",
    "tool_input": {"file_path": "./some-file.txt"},
    "session_id": "p41-c02-composition-test",
}


def _setup_fixture(
    tmp_path: Path,
    *,
    global_manifest_text: str,
    config_extra: str = "",
    registry_text: str | None = None,
) -> tuple[Path, dict[str, str]]:
    """Build playground + owning skill + global manifest.

    Returns: (skill_folder, env-overrides dict)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "owning-skill"
    skill_folder.mkdir(parents=True)
    sentinel = playground / "ABSENT_SENTINEL"  # never created → predicates pass

    (skill_folder / "SKILL.rules.toml").write_text(
        _PER_SKILL_MANIFEST.format(sentinel=sentinel.as_posix()),
        encoding="utf-8",
    )

    gvm = tmp_path / "gvm"
    gvm.mkdir(parents=True, exist_ok=True)
    (gvm / "config.toml").write_text(
        f'schema_version = 1\nenabled_roots = ["{playground.as_posix()}"]\n'
        + config_extra,
        encoding="utf-8",
    )
    global_rules_path = gvm / "global.rules.toml"
    global_rules_path.write_text(
        global_manifest_text.format(sentinel=sentinel.as_posix()), encoding="utf-8"
    )

    registry_path = gvm / "registered-skills.json"
    if registry_text is not None:
        registry_path.write_text(registry_text, encoding="utf-8")

    env_overrides = {
        "GVM_CONFIG_PATH": str(gvm / "config.toml"),
        "GVM_REGISTRY_PATH": str(registry_path),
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


def test_colliding_global_rule_is_overridden_and_audited(tmp_path: Path) -> None:
    """TC-GE-35-04: a global rule whose name collides with a per-skill rule is
    suppressed (per-skill wins); the suppression is audited via a
    `global-rule-overridden` record — never silently shadowed. A non-colliding
    global rule still evaluates."""
    skill_folder, env = _setup_fixture(tmp_path, global_manifest_text=_GLOBAL_MANIFEST)
    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=_WRITE_PAYLOAD)

    assert result.returncode == 0, (
        f"expected exit 0 (all rules pass / overridden), got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    records = _read_audit_records(Path(env["GVM_AUDIT_PATH"]))

    # The colliding global rule is suppressed → exactly one override record.
    override = [r for r in records if r["outcome"] == "global-rule-overridden"]
    assert len(override) == 1, (
        f"expected exactly one global-rule-overridden record; records={records!r}"
    )
    assert override[0]["rule_name"] == "shared-guard", override[0]
    assert override[0].get("context", {}).get("rule_source") == "global", override[0]

    # The per-skill `shared-guard` still evaluates (its own record, NOT global).
    per_skill_shared = [
        r
        for r in records
        if r["rule_name"] == "shared-guard"
        and r.get("context", {}).get("rule_source") != "global"
    ]
    assert len(per_skill_shared) == 1, (
        f"per-skill shared-guard must still evaluate exactly once; records={records!r}"
    )
    assert per_skill_shared[0]["outcome"] == "pass", per_skill_shared[0]

    # The non-colliding global rule still fires as a global evaluation.
    global_only = [
        r
        for r in records
        if r["rule_name"] == "global-only-guard"
        and r.get("context", {}).get("rule_source") == "global"
        and r["outcome"] == "pass"
    ]
    assert len(global_only) == 1, (
        f"non-colliding global rule must still evaluate; records={records!r}"
    )


def test_one_record_per_rule_under_both_paths(tmp_path: Path) -> None:
    """TC-GE-35-05: ADR-RT-011 one-record-per-rule holds under BOTH the
    evaluated and the overridden paths — `shared-guard` produces exactly two
    records total (one per-skill evaluation + one global override), and
    `global-only-guard` produces exactly one."""
    skill_folder, env = _setup_fixture(tmp_path, global_manifest_text=_GLOBAL_MANIFEST)
    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=_WRITE_PAYLOAD)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")

    records = _read_audit_records(Path(env["GVM_AUDIT_PATH"]))
    shared = [r for r in records if r["rule_name"] == "shared-guard"]
    assert len(shared) == 2, (
        f"shared-guard: one per-skill eval + one global override = 2; got {shared!r}"
    )
    # Exactly one of the two is the override, exactly one is the per-skill eval.
    assert sum(r["outcome"] == "global-rule-overridden" for r in shared) == 1, shared
    assert (
        sum(
            r.get("context", {}).get("rule_source") != "global"
            and r["outcome"] == "pass"
            for r in shared
        )
        == 1
    ), shared

    global_only = [r for r in records if r["rule_name"] == "global-only-guard"]
    assert len(global_only) == 1, (
        f"global-only-guard: exactly one evaluation record; got {global_only!r}"
    )


# --- TC-GE-35-07: global promotion guard composes (ADR-RT-017) --------------

# A global manifest whose `global-block` rule is BLOCK enforcement. Combined
# with a registry recording its prior enforcement as "warn" under the <global>
# namespace, the load is a warn→block promotion. With surface_ready=false the
# dispatch must fail-close.
_GLOBAL_MANIFEST_PROMOTION = """\
schema_version = 1
description = "Global manifest with a warn→block promotion (test)"

[[rules]]
name = "global-block"
event = "PreToolUse:Write"
enforcement = "block"
failure_mode = "other"
gated_artefact_or_tool = "Write"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "{sentinel}"
"""


def _registry_with_global_history(enforcement: str) -> str:
    """A v2 registry recording <global>'s prior enforcement for global-block."""
    return json.dumps(
        {
            "schema_version": 2,
            "skills": {
                "<global>": {
                    "manifest_path": "<global>",
                    "last_seen_hash": "0" * 64,
                    "first_registered_ts": "2026-05-01T00:00:00.000Z",
                    "last_seen_ts": "2026-05-29T00:00:00.000Z",
                    "rule_enforcement_history": {"global-block": enforcement},
                }
            },
            "sessions": {},
            "seen_outside_roots": [],
        }
    )


def test_global_warn_to_block_without_surface_ready_fails_closed(
    tmp_path: Path,
) -> None:
    """TC-GE-35-07: a global warn→block promotion with surface_ready unset
    fail-closes the dispatch (exit 1, stderr names the global manifest), exactly
    as a per-skill promotion does."""
    skill_folder, env = _setup_fixture(
        tmp_path,
        global_manifest_text=_GLOBAL_MANIFEST_PROMOTION,
        config_extra="[visibility]\nsurface_ready = false\n",
        registry_text=_registry_with_global_history("warn"),
    )
    result = _run_dispatch(cwd=skill_folder, env_overrides=env, payload=_WRITE_PAYLOAD)

    assert result.returncode == 1, (
        f"global warn→block promotion without surface_ready must fail-close "
        f"(exit 1); got {result.returncode}; "
        f"stderr={result.stderr.decode('utf-8', 'replace')!r}"
    )
    stderr = result.stderr.decode("utf-8", "replace")
    assert env["GVM_GLOBAL_RULES_PATH"] in stderr, stderr
    assert "global-block" in stderr, stderr
