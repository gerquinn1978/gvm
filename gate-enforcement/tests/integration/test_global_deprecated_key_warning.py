"""P42-C04 (ADR-PG-005) ★ `init-global` nudges renaming a DEPRECATED arg-match
config key, regardless of glob shape — the integration-closure rewrite of the
retired `test_global_stale_glob_warning.py`.

History: P4-C06b shipped `detect_stale_paired_globs`, which fired only on a
*relative* `primary_path_glob` (the "silently dead glob" symptom). ADR-PG-003
makes a relative arg-match glob *work*, dissolving that correctness premise;
ADR-PG-005 repurposes the init-global no-clobber warning *surface* to flag the
deprecated **key name** instead — for BOTH renamed arg-match keys
(`primary_path_glob`→`primary_arg_glob`, `path_denylist`→`arg_path_denylist`),
irrespective of glob shape. The `path_denylist` case below is the coverage this
rewrite adds; the retired detector never saw `triage-bypass`.

The source-template rename is no-clobber: an operator who already ran
`init-global` keeps the deprecated key in their live manifest. This acceptance
test pins the upgrade path — running `init-global` against an existing manifest
carrying a deprecated key emits a stderr warning naming the rule and the
canonical replacement, WITHOUT overwriting the file.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[2] / "src")

_PAIRED_DEPRECATED = textwrap.dedent(
    """\
    schema_version = 1

    [[rules]]
    name = "specs-md-must-have-html-companion"
    event = "Stop"
    enforcement = "warn"
    on_error = "continue"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "specs"
    description = "deprecated paired-file key fixture"

    [rules.predicate]
    type = "paired-file"

    [rules.predicate.config]
    primary_path_arg = "file_path"
    primary_suffix = ".md"
    pair_suffix = ".html"
    within_next_n_writes = 20
    primary_path_glob = "specs/*.md"
    """
)

_TRIAGE_DEPRECATED = textwrap.dedent(
    """\
    schema_version = 1

    [[rules]]
    name = "triage-bypass-guard"
    event = "Stop"
    enforcement = "warn"
    on_error = "continue"
    failure_mode = "triage-bypass"
    gated_artefact_or_tool = "review findings"
    description = "deprecated triage-bypass key fixture"

    [rules.predicate]
    type = "triage-bypass"

    [rules.predicate.config]
    finding_marker_regex = "FINDING-\\\\d+"
    disposition_marker_regex = "DISPOSITION:"
    require_ask_user_question_between = true
    path_denylist = ["vendor/*", "node_modules/*"]
    """
)

_CANONICAL = textwrap.dedent(
    """\
    schema_version = 1

    [[rules]]
    name = "specs-md-must-have-html-companion"
    event = "Stop"
    enforcement = "warn"
    on_error = "continue"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "specs"
    description = "canonical-key fixture"

    [rules.predicate]
    type = "paired-file"

    [rules.predicate.config]
    primary_path_arg = "file_path"
    primary_suffix = ".md"
    pair_suffix = ".html"
    within_next_n_writes = 20
    primary_arg_glob = "specs/*.md"
    """
)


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
    args: list[str], *, env: dict[str, str], cwd: Path
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", *args],
        input=b"",
        env=env,
        cwd=str(cwd),
        capture_output=True,
        timeout=30,
    )


def _init_global(tmp_path: Path, manifest: str) -> tuple[str, str]:
    """Run init-global against an existing manifest; return (stderr, on-disk text)."""
    gvm = tmp_path / "gvm"
    gvm.mkdir(parents=True)
    (gvm / "config.toml").write_text(
        'schema_version = 1\nenabled_roots = ["/"]\n', encoding="utf-8"
    )
    global_rules_path = gvm / "global.rules.toml"
    global_rules_path.write_text(manifest, encoding="utf-8")
    result = _run(["init-global"], env=_env(gvm, global_rules_path), cwd=tmp_path)
    assert result.returncode != 0, "init-global must still refuse to clobber"
    return (
        result.stderr.decode("utf-8", "replace"),
        global_rules_path.read_text(encoding="utf-8"),
    )


def test_init_global_warns_on_deprecated_paired_key_without_overwriting(
    tmp_path: Path,
) -> None:
    stderr, on_disk = _init_global(tmp_path, _PAIRED_DEPRECATED)

    # No-clobber preserved: the manifest is NOT overwritten.
    assert on_disk == _PAIRED_DEPRECATED, (
        "init-global must not modify the existing manifest (no-clobber)"
    )
    assert "specs-md-must-have-html-companion" in stderr, (
        f"warning must name the rule; stderr={stderr!r}"
    )
    assert "primary_path_glob" in stderr and "primary_arg_glob" in stderr, (
        f"warning must name the deprecated key and its canonical replacement; "
        f"stderr={stderr!r}"
    )


def test_init_global_warns_on_deprecated_triage_key(tmp_path: Path) -> None:
    """The coverage the rewrite ADDS: the retired stale-glob detector never saw
    `triage-bypass`. ADR-PG-005's deprecated-key detector flags `path_denylist`
    and names the canonical `arg_path_denylist`."""
    stderr, on_disk = _init_global(tmp_path, _TRIAGE_DEPRECATED)

    assert on_disk == _TRIAGE_DEPRECATED, "no-clobber must hold"
    assert "triage-bypass-guard" in stderr, (
        f"warning must name the rule; stderr={stderr!r}"
    )
    assert "path_denylist" in stderr and "arg_path_denylist" in stderr, (
        f"warning must name the deprecated key and its canonical replacement; "
        f"stderr={stderr!r}"
    )


def test_init_global_surfaces_unreadable_manifest_not_silent(tmp_path: Path) -> None:
    """The deprecated-key scan read path is fail-loud, not silent (review I-8,
    R30; no-silent-allows). When the existing manifest is unreadable, init-global
    must (a) still emit the no-clobber refusal (exit 1), and (b) surface a
    'could not read' warning rather than swallowing the OSError. Skipped when
    running as root (chmod 0o000 does not deny root)."""
    import pytest

    if hasattr(os, "getuid") and os.getuid() == 0:
        pytest.skip("chmod 0o000 does not deny root")

    gvm = tmp_path / "gvm"
    gvm.mkdir(parents=True)
    (gvm / "config.toml").write_text(
        'schema_version = 1\nenabled_roots = ["/"]\n', encoding="utf-8"
    )
    global_rules_path = gvm / "global.rules.toml"
    global_rules_path.write_text(_PAIRED_DEPRECATED, encoding="utf-8")
    global_rules_path.chmod(0o000)
    try:
        result = _run(["init-global"], env=_env(gvm, global_rules_path), cwd=tmp_path)
        stderr = result.stderr.decode("utf-8", "replace")
        assert result.returncode == 1, "no-clobber refusal must still exit 1"
        assert "could not read" in stderr, (
            f"unreadable manifest must be surfaced, not swallowed; stderr={stderr!r}"
        )
    finally:
        global_rules_path.chmod(0o644)


def test_init_global_no_deprecation_nudge_for_canonical_keys(tmp_path: Path) -> None:
    """A manifest already on the canonical keys gets only the ordinary
    no-clobber refusal — no deprecation nudge."""
    stderr, _ = _init_global(tmp_path, _CANONICAL)
    assert "primary_path_glob" not in stderr and "path_denylist" not in stderr, (
        f"no deprecation nudge expected for canonical-key manifest; stderr={stderr!r}"
    )
