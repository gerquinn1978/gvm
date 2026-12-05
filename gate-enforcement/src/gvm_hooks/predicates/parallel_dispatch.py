"""`parallel-dispatch` built-in predicate (rule-authoring §4.5, P4-C05).

Watches `PreToolUse:Agent` events. On each fire, scans the session's
audit log for prior `PreToolUse:Agent` records and counts those whose
`ts` falls within a wall-clock window of `iso_now()` at fire time.
Active pass when `cluster + 1 >= min_concurrent_agents` (the `+1`
accounts for the currently-firing event, which is NOT yet in the
audit log at PreToolUse time — ADR-RT-001: predicate-eval runs
inside the writer's lock window, before the record is appended).

Per `DR6-IM-D-22` cross-process clock fix: `monotonic_ns` is
per-process and not comparable across hook fires (each fire is a
fresh process with its own monotonic origin per ADR-RT-001). The
predicate compares wall-clock `ts` strings via
`datetime.fromisoformat` (permitted under ADR-RT-008 string-parser
carve-out).

The temporal threshold is operator-settable via
`~/.claude/gvm/config.toml` key
`[predicates] parallel_dispatch_batch_window_ms`, default `100`.
The per-rule TOML config carries `min_concurrent_agents` (the
cluster-size threshold) and `within_n_calls` (an upper safety cap on
session records searched — mirrors `citation-extraction` window
semantics).

Stateless per fire (ADR-RT-001). The audit log IS the scoreboard.

Pass semantics:
- `pass_kind="active"` — cluster (self + prior in-window Agent
  records) ≥ `min_concurrent_agents`.
- `pass_kind="vacuous"` — first `PreToolUse:Agent` of the session
  (no prior in-session Agent record observed). The first member of a
  legitimate parallel batch cannot see its siblings (their records
  are not written yet at PreToolUse time — ADR-RT-001), so the
  cluster assertion is structurally unsatisfiable; the precondition
  has not materialised and the fire is exempt rather than warned
  (ADR-RA-014). The reason names the exemption — no silent pass.
- `passed=False` — cluster < `min_concurrent_agents` AND a prior
  in-session Agent record exists (i.e. NOT the first fire). The
  reason names the deficit and the window. The residual 2nd-solo
  warn is bounded and accepted (ADR-RA-014 #3).

Per ADR-RA-006 + ADR-CC-006 + ADR-RT-015: input validation is
schema-derived. The module-level ``SCHEMA`` declares accepted keys +
per-axis constraints; ``_shared.validate_config`` and
``_shared.reguard`` derive from the same axis tuple, so the
ADR-CC-006 symmetry between manifest-load rejection and
evaluate-time defensive re-guard holds by construction.

Realistic-fixture tolerance (TDD-3, parsing domain): records whose
`ts` is missing, empty, or unparseable by `datetime.fromisoformat`
are excluded from the cluster and counted into
`context.malformed_ts`. A malformed audit record is upstream drift,
not a predicate bug. The operator-tunable window value, by contrast,
IS the predicate's contract surface and a malformed value raises
`ConfigError` (no silent allows per shared rule 23 /
feedback_no_silent_allows).
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from gvm_hooks._paths import UTF8_BOM, default_config_path, iso_now
from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.audit import query as _audit_query
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, PredicateSchema


#: Default temporal window, in milliseconds. Empirically: Claude Code
#: dispatches multiple Agent calls in one tool-call batch within ~10ms
#: of each other; 100ms is comfortably above wall-clock skew between
#: concurrent host writes while well below human-perceptible latency.
#: Operators override via `[predicates] parallel_dispatch_batch_window_ms`.
_DEFAULT_WINDOW_MS: int = 100


#: The audit event string the predicate scans for (the host adapter
#: surfaces `Agent` as the tool name on PreToolUse fires per
#: ADR-RT-003).
_AGENT_EVENT: str = "PreToolUse:Agent"


#: Operator-tunable key under `[predicates]` in config.toml.
_WINDOW_KEY: str = "parallel_dispatch_batch_window_ms"


#: Declarative config-validation contract (ADR-RT-015). Four axes:
#: both required keys get a presence axis + an int-positive shape
#: axis. ADR-CC-006 symmetry between validate_config and evaluate's
#: reguard holds by construction.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type="parallel-dispatch",
    required_keys=frozenset({"min_concurrent_agents", "within_n_calls"}),
    optional_keys=frozenset(),
    axes=(
        Axis(
            field_name="min_concurrent_agents",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="min_concurrent_agents",
            constraint_kind="int-positive",
            sub_key=None,
        ),
        Axis(
            field_name="within_n_calls",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="within_n_calls",
            constraint_kind="int-positive",
            sub_key=None,
        ),
    ),
)


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive re-guard — raises ConfigError on missing required keys,
    # unknown keys, and shape violations, even when a caller bypassed
    # validate_config (ADR-CC-006 contract symmetry, encoded
    # mechanically via _shared.reguard + SCHEMA per ADR-RT-015).
    _shared.reguard(config, schema=SCHEMA)

    min_concurrent: int = config["min_concurrent_agents"]
    within_n_calls: int = config["within_n_calls"]

    # Operator-tunable window read from ~/.claude/gvm/config.toml each
    # fire (lazy — keeps the predicate self-contained; cost is one disk
    # read amortised against the audit-log scan already in hot path).
    window_ms = _read_window_ms()

    # Anchor "now" via the same iso_now helper used by the writer
    # (gvm_hooks._paths.iso_now → ms precision, trailing Z). The
    # currently-firing event's record is NOT yet in the audit log; this
    # is the per-spec anchor for cluster detection.
    now_iso = iso_now()
    try:
        now_dt = datetime.fromisoformat(_normalise_iso(now_iso))
    except ValueError as exc:  # pragma: no cover — iso_now is contractually parseable
        raise ConfigError(
            f"parallel-dispatch: iso_now() produced unparseable ts {now_iso!r}: {exc}"
        ) from exc

    # iter_records called without acquire_lock=True: predicate-eval is
    # sequenced inside the writer's already-held window per ADR-RT-001
    # (mirrors session_presence + tool_sequence).
    records: list[dict[str, Any]] = list(
        _audit_query.iter_records(
            event.audit_path,
            session_id=event.session_id,
        )
    )

    # First-fire detection (ADR-RA-014) asks whether the session has ANY
    # prior `PreToolUse:Agent` record — a whole-session question, keyed on
    # `session_id`. Count it from the FULL session list, BEFORE the
    # within_n_calls cap. A solo dispatch on a long-lived session
    # (> within_n_calls records) whose earlier Agent records fall outside
    # the recent-N window must NOT be mistaken for the session's first
    # fire; counting after the cap would silently exempt it (review pass-1
    # Critical). This also makes the surfaced context key
    # `prior_agent_records_in_session` true to its name.
    prior_agent_seen = sum(1 for rec in records if rec.get("event") == _AGENT_EVENT)

    # Apply within_n_calls upper safety cap (citation-extraction window
    # semantics) to the CLUSTER-detection scan only: when the session has
    # more records than the cap, only the most recent `within_n_calls`
    # records are scanned for in-window clustering.
    if len(records) > within_n_calls:
        records = records[-within_n_calls:]

    cluster_size = 1  # self
    # `malformed_ts` is a cluster-detection diagnostic: it counts only
    # records inside the within_n_calls cap (the loop below runs over the
    # capped `records`), NOT the full session. It is therefore scoped
    # differently from `prior_agent_records_in_session` above, which spans
    # the whole session. An operator reading the audit record should not
    # expect the two counts to reconcile (review pass-2 M-1).
    malformed_ts = 0

    for rec in records:
        if rec.get("event") != _AGENT_EVENT:
            continue
        ts_value = rec.get("ts")
        if not isinstance(ts_value, str) or not ts_value:
            malformed_ts += 1
            continue
        try:
            rec_dt = datetime.fromisoformat(_normalise_iso(ts_value))
        except ValueError:
            malformed_ts += 1
            continue
        delta_ms = abs((now_dt - rec_dt).total_seconds()) * 1000.0
        if delta_ms <= window_ms:
            cluster_size += 1

    context: dict[str, Any] = {
        "min_concurrent_agents": min_concurrent,
        "within_n_calls": within_n_calls,
        "window_ms": window_ms,
        "now_iso": now_iso,
        "cluster_size": cluster_size,
        "prior_agent_records_in_session": prior_agent_seen,
        "malformed_ts": malformed_ts,
    }

    if cluster_size >= min_concurrent:
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="active"
        )

    # First-fire-of-session exemption (ADR-RA-014). When no prior
    # `PreToolUse:Agent` record exists for this session, the currently-
    # firing event cannot observe its batch siblings — their records are
    # not written yet at PreToolUse time (ADR-RT-001) — so asserting the
    # cluster on the FIRST member of a legitimate parallel batch is
    # structurally unsatisfiable. The precondition (an observable batch to
    # cluster against) has not materialised, so the result is `vacuous`,
    # the same category the other predicates use for an unmet precondition
    # (session_presence, tool_sequence). The reason names the exemption so
    # the audit record carries it — no silent pass (feedback_no_silent_allows).
    # `vacuous` substitutes only for the deficit warn below; a satisfied
    # `active` pass is returned above, so the degenerate `min_concurrent==1`
    # case stays active. The cluster is still asserted on the 2nd…Nth
    # members (prior_agent_seen >= 1), preserving the rule's signal — the
    # residual 2nd-solo warn is bounded and accepted (ADR-RA-014 #3).
    if prior_agent_seen == 0:
        return PredicateResult(
            passed=True,
            reason=(
                "first PreToolUse:Agent of session: no prior in-session "
                "Agent record to cluster against — batch siblings are not "
                "yet observable at PreToolUse time; exempt (ADR-RA-014)"
            ),
            context=context,
            pass_kind="vacuous",
        )

    reason = (
        f"expected >= {min_concurrent} concurrent Agent dispatches in "
        f"same batch (window_ms={window_ms}); observed cluster of "
        f"{cluster_size} (self + {cluster_size - 1} prior in-window)"
    )
    return PredicateResult(passed=False, reason=reason, context=context)


def validate_config(config: Mapping[str, Any]) -> None:
    # Schema-derived perimeter covers all four axes (presence +
    # int-positive on both required keys, plus the implicit unknown-key
    # rejection in _shared.validate_config). ADR-CC-006 symmetry with
    # evaluate's reguard is mechanical (both derive from SCHEMA via
    # _shared). No cross-axis constraints to layer.
    _shared.validate_config(config, schema=SCHEMA)


# --- Helpers ---------------------------------------------------------


def _normalise_iso(ts: str) -> str:
    """Make `ts` parseable by `datetime.fromisoformat` on Python 3.11+.

    `datetime.fromisoformat` accepts `Z` natively from 3.11 onward, but
    earlier callers and some pre-3.11 forms used `+00:00`. The
    canonical writer (`gvm_hooks._paths.iso_now`) emits trailing `Z`;
    we accept both forms by translating `Z` → `+00:00` for older
    interpreters and leaving `+00:00` alone.
    """
    if ts.endswith("Z"):
        return ts[:-1] + "+00:00"
    return ts


def _read_window_ms() -> int:
    """Read `[predicates] parallel_dispatch_batch_window_ms` from
    `~/.claude/gvm/config.toml`, defaulting to `_DEFAULT_WINDOW_MS`.

    Silent fallbacks (no-config / no-table / no-key) per the spec
    language "default 100". Malformed values (non-int, non-positive,
    bool) raise `ConfigError` — the operator-tunable IS the
    predicate's contract surface and a malformed value MUST be loud
    per shared rule 23 / feedback_no_silent_allows.
    """
    config_path: Path = default_config_path()
    try:
        raw = config_path.read_bytes()
    except FileNotFoundError:
        return _DEFAULT_WINDOW_MS
    except OSError as exc:
        raise ConfigError(
            f"parallel-dispatch: failed to read {config_path}: {exc}"
        ) from exc

    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"parallel-dispatch: {config_path} is not valid UTF-8 "
            f"({exc.reason} at byte {exc.start})"
        ) from exc
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(
            f"parallel-dispatch: {config_path} malformed TOML: {exc}"
        ) from exc

    predicates = doc.get("predicates")
    if not isinstance(predicates, Mapping):
        return _DEFAULT_WINDOW_MS
    value = predicates.get(_WINDOW_KEY)
    if value is None:
        return _DEFAULT_WINDOW_MS
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(
            f"parallel-dispatch: {config_path}: "
            f"'[predicates].{_WINDOW_KEY}' must be a positive integer; "
            f"got {type(value).__name__} ({value!r})"
        )
    if value <= 0:
        raise ConfigError(
            f"parallel-dispatch: {config_path}: "
            f"'[predicates].{_WINDOW_KEY}' must be a positive integer; "
            f"got {value!r}"
        )
    return value
