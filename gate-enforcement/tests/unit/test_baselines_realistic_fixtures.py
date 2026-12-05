"""TDD-3 realistic-fixture variant for `gvm_hooks.baselines` — P7-C05.

Per `/gvm-build` SKILL.md § TDD-3 catalogue, this chunk's domain is
**parsing / filesystem-boundary**. Synthetic happy-path tests live in
`test_baselines.py`; this file holds the shapes the engineer's mental
model does NOT anticipate.

Every test exercises ONE shape. The realistic-fixture-not-applicable
exemption does NOT apply — filesystem boundary is a known-edge-shape
domain (TDD-3 catalogue row #4 + #1).
"""

from __future__ import annotations

import hashlib
import sys
import unicodedata
from pathlib import Path

import pytest

from gvm_hooks.baselines import (
    capture,
    normalise_artefact_path,
    read,
)


def _project(tmp_path: Path) -> Path:
    p = tmp_path / "project"
    p.mkdir(exist_ok=True)
    return p


# ---------------------------------------------------------------------------
# Unicode + special-character filenames
# ---------------------------------------------------------------------------


def test_unicode_filename_nfc_round_trips(tmp_path):
    project = _project(tmp_path)
    # NFC form of "café" — the precomposed é (U+00E9).
    name = unicodedata.normalize("NFC", "café.md")
    (project / name).write_text("x\n", encoding="utf-8")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=[name],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    entry = bf.baselines[normalise_artefact_path(name)]
    assert entry.existed is True
    assert entry.line_count == 1


def test_filename_with_whitespace_and_parens(tmp_path):
    project = _project(tmp_path)
    name = "my file (v1).md"
    (project / name).write_text("a\nb\n", encoding="utf-8")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=[name],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines[name].existed is True
    assert bf.baselines[name].line_count == 2


def test_long_filename_near_posix_namemax(tmp_path):
    """255-byte filenames are the typical POSIX `PC_NAME_MAX` limit."""
    project = _project(tmp_path)
    stem = "x" * 240  # leave 4 bytes for ".md"
    name = f"{stem}.md"
    (project / name).write_text("ok\n", encoding="utf-8")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=[name],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines[name].existed is True


# ---------------------------------------------------------------------------
# File-content edge shapes
# ---------------------------------------------------------------------------


