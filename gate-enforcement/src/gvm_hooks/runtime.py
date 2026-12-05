"""Full 8-stage dispatch pipeline \u2014 P2-C08 wholesale rewrite.

Wholesale-replaces the P1-C07 spike (Fowler Replace Algorithm) per
ADR-RT-002. Stage numbering: 0 (load_config) \u2192 1 (parse_invocation) \u2192
1.5 (check_enabled_roots) \u2192 2 (resolve_skill) \u2192 3 (check_registry) \u2192
4 (load_manifest) \u2192 5 (select+evaluate) \u2192 6 (write_audit + emit_decision).

Public surface: ``dispatch(payload_bytes: bytes) -> int``. Paths are
resolved from environment variables (``GVM_CONFIG_PATH``,
``GVM_REGISTRY_PATH``, ``GVM_AUDIT_PATH``) with sensible defaults under
``~/.claude/gvm/``.

Every exit path writes at least one audit record per matching rule
(ADR-RT-011, P4-C06c amendment). A no-match fire writes one synthetic
``registered-no-match`` record; an N-rule fire writes N records keyed
by their respective ``rule_name``. Single-rule manifests still produce
exactly one record per fire (behaviour unchanged). The
top-level catch-all routes uncaught exceptions through
``build_error_audit_record`` per DR6-C10 \u2014 even if the audit write
itself fails the exit code stays 1 (ASR-RT-3 fail-closed).
"""

from __future__ import annotations

import dataclasses
import sys
import time
from pathlib import Path

from gvm_hooks._audit_record import (
    build_error_audit_record,
    build_full_audit_record,
)
from gvm_hooks._audit_stderr import format_audit_corrupt_stderr
from gvm_hooks._global_rules import GLOBAL_SKILL_ID, load_global_rules
from gvm_hooks._paths import (
    default_accept_stale_overrides_path,
    default_audit_path,
    default_config_path,
    default_contract_registry_path,
    default_global_rules_path,
    default_registry_path,
    default_sessions_dir,
    iso_now as _iso_now,
)
from gvm_hooks._types import (
    CanonicalEvent,
    DispatchPlanBuilder,
    PredicateResult,
    Rule,
    RuleManifest,
)
from gvm_hooks import baselines as baselines_mod
from gvm_hooks import consumer_block as consumer_block_mod
from gvm_hooks import contracts as contracts_mod
from gvm_hooks import _session_marker
from gvm_hooks import tail_check as tail_check_mod
from gvm_hooks._polling import PollOutcome, wait_for_upstream
from gvm_hooks.audit import writer as audit_writer
from gvm_hooks.audit.outcomes import KNOWN_OUTCOMES
from gvm_hooks.config import load_config
from gvm_hooks.errors import (
    AuditCorruptError,
    AuditLockError,
    BaselineFileCorruptError,
    ConfigError,
    GvmError,
    ManifestError,
    RegistryCorruptError,
)
from gvm_hooks.host_adapter import claude_code as host_adapter
from gvm_hooks.manifest import check_promotion_guard, load_manifest
from gvm_hooks.observability.summary import write_end_of_run_summary
from gvm_hooks.outside_roots import compute_cwd_root, maybe_warn_first_seen
from gvm_hooks.predicates import REGISTRY as _PREDICATES
from gvm_hooks.registry import (
    advance_promotion_history,
    compute_manifest_hash,
    load_registry,
    mark_global_absent,
    migrate_registry_v1_to_v2,
    register_skill,
)
from gvm_hooks.skill_resolution import (
    has_manifest,
    has_no_rules_marker,
    resolve_skill_folder,
)


# --- Path resolution ----------------------------------------------------
# Path helpers live in `gvm_hooks._paths` (single source of truth per
# shared rule 29 \u2014 BC-5 fix). Aliased here so existing call sites read
# naturally and the dispatch entry needs no structural change.
_default_audit_path = default_audit_path
_default_config_path = default_config_path
_default_global_rules_path = default_global_rules_path
_default_registry_path = default_registry_path
_default_contract_registry_path = default_contract_registry_path
_default_accept_stale_overrides_path = default_accept_stale_overrides_path


# --- Exit code mapping --------------------------------------------------


# Sentinel for the catch-all path's audit-record `context.failing_stage`.
# Distinct from any real stage number (0..6) so consumers can discriminate
# "uncaught exception bypassed every stage handler" from "stage N failed".
_CATCH_ALL_FAILING_STAGE = -1


# Subset of KNOWN_OUTCOMES that map to exit 0. Derived from the canonical
# set with a startup assertion so any future drift between the two is caught
# at import time rather than silently producing the wrong exit code (BC-5
# single-source fix).
_EXIT_0_OUTCOMES: frozenset[str] = frozenset(
    {
        "pass",
        "warn",
        "registered-no-match",
        "outside-enabled-roots",
        "explicitly-no-rules",
        "tail-check-pass",
        "tail-check-not-yet-run",
        "proceeding-with-stale-upstream",
        # P7-C10c (ADR-CS-007, GE-36): a producer's session-started liveness
        # signal is informational and never blocks the fire — exit 0.
        "producer-session-started",
        # Slice K (ADR-RT-018 §5, P41-C02): an overridden global rule is
        # suppressed, not evaluated — its audit record is informational and
        # carries no enforcement (the per-skill rule of the same name does).
        "global-rule-overridden",
        # Slice K (ADR-RT-018 §4, P41-C03): an absent global manifest is
        # operator-caused and audited, not silent — per-skill enforcement is
        # unaffected, so the fire proceeds (exit 0). Malformed (vs absent)
        # still fail-closes via the ManifestError → _emit_post_stage1_error
        # path, which is exit 1.
        "global-manifest-absent",
    }
)
assert _EXIT_0_OUTCOMES <= KNOWN_OUTCOMES, (
    f"_EXIT_0_OUTCOMES drift: {_EXIT_0_OUTCOMES - KNOWN_OUTCOMES} "
    f"not in KNOWN_OUTCOMES (single-source-contract violation)"
)


def _exit_code_for(outcome: str) -> int:
    """Outcome \u2192 exit code, EXCEPT for the predicate-raise + on_error
    interaction. ADR-RT-005's matrix says ``outcome=error`` with
    ``rule.on_error="continue"`` MUST exit 0 (advisory error). This
    function returns 1 unconditionally for ``outcome="error"`` because
    the on_error policy is rule-scoped, not outcome-scoped, and is not
    available at this layer. Callers handling an "error" outcome MUST
    inspect ``rule.on_error`` themselves before delegating here.
    """
    return 0 if outcome in _EXIT_0_OUTCOMES else 1


# --- Stderr advisory text shared by warn-class outcomes -----------------


def _format_warn_advisory(
    rule: Rule, manifest_path: Path, reason: str, *, kind: str = "warn"
) -> str:
    """ADR-RT-005 matrix: every advisory cell (`warn` enforcement, OR
    `error + on_error=continue`) SHOULD produce a stderr advisory line.
    The `kind` parameter discriminates the two cases (R10 M-1: was
    misleading when `error+continue` printed `(warn)` for `outcome=error`)."""
    return (
        f"gvm-hooks: rule {rule.name!r} in {manifest_path} reported ({kind}): "
        f"{reason}\n"
    )


# --- Stage 5 helpers ----------------------------------------------------


# Stage 5 resolves `predicate.type` through the built-in predicate
# registry — `predicates.REGISTRY`, imported above as `_PREDICATES`.
# P4-C01 populates it (`tool-sequence`, `artefact-existence`); each P4
# slice registers its own type. The DYNAMIC registry — `custom:<dotted
# .path>` predicate loading — is the separate P5-C03 concern. Until
# P7-C01b this resolved through a stale hardcoded dict carrying only
# `artefact-existence`, so every `tool-sequence` rule errored at stage 5
# (dogfood, 2026-05-16).


