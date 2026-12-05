"""Pre-commit hook: contract-shaped prose ↔ manifest correlation.

Spec: `specs/rule-authoring.md` ADR-RA-011 (resolves GE-22 + GE-23).

Three checks on the staged-diff state of `*.md` files in a skill:

- **Check 1 (GE-22)** — added lines containing a contract verb without a
  judgement-only section marker AND no matching `[[rules]]` entry.
- **Check 2 (GE-23)** — manifest rules whose `source_section` is not
  found in any rule-bearing file's headings.
- **Check 3 (ADR-RA-011, extends GE-22's visibility contract)** — a visible
  `🔒 Mechanically enforced — rules: …` badge whose named rules have drifted
  from the manifest's `source_section` entries for that section (stale/omitted
  names), or a section the manifest enforces that still carries a
  `🧠 **Judgement-only**` marker. Keeps the reader-facing enforcement badge
  from lying (`audit_enforced_markers`; also exposed read-only as
  `python -m gvm_hooks coverage <skill_dir>`).

Per ADR-RA-011 failure-mode policy, the hook emits warnings to stderr
and exits 0. Authors get a fast feedback loop without commit blockage.

CLI: `python -m gvm_hooks precommit [<file> ...]` (pre-commit framework
convention); or `--scan <file>` for full-file (non-git) operation.
"""

from __future__ import annotations

import difflib
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from gvm_hooks._text import HEADING_RE, normalise_section_name
from gvm_hooks.migrate import (
    _CONTRACT_VERBS,  # re-exported as module attr for DRY-pin test  # noqa: F401
    has_contract_verb,
)


__all__ = [
    "Warning_",
    "Manifest",
    "scan_file",
    "audit_manifest",
    "audit_enforced_markers",
    "enforcement_map",
    "precommit",
    "render_warnings",
]


# ---------------------------------------------------------------------------
# Data shapes.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Warning_:
    file: Path
    line: int
    message: str


@dataclass(frozen=True)
class Manifest:
    path: Path
    rules: tuple[dict, ...]


_HEADING_RE = HEADING_RE
# The judgement-only marker has two ANCHORED accepted forms (F-REGEX, R35): a
# bare substring match over-fires — a heading or line that merely *mentions*
# the term (e.g. `## Migrating judgement-only markers`) would silently exempt
# its whole section from Check 1, reintroducing the very silent-skip GE-22
# exists to close. Each placement therefore requires its own delimited shape:
#
#   1. Legacy in-heading tag — the bracketed form `## Foo [judgement-only]`.
#   2. Preferred visible marker line under the heading — the emphasised form
#      `🧠 **Judgement-only** — <rationale>`. The visible form is preferred: a
#      section's enforced-vs-judgement status is reader-facing STATUS (Nielsen
#      — visibility of system status), not tool bookkeeping, so it belongs in a
#      visible line, not buried in the heading (Parnas — keep enforcement
#      metadata out of the heading, the reader's interface).
_JUDGEMENT_HEADING_RE = re.compile(r"\[\s*judgement-only\s*\]", re.IGNORECASE)
_JUDGEMENT_MARKER_RE = re.compile(r"\*\*\s*judgement-only\s*\*\*", re.IGNORECASE)
# How many lines under a heading the marker slot spans. The marker must be the
# first non-blank line under the heading; this caps the forward scan.
_MARKER_SLOT_LINES = 4
# A YAML mapping key opening a frontmatter block: `name:`, `schema_version:`.
_YAML_KEY_RE = re.compile(r"[A-Za-z0-9_.-]+\s*:")


# ---------------------------------------------------------------------------
# Section + judgement-only resolution.
# ---------------------------------------------------------------------------


def _section_for_line(
    file_lines: Sequence[str], line_no: int
) -> tuple[str, str] | None:
    """Walk backwards from line_no to find the nearest `##`/`###` heading.

    Returns (raw_heading_text, normalised_slug) or None if no heading found.
    line_no is 1-based.
    """
    for i in range(line_no - 1, -1, -1):
        if i >= len(file_lines):
            continue
        match = _HEADING_RE.match(file_lines[i])
        if match:
            raw = match.group("text")
            return raw, normalise_section_name(raw)
    return None


