"""ADR-RA-012 lint mechanism — schema invariant cross-check.

P4-C01f-a slice: L1 (schema present) + L3 (registry presence).
P4-C01f-b slice: L2 (bijection axes ↔ ConfigError raise sites).
P4-C01f-c slice: ADR-RA-013 D1/D2 spec/code drift detector via the
opt-in `--drift` flag. The drift detector reads the spec's §4 fenced
TOML blocks and compares the documented key set (and annotated
required/optional split) against the SCHEMA's declared keys.

The lint operates by AST walk + line-level markdown parsing only — no
module import, no execution. This is the ADR-RA-012 explicit
constraint: linting framework source must not depend on framework
runtime semantics.
"""

from __future__ import annotations

import ast
import dataclasses
import re
import types
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping


_SCHEMA_ATTR = "SCHEMA"


@dataclasses.dataclass(frozen=True)
class Finding:
    """One lint violation.

    Wire format (per ADR-RA-012): ``predicate-type:axis-name: <reason>``.
    For L1/L3 the axis-name slot is the check ID. For L2 the axis-name
    slot carries the asymmetric axis name (or raised ``field_name``).
    Full vocabulary:

    L1:
    - ``schema-missing`` — module has no module-scope ``SCHEMA``.

    L3:
    - ``registry-orphan`` — registry key references a module file
      that does not exist on disk.
    - ``registry-schema-missing`` — registry key maps to an existing
      module that lacks ``SCHEMA`` (composes with L1).

    L2:
    - ``missing-raise`` — schema declares an axis whose ``field_name``
      does not appear in any ``raise ConfigError(field_name=...)``
      inside ``evaluate``. Hand-coded regime only.
    - ``extra-raise`` — ``evaluate`` raises ``ConfigError`` with a
      ``field_name`` that does not correspond to any schema axis.
      Hand-coded regime only.
    - ``schema-unextractable`` — ``SCHEMA`` is assigned via a
      construction the AST extractor cannot statically resolve
      (factory call, conditional, etc.). L2 cannot run; surface
      rather than silently pass.
    """

    predicate_type: str
    check_id: str
    reason: str

    def render(self) -> str:
        return f"{self.predicate_type}:{self.check_id}: {self.reason}"


@dataclasses.dataclass(frozen=True)
class LintReport:
    findings: tuple[Finding, ...]

    @property
    def exit_code(self) -> int:
        return 1 if self.findings else 0


def _module_has_schema(tree: ast.Module) -> bool:
    """True iff the module's AST has a top-level unconditional assign or
    annotated-assign whose target is the name ``SCHEMA``.

    Excludes assignments inside ``if TYPE_CHECKING:`` and other
    conditional blocks — only module-scope statements count.

    Accepts an already-parsed ``ast.Module`` so ``lint()`` avoids
    re-parsing the same source twice (once here, once for L2's tree
    walks).
    """
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == _SCHEMA_ATTR:
                    return True
        elif isinstance(node, ast.AnnAssign):
            target = node.target
            if isinstance(target, ast.Name) and target.id == _SCHEMA_ATTR:
                return True
    return False


#: Modules that live in ``predicates/`` but are infrastructure, not
#: predicates themselves — excluded from L1 scanning. (``__init__`` and
#: any ``_*`` prefix module are already excluded mechanically.)
_INFRASTRUCTURE_MODULES = frozenset({"lint"})


def _predicate_modules(predicates_dir: Path) -> Iterable[tuple[str, Path]]:
    """Yield (module_stem, path) for each predicate module.

    Excludes ``__init__.py``, any ``_*.py`` private helper module
    (e.g. ``_shared.py``, ``_protocol.py``), and infrastructure modules
    listed in ``_INFRASTRUCTURE_MODULES`` (e.g. ``lint.py`` itself).
    """
    for path in sorted(predicates_dir.glob("*.py")):
        stem = path.stem
        if stem == "__init__" or stem.startswith("_"):
            continue
        if stem in _INFRASTRUCTURE_MODULES:
            continue
        yield stem, path


def _key_to_module_stem(registry_key: str) -> str:
    """Convert registry key (kebab-case) to module stem (snake_case).

    e.g. ``"tool-sequence"`` → ``"tool_sequence"``.
    """
    return registry_key.replace("-", "_")


