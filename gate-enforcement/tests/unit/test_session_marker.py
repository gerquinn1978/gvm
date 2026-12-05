"""Session-sentinel helper (`gvm_hooks._session_marker`, P7-C10c / ADR-CS-007).

The once-per-session guard for the producer `producer-session-started` emission:
a small atomic-write marker file `<sessions_dir>/<skill_id>-<session_id>.started`.
Mirrors `baselines.py`'s atomic-write + read + best-effort-cleanup pattern.
TDD-2: the only external boundary is the filesystem (real temp files); no mocks.
"""

from __future__ import annotations

from pathlib import Path

from gvm_hooks import _session_marker
from gvm_hooks._paths import default_sessions_dir


def test_marker_path_composition(tmp_path: Path) -> None:
    p = _session_marker.marker_path("my-skill", "sess-1", sessions_dir=tmp_path)
    assert p == tmp_path / "my-skill-sess-1.started"


def test_read_absent_returns_none(tmp_path: Path) -> None:
    p = _session_marker.marker_path("s", "x", sessions_dir=tmp_path)
    assert _session_marker.read(p) is None


def test_write_then_read_roundtrip(tmp_path: Path) -> None:
    p = _session_marker.marker_path("skill-a", "sess-9", sessions_dir=tmp_path)
    _session_marker.write("skill-a", "sess-9", p)
    body = _session_marker.read(p)
    assert body is not None
    assert body["skill_id"] == "skill-a"
    assert body["session_id"] == "sess-9"
    assert isinstance(body["captured_at"], str) and body["captured_at"]


def test_write_creates_parent_dir(tmp_path: Path) -> None:
    nested = tmp_path / "does" / "not" / "exist"
    p = _session_marker.marker_path("s", "t", sessions_dir=nested)
    _session_marker.write("s", "t", p)
    assert p.exists()


def test_write_mode_is_0600(tmp_path: Path) -> None:
    p = _session_marker.marker_path("s", "t", sessions_dir=tmp_path)
    _session_marker.write("s", "t", p)
    # mirrors the override/baseline 0o600 posture
    assert (p.stat().st_mode & 0o777) == 0o600


def test_read_malformed_returns_none(tmp_path: Path) -> None:
    """A corrupt marker is treated as absent — the guard then re-emits at worst
    once more; it must never crash the producer fire."""
    p = _session_marker.marker_path("s", "t", sessions_dir=tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"{ not json")
    assert _session_marker.read(p) is None


def test_cleanup_is_idempotent(tmp_path: Path) -> None:
    p = _session_marker.marker_path("s", "t", sessions_dir=tmp_path)
    _session_marker.write("s", "t", p)
    _session_marker.cleanup(p)
    assert not p.exists()
    # second cleanup on an absent file is a no-op (best-effort)
    _session_marker.cleanup(p)


def test_default_sessions_dir_env_override(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GVM_SESSIONS_DIR", str(tmp_path / "sess"))
    assert default_sessions_dir() == tmp_path / "sess"


def test_default_sessions_dir_falls_back_to_gvm_home(monkeypatch) -> None:
    monkeypatch.delenv("GVM_SESSIONS_DIR", raising=False)
    assert default_sessions_dir().name == "sessions"