def _is_judgement_only_section(file_lines: Sequence[str], line_no: int) -> bool:
    """True when the section containing `line_no` is marked judgement-only.

    Two accepted placements (Nielsen visibility + Parnas info-hiding — the
    preferred form is the visible marker line, but the legacy in-heading tag
    stays supported so nothing breaks mid-migration):

    1. Legacy: the marker appears in the heading text itself
       (`## Foo [judgement-only]`).
    2. Preferred: the marker is the FIRST non-blank line directly under the
       heading (`🧠 **Judgement-only** — reviewer's call`). Anchoring it to
       the first content line keeps the strictness the in-heading form had for
       free — a marker stranded elsewhere in the section does NOT count.
    """
    # Walk back to the nearest heading.
    heading_idx: int | None = None
    for i in range(line_no - 1, -1, -1):
        if i < len(file_lines) and _HEADING_RE.match(file_lines[i]):
            heading_idx = i
            break
    if heading_idx is None:
        return False
    # (1) legacy in-heading marker (bracketed form only).
    if _JUDGEMENT_HEADING_RE.search(file_lines[heading_idx]):
        return True
    # (2) first non-blank line in the marker slot under the heading.
    for j in range(heading_idx + 1, min(heading_idx + 1 + _MARKER_SLOT_LINES, len(file_lines))):
        stripped = file_lines[j].strip()
        if _HEADING_RE.match(file_lines[j]):
            return False  # hit the next heading before any content — no marker
        if stripped == "":
            continue  # tolerate blank line(s) between heading and marker
        return _JUDGEMENT_MARKER_RE.search(stripped) is not None
    return False


def _frontmatter_end_line(file_lines: Sequence[str]) -> int:
    """1-based line number of the closing ``---`` of a leading YAML frontmatter
    block, or 0 when there is none. An unterminated fence (opening ``---`` with
    no closer) returns 0 — never swallow the whole file.

    A leading ``---`` alone is not sufficient: a document may legitimately open
    with a ``---`` horizontal rule (F-REGEX/F-FRONTMATTER, R35). To avoid
    mistaking that for a fence and silently exempting the span between two
    coincidental rules from Check 1, the first non-blank line after the opening
    ``---`` must look like a YAML mapping key (``key:``); otherwise there is no
    frontmatter."""
    if not file_lines or file_lines[0].strip() != "---":
        return 0
    saw_yaml_key = False
    for i in range(1, len(file_lines)):
        stripped = file_lines[i].strip()
        if stripped == "---":
            return i + 1 if saw_yaml_key else 0
        if not saw_yaml_key:
            if stripped == "":
                continue
            if _YAML_KEY_RE.match(stripped):
                saw_yaml_key = True
            else:
                return 0  # first content isn't a YAML key → not frontmatter
    return 0


# ---------------------------------------------------------------------------
# Check 3 — visible enforced-marker drift against the manifest.
# ---------------------------------------------------------------------------

# `.*?` (not `.+?`) so an empty-but-present marker (`... rules:` with nothing
# after) still matches and reaches the stale/omitted diff, rather than failing
# to match and silently escaping drift detection (F-EMPTYRULES, R35).
_ENFORCED_MARKER_RE = re.compile(
    r"Mechanically enforced.*?rules?:\s*(?P<rules>.*?)\s*$", re.IGNORECASE
)


