"""Session-baseline capture / read / cleanup — P7-C05 (Slice I foundation).

Implements cross-skill-contracts ADR-CS-002b: baseline values are written
to `~/.claude/gvm/baselines/<skill_id>-<session_id>.json` at the first
PreToolUse of a session and read at tail-check (Stop). The file is deleted
after tail-checks read it (best-effort; orphans age out via the operator
CLI `gvm-hooks baselines clean --older-than 7d`).

Wire format per cross-skill-contracts §5.1:

  BaselineFile  = {session_id, skill_id, captured_at, baselines}
  BaselineState = {existed, line_count, file_hash}

Glob expansion (§5.1): zero-match globs produce ONE sentinel
`BaselineState(existed=False, ...)` keyed by the literal glob string so
the tail-check runner can distinguish 'glob never resolved' from
'no entry recorded'.

Path normalisation (DR5-I9 / DR6-C9): mapping keys are POSIX-form
relative paths derived from each artefact spec. The single normaliser
`normalise_artefact_path` is used by both writer (insert) and reader
(lookup) — caller-side absolute paths and Windows-style backslashes
collapse to identical keys.

Consumer: P7-C09 `tail_check.run_all` reads `BaselineFile.baselines`
directly. This module is an internal helper — no CLI surface.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, Mapping

from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks._paths import UTF8_BOM, default_baselines_dir, iso_now
from gvm_hooks.errors import BaselineFileCorruptError

_GLOB_METACHARS = frozenset("*?[")
_WINDOWS = sys.platform == "win32"


@dataclass(frozen=True, slots=True)
class BaselineState:
    """Per-artefact baseline entry (cross-skill-contracts §5.1).

    `existed=False` means the artefact was absent at capture-time OR was
    not readable (broken symlink, permission-denied). When `existed=False`,
    both `line_count` and `file_hash` are `None`.
    """

    existed: bool
    line_count: int | None
    file_hash: str | None


@dataclass(frozen=True, slots=True)
class BaselineFile:
    """Top-level wire format (cross-skill-contracts §5.1)."""

    session_id: str
    skill_id: str
    captured_at: str
    baselines: Mapping[str, BaselineState]


def is_baseline_capture_trigger(event: str) -> bool:
    """Return True iff `event` will trigger baseline capture.

    Single source of truth shared by:

    - ``manifest._check_baseline_capture_reachability`` — manifest-load
      fail-fast: rejects growth-style tail-checks declared alongside
      manifests whose rules never trigger capture.
    - ``runtime._maybe_capture_baselines`` — runtime trigger: invoked at
      first matching event.

    Both sites previously hard-coded the precondition independently and
    disagreed (manifest admitted ``PostToolUse``; runtime fired only on
    ``PreToolUse``), so a growth-style + PostToolUse-only manifest
    silently ran with no baseline (code-review-012 IMP-2).

    The rule: capture happens at ``PreToolUse`` only, because a baseline
    is by definition the *pre-mutation* state of an artefact. Capturing
    at PostToolUse would baseline post-mutation state and invert the
    semantics. The predicate accepts both the bare event kind
    (``"PreToolUse"``) and the manifest's tool-suffixed form
    (``"PreToolUse:Read"``).
    """
    return event.startswith("PreToolUse")


def normalise_artefact_path(raw: str) -> str:
    """Return the POSIX-form relative path key for `raw`.

    Per DR5-I9 / DR6-C9: forward slashes, no trailing slash, no leading
    `./`, case-preserving on POSIX, case-insensitive on Windows (lowered
    so a Windows manifest writing `Docs/Note.md` and a reader looking up
    `docs/note.md` resolve to the same key — NTFS is case-insensitive).
    Backslash inputs (Windows-style) collapse to forward slashes.
    Absolute paths are *not* normalised to relative here — the caller
    must convert to relative against `project_root` before keying.
    (This helper is for string-shape normalisation only.)
    """
    s = raw.replace("\\", "/").rstrip("/")
    # `PurePosixPath` collapses `./` and redundant separators while
    # preserving case on the abstract path (DR6-C9 platform branch below).
    p = PurePosixPath(s)
    if p.is_absolute():
        # Caller error — relative key derivation belongs in capture(); we
        # still return a POSIX string so the wire format is consistent.
        out = str(p)
        return out.lower() if _WINDOWS else out
    parts = [part for part in p.parts if part not in ("", ".")]
    if not parts:
        # Preserve glob-only inputs like "*.md". Apply Windows case-fold
        # for consistency — a Windows manifest with `*.MD` should match
        # the same key on subsequent lookups.
        return s.lower() if _WINDOWS else s
    joined = "/".join(parts)
    return joined.lower() if _WINDOWS else joined


def _has_glob_metachars(s: str) -> bool:
    return any(c in _GLOB_METACHARS for c in s)


def _state_for_existing_file(path: Path) -> BaselineState:
    """Read body once; compute line_count + file_hash from raw bytes.

    Line-count semantics (documented choice — see test
    `test_file_without_trailing_newline_counts_physical_lines`): count
    physical lines a human sees, not `wc -l` semantics. Formula:
        count(\\n) + (1 if file is non-empty and last byte != \\n else 0)
    `\\r` alone is NOT treated as a line terminator (CRLF and LF both
    work; classic-Mac CR-only files count as one line).

    OSError handling (pass-1 I-4 fix — `feedback_no_silent_suppression`):
    `FileNotFoundError` is a legitimate `existed=False` (broken symlink
    or missing path). All other `OSError` subclasses (PermissionError,
    IsADirectoryError, EIO, etc.) are surfaced via stderr with the path
    and the errno before falling through to `existed=False` — operators
    must see the suppression even when we honour the spec sentinel
    semantics.
    """
    try:
        body = path.read_bytes()
    except FileNotFoundError:
        return BaselineState(existed=False, line_count=None, file_hash=None)
    except OSError as exc:
        sys.stderr.write(
            f"[gvm-hooks] baseline capture could not read {path}: "
            f"{type(exc).__name__}: {exc}\n"
        )
        return BaselineState(existed=False, line_count=None, file_hash=None)

    line_count = count_lines_for_baseline(body)
    file_hash = hashlib.sha256(body).hexdigest()
    return BaselineState(existed=True, line_count=line_count, file_hash=file_hash)


def count_lines_for_baseline(body: bytes) -> int:
    """Canonical line-count algorithm for baseline + file-line-count parity.

    Both the baseline-capture path (``_state_for_existing_file``) AND the
    Stop-time evaluate path (``assertions.file_line_count._count_lines``)
    MUST use this exact algorithm — divergence produces phantom growth
    on round-trip for CR-only and CR+LF artefacts (P7-C06 review pass 1).

    Rule: count ``b"\\n"`` occurrences; add 1 if the file is non-empty
    and does not end with ``b"\\n"``. ``b"\\r"`` alone is NOT treated as
    a line terminator (so a 3-line classic-Mac file with only CRs
    records as 1 line). The choice is consistent — what matters is that
    both legs of the growth comparison agree.
    """
    newline_count = body.count(b"\n")
    if body and not body.endswith(b"\n"):
        return newline_count + 1
    return newline_count


def _state_for_missing() -> BaselineState:
    return BaselineState(existed=False, line_count=None, file_hash=None)


def _relative_key(target: Path, project_root: Path) -> str:
    """POSIX-form relative key from an absolute or relative path.

    Spec §5.1 line 356: absolute paths MUST NOT be used as keys (the
    same artefact must hash identically regardless of cwd
    absolutisation). Pass-1 M-6 fix: when `target` is outside
    `project_root` (`relative_to` raises `ValueError`), emit a stderr
    warning and fall back to the absolute key form — operators must see
    when the spec invariant is bent (rather than silently violated).
    Callers wiring artefacts outside the project root are responsible
    for catching the warning during dev; P7-C09 may promote this to a
    hard refusal once the dispatcher's responsibility for artefact
    validation is wired.
    """
    try:
        rel = target.relative_to(project_root)
    except ValueError:
        sys.stderr.write(
            f"[gvm-hooks] baseline artefact {target} is outside "
            f"project_root {project_root}; using absolute key (spec §5.1 "
            f"invariant bent — see P7-C09 forward-note)\n"
        )
        rel = target
    return normalise_artefact_path(str(rel))


def _expand_artefact(
    raw: str, project_root: Path
) -> dict[str, BaselineState]:
    """Resolve `raw` against `project_root`.

    Three branches:
      1. Glob → resolve to N paths; emit one entry per match. Zero matches
         → ONE sentinel `BaselineState(existed=False, ...)` keyed by the
         normalised literal glob string (spec §5.1).
      2. Literal path that exists → one entry recording line_count + hash.
      3. Literal path that does not exist → one entry with `existed=False`.

    Pass-1 I-3 fix: normalise `raw` to forward-slash form BEFORE both the
    glob-metachar check and the `project_root.glob` call. Windows authors
    writing `docs\\*.md` in a manifest get the same expansion as POSIX
    authors writing `docs/*.md` — one source of truth (Hunt & Thomas DRY).
    """
    # Normalise once — used for both glob match and key (Hunt & Thomas).
    forward = raw.replace("\\", "/")

    if _has_glob_metachars(forward):
        literal_key = normalise_artefact_path(forward)
        matches = sorted(project_root.glob(forward))
        if not matches:
            return {literal_key: _state_for_missing()}
        out: dict[str, BaselineState] = {}
        for m in matches:
            key = _relative_key(m, project_root)
            out[key] = _state_for_existing_file(m)
        return out

    # Literal path branch.
    target = Path(forward)
    if target.is_absolute():
        absolute = target
    else:
        absolute = project_root / target
    key = _relative_key(absolute, project_root)
    if absolute.is_symlink() and not absolute.exists():
        # Broken symlink — `lstat` succeeds but `read_bytes` would raise.
        # Record `existed=False` per documented choice.
        return {key: _state_for_missing()}
    if not absolute.exists():
        return {key: _state_for_missing()}
    return {key: _state_for_existing_file(absolute)}


def _serialise(bf: BaselineFile) -> bytes:
    payload = {
        "session_id": bf.session_id,
        "skill_id": bf.skill_id,
        "captured_at": bf.captured_at,
        "baselines": {
            key: dataclasses.asdict(state)
            for key, state in bf.baselines.items()
        },
    }
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _baseline_path(
    skill_id: str, session_id: str, baselines_dir: Path | None
) -> Path:
    bdir = baselines_dir if baselines_dir is not None else default_baselines_dir()
    return bdir / f"{skill_id}-{session_id}.json"


def capture(
    skill_id: str,
    session_id: str,
    artefacts: Iterable[str],
    project_root: Path,
    *,
    baselines_dir: Path | None = None,
) -> BaselineFile:
    """Capture baseline state for `artefacts` and write atomic JSON.

    Empty `artefacts` is permitted (deliberate departure from a strict
    McConnell barricade): callers wiring no tail-checks at this skill
    still get a deterministic BaselineFile on disk so the tail-check
    `read` at Stop finds a value rather than `None`. The empty case is
    indistinguishable from "all artefacts resolved to zero matches" —
    the audit trail (captured_at timestamp) is the discriminant.

    Concurrent-write assumption (pass-1 I-1 deferred): the dispatcher
    (P7-C09) is responsible for calling `capture` exactly once per
    (skill_id, session_id) at first-PreToolUse. Two concurrent calls
    with the same session keys would race on the atomic temp file; no
    `flock` is taken here. See `specs/forward-notes.md §P7-C09` for the
    serialisation contract.
    """
    expanded: dict[str, BaselineState] = {}
    for raw in artefacts:
        expanded.update(_expand_artefact(raw, project_root))

    bf = BaselineFile(
        session_id=session_id,
        skill_id=skill_id,
        captured_at=iso_now(),
        baselines=expanded,
    )

    out_path = _baseline_path(skill_id, session_id, baselines_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(out_path, _serialise(bf))
    return bf


def read(
    skill_id: str,
    session_id: str,
    *,
    baselines_dir: Path | None = None,
) -> BaselineFile | None:
    """Load the BaselineFile written by `capture`.

    Returns `None` if no baseline file exists (the spec's Stop-only-skill
    case is rejected at manifest-load time per cross-skill-contracts §5.1;
    `read` returning `None` indicates an honest absence, not an error).

    Schema corruption is NOT swallowed (fail-fast per ADR-RT-010): a
    malformed baseline file is a runtime-substrate invariant violation
    that operators must see. All three corruption modes (invalid UTF-8,
    malformed JSON, schema-shape violations) raise the typed
    `BaselineFileCorruptError` so a single `except
    BaselineFileCorruptError` catch in the dispatcher (P7-C09) routes
    every failure mode through the corruption-handling path (Brooks
    parallel-site consistency with `registry.py`, `config.py`,
    `manifest.py`).
    """
    path = _baseline_path(skill_id, session_id, baselines_dir)
    if not path.exists():
        return None
    # Brooks parallel-site consistency with `registry.py:117-131`,
    # `config.py:71-75`, `manifest.py:122-125`: three-layered tampering
    # defence — BOM strip, UnicodeDecodeError → typed, JSONDecodeError
    # → typed. Pass-3 I-1 closed the UTF-8 layer; pass-2 closed the JSON
    # layer. Together a single `except BaselineFileCorruptError` catch
    # in the dispatcher (P7-C09) routes ALL three failure modes.
    raw = path.read_bytes()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM):]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BaselineFileCorruptError(
            f"{path}: file is not valid UTF-8 "
            f"({exc.reason} at byte {exc.start})"
        ) from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BaselineFileCorruptError(
            f"{path}: malformed JSON: {exc}"
        ) from exc
    try:
        baselines = {
            key: BaselineState(
                existed=entry["existed"],
                line_count=entry["line_count"],
                file_hash=entry["file_hash"],
            )
            for key, entry in payload["baselines"].items()
        }
        return BaselineFile(
            session_id=payload["session_id"],
            skill_id=payload["skill_id"],
            captured_at=payload["captured_at"],
            baselines=baselines,
        )
    except (KeyError, TypeError, AttributeError) as exc:
        # Pass-1 M-1 fix: typed corruption error mirroring
        # RegistryCorruptError / AuditCorruptError.
        raise BaselineFileCorruptError(
            f"{path}: schema violation ({type(exc).__name__}: {exc})"
        ) from exc


def cleanup(
    skill_id: str,
    session_id: str,
    *,
    baselines_dir: Path | None = None,
) -> None:
    """Best-effort delete of the session baseline file (spec §5.1).

    Per cross-skill-contracts §5.1 cleanup contract: OSError is swallowed
    but a stderr warning is emitted so the suppression is auditable
    (per `feedback_no_silent_suppression`). Orphaned files age out via
    `gvm-hooks baselines clean --older-than 7d` (operator affordance,
    ships in a later chunk).
    """
    path = _baseline_path(skill_id, session_id, baselines_dir)
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(
            f"[gvm-hooks] baseline cleanup swallowed OSError for "
            f"{path.name}: {exc}\n"
        )
