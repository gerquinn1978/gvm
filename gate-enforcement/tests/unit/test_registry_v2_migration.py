"""Unit coverage for registry v1→v2 migration + advance_promotion_history —
P10-C02 (Slice J, ADR-RT-017).

Covers idempotency (no-op on v2+, no flock acquisition), preservation of
sessions and seen_outside_roots fields, file-missing → no-op,
empty/malformed v1 handling, and the post-stage-6 history-write path.

TDD-3 realistic-fixture variant: a v1 registry where one skill_id maps
to a non-dict value (`"bad-skill": "i-am-not-a-dict"`) tests that the
migration surfaces the corruption immediately via
`_with_exclusive_lock`'s pre-yield `_validate_registry` step (raises
`RegistryCorruptError` before the migration body executes). The operator
sees the corruption at first contact rather than via a later
`load_registry` call that would misattribute the error context.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks.errors import RegistryCorruptError
from gvm_hooks.registry import (
    advance_promotion_history,
    load_registry,
    migrate_registry_v1_to_v2,
)


def _v1_doc(*, skills: dict | None = None) -> dict:
    return {
        "schema_version": 1,
        "skills": skills or {},
        "sessions": {},
        "seen_outside_roots": [],
    }


def _v1_skill_entry(manifest_path: Path) -> dict:
    return {
        "manifest_path": manifest_path.as_posix(),
        "last_seen_hash": "0" * 64,
        "first_registered_ts": "2026-05-01T00:00:00.000Z",
        "last_seen_ts": "2026-05-24T00:00:00.000Z",
    }


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


# --- v1 → v2 migration ------------------------------------------------------


def test_migrate_v1_to_v2_adds_empty_history_to_each_skill(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    _write(
        reg,
        _v1_doc(skills={"s1": _v1_skill_entry(mp), "s2": _v1_skill_entry(mp)}),
    )

    migrate_registry_v1_to_v2(reg)

    loaded = load_registry(reg)
    assert loaded.schema_version == 2
    assert dict(loaded.skills["s1"].rule_enforcement_history) == {}
    assert dict(loaded.skills["s2"].rule_enforcement_history) == {}


def test_migrate_is_idempotent_on_v2_registry_no_write(tmp_path: Path) -> None:
    """On v2+ the function returns without acquiring the flock or rewriting —
    mtime preservation proves the file wasn't touched."""
    reg = tmp_path / "registry.json"
    _write(
        reg,
        {
            "schema_version": 2,
            "skills": {},
            "sessions": {},
            "seen_outside_roots": [],
        },
    )
    mtime_before = reg.stat().st_mtime_ns

    migrate_registry_v1_to_v2(reg)
    migrate_registry_v1_to_v2(reg)  # twice to prove no-op stability

    assert reg.stat().st_mtime_ns == mtime_before


