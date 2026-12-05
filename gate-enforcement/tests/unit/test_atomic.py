"""P9-C03 unit tests for `gvm_hooks._atomic.atomic_write_bytes`.

The shared primitive extracts the lock-write-fsync-rename-fsyncdir durability
recipe from `registry._atomic_write` and `__main__._atomic_write_text`
(Kleppmann *DDIA* Ch. 7). Both call-site wrappers retain their existing
test coverage (`test_registry.py`, `test_main.py`); this file tests the
primitive directly, covering durability-contract guarantees that hold
regardless of which wrapper serialised the input.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks._atomic import atomic_write_bytes


# --- Happy path -----------------------------------------------------------


def test_atomic_write_bytes_writes_body_at_target_path(tmp_path: Path) -> None:
    target = tmp_path / "doc.json"
    body = b'{"k": "v"}'
    atomic_write_bytes(target, body)
    assert target.read_bytes() == body


def test_atomic_write_bytes_uses_specified_mode(tmp_path: Path) -> None:
    target = tmp_path / "secret.toml"
    atomic_write_bytes(target, b"x = 1\n", mode=0o600)
    actual = stat.S_IMODE(target.stat().st_mode)
    # The umask may strip group/world bits but cannot ADD any beyond 0o600.
    assert actual & ~0o600 == 0, f"unexpected mode bits set: {oct(actual)}"


def test_atomic_write_bytes_default_mode_is_0o600(tmp_path: Path) -> None:
    target = tmp_path / "default.bin"
    atomic_write_bytes(target, b"\x00\x01\x02")
    actual = stat.S_IMODE(target.stat().st_mode)
    assert actual & ~0o600 == 0


def test_atomic_write_bytes_overwrites_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "existing.json"
    target.write_bytes(b"OLD")
    atomic_write_bytes(target, b"NEW")
    assert target.read_bytes() == b"NEW"


def test_atomic_write_bytes_no_tmp_left_on_success(tmp_path: Path) -> None:
    target = tmp_path / "doc.json"
    atomic_write_bytes(target, b"{}")
    tmp = target.with_suffix(target.suffix + ".tmp")
    assert not tmp.exists()


# --- Failure path: tmp file cleaned up on write failure ------------------


def test_atomic_write_bytes_cleans_tmp_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "doc.json"
    real_write = os.write

    def _boom_write(fd: int, data: bytes) -> int:
        raise OSError("simulated write failure")

    monkeypatch.setattr(os, "write", _boom_write)
    with pytest.raises(OSError, match="simulated write failure"):
        atomic_write_bytes(target, b"body")

    monkeypatch.setattr(os, "write", real_write)
    tmp = target.with_suffix(target.suffix + ".tmp")
    assert not tmp.exists(), "tmp file must be cleaned up on write failure"
    assert not target.exists(), "target must NOT exist when write never completed"


# --- Durability contract: file fsync + directory fsync -------------------


def test_atomic_write_bytes_fsyncs_both_file_and_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kleppmann DDIA Ch. 7: rename is not durable until the directory entry
    is flushed. Verify at least two distinct fds are fsynced — one for the
    file body, one for the parent directory."""
    fsynced_fds: list[int] = []
    real_fsync = os.fsync

    def _record_fsync(fd: int) -> None:
        fsynced_fds.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", _record_fsync)
    target = tmp_path / "doc.json"
    atomic_write_bytes(target, b"body")
    assert len(fsynced_fds) >= 2, (
        f"expected file fsync + dir fsync; got {len(fsynced_fds)} fsync calls"
    )


def test_atomic_write_bytes_file_retained_when_dir_open_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """R10 C-1 (Kleppmann): if `os.open(path.parent)` raises AFTER
    `os.replace` has committed, the file MUST be retained at `path` (the
    rename succeeded) and the dir-fsync failure must be swallowed with a
    stderr warning. Re-raising would mislead callers into retrying a
    write that already succeeded."""
    target = tmp_path / "out.json"
    real_open = os.open
    call_count = {"n": 0}

    def _flaky_open(path: Any, flags: int, mode: int = 0o777) -> int:
        call_count["n"] += 1
        # Call 1: tmp-file open (must succeed). Call 2: dir open (fail).
        if call_count["n"] == 2:
            raise OSError("simulated dir-open failure")
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", _flaky_open)
    # MUST NOT raise — dir-fsync failure is best-effort post-rename.
    atomic_write_bytes(target, b"committed body")
    # File is retained at the target path.
    monkeypatch.setattr(os, "open", real_open)
    assert target.read_bytes() == b"committed body"
    # Warning surfaced on stderr.
    captured = capsys.readouterr()
    assert "dir fsync failed" in captured.err
    assert "rename committed" in captured.err


def test_atomic_write_bytes_file_retained_when_dir_fsync_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """R10 C-1 companion: if `os.fsync(dir_fd)` raises AFTER `os.replace`
    has committed, the file MUST be retained at `path` and the failure
    must be swallowed with a stderr warning."""
    target = tmp_path / "out.json"
    real_fsync = os.fsync
    call_count = {"n": 0}

    def _flaky_fsync(fd: int) -> None:
        call_count["n"] += 1
        # Call 1: file fsync (must succeed). Call 2: dir fsync (fail).
        if call_count["n"] == 2:
            raise OSError("simulated dir-fsync failure")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", _flaky_fsync)
    atomic_write_bytes(target, b"committed body")
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert target.read_bytes() == b"committed body"
    captured = capsys.readouterr()
    assert "dir fsync failed" in captured.err
    assert "rename committed" in captured.err


def test_atomic_write_bytes_rename_is_atomic_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The primitive uses `os.replace` (atomic on POSIX, atomic-on-Windows
    for the destination-already-exists case). Verify by recording the call."""
    target = tmp_path / "doc.json"
    replace_calls: list[tuple[Any, Any]] = []
    real_replace = os.replace

    def _record_replace(src: Any, dst: Any) -> None:
        replace_calls.append((src, dst))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _record_replace)
    atomic_write_bytes(target, b"body")
    assert len(replace_calls) == 1
    src, dst = replace_calls[0]
    assert Path(str(dst)) == target
    assert str(src).endswith(".tmp")
