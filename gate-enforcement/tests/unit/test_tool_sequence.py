"""Tests for P4-C01 `tool-sequence` predicate (rule-authoring §4.1, ADR-RA-005).

Covers:
- TC-GE-7-04 acceptance (Stop with missing follow-up → block).
- Happy-path acceptance (follow-up observed within window → active pass).
- Vacuous pass (no after-tool match in log → vacuous pass).
- validate_config schema discipline (typed ConfigError on every malformed shape).
- Defensive evaluate guard (bypass validate_config → ConfigError, never KeyError).
- Structural Predicate protocol conformance.
- Registry presence (mirrors the per-slot half of TC-GE-7-01).
- Realistic-fixture variant (TDD-3): Unicode args, missing/malformed context.

The audit log in tests is a real JSONL file on `tmp_path`. `iter_records` reads
it via real Path I/O — the external boundary. No mocks (TDD-2 mock-budget = 0).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import tool_sequence
from gvm_hooks.predicates._protocol import Predicate


# --- Fixtures -------------------------------------------------------


def _event(
    tmp_path: Path, *, kind: str = "Stop", tool: str | None = None
) -> CanonicalEvent:
    return CanonicalEvent(
        kind=kind,  # type: ignore[arg-type]
        tool=tool,
        args=MappingProxyType({}),
        result=None,
        session_id="s-test",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def _write_records(path: Path, records: list[dict[str, Any]]) -> None:
    """Append records as JSONL — matches audit-writer wire format."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        for rec in records:
            fp.write(json.dumps(rec) + "\n")


def _record(
    event_str: str,
    *,
    session_id: str = "s-test",
    ts: str = "2026-05-15T10:00:00.000Z",
    args: dict[str, Any] | None = None,
    outcome: str = "registered-no-match",
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "v": 1,
        "ts": ts,
        "session_id": session_id,
        "event": event_str,
        "outcome": outcome,
        "context": {},
    }
    if args is not None:
        rec["context"]["args"] = args
    return rec


# --- TC-GE-7-04 acceptance (block on missing follow-up) ---------------


def test_tool_sequence_blocks_when_followup_missing_TC_GE_7_04(tmp_path: Path) -> None:
    """TC-GE-7-04: Read shared-rules.md at call 3, no log-expert.py Bash in 4-8 → block."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            _record("PreToolUse:Edit", args={"file_path": "other.py"}),
            _record("PreToolUse:Write", args={"file_path": "notes.md"}),
            _record(
                "PreToolUse:Read", args={"file_path": "skills/foo/shared-rules.md"}
            ),
            _record("PreToolUse:Bash", args={"command": "ls"}),
            _record("PreToolUse:Edit", args={"file_path": "x.py"}),
            _record("PreToolUse:Read", args={"file_path": "other.md"}),
            _record("PreToolUse:Glob", args={"pattern": "*.md"}),
            _record("PreToolUse:Grep", args={"pattern": "TODO"}),
        ],
    )

    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 5,
        "expected_tool": "Bash",
        "expected_command_match": {"command_regex": r"log-expert\.py"},
    }

    result = tool_sequence.evaluate(_event(tmp_path), config)

    assert result.passed is False
    assert result.pass_kind is None
    # R1 M-1: pin the reason string to the spec requirement that it
    # names the missing follow-up (Beck: tests should be as specific
    # as the acceptance criterion).
    assert "Bash" in result.reason
    assert "Read" in result.reason
    assert "not observed" in result.reason


def test_tool_sequence_passes_when_followup_observed(tmp_path: Path) -> None:
    """Happy-path acceptance: matching Bash log-expert.py within window → active pass."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            _record("PreToolUse:Edit", args={"file_path": "other.py"}),
            _record(
                "PreToolUse:Read", args={"file_path": "skills/foo/shared-rules.md"}
            ),
            _record("PreToolUse:Edit", args={"file_path": "y.py"}),
            _record(
                "PreToolUse:Bash",
                args={"command": "python log-expert.py --name=Beck"},
            ),
        ],
    )

    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 5,
        "expected_tool": "Bash",
        "expected_command_match": {"command_regex": r"log-expert\.py"},
    }

    result = tool_sequence.evaluate(_event(tmp_path), config)

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.reason == ""


