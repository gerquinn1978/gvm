"""P2-C08 \u2605 Outside-in acceptance tests for the full 8-stage dispatch.

Subprocess-driven via the same PYTHONPATH-injection pattern as
test_cli_init_opt_out.py and test_cli_repair_config.py. The Hard Gate 8
smoke for P2-C08 is exactly this file's pytest invocation.

Each test fabricates a real config.toml + skill folder + SKILL.rules.toml,
pipes a Claude-Code-shaped JSON payload to `python -m gvm_hooks dispatch`,
and asserts the audit log JSONL plus exit code + stderr.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src"

# Canonical 15-field set sourced from `audit.outcomes.AUDIT_RECORD_FIELDS`
# (single source per shared rule 29 \u2014 BC-5 fix). R10 M-5: removed the
# `import sys as _sys` alias \u2014 use the existing `sys` import directly.
sys.path.insert(0, str(_SRC_ROOT))
from gvm_hooks.audit.outcomes import AUDIT_RECORD_FIELDS as _EXPECTED_KEYS  # noqa: E402,F401


def _run_dispatch(
    *,
    payload: dict,
    cwd: Path,
    env_extra: dict[str, str],
) -> subprocess.CompletedProcess[bytes]:
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(_SRC_ROOT)
    )
    env = {**os.environ, "PYTHONPATH": pythonpath}
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=str(cwd),
        timeout=15,
        check=False,
    )


def _write_skill(
    folder: Path,
    *,
    rule_event: str,
    must_exist: bool,
    path_target: str,
    enforcement: str = "block",
    on_error: str = "fail-closed",
    failure_mode: str = "schema-discipline",
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "SKILL.rules.toml"
    manifest.write_text(
        f"""schema_version = 1
description = "test skill"