def test_migrate_is_idempotent_on_empty_v1_registry(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    _write(reg, _v1_doc(skills={}))

    migrate_registry_v1_to_v2(reg)

    loaded = load_registry(reg)
    assert loaded.schema_version == 2
    assert dict(loaded.skills) == {}


def test_migrate_on_missing_file_is_noop(tmp_path: Path) -> None:
    """DR6-C14: missing file is the empty Registry, not a fault."""
    reg = tmp_path / "never-written.json"
    migrate_registry_v1_to_v2(reg)  # should not raise
    assert not reg.exists()


@pytest.mark.parametrize("bad_version", [True, False, "2", 2.0, [1]])
def test_migrate_rejects_non_int_schema_version_at_pre_check(
    tmp_path: Path, bad_version: object
) -> None:
    """P9-C07: the pre-lock peek must reject a non-int `schema_version` with a
    clean `RegistryCorruptError`, not a `TypeError` from `"2" >= 2` nor a silent
    mis-classification from `2.0 >= 2`. Same defect class as the `_validate_registry`
    bool guard — the peek reads `schema_version` before the lock/validation, so it
    needs its own type guard (rule-26 parallel-site fix)."""
    reg = tmp_path / "registry.json"
    _write(
        reg,
        {
            "schema_version": bad_version,
            "skills": {},
            "sessions": {},
            "seen_outside_roots": [],
        },
    )
    with pytest.raises(RegistryCorruptError, match="must be an integer"):
        migrate_registry_v1_to_v2(reg)


def test_migrate_preserves_sessions_and_seen_outside_roots(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    _write(
        reg,
        {
            "schema_version": 1,
            "skills": {"s1": _v1_skill_entry(mp)},
            "sessions": {"sess-abc": "2026-05-24T10:00:00.000Z"},
            "seen_outside_roots": ["/some/other/path"],
        },
    )

    migrate_registry_v1_to_v2(reg)

    loaded = load_registry(reg)
    assert loaded.schema_version == 2
    assert dict(loaded.sessions) == {"sess-abc": "2026-05-24T10:00:00.000Z"}
    assert loaded.seen_outside_roots == ("/some/other/path",)


def test_v2_registry_with_history_loads_correctly(tmp_path: Path) -> None:
    """A pre-existing v2 registry with populated history loads as expected."""
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    entry = _v1_skill_entry(mp) | {
        "rule_enforcement_history": {"r1": "warn", "r2": "block"}
    }
    _write(
        reg,
        {
            "schema_version": 2,
            "skills": {"s1": entry},
            "sessions": {},
            "seen_outside_roots": [],
        },
    )

    loaded = load_registry(reg)
    assert loaded.skills["s1"].rule_enforcement_history["r1"] == "warn"
    assert loaded.skills["s1"].rule_enforcement_history["r2"] == "block"


def test_v2_registry_rejects_invalid_history_enforcement_value(
    tmp_path: Path,
) -> None:
    """`rule_enforcement_history` values MUST be 'warn' or 'block'."""
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    entry = _v1_skill_entry(mp) | {"rule_enforcement_history": {"r1": "maybe"}}
    _write(
        reg,
        {
            "schema_version": 2,
            "skills": {"s1": entry},
            "sessions": {},
            "seen_outside_roots": [],
        },
    )

    with pytest.raises(RegistryCorruptError, match="must be 'warn' or 'block'"):
        load_registry(reg)


def test_v2_registry_rejects_non_dict_history(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    entry = _v1_skill_entry(mp) | {"rule_enforcement_history": "not-a-dict"}
    _write(
        reg,
        {
            "schema_version": 2,
            "skills": {"s1": entry},
            "sessions": {},
            "seen_outside_roots": [],
        },
    )

    with pytest.raises(RegistryCorruptError, match="must be an object"):
        load_registry(reg)


# --- advance_promotion_history (post-stage-6 write hook) --------------------


def test_advance_promotion_history_writes_atomically(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    _write(reg, _v1_doc(skills={"s1": _v1_skill_entry(mp)}))
    migrate_registry_v1_to_v2(reg)

    advance_promotion_history(
        reg, skill_id="s1", rule_name="r1", new_enforcement="block"
    )

    loaded = load_registry(reg)
    assert loaded.skills["s1"].rule_enforcement_history["r1"] == "block"


def test_advance_promotion_history_creates_history_key_if_absent(
    tmp_path: Path,
) -> None:
    """Defensive: a v1 entry that survived migration (or a future schema with
    a different shape) gets the history key created on first write."""
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    # v2 doc with a skill that DOESN'T carry the history key (synthetic case).
    _write(
        reg,
        {
            "schema_version": 2,
            "skills": {"s1": _v1_skill_entry(mp)},  # no rule_enforcement_history
            "sessions": {},
            "seen_outside_roots": [],
        },
    )

    advance_promotion_history(
        reg, skill_id="s1", rule_name="r1", new_enforcement="warn"
    )

    loaded = load_registry(reg)
    assert loaded.skills["s1"].rule_enforcement_history["r1"] == "warn"


def test_advance_promotion_history_rejects_invalid_enforcement(
    tmp_path: Path,
) -> None:
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    _write(reg, _v1_doc(skills={"s1": _v1_skill_entry(mp)}))
    migrate_registry_v1_to_v2(reg)

    with pytest.raises(ValueError, match="must be 'warn' or 'block'"):
        advance_promotion_history(
            reg, skill_id="s1", rule_name="r1", new_enforcement="banana"
        )


def test_advance_promotion_history_unknown_skill_is_noop(tmp_path: Path) -> None:
    """No registered skill yet → silently no-op. The next register_skill call
    will create the entry; the subsequent advance call will land."""
    reg = tmp_path / "registry.json"
    _write(reg, _v1_doc(skills={}))
    migrate_registry_v1_to_v2(reg)

    advance_promotion_history(
        reg, skill_id="unknown", rule_name="r1", new_enforcement="block"
    )

    loaded = load_registry(reg)
    assert dict(loaded.skills) == {}


# --- TDD-3 realistic-fixture variant (parsing-domain) -----------------------


def test_migrate_surfaces_corrupted_skill_entry_at_migration_time(
    tmp_path: Path,
) -> None:
    """Realistic-fixture variant (parsing-domain): a malformed skill entry
    (non-dict) surfaces as RegistryCorruptError during migration.

    Mechanism: `_with_exclusive_lock` calls `_validate_registry` before
    yielding the locked document for mutation; `_validate_skill_entry`
    raises `RegistryCorruptError` on a non-dict entry. The exception
    propagates out of the `with` block before the migration body
    executes. This is the correct behaviour — operators see corruption
    at the first interaction with a clear "migration" error context,
    not via a delayed `load_registry` call with a misattributed
    "registry read failed" prefix.

    Sister behaviour: subsequent `load_registry` calls also raise the
    same typed exception (validated by
    `test_v2_registry_rejects_non_dict_history` above), so the discovery
    surface is consistent across paths."""
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    _write(
        reg,
        {
            "schema_version": 1,
            "skills": {
                "good-skill": _v1_skill_entry(mp),
                "bad-skill": "i-am-not-a-dict",
            },
            "sessions": {},
            "seen_outside_roots": [],
        },
    )

    with pytest.raises(RegistryCorruptError, match="must be an object"):
        migrate_registry_v1_to_v2(reg)


def test_migrate_raises_on_malformed_utf8_at_pre_check(tmp_path: Path) -> None:
    """Pass-1 fix coverage: migration pre-check raises RegistryCorruptError on
    invalid UTF-8 BEFORE acquiring the flock. Without this regression test, a
    future refactor of the decode step could silently swallow the error
    (the pass-1 Critical defect)."""
    reg = tmp_path / "registry.json"
    # Latin-1 byte 0xE9 ('é') is invalid as UTF-8 standalone.
    reg.write_bytes(b"\xe9not-valid-utf8")

    with pytest.raises(RegistryCorruptError, match="migration pre-check"):
        migrate_registry_v1_to_v2(reg)


def test_migrate_raises_on_malformed_json_at_pre_check(tmp_path: Path) -> None:
    """Pass-1 fix coverage: migration pre-check raises on malformed JSON."""
    reg = tmp_path / "registry.json"
    reg.write_text("not json {{ [", encoding="utf-8")

    with pytest.raises(RegistryCorruptError, match="migration pre-check"):
        migrate_registry_v1_to_v2(reg)


def test_migrate_raises_on_non_dict_top_level_at_pre_check(tmp_path: Path) -> None:
    """Pass-1 fix coverage: migration pre-check raises on a valid-JSON but
    non-dict top-level (e.g. an array or a string at the document root)."""
    reg = tmp_path / "registry.json"
    reg.write_text('"this-is-a-string-not-an-object"', encoding="utf-8")

    with pytest.raises(RegistryCorruptError, match="migration pre-check"):
        migrate_registry_v1_to_v2(reg)


def test_migrate_handles_long_skill_id_realistic_fixture(tmp_path: Path) -> None:
    """Realistic-fixture (parsing-domain): very long skill_id keys (200 chars).
    Migration must handle them without truncating or rejecting."""
    reg = tmp_path / "registry.json"
    mp = tmp_path / "SKILL.rules.toml"
    long_id = "x" * 200
    _write(reg, _v1_doc(skills={long_id: _v1_skill_entry(mp)}))

    migrate_registry_v1_to_v2(reg)

    loaded = load_registry(reg)
    assert long_id in loaded.skills
    assert dict(loaded.skills[long_id].rule_enforcement_history) == {}
