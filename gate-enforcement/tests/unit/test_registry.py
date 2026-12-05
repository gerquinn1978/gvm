"""P2-C04 — Tests for `gvm_hooks.registry` (flock-protected JSON registry).

Covers ADR-RT-009 schema, DR6-C6 sessions semantics, DR3-C16 TOCTOU
re-stat, atomic-write via os.replace, and concurrency via real
subprocess-driven flock contention.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from gvm_hooks.errors import RegistryCorruptError
from gvm_hooks.registry import (
    SkillEntry,
    compute_manifest_hash,
    load_registry,
    lookup_skill,
    mark_global_absent,
    mark_outside_root,
    register_session,
    register_skill,
    unregister_skill,
)


_ISO_T1 = "2026-05-15T10:00:00.000Z"
_ISO_T2 = "2026-05-15T10:00:00.500Z"


def _registry_path(tmp_path: Path) -> Path:
    return tmp_path / "registered-skills.json"


# --- load_registry: empty + happy path -----------------------------------


def test_load_registry_missing_file_returns_empty_registry(tmp_path: Path) -> None:
    reg = load_registry(_registry_path(tmp_path))
    assert reg.schema_version == 1
    assert dict(reg.skills) == {}
    assert dict(reg.sessions) == {}
    assert reg.seen_outside_roots == ()


def test_load_registry_well_formed_returns_populated_registry(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {
                    "alpha": {
                        "manifest_path": "/abs/alpha/SKILL.rules.toml",
                        "last_seen_hash": "a" * 64,
                        "first_registered_ts": _ISO_T1,
                        "last_seen_ts": _ISO_T2,
                    }
                },
                "sessions": {"sess-1": _ISO_T1},
                "seen_outside_roots": ["/Users/x/Documents"],
            }
        ),
        encoding="utf-8",
    )
    reg = load_registry(path)
    assert reg.schema_version == 1
    assert "alpha" in reg.skills
    assert reg.skills["alpha"].manifest_path == Path("/abs/alpha/SKILL.rules.toml")
    assert reg.skills["alpha"].last_seen_hash == "a" * 64
    assert reg.sessions["sess-1"] == _ISO_T1
    assert reg.seen_outside_roots == ("/Users/x/Documents",)


def test_load_registry_returns_immutable_mappings(tmp_path: Path) -> None:
    reg = load_registry(_registry_path(tmp_path))
    with pytest.raises(TypeError):
        reg.skills["x"] = SkillEntry(  # type: ignore[index]
            manifest_path=Path("/x"),
            last_seen_hash="0",
            first_registered_ts=_ISO_T1,
            last_seen_ts=_ISO_T1,
        )
    with pytest.raises(TypeError):
        reg.sessions["x"] = _ISO_T1  # type: ignore[index]


# --- load_registry: malformed → RegistryCorruptError ---------------------


def test_load_registry_malformed_json_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RegistryCorruptError) as excinfo:
        load_registry(path)
    assert str(path) in str(excinfo.value)


def test_load_registry_top_level_not_object_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(RegistryCorruptError, match="top-level"):
        load_registry(path)


def test_load_registry_unknown_schema_version_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 99,
                "skills": {},
                "sessions": {},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="schema_version"):
        load_registry(path)


def test_load_registry_bool_schema_version_raises(tmp_path: Path) -> None:
    """P9-C07: `"schema_version": true` must fail closed, NOT load as v1.

    `bool` is an `int` subclass and `True == 1`, so `True in {1, 2}` is True —
    without an explicit bool guard the membership check passes and the registry
    silently loads as v1. Mirrors config.py/manifest.py which already guard this.
    """
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": True,
                "skills": {},
                "sessions": {},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="must be an integer"):
        load_registry(path)


@pytest.mark.parametrize("bad_version", ["1", 1.0, [1], False])
def test_load_registry_non_int_schema_version_raises(
    tmp_path: Path, bad_version: object
) -> None:
    """P9-C07 realistic-fixture variant (parsing domain): a JSON producer that
    emits the version as a quoted string, a float, or a list is the realistic
    malformed input — each must fail closed with the integer-type error."""
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": bad_version,
                "skills": {},
                "sessions": {},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="must be an integer"):
        load_registry(path)


def test_load_registry_missing_schema_version_key_raises_unknown_version(
    tmp_path: Path,
) -> None:
    """P9-C07 (review M-1): a missing `schema_version` key must reach the
    membership check (`None not in {1,2}` → 'unknown') and NOT be intercepted
    by the new type guard. Locks the `schema_version is not None` short-circuit
    so a future refactor cannot silently turn the absent-key error from
    'unknown version' into 'must be an integer' (different diagnostic meaning)."""
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps({"skills": {}, "sessions": {}, "seen_outside_roots": []}),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="unknown"):
        load_registry(path)


def test_load_registry_skill_entry_missing_field_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {"alpha": {"manifest_path": "/x", "last_seen_hash": "h"}},
                "sessions": {},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="alpha"):
        load_registry(path)


def test_load_registry_seen_outside_roots_not_list_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {},
                "sessions": {},
                "seen_outside_roots": "should-be-list",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="seen_outside_roots"):
        load_registry(path)


def test_load_registry_sessions_value_not_string_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {},
                "sessions": {"sess-1": 12345},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="sessions"):
        load_registry(path)


# --- register_session ----------------------------------------------------


def test_register_session_first_call_returns_provided_ts(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    ts = register_session(path, session_id="sess-1", now_iso=_ISO_T1)
    assert ts == _ISO_T1
    reg = load_registry(path)
    assert reg.sessions["sess-1"] == _ISO_T1


def test_register_session_idempotent_returns_existing(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_session(path, session_id="sess-1", now_iso=_ISO_T1)
    ts = register_session(path, session_id="sess-1", now_iso=_ISO_T2)
    assert ts == _ISO_T1, "second call must return the existing timestamp"


def test_register_session_creates_registry_when_absent(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    assert not path.exists()
    register_session(path, session_id="sess-1", now_iso=_ISO_T1)
    assert path.exists()


def test_register_session_preserves_other_fields(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    register_session(path, session_id="sess-1", now_iso=_ISO_T2)
    reg = load_registry(path)
    assert "alpha" in reg.skills, "skill entry must survive session insert"
    assert reg.sessions["sess-1"] == _ISO_T2


# --- register_skill ------------------------------------------------------


def test_register_skill_first_call_creates_entry(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    reg = load_registry(path)
    entry = reg.skills["alpha"]
    assert entry.first_registered_ts == _ISO_T1
    assert entry.last_seen_ts == _ISO_T1
    assert entry.last_seen_hash == "a" * 64


def test_register_skill_second_call_refreshes_hash_and_last_seen(
    tmp_path: Path,
) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="b" * 64,
        now_iso=_ISO_T2,
    )
    reg = load_registry(path)
    entry = reg.skills["alpha"]
    assert entry.first_registered_ts == _ISO_T1, "first_registered_ts must be immutable"
    assert entry.last_seen_ts == _ISO_T2
    assert entry.last_seen_hash == "b" * 64


# --- unregister_skill ----------------------------------------------------


def test_unregister_skill_removes_entry(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    unregister_skill(path, skill_id="alpha")
    reg = load_registry(path)
    assert "alpha" not in reg.skills


def test_unregister_skill_missing_id_is_noop(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    unregister_skill(path, skill_id="does-not-exist")  # no raise
    reg = load_registry(path)
    assert "alpha" in reg.skills


# --- mark_outside_root ---------------------------------------------------


def test_mark_outside_root_first_call_returns_true(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    assert mark_outside_root(path, cwd_root="/Users/x/Documents") is True


def test_mark_outside_root_second_call_returns_false(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    mark_outside_root(path, cwd_root="/Users/x/Documents")
    assert mark_outside_root(path, cwd_root="/Users/x/Documents") is False


def test_mark_outside_root_distinct_roots_each_first_seen(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    assert mark_outside_root(path, cwd_root="/Users/x/Documents") is True
    assert mark_outside_root(path, cwd_root="/Users/x/dev") is True


# --- mark_global_absent (P41-C03, ADR-RT-018 §4) -------------------------
# Exact mirror of mark_outside_root: first-seen True→False per cwd-root, with
# a tolerant optional field so a pre-P41-C03 registry loads clean.


def test_mark_global_absent_first_call_returns_true(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    assert mark_global_absent(path, cwd_root="/Users/x/Documents") is True


def test_mark_global_absent_second_call_returns_false(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    mark_global_absent(path, cwd_root="/Users/x/Documents")
    assert mark_global_absent(path, cwd_root="/Users/x/Documents") is False


def test_mark_global_absent_distinct_roots_each_first_seen(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    assert mark_global_absent(path, cwd_root="/Users/x/Documents") is True
    assert mark_global_absent(path, cwd_root="/Users/x/dev") is True


def test_seen_global_absent_independent_of_seen_outside_roots(tmp_path: Path) -> None:
    """The two seen-sets are distinct keys: marking one cwd-root absent does not
    consume the same cwd-root's outside-roots first-seen, and vice versa."""
    path = _registry_path(tmp_path)
    assert mark_outside_root(path, cwd_root="/Users/x/Documents") is True
    # Same cwd-root, different seen-set → still first-seen for global-absent.
    assert mark_global_absent(path, cwd_root="/Users/x/Documents") is True
    reg = load_registry(path)
    assert reg.seen_outside_roots == ("/Users/x/Documents",)
    assert reg.seen_global_absent == ("/Users/x/Documents",)


