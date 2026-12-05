"""P41-C03 ★ Outside-in acceptance test — ADR-RT-018 §1/§4/§6, GE-35.

Covers the three CLI/bootstrap surfaces and the absent-handling deferred from
P41-C01:

- ``init-global`` writes a schema-valid default ``global.rules.toml`` into the
  GVM home (seeded with the operator panic kill-switch), idempotent when present.
- ``validate <skill>`` validates+reports the global manifest in addition to the
  per-skill one (ADR-RT-018 §6).
- ``status --json`` reports the global manifest's presence, rule count, and rule
  names (ADR-RT-018 §6).
- **TC-GE-35-06 (C03 portion)** — with the default shipped then deleted, the
  FIRST fire from a cwd-root emits one audited ``global-manifest-absent`` record
  + a first-seen stderr pointing at ``init-global``; subsequent fires from the
  same cwd-root are silent (ADR-RT-008c seen-set pattern). This is the audited
  counterpart to C01's ``test_absent_global_manifest_is_benign_and_silent`` —
  absence is operator-caused and meaningful once a default exists to delete.

Mirrors ``tests/integration/test_global_rules_dispatch.py``'s subprocess harness
so the chain is regression-guarded independently of the practitioner's
environment.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[2] / "src")

# The non-owning skill declares a Read-only rule; the Write payload below does
# NOT match it, so the per-skill side is registered-no-match. With the global
# manifest ABSENT this proves the absent-audit fires regardless of per-skill
# match (the absent check runs before the no-match early-return).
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
    "session_id": "p41-c03-cli-test",
}


def _env(gvm: Path, global_rules_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "GVM_CONFIG_PATH": str(gvm / "config.toml"),
            "GVM_REGISTRY_PATH": str(gvm / "registered-skills.json"),
            "GVM_AUDIT_PATH": str(gvm / "audit.jsonl"),
            "GVM_GLOBAL_RULES_PATH": str(global_rules_path),
            "PYTHONPATH": _SRC,
        }
    )
    return env


def _run(
    args: list[str], *, env: dict[str, str], cwd: Path, stdin: bytes = b""
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", *args],
        input=stdin,
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _setup(tmp_path: Path) -> tuple[Path, Path, Path, dict[str, str]]:
    """Build playground + non-owning skill + GVM home (config only).

    Returns (skill_folder, gvm_dir, global_rules_path, env)."""
    playground = tmp_path / "playground"
    skill_folder = playground / "skills" / "non-owning-skill"
    skill_folder.mkdir(parents=True)
    sentinel = playground / "ABSENT_SENTINEL"  # never created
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
    return skill_folder, gvm, global_rules_path, _env(gvm, global_rules_path)


def _read_records(audit_path: Path) -> list[dict]:
    if not audit_path.exists():
        return []
    return [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_init_global_writes_schema_valid_default(tmp_path: Path) -> None:
    """ADR-RT-018 §1: a fresh `init-global` produces a schema-valid default
    global manifest seeded with the panic kill-switch; `load_global_rules`
    accepts it; a second `init-global` is an idempotent no-op (refuses to
    clobber)."""
    skill_folder, gvm, global_rules_path, env = _setup(tmp_path)
    assert not global_rules_path.exists()

    result = _run(["init-global"], env=env, cwd=skill_folder)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert global_rules_path.exists(), "init-global must write the default manifest"

    # The default round-trips through the real loader and carries the panic rule.
    from gvm_hooks._global_rules import load_global_rules

    manifest = load_global_rules(global_rules_path)
    assert manifest is not None
    names = [r.name for r in manifest.rules]
    assert "panic-sentinel-halts-writes" in names, names
    assert not manifest.tail_checks, "default global manifest is [[rules]]-only"

    # Idempotent: a second init-global must not silently overwrite.
    second = _run(["init-global"], env=env, cwd=skill_folder)
    assert second.returncode != 0, "second init-global must refuse to clobber"


def test_init_global_force_resyncs_drifted_manifest(tmp_path: Path) -> None:
    """`init-global --force` overwrites an existing (drifted) manifest with the
    current shipped template — the supported remedy for install drift, since the
    default no-clobber leaves a stale copy in place when the template evolves."""
    skill_folder, gvm, global_rules_path, env = _setup(tmp_path)
    _run(["init-global"], env=env, cwd=skill_folder)
    # Simulate a hand-drifted install: clobber the file with stale content that
    # the loader would still accept but that is NOT the shipped template.
    global_rules_path.write_text(
        'schema_version = 1\ndescription = "drifted by hand"\n',
        encoding="utf-8",
    )

    forced = _run(["init-global", "--force"], env=env, cwd=skill_folder)
    assert forced.returncode == 0, forced.stderr.decode("utf-8", "replace")

    from gvm_hooks._global_rules import load_global_rules

    manifest = load_global_rules(global_rules_path)
    assert manifest is not None
    names = {r.name for r in manifest.rules}
    # The shipped template is restored: panic kill-switch back, drift gone.
    assert "panic-sentinel-halts-writes" in names, names
    assert "drifted by hand" not in global_rules_path.read_text(encoding="utf-8")


def test_validate_reports_global_manifest(tmp_path: Path) -> None:
    """ADR-RT-018 §6: `validate <skill>` validates+reports the global manifest
    in addition to the per-skill one."""
    skill_folder, gvm, global_rules_path, env = _setup(tmp_path)
    _run(["init-global"], env=env, cwd=skill_folder)

    result = _run(["validate", str(skill_folder)], env=env, cwd=skill_folder)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    out = result.stdout.decode("utf-8", "replace")
    # The per-skill validation line AND a global-manifest line both appear.
    assert "non-owning-skill" in out, out
    assert "global" in out.lower() and "global.rules.toml" in out, out


def test_status_reports_global_presence_and_rules(tmp_path: Path) -> None:
    """ADR-RT-018 §6: `status --json` reports the global manifest's presence,
    rule count, and rule names."""
    skill_folder, gvm, global_rules_path, env = _setup(tmp_path)
    _run(["init-global"], env=env, cwd=skill_folder)

    result = _run(["status", "--json"], env=env, cwd=skill_folder)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    report = json.loads(result.stdout.decode("utf-8"))
    assert "global_rules" in report, report
    gr = report["global_rules"]
    assert gr["present"] is True, gr
    assert gr["rule_count"] >= 1, gr
    assert "panic-sentinel-halts-writes" in gr["rule_names"], gr


def test_absent_global_manifest_is_audited_and_first_seen_warns(tmp_path: Path) -> None:
    """TC-GE-35-06 (C03 portion): default shipped then deleted → the first fire
    from a cwd-root emits one audited `global-manifest-absent` record + a
    first-seen stderr pointing at `init-global`; the second fire from the same
    cwd-root is silent (no new absent record, no stderr)."""
    skill_folder, gvm, global_rules_path, env = _setup(tmp_path)
    _run(["init-global"], env=env, cwd=skill_folder)
    assert global_rules_path.exists()
    global_rules_path.unlink()  # operator deletes the shipped default

    audit_path = Path(env["GVM_AUDIT_PATH"])

    # Fire 1 — first-seen for this cwd-root.
    first = _run(
        ["dispatch"],
        env=env,
        cwd=skill_folder,
        stdin=json.dumps(_WRITE_PAYLOAD).encode("utf-8"),
    )
    assert first.returncode == 0, first.stderr.decode("utf-8", "replace")
    records = _read_records(audit_path)
    absent = [r for r in records if r["outcome"] == "global-manifest-absent"]
    assert len(absent) == 1, (
        f"first fire must audit one global-manifest-absent; {records!r}"
    )
    # Global-tier provenance on the absent record (review R27 M-1).
    assert absent[0].get("context", {}).get("rule_source") == "global", absent[0]
    first_stderr = first.stderr.decode("utf-8", "replace")
    assert "global.rules.toml" in first_stderr, first_stderr
    assert "init-global" in first_stderr, first_stderr

    # Fire 2 — same cwd-root → silent (seen-set suppresses the warning + the
    # re-audit is once-per-cwd-root, mirroring outside-enabled-roots).
    second = _run(
        ["dispatch"],
        env=env,
        cwd=skill_folder,
        stdin=json.dumps(_WRITE_PAYLOAD).encode("utf-8"),
    )
    assert second.returncode == 0, second.stderr.decode("utf-8", "replace")
    records2 = _read_records(audit_path)
    absent2 = [r for r in records2 if r["outcome"] == "global-manifest-absent"]
    # DELTA assertion (review R27 M-3b): the second fire adds NO new absent
    # record. Comparing against the first-fire count (not a bare `== 1`) cannot
    # pass vacuously if the first record were somehow lost — it pins the
    # once-per-cwd-root contract to "no increment", not "total happens to be 1".
    assert len(absent2) == len(absent), (
        f"second fire must NOT re-audit global-manifest-absent "
        f"(first={len(absent)}, after-second={len(absent2)}); {records2!r}"
    )
    second_stderr = second.stderr.decode("utf-8", "replace")
    assert "global.rules.toml" not in second_stderr, second_stderr
