"""Consumer-block decision core (cross-skill-contracts ADR-CS-004, GE-31).

The *decision* half of the cross-skill consumer-block. Given the contract
registry, a consumer `skill_id`, the audit log, and the single-use
`accept-stale` override store, it decides — per contract the consumer
depends on — whether the consumer may proceed or must be blocked because an
upstream producer's most-recent tail-check failed.

This module ships the decision logic, the `AcceptStaleOverride` value type,
the override-file read/consume primitives, and the most-recent-tail-check
audit query. It does NOT wire the decision into the live dispatch hot path,
run the polling-wait state machine (`_polling.py`), or expose the
`accept-stale` CLI — those are P7-C10b (the wiring chunk). Mirrors the
loader-vs-wiring split shipped for the contract registry in P7-C04.

**Module name:** ADR-CS-005 names `_contracts.py` for this logic, but the
shipped orchestration modules carry no leading underscore (`tail_check.py` /
`baselines.py` / `contracts.py`); consumer-block is a distinct responsibility
from the registry loader, so it gets its own module. Same de-facto-convention
deviation recorded for `contracts.py` (P7-C04).

**Read vs consume (no silent allow).** `evaluate` is READ-ONLY — it reports
`PROCEED_STALE_OVERRIDE` when a valid override is present but does NOT consume
it. Consuming a single-use override is a side effect that is only correct when
the consumer actually proceeds, which is the live-flow (P7-C10b) decision.
`consume_override` is the separate destructive primitive the wiring chunk
calls at the proceed point. The override is the ONLY relaxation of the
fail-closed block; it is explicit, time-bounded (ADR-CS-004 / §5.1), and a
malformed override store is DENIED (kept blocked) with a loud stderr warning —
never silently granted.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import os
import sys
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gvm_hooks import _platform
from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks._paths import (
    SUPPORTED_SCHEMA_V1,
    UTF8_BOM,
    default_accept_stale_overrides_path,
    default_audit_path,
)
from gvm_hooks.audit.query import iter_records
from gvm_hooks.contracts import Contract, ContractRegistry

# Tail-check outcome literals — single-source from audit.outcomes.KNOWN_OUTCOMES
# (these four are registered there; do not paraphrase — §ADR-CS-006).
_TAIL_CHECK_PASS = "tail-check-pass"
_TAIL_CHECK_FAIL = "tail-check-fail"
_TERMINAL_TAIL_CHECK: frozenset[str] = frozenset({_TAIL_CHECK_PASS, _TAIL_CHECK_FAIL})

# Producer liveness signal — registered in audit.outcomes.KNOWN_OUTCOMES
# (ADR-CS-007); same local-literal convention as the tail-check outcomes above.
_PRODUCER_SESSION_STARTED = "producer-session-started"

# §5.1: override expires 24h after capture when no explicit expires_at is set.
_DEFAULT_OVERRIDE_TTL = timedelta(hours=24)

# Mirror registry._TOCTOU_RETRY_BUDGET: bound the re-stat/re-open loop in
# consume_override against a pathologically-rotating filesystem.
_TOCTOU_RETRY_BUDGET = 3

_OVERRIDE_FILE_MODE = 0o600


# --- value types (mirror Contract / AssertionResult: frozen + slotted) ----


@dataclasses.dataclass(frozen=True, slots=True)
class AcceptStaleOverride:
    """Single-use, time-bounded override marker (cross-skill-contracts §5.1)."""

    contract_name: str
    captured_at: str  # ISO-8601 UTC
    expires_at: str | None = None  # default: 24h after captured_at


@dataclasses.dataclass(frozen=True, slots=True)
class UpstreamOutcome:
    """The most-recent terminal tail-check result for one (producer, contract)."""

    outcome: str  # _TAIL_CHECK_PASS | _TAIL_CHECK_FAIL
    ts: str  # ISO-8601 UTC of the producing record ("" if the record omitted it)


class ContractOutcome(enum.Enum):
    """Per-contract consumer-block decision."""

    PROCEED_PASS = "proceed-pass"
    BLOCK_FAIL = "block-fail"
    PROCEED_STALE_OVERRIDE = "proceeding-with-stale-upstream"
    NOT_YET_RUN = "tail-check-not-yet-run"


@dataclasses.dataclass(frozen=True, slots=True)
class ContractDecision:
    """The decision for one contract the consumer depends on."""

    contract: Contract
    decision: ContractOutcome
    upstream: UpstreamOutcome | None


@dataclasses.dataclass(frozen=True, slots=True)
class ConsumerBlockDecision:
    """Aggregate consumer-block verdict across all of a consumer's contracts."""

    blocked: bool
    decisions: tuple[ContractDecision, ...]
    block_message: str | None  # populated for the first BLOCK_FAIL contract


