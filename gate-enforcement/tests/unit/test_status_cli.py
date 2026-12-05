"""Tests for `gvm_hooks.observability.status` — P6-C05.

Covers TC-GE-N11-01/02/03/04 + duration grammar + edge cases.

The chunk ships an internal API (`status.main()` returning a `StatusReport`
dataclass + exit code). The CLI wrapper (P6-C06-min) consumes this surface;
this test file exercises the pure module.

TDD-1 exempted: internal API consumed by P6-C06-min CLI wrapper; user-facing
acceptance test owned by P6-C06-min smoke gate (ADR-MH-04).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks.observability.status import (
    BlockedSkill,
    StatusReport,
    _parse_duration,
    main,
)


# --- Helpers --------------------------------------------------------------


def _write_audit_log(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


def _write_registry(
    path: Path, skills: dict[str, dict[str, str]], schema_version: int = 1
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema_version": schema_version,
        "skills": skills,
        "sessions": {},
        "seen_outside_roots": [],
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


def _write_config(path: Path, enabled_roots: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    roots_repr = ", ".join(f'"{r}"' for r in enabled_roots)
    path.write_text(
        f"schema_version = 1\nenabled_roots = [{roots_repr}]\n",
        encoding="utf-8",
    )


def _record(
    *,
    outcome: str = "pass",
    ts: str = "2026-05-15T12:00:00.000Z",
    skill_id: str | None = "skill-a",
    rule_name: str | None = "rule-a",
    event: str = "PreToolUse:Read",
    reason: str = "",
    session_id: str = "sess-1",
) -> dict[str, Any]:
    return {
        "v": 1,
        "ts": ts,
        "monotonic_ns": 1_000_000_000,
        "session_id": session_id,
        "skill_id": skill_id,
        "rule_name": rule_name,
        "event": event,
        "outcome": outcome,
        "reason": reason,
        "context": {},
        "predicate_context": None,
        "latency_ms": 50,
        "runtime_version": "0.1.0",
        "failure_mode": "protocol-drift",
        "pass_kind": "active" if outcome == "pass" else None,
    }


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    audit = tmp_path / "hook-audit.jsonl"
    registry = tmp_path / "registered-skills.json"
    config = tmp_path / "config.toml"
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    _write_config(config, [skills_root.as_posix()])
    return {
        "audit": audit,
        "registry": registry,
        "config": config,
        "skills_root": skills_root,
    }


_FIXED_NOW = datetime(2026, 5, 15, 13, 0, 0, tzinfo=timezone.utc)


# --- TC-GE-N11-01 — error outcomes → exit 1 ------------------------------


def test_main_exits_one_when_error_outcome_in_window_TC_GE_N11_01(paths):
    _write_audit_log(
        paths["audit"],
        [
            _record(outcome="pass"),
            _record(outcome="error", reason="manifest corrupt"),
        ],
    )
    _write_registry(paths["registry"], {})

    report = main(
        since="1h",
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert isinstance(report, StatusReport)
    assert report.exit_code == 1
    assert report.totals["error"] >= 1
    assert report.totals["pass"] >= 1


# --- TC-GE-N11-02 — BLOCKED skill → exit 1 -------------------------------


def test_main_exits_one_when_blocked_skill_present_TC_GE_N11_02(paths):
    skill_folder = paths["skills_root"] / "blocked-skill"
    skill_folder.mkdir()
    # No SKILL.rules.toml, no SKILL.no-rules — BLOCKED state.
    manifest_path = skill_folder / "SKILL.rules.toml"

    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(
        paths["registry"],
        {
            "blocked-skill": {
                "manifest_path": manifest_path.as_posix(),
                "last_seen_hash": "deadbeef" * 8,
                "first_registered_ts": "2026-05-01T00:00:00.000Z",
                "last_seen_ts": "2026-05-14T12:00:00.000Z",
            }
        },
    )

    report = main(
        since="24h",
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 1
    assert len(report.blocked_skills) == 1
    blocked = report.blocked_skills[0]
    assert isinstance(blocked, BlockedSkill)
    assert blocked.skill_id == "blocked-skill"
    assert blocked.path == skill_folder.as_posix()
    assert blocked.last_seen == "2026-05-14T12:00:00.000Z"


# --- TC-GE-N11-03 — clean log + clean registry → exit 0 ------------------


def test_main_exits_zero_on_clean_state_TC_GE_N11_03(paths):
    skill_folder = paths["skills_root"] / "good-skill"
    skill_folder.mkdir()
    (skill_folder / "SKILL.rules.toml").write_text("schema_version = 1\nrules = []\n")
    manifest_path = skill_folder / "SKILL.rules.toml"

    _write_audit_log(
        paths["audit"],
        [
            _record(outcome="pass"),
            _record(outcome="registered-no-match"),
            _record(outcome="outside-enabled-roots"),
        ],
    )
    _write_registry(
        paths["registry"],
        {
            "good-skill": {
                "manifest_path": manifest_path.as_posix(),
                "last_seen_hash": "cafef00d" * 8,
                "first_registered_ts": "2026-05-01T00:00:00.000Z",
                "last_seen_ts": "2026-05-15T12:00:00.000Z",
            }
        },
    )

    report = main(
        since="24h",
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 0
    assert report.blocked_skills == ()
    assert report.enabled_roots_missing == ()
    assert report.totals["error"] == 0


# --- TC-GE-N11-04 — missing enabled_roots → exit 1 -----------------------


def test_main_exits_one_when_enabled_root_missing_TC_GE_N11_04(paths, tmp_path):
    missing_root = tmp_path / "does-not-exist"
    # Overwrite config with one valid + one missing root.
    _write_config(
        paths["config"], [paths["skills_root"].as_posix(), missing_root.as_posix()]
    )

    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(paths["registry"], {})

    report = main(
        since="24h",
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 1
    assert missing_root.as_posix() in report.enabled_roots_missing
    assert report.totals["error"] == 0
    assert report.blocked_skills == ()


# --- Duration grammar (R13 I-4) ------------------------------------------


@pytest.mark.parametrize(
    "dur,expected_seconds",
    [
        ("30s", 30),
        ("30m", 30 * 60),
        ("24h", 24 * 3600),
        ("7d", 7 * 86400),
        ("1s", 1),
        ("1d", 86400),
    ],
)
def test_parse_duration_accepts_valid_grammar(dur, expected_seconds):
    assert _parse_duration(dur) == expected_seconds


@pytest.mark.parametrize(
    "dur",
    [
        "",
        "30",  # no unit
        "30x",  # unknown unit
        "0d",  # zero rejected
        "-1h",  # negative rejected
        "1.5h",  # non-integer
        " 24h",  # leading space
        "24h ",  # trailing space
        "24H",  # uppercase unit
        "abc",
        "h",
        "1y",  # year not supported
    ],
)
def test_parse_duration_rejects_invalid_grammar(dur):
    with pytest.raises(ValueError, match="duration"):
        _parse_duration(dur)


# --- Defaults + flag semantics -------------------------------------------


def test_main_defaults_since_to_24h(paths):
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(paths["registry"], {})

    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.since == "24h"


def test_main_exit_on_error_false_always_returns_zero_exit(paths):
    """Informational mode: even with errors, exit_code is 0."""
    _write_audit_log(paths["audit"], [_record(outcome="error", reason="boom")])
    _write_registry(paths["registry"], {})

    report = main(
        exit_on_error=False,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 0
    assert report.totals["error"] == 1  # counts are still reported


# --- Edge cases ----------------------------------------------------------


def test_main_handles_missing_audit_log(paths):
    # audit log not created
    _write_registry(paths["registry"], {})

    report = main(
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 0
    assert sum(report.totals.values()) == 0


def test_main_handles_missing_registry(paths):
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    # registry not written

    report = main(
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 0
    assert report.blocked_skills == ()


def test_main_now_injection_filters_by_window(paths):
    """A record older than the window is excluded from the totals."""
    older = _record(outcome="error", ts="2026-05-10T00:00:00.000Z")
    recent = _record(outcome="pass", ts="2026-05-15T12:30:00.000Z")
    _write_audit_log(paths["audit"], [older, recent])
    _write_registry(paths["registry"], {})

    report = main(
        since="1h",
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    # Older error record is outside the 1h window — not counted.
    assert report.totals.get("error", 0) == 0
    assert report.exit_code == 0
    assert report.totals["pass"] == 1


def test_main_transliterates_hyphens_in_outcome_keys(paths):
    _write_audit_log(
        paths["audit"],
        [
            _record(outcome="outside-enabled-roots"),
            _record(outcome="registered-no-match"),
        ],
    )
    _write_registry(paths["registry"], {})

    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    # JSON identifier hygiene — totals keys use underscores.
    assert report.totals.get("outside_enabled_roots", 0) == 1
    assert report.totals.get("registered_no_match", 0) == 1
    # Hyphenated form is NOT also present (single canonical key).
    assert "outside-enabled-roots" not in report.totals


# --- Realistic-fixture variant (TDD-3 — concurrency/parsing shape) -------


def test_main_skips_record_with_missing_outcome_field(paths):
    """Realistic-fixture variant: a malformed-but-parsed record with no
    `outcome` field must not crash status. The engineer-assumed mental
    model is "every record has an outcome"; reality includes wire-format
    drift (partial writes, future-version schema fields).
    """
    bad_record = _record(outcome="pass")
    bad_record.pop("outcome")
    good = _record(outcome="pass")
    _write_audit_log(paths["audit"], [bad_record, good])
    _write_registry(paths["registry"], {})

    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    # Good record counted; bad record skipped (not counted under any key).
    assert report.totals.get("pass", 0) == 1
    assert report.exit_code == 0


# --- Combined-condition tests --------------------------------------------


def test_main_combines_multiple_conditions_into_single_exit_one(paths, tmp_path):
    """All three conditions present simultaneously — exit_code is still 1."""
    skill_folder = paths["skills_root"] / "blocked"
    skill_folder.mkdir()
    manifest_path = skill_folder / "SKILL.rules.toml"
    missing_root = tmp_path / "vanished"
    _write_config(
        paths["config"], [paths["skills_root"].as_posix(), missing_root.as_posix()]
    )
    _write_audit_log(paths["audit"], [_record(outcome="error", reason="boom")])
    _write_registry(
        paths["registry"],
        {
            "blocked": {
                "manifest_path": manifest_path.as_posix(),
                "last_seen_hash": "f00d" * 16,
                "first_registered_ts": "2026-05-01T00:00:00.000Z",
                "last_seen_ts": "2026-05-14T00:00:00.000Z",
            }
        },
    )

    report = main(
        since="24h",
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    assert report.exit_code == 1
    assert report.totals["error"] == 1
    assert len(report.blocked_skills) == 1
    assert missing_root.as_posix() in report.enabled_roots_missing


# --- Pass-1 review fixes (closed-enum + tz-aware boundary) ---------------


def test_main_skips_unknown_outcome_values_closed_enum_C1(paths):
    """C-1 fix: a record with an outcome NOT in KNOWN_OUTCOMES does not
    pollute the totals mapping. Single-source contract (shared rule 29) —
    `audit.outcomes.KNOWN_OUTCOMES` is the closed enum.
    """
    rogue = _record(outcome="future-version-outcome")
    near_miss = _record(outcome="Error")  # uppercase — not in enum
    _write_audit_log(paths["audit"], [rogue, near_miss, _record(outcome="pass")])
    _write_registry(paths["registry"], {})

    report = main(
        exit_on_error=True,
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )

    # Unknown outcomes are silently dropped; not present in totals.
    assert "future_version_outcome" not in report.totals
    assert "Error" not in report.totals
    # The uppercase near-miss did NOT bump the canonical `error` counter.
    assert report.totals["error"] == 0
    # The legitimate pass record was counted.
    assert report.totals["pass"] == 1
    # No conditions tripped → exit 0.
    assert report.exit_code == 0


def test_main_rejects_naive_datetime_I2(paths):
    """I-2 fix: a naive datetime would render a timestamp without `Z` and
    silently mis-filter the audit log. Reject at the boundary.
    """
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(paths["registry"], {})

    with pytest.raises(ValueError, match="timezone-aware"):
        main(
            audit_path=paths["audit"],
            registry_path=paths["registry"],
            config_path=paths["config"],
            now=datetime(2026, 5, 15, 13, 0, 0),  # naive — no tzinfo
        )


# --- Dataclass invariants ------------------------------------------------


def test_status_report_is_frozen(paths):
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(paths["registry"], {})
    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        now=_FIXED_NOW,
    )
    with pytest.raises(AttributeError):
        report.exit_code = 99  # type: ignore[misc]


# --- P41-C03: global rules manifest reporting (ADR-RT-018 §6) -------------


def test_status_global_rules_absent(paths, tmp_path):
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(paths["registry"], {})
    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        global_rules_path=tmp_path / "nonexistent-global.rules.toml",
        now=_FIXED_NOW,
    )
    assert report.global_rules.present is False
    assert report.global_rules.rule_count == 0
    assert report.global_rules.rule_names == ()
    assert report.global_rules.active_overrides == ()


def test_status_global_rules_present_no_overrides(paths, tmp_path):
    from gvm_hooks._global_rules import bootstrap_global_rules

    global_path = tmp_path / "global.rules.toml"
    bootstrap_global_rules(global_path)
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(paths["registry"], {})
    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        global_rules_path=global_path,
        now=_FIXED_NOW,
    )
    assert report.global_rules.present is True
    assert report.global_rules.rule_count >= 1
    assert "panic-sentinel-halts-writes" in report.global_rules.rule_names
    assert report.global_rules.active_overrides == ()


def test_status_global_rules_active_override_detected(paths, tmp_path):
    """A registered skill that declares a rule named like a global rule shows up
    as an active override (per-skill wins, ADR-RT-018 §5)."""
    from gvm_hooks._global_rules import bootstrap_global_rules

    global_path = tmp_path / "global.rules.toml"
    bootstrap_global_rules(global_path)

    # A real skill manifest declaring the SAME name as the global panic rule.
    skill_dir = paths["skills_root"] / "colliding-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.rules.toml").write_text(
        "schema_version = 1\n"
        "description = 'collides with the global panic rule'\n\n"
        "[[rules]]\n"
        'name = "panic-sentinel-halts-writes"\n'
        'event = "PreToolUse:Write"\n'
        'enforcement = "warn"\n'
        'failure_mode = "other"\n'
        'gated_artefact_or_tool = "Write"\n\n'
        "[rules.predicate]\n"
        'type = "artefact-existence"\n\n'
        "[rules.predicate.config]\n"
        "must_exist = false\n"
        'path = "GVM_PANIC"\n',
        encoding="utf-8",
    )
    _write_audit_log(paths["audit"], [_record(outcome="pass")])
    _write_registry(
        paths["registry"],
        {
            "colliding-skill": {
                "manifest_path": str(skill_dir / "SKILL.rules.toml"),
                "last_seen_hash": "deadbeef",
                "first_registered_ts": "2026-05-30T00:00:00.000Z",
                "last_seen_ts": "2026-05-30T00:00:00.000Z",
            }
        },
    )
    report = main(
        audit_path=paths["audit"],
        registry_path=paths["registry"],
        config_path=paths["config"],
        global_rules_path=global_path,
        now=_FIXED_NOW,
    )
    assert "panic-sentinel-halts-writes" in report.global_rules.active_overrides
