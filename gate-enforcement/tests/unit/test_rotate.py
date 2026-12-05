"""Tests for P3-C04 audit-log rotation.

Covers observability ADR-OB-005 step-for-step:
size-threshold trigger, synchronous rename + create-fresh,
detached compressor spawn, best-effort spawn-failure handling.

TDD-2 boundary mocks: `_platform.spawn_detached` (external process boundary).
All happy-path tests use real filesystem via `tmp_path`.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from gvm_hooks.audit import rotate
from gvm_hooks.audit.rotate import AUDIT_ROTATE_THRESHOLD_BYTES, maybe_rotate


_ARCHIVE_NAME_RE = re.compile(r"^hook-audit-\d{8}-\d{6}\.jsonl$")


def _make_file(path: Path, size_bytes: int) -> None:
    """Create `path` containing exactly `size_bytes` of zero-bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size_bytes)


# --- Constant ---------------------------------------------------------


def test_audit_rotate_threshold_constant_matches_spec() -> None:
    """DR spec-drift pin. ADR-OB-005 part (1) names the exact value."""
    assert AUDIT_ROTATE_THRESHOLD_BYTES == 100 * 1024 * 1024


# --- No-op path -------------------------------------------------------


def test_maybe_rotate_under_threshold_is_noop(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES - 1)
    with patch.object(rotate, "_spawn_compressor") as spawn:
        rotated = maybe_rotate(audit_path)
    assert rotated is False
    assert audit_path.exists()
    assert audit_path.stat().st_size == AUDIT_ROTATE_THRESHOLD_BYTES - 1
    spawn.assert_not_called()
    # No sibling archive created.
    siblings = [p for p in tmp_path.iterdir() if p != audit_path]
    assert siblings == []


def test_maybe_rotate_missing_file_returns_false(tmp_path: Path) -> None:
    """First-ever write: file does not yet exist. No rotation, no raise."""
    audit_path = tmp_path / "hook-audit.jsonl"
    assert not audit_path.exists()
    assert maybe_rotate(audit_path) is False


# --- Trigger path -----------------------------------------------------


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX rename-strategy path; Windows copy-truncate is covered by test_windows_portability.py",
)
def test_maybe_rotate_at_threshold_renames_with_iso_timestamp(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES)
    with patch.object(rotate, "_spawn_compressor"):
        rotated = maybe_rotate(audit_path)
    assert rotated is True
    # Fresh empty file at the original path.
    assert audit_path.exists()
    assert audit_path.stat().st_size == 0
    # Exactly one archive sibling with the spec-mandated name shape.
    archives = sorted(p for p in tmp_path.iterdir() if p != audit_path)
    assert len(archives) == 1
    assert _ARCHIVE_NAME_RE.match(archives[0].name), archives[0].name
    assert archives[0].stat().st_size == AUDIT_ROTATE_THRESHOLD_BYTES


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX rename-strategy path; Windows copy-truncate is covered by test_windows_portability.py",
)
def test_maybe_rotate_above_threshold_renames(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES + 1)
    with patch.object(rotate, "_spawn_compressor"):
        assert maybe_rotate(audit_path) is True
    assert audit_path.stat().st_size == 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode only")
def test_maybe_rotate_creates_fresh_file_with_mode_0600(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES)
    with patch.object(rotate, "_spawn_compressor"):
        maybe_rotate(audit_path)
    mode = audit_path.stat().st_mode & 0o777
    assert mode == 0o600, oct(mode)


