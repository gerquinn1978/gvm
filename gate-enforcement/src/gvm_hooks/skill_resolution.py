"""Skill folder marker recognition — P2-C05.

Centralises the canonical filename constants for `SKILL.rules.toml` and
`SKILL.no-rules` (per ADR-RA-002), plus the small predicate
`has_no_rules_marker(folder)` consumed by stage-2 dispatch wiring (owned
by P2-C08) to produce `outcome=explicitly-no-rules`.

This module is intentionally minimal — the file-system lookups it
performs are pure presence checks. The full skill-folder resolution
algorithm (walking up from cwd to the nearest enclosing skill folder
under an enabled root) lives in the dispatch chunk per ADR-RT-009.
"""

from __future__ import annotations

from pathlib import Path


SKILL_RULES_FILENAME = "SKILL.rules.toml"
SKILL_NO_RULES_FILENAME = "SKILL.no-rules"


def has_no_rules_marker(folder: Path) -> bool:
    """Return True iff `folder/SKILL.no-rules` exists.

    Per ADR-RA-002, only the marker's presence matters; its contents are
    unused. The dispatch loop calls this at stage 2 to short-circuit
    with `outcome=explicitly-no-rules` when present.
    """
    return (folder / SKILL_NO_RULES_FILENAME).exists()


def has_manifest(folder: Path) -> bool:
    """Return True iff `folder/SKILL.rules.toml` exists.

    Companion predicate to `has_no_rules_marker`; the two together
    determine whether a skill folder is in the (rules / no-rules /
    BLOCKED) tri-state per ADR-RT-008b.
    """
    return (folder / SKILL_RULES_FILENAME).exists()


def resolve_skill_folder(cwd: Path, enabled_roots: tuple[Path, ...]) -> Path | None:
    """Walk up from ``cwd`` to the nearest enclosing skill folder under
    any enabled root.

    A "skill folder" is a directory containing either ``SKILL.rules.toml``
    or ``SKILL.no-rules`` (per ADR-RT-008b). The search starts at ``cwd``
    itself and walks parents until either:

    - a directory containing one of the markers is found AND that
      directory is itself inside an enabled root → return it; OR
    - the walk steps outside every enabled root → return ``None``.

    The "inside an enabled root" check uses ``Path.is_relative_to``,
    which is True when the candidate equals or is a descendant of the
    root. ADR-RT-008b §3 explicitly permits the cwd to BE the enabled
    root (no walk needed beyond the cwd itself).
    """
    cwd_resolved = cwd.resolve()
    roots_resolved = tuple(r.resolve() for r in enabled_roots)
    candidates = [cwd_resolved, *cwd_resolved.parents]
    for candidate in candidates:
        if not _within_any_root(candidate, roots_resolved):
            # Once we cross out of every enabled root, no ancestor can
            # be a valid skill folder \u2014 the spec requires the folder to
            # be under an enabled root.
            return None
        if has_manifest(candidate) or has_no_rules_marker(candidate):
            return candidate
    return None


def _within_any_root(candidate: Path, roots: tuple[Path, ...]) -> bool:
    return any(candidate == r or candidate.is_relative_to(r) for r in roots)
