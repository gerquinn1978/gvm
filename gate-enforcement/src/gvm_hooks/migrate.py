"""Migration tool: scan prose Hard Gates, emit draft manifests.

Spec: `specs/rule-authoring.md` ADR-RA-009 + ADR-RA-009b. Resolves GE-19 + GE-20.

CLI: `python -m gvm_hooks migrate <skill_path> [--also-scan <path>] ...`

The classifier is deterministic — pure stdlib, no LLM. First-match-wins
over the §6 pattern table. The draft manifest is never auto-activated:
the author renames `SKILL.rules.toml.draft` → `SKILL.rules.toml` after
review.
"""

from __future__ import annotations

import datetime as _dt
import re
import types
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from gvm_hooks._text import HEADING_RE, normalise_section_name


# ---------------------------------------------------------------------------
# Public constants — single source of truth (ADR-RA-009 §2 / ADR-RA-011 §4).
# P5-C07 (precommit) imports _CONTRACT_VERBS rather than re-listing.
# ---------------------------------------------------------------------------

_CONTRACT_VERBS: tuple[str, ...] = (
    "MUST",
    "SHALL",
    "always",
    "never",
    "before",
    "after",
    "do not",
    "shall not",
    "must not",
)

_TARGET_TOKENS: tuple[str, ...] = (
    "tool",
    "read",
    "write",
    "audit",
    "manifest",
    "file",
    "skill",
    "rule",
    "expert",
    "agent",
    "finding",
    "pair",
)

_HEDGING_CUES: tuple[str, ...] = (
    "prefer",
    "consider",
    "avoid",
    "when possible",
    "generally",
)

_HEADING_RE = HEADING_RE


# ---------------------------------------------------------------------------
# Frozen records (Kleppmann immutability — DDIA Ch. 5).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MigratedRule:
    source_file: Path
    source_line: int
    source_section: str | None
    sentence: str
    predicate_type: str
    # Wrapped in MappingProxyType at construction (see _make_rule) so the
    # frozen dataclass's immutability extends to the config payload.
    predicate_config: Mapping[str, object]
    confidence: str
    pattern_id: str


@dataclass(frozen=True)
class FlaggedSentence:
    source_file: Path
    source_line: int
    source_section: str | None
    sentence: str
    reason: str


@dataclass(frozen=True)
class MigrationReport:
    skill_id: str
    files_scanned: tuple[Path, ...]
    auto_rules: tuple[MigratedRule, ...]
    judgement_rules: tuple[FlaggedSentence, ...]
    ambiguous_rules: tuple[FlaggedSentence, ...]
    draft_manifest_path: Path | None


# ---------------------------------------------------------------------------
# Pattern table (ADR-RA-009 §6).
# Order is load-bearing — first match wins.
# Each pattern is (id, sentence_regex, predicate_type, confidence, config_builder).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Pattern:
    pattern_id: str
    regex: re.Pattern[str]
    predicate_type: str
    confidence: str
    # builder takes the match object and returns the predicate_config dict
    config_builder: callable  # type: ignore[type-arg]


def _config_cite(m: re.Match[str]) -> dict:
    return {"path": m.group("path")}


def _config_pair(m: re.Match[str]) -> dict:
    return {"primary_suffix": ".md", "pair_suffix": ".html"}


_TOOLS = ("Read", "Write", "Edit", "Bash", "Glob", "Grep", "Agent")


def _config_toolseq(m: re.Match[str]) -> dict:
    return {
        "after_tool": m.group("after").capitalize(),
        "expected_tool": m.group("expected").capitalize(),
        "within_next_n_calls": int(m.group("n")),
    }


def _config_exist(m: re.Match[str]) -> dict:
    return {"path": m.group("path"), "must_exist": True}


def _config_parallel(m: re.Match[str]) -> dict:
    n_text = m.group("n")
    n = int(n_text) if n_text and n_text.isdigit() else 2
    return {"min_concurrent_agents": n}


