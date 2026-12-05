"""First-seen-cwd-root warning helpers (P2-C06).

Per ADR-RT-008c: when a hook fires from a cwd outside every
`enabled_roots` entry, emit a one-time stderr warning naming the
cwd-root (first three path segments). Subsequent fires from the same
cwd-root are silent.

This module is the pure-helper layer. The dispatch loop (P2-C08) calls
`maybe_warn_first_seen(...)` and writes the returned string (if any) to
its own stderr. The flock-protected registry write is delegated to
`registry.mark_outside_root` — there is no file I/O in this module
beyond that delegated call.
"""

from __future__ import annotations

from pathlib import Path

from gvm_hooks.registry import mark_outside_root


def compute_cwd_root(cwd: Path) -> str:
    """Return the first three path segments of `cwd` per ADR-RT-008c.

    Example: `/Users/x/foo/bar/baz` → `/Users/x/foo`.

    Paths shorter than three non-root segments return their full string
    form unchanged (no truncation possible). Relative paths raise
    `ValueError` — the dispatch caller always passes `Path.cwd()`, which
    is absolute; a relative path here signals a programming error.
    """
    if not cwd.is_absolute():
        raise ValueError(f"cwd must be an absolute path; got {cwd!s}")
    parts = cwd.parts
    # parts[0] is the anchor ("/" on POSIX, "C:\\" on Windows); first
    # three non-anchor segments are parts[1:4]. Slice is bounds-safe.
    truncated = parts[:4]
    if len(truncated) <= 1:
        # Anchor only ("/" or drive root) — return as-is.
        return parts[0]
    # Re-assemble via the input path's own type so a PureWindowsPath
    # input round-trips with backslashes and a PosixPath round-trips
    # with forward slashes. Using bare `Path(*truncated)` would
    # silently convert a Windows-flavoured input to the host's flavour
    # and corrupt the drive anchor on POSIX hosts.
    return str(type(cwd)(*truncated))


def format_first_seen_warning(cwd_root: str) -> str:
    """Compose the stderr line for a first-seen cwd-root.

    The exact text is mandated by ADR-RT-008c; do not paraphrase.
    TC-GE-N10-02 asserts the literal cwd path AND `gvm_hooks enable`
    appear in the line.
    """
    return (
        f"gvm-hooks: cwd {cwd_root} is outside enabled_roots; "
        f"framework not enforcing here. Run "
        f"`python -m gvm_hooks enable {cwd_root}` if this was unintentional."
    )


def maybe_warn_first_seen(registry_path: Path, *, cwd: Path) -> str | None:
    """Return the stderr warning line on first-seen cwd-root, else `None`.

    Side effect: on first-seen, the cwd-root is appended to the
    registry's `seen_outside_roots` field via the flock-protected
    `mark_outside_root` write. Errors from that call propagate
    unchanged (P2-C08 routes through `build_error_audit_record`).
    """
    cwd_root = compute_cwd_root(cwd)
    is_first_seen = mark_outside_root(registry_path, cwd_root=cwd_root)
    if is_first_seen:
        return format_first_seen_warning(cwd_root)
    return None
