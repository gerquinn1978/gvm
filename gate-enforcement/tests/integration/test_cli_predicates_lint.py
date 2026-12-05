"""P4-C01f-a/b/c ★ Outside-in acceptance test for `predicates lint` CLI.

Subprocess-driven; mirrors the PYTHONPATH-injection pattern from
test_cli_init_opt_out.py.

ADR-RA-012 L1 (Schema present) + L2 (Symmetry / bijection) + L3
(Registry presence) are exercised against the real
`src/gvm_hooks/predicates/` tree. All registered predicates carry
`SCHEMA` after P4-C01f-a (artefact_existence migrated in-chunk; the
other six in the P4-C01e-* fan-out) AND all delegate to
`_shared.reguard` (schema-delegation regime — L2 passes by
construction). The lint MUST exit 0 clean against the real tree.

ADR-RA-013 D1 (accepted keys equal) + D2 (required/optional alignment)
activate via the `--drift` opt-in flag. The drift check on the real
tree is EXPECTED to surface findings (recursive-irony dogfood signal —
spec §4 and SCHEMAs are not in lock-step today). The acceptance
contract is "the detector surfaces drift" not "no drift exists".
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


_SRC_ROOT = Path(__file__).resolve().parents[2] / "src"


def _run_cli(*args: str) -> subprocess.CompletedProcess[bytes]:
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(_SRC_ROOT)
    )
    env = {**os.environ, "PYTHONPATH": pythonpath}
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", *args],
        capture_output=True,
        env=env,
        timeout=10,
        check=False,
    )


def test_predicates_lint_real_tree_exits_clean() -> None:
    """All seven registered predicates carry SCHEMA and delegate to
    `_shared.reguard` — L1 + L2 + L3 all clean. Lint MUST return 0."""
    result = _run_cli("predicates", "lint")
    assert result.returncode == 0, (
        f"lint failed unexpectedly\n"
        f"stdout: {result.stdout.decode()}\n"
        f"stderr: {result.stderr.decode()}"
    )
    # Summary line on stdout — surfaces "0 findings" so a user knows the
    # check ran (per feedback_no_silent_allows: silent success is opaque).
    assert b"0 findings" in result.stdout or b"OK" in result.stdout


def test_predicates_unknown_action_exits_usage_error() -> None:
    """`predicates wibble` → exit 2 + usage. No silent allow."""
    result = _run_cli("predicates", "wibble")
    assert result.returncode == 2
    assert b"usage" in result.stderr.lower() or b"unknown" in result.stderr.lower()


def test_predicates_no_action_exits_usage_error() -> None:
    """`predicates` with no action → exit 2 + usage."""
    result = _run_cli("predicates")
    assert result.returncode == 2


def test_predicates_lint_drift_flag_clean_on_real_tree() -> None:
    """ADR-RA-013 — after P4-C01f-e spec edits, `predicates lint --drift`
    on the real tree MUST be clean. Contract:
    - exit 0
    - stdout contains `0 drift finding(s)`
    - stderr contains no `drift-*` finding lines.

    Inverted from the prior P4-C01f-c acceptance test (which asserted the
    detector surfaced findings during the recursive-irony dogfood window).
    """
    result = _run_cli("predicates", "lint", "--drift")
    stdout = result.stdout.decode()
    stderr = result.stderr.decode()
    assert result.returncode == 0, (
        f"--drift expected clean but exit={result.returncode}\n"
        f"stdout: {stdout}\nstderr: {stderr}"
    )
    assert "0 drift findings" in stdout, stdout
    # No drift-* finding codes should appear in stderr.
    assert "drift-spec-section-missing" not in stderr, stderr
    assert "drift-extra-key-code" not in stderr, stderr
    assert "drift-schema-unextractable" not in stderr, stderr
    assert "drift-required-mismatch" not in stderr, stderr
    assert "drift-optional-mismatch" not in stderr, stderr


def test_predicates_lint_unknown_flag_exits_usage_error() -> None:
    """`predicates lint --bogus` → exit 2 + usage."""
    result = _run_cli("predicates", "lint", "--bogus")
    assert result.returncode == 2


def test_predicates_lint_drift_no_schema_unextractable_findings() -> None:
    """P4-C01f-d — after inlining literal frozenset({...}) at the SCHEMA
    call sites in `citation_extraction.py` and `content_shape.py`, the
    AST extractor (lint.py `_extract_keyword_frozenset`) can read both
    schemas. `drift-schema-unextractable` MUST NOT appear in stderr for
    either predicate.

    The other 3 findings (path_glob + roster-validation + session-presence)
    remain until the spec-edit chunk lands; that's expected.
    """
    result = _run_cli("predicates", "lint", "--drift")
    stdout = result.stdout.decode()
    stderr = result.stderr.decode()
    # Positive anchor: --drift pass ran (stdout always reports a count line,
    # even on clean). Without this, an empty stdout from a crashed --drift
    # pass would silently satisfy the absence assertions.
    assert "drift findings" in stdout or "drift finding" in stdout, stdout
    # The two unextractable findings MUST be gone.
    assert "drift-schema-unextractable" not in stderr, (
        f"unextractable schema findings expected gone after P4-C01f-d:\n"
        f"{stderr}"
    )
    assert "citation-extraction:drift-schema-unextractable" not in stderr, stderr
    assert "content-shape:drift-schema-unextractable" not in stderr, stderr