def _config_content(m: re.Match[str]) -> dict:
    return {"path": m.group("path"), "must_contain": m.group("token")}


def _config_triage(m: re.Match[str]) -> dict:
    # DR4 / P5-C05 regression-pinned regex: REAL alternation, NOT \| escape.
    # Inline `(?i)` flag — the consumer compiles the regex without explicit
    # IGNORECASE; the inline form keeps the contract self-contained.
    return {
        "finding_marker_regex": r"(?i)\[(?:critical|important)\]",
        "require_ask_user_question_between": True,
    }


_TOOL_GROUP = "|".join(_TOOLS)

_PATTERNS: tuple[_Pattern, ...] = (
    _Pattern(
        pattern_id="P-CITE",
        regex=re.compile(
            r"after\s+(?:reading|loading)\s+(?P<path>[\w./-]+\.md).*?log.*?(?:every\s+cited\s+)?expert",
            re.IGNORECASE,
        ),
        predicate_type="citation-extraction",
        confidence="high",
        config_builder=_config_cite,
    ),
    _Pattern(
        pattern_id="P-PAIR",
        regex=re.compile(
            r"(?:every|each)\s+\.?md\s+(?:write|edit|file).*?(?:must|shall).*?(?:paired|have).*?\.html",
            re.IGNORECASE,
        ),
        predicate_type="paired-file",
        confidence="high",
        config_builder=_config_pair,
    ),
    _Pattern(
        pattern_id="P-TOOLSEQ",
        regex=re.compile(
            rf"after\s+(?P<after>{_TOOL_GROUP})\b.*?within\s+(?P<n>\d+)\s+(?:calls|tools).*?(?P<expected>{_TOOL_GROUP})\b",
            re.IGNORECASE,
        ),
        predicate_type="tool-sequence",
        confidence="high",
        config_builder=_config_toolseq,
    ),
    _Pattern(
        pattern_id="P-EXIST",
        regex=re.compile(
            r"(?:produce|produces|generate|generates|create|creates)\s+(?P<path>[\w./-]+\.(?:md|json|toml|html|jsonl))\b",
            re.IGNORECASE,
        ),
        predicate_type="artefact-existence",
        confidence="medium",
        config_builder=_config_exist,
    ),
    _Pattern(
        pattern_id="P-PARALLEL",
        regex=re.compile(
            r"(?:dispatch|invoke|run)\s+(?P<n>\d+|multiple|several|all)\s+(?:agents|subagents).*?(?:in\s+parallel|concurrently|same\s+message)",
            re.IGNORECASE,
        ),
        predicate_type="parallel-dispatch",
        confidence="high",
        config_builder=_config_parallel,
    ),
    _Pattern(
        pattern_id="P-CONTENT",
        regex=re.compile(
            r"(?P<path>[\w./-]+\.md)\s+(?:must|shall)\s+(?:contain|include|have)\s+[`\"'](?P<token>[^`\"']+)[`\"']",
            re.IGNORECASE,
        ),
        predicate_type="content-shape",
        confidence="medium",
        config_builder=_config_content,
    ),
    _Pattern(
        # DR4 / P5-C05 regression: alternation MUST be `critical|important`,
        # not `critical\|important` (literal-pipe-escape silently matches zero prose).
        pattern_id="P-TRIAGE",
        regex=re.compile(
            r"(?:critical|important)\s+findings?\s+(?:must|shall)\s+be\s+triaged|require\s+AskUserQuestion",
            re.IGNORECASE,
        ),
        predicate_type="triage-bypass",
        confidence="high",
        config_builder=_config_triage,
    ),
)


# Sentinel pattern_id for judgement classifier (not a regex — checked separately).
_JUDGEMENT_PATTERN_ID = "P-JUDGEMENT"


# ---------------------------------------------------------------------------
# Classifier.
# ---------------------------------------------------------------------------


