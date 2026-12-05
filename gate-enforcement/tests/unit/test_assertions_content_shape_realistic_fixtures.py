"""TDD-3 realistic-fixture variant for `content-shape` assertion (P7-C07).

Domain: parsing / filesystem-boundary. Covers the shapes that synthetic
happy-path tests miss (Bach & Bolton, *Rapid Software Testing*):

- UTF-8 BOM at start of file (BOM is part of the read; assertions must
  still operate against post-BOM substring when reasonable).
- latin-1 encoded file with high-bit bytes invalid as UTF-8.
- File slightly > 1 MiB → first MiB only is read; truncation surfaced.
- Malformed JSON → reason field carries diagnostic position.
- Multibyte regex anchor (em-dash literal in pattern).

These are SEPARATE deliverables from `test_assertions_content_shape.py`
per TDD-3: a single test file conflating synthetic and realistic
variants is a TDD-3 violation.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType


from gvm_hooks._types import CanonicalEvent
from gvm_hooks.baselines import BaselineState


def _event(tmp_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id="content-shape-realistic",
        session_start_ts="2026-05-25T10:00:00.000Z",
        audit_path=tmp_path / "hook-audit.jsonl",
    )


def _baseline() -> BaselineState:
    return BaselineState(existed=True, line_count=1, file_hash="sha256:x")


class TestUtf8BomFixture:
    def test_must_contain_after_bom(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "bom.md"
        # UTF-8 BOM + content. The decoded string starts with U+FEFF;
        # `must_contain` should still find "hello" further in.
        artefact.write_bytes(b"\xef\xbb\xbf# hello world\n")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "hello world"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True


class TestLatin1Fixture:
    def test_latin1_high_bit_fallback(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "latin.txt"
        # \xff is not valid UTF-8 start byte; valid latin-1 ("ÿ").
        artefact.write_bytes(b"caf\xe9 prefix")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "prefix"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True


class TestOversizeFixture:
    def test_one_mib_plus_one_truncated_correctly(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "huge.bin"
        cap = 1024 * 1024
        artefact.write_bytes(b"a" * cap + b"\nTAIL_BEYOND_CAP\n")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_contain": "TAIL_BEYOND_CAP"},
            _baseline(),
            artefact=artefact,
        )
        # Truncation cuts beyond-cap content, so must_contain misses.
        assert r.passed is False
        assert r.observed["truncated"] is True


class TestMalformedJsonDiagnostic:
    def test_reason_carries_position_hint(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "broken.json"
        artefact.write_text('{"a": 1, "b": }', encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_be_valid_json": True},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is False
        # Reason should name something position-ish — accept either
        # "pos" or "line"/"column" wording from json's diagnostic.
        assert any(tok in r.reason.lower() for tok in ("pos", "line", "column"))


class TestMultibyteRegexAnchor:
    def test_em_dash_literal_in_pattern(self, tmp_path: Path) -> None:
        from gvm_hooks.assertions import content_shape

        artefact = tmp_path / "em.md"
        artefact.write_text("title — subtitle\n", encoding="utf-8")
        r = content_shape.evaluate(
            _event(tmp_path),
            {"must_match_regex": "title — subtitle"},
            _baseline(),
            artefact=artefact,
        )
        assert r.passed is True
