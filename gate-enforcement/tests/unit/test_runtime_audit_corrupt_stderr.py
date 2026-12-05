"""P3-C06 — unit suite for `_audit_stderr.format_audit_corrupt_stderr`.

Each `failing_check` code MUST map to a contract phrase that the
operator can read on stderr. The audit path MUST appear in every
formatted line. Unrecognised codes MUST fall back gracefully without
raising (open-ended discriminator, closed-ended translation table).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks._audit_stderr import format_audit_corrupt_stderr
from gvm_hooks.errors import AuditCorruptError


_AUDIT_PATH = Path("/tmp/gvm-test/audit.jsonl")


@pytest.mark.parametrize(
    ("failing_check", "must_contain"),
    [
        ("missing-trailing-newline", "last line not parseable as JSON"),
        ("json-decode", "last line not parseable as JSON"),
        ("shape", "last line wrong shape"),
        ("shape:missing-v", "missing required field 'v'"),
        ("shape:missing-ts", "missing required field 'ts'"),
        ("shape:missing-outcome", "missing required field 'outcome'"),
        ("unknown-outcome", "outcome not in KNOWN_OUTCOMES"),
        ("read-failed", "audit tail read failed"),
        ("rotation-churn", "rotation churn cap exceeded"),
        ("archive-name-collision", "archive-name collision cap exceeded"),
    ],
)
def test_formatter_emits_contract_phrase_for_known_codes(
    failing_check: str, must_contain: str
) -> None:
    exc = AuditCorruptError(failing_check=failing_check)
    line = format_audit_corrupt_stderr(exc, _AUDIT_PATH)
    assert must_contain in line, (
        f"failing_check={failing_check!r}: line must contain {must_contain!r}; "
        f"got {line!r}"
    )


@pytest.mark.parametrize(
    "failing_check",
    [
        "missing-trailing-newline",
        "json-decode",
        "shape",
        "shape:missing-v",
        "shape:missing-ts",
        "shape:missing-outcome",
        "unknown-outcome",
        "read-failed",
        "rotation-churn",
        "archive-name-collision",
    ],
)
def test_formatter_includes_audit_path_for_every_code(failing_check: str) -> None:
    exc = AuditCorruptError(failing_check=failing_check)
    line = format_audit_corrupt_stderr(exc, _AUDIT_PATH)
    assert str(_AUDIT_PATH) in line, f"audit path must appear in line; got {line!r}"


@pytest.mark.parametrize(
    "failing_check",
    [
        "missing-trailing-newline",
        "json-decode",
        "shape",
        "shape:missing-v",
        "shape:missing-ts",
        "shape:missing-outcome",
        "unknown-outcome",
        "read-failed",
        "rotation-churn",
        "archive-name-collision",
    ],
)
def test_formatter_includes_literal_corrupt_token(failing_check: str) -> None:
    """TC-GE-N8-01 mandates the literal token `corrupt` in stderr."""
    exc = AuditCorruptError(failing_check=failing_check)
    line = format_audit_corrupt_stderr(exc, _AUDIT_PATH)
    assert "corrupt" in line, f"line must contain 'corrupt'; got {line!r}"


def test_formatter_falls_back_on_unrecognised_code_without_raising() -> None:
    """Open-ended discriminator: a future verify_tail addition that
    ships a new failing_check code MUST still produce a sensible
    stderr line, not raise KeyError."""
    exc = AuditCorruptError(failing_check="future-novel-check")
    line = format_audit_corrupt_stderr(exc, _AUDIT_PATH)
    assert "future-novel-check" in line
    assert str(_AUDIT_PATH) in line
    assert "corrupt" in line


def test_formatter_terminates_with_newline() -> None:
    """stderr lines are newline-terminated; the formatter is responsible
    for the trailing \\n (callers do not append)."""
    exc = AuditCorruptError(failing_check="json-decode")
    line = format_audit_corrupt_stderr(exc, _AUDIT_PATH)
    assert line.endswith("\n")