def audit_enforced_markers(
    path: Path, file_lines: Sequence[str], manifest: Manifest | None
) -> list[Warning_]:
    """Check 3 — a visible ``🔒 Mechanically enforced — rules: A, B`` marker must
    name exactly the rules the manifest declares for that section via
    ``source_section``. Flags stale names (in the marker, not the manifest) and
    omitted names (in the manifest for the section, not the marker), so the
    reader-facing badge cannot drift from enforcement reality. No manifest →
    any enforced marker is stale."""
    by_section: dict[str, set[str]] = {}
    rules: tuple[dict, ...] = manifest.rules if manifest is not None else ()
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        source_section = rule.get("source_section")
        if isinstance(source_section, str) and source_section:
            slug = normalise_section_name(source_section)
            by_section.setdefault(slug, set()).add(str(rule.get("name", "")))

    warnings: list[Warning_] = []
    for idx, line in enumerate(file_lines):
        match = _ENFORCED_MARKER_RE.search(line)
        if match is None:
            continue
        section = _section_for_line(file_lines, idx + 1)
        slug = section[1] if section is not None else None
        listed = {
            token.strip().rstrip(".")
            for token in match.group("rules").split(",")
            if token.strip()
        }
        actual = by_section.get(slug, set()) if slug is not None else set()
        # Case-insensitive comparison (F-CASE, R35): a marker naming `ge-22`
        # against a manifest rule `GE-22` is not drift. Diff on casefold, but
        # report the original spellings.
        listed_by_key = {name.casefold(): name for name in listed}
        actual_by_key = {name.casefold(): name for name in actual}
        stale = {listed_by_key[k] for k in listed_by_key.keys() - actual_by_key.keys()}
        omitted = {actual_by_key[k] for k in actual_by_key.keys() - listed_by_key.keys()}
        if not stale and not omitted:
            continue
        parts = []
        if stale:
            parts.append(f"named but not enforced for this section: {sorted(stale)}")
        if omitted:
            parts.append(f"enforced by the manifest but omitted: {sorted(omitted)}")
        section_label = section[0] if section is not None else "(no section)"
        warnings.append(
            Warning_(
                file=path,
                line=idx + 1,
                message=(
                    f'enforced marker in section "{section_label}" drifted from '
                    f"SKILL.rules.toml — " + "; ".join(parts) + "."
                ),
            )
        )

    # F-CONFLICT (R35): a section the manifest enforces must not also carry a
    # judgement-only marker — the two badges contradict, and the enforced-marker
    # scan above cannot see it (a judgement-only marker has no `rules:` line to
    # match). Flag it so a reader-facing badge cannot claim "judgement" while the
    # manifest mechanically enforces the section (Check 3's stated purpose: the
    # badge cannot drift from enforcement reality, in EITHER direction).
    for idx, line in enumerate(file_lines):
        heading = _HEADING_RE.match(line)
        if heading is None:
            continue
        slug = normalise_section_name(heading.group("text"))
        if slug in by_section and _is_judgement_only_section(file_lines, idx + 1):
            warnings.append(
                Warning_(
                    file=path,
                    line=idx + 1,
                    message=(
                        f'section "{heading.group("text")}" carries a judgement-only '
                        f"marker but the manifest enforces rules for it "
                        f"({sorted(by_section[slug])}) — the badge contradicts the "
                        f"manifest; remove the marker or the rules."
                    ),
                )
            )
    return warnings