[[rules]]
name = "test-rule"
event = "{rule_event}"
enforcement = "{enforcement}"
on_error = "{on_error}"
failure_mode = "{failure_mode}"
gated_artefact_or_tool = "{path_target}"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = {str(must_exist).lower()}
path = "{path_target}"
""",
        encoding="utf-8",
    )


def _write_config(config: Path, *, enabled_roots: list[Path]) -> None:
    config.parent.mkdir(parents=True, exist_ok=True)
    roots_literal = ", ".join(f'"{r.as_posix()}"' for r in enabled_roots)
    config.write_text(
        f"schema_version = 1\nenabled_roots = [{roots_literal}]\n",
        encoding="utf-8",
    )


def _payload_pre_read(*, path: str, session_id: str = "sess-1") -> dict:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": path},
        "session_id": session_id,
        "timestamp": "2026-05-15T10:00:00.000Z",
    }


def _read_audit_records(audit_path: Path) -> list[dict]:
    text = audit_path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _make_env(*, config: Path, registry: Path, audit: Path) -> dict[str, str]:
    return {
        "GVM_CONFIG_PATH": str(config),
        "GVM_REGISTRY_PATH": str(registry),
        "GVM_AUDIT_PATH": str(audit),
    }


# --- P9-C02: subprocess-safe `_BoomPredicate` shim --------------------------
#
# Three legacy tests in this file provoked the `on_error="continue"` swallow
# path by authoring a manifest with `type = "definitely-not-a-real-predicate-type"`.
# P4-C07b's ADR-RT-010 stage-4 hardening (`_validate_predicate` eager rejection
# at manifest-load time) made that provocation fail at load with `ManifestError`,
# never reaching dispatch. The runtime-failure contract still exists and still
# needs coverage; only the *provocation* must change.
#
# The unit-level pattern (`monkeypatch.setattr(predicates.REGISTRY, ...)`) does
# not propagate into a subprocess. Equivalent subprocess shim: write a
# `sitecustomize.py` to a tmp dir and prepend that dir to `PYTHONPATH`. Python's
# `site.py` auto-imports `sitecustomize` during interpreter startup, before
# `gvm_hooks.__main__` runs. The shim imports `gvm_hooks.predicates.REGISTRY`
# (triggering module-level REGISTRY construction) and inserts a `boom` entry
# whose `evaluate` raises `RuntimeError` at dispatch time.
#
# `boom` is a registered predicate type from the manifest validator's
# perspective, so stage-4 validation accepts it; `_evaluate_one_rule` catches
# the `RuntimeError` at stage-5 and routes via the rule's `on_error` policy.
def _install_boom_predicate_shim(tmp_path: Path) -> Path:
    """Write a `sitecustomize.py` that registers a runtime-raising `boom`
    predicate. Returns the directory to prepend to PYTHONPATH."""
    shim_dir = tmp_path / "_boom_shim"
    shim_dir.mkdir(parents=True, exist_ok=True)
    (shim_dir / "sitecustomize.py").write_text(
        '"""P9-C02 test shim: registers a runtime-raising `boom` predicate."""\n'
        "from gvm_hooks.predicates import REGISTRY\n"
        "\n"
        "class _BoomPredicate:\n"
        "    @staticmethod\n"
        "    def validate_config(config):  # noqa: ARG004 — protocol shape\n"
        "        # No-op: any config is accepted at manifest-load. The contract\n"
        "        # under test is the dispatch-time raise, not the schema check.\n"
        "        return None\n"
        "\n"
        "    @staticmethod\n"
        "    def evaluate(event, config):  # noqa: ARG004 — protocol shape\n"
        '        raise RuntimeError("simulated dispatch-time failure")\n'
        "\n"
        'REGISTRY["boom"] = _BoomPredicate()\n',
        encoding="utf-8",
    )
    return shim_dir


def _run_dispatch_with_boom(
    *,
    payload: dict,
    cwd: Path,
    env_extra: dict[str, str],
    shim_dir: Path,
) -> subprocess.CompletedProcess[bytes]:
    """As `_run_dispatch`, but with the boom-predicate shim dir prepended to
    PYTHONPATH so the subprocess auto-imports `sitecustomize.py` during
    startup and `REGISTRY["boom"]` is populated before manifest validation."""
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath_parts = [str(shim_dir), str(_SRC_ROOT)]
    if existing_pythonpath:
        pythonpath_parts.append(existing_pythonpath)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(pythonpath_parts)}
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=str(cwd),
        timeout=15,
        check=False,
    )


# --- Outside-in acceptance: TC-GE-1-01 + TC-GE-6-01 (full schema) ------


def test_pretooluse_read_pass_writes_15_field_record(tmp_path):
    """TC-GE-1-01 + TC-GE-6-01 shape: a passing PreToolUse:Read rule
    produces exit 0 and a single audit record carrying all 15 fields."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "my-skill"
    target = tmp_path / "exists.txt"
    target.write_text("present", encoding="utf-8")

    _write_skill(
        skill_folder,
        rule_event="PreToolUse:Read",
        must_exist=True,
        path_target=str(target),
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    result = _run_dispatch(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    records = _read_audit_records(audit)
    assert len(records) == 1
    record = records[0]
    assert set(record.keys()) == _EXPECTED_KEYS
    assert record["outcome"] == "pass"
    assert record["skill_id"] == "my-skill"
    assert record["rule_name"] == "test-rule"
    assert record["event"] == "PreToolUse:Read"
    assert record["pass_kind"] == "active"
    assert isinstance(record["latency_ms"], int) and record["latency_ms"] >= 0
    assert record["failure_mode"] == "schema-discipline"


# --- TC-GE-3-01 shape: block enforcement -------------------------------


def test_block_enforcement_exits_1_and_names_rule_and_manifest(tmp_path):
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "my-skill"
    missing_path = tmp_path / "absent.txt"
    _write_skill(
        skill_folder,
        rule_event="PreToolUse:Read",
        must_exist=True,
        path_target=str(missing_path),
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    result = _run_dispatch(
        payload=_payload_pre_read(path=str(missing_path)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
    )
    assert result.returncode == 1, result.stderr
    stderr = result.stderr.decode("utf-8", errors="replace")
    assert "test-rule" in stderr
    assert "SKILL.rules.toml" in stderr  # GE-12 manifest pointer
    records = _read_audit_records(audit)
    assert len(records) == 1
    assert records[0]["outcome"] == "block"
    assert set(records[0].keys()) == _EXPECTED_KEYS


# --- TC-GE-5-01 shape: on_error=continue masks predicate errors --------


def test_on_error_continue_records_error_but_exits_0(tmp_path):
    """A registered predicate that raises `RuntimeError` at dispatch time
    with `on_error=continue` produces audit `outcome=error` AND exit 0
    (ADR-RT-005 matrix).

    Migrated by P9-C02 off the unknown-predicate-type provocation. After
    P4-C07b's ADR-RT-010 stage-4 hardening, unknown predicate types are
    rejected eagerly at manifest-load and never reach dispatch — the
    runtime-failure contract is now provoked by the `boom` shim
    predicate registered via `sitecustomize.py`."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "my-skill"
    skill_folder.mkdir(parents=True)
    manifest = skill_folder / "SKILL.rules.toml"
    manifest.write_text(
        """schema_version = 1
description = "raises"

[[rules]]
name = "raises-rule"
event = "PreToolUse:Read"
enforcement = "block"
on_error = "continue"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "boom"

[rules.predicate.config]
""",
        encoding="utf-8",
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"
    shim_dir = _install_boom_predicate_shim(tmp_path)

    target = tmp_path / "trigger.txt"
    result = _run_dispatch_with_boom(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
        shim_dir=shim_dir,
    )
    assert result.returncode == 0, result.stderr
    records = _read_audit_records(audit)
    assert len(records) == 1
    assert records[0]["outcome"] == "error"
    assert set(records[0].keys()) == _EXPECTED_KEYS


# --- Stage-0 failure: missing config + repair-config in stderr ---------


def test_stage_0_missing_enabled_root_blocks_with_repair_config_hint(tmp_path):
    enabled_root = tmp_path / "definitely_missing_dir"
    config = tmp_path / "gvm" / "config.toml"
    # Write config pointing at a non-existent root.
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'schema_version = 1\nenabled_roots = ["{enabled_root.as_posix()}"]\n',
        encoding="utf-8",
    )
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    result = _run_dispatch(
        payload=_payload_pre_read(path="/nope"),
        cwd=tmp_path,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
    )
    assert result.returncode == 1
    stderr = result.stderr.decode("utf-8", errors="replace")
    assert "definitely_missing_dir" in stderr
    assert "repair-config" in stderr  # TC-GE-N10-01 acceptance shape
    # ADR-RT-011 one-record-per-rule-evaluation: stage-0 fallback writes one record.
    records = _read_audit_records(audit)
    assert len(records) == 1
    assert records[0]["outcome"] == "error"
    assert set(records[0].keys()) == _EXPECTED_KEYS


# --- TC-GE-N10-02 shape: outside-enabled-roots first-seen warning ------


def test_outside_enabled_roots_warns_first_silent_second(tmp_path):
    enabled_root = tmp_path / "skills"
    enabled_root.mkdir()
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    outside_cwd = tmp_path / "outside"
    outside_cwd.mkdir()

    env = _make_env(config=config, registry=registry, audit=audit)
    target = tmp_path / "any.txt"
    payload = _payload_pre_read(path=str(target))

    first = _run_dispatch(payload=payload, cwd=outside_cwd, env_extra=env)
    assert first.returncode == 0, first.stderr
    first_stderr = first.stderr.decode("utf-8", errors="replace")
    assert "outside enabled_roots" in first_stderr

    second = _run_dispatch(payload=payload, cwd=outside_cwd, env_extra=env)
    assert second.returncode == 0, second.stderr
    second_stderr = second.stderr.decode("utf-8", errors="replace")
    assert "outside enabled_roots" not in second_stderr

    records = _read_audit_records(audit)
    assert len(records) == 2
    for record in records:
        assert record["outcome"] == "outside-enabled-roots"
        assert set(record.keys()) == _EXPECTED_KEYS


# --- explicitly-no-rules outcome ---------------------------------------


def test_skill_with_no_rules_marker_exits_0(tmp_path):
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "no-rules-skill"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.no-rules").touch()

    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    target = tmp_path / "f.txt"
    target.touch()
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
    )
    assert result.returncode == 0, result.stderr
    records = _read_audit_records(audit)
    assert len(records) == 1
    assert records[0]["outcome"] == "explicitly-no-rules"
    assert set(records[0].keys()) == _EXPECTED_KEYS


# --- registered-no-match outcome ---------------------------------------


def test_event_with_no_matching_rule_records_no_match(tmp_path):
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "post-only"
    target = tmp_path / "x.txt"
    target.write_text("hi", encoding="utf-8")
    # Manifest has only PostToolUse:Write rule; payload is PreToolUse:Read.
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        f"""schema_version = 1
description = "post only"

[[rules]]
name = "post-rule"
event = "PostToolUse:Write"
enforcement = "block"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Write"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "{target}"
""",
        encoding="utf-8",
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    result = _run_dispatch(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
    )
    assert result.returncode == 0, result.stderr
    records = _read_audit_records(audit)
    assert len(records) == 1
    assert records[0]["outcome"] == "registered-no-match"
    assert set(records[0].keys()) == _EXPECTED_KEYS


# --- ADR-RT-005 matrix coverage (C-7 fix) ------------------------------
# The matrix has 12 cells: 4 (enforcement, on_error) rows x {pass, fail, raise}.
# Pre-fix only 3 cells were e2e-tested. These tests cover the remaining
# `warn` rows. The `raise` cells are exercised by the unknown-predicate-type
# path which `_evaluate_one_rule` returns as outcome="error".


def _write_warn_skill(folder: Path, *, target: Path, on_error: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.rules.toml").write_text(
        f"""schema_version = 1
description = "warn skill"

[[rules]]
name = "warn-rule"
event = "PreToolUse:Read"
enforcement = "warn"
on_error = "{on_error}"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "{target}"
""",
        encoding="utf-8",
    )


def _write_raise_skill(folder: Path, *, on_error: str) -> None:
    """Predicate that raises at dispatch time under the given on_error.

    P9-C02: migrated off unknown-predicate-type provocation (eagerly rejected
    at manifest-load post P4-C07b ADR-RT-010 stage-4) onto the `boom` shim
    predicate registered via `sitecustomize.py`. The runtime-failure contract
    remains identical; only the provocation moved from load-time to
    dispatch-time."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.rules.toml").write_text(
        f"""schema_version = 1
description = "raise"

[[rules]]
name = "raise-rule"
event = "PreToolUse:Read"
enforcement = "warn"
on_error = "{on_error}"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "boom"

[rules.predicate.config]
""",
        encoding="utf-8",
    )


def test_matrix_warn_failclosed_pass(tmp_path):
    """warn + fail-closed + pass -> exit 0, no stderr advisory."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    target = tmp_path / "exists.txt"
    target.write_text("x", encoding="utf-8")
    _write_warn_skill(skill_folder, target=target, on_error="fail-closed")
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "pass"


def test_matrix_warn_failclosed_fail(tmp_path):
    """warn + fail-closed + fail -> exit 0, advisory stderr."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    missing = tmp_path / "absent.txt"
    _write_warn_skill(skill_folder, target=missing, on_error="fail-closed")
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(missing)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "warn"
    assert b"reported (warn)" in result.stderr


def test_matrix_warn_failclosed_raise(tmp_path):
    """warn + fail-closed + raise -> exit 1 (fail-closed wins on raise).

    P9-C02 parallel-site fix: pre-migration this test accidentally passed
    against the manifest-load-rejection path (exit 1 + outcome=error happens
    to match a dispatch-time fail-closed raise). Now exercises a genuine
    dispatch-time raise via the `boom` shim."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    _write_raise_skill(skill_folder, on_error="fail-closed")
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    shim_dir = _install_boom_predicate_shim(tmp_path)
    result = _run_dispatch_with_boom(
        payload=_payload_pre_read(path="/anything"),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
        shim_dir=shim_dir,
    )
    assert result.returncode == 1, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "error"


def test_matrix_warn_continue_raise(tmp_path):
    """warn + continue + raise -> exit 0 (advisory) + stderr line.

    P9-C02: migrated to the `boom` shim. See `_install_boom_predicate_shim` rationale."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    _write_raise_skill(skill_folder, on_error="continue")
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    shim_dir = _install_boom_predicate_shim(tmp_path)
    result = _run_dispatch_with_boom(
        payload=_payload_pre_read(path="/anything"),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
        shim_dir=shim_dir,
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "error"
    assert b"reported (error-continue)" in result.stderr  # R10 M-1: discriminating kind


def test_block_failclosed_predicate_raise_exits_1(tmp_path):
    """block + fail-closed + raise (genuine dispatch-time raise) -> exit 1.

    P9-C02 parallel-site fix: pre-migration the docstring claimed "genuine
    raise" but the provocation was an unknown predicate type which post-P4-C07b
    is rejected at manifest-load, not dispatch-time. Now uses the `boom` shim
    so the raise genuinely happens inside dispatch stage-5."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        """schema_version = 1
description = "raise"

[[rules]]
name = "boom"
event = "PreToolUse:Read"
enforcement = "block"
on_error = "fail-closed"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "boom"

[rules.predicate.config]
""",
        encoding="utf-8",
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    shim_dir = _install_boom_predicate_shim(tmp_path)
    result = _run_dispatch_with_boom(
        payload=_payload_pre_read(path="/tmp/x"),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
        shim_dir=shim_dir,
    )
    assert result.returncode == 1
    assert _read_audit_records(audit)[0]["outcome"] == "error"


# --- R9 C-2: ADR-RT-005 matrix `* + continue` cells (4 cells) ----------
# R8 claimed 12/12; actually was 8/12. These cover the missing 4.


def _write_skill_with_continue(
    folder: Path, *, target: Path, enforcement: str, must_exist: bool
) -> None:
    """Skill with on_error=continue + given enforcement."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.rules.toml").write_text(
        f"""schema_version = 1
description = "matrix"

[[rules]]
name = "continue-rule"
event = "PreToolUse:Read"
enforcement = "{enforcement}"
on_error = "continue"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = {str(must_exist).lower()}
path = "{target}"
""",
        encoding="utf-8",
    )


def test_matrix_block_continue_pass(tmp_path):
    """block + continue + pass -> exit 0, no stderr."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    target = tmp_path / "exists.txt"
    target.write_text("x", encoding="utf-8")
    _write_skill_with_continue(
        skill_folder, target=target, enforcement="block", must_exist=True
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "pass"


def test_matrix_block_continue_fail(tmp_path):
    """block + continue + fail -> exit 1 (block wins on actual failure)."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    missing = tmp_path / "absent.txt"
    _write_skill_with_continue(
        skill_folder, target=missing, enforcement="block", must_exist=True
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(missing)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
    )
    assert result.returncode == 1, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "block"


def test_matrix_warn_continue_pass(tmp_path):
    """warn + continue + pass -> exit 0, silent."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    target = tmp_path / "exists.txt"
    target.write_text("x", encoding="utf-8")
    _write_skill_with_continue(
        skill_folder, target=target, enforcement="warn", must_exist=True
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(target)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "pass"


def test_matrix_warn_continue_fail(tmp_path):
    """warn + continue + fail -> exit 0 (warn), advisory stderr."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    missing = tmp_path / "absent.txt"
    _write_skill_with_continue(
        skill_folder, target=missing, enforcement="warn", must_exist=True
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    result = _run_dispatch(
        payload=_payload_pre_read(path=str(missing)),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "warn"
    assert b"reported (warn)" in result.stderr


def test_matrix_block_continue_raise(tmp_path):
    """R10 C-5: block + continue + raise -> exit 0 (advisory) with stderr.
    R9 C-2 added 4 cells but missed this 5th (block + continue + raise).
    Matrix is now genuinely 12/12.

    P9-C02: migrated to the `boom` shim. See `_install_boom_predicate_shim` rationale."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "s"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        """schema_version = 1
description = "block continue raise"

[[rules]]
name = "boom-rule"
event = "PreToolUse:Read"
enforcement = "block"
on_error = "continue"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "boom"

[rules.predicate.config]
""",
        encoding="utf-8",
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    audit = tmp_path / "audit.jsonl"
    shim_dir = _install_boom_predicate_shim(tmp_path)
    result = _run_dispatch_with_boom(
        payload=_payload_pre_read(path="/anything"),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=tmp_path / "reg.json", audit=audit),
        shim_dir=shim_dir,
    )
    assert result.returncode == 0, result.stderr
    assert _read_audit_records(audit)[0]["outcome"] == "error"
    assert (
        b"reported (error-continue)" in result.stderr
    )  # R10 M-1: error+continue uses discriminating kind


# --- P9-C02 positive contract: eager rejection at manifest load ------------


def test_manifest_unknown_predicate_type_rejected_at_load(tmp_path):
    """ADR-RT-010 stage-4 eager-rejection contract, integration scope.

    A manifest declaring an unregistered predicate type MUST be rejected at
    manifest-load (stage 4), BEFORE dispatch is attempted. The subprocess
    must exit non-zero, surface `ManifestError` with the unknown type name
    on stderr, and MUST NOT write a successful audit record. Unit-scope
    coverage (`test_manifest.py::test_load_manifest_rejects_unregistered_predicate_type`)
    locks the helper contract; this test locks the end-to-end contract
    via the dispatch CLI so a future regression that defers unknown-type
    rejection back to runtime is caught at integration scope."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "my-skill"
    skill_folder.mkdir(parents=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        """schema_version = 1
description = "rejects at load"

[[rules]]
name = "unknown-type-rule"
event = "PreToolUse:Read"
enforcement = "block"
on_error = "continue"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "definitely-not-a-real-predicate-type"

[rules.predicate.config]
must_exist = true
path = "/tmp/anything"
""",
        encoding="utf-8",
    )
    config = tmp_path / "gvm" / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    registry = tmp_path / "gvm" / "registered-skills.json"
    audit = tmp_path / "gvm" / "hook-audit.jsonl"

    result = _run_dispatch(
        payload=_payload_pre_read(path="/anything"),
        cwd=skill_folder,
        env_extra=_make_env(config=config, registry=registry, audit=audit),
    )

    # Triple-assertion: exit code + stderr discriminator + audit-record absence
    # (McConnell: a single assertion would miss two-thirds of the contract).
    assert result.returncode != 0, (
        "manifest declaring an unregistered predicate type must NOT succeed"
    )
    stderr = result.stderr.decode("utf-8", errors="replace")
    assert "unknown predicate type" in stderr, stderr
    assert "'definitely-not-a-real-predicate-type'" in stderr, stderr

    # The audit file should either not exist (no record written) or be empty.
    # ADR-RT-011 one-record-per-rule-evaluation allows a stage-0/stage-4 error record;
    # the contract here is that NO successful pass/block/warn record was
    # written for a manifest that should have failed validation.
    if audit.exists():
        records = _read_audit_records(audit)
        for record in records:
            assert record["outcome"] not in ("pass", "block", "warn"), (
                f"unknown predicate type produced a non-error audit outcome: "
                f"{record['outcome']}"
            )
