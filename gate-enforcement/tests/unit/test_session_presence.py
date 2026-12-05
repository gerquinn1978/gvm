"""Unit tests for `session-presence` predicate (P4-C01c)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import session_presence


# --- Fixture helpers --------------------------------------------------


_SESSION = "test-session"


def _make_event(audit_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id=_SESSION,
        session_start_ts="2026-05-23T10:00:00.000Z",
        audit_path=audit_path,
    )


def _seed_record(
    audit: Path,
    *,
    event: str,
    args: dict[str, Any] | None,
    ts_suffix: int,
    session_id: str = _SESSION,
) -> None:
    record = {
        "v": 1,
        # `ts_suffix` is a timestamp seed in seconds (e.g. 1, 2, 3) so the
        # JSONL records have ordered, distinct timestamps; it is unrelated
        # to the predicate's `first_anchor_session_record_index` (which is
        # the zero-based position in the session-scoped record list).
        "ts": f"2026-05-23T10:00:{ts_suffix:02d}.000Z",
        "outcome": "pass",
        "event": event,
        "session_id": session_id,
        "rule_name": "<observability-only>",
        "context": {"args": args} if args is not None else {},
    }
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


@pytest.fixture
def audit(tmp_path: Path) -> Path:
    p = tmp_path / "audit.jsonl"
    p.touch()
    return p


_BASE_CONFIG: dict[str, Any] = {
    "anchor_tool": "Read",
    # Deliberately minimal regex (just the suffix) — these unit tests
    # exercise the predicate's matching/counting/branching logic, not the
    # full Slice A dogfood-rule scope. The acceptance test (in
    # tests/integration/test_session_presence_dispatch.py) uses the
    # production scope. The TDD-3 parametrise test below uses
    # `architecture-specialists\.md$` to exercise parsing-domain edge
    # shapes (Bach & Bolton). Three regexes, three purposes — not
    # duplicated constants.
    "anchor_arg_match": {"path_regex": r"specialists\.md$"},
    "expected_tool": "Bash",
    "expected_command_match": {"command_regex": r"log-expert\.py"},
}


# --- evaluate: pass-kind semantics -----------------------------------


def test_evaluate_happy_path_active_pass(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "python3 log-expert.py /gvm-build planning Brooks ..."},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.passed
    assert result.pass_kind == "active"
    assert result.context["anchor_matches_seen"] == 1
    assert result.context["expected_matches_seen"] == 1


def test_evaluate_reverse_order_still_active(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "log-expert.py ..."},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.passed
    assert result.pass_kind == "active"


def test_evaluate_no_anchor_vacuous_pass(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/other-file.md"},
        ts_suffix=1,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.passed
    assert result.pass_kind == "vacuous"
    assert result.context["anchor_matches_seen"] == 0


def test_evaluate_no_anchor_vacuous_even_when_expected_present(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "log-expert.py ..."},
        ts_suffix=1,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.passed
    assert result.pass_kind == "vacuous"


def test_evaluate_anchor_without_expected_fails(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "grep foo bar"},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert not result.passed
    assert "log-expert" in result.reason
    assert result.context["first_anchor_session_record_index"] == 0


def test_evaluate_empty_session_vacuous(audit: Path) -> None:
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.passed
    assert result.pass_kind == "vacuous"
    assert result.context["anchor_matches_seen"] == 0
    assert result.context["expected_matches_seen"] == 0


# --- evaluate: counting -----------------------------------------------


def test_evaluate_counts_multiple_anchor_matches(audit: Path) -> None:
    for i in range(3):
        _seed_record(
            audit,
            event="PreToolUse:Read",
            args={"file_path": "/x/architecture-specialists.md"},
            ts_suffix=i + 1,
        )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "log-expert.py ..."},
        ts_suffix=4,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.context["anchor_matches_seen"] == 3
    assert result.context["expected_matches_seen"] == 1
    assert result.context["first_anchor_session_record_index"] == 0


def test_evaluate_counts_multiple_expected_matches(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=1,
    )
    for i in range(3):
        _seed_record(
            audit,
            event="PreToolUse:Bash",
            args={"command": "log-expert.py ..."},
            ts_suffix=i + 2,
        )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.context["expected_matches_seen"] == 3


# --- evaluate: filter scoping ----------------------------------------


def test_evaluate_ignores_other_sessions(audit: Path, tmp_path: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=1,
        session_id="other-session",
    )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "log-expert.py ..."},
        ts_suffix=2,
        session_id="other-session",
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.pass_kind == "vacuous"
    # Both cross-session records must be filtered out — assert each
    # match counter is zero so a future regression in iter_records'
    # session-id filter cannot pass this test by partial filtering.
    assert result.context["anchor_matches_seen"] == 0
    assert result.context["expected_matches_seen"] == 0


def test_evaluate_ignores_unrelated_tools(audit: Path) -> None:
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Grep",
        args={"pattern": "log-expert.py"},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert not result.passed


# --- evaluate: degraded records --------------------------------------


def test_evaluate_record_without_args_does_not_match(audit: Path) -> None:
    _seed_record(audit, event="PreToolUse:Read", args=None, ts_suffix=1)
    result = session_presence.evaluate(_make_event(audit), _BASE_CONFIG)
    assert result.pass_kind == "vacuous"


def test_evaluate_anchor_without_anchor_arg_match_matches_any(audit: Path) -> None:
    config = dict(_BASE_CONFIG)
    del config["anchor_arg_match"]
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/anything/at/all.txt"},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "log-expert.py ..."},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), config)
    assert result.passed
    assert result.pass_kind == "active"


def test_evaluate_expected_without_command_match_matches_any(audit: Path) -> None:
    config = dict(_BASE_CONFIG)
    del config["expected_command_match"]
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": "/x/architecture-specialists.md"},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "any-command-at-all"},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), config)
    assert result.passed
    assert result.pass_kind == "active"


# --- evaluate: defensive re-guard (ADR-CC-006) -----------------------


def test_evaluate_missing_anchor_tool_raises_config_error(audit: Path) -> None:
    config: dict[str, Any] = {"expected_tool": "Bash"}
    with pytest.raises(ConfigError) as excinfo:
        session_presence.evaluate(_make_event(audit), config)
    assert "anchor_tool" in str(excinfo.value)


def test_evaluate_missing_expected_tool_raises_config_error(audit: Path) -> None:
    config: dict[str, Any] = {"anchor_tool": "Read"}
    with pytest.raises(ConfigError) as excinfo:
        session_presence.evaluate(_make_event(audit), config)
    assert "expected_tool" in str(excinfo.value)


def test_evaluate_non_string_anchor_tool_raises_config_error(audit: Path) -> None:
    """ADR-CC-006 re-guard: bypassed validate_config must still get ConfigError.

    Without this re-guard, a non-string `anchor_tool` would be interpolated
    into the event-prefix f-string ("PreToolUse:42") and the predicate would
    silently return vacuous on garbage config — a silent allow per
    `feedback_no_silent_allows`.
    """
    config: dict[str, Any] = dict(_BASE_CONFIG, anchor_tool=42)
    with pytest.raises(ConfigError, match="anchor_tool"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_non_string_expected_tool_raises_config_error(audit: Path) -> None:
    config: dict[str, Any] = dict(_BASE_CONFIG, expected_tool=42)
    with pytest.raises(ConfigError, match="expected_tool"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_uncompilable_anchor_regex_raises_config_error(audit: Path) -> None:
    """ADR-CC-006 re-guard: malformed regex must NOT degrade to 'match anything'.

    The sister `tool_sequence._compile_match` silently returns None on
    `re.error`, which means a bypassed validate_config with a malformed
    regex matches every record — a silent allow. `session_presence`
    deliberately diverges to re-raise as ConfigError.
    """
    config = dict(_BASE_CONFIG, anchor_arg_match={"path_regex": "([unclosed"})
    with pytest.raises(ConfigError, match="not a compilable regex"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_uncompilable_command_regex_raises_config_error(
    audit: Path,
) -> None:
    config = dict(
        _BASE_CONFIG, expected_command_match={"command_regex": "(*invalid"}
    )
    with pytest.raises(ConfigError, match="not a compilable regex"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_unrecognised_anchor_tool_raises_config_error(audit: Path) -> None:
    """ADR-CC-006 axis: anchor_tool ∈ _RECOGNISED_TOOLS re-guard."""
    config = dict(_BASE_CONFIG, anchor_tool="Frobnicate")
    with pytest.raises(ConfigError, match="not a recognised"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_unrecognised_expected_tool_raises_config_error(
    audit: Path,
) -> None:
    config = dict(_BASE_CONFIG, expected_tool="Quux")
    with pytest.raises(ConfigError, match="not a recognised"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_unknown_key_raises_config_error(audit: Path) -> None:
    """ADR-CC-006 axis: unknown-key re-guard.

    A bypassed validate_config with a typo'd optional key (e.g.,
    `anchor_arg_matcher` instead of `anchor_arg_match`) would silently
    degrade to "no anchor filter" without this re-guard, widening the
    filter for active rules — a silent allow per feedback_no_silent_allows.
    """
    config = dict(_BASE_CONFIG, anchor_arg_matcher={"path_regex": "ignored"})
    with pytest.raises(ConfigError, match="unknown config key"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_anchor_arg_match_not_mapping_raises_config_error(
    audit: Path,
) -> None:
    """ADR-CC-006 axis: match-block shape re-guard."""
    config = dict(_BASE_CONFIG, anchor_arg_match="not-a-mapping")
    with pytest.raises(ConfigError, match="must be a mapping"):
        session_presence.evaluate(_make_event(audit), config)


def test_evaluate_path_regex_not_string_raises_config_error(audit: Path) -> None:
    """ADR-CC-006 axis: regex value string-type re-guard."""
    config = dict(_BASE_CONFIG, anchor_arg_match={"path_regex": 42})
    with pytest.raises(ConfigError, match="must be a string"):
        session_presence.evaluate(_make_event(audit), config)


# --- validate_config: required keys ----------------------------------


def test_validate_config_missing_anchor_tool() -> None:
    with pytest.raises(ConfigError, match="anchor_tool"):
        session_presence.validate_config({"expected_tool": "Bash"})


def test_validate_config_missing_expected_tool() -> None:
    with pytest.raises(ConfigError, match="expected_tool"):
        session_presence.validate_config({"anchor_tool": "Read"})


def test_validate_config_unknown_key() -> None:
    config = dict(_BASE_CONFIG, within_next_n_calls=20)  # tool-sequence key
    with pytest.raises(ConfigError, match="unknown config key"):
        session_presence.validate_config(config)


def test_validate_config_anchor_tool_not_string() -> None:
    config = dict(_BASE_CONFIG, anchor_tool=42)
    with pytest.raises(ConfigError, match="anchor_tool"):
        session_presence.validate_config(config)


def test_validate_config_anchor_tool_unrecognised() -> None:
    config = dict(_BASE_CONFIG, anchor_tool="Frobnicate")
    with pytest.raises(ConfigError, match="not a recognised"):
        session_presence.validate_config(config)


def test_validate_config_expected_tool_unrecognised() -> None:
    config = dict(_BASE_CONFIG, expected_tool="Quux")
    with pytest.raises(ConfigError, match="not a recognised"):
        session_presence.validate_config(config)


def test_validate_config_anchor_arg_match_not_mapping() -> None:
    config = dict(_BASE_CONFIG, anchor_arg_match="not-a-mapping")
    with pytest.raises(ConfigError, match="must be a mapping"):
        session_presence.validate_config(config)


def test_validate_config_path_regex_not_string() -> None:
    config = dict(_BASE_CONFIG, anchor_arg_match={"path_regex": 42})
    with pytest.raises(ConfigError, match="must be a string"):
        session_presence.validate_config(config)


def test_validate_config_path_regex_uncompilable() -> None:
    config = dict(_BASE_CONFIG, anchor_arg_match={"path_regex": "([unclosed"})
    with pytest.raises(ConfigError, match="not a compilable regex"):
        session_presence.validate_config(config)


def test_validate_config_command_regex_uncompilable() -> None:
    config = dict(_BASE_CONFIG, expected_command_match={"command_regex": "(*invalid"})
    with pytest.raises(ConfigError, match="not a compilable regex"):
        session_presence.validate_config(config)


def test_validate_config_happy_path() -> None:
    # Must not raise.
    session_presence.validate_config(_BASE_CONFIG)


def test_validate_config_empty_match_blocks_are_legal() -> None:
    # An empty match block degrades to "any args" — legal.
    config = {
        "anchor_tool": "Read",
        "anchor_arg_match": {},
        "expected_tool": "Bash",
        "expected_command_match": {},
    }
    session_presence.validate_config(config)


# --- TDD-3: realistic-fixture variant (parsing domain) ----------------


@pytest.mark.parametrize(
    "path,should_match",
    [
        # Standard form.
        ("/x/architecture-specialists.md", True),
        # Directory components.
        ("/Users/x/.claude/skills/gvm-design-system/references/architecture-specialists.md", True),
        # Unicode in path.
        ("/Users/é/architecture-specialists.md", True),
        # Trailing whitespace (the trailing space should NOT match because of $).
        ("/x/architecture-specialists.md ", False),
        # Wrong suffix.
        ("/x/architecture-specialists.html", False),
        # Substring but not at end.
        ("/x/architecture-specialists.md.bak", False),
        # Case sensitivity.
        ("/x/Architecture-Specialists.MD", False),
    ],
)
def test_evaluate_realistic_path_shapes(
    audit: Path, path: str, should_match: bool
) -> None:
    """TDD-3 realistic-fixture variant — Bach & Bolton parsing-domain edge shapes.

    The anchor regex `architecture-specialists\\.md$` should reject
    paths with trailing whitespace, alternative case, alternative
    suffix, or trailing extensions. Should accept Unicode and
    directory components.
    """
    config = dict(
        _BASE_CONFIG,
        anchor_arg_match={"path_regex": r"architecture-specialists\.md$"},
    )
    _seed_record(
        audit,
        event="PreToolUse:Read",
        args={"file_path": path},
        ts_suffix=1,
    )
    _seed_record(
        audit,
        event="PreToolUse:Bash",
        args={"command": "log-expert.py ..."},
        ts_suffix=2,
    )
    result = session_presence.evaluate(_make_event(audit), config)
    if should_match:
        assert result.passed
        assert result.pass_kind == "active"
    else:
        # Anchor did not match → vacuous (since the expected Bash is present
        # but anchor is absent, this is the vacuous-with-expected case).
        assert result.pass_kind == "vacuous"
