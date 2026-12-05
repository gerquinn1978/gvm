"""STUBS.md serialiser (R2-PAT-7 representative probe — P39-C01a).

Round-trip-stable with :func:`_stubs_v2_parser.load_stubs_v2`: a
:class:`StubsV2File` rendered by :func:`serialise` and parsed back yields
the same :class:`StubsV2File` (R2-PAT-8). The serialiser mirrors
:func:`_calibration_serialiser.write_calibration`'s shape — write-temp-
then-replace for atomic on-disk replacement (McConnell — fail loud; a
crashed write never leaves a half-written file on disk).

The probe artefact ``"stubs"`` has only schema version 1 declared in
``_schema.CURRENT_SCHEMA_VERSIONS``, so the downgrade guard
:func:`_calibration_serialiser._assert_no_downgrade` has no analogue —
there is nothing to downgrade from.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from _stubs_v2_parser import StubsV2File
from _stubs_v2_schema import ACTIVE_STUBS_COLUMNS, STUBS_V2_SCHEMA


class SerialiseError(ValueError):
    """Raised when a :class:`StubsV2File` cannot round-trip through the
    serialiser/parser pair (R2-PAT-8 / ADR-104 LANGSEC).

    The only round-trip-defeating shapes for STUBS-v2 are markdown table
    cell-break characters — a literal ``|`` or any line-boundary character
    in a free-string cell would emit a syntactically broken row that
    :func:`_stubs_v2_parser.load_stubs_v2` would refuse on read-back. The
    serialiser refuses such input rather than emitting the corrupt row.
    """


def _check_cell(value: str, field: str, row_index: int) -> None:
    """Reject cell values containing markdown-table cell-break characters
    (LANGSEC — refuse non-serialisable input). Mirrors the analogous guard
    in :func:`_calibration_serialiser.write_calibration`."""
    if "|" in value or "\n" in value or "\r" in value:
        raise SerialiseError(
            f"row {row_index} field {field!r} contains a cell-break "
            "character ('|' / newline) — refuse rather than emit a broken row"
        )


def serialise(file: StubsV2File) -> str:
    """Render *file* to canonical STUBS-v2 markdown.

    The output round-trips through :func:`_stubs_v2_parser.load_stubs_v2`
    unchanged (R2-PAT-8). An empty :class:`StubsV2File` (zero entries)
    renders the section frame with an empty table — the schema requires
    the Active Stubs section to be present even when no rows exist.

    Raises :class:`SerialiseError` if any free-string entry field
    (``path``, ``reason``, ``real_provider_plan``, ``owner``) contains a
    ``|`` or a line-boundary character. ``expiry`` is structurally clean
    (``dt.date.isoformat`` cannot contain those) and is not checked.
    """
    lines: list[str] = [
        "---",
        f"schema_version: {file.schema_version}",
        "---",
        "",
        "# Stubs",
        "",
        f"## {STUBS_V2_SCHEMA.sections[0].heading}",
        "",
        "| " + " | ".join(ACTIVE_STUBS_COLUMNS) + " |",
        "|" + "|".join("---" for _ in ACTIVE_STUBS_COLUMNS) + "|",
    ]
    for row_index, entry in enumerate(file.entries):
        _check_cell(entry.path, "path", row_index)
        _check_cell(entry.reason, "reason", row_index)
        _check_cell(entry.real_provider_plan, "real_provider_plan", row_index)
        _check_cell(entry.owner, "owner", row_index)
        lines.append(
            "| "
            + " | ".join(
                (
                    entry.path,
                    entry.reason,
                    entry.real_provider_plan,
                    entry.owner,
                    entry.expiry.isoformat(),
                )
            )
            + " |"
        )
    return "\n".join(lines) + "\n"


def write_stubs_v2(path: str | os.PathLike[str], file: StubsV2File) -> None:
    """Atomically write *file* to *path* (write-temp-then-replace).

    The temp file is created in the destination's own directory so the
    final :meth:`Path.replace` is an atomic same-filesystem rename — a
    crashed write never leaves a half-written stubs file (McConnell —
    fail loud).
    """
    p = Path(path)
    text = serialise(file)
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