def test_tool_sequence_vacuous_pass_when_no_after_match(tmp_path: Path) -> None:
    """No after-tool match in audit log → vacuous pass."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            _record("PreToolUse:Bash", args={"command": "ls"}),
            _record("PreToolUse:Edit", args={"file_path": "x.py"}),
        ],
    )

    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 5,
        "expected_tool": "Bash",
    }

    result = tool_sequence.evaluate(_event(tmp_path), config)

    assert result.passed is True
    assert result.pass_kind == "vacuous"
    assert result.reason == ""


def test_tool_sequence_vacuous_pass_when_audit_log_missing(tmp_path: Path) -> None:
    """Missing audit file → iter_records yields nothing → vacuous pass."""
    config = {
        "after_tool": "Read",
        "within_next_n_calls": 3,
    }
    result = tool_sequence.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- Window boundary --------------------------------------------------


def test_tool_sequence_followup_beyond_window_fails(tmp_path: Path) -> None:
    """Bash log-expert.py exists but lies outside `within_next_n_calls=2`."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            _record("PreToolUse:Read", args={"file_path": "shared-rules.md"}),
            _record("PreToolUse:Edit", args={"file_path": "a.py"}),
            _record("PreToolUse:Edit", args={"file_path": "b.py"}),
            _record(
                "PreToolUse:Bash", args={"command": "python log-expert.py"}
            ),  # call index 3 -> beyond window=2
        ],
    )
    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 2,
        "expected_tool": "Bash",
        "expected_command_match": {"command_regex": r"log-expert\.py"},
    }
    result = tool_sequence.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert result.pass_kind is None


# --- validate_config schema discipline --------------------------------


def test_validate_config_missing_after_tool() -> None:
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config({"within_next_n_calls": 5})
    assert "after_tool" in str(exc.value)


def test_validate_config_missing_window() -> None:
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config({"after_tool": "Read"})
    assert "within_next_n_calls" in str(exc.value)


def test_validate_config_unknown_tool() -> None:
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config({"after_tool": "Pizza", "within_next_n_calls": 3})
    assert "Pizza" in str(exc.value) or "tool" in str(exc.value).lower()


def test_validate_config_window_not_int() -> None:
    with pytest.raises(ConfigError):
        tool_sequence.validate_config(
            {"after_tool": "Read", "within_next_n_calls": "5"}
        )


def test_validate_config_window_zero() -> None:
    with pytest.raises(ConfigError):
        tool_sequence.validate_config({"after_tool": "Read", "within_next_n_calls": 0})


def test_validate_config_bad_after_regex() -> None:
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config(
            {
                "after_tool": "Read",
                "within_next_n_calls": 3,
                "after_arg_match": {"path_regex": "(unclosed"},
            }
        )
    assert "regex" in str(exc.value).lower()


def test_validate_config_bad_command_regex() -> None:
    with pytest.raises(ConfigError):
        tool_sequence.validate_config(
            {
                "after_tool": "Read",
                "within_next_n_calls": 3,
                "expected_tool": "Bash",
                "expected_command_match": {"command_regex": "(unclosed"},
            }
        )


def test_validate_config_expected_tool_unknown() -> None:
    with pytest.raises(ConfigError):
        tool_sequence.validate_config(
            {
                "after_tool": "Read",
                "within_next_n_calls": 3,
                "expected_tool": "Pizza",
            }
        )


def test_validate_config_after_arg_match_not_mapping() -> None:
    with pytest.raises(ConfigError):
        tool_sequence.validate_config(
            {
                "after_tool": "Read",
                "within_next_n_calls": 3,
                "after_arg_match": "not-a-dict",
            }
        )


def test_validate_config_expected_command_match_requires_expected_tool() -> None:
    # R1 I-1: command regex without expected_tool would silently filter
    # across every tool. validate_config must reject the inconsistent shape.
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config(
            {
                "after_tool": "Read",
                "within_next_n_calls": 3,
                "expected_command_match": {"command_regex": r"log-expert\.py"},
            }
        )
    assert "expected_tool" in str(exc.value)


def test_validate_config_unknown_key_rejected() -> None:
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config(
            {
                "after_tool": "Read",
                "within_next_n_calls": 3,
                "what_is_this": True,
            }
        )
    assert "what_is_this" in str(exc.value) or "unknown" in str(exc.value).lower()


