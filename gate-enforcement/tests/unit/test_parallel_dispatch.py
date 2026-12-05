"""Unit tests for the `parallel-dispatch` built-in predicate (P4-C05).

Covers:
- Schema-derived config validation (required keys, int-positive,
  unknown-key rejection) via _shared.validate_config.
- Defensive re-guard via _shared.reguard at evaluate top.
- Cluster detection: within window, outside window, exact boundary.
- Self-counting: current fire counts as 1; cluster = self + prior
  records whose ts is within window of `now_iso`.
- Operator-tunable window read from `~/.claude/gvm/config.toml`
  `[predicates] parallel_dispatch_batch_window_ms` (default 100).
- Graceful tolerance of malformed `ts` strings on prior records
  (out-of-band data — log them in context, do not crash).
- Realistic-fixture variant (TDD-3, parsing domain): mixed Z /
  +00:00, sub-millisecond precision, empty / None ts.

The acceptance test in tests/integration/test_parallel_dispatch_dispatch.py
drives the full end-to-end path through `runtime.dispatch`; these
unit tests pin behaviour at the predicate boundary.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from gvm_hooks._audit_record import _event_string
from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import parallel_dispatch


_SESSION = "u-parallel-dispatch"


#: Pinned wall-clock anchor used by tests that monkeypatch `iso_now`.
#: Microsecond precision so prior records at exactly N ms offset are
#: trivial to compute. Anchor is in the past — _seed records are
#: anchored relative to it, not to `datetime.now()`, eliminating
#: wall-clock drift between test fixture setup and predicate eval.
_FIXED_NOW_DT = datetime(2026, 5, 24, 12, 0, 0, 0, tzinfo=timezone.utc)
_FIXED_NOW_ISO = "2026-05-24T12:00:00.000Z"


@pytest.fixture
def pin_now(monkeypatch: pytest.MonkeyPatch) -> str:
    """Pin `parallel_dispatch.iso_now()` to `_FIXED_NOW_ISO`.

    Cluster-detection tests depend on the predicate's `now_iso` and
    the seeded prior records' `ts` being computed against the SAME
    anchor — otherwise wall-clock drift on a slow CI agent can push
    a "5ms-old prior" outside the 100ms default window and flip
    pass→fail intermittently (review pass-1 Important #2).
    """
    monkeypatch.setattr(parallel_dispatch, "iso_now", lambda: _FIXED_NOW_ISO)
    return _FIXED_NOW_ISO


# --- Fixtures --------------------------------------------------------


def _iso(ts: datetime) -> str:
    """ISO-8601 UTC with ms precision and trailing Z, matching iso_now()."""
    return ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z"


def _make_event(audit_path: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="PreToolUse",
        tool="Agent",
        args={
            "description": "test",
            "prompt": "noop",
            "subagent_type": "general-purpose",
        },
        result=None,
        session_id=_SESSION,
        session_start_ts="2026-05-24T00:00:00.000Z",
        audit_path=audit_path,
    )


def _seed(audit_path: Path, *, ts: str | None, session_id: str = _SESSION) -> None:
    record: dict[str, Any] = {
        "v": 1,
        "outcome": "pass",
        "event": "PreToolUse:Agent",
        "session_id": session_id,
        "rule_name": "<observability-only>",
        "context": {"args": {}},
    }
    if ts is not None:
        record["ts"] = ts
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")


@pytest.fixture
def audit_log(tmp_path: Path) -> Path:
    p = tmp_path / "audit.jsonl"
    p.touch()
    return p


@pytest.fixture
def event(audit_log: Path) -> CanonicalEvent:
    return _make_event(audit_log)


# --- Config validation ---------------------------------------------


class TestValidateConfig:
    def test_accepts_minimal_valid_config(self) -> None:
        parallel_dispatch.validate_config(
            {"min_concurrent_agents": 2, "within_n_calls": 50}
        )

    def test_rejects_missing_min_concurrent_agents(self) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.validate_config({"within_n_calls": 50})

    def test_rejects_missing_within_n_calls(self) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.validate_config({"min_concurrent_agents": 2})

    def test_rejects_zero_min_concurrent_agents(self) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.validate_config(
                {"min_concurrent_agents": 0, "within_n_calls": 50}
            )

    def test_rejects_negative_within_n_calls(self) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.validate_config(
                {"min_concurrent_agents": 2, "within_n_calls": -1}
            )

    def test_rejects_bool_min_concurrent_agents(self) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.validate_config(
                {"min_concurrent_agents": True, "within_n_calls": 50}
            )

    def test_rejects_unknown_key(self) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.validate_config(
                {
                    "min_concurrent_agents": 2,
                    "within_n_calls": 50,
                    "unknown_key": "x",
                }
            )


# --- Evaluate: cluster detection (no operator override) -----------


class TestEvaluateCluster:
    """All tests use the default 100ms window (no config.toml override)
    and pin `iso_now()` to `_FIXED_NOW_ISO` so wall-clock drift between
    test setup and predicate eval cannot influence the boundary check
    (review pass-1 Important #2)."""

    def test_no_prior_records_first_fire_vacuous_exempt(
        self, event: CanonicalEvent, pin_now: str
    ) -> None:
        """Zero prior in-session Agent records → first-fire-of-session →
        vacuous pass, NOT a deficit warn (ADR-RA-014 P4-C05b).

        The session's first Agent fire cannot observe its batch siblings
        (their records are not written at PreToolUse time, ADR-RT-001), so
        the deficit warn is replaced by a ``pass_kind="vacuous"`` exemption
        whose reason names it (no silent pass)."""
        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"
        assert result.reason, "vacuous exemption must carry a non-empty reason"
        assert "first" in result.reason.lower() and "exempt" in result.reason.lower()
        assert result.context["cluster_size"] == 1  # self only
        assert result.context["prior_agent_records_in_session"] == 0
        assert result.context["now_iso"] == pin_now

    def test_zero_agent_priors_with_non_agent_records_still_vacuous(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """The exemption keys off prior *Agent* records, not all records.

        A session with prior non-Agent records (e.g. ``PreToolUse:Bash``)
        but zero prior ``PreToolUse:Agent`` records is still the first
        Agent fire → vacuous."""
        record = {
            "v": 1,
            "ts": _iso(_FIXED_NOW_DT - timedelta(milliseconds=5)),
            "outcome": "pass",
            "event": "PreToolUse:Bash",
            "session_id": _SESSION,
            "rule_name": "<observability-only>",
            "context": {"args": {"command": "ls"}},
        }
        with audit_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, separators=(",", ":")) + "\n")

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "vacuous"
        assert result.context["prior_agent_records_in_session"] == 0

    def test_prior_agent_count_spans_full_session_not_capped_window(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """First-fire detection is a whole-session question and MUST count
        prior Agent records BEFORE the within_n_calls cap (review pass-1
        Critical). A long session whose Agent dispatches fall outside the
        recent-N window is NOT the session's first fire — it must warn, not
        vacuous-exempt.

        Seed 2 old Agent records, then > within_n_calls non-Agent records,
        so the cap's tail slice contains zero Agent records. Counting after
        the cap would yield prior_agent_seen=0 → spurious vacuous; counting
        the full session yields 2 → correct deficit warn."""
        within_n = 5
        # Two prior Agent dispatches, both well outside the 100ms window.
        for offset_s in (30, 20):
            _seed(audit_log, ts=_iso(_FIXED_NOW_DT - timedelta(seconds=offset_s)))
        # Flood with non-Agent records so the tail-N slice excludes the
        # Agent records above (within_n=5 < the 2 + 6 = 8 total records).
        for i in range(6):
            rec = {
                "v": 1,
                "ts": _iso(_FIXED_NOW_DT - timedelta(seconds=10 - i)),
                "outcome": "pass",
                "event": "PreToolUse:Bash",
                "session_id": _SESSION,
                "rule_name": "<observability-only>",
                "context": {"args": {"command": "ls"}},
            }
            with audit_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, separators=(",", ":")) + "\n")

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": within_n},
        )
        assert result.context["prior_agent_records_in_session"] == 2, (
            "prior Agent count must span the full session, not the capped "
            f"tail window; got {result.context['prior_agent_records_in_session']}"
        )
        assert result.passed is False
        assert result.pass_kind is None  # deficit warn, NOT vacuous-exempt

    def test_malformed_ts_agent_prior_outside_cap_still_counts(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """A single malformed-ts prior Agent record pushed OUTSIDE the
        within_n_calls cap must still count toward the full-session prior
        count → not first-fire → warn (review pass-2 M-2).

        Guards the count-after-cap defect class specifically for a malformed
        Agent record: a future refactor unifying the prior-count scan into
        the capped cluster loop would regress both this and the good-ts case
        (`test_prior_agent_count_spans_full_session_not_capped_window`)."""
        within_n = 3
        _seed(audit_log, ts="not-a-date")  # malformed-ts prior Agent record
        # Flood with non-Agent records so the malformed Agent record is
        # pushed outside the tail-N cap window (within_n=3 < 1 + 4 = 5).
        for i in range(4):
            rec = {
                "v": 1,
                "ts": _iso(_FIXED_NOW_DT - timedelta(seconds=8 - i)),
                "outcome": "pass",
                "event": "PreToolUse:Read",
                "session_id": _SESSION,
                "rule_name": "<observability-only>",
                "context": {"args": {}},
            }
            with audit_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, separators=(",", ":")) + "\n")

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": within_n},
        )
        assert result.context["prior_agent_records_in_session"] == 1
        assert result.passed is False
        assert result.pass_kind is None  # deficit warn, NOT vacuous-exempt

    def test_second_solo_dispatch_outside_window_still_warns(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """Residual accepted FP (ADR-RA-014 decision #3): a 2nd solo
        dispatch (one prior Agent record, but outside the window) is NOT
        first-fire → the deficit warn is preserved, not exempted."""
        prior = _FIXED_NOW_DT - timedelta(seconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is False
        assert result.pass_kind is None
        assert result.context["prior_agent_records_in_session"] == 1
        assert (
            "concurrent" in result.reason.lower() or "parallel" in result.reason.lower()
        )

    def test_one_prior_record_within_window_active_pass(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        prior = _FIXED_NOW_DT - timedelta(milliseconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "active"
        assert result.context["cluster_size"] == 2

    def test_prior_record_at_exact_window_boundary_included(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """Boundary convention: delta == window_ms is INCLUSIVE (<=).

        Pins the boundary so a future refactor flipping ``<=`` to ``<``
        would surface here rather than passing all other tests silently.
        """
        prior = _FIXED_NOW_DT - timedelta(milliseconds=100)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "active"
        assert result.context["cluster_size"] == 2

    def test_prior_record_one_ms_outside_window_excluded(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """Just-outside boundary: delta == window_ms + 1 is excluded."""
        prior = _FIXED_NOW_DT - timedelta(milliseconds=101)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is False
        assert result.context["cluster_size"] == 1

    def test_prior_record_outside_window_blocks(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        prior = _FIXED_NOW_DT - timedelta(seconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is False

    def test_min_one_always_active_even_without_priors(
        self, event: CanonicalEvent, pin_now: str
    ) -> None:
        """`min_concurrent_agents=1` is trivially satisfied by self."""
        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 1, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "active"

    def test_three_priors_within_window_meets_threshold_four(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        for offset_ms in (10, 30, 60):
            _seed(audit_log, ts=_iso(_FIXED_NOW_DT - timedelta(milliseconds=offset_ms)))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 4, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "active"
        assert result.context["cluster_size"] == 4

    def test_other_session_records_excluded(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """Records from a different session_id MUST NOT enter the cluster
        NOR count as a prior Agent dispatch for THIS session.

        Asserted via the count mechanism: had the other-session record
        leaked in, ``prior_agent_records_in_session`` would be 1 and the
        result a deficit warn. Because it is correctly filtered, this
        session has zero priors → first-fire vacuous exemption applies
        (ADR-RA-014). The ``== 0`` count is the direct proof of isolation."""
        prior = _FIXED_NOW_DT - timedelta(milliseconds=5)
        _seed(audit_log, ts=_iso(prior), session_id="OTHER-SESSION")

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.context["prior_agent_records_in_session"] == 0
        assert result.context["cluster_size"] == 1
        assert result.pass_kind == "vacuous"

    def test_non_agent_records_excluded(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """`PreToolUse:Bash` and friends MUST NOT enter the cluster NOR
        count as a prior Agent dispatch.

        Same count-mechanism proof as session isolation: a non-Agent prior
        leaves zero in-session Agent priors, so the first-fire vacuous
        exemption applies rather than a deficit warn."""
        record = {
            "v": 1,
            "ts": _iso(_FIXED_NOW_DT - timedelta(milliseconds=5)),
            "outcome": "pass",
            "event": "PreToolUse:Bash",
            "session_id": _SESSION,
            "rule_name": "<observability-only>",
            "context": {"args": {"command": "ls"}},
        }
        with audit_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, separators=(",", ":")) + "\n")

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.context["prior_agent_records_in_session"] == 0
        assert result.context["cluster_size"] == 1
        assert result.pass_kind == "vacuous"


# --- Audit-event-string contract ---------------------------------


class TestAuditEventStringContract:
    """The predicate's scan key MUST match what the writer produces.

    `_event_string(event)` is the single source of truth for the
    audit-event string. The predicate uses the literal `"PreToolUse:Agent"`;
    this test pins both to the same value so a host-adapter rename
    (e.g. `Agent` → `Task`) would fail here at unit-test time, not at
    silent-block time in production (review pass-1 Minor #4).
    """

    def test_scan_key_matches_writer_event_string(self) -> None:
        agent_event = CanonicalEvent(
            kind="PreToolUse",
            tool="Agent",
            args={},
            result=None,
            session_id="x",
            session_start_ts="2026-05-24T00:00:00.000Z",
            audit_path=Path("/tmp/x.jsonl"),
        )
        assert _event_string(agent_event) == parallel_dispatch._AGENT_EVENT


# --- Evaluate: defensive reguard at evaluate top --------------------


class TestEvaluateReguard:
    def test_reguard_rejects_missing_required_key(self, event: CanonicalEvent) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.evaluate(event, {"within_n_calls": 50})

    def test_reguard_rejects_unknown_key(self, event: CanonicalEvent) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.evaluate(
                event,
                {
                    "min_concurrent_agents": 2,
                    "within_n_calls": 50,
                    "stray": True,
                },
            )

    def test_reguard_rejects_zero_min_concurrent_agents(
        self, event: CanonicalEvent
    ) -> None:
        with pytest.raises(ConfigError):
            parallel_dispatch.evaluate(
                event,
                {"min_concurrent_agents": 0, "within_n_calls": 50},
            )


# --- Operator-tunable window read from config.toml ------------------


class TestOperatorTunableWindow:
    def test_default_window_is_100ms_when_no_config(
        self,
        event: CanonicalEvent,
        audit_log: Path,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        pin_now: str,
    ) -> None:
        """Missing config.toml → silent fallback to default 100ms."""
        missing = tmp_path / "no-config.toml"
        monkeypatch.setenv("GVM_CONFIG_PATH", str(missing))
        # Prior is 200ms before pinned now — outside default 100, inside 500.
        prior = _FIXED_NOW_DT - timedelta(milliseconds=200)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is False  # 200ms > default 100ms

    def test_operator_widens_window_via_config_toml(
        self,
        event: CanonicalEvent,
        audit_log: Path,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        pin_now: str,
    ) -> None:
        """`[predicates] parallel_dispatch_batch_window_ms = 500` brings 200ms-old prior in."""
        config_path = tmp_path / "gvm-config.toml"
        config_path.write_text(
            "schema_version = 1\n"
            'enabled_roots = ["/"]\n\n'
            "[predicates]\n"
            "parallel_dispatch_batch_window_ms = 500\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("GVM_CONFIG_PATH", str(config_path))

        prior = _FIXED_NOW_DT - timedelta(milliseconds=200)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.pass_kind == "active"

    def test_malformed_window_value_raises_config_error(
        self,
        event: CanonicalEvent,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        """Non-int / non-positive window MUST raise (no silent allows)."""
        config_path = tmp_path / "gvm-config.toml"
        config_path.write_text(
            "schema_version = 1\n"
            'enabled_roots = ["/"]\n\n'
            "[predicates]\n"
            'parallel_dispatch_batch_window_ms = "not-a-number"\n',
            encoding="utf-8",
        )
        monkeypatch.setenv("GVM_CONFIG_PATH", str(config_path))

        with pytest.raises(ConfigError):
            parallel_dispatch.evaluate(
                event,
                {"min_concurrent_agents": 2, "within_n_calls": 50},
            )

    def test_zero_window_value_raises_config_error(
        self,
        event: CanonicalEvent,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        config_path = tmp_path / "gvm-config.toml"
        config_path.write_text(
            "schema_version = 1\n"
            'enabled_roots = ["/"]\n\n'
            "[predicates]\n"
            "parallel_dispatch_batch_window_ms = 0\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("GVM_CONFIG_PATH", str(config_path))

        with pytest.raises(ConfigError):
            parallel_dispatch.evaluate(
                event,
                {"min_concurrent_agents": 2, "within_n_calls": 50},
            )

    def test_missing_predicates_table_uses_default(
        self,
        event: CanonicalEvent,
        audit_log: Path,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        pin_now: str,
    ) -> None:
        """No `[predicates]` table → falls back to default 100ms silently."""
        config_path = tmp_path / "gvm-config.toml"
        config_path.write_text(
            'schema_version = 1\nenabled_roots = ["/"]\n',
            encoding="utf-8",
        )
        monkeypatch.setenv("GVM_CONFIG_PATH", str(config_path))

        prior = _FIXED_NOW_DT - timedelta(milliseconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True


# --- Realistic-fixture variant (TDD-3, parsing domain) -------------


class TestRealisticTsParsing:
    """TDD-3 realistic-fixture: malformed ts, mixed Z/+00:00, sub-ms,
    empty values. The predicate tolerates parse failures — a malformed
    audit record is upstream drift, not a predicate bug. Such records
    are excluded from the cluster (counted in context.malformed_ts) but
    do not crash the predicate."""

    def test_malformed_ts_record_excluded_not_crash(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        _seed(audit_log, ts="not-a-date")
        # Plus one valid record that IS in window.
        prior = _FIXED_NOW_DT - timedelta(milliseconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.context.get("malformed_ts", 0) == 1

    def test_missing_ts_field_excluded_not_crash(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        _seed(audit_log, ts=None)  # ts key omitted
        prior = _FIXED_NOW_DT - timedelta(milliseconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True

    def test_mixed_z_and_explicit_utc_offset_both_parsed(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        # One record with Z, one with +00:00 — both UTC, both should parse.
        _seed(audit_log, ts=_iso(_FIXED_NOW_DT - timedelta(milliseconds=10)))
        explicit = (_FIXED_NOW_DT - timedelta(milliseconds=20)).strftime(
            "%Y-%m-%dT%H:%M:%S.%f"
        )[:-3] + "+00:00"
        _seed(audit_log, ts=explicit)

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 3, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.context["cluster_size"] == 3

    def test_empty_ts_string_excluded(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        _seed(audit_log, ts="")
        prior = _FIXED_NOW_DT - timedelta(milliseconds=5)
        _seed(audit_log, ts=_iso(prior))

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is True
        assert result.context.get("malformed_ts", 0) >= 1

    def test_malformed_ts_agent_prior_is_not_first_fire_warns(
        self, event: CanonicalEvent, audit_log: Path, pin_now: str
    ) -> None:
        """TDD-3 realistic-fixture pinning the first-fire branch boundary:
        a prior Agent record whose ts is unparseable STILL counts as an
        observed prior Agent dispatch (the record exists; only its ts is
        bad). Per ADR-RA-014 the exemption keys off "no prior Agent record
        observed", by event type — not off valid-ts or cluster count. So
        this fire is NOT first-of-session and the deficit warn is preserved,
        not converted to vacuous. Guards against a future refactor keying
        the exemption off ``cluster_size == 1`` (which would wrongly exempt
        a 2nd dispatch sitting behind one malformed prior)."""
        _seed(audit_log, ts="not-a-date")  # malformed-ts prior Agent record

        result = parallel_dispatch.evaluate(
            event,
            {"min_concurrent_agents": 2, "within_n_calls": 50},
        )
        assert result.passed is False
        assert result.pass_kind is None
        assert result.context["prior_agent_records_in_session"] == 1
        assert result.context.get("malformed_ts", 0) == 1
        assert result.context["cluster_size"] == 1
