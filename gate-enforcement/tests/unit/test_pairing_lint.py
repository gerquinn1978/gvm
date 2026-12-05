"""P4-C01g — unit tests for pairing lint parsers + comparator.

Per-deliverable unit coverage plus a realistic-fixture variant per
TDD-3 parsing-domain catalogue (trailing whitespace in headers, HTML
header attributes, body containing inline code with HTML entities).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.pairing.lint import (
    _BODY_SIMILARITY_THRESHOLD,
    Finding,
    PairingReport,
    compare,
    pairing_lint,
    parse_html_sections,
    parse_md_sections,
    render_report,
)


def test_parse_md_sections_splits_by_atx_headers() -> None:
    md = "# A\n\nbody a\n\n## B\n\nbody b\n"
    sections = parse_md_sections(md)
    assert [s.level for s in sections] == [1, 2]
    assert [s.anchor for s in sections] == ["a", "b"]
    assert "body a" in sections[0].body
    assert "body b" in sections[1].body


def test_parse_md_sections_handles_trailing_whitespace_in_header() -> None:
    """TDD-3 parsing-domain realistic fixture: trailing whitespace
    after the header text MUST not leak into the anchor key."""
    md = "## Section Title   \n\nbody\n"
    sections = parse_md_sections(md)
    assert sections[0].anchor == "section title"


def test_parse_html_sections_handles_header_attributes() -> None:
    """HTML headers commonly carry id/class attributes — anchor key
    must collapse to the inner text."""
    html = '<h3 id="4-7-x" class="x">Section X</h3><p>body</p>'
    sections = parse_html_sections(html)
    assert sections[0].anchor == "section x"
    assert sections[0].level == 3


def test_parse_html_sections_decodes_entities_in_body() -> None:
    """Body comparison must decode common HTML entities so MD and HTML
    bodies normalise to the same token stream."""
    html = "<h2>T</h2><p>foo &amp; bar &lt;= 5</p>"
    sections = parse_html_sections(html)
    assert "foo & bar <= 5" in sections[0].body


def test_md_html_entity_symmetry_byte_equal_bodies() -> None:
    """F2 lock-in: MD source carrying literal entities MUST normalise
    to byte-equal body as the matching HTML side. Direct equality
    rather than ratio-threshold so the assertion would fail if either
    side's decode were silently dropped."""
    md_body = parse_md_sections("## T\n\nfoo &amp; bar &lt;= 5\n")[0].body
    html_body = parse_html_sections("<h2>T</h2><p>foo &amp; bar &lt;= 5</p>")[0].body
    assert md_body == html_body, (md_body, html_body)


def test_md_html_long_tail_entities_symmetric() -> None:
    """`&copy;`, numeric refs etc. — pass-2 F3 fix. Without stdlib
    html.unescape on both sides, MD-side `&copy;` would drop to empty
    while HTML-side renderer would have emitted the © character."""
    md_body = parse_md_sections("## T\n\nfoo &copy; &#8217;quote&#8217;\n")[0].body
    html_body = parse_html_sections(
        "<h2>T</h2><p>foo &copy; &#8217;quote&#8217;</p>"
    )[0].body
    assert md_body == html_body, (md_body, html_body)


def test_compare_emits_section_missing_html() -> None:
    md = parse_md_sections("# A\nbody\n## B\nbody\n")
    html = parse_html_sections("<h1>A</h1><p>body</p>")
    findings = compare(md, html)
    codes = [f.code for f in findings]
    assert "section-missing-html" in codes


def test_compare_emits_section_missing_md() -> None:
    md = parse_md_sections("# A\nbody\n")
    html = parse_html_sections("<h1>A</h1><p>body</p><h1>X</h1><p>body</p>")
    codes = [f.code for f in compare(md, html)]
    assert "section-missing-md" in codes


def test_compare_clean_aligned_sections_yield_no_findings() -> None:
    body = "the quick brown fox jumps over the lazy dog repeatedly"
    md = parse_md_sections(f"# A\n\n{body}\n")
    html = parse_html_sections(f"<h1>A</h1><p>{body}</p>")
    assert compare(md, html) == []


