"""Tests for `_tc_walk_check.py` — Hard Gate 6 (per-TC walk evidence).

Five focused cases:

1. **Full walk** — every TC in test-cases.md appears as an HTML cell →
   passed=True, missing=().
2. **Silent skip** — TCs in test-cases.md, zero in the report (the
   test-012 first-version defect class) → passed=False, missing names
   every expected ID.
3. **Partial walk** — some TCs walked, some absent and no provenance
   → passed=False, missing names only the absent IDs.
4. **Focused re-walk with provenance** — some TCs absent but explicitly
   carried forward → passed=True, missing=().
5. **Prose mentions don't count** — a "TC-X-1 is closed" sentence
   outside an HTML table cell is not credited as walked.
"""

from __future__ import annotations

from pathlib import Path

from _tc_walk_check import check, refusal_message


def _write(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


_TEST_CASES_MD = """\
# Test Cases

## TC-R2-CAL-1-01 — basic

| TC | Priority | ... |
|----|----------|-----|
| TC-R2-CAL-1-01 | MUST | ... |
| TC-R2-CAL-1-02 | MUST | ... |
| TC-R2-PAT-2-01 | SHOULD | ... |
"""

_REPORT_FULL_WALK = """\
<html><body>
<table>
<tr><td>TC-R2-CAL-1-01</td><td>MUST</td><td class="pass">PASS</td></tr>
<tr><td>TC-R2-CAL-1-02</td><td>MUST</td><td class="pass">PASS</td></tr>
<tr><td>TC-R2-PAT-2-01</td><td>SHOULD</td><td class="pass">PASS</td></tr>
</table>
</body></html>
"""

_REPORT_SILENT_SKIP = """\
<html><body>
<p>323 pytest pass. All acceptance criteria met. Ship-ready.</p>
</body></html>
"""

_REPORT_PARTIAL = """\
<html><body>
<table>
<tr><td>TC-R2-CAL-1-01</td><td>MUST</td><td class="pass">PASS</td></tr>
</table>
</body></html>
"""

_REPORT_PROSE_MENTIONS_ONLY = """\
<html><body>
<p>TC-R2-CAL-1-01 was closed in test-012. TC-R2-CAL-1-02 is provenance.
TC-R2-PAT-2-01 unchanged.</p>
</body></html>
"""


def test_full_walk_passes(tmp_path):
    """Every expected TC appears as an HTML cell — gate passes."""
    tc = _write(tmp_path / "test-cases.md", _TEST_CASES_MD)
    report = _write(tmp_path / "test-001.html", _REPORT_FULL_WALK)
    result = check([tc], report)
    assert result.passed
    assert result.missing == ()
    assert result.found_count == 3
    assert result.expected_count == 3


def test_silent_skip_is_refused(tmp_path):
    """The test-012 first-version defect class: report has zero per-TC
    rows; gate must refuse and name every expected TC."""
    tc = _write(tmp_path / "test-cases.md", _TEST_CASES_MD)
    report = _write(tmp_path / "test-001.html", _REPORT_SILENT_SKIP)
    result = check([tc], report)
    assert not result.passed
    assert set(result.missing) == {
        "TC-R2-CAL-1-01",
        "TC-R2-CAL-1-02",
        "TC-R2-PAT-2-01",
    }
    msg = refusal_message(result, report)
    assert "Hard Gate 6 refused" in msg
    assert "TC-R2-CAL-1-01" in msg


def test_partial_walk_without_provenance_is_refused(tmp_path):
    """A partial walk with no carried-forward declaration is refused;
    only the absent TCs are listed missing."""
    tc = _write(tmp_path / "test-cases.md", _TEST_CASES_MD)
    report = _write(tmp_path / "test-001.html", _REPORT_PARTIAL)
    result = check([tc], report)
    assert not result.passed
    assert set(result.missing) == {"TC-R2-CAL-1-02", "TC-R2-PAT-2-01"}
    assert "TC-R2-CAL-1-01" in result.found


def test_focused_rewalk_with_provenance_passes(tmp_path):
    """When the skill declares absent TCs as carried forward by
    provenance, the gate passes."""
    tc = _write(tmp_path / "test-cases.md", _TEST_CASES_MD)
    report = _write(tmp_path / "test-001.html", _REPORT_PARTIAL)
    result = check(
        [tc],
        report,
        carried_forward_ids=["TC-R2-CAL-1-02", "TC-R2-PAT-2-01"],
    )
    assert result.passed
    assert result.missing == ()
    assert result.carried_forward == frozenset(
        {"TC-R2-CAL-1-02", "TC-R2-PAT-2-01"}
    )


def test_prose_mentions_do_not_count(tmp_path):
    """A TC-X-1 mention in prose (no `<td>` cell) is NOT credited as
    walked. Distinguishes "narrated coverage" from "tabulated coverage"."""
    tc = _write(tmp_path / "test-cases.md", _TEST_CASES_MD)
    report = _write(tmp_path / "test-001.html", _REPORT_PROSE_MENTIONS_ONLY)
    result = check([tc], report)
    assert not result.passed
    assert set(result.missing) == {
        "TC-R2-CAL-1-01",
        "TC-R2-CAL-1-02",
        "TC-R2-PAT-2-01",
    }
    # Found set is empty: prose mentions outside `<td>` are not counted.
    assert result.found == frozenset()