def enforcement_map(
    file_lines: Sequence[str], manifest: Manifest | None
) -> list[tuple[str, str, str]]:
    """The generated per-skill enforcement map: one row per classified section.

    Returns ``(status, section, detail)`` rows where ``status`` is
    ``"enforced"`` (a manifest rule declares ``source_section`` = this section;
    detail = the rule names), ``"judgement"`` (the section carries a visible
    judgement-only marker; detail = the marker's rationale), or ``"conflict"``
    (F-CONFLICT, R35 — the manifest enforces the section yet it also carries a
    judgement-only marker; the two badges contradict). Derived from the manifest
    + markers, so it cannot drift from the actual rules — the answer to "which
    gates are mechanically enforced vs. left to judgement" at a glance (Nielsen
    visibility; Tufte at-a-glance)."""
    section_rules: dict[str, list[str]] = {}
    rules: tuple[dict, ...] = manifest.rules if manifest is not None else ()
    for rule in rules:
        if isinstance(rule, dict):
            source_section = rule.get("source_section")
            if isinstance(source_section, str) and source_section:
                slug = normalise_section_name(source_section)
                section_rules.setdefault(slug, []).append(str(rule.get("name", "")))

    rows: list[tuple[str, str, str]] = []
    for idx, line in enumerate(file_lines):
        match = _HEADING_RE.match(line)
        if match is None:
            continue
        raw = match.group("text")
        slug = normalise_section_name(raw)
        if slug in section_rules:
            names = ", ".join(sorted(section_rules[slug]))
            if _is_judgement_only_section(file_lines, idx + 1):
                rows.append(
                    ("conflict", raw, f"manifest-enforced ({names}) yet marked judgement-only")
                )
            else:
                rows.append(("enforced", raw, names))
        elif _is_judgement_only_section(file_lines, idx + 1):
            detail = ""
            for j in range(idx + 1, min(idx + 1 + _MARKER_SLOT_LINES, len(file_lines))):
                stripped = file_lines[j].strip()
                if stripped == "":
                    continue
                if _JUDGEMENT_MARKER_RE.search(stripped) and "—" in stripped:
                    detail = stripped.split("—", 1)[-1].strip().rstrip(".")
                break
            rows.append(("judgement", raw, detail))
    return rows


# ---------------------------------------------------------------------------
# Manifest loading.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _LoadResult:
    """Outcome of attempting to load a manifest. M-8: parse SKILL.rules.toml
    once per skill_dir and reuse — earlier passes had four parse attempts on
    the same file in the malformed-manifest path."""

    manifest: Manifest | None
    parse_warning: Warning_ | None


def _load_manifest_result(skill_dir: Path) -> _LoadResult:
    """Single parse of SKILL.rules.toml. I-2 fix: TOMLDecodeError is caught
    and surfaced as a Warning_, never propagated. ADR-RA-011's failure-mode
    policy mandates stderr warnings, never exit-1 tracebacks."""
    manifest_path = skill_dir / "SKILL.rules.toml"
    if not manifest_path.is_file():
        return _LoadResult(manifest=None, parse_warning=None)
    try:
        with manifest_path.open("rb") as fh:
            parsed = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        warning = Warning_(
            file=manifest_path,
            line=1,
            message=(
                f"SKILL.rules.toml is not valid TOML ({exc}). "
                "The pre-commit hook treated the manifest as absent for this run; "
                "fix the syntax before committing."
            ),
        )
        return _LoadResult(manifest=None, parse_warning=warning)
    rules = parsed.get("rules", [])
    if not isinstance(rules, list):
        return _LoadResult(
            manifest=Manifest(path=manifest_path, rules=()), parse_warning=None
        )
    return _LoadResult(
        manifest=Manifest(path=manifest_path, rules=tuple(rules)),
        parse_warning=None,
    )


def _find_skill_dir(start: Path) -> Path | None:
    current = start if start.is_dir() else start.parent
    for candidate in (current, *current.parents):
        if (candidate / "SKILL.rules.toml").is_file():
            return candidate
        if (candidate / "SKILL.md").is_file():
            return candidate
    return None


# ---------------------------------------------------------------------------
# Check 1 — contract-shaped sentences without manifest coverage.
# ---------------------------------------------------------------------------


