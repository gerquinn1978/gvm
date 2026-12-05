"""Unit coverage for `gvm_hooks.baselines` — P7-C05 (Slice I foundation).

Covers cross-skill-contracts ADR-CS-002b: session-baseline capture / read /
cleanup. Wire format BaselineFile + BaselineState per §5.1. Path
normalisation per DR5-I9 / DR6-C9. Glob expansion with zero-match sentinel
per §5.1 glob-expansion rule.

TDD-2 compliance: no mocks. Real filesystem on `tmp_path`; `_atomic.atomic_write_bytes`
is internal (not an external boundary).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import stat
import sys
from pathlib import Path

import pytest

from gvm_hooks._paths import default_baselines_dir
from gvm_hooks.baselines import (
    BaselineFile,
    BaselineState,
    capture,
    cleanup,
    is_baseline_capture_trigger,
    normalise_artefact_path,
    read,
)
from gvm_hooks.errors import BaselineFileCorruptError


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def test_baseline_state_is_frozen_dataclass():
    """Pass-1 M-2: catch FrozenInstanceError specifically — bare
    `Exception` would mask a future regression where `frozen=True` is
    dropped and a different exception (e.g. AttributeError) replaces it."""
    state = BaselineState(existed=True, line_count=10, file_hash="deadbeef")
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.existed = False  # type: ignore[misc]


def test_baseline_file_is_frozen_dataclass():
    """Pass-1 M-2: catch FrozenInstanceError specifically (see above)."""
    bf = BaselineFile(
        session_id="sess-1",
        skill_id="skill-a",
        captured_at="2026-05-25T00:00:00.000Z",
        baselines={},
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        bf.session_id = "other"  # type: ignore[misc]


def test_baseline_state_existed_false_has_none_fields():
    """Spec §5.1: when `existed=False`, `line_count` and `file_hash` MUST be `None`."""
    state = BaselineState(existed=False, line_count=None, file_hash=None)
    assert state.existed is False
    assert state.line_count is None
    assert state.file_hash is None


# ---------------------------------------------------------------------------
# default_baselines_dir
# ---------------------------------------------------------------------------


def test_default_baselines_dir_uses_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("GVM_BASELINES_DIR", str(tmp_path / "custom"))
    assert default_baselines_dir() == tmp_path / "custom"


def test_default_baselines_dir_falls_back_to_gvm_home(monkeypatch):
    monkeypatch.delenv("GVM_BASELINES_DIR", raising=False)
    expected = Path.home() / ".claude" / "gvm" / "baselines"
    assert default_baselines_dir() == expected


# ---------------------------------------------------------------------------
# Path normalisation
# ---------------------------------------------------------------------------


def test_normalise_strips_trailing_slash():
    assert normalise_artefact_path("docs/note.md/") == "docs/note.md"


def test_normalise_converts_backslashes_to_forward_slashes():
    assert normalise_artefact_path("docs\\note.md") == "docs/note.md"


def test_normalise_already_posix_is_idempotent():
    assert normalise_artefact_path("docs/note.md") == "docs/note.md"


def test_normalise_collapses_redundant_dot_segments():
    assert normalise_artefact_path("./docs/./note.md") == "docs/note.md"


# ---------------------------------------------------------------------------
# capture — happy paths
# ---------------------------------------------------------------------------


def _write_text(p: Path, body: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")


def test_capture_records_existing_file_line_count_and_hash(tmp_path):
    project = tmp_path / "project"
    bdir = tmp_path / "bdir"
    _write_text(project / "docs/note.md", "alpha\nbeta\ngamma\n")

    bf = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["docs/note.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    entry = bf.baselines["docs/note.md"]
    assert entry.existed is True
    assert entry.line_count == 3
    expected_hash = hashlib.sha256(b"alpha\nbeta\ngamma\n").hexdigest()
    assert entry.file_hash == expected_hash


def test_capture_records_nonexistent_file_as_existed_false(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "bdir"

    bf = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["docs/missing.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    entry = bf.baselines["docs/missing.md"]
    assert entry.existed is False
    assert entry.line_count is None
    assert entry.file_hash is None


def test_capture_writes_atomic_json_with_expected_filename(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "bdir"

    capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    expected = bdir / "skill-a-sess-1.json"
    assert expected.exists()
    payload = json.loads(expected.read_text(encoding="utf-8"))
    assert payload["session_id"] == "sess-1"
    assert payload["skill_id"] == "skill-a"
    assert "captured_at" in payload
    assert "baselines" in payload


def test_capture_returns_matches_disk(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    _write_text(project / "x.md", "one\n")
    bdir = tmp_path / "bdir"

    bf = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    payload = json.loads((bdir / "skill-a-sess-1.json").read_text(encoding="utf-8"))
    assert payload["session_id"] == bf.session_id
    assert payload["captured_at"] == bf.captured_at
    on_disk_entry = payload["baselines"]["x.md"]
    assert on_disk_entry["existed"] is True
    assert on_disk_entry["line_count"] == bf.baselines["x.md"].line_count
    assert on_disk_entry["file_hash"] == bf.baselines["x.md"].file_hash


def test_capture_file_mode_is_0o600(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "bdir"

    capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    mode = stat.S_IMODE((bdir / "skill-a-sess-1.json").stat().st_mode)
    assert mode == 0o600


def test_capture_creates_baselines_dir_when_missing(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "nested" / "deep" / "bdir"
    assert not bdir.exists()

    capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )
    assert (bdir / "skill-a-sess-1.json").exists()


def test_capture_normalises_input_paths_before_insert(tmp_path):
    """Backslash and trailing-slash inputs must produce POSIX-form keys."""
    project = tmp_path / "project"
    _write_text(project / "docs/note.md", "x\n")
    bdir = tmp_path / "bdir"

    bf = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["docs\\note.md/"],
        project_root=project,
        baselines_dir=bdir,
    )

    assert "docs/note.md" in bf.baselines
    assert "docs\\note.md/" not in bf.baselines


# ---------------------------------------------------------------------------
# capture — glob expansion
# ---------------------------------------------------------------------------


def test_capture_expands_glob_matching_multiple_files(tmp_path):
    project = tmp_path / "project"
    _write_text(project / "docs/a.md", "a\n")
    _write_text(project / "docs/b.md", "b\nb\n")
    bdir = tmp_path / "bdir"

    bf = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["docs/*.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    assert "docs/a.md" in bf.baselines
    assert "docs/b.md" in bf.baselines
    assert "docs/*.md" not in bf.baselines  # the literal glob is replaced
    assert bf.baselines["docs/a.md"].line_count == 1
    assert bf.baselines["docs/b.md"].line_count == 2


def test_capture_glob_zero_match_emits_sentinel(tmp_path):
    """Spec §5.1: zero-match globs produce ONE BaselineState(existed=False, ...)
    keyed by the literal glob string."""
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "bdir"

    bf = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["docs/*.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    assert "docs/*.md" in bf.baselines
    sentinel = bf.baselines["docs/*.md"]
    assert sentinel.existed is False
    assert sentinel.line_count is None
    assert sentinel.file_hash is None


# ---------------------------------------------------------------------------
# read
# ---------------------------------------------------------------------------


def test_read_round_trips_capture(tmp_path):
    project = tmp_path / "project"
    _write_text(project / "x.md", "hello\nworld\n")
    bdir = tmp_path / "bdir"

    written = capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    loaded = read(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir)

    assert loaded is not None
    assert loaded.session_id == written.session_id
    assert loaded.skill_id == written.skill_id
    assert loaded.captured_at == written.captured_at
    assert loaded.baselines == written.baselines


def test_read_returns_none_when_file_missing(tmp_path):
    bdir = tmp_path / "bdir"
    bdir.mkdir()
    assert read(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir) is None


def test_read_returns_none_when_dir_missing(tmp_path):
    bdir = tmp_path / "absent"
    assert read(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir) is None


# ---------------------------------------------------------------------------
# cleanup
# ---------------------------------------------------------------------------


def test_cleanup_removes_file(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "bdir"

    capture(
        skill_id="skill-a",
        session_id="sess-1",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )
    assert (bdir / "skill-a-sess-1.json").exists()

    cleanup(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir)
    assert not (bdir / "skill-a-sess-1.json").exists()
    assert read(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir) is None


def test_cleanup_is_noop_when_file_missing(tmp_path):
    bdir = tmp_path / "bdir"
    bdir.mkdir()
    # Should not raise.
    cleanup(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir)


def test_cleanup_swallows_oserror_writes_stderr(tmp_path, capsys, monkeypatch):
    """Spec §5.1: cleanup is best-effort; OSError swallowed but stderr warning emitted."""
    bdir = tmp_path / "bdir"
    bdir.mkdir()
    target = bdir / "skill-a-sess-1.json"
    target.write_text("{}", encoding="utf-8")

    def raise_oserror(*args, **kwargs):
        raise OSError("simulated EACCES")

    monkeypatch.setattr(Path, "unlink", raise_oserror)
    cleanup(skill_id="skill-a", session_id="sess-1", baselines_dir=bdir)
    captured = capsys.readouterr()
    assert "skill-a-sess-1.json" in captured.err


# ---------------------------------------------------------------------------
# Pass-1 review fix regressions
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows case-folding only fires on win32 per DR6-C9",
)
def test_normalise_case_folds_on_windows():
    """Pass-1 I-2: DR6-C9 case-insensitive on Windows. A manifest writing
    `Docs/Note.md` and a reader looking up `docs/note.md` MUST resolve
    to the same key on NTFS."""
    assert normalise_artefact_path("Docs/Note.md") == "docs/note.md"


def test_normalise_preserves_case_on_posix():
    """Pass-1 I-2: case-preserving on POSIX (DR6-C9)."""
    if sys.platform == "win32":
        pytest.skip("POSIX-only case-preservation contract")
    assert normalise_artefact_path("Docs/Note.md") == "Docs/Note.md"


def test_capture_glob_with_backslashes_normalises_before_match(tmp_path):
    """Pass-1 I-3: Windows-style `docs\\*.md` glob in a manifest must
    resolve identically to POSIX `docs/*.md`. McConnell barricade +
    Hunt & Thomas DRY: normalise once, use everywhere."""
    project = tmp_path / "project"
    (project / "docs").mkdir(parents=True)
    (project / "docs/a.md").write_text("a\n", encoding="utf-8")
    (project / "docs/b.md").write_text("b\n", encoding="utf-8")
    bdir = tmp_path / "bdir"

    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["docs\\*.md"],
        project_root=project,
        baselines_dir=bdir,
    )

    assert "docs/a.md" in bf.baselines
    assert "docs/b.md" in bf.baselines


def test_capture_unreadable_file_emits_stderr_warning(tmp_path, capsys, monkeypatch):
    """Pass-1 I-4: PermissionError / other OSError must emit stderr
    warning before falling through to existed=False — operators must
    see suppression per `feedback_no_silent_suppression`."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "x.md").write_text("ok\n", encoding="utf-8")
    bdir = tmp_path / "bdir"

    def raise_perm(self, *args, **kwargs):
        raise PermissionError("simulated EACCES")

    monkeypatch.setattr(Path, "read_bytes", raise_perm)
    bf = capture(
        skill_id="s",
        session_id="t",
        artefacts=["x.md"],
        project_root=project,
        baselines_dir=bdir,
    )
    entry = bf.baselines["x.md"]
    assert entry.existed is False
    captured = capsys.readouterr()
    assert "PermissionError" in captured.err
    assert "x.md" in captured.err


