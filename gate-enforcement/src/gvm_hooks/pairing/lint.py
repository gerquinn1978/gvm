"""Paired-file content-equivalence lint (P4-C01g).

Walks an MD file and its co-located HTML pair, aligns sections by
normalised header text, and reports section-body drift via
``difflib.SequenceMatcher`` ratio.

Out of scope: TOML-fenced-block equality (covered by ADR-RA-013 drift
detector); pixel-level rendering equivalence; HTML→MD round-trip.
"""

from __future__ import annotations

import dataclasses
import difflib
import html
import re
from pathlib import Path
from typing import Iterable

#: Similarity threshold below which a section-body pair is flagged as
#: drift. 0.85 was chosen to catch the P4-C01f-f defect (HTML §4.7 was
#: missing four full subsections — ratio ~0.4) while tolerant of
#: cosmetic punctuation / single-word reorderings.
_BODY_SIMILARITY_THRESHOLD = 0.85

#: Header levels considered for alignment. H1-H3 are the structural
#: backbone; H4+ are ADR-block subheaders (Context/Decision/Consequences)
#: that legitimately differ between MD bold-prose form and HTML h4 form.
#: Restricting alignment to H1-H3 keeps the lint focused on the
#: structural drift that motivated this chunk (P4-C01f-f — full
#: subsections missing from HTML side).
_MAX_HEADER_LEVEL = 3