def scan_file(
    path: Path,
    lines_to_check: Iterable[tuple[int, str]],
    manifest: Manifest | None,
    *,
    full_file_text: str | None = None,
) -> list[Warning_]:
    """Pure function. Returns Check 1 warnings.

    lines_to_check: iterable of (1-based line_no, line_text) — the staged
        added lines, or every line when full_scan is set.
    manifest: parsed SKILL.rules.toml or None (missing manifest is an
        upstream concern; treat as zero matching rules).
    full_file_text: if provided, used for heading lookup. Otherwise the
        path is read.
    """
    if full_file_text is None:
        try:
            full_file_text = path.read_text(encoding="utf-8")
        except (FileNotFoundError, UnicodeDecodeError):
            return []
    # Strip UTF-8 BOM if present so headings on line 1 still match.
    if full_file_text.startswith("﻿"):
        full_file_text = full_file_text[1:]
    file_lines = full_file_text.splitlines()
    # YAML frontmatter carries no section heading and is skill METADATA, not a
    # contract-bearing body — its `description:` routinely trips a contract verb
    # ("must", "before"). Skip it so a skill can reach 0 flagged lines.
    frontmatter_end = _frontmatter_end_line(file_lines)

    warnings: list[Warning_] = []
    rules: tuple[dict, ...] = manifest.rules if manifest is not None else ()

    for line_no, line in lines_to_check:
        if line_no <= frontmatter_end:
            continue
        # M-1: strip leading BOM that may survive on line 1 of newly-added files
        # when the line comes from `git diff --cached`.
        if line.startswith("﻿"):
            line = line[1:]
        if not has_contract_verb(line):
            continue
        section = _section_for_line(file_lines, line_no)
        if section is not None and _is_judgement_only_section(file_lines, line_no):
            continue
        sentence = line.strip()
        if _has_matching_rule(rules, section, sentence):
            continue
        section_label = section[0] if section is not None else "(no section)"
        warnings.append(
            Warning_(
                file=path,
                line=line_no,
                message=(
                    f'"{sentence}" in section "{section_label}" has no matching '
                    f"rule in SKILL.rules.toml. Consider running "
                    f"`gvm-hooks new-rule`, or add a `🧠 **Judgement-only** — "
                    f"<rationale>` marker line under the heading if this is a "
                    f"judgement call, not a mechanically-enforceable contract."
                ),
            )
        )
    return warnings


def _has_matching_rule(
    rules: Sequence[dict],
    section: tuple[str, str] | None,
    sentence: str,
) -> bool:
    section_slug = section[1] if section is not None else None
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        rule_section = rule.get("source_section")
        if (
            section_slug is not None
            and isinstance(rule_section, str)
            and normalise_section_name(rule_section) == section_slug
        ):
            return True
        description = rule.get("description")
        if isinstance(description, str) and sentence and sentence in description:
            return True
    return False


# ---------------------------------------------------------------------------
# Check 2 — manifest rules with dangling source_section.
# ---------------------------------------------------------------------------


def audit_manifest(manifest: Manifest, rule_files: Iterable[Path]) -> list[Warning_]:
    """Pure function. Returns Check 2 warnings (dangling source_section)."""
    known_slugs: set[str] = set()
    known_raw: list[str] = []
    for file_path in rule_files:
        try:
            text = file_path.read_text(encoding="utf-8")
        except (FileNotFoundError, UnicodeDecodeError):
            continue
        if text.startswith("﻿"):
            text = text[1:]
        for line in text.splitlines():
            match = _HEADING_RE.match(line)
            if match:
                raw = match.group("text")
                known_slugs.add(normalise_section_name(raw))
                known_raw.append(raw)

    warnings: list[Warning_] = []
    for index, rule in enumerate(manifest.rules):
        if not isinstance(rule, dict):
            continue
        source_section = rule.get("source_section")
        if not isinstance(source_section, str) or not source_section:
            continue
        slug = normalise_section_name(source_section)
        if slug in known_slugs:
            continue
        suggestions = difflib.get_close_matches(source_section, known_raw, n=1)
        suggestion = f' (did you mean "{suggestions[0]}"?)' if suggestions else ""
        rule_name = rule.get("name", f"rule[{index}]")
        warnings.append(
            Warning_(
                file=manifest.path,
                line=index + 1,
                message=(
                    f'rule "{rule_name}" references source_section '
                    f'"{source_section}" but no rule-bearing file has such a '
                    f"section{suggestion}."
                ),
            )
        )
    return warnings


# ---------------------------------------------------------------------------
# Git plumbing.
# ---------------------------------------------------------------------------


def _git_toplevel(cwd: Path) -> Path | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    root = result.stdout.strip()
    return Path(root) if root else None


