"""Unit tests for `triage-bypass` predicate (P4-C08).

Covers ``validate_config`` (schema-derived + imperative remainders),
``evaluate`` semantics (vacuous / active / block), and TDD-3 realistic-
fixture variants (Unicode content, deeply-nested args, newline-separator
boundary semantics).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import triage_bypass


_FINDING_RE = r"\[(Critical|Important)\]"
_DISPOSITION_RE = r"(fix|defer|dismiss)"


def _valid_config(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "finding_marker_regex": _FINDING_RE,
        "disposition_marker_regex": _DISPOSITION_RE,
        "require_ask_user_question_between": True,
    }
    base.update(overrides)
    return base


def _write_session(tmp_path: Path, records: list[dict[str, Any]]) -> Path:
    """Write records to a fresh audit log; return the path."""
    audit = tmp_path / "audit.jsonl"
    with audit.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    return audit


def _make_event(audit_path: Path, session_id: str = "session-x") -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=session_id,
        session_start_ts="2026-05-24T12:00:00.000Z",
        audit_path=audit_path,
    )


def _write_rec(
    *,
    event: str = "PreToolUse:Write",
    content: str = "",
    session_id: str = "session-x",
    file_path: str = "review.md",
    extra_args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    args: dict[str, Any] = {"file_path": file_path, "content": content}
    if extra_args is not None:
        args.update(extra_args)
    return {
        "v": 1,
        "ts": "2026-05-24T12:00:00.000Z",
        "outcome": "pass",
        "event": event,
        "session_id": session_id,
        "rule_name": "<observability-only>",
        "context": {"args": args},
    }


def _auq_rec(session_id: str = "session-x") -> dict[str, Any]:
    return {
        "v": 1,
        "ts": "2026-05-24T12:00:00.000Z",
        "outcome": "pass",
        "event": "PreToolUse:AskUserQuestion",
        "session_id": session_id,
        "rule_name": "<observability-only>",
        "context": {"args": {}},
    }


# --- validate_config -------------------------------------------------


class TestValidateConfig:
    def test_well_formed_config_accepted(self) -> None:
        triage_bypass.validate_config(_valid_config())

    def test_missing_finding_regex_rejected(self) -> None:
        cfg = _valid_config()
        del cfg["finding_marker_regex"]
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(cfg)
        assert "finding_marker_regex" in str(exc.value)

    def test_missing_disposition_regex_rejected(self) -> None:
        cfg = _valid_config()
        del cfg["disposition_marker_regex"]
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(cfg)
        assert "disposition_marker_regex" in str(exc.value)

    def test_missing_require_auq_rejected(self) -> None:
        cfg = _valid_config()
        del cfg["require_ask_user_question_between"]
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(cfg)
        assert "require_ask_user_question_between" in str(exc.value)

    def test_empty_finding_regex_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(_valid_config(finding_marker_regex=""))
        assert "finding_marker_regex" in str(exc.value)

    def test_empty_disposition_regex_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(
                _valid_config(disposition_marker_regex="")
            )
        assert "disposition_marker_regex" in str(exc.value)

    def test_non_string_finding_regex_rejected(self) -> None:
        with pytest.raises(ConfigError):
            triage_bypass.validate_config(_valid_config(finding_marker_regex=42))

    def test_require_auq_must_be_bool_not_int(self) -> None:
        """`True` is `isinstance(int)` in Python — type check is load-bearing."""
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(
                _valid_config(require_ask_user_question_between=1)
            )
        assert "require_ask_user_question_between" in str(exc.value)

    def test_require_auq_false_accepted(self) -> None:
        triage_bypass.validate_config(
            _valid_config(require_ask_user_question_between=False)
        )

    def test_uncompilable_finding_regex_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(
                _valid_config(finding_marker_regex="[unbalanced")
            )
        assert "finding_marker_regex" in str(exc.value)
        assert "compilable" in str(exc.value).lower()

    def test_uncompilable_disposition_regex_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            triage_bypass.validate_config(
                _valid_config(disposition_marker_regex="*invalid")
            )
        assert "disposition_marker_regex" in str(exc.value)

    def test_unknown_key_rejected(self) -> None:
        with pytest.raises(ConfigError):
            triage_bypass.validate_config(_valid_config(unknown_key="x"))


# --- evaluate: vacuous paths ----------------------------------------


class TestEvaluateVacuous:
    def test_require_auq_false_vacuous(self, tmp_path: Path) -> None:
        """Gate disabled by rule author → vacuous regardless of records."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(content="[Critical] something"),
                _write_rec(content="fix it"),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit), _valid_config(require_ask_user_question_between=False)
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_empty_session_vacuous(self, tmp_path: Path) -> None:
        audit = _write_session(tmp_path, [])
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "vacuous"
        assert result.context["findings_seen_total"] == 0

    def test_disposition_without_prior_finding_vacuous(
        self, tmp_path: Path
    ) -> None:
        """A disposition write with no prior finding is not a bypass."""
        audit = _write_session(
            tmp_path,
            [_write_rec(content="fix me")],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_non_write_records_ignored(self, tmp_path: Path) -> None:
        """Read/Bash records with finding-shaped content do NOT count."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(event="PreToolUse:Read", content="[Critical] read"),
                _write_rec(event="PreToolUse:Bash", content="fix"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "vacuous"


# --- evaluate: active passes ----------------------------------------


class TestEvaluateActive:
    def test_finding_then_auq_then_disposition_active(
        self, tmp_path: Path
    ) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(content="[Critical] bug"),
                _auq_rec(),
                _write_rec(content="Disposition: fix"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "active"
        assert result.context["findings_seen_total"] == 1
        assert result.context["dispositions_seen_total"] == 1

    def test_finding_only_no_disposition_yet_active(
        self, tmp_path: Path
    ) -> None:
        """Finding observed but no disposition — gate not yet triggered."""
        audit = _write_session(
            tmp_path,
            [_write_rec(content="[Important] consider this")],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "active"

    def test_two_cycles_each_with_auq_active(self, tmp_path: Path) -> None:
        """Multi-cycle: each finding-write resets the AUQ requirement."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(content="[Critical] A"),
                _auq_rec(),
                _write_rec(content="Disposition: fix A"),
                _write_rec(content="[Important] B"),
                _auq_rec(),
                _write_rec(content="Disposition: defer B"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "active"
        assert result.context["findings_seen_total"] == 2
        assert result.context["dispositions_seen_total"] == 2


# --- evaluate: block paths ------------------------------------------


class TestEvaluateBlock:
    def test_finding_then_disposition_no_auq_blocks(
        self, tmp_path: Path
    ) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(content="[Critical] missing tests"),
                _write_rec(content="fix at HEAD"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False
        assert "triage" in result.reason.lower()
        assert result.context["finding_record_index"] == 0
        assert result.context["disposition_record_index"] == 1

    def test_auq_before_finding_does_not_satisfy_gate(
        self, tmp_path: Path
    ) -> None:
        """AUQ records BEFORE the finding write don't satisfy the gate."""
        audit = _write_session(
            tmp_path,
            [
                _auq_rec(),
                _write_rec(content="[Critical] late finding"),
                _write_rec(content="dismiss"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False

    def test_second_cycle_without_auq_blocks(self, tmp_path: Path) -> None:
        """First cycle proper, second cycle bypasses → block."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(content="[Critical] A"),
                _auq_rec(),
                _write_rec(content="Disposition: fix A"),
                _write_rec(content="[Critical] B"),
                # No AUQ here.
                _write_rec(content="Disposition: defer B"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False
        # The blocking pair is the SECOND finding/disposition.
        assert result.context["finding_record_index"] == 3
        assert result.context["disposition_record_index"] == 4


# --- evaluate: imperative remainders fire via reguard ---------------


class TestEvaluateReguard:
    def test_evaluate_re_raises_on_missing_key(self, tmp_path: Path) -> None:
        audit = _write_session(tmp_path, [])
        cfg = _valid_config()
        del cfg["finding_marker_regex"]
        with pytest.raises(ConfigError):
            triage_bypass.evaluate(_make_event(audit), cfg)

    def test_evaluate_re_raises_on_bad_regex(self, tmp_path: Path) -> None:
        audit = _write_session(tmp_path, [])
        cfg = _valid_config(finding_marker_regex="[unbalanced")
        with pytest.raises(ConfigError):
            triage_bypass.evaluate(_make_event(audit), cfg)

    def test_evaluate_re_raises_on_non_bool_require_auq(
        self, tmp_path: Path
    ) -> None:
        audit = _write_session(tmp_path, [])
        cfg = _valid_config(require_ask_user_question_between="true")  # str
        with pytest.raises(ConfigError):
            triage_bypass.evaluate(_make_event(audit), cfg)


# --- evaluate: session scoping --------------------------------------


class TestEvaluateSessionScope:
    def test_other_session_records_ignored(self, tmp_path: Path) -> None:
        """iter_records is session-scoped; foreign records must not count."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(content="[Critical] other session", session_id="other"),
                _write_rec(content="fix", session_id="other"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "vacuous"


# --- evaluate: realistic-fixture variants (TDD-3, parsing domain) ----


class TestRealisticFixture:
    def test_unicode_content_in_finding_passes_block_with_unicode_filename(
        self, tmp_path: Path
    ) -> None:
        """Unicode in content and file_path doesn't crash the walker."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] naïve résumé — übermäßig 日本語",
                    file_path="reviews/レビュー.md",
                ),
                _write_rec(content="Disposition: fix"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False
        assert result.context["finding_record_index"] == 0

    def test_deeply_nested_args_walked(self, tmp_path: Path) -> None:
        """Nested mapping/list structures are walked depth-first."""
        # Finding inside a nested list-of-dicts under a `notes` key.
        deep_record = {
            "v": 1,
            "ts": "2026-05-24T12:00:00.000Z",
            "outcome": "pass",
            "event": "PreToolUse:Write",
            "session_id": "session-x",
            "rule_name": "<observability-only>",
            "context": {
                "args": {
                    "file_path": "x.md",
                    "notes": [
                        {"text": "boring"},
                        {"text": "[Critical] hidden here"},
                    ],
                }
            },
        }
        audit = _write_session(
            tmp_path,
            [deep_record, _write_rec(content="dismiss")],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False

    def test_newline_separator_does_not_create_cross_field_matches(
        self, tmp_path: Path
    ) -> None:
        """A pattern using default ``.`` between two string fields must
        NOT match across the newline separator (default `.` doesn't
        match `\\n`)."""
        # Two args fields that, if joined naively without a newline
        # boundary, would yield "criticalfix" and produce a spurious
        # cross-field finding match. With newline separation, the
        # pattern "critical.fix" can't span the boundary.
        record = _write_rec(
            content="critical",
            extra_args={"trailer": "fix"},
        )
        audit = _write_session(tmp_path, [record])
        # A pattern requiring "critical.fix" (which would only match
        # cross-field) must NOT match.
        cfg = _valid_config(
            finding_marker_regex=r"critical.fix",
            disposition_marker_regex=r"never-matches-anything",
        )
        result = triage_bypass.evaluate(_make_event(audit), cfg)
        assert result.passed is True
        assert result.pass_kind == "vacuous"  # no findings

    def test_missing_context_or_args_handled(self, tmp_path: Path) -> None:
        """Malformed records (no context / no args) don't crash."""
        bad_record_1 = {
            "v": 1,
            "ts": "2026-05-24T12:00:00.000Z",
            "outcome": "pass",
            "event": "PreToolUse:Write",
            "session_id": "session-x",
            "rule_name": "<observability-only>",
            # No context key.
        }
        bad_record_2 = {
            "v": 1,
            "ts": "2026-05-24T12:00:00.000Z",
            "outcome": "pass",
            "event": "PreToolUse:Write",
            "session_id": "session-x",
            "rule_name": "<observability-only>",
            "context": "not a mapping",
        }
        audit = _write_session(tmp_path, [bad_record_1, bad_record_2])
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_edit_event_finding_then_write_disposition_blocks(
        self, tmp_path: Path
    ) -> None:
        """`PreToolUse:Edit` records count as write-events."""
        edit_record = {
            "v": 1,
            "ts": "2026-05-24T12:00:00.000Z",
            "outcome": "pass",
            "event": "PreToolUse:Edit",
            "session_id": "session-x",
            "rule_name": "<observability-only>",
            "context": {
                "args": {
                    "file_path": "review.md",
                    "old_string": "old",
                    "new_string": "[Critical] new content",
                }
            },
        }
        audit = _write_session(
            tmp_path,
            [edit_record, _write_rec(content="Disposition: fix")],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False


# --- P4-C08b — arg_path_denylist + finding_marker_proximity_regex ---------


class TestValidateConfigP4C08bRefinement:
    """validate_config accepts/rejects the three new optional fields."""

    def test_default_no_new_fields_is_accepted(self) -> None:
        triage_bypass.validate_config(_valid_config())

    def test_empty_arg_path_denylist_is_accepted(self) -> None:
        triage_bypass.validate_config(_valid_config(arg_path_denylist=[]))

    def test_well_formed_arg_path_denylist_is_accepted(self) -> None:
        triage_bypass.validate_config(
            _valid_config(arg_path_denylist=["build/prompts/**", "specs/**"])
        )

    def test_arg_path_denylist_must_be_list(self) -> None:
        cfg = _valid_config(arg_path_denylist="build/prompts/**")
        with pytest.raises(ConfigError, match="arg_path_denylist"):
            triage_bypass.validate_config(cfg)

    def test_arg_path_denylist_entries_must_be_non_empty_strings(self) -> None:
        cfg = _valid_config(arg_path_denylist=["valid/**", ""])
        with pytest.raises(ConfigError, match="arg_path_denylist"):
            triage_bypass.validate_config(cfg)

    def test_arg_path_denylist_entries_must_be_strings(self) -> None:
        cfg = _valid_config(arg_path_denylist=["valid/**", 42])
        with pytest.raises(ConfigError, match="arg_path_denylist"):
            triage_bypass.validate_config(cfg)

    def test_proximity_regex_null_is_accepted(self) -> None:
        triage_bypass.validate_config(
            _valid_config(finding_marker_proximity_regex=None)
        )

    def test_proximity_regex_well_formed_is_accepted(self) -> None:
        triage_bypass.validate_config(
            _valid_config(finding_marker_proximity_regex="Severity:|File:Line")
        )

    def test_proximity_regex_must_be_string_or_null(self) -> None:
        cfg = _valid_config(finding_marker_proximity_regex=42)
        with pytest.raises(ConfigError, match="finding_marker_proximity_regex"):
            triage_bypass.validate_config(cfg)

    def test_proximity_regex_must_compile(self) -> None:
        cfg = _valid_config(finding_marker_proximity_regex="[unclosed")
        with pytest.raises(ConfigError, match="finding_marker_proximity_regex"):
            triage_bypass.validate_config(cfg)

    def test_proximity_regex_empty_string_rejected(self) -> None:
        """Spec says non-empty string or null; empty string is invalid."""
        cfg = _valid_config(finding_marker_proximity_regex="")
        with pytest.raises(ConfigError, match="finding_marker_proximity_regex"):
            triage_bypass.validate_config(cfg)

    def test_proximity_window_default_is_accepted(self) -> None:
        triage_bypass.validate_config(_valid_config(proximity_window_chars=200))

    def test_proximity_window_must_be_int(self) -> None:
        cfg = _valid_config(proximity_window_chars="200")
        with pytest.raises(ConfigError, match="proximity_window_chars"):
            triage_bypass.validate_config(cfg)

    def test_proximity_window_must_be_positive(self) -> None:
        cfg = _valid_config(proximity_window_chars=0)
        with pytest.raises(ConfigError, match="proximity_window_chars"):
            triage_bypass.validate_config(cfg)

    def test_proximity_window_rejects_bool(self) -> None:
        """bool is int subclass — explicitly reject to avoid True → 1."""
        cfg = _valid_config(proximity_window_chars=True)
        with pytest.raises(ConfigError, match="proximity_window_chars"):
            triage_bypass.validate_config(cfg)


class TestEvaluatePathDenylist:
    """evaluate skips finding-marker matches in denied paths;
    disposition writes in denied paths still complete the triage cycle.
    """

    def test_finding_in_denied_path_is_not_counted(self, tmp_path: Path) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] in process docs only",
                    file_path="build/prompts/P7-C09.md",
                ),
                _write_rec(
                    content="Disposition: fix",
                    file_path="src/x.py",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=["build/prompts/**"]),
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_finding_in_real_path_still_fires(self, tmp_path: Path) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] real finding",
                    file_path="reviews/code-review-001.md",
                ),
                _write_rec(
                    content="Disposition: fix",
                    file_path="src/x.py",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=["build/prompts/**"]),
        )
        assert result.passed is False
        assert "triage bypass" in result.reason.lower()

    def test_absolute_path_matches_relative_denylist_pattern(
        self, tmp_path: Path
    ) -> None:
        """Live Claude Code captures absolute file_path."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] in absolute-path doc",
                    file_path="/Users/foo/proj/build/prompts/P7-C09.md",
                ),
                _write_rec(
                    content="Disposition: fix",
                    file_path="/Users/foo/proj/src/x.py",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=["build/prompts/**"]),
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_windows_backslash_path_normalised(self, tmp_path: Path) -> None:
        """TDD-3 realistic-fixture variant: Windows-style backslash paths."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] win-style path",
                    file_path="build\\prompts\\X.md",
                ),
                _write_rec(
                    content="Disposition: fix",
                    file_path="src/x.py",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=["build/prompts/**"]),
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_unicode_path_works(self, tmp_path: Path) -> None:
        """TDD-3 realistic-fixture: unicode-in-path doesn't crash."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] documentation",
                    file_path="報告/prompts/X.md",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=["報告/prompts/**"]),
        )
        assert result.passed is True

    def test_empty_denylist_preserves_p4_c08_behaviour(
        self, tmp_path: Path
    ) -> None:
        """Backward compat: empty arg_path_denylist + null proximity_regex
        produces identical behaviour to P4-C08-era manifests."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] finding",
                    file_path="reviews/r.md",
                ),
                _write_rec(content="Disposition: fix"),
            ],
        )
        result_default = triage_bypass.evaluate(
            _make_event(audit), _valid_config()
        )
        result_explicit_empty = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=[], finding_marker_proximity_regex=None),
        )
        assert result_default.passed is False
        assert result_explicit_empty.passed is False

    def test_denylist_filters_finding_not_disposition(
        self, tmp_path: Path
    ) -> None:
        """Disposition in denied path STILL counts (filter is finding-only)."""
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] real finding",
                    file_path="reviews/r.md",
                ),
                _write_rec(
                    content="Disposition: fix",
                    file_path="build/prompts/some-prompt.md",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(arg_path_denylist=["build/prompts/**"]),
        )
        assert result.passed is False, (
            "disposition in denied path must still complete the triage cycle"
        )