# --- audit query ----------------------------------------------------------


def most_recent_tail_check_outcome(
    audit_path: Path, producer: str, contract_name: str
) -> UpstreamOutcome | None:
    """Most-recent `tail-check-pass`/`tail-check-fail` for (producer, contract).

    The producer (`tail_check.py`) writes its tail-check record with
    `rule_name = None` ("tail-checks are not rules") and carries the
    contract-linkage name in `context.tail_check_name` — NOT in the top-level
    `rule_name` field. So the linkage is `skill_id == producer` (filtered by
    `iter_records`) AND `context.tail_check_name == contract_name` (matched
    here, because the name is nested in `context` and `iter_records` filters
    only top-level fields). Keeping only the two terminal outcomes, return the
    LAST match (records yield in append/chronological order). Returns None when
    no terminal tail-check record exists yet (first-run tolerance — §4.2).

    `Contract.name` cross-references `[[tail_check]].name` per §5.3, so the
    contract name IS the producer's `tail_check_name`.

    `acquire_lock=True` (observability DR6-C11): a dispatch-path read holds a
    shared lock for the scan so a poll mid-rotation cannot observe zero records
    and wrongly conclude first-run against an artefact that has prior records.
    """
    latest: UpstreamOutcome | None = None
    for record in iter_records(audit_path, acquire_lock=True, skill_id=producer):
        outcome = record.get("outcome")
        if outcome not in _TERMINAL_TAIL_CHECK:
            continue
        context = record.get("context")
        name = context.get("tail_check_name") if isinstance(context, dict) else None
        if name != contract_name:
            continue
        ts = record.get("ts")
        latest = UpstreamOutcome(outcome=outcome, ts=ts if isinstance(ts, str) else "")
    return latest


def producer_session_started_present(audit_path: Path, producer: str) -> bool:
    """True iff `producer` has emitted a `producer-session-started` record.

    The consumer-side half of GE-36 / ADR-CS-007: while the polling-wait sees no
    terminal tail-check yet, the presence of ANY `producer-session-started`
    record for `producer` means that producer is mid-session (busy) rather than
    absent, so the consumer extends its deadline once (ADR-CS-007 decision 5).

    **Why a plain presence test is the correct busy classification.** Within the
    no-terminal polling context this is called from, a `producer-session-started`
    record that were *older* than a terminal tail-check is moot: a terminal
    record would already have returned `PollOutcome.TERMINAL` and the wait would
    not be polling. So "any session-started record exists for this producer" is
    exactly "the producer started a session and has not yet written a terminal
    tail-check" — busy. The append-order ordering of ADR-CS-007 decision 5 is
    satisfied implicitly by the caller's TERMINAL short-circuit, not by a
    timestamp comparison here (GE-N2 determinism: no wall-clock compare).

    Mirrors `most_recent_tail_check_outcome`: `iter_records` filters top-level
    `skill_id == producer`; we match `outcome == producer-session-started` here.
    `acquire_lock=True` for the same DR6-C11 reason — a poll mid-rotation must
    not observe zero records and misclassify a busy producer as absent.
    """
    for record in iter_records(audit_path, acquire_lock=True, skill_id=producer):
        if record.get("outcome") == _PRODUCER_SESSION_STARTED:
            return True
    return False


