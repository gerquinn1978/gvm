"""P40-C03 — Pattern conformance audit (negative-path tests).

Closes six MUST-priority test cases that the existing pytest suite asserted
only via positive-path examples:

- TC-R2-PAT-2-02: file type missing one of the four mandatory modules
- TC-R2-PAT-3-02: file-type code reimplements scaffolding machinery
- TC-R2-PAT-4-02: parser restates a schema-declared column tuple
- TC-R2-PAT-6-02: format module imports an enforcement-side (hook) module
- TC-R2-PAT-7-02: new structural kind forces a scaffolding edit (proxy)
- TC-R2-RST-6-02: roster consumer entry point does not call validate_*

The audit helpers are module-level (inline) per the impl guide — keeping
P40-C03 a pure test-only chunk with no new production-namespace module and
no wiring-matrix row. Each negative-path test constructs a deliberate
violation in tmp_path and asserts the matching helper flags it; where
reasonable each test also sweeps the live `scripts/` root and asserts the
helper does NOT flag production code (positive-control).

Test 5 (PAT-7-02) is explicitly a *document-level proxy* — the impl guide
acknowledges that authoring a real "new structural kind" event requires
introducing a new file type, which is out of scope for an acceptance-
evidence chunk. The proxy asserts the pattern document names R2-PAT-7's
failure signal in the prescribed terms.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

_LIVE_SCRIPTS_ROOT = Path(__file__).resolve().parent
_PATTERN_DOC = (
    _LIVE_SCRIPTS_ROOT.parent
    / "references"
    / "full-machine-readability-pattern.md"
)
_SCAFFOLD_MODULE = _LIVE_SCRIPTS_ROOT / "_format_scaffold.py"


@dataclass(frozen=True)
class AuditViolation:
    kind: str
    path: Path
    detail: str


# ----------------------------------------------------------- helpers (5)


def _audit_module_quadruple(scripts_root: Path) -> tuple[AuditViolation, ...]:
    """For each ``_<type>_schema.py`` in *scripts_root*, assert a parser,
    serialiser, and validator module also exist (PAT-2). Returns one
    violation per missing module."""
    REQUIRED_SUFFIXES = ("parser", "serialiser", "validator")
    violations: list[AuditViolation] = []
    for schema_path in sorted(scripts_root.glob("_*_schema.py")):
        type_name = schema_path.stem[1:-len("_schema")]
        for suffix in REQUIRED_SUFFIXES:
            sibling = scripts_root / f"_{type_name}_{suffix}.py"
            if not sibling.is_file():
                violations.append(AuditViolation(
                    kind="pat-2-missing-module",
                    path=schema_path,
                    detail=f"type '{type_name}' missing _{type_name}_{suffix}.py",
                ))
    return tuple(violations)


def _public_function_names(module_path: Path) -> frozenset[str]:
    """Top-level ``def`` names not prefixed with ``_``. Uses ``ast.walk``
    over the parsed module, picking only ``FunctionDef`` / ``AsyncFunctionDef``
    nodes that are direct children of the Module body (not nested)."""
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    return frozenset(
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
    )


def _audit_scaffolding_reimplementation(
    scripts_root: Path,
    scaffold_module: Path = _SCAFFOLD_MODULE,
) -> tuple[AuditViolation, ...]:
    """Flag any ``_*.py`` (other than ``_format_scaffold.py`` itself) whose
    top-level functions collide with a public function name exported by
    the scaffolding (PAT-3)."""
    if not scaffold_module.is_file():
        return ()
    scaffold_names = _public_function_names(scaffold_module)
    violations: list[AuditViolation] = []
    for module_path in sorted(scripts_root.glob("_*.py")):
        if module_path.resolve() == scaffold_module.resolve():
            continue
        try:
            tree = ast.parse(module_path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in scaffold_names:
                    violations.append(AuditViolation(
                        kind="pat-3-scaffolding-reimplementation",
                        path=module_path,
                        detail=f"redefines scaffolding function '{node.name}'",
                    ))
    return tuple(violations)


def _declared_column_header_tuples(
    scripts_root: Path,
) -> frozenset[tuple[str, ...]]:
    """Extract every ``ColumnSet(headers=(...))`` tuple of string constants
    declared in any ``_*_schema.py`` in *scripts_root*. The match key is
    the tuple-of-strings; order is significant (the schema's declared
    order IS the canonical order)."""
    headers: set[tuple[str, ...]] = set()
    for schema_path in sorted(scripts_root.glob("_*_schema.py")):
        try:
            tree = ast.parse(schema_path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "ColumnSet"):
                continue
            for kw in node.keywords:
                if kw.arg != "headers" or not isinstance(kw.value, ast.Tuple):
                    continue
                if all(isinstance(e, ast.Constant) and isinstance(e.value, str)
                       for e in kw.value.elts):
                    headers.add(tuple(e.value for e in kw.value.elts))
    return frozenset(headers)


def _audit_column_tuple_restated(
    scripts_root: Path,
) -> tuple[AuditViolation, ...]:
    """In any ``_*_parser.py``, flag tuple/list literals of string constants
    that equal a declared schema ``ColumnSet.headers`` tuple (PAT-4)."""
    declared = _declared_column_header_tuples(scripts_root)
    if not declared:
        return ()
    violations: list[AuditViolation] = []
    for parser_path in sorted(scripts_root.glob("_*_parser.py")):
        try:
            tree = ast.parse(parser_path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Tuple, ast.List)):
                continue
            if not all(isinstance(e, ast.Constant) and isinstance(e.value, str)
                       for e in node.elts):
                continue
            literal = tuple(e.value for e in node.elts)
            if literal in declared:
                violations.append(AuditViolation(
                    kind="pat-4-column-tuple-restated",
                    path=parser_path,
                    detail=f"restates schema-declared column tuple {literal}",
                ))
    return tuple(violations)


def _audit_format_module_imports(
    scripts_root: Path,
    forbidden_prefixes: tuple[str, ...] = ("gvm_hooks",),
) -> tuple[AuditViolation, ...]:
    """Flag any ``_*.py`` in *scripts_root* that imports a module whose
    dotted name begins with one of *forbidden_prefixes* (PAT-6)."""
    violations: list[AuditViolation] = []
    for module_path in sorted(scripts_root.glob("_*.py")):
        try:
            tree = ast.parse(module_path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.module is not None:
                    targets = [node.module]
                else:
                    # ``from . import gvm_hooks`` — module is None, level > 0;
                    # the imported names ARE the targets and must be checked.
                    targets = [alias.name for alias in node.names]
            for target in targets:
                if any(target == p or target.startswith(p + ".")
                       for p in forbidden_prefixes):
                    violations.append(AuditViolation(
                        kind="pat-6-boundary-import",
                        path=module_path,
                        detail=f"imports forbidden module '{target}'",
                    ))
    return tuple(violations)


def _is_cli_entry(module_path: Path) -> bool:
    """A module is a CLI entry point if its source contains an ``if __name__
    == "__main__":`` block at module top level."""
    try:
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
    except SyntaxError:
        return False
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if (isinstance(test, ast.Compare)
                and isinstance(test.left, ast.Name)
                and test.left.id == "__name__"
                and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
                and len(test.comparators) == 1
                and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == "__main__"):
            return True
    return False


def _audit_roster_consumer_validates(
    scripts_root: Path,
) -> tuple[AuditViolation, ...]:
    """Flag any roster-consumer module (imports ``_roster_parser``) that is
    a CLI entry point AND does not also import or call ``_roster_validator``
    (RST-6). Scoped to entry points only — inner helpers reached *through*
    ``validate_*`` are not consumers in their own right."""
    violations: list[AuditViolation] = []
    for module_path in sorted(scripts_root.glob("_*.py")):
        if module_path.name in {"_roster_parser.py", "_roster_validator.py",
                                "_roster_schema.py", "_roster_serialiser.py"}:
            continue
        try:
            tree = ast.parse(module_path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        imports_parser = False
        imports_validator = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "_roster_parser":
                        imports_parser = True
                    if alias.name == "_roster_validator":
                        imports_validator = True
            elif isinstance(node, ast.ImportFrom):
                if node.module == "_roster_parser":
                    imports_parser = True
                if node.module == "_roster_validator":
                    imports_validator = True
        if not imports_parser:
            continue
        if not _is_cli_entry(module_path):
            continue
        if not imports_validator:
            violations.append(AuditViolation(
                kind="rst-6-validator-bypass",
                path=module_path,
                detail="CLI consumer imports _roster_parser but not _roster_validator",
            ))
    return tuple(violations)


# ---------------------------------------------------- negative-path tests (6)


def test_file_type_missing_serialiser_is_non_conforming(tmp_path):
    """TC-R2-PAT-2-02 — a file type that ships only parser/validator/schema
    (no serialiser) is flagged by ``_audit_module_quadruple``. Live sweep
    over the production ``scripts/`` root must return clean."""
    (tmp_path / "_widget_schema.py").write_text("# minimal\n", encoding="utf-8")
    (tmp_path / "_widget_parser.py").write_text("# minimal\n", encoding="utf-8")
    (tmp_path / "_widget_validator.py").write_text("# minimal\n", encoding="utf-8")
    # No _widget_serialiser.py.

    violations = _audit_module_quadruple(tmp_path)
    assert len(violations) == 1, f"expected 1 violation, got {violations}"
    v = violations[0]
    assert v.kind == "pat-2-missing-module"
    assert "widget" in v.detail and "serialiser" in v.detail

    live = _audit_module_quadruple(_LIVE_SCRIPTS_ROOT)
    assert live == (), f"live production has PAT-2 violations: {live}"


def test_file_type_reimplementing_scaffolding_machinery_is_flagged(tmp_path):
    """TC-R2-PAT-3-02 — a module that redefines a public scaffolding
    function (here: ``check_section_presence_and_order``) is flagged.
    Plausible drift shape: an engineer reimplements a check locally
    instead of delegating to the scaffolding."""
    # Pre-flight: confirm the live scaffold exists AND exposes a public
    # function set the helper can compare against. If either assertion
    # fails the downstream violation count diagnoses the wrong layer
    # (Fagan: clear failure signal at the source of drift, not three
    # layers downstream).
    assert _SCAFFOLD_MODULE.is_file(), (
        f"scaffold module missing at {_SCAFFOLD_MODULE} — PAT-3 helper "
        f"cannot enumerate public functions; check the scripts/ checkout"
    )
    scaffold_names = _public_function_names(_SCAFFOLD_MODULE)
    assert scaffold_names, (
        f"scaffold module {_SCAFFOLD_MODULE} exposes no public functions — "
        f"PAT-3 helper has nothing to compare against"
    )
    (tmp_path / "_evil_validator.py").write_text(
        "from _format_scaffold import Schema\n"
        "def check_section_presence_and_order(document, schema):\n"
        "    return ()\n",
        encoding="utf-8",
    )
    violations = _audit_scaffolding_reimplementation(tmp_path, _SCAFFOLD_MODULE)
    assert len(violations) == 1, violations
    v = violations[0]
    assert v.kind == "pat-3-scaffolding-reimplementation"
    assert "check_section_presence_and_order" in v.detail
    assert v.path.name == "_evil_validator.py"


def test_parser_restating_column_set_is_flagged_single_source_violation(tmp_path):
    """TC-R2-PAT-4-02 — a parser containing a tuple literal that mirrors
    a schema-declared ``ColumnSet.headers`` is flagged. Live sweep must
    return clean (production parsers consult the schema, never restate it)."""
    (tmp_path / "_widget_schema.py").write_text(
        "from _format_scaffold import ColumnSet\n"
        "_W_COLS = ColumnSet(headers=('Alpha', 'Beta', 'Gamma'))\n",
        encoding="utf-8",
    )
    (tmp_path / "_widget_parser.py").write_text(
        "HEADERS = ('Alpha', 'Beta', 'Gamma')\n",
        encoding="utf-8",
    )
    violations = _audit_column_tuple_restated(tmp_path)
    assert len(violations) == 1, violations
    v = violations[0]
    assert v.kind == "pat-4-column-tuple-restated"
    assert "Alpha" in v.detail
    assert v.path.name == "_widget_parser.py"

    live = _audit_column_tuple_restated(_LIVE_SCRIPTS_ROOT)
    assert live == (), f"live parsers restate schema-declared columns: {live}"


def test_format_module_containing_enforcement_logic_is_boundary_violation(tmp_path):
    """TC-R2-PAT-6-02 — a format-side module importing ``gvm_hooks``
    (the enforcement-side namespace) is flagged. Tests both the
    ``import gvm_hooks`` and ``from gvm_hooks import x`` forms. Live
    sweep must return clean — format modules never depend on hooks."""
    (tmp_path / "_widget_validator.py").write_text(
        "import gvm_hooks\n", encoding="utf-8",
    )
    (tmp_path / "_widget_other.py").write_text(
        "from gvm_hooks.runtime import dispatch\n", encoding="utf-8",
    )
    # Realistic-fixture variant (TDD-3, parsing domain): a relative
    # ``from . import gvm_hooks`` — module=None, level>0. An engineer
    # working inside the scripts package would plausibly write this
    # form; the helper must catch it the same as the absolute forms.
    (tmp_path / "_widget_relative.py").write_text(
        "from . import gvm_hooks\n", encoding="utf-8",
    )
    violations = _audit_format_module_imports(
        tmp_path, forbidden_prefixes=("gvm_hooks",)
    )
    assert len(violations) == 3, violations
    flagged_files = {v.path.name for v in violations}
    assert flagged_files == {
        "_widget_validator.py", "_widget_other.py", "_widget_relative.py",
    }, flagged_files
    kinds = {v.kind for v in violations}
    assert kinds == {"pat-6-boundary-import"}, kinds
    detail_targets = {v.detail for v in violations}
    assert any("gvm_hooks" in d for d in detail_targets)

    live = _audit_format_module_imports(
        _LIVE_SCRIPTS_ROOT, forbidden_prefixes=("gvm_hooks",)
    )
    assert live == (), f"live format modules import gvm_hooks: {live}"


def test_new_file_type_forcing_scaffolding_edit_fails_pat_7():
    """TC-R2-PAT-7-02 — DOCUMENT-LEVEL PROXY. The impl guide explicitly
    declares this assertion is non-mechanical: a real "force a scaffolding
    edit" event requires authoring a new file type whose structural kind
    the scaffolding's descriptor types cannot express, which is out of
    scope for an acceptance-evidence chunk. Proxy: assert
    ``full-machine-readability-pattern.md`` names the R2-PAT-7 failure
    signal in the wording the doc actually uses — "new file type" +
    "structural" + "kind" + "scaffolding" must all be present and the
    doc must explicitly state that adoption requiring an existing-checker
    edit is a violation. Rationale: per Hard Gate 7 the doc must NOT
    name the implementation enum (``SectionKind``) — that would be
    code-in-spec; the proxy verifies the contract-level wording instead.
    Rationale recorded in build/handovers/P40-C03.md."""
    assert _PATTERN_DOC.is_file(), f"missing pattern doc: {_PATTERN_DOC}"
    text = _PATTERN_DOC.read_text(encoding="utf-8")
    lowered = text.lower()
    for needle in ("new file type", "structural", "kind", "scaffolding"):
        assert needle in lowered, (
            f"pattern doc must name '{needle}' as part of the R2-PAT-7 "
            f"failure signal — adding a new file type whose structural "
            f"kind the scaffolding cannot express forces a scaffolding edit"
        )
    assert "violation of the pattern" in lowered or "is a violation" in lowered, (
        "pattern doc must explicitly state that adoption requiring an "
        "existing-checker edit is a violation, not a use of the pattern"
    )


def test_roster_consuming_path_without_validator_is_flagged(tmp_path):
    """TC-R2-RST-6-02 — a CLI entry point that imports ``_roster_parser``
    without also importing ``_roster_validator`` is flagged. Live sweep
    over the production ``scripts/`` root must return clean (every
    production roster CLI imports the validator)."""
    (tmp_path / "_roster_widget.py").write_text(
        'from _roster_parser import parse\n'
        'def main():\n'
        '    parse("anything")\n'
        'if __name__ == "__main__":\n'
        '    main()\n',
        encoding="utf-8",
    )
    violations = _audit_roster_consumer_validates(tmp_path)
    assert len(violations) == 1, violations
    v = violations[0]
    assert v.kind == "rst-6-validator-bypass"
    assert v.path.name == "_roster_widget.py"

    # Live sweep — SURFACED FINDING (recorded honestly, not suppressed).
    # The audit identifies _citation_resolver.py as a real RST-6
    # candidate: it imports _roster_parser, exposes a CLI entry
    # (val8_scan_cli wired via __main__), and does not import
    # _roster_validator. The chunk surfaces this as a forward-note for
    # downstream triage (build/handovers/P40-C03.md) rather than
    # silently suppressing it. The assertion pins the EXACT known set so
    # any new RST-6 violation introduced in future would fail this test.
    live = _audit_roster_consumer_validates(_LIVE_SCRIPTS_ROOT)
    known_live_findings = {
        v.path.name for v in live if v.kind == "rst-6-validator-bypass"
    }
    # Subset check: any UNKNOWN entry is a new RST-6 violation requiring
    # triage. Using a subset (rather than equality) keeps the test from
    # passing if a future commit simultaneously fixes _citation_resolver.py
    # AND introduces a new RST-6 violation elsewhere — the set size would
    # remain 1 under equality, hiding the new violation.
    KNOWN_GAP = "_citation_resolver.py"
    unknown = known_live_findings - {KNOWN_GAP}
    assert unknown == set(), (
        f"NEW live RST-6 violation(s) introduced: {unknown}. "
        f"Triage required: either fix the consumer to import "
        f"_roster_validator, or extend KNOWN_GAP with a forward-note. "
        f"(The pre-existing _citation_resolver.py gap is recorded as a "
        f"surfaced finding in build/handovers/P40-C03.md.)"
    )