def test_validate_config_happy_path_no_raise() -> None:
    # Smoke: full config doesn't raise.
    tool_sequence.validate_config(
        {
            "after_tool": "Read",
            "within_next_n_calls": 5,
            "after_arg_match": {"path_regex": r"\.md$"},
            "expected_tool": "Bash",
            "expected_command_match": {"command_regex": r"log-expert"},
        }
    )


# --- Defensive evaluate guard (validate_config bypassed) --------------


def test_evaluate_raises_config_error_on_missing_after_tool(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        tool_sequence.evaluate(_event(tmp_path), {"within_next_n_calls": 3})


def test_evaluate_raises_config_error_on_missing_window(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        tool_sequence.evaluate(_event(tmp_path), {"after_tool": "Read"})


# --- Protocol conformance + registry presence -------------------------


def test_module_satisfies_predicate_protocol() -> None:
    assert isinstance(tool_sequence, Predicate)


def test_tool_sequence_registered_in_library() -> None:
    """Half of TC-GE-7-01 (collective coverage across P4)."""
    from gvm_hooks.predicates import REGISTRY

    assert "tool-sequence" in REGISTRY
    assert REGISTRY["tool-sequence"] is tool_sequence


# --- TDD-3 realistic-fixture variants ---------------------------------


def test_tool_sequence_handles_unicode_in_args(tmp_path: Path) -> None:
    """Realistic-fixture: Unicode chars in path arg must compile/search cleanly."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            # accented 'â' in filename — common when working with i18n test data
            _record("PreToolUse:Read", args={"file_path": "skills/shâred-rules.md"}),
            _record(
                "PreToolUse:Bash", args={"command": "python log-expert.py --name=Z"}
            ),
        ],
    )
    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shâred-rules\.md$"},
        "within_next_n_calls": 3,
        "expected_tool": "Bash",
        "expected_command_match": {"command_regex": r"log-expert\.py"},
    }
    result = tool_sequence.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.pass_kind == "active"


def test_tool_sequence_degrades_safely_on_missing_context(tmp_path: Path) -> None:
    """Realistic-fixture: historical records may lack a `context` field entirely."""
    audit = tmp_path / "hook-audit.jsonl"
    # Hand-craft records WITHOUT a context field (legacy / malformed historical writer).
    audit.parent.mkdir(parents=True, exist_ok=True)
    with audit.open("w", encoding="utf-8") as fp:
        fp.write(
            json.dumps(
                {
                    "v": 1,
                    "ts": "2026-05-15T10:00:00.000Z",
                    "session_id": "s-test",
                    "event": "PreToolUse:Read",
                    "outcome": "registered-no-match",
                }
            )
            + "\n"
        )
    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 3,
    }
    # R2 M-1: the event field DOES match `PreToolUse:Read`; the record is
    # skipped because the `after_arg_match` path-regex filter cannot find a
    # path-shaped arg (context absent) — treated as non-matching →
    # after_matches_seen stays 0 → vacuous pass.
    result = tool_sequence.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


def test_tool_sequence_degrades_safely_on_non_dict_args(tmp_path: Path) -> None:
    """Realistic-fixture: `context.args` is None (malformed historical writer)."""
    audit = tmp_path / "hook-audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    with audit.open("w", encoding="utf-8") as fp:
        fp.write(
            json.dumps(
                {
                    "v": 1,
                    "ts": "2026-05-15T10:00:00.000Z",
                    "session_id": "s-test",
                    "event": "PreToolUse:Read",
                    "outcome": "registered-no-match",
                    "context": {"args": None},
                }
            )
            + "\n"
        )
    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 3,
    }
    result = tool_sequence.evaluate(_event(tmp_path), config)
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- Multi-match behaviour (first unsatisfied site is the failure site) ---


def test_tool_sequence_fails_on_first_unsatisfied_after_match(tmp_path: Path) -> None:
    """Two Read records: first one's window has no Bash follow-up; second does.
    Predicate fails on the first unsatisfied site (deterministic, diagnostic)."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            _record("PreToolUse:Read", args={"file_path": "shared-rules.md"}),
            _record("PreToolUse:Edit", args={"file_path": "a.py"}),
            _record("PreToolUse:Edit", args={"file_path": "b.py"}),
            _record("PreToolUse:Read", args={"file_path": "shared-rules.md"}),
            _record(
                "PreToolUse:Bash", args={"command": "python log-expert.py --name=X"}
            ),
        ],
    )
    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 2,
        "expected_tool": "Bash",
        "expected_command_match": {"command_regex": r"log-expert\.py"},
    }
    result = tool_sequence.evaluate(_event(tmp_path), config)
    assert result.passed is False
    assert result.pass_kind is None


