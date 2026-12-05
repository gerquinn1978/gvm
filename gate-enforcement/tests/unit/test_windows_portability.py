"""Windows-portability invariants.

Two layers of defence against the platform regression that shipped in
`registry.py` (a bare ``import fcntl`` that made EVERY ``python -m
gvm_hooks`` invocation die at import time on Windows, before any gate
logic ran — a whole-framework phantom gate, since a hook that exits 1
is non-blocking in Claude Code and the tool call proceeds unenforced):

1. A repo-wide architectural conformance scan — only ``_platform.py``
   may import ``fcntl``/``msvcrt`` (ADR-CC-004). This is the repo-wide
   generalisation of
   ``test_audit_writer.test_writer_does_not_import_fcntl_or_msvcrt``.
2. A behavioural import test that simulates the Windows interpreter
   (``sys.platform == "win32"``, ``msvcrt`` present, ``fcntl`` absent)
   in a subprocess and asserts the CLI entry module imports cleanly.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import builtins
import io

import gvm_hooks
from gvm_hooks import _global_rules, _platform, consumer_block, registry
from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks.audit import query as audit_query
from gvm_hooks.audit import rotate
from gvm_hooks.errors import RegistryCorruptError

_MINIMAL_GLOBAL_MANIFEST = """\
schema_version = 1
description = "Windows-portability regression fixture."

[[rules]]
name = "wp-inert-rule"
event = "PreToolUse:WebFetch"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "WebFetch"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "WP_SENTINEL_NEVER_PRESENT"
"""

_PACKAGE_DIR = Path(gvm_hooks.__file__).resolve().parent
_SRC_DIR = _PACKAGE_DIR.parent


@pytest.fixture
def sidecar_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the Windows mutation-lock strategy from a POSIX test run.

    `raising=False` keeps the RED phase behavioural: before the flag
    exists the setattr still succeeds and the assertions fail on the
    missing sidecar behaviour, not on an AttributeError.
    """
    monkeypatch.setattr(
        _platform, "USE_SIDECAR_MUTATION_LOCK", True, raising=False
    )


def test_only_platform_module_imports_fcntl_or_msvcrt() -> None:
    """Architectural invariant per ADR-CC-004: only `_platform` knows
    about fcntl/msvcrt. Every other module must consume the abstraction.
    A direct import anywhere else is Windows-fatal at package load."""
    offenders: list[str] = []
    for module_path in sorted(_PACKAGE_DIR.rglob("*.py")):
        if module_path.name == "_platform.py":
            continue
        source = module_path.read_text(encoding="utf-8")
        if "import fcntl" in source or "import msvcrt" in source:
            offenders.append(str(module_path.relative_to(_PACKAGE_DIR)))
    assert offenders == [], (
        f"modules import fcntl/msvcrt directly (Windows-fatal; must go "
        f"through _platform): {offenders}"
    )


