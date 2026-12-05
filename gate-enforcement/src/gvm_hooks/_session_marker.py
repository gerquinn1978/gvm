"""Per-session producer-liveness sentinel (cross-skill-contracts ADR-CS-007).

The once-per-session guard for the producer-side `producer-session-started`
emission (GE-36, P7-C10c). At the first hook fire of a producing skill's
session, the runtime appends one `producer-session-started` audit record and
writes a marker file here; subsequent fires of the same session see the marker
and skip re-emission. The marker is best-effort cleaned at Stop.

Path: `<sessions_dir>/<skill_id>-<session_id>.started` (env `GVM_SESSIONS_DIR`,
default `~/.claude/gvm/sessions/`). The file is an internal helper — no CLI
surface; it mirrors `baselines.py`'s atomic-write + read + cleanup shape and
reuses the same `_atomic.atomic_write_bytes` primitive (mode 0o600) the
baseline and override stores use (Hunt & Thomas: one durability recipe).

**Fail-soft read (ADR-CS-007 decision 3).** `read` returns `None` for an absent
OR malformed marker. The marker is a liveness *guard*, not an integrity-critical
artefact: a corrupt marker degrades at worst to one extra `producer-session-
started` record (the consumer's busy classification is idempotent over duplicate
session-started records — `producer_session_started_present` is a presence test).
Treating corruption as absence keeps a damaged marker from crashing the producer
fire, which the emission seam additionally guards with its own try/except.

**Lock-ordering (ADR-CS-007 decision 6).** The marker write takes NO ordered
lock; it lives OUTSIDE the three ordered locks (contract-registry → registry →
audit, ADR-RT-006), exactly like the accept-stale override store. The atomic
rename is its only concurrency primitive — the dispatcher fires hook events
sequentially per session, so two writers cannot race the same marker.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from gvm_hooks._atomic import atomic_write_bytes

_MARKER_FILE_MODE = 0o600


def marker_path(skill_id: str, session_id: str, *, sessions_dir: Path) -> Path:
    """`<sessions_dir>/<skill_id>-<session_id>.started` (mirrors `_baseline_path`)."""
    return sessions_dir / f"{skill_id}-{session_id}.started"


def read(path: Path) -> dict | None:
    """Load the marker body, or `None` if absent or malformed.

    Fail-soft: a missing file is an honest "not yet emitted this session"; a
    corrupt file is treated identically so a damaged marker can never crash the
    producer fire (ADR-CS-007 decision 3). The only caller is the once-per-
    session guard, which only cares whether a well-formed marker exists.
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        sys.stderr.write(
            f"[gvm-hooks] session marker read swallowed OSError for "
            f"{path.name}: {exc}\n"
        )
        return None
    try:
        body = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None  # corrupt → treat as absent (decision 3); guard re-emits once
    return body if isinstance(body, dict) else None


def write(skill_id: str, session_id: str, path: Path) -> None:
    """Atomically write the session marker at `path` (mode 0o600).

    Body: `{skill_id, session_id, captured_at}` (captured_at = ISO-8601 UTC).
    Creates the parent directory if absent — mirrors `baselines.capture`.
    Reuses `_atomic.atomic_write_bytes` (lock-free atomic rename) — does NOT
    hand-roll temp+rename.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "skill_id": skill_id,
        "session_id": session_id,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    payload = (json.dumps(body, sort_keys=True) + "\n").encode("utf-8")
    atomic_write_bytes(path, payload, mode=_MARKER_FILE_MODE)


def cleanup(path: Path) -> None:
    """Best-effort delete of the session marker (ADR-CS-007 decision 3 cleanup).

    OSError is swallowed but a stderr warning is emitted so the suppression is
    auditable (per `feedback_no_silent_suppression`) — same posture as
    `baselines.cleanup`. Orphans age out via the sessions sweep that rides with
    the (not-yet-built) `baselines clean --older-than` cleaner (forward-note).
    """
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(
            f"[gvm-hooks] session marker cleanup swallowed OSError for "
            f"{path.name}: {exc}\n"
        )
