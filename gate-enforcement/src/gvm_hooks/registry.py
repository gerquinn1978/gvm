"""`~/.claude/gvm/registered-skills.json` registry — P2-C04.

Implements ADR-RT-009 with the canonical `_platform`-lock-protected
read-modify-write pattern + atomic-write-via-temp + DR3-C16 TOCTOU
re-stat. P3-C02 (audit writer wholesale-replacement) will adopt the
same pattern from `_with_exclusive_lock` here. Locking goes through
`_platform` (ADR-CC-004) — never `fcntl` directly, which does not
exist on Windows and would kill the whole import graph there.

Three top-level fields per the schema:
- `skills` — auto-registered skill entries with manifest hash + timestamps.
- `sessions` — session_id → first-fire ISO-8601 ms-precision timestamp
  (DR6-C6).
- `seen_outside_roots` — cwd-roots that produced `outside-enabled-roots`
  (ADR-RT-008c first-seen warning).
- `seen_global_absent` — cwd-roots that produced `global-manifest-absent`
  (P41-C03, ADR-RT-018 §4 first-seen warning). Optional/tolerant: absent in
  any pre-P41-C03 registry, loaded with an empty default and NO schema bump.

Out of scope (deferred):
- Stage-3 dispatch wiring → P2-C05+.
- `unregister` CLI subcommand (the function `unregister_skill` is here;
  the CLI wrapper lands in P2-C05).
- Stale `sessions` pruning → later observability chunk.

DR6-C14 — Intentional reset side-effect: deleting the registry file
clears `skills` AND `sessions` AND `seen_outside_roots` together.
The next fire re-fires first-seen warnings and captures fresh
`session_start_ts` for any pre-existing `session_id`.
"""

from __future__ import annotations

import contextlib
import sys
import hashlib
import json
import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from gvm_hooks import _platform
from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks.errors import RegistryCorruptError
from gvm_hooks._paths import UTF8_BOM


# Per-artefact schema; the three artefacts (registered-skills.json,
# config.toml, SKILL.rules.toml) version INDEPENDENTLY. R10 I-3:
# do NOT consolidate — a future bump in one schema must not propagate.
# v2 added 2026-05-25 (P10-C02) per ADR-RT-017: SkillEntry gains
# rule_enforcement_history for the warn→block promotion guard.
_SUPPORTED_SCHEMA_VERSIONS: frozenset[int] = frozenset({1, 2})

_CURRENT_SCHEMA_VERSION: int = 2

_FILE_MODE = 0o600

_OPEN_FLAGS = os.O_RDWR | os.O_CREAT


# --- Dataclasses ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SkillEntry:
    """A single registered skill's record in `registered-skills.json`.

    `rule_enforcement_history` (v2, ADR-RT-017): maps `rule_name → "warn"|
    "block"` with the last-successfully-evaluated enforcement for each rule.
    Defaults to empty `MappingProxyType({})` for v1 entries that have not
    yet been migrated AND for v2 skills with no rules ever evaluated.
    """

    manifest_path: Path
    last_seen_hash: str
    first_registered_ts: str
    last_seen_ts: str
    rule_enforcement_history: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )


@dataclass(frozen=True, slots=True)
class Registry:
    """Parsed + validated registry payload.

    All mappings are read-only (`MappingProxyType`); callers may not mutate.
    """

    schema_version: int
    skills: Mapping[str, SkillEntry]
    sessions: Mapping[str, str]
    seen_outside_roots: tuple[str, ...]
    # P41-C03 (ADR-RT-018 §4): cwd-roots that produced `global-manifest-absent`
    # (first-seen warning). Sibling of `seen_outside_roots`; tolerant default so
    # a pre-P41-C03 registry loads clean with NO schema-version bump (the field
    # versions independently per the registry's own optional-field convention,
    # exactly like `rule_enforcement_history` for v1→v2).
    seen_global_absent: tuple[str, ...] = ()

    @classmethod
    def empty(cls) -> Registry:
        return cls(
            schema_version=1,
            skills=MappingProxyType({}),
            sessions=MappingProxyType({}),
            seen_outside_roots=(),
            seen_global_absent=(),
        )


# --- Public API: pure functions ------------------------------------------


