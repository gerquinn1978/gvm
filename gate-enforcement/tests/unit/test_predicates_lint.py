"""P4-C01f-a — Unit tests for `gvm_hooks.predicates.lint` (ADR-RA-012).

Covers L1 (schema-present) and L3 (registry-presence) checks against
synthetic predicate trees written to ``tmp_path``. The lint operates by
AST walk only — no module import — so tests do not need the synthetic
modules on ``sys.path``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.predicates.lint import (
    DriftReport,
    Finding,
    LintReport,
    _parse_fenced_toml_block,
    _parse_spec_section_4,
    drift_lint,
    lint,
    render_drift_report,
    render_report,
)


# --- L1 — schema present ----------------------------------------------------


def _write_predicate(
    predicates_dir: Path, stem: str, body: str
) -> Path:
    predicates_dir.mkdir(parents=True, exist_ok=True)
    path = predicates_dir / f"{stem}.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_l1_pass_module_with_plain_schema_assign(tmp_path: Path) -> None:
    _write_predicate(
        tmp_path,
        "alpha",
        "SCHEMA = object()\n",
    )
    report = lint(tmp_path, registry={"alpha": object()})
    assert report.findings == ()
    assert report.exit_code == 0


def test_l1_pass_module_with_annotated_schema_assign(tmp_path: Path) -> None:
    """The shipped form is ``SCHEMA: PredicateSchema = PredicateSchema(...)``
    (annotated assignment = ``ast.AnnAssign``). MUST count as present."""
    _write_predicate(
        tmp_path,
        "beta",
        "from typing import Any\nSCHEMA: Any = object()\n",
    )
    report = lint(tmp_path, registry={"beta": object()})
    assert report.findings == ()


def test_l1_fail_module_without_schema(tmp_path: Path) -> None:
    _write_predicate(tmp_path, "gamma", "x = 1\n")
    report = lint(tmp_path, registry={"gamma": object()})
    schema_missing = [f for f in report.findings if f.check_id == "schema-missing"]
    assert len(schema_missing) == 1
    assert schema_missing[0].predicate_type == "gamma"
    assert report.exit_code == 1


# --- L1 realistic-fixture variants (TDD-3 — parsing domain) -----------------


def test_l1_schema_inside_type_checking_block_does_not_count(tmp_path: Path) -> None:
    """Realistic shape: SCHEMA assigned inside ``if TYPE_CHECKING:`` — must
    NOT satisfy L1. Only unconditional module-scope statements count."""
    _write_predicate(
        tmp_path,
        "delta",
        (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    SCHEMA = object()\n"
        ),
    )
    report = lint(tmp_path, registry={"delta": object()})
    assert any(f.check_id == "schema-missing" for f in report.findings)


def test_l1_comment_only_schema_does_not_count(tmp_path: Path) -> None:
    _write_predicate(tmp_path, "epsilon", "# SCHEMA = object()\n")
    report = lint(tmp_path, registry={"epsilon": object()})
    assert any(f.check_id == "schema-missing" for f in report.findings)


def test_l1_schema_assigned_inside_function_does_not_count(
    tmp_path: Path,
) -> None:
    _write_predicate(
        tmp_path,
        "zeta",
        "def f():\n    SCHEMA = object()\n",
    )
    report = lint(tmp_path, registry={"zeta": object()})
    assert any(f.check_id == "schema-missing" for f in report.findings)


# --- L1 — infrastructure modules are skipped --------------------------------


def test_l1_skips_underscore_prefixed_modules(tmp_path: Path) -> None:
    """``_shared.py`` and ``_protocol.py`` are infrastructure, not
    predicates. Absence of SCHEMA there is correct, not a finding."""
    _write_predicate(tmp_path, "_shared", "x = 1\n")
    _write_predicate(tmp_path, "alpha", "SCHEMA = object()\n")
    report = lint(tmp_path, registry={"alpha": object()})
    assert report.findings == ()


def test_l1_skips_lint_module_itself(tmp_path: Path) -> None:
    """``lint.py`` lives in predicates/ but is the lint mechanism, not a
    predicate. Excluded from scanning."""
    _write_predicate(tmp_path, "lint", "x = 1\n")
    _write_predicate(tmp_path, "alpha", "SCHEMA = object()\n")
    report = lint(tmp_path, registry={"alpha": object()})
    assert report.findings == ()


# --- L3 — registry presence -------------------------------------------------


def test_l3_pass_all_registry_keys_have_modules_with_schema(
    tmp_path: Path,
) -> None:
    _write_predicate(tmp_path, "tool_sequence", "SCHEMA = object()\n")
    _write_predicate(tmp_path, "paired_file", "SCHEMA = object()\n")
    report = lint(
        tmp_path,
        registry={"tool-sequence": object(), "paired-file": object()},
    )
    assert report.findings == ()


def test_l3_fail_registry_key_with_missing_module(tmp_path: Path) -> None:
    _write_predicate(tmp_path, "tool_sequence", "SCHEMA = object()\n")
    report = lint(
        tmp_path,
        registry={"tool-sequence": object(), "ghost-predicate": object()},
    )
    orphans = [f for f in report.findings if f.check_id == "registry-orphan"]
    assert len(orphans) == 1
    assert orphans[0].predicate_type == "ghost-predicate"
    assert "does not exist" in orphans[0].reason


def test_l3_fail_registry_key_with_schemaless_module(tmp_path: Path) -> None:
    _write_predicate(tmp_path, "broken", "x = 1\n")
    report = lint(tmp_path, registry={"broken": object()})
    # L1 emits schema-missing; L3 emits registry-schema-missing (distinct
    # from registry-orphan, which is the missing-module case). Both fire.
    kinds = {f.check_id for f in report.findings}
    assert "schema-missing" in kinds
    assert "registry-schema-missing" in kinds


# --- render_report ----------------------------------------------------------


def test_render_report_clean_emits_ok_summary() -> None:
    stdout, stderr = render_report(LintReport(findings=()))
    assert "0 findings" in stdout
    assert stderr == ""


def test_render_report_findings_emit_stderr_lines() -> None:
    finding = Finding(
        predicate_type="alpha",
        check_id="schema-missing",
        reason="no module-scope SCHEMA",
    )
    stdout, stderr = render_report(LintReport(findings=(finding,)))
    assert "1 finding" in stdout
    assert "alpha:schema-missing: no module-scope SCHEMA" in stderr


def test_finding_render_format() -> None:
    f = Finding(predicate_type="x", check_id="y", reason="z")
    assert f.render() == "x:y: z"


# --- LintReport.exit_code ---------------------------------------------------


@pytest.mark.parametrize(
    "findings,expected",
    [
        ((), 0),
        ((Finding("a", "b", "c"),), 1),
        ((Finding("a", "b", "c"), Finding("d", "e", "f")), 1),
    ],
)
def test_lint_report_exit_code(
    findings: tuple[Finding, ...], expected: int
) -> None:
    assert LintReport(findings=findings).exit_code == expected


# --- L2 — bijection (P4-C01f-b) ---------------------------------------------
#
# Schema-delegation regime: evaluate calls _shared.reguard once; per-axis
# raises live in _shared, not in evaluate's lexical body. Bijection
# satisfied by construction; L2 passes.
#
# Hand-coded regime: evaluate contains lexical `raise ConfigError(...)`
# statements. The set of axis field_names MUST equal the set of raised
# field_names. Mismatch → L2 finding.


def _write_predicate_with_schema(
    predicates_dir: Path, stem: str, schema_axes_src: str, evaluate_src: str
) -> Path:
    """Helper: write a synthetic predicate whose SCHEMA is a literal
    PredicateSchema(...) call with the given axes-source, and whose
    evaluate function body is the given source. The lint AST-walks
    these literally without importing.
    """
    body = (
        "from gvm_hooks.predicates._shared import (\n"
        "    Axis, CrossAxis, PredicateSchema\n"
        ")\n"
        "from gvm_hooks.errors import ConfigError\n"
        f"SCHEMA: PredicateSchema = PredicateSchema(\n"
        f"    predicate_type='synthetic',\n"
        f"    required_keys=frozenset(),\n"
        f"    optional_keys=frozenset(),\n"
        f"    axes={schema_axes_src},\n"
        f")\n"
        f"def evaluate(event, config):\n"
        f"{evaluate_src}\n"
    )
    return _write_predicate(predicates_dir, stem, body)


def test_l2_schema_delegation_real_tree_passes() -> None:
    """The real tree has 7 predicates, all using `_shared.reguard`. L2
    passes by construction for every one."""
    from gvm_hooks.predicates import REGISTRY

    predicates_dir = Path(__file__).resolve().parents[2] / "src" / "gvm_hooks" / "predicates"
    report = lint(predicates_dir, registry=REGISTRY)
    l2_findings = [f for f in report.findings if f.check_id in {
        "missing-raise", "extra-raise", "schema-unextractable"
    }]
    assert l2_findings == [], f"unexpected L2 findings: {l2_findings}"


def test_l2_handcoded_exact_bijection_passes(tmp_path: Path) -> None:
    """Hand-coded evaluate with raises matching SCHEMA.axes exactly."""
    _write_predicate_with_schema(
        tmp_path,
        "alpha",
        "(Axis(field_name='a', constraint_kind='required', sub_key=None),)",
        "    if 'a' not in config:\n"
        "        raise ConfigError(predicate_type='alpha', field_name='a', reason='missing')\n",
    )
    report = lint(tmp_path, registry={"alpha": object()})
    l2 = [f for f in report.findings if f.check_id in {
        "missing-raise", "extra-raise"
    }]
    assert l2 == []


def test_l2_handcoded_extra_raise_fails(tmp_path: Path) -> None:
    """Evaluate raises on a field not in SCHEMA.axes."""
    _write_predicate_with_schema(
        tmp_path,
        "alpha",
        "(Axis(field_name='a', constraint_kind='required', sub_key=None),)",
        "    if 'a' not in config:\n"
        "        raise ConfigError(predicate_type='alpha', field_name='a', reason='missing')\n"
        "    if 'b' not in config:\n"
        "        raise ConfigError(predicate_type='alpha', field_name='b', reason='missing')\n",
    )
    report = lint(tmp_path, registry={"alpha": object()})
    extra = [f for f in report.findings if f.check_id == "extra-raise"]
    assert len(extra) == 1
    assert "b" in extra[0].reason


def test_l2_handcoded_missing_raise_fails(tmp_path: Path) -> None:
    """Schema declares axes a, b; evaluate raises on a only."""
    _write_predicate_with_schema(
        tmp_path,
        "alpha",
        "(Axis(field_name='a', constraint_kind='required', sub_key=None),"
        " Axis(field_name='b', constraint_kind='required', sub_key=None))",
        "    if 'a' not in config:\n"
        "        raise ConfigError(predicate_type='alpha', field_name='a', reason='missing')\n",
    )
    report = lint(tmp_path, registry={"alpha": object()})
    missing = [f for f in report.findings if f.check_id == "missing-raise"]
    assert len(missing) == 1
    assert "b" in missing[0].reason


def test_l2_handcoded_wrong_field_name_emits_both(tmp_path: Path) -> None:
    """Schema declares axis 'a'; evaluate raises field_name='x'. Both
    extra-raise (x) and missing-raise (a) MUST fire — the most likely
    real-world typo case."""
    _write_predicate_with_schema(
        tmp_path,
        "alpha",
        "(Axis(field_name='a', constraint_kind='required', sub_key=None),)",
        "    if 'a' not in config:\n"
        "        raise ConfigError(predicate_type='alpha', field_name='x', reason='missing')\n",
    )
    report = lint(tmp_path, registry={"alpha": object()})
    extra = [f for f in report.findings if f.check_id == "extra-raise"]
    missing = [f for f in report.findings if f.check_id == "missing-raise"]
    assert len(extra) == 1
    assert "x" in extra[0].reason
    assert len(missing) == 1
    assert "a" in missing[0].reason


def test_l2_sub_key_composed_into_axis_name(tmp_path: Path) -> None:
    """sub_key composes via dotted form: `field_name.sub_key`."""
    _write_predicate_with_schema(
        tmp_path,
        "alpha",
        "(Axis(field_name='elcm', constraint_kind='match-block', sub_key='cmd'),)",
        "    if 'elcm' not in config:\n"
        "        raise ConfigError(predicate_type='alpha', field_name='elcm.cmd', reason='missing')\n",
    )
    report = lint(tmp_path, registry={"alpha": object()})
    l2 = [f for f in report.findings if f.check_id in {
        "missing-raise", "extra-raise"
    }]
    assert l2 == []


def test_l2_schema_unextractable_emits_finding(tmp_path: Path) -> None:
    """SCHEMA assigned via factory call the AST extractor cannot resolve."""
    body = (
        "def _make_schema():\n"
        "    return object()\n"
        "SCHEMA = _make_schema()\n"
        "def evaluate(event, config):\n"
        "    pass\n"
    )
    _write_predicate(tmp_path, "alpha", body)
    report = lint(tmp_path, registry={"alpha": object()})
    unext = [f for f in report.findings if f.check_id == "schema-unextractable"]
    assert len(unext) == 1


def test_l2_skipped_when_evaluate_missing(tmp_path: Path) -> None:
    """If evaluate is absent (L1 territory), L2 is silent."""
    _write_predicate(
        tmp_path,
        "alpha",
        "SCHEMA = object()\n",  # no evaluate
    )
    report = lint(tmp_path, registry={"alpha": object()})
    l2 = [
        f
        for f in report.findings
        if f.check_id in {"missing-raise", "extra-raise", "schema-unextractable"}
    ]
    assert l2 == []


# --- D1 / D2 — drift detector (ADR-RA-013) -----------------------------------


def _write_predicate_module(
    tmp_path: Path, stem: str, required_keys: list[str], optional_keys: list[str]
) -> Path:
    """Write a synthetic predicate module with literal frozenset({...})
    required/optional keys. Used as both the AST source for drift_lint
    and as a stand-in for the predicate module on disk."""
    pdir = tmp_path / "predicates"
    pdir.mkdir(parents=True, exist_ok=True)

    def fset(items: list[str]) -> str:
        if not items:
            return "frozenset()"
        body = ", ".join(repr(x) for x in items)
        return f"frozenset({{{body}}})"

    body = (
        "class _S:\n"
        "    def __init__(self, **kw): self.kw = kw\n"
        "PredicateSchema = _S\n"
        f"SCHEMA = PredicateSchema(\n"
        f"    predicate_type='{stem.replace('_','-')}',\n"
        f"    required_keys={fset(required_keys)},\n"
        f"    optional_keys={fset(optional_keys)},\n"
        f"    axes=(),\n"
        f")\n"
    )
    path = pdir / f"{stem}.py"
    path.write_text(body, encoding="utf-8")
    return pdir


def _write_spec(tmp_path: Path, body: str) -> Path:
    spec = tmp_path / "rule-authoring.md"
    spec.write_text(body, encoding="utf-8")
    return spec


_SPEC_HEADER = "## 4. Predicate Library — Config Schemas\n\n"


def test_parse_fenced_toml_block_extracts_keys_and_annotations() -> None:
    block = [
        "[rules.predicate.config]",
        'after_tool = "Read"                          # required: tool name',
        'within_next_n_calls = 5                      # required',
        'expected_tool = "Bash"                       # optional: prose',
        '# pure comment line',
        '',
        'unannotated_key = "x"',
    ]
    keys, has_anno = _parse_fenced_toml_block(block)
    assert keys == {
        "after_tool": "required",
        "within_next_n_calls": "required",
        "expected_tool": "optional",
        "unannotated_key": "unannotated",
    }
    assert has_anno is True


def test_parse_fenced_toml_block_unannotated_block_signals_skip() -> None:
    block = [
        "[rules.predicate.config]",
        'path = "x"',
        "must_exist = true",
    ]
    keys, has_anno = _parse_fenced_toml_block(block)
    assert keys == {"path": "unannotated", "must_exist": "unannotated"}
    assert has_anno is False


def test_parse_fenced_toml_block_hyphenated_bare_key() -> None:
    """Pass-2 N-1: TOML bare keys validly include hyphens (e.g.
    `path-glob`). The parser MUST recognise such keys; otherwise the
    line is silently dropped and D1 emits a false `drift-extra-key-code`
    finding for a SCHEMA key that the spec actually does declare."""
    block = [
        'path-glob = "specs/*.md"  # optional: glob form',
        'must_exist = true  # required',
    ]
    keys, has_anno = _parse_fenced_toml_block(block)
    assert "path-glob" in keys
    assert keys["path-glob"] == "optional"
    assert keys["must_exist"] == "required"
    assert has_anno is True


def test_parse_fenced_toml_block_hash_inside_string_not_a_comment() -> None:
    """`"## Hard Gates"` is a TOML string value; the `##` is not a
    comment. Mirrors §4.4 `must_match_regex` in the real spec."""
    block = [
        'must_match_regex = "## Hard Gates"  # optional',
    ]
    keys, has_anno = _parse_fenced_toml_block(block)
    assert keys == {"must_match_regex": "optional"}
    assert has_anno is True


def test_parse_spec_section_4_walks_subsections(tmp_path: Path) -> None:
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n"
        + "```toml\n"
        + "[rules.predicate.config]\n"
        + 'a = "x"  # required\n'
        + 'b = "y"  # optional\n'
        + "```\n\n"
        + "### 4.2 `beta`\n\n"
        + "```toml\n"
        + "[rules.predicate.config]\n"
        + 'c = "z"\n'
        + "```\n",
    )
    sections = _parse_spec_section_4(spec)
    assert set(sections) == {"alpha", "beta"}
    assert sections["alpha"].keys == {"a": "required", "b": "optional"}
    assert sections["alpha"].has_annotations is True
    assert sections["beta"].keys == {"c": "unannotated"}
    assert sections["beta"].has_annotations is False


def test_d1_pass_when_keys_align(tmp_path: Path) -> None:
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], ["b"])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"  # required\nb = "y"  # optional\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    assert report.findings == ()
    assert report.exit_code == 0


def test_d1_fail_extra_key_spec(tmp_path: Path) -> None:
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], [])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"\nz = "extra"\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    ids = sorted(f.check_id for f in report.findings)
    assert "drift-extra-key-spec" in ids
    extra = [f for f in report.findings if f.check_id == "drift-extra-key-spec"]
    assert "z" in extra[0].reason


def test_d1_fail_extra_key_code(tmp_path: Path) -> None:
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], ["b"])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    extra = [f for f in report.findings if f.check_id == "drift-extra-key-code"]
    assert len(extra) == 1
    assert "b" in extra[0].reason


def test_d1_fail_spec_section_missing(tmp_path: Path) -> None:
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], [])
    spec = _write_spec(tmp_path, _SPEC_HEADER)  # no subsections
    report = drift_lint(pdir, {"alpha": object()}, spec)
    missing = [
        f for f in report.findings if f.check_id == "drift-spec-section-missing"
    ]
    assert len(missing) == 1
    assert missing[0].predicate_type == "alpha"


def test_d2_pass_when_annotations_match(tmp_path: Path) -> None:
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], ["b"])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"  # required\nb = "y"  # optional\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    d2 = [
        f
        for f in report.findings
        if f.check_id in {"drift-required-mismatch", "drift-optional-mismatch"}
    ]
    assert d2 == []
    assert report.d2_skipped_predicates == ()


def test_d2_fail_required_mismatch(tmp_path: Path) -> None:
    """Spec annotates `# required`; SCHEMA says optional."""
    pdir = _write_predicate_module(tmp_path, "alpha", [], ["a"])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"  # required\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    findings = [
        f for f in report.findings if f.check_id == "drift-required-mismatch"
    ]
    assert len(findings) == 1


def test_d2_fail_optional_mismatch(tmp_path: Path) -> None:
    """Spec annotates `# optional`; SCHEMA says required."""
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], [])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"  # optional\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    findings = [
        f for f in report.findings if f.check_id == "drift-optional-mismatch"
    ]
    assert len(findings) == 1


def test_d2_silent_skip_when_no_annotations(tmp_path: Path) -> None:
    """ADR-RA-013 launch precondition: §4 without annotations skips D2."""
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], ["b"])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"\nb = "y"\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    d2 = [
        f
        for f in report.findings
        if f.check_id in {"drift-required-mismatch", "drift-optional-mismatch"}
    ]
    assert d2 == []
    assert report.d2_skipped_predicates == ("alpha",)


def test_d2_colon_tolerant_grammar(tmp_path: Path) -> None:
    """`# required: prose` and bare `# required` both recognised."""
    pdir = _write_predicate_module(tmp_path, "alpha", ["a", "b"], [])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\n'
        + 'a = "x"  # required: with prose\n'
        + 'b = "y"  # required\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    assert report.findings == ()  # both forms recognised as required


def test_drift_schema_unextractable_emits_finding(tmp_path: Path) -> None:
    """SCHEMA uses `frozenset(_VAR)` Name arg — extractor refuses."""
    pdir = tmp_path / "predicates"
    pdir.mkdir()
    (pdir / "alpha.py").write_text(
        "_K = {'a'}\n"
        "class _S:\n    def __init__(self, **kw): self.kw = kw\n"
        "PredicateSchema = _S\n"
        "SCHEMA = PredicateSchema(\n"
        "    predicate_type='alpha',\n"
        "    required_keys=frozenset(_K),\n"  # Name arg → unextractable
        "    optional_keys=frozenset(),\n"
        "    axes=(),\n"
        ")\n",
        encoding="utf-8",
    )
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    unext = [
        f for f in report.findings if f.check_id == "drift-schema-unextractable"
    ]
    assert len(unext) == 1


def test_drift_realistic_mixed_fixture(tmp_path: Path) -> None:
    """TDD-3 — parsing-domain realistic fixture: two subsections,
    annotation colon mix, blank lines, comment-only lines, hash-in-
    string."""
    pdir = tmp_path / "predicates"
    _write_predicate_module(tmp_path, "alpha", ["after_tool"], ["after_arg_match"])
    _write_predicate_module(tmp_path, "beta", ["path", "must_exist"], [])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n"
        + "Some prose.\n\n"
        + "```toml\n"
        + "[rules.predicate.config]\n"
        + "\n"
        + "# A standalone comment line inside the block.\n"
        + 'after_tool = "Read"        # required: tool name\n'
        + 'after_arg_match = { path_regex = "## not a comment" }  # optional\n'
        + "```\n\n"
        + "More prose between sections.\n\n"
        + "### 4.2 `beta`\n\n"
        + "```toml\n"
        + "[rules.predicate.config]\n"
        + 'path = "specs/x.md"\n'
        + "must_exist = true\n"
        + "```\n",
    )
    report = drift_lint(
        pdir, {"alpha": object(), "beta": object()}, spec
    )
    # alpha: D1 clean (after_tool/after_arg_match both in spec and SCHEMA),
    #        D2 clean (annotations align).
    # beta:  D1 clean, D2 skipped (no annotations).
    assert report.findings == ()
    assert report.d2_skipped_predicates == ("beta",)


def test_render_drift_report_no_findings_no_skips() -> None:
    report = DriftReport(findings=(), d2_skipped_predicates=())
    stdout, stderr = render_drift_report(report)
    assert "OK" in stdout
    assert stderr == ""


def test_render_drift_report_emits_d2_skip_note() -> None:
    report = DriftReport(
        findings=(),
        d2_skipped_predicates=("alpha", "beta"),
    )
    stdout, stderr = render_drift_report(report)
    assert "D2 skipped for: alpha, beta" in stderr


def test_d1_subsection_present_but_no_fenced_block(tmp_path: Path) -> None:
    r"""Pass-1 M-4: subsection header ``### 4.N \`alpha\``` exists but
    no ```toml fenced block follows. The spec contract is the fenced
    block (per ADR-RA-013), so this case surfaces as
    `drift-spec-section-missing`. A second predicate with a real
    fenced block proves the parser doesn't bleed across subsections."""
    pdir = _write_predicate_module(tmp_path, "alpha", ["a"], [])
    _write_predicate_module(tmp_path, "beta", ["b"], [])
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\nSome prose with no fenced block.\n\n"
        + "### 4.2 `beta`\n\n```toml\n"
        + '[rules.predicate.config]\nb = "y"\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object(), "beta": object()}, spec)
    alpha_missing = [
        f
        for f in report.findings
        if f.predicate_type == "alpha"
        and f.check_id == "drift-spec-section-missing"
    ]
    assert len(alpha_missing) == 1
    # beta still parsed cleanly — proves no cross-subsection bleed.
    beta_findings = [f for f in report.findings if f.predicate_type == "beta"]
    assert beta_findings == []


