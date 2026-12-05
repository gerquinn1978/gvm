"""Unit tests for `outside_roots` — first-seen-cwd-root warning helpers.

P2-C06. Pure helpers + thin orchestrator delegating to
`registry.mark_outside_root`. No I/O of its own except the delegated
registry call. TDD-1 exempted: internal helper, no user-facing surface.
"""

from __future__ import annotations

from pathlib import Path, PureWindowsPath

import pytest

from gvm_hooks.outside_roots import (
    compute_cwd_root,
    format_first_seen_warning,
    maybe_warn_first_seen,
)
from gvm_hooks.registry import load_registry


# --- compute_cwd_root ----------------------------------------------------


def test_canonical_5_segment_path_truncates_to_first_three():
    assert compute_cwd_root(Path("/Users/x/foo/bar/baz")) == "/Users/x/foo"


def test_exactly_three_non_root_segments_returns_unchanged():
    assert compute_cwd_root(Path("/Users/x/foo")) == "/Users/x/foo"


def test_two_segments_returns_full_path_unchanged():
    assert compute_cwd_root(Path("/Users/x")) == "/Users/x"


def test_one_segment_returns_full_path_unchanged():
    assert compute_cwd_root(Path("/Users")) == "/Users"


def test_root_only_returns_root():
    assert compute_cwd_root(Path("/")) == "/"


def test_very_long_path_truncates_to_first_three():
    deep = Path("/Users/x/proj/a/b/c/d/e/f/g/h/i/j/k/l/m/n")
    assert compute_cwd_root(deep) == "/Users/x/proj"


def test_unicode_segment_preserved():
    assert (
        compute_cwd_root(Path("/Users/プロジェクト/foo/bar"))
        == "/Users/プロジェクト/foo"
    )


def test_trailing_slash_equivalent_to_no_trailing_slash():
    # Path normalises trailing slashes.
    assert compute_cwd_root(Path("/Users/x/foo/bar/")) == "/Users/x/foo"


def test_relative_path_raises_value_error():
    with pytest.raises(ValueError, match="absolute"):
        compute_cwd_root(Path("Users/x/foo"))


def test_relative_dot_path_raises_value_error():
    with pytest.raises(ValueError, match="absolute"):
        compute_cwd_root(Path("./foo/bar"))


def test_windows_path_truncates_with_drive_anchor():
    # Three-OS support per ADR-CC-004: ensure Windows-flavoured input
    # round-trips with the drive anchor preserved and Windows
    # separators, even when the test runs on POSIX.
    win = PureWindowsPath("C:/Users/x/foo/bar/baz")
    result = compute_cwd_root(win)
    assert result == "C:\\Users\\x\\foo"


# --- format_first_seen_warning -------------------------------------------


def test_format_first_seen_warning_exact_text():
    msg = format_first_seen_warning("/Users/x/foo")
    assert msg == (
        "gvm-hooks: cwd /Users/x/foo is outside enabled_roots; "
        "framework not enforcing here. Run "
        "`python -m gvm_hooks enable /Users/x/foo` if this was unintentional."
    )


def test_format_first_seen_warning_contains_cwd_path_and_enable_literal():
    # TC-GE-N10-02 acceptance shape.
    msg = format_first_seen_warning("/Users/x/new-project")
    assert "/Users/x/new-project" in msg
    assert "gvm_hooks enable" in msg


# --- maybe_warn_first_seen -----------------------------------------------


def test_first_call_returns_warning_string_and_persists_root(tmp_path):
    reg = tmp_path / "registry.json"
    cwd = Path("/Users/x/proj/sub/dir")
    result = maybe_warn_first_seen(reg, cwd=cwd)
    assert result == format_first_seen_warning("/Users/x/proj")
    persisted = load_registry(reg)
    assert "/Users/x/proj" in persisted.seen_outside_roots


def test_second_call_same_cwd_returns_none(tmp_path):
    reg = tmp_path / "registry.json"
    cwd = Path("/Users/x/proj/sub/dir")
    first = maybe_warn_first_seen(reg, cwd=cwd)
    assert first is not None
    second = maybe_warn_first_seen(reg, cwd=cwd)
    assert second is None
    persisted = load_registry(reg)
    assert persisted.seen_outside_roots.count("/Users/x/proj") == 1


def test_distinct_cwd_roots_both_warn(tmp_path):
    reg = tmp_path / "registry.json"
    a = maybe_warn_first_seen(reg, cwd=Path("/Users/x/proj-a/sub"))
    b = maybe_warn_first_seen(reg, cwd=Path("/Users/x/proj-b/sub"))
    assert a is not None
    assert b is not None
    persisted = load_registry(reg)
    assert "/Users/x/proj-a" in persisted.seen_outside_roots
    assert "/Users/x/proj-b" in persisted.seen_outside_roots


def test_unicode_cwd_root_round_trips(tmp_path):
    reg = tmp_path / "registry.json"
    cwd = Path("/Users/プロジェクト/work/sub")
    result = maybe_warn_first_seen(reg, cwd=cwd)
    assert result is not None
    assert "/Users/プロジェクト/work" in result
    persisted = load_registry(reg)
    assert "/Users/プロジェクト/work" in persisted.seen_outside_roots


def test_relative_cwd_propagates_value_error(tmp_path):
    reg = tmp_path / "registry.json"
    with pytest.raises(ValueError, match="absolute"):
        maybe_warn_first_seen(reg, cwd=Path("relative/path"))
