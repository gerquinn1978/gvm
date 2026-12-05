"""Tests for P7-C07 `content-shape` assertion module (cross-skill-contracts §5.1/§5.2).

Covers:
- AssertionResult shape (frozen, slots, observed defaults to {}).
- evaluate: four assertion kinds × pass/fail.
- evaluate: missing artefact branch.
- evaluate: 1 MiB latency cap with truncation surfaced in observed.
- evaluate: UTF-8 → latin-1 fallback.
- evaluate: baseline_state surfaced in observed for diagnostics.
- evaluate: `artefact` kwarg signature (P7-C09 contract).
- validate_config: typed ConfigError on every malformed-config axis.
- Defensive evaluate guard: bypass validate_config → ConfigError.

No mocks (TDD-2 mock-budget = 0). Real Path I/O on tmp_path.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks._types import AssertionResult, CanonicalEvent
from gvm_hooks.baselines import BaselineState
from gvm_hooks.errors import ConfigError


# --- Fixtures -------------------------------------------------------


def _event(tmp_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id="content-shape-assertion-unit",
        session_start_ts="2026-05-25T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def _baseline(existed: bool = True, line_count: int | None = 10) -> BaselineState:
    return BaselineState(
        existed=existed,
        line_count=line_count if existed else None,
        file_hash="sha256:abcd" if existed else None,
    )


# --- AssertionResult --------------------------------------------------


class TestAssertionResultShape:
    def test_is_frozen_dataclass(self) -> None:
        r = AssertionResult(passed=True, reason="")
        assert dataclasses.is_dataclass(r)
        with pytest.raises(dataclasses.FrozenInstanceError):
            r.passed = False  # type: ignore[misc]

    def test_observed_defaults_to_empty_mapping(self) -> None:
        r = AssertionResult(passed=True, reason="")
        assert dict(r.observed) == {}

    def test_observed_accepts_explicit_mapping(self) -> None:
        r = AssertionResult(passed=False, reason="oops", observed={"k": 1})
        assert r.observed == {"k": 1}

    def test_has_slots(self) -> None:
        # frozen+slots dataclasses define __slots__ on the class; verifying
        # the attribute directly is the cleanest cross-Python-version check
        # (Py3.13 raises TypeError, not AttributeError, on unknown-attr set).
        assert hasattr(AssertionResult, "__slots__")
        assert "passed" in AssertionResult.__slots__


# --- evaluate: must_contain ------------------------------------------


class TestEvaluateMustContain:
    def test_pass(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.txt"
        artefact.write_text("hello world\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "hello"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True
        assert r.observed["assertion"] == "must_contain"
        assert r.observed["truncated"] is False
        assert r.observed["artefact"] == str(artefact)

    def test_fail_names_needle(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.txt"
        artefact.write_text("hello\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "MISSING"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False
        assert "MISSING" in r.reason


# --- evaluate: must_match_regex --------------------------------------


class TestEvaluateMustMatchRegex:
    def test_pass(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.md"
        artefact.write_text("# Title\n\n[Author: Alice]\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_match_regex": r"\[Author: [A-Z]\w+\]"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True

    def test_fail(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.md"
        artefact.write_text("nothing matching\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_match_regex": r"\[Author: [A-Z]\w+\]"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False
        assert "regex" in r.reason.lower()


# --- evaluate: must_be_valid_json ------------------------------------


class TestEvaluateMustBeValidJson:
    def test_pass(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.json"
        artefact.write_text('{"a": 1}\n', encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_be_valid_json": True},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True

    def test_fail(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.json"
        artefact.write_text("{not valid}", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_be_valid_json": True},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False
        assert "JSON" in r.reason


# --- evaluate: must_be_valid_toml ------------------------------------


class TestEvaluateMustBeValidToml:
    def test_pass(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.toml"
        artefact.write_text("a = 1\nb = 'two'\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_be_valid_toml": True},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True

    def test_fail(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.toml"
        artefact.write_text("not = = valid\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_be_valid_toml": True},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False
        assert "TOML" in r.reason


# --- evaluate: missing artefact + truncation + encoding --------------


class TestEvaluateMissingArtefact:
    def test_missing_file_fails(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "does-not-exist.txt"
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "anything"},
            _baseline(existed=False, line_count=None),
            artefact=artefact,
        )
        assert r.passed is False
        assert "does not exist" in r.reason
        assert r.observed["baseline_existed"] is False

    def test_missing_file_with_skip_if_absent_passes(self, tmp_path: Path) -> None:
        """Opt-in conditional-on-existence: `skip_if_absent = true` turns a
        missing artefact into a PASS (skip), for tail-checks whose intent is
        'WHEN <artefact> exists, assert ...' (e.g. output-md-author-attribution).
        Default (flag absent) is unchanged — missing still fails."""
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "does-not-exist.md"
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_match_regex": r"\[Author: .+\]", "skip_if_absent": True},
            _baseline(existed=False, line_count=None),
            artefact=artefact,
        )
        assert r.passed is True
        assert "absent" in r.reason
        assert r.observed["skipped_absent"] is True

    def test_skip_if_absent_false_still_fails_when_missing(
        self, tmp_path: Path
    ) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "nope.md"
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "x", "skip_if_absent": False},
            _baseline(existed=False, line_count=None),
            artefact=artefact,
        )
        assert r.passed is False
        assert "does not exist" in r.reason

    def test_skip_if_absent_present_file_still_evaluated(
        self, tmp_path: Path
    ) -> None:
        """`skip_if_absent` only affects the missing-file branch; when the file
        IS present the assertion still runs normally (here: fails the regex)."""
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "present.md"
        artefact.write_text("no attribution here", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_match_regex": r"\[Author: .+\]", "skip_if_absent": True},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False  # file exists → assertion evaluated, regex fails

    def test_skip_if_absent_must_be_bool(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape
        from gvm_hooks.errors import ConfigError

        with pytest.raises(ConfigError):
            content_shape.validate_config(
                {"must_contain": "x", "skip_if_absent": "yes"}
            )


class TestEvaluateTruncation:
    def test_file_over_cap_records_truncated(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "huge.txt"
        # 1 MiB + 1 byte. First MiB is "x"; "needle" lives beyond cap.
        cap = 1024 * 1024
        artefact.write_bytes(b"x" * cap + b"needle")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "needle"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False  # needle beyond cap
        assert r.observed["truncated"] is True

    def test_file_under_cap_not_truncated(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "small.txt"
        artefact.write_text("small content", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "small"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True
        assert r.observed["truncated"] is False


class TestEvaluateEncodingFallback:
    def test_latin1_fallback_on_undecodable_utf8(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "latin.txt"
        # 0xff is invalid UTF-8 but valid latin-1 (ÿ).
        artefact.write_bytes(b"prefix \xff suffix")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "prefix"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True


# --- evaluate: baseline_state surfaced -------------------------------


class TestEvaluateSurfacesBaselineState:
    def test_observed_carries_baseline_fields(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.txt"
        artefact.write_text("hello\n", encoding="utf-8")
        bs = BaselineState(existed=True, line_count=42, file_hash="sha256:dead")
        r = content_shape.evaluate(
            _event(tmp_path), {"must_contain": "hello"}, bs, artefact=artefact
        )
        assert r.observed["baseline_existed"] is True
        assert r.observed["baseline_line_count"] == 42
        assert r.observed["baseline_file_hash"] == "sha256:dead"


# --- evaluate defensive guard ----------------------------------------


class TestEvaluateDefensiveGuard:
    def test_unknown_key_raises_config_error(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.txt"
        artefact.write_text("hello", encoding="utf-8")
        with pytest.raises(ConfigError):
            content_shape.evaluate(
                _event(tmp_path),
                {"must_contain": "hello", "rogue_key": True},
                _baseline(),
                artefact=artefact,
            )

    def test_missing_assertion_raises_config_error(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.txt"
        artefact.write_text("hello", encoding="utf-8")
        with pytest.raises(ConfigError):
            content_shape.evaluate(
                _event(tmp_path), {}, _baseline(), artefact=artefact
            )


# --- validate_config -------------------------------------------------


class TestValidateConfig:
    def test_unknown_key_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_contain": "x", "bogus": 1})

    def test_no_assertion_key_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({})

    def test_multiple_assertion_keys_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config(
                {"must_contain": "x", "must_match_regex": "y"}
            )

    def test_path_form_key_rejected(self) -> None:
        """Assertion config MUST NOT carry path-form keys (vs the predicate)."""
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config(
                {"must_contain": "x", "path": "out.txt"}
            )

    def test_empty_string_must_contain_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_contain": ""})

    def test_empty_string_must_match_regex_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_match_regex": ""})

    def test_uncompilable_regex_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_match_regex": "(unclosed"})

    def test_must_be_valid_json_false_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_be_valid_json": False})

    def test_must_be_valid_toml_false_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_be_valid_toml": False})

    def test_must_be_valid_json_non_bool_rejected(self) -> None:
        from gvm_hooks.assertions import content_shape

        with pytest.raises(ConfigError):
            content_shape.validate_config({"must_be_valid_json": "yes"})

    def test_happy_paths_accepted(self) -> None:
        from gvm_hooks.assertions import content_shape

        content_shape.validate_config({"must_contain": "x"})
        content_shape.validate_config({"must_match_regex": r"\w+"})
        content_shape.validate_config({"must_be_valid_json": True})
        content_shape.validate_config({"must_be_valid_toml": True})


# --- signature contract ----------------------------------------------


class TestSignatureContract:
    """Lock the §5.2-extended signature `evaluate(event, config,
    baseline_state, *, artefact)` so P7-C09's dispatcher can rely on
    `inspect.signature` discovery."""

    def test_evaluate_has_keyword_only_artefact_param(self) -> None:
        import inspect
        from gvm_hooks.assertions import content_shape

        sig = inspect.signature(content_shape.evaluate)
        params = sig.parameters
        assert "artefact" in params
        assert params["artefact"].kind == inspect.Parameter.KEYWORD_ONLY

    def test_evaluate_returns_assertion_result(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "out.txt"
        artefact.write_text("hello", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path), {"must_contain": "hello"}, _baseline(), artefact=artefact
        )
        assert isinstance(r, AssertionResult)