def test_d1_spec_anchor_missing(tmp_path: Path) -> None:
    """Pass-1 M-5: when the `## 4. Predicate Library` anchor is absent
    from the spec file (e.g. wrong file path passed), every registered
    predicate emits `drift-spec-section-missing`. This is the
    defensive branch — surfacing rather than silently passing per
    feedback_no_silent_allows."""
    pdir = tmp_path / "predicates"
    _write_predicate_module(tmp_path, "alpha", ["a"], [])
    _write_predicate_module(tmp_path, "beta", ["b"], [])
    spec = _write_spec(tmp_path, "# Different document\n\nNo §4 anchor here.\n")
    report = drift_lint(pdir, {"alpha": object(), "beta": object()}, spec)
    missing = [
        f for f in report.findings if f.check_id == "drift-spec-section-missing"
    ]
    assert {f.predicate_type for f in missing} == {"alpha", "beta"}


def test_d1_skips_drift_extraction_when_schema_absent(tmp_path: Path) -> None:
    """Pass-1 M-1: when a module has no SCHEMA at all, L1's
    `schema-missing` covers; the drift detector silently skips for
    that predicate rather than emitting a misleading
    `drift-schema-unextractable` whose reason refers to frozenset
    literals."""
    pdir = tmp_path / "predicates"
    pdir.mkdir()
    (pdir / "alpha.py").write_text(
        "def evaluate(event, config): pass\n",  # no SCHEMA
        encoding="utf-8",
    )
    spec = _write_spec(
        tmp_path,
        _SPEC_HEADER
        + "### 4.1 `alpha`\n\n```toml\n"
        + '[rules.predicate.config]\na = "x"\n'
        + "```\n",
    )
    report = drift_lint(pdir, {"alpha": object()}, spec)
    unext = [
        f for f in report.findings if f.check_id == "drift-schema-unextractable"
    ]
    assert unext == [], (
        "drift-schema-unextractable should NOT fire when SCHEMA is "
        "absent entirely (L1 covers); only when SCHEMA is present "
        "but non-literal"
    )


def test_render_drift_report_findings_on_stderr() -> None:
    report = DriftReport(
        findings=(
            Finding(
                predicate_type="alpha",
                check_id="drift-extra-key-spec",
                reason="x",
            ),
        ),
        d2_skipped_predicates=(),
    )
    stdout, stderr = render_drift_report(report)
    assert "1 drift finding" in stdout
    assert "alpha:drift-extra-key-spec" in stderr