# --- override store (read is atomic-rename-safe → no lock; consume → LOCK_EX) -


def _now_utc(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(timezone.utc)


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        # Accept the audit `...Z` form as well as explicit offsets.
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _override_expiry(override: AcceptStaleOverride) -> datetime | None:
    """The effective expiry instant, or None when it cannot be determined.

    None means "no finite expiry could be computed" — treated by callers as a
    DENY (not a permanent allow), closing the DR6-C13 silent-permanent-allow
    hole even for a malformed timestamp.
    """
    if override.expires_at is not None:
        return _parse_iso(override.expires_at)
    captured = _parse_iso(override.captured_at)
    return captured + _DEFAULT_OVERRIDE_TTL if captured is not None else None


def _strip_bom(raw: bytes) -> bytes:
    return raw[len(UTF8_BOM) :] if raw.startswith(UTF8_BOM) else raw


def _parse_override_doc(raw: bytes, path: Path) -> tuple[AcceptStaleOverride, ...]:
    """Parse the override-store bytes into validated overrides.

    Fail-safe: any malformed shape (bad JSON, wrong envelope, malformed entry)
    emits a stderr warning and yields the well-formed entries only — a corrupt
    store NEVER grants an override (it can only fail to find one, which keeps
    the consumer blocked). McConnell barricade + the no-silent-allows posture.
    """
    try:
        doc = json.loads(_strip_bom(raw).decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        sys.stderr.write(
            f"gvm-hooks: accept-stale override store {path} is not valid JSON "
            f"({exc}); ignoring all overrides (block stands)\n"
        )
        return ()

    if not isinstance(doc, dict) or not isinstance(doc.get("overrides"), list):
        sys.stderr.write(
            f"gvm-hooks: accept-stale override store {path} has no 'overrides' "
            f"array; ignoring (block stands)\n"
        )
        return ()

    # M-1: guard schema_version like the registry/config/manifest stores. A
    # future v2 file must not be silently parsed as v1. `bool` is excluded
    # (True == 1) so `schema_version = true` is rejected, not read as v1.
    schema_version = doc.get("schema_version")
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version != SUPPORTED_SCHEMA_V1
    ):
        sys.stderr.write(
            f"gvm-hooks: accept-stale override store {path} has unsupported "
            f"schema_version {schema_version!r} (expected {SUPPORTED_SCHEMA_V1}); "
            f"ignoring (block stands)\n"
        )
        return ()

    parsed: list[AcceptStaleOverride] = []
    for entry in doc["overrides"]:
        if not isinstance(entry, dict):
            sys.stderr.write(
                f"gvm-hooks: accept-stale override store {path} has a non-object "
                f"entry; skipping it\n"
            )
            continue
        name = entry.get("contract_name")
        captured = entry.get("captured_at")
        expires = entry.get("expires_at")
        if (
            not isinstance(name, str)
            or name == ""
            or not isinstance(captured, str)
            or (expires is not None and not isinstance(expires, str))
        ):
            sys.stderr.write(
                f"gvm-hooks: accept-stale override store {path} has a malformed "
                f"entry {entry!r}; skipping it\n"
            )
            continue
        parsed.append(AcceptStaleOverride(name, captured, expires))
    return tuple(parsed)


def load_overrides(path: Path) -> tuple[AcceptStaleOverride, ...]:
    """Read the override store. Absent file → empty; malformed → empty + warn.

    No lock: the consume cycle commits via atomic rename, so a read observes
    either the pre- or post-consume file in full, never a torn write
    (ADR-CS-004 lock-free existence-check rationale).
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return ()
    except OSError as exc:
        sys.stderr.write(
            f"gvm-hooks: cannot read accept-stale override store {path} ({exc}); "
            f"ignoring (block stands)\n"
        )
        return ()
    return _parse_override_doc(raw, path)


def find_override(
    overrides: Iterable[AcceptStaleOverride],
    contract_name: str,
    *,
    now: datetime | None = None,
) -> AcceptStaleOverride | None:
    """First live (non-expired) override for `contract_name`, or None.

    An override whose effective expiry is at/before `now` is treated as absent
    (auto-purge — §5.1). An override whose expiry cannot be computed is DENIED
    with a warning rather than granted permanently (DR6-C13)."""
    moment = _now_utc(now)
    for override in overrides:
        if override.contract_name != contract_name:
            continue
        expiry = _override_expiry(override)
        if expiry is None:
            sys.stderr.write(
                f"gvm-hooks: accept-stale override for {contract_name!r} has no "
                f"computable expiry (captured_at={override.captured_at!r}, "
                f"expires_at={override.expires_at!r}); denying (block stands)\n"
            )
            continue
        if expiry <= moment:
            continue  # expired → absent
        return override
    return None


def _serialise_overrides(overrides: Iterable[AcceptStaleOverride]) -> bytes:
    payload = {
        "schema_version": SUPPORTED_SCHEMA_V1,  # M-B: single-source, not a literal
        "overrides": [
            {
                "contract_name": o.contract_name,
                "captured_at": o.captured_at,
                **({"expires_at": o.expires_at} if o.expires_at is not None else {}),
            }
            for o in overrides
        ],
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _add_override_sidecar(path: Path, override: AcceptStaleOverride) -> None:
    """Windows mutation-lock strategy for `add_override`.

    `msvcrt` locks are mandatory and `os.replace` fails on a path with
    any open handle, so the POSIX lock-the-store-fd + atomic-rename
    shape breaks on Windows. Lock the `<name>.lock` sidecar instead;
    the store itself stays handle-free during the replace, and the
    DR3-C16 re-stat loop is unnecessary (the lock target is never
    renamed). Same error contract as the POSIX flow: lock-timeout /
    filesystem failures propagate to the CLI.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with _platform.sidecar_exclusive_lock(path, mode=_OVERRIDE_FILE_MODE):
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raw = b""
        existing = _parse_override_doc(raw, path) if raw else ()
        atomic_write_bytes(
            path, _serialise_overrides((*existing, override)), mode=_OVERRIDE_FILE_MODE
        )


def _consume_override_sidecar(path: Path, contract_name: str) -> bool:
    """Windows mutation-lock strategy for `consume_override`.

    Mirrors the POSIX consume contract exactly: absent store → False
    (block stands, no side effects); lock-timeout / I/O error → stderr
    warning + False (fail-closed); single-use — only the first match is
    dropped. See `_add_override_sidecar` for why the sidecar exists.
    """
    if not path.exists():
        # Same silent-False shape as the POSIX FileNotFoundError branch —
        # an absent store must not create a sidecar or emit noise. A
        # concurrent add between this check and the lock is benign: the
        # override stays in the store for the NEXT consume (fail-closed).
        return False
    try:
        with _platform.sidecar_exclusive_lock(path, mode=_OVERRIDE_FILE_MODE):
            try:
                raw = path.read_bytes()
            except FileNotFoundError:
                return False
            overrides = _parse_override_doc(raw, path)

            remaining: list[AcceptStaleOverride] = []
            removed = False
            for override in overrides:
                if not removed and override.contract_name == contract_name:
                    removed = True  # single-use: drop only the first match
                    continue
                remaining.append(override)

            if removed:
                atomic_write_bytes(
                    path, _serialise_overrides(remaining), mode=_OVERRIDE_FILE_MODE
                )
            return removed
    except (TimeoutError, OSError) as exc:
        sys.stderr.write(
            f"gvm-hooks: could not consume accept-stale override for "
            f"{contract_name!r} from {path} ({exc}); not consumed (block stands)\n"
        )
        return False


def add_override(path: Path, override: AcceptStaleOverride) -> None:
    """Append `override` to the store under an exclusive lock (atomic rename).

    The WRITE counterpart of `consume_override` and the primitive the
    `accept-stale` CLI calls. Two platform strategies (R34 I-7): on
    Windows (`_platform.USE_SIDECAR_MUTATION_LOCK`) the whole cycle is
    delegated to `_add_override_sidecar` — sidecar lock, NO flock on the
    store fd, NO DR3-C16 re-stat (the lock target is never renamed).
    The rest of this docstring describes the POSIX flow only: same
    `flock(LOCK_EX) → read → append → atomic
    rename → unlock` cycle, with the re-stat-after-lock TOCTOU guard so a
    concurrent `add_override`/`consume_override` rename cannot make us
    append onto a stale (unlinked) inode and lose the other writer's update
    (DR3-C16 applied to the write side). Creates the store (mode 0o600) when
    absent — the operator is opting in by invoking the CLI.

    Single-use is preserved by appending (not de-duplicating): each marker
    grants exactly one `consume_override` proceed, so two `accept-stale`
    invocations for the same contract intentionally yield two markers.

    Raises `OSError`/`TimeoutError` on a lock-timeout or filesystem failure;
    the CLI surfaces it (no silent write loss — `feedback_no_silent_allows`).
    """
    if _platform.USE_SIDECAR_MUTATION_LOCK:
        _add_override_sidecar(path, override)
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, _OVERRIDE_FILE_MODE)
    locked = False
    try:
        _platform.acquire_exclusive_lock(fd)
        locked = True
        for _ in range(_TOCTOU_RETRY_BUDGET):
            try:
                disk_ino: int | None = path.stat().st_ino
            except FileNotFoundError:
                disk_ino = None
            if disk_ino is None or os.fstat(fd).st_ino == disk_ino:
                break  # our fd is the live inode (or a concurrent consume removed it)
            _platform.release_lock(fd)
            locked = False
            os.close(fd)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, _OVERRIDE_FILE_MODE)
            _platform.acquire_exclusive_lock(fd)
            locked = True
        else:
            raise OSError(
                f"accept-stale override store {path} inode kept changing after "
                f"{_TOCTOU_RETRY_BUDGET} retries; aborting add"
            )

        os.lseek(fd, 0, os.SEEK_SET)
        raw = b""
        while chunk := os.read(fd, 65536):
            raw += chunk
        existing = _parse_override_doc(raw, path) if raw else ()
        atomic_write_bytes(
            path, _serialise_overrides((*existing, override)), mode=_OVERRIDE_FILE_MODE
        )
    finally:
        if locked:
            try:
                _platform.release_lock(fd)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass


def consume_override(path: Path, contract_name: str) -> bool:
    """Remove the first override for `contract_name` under an exclusive lock.

    Returns True iff a matching override was found and removed (single-use —
    only the first match is dropped). Two platform strategies (R34 I-7):
    on Windows (`_platform.USE_SIDECAR_MUTATION_LOCK`) the cycle is
    delegated to `_consume_override_sidecar` — sidecar lock, no flock on
    the store fd, no DR3-C16 re-stat. The rest of this docstring
    describes the POSIX flow only. The consume cycle is ADR-CS-004's
    `flock(LOCK_EX) → read → filter → atomic rename → unlock`. After acquiring
    the lock, re-stat the fd against the on-disk inode (bounded retry) so a
    concurrent consumer's rename cannot leave us mutating a stale (unlinked)
    inode — the registry's DR3-C16 TOCTOU defence applied to the override
    store. A malformed store yields no matches → returns False (block stands);
    a lock-timeout or I/O error likewise denies the consume.
    """
    if _platform.USE_SIDECAR_MUTATION_LOCK:
        return _consume_override_sidecar(path, contract_name)

    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError as exc:
        sys.stderr.write(
            f"gvm-hooks: cannot open accept-stale override store {path} to "
            f"consume {contract_name!r} ({exc}); not consumed\n"
        )
        return False

    # `locked` tracks whether the CURRENT fd holds the exclusive lock, so the
    # inner finally never releases an unacquired fd (R12-5; the Windows
    # msvcrt.locking reject case). It is set True only AFTER a successful
    # acquire and reset to False immediately before each release/re-open.
    locked = False
    try:
        _platform.acquire_exclusive_lock(fd)
        locked = True
        try:
            for _ in range(_TOCTOU_RETRY_BUDGET):
                try:
                    disk_ino: int | None = path.stat().st_ino
                except FileNotFoundError:
                    disk_ino = None
                if disk_ino is None or os.fstat(fd).st_ino == disk_ino:
                    break  # our fd is the live inode (or file is gone)
                # A concurrent consume renamed a new file in: re-open + re-lock.
                _platform.release_lock(fd)
                locked = False
                os.close(fd)
                fd = os.open(path, os.O_RDONLY)
                _platform.acquire_exclusive_lock(fd)
                locked = True
            else:
                # Budget exhausted with the fd still on a stale (orphaned)
                # inode (I-1): mutating now would write WITHOUT holding the
                # lock on the live file, so two racing consumers could both
                # consume the same single-use override. Fail-closed — abort
                # the consume (the outer except returns False; block stands).
                raise OSError(
                    f"accept-stale override store {path} inode kept changing "
                    f"after {_TOCTOU_RETRY_BUDGET} retries; aborting consume"
                )

            os.lseek(fd, 0, os.SEEK_SET)
            raw = b""
            while chunk := os.read(fd, 65536):
                raw += chunk
            overrides = _parse_override_doc(raw, path)

            remaining: list[AcceptStaleOverride] = []
            removed = False
            for override in overrides:
                if not removed and override.contract_name == contract_name:
                    removed = True  # single-use: drop only the first match
                    continue
                remaining.append(override)

            if removed:
                atomic_write_bytes(
                    path, _serialise_overrides(remaining), mode=_OVERRIDE_FILE_MODE
                )
            return removed
        finally:
            if locked:
                _platform.release_lock(fd)
    except (TimeoutError, OSError) as exc:
        sys.stderr.write(
            f"gvm-hooks: could not consume accept-stale override for "
            f"{contract_name!r} from {path} ({exc}); not consumed (block stands)\n"
        )
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass  # already closed in the re-open path, or never reassigned