# --- Session-scoping ---------------------------------------------------


def test_tool_sequence_matches_against_fire_cli_records_P4_C01b(
    tmp_path: Path,
) -> None:
    """End-to-end: records produced by the production record builder
    (`build_full_audit_record`, as used by the fire CLI) carry
    `context.args` after P4-C01b. tool-sequence's `after_arg_match`
    now matches against them — the predicate is fully dogfoodable."""
    from gvm_hooks._audit_record import build_full_audit_record
    from gvm_hooks._types import DispatchPlanBuilder

    audit = tmp_path / "hook-audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = CanonicalEvent(
        kind="PreToolUse",
        tool="Read",
        args=MappingProxyType({"file_path": "skills/foo/shared-rules.md"}),
        result=None,
        session_id="s-e2e",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=audit,
    )
    record_read = build_full_audit_record(
        builder,
        outcome="registered-no-match",
        reason="",
        rule=None,
        result=None,
        latency_ms=1,
    )
    builder2 = DispatchPlanBuilder(monotonic_ns_start=2)
    builder2.event = CanonicalEvent(
        kind="PreToolUse",
        tool="Bash",
        args=MappingProxyType({"command": "python log-expert.py --name=Beck"}),
        result=None,
        session_id="s-e2e",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=audit,
    )
    record_bash = build_full_audit_record(
        builder2,
        outcome="registered-no-match",
        reason="",
        rule=None,
        result=None,
        latency_ms=1,
    )
    with audit.open("w", encoding="utf-8") as fp:
        fp.write(json.dumps(record_read) + "\n")
        fp.write(json.dumps(record_bash) + "\n")

    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 3,
        "expected_tool": "Bash",
        "expected_command_match": {"command_regex": r"log-expert\.py"},
    }
    stop_event = CanonicalEvent(
        kind="Stop",
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id="s-e2e",
        session_start_ts="2026-05-15T10:00:00.000Z",
        audit_path=audit,
    )
    result = tool_sequence.evaluate(stop_event, config)

    assert result.passed is True
    assert result.pass_kind == "active"


def test_tool_sequence_ignores_other_sessions(tmp_path: Path) -> None:
    """iter_records is called with session_id filter — records from other sessions
    must not influence this fire's evaluation."""
    audit = tmp_path / "hook-audit.jsonl"
    _write_records(
        audit,
        [
            _record(
                "PreToolUse:Read",
                args={"file_path": "shared-rules.md"},
                session_id="OTHER",
            ),
            _record(
                "PreToolUse:Bash",
                args={"command": "log-expert.py"},
                session_id="OTHER",
            ),
        ],
    )
    config = {
        "after_tool": "Read",
        "after_arg_match": {"path_regex": r"shared-rules\.md$"},
        "within_next_n_calls": 3,
    }
    result = tool_sequence.evaluate(_event(tmp_path), config)
    # No matches in OUR session → vacuous pass.
    assert result.passed is True
    assert result.pass_kind == "vacuous"


# --- ADR-RT-015 symmetry-by-construction tests (P4-C01d) ------------
#
# Every axis declared on tool_sequence.SCHEMA must raise ConfigError in
# BOTH validate_config (manifest-load path) AND evaluate's defensive
# reguard (runtime-bypass path). The schema mechanism encodes this by
# construction — these tests assert the encoding actually holds at the
# tool_sequence consumer.


def _violate_axis(axis):
    """Build a tool-sequence config that violates exactly the named axis."""
    base = {"after_tool": "Read", "within_next_n_calls": 3}
    if axis.constraint_kind == "required":
        base.pop(axis.field_name, None)
        return base
    if axis.constraint_kind == "tool":
        base[axis.field_name] = "NotARealTool"
        return base
    if axis.constraint_kind == "match-block":
        base[axis.field_name] = "not-a-mapping"
        return base
    if axis.constraint_kind == "regex":
        base[axis.field_name] = {axis.sub_key: "["}
        return base
    if axis.constraint_kind == "int-positive":
        # bool is the trickiest case (int subclass) — exercise it as
        # the violator. P4-C01e-prep backfill replaces the P4-C01d I-3
        # imperative guard.
        base[axis.field_name] = True
        return base
    raise AssertionError(f"unhandled constraint_kind: {axis.constraint_kind}")


