"""Tests for P4-C07 `citation-extraction` built-in predicate.

Spec: `rule-authoring.md` §4.7, ADR-RA-007.

Covers:
- TDD-1 outside-in acceptance test (active pass on the canonical happy path:
  a source file citing one registered expert, an audit-log Bash call invoking
  `log-expert.py --name=<that expert>` within the window).
- Unit tests for every documented behaviour of `evaluate`:
  vacuous pass (zero citations), block on missing follow-up, roster rejection
  (unregistered citation), `${captured}` interpolation with regex
  metacharacters, multi-site `${captured}` substitution, defensive ConfigError.
- Unit tests for `validate_config` schema discipline.
- Structural Predicate-protocol conformance.
- Registry presence.
- TDD-3 realistic-fixture variant (Parsing domain): an expert citation name
  containing regex metacharacters (`Hunt & Thomas`, `Robert C. Martin`,
  `O'Reilly`) — the engineer's happy-path mental model is an alphabetic name;
  real expert names carry regex metacharacters, and a missing `re.escape`
  would silently corrupt the per-citation search.

TDD-2: the audit log is a real JSONL file on `tmp_path`; the source file
and roster fixtures are real files on `tmp_path`. The `_roster_parser` /
`_citation_resolver` cross-tree imports are real — no mocks (mock budget = 0).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import REGISTRY, citation_extraction
from gvm_hooks.predicates._protocol import Predicate

# The roster parser / citation resolver live in a separate, non-package source
# tree (mirrors P35-C01 `roster-validation`'s ADR-402 pattern). Shared via
# `tests/_paths.py` (Hunt & Thomas DRY — single derivation, multiple consumers).
from _paths import RESOLVER_SCRIPTS_DIR as _RESOLVER_SCRIPTS_DIR  # noqa: E402


# --- Fixtures -------------------------------------------------------------

_F = chr(96) * 3  # ``` — fence for a roster-entry block

_EXPERT_TABLE = (
    "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
    "|---|---|---|---|---|---|\n"
    "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
)
_WORK_TABLE = (
    "| Specificity | Depth | Currency | Influence | Classification |\n"
    "|---|---|---|---|---|\n"
    "| 5 | 5 | 4 | 5 | Canonical |\n"
)


def _roster_file(
    *,
    canonical: str,
    preferred: str,
    aliases: list[str],
    tier: str = "2a",
    file_id: str = "domain/test.md",
) -> str:
    aliases_lit = ", ".join(f'"{a}"' for a in aliases)
    return f"""---
tier: "{tier}"
file-id: "{file_id}"
activation-signal: "test"
---

# Test Domain

## {canonical} — Test Work

{_F}roster-entry
canonical-name: "{canonical}"
preferred-citation: "{preferred}"
citation-aliases: [{aliases_lit}]
tier: "{tier}"
classification: "Canonical"
activation-signals: ["test"]
{_F}

**Source:** Test Work

**Expert score:**

{_EXPERT_TABLE}

**Work score:**

{_WORK_TABLE}

### Role

