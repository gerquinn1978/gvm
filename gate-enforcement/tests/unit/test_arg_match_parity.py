"""P42-C01 shared-matcher parity (path-glob-semantics §8, ADR-PG-002).

``paired-file`` (as a glob anchor filter) and ``triage-bypass`` (as a
denylist filter) must produce IDENTICAL match decisions for the same
``(path, pattern)`` pair — the proof that there is one shared
implementation, not two diverged copies (Brooks — conceptual integrity).

The parity is asserted BEHAVIOURALLY through both ``evaluate`` paths, not
by inspecting source: for each ``(path, pattern)``,
- ``paired-file`` treats ``path`` as an anchor iff the pattern matches
  (``anchors_seen == 1``);
- ``triage-bypass`` suppresses a finding at ``path`` iff the pattern
  matches the denylist (the finding is in a denied path, so
  ``findings_seen_total == 0``).
The two booleans must agree on every pair.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.predicates import paired_file, triage_bypass


_SESSION = "p42-c01-parity"
_FINDING_RE = r"\[(Critical|Important)\]"
_DISPOSITION_RE = r"(fix|defer|dismiss)"

# (path, pattern). Paths end in `.md` so paired-file's suffix gate admits
# them; the pattern decides the match. Mix of literal, retry, negative.
_PAIRS: list[tuple[str, str]] = [
    ("/u/p/specs/x.md", "specs/*.md"),          # retry match
    ("specs/x.md", "specs/*.md"),               # literal match
    ("/u/p/my-specs/x.md", "specs/*.md"),       # segment-anchor negative
    ("/u/p/build/prompts/P1.md", "build/prompts/**"),  # retry match
    ("/u/p/docs/x.md", "specs/*.md"),           # no match
    ("flat.md", "*.md"),                         # bare-pattern match
]


def _paired_file_anchored(tmp_path: Path, path: str, pattern: str) -> bool:
    audit = tmp_path / "pf.jsonl"
    with audit.open("w", encoding="utf-8") as fh:
        rec = {
            "v": 1,
            "ts": "2026-06-01T10:00:01.000Z",
            "outcome": "pass",
            "event": "PreToolUse:Write",
            "session_id": _SESSION,
            "context": {"args": {"file_path": path}},
        }
        fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    ev = CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION,
        session_start_ts="2026-06-01T10:00:00.000Z",
        audit_path=audit,
    )
    config = {
        "primary_path_arg": "file_path",
        "primary_suffix": ".md",
        "pair_suffix": ".html",
        "within_next_n_writes": 3,
        "primary_arg_glob": pattern,
    }
    result = paired_file.evaluate(ev, config)
    return result.context["anchors_seen"] == 1


def _triage_denied(tmp_path: Path, path: str, pattern: str) -> bool:
    audit = tmp_path / "tb.jsonl"
    with audit.open("w", encoding="utf-8") as fh:
        rec = {
            "v": 1,
            "ts": "2026-06-01T10:00:01.000Z",
            "outcome": "pass",
            "event": "PreToolUse:Write",
            "session_id": _SESSION,
            "context": {"args": {"file_path": path, "content": "[Critical] bug"}},
        }
        fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    ev = CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION,
        session_start_ts="2026-06-01T10:00:00.000Z",
        audit_path=audit,
    )
    config = {
        "finding_marker_regex": _FINDING_RE,
        "disposition_marker_regex": _DISPOSITION_RE,
        "require_ask_user_question_between": True,
        "arg_path_denylist": [pattern],
    }
    result = triage_bypass.evaluate(ev, config)
    # The finding marker is present; it is counted UNLESS the path is
    # denied. Denied ⇒ findings_seen_total == 0.
    return result.context["findings_seen_total"] == 0


@pytest.mark.parametrize("path,pattern", _PAIRS)
def test_paired_file_and_triage_bypass_agree(
    tmp_path: Path, path: str, pattern: str
) -> None:
    # `tmp_path` MUST stay function-scoped (the pytest default): each
    # case writes fresh pf.jsonl / tb.jsonl. A session-scoped fixture
    # would accumulate records across cases and break the anchors_seen /
    # findings_seen_total assertions in non-obvious ways.
    pf = _paired_file_anchored(tmp_path, path, pattern)
    tb = _triage_denied(tmp_path, path, pattern)
    assert pf == tb, (
        f"paired-file (anchored={pf}) and triage-bypass (denied={tb}) "
        f"disagree for path={path!r} pattern={pattern!r} — the shared "
        f"matcher is not actually shared"
    )