def _select_matching_rules(manifest: RuleManifest, event: CanonicalEvent) -> list[Rule]:
    matches: list[Rule] = []
    for rule in manifest.rules:
        if ":" in rule.event:
            kind, tool = rule.event.split(":", 1)
            # Barricade (McConnell): stage 4 (`manifest._validate_event`)
            # rejects an empty tool component, so `tool` is always
            # non-empty here. Make the invariant explicit rather than
            # assumed — an empty `tool` would silently match nothing
            # (R14 CR6-M1). Raise rather than `assert` so the barricade
            # survives `python -O` (R22 MIN-5; BC-1 propagation pattern).
            if not tool:
                raise ValueError(
                    f"rule {rule.name!r}: empty tool component in event {rule.event!r}"
                )
            if kind == event.kind and tool == event.tool:
                matches.append(rule)
        else:
            if rule.event == event.kind:
                matches.append(rule)
    return matches


def _partition_global_by_override(
    global_matches: list[Rule], per_skill_rule_names: set[str]
) -> tuple[list[Rule], list[Rule]]:
    """Split matched global rules into (overridden, evaluated) by name collision.

    P41-C02 / ADR-RT-018 §5: a global rule whose ``name`` collides with ANY
    per-skill rule is overridden (per-skill wins, most-specific-wins) — note the
    key is the FULL per-skill rule-name set, not just the matched per-skill
    rules, so a per-skill rule owns its name even when it doesn't match this
    event. Both returned lists preserve ``global_matches`` declaration order
    (the deterministic-order-as-contract foundation, TC-GE-35-08) and together
    partition ``global_matches`` exactly (no overlap, union == input).
    """
    overridden = [r for r in global_matches if r.name in per_skill_rule_names]
    evaluated = [r for r in global_matches if r.name not in per_skill_rule_names]
    return overridden, evaluated


def _evaluate_one_rule(
    rule: Rule, event: CanonicalEvent
) -> tuple[str, str, PredicateResult | None]:
    """Return (outcome, reason, result-or-None). Outcome is the audit
    field. Honours per-rule on_error semantics."""
    predicate = _PREDICATES.get(rule.predicate.type)
    if predicate is None:
        # Stage-4 should have rejected unknown types; defensive fallback.
        return ("error", f"unknown predicate type: {rule.predicate.type!r}", None)
    try:
        result = predicate.evaluate(event, rule.predicate.config)
    except Exception as exc:  # noqa: BLE001 \u2014 ADR-RT-005: predicate raise becomes outcome=error; the per-rule `on_error` is applied at exit-code time in stage 6.
        return ("error", f"predicate raised: {exc!r}", None)
    if result.passed:
        return ("pass", result.reason, result)
    # Failure: enforcement decides outcome.
    return (rule.enforcement, result.reason, result)


# --- Exit-code aggregation (P4-C06c multi-rule fan-out) ------------------
#
# Precedence: a single dispatch fire may evaluate multiple rules per the
# multi-rule fan-out introduced in P4-C06c. Each rule produces its own
# outcome; the dispatch process must collapse those outcomes into a
# single exit code. Precedence (worst-wins):
#
#   block             > exit 1, surface every blocking rule on stderr
#   error+fail-closed > exit 1, surface every fail-closed error on stderr
#   warn              > exit 0, surface every warning rule on stderr
#   error+continue    > exit 0, surface every advisory on stderr
#   pass              > exit 0, silent
#
# Encoded as integer precedence (higher = worse) for deterministic
# aggregation regardless of rule declaration order. Per Nygard: per-rule
# `on_error` governs that rule's outcome only; sibling rules are
# unaffected. Per Brooks: the audit-record shape is unchanged — one
# record per rule evaluation; the aggregation is purely the exit-code +
# stderr decision layer.


_OUTCOME_PRECEDENCE: dict[str, int] = {
    "pass": 0,
    "error-continue": 1,  # advisory; exit 0
    "warn": 2,  # advisory; exit 0
    "error-fail-closed": 3,  # exit 1
    "block": 4,  # exit 1
}


def _outcome_severity_key(outcome: str, on_error: str) -> str:
    """Map (outcome, on_error) to the precedence key. ``error`` splits
    into ``error-continue`` / ``error-fail-closed`` because the
    on_error policy is what decides whether an errored rule blocks.

    Stage-4 manifest validation already bounds ``on_error`` to the two
    permitted strings. The explicit raise here is a defence-in-depth
    barricade (per ADR-RT-005 fail-closed discipline): a future enum
    addition that bypasses stage-4 surfaces loudly here rather than
    silently degrading to ``error-fail-closed`` (the safer-but-silent
    default would mask the misconfiguration).
    """
    if outcome == "error":
        if on_error == "continue":
            return "error-continue"
        if on_error == "fail-closed":
            return "error-fail-closed"
        raise ValueError(
            f"unexpected on_error value {on_error!r}; "
            "stage-4 validation should bound this to "
            "{'continue', 'fail-closed'}"
        )
    return outcome


def _aggregate_exit_code(evaluations: list[tuple[Rule, str]]) -> int:
    """Return the dispatch-fire exit code given a list of (rule, outcome)
    pairs. Empty input is exit 0 (registered-no-match shouldn't reach
    here; defensive default)."""
    worst = 0
    for rule, outcome in evaluations:
        sev = _OUTCOME_PRECEDENCE.get(_outcome_severity_key(outcome, rule.on_error), 0)
        if sev > worst:
            worst = sev
    return 1 if worst >= _OUTCOME_PRECEDENCE["error-fail-closed"] else 0


# --- Dispatch -----------------------------------------------------------