def load_registry(path: Path) -> Registry:
    """Read + validate the registry file.

    File-missing → returns empty `Registry` (DR6-C14: deletion is the
    intentional reset path).

    Raises:
        RegistryCorruptError: malformed JSON or schema violation, with
            discriminating message naming `path:field:expected:got`.
    """
    if not path.exists():
        return Registry.empty()
    raw = path.read_bytes()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RegistryCorruptError(
            f"{path}: file is not valid UTF-8 ({exc.reason} at byte {exc.start})"
        ) from exc
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryCorruptError(f"{path}: malformed JSON: {exc}") from exc
    return _validate_registry(doc, path)


def lookup_skill(registry: Registry, skill_id: str) -> SkillEntry | None:
    """Pure accessor — returns `None` if not present."""
    return registry.skills.get(skill_id)


def compute_manifest_hash(manifest_path: Path) -> str:
    """sha256 hex of the manifest's bytes. Pure; no flock."""
    return hashlib.sha256(manifest_path.read_bytes()).hexdigest()


# --- Public API: flock-protected read-modify-write -----------------------


def register_session(path: Path, *, session_id: str, now_iso: str) -> str:
    """Idempotent record of a session's first-fire timestamp (DR6-C6).

    Returns the canonical `session_start_ts`: the existing value if
    `session_id` is present, else `now_iso` after persisting it.
    """
    with _with_exclusive_lock(path) as locked_doc:
        sessions = locked_doc.setdefault("sessions", {})
        existing = sessions.get(session_id)
        if existing is not None:
            return existing
        sessions[session_id] = now_iso
        _atomic_write(path, locked_doc)
        return now_iso


def register_skill(
    path: Path,
    *,
    skill_id: str,
    manifest_path: Path,
    manifest_hash: str,
    now_iso: str,
) -> None:
    """Auto-register a skill or refresh its `last_seen_hash` + `last_seen_ts`."""
    with _with_exclusive_lock(path) as locked_doc:
        skills = locked_doc.setdefault("skills", {})
        existing = skills.get(skill_id)
        if existing is None:
            skills[skill_id] = {
                "manifest_path": str(manifest_path),
                "last_seen_hash": manifest_hash,
                "first_registered_ts": now_iso,
                "last_seen_ts": now_iso,
            }
        else:
            existing["manifest_path"] = str(manifest_path)
            existing["last_seen_hash"] = manifest_hash
            existing["last_seen_ts"] = now_iso
        _atomic_write(path, locked_doc)


def unregister_skill(path: Path, *, skill_id: str) -> None:
    """No-op if the skill is not registered. DR6-C14 documents that
    intentional removal of all state is via deleting the registry file;
    this CLI-driven path is the per-skill safety valve."""
    with _with_exclusive_lock(path) as locked_doc:
        skills = locked_doc.setdefault("skills", {})
        if skill_id in skills:
            del skills[skill_id]
            _atomic_write(path, locked_doc)


def mark_outside_root(path: Path, *, cwd_root: str) -> bool:
    """Returns `True` if `cwd_root` is first-seen (caller emits stderr),
    `False` if it has already been recorded.

    Per ADR-RT-008c: the registry is the single home for cwd-root
    first-seen state so it shares the registry's lock window.
    """
    with _with_exclusive_lock(path) as locked_doc:
        roots = locked_doc.setdefault("seen_outside_roots", [])
        if cwd_root in roots:
            return False
        roots.append(cwd_root)
        _atomic_write(path, locked_doc)
        return True


def mark_global_absent(path: Path, *, cwd_root: str) -> bool:
    """Returns `True` if `cwd_root` is first-seen for global-manifest absence
    (caller emits the stderr warning), `False` if already recorded.

    P41-C03 (ADR-RT-018 §4): exact mirror of `mark_outside_root`. The registry
    is the single home for first-seen state so this shares the registry's lock
    window. `setdefault([])` tolerates a pre-P41-C03 registry that has no
    `seen_global_absent` key (no schema bump — see `Registry.seen_global_absent`).

    DR6-C14 parity: deleting the registry clears this set too — the next fire
    re-fires the first-seen warning for any cwd-root.
    """
    with _with_exclusive_lock(path) as locked_doc:
        roots = locked_doc.setdefault("seen_global_absent", [])
        if cwd_root in roots:
            return False
        roots.append(cwd_root)
        _atomic_write(path, locked_doc)
        return True


