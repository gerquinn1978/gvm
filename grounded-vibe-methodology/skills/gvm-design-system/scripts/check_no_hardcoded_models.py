"""Single-source guard for shared rule 22 (cognitive-demand model tiers).

A skill file must never hardcode a model name in dispatch form
(`model: haiku` / `model: sonnet` / `model: opus`) — it names the demand tier
(HIGH / MEDIUM / LOW) and lets rule 22 resolve it. This guard fails when any
`SKILL.md` re-hardcodes a model in that form, so the tier contract can't
silently rot back to the per-site duplication it replaced ("LLM judges,
mechanical code enforces"; phantom-gate avoidance).

Scope: `SKILL.md` files only. Reference files that legitimately document the
tier→model default table (e.g. `references/shared-rules.md`) are not scanned;
bare prose mentions of a model name are not flagged — only the `model: <name>`
dispatch form.

CLI: `python check_no_hardcoded_models.py [<skills_root>]` — exits 1 on any
violation, 0 when clean. Default root: the `skills/` dir this script lives under.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

# The dispatch form only: `model:` (the Agent-tool parameter) followed by a
# hardcoded tier model, optionally quoted/backticked. A bare word "haiku" in
# prose does not match — only the `model: <name>` shape a dispatch instruction
# uses.
_DISPATCH_RE = re.compile(r"model\s*[:=]\s*['\"`]?\s*(haiku|sonnet|opus)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Violation:
    path: Path
    line_no: int
    model: str
    line: str


def find_violations(skills_root: Path) -> list[Violation]:
    """Return every hardcoded-model dispatch form across `*/SKILL.md` under
    `skills_root`, sorted by path then line."""
    violations: list[Violation] = []
    for skill_md in sorted(skills_root.glob("*/SKILL.md")):
        try:
            lines = skill_md.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for i, line in enumerate(lines, start=1):
            match = _DISPATCH_RE.search(line)
            if match is not None:
                violations.append(
                    Violation(
                        path=skill_md,
                        line_no=i,
                        model=match.group(1).lower(),
                        line=line.strip(),
                    )
                )
    return violations


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]) if args else Path(__file__).resolve().parents[2]
    violations = find_violations(root)
    if not violations:
        return 0
    sys.stderr.write(
        "hardcoded model dispatch-forms found — replace each with a rule-22 "
        "cognitive-demand tier reference (HIGH / MEDIUM / LOW):\n"
    )
    for v in violations:
        sys.stderr.write(
            f"  {v.path}:{v.line_no}: `model: {v.model}` — use the tier instead\n"
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