Test role.
"""


def _make_roster(tmp_path: Path, files: dict[str, str]) -> Path:
    """Write a roster tree under tmp_path/references/ and return its root."""
    root = tmp_path / "references"
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def _write_audit(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        for rec in records:
            fp.write(json.dumps(rec) + "\n")


def _bash_record(
    command: str,
    *,
    session_id: str = "s-test",
    ts: str = "2026-05-22T10:00:00.000Z",
) -> dict[str, Any]:
    return {
        "v": 1,
        "ts": ts,
        "session_id": session_id,
        "event": "PreToolUse:Bash",
        "outcome": "registered-no-match",
        "context": {"args": {"command": command}},
    }


def _event(
    *,
    audit_path: Path,
    file_path: str | None = None,
    session_id: str = "s-test",
) -> CanonicalEvent:
    args: dict[str, Any] = {}
    if file_path is not None:
        args["file_path"] = file_path
    return CanonicalEvent(
        kind="PreToolUse",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType(args),
        result=None,
        session_id=session_id,
        session_start_ts="2026-05-22T09:59:00.000Z",
        audit_path=audit_path,
    )


def _base_config(
    *,
    roster_root: Path,
    path_in_payload: str = "tool_input.file_path",
    citation_pattern: str = r"\*\*([A-Z][\w. &'-]+)\*\*",
    command_regex: str = r"log-expert\.py.*--name=${captured}",
    window: int = 10,
) -> dict[str, Any]:
    return {
        "path_in_payload": path_in_payload,
        "citation_pattern": citation_pattern,
        "allowed_expert_roster_path": str(roster_root),
        "resolver_scripts_dir": str(_RESOLVER_SCRIPTS_DIR),
        "expected_log_command_match": {"command_regex": command_regex},
        "within_next_n_calls": window,
    }


# --- TDD-1 acceptance test --------------------------------------------------


def test_acceptance_active_pass_citation_followed_by_log_call(tmp_path: Path) -> None:
    """Outside-in acceptance: one citation in source, satisfying log call
    within window → passed=True, pass_kind='active'."""
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler", "Martin Fowler"],
            ),
        },
    )
    source = tmp_path / "session-output.md"
    source.write_text(
        "We applied **Fowler**'s Replace Algorithm here.\n",
        encoding="utf-8",
    )

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(
        audit,
        [
            _bash_record("python3 log-expert.py --name=Martin Fowler --event=cited"),
        ],
    )

    config = _base_config(roster_root=roster_root)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is True
    assert result.pass_kind == "active"


# --- Vacuous pass ----------------------------------------------------------


def test_evaluate_vacuous_pass_when_source_has_no_citations(tmp_path: Path) -> None:
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler"],
            ),
        },
    )
    source = tmp_path / "no-citations.md"
    source.write_text("Plain prose with no markdown emphasis.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(audit, [])

    config = _base_config(roster_root=roster_root)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- Block on missing follow-up --------------------------------------------


def test_evaluate_blocks_when_log_call_missing(tmp_path: Path) -> None:
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler"],
            ),
        },
    )
    source = tmp_path / "session-output.md"
    source.write_text("Per **Fowler**, refactor mercilessly.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(
        audit,
        [
            _bash_record("ls -la"),
            _bash_record("echo hi"),
        ],
    )

    config = _base_config(roster_root=roster_root)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is False
    assert result.pass_kind is None
    assert "Fowler" in result.reason or "Martin Fowler" in result.reason
    assert "not observed" in result.reason or "missing" in result.reason


# --- Roster rejection (unregistered citation) ------------------------------


def test_evaluate_blocks_on_unregistered_citation(tmp_path: Path) -> None:
    """A captured name not in the roster → passed=False (Open Question 2
    resolution: a citation of an unregistered expert is a finding)."""
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler"],
            ),
        },
    )
    source = tmp_path / "session-output.md"
    source.write_text("Per **Madeupperson**, we did the thing.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(
        audit,
        [_bash_record("log-expert.py --name=Madeupperson")],
    )

    config = _base_config(roster_root=roster_root)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is False
    assert result.pass_kind is None
    assert "Madeupperson" in result.reason
    assert "unregistered" in result.reason.lower()


# --- ${captured} interpolation with regex metacharacters -------------------


def test_evaluate_captured_substitution_re_escapes_metacharacters(
    tmp_path: Path,
) -> None:
    """A citation name with regex metacharacters (`.`, `&`, `'`, `-`) is
    re.escape'd before the per-citation regex is built; the search still
    matches the literal name in the Bash command."""
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/martin.md": _roster_file(
                canonical="Robert C. Martin",
                preferred="Martin",
                aliases=["Martin", "Robert C. Martin", "Uncle Bob"],
            ),
        },
    )
    source = tmp_path / "session.md"
    # Use the alias form so the captured string contains '.' literal.
    source.write_text("Per **Robert C. Martin**, clean code.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(
        audit,
        [_bash_record("log-expert.py --name=Robert C. Martin --event=cited")],
    )

    config = _base_config(roster_root=roster_root)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is True
    assert result.pass_kind == "active"


# --- Multiple ${captured} substitution sites -------------------------------


def test_evaluate_multiple_captured_sites_substituted(tmp_path: Path) -> None:
    """A command regex with two `${captured}` tokens — both substituted with
    the same escaped capture."""
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler"],
            ),
        },
    )
    source = tmp_path / "session.md"
    source.write_text("Per **Fowler**, refactor.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(
        audit,
        [_bash_record("log-expert.py --name=Martin Fowler --citation=Martin Fowler")],
    )

    config = _base_config(
        roster_root=roster_root,
        command_regex=r"log-expert\.py.*--name=${captured}.*--citation=${captured}",
    )
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is True


# --- Defensive evaluate guard ----------------------------------------------


def test_evaluate_raises_config_error_when_required_key_missing(
    tmp_path: Path,
) -> None:
    """A caller bypassing validate_config still gets a typed ConfigError,
    not a raw KeyError (ADR-CC-006)."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(audit, [])
    event = _event(audit_path=audit, file_path=str(tmp_path / "x.md"))
    (tmp_path / "x.md").write_text("no citations\n", encoding="utf-8")

    bad_config: dict[str, Any] = {}  # missing every required key
    with pytest.raises(ConfigError) as exc_info:
        citation_extraction.evaluate(event, bad_config)
    assert exc_info.value.predicate_type == "citation-extraction"