# --- Lock + atomic-write seam (P3-C02 will reuse this) ------------------


_TOCTOU_RETRY_BUDGET = 3
"""Max re-open attempts in _with_exclusive_lock if rotation keeps racing.

Pathological-case bound (registry sees low contention; this caps the loop
at 3 to prevent unbounded retries on a misbehaving filesystem). Code-review
finding C-8 (R8 dual review): a single re-open could itself land on another
archive if a second rotation happened in the close\u2192open window.
"""


def _doc_from_bytes(raw: bytes, path: Path) -> dict[str, Any]:
    """Parse+validate registry bytes into a mutable doc.

    Shared gate for BOTH mutation-lock strategies (POSIX fd-read and
    Windows sidecar path-read) so corruption detection cannot drift
    between platforms. Empty input (absent or fresh file) yields the
    default empty doc.
    """
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    if not raw:
        return {
            "schema_version": 1,
            "skills": {},
            "sessions": {},
            "seen_outside_roots": [],
            "seen_global_absent": [],
        }
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RegistryCorruptError(
            f"{path}: file is not valid UTF-8 ({exc.reason} at byte {exc.start})"
        ) from exc
    try:
        doc: dict[str, Any] = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryCorruptError(f"{path}: malformed JSON: {exc}") from exc
    # Validate before yielding — if the existing file is corrupt, we
    # don't want to overwrite it with a fresh dict that hides the
    # corruption. Validation returns a frozen Registry; callers get the
    # raw dict so they can mutate. The validation above is the gate.
    _validate_registry(doc, path)
    return doc


