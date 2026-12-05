"""TC-walk evidence check — Hard Gate 6 enforcement.

Counts the TC-* IDs the project owns (in `test-cases/test-cases.md` and
any sibling `*-test-cases*.md` documents) and compares them against the
TC IDs that appear in an in-progress `test/test-{NNN}.html` acceptance-
table. Refuses with a structured result when the report does not walk
every TC the project owns AND every absent TC is explicitly carried
forward from a prior report.

The motivating defect: `/gvm-test` round 132 (test-012.html, first
version) emitted a Ship-ready verdict claiming `323 pytest pass` as the
acceptance audit. That conflates suite pass-rate with per-TC coverage —
the rewritten report walked 59 TCs and surfaced 17 GAP/PARTIAL items,
moving the verdict to Demo-ready. The structural fix is a mechanical
audit: a report whose acceptance-table row count is less than the TC
count cannot be written unless the skill declares — explicitly and
provably — which TCs are carried forward by provenance pointer.

This module is read-only — it inspects files and returns a result.
Refusal is the SKILL's job; this module supplies the evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# A TC ID is `TC-` followed by uppercase letters/digits/hyphens. Tightened
# to require a final numeric suffix (`-NN[-NN]`) so prose mentions of
# `TC-COVERAGE` or `TC-AUDIT` (no numeric suffix) do not count as IDs.
_TC_ID = re.compile(r"\bTC-[A-Z][A-Z0-9-]*?-\d+(?:-\d+)?\b")

# In an HTML acceptance table, a TC row starts with `<tr><td>TC-...</td>`
# in the canonical test-NNN.html shape. Use a loose pattern that matches
# any `<td>` cell carrying a TC ID, since reports vary in exact markup.
_TC_HTML_CELL = re.compile(
    r"<t[dh][^>]*>\s*(TC-[A-Z][A-Z0-9-]*?-\d+(?:-\d+)?)\s*</t[dh]>"
)


@dataclass(frozen=True)
class TcWalkResult:
    """Outcome of the TC-walk evidence check.

    A result is `passed=True` iff:
      (a) every TC ID found in the test-cases sources appears in the
          report HTML's acceptance-table cells, OR
      (b) every TC ID NOT found in the report is named in the
          `carried_forward_ids` list the skill supplied.

    `unexpected` is informational — TCs present in the report but not
    in the test-cases sources. Not a refusal trigger (a report may
    legitimately reference upstream IDs); the skill decides.
    """

    expected: frozenset[str]
    found: frozenset[str]
    carried_forward: frozenset[str]
    missing: tuple[str, ...] = field(default_factory=tuple)
    unexpected: tuple[str, ...] = field(default_factory=tuple)

    @property
    def passed(self) -> bool:
        return not self.missing

    @property
    def expected_count(self) -> int:
        return len(self.expected)

    @property
    def found_count(self) -> int:
        return len(self.found)


def _collect_tc_ids_from_test_cases(test_cases_paths: list[Path]) -> set[str]:
    """Collect every TC ID mentioned in the supplied test-cases markdown
    files. A TC ID can appear as a heading anchor, a table cell, or in
    inline prose — the parser is intentionally permissive."""
    ids: set[str] = set()
    for path in test_cases_paths:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        ids.update(_TC_ID.findall(text))
    return ids


def _collect_tc_ids_from_report(report_html_path: Path) -> set[str]:
    """Collect TC IDs that appear in an acceptance-table cell of the
    report HTML. Looks specifically at `<td>TC-...</td>` / `<th>` cells —
    not arbitrary prose mentions — to avoid counting a "TC-X-1 is closed
    in test-012" prose paragraph as a walked row."""
    if not report_html_path.is_file():
        return set()
    text = report_html_path.read_text(encoding="utf-8", errors="replace")
    return set(_TC_HTML_CELL.findall(text))


def check(
    test_cases_paths: list[Path] | list[str],
    report_html_path: Path | str,
    *,
    carried_forward_ids: list[str] | None = None,
) -> TcWalkResult:
    """Run the TC-walk evidence audit.

    :param test_cases_paths: every `*-test-cases*.md` document the
        project owns. The skill discovers these by listing
        `test-cases/`; pass them all so multi-track projects (e.g.
        `requirements.md` + `roster-format-test-cases.md`) are covered.
    :param report_html_path: the in-progress `test/test-NNN.html` whose
        acceptance-table the gate is auditing.
    :param carried_forward_ids: TCs the skill declared as carried
        forward by provenance pointer (Light-mode / focused re-walk).
        Their absence from the report is permitted; the skill MUST
        record the provenance pointer alongside in the report body.
    :returns: :class:`TcWalkResult` with `passed`, `missing`, and
        `unexpected`. The skill refuses to write the report (or refuses
        the verdict) when `not result.passed`.
    """
    test_cases = [Path(p) for p in test_cases_paths]
    report = Path(report_html_path)
    carried = frozenset(carried_forward_ids or ())

    expected = frozenset(_collect_tc_ids_from_test_cases(test_cases))
    found = frozenset(_collect_tc_ids_from_report(report))

    missing_set = expected - found - carried
    unexpected_set = found - expected

    return TcWalkResult(
        expected=expected,
        found=found,
        carried_forward=carried,
        missing=tuple(sorted(missing_set)),
        unexpected=tuple(sorted(unexpected_set)),
    )


def refusal_message(result: TcWalkResult, report_path: Path | str) -> str:
    """Render a refusal message naming the missing TCs and the gate.

    Used by the SKILL when ``result.passed`` is False. The message is
    deliberately verbose — the practitioner needs the missing list to
    fix the report, not a one-line summary."""
    head = (
        f"Hard Gate 6 refused: {report_path} walks "
        f"{result.found_count} TC(s); test-cases sources own "
        f"{result.expected_count} TC(s)."
    )
    if result.carried_forward:
        head += (
            f" {len(result.carried_forward)} ID(s) "
            "carried forward by provenance — not counted as missing."
        )
    missing_lines = "\n  - ".join(result.missing)
    return (
        head
        + "\n\nMissing TC IDs (not walked AND not carried forward):\n  - "
        + missing_lines
        + "\n\nFix: either walk every missing TC in the report's "
        "acceptance table, OR explicitly carry each forward by "
        "provenance pointer (and pass the IDs to "
        "`_tc_walk_check.check(..., carried_forward_ids=[...])`)."
    )