def test_zero_byte_file_records_zero_lines(tmp_path):
    project = _project(tmp_path)
    (project / "empty.md").write_bytes(b"")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["empty.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    entry = bf.baselines["empty.md"]
    assert entry.existed is True
    assert entry.line_count == 0
    assert entry.file_hash == hashlib.sha256(b"").hexdigest()


def test_file_without_trailing_newline_counts_physical_lines(tmp_path):
    """No-trailing-newline file: `b"a\\nb"` is 2 physical lines, not 1.

    Documented choice: count = number of `\\n` bytes + (1 if last byte != \\n
    and file non-empty else 0). Matches the principle 'each text line is one
    BaselineState count' — `wc -l` would say 1, but tail-check assertions
    about line-count want the count of lines a human would see.
    """
    project = _project(tmp_path)
    (project / "x.md").write_bytes(b"a\nb")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines["x.md"].line_count == 2


def test_file_with_only_newlines_counts_correctly(tmp_path):
    project = _project(tmp_path)
    (project / "x.md").write_bytes(b"\n\n\n")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines["x.md"].line_count == 3


def test_file_with_long_line_no_chunked_read_oom(tmp_path):
    """Single 1 MiB line — must not OOM, must not hang."""
    project = _project(tmp_path)
    body = b"x" * (1024 * 1024) + b"\n"
    (project / "x.md").write_bytes(body)

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines["x.md"].line_count == 1
    assert bf.baselines["x.md"].file_hash == hashlib.sha256(body).hexdigest()


def test_file_with_non_utf8_bytes_hashes_raw_bytes(tmp_path):
    """Latin-1 0xE9 mid-file: line counting works on bytes, hash on raw bytes."""
    project = _project(tmp_path)
    body = b"caf\xe9\n"
    (project / "x.md").write_bytes(body)

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    entry = bf.baselines["x.md"]
    assert entry.existed is True
    assert entry.line_count == 1
    assert entry.file_hash == hashlib.sha256(body).hexdigest()


# ---------------------------------------------------------------------------
# Symlink / non-regular-file edges
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="symlink semantics differ on Windows; skip"
)
def test_broken_symlink_recorded_as_existed_false(tmp_path):
    """Broken symlink: `os.lstat` succeeds but `read_bytes` raises FileNotFoundError.

    Documented choice: record as `existed=False` — the artefact is not
    *usable* even if the symlink itself exists. Matches the spec sentinel
    semantics: existed=False means 'no line_count / hash recordable'.
    """
    project = _project(tmp_path)
    link = project / "link.md"
    link.symlink_to(project / "does-not-exist.md")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["link.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    entry = bf.baselines["link.md"]
    assert entry.existed is False
    assert entry.line_count is None
    assert entry.file_hash is None


# ---------------------------------------------------------------------------
# Glob shapes the synthetic test doesn't cover
# ---------------------------------------------------------------------------


def test_glob_recursive_double_star_matches_nested(tmp_path):
    project = _project(tmp_path)
    (project / "a/b/c").mkdir(parents=True)
    (project / "a/x.md").write_text("1\n", encoding="utf-8")
    (project / "a/b/y.md").write_text("2\n2\n", encoding="utf-8")
    (project / "a/b/c/z.md").write_text("3\n3\n3\n", encoding="utf-8")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["**/*.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert "a/x.md" in bf.baselines
    assert "a/b/y.md" in bf.baselines
    assert "a/b/c/z.md" in bf.baselines
    assert bf.baselines["a/b/c/z.md"].line_count == 3


def test_glob_character_class_matches(tmp_path):
    project = _project(tmp_path)
    (project / "a.md").write_text("a\n", encoding="utf-8")
    (project / "b.md").write_text("b\n", encoding="utf-8")
    (project / "c.md").write_text("c\n", encoding="utf-8")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["[ab].md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert "a.md" in bf.baselines
    assert "b.md" in bf.baselines
    assert "c.md" not in bf.baselines


def test_absolute_path_normalised_to_posix_relative(tmp_path):
    """Spec DR5-I9: absolute paths MUST NOT be used as keys.

    Caller passes an absolute artefact path; writer normalises against
    `project_root` and inserts the POSIX-form relative key. Same artefact
    must hash identically regardless of cwd absolutisation.
    """
    project = _project(tmp_path)
    (project / "docs").mkdir()
    (project / "docs/note.md").write_text("a\n", encoding="utf-8")
    abs_artefact = str(project / "docs/note.md")

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=[abs_artefact],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert "docs/note.md" in bf.baselines
    assert abs_artefact not in bf.baselines


# ---------------------------------------------------------------------------
# read corruption — fail-loud
# ---------------------------------------------------------------------------


def test_read_raises_typed_corrupt_error_on_malformed_json(tmp_path):
    """Read is NOT fail-open on schema corruption (fail-fast per
    ADR-RT-010). Pass-2 I-1 fix: malformed JSON wraps to the typed
    `BaselineFileCorruptError` so a dispatcher's single
    `except BaselineFileCorruptError` catch handles both schema-shape
    AND malformed-JSON corruption (Brooks parallel-site consistency with
    `registry.py:131`)."""
    from gvm_hooks.errors import BaselineFileCorruptError

    bdir = tmp_path / "b"
    bdir.mkdir()
    (bdir / "s-t.json").write_text("not json", encoding="utf-8")

    with pytest.raises(BaselineFileCorruptError, match="malformed JSON"):
        read(skill_id="s", session_id="t", baselines_dir=bdir)


def test_read_raises_typed_corrupt_error_on_invalid_utf8(tmp_path):
    """Pass-3 I-1: tampered baseline file with invalid UTF-8 bytes wraps
    to `BaselineFileCorruptError` matching the three-layered tampering
    defence in `registry.py`, `config.py`, `manifest.py` (BOM-strip,
    UnicodeDecodeError wrap, JSONDecodeError wrap). Without this, a
    dispatcher's `except BaselineFileCorruptError` catch leaks bare
    `UnicodeDecodeError` through the typed-exception barricade."""
    from gvm_hooks.errors import BaselineFileCorruptError

    bdir = tmp_path / "b"
    bdir.mkdir()
    # 0xFF/0xFE are invalid as UTF-8 lead bytes.
    (bdir / "s-t.json").write_bytes(b"\xff\xfeinvalid")

    with pytest.raises(BaselineFileCorruptError, match="UTF-8"):
        read(skill_id="s", session_id="t", baselines_dir=bdir)


def test_read_strips_utf8_bom_if_present(tmp_path):
    """Pass-3 I-1 mirror: BOM-prefixed valid JSON round-trips through
    `read` (defensive BOM-strip matches registry/config/manifest)."""
    bdir = tmp_path / "b"
    bdir.mkdir()
    body = b'\xef\xbb\xbf{"session_id":"s","skill_id":"sk","captured_at":"t","baselines":{}}'
    (bdir / "s-t.json").write_bytes(body)

    bf = read(skill_id="s", session_id="t", baselines_dir=bdir)
    assert bf is not None
    assert bf.session_id == "s"
    assert bf.baselines == {}


def test_file_with_crlf_line_endings_counts_correctly(tmp_path):
    """Pass-1 M-5 (TDD-3 catalogue parsing): Windows-style CRLF endings
    must count correctly. `count(\\n)` already handles CRLF (the \\n is
    counted; \\r alone is NOT a terminator per documented choice)."""
    project = _project(tmp_path)
    body = b"line1\r\nline2\r\n"
    (project / "x.md").write_bytes(body)

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines["x.md"].line_count == 2
    assert bf.baselines["x.md"].file_hash == hashlib.sha256(body).hexdigest()


def test_classic_mac_cr_only_file_counts_as_one_line(tmp_path):
    """Pass-1 M-5: classic-Mac CR-only line endings (`\\r` alone) are
    documented as NOT a line terminator — a `\\r\\r\\r` file counts as
    one line per the formula. Edge-case but documented."""
    project = _project(tmp_path)
    body = b"\r\r\r"
    (project / "x.md").write_bytes(body)

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=tmp_path / "b",
    )

    assert bf.baselines["x.md"].line_count == 1