# --- L2 — bijection check (ADR-RA-012 §L2) ----------------------------------
#
# Two regimes:
#   1. Schema-delegation (dominant). evaluate calls _shared.reguard once;
#      per-axis raises live inside _shared, not lexically inside evaluate.
#      Bijection holds by construction; L2 passes.
#   2. Hand-coded. evaluate has lexical `raise ConfigError(...)` statements.
#      The set of Axis.field_name values MUST equal the set of raised
#      field_name string-literals. Mismatch → finding.
#
# AST-only — no import, no execution. A schema constructed via factory
# call or otherwise non-literal cannot be statically extracted; the lint
# emits schema-unextractable rather than silently passing.


def _find_module_schema_call(tree: ast.Module) -> ast.Call | None:
    """Return the ``PredicateSchema(...)`` Call node assigned to module-
    scope ``SCHEMA``, or None if the assignment exists but its value is
    not a Call to a name ending in ``PredicateSchema``."""
    for node in tree.body:
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == _SCHEMA_ATTR:
                    value = node.value
                    break
        elif isinstance(node, ast.AnnAssign):
            target = node.target
            if isinstance(target, ast.Name) and target.id == _SCHEMA_ATTR:
                value = node.value
        if value is None:
            continue
        if isinstance(value, ast.Call):
            func = value.func
            name = (
                func.id if isinstance(func, ast.Name)
                else func.attr if isinstance(func, ast.Attribute)
                else None
            )
            if name == "PredicateSchema":
                return value
        # Schema present but not a direct PredicateSchema(...) call →
        # unextractable.
        return None
    return None


def _extract_axes_field_names(
    schema_call: ast.Call,
) -> tuple[frozenset[str], bool]:
    """Walk the ``axes=(...)`` kwarg of a ``PredicateSchema(...)`` call.

    Returns ``(field_names, ok)``. ``ok`` is False when any axis-tuple
    element is not a literal ``Axis(field_name="...", sub_key=...)``
    construction. Field names compose with sub_key when sub_key is a
    non-None string literal: ``f"{field_name}.{sub_key}"``.
    """
    axes_expr: ast.expr | None = None
    for kw in schema_call.keywords:
        if kw.arg == "axes":
            axes_expr = kw.value
            break
    if axes_expr is None:
        return frozenset(), True  # no axes kwarg → no axes to walk; not a failure
    if not isinstance(axes_expr, ast.Tuple):
        return frozenset(), False
    field_names: set[str] = set()
    for elt in axes_expr.elts:
        if not isinstance(elt, ast.Call):
            return frozenset(), False
        func = elt.func
        name = (
            func.id if isinstance(func, ast.Name)
            else func.attr if isinstance(func, ast.Attribute)
            else None
        )
        if name != "Axis":
            return frozenset(), False
        field_name: str | None = None
        sub_key: str | None = None
        for kw in elt.keywords:
            if kw.arg == "field_name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                field_name = kw.value.value
            elif kw.arg == "sub_key":
                if isinstance(kw.value, ast.Constant):
                    if kw.value.value is None:
                        sub_key = None
                    elif isinstance(kw.value.value, str):
                        sub_key = kw.value.value
                    else:
                        return frozenset(), False
                else:
                    return frozenset(), False
        if field_name is None:
            return frozenset(), False
        composed = field_name if sub_key is None else f"{field_name}.{sub_key}"
        field_names.add(composed)
    return frozenset(field_names), True


def _find_evaluate_fn(tree: ast.Module) -> ast.FunctionDef | None:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "evaluate":
            return node
    return None


def _evaluate_uses_reguard(eval_fn: ast.FunctionDef) -> bool:
    """True iff evaluate's body contains a Call to ``reguard`` or
    ``<x>.reguard`` (qualified attribute access).

    Deliberately broad: matches any ``<obj>.reguard(...)`` attribute call
    and any bare ``reguard(...)`` call, not specifically
    ``_shared.reguard``. Rationale: predicate authors may import via
    ``from gvm_hooks.predicates._shared import reguard`` (bare name) or
    via a future refactor that renames the helper namespace. Tightening
    to ``_shared.reguard`` would break those legitimate cases. The
    false-positive direction — a hand-coded predicate calling an
    unrelated method coincidentally named ``reguard`` — is rejected by
    code review at the point of authorship (Fagan inspection). The
    cost-benefit favours the broader match.
    """
    for node in ast.walk(eval_fn):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "reguard":
                return True
            if isinstance(func, ast.Name) and func.id == "reguard":
                return True
    return False