# --- validate_config -------------------------------------------------------


def _valid_config(roster_root: Path) -> dict[str, Any]:
    return _base_config(roster_root=roster_root)


def test_validate_config_accepts_minimal_valid_config(tmp_path: Path) -> None:
    config = _valid_config(tmp_path / "references")
    # No exception → pass.
    citation_extraction.validate_config(config)


def test_validate_config_rejects_missing_required_keys(tmp_path: Path) -> None:
    base = _valid_config(tmp_path / "references")
    for key in (
        "citation_pattern",
        "allowed_expert_roster_path",
        "resolver_scripts_dir",
        "expected_log_command_match",
        "within_next_n_calls",
    ):
        config = {k: v for k, v in base.items() if k != key}
        with pytest.raises(ConfigError) as exc_info:
            citation_extraction.validate_config(config)
        assert exc_info.value.field_name == key


def test_validate_config_rejects_unknown_keys(tmp_path: Path) -> None:
    config = _valid_config(tmp_path / "references")
    config["surprise_field"] = True
    with pytest.raises(ConfigError):
        citation_extraction.validate_config(config)


def test_validate_config_rejects_pattern_with_zero_capture_groups(
    tmp_path: Path,
) -> None:
    config = _valid_config(tmp_path / "references")
    config["citation_pattern"] = r"\*\*[A-Z][\w]+\*\*"  # no capture group
    with pytest.raises(ConfigError) as exc_info:
        citation_extraction.validate_config(config)
    assert exc_info.value.field_name == "citation_pattern"
    assert "capturing group" in exc_info.value.reason


def test_validate_config_rejects_pattern_with_multiple_capture_groups(
    tmp_path: Path,
) -> None:
    config = _valid_config(tmp_path / "references")
    config["citation_pattern"] = r"\*\*([A-Z])([\w]+)\*\*"  # 2 groups
    with pytest.raises(ConfigError) as exc_info:
        citation_extraction.validate_config(config)
    assert exc_info.value.field_name == "citation_pattern"


def test_validate_config_rejects_uncompilable_citation_pattern(
    tmp_path: Path,
) -> None:
    config = _valid_config(tmp_path / "references")
    config["citation_pattern"] = r"[unterminated"
    with pytest.raises(ConfigError) as exc_info:
        citation_extraction.validate_config(config)
    assert exc_info.value.field_name == "citation_pattern"


def test_validate_config_rejects_multiple_path_forms(tmp_path: Path) -> None:
    config = _valid_config(tmp_path / "references")
    config["path"] = "SKILL.md"
    # Now both path_in_payload and path are set.
    with pytest.raises(ConfigError):
        citation_extraction.validate_config(config)


def test_validate_config_rejects_zero_path_forms(tmp_path: Path) -> None:
    config = _valid_config(tmp_path / "references")
    del config["path_in_payload"]
    with pytest.raises(ConfigError):
        citation_extraction.validate_config(config)


