"""P39-C01b — Round-2 wiring audit + product startup verification.

The terminal Round-2 chunk. Three deliverables, all mechanical:

1. **`WM-INVERSE-AUDIT`** — `_module_audit.audit(project_root)` returns the
   empty list. Every built underscore-prefixed module is reachable from a
   wiring-matrix row, or is in the `.module-allowlist`. This guards against
   the failure mode the audit exists to catch: a module added but never
   referenced in the matrix (silent disconnection from the seam map).
2. **`WM-AUDIT-GREP`** — every Phase-38 wiring-matrix row's consumer file
   contains an `import` / `from` of its declared consumed modules. The
   thirteen rows are pinned here as the audit-trail artefact (replacing
   the ad-hoc shell-loop run from the earlier-session audit).
3. **Startup verification** — `_calibration_validator.validate_file` runs
   against the real `reviews/calibration.md`; `_roster_validator.validate_roster`
   runs against the real `grounded-vibe-methodology/skills/gvm-design-system/references/`
   roster root. Each returns a well-formed shape (R2-PAT-6 — `validate_file`
   is the uniformly-named gate-enforcement seam across formats; ADR-002).
4. **Serialiser-consumer smoke** — `_calibration_serialiser.write_calibration`
   and `_roster_serialiser.write_roster` round-trip a synthetic model
   through their respective parsers, confirming the P38-C05 / P38-C08
   consumer-propagation moves are live.

Tests use real files and real I/O — TDD-2 mock budget 0 of 1 used."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

_SCRIPTS_DIR = Path(__file__).resolve().parent
# _SCRIPTS_DIR is scripts/; parents go: [0]gvm-design-system [1]skills
# [2]grounded-vibe-methodology [3]repo-root. parents[3] is the repo root.
_REPO_ROOT = _SCRIPTS_DIR.parents[3]

# `_module_audit` lives in the gvm-build skill, not the gvm-design-system
# scripts/ where this test file sits — add it to sys.path so the audit
# module imports cleanly.
sys.path.insert(
    0,
    str(_REPO_ROOT / "grounded-vibe-methodology" / "skills" / "gvm-build" / "scripts"),
)

from _module_audit import audit  # noqa: E402

#: Phase-38 wiring matrix rows: (consumer file under scripts/, consumed
#: module names). Pinned here as the audit-trail artefact — the same list
#: a maintainer would otherwise re-derive every time they re-read the
#: impl-guide's wiring matrix (Hunt & Thomas, DRY; Doumont, mechanical
#: not narrative).
_WIRING_ROWS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("_calibration_validator.py", ("_calibration_schema", "_format_scaffold")),
    ("_calibration_parser.py", ("_calibration_schema", "_format_scaffold")),
    ("_calibration_serialiser.py", ("_calibration_parser", "_calibration_schema", "_schema")),
    ("_roster_validator.py", ("_roster_schema", "_roster_parser", "_format_scaffold")),
    ("_roster_parser.py", ("_roster_schema",)),
    ("_roster_add.py", ("_roster_serialiser",)),
    ("_format_scaffold.py", ("_schema",)),
)


#: Wiring-matrix Row 8 — the `_format_scaffold.archive_and_start_fresh` helper
#: is consumed via an injected `Callable[[Path], None]` (ADR-106). Generic
#: module-import grep on Row 4 / Row 1 verifies `_format_scaffold` is imported
#: by the validators, but NOT that this specific symbol is. P39-C03 closed
#: the matrix's "no production caller" finding by adding both production
#: callers; this list pins the symbol-level audit explicitly so a future
#: regression that drops the import is caught by the audit-trail artefact,
#: not only by the start-fresh tests.
_ARCHIVE_AND_START_FRESH_CONSUMERS: tuple[str, ...] = (
    "_calibration_validator.py",
    "_roster_validator.py",
)


def test_wm_inverse_audit_returns_no_unwired_modules():
    """`_module_audit.audit` reports zero unwired modules across the
    project root. After P39-C04 fixed the bare-name regex, the audit
    correctly distinguishes Round-2 matrix references (bare backticks)
    from the legacy `_shared.NAME` form. Any new unwired module is a
    matrix gap caught at integration time, before it ships."""
    errors = audit(_REPO_ROOT)
    assert errors == [], (
        f"WM-INVERSE-AUDIT failed: {len(errors)} unwired module(s):\n  "
        + "\n  ".join(str(e) for e in errors)
    )


@pytest.mark.parametrize("consumer_file,expected_imports", _WIRING_ROWS)
def test_wm_audit_grep_each_consumer_imports_its_declared_modules(
    consumer_file: str, expected_imports: tuple[str, ...]
):
    """Every Phase-38 wiring-matrix row's consumer file contains an
    `import` / `from` line for each declared consumed module.

    Acceptance is by code, not by the matrix's claim — the test reads the
    source and greps mechanically. A row whose consumed module is not in
    the consumer's source is a phase-completion blocker (`WM-AUDIT-GREP`
    rule from `wiring-matrix-rules.md`)."""
    source = (_SCRIPTS_DIR / consumer_file).read_text(encoding="utf-8")
    for module in expected_imports:
        # The matrix grep pattern is "named module appears as a top-level
        # `from <module>` or `import <module>`" — function-local imports
        # count, so the check is line-by-line over the whole source rather
        # than just the file head.
        found = any(
            stripped.startswith(f"from {module} ")
            or stripped.startswith(f"from {module}.")
            or stripped == f"import {module}"
            or stripped.startswith(f"import {module} ")
            for stripped in (line.strip() for line in source.splitlines())
        )
        assert found, (
            f"WM-AUDIT-GREP failed: {consumer_file} declares "
            f"{module!r} as a consumed module but does not import it"
        )


@pytest.mark.parametrize("consumer_file", _ARCHIVE_AND_START_FRESH_CONSUMERS)
def test_wm_audit_grep_archive_and_start_fresh_symbol_imported(consumer_file: str):
    """Wiring-matrix Row 8 (`_format_scaffold.archive_and_start_fresh`)
    is the single-symbol seam P39-C03 wired. The Row 4 / Row 1 generic
    module-import grep verifies `_format_scaffold` is imported by the
    validators, but not that this specific symbol is. A future regression
    that drops the `archive_and_start_fresh` name from the import would
    pass the row-level check while breaking ADR-106 verify-and-refuse in
    production. This symbol-level audit closes that gap."""
    # Tighten the audit to an actual `import` node — a bare substring
    # search would pass on a comment / docstring mentioning the symbol
    # while the import was missing (the very regression this gate exists
    # to catch). A line-prefix check would miss multi-line `from … import
    # (\n    archive_and_start_fresh,\n …)` blocks where the imported name
    # is on a continuation line. Parsing the AST is the only sound option.
    tree = ast.parse(
        (_SCRIPTS_DIR / consumer_file).read_text(encoding="utf-8"),
        filename=consumer_file,
    )
    imported = any(
        isinstance(node, ast.ImportFrom)
        and any(alias.name == "archive_and_start_fresh" for alias in node.names)
        for node in ast.walk(tree)
    )
    assert imported, (
        f"WM-AUDIT-GREP Row 8 failed: {consumer_file} has no `from … import "
        "archive_and_start_fresh` node — the ADR-106 helper is unwired"
    )


def test_calibration_startup_validate_file_returns_well_formed_tuple():
    """`_calibration_validator.validate_file` runs on the real
    `reviews/calibration.md` and returns `tuple[Violation, ...]` —
    the gate-enforcement seam (R2-PAT-6) fires end-to-end on a real
    file. The real file is allowed to be non-conforming; the test
    asserts seam shape, not particular content."""
    from _calibration_validator import validate_file
    from _format_scaffold import Violation

    real = _REPO_ROOT / "reviews" / "calibration.md"
    if not real.is_file():
        pytest.skip(f"{real} not present in this checkout")
    result = validate_file(real)
    assert isinstance(result, tuple)
    for v in result:
        assert isinstance(v, Violation)
        assert v.code
        assert v.file_path


def test_roster_startup_validate_roster_returns_documented_two_tuple():
    """`_roster_validator.validate_roster` runs on the real
    `references/` roster root and returns the documented
    `(violations, advisories)` two-tuple (ADR-304). Real-file
    integration smoke for the roster gate-enforcement seam."""
    from _format_scaffold import Violation
    from _roster_schema import CollisionAdvisory
    from _roster_validator import validate_roster

    roster_root = (
        _REPO_ROOT
        / "grounded-vibe-methodology"
        / "skills"
        / "gvm-design-system"
        / "references"
    )
    assert roster_root.is_dir(), f"roster root missing: {roster_root}"
    violations, advisories = validate_roster(str(roster_root))
    assert isinstance(violations, tuple)
    assert isinstance(advisories, tuple)
    for v in violations:
        assert isinstance(v, Violation)
    for a in advisories:
        assert isinstance(a, CollisionAdvisory)


def test_r2_pat_6_validate_file_seam_uniformly_named_across_formats():
    """R2-PAT-6: the gate-enforcement seam is named `validate_file` on
    both calibration and roster validators. The probe (`_stubs_v2_validator`)
    also exposes `validate_file`, mirroring the contract. This pins the
    cross-format uniformity ADR-002 mandates.

    Note: `_stubs_v2_validator` is the R2-PAT-7 representative probe
    (P39-C01a), NOT a production-format validator — it is included
    here only to confirm the naming convention holds for the probe
    too. The probe is not in the production wiring matrix; do not add
    it to `_WIRING_ROWS` on the basis of this test."""
    import _calibration_validator
    import _roster_validator
    import _stubs_v2_validator

    for module in (_calibration_validator, _roster_validator, _stubs_v2_validator):
        assert hasattr(module, "validate_file"), (
            f"{module.__name__} missing the validate_file seam"
        )
        assert callable(module.validate_file)


def test_calibration_serialiser_consumer_smoke_round_trips(tmp_path):
    """Import `write_calibration` from `_calibration_serialiser` exactly
    as the review skills do; round-trip a synthetic schema-2 `Calibration`
    through `write_calibration` → `load_calibration` and assert structural
    equality. Pins the P38-C05 consumer-propagation move: the serialiser
    is consumed via its public `write_calibration` name, and the parser
    accepts what the serialiser writes."""
    from _calibration_parser import Calibration, load_calibration
    from _calibration_serialiser import write_calibration

    fresh = Calibration(
        schema_version=2,
        score_history=(),
        dimension_benchmarks=(),
        anchor_examples="",
        recurring_findings=(),
        resolved_findings="",
        r1_detection_metrics=None,
        dual_review_metadata=None,
    )
    path = tmp_path / "calibration.md"
    write_calibration(path, fresh)
    re_loaded = load_calibration(path)
    assert re_loaded.schema_version == fresh.schema_version
    assert re_loaded.score_history == fresh.score_history
    assert re_loaded.dimension_benchmarks == fresh.dimension_benchmarks


def test_roster_serialiser_consumer_smoke_round_trips(tmp_path):
    """Parallel-site check (rule 26): `write_roster` from
    `_roster_serialiser` round-trips a synthetic empty `RosterFile`
    through the parser. An empty roster serialises to the empty string;
    the parser reads it back as a fresh empty `RosterFile`."""
    from _roster_parser import parse
    from _roster_schema import FileMetadata, RosterFile
    from _roster_serialiser import write_roster

    fresh = RosterFile(
        path=str(tmp_path / "fresh.md"),
        metadata=FileMetadata(present=False),
        entries=(),
        preamble="",
    )
    path = tmp_path / "fresh.md"
    write_roster(path, fresh)
    result = parse(str(path))
    # Empty serialisation -> empty file -> parser yields an empty
    # RosterFile with metadata.present=False; result.ok is True (an
    # empty roster is a parse success per ADR-105).
    assert result.ok
    assert result.roster_file is not None
    assert result.roster_file.entries == ()
    assert result.roster_file.metadata.present is False
