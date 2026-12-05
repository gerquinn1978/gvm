"""P4-C02 — unit tests for the `side-effect` predicate.

Covers all three `expected_change` modes, axis-wise config rejection,
mtime/ctime window semantics, and the TDD-3 realistic-fixture variants
(zero-window boundary, pre-existing file, symlink target).
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import side_effect


_SESSION = "unit-side-effect"


def _iso(ts_epoch: float) -> str:
    return (
        datetime.fromtimestamp(ts_epoch, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _make_event(
    *,
    tool: str = "Write",
    file_path: str | None,
    session_start_epoch: float | None = None,
    audit_path: Path | None = None,
) -> CanonicalEvent:
    if session_start_epoch is None:
        session_start_epoch = time.time()
    args: dict[str, object] = {}
    if file_path is not None:
        args["file_path"] = file_path
    return CanonicalEvent(
        kind="PostToolUse",
        tool=tool,
        args=args,
        result={},
        session_id=_SESSION,
        session_start_ts=_iso(session_start_epoch),
        audit_path=audit_path if audit_path is not None else Path("/nonexistent.jsonl"),
    )


_BASE_CONFIG: dict[str, object] = {
    "after_tool": "Write",
    "target_path_from_arg": "file_path",
    "expected_change": "created",
    "within_seconds": 5,
}


# --- Schema / validate_config ----------------------------------------


def test_schema_has_all_four_required_keys() -> None:
    assert side_effect.SCHEMA.required_keys == frozenset(
        {"after_tool", "target_path_from_arg", "expected_change", "within_seconds"}
    )
    assert side_effect.SCHEMA.optional_keys == frozenset()


def test_validate_config_accepts_minimal_config() -> None:
    side_effect.validate_config(dict(_BASE_CONFIG))


@pytest.mark.parametrize(
    "missing_key", ["after_tool", "target_path_from_arg", "expected_change", "within_seconds"]
)
def test_validate_config_rejects_missing_required(missing_key: str) -> None:
    config = {k: v for k, v in _BASE_CONFIG.items() if k != missing_key}
    with pytest.raises(ConfigError) as exc_info:
        side_effect.validate_config(config)
    assert exc_info.value.field_name == missing_key


def test_validate_config_rejects_unknown_key() -> None:
    config = {**_BASE_CONFIG, "extra_thing": True}
    with pytest.raises(ConfigError) as exc_info:
        side_effect.validate_config(config)
    assert exc_info.value.field_name == "extra_thing"


def test_validate_config_rejects_unrecognised_tool() -> None:
    config = {**_BASE_CONFIG, "after_tool": "NotARealTool"}
    with pytest.raises(ConfigError) as exc_info:
        side_effect.validate_config(config)
    assert exc_info.value.field_name == "after_tool"


def test_validate_config_rejects_empty_target_path_arg() -> None:
    config = {**_BASE_CONFIG, "target_path_from_arg": ""}
    with pytest.raises(ConfigError) as exc_info:
        side_effect.validate_config(config)
    assert exc_info.value.field_name == "target_path_from_arg"


@pytest.mark.parametrize("bad_change", ["update", "CREATED", "", "renamed"])
def test_validate_config_rejects_bad_expected_change(bad_change: str) -> None:
    config = {**_BASE_CONFIG, "expected_change": bad_change}
    with pytest.raises(ConfigError) as exc_info:
        side_effect.validate_config(config)
    assert exc_info.value.field_name == "expected_change"


def test_validate_config_accepts_all_three_change_modes() -> None:
    for mode in ("created", "modified", "deleted"):
        side_effect.validate_config({**_BASE_CONFIG, "expected_change": mode})


@pytest.mark.parametrize("bad_window", [0, -1, True, "5", 1.5])
def test_validate_config_rejects_bad_within_seconds(bad_window: object) -> None:
    config = {**_BASE_CONFIG, "within_seconds": bad_window}
    with pytest.raises(ConfigError) as exc_info:
        side_effect.validate_config(config)
    assert exc_info.value.field_name == "within_seconds"


def test_evaluate_reguard_fires_on_bypass() -> None:
    """Direct evaluate() call with malformed config must raise — ADR-CC-006
    contract symmetry via _shared.reguard."""
    event = _make_event(file_path="/tmp/whatever")
    bad_config = {k: v for k, v in _BASE_CONFIG.items() if k != "expected_change"}
    with pytest.raises(ConfigError):
        side_effect.evaluate(event, bad_config)


# --- evaluate — created ---------------------------------------------


def test_evaluate_created_passes_when_file_exists_within_window(
    tmp_path: Path,
) -> None:
    target = tmp_path / "produced.txt"
    session_start = time.time()
    time.sleep(0.05)
    target.write_text("x", encoding="utf-8")
    event = _make_event(file_path=str(target), session_start_epoch=session_start)
    result = side_effect.evaluate(event, _BASE_CONFIG)
    assert result.passed is True
    assert result.pass_kind == "active"


def test_evaluate_created_fails_when_file_missing(tmp_path: Path) -> None:
    target = tmp_path / "never.txt"
    event = _make_event(file_path=str(target))
    result = side_effect.evaluate(event, _BASE_CONFIG)
    assert result.passed is False
    assert "never.txt" in result.reason
    assert result.context["target_exists"] is False


def test_evaluate_created_fails_when_ctime_outside_window(
    tmp_path: Path,
) -> None:
    target = tmp_path / "stale.txt"
    target.write_text("old", encoding="utf-8")
    # session_start_ts 10 minutes in the future → ctime delta of -600s.
    # Exercises the bidirectional |delta| <= within inequality on the
    # negative side (file written BEFORE session_start).
    future = time.time() + 600
    event = _make_event(file_path=str(target), session_start_epoch=future)
    result = side_effect.evaluate(event, {**_BASE_CONFIG, "within_seconds": 5})
    assert result.passed is False
    assert "st_ctime" in result.reason


def test_evaluate_created_fails_when_session_started_long_after_ctime(
    tmp_path: Path,
) -> None:
    """Positive-side complement of the negative-delta test above.
    Session started 10 minutes AFTER ctime → delta of +600s, outside
    any plausible window. Locks the bidirectional `abs(delta) <= window`
    contract — pass-1 review flagged that the symmetric direction was
    not directly exercised by the synthetic happy path."""
    target = tmp_path / "long-before.txt"
    target.write_text("old", encoding="utf-8")
    ctime = os.stat(target).st_ctime
    past = ctime + 600  # session_start_ts well after ctime
    event = _make_event(file_path=str(target), session_start_epoch=past)
    result = side_effect.evaluate(event, {**_BASE_CONFIG, "within_seconds": 5})
    assert result.passed is False
    assert "st_ctime" in result.reason


# --- evaluate — modified ---------------------------------------------


def test_evaluate_modified_passes_when_mtime_after_session_start(
    tmp_path: Path,
) -> None:
    target = tmp_path / "edited.txt"
    session_start = time.time()
    time.sleep(0.05)
    target.write_text("edit", encoding="utf-8")
    event = _make_event(file_path=str(target), session_start_epoch=session_start)
    config = {**_BASE_CONFIG, "expected_change": "modified"}
    result = side_effect.evaluate(event, config)
    assert result.passed is True


def test_evaluate_modified_fails_when_mtime_before_session_start(
    tmp_path: Path,
) -> None:
    target = tmp_path / "older.txt"
    target.write_text("old", encoding="utf-8")
    # Force mtime well into the past.
    old_epoch = time.time() - 3600
    os.utime(target, (old_epoch, old_epoch))
    event = _make_event(file_path=str(target))
    config = {**_BASE_CONFIG, "expected_change": "modified"}
    result = side_effect.evaluate(event, config)
    assert result.passed is False
    assert "predates session_start_ts" in result.reason


# --- evaluate — deleted ----------------------------------------------


def test_evaluate_deleted_passes_when_target_absent(tmp_path: Path) -> None:
    target = tmp_path / "gone.txt"
    event = _make_event(file_path=str(target))
    config = {**_BASE_CONFIG, "expected_change": "deleted"}
    result = side_effect.evaluate(event, config)
    assert result.passed is True


def test_evaluate_deleted_fails_when_target_still_exists(tmp_path: Path) -> None:
    target = tmp_path / "stubborn.txt"
    target.write_text("here", encoding="utf-8")
    event = _make_event(file_path=str(target))
    config = {**_BASE_CONFIG, "expected_change": "deleted"}
    result = side_effect.evaluate(event, config)
    assert result.passed is False
    assert "still exists" in result.reason


# --- evaluate — args handling ----------------------------------------


def test_evaluate_blocks_when_target_arg_missing_from_event() -> None:
    """Tool fired without the named path arg → deterministic non-match,
    not a crash. The author named `target_path_from_arg` as load-bearing
    config, so its absence at evaluate-time is a real signal."""
    event = _make_event(file_path=None)
    result = side_effect.evaluate(event, _BASE_CONFIG)
    assert result.passed is False
    assert "file_path" in result.reason


def test_evaluate_blocks_when_target_arg_is_empty_string() -> None:
    event = _make_event(file_path="")
    result = side_effect.evaluate(event, _BASE_CONFIG)
    assert result.passed is False


# --- TDD-3 realistic-fixture variants --------------------------------


@pytest.mark.parametrize(
    "shape",
    [
        "within_seconds_one_boundary",
        "preexisting_file_modified_mode",
        "symlink_to_target",
    ],
)
def test_side_effect_realistic_fixture_variants(
    tmp_path: Path, shape: str
) -> None:
    """TDD-3 — three realistic edge cases beyond the synthetic happy path:

    1. ``within_seconds_one_boundary`` — file whose ctime is just
       inside the window after the ISO round-trip (millisecond
       precision drops microseconds). The synthetic happy-path test
       didn't exercise the small-window case where ISO quantisation
       can push delta over the threshold; this variant proves a
       within_seconds=2 window admits a file written ~1.5s after
       session start.
    2. ``preexisting_file_modified_mode`` — ``os.utime`` cannot
       backdate ``st_ctime`` on POSIX (ctime reflects the utime call
       itself), so the ``created``-mode pre-existing case is not
       reliably testable without monkeypatching ``os.stat``; the
       ``modified`` shape IS testable via ``utime``-backdated mtime
       and is exercised here. The bidirectional-window contract for
       ``created`` mode is the test below (the rename clarifies that
       this variant tests ``modified`` mode, not ``created``).
    3. ``symlink_to_target`` — ``os.stat`` follows symlinks by default;
       the predicate stats the resolved target. A symlink whose target
       was just created should still pass.
    """
    if shape == "within_seconds_one_boundary":
        target = tmp_path / "boundary.txt"
        target.write_text("x", encoding="utf-8")
        ctime = os.stat(target).st_ctime
        # session_start 1.5s before ctime → |delta| ≈ 1.5; within=2 window
        # admits it even after ISO ms-precision round-trip.
        event = _make_event(file_path=str(target), session_start_epoch=ctime - 1.5)
        result = side_effect.evaluate(event, {**_BASE_CONFIG, "within_seconds": 2})
        assert result.passed is True, f"boundary delta should pass: {result.reason}"
        # Direct probe: a delta of 3s (just outside window=2) must fail.
        event_out = _make_event(file_path=str(target), session_start_epoch=ctime - 3)
        result_out = side_effect.evaluate(
            event_out, {**_BASE_CONFIG, "within_seconds": 2}
        )
        assert result_out.passed is False, (
            "delta of 3s with window=2 must fail (locks inequality direction)"
        )
        return

    if shape == "preexisting_file_modified_mode":
        target = tmp_path / "ancient.txt"
        target.write_text("old", encoding="utf-8")
        # Backdate mtime well before any plausible session start.
        ancient_epoch = time.time() - 86_400  # one day ago
        os.utime(target, (ancient_epoch, ancient_epoch))
        # NOTE: on POSIX, os.utime cannot backdate st_ctime — st_ctime
        # reflects this very os.utime call. So this test exercises the
        # "ctime is recent but mtime is ancient" shape under "modified",
        # which is the load-bearing case (DR4-C15 honest limitation note).
        event = _make_event(file_path=str(target))
        config = {**_BASE_CONFIG, "expected_change": "modified"}
        result = side_effect.evaluate(event, config)
        assert result.passed is False, (
            "ancient mtime should not satisfy modified mode"
        )
        return

    if shape == "symlink_to_target":
        if sys.platform.startswith("win"):
            pytest.skip("symlinks not reliable on Windows test envs")
        real = tmp_path / "real.txt"
        link = tmp_path / "link.txt"
        session_start = time.time()
        time.sleep(0.05)
        real.write_text("hello", encoding="utf-8")
        link.symlink_to(real)
        event = _make_event(
            file_path=str(link), session_start_epoch=session_start
        )
        # Default os.stat follows the link — should pass on the real
        # target's ctime.
        result = side_effect.evaluate(event, _BASE_CONFIG)
        assert result.passed is True, (
            f"symlink to fresh target should pass: {result.reason}"
        )
        return

    raise AssertionError(f"unhandled shape {shape!r}")  # pragma: no cover


# --- M-3: exact-boundary inequality tests ----------------------------


def test_evaluate_created_near_negative_boundary_passes(
    tmp_path: Path,
) -> None:
    """M-3: lock the bidirectional <= inequality for created mode at the
    negative side. ISO ms-precision round-trip prevents exact boundary
    testing; use slightly-inside (4.99s) with window=5."""
    target = tmp_path / "neg_boundary.txt"
    target.write_text("x", encoding="utf-8")
    ctime = os.stat(target).st_ctime
    event = _make_event(
        file_path=str(target), session_start_epoch=ctime + 4.99
    )
    result = side_effect.evaluate(
        event, {**_BASE_CONFIG, "within_seconds": 5}
    )
    assert result.passed is True, (
        "delta of -4.99s with window=5 must pass (negative-side bidirectional)"
    )


def test_evaluate_modified_passes_near_upper_boundary(
    tmp_path: Path,
) -> None:
    """I-3/M-3: modified mode now enforces 0 <= delta <= within_seconds.
    Slightly-inside upper boundary (delta ≈ 4.99s, window=5) must pass."""
    target = tmp_path / "mod_near_upper.txt"
    target.write_text("x", encoding="utf-8")
    mtime = os.stat(target).st_mtime
    event = _make_event(
        file_path=str(target), session_start_epoch=mtime - 4.99
    )
    config = {**_BASE_CONFIG, "expected_change": "modified", "within_seconds": 5}
    result = side_effect.evaluate(event, config)
    assert result.passed is True, (
        "delta of +4.99s with window=5 must pass for modified"
    )


def test_evaluate_modified_fails_when_delta_exceeds_within_seconds(
    tmp_path: Path,
) -> None:
    """I-3 fix: modified mode rejects mtime more than within_seconds
    after session_start (the previously-silent upper-bound enforcement)."""
    target = tmp_path / "mod_late.txt"
    target.write_text("x", encoding="utf-8")
    mtime = os.stat(target).st_mtime
    # session start 10s before mtime; window=2 → delta=10 > 2 → fail
    event = _make_event(file_path=str(target), session_start_epoch=mtime - 10)
    config = {**_BASE_CONFIG, "expected_change": "modified", "within_seconds": 2}
    result = side_effect.evaluate(event, config)
    assert result.passed is False
    assert "exceeds within_seconds" in result.reason


# --- I-2: ISO parser edge cases --------------------------------------


def test_parse_session_start_epoch_rejects_empty_string() -> None:
    import pytest
    with pytest.raises(ValueError, match="empty"):
        side_effect._parse_session_start_epoch("")


def test_parse_session_start_epoch_preserves_non_utc_offset() -> None:
    """I-2: tz-aware ISO with explicit non-UTC offset must be converted
    via astimezone, not silently overwritten via .replace(tzinfo=utc)."""
    # 10:00 in +05:00 == 05:00 UTC == specific epoch
    plus5 = side_effect._parse_session_start_epoch("2026-01-01T10:00:00+05:00")
    utc_equivalent = side_effect._parse_session_start_epoch("2026-01-01T05:00:00Z")
    assert plus5 == utc_equivalent, (
        "+05:00 at 10:00 must epoch-equal UTC at 05:00; .replace(tzinfo) "
        "would have overwritten the offset and produced 10:00 UTC epoch"
    )


def test_parse_session_start_epoch_naive_iso_treated_as_utc() -> None:
    """Naive (no Z, no offset) is interpreted as UTC for backwards compat."""
    naive = side_effect._parse_session_start_epoch("2026-01-01T00:00:00")
    utc = side_effect._parse_session_start_epoch("2026-01-01T00:00:00Z")
    assert naive == utc


def test_parse_session_start_epoch_single_z_strip_semantics() -> None:
    """I-2: the new implementation strips at most ONE trailing Z (the
    prior rstrip stripped any run). For typical Python 3.11+ input the
    observable epoch is unchanged because fromisoformat itself accepts
    a trailing Z; this test pins the single-Z contract for posterity."""
    # Single Z parses cleanly to a UTC epoch.
    single_z = side_effect._parse_session_start_epoch("2026-01-01T00:00:00Z")
    naive = side_effect._parse_session_start_epoch("2026-01-01T00:00:00")
    assert single_z == naive