def test_evaluate_blocks_when_satisfying_call_is_outside_tail_window(
    tmp_path: Path,
) -> None:
    """Complementary to the tail-window test: a satisfying call at position
    0 of a 20-record session with window=5 falls OUTSIDE `records[-5:]` and
    must NOT satisfy the predicate (R2 pass-2 Minor: window-exclusion
    coverage gap)."""
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler", "Martin Fowler"],
            ),
        },
    )
    source = tmp_path / "session-output.md"
    source.write_text("Per **Fowler**, refactor.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    # Satisfying call at position 0, then 19 noise records → tail-5 slice
    # covers positions 15-19, none of which is satisfying.
    satisfying = [_bash_record("log-expert.py --name=Martin Fowler")]
    noise = [_bash_record(f"noise-{i}") for i in range(19)]
    _write_audit(audit, satisfying + noise)

    config = _base_config(roster_root=roster_root, window=5)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)
    assert result.passed is False
    assert result.pass_kind is None
    assert "not observed" in result.reason


def test_validate_config_rejects_command_regex_missing_captured_token(
    tmp_path: Path,
) -> None:
    """A command_regex with no ${captured} sigil is an authoring error —
    the per-citation check degrades to a single-expert filter (R1 pass-1
    Important finding)."""
    config = _valid_config(tmp_path / "references")
    config["expected_log_command_match"] = {
        "command_regex": r"log-expert\.py --name=Martin Fowler"
    }
    with pytest.raises(ConfigError) as exc_info:
        citation_extraction.validate_config(config)
    assert exc_info.value.field_name == "expected_log_command_match.command_regex"
    assert "${captured}" in exc_info.value.reason


def test_evaluate_finds_log_call_in_last_n_records_of_long_session(
    tmp_path: Path,
) -> None:
    """Window covers the MOST RECENT N records, not the first N (R1 pass-1
    Important finding). A session longer than `window` with a satisfying
    log call in the recent slice must still pass."""
    roster_root = _make_roster(
        tmp_path,
        {
            "domain/fowler.md": _roster_file(
                canonical="Martin Fowler",
                preferred="Fowler",
                aliases=["Fowler", "Martin Fowler"],
            ),
        },
    )
    source = tmp_path / "session-output.md"
    source.write_text("Per **Fowler**, refactor.\n", encoding="utf-8")

    audit = tmp_path / "hook-audit.jsonl"
    # 15 noise records followed by the satisfying call → first-N slicing
    # of size 5 would miss it; last-N slicing of size 5 finds it.
    noise = [_bash_record(f"noise-{i}") for i in range(15)]
    satisfying = [_bash_record("log-expert.py --name=Martin Fowler")]
    _write_audit(audit, noise + satisfying)

    config = _base_config(roster_root=roster_root, window=5)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)
    assert result.passed is True
    assert result.pass_kind == "active"


def test_validate_config_rejects_non_int_window(tmp_path: Path) -> None:
    config = _valid_config(tmp_path / "references")
    config["within_next_n_calls"] = "ten"
    with pytest.raises(ConfigError):
        citation_extraction.validate_config(config)


def test_validate_config_rejects_window_below_one(tmp_path: Path) -> None:
    config = _valid_config(tmp_path / "references")
    config["within_next_n_calls"] = 0
    with pytest.raises(ConfigError):
        citation_extraction.validate_config(config)


# --- Structural protocol + registry ----------------------------------------


def test_citation_extraction_satisfies_predicate_protocol() -> None:
    assert isinstance(citation_extraction, Predicate)


def test_registry_lists_citation_extraction() -> None:
    assert "citation-extraction" in REGISTRY
    assert REGISTRY["citation-extraction"] is citation_extraction


# --- TDD-3 realistic-fixture variant (Parsing domain) ----------------------


