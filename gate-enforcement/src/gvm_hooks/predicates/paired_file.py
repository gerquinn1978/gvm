"""`paired-file` built-in predicate (rule-authoring §4.6, ADR-RA-005).

Asserts that every Write whose path ends in `primary_suffix` is
followed within `within_next_n_writes` subsequent Write events on the
same session by a Write to the same path **stem** but ending in
`pair_suffix`.

Stateless per fire (ADR-RT-001). The audit log IS the scoreboard: the
predicate consults `audit.query.iter_records` for prior records and
walks them deterministically. No in-process state crosses fires.

Pass semantics (mirroring `tool_sequence` per Brooks — conceptual
integrity):

- `pass_kind="active"` when at least one primary-suffix anchor exists
  AND each one's window contains the matching pair-suffix Write.
- `pass_kind="vacuous"` when NO primary-suffix anchor exists in the
  session — the rule trivially holds. Downstream observability
  partitions vacuous-pass from active-pass (GE-25).
- `passed=False` on the FIRST primary-suffix anchor whose window
  lacks the matching pair. Brooks: one named site is more diagnostic
  than a cumulative count.

Window semantics — design call. The window is counted in **Write
records only**, NOT in all session records. The spec phrasing is
"within N subsequent Writes"; counting `Read`/`Bash` records against
the window would make the rule trivially failable for read-heavy
sessions. Non-Write records are filtered out before window slicing.

Stem extraction uses literal string suffix arithmetic
(`path[:-len(primary_suffix)] + pair_suffix`), NOT
`pathlib.Path.with_suffix` — `with_suffix` mishandles double-extension
paths and is inconsistent with the literal "replace the trailing
primary_suffix with pair_suffix" semantic the spec implies. A file
named `requirements.md.html` has stem `requirements.md` (not
`requirements`), so the expected companion for a `.md`/`.html` pair
rule is `requirements.md.html` (no change) — caught by the realistic-
fixture test variant.

Per ADR-RA-006 + ADR-CC-006 + ADR-RT-015: input validation is
schema-derived. The module-level ``SCHEMA`` constant declares the
accepted keys + per-axis + cross-axis constraints;
``_shared.validate_config`` and ``_shared.reguard`` both derive from
the same axis tuple, so ADR-CC-006 contract symmetry between
manifest-load rejection and evaluate-time defensive re-guard holds by
construction (Fowler: refactor away the need for the discipline check).
The `must-differ` cross-axis ensures `primary_suffix` and `pair_suffix`
are pairwise-distinct (degenerate self-pair rejection).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.audit import query as _audit_query
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, CrossAxis, PredicateSchema


#: Declarative config-validation contract (ADR-RT-015). Ten per-field axes
#: plus one cross-axis. Each maps to exactly one ConfigError-raising site
#: in both validate_config and evaluate's defensive re-guard.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type="paired-file",
    required_keys=frozenset(
        {"primary_path_arg", "primary_suffix", "pair_suffix", "within_next_n_writes"}
    ),
    # `primary_arg_glob` is canonical (ADR-PG-004); `primary_path_glob` is the
    # deprecated alias, kept in accepted_keys for the deprecation window so the
    # unknown-key gate does not reject it. The manifest loader normalises the
    # alias to the canonical key (and warns) AFTER validate_config; the
    # at-most-one-of cross-axis below rejects supplying both.
    optional_keys=frozenset({"primary_arg_glob", "primary_path_glob"}),
    axes=(
        Axis(field_name="primary_path_arg", constraint_kind="required", sub_key=None),
        Axis(
            field_name="primary_path_arg",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(field_name="primary_suffix", constraint_kind="required", sub_key=None),
        Axis(
            field_name="primary_suffix",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="primary_suffix",
            constraint_kind="prefix",
            sub_key=None,
            prefix=".",
        ),
        Axis(field_name="pair_suffix", constraint_kind="required", sub_key=None),
        Axis(
            field_name="pair_suffix",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="pair_suffix",
            constraint_kind="prefix",
            sub_key=None,
            prefix=".",
        ),
        Axis(
            field_name="within_next_n_writes",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="within_next_n_writes",
            constraint_kind="int-positive",
            sub_key=None,
        ),
        # Optional `arg-match` glob filter (canonical `primary_arg_glob`;
        # the `arg` segment names the match mode per ADR-PG-004). Without it
        # the predicate matches any path ending in primary_suffix (legacy
        # behaviour); with it, the path must also match the glob (AND, not
        # OR). Matched against the RAW file_path arg (typically absolute);
        # since P42-C01 the match is RELATIVE-TOLERANT and segment-anchored
        # (ADR-PG-003, via `_shared.arg_match`): a bare `specs/*.md` matches
        # an absolute `/…/specs/x.md` at the `/specs/` boundary, so the
        # P4-C06b "silently dead" trap is gone and a leading `*/` is no
        # longer required.
        Axis(
            field_name="primary_arg_glob",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        # Deprecated alias `primary_path_glob` (ADR-PG-004) — shape-validated
        # during the window so an empty/malformed alias value is rejected at
        # load BEFORE the loader normalises it to the canonical key.
        Axis(
            field_name="primary_path_glob",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
    ),
    cross_axes=(
        CrossAxis(
            field_names=("primary_suffix", "pair_suffix"),
            kind="must-differ",
            id="primary_suffix vs pair_suffix",
        ),
        # Deprecation guard (ADR-PG-004): the canonical key and its deprecated
        # alias are mutually exclusive (supplying both is ambiguous intent),
        # but EITHER may be absent (the glob filter is optional). `at-most-one-of`,
        # NOT `xor-one-of` — zero-present is legal. Declared in the schema so
        # `reguard` mirrors it at evaluate time (no fail-open). See the
        # spec-wording deviation recorded in build/handovers/P42-C02.md.
        CrossAxis(
            field_names=("primary_arg_glob", "primary_path_glob"),
            kind="at-most-one-of",
            id="primary_arg_glob vs primary_path_glob (deprecated alias)",
        ),
    ),
)

#: Deprecated config-key aliases (ADR-PG-004), consumed by the manifest loader
#: (`manifest._validate_predicate`): each deprecated key is normalised to its
#: canonical name after validate_config, with a stderr deprecation warning.
DEPRECATED_KEYS: Mapping[str, str] = MappingProxyType(
    {"primary_path_glob": "primary_arg_glob"}
)


_WRITE_EVENT = "PreToolUse:Write"


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive re-guard — raises ConfigError on missing required keys
    # AND on any axis-level / cross-axis violation, even when a caller
    # bypassed validate_config (ADR-CC-006 contract symmetry, encoded
    # mechanically via _shared.reguard + SCHEMA per ADR-RT-015).
    _shared.reguard(config, schema=SCHEMA)
    # Fail closed if a deprecated alias key reaches evaluate (ADR-PG-004):
    # the loader normalises it to the canonical key, so its presence here
    # means the loader was bypassed — silently reading only the canonical key
    # would drop the glob filter without warning (ASR-1 forbids silent-dead).
    _shared.reject_deprecated_keys(
        config, DEPRECATED_KEYS, predicate_type=SCHEMA.predicate_type
    )

    primary_path_arg: str = config["primary_path_arg"]
    primary_suffix: str = config["primary_suffix"]
    pair_suffix: str = config["pair_suffix"]
    window: int = config["within_next_n_writes"]
    # Parse the optional arg-match glob once into a typed descriptor
    # (ADR-PG-002, parse-don't-validate). Reads only the CANONICAL key
    # (`primary_arg_glob`) — the loader has already normalised the deprecated
    # `primary_path_glob` alias to it (ADR-PG-004), so evaluate knows one
    # contract (Brooks). Empty patterns ⇒ no filter (legacy behaviour: every
    # primary_suffix write is an anchor).
    glob_descriptor = _shared.arg_match_descriptor(config.get("primary_arg_glob"))

    # Materialise session records and tag each Write with its original
    # session-record index (Brooks — diagnostics name positions a human
    # auditor can locate in the audit log; a position in a filtered-list
    # is non-diagnostic). The window is counted in Writes (per the spec's
    # "within N subsequent Writes" language) so the loop walks the filtered
    # Write list, but reports the ORIGINAL session-record index for the
    # unsatisfied anchor.
    # acquire_lock=False per the runtime's sequencing inside the writer's
    # already-held lock window (mirrors tool_sequence + citation_extraction).
    indexed_writes: list[tuple[int, dict[str, Any]]] = [
        (i, rec)
        for i, rec in enumerate(
            _audit_query.iter_records(
                event.audit_path,
                session_id=event.session_id,
                acquire_lock=False,
            )
        )
        if rec.get("event") == _WRITE_EVENT
    ]

    anchors_seen = 0
    first_unsatisfied_session_idx: int | None = None
    first_unsatisfied_primary: str | None = None
    first_unsatisfied_expected_pair: str | None = None

    for write_position, (session_idx, rec) in enumerate(indexed_writes):
        primary_path = _extract_path(rec, primary_path_arg)
        if primary_path is None:
            continue
        if not primary_path.endswith(primary_suffix):
            continue
        # P4-C06b: optional path-scope filter. When configured, the path
        # must also match the glob to qualify as an anchor. Routed through
        # the shared `arg-match` matcher (ADR-PG-002/003): relative-tolerant
        # and segment-anchored, so a relative pattern matches an absolute
        # path at the directory boundary. `arg_match` uses
        # ``fnmatch.fnmatchcase`` internally — byte-exact and case-sensitive
        # on every platform. `glob_descriptor` is arg-match by construction
        # (built inline above by `arg_match_descriptor`); only `.patterns` is
        # passed, so no cross-mode descriptor can reach a resolver here (review
        # I-5, R30 — the fs-glob boundary is guarded in `_shared.fs_glob`).
        if glob_descriptor.patterns and not _shared.arg_match(
            primary_path, glob_descriptor.patterns
        ):
            continue

        anchors_seen += 1
        expected_pair = primary_path[: -len(primary_suffix)] + pair_suffix

        # Window is counted in Write records — slice from the Write list,
        # not from the unfiltered session-record stream.
        window_slice = [
            r
            for _, r in indexed_writes[write_position + 1 : write_position + 1 + window]
        ]
        if _window_contains_pair(window_slice, primary_path_arg, expected_pair):
            continue

        # Unsatisfied — record the first site and bail. Brooks: one
        # named site is more diagnostic than a cumulative count.
        first_unsatisfied_session_idx = session_idx
        first_unsatisfied_primary = primary_path
        first_unsatisfied_expected_pair = expected_pair
        break

    context: dict[str, Any] = {
        "primary_suffix": primary_suffix,
        "pair_suffix": pair_suffix,
        "within_next_n_writes": window,
        "anchors_seen": anchors_seen,
        "first_unsatisfied_session_record_index": first_unsatisfied_session_idx,
        "first_unsatisfied_primary_path": first_unsatisfied_primary,
        "first_unsatisfied_expected_pair": first_unsatisfied_expected_pair,
    }

    if first_unsatisfied_session_idx is not None:
        reason = (
            f"Write to {first_unsatisfied_primary!r} at session record index "
            f"{first_unsatisfied_session_idx} lacks companion "
            f"{first_unsatisfied_expected_pair!r} within {window} subsequent Writes"
        )
        return PredicateResult(passed=False, reason=reason, context=context)

    if anchors_seen == 0:
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="vacuous"
        )

    return PredicateResult(passed=True, reason="", context=context)


def validate_config(config: Mapping[str, Any]) -> None:
    # Schema-derived validation — every rejection axis (per-field and
    # cross-field) declared on SCHEMA above. ADR-CC-006 symmetry with
    # evaluate's reguard path holds by construction.
    _shared.validate_config(config, schema=SCHEMA)


# --- Helpers ---------------------------------------------------------


def _extract_path(record: Mapping[str, Any], path_arg: str) -> str | None:
    """Return the string-valued path from record.context.args[path_arg],
    or None if the record lacks a usable args mapping (Read events have
    no file_path — silently skipped, not an error).
    """
    context = record.get("context")
    if not isinstance(context, Mapping):
        return None
    args = context.get("args")
    if not isinstance(args, Mapping):
        return None
    value = args.get(path_arg)
    if isinstance(value, str):
        return value
    return None


def _window_contains_pair(
    records: list[dict[str, Any]],
    path_arg: str,
    expected_pair: str,
) -> bool:
    """True iff any record in the window has args[path_arg] == expected_pair.

    Comparison is byte-exact (case-sensitive). Authors who need
    case-insensitive matching configure the host-adapter level, not the
    predicate level — the predicate matches what the audit log records.
    """
    for rec in records:
        if _extract_path(rec, path_arg) == expected_pair:
            return True
    return False