def test_load_registry_tolerates_missing_seen_global_absent(tmp_path: Path) -> None:
    """A pre-P41-C03 registry (no `seen_global_absent` key) loads clean with an
    empty tuple — tolerant optional field, NO schema-version bump."""
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {},
                "sessions": {},
                "seen_outside_roots": ["/Users/x/Documents"],
                # no seen_global_absent key — the pre-P41-C03 shape
            }
        ),
        encoding="utf-8",
    )
    reg = load_registry(path)
    assert reg.seen_global_absent == ()
    assert reg.seen_outside_roots == ("/Users/x/Documents",)
    # And a subsequent mark works against the legacy file.
    assert mark_global_absent(path, cwd_root="/Users/x/Documents") is True


def test_load_registry_seen_global_absent_not_list_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {},
                "sessions": {},
                "seen_global_absent": "not-a-list",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match="seen_global_absent"):
        load_registry(path)


def test_load_registry_seen_global_absent_non_string_entry_raises(
    tmp_path: Path,
) -> None:
    path = _registry_path(tmp_path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "skills": {},
                "sessions": {},
                "seen_global_absent": ["/ok", 42],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryCorruptError, match=r"seen_global_absent\[1\]"):
        load_registry(path)


def test_load_registry_realistic_mixed_and_legacy_shapes(tmp_path: Path) -> None:
    """TDD-3 realistic-fixture variant: registries the happy-path mental model
    doesn't cover — (1) BOTH seen-sets populated together, (2) a legacy v1-shaped
    file missing both seen-sets. Both must load with correct first-seen semantics
    rather than the synthetic single-field fixtures above."""
    # (1) Both seen-sets populated.
    mixed = _registry_path(tmp_path / "mixed")
    mixed.parent.mkdir(parents=True, exist_ok=True)
    mixed.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "skills": {},
                "sessions": {"s1": "2026-05-30T00:00:00.000Z"},
                "seen_outside_roots": ["/Users/x/a", "/Users/x/b"],
                "seen_global_absent": ["/Users/x/a"],
            }
        ),
        encoding="utf-8",
    )
    reg = load_registry(mixed)
    assert reg.seen_outside_roots == ("/Users/x/a", "/Users/x/b")
    assert reg.seen_global_absent == ("/Users/x/a",)
    # /Users/x/a already marked global-absent → not first-seen; /Users/x/b is.
    assert mark_global_absent(mixed, cwd_root="/Users/x/a") is False
    assert mark_global_absent(mixed, cwd_root="/Users/x/b") is True

    # (2) Legacy v1 file with neither seen-set key.
    legacy = _registry_path(tmp_path / "legacy")
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(
        json.dumps({"schema_version": 1, "skills": {}, "sessions": {}}),
        encoding="utf-8",
    )
    reg2 = load_registry(legacy)
    assert reg2.seen_global_absent == ()
    assert reg2.seen_outside_roots == ()
    assert mark_global_absent(legacy, cwd_root="/Users/x/legacy") is True