def dispatch(payload_bytes: bytes) -> int:
    """Drive the 8-stage pipeline end-to-end.

    Returns exit code (0 success / 1 block-or-error). Writes one audit
    record per matching rule (ADR-RT-011, P4-C06c amendment). For
    single-rule manifests that is one record per call (unchanged); for
    multi-rule manifests it is N. Exit code is aggregated via
    ``_aggregate_exit_code`` (block > error-fail-closed > warn >
    error-continue > pass). Even if any audit write fails on the
    catch-all path the exit code stays 1 (ASR-RT-3 fail-closed).
    """
    monotonic_ns_start = time.monotonic_ns()
    builder = DispatchPlanBuilder(monotonic_ns_start=monotonic_ns_start)
    audit_path = _default_audit_path()

    try:
        # Stage 0 \u2014 load config (and contract registry, when present).
        try:
            config = load_config(_default_config_path())
        except (ConfigError, FileNotFoundError, RegistryCorruptError) as exc:
            return _emit_stage0_error(builder, audit_path, exc, failing_stage=0)
        builder.config = config
        # Contract registry (cross-skill-contracts ADR-CS-003) \u2014 loaded at
        # stage 0 (P7-C10b wires what P7-C04 shipped). Absent file \u2192 empty
        # registry (no cross-skill enforcement; consumer-block is a no-op).
        # Malformed \u2192 RegistryCorruptError \u2192 fail-closed at stage 0, same
        # branch as a malformed config (no silent allow on a corrupt registry).
        try:
            builder.contracts = contracts_mod.load(_default_contract_registry_path())
        except RegistryCorruptError as exc:
            return _emit_stage0_error(builder, audit_path, exc, failing_stage=0)

        # Stage 1 \u2014 parse invocation. Catch the host adapter's documented
        # raise types (ValueError / TypeError) AND any framework GvmError
        # the future adapter (P7-C01) might raise \u2014 routing both through
        # the stage-0 fallback keeps `failing_stage=1` on the audit record
        # rather than degrading to the catch-all sentinel (-1).
        try:
            event = host_adapter.parse(payload_bytes)
        except (ValueError, TypeError, GvmError) as exc:
            return _emit_stage0_error(builder, audit_path, exc, failing_stage=1)
        builder.event = event

        # Stage 1.5 \u2014 cwd-against-enabled_roots check.
        cwd = Path.cwd()
        if not _within_enabled_roots(cwd, config.enabled_roots):
            return _emit_outside_enabled_roots(builder, audit_path)

        # Stage 2 \u2014 resolve skill folder.
        skill_folder = resolve_skill_folder(cwd, config.enabled_roots)
        if skill_folder is None:
            return _emit_post_stage1_error(
                builder,
                audit_path,
                reason=(
                    "no enclosing skill folder under enabled_roots; "
                    "run `python -m gvm_hooks init <path>` or `opt-out <path>`"
                ),
            )
        builder.skill_id = skill_folder.name
        if has_no_rules_marker(skill_folder):
            return _emit_post_stage1_outcome(
                builder, audit_path, outcome="explicitly-no-rules", reason=""
            )
        if not has_manifest(skill_folder):
            return _emit_post_stage1_error(
                builder,
                audit_path,
                reason=(
                    f"skill folder {skill_folder} has neither SKILL.rules.toml "
                    f"nor SKILL.no-rules; run init or opt-out"
                ),
            )
        manifest_path = skill_folder / "SKILL.rules.toml"

        # Stage 3 \u2014 registry lookup + auto-register on first-seen / hash drift.
        registry_path = _default_registry_path()
        # P10-C02 (ADR-RT-017): idempotent v1\u2192v2 migration BEFORE load_registry.
        # No-op on v2+ and on missing file; only does work on first-encounter
        # v1 registries. Raises RegistryCorruptError on malformed input, which
        # we route through the same fail-closed branch as load_registry below.
        try:
            migrate_registry_v1_to_v2(registry_path)
        except (RegistryCorruptError, OSError) as exc:
            return _emit_post_stage1_error(
                builder, audit_path, reason=f"registry migration failed: {exc}"
            )
        try:
            registry = load_registry(registry_path)
        except RegistryCorruptError as exc:
            return _emit_post_stage1_error(builder, audit_path, reason=str(exc))
        existing = registry.skills.get(builder.skill_id)
        try:
            manifest_hash = compute_manifest_hash(manifest_path)
        except OSError as exc:
            return _emit_post_stage1_error(
                builder, audit_path, reason=f"manifest hash failed: {exc}"
            )
        now_iso = _iso_now()
        if existing is None or existing.last_seen_hash != manifest_hash:
            try:
                register_skill(
                    registry_path,
                    skill_id=builder.skill_id,
                    manifest_path=manifest_path,
                    manifest_hash=manifest_hash,
                    now_iso=now_iso,
                )
            except (RegistryCorruptError, OSError) as exc:
                # I-8 fix: stage-3 raises were previously escaping to the
                # catch-all with `failing_stage=-1`, losing the diagnostic.
                return _emit_post_stage1_error(
                    builder, audit_path, reason=f"registry write failed: {exc}"
                )

        # Stage 3.5 \u2014 cross-skill consumer-block (cross-skill-contracts \u00a74.2,
        # ADR-CS-004, GE-31). Extends stage 3: if this skill consumes any
        # registered upstream artefact, refuse to run when the producer's most-
        # recent tail-check failed (no accept-stale override). A no-op when the
        # registry is empty or this skill consumes nothing. On a NOT_YET_RUN
        # contract it runs the basic polling-wait (P7-C10b); the busy-producer
        # extension is P7-C10c. GE-N1 200ms budget is a documented QA exception
        # for fires that enter the wait (spec \u00a74.2; the immutable monotonic
        # anchor \u2014 DR6-IM-C-15 \u2014 is deliberately NOT re-anchored).
        # Fault-containment (Brooks; I-8 defect class): an audit/lock/registry
        # I/O error inside the consumer-block must fail CLOSED with a named
        # diagnostic, not escape to the catch-all (failing_stage=-1). No silent
        # allow — a consumer-block that cannot read upstream state blocks.
        try:
            consumer_block_exit = _run_consumer_block(builder, audit_path)
        except (OSError, GvmError) as exc:
            return _emit_post_stage1_error(
                builder, audit_path, reason=f"consumer-block check failed: {exc}"
            )
        if consumer_block_exit is not None:
            return consumer_block_exit

        # Stage 4 \u2014 load manifest + check warn\u2192block promotion guard.
        try:
            manifest = load_manifest(manifest_path, skill_id=builder.skill_id)
        except (ManifestError, FileNotFoundError) as exc:
            return _emit_post_stage1_error(
                builder,
                audit_path,
                reason=str(exc),
                manifest_path=manifest_path,
            )
        builder.manifest_path = manifest_path

        # P10-C02 (ADR-RT-017 / GE-34): refuse warn\u2192block promotions while
        # the LLM-actor visibility surface is not ready. PromotionBlockedError
        # is a ManifestError subclass; the same except above catches it, but
        # we keep the call sequenced so the structured-fields are visible at
        # this site. `pending_promotion` carries the set of (skill_id,
        # rule_name) pairs that the guard ADMITTED \u2014 these drain into
        # rule_enforcement_history after each rule's successful stage-6 audit
        # write (ADR-RT-017 line 737: history advances on observable
        # evaluation, not on stage-4 admission).
        try:
            pending_promotion = set(
                check_promotion_guard(
                    manifest,
                    skill_id=builder.skill_id,
                    registry=registry,
                    config=builder.config,
                    manifest_path=manifest_path,
                )
            )
        except ManifestError as exc:
            return _emit_post_stage1_error(
                builder,
                audit_path,
                reason=str(exc),
                manifest_path=manifest_path,
            )

        # Stage 4.5 (P7-C09, Slice I): baseline capture at first PreToolUse
        # per cross-skill-contracts §5.1 / ADR-CS-002b. Gated on the manifest
        # declaring at least one [[tail_check]] block (no tail-checks → no
        # baseline needed → no I/O). The "first fire" predicate is
        # baselines.read() returning None — re-capture on subsequent fires
        # is suppressed to honour the once-per-session contract.
        # Concurrent-write contract: Claude Code fires hook events sequentially
        # per session (one process per fire); no in-process lock is taken
        # (forward-note §P7-C09 #2).
        if (
            baselines_mod.is_baseline_capture_trigger(event.kind)
            and manifest.tail_checks
        ):
            try:
                _maybe_capture_baselines(
                    skill_id=builder.skill_id,
                    session_id=event.session_id,
                    manifest=manifest,
                    project_root=skill_folder,
                )
            except (OSError, BaselineFileCorruptError) as exc:
                # Baseline read/write failure: best-effort warning; do not
                # crash the dispatch. Brooks fault-containment (R22 MIN-9):
                # a corrupt baseline on PreToolUse must not fail unrelated
                # rule evaluation. The Stop fire will see baselines.read() ==
                # None and surface diagnostics through run_all per §5.1.
                sys.stderr.write(f"gvm-hooks: baseline capture failed: {exc}\n")

        # Stage 4.6 (P7-C10c, GE-36 / cross-skill-contracts ADR-CS-007):
        # producer-session-started liveness emission at the first PreToolUse of
        # a session, for skills that are a registry PRODUCER of >=1 contract.
        # SEPARATE gate from the baseline block above — keyed on registry-
        # producer membership, NOT manifest.tail_checks (ADR-CS-007 decision 1).
        # Additive (Brooks fault-containment): the emission never alters this
        # fire's block/warn/allow verdict or exit code; an I/O / marker failure
        # is swallowed with a stderr warning and must not crash dispatch
        # (mirrors the baseline block's except posture).
        if baselines_mod.is_baseline_capture_trigger(event.kind):
            try:
                _maybe_emit_producer_session_started(
                    builder, event=event, audit_path=audit_path
                )
            except (OSError, GvmError) as exc:
                sys.stderr.write(
                    f"gvm-hooks: producer-session-started emission failed: {exc}\n"
                )

        # Stage 5 (P4-C06c): evaluate ALL matching rules, not just
        # the first. Replaces the prior first-match-wins behaviour
        # declared at this site as a known interim.
        matches = _select_matching_rules(manifest, event)

        # P41-C02 (ADR-RT-018 §5): the per-skill manifest's FULL rule-name set
        # (not just matched rules) is the override key — a per-skill rule owns
        # its name even when it doesn't match THIS event, so a same-named global
        # rule is suppressed regardless. Computed once; reused by the global
        # promotion guard and the override partition below.
        per_skill_rule_names = {r.name for r in manifest.rules}

        # P41-C01 (ADR-RT-018): global cross-cutting rules tier. Discovery
        # runs AFTER the stage-1.5 enabled_roots / stage-2 skill-folder gate,
        # so the global manifest does NOT widen the enforcement surface — it
        # only contributes rules on fires already in scope. Malformed (incl.
        # a [[tail_check]] in the global manifest) → fail-closed (ADR-RT-005).
        # An ABSENT global manifest is benign + silent in C01 — the tier simply
        # contributes no rules, exactly as the absent contract registry does
        # (ADR-CS-003; `builder.contracts = None` above). The audited
        # `global-manifest-absent` outcome + first-seen stderr lands in P41-C03,
        # alongside the shipped default global.rules.toml — absence is only
        # operator-caused (worth auditing) once a default exists to delete.
        # See specs/forward-notes.md §P41-C03. Composition/precedence (override,
        # deterministic-order-as-contract) is P41-C02.
        global_rules_path = _default_global_rules_path()
        try:
            global_manifest = load_global_rules(global_rules_path)
        except ManifestError as exc:
            return _emit_post_stage1_error(
                builder,
                audit_path,
                reason=f"global rules manifest: {exc}",
                manifest_path=global_rules_path,
            )
        # P41-C02 (ADR-RT-018 §5): the global tier composes with the ADR-RT-017
        # promotion guard. Enforcement-history is keyed by manifest source: the
        # `<global>` pseudo-skill is registered through the SAME register_skill
        # path as any skill (the global manifest is a real file with a real path
        # + hash + timestamps — no sentinel fields), so `advance_promotion_history`
        # finds an entry and its early-return (which guards genuinely-unregistered
        # real skills) is left untouched. The guard runs over the NON-overridden
        # global rules only — an overridden global is suppressed, so the per-skill
        # rule of that name carries enforcement and its own (stage-4) guard. Like
        # the per-skill guard, this runs BEFORE the no-match early-return so a
        # global warn→block promotion fail-closes even on a non-matching event.
        global_pending_promotion: set[tuple[str, str]] = set()
        if global_manifest is not None:
            try:
                global_hash = compute_manifest_hash(global_rules_path)
            except OSError as exc:
                return _emit_post_stage1_error(
                    builder,
                    audit_path,
                    reason=f"global manifest hash failed: {exc}",
                    manifest_path=global_rules_path,
                )
            existing_global = registry.skills.get(GLOBAL_SKILL_ID)
            if existing_global is None or existing_global.last_seen_hash != global_hash:
                try:
                    register_skill(
                        registry_path,
                        skill_id=GLOBAL_SKILL_ID,
                        manifest_path=global_rules_path,
                        manifest_hash=global_hash,
                        now_iso=now_iso,
                    )
                except (RegistryCorruptError, OSError) as exc:
                    return _emit_post_stage1_error(
                        builder,
                        audit_path,
                        reason=f"global skill registration failed: {exc}",
                        manifest_path=global_rules_path,
                    )
            # Stale-registry tolerance (review R27 M-2): the in-memory
            # `registry` was loaded at Stage 3, BEFORE the conditional
            # register_skill write above. check_promotion_guard below reads
            # `registry` (not a re-load), so on a global hash-drift fire it sees
            # the pre-registration snapshot. This is the SAME accepted TOCTOU
            # window as the per-skill guard — enforcement history is written by
            # a PRIOR completed dispatch, so only a concurrent dispatch in
            # another process within the same sub-millisecond window could miss
            # a history entry. Deliberately not re-loaded, for parity with the
            # per-skill guard above (whose identical tolerance is exercised by
            # the promotion-guard suite) — global and per-skill must behave the
            # same way here.
            guarded_global = dataclasses.replace(
                global_manifest,
                rules=tuple(
                    r
                    for r in global_manifest.rules
                    if r.name not in per_skill_rule_names
                ),
            )
            try:
                global_pending_promotion = set(
                    check_promotion_guard(
                        guarded_global,
                        skill_id=GLOBAL_SKILL_ID,
                        registry=registry,
                        config=builder.config,
                        manifest_path=global_rules_path,
                    )
                )
            except ManifestError as exc:
                return _emit_post_stage1_error(
                    builder,
                    audit_path,
                    reason=f"global rules manifest: {exc}",
                    manifest_path=global_rules_path,
                )
        else:
            # P41-C03 (ADR-RT-018 §4): the global manifest is absent. Now that
            # the framework ships a default, absence is operator-caused — audit
            # `global-manifest-absent` + warn once per cwd-root. Runs BEFORE the
            # no-match early-return so the absence is recorded even on a fire
            # where neither tier matches. Fault-contained: never crashes the
            # dispatch (the per-skill tier already ran).
            _maybe_warn_global_absent(
                builder,
                audit_path,
                registry_path=registry_path,
                global_rules_path=global_rules_path,
                cwd=cwd,
            )

        global_matches = (
            _select_matching_rules(global_manifest, event)
            if global_manifest is not None
            else []
        )

        # R22 MIN-6: single latency sample for stage-5/6 records.
        # Same monotonic anchor is reused for the registered-no-match
        # row and every per-rule evaluation row in this dispatch.
        latency_ms = (time.monotonic_ns() - monotonic_ns_start) // 1_000_000

        if not matches and not global_matches:
            # Stop events with declared tail-checks must still execute the
            # tail-check pass even if no rule matches the Stop event itself
            # (cross-skill-contracts §5.1 / GE-28: tail-checks fire on Stop
            # regardless of rule coverage). Write the registered-no-match
            # record for the rule side AND fall through to the tail-check
            # block below; otherwise return the early-exit unchanged.
            if not (event.kind == "Stop" and manifest.tail_checks):
                return _emit_post_stage1_outcome(
                    builder, audit_path, outcome="registered-no-match", reason=""
                )
            # Stop + tail_checks declared but no matching rule — record the
            # no-match audit row, then continue to the tail-check block.
            try:
                record = build_full_audit_record(
                    builder,
                    outcome="registered-no-match",
                    reason="",
                    rule=None,
                    result=None,
                    latency_ms=int(latency_ms),
                )
                _safe_audit_write(record, audit_path)
            except (ValueError, AssertionError) as exc:
                sys.stderr.write(
                    f"gvm-hooks: registered-no-match audit failed: {exc}\n"
                )

        # Evaluate every match; one audit record per evaluation. Per
        # Nygard: per-rule on_error governs that rule's outcome only;
        # one rule erroring does NOT prevent siblings from evaluating.
        # Per Brooks: audit-record shape unchanged; we just write N of
        # them, one per rule_name.
        evaluations: list[tuple[Rule, str, str]] = []
        for rule in matches:
            try:
                outcome, reason, result = _evaluate_one_rule(rule, event)
            except Exception as exc:  # noqa: BLE001
                # ADR-RT-005 fail-closed isolation: predicate authors
                # may raise any Exception subclass (PredicateError,
                # ConfigError, AttributeError on a malformed predicate,
                # etc.). The catch is INTENTIONALLY broad — narrowing
                # would let a malformed predicate crash the entire
                # dispatch and prevent siblings from evaluating. The
                # exception detail is captured into the audit record's
                # reason field for post-hoc diagnosis; the evaluator-bug
                # vs domain-error distinction surfaces in stderr +
                # audit, not in process crash. BaseException subclasses
                # (KeyboardInterrupt, SystemExit) propagate unchanged.
                outcome, reason, result = (
                    "error",
                    f"runtime: evaluator raised: {exc!r}",
                    None,
                )
            evaluations.append((rule, outcome, reason))

            # Stage 6 (per-rule slice): build + append this evaluation's
            # audit record. Audit failures are fatal to the entire
            # dispatch (any rule's record loss is a contract violation
            # per ADR-RT-011's successor: one-record-per-rule-evaluation).
            try:
                record = build_full_audit_record(
                    builder,
                    outcome=outcome,
                    reason=reason,
                    rule=rule,
                    result=result,
                    latency_ms=int(latency_ms),
                )
                audit_writer.append(record, audit_path=audit_path)
            except AuditCorruptError as exc:
                sys.stderr.write(format_audit_corrupt_stderr(exc, audit_path))
                return 1
            except (AuditLockError, OSError, ValueError) as exc:
                sys.stderr.write(f"gvm-hooks: audit unavailable: {exc}\n")
                return 1

            # P10-C02 (ADR-RT-017): on successful audit-write, drain this
            # rule's entry from pending_promotion into rule_enforcement_history.
            # If the entry isn't pending (most fires), the discard is a no-op.
            # A registry-write failure here is logged but doesn't fail the
            # dispatch — the rule's evaluation already produced its audit
            # record, which is the production-of-record. Next manifest-load
            # sees the prior enforcement and the guard fires again.
            pending_key = (builder.skill_id, rule.name)
            if pending_key in pending_promotion:
                try:
                    advance_promotion_history(
                        registry_path,
                        skill_id=builder.skill_id,
                        rule_name=rule.name,
                        new_enforcement=rule.enforcement,
                    )
                    pending_promotion.discard(pending_key)
                except (RegistryCorruptError, OSError) as exc:
                    sys.stderr.write(
                        f"gvm-hooks: promotion-history write failed for "
                        f"rule {rule.name!r}: {exc}\n"
                    )

        # P41-C02 (ADR-RT-018 §5): global-tier composition. Partition the matched
        # global rules by override — a global rule whose name collides with ANY
        # per-skill rule (matched or not) is suppressed (per-skill wins). The
        # per-skill rules evaluated above; the non-overridden global matches
        # evaluate next, in global-manifest declaration order (deterministic-
        # order-as-contract — _select_matching_rules preserves declaration order).
        overridden_global, evaluated_global = _partition_global_by_override(
            global_matches, per_skill_rule_names
        )

        # Overridden globals: ONE audited `global-rule-overridden` record each —
        # never silently shadowed (ADR-RT-018 §5; no-silent-suppression). No
        # evaluation: the per-skill rule of the same name carries enforcement.
        # The one-record-per-rule invariant (ADR-RT-011) holds — one override
        # record stands in for the suppressed evaluation record.
        for rule in overridden_global:
            try:
                record = build_full_audit_record(
                    builder,
                    outcome="global-rule-overridden",
                    reason=(
                        f"suppressed by per-skill rule {rule.name!r} in {manifest_path}"
                    ),
                    rule=rule,
                    result=None,
                    latency_ms=int(latency_ms),
                    rule_source="global",
                )
                audit_writer.append(record, audit_path=audit_path)
            except AuditCorruptError as exc:
                sys.stderr.write(format_audit_corrupt_stderr(exc, audit_path))
                return 1
            except (AuditLockError, OSError, ValueError) as exc:
                sys.stderr.write(f"gvm-hooks: audit unavailable: {exc}\n")
                return 1

        # Non-overridden global matches: one audit record per rule (ADR-RT-011),
        # tagged rule_source="global". Per-rule on_error isolation is identical
        # to the per-skill loop (Nygard fault containment).
        global_evaluations: list[tuple[Rule, str, str]] = []
        for rule in evaluated_global:
            try:
                outcome, reason, result = _evaluate_one_rule(rule, event)
            except Exception as exc:  # noqa: BLE001 — ADR-RT-005 fail-closed isolation
                outcome, reason, result = (
                    "error",
                    f"runtime: evaluator raised: {exc!r}",
                    None,
                )
            global_evaluations.append((rule, outcome, reason))
            try:
                record = build_full_audit_record(
                    builder,
                    outcome=outcome,
                    reason=reason,
                    rule=rule,
                    result=result,
                    latency_ms=int(latency_ms),
                    rule_source="global",
                )
                audit_writer.append(record, audit_path=audit_path)
            except AuditCorruptError as exc:
                sys.stderr.write(format_audit_corrupt_stderr(exc, audit_path))
                return 1
            except (AuditLockError, OSError, ValueError) as exc:
                sys.stderr.write(f"gvm-hooks: audit unavailable: {exc}\n")
                return 1

            # P41-C02 (ADR-RT-017): drain this global rule's admitted promotion
            # into the <global> enforcement-history after its successful audit
            # write. Keyed by GLOBAL_SKILL_ID so a global rule and a same-named
            # per-skill rule never share a history entry. Same best-effort
            # posture as the per-skill drain — a registry-write failure here is
            # logged, not fatal (the audit record is the production-of-record).
            global_pending_key = (GLOBAL_SKILL_ID, rule.name)
            if global_pending_key in global_pending_promotion:
                try:
                    advance_promotion_history(
                        registry_path,
                        skill_id=GLOBAL_SKILL_ID,
                        rule_name=rule.name,
                        new_enforcement=rule.enforcement,
                    )
                    global_pending_promotion.discard(global_pending_key)
                except (RegistryCorruptError, OSError) as exc:
                    sys.stderr.write(
                        f"gvm-hooks: promotion-history write failed for global "
                        f"rule {rule.name!r}: {exc}\n"
                    )

        # Stderr surface: one line per non-silent outcome, naming the
        # declaring manifest (per-skill SKILL.rules.toml or the global
        # manifest) so the practitioner can locate the rule.
        surfaced = [(r, o, reason, manifest_path) for r, o, reason in evaluations]
        surfaced += [
            (r, o, reason, global_rules_path) for r, o, reason in global_evaluations
        ]
        for rule, outcome, reason, src_path in surfaced:
            if outcome == "block":
                sys.stderr.write(
                    f"gvm-hooks: blocked by rule {rule.name!r} in "
                    f"{src_path}: {reason}\n"
                )
            elif outcome == "error" and rule.on_error == "fail-closed":
                sys.stderr.write(
                    f"gvm-hooks: rule {rule.name!r} in {src_path} errored: {reason}\n"
                )
            elif outcome == "error" and rule.on_error == "continue":
                sys.stderr.write(
                    _format_warn_advisory(rule, src_path, reason, kind="error-continue")
                )
            elif outcome == "warn":
                sys.stderr.write(
                    _format_warn_advisory(rule, src_path, reason, kind="warn")
                )

        # Stage 7 (P7-C09, Slice I): tail-check execution at Stop per
        # cross-skill-contracts §5.2 + ADR-CS-002. Runs AFTER per-rule
        # audit-writes (so the summary's counts include both surfaces)
        # and BEFORE the end-of-run summary (so the summary's
        # "Exit Assertion Results" rows include this fire's tail-check
        # records).
        tail_check_exit = 0
        if event.kind == "Stop" and manifest.tail_checks:
            tail_check_exit = _run_tail_checks(
                builder=builder,
                event=event,
                manifest=manifest,
                project_root=skill_folder,
                audit_path=audit_path,
                monotonic_ns_start=monotonic_ns_start,
                manifest_path=manifest_path,
            )

        # End-of-run summary fires once per dispatch (Stop-only,
        # unchanged contract).
        _maybe_emit_summary(builder, audit_path)

        # Best-effort cleanup of the per-session baseline file at end
        # of Stop (cross-skill-contracts §5.1 cleanup contract).
        if event.kind == "Stop" and manifest.tail_checks:
            try:
                baselines_mod.cleanup(builder.skill_id, event.session_id)
            except OSError as exc:
                sys.stderr.write(f"gvm-hooks: baseline cleanup failed: {exc}\n")

        # Best-effort cleanup of the per-session producer marker at Stop
        # (ADR-CS-007 decision 3). Gated on registry-producer membership, the
        # same gate as the Stage 4.6 emission — non-producers never wrote one.
        # `_session_marker.cleanup` is itself best-effort (swallows OSError);
        # orphans age out via the sessions sweep that rides with the (not-yet-
        # built) `baselines clean --older-than` cleaner (see forward-note).
        if (
            event.kind == "Stop"
            and builder.contracts is not None
            and builder.skill_id is not None
            and builder.contracts.for_producer(builder.skill_id)
        ):
            _session_marker.cleanup(
                _session_marker.marker_path(
                    builder.skill_id,
                    event.session_id,
                    sessions_dir=default_sessions_dir(),
                )
            )

        # Aggregate exit code across all evaluations (P4-C06c precedence
        # table). `block` and `error+fail-closed` produce exit 1; all
        # other outcomes exit 0. Tail-check failures contribute exit 1
        # per GE-29 (the failure surfaces the artefact as not-trusted-
        # by-downstream).
        rule_exit = _aggregate_exit_code(
            [(r, o) for r, o, _ in evaluations]
            + [(r, o) for r, o, _ in global_evaluations]
        )
        return max(rule_exit, tail_check_exit)

    except GvmError as exc:
        # Typed framework errors that escaped stage-level handlers.
        sys.stderr.write(f"gvm-hooks: dispatch failed: {exc}\n")
        return _emit_catch_all(builder, audit_path, exc)
    except Exception as exc:  # noqa: BLE001 \u2014 ASR-RT-3 fail-closed catch-all.
        sys.stderr.write(f"gvm-hooks: dispatch failed: {exc!r}\n")
        return _emit_catch_all(builder, audit_path, exc)


