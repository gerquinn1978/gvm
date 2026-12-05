"""P42-C01 legacy-equivalence security regression — GATES the deletion
of ``triage_bypass._path_matches_denylist`` (path-glob-semantics §8,
ADR-PG-002/003; Anderson — ``triage-bypass`` is a security control).

``_shared.arg_match`` is the matcher lifted out of the original
``triage_bypass._path_matches_denylist``. ``triage-bypass`` is a
denylist-based security control: ANY behaviour change is a potential
denylist bypass. This module pins a FROZEN copy of the original
``_path_matches_denylist`` body and asserts the shared matcher is
byte-for-byte equivalent across adversarial vectors. If the shared
matcher ever diverges, this test fails and the deletion is not safe.

Do not "fix" this test by importing the live matcher into
``_legacy_path_matches_denylist`` — the frozen copy is the reference;
its independence from the live code is the whole point.
"""

from __future__ import annotations

import fnmatch

import pytest

from gvm_hooks.predicates import _shared


def _legacy_path_matches_denylist(
    path: str, patterns: tuple[str, ...] | list[str]
) -> bool:
    """FROZEN verbatim copy of the pre-P42 ``triage_bypass.
    _path_matches_denylist`` body (P4-C08b). The reference oracle.
    """
    if not path or not patterns:
        return False
    for pattern in patterns:
        if fnmatch.fnmatchcase(path, pattern):
            return True
        if fnmatch.fnmatchcase(path, "**/" + pattern):
            return True
    return False


# Adversarial vectors named in path-glob-semantics §8. Each is
# (path, patterns) — the matcher must agree with the frozen oracle on
# every one.
_ADVERSARIAL_VECTORS: list[tuple[str, tuple[str, ...]]] = [
    # empty path (fail-closed security invariant)
    ("", ("build/prompts/**",)),
    ("", ()),
    # `..` traversal components. KNOWN BEHAVIOUR: fnmatch matches the
    # literal string and does NOT collapse `..`, so these MATCH via the
    # retry — both the matcher and the frozen oracle agree (True). This
    # is preserved-equivalence, not a new bypass: the legacy denylist
    # behaved identically. A caller needing traversal protection must
    # `Path(candidate).resolve()` before matching (see arg_match docstring).
    ("/a/../b/specs/x.md", ("specs/*.md",)),
    ("../../etc/passwd", ("etc/*",)),
    # no separator in path
    ("flatfile.md", ("*.md",)),
    ("flatfile.md", ("specs/*.md",)),
    # literal-only match (direct fnmatch, not the retry)
    ("specs/x.md", ("specs/*.md",)),
    # retry-only match (matches solely via the `**/` prefix)
    ("/u/p/specs/x.md", ("specs/*.md",)),
    ("deeply/nested/build/prompts/P1.md", ("build/prompts/**",)),
    # cross-pattern: matches pattern A literally OR pattern B via retry
    ("/u/p/specs/x.md", ("nope/*", "specs/*.md")),
    ("docs/x.md", ("docs/*.md", "specs/*.md")),
    # empty pattern set
    ("/u/p/specs/x.md", ()),
    # case-sensitivity edge (must NOT match)
    ("/u/p/specs/X.MD", ("specs/*.md",)),
    # glob metachars present as literals in the candidate
    ("/a/sp[ec]s/x.md", ("specs/*.md",)),
    # Unicode + percent-encoding
    ("/プロジェクト/specs/設計.md", ("specs/*.md",)),
    ("/a/specs/my%20file.md", ("specs/*.md",)),
]


@pytest.mark.parametrize("path,patterns", _ADVERSARIAL_VECTORS)
def test_arg_match_equals_frozen_legacy_denylist(
    path: str, patterns: tuple[str, ...]
) -> None:
    """The shared matcher must be byte-for-byte identical to the frozen
    legacy ``_path_matches_denylist`` — gates the deletion (Anderson)."""
    assert _shared.arg_match(path, patterns) == _legacy_path_matches_denylist(
        path, patterns
    ), (
        f"arg_match diverged from the frozen legacy denylist for "
        f"path={path!r} patterns={patterns!r} — DENYLIST BYPASS RISK"
    )


def test_empty_path_fail_closed_security_invariant() -> None:
    """SECURITY INVARIANT (path-glob-semantics §7): an empty candidate
    path is NOT denylist-excluded, so the finding scan still runs.

    A future refactor that turned empty-path into an error or a ``True``
    would silently OPEN the triage-bypass control. This assertion is the
    named guard against that regression — do not relax it.
    """
    assert _shared.arg_match("", ("build/prompts/**", "specs/**")) is False