# --- decision -------------------------------------------------------------


def _block_message(contract: Contract, upstream: UpstreamOutcome) -> str:
    # I-2: render the consumers as a comma-joined name list, not the tuple
    # repr — the ADR-CS-004 stderr names the consuming skill(s) for the
    # operator, not a Python literal.
    consumers = ", ".join(contract.consumers)
    return (
        f"gvm-hooks: cannot run skill {consumers} — upstream skill "
        f"{contract.producer} last produced artefact {contract.artefact} with a "
        f"failing tail-check ({contract.name}) at {upstream.ts}. "
        f"Either re-run {contract.producer} until tail-check passes, or override "
        f"with: python -m gvm_hooks accept-stale {contract.name}"
    )


def _unexpected_outcome_message(contract: Contract, upstream: UpstreamOutcome) -> str:
    consumers = ", ".join(contract.consumers)
    return (
        f"gvm-hooks: cannot run skill {consumers} — upstream skill "
        f"{contract.producer} reported an unrecognised tail-check outcome "
        f"{upstream.outcome!r} for contract {contract.name} at {upstream.ts}; "
        f"blocking fail-closed (unexpected upstream state)."
    )


def decide(
    contracts: Iterable[Contract],
    *,
    outcomes: dict[str, UpstreamOutcome | None],
    override_present: dict[str, bool],
) -> ConsumerBlockDecision:
    """Pure consumer-block decision over a consumer's contracts.

    For each contract: a failing upstream blocks UNLESS an override is present
    (→ PROCEED_STALE_OVERRIDE); a passing upstream proceeds; an absent record
    proceeds under first-run tolerance (NOT_YET_RUN). The consumer is blocked
    iff ANY contract is fail-without-override; `block_message` is the
    ADR-CS-004 stderr text for the first such contract.

    Pure: all I/O (audit query, override read) is resolved by the caller and
    passed in via `outcomes` / `override_present`.
    """
    decisions: list[ContractDecision] = []
    block_message: str | None = None

    for contract in contracts:
        upstream = outcomes.get(contract.name)
        if upstream is None:
            # Genuinely no terminal tail-check record yet → first-run tolerance.
            outcome = ContractOutcome.NOT_YET_RUN
        elif upstream.outcome == _TAIL_CHECK_PASS:
            outcome = ContractOutcome.PROCEED_PASS
        elif upstream.outcome == _TAIL_CHECK_FAIL:
            if override_present.get(contract.name, False):
                outcome = ContractOutcome.PROCEED_STALE_OVERRIDE
            else:
                outcome = ContractOutcome.BLOCK_FAIL
                if block_message is None:
                    block_message = _block_message(contract, upstream)
        else:
            # I-3: an UpstreamOutcome carrying neither terminal value is an
            # unexpected boundary input. Fail-closed BLOCK — never let an
            # unrecognised upstream state map to PROCEED (McConnell barricade).
            # No override path here (unlike tail-check-fail): an unrecognised
            # outcome is a code/schema error, not a known-failed tail-check, so
            # an `accept-stale` override must not relax it (M-D).
            outcome = ContractOutcome.BLOCK_FAIL
            if block_message is None:
                block_message = _unexpected_outcome_message(contract, upstream)
        decisions.append(ContractDecision(contract, outcome, upstream))

    # M-A: derive `blocked` from the decisions, not from the side-channel
    # `block_message` accumulator — a future BLOCK_FAIL branch that forgets to
    # set the message must still register as blocked.
    blocked = any(d.decision is ContractOutcome.BLOCK_FAIL for d in decisions)
    return ConsumerBlockDecision(
        blocked=blocked, decisions=tuple(decisions), block_message=block_message
    )


