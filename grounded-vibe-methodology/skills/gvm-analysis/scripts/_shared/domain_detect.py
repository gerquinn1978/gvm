"""Domain detection from column-name activation signals (ADR-105).

Scans input-file column names against the ``column-signals`` /
``strong-signals`` declared in the **canonical roster frontmatter** of
industry ``.md`` files (schema v2.6.0). Parses via ``_roster_parser`` so
this consumer always agrees with the validator on what each file says.

A match is confirmed when:

* at least 2 distinct ``column-signals`` appear in the column set, OR
* at least 1 ``strong-signals`` appears.

The module returns ``{"matched", "signals", "candidate_domain"}`` matching
the stdout JSON contract in ADR-105. Row data NEVER flows through this
module — only column names.
"""

from __future__ import annotations

import sys
from pathlib import Path

__all__ = ["detect", "MalformedIndustryFileError"]


# Add the design-system scripts directory to ``sys.path`` once at import,
# guarded so repeated test imports don't compound the path. Cleaner than
# mutating per-call; the proper fix is packaging the roster lib, deferred
# to a future structural change.
_ROSTER_LIB = (
    Path(__file__).resolve().parents[3] / "gvm-design-system" / "scripts"
)
if str(_ROSTER_LIB) not in sys.path:
    sys.path.insert(0, str(_ROSTER_LIB))


# "Identifiable but no industry file" signals — lets AN-7 recognise a
# domain even when no frontmatter-declared file exists. Kept intentionally
# small. Expand via `/gvm-requirements` when new candidate domains emerge.
_CANDIDATE_SIGNAL_MAP: dict[str, list[str]] = {
    "clinical": [
        "hba1c",
        "ldl",
        "triglycerides",
        "creatinine",
        "patient_id",
        "diagnosis_code",
        "icd10",
    ],
}

class MalformedIndustryFileError(Exception):
    """Raised when an industry file cannot be parsed or is missing required keys."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"malformed industry file {path}: {reason}")


def _parse_industry_file(path: Path) -> dict:
    """Parse canonical roster frontmatter from an industry ``.md`` file.

    Reads the canonical fields populated by ``_roster_migrate`` /
    ``_roster_serialiser`` (schema v2.6.0): ``domain-name``,
    ``column-signals``, ``strong-signals``. Raises
    :class:`MalformedIndustryFileError` if the file has no frontmatter,
    is missing ``domain-name``, or carries no ``column-signals``.

    Loads via the canonical roster parser rather than parsing YAML directly
    so this consumer always agrees with the validator on what the file says.
    Signal-string case is normalised to lowercase for matching; the canonical
    parser preserves case in the underlying file (round-trip-safe).
    """
    try:
        from _roster_parser import parse as _roster_parse  # type: ignore[import-not-found]
    except ImportError as exc:
        raise MalformedIndustryFileError(
            path, f"canonical roster parser not importable: {exc}"
        ) from exc

    result = _roster_parse(str(path))
    if result.error is not None:
        raise MalformedIndustryFileError(path, result.error)
    metadata = result.roster_file.metadata
    if not metadata.present:
        raise MalformedIndustryFileError(path, "no canonical frontmatter block")
    # A frontmatter line that the parser could not interpret (e.g. an
    # unquoted list item in `strong-signals`) is a configuration defect, not
    # a thing to silently tolerate. The parser records it in
    # ``malformed_lines`` but otherwise populates whatever other fields it
    # could read; that's exactly the "silent degradation" failure mode this
    # consumer must NOT exhibit (Fagan — fail loudly at the point of defect).
    if metadata.malformed_lines:
        raise MalformedIndustryFileError(
            path,
            f"malformed frontmatter line(s): {list(metadata.malformed_lines)!r}",
        )
    if not metadata.domain_name:
        raise MalformedIndustryFileError(
            path, "missing required field 'domain-name'"
        )
    if not metadata.column_signals:
        raise MalformedIndustryFileError(
            path, "missing required field 'column-signals' (non-empty list)"
        )

    return {
        "domain_name": str(metadata.domain_name),
        "activation_signals": [s.lower() for s in metadata.column_signals],
        "strong_signals": [s.lower() for s in metadata.strong_signals],
        "path": path,
    }


def _load_industry_index(industry_dir: Path) -> list[dict]:
    """Parse every ``*.md`` in ``industry_dir`` in sorted order.

    Malformed files are skipped with a warning to stderr — the user's data
    might match a *different* industry file, and one broken file should
    not block the whole pipeline. The caller receives only the valid
    entries.
    """
    industry_dir = Path(industry_dir)
    if not industry_dir.exists():
        return []
    out: list[dict] = []
    for p in sorted(industry_dir.glob("*.md")):
        try:
            out.append(_parse_industry_file(p))
        except MalformedIndustryFileError as exc:
            print(f"WARNING: skipping malformed industry file: {exc}", file=sys.stderr)
    return out


def _normalise(columns: list[str]) -> list[str]:
    return [str(c).strip().lower() for c in columns]


def _match_domain(columns_lower: set[str], industry: dict) -> tuple[bool, list[str]]:
    """Return ``(is_match, signals_fired)`` for one industry entry.

    ``columns_lower`` is the pre-lowercased column-name set. Signals are
    reported in the order they appear in the industry frontmatter so the
    output is deterministic.
    """
    strong_hits = [s for s in industry["strong_signals"] if s in columns_lower]
    if strong_hits:
        return True, strong_hits
    activation_hits = [s for s in industry["activation_signals"] if s in columns_lower]
    if len(activation_hits) >= 2:
        return True, activation_hits
    return False, []


def _candidate_domain(columns_lower: set[str]) -> str | None:
    """Return the first candidate-domain label whose signal list intersects."""
    for domain, signals in _CANDIDATE_SIGNAL_MAP.items():
        if any(s in columns_lower for s in signals):
            return domain
    return None


def detect(columns: list[str], industry_dir: Path) -> dict:
    """Return ``{matched, signals, candidate_domain}`` for ``columns``.

    ``matched`` is the first domain (sorted filename order) whose
    activation or strong signals are hit. ``signals`` is the list of
    column names (as they appear in the input, case-preserved) that
    drove the match. ``candidate_domain`` is populated only when
    ``matched`` is ``None`` and the columns resemble a recognised-but-
    unconfigured domain.
    """
    raw_columns = list(columns)
    columns_lower = set(_normalise(raw_columns))

    industries = _load_industry_index(Path(industry_dir))
    for industry in industries:
        is_match, fired = _match_domain(columns_lower, industry)
        if is_match:
            # Echo back the ORIGINAL column spelling for each fired signal.
            # Use setdefault so the FIRST occurrence wins if multiple columns
            # normalise to the same lowercase form.
            lower_to_original: dict[str, str] = {}
            for c in raw_columns:
                lower_to_original.setdefault(c.strip().lower(), c)
            signals_out = [lower_to_original.get(s, s) for s in fired]
            return {
                "matched": industry["domain_name"],
                "signals": signals_out,
                "candidate_domain": None,
            }

    candidate = _candidate_domain(columns_lower)
    return {
        "matched": None,
        "signals": [],
        "candidate_domain": candidate,
    }