def test_evaluate_citation_name_with_regex_metacharacters(tmp_path: Path) -> None:
    """Parsing-domain realistic fixture: expert names carrying regex
    metacharacters ('.', '&', "'", '-'). A missing `re.escape` would
    silently corrupt the per-citation Bash-command search. Drives one
    citation per metacharacter shape through evaluate."""
    roster_root = _make_roster(
        tmp_path,
        {
            "architecture/hunt-thomas.md": _roster_file(
                canonical="Hunt & Thomas",
                preferred="Hunt & Thomas",
                aliases=["Hunt & Thomas", "The Pragmatic Programmer"],
                tier="1",
                file_id="architecture/hunt-thomas.md",
            ),
            "architecture/martin.md": _roster_file(
                canonical="Robert C. Martin",
                preferred="Martin",
                aliases=["Robert C. Martin", "Martin", "Uncle Bob"],
                tier="1",
                file_id="architecture/martin.md",
            ),
            "stack/oreilly.md": _roster_file(
                canonical="O'Reilly",
                preferred="O'Reilly",
                aliases=["O'Reilly"],
                tier="3",
                file_id="stack/oreilly.md",
            ),
        },
    )
    source = tmp_path / "session.md"
    source.write_text(
        "Per **Hunt & Thomas**, **Robert C. Martin**, and **O'Reilly**, "
        "we did the work.\n",
        encoding="utf-8",
    )

    audit = tmp_path / "hook-audit.jsonl"
    _write_audit(
        audit,
        [
            _bash_record("log-expert.py --name=Hunt & Thomas"),
            _bash_record("log-expert.py --name=Robert C. Martin"),
            _bash_record("log-expert.py --name=O'Reilly"),
        ],
    )

    config = _base_config(roster_root=roster_root)
    event = _event(audit_path=audit, file_path=str(source))

    result = citation_extraction.evaluate(event, config)

    assert result.passed is True
    assert result.pass_kind == "active"


# --- Symmetry parametrize tests (P4-C01e-d migration onto PredicateSchema) ---
#
# Walk SCHEMA.axes and SCHEMA.cross_axes through BOTH validate_config and
# reguard paths. Unknown-key rejection tested on both paths (P4-C01e-b
# gap closed). Cross-axis xor tested for both zero and duplicate variants
# on both paths (P4-C01e-c gap closed).


def _base_schema_config(tmp_path: Path) -> dict[str, Any]:
    """Minimal config that passes the SCHEMA + imperative remainders.
    Path-form is `path_in_payload` (no filesystem fixture needed)."""
    return {
        "path_in_payload": "tool_input.file_path",
        "citation_pattern": r"\*\*([A-Z][\w. &'-]+)\*\*",
        "allowed_expert_roster_path": str(tmp_path / "roster"),
        "resolver_scripts_dir": str(_RESOLVER_SCRIPTS_DIR),
        "expected_log_command_match": {
            "command_regex": r"log-expert\.py.*--name=${captured}"
        },
        "within_next_n_calls": 10,
    }


def _violate_axis(axis: Any, base_config: dict[str, Any]) -> dict[str, Any]:
    """Mutate `base_config` to violate the named axis. Tripwire —
    extending SCHEMA.axes with a new constraint_kind must also extend
    this helper."""
    cfg = dict(base_config)
    kind = axis.constraint_kind
    if kind == "required":
        cfg.pop(axis.field_name, None)
        return cfg
    if kind == "non-empty-string":
        cfg[axis.field_name] = ""
        return cfg
    if kind == "int-positive":
        cfg[axis.field_name] = 0
        return cfg
    if kind == "match-block":
        cfg[axis.field_name] = "not-a-mapping"
        return cfg
    raise AssertionError(
        f"_violate_axis: unhandled constraint_kind {kind!r} on axis {axis.field_name!r}"
    )


def _xor_dup_value(name: str, alt: bool) -> str:
    """Return a non-empty value appropriate for path-form key `name`. `alt`
    differentiates the two values when populating both fields of a
    cross-axis duplicate test."""
    if name == "path_glob":
        return "*.md"
    if name == "path":
        return "/tmp/b.md" if alt else "/tmp/a.md"
    return "tool_input.other" if alt else "tool_input.file_path"


@pytest.mark.parametrize(
    "axis",
    list(citation_extraction.SCHEMA.axes),
    ids=lambda a: f"{a.field_name}-{a.constraint_kind}",
)
def test_validate_config_axis_symmetry(axis: Any, tmp_path: Path) -> None:
    base = _base_schema_config(tmp_path)
    if axis.constraint_kind == "non-empty-string" and axis.field_name not in base:
        pytest.skip(f"axis {axis.field_name!r} not present in base config")
    bad = _violate_axis(axis, base)
    with pytest.raises(ConfigError) as exc:
        citation_extraction.validate_config(bad)
    assert exc.value.predicate_type == "citation-extraction"


