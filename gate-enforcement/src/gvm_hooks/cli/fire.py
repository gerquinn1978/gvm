"""P3-C07 — MVP-1 tracer-bullet ``fire`` CLI entry.

The dogfood wiring: Claude Code's PreToolUse hook (configured in
``~/.claude/settings.json``) invokes ``python -m gvm_hooks fire``, which
reads the hook payload from stdin, parses it via
:func:`gvm_hooks.host_adapter.claude_code.parse`, and appends ONE
observability-only audit record via
:func:`gvm_hooks.audit.writer.append`.

**No rule evaluation, no config load, no enforcement** — pure
walking-skeleton slice (Freeman & Pryce GOOS; Hunt & Thomas tracer
bullet). The 8-stage dispatch pipeline owned by ``runtime.dispatch``
remains the production code path that will eventually replace this
entry; ``fire`` is the *integration thread* that lets every chunk after
P3-C07 run against a framework already wired into Claude Code.

The path is **non-blocking by construction**: every failure mode
(malformed JSON, unsupported event kind, audit-write failure) records
an error record best-effort and returns exit 0. Breaking Claude Code
while dogfooding the framework is the failure mode this module is
specifically built to prevent.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from gvm_hooks._audit_record import (
    build_error_audit_record,
    build_full_audit_record,
)
from gvm_hooks._audit_stderr import format_audit_corrupt_stderr
from gvm_hooks._paths import default_audit_path
from gvm_hooks._types import DispatchPlanBuilder
from gvm_hooks.audit import writer as _audit_writer
from gvm_hooks.errors import AuditCorruptError, AuditLockError
from gvm_hooks.host_adapter.claude_code import parse as _parse_claude_code


_DOGFOOD_REASON = "dogfood-tracer-bullet: no rules evaluated (P3-C07 MVP-1 wiring)"


def main(stdin_bytes: bytes) -> int:
    """Entry point for the ``fire`` CLI subcommand.

    Reads ``stdin_bytes`` as a Claude Code hook payload, records exactly
    one observability-only audit record, and returns 0. Returns non-zero
    only on programmer-error failure modes (the audit-path resolution
    itself blows up, etc.); the parse-failure and audit-write-failure
    paths are fail-open by design.

    The function takes ``stdin_bytes`` as a parameter rather than reading
    ``sys.stdin`` itself so unit tests can drive it directly without
    subprocess overhead; the ``__main__`` wrapper handles the stdin read.
    """
    monotonic_start = time.monotonic_ns()
    builder = DispatchPlanBuilder(monotonic_ns_start=monotonic_start)

    # Resolve the audit path BEFORE parse so a parse failure still has
    # somewhere to write the error record. The adapter resolves the
    # same path on the happy path (both via `default_audit_path`).
    pre_parse_audit_path = default_audit_path()

    try:
        event = _parse_claude_code(stdin_bytes)
    except ValueError as parse_error:
        record = build_error_audit_record(builder, error=parse_error, failing_stage=1)
        _append_observability_only(record, pre_parse_audit_path)
        return 0

    builder.event = event
    # Both `pre_parse_audit_path` and `event.audit_path` resolve via
    # `default_audit_path()` in the current stub; using `event.audit_path`
    # is forward plumbing for P7-C01's per-event routing.
    elapsed_ms = (time.monotonic_ns() - monotonic_start) // 1_000_000

    record = build_full_audit_record(
        builder,
        outcome="registered-no-match",
        reason=_DOGFOOD_REASON,
        rule=None,
        result=None,
        # `int()` wrap is a no-op today (`//` already returns int) but
        # pins the latency_ms contract symmetrically with the three
        # runtime.py call sites (P3-C06 R11 B-1).
        latency_ms=int(elapsed_ms),
    )
    _append_observability_only(record, event.audit_path)
    return 0


def _append_observability_only(record: dict, audit_path: Path) -> None:
    """Best-effort audit-write. The fire path stays exit-0 on every
    failure to preserve the don't-break-Claude-Code contract — but
    emits a single-line stderr diagnostic on the two non-transient
    failure modes so the operator is not flying blind:

    - ``AuditCorruptError`` — the file stays corrupt across every
      subsequent fire (silently discarding records forever). Emit the
      TC-GE-N8 stderr line via the shared formatter so the operator
      sees WHICH file is corrupt and WHY (P3-C06 R1 I-1).
    - ``AuditLockError`` — typically transient (lock contention) but
      a sustained failure (stale lock holder, dead writer process) is
      detectable only via stderr surface. R11 C-6 surfaces it
      symmetrically with ``runtime._safe_audit_write`` so a stuck
      lock is not invisibly silent on the fire path.

    ``ValueError`` (record-shape / encoding) and ``OSError``
    (filesystem-edge) are still silently swallowed — both are recoverable
    on the next fire and not worth perturbing every tool call's stderr.

    Programmer-error failure modes (``AttributeError``, ``TypeError``
    on the writer signature, etc.) deliberately propagate — they MUST
    surface in development rather than be papered over."""
    try:
        _audit_writer.append(record, audit_path=audit_path)
    except AuditCorruptError as exc:
        sys.stderr.write(format_audit_corrupt_stderr(exc, audit_path))
        return
    except AuditLockError as exc:
        sys.stderr.write(f"gvm-hooks: audit unavailable: {exc}\n")
        return
    except (ValueError, OSError):
        return