def _extract_raised_field_names(eval_fn: ast.FunctionDef) -> frozenset[str]:
    """Walk evaluate's body for ``raise ConfigError(field_name="...")``
    statements. Returns the set of string-literal field_name values."""
    field_names: set[str] = set()
    for node in ast.walk(eval_fn):
        if not isinstance(node, ast.Raise):
            continue
        exc = node.exc
        if not isinstance(exc, ast.Call):
            continue
        func = exc.func
        name = (
            func.id if isinstance(func, ast.Name)
            else func.attr if isinstance(func, ast.Attribute)
            else None
        )
        if name != "ConfigError":
            continue
        for kw in exc.keywords:
            if kw.arg == "field_name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                field_names.add(kw.value.value)
    return frozenset(field_names)


def _l2_check(
    tree: ast.Module,
    predicate_type: str,
    path_name: str,
    *,
    has_schema: bool,
) -> Iterable[Finding]:
    """L2 bijection check on a single predicate module.

    ``has_schema`` is the L1 result for the same module — passed in
    rather than recomputed to avoid a redundant AST walk.

    Yields findings; empty iterator on pass.
    """
    eval_fn = _find_evaluate_fn(tree)
    if eval_fn is None:
        return  # L1 territory (no evaluate); L2 is silent

    schema_call = _find_module_schema_call(tree)
    if schema_call is None:
        # SCHEMA present but not a literal PredicateSchema(...) call →
        # unextractable. SCHEMA absent → L1 covers; L2 silent.
        if has_schema:
            yield Finding(
                predicate_type=predicate_type,
                check_id="schema-unextractable",
                reason=(
                    f"SCHEMA in {path_name} is not assigned via a literal "
                    f"PredicateSchema(...) constructor — L2 bijection "
                    f"cannot be checked statically (ADR-RA-012 L2)"
                ),
            )
        return

    axes, ok = _extract_axes_field_names(schema_call)
    if not ok:
        yield Finding(
            predicate_type=predicate_type,
            check_id="schema-unextractable",
            reason=(
                f"SCHEMA.axes in {path_name} contains a non-literal "
                f"Axis(...) construction — L2 bijection cannot be checked "
                f"statically (ADR-RA-012 L2)"
            ),
        )
        return

    if _evaluate_uses_reguard(eval_fn):
        # Schema-delegation regime: bijection holds by construction.
        return

    # Hand-coded regime.
    raised = _extract_raised_field_names(eval_fn)
    for missing in sorted(axes - raised):
        yield Finding(
            predicate_type=predicate_type,
            check_id="missing-raise",
            reason=(
                f"SCHEMA declares axis {missing!r} but evaluate has no "
                f"raise ConfigError(field_name={missing!r}) (ADR-RA-012 L2)"
            ),
        )
    for extra in sorted(raised - axes):
        yield Finding(
            predicate_type=predicate_type,
            check_id="extra-raise",
            reason=(
                f"evaluate raises ConfigError(field_name={extra!r}) with "
                f"no corresponding axis in SCHEMA.axes (ADR-RA-012 L2)"
            ),
        )