class TestEvaluateProximityRegex:
    """evaluate honours finding_marker_proximity_regex when set."""

    def test_proximity_match_within_window_counts(self, tmp_path: Path) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] real finding\nSeverity: Critical",
                    file_path="reviews/r.md",
                ),
                _write_rec(content="Disposition: fix"),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(
                finding_marker_proximity_regex="Severity:",
                proximity_window_chars=200,
            ),
        )
        assert result.passed is False

    def test_proximity_match_outside_window_filters_out(
        self, tmp_path: Path
    ) -> None:
        far_filler = "x" * 500
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content=(
                        f"[Critical] solo finding\n{far_filler}\nSeverity: x"
                    ),
                    file_path="reviews/r.md",
                ),
                _write_rec(content="Disposition: fix"),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(
                finding_marker_proximity_regex="Severity:",
                proximity_window_chars=100,
            ),
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"

    def test_null_proximity_regex_is_permissive(self, tmp_path: Path) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] no Severity: line here",
                    file_path="reviews/r.md",
                ),
                _write_rec(content="Disposition: fix"),
            ],
        )
        result = triage_bypass.evaluate(_make_event(audit), _valid_config())
        assert result.passed is False


class TestDispositionRegexWordAnchoring:
    """Regression: word-anchored disposition doesn't match inside words."""

    def test_word_anchored_disposition_does_not_match_prefix(
        self, tmp_path: Path
    ) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] real finding",
                    file_path="reviews/r.md",
                ),
                _write_rec(
                    content="prefix and fixing words; no real disposition",
                ),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(
                disposition_marker_regex=r"\b(fix|defer|dismiss)\b"
            ),
        )
        assert result.passed is True
        assert result.pass_kind == "active"

    def test_word_anchored_disposition_still_matches_bare_word(
        self, tmp_path: Path
    ) -> None:
        audit = _write_session(
            tmp_path,
            [
                _write_rec(
                    content="[Critical] real finding",
                    file_path="reviews/r.md",
                ),
                _write_rec(content="Will fix at HEAD"),
            ],
        )
        result = triage_bypass.evaluate(
            _make_event(audit),
            _valid_config(
                disposition_marker_regex=r"\b(fix|defer|dismiss)\b"
            ),
        )
        assert result.passed is False


