"""P9-C06 unit tests — `cap_predicate_context` + helpers.

Mirrors the spec §4.4 test surface cases (a)–(f) plus per-helper coverage
of `_truncate_list_field`, `_priority_key`, and the realistic-fixture
variant (TDD-3 data-analysis-adjacent shapes).
"""

from __future__ import annotations

import hashlib
import json

import pytest

from gvm_hooks._audit_record import (
    PREDICATE_CONTEXT_OVERSIZE_REASON as _FALLBACK_REASON,
    _FIRE_ARG_PAYLOAD_CAP_BYTES,
    _LIST_FIELD_CAPS,
    _LIST_FIELD_CAP_BYTES,
    _PAYLOAD_FIELD_CAPS,
    _canonical_size,
    _priority_key,
    _truncate_list_field,
    cap_predicate_context,
)


# --- _priority_key ------------------------------------------------------


def test_priority_vacuous_pass_is_zero():
    assert _priority_key(True, "vacuous", "r")[0] == 0


def test_priority_active_pass_is_one():
    assert _priority_key(True, "active", "r")[0] == 1


def test_priority_failed_is_two():
    assert _priority_key(False, None, "r")[0] == 2


def test_priority_unknown_pass_kind_treated_as_active():
    # Defensive: a passing predicate without explicit kind defaults to 1.
    assert _priority_key(True, None, "r")[0] == 1


def test_priority_alphabetical_tiebreak():
    keys = sorted(
        ["zebra", "apple", "mango"],
        key=lambda n: _priority_key(False, None, n),
    )
    assert keys == ["apple", "mango", "zebra"]


# --- _truncate_list_field -----------------------------------------------


def test_list_field_under_cap_passes_through():
    value = ["a", "b", "c"]
    assert _truncate_list_field("matches", value) is value


def test_list_field_not_in_table_passes_through():
    value = ["x"] * 10_000
    assert _truncate_list_field("unknown_field", value) is value


def test_list_field_non_list_passes_through():
    assert _truncate_list_field("matches", "not a list") == "not a list"
    assert _truncate_list_field("matches", 42) == 42


def test_list_field_oversize_truncates_with_marker():
    value = [f"/var/data/file-{i:08d}.json" for i in range(10_000)]
    out = _truncate_list_field("matches", value)
    assert isinstance(out, list)
    assert _canonical_size(out) <= _LIST_FIELD_CAP_BYTES
    marker = out[-1]
    assert marker["_list_truncated"] is True
    assert marker["_total_items"] == 10_000
    assert marker["_kept_items"] == len(out) - 1
    assert len(marker["_sha256_of_dropped_tail_json"]) == 64