def lint(predicates_dir: Path, registry: dict[str, Any]) -> LintReport:
    """Run L1 + L2 + L3 checks against the predicate modules.

    Parameters
    ----------
    predicates_dir:
        Path to ``src/gvm_hooks/predicates/``.
    registry:
        The ``REGISTRY`` dict from ``predicates/__init__.py``. Keys are
        canonical predicate-type strings (kebab-case); values are the
        module objects, but the lint never invokes them — only the keys
        are read.

    Returns
    -------
    LintReport
        Findings tuple plus convenience exit-code property.
    """
    findings: list[Finding] = []

    # L1 — every predicate module exports SCHEMA.
    # L2 — bijection between SCHEMA.axes and ConfigError raises in
    # evaluate (or schema-delegation via _shared.reguard).
    module_has_schema: dict[str, bool] = {}
    for stem, path in _predicate_modules(predicates_dir):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        has = _module_has_schema(tree)
        module_has_schema[stem] = has
        if not has:
            findings.append(
                Finding(
                    predicate_type=stem.replace("_", "-"),
                    check_id="schema-missing",
                    reason=(
                        f"module {path.name} has no module-scope SCHEMA "
                        f"assignment (ADR-RA-012 L1)"
                    ),
                )
            )
        # L2 — runs even when L1 fails because schema-unextractable is a
        # distinct surface. L2 silently skips when there is no evaluate
        # function (truly empty / placeholder module).
        predicate_type = stem.replace("_", "-")
        findings.extend(
            _l2_check(tree, predicate_type, path.name, has_schema=has)
        )

    # L3 — every registered predicate's module has SCHEMA. Two distinct
    # failure modes get distinct check_ids so machine consumers can branch
    # on check_id alone:
    #   - registry-orphan: registry key references a module that does not
    #     exist on disk (broken registration).
    #   - registry-schema-missing: module exists but lacks SCHEMA. The L1
    #     finding fires too; this surfaces the connection from the
    #     registry side.
    for key in sorted(registry):
        stem = _key_to_module_stem(key)
        if stem not in module_has_schema:
            findings.append(
                Finding(
                    predicate_type=key,
                    check_id="registry-orphan",
                    reason=(
                        f"registry key {key!r} references module "
                        f"{stem}.py which does not exist in "
                        f"{predicates_dir} (ADR-RA-012 L3)"
                    ),
                )
            )
        elif not module_has_schema[stem]:
            findings.append(
                Finding(
                    predicate_type=key,
                    check_id="registry-schema-missing",
                    reason=(
                        f"registry key {key!r} maps to module {stem}.py "
                        f"which has no SCHEMA (ADR-RA-012 L3 + L1)"
                    ),
                )
            )

    return LintReport(findings=tuple(findings))


def render_report(report: LintReport) -> tuple[str, str]:
    """Render report to (stdout, stderr) text.

    Convention (per feedback_no_silent_allows): findings on stderr,
    summary line on stdout so success is visible.
    """
    if not report.findings:
        return ("predicates lint: OK (0 findings)\n", "")
    stderr_lines = [f.render() for f in report.findings]
    stdout = f"predicates lint: {len(report.findings)} finding(s)\n"
    stderr = "\n".join(stderr_lines) + "\n"
    return (stdout, stderr)


# --- D1/D2 — spec/code drift detector (ADR-RA-013) --------------------------
#
# `--drift` opt-in. The detector reads the spec's §4 fenced TOML blocks
# (the canonical authored form per rule 16 single-source contracts) and
# compares the documented key set + annotations against the SCHEMA's
# declared required_keys / optional_keys.
#
# Markdown parsing is line-level state machine, no library dependency.
# Annotation grammar per ADR-RA-013: `^\s*#\s*(required|optional)\b(:.*)?$`
# applied to the inline trailing comment of each `key = value` line.

KeyAnnotation = Literal["required", "optional", "unannotated"]

#: Annotation grammar — the literal regex from ADR-RA-013, anchored to a
#: comment string that INCLUDES its leading `#`. Bare keyword with
#: optional `: <prose>` tail. Colon-tolerant.
_ANNOTATION_RE = re.compile(r"^\s*#\s*(required|optional)\b(:.*)?$")

#: Spec section-4 anchor and subsection header pattern.
_SECTION_4_ANCHOR = "## 4. Predicate Library — Config Schemas"
_SUBSECTION_RE = re.compile(r"^###\s+4\.\d+\s+`([a-z][a-z0-9-]*)`\s*$")
_FENCE_OPEN_RE = re.compile(r"^```toml\s*$")
_FENCE_CLOSE = "```"


@dataclasses.dataclass(frozen=True)
class SpecSection:
    """Parsed §4.N subsection: predicate type, fenced-block keys with
    annotations, and whether ANY key carried an annotation (governs D2
    activation per ADR-RA-013 launch precondition).

    ``keys`` is a read-only ``MappingProxyType`` so the dataclass's
    ``frozen=True`` immutability extends to the dict contents — pass-1
    M-3 fix (a previous shape exposed the underlying dict, defeating
    the freeze).
    """

    predicate_type: str
    keys: Mapping[str, KeyAnnotation]
    has_annotations: bool


@dataclasses.dataclass(frozen=True)
class DriftReport:
    """Findings + D2-skipped predicates list. The skipped list is part
    of the contract (not just a stderr nicety) — tests assert it and
    the CLI surfaces it per feedback_no_silent_allows."""

    findings: tuple[Finding, ...]
    d2_skipped_predicates: tuple[str, ...]

    @property
    def exit_code(self) -> int:
        return 1 if self.findings else 0


