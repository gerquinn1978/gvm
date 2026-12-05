"""`python -m gvm_hooks new-rule` — rule-authoring CLI (P5-C06, ADR-RA-010).

Scaffolds a new rule section from the packaged template, optionally opens
an editor on the scaffolded draft, and (via `--finish`) appends a filled
draft into the skill's `SKILL.md`.

Editor selection order:
  1. ``GVM_HOOKS_EDITOR`` env (test/CI override)
  2. ``EDITOR`` env (Unix convention)
  3. Platform default — ``vi`` on POSIX, ``notepad.exe`` on Windows
  4. No-editor fallback: print path + instruction, exit 0
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path

from gvm_hooks._atomic import atomic_write_bytes

_DRAFT_FILENAME = ".gvm-new-rule-draft.md"
_DEFAULT_TARGET_FILENAME = "SKILL.md"

# Matches angle-bracketed placeholders the template uses for fill-in fields,
# e.g. ``<short imperative title>`` or ``<TODO marker>``. Discrimination rule:
# every legitimate template placeholder is multi-token (contains at least one
# space, hyphen, or underscore between alphanumerics). Bare HTML tags like
# ``<details>`` and Markdown autolinks like ``<https://example.com>`` are
# single-token and are correctly excluded by the multi-token requirement.
_PLACEHOLDER_RE = re.compile(
    r"<([A-Za-z][A-Za-z0-9]*(?:[ _-][A-Za-z0-9][A-Za-z0-9]*)+)>"
)

_USAGE = (
    "usage: python -m gvm_hooks new-rule <skill_path> "
    "[--finish <draft_path>] [--target-file <path>]\n"
)


def _template_text() -> str:
    """Read the packaged rule template body."""
    return (
        resources.files("gvm_hooks")
        .joinpath("templates")
        .joinpath("rule-template.md")
        .read_text(encoding="utf-8")
    )


def select_editor() -> str | None:
    """Return the editor executable path, or None for the no-editor fallback."""
    for var in ("GVM_HOOKS_EDITOR", "EDITOR"):
        value = os.environ.get(var)
        if value:
            resolved = shutil.which(value) or (value if Path(value).is_file() else None)
            if resolved:
                return resolved
    default = "notepad.exe" if sys.platform.startswith("win") else "vi"
    return shutil.which(default)


def find_placeholders(body: str) -> list[str]:
    """Return remaining template placeholders in ``body`` (empty list = clean)."""
    return _PLACEHOLDER_RE.findall(body)


def _scaffold_draft(skill_path: Path) -> Path:
    draft_path = skill_path / _DRAFT_FILENAME
    atomic_write_bytes(draft_path, _template_text().encode("utf-8"), mode=0o644)
    return draft_path


def _append_to_target(content: str, target: Path) -> None:
    """Atomically append ``content`` to ``target``.

    Reads the existing target, concatenates, writes the result atomically
    (Kleppmann DDIA Ch.7 — partial appends to SKILL.md would brick downstream
    parsing). Separator logic preserves a single blank line between the
    existing body and the appended block:
      - empty target: no separator
      - target ends with "\\n\\n" (already a blank trailer): no separator
      - target ends with single "\\n": insert one extra "\\n" to make a blank
      - target ends with no newline: insert one "\\n" (no blank — defensive)
    Trailing newline is enforced on the final bytes.
    """
    existing = target.read_bytes() if target.exists() else b""
    if not existing or existing.endswith(b"\n\n"):
        separator = b""
    else:
        separator = b"\n"
    new_bytes = existing + separator + content.encode("utf-8")
    if not new_bytes.endswith(b"\n"):
        new_bytes += b"\n"
    atomic_write_bytes(target, new_bytes, mode=0o644)


def _finish(draft_path: Path, target: Path) -> int:
    if not draft_path.is_file():
        sys.stderr.write(f"error: {draft_path}: draft path does not exist\n")
        return 1
    try:
        body = draft_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        sys.stderr.write(
            f"error: {draft_path}: file is not valid UTF-8 ({exc.reason})\n"
        )
        return 1
    remaining = find_placeholders(body)
    if remaining:
        # Dedupe while preserving order for readable output.
        seen: set[str] = set()
        unique = [p for p in remaining if not (p in seen or seen.add(p))]
        sys.stderr.write(
            f"error: {draft_path} still contains unfilled placeholders: "
            f"{', '.join(repr(p) for p in unique)}\n"
        )
        return 1
    try:
        _append_to_target(body, target)
        draft_path.unlink()
    except OSError as exc:
        sys.stderr.write(
            f"error: failed to append draft to {target}: {exc}; "
            f"draft preserved at {draft_path}\n"
        )
        return 1
    sys.stdout.write(f"appended: {target}\n")
    return 0


def _no_editor_message(draft_path: Path) -> str:
    return (
        f"gvm-hooks: no editor available; edit {draft_path} manually and "
        f"re-run `python -m gvm_hooks new-rule --finish {draft_path}` to append.\n"
    )


def main(argv: list[str]) -> int:
    if not argv:
        sys.stderr.write(_USAGE)
        return 2

    skill_path_arg = argv[0]
    finish_draft: str | None = None
    target_override: str | None = None
    i = 1
    while i < len(argv):
        flag = argv[i]
        if flag == "--finish":
            if i + 1 >= len(argv):
                sys.stderr.write("error: --finish requires a draft path\n")
                return 2
            finish_draft = argv[i + 1]
            i += 2
        elif flag == "--target-file":
            if i + 1 >= len(argv):
                sys.stderr.write("error: --target-file requires a path\n")
                return 2
            target_override = argv[i + 1]
            i += 2
        else:
            sys.stderr.write(f"error: unknown flag {flag!r}\n{_USAGE}")
            return 2

    skill_path = Path(skill_path_arg)
    if not skill_path.exists():
        sys.stderr.write(f"error: {skill_path}: skill path does not exist\n")
        return 1
    if not skill_path.is_dir():
        sys.stderr.write(f"error: {skill_path}: not a directory\n")
        return 1

    target = (
        Path(target_override)
        if target_override
        else skill_path / _DEFAULT_TARGET_FILENAME
    )

    if finish_draft is not None:
        return _finish(Path(finish_draft), target)

    try:
        draft_path = _scaffold_draft(skill_path)
    except OSError as exc:
        sys.stderr.write(f"error: failed to scaffold draft in {skill_path}: {exc}\n")
        return 1
    editor = select_editor()
    if editor is None:
        sys.stdout.write(_no_editor_message(draft_path))
        return 0

    try:
        subprocess.run([editor, str(draft_path)], check=False)
    except (FileNotFoundError, PermissionError) as exc:
        sys.stderr.write(
            f"error: failed to spawn editor {editor!r}: {exc}; "
            f"draft preserved at {draft_path}\n"
        )
        return 1

    # After the editor returns, re-read the draft. If still templated,
    # surface the same fallback message (the user can edit and `--finish`).
    try:
        body = draft_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        sys.stderr.write(
            f"error: failed to read draft after editor returned: {exc}; "
            f"draft expected at {draft_path}\n"
        )
        return 1
    remaining = find_placeholders(body)
    if remaining:
        sys.stdout.write(_no_editor_message(draft_path))
        return 0
    try:
        _append_to_target(body, target)
        draft_path.unlink()
    except OSError as exc:
        sys.stderr.write(
            f"error: failed to append draft to {target}: {exc}; "
            f"draft preserved at {draft_path}\n"
        )
        return 1
    sys.stdout.write(f"appended: {target}\n")
    return 0