# --- Baseline capture + tail-check execution (P7-C09, Slice I) ----------


def _maybe_capture_baselines(
    *,
    skill_id: str,
    session_id: str,
    manifest: RuleManifest,
    project_root: Path,
) -> None:
    """Capture baseline state at first PreToolUse fire of a session.

    Subsequent PreToolUse fires within the same session are no-ops:
    `baselines.read` returning a non-None value indicates capture
    already happened. The once-per-session contract is enforced here
    rather than inside `baselines.capture` to keep the I/O surface
    small (the second check is read-only).
    """
    existing = baselines_mod.read(skill_id, session_id)
    if existing is not None:
        return  # Already captured; honour once-per-session contract.
    artefacts = tuple(str(spec.artefact) for spec in manifest.tail_checks)
    baselines_mod.capture(
        skill_id=skill_id,
        session_id=session_id,
        artefacts=artefacts,
        project_root=project_root,
    )


def _maybe_emit_producer_session_started(
    builder: DispatchPlanBuilder,
    *,
    event: CanonicalEvent,
    audit_path: Path,
) -> None:
    """Emit `producer-session-started` once per session for a registry producer.

    GE-36 / ADR-CS-007 (decisions 1–4): only skills that PRODUCE >=1 contract
    in the loaded registry emit; the once-per-session guard is the session
    sentinel (`_session_marker`), co-located with the P7-C09 baseline first-fire
    seam. On first fire: append one informational `producer-session-started`
    audit record (exit-0; `predicate_context.producer_session_started=true`),
    THEN write the marker. A skill with no contract registry, no skill_id, or no
    producer role is a no-op. The audit append uses the normal writer (lock
    position 3); the marker write takes no ordered lock (decision 6).
    """
    registry = builder.contracts
    skill_id = builder.skill_id
    if registry is None or skill_id is None:
        return
    if not registry.for_producer(skill_id):
        return  # not a producer of any contract → no liveness signal to emit
    marker = _session_marker.marker_path(
        skill_id, event.session_id, sessions_dir=default_sessions_dir()
    )
    if _session_marker.read(marker) is not None:
        return  # already emitted this session (once-per-session guard)
    # Write the guard marker FIRST, then emit. Ordering is load-bearing: Claude
    # Code runs one process per hook fire, so the on-disk marker is the ONLY
    # cross-fire guard (no in-memory set survives). If the sessions dir is
    # unwritable, `write` raises and the seam's caller swallows it WITHOUT having
    # appended a record — so a persistently-unwritable marker fail-CLOSES the
    # signal (the consumer degrades to first-run tolerance, which is safe) rather
    # than re-emitting on every fire and flooding the audit log. Emit-then-write
    # would defeat the once-per-session O(1) contract (ADR-CS-007) under an
    # unwritable marker, because the marker would never land to suppress the
    # next fire's re-emit. (Read-failure self-heals on the next successful
    # write; write-failure does not — the two are NOT the same fail-soft case.)
    _session_marker.write(skill_id, event.session_id, marker)
    _emit_producer_session_started_record(builder, audit_path)