def _strip_inline_comment(line: str) -> tuple[str, str]:
    """Split a TOML line at the first un-quoted ``#``.

    Returns ``(code, comment)`` where ``comment`` includes the leading
    ``#`` (or empty string if no comment). Tracks only double-quoted
    strings — sufficient for §4 content (no single-quoted TOML strings
    appear in the spec; multi-line strings would not fit on one line).
    """
    in_str = False
    for i, c in enumerate(line):
        if c == '"':
            in_str = not in_str
        elif c == "#" and not in_str:
            return line[:i], line[i:]
    return line, ""


# Match the start of a TOML key-value line. Bare-key form per the TOML
# spec: ASCII letters, digits, underscore, hyphen. Hyphens are admitted
# (pass-1 M-2 fix) — although no current §4 key uses them, SCHEMA
# accepted-keys are not restricted to Python identifiers and a future
# spec entry like `path-glob = "..."` would otherwise be silently dropped
# and produce a false `drift-extra-key-code` finding. Dotted and quoted
# keys remain out of scope (none appear in §4).
_TOML_KEY_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=")


def _parse_fenced_toml_block(lines: Iterable[str]) -> tuple[dict[str, KeyAnnotation], bool]:
    """Parse a §4 fenced TOML block (inner lines, excluding fence
    delimiters). Returns ``(keys, has_annotations)``.

    Lines that are pure-comment, blank, or section headers (``[...]``)
    are skipped. For each ``key = value`` line, the trailing inline
    comment is matched against the annotation grammar.
    """
    keys: dict[str, KeyAnnotation] = {}
    has_annotations = False
    for raw in lines:
        line = raw.rstrip("\n")
        # Skip blank, pure-comment, or section-header lines.
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#") or stripped.startswith("["):
            continue
        m = _TOML_KEY_RE.match(line)
        if not m:
            continue
        key = m.group(1)
        _, comment = _strip_inline_comment(line)
        annotation: KeyAnnotation = "unannotated"
        if comment:
            am = _ANNOTATION_RE.match(comment)
            if am:
                annotation = am.group(1)  # type: ignore[assignment]
                has_annotations = True
        # If a key appears twice in the fenced block (shouldn't happen
        # in spec §4 today) the last-write wins; this is the same
        # implicit policy as tomllib.
        keys[key] = annotation
    return keys, has_annotations


def _parse_spec_section_4(spec_path: Path) -> dict[str, SpecSection]:
    """Walk the spec markdown, locate ``## 4. Predicate Library ...``,
    and capture every ``### 4.N `<predicate-type>` `` subsection's
    fenced TOML block.

    Returns ``{predicate_type: SpecSection}``. Predicates whose §4
    subsection exists but contains no ``toml`` fenced block are absent
    from the dict (caller treats as section-missing — same surface as
    no subsection at all; the spec contract is the fenced block, not
    the prose).
    """
    text = spec_path.read_text(encoding="utf-8")
    # Normalise line endings (pass-2 N-2 fix): if the file was committed
    # with CRLF, `text.split("\n")` leaves a `\r` on each line which
    # silently breaks `_SUBSECTION_RE` (the `$` anchor doesn't tolerate
    # the trailing `\r`). Strip `\r` per-line up front so every downstream
    # match works regardless of source EOL style.
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    sections: dict[str, SpecSection] = {}
    # Find anchor.
    i = 0
    while i < len(lines) and lines[i].rstrip() != _SECTION_4_ANCHOR:
        i += 1
    if i == len(lines):
        # Anchor missing entirely — caller surfaces.
        return sections
    i += 1
    current_predicate: str | None = None
    while i < len(lines):
        line = lines[i]
        # Stop at next H2 (next top-level section).
        if line.startswith("## ") and not line.startswith("### "):
            break
        sub = _SUBSECTION_RE.match(line)
        if sub:
            current_predicate = sub.group(1)
            i += 1
            continue
        if current_predicate and _FENCE_OPEN_RE.match(line):
            # Collect until fence close.
            i += 1
            block: list[str] = []
            while i < len(lines) and lines[i].rstrip() != _FENCE_CLOSE:
                block.append(lines[i])
                i += 1
            keys, has_anno = _parse_fenced_toml_block(block)
            # First fenced block per subsection wins; subsequent toml
            # fences in the same subsection (e.g. examples) are ignored.
            if current_predicate not in sections:
                sections[current_predicate] = SpecSection(
                    predicate_type=current_predicate,
                    keys=types.MappingProxyType(keys),
                    has_annotations=has_anno,
                )
            i += 1  # past close fence
            continue
        i += 1
    return sections