@pytest.mark.parametrize("axis", list(tool_sequence.SCHEMA.axes))
def test_every_schema_axis_raises_in_validate_config(axis, tmp_path):
    """ADR-CC-006 + ADR-RT-015: each axis = one validate_config raise."""
    cfg = _violate_axis(axis)
    # Cross-axis "expected_command_match requires expected_tool" fires
    # for the expected_command_match axes when no expected_tool is set;
    # add expected_tool so the schema-axis raise is what surfaces.
    if axis.field_name == "expected_command_match":
        cfg["expected_tool"] = "Bash"
    with pytest.raises(ConfigError) as exc:
        tool_sequence.validate_config(cfg)
    assert exc.value.predicate_type == "tool-sequence"
    expected_field = (
        f"{axis.field_name}.{axis.sub_key}"
        if axis.constraint_kind == "regex"
        else axis.field_name
    )
    assert exc.value.field_name == expected_field, (
        f"axis {axis} raised field_name={exc.value.field_name!r}, "
        f"expected {expected_field!r}"
    )


@pytest.mark.parametrize(
    "axis",
    [a for a in tool_sequence.SCHEMA.axes if a.constraint_kind == "required"],
)
def test_every_required_axis_raises_in_evaluate_reguard(axis, tmp_path):
    """Defensive backstop: bypassing validate_config still raises ConfigError
    (not KeyError) on missing required keys."""
    cfg = _violate_axis(axis)
    with pytest.raises(ConfigError) as exc:
        tool_sequence.evaluate(_event(tmp_path), cfg)
    assert exc.value.field_name == axis.field_name
    assert "validate_config not called" in (exc.value.reason or "")


# P4-C01d Pass-1 review I-3 regression: `validate_config` rejects `bool`
# and `< 1` values for `within_next_n_calls`. The P4-C01d migration shipped
# the guard imperatively (in validate_config) but did not mirror it in
# evaluate, so a caller bypassing validate_config and passing `True` would
# silently get `window = 1` (bool is a subclass of int). The fix initially
# re-guarded imperatively at the top of evaluate (P4-C01d Pass-1).
#
# P4-C01e-prep BACKFILLED this guard into the schema via the new
# "int-positive" constraint_kind: tool_sequence.SCHEMA now carries
# Axis("within_next_n_calls", "int-positive", None), and `_shared.reguard`
# enforces it mechanically via _dispatch_axis. The imperative evaluate-top
# duplicate was removed; ADR-CC-006 symmetry for this axis now holds by
# construction. The 3 tests below still verify the behaviour end-to-end:
# they remain canonical regression tests for the bool/non-int/zero cases
# regardless of which mechanism (imperative vs schema-driven) enforces it.


def test_evaluate_rejects_bool_window_when_validate_config_bypassed(tmp_path):
    cfg = {"after_tool": "Read", "within_next_n_calls": True}
    with pytest.raises(ConfigError) as exc:
        tool_sequence.evaluate(_event(tmp_path), cfg)
    assert exc.value.field_name == "within_next_n_calls"
    assert "bool" in (exc.value.reason or "")
    assert "validate_config not called" in (exc.value.reason or "")


def test_evaluate_rejects_non_int_window_when_validate_config_bypassed(tmp_path):
    cfg = {"after_tool": "Read", "within_next_n_calls": "five"}
    with pytest.raises(ConfigError) as exc:
        tool_sequence.evaluate(_event(tmp_path), cfg)
    assert exc.value.field_name == "within_next_n_calls"
    assert "validate_config not called" in (exc.value.reason or "")


def test_evaluate_rejects_zero_window_when_validate_config_bypassed(tmp_path):
    cfg = {"after_tool": "Read", "within_next_n_calls": 0}
    with pytest.raises(ConfigError) as exc:
        tool_sequence.evaluate(_event(tmp_path), cfg)
    assert exc.value.field_name == "within_next_n_calls"
    assert "≥ 1" in (exc.value.reason or "")
    assert "validate_config not called" in (exc.value.reason or "")
