"""Tests for `references/full-machine-readability-pattern.md` — the R2-PAT-1
documented-standard content guard.

R2-PAT-1 requires the full-machine-readability pattern be defined as a single
documented standard stating, at minimum: the definition of *deterministically
complete and valid* (both completeness clauses), the four-artefact rule
(R2-PAT-2), the verify-and-refuse rule (R2-PAT-5), and how a new file type
adopts the pattern (pattern-and-scaffolding ADR-101).

This guard mechanically realises the two R2-PAT-1 test cases:

- TC-R2-PAT-1-01 — the authored standard contains every required clause
  (and the complete-schema clause uses the exact mandated phrase); it does
  not define completeness permissively.
- TC-R2-PAT-1-02 — a draft that defines the complete-schema clause but omits
  the prose-slot enforcement clause is flagged incomplete, and the missing
  clause is named.

The guard is strictly keyed to the canonical phrasing of each clause and is
not robust to arbitrary rewording. A maintainer who rewords a clause must
keep the canonical phrase (or update this guard deliberately); a silent
drift away from the standard's required content fails here.

The standard's path is resolved relative to this file, so the test runs from
any working directory:
    python3 -m pytest grounded-vibe-methodology/skills/gvm-design-system/scripts/test_pattern_standard.py -q
"""

from __future__ import annotations

import re
from pathlib import Path

_STANDARD = (
    Path(__file__).resolve().parent.parent
    / "references"
    / "full-machine-readability-pattern.md"
)

#: The R2-PAT-1 required clauses: clause name → canonical phrase that must
#: appear (case-insensitively) in a complete standard. The two completeness
#: clauses come first — TC-R2-PAT-1-02 turns on the prose-slot one.
_REQUIRED_CLAUSES: dict[str, str] = {
    "complete-schema completeness clause": (
        "every section and every table column is covered by a complete "
        "mechanical schema"
    ),
    "prose-slot enforcement clause": (
        "free text appears only inside designated prose slots whose heading "
        "and position are themselves enforced"
    ),
    "four-artefact rule": "four-artefact rule",
    "verify-and-refuse rule": "verify-and-refuse",
    "pattern-adoption procedure": "adopts the pattern",
    "typed-failure mechanism equivalence (P39-C02)": (
        "both satisfy parse-don't-validate equally"
    ),
}

#: Full permissive *statements* — each pairs the permissive concept with an
#: affirmative permission verb ("is permitted" / "is allowed" / "may appear").
#: TC-R2-PAT-1-01's MUST NOT clause forbids defining completeness this way.
#:
#: This list is a regression canary, not a sound semantic check: the MUST NOT
#: clause is a semantic property no string blacklist fully captures (a
#: restrictive sentence and a permissive one share most of their words). The
#: markers are full statements including the permitting verb, so a restrictive
#: rewrite ("...is forbidden", "...is not permitted") does not match them. The
#: authoritative guarantee that completeness is defined restrictively is the
#: POSITIVE presence of the prose-slot enforcement clause, checked by
#: `test_standard_states_every_required_clause`. This canary catches a drift
#: into a known permissive phrasing; it does not certify the absence of every
#: possible one.
_PERMISSIVE_MARKERS: tuple[str, ...] = (
    "free text may appear anywhere",
    "free text outside the prose slots is permitted",
    "free text outside the prose slots is allowed",
    "free text outside a prose slot is permitted",
    "unframed prose is permitted",
    "unframed prose is allowed",
    "prose may appear outside a prose slot",
)


def _normalise(text: str) -> str:
    """Lower-case and collapse every run of whitespace to a single space, so a
    clause is detected whether or not markdown line-wrapping split it across
    lines. Content, not typography, decides completeness."""
    return re.sub(r"\s+", " ", text.lower())


def check_completeness(text: str) -> tuple[str, ...]:
    """Return the names of R2-PAT-1 required clauses absent from `text`.

    An empty tuple means the draft states every required clause — it is a
    complete standard. A non-empty tuple names each missing clause, so a
    caller (or TC-R2-PAT-1-02) can report precisely what is incomplete.

    Matching is whitespace-normalised: a clause wrapped across a line break is
    still detected. It is otherwise exact — keyed to each clause's canonical
    phrasing, not robust to rewording (see module docstring).
    """
    haystack = _normalise(text)
    return tuple(
        name
        for name, phrase in _REQUIRED_CLAUSES.items()
        if _normalise(phrase) not in haystack
    )