def _extract_keyword_frozenset(
    schema_call: ast.Call, kwarg: str
) -> tuple[frozenset[str], bool]:
    """Extract ``required_keys=frozenset({...})`` or
    ``optional_keys=frozenset({...})`` from the ``PredicateSchema(...)``
    call.

    Returns ``(keys, ok)``. ``ok`` is False when the construction is not
    a literal ``frozenset({"...", ...})`` or ``frozenset()`` call —
    e.g. ``frozenset(_REQUIRED_KEYS)`` (Name arg), ``_A | _B`` (BinOp),
    or anything else statically unresolvable. ``ok=True`` with an empty
    set means the kwarg was a literal empty frozenset; ``ok=True`` with
    a non-empty set means a successful literal extraction.

    Missing kwarg → ``(frozenset(), True)`` because a PredicateSchema
    without that kwarg has an implicit empty set (the dataclass default).
    """
    target: ast.expr | None = None
    for kw in schema_call.keywords:
        if kw.arg == kwarg:
            target = kw.value
            break
    if target is None:
        return frozenset(), True
    if not isinstance(target, ast.Call):
        return frozenset(), False
    func = target.func
    name = (
        func.id if isinstance(func, ast.Name)
        else func.attr if isinstance(func, ast.Attribute)
        else None
    )
    if name != "frozenset":
        return frozenset(), False
    if not target.args:
        return frozenset(), True  # frozenset() — empty
    if len(target.args) != 1:
        return frozenset(), False
    arg = target.args[0]
    if not isinstance(arg, ast.Set):
        return frozenset(), False
    values: set[str] = set()
    for elt in arg.elts:
        if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
            return frozenset(), False
        values.add(elt.value)
    return frozenset(values), True


def _extract_schema_accepted_keys(
    tree: ast.Module,
) -> tuple[frozenset[str], frozenset[str], bool]:
    """Returns ``(required, optional, ok)``. ``ok`` is False when either
    kwarg cannot be statically extracted as a literal ``frozenset({...})``
    expression. Empty frozensets are valid (``ok=True`` with empty set).
    """
    schema_call = _find_module_schema_call(tree)
    if schema_call is None:
        return frozenset(), frozenset(), False
    required, ok_r = _extract_keyword_frozenset(schema_call, "required_keys")
    if not ok_r:
        return frozenset(), frozenset(), False
    optional, ok_o = _extract_keyword_frozenset(schema_call, "optional_keys")
    if not ok_o:
        return frozenset(), frozenset(), False
    return required, optional, True


def _d1_check(
    predicate_type: str,
    spec_keys: frozenset[str],
    schema_required: frozenset[str],
    schema_optional: frozenset[str],
) -> Iterable[Finding]:
    accepted = schema_required | schema_optional
    for extra in sorted(spec_keys - accepted):
        yield Finding(
            predicate_type=predicate_type,
            check_id="drift-extra-key-spec",
            reason=(
                f"spec §4 fenced block declares key {extra!r} but SCHEMA "
                f"accepted_keys (required ∪ optional) does not "
                f"(ADR-RA-013 D1)"
            ),
        )
    for extra in sorted(accepted - spec_keys):
        yield Finding(
            predicate_type=predicate_type,
            check_id="drift-extra-key-code",
            reason=(
                f"SCHEMA accepted_keys includes {extra!r} but spec §4 "
                f"fenced block does not (ADR-RA-013 D1)"
            ),
        )


def _d2_check(
    predicate_type: str,
    spec_keys: dict[str, KeyAnnotation],
    schema_required: frozenset[str],
    schema_optional: frozenset[str],
) -> Iterable[Finding]:
    for key, annotation in sorted(spec_keys.items()):
        if annotation == "required" and key not in schema_required:
            yield Finding(
                predicate_type=predicate_type,
                check_id="drift-required-mismatch",
                reason=(
                    f"spec §4 annotates {key!r} as `# required` but SCHEMA "
                    f"does not list it in required_keys (ADR-RA-013 D2)"
                ),
            )
        elif annotation == "optional" and key not in schema_optional:
            yield Finding(
                predicate_type=predicate_type,
                check_id="drift-optional-mismatch",
                reason=(
                    f"spec §4 annotates {key!r} as `# optional` but SCHEMA "
                    f"does not list it in optional_keys (ADR-RA-013 D2)"
                ),
            )