def test_entry_point_imports_under_simulated_windows() -> None:
    """`python -m gvm_hooks` must be importable on an interpreter where
    `fcntl` does not exist (Windows). Simulated in a subprocess: flip
    `sys.platform`, stub `msvcrt`, block `fcntl`, then import the CLI
    entry module. `subprocess` is pre-imported on the real platform so
    the simulation does not trip over the stdlib's own win32-only
    `_winapi` dependency — the point is OUR import graph, not stdlib's.
    """
    probe = textwrap.dedent(
        """
        import sys, types, subprocess  # noqa: F401 — pre-import stdlib on real platform
        import importlib.abc

        sys.platform = "win32"
        subprocess.DETACHED_PROCESS = 0x00000008
        subprocess.CREATE_NEW_PROCESS_GROUP = 0x00000200

        msvcrt = types.ModuleType("msvcrt")
        msvcrt.LK_NBLCK = 2
        msvcrt.LK_UNLCK = 0
        msvcrt.locking = lambda *args: None
        sys.modules["msvcrt"] = msvcrt

        class _BlockFcntl(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name == "fcntl":
                    raise ModuleNotFoundError(
                        "No module named 'fcntl'", name="fcntl"
                    )
                return None

        sys.meta_path.insert(0, _BlockFcntl())
        sys.modules.pop("fcntl", None)

        import gvm_hooks.__main__  # noqa: F401 — the CLI entry module

        print("WINDOWS-IMPORT-OK")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        # Merge, don't replace: on real Windows the interpreter launch
        # needs SystemRoot/PATH from the parent environment (R34 M-1).
        env={**os.environ, "PYTHONPATH": str(_SRC_DIR)},
        timeout=60,
    )
    assert result.returncode == 0, (
        f"entry-point import failed under simulated Windows:\n{result.stderr}"
    )
    assert "WINDOWS-IMPORT-OK" in result.stdout


# --- Lockable read handles: msvcrt needs write access ----------------------


def test_lockable_read_open_modes_by_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CRT `_locking` requires the fd be open with WRITE access, so a
    handle that will hold a `_platform` lock must be opened `O_RDWR` /
    `"r+b"` on Windows. POSIX `flock` has no such requirement — keep
    read-only there so read-only audit/registry files stay queryable.

    The Windows flags must also carry `O_BINARY` (R34 C-3): raw
    `os.open` defaults to CRT text mode, which corrupts the byte-offset
    arithmetic every locked read relies on (tail scans, size
    thresholds, byte-range locks)."""
    fake_o_binary = 0x8000
    monkeypatch.setattr(os, "O_BINARY", fake_o_binary, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert _platform.lockable_read_flags() == os.O_RDWR | fake_o_binary
    assert _platform.lockable_read_mode() == "r+b"

    monkeypatch.setattr(sys, "platform", "linux")
    assert _platform.lockable_read_flags() == os.O_RDONLY
    assert _platform.lockable_read_mode() == "rb"


def test_windows_live_fd_flag_constants_carry_o_binary() -> None:
    """R34 C-3 conformance: every import-time os.open flag constant on a
    Windows-live fd path must include the O_BINARY guard. These are
    import-time constants, so the invariant is only observable on a real
    Windows interpreter — this source-level check locks it mechanically
    from POSIX (same style as the fcntl/msvcrt conformance test)."""
    sites = {
        "src/gvm_hooks/audit/writer.py": "_OPEN_FLAGS",
        "src/gvm_hooks/audit/rotate.py": "_FRESH_FILE_FLAGS",
    }
    for rel_path, constant in sites.items():
        lines = (
            (_SRC_DIR.parent / rel_path).read_text(encoding="utf-8").splitlines()
        )
        starts = [
            i
            for i, line in enumerate(lines)
            if line.startswith(f"{constant}: int") or line.startswith(f"{constant} =")
        ]
        assert starts, f"{rel_path}: {constant} definition not found"
        # The definition may wrap; scan a short window from the def line.
        window = "\n".join(lines[starts[0] : starts[0] + 4])
        assert "O_BINARY" in window, (
            f"{rel_path}: {constant} lacks the O_BINARY guard — text-mode "
            f"fd IO corrupts offsets/content on Windows"
        )
    atomic_source = (_SRC_DIR / "gvm_hooks" / "_atomic.py").read_text(
        encoding="utf-8"
    )
    assert "O_BINARY" in atomic_source, (
        "_atomic.py os.open lacks the O_BINARY guard (R34 C-3 pre-existing "
        "newly-Windows-activated site)"
    )


# --- Atomic write: dir fsync is a POSIX-only step ---------------------------


def test_atomic_write_skips_dir_fsync_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """`os.open` on a DIRECTORY always fails on Windows, so the
    post-rename dir-fsync step would emit a spurious `dir fsync failed`
    stderr warning on EVERY atomic write (hook stderr reaches the
    user). On win32 the step must be skipped outright — a documented
    platform no-op, not a swallowed error."""
    target = tmp_path / "artefact.json"
    real_open = os.open
    dir_open_attempts: list[object] = []

    def windowsish_open(path: object, flags: int, *args: object) -> int:
        if Path(str(path)) == tmp_path:  # the parent-directory open
            dir_open_attempts.append(path)
            raise PermissionError(13, "Permission denied (directory)", str(path))
        return real_open(path, flags, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", windowsish_open)
    monkeypatch.setattr(sys, "platform", "win32")
    atomic_write_bytes(target, b'{"k": 1}')

    assert target.read_bytes() == b'{"k": 1}'
    assert dir_open_attempts == [], "win32 must not attempt the directory open"
    assert capsys.readouterr().err == ""


# --- AuditLockError must reach OSError handlers (R34 I-1) -------------------


def test_audit_lock_error_reaches_oserror_handlers() -> None:
    """`_win_acquire_exclusive_lock`'s size-ceiling check raises
    `AuditLockError` from inside the GENERIC platform lock, which this
    port newly wires into registry/contracts/global-rules/override-store
    paths whose except-tuples only name `(RegistryCorruptError, OSError)`
    or `(TimeoutError, OSError)`. Making `AuditLockError` an `OSError`
    subclass routes the structured diagnostic through every existing
    handler instead of escaping to the generic catch-all (R34 I-1)."""
    from gvm_hooks.errors import AuditLockError, GvmError

    assert issubclass(AuditLockError, OSError)
    assert issubclass(AuditLockError, GvmError)  # existing handlers unaffected
    err = AuditLockError("audit-log size exceeds safe Windows lock ceiling")
    assert "ceiling" in str(err)


# --- Atomic replace vs unlocked readers (R34 C-2) ---------------------------
#
# CPython's open()/Path.read_bytes() on Windows goes through CRT _wopen,
# which does NOT pass FILE_SHARE_DELETE (verified against Modules/_io/
# fileio.c). Unlocked readers (load_registry on every dispatch,
# load_overrides in the consumer poll loop) therefore hold sub-ms handles
# that make a concurrent sidecar-locked writer's os.replace fail with a
# sharing violation. The writer retries within a bounded deadline; on
# exhaustion the PermissionError propagates (no silent allow).


def test_atomic_write_retries_windows_sharing_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    target = tmp_path / "registry.json"
    real_replace = os.replace
    failures = iter([True, True, False])

    def flaky_replace(src: object, dst: object) -> None:
        if next(failures):
            raise PermissionError(13, "sharing violation", str(dst))
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", flaky_replace)
    atomic_write_bytes(target, b'{"k": 1}')
    assert target.read_bytes() == b'{"k": 1}'
    assert not target.with_suffix(target.suffix + ".tmp").exists()


def test_atomic_write_sharing_violation_retry_is_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exhausting the retry deadline must RAISE — a swallowed replace
    failure would be a silent lost update."""
    from gvm_hooks import _atomic

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        _atomic, "_REPLACE_RETRY_DEADLINE_SECONDS", 0.05, raising=False
    )
    target = tmp_path / "registry.json"
    target.write_bytes(b"original")

    def always_locked(src: object, dst: object) -> None:
        raise PermissionError(13, "sharing violation", str(dst))

    monkeypatch.setattr(os, "replace", always_locked)
    with pytest.raises(PermissionError):
        atomic_write_bytes(target, b'{"k": 1}')
    assert target.read_bytes() == b"original"  # original undisturbed
    assert not target.with_suffix(target.suffix + ".tmp").exists()  # tmp cleaned


# --- Audit rotation: copy-truncate strategy (Windows) -----------------------
#
# `os.rename` fails on Windows for a path with an open handle — and the
# writer's own locked fd is exactly that. Rotation on Windows must go
# THROUGH the lock-owner fd (mandatory locks also block a second read
# handle): copy to the archive, then `ftruncate(fd, 0)`. logrotate's
# "copytruncate" strategy; loss-free because every appender holds the
# exclusive lock this runs under.


@pytest.fixture
def copy_truncate_mode(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Force the Windows rotation strategy; capture compressor spawns."""
    monkeypatch.setattr(rotate, "_USE_COPY_TRUNCATE", True, raising=False)
    monkeypatch.setattr(rotate, "AUDIT_ROTATE_THRESHOLD_BYTES", 64)
    spawned: list[Path] = []
    monkeypatch.setattr(rotate, "_spawn_compressor", spawned.append)
    return spawned


def test_copy_truncate_rotation_archives_and_keeps_fd_valid(
    tmp_path: Path, copy_truncate_mode: list[Path]
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    body = b"x" * 100 + b"\n"
    audit_path.write_bytes(body)

    fd = os.open(audit_path, os.O_RDWR | os.O_APPEND)
    try:
        assert rotate.maybe_rotate(audit_path, fd=fd) is True

        archives = sorted(tmp_path.glob("hook-audit-*.jsonl"))
        assert len(archives) == 1
        assert archives[0].read_bytes() == body
        assert copy_truncate_mode == [archives[0]]

        # No rename happened: the writer's fd still points at the live
        # (now empty) audit file and can keep appending without reopen.
        assert audit_path.stat().st_size == 0
        assert os.fstat(fd).st_ino == audit_path.stat().st_ino
        os.write(fd, b"after\n")
        assert audit_path.read_bytes() == b"after\n"
    finally:
        os.close(fd)


def test_copy_truncate_rotation_requires_writer_fd(
    tmp_path: Path, copy_truncate_mode: list[Path]
) -> None:
    """The Windows strategy cannot rotate without the lock-owner fd —
    opening a second handle would hit the mandatory-lock wall."""
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_bytes(b"x" * 100)
    with pytest.raises(ValueError):
        rotate.maybe_rotate(audit_path)
    assert audit_path.read_bytes() == b"x" * 100  # original undisturbed
    assert copy_truncate_mode == []


def test_copy_truncate_rotation_under_threshold_is_noop(
    tmp_path: Path, copy_truncate_mode: list[Path]
) -> None:
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_bytes(b"tiny\n")
    fd = os.open(audit_path, os.O_RDWR | os.O_APPEND)
    try:
        assert rotate.maybe_rotate(audit_path, fd=fd) is False
    finally:
        os.close(fd)
    assert list(tmp_path.glob("hook-audit-*.jsonl")) == []


# --- Exception-shadowing guards in the new lock/rotation code (R34 I-2/I-3) -


def test_sidecar_lock_release_failure_does_not_shadow_body_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the caller's body raises (e.g. RegistryCorruptError) AND the
    lock release also raises, the ORIGINAL diagnostic must propagate —
    the release failure is swallowed best-effort, mirroring every
    sibling lock site (P3-C02 I-1 pattern; R34 I-2)."""

    def failing_release(fd: int) -> None:
        raise OSError(9, "release failed")

    monkeypatch.setattr(_platform, "release_lock", failing_release)
    with pytest.raises(RegistryCorruptError, match="original diagnostic"):
        with _platform.sidecar_exclusive_lock(tmp_path / "data.json"):
            raise RegistryCorruptError("original diagnostic")


def test_sidecar_lock_release_failure_propagates_on_clean_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With NO exception in flight, a release failure is the only signal
    of a broken lock protocol and must propagate (not be swallowed)."""

    def failing_release(fd: int) -> None:
        raise OSError(9, "release failed")

    monkeypatch.setattr(_platform, "release_lock", failing_release)
    with pytest.raises(OSError, match="release failed"):
        with _platform.sidecar_exclusive_lock(tmp_path / "data.json"):
            pass


def test_copy_truncate_cleanup_close_failure_keeps_root_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R34 I-3: if archive fsync fails AND the cleanup close also
    raises, the ROOT-CAUSE error (e.g. disk full) must propagate and the
    partial archive must still be unlinked; original stays intact."""
    import errno

    monkeypatch.setattr(rotate, "_USE_COPY_TRUNCATE", True, raising=False)
    monkeypatch.setattr(rotate, "AUDIT_ROTATE_THRESHOLD_BYTES", 64)
    monkeypatch.setattr(rotate, "_spawn_compressor", lambda p: None)

    audit_path = tmp_path / "hook-audit.jsonl"
    body = b"x" * 100 + b"\n"
    audit_path.write_bytes(body)

    def failing_fsync(fd: int) -> None:
        raise OSError(errno.ENOSPC, "disk full")

    real_close = os.close
    close_failures = iter([True])

    def flaky_close(fd: int) -> None:
        if next(close_failures, False):
            raise OSError(errno.EBADF, "close failed")
        real_close(fd)

    monkeypatch.setattr(os, "fsync", failing_fsync)
    monkeypatch.setattr(os, "close", flaky_close)

    fd = os.open(audit_path, os.O_RDWR | os.O_APPEND)
    try:
        with pytest.raises(OSError) as excinfo:
            rotate.maybe_rotate(audit_path, fd=fd)
        assert excinfo.value.errno == errno.ENOSPC, (
            "cleanup close failure shadowed the root-cause disk-full error"
        )
        assert list(tmp_path.glob("hook-audit-2*.jsonl")) == [], (
            "partial archive survived the failed rotation"
        )
        assert audit_path.read_bytes() == body  # original undisturbed
    finally:
        monkeypatch.undo()
        os.close(fd)


# --- Locked audit query: one handle for lock AND read ----------------------


def test_locked_audit_query_reads_through_lock_owner_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows `msvcrt` locks are MANDATORY: while `iter_records` holds
    its lock, a second handle on the audit file cannot read the locked
    region — the reader would deterministically block its own read.
    The locked read must therefore go through the lock-owner fd, on
    every platform (one code path, no Windows branch to rot)."""
    audit_path = tmp_path / "hook-audit.jsonl"
    audit_path.write_text(
        '{"v": 1, "outcome": "pass", "skill_id": "skill-a"}\n', encoding="utf-8"
    )

    real_open = builtins.open
    offending_opens: list[object] = []

    def guarded_open(file: object, *args: object, **kwargs: object) -> object:
        if isinstance(file, (str, os.PathLike)) and Path(file) == audit_path:
            offending_opens.append(file)
        return real_open(file, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "open", guarded_open)
    records = list(audit_query.iter_records(audit_path, acquire_lock=True))

    assert records and records[0]["outcome"] == "pass"
    assert offending_opens == [], (
        "locked query opened the audit file by path (second handle) — "
        "deterministic self-deadlock under Windows mandatory locks"
    )


# --- Global rules: one handle for lock AND read (R34 C-1) -------------------


def test_global_rules_load_reads_through_lock_owner_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`load_global_rules` holds a shared lock on its open handle; the
    read must go through THAT handle. A second open of the path while
    the (Windows-mandatory) lock is held self-deadlocks the reader —
    the same defect class fixed in `audit/query.py`, found at this
    sibling site by review R34 (C-1, confirmed by both Panel B sets)."""
    rules_path = tmp_path / "global.rules.toml"
    rules_path.write_text(_MINIMAL_GLOBAL_MANIFEST, encoding="utf-8")

    real_open = builtins.open
    opens: list[object] = []

    def counting_open(file: object, *args: object, **kwargs: object) -> object:
        if isinstance(file, (str, os.PathLike)) and Path(file) == rules_path:
            opens.append(file)
        return real_open(file, *args, **kwargs)  # type: ignore[arg-type]

    # Patch BOTH lookup routes: bare `open(...)` resolves via builtins;
    # `Path.read_bytes()` resolves via pathlib's `io.open` binding.
    monkeypatch.setattr(builtins, "open", counting_open)
    monkeypatch.setattr(io, "open", counting_open)
    manifest = _global_rules.load_global_rules(rules_path)

    assert manifest is not None and manifest.rules[0].name == "wp-inert-rule"
    assert len(opens) == 1, (
        f"manifest opened {len(opens)}x — any open beyond the lock-owner "
        f"handle cannot read the mandatorily-locked region on Windows"
    )


# --- Registry sidecar mutation lock (Windows strategy) ---------------------
#
# On Windows the registry file itself cannot be the lock target:
# `msvcrt` byte-range locks are mandatory, and `os.replace` fails on any
# path that has an open handle — so lock-the-data-file + atomic-replace
# (the POSIX shape) breaks on EVERY registry mutation. The Windows
# strategy locks a `<name>.lock` sidecar instead, leaving the data file
# handle-free during `os.replace`.


def test_registry_sidecar_mutation_updates_data_file(
    tmp_path: Path, sidecar_mode: None
) -> None:
    path = tmp_path / "registered-skills.json"
    assert registry.mark_outside_root(path, cwd_root="/Users/x/proj") is True
    assert registry.mark_outside_root(path, cwd_root="/Users/x/proj") is False
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["seen_outside_roots"] == ["/Users/x/proj"]


def test_registry_sidecar_lock_targets_sidecar_not_data_file(
    tmp_path: Path, sidecar_mode: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exclusive lock must be taken on `<name>.lock`, never on the
    registry file — an open handle on the registry during `os.replace`
    is exactly the Windows failure this strategy exists to avoid."""
    path = tmp_path / "registered-skills.json"
    locked_inos: list[int] = []
    real_acquire = _platform.acquire_exclusive_lock

    def recording_acquire(fd: int) -> None:
        locked_inos.append(os.fstat(fd).st_ino)
        real_acquire(fd)

    monkeypatch.setattr(_platform, "acquire_exclusive_lock", recording_acquire)
    registry.mark_outside_root(path, cwd_root="/Users/x/proj")

    sidecar = path.with_name(path.name + ".lock")
    assert sidecar.exists(), "sidecar lock file was never created"
    assert locked_inos, "no exclusive lock was taken at all"
    data_ino = path.stat().st_ino
    sidecar_ino = sidecar.stat().st_ino
    assert all(ino == sidecar_ino for ino in locked_inos), (
        "exclusive lock was taken on the data file, not the sidecar"
    )
    assert data_ino not in locked_inos


def test_registry_sidecar_flow_equivalent_to_posix_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same mutation sequence under both strategies → identical JSON."""
    posix_path = tmp_path / "posix" / "registered-skills.json"
    win_path = tmp_path / "win" / "registered-skills.json"

    def run_sequence(path: Path) -> dict:
        registry.mark_outside_root(path, cwd_root="/Users/x/proj")
        registry.register_session(
            path, session_id="s-1", now_iso="2026-07-04T00:00:00.000Z"
        )
        registry.mark_global_absent(path, cwd_root="/Users/x/proj")
        return json.loads(path.read_text(encoding="utf-8"))

    monkeypatch.setattr(
        _platform, "USE_SIDECAR_MUTATION_LOCK", False, raising=False
    )
    posix_doc = run_sequence(posix_path)
    monkeypatch.setattr(
        _platform, "USE_SIDECAR_MUTATION_LOCK", True, raising=False
    )
    win_doc = run_sequence(win_path)
    assert win_doc == posix_doc


# --- Override-store sidecar mutation lock (Windows strategy) ---------------
#
# `add_override`/`consume_override` share the registry's failure shape on
# Windows: exclusive lock on the data fd, then atomic rename over the
# still-open path. Same sidecar treatment, same invariants.


def test_override_store_sidecar_round_trip(
    tmp_path: Path, sidecar_mode: None
) -> None:
    path = tmp_path / "accept-stale-overrides.json"
    consumer_block.add_override(
        path,
        consumer_block.AcceptStaleOverride(
            contract_name="c-1", captured_at="2026-07-04T00:00:00.000Z"
        ),
    )
    assert consumer_block.consume_override(path, "c-1") is True
    assert consumer_block.consume_override(path, "c-1") is False  # single-use


def test_override_store_sidecar_lock_targets_sidecar_not_data_file(
    tmp_path: Path, sidecar_mode: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "accept-stale-overrides.json"
    locked_inos: list[int] = []
    real_acquire = _platform.acquire_exclusive_lock

    def recording_acquire(fd: int) -> None:
        locked_inos.append(os.fstat(fd).st_ino)
        real_acquire(fd)

    monkeypatch.setattr(_platform, "acquire_exclusive_lock", recording_acquire)
    consumer_block.add_override(
        path,
        consumer_block.AcceptStaleOverride(
            contract_name="c-1", captured_at="2026-07-04T00:00:00.000Z"
        ),
    )
    consumer_block.consume_override(path, "c-1")

    sidecar = path.with_name(path.name + ".lock")
    assert sidecar.exists(), "sidecar lock file was never created"
    assert locked_inos, "no exclusive lock was taken at all"
    sidecar_ino = sidecar.stat().st_ino
    assert all(ino == sidecar_ino for ino in locked_inos), (
        "exclusive lock was taken on the override store, not the sidecar"
    )
    assert path.stat().st_ino not in locked_inos


def test_override_store_sidecar_equivalent_to_posix_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run_sequence(path: Path) -> tuple[bool, bool, str]:
        consumer_block.add_override(
            path,
            consumer_block.AcceptStaleOverride(
                contract_name="c-1", captured_at="2026-07-04T00:00:00.000Z"
            ),
        )
        consumer_block.add_override(
            path,
            consumer_block.AcceptStaleOverride(
                contract_name="c-2",
                captured_at="2026-07-04T00:00:00.000Z",
                expires_at="2026-07-05T00:00:00.000Z",
            ),
        )
        first = consumer_block.consume_override(path, "c-1")
        second = consumer_block.consume_override(path, "c-1")
        return first, second, path.read_text(encoding="utf-8")

    monkeypatch.setattr(
        _platform, "USE_SIDECAR_MUTATION_LOCK", False, raising=False
    )
    posix_result = run_sequence(tmp_path / "posix" / "store.json")
    monkeypatch.setattr(
        _platform, "USE_SIDECAR_MUTATION_LOCK", True, raising=False
    )
    win_result = run_sequence(tmp_path / "win" / "store.json")
    assert win_result == posix_result


def test_override_store_sidecar_missing_store_consume_returns_false(
    tmp_path: Path, sidecar_mode: None
) -> None:
    assert (
        consumer_block.consume_override(tmp_path / "absent.json", "c-1") is False
    )


def test_registry_sidecar_corrupt_data_file_raises(
    tmp_path: Path, sidecar_mode: None
) -> None:
    """Corruption detection must be strategy-independent — the sidecar
    read path shares the parse+validate gate with the POSIX path."""
    path = tmp_path / "registered-skills.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RegistryCorruptError):
        registry.mark_outside_root(path, cwd_root="/Users/x/proj")