# --- compute_manifest_hash ----------------------------------------------


def test_compute_manifest_hash_is_sha256_of_bytes(tmp_path: Path) -> None:
    import hashlib

    manifest = tmp_path / "SKILL.rules.toml"
    body = b"schema_version = 1\n"
    manifest.write_bytes(body)
    expected = hashlib.sha256(body).hexdigest()
    assert compute_manifest_hash(manifest) == expected


def test_compute_manifest_hash_stable_across_calls(tmp_path: Path) -> None:
    manifest = tmp_path / "SKILL.rules.toml"
    manifest.write_bytes(b"x")
    assert compute_manifest_hash(manifest) == compute_manifest_hash(manifest)


# --- lookup_skill --------------------------------------------------------


def test_lookup_skill_returns_entry_when_present(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/abs/alpha/SKILL.rules.toml"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    reg = load_registry(path)
    entry = lookup_skill(reg, "alpha")
    assert entry is not None
    assert entry.last_seen_hash == "a" * 64


def test_lookup_skill_returns_none_when_absent(tmp_path: Path) -> None:
    reg = load_registry(_registry_path(tmp_path))
    assert lookup_skill(reg, "nope") is None


# --- File mode (0o600 — McConnell defensive) -----------------------------


def test_registry_file_created_with_mode_0600(tmp_path: Path) -> None:
    """Per ADR-RT-009: registry file mode must be 0o600 (owner-only)."""
    path = _registry_path(tmp_path)
    register_session(path, session_id="sess-1", now_iso=_ISO_T1)
    mode = path.stat().st_mode & 0o777
    assert mode == 0o600, f"expected 0o600, got {oct(mode)}"


# --- Concurrency: subprocess-driven real flock contention ----------------


_WORKER_SCRIPT = """
import json, os, sys
sys.path.insert(0, {src!r})
from pathlib import Path
from gvm_hooks.registry import register_session

reg_path = Path(sys.argv[1])
sess_id = sys.argv[2]
ts = sys.argv[3]
returned = register_session(reg_path, session_id=sess_id, now_iso=ts)
print(json.dumps({{"returned": returned}}))
"""


def _spawn_worker(reg_path: Path, sess_id: str, ts: str) -> subprocess.Popen[bytes]:
    src_root = Path(__file__).resolve().parents[2] / "src"
    script = _WORKER_SCRIPT.format(src=str(src_root))
    return subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(script), str(reg_path), sess_id, ts],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ},
    )