@pytest.mark.parametrize(
    "axis",
    list(citation_extraction.SCHEMA.axes),
    ids=lambda a: f"{a.field_name}-{a.constraint_kind}",
)
def test_evaluate_reguard_axis_symmetry(axis: Any, tmp_path: Path) -> None:
    base = _base_schema_config(tmp_path)
    if axis.constraint_kind == "non-empty-string" and axis.field_name not in base:
        pytest.skip(f"axis {axis.field_name!r} not present in base config")
    bad = _violate_axis(axis, base)
    audit = tmp_path / "hook-audit.jsonl"
    event = _event(audit_path=audit, file_path="/tmp/source.md")
    with pytest.raises(ConfigError) as exc:
        citation_extraction.evaluate(event, bad)
    assert exc.value.predicate_type == "citation-extraction"
    assert "validate_config not called?" in (exc.value.reason or "")


@pytest.mark.parametrize(
    "cross_axis",
    list(citation_extraction.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_validate_config_cross_axis_xor_missing(
    cross_axis: Any, tmp_path: Path
) -> None:
    base = _base_schema_config(tmp_path)
    for name in cross_axis.field_names:
        base.pop(name, None)
    with pytest.raises(ConfigError) as exc:
        citation_extraction.validate_config(base)
    assert exc.value.field_name == cross_axis.id


@pytest.mark.parametrize(
    "cross_axis",
    list(citation_extraction.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_validate_config_cross_axis_xor_duplicate(
    cross_axis: Any, tmp_path: Path
) -> None:
    base = _base_schema_config(tmp_path)
    for name in cross_axis.field_names:
        base.pop(name, None)
    f1, f2 = cross_axis.field_names[0], cross_axis.field_names[1]
    base[f1] = _xor_dup_value(f1, alt=False)
    base[f2] = _xor_dup_value(f2, alt=True)
    with pytest.raises(ConfigError) as exc:
        citation_extraction.validate_config(base)
    assert exc.value.field_name == cross_axis.id


@pytest.mark.parametrize(
    "cross_axis",
    list(citation_extraction.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_evaluate_reguard_cross_axis_xor_missing(
    cross_axis: Any, tmp_path: Path
) -> None:
    base = _base_schema_config(tmp_path)
    for name in cross_axis.field_names:
        base.pop(name, None)
    audit = tmp_path / "hook-audit.jsonl"
    event = _event(audit_path=audit, file_path="/tmp/source.md")
    with pytest.raises(ConfigError) as exc:
        citation_extraction.evaluate(event, base)
    assert exc.value.field_name == cross_axis.id
    assert "validate_config not called?" in (exc.value.reason or "")


@pytest.mark.parametrize(
    "cross_axis",
    list(citation_extraction.SCHEMA.cross_axes),
    ids=lambda c: c.id,
)
def test_evaluate_reguard_cross_axis_xor_duplicate(
    cross_axis: Any, tmp_path: Path
) -> None:
    base = _base_schema_config(tmp_path)
    for name in cross_axis.field_names:
        base.pop(name, None)
    f1, f2 = cross_axis.field_names[0], cross_axis.field_names[1]
    base[f1] = _xor_dup_value(f1, alt=False)
    base[f2] = _xor_dup_value(f2, alt=True)
    audit = tmp_path / "hook-audit.jsonl"
    event = _event(audit_path=audit, file_path="/tmp/source.md")
    with pytest.raises(ConfigError) as exc:
        citation_extraction.evaluate(event, base)
    assert exc.value.field_name == cross_axis.id
    assert "validate_config not called?" in (exc.value.reason or "")


def test_evaluate_reguard_rejects_unknown_key(tmp_path: Path) -> None:
    """Unknown-key rejection on the reguard path (closes P4-C01e-b gap)."""
    bad = _base_schema_config(tmp_path)
    bad["within_next_n_callses"] = 10  # typo
    audit = tmp_path / "hook-audit.jsonl"
    event = _event(audit_path=audit, file_path="/tmp/source.md")
    with pytest.raises(ConfigError) as exc:
        citation_extraction.evaluate(event, bad)
    assert exc.value.field_name == "within_next_n_callses"
    assert "validate_config not called?" in (exc.value.reason or "")