def test_compare_drift_below_threshold_flagged() -> None:
    md = parse_md_sections(
        "# A\n\nthe quick brown fox jumps over the lazy dog repeatedly\n"
    )
    html = parse_html_sections("<h1>A</h1><p>nope</p>")
    findings = compare(md, html)
    assert any(f.code == "section-body-drift" for f in findings)


def test_body_threshold_constant_is_named() -> None:
    """McConnell — named constants over magic numbers."""
    assert 0 < _BODY_SIMILARITY_THRESHOLD < 1


def test_render_report_clean() -> None:
    stdout, stderr = render_report(PairingReport(findings=()))
    assert "0 drift findings" in stdout
    assert stderr == ""


def test_render_report_with_findings_emits_one_line_each() -> None:
    findings = (
        Finding(anchor="a", code="section-body-drift", message="m1"),
        Finding(anchor="b", code="section-missing-html", message="m2"),
    )
    stdout, stderr = render_report(PairingReport(findings=findings))
    assert "2 drift findings" in stdout
    assert stderr.count("\n") == 2
    assert "a:section-body-drift" in stderr
    assert "b:section-missing-html" in stderr


def test_pairing_lint_missing_html_returns_paired_html_missing(
    tmp_path: Path,
) -> None:
    md = tmp_path / "x.md"
    md.write_text("# A\nbody\n")
    report = pairing_lint(md)
    assert report.exit_code == 1
    assert report.findings[0].code == "paired-html-missing"


def test_pairing_lint_clean_pair_returns_no_findings(tmp_path: Path) -> None:
    md = tmp_path / "x.md"
    html = tmp_path / "x.html"
    body = "alpha bravo charlie delta echo foxtrot golf hotel india"
    md.write_text(f"# A\n\n{body}\n")
    html.write_text(f"<h1>A</h1><p>{body}</p>")
    report = pairing_lint(md)
    assert report.findings == ()
    assert report.exit_code == 0


@pytest.mark.parametrize(
    "md_body,html_body",
    [
        # Realistic: HTML uses entity for &; MD uses raw &.
        ("Foo & bar baz qux quux quuux", "<p>Foo &amp; bar baz qux quux quuux</p>"),
        # Realistic: header attributes + body with inline code.
        (
            "Use `re.escape` for safety reasons across many libraries",
            '<p>Use <code>re.escape</code> for safety reasons across many libraries</p>',
        ),
        # Pass-1 F2 regression: MD source carries literal entity that
        # MD→HTML renders to the decoded char. Both sides must normalise
        # to the same stream.
        (
            "Render `&amp;` as ampersand in this corner of prose",
            "<p>Render <code>&amp;amp;</code> as ampersand in this corner of prose</p>",
        ),
        # Pass-1 F1 regression: code-bearing section in both MD fenced
        # and HTML <pre>. Body comparison MUST ignore the fenced content
        # so a deliberately-divergent code body does not contaminate the
        # surrounding-prose comparison.
        (
            "Intro prose paragraph with several distinguishing words.\n\n```python\nx = 1\n```\n\nOutro prose paragraph also with several distinguishing words.",
            "<p>Intro prose paragraph with several distinguishing words.</p>\n<pre><code>completely different code body that would otherwise tank the ratio</code></pre>\n<p>Outro prose paragraph also with several distinguishing words.</p>",
        ),
    ],
)
def test_pairing_lint_realistic_entity_and_inline_code_pairs_pass(
    tmp_path: Path, md_body: str, html_body: str
) -> None:
    """TDD-3 parsing-domain realistic fixture: normalisation strips
    HTML entities + inline code wrappers so cosmetic markup differences
    don't trip the body-drift threshold."""
    md = tmp_path / "real.md"
    html = tmp_path / "real.html"
    md.write_text(f"## Topic\n\n{md_body}\n")
    html.write_text(f'<h2 id="topic">Topic</h2>\n{html_body}')
    report = pairing_lint(md)
    assert report.findings == (), report.findings
