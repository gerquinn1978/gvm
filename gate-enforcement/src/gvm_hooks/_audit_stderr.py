"""Shared audit-corruption stderr formatter (P3-C06).

Single source of truth for the TC-GE-N8 stderr contract. Consumed by:

- ``gvm_hooks.runtime.dispatch`` — stage-6 inline audit-write path and
  the ``_safe_audit_write`` helper.
- ``gvm_hooks.cli.fire`` — the MVP-1 observability entry; emits the
  same diagnostic line even though it stays fail-open (exit 0) by
  design.

Extracted from ``runtime.py`` so both call sites share one translation
table (Hunt & Thomas DRY; Brooks conceptual integrity — one corruption
diagnostic shape across every entry point). The discriminator namespace
``shape:missing-<field>`` is the verify_tail-side contract; new
``failing_check`` codes added to ``AuditCorruptError`` MUST be registered
here or they fall through to the generic fallback phrase.
"""

from __future__ import annotations

from pathlib import Path

from gvm_hooks.errors import AuditCorruptError


# `failing_check` discriminator → human-readable contract phrase.
# Open-ended discriminator (verify_tail may add codes), closed-ended
# translation table — unknown codes fall back gracefully (McConnell,
# defensive programming at the operator boundary).
_AUDIT_CORRUPT_PHRASES: dict[str, str] = {
    # TC-GE-N8-02 maps the user-visible phrase to "last line not parseable
    # as JSON". A truncated tail trips `missing-trailing-newline` BEFORE
    # `json-decode` (verify_tail step 4 precedes step 6), but the operator
    # sees the same failure mode in both: the tail isn't a valid JSON
    # record. Both codes therefore surface the same contract phrase; the
    # parenthetical preserves diagnostic discrimination without breaking
    # the literal-substring contract.
    "missing-trailing-newline": "last line not parseable as JSON (missing trailing newline)",
    "json-decode": "last line not parseable as JSON",
    "shape": "last line wrong shape",
    "shape:missing-v": "last line missing required field 'v'",
    "shape:missing-ts": "last line missing required field 'ts'",
    "shape:missing-outcome": "last line missing required field 'outcome'",
    "unknown-outcome": "last line outcome not in KNOWN_OUTCOMES",
    "read-failed": "audit tail read failed",
    "rotation-churn": "audit rotation churn cap exceeded",
    "archive-name-collision": "audit rotation archive-name collision cap exceeded",
}


def format_audit_corrupt_stderr(exc: AuditCorruptError, audit_path: Path) -> str:
    """TC-GE-N8 stderr formatter. Output shape:

        gvm-hooks: audit corrupt at <audit_path>: <contract phrase>\\n

    Contains the literal token ``corrupt``, the audit path, and a phrase
    that names the failing check (per TC-GE-N8-01 / TC-GE-N8-02). On an
    unrecognised ``failing_check`` code, falls back to a generic phrase
    that still includes the code — never raises.
    """
    phrase = _AUDIT_CORRUPT_PHRASES.get(
        exc.failing_check, f"audit tail corrupt ({exc.failing_check})"
    )
    return f"gvm-hooks: audit corrupt at {audit_path}: {phrase}\n"