def _staged_md_files(cwd: Path) -> list[Path]:
    root = _git_toplevel(cwd)
    if root is None:
        return []
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=AM"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return []
    paths: list[Path] = []
    for raw in result.stdout.splitlines():
        raw = raw.strip()
        if not raw or not raw.endswith(".md"):
            continue
        paths.append((root / raw).resolve())
    return paths


def _staged_added_lines(path: Path) -> list[tuple[int, str]]:
    """Return (line_no, content) for every added line in the staged diff
    of `path`. Falls back to the full file contents if git is unavailable
    or the path is not in a git repo.

    I-4 fix: resolve the repo toplevel and run git from THERE rather than
    from `path.parent`. In a submodule, `cwd=path.parent` would land
    inside the submodule's index and silently return empty for paths
    tracked by the outer repo.
    """
    toplevel = _git_toplevel(path.parent)
    if toplevel is None:
        return _all_lines(path)
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "-U0", "--", str(path)],
            cwd=toplevel,
            capture_output=True,
            text=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return _all_lines(path)
    return _parse_unified_diff(result.stdout)


_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _parse_unified_diff(diff_text: str) -> list[tuple[int, str]]:
    """Extract (1-based line number, content) for every `+` line."""
    added: list[tuple[int, str]] = []
    current_line: int | None = None
    for line in diff_text.splitlines():
        header = _HUNK_HEADER_RE.match(line)
        if header:
            current_line = int(header.group(1))
            continue
        if current_line is None:
            continue
        if line.startswith("+++"):
            continue
        # M-6: `\ No newline at end of file` marker must not bump the counter.
        # M-9: match the marker form precisely rather than every `\…` line.
        if line.startswith("\\ "):
            continue
        if line.startswith("+"):
            added.append((current_line, line[1:]))
            current_line += 1
        elif line.startswith("-"):
            continue
        else:
            current_line += 1
    return added


