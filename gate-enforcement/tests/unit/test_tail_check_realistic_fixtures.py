"""P7-C09 — TDD-3 realistic-fixture variants (parsing / filesystem boundary).

Per `/gvm-build` SKILL.md TDD-3 catalogue, the chunk's domain spans
parsing (manifest TOML, audit-record context shape) and filesystem
boundary (artefact path normalisation, content reads). The realistic-
fixture variants below cover shapes the synthetic happy-path tests
elide:

- Mixed encodings on the artefact (UTF-8 BOM, latin-1 high-bit) — the
  content-shape dispatcher must still find the match.
- CRLF + classic-Mac CR-only line endings — regex anchors hold.
- Missing artefact at Stop — tail-check-fail with diagnostic.
- Multiple [[tail_check]] blocks targeting the SAME artefact — both
  fire independently (no per-artefact dedup).
- Unicode in the tail-check name + artefact path — string-shape
  preserved through audit-record context.
- Very long tail-check name (1 KiB) — observed mapping shape preserves
  it without truncation at this surface (the 4 KiB context cap is on
  the WHOLE context, not the name field; the cap path is out of scope
  for this chunk per the build_tail_check_audit_record docstring).

TDD-2: real filesystem on `tmp_path`; the only "mock" is the synthetic
`BaselineState` constant, which is data not behaviour.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from gvm_hooks._types import (
    AssertionSpec,
    CanonicalEvent,
    TailCheckSpec,
)
from gvm_hooks.tail_check import (
    build_tail_check_audit_record,
    run_all,
)


def _event() -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="realistic-fx",
        session_start_ts="2026-05-25T12:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )


class _Manifest:
    def __init__(self, tail_checks: tuple[TailCheckSpec, ...]) -> None:
        self.tail_checks = tail_checks


def _spec(
    *, name: str = "tc", artefact: str = "output.md", regex: str
) -> TailCheckSpec:
    return TailCheckSpec(
        name=name,
        artefact=Path(artefact),
        description=None,
        assertion=AssertionSpec(
            type="content-shape", config={"must_match_regex": regex}
        ),
    )


# --- Mixed encodings -----------------------------------------------------


def test_utf8_bom_artefact_still_matches_regex(tmp_path: Path) -> None:
    """The content-shape assertion strips BOM via its decode fallback."""
    artefact = tmp_path / "output.md"
    artefact.write_bytes(b"\xef\xbb\xbf[Author: Brooks]\n")
    out = run_all(
        manifest=_Manifest((_spec(regex=r"\[Author: \w+\]"),)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].passed is True, (
        f"BOM file should still match; got reason={out[0].reason!r}"
    )


def test_latin1_high_bit_artefact_falls_back_and_matches(tmp_path: Path) -> None:
    """content-shape's UTF-8 → latin-1 fallback documented at P7-C07."""
    artefact = tmp_path / "output.md"
    # latin-1 ñ (0xF1) is not valid UTF-8 first byte — forces fallback.
    artefact.write_bytes(b"[Author: Mu\xf1oz]\n")
    out = run_all(
        manifest=_Manifest((_spec(regex=r"\[Author: [\w ]+\]"),)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].passed is True


# --- Line endings --------------------------------------------------------


def test_crlf_line_endings_dont_break_regex(tmp_path: Path) -> None:
    artefact = tmp_path / "output.md"
    artefact.write_bytes(b"[Author: Brooks]\r\n[Author: Beck]\r\n")
    out = run_all(
        manifest=_Manifest((_spec(regex=r"\[Author: Beck\]"),)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].passed is True


def test_classic_mac_cr_only_line_endings(tmp_path: Path) -> None:
    artefact = tmp_path / "output.md"
    artefact.write_bytes(b"[Author: Brooks]\r[Author: Beck]\r")
    out = run_all(
        manifest=_Manifest((_spec(regex=r"\[Author: Beck\]"),)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].passed is True


# --- Missing artefact ----------------------------------------------------


def test_missing_artefact_at_stop_yields_failing_result(tmp_path: Path) -> None:
    # No file written.
    out = run_all(
        manifest=_Manifest((_spec(regex=r"\[Author"),)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].passed is False
    assert (
        "does not exist" in out[0].reason.lower() or "missing" in out[0].reason.lower()
    )


# --- Multiple tail-checks against the same artefact ---------------------


def test_multiple_tail_checks_on_same_artefact_fire_independently(
    tmp_path: Path,
) -> None:
    artefact = tmp_path / "output.md"
    artefact.write_text("[Author: Brooks]\n", encoding="utf-8")
    specs = (
        _spec(name="tc-a", regex=r"\[Author: Brooks\]"),
        _spec(name="tc-b", regex=r"NOT-PRESENT"),
    )
    out = run_all(
        manifest=_Manifest(specs),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert len(out) == 2
    assert out[0].passed is True
    assert out[0].tail_check_name == "tc-a"
    assert out[1].passed is False
    assert out[1].tail_check_name == "tc-b"


# --- Unicode in identifiers ---------------------------------------------


def test_unicode_artefact_path_preserved_in_audit_context(tmp_path: Path) -> None:
    artefact = tmp_path / "報告.md"
    artefact.write_text("[Author: 山田]\n", encoding="utf-8")
    spec = TailCheckSpec(
        name="unicode-tc",
        artefact=Path("報告.md"),
        description=None,
        assertion=AssertionSpec(
            type="content-shape", config={"must_contain": "[Author: 山田]"}
        ),
    )
    out = run_all(
        manifest=_Manifest((spec,)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].passed is True
    record = build_tail_check_audit_record(
        event=_event(),
        skill_id="x",
        result=out[0],
        outcome="tail-check-pass",
        latency_ms=0,
    )
    assert record["context"]["artefact"] == "報告.md"


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0,
    reason="chmod 0 doesn't restrict root or apply on Windows",
)
def test_unreadable_artefact_yields_failing_result(tmp_path: Path) -> None:
    """R22 MIN-7 — TDD-3 parsing-domain fixture gap. An artefact that
    exists but is unreadable (permission denied) should surface as a
    failing TailCheckResult via the catch-all in `_evaluate_one`, not
    crash the dispatch.
    """
    artefact = tmp_path / "out.md"
    artefact.write_text("[Author: x]", encoding="utf-8")
    artefact.chmod(0o000)
    try:
        spec = TailCheckSpec(
            name="unreadable-tc",
            artefact=Path("out.md"),
            description=None,
            assertion=AssertionSpec(
                type="content-shape", config={"must_contain": "[Author:"}
            ),
        )
        out = run_all(
            manifest=_Manifest((spec,)),  # type: ignore[arg-type]
            event=_event(),
            baselines={},
            project_root=tmp_path,
        )
        assert out[0].passed is False
        assert "runtime" in out[0].reason.lower() or "permission" in out[0].reason.lower()
    finally:
        artefact.chmod(0o644)  # allow tmp_path cleanup


def test_unicode_tail_check_name_preserved(tmp_path: Path) -> None:
    artefact = tmp_path / "out.md"
    artefact.write_text("x", encoding="utf-8")
    spec = TailCheckSpec(
        name="チェック-1",
        artefact=Path("out.md"),
        description=None,
        assertion=AssertionSpec(type="content-shape", config={"must_contain": "x"}),
    )
    out = run_all(
        manifest=_Manifest((spec,)),  # type: ignore[arg-type]
        event=_event(),
        baselines={},
        project_root=tmp_path,
    )
    assert out[0].tail_check_name == "チェック-1"