def test_capture_file_not_found_does_not_emit_stderr(tmp_path, capsys):
    """Pass-1 I-4: FileNotFoundError is a LEGITIMATE existed=False; no
    stderr noise — only non-FileNotFoundError OSError warrants warning."""
    project = tmp_path / "project"
    project.mkdir()
    bdir = tmp_path / "bdir"

    capture(
        skill_id="s",
        session_id="t",
        artefacts=["does-not-exist.md"],
        project_root=project,
        baselines_dir=bdir,
    )
    captured = capsys.readouterr()
    assert captured.err == ""


def test_relative_to_outside_project_root_emits_stderr(tmp_path, capsys):
    """Pass-1 M-6: absolute path outside project_root → stderr warning;
    spec §5.1 invariant 'absolute paths MUST NOT be keys' is bent here
    (not silently violated) so operators see the deviation."""
    project = tmp_path / "project"
    project.mkdir()
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    artefact = sibling / "outside.md"
    artefact.write_text("x\n", encoding="utf-8")
    bdir = tmp_path / "bdir"

    capture(
        skill_id="s",
        session_id="t",
        artefacts=[str(artefact)],
        project_root=project,
        baselines_dir=bdir,
    )
    captured = capsys.readouterr()
    assert "outside" in captured.err.lower()
    assert "project_root" in captured.err


