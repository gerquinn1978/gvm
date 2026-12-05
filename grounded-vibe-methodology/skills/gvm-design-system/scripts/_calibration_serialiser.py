"""Serialiser for `reviews/calibration.md` — the schema-2 seven-section model (P38-C05).

`serialise` renders a typed :class:`~_calibration_parser.Calibration` to
canonical schema-2 markdown; `write_calibration` writes it atomically. The two
are round-trip-stable with `_calibration_parser.load_calibration`
(calibration-format §4.2, R2-PAT-8 / R2-CAL-8).

Per the four-artefact convention (ADR-204) the serialiser is the correct home
for `serialise` / `write_calibration` — moved here from `_calibration_parser.py`
in P38-C05. The typed `Calibration` model stays parser-owned (calibration-format
§4.2 names the serialiser a *consumer* of the model), so this module imports it.

Public surface: :func:`serialise`, :func:`write_calibration`,
:class:`SerialiseError`, :class:`SchemaDowngradeError`.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from _calibration_parser import (
    _DUAL_REVIEW_COLUMNS,
    _R1_METRICS_COLUMNS,
    Calibration,
    _schema_columns,
)
from _calibration_schema import CALIBRATION_SCHEMA
from _schema import CURRENT_SCHEMA_VERSIONS


class SerialiseError(Exception):
    """Raised by :func:`serialise` when a table cell carries a `|` or any
    line-boundary character (see `_CELL_BREAK_CHARS`).

    Emitting such a cell would break the canonical markdown table and so the
    round-trip contract (R2-CAL-8 / R2-PAT-8). The serialiser refuses rather
    than emit a file the parser cannot read back (LANGSEC — non-serialisable
    input is rejected, not silently corrupted). Matches the equivalent guard in
    `_stubs_parser.serialise` and `_impact_map_parser.serialise`.
    """


class SchemaDowngradeError(Exception):
    """Raised by :func:`write_calibration` when the write would lower the
    existing file's schema_version."""


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def serialise(c: Calibration) -> str:
    """Render a schema-2 :class:`~_calibration_parser.Calibration` to canonical
    markdown.

    Round-trip-stable with `_calibration_parser.load_calibration` —
    ``load_calibration`` after ``serialise`` reproduces an equal model.
    Conditional sections are emitted only when their field is not ``None``.
    Raises :class:`SerialiseError` if any table cell contains a `|` or a
    line-boundary character.
    """
    lines: list[str] = [
        "---",
        f"schema_version: {c.schema_version}",
        "---",
        "# Calibration",
        "",
    ]
    lines += _table_block(
        "Score History",
        _schema_columns("Score History"),
        [
            (
                str(r.round),
                r.date,
                r.type,
                r.overall,
                r.per_dimension_scores,
                r.verdict.value,
            )
            for r in c.score_history
        ],
    )
    lines += _table_block(
        "Dimension Benchmarks",
        _schema_columns("Dimension Benchmarks"),
        [(r.dimension, r.baseline, r.current, r.trend) for r in c.dimension_benchmarks],
    )
    lines += _prose_block("Anchor Examples", c.anchor_examples)
    lines += _table_block(
        "Recurring Findings",
        _schema_columns("Recurring Findings"),
        [
            (r.signature, str(r.first_round), str(r.last_round), r.severity_history)
            for r in c.recurring_findings
        ],
    )
    lines += _prose_block("Resolved Findings", c.resolved_findings)
    if c.r1_detection_metrics is not None:
        m = c.r1_detection_metrics
        lines += _table_block(
            "R1 Detection Metrics",
            _R1_METRICS_COLUMNS,
            [
                (
                    str(m.estimated_total),
                    str(m.unique_found),
                    str(m.coverage_pct),
                    str(m.borderline_kept),
                    str(m.borderline_total),
                )
            ],
        )
    if c.dual_review_metadata is not None:
        d = c.dual_review_metadata
        lines += _table_block(
            "Dual Review Metadata",
            _DUAL_REVIEW_COLUMNS,
            [
                (
                    str(d.calibrated_only),
                    str(d.blind_only),
                    str(d.confirmed_by_both),
                    str(d.regressions),
                )
            ],
        )
    return "\n".join(lines) + "\n"