def has_contract_verb(line: str) -> bool:
    """Public detector — P5-C07 precommit imports this to keep verb-detection
    behaviour identical across migrate and precommit (Brooks conceptual
    integrity; Hunt & Thomas DRY). Substring case-insensitive match against
    `_CONTRACT_VERBS`."""
    lower = line.lower()
    return any(v.lower() in lower for v in _CONTRACT_VERBS)


# Backward-compatible private alias for migrate's internal callers.
_has_contract_verb = has_contract_verb


def _has_target_token(line: str) -> bool:
    lower = line.lower()
    return any(t in lower for t in _TARGET_TOKENS)


def _has_hedging_cue(line: str) -> bool:
    lower = line.lower()
    return any(cue in lower for cue in _HEDGING_CUES)


def _classify_sentence(
    line: str,
    *,
    line_no: int,
    source_file: Path,
    section: str | None,
) -> MigratedRule | FlaggedSentence | None:
    """Classify one prose line per ADR-RA-009 §6.

    Order of checks:
    1. Try each auto pattern (P-CITE..P-TRIAGE). First match → MigratedRule.
       Matching a pattern defines the sentence as contract-shaped — the patterns
       themselves carry the structural signal (verb + path + clause).
    2. Hedging cue (P-JUDGEMENT) → FlaggedSentence (judgement). Per spec
       row P-JUDGEMENT: "regardless of contract verb."
    3. Contract verb + target token → FlaggedSentence (ambiguous).
    4. Otherwise → None.
    """
    sentence = line.strip()
    if not sentence:
        return None

    for pattern in _PATTERNS:
        m = pattern.regex.search(sentence)
        if m is not None:
            return MigratedRule(
                source_file=source_file,
                source_line=line_no,
                source_section=section,
                sentence=sentence,
                predicate_type=pattern.predicate_type,
                predicate_config=types.MappingProxyType(
                    dict(pattern.config_builder(m))
                ),
                confidence=pattern.confidence,
                pattern_id=pattern.pattern_id,
            )

    if _has_hedging_cue(sentence):
        return FlaggedSentence(
            source_file=source_file,
            source_line=line_no,
            source_section=section,
            sentence=sentence,
            reason="judgement-only (hedging cue: prefer/consider/avoid/...)",
        )

    if _has_contract_verb(sentence) and _has_target_token(sentence):
        return FlaggedSentence(
            source_file=source_file,
            source_line=line_no,
            source_section=section,
            sentence=sentence,
            reason="ambiguous — contract-shaped but no §6 pattern matched",
        )

    return None


# ---------------------------------------------------------------------------
# File walking + heading tracking.
# ---------------------------------------------------------------------------


def _iter_md_files(skill_path: Path) -> tuple[Path, ...]:
    if skill_path.is_file() and skill_path.suffix == ".md":
        return (skill_path,)
    return tuple(sorted(skill_path.rglob("*.md")))


def _scan_file(
    md_file: Path,
    relative_to: Path,
) -> tuple[
    tuple[MigratedRule, ...], tuple[FlaggedSentence, ...], tuple[FlaggedSentence, ...]
]:
    text = md_file.read_text(encoding="utf-8-sig")  # `utf-8-sig` strips UTF-8 BOM
    current_section: str | None = None
    autos: list[MigratedRule] = []
    judgements: list[FlaggedSentence] = []
    ambiguous: list[FlaggedSentence] = []

    try:
        rel = md_file.relative_to(relative_to)
    except ValueError:
        rel = md_file

    for i, line in enumerate(text.splitlines(), start=1):
        heading = _HEADING_RE.match(line)
        if heading:
            current_section = normalise_section_name(heading.group("text"))
            continue

        result = _classify_sentence(
            line,
            line_no=i,
            source_file=rel,
            section=current_section,
        )
        if result is None:
            continue
        if isinstance(result, MigratedRule):
            autos.append(result)
        elif result.reason.startswith("judgement-only"):
            judgements.append(result)
        else:
            ambiguous.append(result)

    return tuple(autos), tuple(judgements), tuple(ambiguous)


# ---------------------------------------------------------------------------
# Draft manifest + report writers.
# ---------------------------------------------------------------------------