def test_standard_file_exists():
    """The P38-C02 documented standard is present at its canonical path."""
    assert _STANDARD.is_file(), f"pattern standard not found at {_STANDARD}"


def test_standard_states_every_required_clause():
    """TC-R2-PAT-1-01: the authored standard contains every R2-PAT-1 clause,
    including the exact mandated complete-schema phrase."""
    missing = check_completeness(_STANDARD.read_text(encoding="utf-8"))
    assert missing == (), f"standard is missing required clause(s): {missing}"


def test_standard_does_not_define_completeness_permissively():
    """TC-R2-PAT-1-01 (MUST NOT): the standard contains none of the known
    permissive completeness statements (see `_PERMISSIVE_MARKERS`)."""
    haystack = _normalise(_STANDARD.read_text(encoding="utf-8"))
    permissive = [m for m in _PERMISSIVE_MARKERS if _normalise(m) in haystack]
    assert permissive == [], (
        f"standard contains permissive completeness language: {permissive}"
    )


def test_draft_missing_prose_slot_clause_is_flagged_incomplete():
    """TC-R2-PAT-1-02: a draft that defines the complete-schema clause but
    omits the prose-slot enforcement clause is flagged incomplete, and the
    missing clause is named."""
    draft = (
        "# Draft standard\n\n"
        "A file is deterministically complete and valid when every section "
        "and every table column is covered by a complete mechanical schema.\n\n"
        "It ships the four-artefact rule and the verify-and-refuse rule, and "
        "a new file type adopts the pattern by authoring its own schema. "
        "Note: raising UnparseableFileError and returning a tagged-union "
        "ParseResult both satisfy parse-don't-validate\n"
        "equally.\n"
    )
    missing = check_completeness(draft)
    assert "prose-slot enforcement clause" in missing, (
        "draft omitting the prose-slot clause should be flagged incomplete"
    )
    # The diagnosis is precise: ONLY the prose-slot clause is named. The four
    # clauses the draft does state must each be detected as present, or the
    # "precise diagnosis" claim is unverified — a phrase-detection regression
    # for any of them would otherwise pass silently.
    assert missing == ("prose-slot enforcement clause",), (
        f"diagnosis should name only the prose-slot clause, got: {missing}"
    )


def test_complete_draft_passes_the_check():
    """A draft stating every required clause yields an empty missing-tuple —
    confirms the check is not vacuously failing every input."""
    # A minimal fixture: the five canonical phrases with no connective
    # prose. Proves the check is not stuck in always-fail mode.
    complete = "\n".join(_REQUIRED_CLAUSES.values())
    assert check_completeness(complete) == ()


def test_crlf_line_endings_do_not_defeat_clause_detection():
    """TDD-3 realistic-fixture variant (parsing domain — Windows CRLF input).

    A standard authored or tool-generated on Windows uses `\\r\\n` line
    endings. `_normalise` collapses any whitespace run — `\\r` included — so a
    clause split across a CRLF break with tab indentation is still detected.
    Proves the normaliser is not silently `\\n`-only."""
    crlf = (
        "Every section and every table column is covered\r\n"
        "\tby a complete mechanical schema.\r\n\r\n"
        "Free text appears only inside designated prose slots whose\r\n"
        "heading and position are themselves enforced. It ships the\r\n"
        "four-artefact rule and the verify-and-refuse rule, and a new file\r\n"
        "type adopts the pattern by authoring its own schema. The two\r\n"
        "mechanisms (raise or tagged-union) both satisfy parse-don't-validate\r\n"
        "equally.\r\n"
    )
    assert check_completeness(crlf) == ()


def test_clause_wrapped_across_a_line_break_is_still_detected():
    """TDD-3 realistic-fixture variant (parsing domain — line-wrapped input).

    A markdown authoring tool wraps prose at a column boundary, so a required
    clause can be split across a line break with leading indentation on the
    continuation. The check normalises whitespace, so a wrapped clause is
    detected exactly as an unwrapped one — content decides completeness, not
    where the line happened to break."""
    wrapped = (
        "Every section and every table column is covered\n"
        "    by a complete mechanical schema.\n\n"
        "Free text appears only inside designated prose slots whose\n"
        "heading and position are themselves enforced. The file ships the\n"
        "four-artefact rule and the verify-and-refuse rule, and a new file\n"
        "type adopts the pattern by authoring its own schema. The two\n"
        "    mechanisms (raise or tagged-union) both satisfy\n"
        "    parse-don't-validate equally.\n"
    )
    assert check_completeness(wrapped) == ()