def drift_lint(
    predicates_dir: Path,
    registry: dict[str, Any],
    spec_path: Path,
) -> DriftReport:
    """ADR-RA-013 drift detector. Runs D1 (accepted-keys equality) and
    D2 (required/optional alignment) for each registered predicate
    against the spec's §4 fenced TOML blocks.

    Per ADR-RA-013 launch precondition, D2 is opt-in per predicate:
    spec subsections with no `# required` / `# optional` annotations
    skip D2 silently (recorded in ``DriftReport.d2_skipped_predicates``).

    Predicates registered without a §4 subsection emit
    ``drift-spec-section-missing`` (per feedback_no_silent_allows).
    Predicates whose SCHEMA cannot be statically extracted emit
    ``drift-schema-unextractable``.
    """
    findings: list[Finding] = []
    d2_skipped: list[str] = []
    sections = _parse_spec_section_4(spec_path)

    for key in sorted(registry):
        section = sections.get(key)
        if section is None:
            findings.append(
                Finding(
                    predicate_type=key,
                    check_id="drift-spec-section-missing",
                    reason=(
                        f"predicate {key!r} is registered but has no "
                        f"§4 subsection (with ```toml fenced block) in "
                        f"{spec_path.name} (ADR-RA-013)"
                    ),
                )
            )
            continue

        # Extract SCHEMA accepted keys from the predicate module.
        stem = _key_to_module_stem(key)
        module_path = predicates_dir / f"{stem}.py"
        if not module_path.exists():
            # L3's `registry-orphan` already surfaces this elsewhere;
            # drift cannot run without a module.
            findings.append(
                Finding(
                    predicate_type=key,
                    check_id="drift-schema-unextractable",
                    reason=(
                        f"registry key {key!r} references module "
                        f"{stem}.py which does not exist; D1/D2 cannot "
                        f"run (ADR-RA-013)"
                    ),
                )
            )
            continue
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        # Pass-1 M-1 fix: distinguish "SCHEMA absent" (L1 territory —
        # `schema-missing` finding already fires from the unconditional
        # L1 lint; D1/D2 silently skip here to avoid emitting a second
        # finding with a misleading reason about frozenset literals)
        # from "SCHEMA present but non-literal" (`drift-schema-
        # unextractable`).
        if not _module_has_schema(tree):
            continue
        schema_required, schema_optional, ok = _extract_schema_accepted_keys(tree)
        if not ok:
            findings.append(
                Finding(
                    predicate_type=key,
                    check_id="drift-schema-unextractable",
                    reason=(
                        f"SCHEMA.required_keys or .optional_keys in "
                        f"{module_path.name} is not a literal "
                        f"frozenset({{...}}) — D1/D2 cannot run "
                        f"statically (ADR-RA-013)"
                    ),
                )
            )
            continue

        findings.extend(
            _d1_check(
                key,
                frozenset(section.keys),
                schema_required,
                schema_optional,
            )
        )
        if section.has_annotations:
            findings.extend(
                _d2_check(key, section.keys, schema_required, schema_optional)
            )
        else:
            d2_skipped.append(key)

    return DriftReport(
        findings=tuple(findings),
        d2_skipped_predicates=tuple(d2_skipped),
    )


def render_drift_report(report: DriftReport) -> tuple[str, str]:
    """Render DriftReport to (stdout, stderr).

    Stdout: short summary. Stderr: per-finding lines + a single D2-
    skipped note when any predicates were skipped (one line, not one
    per skipped predicate — matches the spec's stderr-note language).
    """
    stderr_parts: list[str] = []
    if report.findings:
        stderr_parts.extend(f.render() for f in report.findings)
    if report.d2_skipped_predicates:
        joined = ", ".join(report.d2_skipped_predicates)
        stderr_parts.append(
            f"D2 skipped for: {joined} (no `# required` / `# optional` "
            f"annotations in §4 fenced block — ADR-RA-013 launch precondition)"
        )
    stderr = ("\n".join(stderr_parts) + "\n") if stderr_parts else ""
    if report.findings:
        stdout = f"predicates lint --drift: {len(report.findings)} drift finding(s)\n"
    else:
        stdout = "predicates lint --drift: OK (0 drift findings)\n"
    return stdout, stderr
