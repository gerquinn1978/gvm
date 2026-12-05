"""Bring a legacy calibration.md to schema_version: 0 — verified, not assumed.

The migration verifies its result against `_calibration_parser` (the single
authority on the schema-0 contract) BEFORE reporting success. A calibration
file the parser cannot read is never stamped as "migrated" — that silent
false-success was the original defect (`gvm-test` R126 finding): the tool used
to stamp `schema_version: 0` on a file with a legacy non-conforming Score
History table, then exit 0, leaving every parser-dependent skill broken.

Behaviour:
  - conforming file, no frontmatter      → stamp `schema_version: 0`.
  - conforming file, already stamped     → "already migrated", no change.
  - file already at schema 1+            → newer than this tool migrates to;
                                           left untouched.
  - non-conforming file, no --start-fresh → REFUSED (exit 2) with guidance.
  - non-conforming file, --start-fresh    → the file is ARCHIVED (renamed,
                                           never deleted) and a fresh empty
                                           schema-0 calibration is written.

Legacy calibration tables vary across projects; a universal converter is not
attempted. The honest choices on a non-conforming file are convert-by-hand or
archive-and-start-fresh — this tool surfaces both and performs the latter on
request.

Idempotent. Refuses non-calibration files. Does not modify verdicts. Routes
the monotonicity check through `_calibration_serialiser._assert_no_downgrade`
(cross-cutting ADR-111, ADR-608; moved there from `_calibration_parser` by the
P38-C05 four-artefact split, ADR-204).

Usage:
    python -m gvm_migrate_calibration [--start-fresh] <path>

Default <path>: ./reviews/calibration.md

Exit codes:
    0  success, already-migrated, or started-fresh
    1  file not found
    2  refused (path not allowlisted, not a calibration file, or a
       non-conforming table without --start-fresh)
"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime
from pathlib import Path

ALLOWED_SUFFIX = "reviews/calibration.md"
CALIBRATION_MARKER = "## Score History"

#: A fresh, minimal, schema-0-conforming calibration (empty Score History).
_FRESH_CALIBRATION = (
    "---\nschema_version: 0\n---\n"
    "# Review Calibration\n\n"
    "## Score History\n\n"
    "| Round | Date | Type | Verdict | Per-dimension scores |\n"
    "|-------|------|------|---------|-----------------------|\n"
)


def _declared_schema_version(text: str) -> int | None:
    """The schema_version declared in the leading ``---`` frontmatter, or None.

    Matches a line-start ``schema_version:`` key — not a substring, so a YAML
    comment cannot trigger a false positive.
    """
    if not text.startswith("---\n"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    for line in parts[1].splitlines():
        if line.startswith("schema_version:"):
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                return None
    return None


def _strip_leading_frontmatter(text: str) -> str:
    """Return ``text`` with a leading ``---`` … ``---`` block removed.

    Used so the Score History *table* can be verified frontmatter-free — a
    missing or non-standard frontmatter block must not mask whether the table
    itself conforms to schema 0.
    """
    if not text.startswith("---\n"):
        return text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return text
    return parts[2].lstrip("\n")


def main(argv: list[str]) -> int:
    args = argv[1:]
    start_fresh = "--start-fresh" in args
    positional = [a for a in args if not a.startswith("-")]
    target = Path(positional[0]) if positional else Path("reviews/calibration.md")

    # Hardened allowlist (honesty-triad ADR-111): absolute paths refused; the
    # normalised relative path must be `reviews/calibration.md` exactly or end
    # with `/reviews/calibration.md`.
    if target.is_absolute():
        sys.stderr.write(f"ERROR: absolute paths not accepted: {target}\n")
        return 2
    normalised = str(target).replace("\\", "/")
    while normalised.startswith("./"):
        normalised = normalised[2:]
    if normalised != ALLOWED_SUFFIX and not normalised.endswith("/" + ALLOWED_SUFFIX):
        sys.stderr.write(f"ERROR: refusing to process non-calibration path: {target}\n")
        return 2

    if not target.exists():
        sys.stderr.write(f"ERROR: file not found: {target}\n")
        return 1

    text = target.read_text(encoding="utf-8")

    # Sanity: must contain the canonical marker — a calibration file always has
    # a Score History section.
    if CALIBRATION_MARKER not in text:
        sys.stderr.write(
            f"ERROR: file does not contain '{CALIBRATION_MARKER}' — "
            f"not a calibration file.\n"
        )
        return 2

    # `_calibration_parser` is the single authority on what conforms to the
    # schema (cross-cutting ADR-111 / shared rule 29).
    sys.path.insert(
        0,
        str(
            Path(__file__).resolve().parent.parent.parent
            / "gvm-design-system"
            / "scripts"
        ),
    )
    try:
        from _calibration_parser import (  # noqa: E402
            CalibrationParseError,
            load_calibration,
        )
        from _calibration_serialiser import (  # noqa: E402
            SchemaDowngradeError,
            _assert_no_downgrade,
        )
    except ImportError as exc:
        sys.stderr.write(
            f"ERROR: _calibration_parser not importable: {exc}. "
            "This indicates a broken plugin installation, not a calibration issue.\n"
        )
        return 2

    declared = _declared_schema_version(text)

    # A file already at schema 1+ is newer than the schema this tool migrates
    # to — leave it untouched (the idempotence path).
    if declared is not None and declared >= 1:
        sys.stdout.write(
            f"already migrated: {target} — schema_version {declared}, no change\n"
        )
        return 0

    # Verify the Score History table against the parser BEFORE claiming any
    # success. This is the fix for the original defect — the tool must never
    # stamp (or report "already migrated" on) a file `_calibration_parser`
    # cannot read. The body is parsed frontmatter-free (schema 0) so an odd or
    # absent frontmatter block cannot mask whether the *table* conforms.
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".md", delete=False
    ) as tmp:
        tmp.write(_strip_leading_frontmatter(text))
        probe_path = tmp.name
    try:
        load_calibration(probe_path)
        conforming, parse_error = True, ""
    except CalibrationParseError as exc:
        conforming, parse_error = False, str(exc)
    finally:
        Path(probe_path).unlink(missing_ok=True)

    if conforming:
        if declared == 0:
            sys.stdout.write(f"already migrated: {target} — no change\n")
            return 0
        # Conforming legacy file with no schema_version — stamp it.
        try:
            _assert_no_downgrade(target, attempted_schema_version=0)
        except SchemaDowngradeError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        target.write_text("---\nschema_version: 0\n---\n" + text, encoding="utf-8")
        sys.stdout.write(f"migrated: {target} — schema_version: 0 stamped\n")
        return 0

    # --- non-conforming Score History table ---
    if not start_fresh:
        sys.stderr.write(
            f"ERROR: {target} does not conform to the schema-0 calibration "
            f"format and cannot be migrated by stamping.\n"
            f"  parser error: {parse_error}\n"
            f"  Schema 0 requires a Score History table of exactly five "
            f"columns — Round | Date | Type | Verdict | Per-dimension scores — "
            f"with integer Round values.\n"
            f"  Resolve by either: (a) converting the Score History table to "
            f"that format by hand, or (b) re-running with --start-fresh to "
            f"archive this file and create a fresh calibration.\n"
        )
        return 2

    # --start-fresh: archive the existing file (rename — never delete) and
    # write a fresh, parser-conforming schema-0 calibration in its place.
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = target.with_name(f"calibration.legacy-{stamp}.md")
    target.rename(archive)
    target.write_text(_FRESH_CALIBRATION, encoding="utf-8")
    sys.stdout.write(
        f"started fresh: {target} — previous file archived to {archive}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
