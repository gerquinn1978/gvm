"""Unit tests for P9-C05 — `_truncate_payload_field` + `_apply_payload_caps`.

Exercises the cap helper directly (pure functions, no I/O, no mocks).
Covers:
  - non-capped field names (pass-through regardless of size)
  - non-string values (pass-through regardless of size)
  - boundary: exactly-at-cap (pass-through; `>` not `>=`)
  - boundary: one-byte-over-cap (truncated)
  - sentinel shape: keys, types, hex length, byte-count
  - unicode (multi-byte): `_size_bytes` counts bytes not codepoints
  - empty string (pass-through)
  - realistic-fixture variant (TDD-3): Edit-tool args with mixed
    over/under-cap fields, asserting independence per field
"""

from __future__ import annotations

import hashlib

import pytest

from gvm_hooks._audit_record import (
    _FIRE_ARG_PAYLOAD_CAP_BYTES,
    _PAYLOAD_FIELD_CAPS,
    _apply_payload_caps,
    _truncate_payload_field,
)


CAP = _FIRE_ARG_PAYLOAD_CAP_BYTES


def _sentinel(payload_bytes: bytes) -> dict:
    return {
        "_truncated": True,
        "_size_bytes": len(payload_bytes),
        "_sha256": hashlib.sha256(payload_bytes).hexdigest(),
    }


class TestTruncatePayloadField:
    def test_unknown_field_name_passes_through_regardless_of_size(self) -> None:
        big = "X" * (CAP * 4)
        assert _truncate_payload_field("file_path", big) == big

    def test_non_string_values_pass_through(self) -> None:
        assert _truncate_payload_field("content", 12345) == 12345
        assert _truncate_payload_field("content", None) is None
        assert _truncate_payload_field("content", True) is True
        assert _truncate_payload_field("content", [1, 2, 3]) == [1, 2, 3]
        assert _truncate_payload_field("content", {"k": "v"}) == {"k": "v"}

    def test_empty_string_passes_through(self) -> None:
        assert _truncate_payload_field("content", "") == ""

    def test_exactly_at_cap_passes_through(self) -> None:
        # `>` not `>=` — boundary value is preserved verbatim
        at_cap = "A" * CAP
        assert _truncate_payload_field("content", at_cap) == at_cap

    def test_one_byte_over_cap_is_truncated(self) -> None:
        over_by_one = "A" * (CAP + 1)
        result = _truncate_payload_field("content", over_by_one)
        assert result == _sentinel(over_by_one.encode("utf-8"))

    def test_sentinel_shape_keys_and_types(self) -> None:
        oversize = "B" * (CAP * 2)
        result = _truncate_payload_field("content", oversize)
        assert isinstance(result, dict)
        assert set(result.keys()) == {"_truncated", "_size_bytes", "_sha256"}
        assert result["_truncated"] is True
        assert isinstance(result["_size_bytes"], int)
        assert isinstance(result["_sha256"], str)
        assert len(result["_sha256"]) == 64
        # lowercase hex
        assert all(c in "0123456789abcdef" for c in result["_sha256"])

    def test_unicode_size_counts_bytes_not_codepoints(self) -> None:
        # Each "é" is 2 bytes UTF-8. CAP // 2 codepoints == CAP bytes (at cap, passes).
        # CAP // 2 + 1 codepoints == CAP + 2 bytes (over, truncated).
        at_cap_codepoints = "é" * (CAP // 2)
        assert _truncate_payload_field("content", at_cap_codepoints) == at_cap_codepoints

        over_cap_unicode = "é" * (CAP // 2 + 1)
        encoded = over_cap_unicode.encode("utf-8")
        result = _truncate_payload_field("content", over_cap_unicode)
        assert result == _sentinel(encoded)
        assert result["_size_bytes"] == CAP + 2

    @pytest.mark.parametrize(
        "field", ["content", "old_string", "new_string", "stdout", "stderr"]
    )
    def test_all_table_entries_trigger_truncation(self, field: str) -> None:
        oversize = "Z" * (CAP + 100)
        result = _truncate_payload_field(field, oversize)
        assert isinstance(result, dict)
        assert result["_size_bytes"] == CAP + 100

    def test_cap_table_contains_expected_fields(self) -> None:
        # Documents the v0 contract; regression-guards against accidental
        # field-name drift between this table and tool_input shapes.
        assert set(_PAYLOAD_FIELD_CAPS.keys()) == {
            "content",
            "old_string",
            "new_string",
            "stdout",
            "stderr",
        }
        assert all(cap == _FIRE_ARG_PAYLOAD_CAP_BYTES for cap in _PAYLOAD_FIELD_CAPS.values())


class TestApplyPayloadCaps:
    def test_empty_dict_returns_empty_dict(self) -> None:
        assert _apply_payload_caps({}) == {}

    def test_mixed_fields_truncated_independently(self) -> None:
        # TDD-3 realistic-fixture variant: an Edit tool invocation where
        # `old_string` is oversize but `new_string` is small. Each field
        # is evaluated independently — only `old_string` should be
        # replaced with the sentinel.
        big_old = "O" * (CAP + 50)
        small_new = "fix"
        args = {
            "file_path": "/path/to/file.py",
            "old_string": big_old,
            "new_string": small_new,
            "replace_all": False,
        }
        result = _apply_payload_caps(args)
        assert result["file_path"] == "/path/to/file.py"  # not a capped field
        assert result["new_string"] == small_new  # under cap, unchanged
        assert result["replace_all"] is False  # non-string
        assert result["old_string"] == _sentinel(big_old.encode("utf-8"))

    def test_write_tool_oversize_content_realistic_fixture(self) -> None:
        # Mirrors the rotated production-log Write record shape.
        oversize = "L" * 80_000  # ~80 KB, well over cap
        args = {
            "file_path": "/Users/test/big.html",
            "content": oversize,
        }
        result = _apply_payload_caps(args)
        assert result["file_path"] == "/Users/test/big.html"
        assert isinstance(result["content"], dict)
        assert result["content"]["_size_bytes"] == 80_000
        assert result["content"]["_truncated"] is True

    def test_input_dict_is_not_mutated(self) -> None:
        big_content = "X" * (CAP + 10)
        args = {"content": big_content, "file_path": "/x"}
        original_id = id(args)
        result = _apply_payload_caps(args)
        # Returned dict is a new object; input untouched
        assert id(result) != original_id
        assert args["content"] == big_content  # original preserved
        assert isinstance(result["content"], dict)  # cap applied to result