def test_list_field_marker_hash_matches_dropped_tail():
    value = [f"p{i}" for i in range(5_000)]
    out = _truncate_list_field("matches", value)
    marker = out[-1]
    k = marker["_kept_items"]
    dropped_json = json.dumps(
        value[k:], sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    expected = hashlib.sha256(dropped_json).hexdigest()
    assert marker["_sha256_of_dropped_tail_json"] == expected


# --- cap_predicate_context — spec §4.4 test-surface (a)–(f) ------------


def test_a_under_cap_returns_unchanged():
    """Spec test (a): under-cap input returns unchanged."""
    pc = {"r1": {"foo": "bar", "matches": ["a", "b"]}}
    out = cap_predicate_context(pc, {"r1": (True, "active")})
    assert out is pc  # identity, not copy — step 1 returns input


def test_b_single_oversize_list_collapses_via_step_2_only():
    """Spec test (b): step 2 trims list, whole object now fits."""
    pc = {"r1": {"matches": [f"x{i}" for i in range(2_000)]}}
    out = cap_predicate_context(pc, {"r1": (False, None)})
    assert _canonical_size(out) <= _FIRE_ARG_PAYLOAD_CAP_BYTES
    assert "r1" in out
    # _collapsed_rules NOT present — step 3 didn't run.
    assert "_collapsed_rules" not in out
    # The list got truncated.
    assert out["r1"]["matches"][-1]["_list_truncated"] is True


def test_c_two_rule_with_vacuous_drop_triggers_step_3():
    """Spec test (c): vacuous-pass entry is dropped first in step 3."""
    big = [f"x{i}" for i in range(2_000)]
    pc = {
        "vacuous_rule": {"matches": big},
        "active_rule": {"matches": big},
    }
    priority = {
        "vacuous_rule": (True, "vacuous"),
        "active_rule": (True, "active"),
    }
    out = cap_predicate_context(pc, priority)
    assert _canonical_size(out) <= _FIRE_ARG_PAYLOAD_CAP_BYTES
    # vacuous_rule should be in _collapsed_rules; active_rule survives.
    assert "_collapsed_rules" in out
    assert "vacuous_rule" in out["_collapsed_rules"]
    assert "active_rule" in out


def test_d_all_failed_multi_rule_alphabetical_tiebreak():
    """Spec test (d): all entries priority-2; alphabetical tie-break."""
    big = [f"x{i}" for i in range(3_000)]
    pc = {
        "zebra_rule": {"matches": big},
        "apple_rule": {"matches": big},
        "mango_rule": {"matches": big},
    }
    priority = {n: (False, None) for n in pc}
    out = cap_predicate_context(pc, priority)
    assert _canonical_size(out) <= _FIRE_ARG_PAYLOAD_CAP_BYTES
    # Alphabetically lowest dropped first — `apple_rule` then `mango_rule`.
    if "_collapsed_rules" in out:
        collapsed = out["_collapsed_rules"]
        # apple_rule precedes mango_rule precedes zebra_rule.
        for i, name in enumerate(collapsed):
            assert name in ("apple_rule", "mango_rule")
            if i == 0:
                assert name == "apple_rule"


def test_e_pathological_single_entry_triggers_step_4_fallback():
    """Spec test (e): single entry that itself can't be trimmed."""
    pc = {"r1": {"unknown_field": ["x" * 100 for _ in range(200)]}}
    out = cap_predicate_context(pc, {"r1": (False, None)})
    assert out["_truncated"] is True
    assert out["_reason"] == _FALLBACK_REASON
    assert isinstance(out["_size_bytes"], int)
    assert len(out["_sha256"]) == 64
    assert _canonical_size(out) <= _FIRE_ARG_PAYLOAD_CAP_BYTES


def test_f_determinism_byte_identical_output():
    """Spec test (f): same input twice → byte-identical output."""
    pc = {"r1": {"matches": [f"path-{i}" for i in range(2_000)]}}
    priority = {"r1": (False, None)}
    out1 = cap_predicate_context(pc, priority)
    out2 = cap_predicate_context(pc, priority)
    enc1 = json.dumps(out1, sort_keys=True, separators=(",", ":")).encode("utf-8")
    enc2 = json.dumps(out2, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert enc1 == enc2


# --- Realistic-fixture variants (TDD-3) --------------------------------


def test_realistic_artefact_existence_glob_explosion():
    """Realistic: artefact-existence on a broad glob produces a `matches`
    list with thousands of short path strings — step 2 truncation path."""
    matches = [f"src/file{i}.py" for i in range(5_000)]
    pc = {"artefact-existence": {"path_glob": "**/*.py", "matches": matches}}
    out = cap_predicate_context(pc, {"artefact-existence": (False, None)})
    assert _canonical_size(out) <= _FIRE_ARG_PAYLOAD_CAP_BYTES
    # The path_glob field survives — it's not a capped field.
    assert out["artefact-existence"]["path_glob"] == "**/*.py"


def test_realistic_multi_rule_with_vacuous_drop():
    """Realistic: a session firing two pass-active rules + one vacuous-pass
    rule with bulky context. Step 3 drops the vacuous entry first."""
    big = [f"item-{i}" for i in range(2_000)]
    pc = {
        "tool-sequence": {"matches": big},  # vacuous-pass with bulky ctx
        "active-rule-1": {"foo": "small"},
        "active-rule-2": {"bar": "small"},
    }
    priority = {
        "tool-sequence": (True, "vacuous"),
        "active-rule-1": (True, "active"),
        "active-rule-2": (True, "active"),
    }
    out = cap_predicate_context(pc, priority)
    assert _canonical_size(out) <= _FIRE_ARG_PAYLOAD_CAP_BYTES
    # The vacuous rule with bulky context is dropped; active rules survive.
    assert "active-rule-1" in out
    assert "active-rule-2" in out


# --- Regression guards --------------------------------------------------


def test_input_not_mutated_when_truncation_applies():
    """Caller's input dict is not mutated by cap-and-collapse."""
    original_matches = [f"x{i}" for i in range(2_000)]
    pc = {"r1": {"matches": list(original_matches)}}
    cap_predicate_context(pc, {"r1": (False, None)})
    assert pc["r1"]["matches"] == original_matches


@pytest.mark.parametrize("field_name", sorted(_LIST_FIELD_CAPS.keys()))
def test_each_list_field_in_table_truncates_when_oversize(field_name):
    """Regression guard: every entry in `_LIST_FIELD_CAPS` is wired."""
    value = [f"item-{i:06d}" for i in range(5_000)]
    out = _truncate_list_field(field_name, value)
    assert isinstance(out[-1], dict)
    assert out[-1]["_list_truncated"] is True


def test_list_field_caps_table_content_regression_guard():
    """If the named list-field table changes, this test fails — forces an
    intentional decision rather than silent drift."""
    assert set(_LIST_FIELD_CAPS.keys()) == {
        "matches",
        "source_paths",
        "violations",
    }


def test_payload_string_field_caps_still_referenced():
    """Step 2 reuses P9-C05's string-sentinel helper — make sure the table
    is still importable and non-empty (DRY check)."""
    assert _PAYLOAD_FIELD_CAPS  # non-empty


def test_list_field_binary_search_best_zero_when_single_item_exceeds_cap():
    """R10 I-4: cover the binary-search `best == 0` outcome — a list
    whose single first element alone exceeds the per-field cap. The
    correct behaviour is to return `[marker]` with `_kept_items == 0`;
    this test pins it so a future refactor of `lo`/`best` initialisation
    cannot silently drift."""
    # One pathological item large enough that even with no preceding
    # items, `[item, marker]` exceeds the list-field cap.
    huge_item = "x" * (_LIST_FIELD_CAP_BYTES + 1024)
    out = _truncate_list_field("matches", [huge_item])
    # Result is exactly `[marker]` — the first element was unrepresentable
    # alongside the marker, so zero items were kept.
    assert isinstance(out, list)
    assert len(out) == 1
    marker = out[0]
    assert isinstance(marker, dict)
    assert marker["_list_truncated"] is True
    assert marker["_kept_items"] == 0
    assert marker["_total_items"] == 1


def test_step4_fallback_sentinel_sha256_matches_documented_current_state():
    """R10 I-5: the step-4 fallback sentinel's `_sha256` and `_size_bytes`
    must faithfully reference the data going into the sentinel (the
    `current_state` documented in `cap_predicate_context` step 4). A
    consumer re-computing the hash from the spec-documented JSON
    encoding must match the value in the audit record exactly."""
    # Single-entry pathological context — guaranteed to hit step 4.
    pathological_value = {"unknown_field": ["x" * 200 for _ in range(200)]}
    pc = {"r1": pathological_value}
    out = cap_predicate_context(pc, {"r1": (False, None)})
    # Confirm step-4 fallback fired.
    assert out.get("_truncated") is True
    assert out.get("_reason") == _FALLBACK_REASON

    # Recompute the expected hash from the documented `current_state`
    # encoding. Step 4 documents: `current_state = dict(kept)` when
    # `collapsed` is empty (the single-entry path) — i.e. the original
    # `truncated` dict from step 2. Since `unknown_field` is not in
    # `_LIST_FIELD_CAPS` or `_PAYLOAD_FIELD_CAPS`, step 2 is a no-op:
    # `truncated == pc`. So `current_state == pc`.
    expected_encoded = json.dumps(
        pc, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    expected_size = len(expected_encoded)
    expected_sha = hashlib.sha256(expected_encoded).hexdigest()
    assert out["_size_bytes"] == expected_size
    assert out["_sha256"] == expected_sha
