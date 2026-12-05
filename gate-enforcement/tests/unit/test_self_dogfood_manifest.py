"""Acceptance test for the framework's self-dogfood rules — P7-C03.

Loads gate-enforcement's OWN `SKILL.rules.toml` via the framework's manifest
validator and asserts the two authored `pytest-after-source-edit` rules parse
cleanly, match the spec excerpt in `build/prompts/P7-C03.md`, and fire correctly
against a synthesised session audit log.

Slice contract (impl-guide §2.3 P7-C03, lifted 2026-06-04): after a Write/Edit
of a `src/gvm_hooks/*.py` module, expect a Bash `pytest` within 50 calls
(warn-mode). The framework enforces its own Test Co-location discipline
(impl-guide §5) against its own development traffic — the strongest dogfood.

`tool_sequence` matches `PreToolUse:{tool}` records only (the `fire` CLI wires
PreToolUse). The audit log is a real JSONL file on `tmp_path` — read via real
Path I/O, the only external boundary. No mocks (TDD-2 mock-budget = 0).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.manifest import load_manifest
from gvm_hooks.predicates import tool_sequence

from _paths import GATE_ENFORCEMENT_MANIFEST as _MANIFEST  # noqa: E402  (shared DRY)


_SKILL_ID = "gate-enforcement"
_EDIT_RULE = "run-pytest-after-source-edit"
_WRITE_RULE = "run-pytest-after-source-write"


# --- Fixtures -------------------------------------------------------


def _make_event(tmp_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id="s-test",
        session_start_ts="2026-06-04T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def _write_records(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        for rec in records:
            fp.write(json.dumps(rec) + "\n")


def _record(
    event_str: str,
    *,
    args: dict[str, Any] | None = None,
    ts: str = "2026-06-04T10:00:00.000Z",
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "v": 1,
        "ts": ts,
        "session_id": "s-test",
        "event": event_str,
        "outcome": "registered-no-match",
        "context": {},
    }
    if args is not None:
        rec["context"]["args"] = args
    return rec


def _config_for(rule_name: str) -> dict[str, Any]:
    """Return the predicate config of the named rule from the authored
    manifest — so behavioural tests exercise the ACTUAL shipped config,
    not a hand-copied duplicate (outside-in, ties behaviour to the rule)."""
    manifest = load_manifest(_MANIFEST, skill_id=_SKILL_ID)
    for rule in manifest.rules:
        if rule.name == rule_name:
            return dict(rule.predicate.config)
    raise AssertionError(f"rule {rule_name!r} not found in {_MANIFEST}")


def _evaluate(
    rule_name: str, tmp_path: Path, records: list[dict[str, Any]]
) -> PredicateResult:
    _write_records(tmp_path / "hook-audit.jsonl", records)
    return tool_sequence.evaluate(_make_event(tmp_path), _config_for(rule_name))


# --- Manifest-load acceptance ---------------------------------------


def test_self_dogfood_manifest_loads_cleanly() -> None:
    """The framework's own manifest parses and carries both authored rules
    (alongside the pre-existing parallel-dispatch rule)."""
    manifest = load_manifest(_MANIFEST, skill_id=_SKILL_ID)
    assert manifest.schema_version == 1
    names = {rule.name for rule in manifest.rules}
    assert _EDIT_RULE in names
    assert _WRITE_RULE in names
    # The pre-existing dogfood rule is untouched (rule 8 — never overwrite).
    assert "expect-parallel-agent-dispatch" in names


@pytest.mark.parametrize(
    "rule_name,after_tool,gated",
    [
        (_EDIT_RULE, "Edit", "pytest (test-after-source-edit)"),
        (_WRITE_RULE, "Write", "pytest (test-after-source-write)"),
    ],
)
def test_authored_rule_matches_spec(
    rule_name: str, after_tool: str, gated: str
) -> None:
    """Every field of each parsed rule matches the P7-C03 prompt block."""
    manifest = load_manifest(_MANIFEST, skill_id=_SKILL_ID)
    (rule,) = [r for r in manifest.rules if r.name == rule_name]

    assert rule.event == "Stop"
    assert rule.enforcement == "warn"
    assert rule.on_error == "continue"
    assert rule.failure_mode == "coverage-gap"
    # I-1 pin: the Write/Edit twins must carry DISTINCT gated labels so an
    # audit-log/report consumer can tell which tool triggered a finding.
    assert rule.gated_artefact_or_tool == gated

    assert rule.predicate.type == "tool-sequence"
    config = rule.predicate.config
    assert config["after_tool"] == after_tool
    assert config["after_arg_match"]["path_regex"] == r"src/gvm_hooks/.*\.py$"
    assert config["within_next_n_calls"] == 50
    assert config["expected_tool"] == "Bash"
    assert config["expected_command_match"]["command_regex"] == "pytest"


@pytest.mark.parametrize("rule_name", [_EDIT_RULE, _WRITE_RULE])
def test_authored_rule_passes_predicate_validate_config(rule_name: str) -> None:
    """Each authored config additionally satisfies the predicate's own
    validate_config — manifest-load parsing alone does not prove the
    predicate accepts it (mirrors the roster-manifest 'both rules validate')."""
    tool_sequence.validate_config(_config_for(rule_name))  # raises on failure


# --- Behavioural acceptance (outside-in) ----------------------------


@pytest.mark.parametrize(
    "rule_name,after_tool",
    [(_EDIT_RULE, "Edit"), (_WRITE_RULE, "Write")],
)
def test_rule_warns_when_pytest_missing(
    rule_name: str, after_tool: str, tmp_path: Path
) -> None:
    """A source-module edit with no following pytest fails (warn fires)."""
    result = _evaluate(
        rule_name,
        tmp_path,
        [
            _record(
                f"PreToolUse:{after_tool}",
                args={"file_path": "/repo/src/gvm_hooks/foo.py"},
            ),
            _record("PreToolUse:Read", args={"file_path": "/repo/notes.md"}),
        ],
    )
    assert result.passed is False
    # Completes the three-way pass_kind partition (GE-25): warn → None,
    # active follow-up → "active", no anchor → "vacuous".
    assert result.pass_kind is None


@pytest.mark.parametrize(
    "rule_name,after_tool",
    [(_EDIT_RULE, "Edit"), (_WRITE_RULE, "Write")],
)
def test_rule_active_pass_when_pytest_follows(
    rule_name: str, after_tool: str, tmp_path: Path
) -> None:
    """A source-module edit followed by a pytest Bash within window passes."""
    result = _evaluate(
        rule_name,
        tmp_path,
        [
            _record(
                f"PreToolUse:{after_tool}",
                args={"file_path": "/repo/src/gvm_hooks/foo.py"},
            ),
            _record("PreToolUse:Bash", args={"command": "pytest tests/unit/ -q"}),
        ],
    )
    assert result.passed is True
    assert result.pass_kind == "active"


@pytest.mark.parametrize("rule_name", [_EDIT_RULE, _WRITE_RULE])
def test_rule_vacuous_when_no_source_edit(rule_name: str, tmp_path: Path) -> None:
    """No source-module anchor in the session → vacuous pass."""
    result = _evaluate(
        rule_name,
        tmp_path,
        [
            _record("PreToolUse:Edit", args={"file_path": "/repo/docs/notes.md"}),
            _record("PreToolUse:Bash", args={"command": "ls"}),
        ],
    )
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- Realistic-fixture variant (TDD-3) ------------------------------
# Domain: parsing/config. Edge shapes the happy-path mental model misses —
# absolute-path tails (live shape), pytest invoked as `python -m pytest`,
# sub-package module depth, and non-source paths that must NOT anchor.


def test_realistic_subpackage_edit_with_module_pytest_passes(tmp_path: Path) -> None:
    """A sub-package module edit (predicates/_shared.py) anchors, and
    `python -m pytest -k ...` satisfies the `pytest` command regex."""
    result = _evaluate(
        _EDIT_RULE,
        tmp_path,
        [
            _record(
                "PreToolUse:Edit",
                args={
                    "file_path": "/Users/x/gate-enforcement/src/gvm_hooks/predicates/_shared.py"
                },
            ),
            _record(
                "PreToolUse:Bash",
                args={"command": "python -m pytest -k shared tests/unit"},
            ),
        ],
    )
    assert result.passed is True
    assert result.pass_kind == "active"


def test_realistic_non_source_paths_do_not_anchor(tmp_path: Path) -> None:
    """Editing a test file and a doc — neither under src/gvm_hooks/ — must
    not anchor the rule, so a session with no pytest is still vacuous, not a
    warn. Guards against an over-broad path_regex that matches `tests/` paths."""
    result = _evaluate(
        _EDIT_RULE,
        tmp_path,
        [
            _record(
                "PreToolUse:Edit",
                args={"file_path": "/repo/tests/unit/test_foo.py"},
            ),
            _record("PreToolUse:Edit", args={"file_path": "/repo/docs/notes.md"}),
        ],
    )
    assert result.passed is True
    assert result.pass_kind == "vacuous"