@contextlib.contextmanager
def _with_sidecar_lock(path: Path) -> Iterator[dict[str, Any]]:
    """Windows mutation-lock strategy (`_platform.sidecar_exclusive_lock`).

    The registry file itself is NEVER opened for locking here: `msvcrt`
    locks are mandatory and `os.replace` fails on a path with any open
    handle, so the POSIX lock-the-data-file shape would break every
    mutation on Windows. Holding the sidecar, the data file is read via
    a short-lived handle (closed before the caller's `_atomic_write`),
    and the DR3-C16 TOCTOU re-stat loop is unnecessary — the lock
    target is never renamed or replaced.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with _platform.sidecar_exclusive_lock(path, mode=_FILE_MODE):
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raw = b""  # absent file → default empty doc (DR6-C14 reset path)
        yield _doc_from_bytes(raw, path)


@contextlib.contextmanager
def _with_exclusive_lock(path: Path) -> Iterator[dict[str, Any]]:
    """Acquire the platform-selected mutation lock (the registry file on
    POSIX; its `.lock` sidecar on Windows), yield a fresh-read doc.

    Strategy dispatch: on Windows (`_platform.USE_SIDECAR_MUTATION_LOCK`)
    the lock target is a `<name>.lock` sidecar — see `_with_sidecar_lock`.
    The POSIX flow below is unchanged from its review-hardened shape.

    The registry file itself is the lock target (mode 0o600). Lock
    acquisition is the bounded `_platform` poll (ADR-CC-004) — on
    deadline exhaustion it raises `TimeoutError`, which callers already
    route through their `except (RegistryCorruptError, OSError)`
    handlers (`TimeoutError` is an `OSError` subclass). After
    acquiring the lock we re-stat to detect rotation between `os.open`
    and the lock (DR3-C16). If the open `fd`'s inode no longer matches
    the on-disk file we close and re-open, bounded by
    `_TOCTOU_RETRY_BUDGET` to defend against pathological repeated
    rotation.

    The disk_ino is None branch (file deleted between our open and the
    stat call) is treated as "no rotation \u2014 our O_CREAT-opened fd is
    the freshly-created file, nothing to re-open against". This matches
    DR6-C14 (registry deletion is the intentional-reset path; the next
    fire reads an empty doc from the new fd).

    The yielded doc is a mutable dict the caller may modify in-place.
    Callers MUST persist via `_atomic_write` while still inside the
    context (the lock releases on context exit).
    """
    # Attribute read at call time (not import time) so tests can force
    # the Windows strategy from POSIX via monkeypatch.
    if _platform.USE_SIDECAR_MUTATION_LOCK:
        with _with_sidecar_lock(path) as doc:
            yield doc
        return

    path.parent.mkdir(parents=True, exist_ok=True)

    fd = os.open(path, _OPEN_FLAGS, _FILE_MODE)
    fd_open = True  # I-6 fix: sentinel guards against double-close in finally.
    try:
        _platform.acquire_exclusive_lock(fd)
        # DR3-C16 + C-8 fix \u2014 bounded re-stat loop. After lock
        # acquisition, if the file was rotated/replaced our fd points
        # to the archive. Re-open + re-lock + re-stat. Repeat up to
        # _TOCTOU_RETRY_BUDGET times before giving up.
        for _ in range(_TOCTOU_RETRY_BUDGET):
            try:
                disk_ino = path.stat().st_ino
            except FileNotFoundError:
                # I-5 fix: file deleted between open and stat. Our
                # O_CREAT-opened fd already has the new (empty) file
                # bound. No re-open needed; loop exits.
                disk_ino = None
            if disk_ino is None or os.fstat(fd).st_ino == disk_ino:
                break  # converged \u2014 fd matches on-disk file
            # Mismatch: rotate happened. Release + close + re-open + re-lock.
            _platform.release_lock(fd)
            # R10 I-10: set fd_open=False BEFORE os.close so a raise in
            # os.close (NFS edge) doesn't leave a stale fd_open=True
            # triggering double-close in the outer finally.
            fd_open = False
            os.close(fd)
            fd = os.open(path, _OPEN_FLAGS, _FILE_MODE)
            fd_open = True
            _platform.acquire_exclusive_lock(fd)
        else:
            # R9 I-2 fix: budget exhausted with fd still mismatched.
            # Previously fell through silently with a stale fd \u2014 risk of
            # overwriting the registry with archived data. Per ADR-RT-008c
            # fail-closed: surface as RegistryCorruptError so the dispatch
            # caller can route it through `_emit_post_stage1_error` rather
            # than silently mutate.
            # R10 I-10: set fd_open=False BEFORE os.close, same reason as above.
            _platform.release_lock(fd)
            fd_open = False
            os.close(fd)
            raise RegistryCorruptError(
                f"{path}: TOCTOU re-stat budget ({_TOCTOU_RETRY_BUDGET}) "
                f"exhausted; rotation race exceeded retry bound"
            )

        # Read fresh. We don't use load_registry because the lock target
        # IS the file we'd otherwise re-open; reading via the open fd
        # avoids a second open call inside the lock window.
        os.lseek(fd, 0, os.SEEK_SET)
        raw = b""
        while chunk := os.read(fd, 65536):
            raw += chunk
        yield _doc_from_bytes(raw, path)
    finally:
        # I-6 fix: the fd_open sentinel prevents a double-close if the
        # re-open path failed mid-cycle (e.g. ENOENT on the second open).
        # BC-1 sibling of P3-C02 I-1: when the body raised (in-flight
        # exception present), a raise from flock(LOCK_UN) would shadow
        # the original exception (RegistryCorruptError → OSError). When
        # the body exited cleanly, propagate the release error as usual.
        if fd_open:
            if sys.exc_info()[0] is not None:
                try:
                    _platform.release_lock(fd)
                except OSError:
                    pass  # best-effort; in-flight exception is the signal
                os.close(fd)
            else:
                try:
                    _platform.release_lock(fd)
                finally:
                    os.close(fd)


def _atomic_write(path: Path, doc: dict[str, Any]) -> None:
    """Serialise `doc` to JSON bytes and atomically write to `path`.

    Thin wrapper over `_atomic.atomic_write_bytes` (P9-C03 DRY closure)
    delegating the lock-write-fsync-rename-fsyncdir durability recipe
    (Kleppmann, *DDIA* Ch. 7). This wrapper preserves the
    JSON-serialisation contract callers depend on.
    """
    body = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    atomic_write_bytes(path, body, mode=_FILE_MODE)


# --- Schema validation ---------------------------------------------------


def _validate_registry(doc: Any, path: Path) -> Registry:
    if not isinstance(doc, dict):
        raise RegistryCorruptError(
            f"{path}: top-level value must be an object; got {type(doc).__name__}"
        )

    schema_version = doc.get("schema_version")
    # `bool` is an `int` subclass and `True == 1`, so `True in {1, 2}` is True —
    # guard the type axis before the membership check, or `"schema_version": true`
    # silently loads as v1. Mirrors config.py/manifest.py `_validate_schema_version`
    # (Brooks: the three versioned-JSON loaders must reject types identically).
    # `None` (missing key — registry tolerates it via `.get`, unlike the siblings)
    # short-circuits to the existing "unknown schema_version" path below, unchanged.
    # None (missing key) short-circuits — it must reach the "unknown version"
    # membership check below, not this type error. For a present value, use the
    # canonical sibling idiom (config.py/manifest.py): reject non-int OR bool.
    if schema_version is not None and (
        not isinstance(schema_version, int) or isinstance(schema_version, bool)
    ):
        raise RegistryCorruptError(
            f"{path}: 'schema_version' must be an integer; "
            f"got {type(schema_version).__name__} ({schema_version!r})"
        )
    if schema_version not in _SUPPORTED_SCHEMA_VERSIONS:
        raise RegistryCorruptError(
            f"{path}: unknown 'schema_version' {schema_version!r}; "
            f"supported: {sorted(_SUPPORTED_SCHEMA_VERSIONS)}"
        )

    skills_raw = doc.get("skills", {})
    if not isinstance(skills_raw, dict):
        raise RegistryCorruptError(
            f"{path}: 'skills' must be an object; got {type(skills_raw).__name__}"
        )
    skills: dict[str, SkillEntry] = {}
    for skill_id, entry in skills_raw.items():
        skills[skill_id] = _validate_skill_entry(entry, skill_id, path)

    sessions_raw = doc.get("sessions", {})
    if not isinstance(sessions_raw, dict):
        raise RegistryCorruptError(
            f"{path}: 'sessions' must be an object; got {type(sessions_raw).__name__}"
        )
    sessions: dict[str, str] = {}
    for sess_id, ts in sessions_raw.items():
        if not isinstance(ts, str):
            raise RegistryCorruptError(
                f"{path}: 'sessions[{sess_id!r}]' must be a string timestamp; "
                f"got {type(ts).__name__}"
            )
        sessions[sess_id] = ts

    roots_raw = doc.get("seen_outside_roots", [])
    if not isinstance(roots_raw, list):
        raise RegistryCorruptError(
            f"{path}: 'seen_outside_roots' must be an array of strings; "
            f"got {type(roots_raw).__name__}"
        )
    roots: list[str] = []
    for index, entry in enumerate(roots_raw):
        if not isinstance(entry, str):
            raise RegistryCorruptError(
                f"{path}: 'seen_outside_roots[{index}]' must be a string; "
                f"got {type(entry).__name__}"
            )
        roots.append(entry)

    # P41-C03: `seen_global_absent` — tolerant optional field (absent in any
    # pre-P41-C03 registry). Same array-of-strings shape + per-element string
    # validation as `seen_outside_roots`.
    absent_raw = doc.get("seen_global_absent", [])
    if not isinstance(absent_raw, list):
        raise RegistryCorruptError(
            f"{path}: 'seen_global_absent' must be an array of strings; "
            f"got {type(absent_raw).__name__}"
        )
    absent: list[str] = []
    for index, entry in enumerate(absent_raw):
        if not isinstance(entry, str):
            raise RegistryCorruptError(
                f"{path}: 'seen_global_absent[{index}]' must be a string; "
                f"got {type(entry).__name__}"
            )
        absent.append(entry)

    return Registry(
        schema_version=schema_version,
        skills=MappingProxyType(skills),
        sessions=MappingProxyType(sessions),
        seen_outside_roots=tuple(roots),
        seen_global_absent=tuple(absent),
    )


_SKILL_ENTRY_FIELDS: tuple[str, ...] = (
    "manifest_path",
    "last_seen_hash",
    "first_registered_ts",
    "last_seen_ts",
)


def _validate_skill_entry(entry: Any, skill_id: str, path: Path) -> SkillEntry:
    if not isinstance(entry, dict):
        raise RegistryCorruptError(
            f"{path}: skill {skill_id!r} entry must be an object; "
            f"got {type(entry).__name__}"
        )
    for field_name in _SKILL_ENTRY_FIELDS:
        if field_name not in entry:
            raise RegistryCorruptError(
                f"{path}: skill {skill_id!r} entry missing required field {field_name!r}"
            )
        value = entry[field_name]
        if not isinstance(value, str) or not value:
            raise RegistryCorruptError(
                f"{path}: skill {skill_id!r} field {field_name!r} must be a non-empty string"
            )

    # v2 (ADR-RT-017): rule_enforcement_history is optional with empty default
    # so v1 entries (which lack it) and freshly-registered v2 entries (which
    # have no rules evaluated yet) both load cleanly. When present it MUST be a
    # mapping of rule_name (str) → enforcement-literal (one of "warn"|"block").
    history_raw = entry.get("rule_enforcement_history", {})
    if not isinstance(history_raw, dict):
        raise RegistryCorruptError(
            f"{path}: skill {skill_id!r} field 'rule_enforcement_history' "
            f"must be an object; got {type(history_raw).__name__}"
        )
    history: dict[str, str] = {}
    for rule_name, recorded in history_raw.items():
        if not isinstance(rule_name, str) or not rule_name:
            raise RegistryCorruptError(
                f"{path}: skill {skill_id!r} 'rule_enforcement_history' key "
                f"must be a non-empty string; got {rule_name!r}"
            )
        if recorded not in ("warn", "block"):
            raise RegistryCorruptError(
                f"{path}: skill {skill_id!r} 'rule_enforcement_history[{rule_name!r}]' "
                f"must be 'warn' or 'block'; got {recorded!r}"
            )
        history[rule_name] = recorded

    return SkillEntry(
        manifest_path=Path(entry["manifest_path"]),
        last_seen_hash=entry["last_seen_hash"],
        first_registered_ts=entry["first_registered_ts"],
        last_seen_ts=entry["last_seen_ts"],
        rule_enforcement_history=MappingProxyType(history),
    )


# --- v1 → v2 migration + history advancement (ADR-RT-017, P10-C02) -------


def migrate_registry_v1_to_v2(registry_path: Path) -> None:
    """Idempotent v1→v2 migration per ADR-RT-017 / GE-34.

    On v2 (or higher): no-op — returns without acquiring the flock or
    rewriting. This is the explicit idempotency contract (R10 Panel D Minor
    fix); subsequent loads see the cached version and skip the migration
    work entirely.

    On v1: acquires the registry exclusive lock (flock — same path as
    `register_skill` / `register_session`), rewrites with
    `schema_version=2`, and adds empty `rule_enforcement_history: {}` to
    every existing skill entry. The flock prevents a torn write under
    two concurrent dispatches both detecting v1 (R10 Panel C Minor fix
    — Migration lock discipline).

    File-missing → no-op (DR6-C14: registry deletion is the intentional
    reset path; the next call to `load_registry` returns an empty Registry).
    """
    if not registry_path.exists():
        return

    # Cheap pre-check: read the schema_version field without the lock. If
    # already v2+, return immediately — no lock, no write. The pre-check
    # races with concurrent migration but is safe: a v1 file may race with
    # another writer who has already taken the lock and is rewriting to v2,
    # in which case the worst outcome is we enter the locked-rewrite branch,
    # acquire the lock AFTER they release, observe v2 inside the lock, and
    # exit without writing.
    raw = registry_path.read_bytes()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    if not raw:
        return
    # Pre-check: peek at schema_version without the flock so v2+ registries
    # avoid the lock acquisition entirely. Corruption MUST surface here
    # (per feedback_no_silent_suppression + Nygard fail-closed posture):
    # silently returning on a parse failure would mask the corruption
    # behind a misleading "registry read failed" error from the next
    # load_registry call, defeating diagnosis. Re-raise as the same typed
    # exception load_registry uses so the dispatch error-routing is
    # uniform.
    try:
        peek = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise RegistryCorruptError(
            f"{registry_path}: file is not valid UTF-8 "
            f"({exc.reason} at byte {exc.start}) "
            f"(detected at migration pre-check)"
        ) from exc
    except json.JSONDecodeError as exc:
        raise RegistryCorruptError(
            f"{registry_path}: malformed JSON: {exc} (detected at migration pre-check)"
        ) from exc
    if not isinstance(peek, dict):
        raise RegistryCorruptError(
            f"{registry_path}: top-level value must be an object; "
            f"got {type(peek).__name__} (detected at migration pre-check)"
        )
    peek_version = peek.get("schema_version", 1)
    # Guard the type before the `>= 2` comparison (P9-C07, same defect class as
    # _validate_registry): a string version raises TypeError on `"2" >= 2`, and a
    # float silently mis-classifies (`2.0 >= 2` → treat-as-v2 skip). `bool` is an
    # int subclass so it must be rejected explicitly. Missing key → default 1 (int),
    # which flows through to the v1 migration body unchanged.
    if isinstance(peek_version, bool) or not isinstance(peek_version, int):
        raise RegistryCorruptError(
            f"{registry_path}: 'schema_version' must be an integer; "
            f"got {type(peek_version).__name__} ({peek_version!r}) "
            f"(detected at migration pre-check)"
        )
    if peek_version >= 2:
        return

    with _with_exclusive_lock(registry_path) as locked_doc:
        # Re-check under the lock — another process may have just rewritten
        # to v2 between our pre-check and the lock acquisition. Idempotent
        # short-circuit covers that race.
        if locked_doc.get("schema_version", 1) >= 2:
            return
        skills = locked_doc.setdefault("skills", {})
        for _skill_id, entry in skills.items():
            # Unreachable in normal operation: `_with_exclusive_lock`'s
            # `_validate_registry` step runs before yielding and raises
            # `RegistryCorruptError` on a non-dict skill entry, so we
            # never see one here. The isinstance guard is a defence-in-
            # depth residual for any future refactor that bypasses the
            # lock's validation step (Fagan: defensive code must match
            # the actual invariant, not the comment's wishful version).
            if not isinstance(entry, dict):
                continue
            entry.setdefault("rule_enforcement_history", {})
        locked_doc["schema_version"] = _CURRENT_SCHEMA_VERSION
        _atomic_write(registry_path, locked_doc)


def advance_promotion_history(
    registry_path: Path,
    *,
    skill_id: str,
    rule_name: str,
    new_enforcement: str,
) -> None:
    """Record a rule's enforcement as the last-successfully-evaluated value.

    Called from dispatch stage-6 AFTER a successful `audit.writer.append`
    drains the per-rule entry from the `pending_promotion` set. Per
    ADR-RT-017 line 737: history advances ONLY on observable evaluation
    evidence, never on stage-4 admission alone. If stage 5 or 6 fail
    for any rule, this function is NOT called for that rule, and the
    next manifest-load sees the prior enforcement so the guard fires
    again.

    Flock-protected via the existing `_with_exclusive_lock`. Creates the
    `rule_enforcement_history` key with empty dict if absent (defensive
    against any skill entry that survived a partial migration).
    """
    if new_enforcement not in ("warn", "block"):
        raise ValueError(
            f"new_enforcement must be 'warn' or 'block'; got {new_enforcement!r}"
        )
    with _with_exclusive_lock(registry_path) as locked_doc:
        skills = locked_doc.setdefault("skills", {})
        entry = skills.get(skill_id)
        if entry is None:
            # No registered skill yet — nothing to record. The next
            # register_skill call will create the entry; the next
            # advance_promotion_history call after that will land.
            return
        if not isinstance(entry, dict):
            # Corrupt entry survived past `_with_exclusive_lock`'s
            # validation (defence-in-depth — should be unreachable).
            # Surface the gap on stderr so the operator has a
            # discriminating signal; otherwise the guard refires on
            # every subsequent dispatch with no explanation of why
            # `confirm-ready` didn't unblock it.
            sys.stderr.write(
                f"gvm-hooks: promotion-history: skill {skill_id!r} entry "
                f"is corrupt ({type(entry).__name__}); history for rule "
                f"{rule_name!r} not written\n"
            )
            return
        history = entry.setdefault("rule_enforcement_history", {})
        history[rule_name] = new_enforcement
        _atomic_write(registry_path, locked_doc)