def _all_lines(path: Path) -> list[tuple[int, str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return []
    if text.startswith("﻿"):
        text = text[1:]
    return [(i + 1, line) for i, line in enumerate(text.splitlines())]


# ---------------------------------------------------------------------------
# Output rendering.
# ---------------------------------------------------------------------------


def render_warnings(warnings: Sequence[Warning_]) -> str:
    if not warnings:
        return "gvm-hooks-precommit: 0 warnings\n"
    plural = "s" if len(warnings) != 1 else ""
    # M-2: blank line between header and findings, per ADR-RA-011 §Output format.
    lines = [f"gvm-hooks-precommit: {len(warnings)} warning{plural}\n", "\n"]
    for w in warnings:
        lines.append(f"  {w.file}:{w.line} — {w.message}\n")
    return "".join(lines)


# ---------------------------------------------------------------------------
# High-level driver.
# ---------------------------------------------------------------------------


def precommit(
    *,
    paths: Sequence[Path] | None,
    cwd: Path,
    full_scan: bool = False,
) -> tuple[list[Warning_], int]:
    """Drive Check 1 + Check 2 + Check 3 for the given paths.

    Check 3 (enforced-marker drift, `audit_enforced_markers`) runs per skill
    with a SKILL.md, manifest-present or not — a `🔒 Mechanically enforced`
    badge with no manifest to back it is itself drift.

    paths: explicit file list (pre-commit framework convention). When None,
        discovers staged *.md via git.
    cwd: working directory for git invocation.
    full_scan: if True, every line of each path is treated as a candidate
        (used by `--scan <file>` and for testing). Otherwise added lines
        only via `git diff --cached -U0`.
    """
    if paths is None:
        paths = _staged_md_files(cwd)
    paths = [p.resolve() for p in paths if p.suffix == ".md"]

    if not paths:
        return [], 0

    skill_dirs_by_path: dict[Path, Path | None] = {}
    for p in paths:
        skill_dirs_by_path[p] = _find_skill_dir(p)

    # M-8: parse each unique manifest once and cache the result.
    load_cache: dict[Path, _LoadResult] = {}
    for skill_dir in skill_dirs_by_path.values():
        if skill_dir is None or skill_dir in load_cache:
            continue
        load_cache[skill_dir] = _load_manifest_result(skill_dir)

    warnings: list[Warning_] = []

    # I-1 fix: if a skill_dir has SKILL.md but no SKILL.rules.toml, emit a
    # SINGLE "no manifest" warning rather than N per-sentence warnings.
    skill_dirs_missing_manifest: set[Path] = set()
    for skill_dir, result in load_cache.items():
        manifest_path = skill_dir / "SKILL.rules.toml"
        if not manifest_path.is_file() and (skill_dir / "SKILL.md").is_file():
            skill_dirs_missing_manifest.add(skill_dir)

    for skill_dir in sorted(skill_dirs_missing_manifest):
        warnings.append(
            Warning_(
                file=skill_dir / "SKILL.md",
                line=1,
                message=(
                    "skill directory has SKILL.md but no SKILL.rules.toml. "
                    "Run `python -m gvm_hooks init <skill_path>` to scaffold "
                    "a manifest, or `opt-out` to mark the skill as exempt."
                ),
            )
        )

    # I-2 surface: malformed manifests (one warning per skill_dir).
    for result in load_cache.values():
        if result.parse_warning is not None:
            warnings.append(result.parse_warning)

    for path in paths:
        skill_dir = skill_dirs_by_path[path]
        if skill_dir is not None and skill_dir in skill_dirs_missing_manifest:
            continue
        manifest = load_cache[skill_dir].manifest if skill_dir is not None else None
        if full_scan:
            lines = _all_lines(path)
        else:
            lines = _staged_added_lines(path)
        warnings.extend(scan_file(path, lines, manifest))

    # Check 2 once per unique manifest.
    seen_manifests: set[Path] = set()
    for skill_dir, result in load_cache.items():
        manifest = result.manifest
        if manifest is None or manifest.path in seen_manifests:
            continue
        seen_manifests.add(manifest.path)
        rule_files = _rule_bearing_files(skill_dir)
        warnings.extend(audit_manifest(manifest, rule_files))

    # Check 3 — enforced-marker drift, once per skill with a SKILL.md carrying
    # visible `🔒 Mechanically enforced` markers. Runs even when the manifest is
    # absent (F-NULLMANIFEST, R35): audit_enforced_markers documents "no manifest
    # → any enforced marker is stale", and the `coverage` CLI relies on that, so
    # the hook must call it uniformly rather than skip manifest-less skills — a
    # 🔒 marker with no manifest to back it is exactly the drift to surface.
    for skill_dir, result in load_cache.items():
        manifest = result.manifest
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        try:
            marker_lines = skill_md.read_text(encoding="utf-8").splitlines()
        except (FileNotFoundError, UnicodeDecodeError):
            continue
        warnings.extend(audit_enforced_markers(skill_md, marker_lines, manifest))

    return warnings, 0


def _rule_bearing_files(skill_dir: Path) -> list[Path]:
    files: list[Path] = []
    skill_md = skill_dir / "SKILL.md"
    if skill_md.is_file():
        files.append(skill_md)
    references = skill_dir / "references"
    if references.is_dir():
        files.extend(sorted(references.rglob("*.md")))
    return files


# ---------------------------------------------------------------------------
# Module entrypoint (CLI is in __main__.py).
# ---------------------------------------------------------------------------


def main(argv: Sequence[str]) -> int:
    full_scan = False
    paths: list[Path] = []
    args = list(argv)
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--scan":
            full_scan = True
            i += 1
            continue
        if arg == "--":
            paths.extend(Path(a) for a in args[i + 1 :])
            break
        if arg.startswith("--"):
            sys.stderr.write(f"error: unknown flag {arg!r}\n")
            return 2
        paths.append(Path(arg))
        i += 1

    cwd = Path.cwd()
    explicit_paths = paths if paths else None
    warnings, exit_code = precommit(paths=explicit_paths, cwd=cwd, full_scan=full_scan)
    sys.stderr.write(render_warnings(warnings))
    return exit_code
