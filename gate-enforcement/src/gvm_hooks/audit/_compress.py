"""Detached background compressor for rotated audit-log archives — P3-C04.

Per observability ADR-OB-005 part (3). Invoked as a detached subprocess:

    python -m gvm_hooks.audit._compress <archive_path>

Reads `hook-audit-<ts>.jsonl`, writes `hook-audit-<ts>.jsonl.gz` via
`gzip.open(..., 'wb', compresslevel=6)`, fsync, then `os.unlink` the
uncompressed source. If this process crashes between rename and unlink,
the uncompressed `.jsonl` archive remains on disk alongside any
`.jsonl.gz` siblings — no data loss, runtime unaffected. The archive-
inspection CLI (`gvm-hooks audit archives list`) is owned by P6-C06
per the impl guide; operators can `ls` the audit directory in the
interim.

Stdlib only (GE-N3); single file copy via streaming chunked read so a
multi-100 MB archive does not require a 100 MB buffer.
"""

from __future__ import annotations

import gzip
import os
import sys
from pathlib import Path

# 1 MiB chunks — large enough to amortise syscall overhead, small enough
# to keep peak RSS bounded.
_CHUNK_BYTES: int = 1024 * 1024


def main(argv: list[str]) -> int:
    """Compress one archive. Returns process exit code (0 on success).

    Loud failure on missing source — operator-visible bug, not silent
    skip. Caller (the detached spawn) discards exit code; the loud path
    is for direct invocation during operator debugging."""
    if len(argv) != 1:
        sys.stderr.write(
            f"gvm-hooks._compress: expected exactly one archive path, "
            f"got {len(argv)}: {argv!r}\n"
        )
        return 2

    archive_path = Path(argv[0])
    if not archive_path.is_file():
        raise FileNotFoundError(f"archive not found: {archive_path}")

    gz_path = archive_path.with_suffix(archive_path.suffix + ".gz")

    with (
        open(archive_path, "rb") as src,
        gzip.open(gz_path, "wb", compresslevel=6) as dst,
    ):
        while True:
            chunk = src.read(_CHUNK_BYTES)
            if not chunk:
                break
            dst.write(chunk)
    # Reopen the closed `.gz` by path to fsync — avoids reaching into
    # `gzip.GzipFile.fileobj` which is a CPython implementation detail
    # not part of the documented `gzip` API. The `with` block above
    # closes both file handles, flushing gzip's internal buffer. We
    # then reopen the compressed file read-only just to acquire an
    # fd we can fsync — durability before unlink (Kleppmann DDIA).
    with open(gz_path, "rb") as fsync_handle:
        os.fsync(fsync_handle.fileno())

    os.unlink(archive_path)
    return 0


if __name__ == "__main__":  # pragma: no cover — exercised via subprocess in tests
    sys.exit(main(sys.argv[1:]))