# --- Compressor spawn -------------------------------------------------


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX rename-strategy path; Windows copy-truncate is covered by test_windows_portability.py",
)
def test_maybe_rotate_spawns_compressor_with_archive_path(tmp_path: Path) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES)
    with patch("gvm_hooks._platform.spawn_detached") as spawn:
        maybe_rotate(audit_path)
    spawn.assert_called_once()
    argv = spawn.call_args.args[0]
    assert argv[0] == sys.executable
    assert argv[1] == "-m"
    assert argv[2] == "gvm_hooks.audit._compress"
    # The archive path is the rotated sibling, not the live audit_path.
    spawned_path = Path(argv[3])
    assert spawned_path.parent == tmp_path
    assert _ARCHIVE_NAME_RE.match(spawned_path.name), spawned_path.name


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX rename-strategy path; Windows copy-truncate is covered by test_windows_portability.py",
)
def test_maybe_rotate_resolves_archive_name_collision(tmp_path: Path) -> None:
    """Same-wall-second double rotation must not clobber a prior archive.
    Pre-create an archive with today's timestamp; the rotation helper
    must pick a unique suffixed name (`-1`, `-2`, ...) rather than rely
    on `os.rename` which silently overwrites on POSIX same-fs."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES)

    # Pre-create archives that match every timestamp the helper might
    # pick within the test window. Forcing the timestamp via patching
    # is cleaner than guessing wall-clock.
    fixed_ts = "20260515-120000"
    pre_existing = tmp_path / f"hook-audit-{fixed_ts}.jsonl"
    pre_existing.write_bytes(b"pre-existing archive content")
    pre_existing_size = pre_existing.stat().st_size

    class _FixedDatetime:
        @staticmethod
        def now(tz: object) -> object:
            class _D:
                @staticmethod
                def strftime(_fmt: str) -> str:
                    return fixed_ts

            return _D()

    with (
        patch.object(rotate._dt, "datetime", _FixedDatetime),
        patch.object(rotate, "_spawn_compressor"),
    ):
        assert maybe_rotate(audit_path) is True

    # Pre-existing archive is INTACT (not overwritten).
    assert pre_existing.exists()
    assert pre_existing.stat().st_size == pre_existing_size
    assert pre_existing.read_bytes() == b"pre-existing archive content"
    # Suffixed archive carries the rotated content.
    suffixed = tmp_path / f"hook-audit-{fixed_ts}-1.jsonl"
    assert suffixed.exists()
    assert suffixed.stat().st_size == AUDIT_ROTATE_THRESHOLD_BYTES


def test_resolve_archive_path_raises_on_cap_exhaustion(tmp_path: Path) -> None:
    """P3-C06 R11 C-3 + C-7 regression guard. When every name in the
    bounded collision-search range is taken, `_resolve_archive_path`
    MUST raise `AuditCorruptError(failing_check='archive-name-collision')`
    rather than loop forever. Pre-create the base + every suffix up to
    the cap and verify the typed raise."""
    from gvm_hooks.errors import AuditCorruptError
    from gvm_hooks.audit.rotate import (
        _ARCHIVE_NAME_COLLISION_CAP,
        _resolve_archive_path,
    )

    timestamp = "20260515-120000"
    base = tmp_path / f"hook-audit-{timestamp}.jsonl"
    base.write_bytes(b"base")
    for suffix in range(1, _ARCHIVE_NAME_COLLISION_CAP + 1):
        (tmp_path / f"hook-audit-{timestamp}-{suffix}.jsonl").write_bytes(b"x")

    with pytest.raises(AuditCorruptError) as excinfo:
        _resolve_archive_path(tmp_path, timestamp)
    assert excinfo.value.failing_check == "archive-name-collision"


def test_resolve_archive_path_handles_two_collisions(tmp_path: Path) -> None:
    """P3-C06 R11 C-7: extend collision coverage past the single-collision
    case. Pre-create base + -1 suffix; the helper must pick -2."""
    from gvm_hooks.audit.rotate import _resolve_archive_path

    timestamp = "20260515-120000"
    (tmp_path / f"hook-audit-{timestamp}.jsonl").write_bytes(b"base")
    (tmp_path / f"hook-audit-{timestamp}-1.jsonl").write_bytes(b"suffix-1")

    resolved = _resolve_archive_path(tmp_path, timestamp)
    assert resolved == tmp_path / f"hook-audit-{timestamp}-2.jsonl"


@pytest.mark.parametrize(
    "spawn_exception",
    [
        OSError("simulated resource limit"),
        ValueError("embedded NUL in argv"),
        subprocess.SubprocessError("simulated subprocess failure"),
    ],
    ids=["OSError", "ValueError", "SubprocessError"],
)
@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX rename-strategy path; Windows copy-truncate is covered by test_windows_portability.py",
)
def test_maybe_rotate_swallows_spawn_failure_with_stderr_warning(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    spawn_exception: BaseException,
) -> None:
    """Nygard best-effort decoupled process: rotation success must not
    be perturbed by compression spawn failure. Per the widened
    `except (OSError, ValueError, SubprocessError)` in `_spawn_compressor`
    (McConnell — narrow the failure-mode set deliberately), every spawn
    failure mode degrades to the same single-line stderr warning.
    A regression that narrows the catch would let one of these escape
    into `append()`'s declared raise surface (AuditCorruptError /
    AuditLockError), breaking the spec contract."""
    audit_path = tmp_path / "hook-audit.jsonl"
    _make_file(audit_path, AUDIT_ROTATE_THRESHOLD_BYTES)
    with patch(
        "gvm_hooks._platform.spawn_detached",
        side_effect=spawn_exception,
    ):
        # No raise — the contract is that rotation still succeeds.
        assert maybe_rotate(audit_path) is True
    captured = capsys.readouterr()
    assert (
        "gvm-hooks: rotation completed but background compress failed" in captured.err
    )
    assert str(spawn_exception) in captured.err
    # Single-line: exactly one newline-terminated record.
    assert captured.err.count("\n") == 1
    # Rotation itself completed: fresh empty file + archive sibling.
    assert audit_path.stat().st_size == 0
    archives = [p for p in tmp_path.iterdir() if p != audit_path]
    assert len(archives) == 1
