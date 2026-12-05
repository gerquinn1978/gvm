"""Unit tests for ``gvm_hooks.assertions.file_line_count`` (P7-C06).

Sibling to ``test_assertions_content_shape.py``. Same patterns:
``validate_config`` schema accept/reject, ``evaluate`` happy/fail paths,
``BASELINE_SHAPE`` constant pinning, edge cases for missing baseline
and missing artefact.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.assertions import file_line_count
from gvm_hooks.assertions.file_line_count import (
    BASELINE_SHAPE,
    evaluate,
    validate_config,
)
from gvm_hooks.baselines import BaselineState
from gvm_hooks.errors import ConfigError


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _stop_event() -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="unit-test-session",
        session_start_ts="2026-05-25T00:00:00Z",
        audit_path=Path(tempfile.gettempdir()) / "unit-test-audit.jsonl",
    )


def _baseline(line_count: int | None, *, existed: bool = True) -> BaselineState:
    return BaselineState(
        existed=existed,
        line_count=line_count,
        file_hash="deadbeef" if existed else None,
    )


# ---------------------------------------------------------------------------
# BASELINE_SHAPE constant — pinned by the dispatcher
# ---------------------------------------------------------------------------


class TestBaselineShape:
    def test_baseline_shape_constant_is_single(self) -> None:
        assert BASELINE_SHAPE == "single"

    def test_module_exposes_baseline_shape_attribute(self) -> None:
        # Brooks conceptual integrity — the dispatcher reads getattr(module,
        # 'BASELINE_SHAPE', 'single'). Pin it as an explicit module attribute.
        assert hasattr(file_line_count, "BASELINE_SHAPE")


# ---------------------------------------------------------------------------
# validate_config — schema accept
# ---------------------------------------------------------------------------


class TestValidateConfigAccept:
    def test_minimum_valid_config(self) -> None:
        validate_config(
            {"expect_growth_at_least": 1, "baseline": "session_start"}
        )

    def test_baseline_previous_value_accepted(self) -> None:
        validate_config(
            {"expect_growth_at_least": 5, "baseline": "previous_value"}
        )

    def test_large_growth_value_accepted(self) -> None:
        validate_config(
            {"expect_growth_at_least": 1_000_000, "baseline": "session_start"}
        )


# ---------------------------------------------------------------------------
# validate_config — schema reject
# ---------------------------------------------------------------------------


class TestValidateConfigReject:
    def test_non_mapping_config_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config("not a mapping")  # type: ignore[arg-type]
        assert "mapping" in exc.value.reason.lower()

    def test_unknown_key_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {
                    "expect_growth_at_least": 3,
                    "baseline": "session_start",
                    "extra_key": "no",
                }
            )
        assert "unknown" in exc.value.reason.lower()
        assert "extra_key" in exc.value.reason

    def test_missing_expect_growth_at_least_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config({"baseline": "session_start"})
        assert "expect_growth_at_least" in exc.value.reason

    def test_missing_baseline_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config({"expect_growth_at_least": 3})
        assert "baseline" in exc.value.reason

    def test_growth_zero_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {"expect_growth_at_least": 0, "baseline": "session_start"}
            )
        assert "positive" in exc.value.reason.lower()

    def test_growth_negative_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {"expect_growth_at_least": -1, "baseline": "session_start"}
            )
        assert "positive" in exc.value.reason.lower()

    def test_growth_non_int_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {"expect_growth_at_least": "three", "baseline": "session_start"}
            )
        assert "positive int" in exc.value.reason.lower()

    def test_growth_bool_rejected(self) -> None:
        # ``bool`` is a subclass of ``int`` in Python — must be excluded.
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {"expect_growth_at_least": True, "baseline": "session_start"}
            )
        assert "positive int" in exc.value.reason.lower()

    def test_baseline_unknown_value_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {"expect_growth_at_least": 3, "baseline": "nonsense"}
            )
        assert "session_start" in exc.value.reason
        assert "previous_value" in exc.value.reason

    def test_baseline_non_string_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_config(
                {"expect_growth_at_least": 3, "baseline": 42}
            )
        assert "session_start" in exc.value.reason


# ---------------------------------------------------------------------------
# evaluate — happy path
# ---------------------------------------------------------------------------


class TestEvaluateHappyPath:
    def test_growth_equals_threshold_passes(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\nb\nc\nd\n", encoding="utf-8")  # 4 lines

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 3, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )

        assert result.passed is True
        assert result.reason == ""
        assert result.observed["growth"] == 3
        assert result.observed["baseline_line_count"] == 1
        assert result.observed["current_line_count"] == 4

    def test_growth_above_threshold_passes(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\nb\nc\nd\ne\n", encoding="utf-8")  # 5 lines

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 2, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )

        assert result.passed is True
        assert result.observed["growth"] == 4

    def test_observed_carries_artefact_path(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("x\ny\nz\n", encoding="utf-8")

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )

        assert result.observed["artefact"] == str(artefact)


# ---------------------------------------------------------------------------
# evaluate — failing path
# ---------------------------------------------------------------------------


class TestEvaluateFailingPath:
    def test_growth_below_threshold_fails(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\nb\n", encoding="utf-8")  # 2 lines

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 3, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )

        assert result.passed is False
        assert "growth=1" in result.reason
        assert "expect_growth_at_least=3" in result.reason
        assert result.observed["growth"] == 1

    def test_no_growth_fails(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\n", encoding="utf-8")  # 1 line

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )

        assert result.passed is False
        assert result.observed["growth"] == 0

    def test_shrinkage_fails_with_negative_growth(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\n", encoding="utf-8")  # 1 line

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            _baseline(line_count=10),
            artefact=artefact,
        )

        assert result.passed is False
        assert result.observed["growth"] == -9


# ---------------------------------------------------------------------------
# evaluate — missing baseline / missing artefact edges
# ---------------------------------------------------------------------------


class TestEvaluateMissingBaseline:
    def test_baseline_not_captured_fails_with_diagnostic(
        self, tmp_path: Path
    ) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\nb\n", encoding="utf-8")

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            _baseline(line_count=None, existed=False),
            artefact=artefact,
        )

        assert result.passed is False
        assert "baseline not captured" in result.reason.lower()
        assert result.observed["current_line_count"] is None
        assert result.observed["growth"] is None

    def test_baseline_existed_but_line_count_none_fails(
        self, tmp_path: Path
    ) -> None:
        # Defensive: shape is (existed=True, line_count=None) shouldn't
        # happen in practice but the evaluator must not crash on it.
        artefact = tmp_path / "out.md"
        artefact.write_text("a\n", encoding="utf-8")

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            BaselineState(existed=True, line_count=None, file_hash="x"),
            artefact=artefact,
        )

        assert result.passed is False
        assert "baseline not captured" in result.reason.lower()


class TestEvaluateMissingArtefact:
    def test_artefact_absent_at_stop_fails(self, tmp_path: Path) -> None:
        artefact = tmp_path / "out.md"
        # Note: file deliberately not created.

        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )

        assert result.passed is False
        assert "does not exist at stop" in result.reason.lower()
        assert result.observed["current_line_count"] is None
        assert result.observed["growth"] is None
        assert result.observed["baseline_line_count"] == 1


# ---------------------------------------------------------------------------
# evaluate — defensive re-guard against bypassing validate_config
# ---------------------------------------------------------------------------


class TestEvaluateDefensiveGuard:
    def test_evaluate_rejects_invalid_config_via_validate(
        self, tmp_path: Path
    ) -> None:
        # Match content_shape's defensive pattern — evaluate calls
        # validate_config defensively. A bypass-ed bad config still raises.
        artefact = tmp_path / "out.md"
        artefact.write_text("a\n", encoding="utf-8")
        with pytest.raises(ConfigError):
            evaluate(
                _stop_event(),
                {"expect_growth_at_least": 0, "baseline": "session_start"},
                _baseline(line_count=1),
                artefact=artefact,
            )


# ---------------------------------------------------------------------------
# observed mapping contract
# ---------------------------------------------------------------------------


class TestObservedFields:
    def test_observed_carries_required_fields_on_pass(
        self, tmp_path: Path
    ) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\nb\nc\n", encoding="utf-8")
        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "session_start"},
            _baseline(line_count=1),
            artefact=artefact,
        )
        for key in (
            "artefact",
            "baseline_existed",
            "baseline_line_count",
            "current_line_count",
            "growth",
            "expect_growth_at_least",
            "baseline_kind",
        ):
            assert key in result.observed, f"observed missing required field {key!r}"

    def test_observed_baseline_kind_echoes_config(
        self, tmp_path: Path
    ) -> None:
        artefact = tmp_path / "out.md"
        artefact.write_text("a\nb\n", encoding="utf-8")
        result = evaluate(
            _stop_event(),
            {"expect_growth_at_least": 1, "baseline": "previous_value"},
            _baseline(line_count=1),
            artefact=artefact,
        )
        assert result.observed["baseline_kind"] == "previous_value"
