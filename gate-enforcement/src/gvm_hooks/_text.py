"""Canonical heading-slug normaliser.

Single source of truth for rule-authoring §ADR-RA-001 (DR3-I1). Consumed by
P5-C05 migration tool, P5-C07 pre-commit hook, P5-C04 manifest validator.
Spec table (`specs/rule-authoring.md` §ADR-RA-001) is the contract surface;
this module is the enforcement.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = ["normalise_section_name", "HEADING_RE"]


_WHITESPACE_RUN = re.compile(r"\s+")
_HYPHEN_RUN = re.compile(r"-{2,}")

# Markdown ## / ### heading regex — shared by migrate.py + precommit.py
# (Hunt & Thomas DRY; single source of truth for the heading parse).
# Named groups so callers don't depend on positional indexing.
HEADING_RE = re.compile(r"^(?P<hashes>#{2,3})\s+(?P<text>.+?)\s*$")


def normalise_section_name(raw: str) -> str:
    # Step 1: NFKD before casefold — casefold operates on normalised text.
    decomposed = unicodedata.normalize("NFKD", raw)
    without_marks = "".join(c for c in decomposed if not unicodedata.combining(c))

    # Step 2: casefold (handles ß → ss; lower() does not).
    folded = without_marks.casefold()

    # Step 3: strip Unicode punctuation EXCEPT ASCII hyphen-minus (DR4-C6:
    # the hyphen-minus is the slug separator and MUST survive; en-dash and
    # em-dash are prose word-separators and are stripped, not converted).
    stripped = "".join(
        c for c in folded if c == "-" or not unicodedata.category(c).startswith("P")
    )

    # Step 4: whitespace runs (including NBSP, tabs) → single hyphen-minus,
    # after trimming the ends.
    spaced = _WHITESPACE_RUN.sub("-", stripped.strip())

    # Step 5: collapse runs of 2+ hyphens introduced in input or step 4.
    return _HYPHEN_RUN.sub("-", spaced)
