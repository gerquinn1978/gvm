"""Tests for P3-C04 audit-log compressor entry point.

Covers observability ADR-OB-005 part (3): the detached subprocess that
gzips a rotated archive and unlinks the source. Direct invocation via
the module's `main(argv)` function — the subprocess shape is exercised
indirectly through `test_rotate.py::test_maybe_rotate_spawns_compressor_with_archive_path`.
"""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from gvm_hooks.audit import _compress


def test_compress_main_writes_gz_then_unlinks_source(tmp_path: Path) -> None:
    archive = tmp_path / "hook-audit-20260515-100000.jsonl"
    payload = (
        "\n".join(
            f'{{"v":1,"ts":"2026-05-15T10:00:0{i}.000Z","outcome":"pass"}}'
            for i in range(10)
        )
        + "\n"
    )
    archive.write_text(payload, encoding="utf-8")

    rc = _compress.main([str(archive)])

    assert rc == 0
    assert not archive.exists()
    gz_path = archive.with_suffix(archive.suffix + ".gz")
    assert gz_path.exists()
    with gzip.open(gz_path, "rt", encoding="utf-8") as f:
        assert f.read() == payload


def test_compress_main_handles_empty_file(tmp_path: Path) -> None:
    """A 0-byte archive is a legitimate corner case — the rotation could
    fire on an exactly-empty pre-existing file in a contrived test setup.
    Compressor must not raise."""
    archive = tmp_path / "hook-audit-20260515-100000.jsonl"
    archive.write_bytes(b"")
    rc = _compress.main([str(archive)])
    assert rc == 0
    assert not archive.exists()
    gz_path = archive.with_suffix(archive.suffix + ".gz")
    assert gz_path.exists()
    with gzip.open(gz_path, "rb") as f:
        assert f.read() == b""


def test_compress_main_missing_source_raises_filenotfound(tmp_path: Path) -> None:
    """Loud failure on missing source — operator-visible bug, not silent
    skip (McConnell: defensive programming at the entry-point boundary)."""
    missing = tmp_path / "does-not-exist.jsonl"
    with pytest.raises(FileNotFoundError):
        _compress.main([str(missing)])


def test_compress_main_rejects_wrong_argv_count(tmp_path: Path) -> None:
    """argv-shape guard — exit code 2 mirrors POSIX usage-error convention."""
    assert _compress.main([]) == 2
    assert _compress.main(["a", "b"]) == 2