def test_read_raises_typed_corrupt_error_on_schema_violation(tmp_path):
    """Pass-1 M-1: missing 'existed' key raises BaselineFileCorruptError
    (typed, mirrors RegistryCorruptError) — not bare KeyError."""
    bdir = tmp_path / "b"
    bdir.mkdir()
    bad = {
        "session_id": "s",
        "skill_id": "s",
        "captured_at": "2026-01-01T00:00:00.000Z",
        "baselines": {"x.md": {"line_count": 1, "file_hash": "h"}},
    }
    (bdir / "s-t.json").write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(BaselineFileCorruptError, match="existed"):
        read(skill_id="s", session_id="t", baselines_dir=bdir)


# ---------------------------------------------------------------------------
# is_baseline_capture_trigger (code-review-012 IMP-2 — DRY extraction)
# ---------------------------------------------------------------------------


def test_capture_trigger_accepts_pretooluse_bare() -> None:
    assert is_baseline_capture_trigger("PreToolUse") is True


def test_capture_trigger_accepts_pretooluse_with_tool_suffix() -> None:
    assert is_baseline_capture_trigger("PreToolUse:Read") is True
    assert is_baseline_capture_trigger("PreToolUse:Bash") is True


def test_capture_trigger_rejects_posttooluse() -> None:
    """Baseline = pre-mutation state; PostToolUse fires after mutation."""
    assert is_baseline_capture_trigger("PostToolUse") is False
    assert is_baseline_capture_trigger("PostToolUse:Edit") is False


def test_capture_trigger_rejects_stop() -> None:
    assert is_baseline_capture_trigger("Stop") is False