def _emit_producer_session_started_record(
    builder: DispatchPlanBuilder, audit_path: Path
) -> None:
    """Write ONE `producer-session-started` audit record and CONTINUE — no exit,
    no end-of-run summary (the dispatch proceeds to stage 5). Mirrors
    `_emit_consumer_block_record`; carries the ADR-CS-007 decision-4 marker
    `predicate_context.producer_session_started=true` (set after the builder
    produces the base record, which leaves predicate_context None for a
    rule-less record)."""
    latency_ms = (time.monotonic_ns() - builder.monotonic_ns_start) // 1_000_000
    try:
        record = build_full_audit_record(
            builder,
            outcome="producer-session-started",
            reason=(
                "producer skill started a session "
                "(cross-skill liveness signal; informational)"
            ),
            rule=None,
            result=None,
            latency_ms=int(latency_ms),
        )
        record["predicate_context"] = {"producer_session_started": True}
        _safe_audit_write(record, audit_path)
    except (ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: builder error: {exc}\n")


def _run_tail_checks(
    *,
    builder: DispatchPlanBuilder,
    event: CanonicalEvent,
    manifest: RuleManifest,
    project_root: Path,
    audit_path: Path,
    monotonic_ns_start: int,
    manifest_path: Path,
) -> int:
    """Execute tail-checks at Stop and emit one audit record per spec.

    Returns the exit code contribution: 0 if all tail-checks pass, 1
    if any fail. Audit-write failures abort the dispatch with exit 1
    (one-record-per-tail-check contract is load-bearing per ADR-CS-002).
    """
    try:
        baseline_file = baselines_mod.read(builder.skill_id, event.session_id)
    except BaselineFileCorruptError as exc:
        sys.stderr.write(f"gvm-hooks: baseline file corrupt: {exc}\n")
        baseline_file = None

    baselines_mapping = baseline_file.baselines if baseline_file is not None else None

    results = tail_check_mod.run_all(
        manifest=manifest,
        event=event,
        baselines=baselines_mapping,
        project_root=project_root,
    )

    any_failed = False
    for result in results:
        outcome = tail_check_mod.outcome_for(result)
        if not result.passed:
            any_failed = True
            sys.stderr.write(
                f"gvm-hooks: tail-check {result.tail_check_name!r} in "
                f"{manifest_path} failed: {result.reason}\n"
            )
        latency_ms = (time.monotonic_ns() - monotonic_ns_start) // 1_000_000
        record = tail_check_mod.build_tail_check_audit_record(
            event=event,
            skill_id=builder.skill_id,
            result=result,
            outcome=outcome,
            latency_ms=int(latency_ms),
        )
        try:
            audit_writer.append(record, audit_path=audit_path)
        except AuditCorruptError as exc:
            sys.stderr.write(format_audit_corrupt_stderr(exc, audit_path))
            return 1
        except (AuditLockError, OSError, ValueError) as exc:
            sys.stderr.write(f"gvm-hooks: audit unavailable: {exc}\n")
            return 1

    return 1 if any_failed else 0


# --- Stop-event end-of-run summary (P6-C05b, ADR-OB-004 §5.4) -----------


def _maybe_emit_summary(builder: DispatchPlanBuilder, audit_path: Path) -> None:
    """Invoke the end-of-run summary when the dispatching event is Stop.

    Per observability §5.4 the summary fires AFTER `audit.writer.append`
    has run for the dispatch's own record (so the Stop record is visible
    to the summary's `iter_records` call) and BEFORE dispatch returns.
    Called from every post-stage-1 emit path; pre-stage-1 paths don't
    have `builder.event` populated so there is no session to summarise.

    Best-effort fail-open (ADR-RT-001): the summary writer already swallows
    OSError; the outer guard here catches anything else so a defect in the
    summary cannot break Claude Code.
    """
    event = builder.event
    if event is None or event.kind != "Stop":
        return
    try:
        write_end_of_run_summary(event.session_id, audit_path=audit_path)
    except Exception as exc:  # noqa: BLE001 — fail-open boundary.
        sys.stderr.write(f"gvm-hooks: end-of-run summary failed: {exc}\n")


# --- Emit helpers (single audit record per call) -----------------------


def _emit_stage0_error(
    builder: DispatchPlanBuilder,
    audit_path: Path,
    error: BaseException,
    *,
    failing_stage: int,
) -> int:
    """Stage 0/1 fallback path \u2014 builder.event may be None."""
    sys.stderr.write(f"gvm-hooks: {error}\n")
    record = build_error_audit_record(builder, error, failing_stage=failing_stage)
    _safe_audit_write(record, audit_path)
    return 1


# --- Stage 3.5 consumer-block (cross-skill-contracts §4.2, ADR-CS-004) ----


def _run_consumer_block(builder: DispatchPlanBuilder, audit_path: Path) -> int | None:
    """Cross-skill consumer-block at stage 3.5. Returns exit code 1 when the
    consumer is blocked (caller returns it); None to proceed to stage 4.

    No-op when the contract registry is empty or this skill consumes nothing.
    Otherwise: a failing upstream with no override BLOCKS (exit 1, audit
    `block`); a failing upstream WITH an override consumes it at the proceed
    point + audits `proceeding-with-stale-upstream`; a NOT_YET_RUN contract runs
    the basic polling-wait, which may resolve to proceed, consume-override, a
    fresh block (producer failed during the wait), or first-run tolerance
    (`tail-check-not-yet-run`)."""
    registry = builder.contracts
    skill_id = builder.skill_id
    if registry is None or skill_id is None:
        return None
    contracts = registry.for_consumer(skill_id)
    if not contracts:
        return None

    override_path = _default_accept_stale_overrides_path()
    decision = consumer_block_mod.evaluate(
        registry,
        consumer=skill_id,
        audit_path=audit_path,
        override_path=override_path,
    )
    if decision.blocked:
        return _emit_post_stage1_outcome(
            builder,
            audit_path,
            outcome="block",
            reason=decision.block_message
            or f"consumer {skill_id} blocked by a failing upstream tail-check",
        )

    # Not blocked on the initial read. Resolve the non-terminal per-contract
    # decisions in order: consume used overrides; wait out NOT_YET_RUN. A
    # NOT_YET_RUN that resolves to a failing producer (no override) blocks here.
    Outcome = consumer_block_mod.ContractOutcome
    for contract_decision in decision.decisions:
        contract = contract_decision.contract
        if contract_decision.decision is Outcome.PROCEED_PASS:
            continue
        if contract_decision.decision is Outcome.PROCEED_STALE_OVERRIDE:
            _consume_and_audit_stale(builder, audit_path, override_path, contract)
            continue
        if contract_decision.decision is Outcome.NOT_YET_RUN:
            block_exit = _wait_out_not_yet_run(
                builder, audit_path, override_path, contract
            )
            if block_exit is not None:
                return block_exit
    return None


def _wait_out_not_yet_run(
    builder: DispatchPlanBuilder,
    audit_path: Path,
    override_path: Path,
    contract: contracts_mod.Contract,
) -> int | None:
    """Polling-wait for one NOT_YET_RUN contract. Returns exit 1 if the producer
    failed during the wait (no override); None to proceed."""
    cfg = builder.config.contracts
    result = wait_for_upstream(
        audit_path=audit_path,
        override_path=override_path,
        producer=contract.producer,
        contract_name=contract.name,
        poll_interval_ms=cfg.wait_poll_interval_ms,
        timeout_ms=cfg.wait_timeout_ms,
        extend_ms=cfg.wait_extend_for_busy_producer_ms,
    )
    if result.outcome is PollOutcome.OVERRIDE:
        _consume_and_audit_stale(builder, audit_path, override_path, contract)
        return None
    if result.outcome in (PollOutcome.TIMEOUT, PollOutcome.TIMEOUT_BUSY):
        # Both resolve to GE-31 first-run tolerance (tail-check-not-yet-run,
        # exit-0). TIMEOUT_BUSY additionally surfaces a producer-busy stderr
        # warning naming the upstream skill (GE-36 / ADR-CS-007 decision 5):
        # the producer was mid-session but did not finish within the extended
        # wait, which is a weaker signal than a clean first-run absence.
        if result.outcome is PollOutcome.TIMEOUT_BUSY:
            reason = (
                f"upstream {contract.producer} is mid-session but did not "
                f"complete tail-check {contract.name!r} within the extended "
                f"wait; proceeding under first-run tolerance"
            )
        else:
            reason = (
                f"upstream {contract.producer} has not run tail-check "
                f"{contract.name!r}; proceeding under first-run tolerance"
            )
        _emit_consumer_block_record(
            builder,
            audit_path,
            outcome="tail-check-not-yet-run",
            reason=reason,
        )
        return None

    # TERMINAL: re-decide this single contract with the resolved outcome,
    # reusing the pure decide() so the fail→override→block branch matches §4.2.
    override_present = (
        consumer_block_mod.find_override(
            consumer_block_mod.load_overrides(override_path), contract.name
        )
        is not None
    )
    single = consumer_block_mod.decide(
        [contract],
        outcomes={contract.name: result.upstream},
        override_present={contract.name: override_present},
    )
    if single.blocked:
        return _emit_post_stage1_outcome(
            builder,
            audit_path,
            outcome="block",
            reason=single.block_message
            or f"consumer blocked by failing upstream tail-check {contract.name!r}",
        )
    if (
        single.decisions[0].decision
        is consumer_block_mod.ContractOutcome.PROCEED_STALE_OVERRIDE
    ):
        _consume_and_audit_stale(builder, audit_path, override_path, contract)
    return None


def _consume_and_audit_stale(
    builder: DispatchPlanBuilder,
    audit_path: Path,
    override_path: Path,
    contract: contracts_mod.Contract,
) -> None:
    """Consume the single-use override at the proceed point + audit it. The
    consume acquires the override-store exclusive lock HERE (not inside a
    registry/audit lock window) — lock-ordering preserved (ADR-RT-006)."""
    consumed = consumer_block_mod.consume_override(override_path, contract.name)
    reason = (
        f"proceeding past failing upstream {contract.producer} tail-check "
        f"{contract.name!r} via single-use accept-stale override"
    )
    if not consumed:
        reason += " (override no longer present at consume; proceeding once)"
    _emit_consumer_block_record(
        builder, audit_path, outcome="proceeding-with-stale-upstream", reason=reason
    )


def _emit_consumer_block_record(
    builder: DispatchPlanBuilder, audit_path: Path, *, outcome: str, reason: str
) -> None:
    """Write ONE consumer-block lifecycle audit record and CONTINUE (no exit, no
    end-of-run summary) — the dispatch proceeds to stage 4. Mirrors the inline
    record-write of `_maybe_warn_global_absent`. The block path does NOT use
    this — it routes through `_emit_post_stage1_outcome` (exit 1 + summary)."""
    sys.stderr.write(f"gvm-hooks: {reason}\n")
    latency_ms = (time.monotonic_ns() - builder.monotonic_ns_start) // 1_000_000
    try:
        record = build_full_audit_record(
            builder,
            outcome=outcome,
            reason=reason,
            rule=None,
            result=None,
            latency_ms=int(latency_ms),
        )
        _safe_audit_write(record, audit_path)
    except (ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: builder error: {exc}\n")


def _emit_post_stage1_error(
    builder: DispatchPlanBuilder,
    audit_path: Path,
    *,
    reason: str,
    manifest_path: Path | None = None,
) -> int:
    """Post-stage-1 error path \u2014 event populated, full record shape."""
    sys.stderr.write(f"gvm-hooks: {reason}\n")
    builder.manifest_path = manifest_path
    latency_ms = (time.monotonic_ns() - builder.monotonic_ns_start) // 1_000_000
    # R10 parallel-site: builder + writer share one try block so any
    # internal-invariant ValueError raised by the builder cannot escape.
    try:
        record = build_full_audit_record(
            builder,
            outcome="error",
            reason=reason,
            rule=None,
            result=None,
            latency_ms=int(latency_ms),
        )
        _safe_audit_write(record, audit_path)
    except (ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: builder error: {exc}\n")
    _maybe_emit_summary(builder, audit_path)
    return 1


def _emit_post_stage1_outcome(
    builder: DispatchPlanBuilder,
    audit_path: Path,
    *,
    outcome: str,
    reason: str,
) -> int:
    # R10 C-4: was `assert outcome != "error"`. AssertionError escaped
    # `_safe_audit_write`'s except tuple \u2192 outer catch-all \u2192 second
    # audit-write attempt (ADR-RT-011 violation). Same exact defect class
    # as R9 C-1 \u2014 the BC-1 fix-propagation pattern. Now raises ValueError,
    # which IS in the catch tuple. Defensive: routes the misuse to the
    # error path with a discriminating reason rather than blowing up.
    if outcome == "error":
        return _emit_post_stage1_error(
            builder,
            audit_path,
            reason=(
                f"runtime-internal: outcome={outcome!r} must route through "
                f"_emit_post_stage1_error (per _exit_code_for invariant); "
                f"caller passed reason={reason!r}"
            ),
        )
    latency_ms = (time.monotonic_ns() - builder.monotonic_ns_start) // 1_000_000
    # R10 parallel-site: builder + writer share one try block.
    try:
        record = build_full_audit_record(
            builder,
            outcome=outcome,
            reason=reason,
            rule=None,
            result=None,
            latency_ms=int(latency_ms),
        )
        _safe_audit_write(record, audit_path)
    except (ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: builder error: {exc}\n")
    _maybe_emit_summary(builder, audit_path)
    return _exit_code_for(outcome)


def _emit_outside_enabled_roots(builder: DispatchPlanBuilder, audit_path: Path) -> int:
    """Stage 1.5 early-exit: warn (first-seen) + audit + exit 0."""
    cwd = Path.cwd()
    registry_path = _default_registry_path()
    try:
        warning = maybe_warn_first_seen(registry_path, cwd=cwd)
    except (RegistryCorruptError, OSError) as exc:
        # Registry corruption on the warning side is reportable but does
        # not block the outside-enabled-roots short-circuit; surface and
        # proceed.
        sys.stderr.write(f"gvm-hooks: outside-roots registry error: {exc}\n")
        warning = None
    if warning is not None:
        sys.stderr.write(warning + "\n")
    # R10 parallel-site: builder + writer share one try block.
    try:
        record = build_full_audit_record(
            builder,
            outcome="outside-enabled-roots",
            reason="cwd outside every enabled_roots entry",
            rule=None,
            result=None,
            latency_ms=None,  # latency irrelevant on the early-exit path.
        )
        _safe_audit_write(record, audit_path)
    except (ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: builder error: {exc}\n")
    return 0


def _maybe_warn_global_absent(
    builder: DispatchPlanBuilder,
    audit_path: Path,
    *,
    registry_path: Path,
    global_rules_path: Path,
    cwd: Path,
) -> None:
    """Warn + audit an absent global manifest, first-seen-per-cwd-root.

    Named for symmetry with its sibling ``maybe_warn_first_seen`` (review R27
    S-1): this helper emits BOTH a stderr warning AND a ``global-manifest-absent``
    audit record — the prior name (``_maybe_audit_global_absent``) understated
    the stderr surface.

    P41-C03 (ADR-RT-018 §4): once the framework ships a default
    `global.rules.toml`, its absence means the operator deleted it — worth
    auditing (`global-manifest-absent`) and warning about once per cwd-root
    (ADR-RT-008c seen-set, mirrored from `maybe_warn_first_seen`). This is NOT
    a silent allow (`feedback_no_silent_allows`): absence adds zero rules, so
    per-skill enforcement is unchanged; the audit record + first-seen stderr
    are the explicit, recorded surface.

    Once-per-cwd-root (ADR-RT-008c seen-set): BOTH the audit record and the
    stderr warning are emitted only on the FIRST fire from a given cwd-root;
    subsequent fires from the same cwd-root are silent (no re-audit, no
    re-warn) — the `seen_global_absent` set is the dedup key. This keeps the
    audit log from accumulating one redundant absent record per fire.

    Brooks fault containment: the per-skill tier has already evaluated by the
    time dispatch reaches here, so a seen-set or audit-write failure must NOT
    crash the dispatch. Every failure surfaces to stderr and returns; the
    exit code is unaffected (absence is exit 0). Called ONLY when
    `load_global_rules` returned `None` (genuine absence) — a malformed
    manifest raises `ManifestError` and fails closed upstream.
    """
    try:
        cwd_root = compute_cwd_root(cwd)
    except ValueError as exc:
        # cwd is Path.cwd() (absolute) in every real dispatch; a relative path
        # signals a programming error. Without a cwd-root key we cannot dedup,
        # so we skip entirely rather than spam an un-deduped record every fire.
        sys.stderr.write(f"gvm-hooks: global-manifest-absent cwd-root error: {exc}\n")
        return

    try:
        first_seen = mark_global_absent(registry_path, cwd_root=cwd_root)
    except (RegistryCorruptError, OSError) as exc:
        # Registry unavailable on the seen-set side: report and skip both the
        # warning and the audit so a corrupt registry cannot spam every fire.
        sys.stderr.write(f"gvm-hooks: global-manifest-absent registry error: {exc}\n")
        return

    if not first_seen:
        return  # already recorded for this cwd-root — silent.

    sys.stderr.write(
        f"gvm-hooks: global rules manifest absent ({global_rules_path}); "
        f"cross-cutting rules not enforced. Run "
        f"`python -m gvm_hooks init-global` to restore the framework default.\n"
    )
    try:
        record = build_full_audit_record(
            builder,
            outcome="global-manifest-absent",
            reason=f"global rules manifest absent: {global_rules_path}",
            rule=None,
            result=None,
            latency_ms=None,  # manifest-level event, not a rule evaluation.
            # Tag the global tier so a consumer filtering context.rule_source
            # == "global" enumerates absence too, not just global evaluations
            # (review R27 M-1).
            rule_source="global",
        )
        _safe_audit_write(record, audit_path)
    except (ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: global-manifest-absent audit failed: {exc}\n")


def _emit_catch_all(
    builder: DispatchPlanBuilder, audit_path: Path, error: BaseException
) -> int:
    """Top-level catch-all \u2014 ASR-RT-3 fail-closed: even if the audit
    write fails we exit 1."""
    try:
        record = build_error_audit_record(
            builder, error, failing_stage=_CATCH_ALL_FAILING_STAGE
        )
        _safe_audit_write(record, audit_path)
    except Exception:  # noqa: BLE001 \u2014 last-resort suppression.
        # nosec B110 \u2014 deliberately swallow any audit-write failure on
        # the catch-all path. The exit code (1) is the safety guarantee.
        pass
    return 1


def _safe_audit_write(record: dict, audit_path: Path) -> None:
    """Wrap the writer so any audit-write failure surfaces to stderr
    without escaping to the outer catch-all (which would attempt a
    second write \u2014 violating ADR-RT-011's one-record-per-rule-evaluation
    invariant; the pre-amendment wording was "one-record-per-fire" and
    is preserved in git history).

    Catches the full set of expected raises:
    - AuditCorruptError / AuditLockError from a real (P3-C02+) writer.
    - OSError from the writer (disk full, permission revoked, etc.).
    - ValueError from the writer's KNOWN_OUTCOMES guard AND from
      `build_full_audit_record`'s internal-invariant guards (R10
      parallel-site fix \u2014 defensive: any builder-side bug routes
      through here rather than escaping).
    - AssertionError defensively, in case a future fix uses `assert`
      where it shouldn't (R10 BC-1 fix-propagation discipline).

    R9 finding C-1/C-5: the prior implementation caught only
    AuditCorrupt/AuditLockError; OSError + ValueError escaped to
    `_emit_catch_all` triggering a second write. Mirrored from the
    stage-6 inline path (R8 C-6).
    """
    try:
        audit_writer.append(record, audit_path=audit_path)
    except AuditCorruptError as exc:
        # Mirror of the stage-6 inline path (P3-C06 TC-GE-N8): audit
        # path + failing-check phrase, not the generic "audit unavailable".
        sys.stderr.write(format_audit_corrupt_stderr(exc, audit_path))
    except (AuditLockError, OSError, ValueError, AssertionError) as exc:
        sys.stderr.write(f"gvm-hooks: audit unavailable: {exc}\n")


# --- Tiny helpers -------------------------------------------------------


def _within_enabled_roots(cwd: Path, roots: tuple[Path, ...]) -> bool:
    cwd_resolved = cwd.resolve()
    for root in roots:
        root_resolved = root.resolve()
        if cwd_resolved == root_resolved or cwd_resolved.is_relative_to(root_resolved):
            return True
    return False


# R9 M-5 + R10 C-3: ISO-8601 helper single-sourced in `gvm_hooks._paths.iso_now`,
# imported at top-of-file alongside the other `_paths` symbols.