def test_register_session_concurrent_writers_agree_on_winner(tmp_path: Path) -> None:
    """Two processes calling register_session for the SAME session_id must
    agree on a single winner — both return the SAME timestamp (the one that
    arrived first under the lock)."""
    path = _registry_path(tmp_path)
    p1 = _spawn_worker(path, "sess-shared", _ISO_T1)
    p2 = _spawn_worker(path, "sess-shared", _ISO_T2)
    out1, err1 = p1.communicate(timeout=10)
    out2, err2 = p2.communicate(timeout=10)
    assert p1.returncode == 0, f"worker 1 stderr: {err1.decode()}"
    assert p2.returncode == 0, f"worker 2 stderr: {err2.decode()}"
    r1 = json.loads(out1.decode())["returned"]
    r2 = json.loads(out2.decode())["returned"]
    assert r1 == r2, (
        f"concurrent register_session for same id returned different ts: "
        f"{r1!r} vs {r2!r}"
    )
    # The persisted value must equal the agreed-upon winner.
    reg = load_registry(path)
    assert reg.sessions["sess-shared"] == r1


def test_register_session_concurrent_distinct_sessions_both_persist(
    tmp_path: Path,
) -> None:
    """Two processes registering DIFFERENT session_ids — both entries
    must survive (no field loss)."""
    path = _registry_path(tmp_path)
    p1 = _spawn_worker(path, "sess-A", _ISO_T1)
    p2 = _spawn_worker(path, "sess-B", _ISO_T2)
    p1.communicate(timeout=10)
    p2.communicate(timeout=10)
    assert p1.returncode == 0
    assert p2.returncode == 0
    reg = load_registry(path)
    assert reg.sessions["sess-A"] == _ISO_T1
    assert reg.sessions["sess-B"] == _ISO_T2


# --- DR6-C14: deletion clears all three fields together ------------------


def test_deletion_clears_skills_sessions_and_seen_outside_roots(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    register_skill(
        path,
        skill_id="alpha",
        manifest_path=Path("/x"),
        manifest_hash="a" * 64,
        now_iso=_ISO_T1,
    )
    register_session(path, session_id="sess-1", now_iso=_ISO_T1)
    mark_outside_root(path, cwd_root="/Users/x/Documents")
    path.unlink()
    reg = load_registry(path)
    assert reg.skills == {}
    assert reg.sessions == {}
    assert reg.seen_outside_roots == ()


# --- TDD-3 parsing-domain variants ---------------------------------------


def test_load_registry_utf8_bom_stripped(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    body = json.dumps(
        {"schema_version": 1, "skills": {}, "sessions": {}, "seen_outside_roots": []}
    ).encode("utf-8")
    path.write_bytes(b"\xef\xbb\xbf" + body)
    reg = load_registry(path)
    assert reg.schema_version == 1


def test_load_registry_invalid_utf8_raises(tmp_path: Path) -> None:
    path = _registry_path(tmp_path)
    path.write_bytes(b"\xff\xfe not utf-8")
    with pytest.raises(RegistryCorruptError):
        load_registry(path)
