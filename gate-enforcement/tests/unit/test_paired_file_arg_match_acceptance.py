"""P42-C01 outside-in acceptance test (TDD-1, predicate-layer).

The binding contract for the silent-death fix (ADR-PG-003, path-glob-
semantics §8). A `paired-file` rule with a **bare relative**
`primary_arg_glob` (`specs/*.md`) must now FIRE against an **absolute**
`file_path` — the exact P4-C06b dead case. Under the pre-P42 code the
relative glob was `fnmatch`-ed directly against the absolute arg, never
matched, and the anchor was silently filtered out (vacuous pass,
indistinguishable from "rule held"). The relative-tolerant, segment-
anchored shared matcher (`_shared.arg_match`) makes the absolute path
match via the `**/`-prefixed retry.

These assertions are at the predicate layer: they construct a real
`CanonicalEvent` over a real JSONL audit log on `tmp_path` and assert on
the returned `PredicateResult`. The dispatch runtime (shipped since
P3-C07) records the audit outcome; this test verifies the predicate, not
the full hook stack (TDD-2 mock budget = 0 — the audit log is real Path
I/O, the external boundary).

Segment-anchoring is a true path-boundary match: `specs/*.md` matches
`/…/specs/x.md` but NOT `/…/my-specs/x.md` (no `/specs/` boundary
substring) — verified empirically against stdlib `fnmatch`.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.predicates import paired_file


_SESSION_ID = "p42-c01-acceptance"

# An ABSOLUTE host path — the form `file_path` actually carries at
# PreToolUse:Write. The whole point of the fix is that a *relative*
# pattern matches this.
_ABS_SPECS_MD = "/Users/dev/proj/specs/architecture.md"
_ABS_SPECS_HTML = "/Users/dev/proj/specs/architecture.html"
# A sibling directory whose name CONTAINS "specs" but is not a `/specs/`
# boundary — the segment-anchoring negative.
_ABS_MY_SPECS_MD = "/Users/dev/proj/my-specs/architecture.md"

_CONFIG: dict[str, Any] = {
    "primary_path_arg": "file_path",
    "primary_suffix": ".md",
    "pair_suffix": ".html",
    "within_next_n_writes": 3,
    # A BARE RELATIVE glob — the exact shape that was silently dead.
    # (Canonical key since P42-C02; was `primary_path_glob` in C01.)
    "primary_arg_glob": "specs/*.md",
}


def _event(audit_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION_ID,
        session_start_ts="2026-06-01T10:00:00.000Z",
        audit_path=audit_path,
    )


def _write_event(file_path: str, *, index: int) -> dict[str, Any]:
    return {
        "v": 1,
        "ts": f"2026-06-01T10:00:{index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION_ID,
        "context": {"args": {"file_path": file_path}},
    }


def _write_records(path: Path, records: list[dict[str, Any]]) -> None:
    with path.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")


def test_relative_glob_fires_against_absolute_path_unpaired(tmp_path: Path) -> None:
    """The P4-C06b dead case, now alive: a bare relative `specs/*.md`
    treats an ABSOLUTE `/…/specs/architecture.md` write as an active
    anchor. With no `.html` companion in the window, the rule FAILS and
    names the site — proving the anchor is real, not silently filtered.

    Pre-P42 this returned a vacuous pass (the absolute path never matched
    the relative glob, so it was filtered out as a non-anchor).
    """
    ev = _event(tmp_path / "hook-audit.jsonl")
    _write_records(ev.audit_path, [_write_event(_ABS_SPECS_MD, index=1)])

    result = paired_file.evaluate(ev, _CONFIG)

    assert result.passed is False, (
        "a relative arg-match glob MUST now treat an absolute path as an "
        "anchor (ADR-PG-003); the unpaired anchor must fail, not silently "
        "vacuous-pass"
    )
    assert result.context["anchors_seen"] == 1
    assert result.context["first_unsatisfied_primary_path"] == _ABS_SPECS_MD
    assert _ABS_SPECS_MD in result.reason


def test_relative_glob_active_pass_when_absolute_pair_present(
    tmp_path: Path,
) -> None:
    """The same absolute anchor WITH its `.html` companion in the window
    is an ACTIVE pass — confirming the anchor genuinely participated in
    the rule (not a vacuous pass that would mask the dead-glob bug)."""
    ev = _event(tmp_path / "hook-audit.jsonl")
    _write_records(
        ev.audit_path,
        [
            _write_event(_ABS_SPECS_MD, index=1),
            _write_event(_ABS_SPECS_HTML, index=2),
        ],
    )

    result = paired_file.evaluate(ev, _CONFIG)

    assert result.passed is True
    assert result.pass_kind == "active"
    assert result.context["anchors_seen"] == 1


def test_relative_glob_segment_anchoring_rejects_lookalike_dir(
    tmp_path: Path,
) -> None:
    """Segment-anchoring negative: `specs/*.md` must NOT match an
    absolute path under `my-specs/` — there is no `/specs/` boundary
    substring (the character before "specs" is "-", not "/"). The
    write is filtered out as a non-anchor → vacuous pass."""
    ev = _event(tmp_path / "hook-audit.jsonl")
    _write_records(ev.audit_path, [_write_event(_ABS_MY_SPECS_MD, index=1)])

    result = paired_file.evaluate(ev, _CONFIG)

    assert result.passed is True
    assert result.pass_kind == "vacuous", (
        "`my-specs/…` must not match `specs/*.md` — segment-anchoring is a "
        "true path-boundary match, not a substring match"
    )
    assert result.context["anchors_seen"] == 0