def evaluate(
    registry: ContractRegistry,
    *,
    consumer: str,
    audit_path: Path | None = None,
    override_path: Path | None = None,
    now: datetime | None = None,
) -> ConsumerBlockDecision:
    """Read-only consumer-block evaluation for `consumer` against the registry.

    Resolves the consumer's contracts, queries the most-recent upstream
    tail-check outcome for each, checks (does NOT consume) the override store,
    and returns the aggregate decision. Consuming a `PROCEED_STALE_OVERRIDE`
    marker is the wiring chunk's job (P7-C10b) at the actual proceed point —
    keeping `evaluate` free of side effects means a re-read never accidentally
    spends an override.

    `audit_path` / `override_path` default to the canonical GVM-home locations
    (env-overridable via `_paths`) when not supplied; tests pass explicit paths.
    """
    if audit_path is None:
        audit_path = default_audit_path()
    if override_path is None:
        override_path = default_accept_stale_overrides_path()

    contracts = registry.for_consumer(consumer)
    if not contracts:
        return ConsumerBlockDecision(blocked=False, decisions=(), block_message=None)

    overrides = load_overrides(override_path)
    outcomes: dict[str, UpstreamOutcome | None] = {}
    override_present: dict[str, bool] = {}
    for contract in contracts:
        outcomes[contract.name] = most_recent_tail_check_outcome(
            audit_path, contract.producer, contract.name
        )
        override_present[contract.name] = (
            find_override(overrides, contract.name, now=now) is not None
        )

    return decide(contracts, outcomes=outcomes, override_present=override_present)