def _toml_quote(value: str) -> str:
    """Hand TOML quote for string values. Doubles backslashes; escapes embedded quotes."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _format_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _toml_quote(value)
    raise TypeError(f"unsupported TOML value type: {type(value).__name__}")


def _rule_name_from(rule: MigratedRule, idx: int) -> str:
    if rule.source_section:
        return f"{rule.source_section}-{rule.pattern_id.lower()}"
    return f"rule-{idx}-{rule.pattern_id.lower()}"


def _write_draft_manifest(
    skill_path: Path,
    auto_rules: tuple[MigratedRule, ...],
    ambiguous_rules: tuple[FlaggedSentence, ...],
    judgement_rules: tuple[FlaggedSentence, ...],
) -> Path:
    # ADR-RA-009 §4: the migration tool never writes a file named
    # SKILL.rules.toml — only the .draft form. The author renames after review.
    draft = skill_path / "SKILL.rules.toml.draft"
    lines: list[str] = []
    today = _dt.date.today().isoformat()
    lines.append(
        f"# SKILL.rules.toml.draft — generated by gvm-hooks migrate on {today}"
    )
    lines.append(
        "# Review each rule, fill TODOs, rename to SKILL.rules.toml to activate."
    )
    lines.append("")
    lines.append("schema_version = 1")
    lines.append('description = "Draft manifest — review before activating"')
    lines.append("")

    for idx, rule in enumerate(auto_rules, start=1):
        name = _rule_name_from(rule, idx)
        lines.append("[[rules]]")
        lines.append(f"name = {_toml_quote(name)}")
        lines.append('event = "Stop"  # default; author may change')
        lines.append('enforcement = "warn"  # draft default — never block')
        lines.append('on_error = "continue"  # draft default')
        if rule.source_section:
            lines.append(f"source_section = {_toml_quote(rule.source_section)}")
        lines.append(f"description = {_toml_quote(rule.sentence)}")
        lines.append(
            f"# source: {rule.source_file}:{rule.source_line}; "
            f"pattern: {rule.pattern_id}; confidence: {rule.confidence}"
        )
        lines.append("")
        lines.append("[rules.predicate]")
        lines.append(f"type = {_toml_quote(rule.predicate_type)}")
        lines.append("")
        lines.append("[rules.predicate.config]")
        for key, value in rule.predicate_config.items():
            lines.append(f"{key} = {_format_value(value)}")
        lines.append("")

    if ambiguous_rules:
        lines.append("# --- Ambiguous sentences (TODO placeholders) ---")
        lines.append(
            "# These contract-shaped sentences matched no §6 pattern. Fill in the"
        )
        lines.append(
            "# predicate type + config by hand, or remove the [[rules]] entry."
        )
        lines.append("")
        for idx, flagged in enumerate(ambiguous_rules, start=1):
            lines.append("[[rules]]")
            lines.append(f'name = "todo-ambiguous-{idx}"')
            lines.append('event = "Stop"')
            lines.append('enforcement = "warn"')
            lines.append('on_error = "continue"')
            if flagged.source_section:
                lines.append(f"source_section = {_toml_quote(flagged.source_section)}")
            lines.append(f"description = {_toml_quote(flagged.sentence)}")
            lines.append(
                f"# source: {flagged.source_file}:{flagged.source_line}; ambiguous"
            )
            lines.append("")
            lines.append("[rules.predicate]")
            lines.append(
                'type = "TODO"  # fill in: one of the eight built-in predicate types'
            )
            lines.append("")
            lines.append("[rules.predicate.config]")
            lines.append("# TODO: predicate-specific config keys")
            lines.append("")

    if judgement_rules:
        lines.append("# --- Judgement-only sentences (no rule emitted) ---")
        for flagged in judgement_rules:
            lines.append(
                f"# {flagged.source_file}:{flagged.source_line}: {flagged.sentence}"
            )

    draft.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return draft


def _write_report(
    report_path: Path,
    skill_id: str,
    files_scanned: tuple[Path, ...],
    auto_rules: tuple[MigratedRule, ...],
    judgement_rules: tuple[FlaggedSentence, ...],
    ambiguous_rules: tuple[FlaggedSentence, ...],
) -> None:
    lines: list[str] = []
    lines.append(f"# Migration Report — {skill_id}")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"- Files scanned: {len(files_scanned)}")
    lines.append(f"- Auto-migrated rules: {len(auto_rules)}")
    lines.append(
        f"- Judgement-only sentences (flagged as comments): {len(judgement_rules)}"
    )
    lines.append(f"- Ambiguous sentences (TODO placeholders): {len(ambiguous_rules)}")
    lines.append("")
    lines.append("## Auto-migrated rules")
    lines.append("| Source file:line | Sentence | Predicate type | Confidence |")
    lines.append("|---|---|---|---|")
    for r in auto_rules:
        sentence = r.sentence.replace("|", "\\|")
        lines.append(
            f"| {r.source_file}:{r.source_line} | {sentence} | {r.predicate_type} | {r.confidence} |"
        )
    lines.append("")
    lines.append("## Judgement-only (no rule emitted)")
    lines.append("| Source file:line | Sentence | Reason |")
    lines.append("|---|---|---|")
    for j in judgement_rules:
        sentence = j.sentence.replace("|", "\\|")
        lines.append(f"| {j.source_file}:{j.source_line} | {sentence} | {j.reason} |")
    lines.append("")
    lines.append("## Ambiguous (TODO placeholders in draft)")
    lines.append("| Source file:line | Sentence | Why ambiguous |")
    lines.append("|---|---|---|")
    for a in ambiguous_rules:
        sentence = a.sentence.replace("|", "\\|")
        lines.append(f"| {a.source_file}:{a.source_line} | {sentence} | {a.reason} |")
    lines.append("")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Public API.
# ---------------------------------------------------------------------------


def migrate(
    skill_path: Path,
    *,
    also_scan: tuple[Path, ...] = (),
    write_draft: bool = True,
    report_path: Path | None = None,
) -> MigrationReport:
    """Walk a skill tree, classify contract-shaped sentences, write a draft manifest + report."""
    skill_path = Path(skill_path).resolve()
    if not skill_path.exists():
        raise FileNotFoundError(f"skill path does not exist: {skill_path}")
    if not skill_path.is_dir():
        raise NotADirectoryError(f"skill path is not a directory: {skill_path}")

    files = list(_iter_md_files(skill_path))
    for extra in also_scan:
        extra = Path(extra).resolve()
        if not extra.exists() or not extra.is_file():
            raise FileNotFoundError(f"--also-scan target missing: {extra}")
        files.append(extra)

    all_auto: list[MigratedRule] = []
    all_judgement: list[FlaggedSentence] = []
    all_ambiguous: list[FlaggedSentence] = []

    for md in files:
        autos, judgements, ambiguous = _scan_file(md, skill_path)
        all_auto.extend(autos)
        all_judgement.extend(judgements)
        all_ambiguous.extend(ambiguous)

    draft_path: Path | None = None
    if write_draft:
        draft_path = _write_draft_manifest(
            skill_path,
            tuple(all_auto),
            tuple(all_ambiguous),
            tuple(all_judgement),
        )

    final_report_path = report_path or (skill_path / "SKILL.rules.migration-report.md")
    _write_report(
        final_report_path,
        skill_id=skill_path.name,
        files_scanned=tuple(files),
        auto_rules=tuple(all_auto),
        judgement_rules=tuple(all_judgement),
        ambiguous_rules=tuple(all_ambiguous),
    )

    return MigrationReport(
        skill_id=skill_path.name,
        files_scanned=tuple(files),
        auto_rules=tuple(all_auto),
        judgement_rules=tuple(all_judgement),
        ambiguous_rules=tuple(all_ambiguous),
        draft_manifest_path=draft_path,
    )