_MD_HEADER_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_HTML_HEADER_RE = re.compile(
    r"<h([1-6])(?:\s[^>]*)?>(.*?)</h\1>", re.DOTALL | re.IGNORECASE
)
#: <pre> blocks are HTML's equivalent of MD fenced code blocks. Both
#: must be stripped before body comparison or the lint would silently
#: claim drift on every code-bearing section — the chunk's stated
#: scope excludes fenced-block equality (covered by ADR-RA-013 detector).
_HTML_PRE_RE = re.compile(r"<pre[^>]*>.*?</pre>", re.DOTALL | re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_FENCE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_FORMAT_RE = re.compile(r"[*_`#>|\-]")
#: Whitespace + hyphen collapse: MD format-regex stripping of list-marker
#: hyphens (`-`) versus HTML preserving the hyphen as a literal character
#: would make `tool-sequence` ≠ `tool sequence` between the two parsers.
#: Treating both runs as a single boundary class keeps anchor + body
#: comparison symmetric without losing word boundaries.
_WHITESPACE_RE = re.compile(r"[\s\-]+")

@dataclasses.dataclass(frozen=True)
class Section:
    level: int
    header_text: str  # raw header text (display form)
    anchor: str       # normalised header text (alignment key)
    body: str         # normalised body text (comparison form)


@dataclasses.dataclass(frozen=True)
class Finding:
    anchor: str
    code: str
    message: str


@dataclasses.dataclass(frozen=True)
class PairingReport:
    findings: tuple[Finding, ...]

    @property
    def exit_code(self) -> int:
        return 1 if self.findings else 0


def _decode_entities(text: str) -> str:
    """Decode all HTML entities (named + numeric) symmetrically on both
    MD and HTML sides. Uses stdlib `html.unescape` rather than a hand
    map so we never silently drop entities outside a known set — the
    long-tail (`&copy;`, `&#8217;`, etc.) would otherwise cause silent
    false-positive drift when MD source carries entity literals."""
    return html.unescape(text)


def _normalise(text: str) -> str:
    """Collapse whitespace, lowercase. Used for both anchor keys and
    body-comparison streams."""
    return _WHITESPACE_RE.sub(" ", text).strip().lower()


def _strip_md(text: str) -> str:
    text = _MD_FENCE_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    # Decode entities BEFORE the format-regex pass — `_MD_FORMAT_RE`
    # treats `#` as a format char, which would shred `&#8217;` numeric
    # entity refs before html.unescape could decode them.
    text = _decode_entities(text)
    # Replace backticks with space but keep the inline-code text so
    # `tool-sequence` (MD) and <code>tool-sequence</code> (HTML)
    # normalise to the same token stream.
    text = _MD_FORMAT_RE.sub(" ", text)
    return text


def _strip_html(text: str) -> str:
    # Strip <pre> blocks first (mirror of _MD_FENCE_RE on the MD side).
    text = _HTML_PRE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _decode_entities(text)
    return text


def parse_md_sections(md_text: str) -> list[Section]:
    """Split markdown by ATX headers (1 to _MAX_HEADER_LEVEL hashes).
    Body of each section runs from the line after the header to the
    next header (or EOF). Fenced code blocks are stripped before the
    header scan so `# comment` lines inside TOML/Python blocks do not
    register as H1 headers."""
    md_scan = _MD_FENCE_RE.sub("", md_text)
    matches = [
        m for m in _MD_HEADER_RE.finditer(md_scan)
        if len(m.group(1)) <= _MAX_HEADER_LEVEL
    ]
    sections: list[Section] = []
    for idx, match in enumerate(matches):
        header_text = match.group(2).strip()
        level = len(match.group(1))
        body_start = match.end()
        body_end = (
            matches[idx + 1].start() if idx + 1 < len(matches) else len(md_scan)
        )
        body_raw = md_scan[body_start:body_end]
        sections.append(
            Section(
                level=level,
                header_text=header_text,
                anchor=_normalise(_strip_md(header_text)),
                body=_normalise(_strip_md(body_raw)),
            )
        )
    return sections


def parse_html_sections(html_text: str) -> list[Section]:
    """Split HTML by `<hN>…</hN>` tags (N from 1 to _MAX_HEADER_LEVEL).
    Body is the slice between this header's closing tag and the next
    opening header tag (or EOF)."""
    matches = [
        m for m in _HTML_HEADER_RE.finditer(html_text)
        if int(m.group(1)) <= _MAX_HEADER_LEVEL
    ]
    sections: list[Section] = []
    for idx, match in enumerate(matches):
        raw_header = match.group(2)
        header_text = _normalise(_strip_html(raw_header))
        level = int(match.group(1))
        body_start = match.end()
        body_end = (
            matches[idx + 1].start() if idx + 1 < len(matches) else len(html_text)
        )
        body_raw = html_text[body_start:body_end]
        sections.append(
            Section(
                level=level,
                header_text=raw_header.strip(),
                anchor=header_text,
                body=_normalise(_strip_html(body_raw)),
            )
        )
    return sections


def _index_by_anchor(sections: Iterable[Section]) -> dict[str, Section]:
    out: dict[str, Section] = {}
    for s in sections:
        # First-wins on duplicates; duplicate-header detection is out of
        # scope for the minimal lint.
        out.setdefault(s.anchor, s)
    return out


def compare(md_sections: list[Section], html_sections: list[Section]) -> list[Finding]:
    findings: list[Finding] = []
    md_index = _index_by_anchor(md_sections)
    html_index = _index_by_anchor(html_sections)

    # Sections in MD missing from HTML — emit in MD order for stable output.
    for s in md_sections:
        if s.anchor not in html_index:
            findings.append(
                Finding(
                    anchor=s.anchor or "<empty>",
                    code="section-missing-html",
                    message=f"MD section '{s.header_text}' has no HTML counterpart",
                )
            )

    # Sections in HTML missing from MD — emit in HTML order.
    for s in html_sections:
        if s.anchor not in md_index:
            findings.append(
                Finding(
                    anchor=s.anchor or "<empty>",
                    code="section-missing-md",
                    message=f"HTML section '{s.header_text}' has no MD counterpart",
                )
            )

    # Body-drift for aligned pairs.
    for s in md_sections:
        if s.anchor not in html_index:
            continue
        html_s = html_index[s.anchor]
        ratio = difflib.SequenceMatcher(None, s.body, html_s.body).ratio()
        if ratio < _BODY_SIMILARITY_THRESHOLD:
            findings.append(
                Finding(
                    anchor=s.anchor,
                    code="section-body-drift",
                    message=(
                        f"body similarity {ratio:.2f} below threshold "
                        f"{_BODY_SIMILARITY_THRESHOLD:.2f} for section "
                        f"'{s.header_text}'"
                    ),
                )
            )

    return findings


def pairing_lint(md_path: Path) -> PairingReport:
    html_path = md_path.with_suffix(".html")
    if not html_path.is_file():
        return PairingReport(
            findings=(
                Finding(
                    anchor=str(md_path.name),
                    code="paired-html-missing",
                    message=f"paired HTML not found: {html_path}",
                ),
            )
        )
    md_text = md_path.read_text(encoding="utf-8")
    html_text = html_path.read_text(encoding="utf-8")
    md_sections = parse_md_sections(md_text)
    html_sections = parse_html_sections(html_text)
    findings = compare(md_sections, html_sections)
    return PairingReport(findings=tuple(findings))


def render_report(report: PairingReport) -> tuple[str, str]:
    stdout = f"pairing lint: OK ({len(report.findings)} drift findings)\n"
    if not report.findings:
        return stdout, ""
    lines: list[str] = []
    for f in report.findings:
        lines.append(f"{f.anchor}:{f.code}: {f.message}\n")
    return stdout, "".join(lines)