# --- P42-C01: empty-path fail-closed security invariant (evaluate-level) ---


def test_empty_file_path_does_not_suppress_finding(tmp_path: Path) -> None:
    """SECURITY INVARIANT (path-glob-semantics §7), tested through the
    evaluate() dispatch path — not just the matcher unit.

    A write event with NO usable file_path must NOT be treated as
    denylist-excluded: `_extract_artefact_path` returns "" → the shared
    arg-match matcher returns False → the finding is counted, so the
    triage gate still applies. A regression in `_extract_artefact_path`
    (e.g. returning a non-string, or in `arg_match`'s empty-path branch)
    would silently OPEN the control here; the matcher-level unit test
    would not catch a dispatch-path regression. Fail-closed (Anderson).
    """
    audit = _write_session(
        tmp_path,
        [
            # finding-marker write with an EMPTY file_path, denylist non-empty.
            _write_rec(content="[Critical] real finding", file_path=""),
        ],
    )
    result = triage_bypass.evaluate(
        _make_event(audit),
        _valid_config(arg_path_denylist=["specs/**", "build/prompts/**"]),
    )
    assert result.context["findings_seen_total"] == 1, (
        "a finding in a write with no file_path must NOT be suppressed by "
        "a non-empty denylist — fail-closed, the scan still runs"
    )
    assert result.pass_kind == "active"


def test_combined_finding_and_disposition_record_does_not_self_satisfy(
    tmp_path: Path,
) -> None:
    """Finding-takes-precedence rule (module docstring): a SINGLE write
    carrying BOTH a finding marker and a disposition marker is classified
    only as a finding — the disposition check is skipped for that record,
    so it cannot self-satisfy the triage gate. Fail-closed (Anderson).

    The combined record opens a fresh triage requirement; with no later
    disposition it is an active pass (the gate is still open, not
    bypassed): findings counted, dispositions NOT counted.
    """
    audit = _write_session(
        tmp_path,
        [
            _write_rec(content="[Critical] bug found; fix applied inline"),
        ],
    )
    result = triage_bypass.evaluate(_make_event(audit), _valid_config())
    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["findings_seen_total"] == 1
    assert result.context["dispositions_seen_total"] == 0, (
        "the disposition marker in the SAME record as the finding must "
        "NOT be counted — finding takes precedence (fail-closed)"
    )