def write_calibration(path: str | os.PathLike[str], c: Calibration) -> None:
    """Atomically write *c* to *path* (write-temp-then-replace), refusing a
    schema downgrade via :func:`_assert_no_downgrade`."""
    p = Path(path)
    _assert_no_downgrade(p, c.schema_version)
    text = serialise(c)
    parent = p.parent if p.parent != Path("") else Path(".")
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        delete=False,
        dir=parent,
        prefix=p.name + ".",
        suffix=".tmp",
    ) as tmp:
        tmp.write(text)
        tmp_path = Path(tmp.name)
    tmp_path.replace(p)


# --------------------------------------------------------------------------
# Internals — schema-downgrade guard
# --------------------------------------------------------------------------


def _existing_schema_version(text: str) -> int:
    """Read the declared schema_version from a calibration file's *text*.

    Scans **only the frontmatter block** — the lines between the first two
    ``---`` markers — so a ``schema_version:`` token appearing in prose or a
    table cell can never be mistaken for the declared version. Returns ``0``
    (the unmigrated case) when there is no frontmatter or no readable
    ``schema_version:`` key.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return 0
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and key.strip() == "schema_version":
            try:
                return int(value.strip())
            except ValueError:
                return 0
    return 0


def _assert_no_downgrade(
    path: str | os.PathLike[str], attempted_schema_version: int
) -> None:
    """Raise :class:`SchemaDowngradeError` if writing *attempted_schema_version*
    to *path* would lower the file's existing schema_version (the monotonicity
    guard, honesty-triad ADR-111). Inspects only the frontmatter — it does not
    fully parse the body, so a legacy file whose body shape no longer matches
    the current schema is still guarded.

    The existing file is read exactly once (no TOCTOU window between a presence
    check and a version read): an unreadable / non-UTF-8 file is treated
    permissively (the write proceeds — a downgrade cannot be detected).
    """
    p = Path(path)
    if not p.exists():
        return
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        # The existing file cannot be read as text — a downgrade cannot be
        # detected, so the write is allowed (the same permissive stance the
        # scaffolding's parse gate takes on an unreadable file). The atomic
        # `write_calibration` replace then overwrites it cleanly.
        return

    existing_schema = _existing_schema_version(text)
    if existing_schema > CURRENT_SCHEMA_VERSIONS[CALIBRATION_SCHEMA.artefact_name]:
        # File was written by a newer version — refuse rather than silently
        # downgrade.
        raise SchemaDowngradeError(
            f"refusing to write schema_version {attempted_schema_version}: "
            f"existing file is from a newer schema "
            f"(schema_version={existing_schema})"
        )
    if attempted_schema_version < existing_schema:
        raise SchemaDowngradeError(
            f"refusing to write schema_version {attempted_schema_version} over "
            f"existing schema_version {existing_schema}"
        )


# --------------------------------------------------------------------------
# Internals — markdown rendering
# --------------------------------------------------------------------------


# Characters that break a markdown table cell: `|` (the column separator) and
# every character `str.splitlines()` treats as a line boundary. The scaffolding
# parser splits a document into lines with `str.splitlines()`, so a cell
# carrying any of these would be split mid-row on the way back in — `\n` is the
# obvious one, but `\r`, `\v`, `\f`, the file/group/record separators, and the
# Unicode line/paragraph separators break it identically (LANGSEC — refuse
# every input the reader would mis-segment, not just the common one).
_CELL_BREAK_CHARS: frozenset[str] = frozenset("|\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")


def _check_cell(value: str, heading: str) -> str:
    """Return *value* unchanged, or raise :class:`SerialiseError` if it carries
    a `|` or any line-boundary character — either would break the canonical
    markdown table row of section *heading* and so the round-trip contract."""
    bad = _CELL_BREAK_CHARS.intersection(value)
    if bad:
        raise SerialiseError(
            f"cannot serialise section {heading!r}: a table cell contains a "
            f"'|' or line-boundary character ({value!r}) — it would break the "
            f"canonical markdown table"
        )
    return value


def _table_block(
    heading: str, headers: tuple[str, ...], rows: list[tuple[str, ...]]
) -> list[str]:
    block = [
        f"## {heading}",
        "",
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(headers)) + "|",
    ]
    block += [
        "| " + " | ".join(_check_cell(cell, heading) for cell in row) + " |"
        for row in rows
    ]
    block.append("")
    return block


def _prose_block(heading: str, body: str) -> list[str]:
    # `load_calibration` strips the prose body on the way in; the surrounding
    # blank lines here are exactly what that strip removes — round-trip-stable.
    # An empty body emits just the framed heading (no body line) — round-trips
    # back to "" without a run of cosmetically-stray blank lines.
    if not body:
        return [f"## {heading}", ""]
    return [f"## {heading}", "", body, ""]
