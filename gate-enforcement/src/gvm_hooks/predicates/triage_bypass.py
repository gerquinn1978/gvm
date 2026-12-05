"""`triage-bypass` built-in predicate (rule-authoring §4.10, P4-C08).

Enforces shared rule 28 — Review Finding Triage Is User-Owned.

When a Write (or Edit / MultiEdit) introduces content matching
``finding_marker_regex`` into a file, the predicate asserts that
between that record and any subsequent Write introducing content
matching ``disposition_marker_regex``, an ``AskUserQuestion`` tool
call occurred in the same session. A disposition that follows a
finding without intervening user triage fails the predicate.

Stateless per fire (ADR-RT-001). The audit log IS the scoreboard.

Pass semantics:
  - ``pass_kind="vacuous"`` — ``require_ask_user_question_between=False``
    (the rule author has explicitly disabled the gate) OR no
    finding-marker write was observed in the session.
  - ``pass_kind="active"`` — at least one finding-marker write was
    observed AND no improper disposition (i.e. either no disposition
    yet, or every disposition was preceded by an AUQ).
  - ``passed=False`` — a disposition write followed a finding write
    without an intervening ``AskUserQuestion`` record. The reason
    names the session-record indices of the finding and disposition.

Finding-takes-precedence rule: when a SINGLE write record matches both
the finding and the disposition marker, it is classified only as a
finding (it opens a fresh triage requirement) and the disposition check
is skipped for that record. The disposition must arrive in a LATER
record, after an intervening ``AskUserQuestion`` — a combined record
cannot self-satisfy the triage gate (fail-closed, Anderson).

Per ADR-RA-006 + ADR-CC-006 + ADR-RT-015: input validation is
schema-derived. The module-level ``SCHEMA`` declares the accepted
keys + per-axis constraints; ``_shared.validate_config`` and
``_shared.reguard`` derive from the same axis tuple, so the
ADR-CC-006 symmetry between manifest-load rejection and evaluate-
time defensive re-guard holds by construction.

Imperative remainders (mirrors ``content_shape`` / ``artefact_existence``):
  - ``require_ask_user_question_between`` must be ``bool`` (the schema
    only enforces presence; the type check stays imperative because
    the existing ``_ConstraintKind`` set has no ``"bool"`` kind).
  - ``finding_marker_regex`` and ``disposition_marker_regex`` must
    compile (``re.compile``). The existing ``"regex"`` constraint
    kind requires a sub-key (it lives inside a match-block); top-
    level regex strings stay imperative — same pattern as
    ``content_shape.must_match_regex``.

Realistic-fixture tolerance (TDD-3, parsing domain): the content-
corpus extractor handles non-string args, deeply nested structures,
empty payloads, and Unicode without crashing. The corpus separator
is ``\\n`` (newline) — regex ``.`` does not span newlines by default,
so adjacent args fields don't produce cross-field false-positive
matches; authors who want cross-field matching use explicit
``[\\s\\S]*`` patterns or the ``re.DOTALL`` flag inline.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.audit import query as _audit_query
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, CrossAxis, PredicateSchema


_PREDICATE_TYPE = "triage-bypass"


#: Event strings for Write-class tool calls whose payloads are scanned
#: for finding / disposition markers. Pre-tool events only — the gate
#: must fire BEFORE the side-effect, not after.
_WRITE_EVENTS: frozenset[str] = frozenset(
    {
        "PreToolUse:Write",
        "PreToolUse:Edit",
        "PreToolUse:MultiEdit",
    }
)


#: Event string for the AskUserQuestion gate. AUQ is open-set per the
#: host adapter (P7-C01); the event string is the canonical
#: ``PreToolUse:<tool_name>`` form (ADR-RT-003).
_AUQ_EVENT: str = "PreToolUse:AskUserQuestion"


#: Newline separator joining string values in the content corpus.
#: Authors regex-match against the joined corpus; default ``.`` does
#: NOT match ``\n``, so adjacent fields don't produce cross-field
#: false-positive matches unless the author opts into ``[\s\S]*`` or
#: the inline ``(?s)`` DOTALL flag.
_CORPUS_SEPARATOR: str = "\n"


#: Declarative config-validation contract (ADR-RT-015). Five axes:
#: three required-key presence axes + two non-empty-string axes on
#: the regex fields. ADR-CC-006 symmetry between validate_config and
#: evaluate's reguard holds by construction.
#: Default proximity window (in characters) when
#: ``finding_marker_proximity_regex`` is set but ``proximity_window_chars``
#: is omitted. See rule-authoring.md §4.10 (P4-C08b refinement).
_DEFAULT_PROXIMITY_WINDOW_CHARS: int = 200


SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type=_PREDICATE_TYPE,
    required_keys=frozenset(
        {
            "finding_marker_regex",
            "disposition_marker_regex",
            "require_ask_user_question_between",
        }
    ),
    # P4-C08b refinement: three OPTIONAL fields that tighten the scope
    # of the finding-marker scan. All default to permissive (no
    # filtering) so existing P4-C08-era manifests behave identically.
    # `arg_path_denylist` is the canonical denylist key (ADR-PG-004; the
    # `arg` segment names the match mode); `path_denylist` is its deprecated
    # alias, kept in accepted_keys for the deprecation window so the
    # unknown-key gate does not reject it. The loader normalises the alias to
    # the canonical key (and warns) after validate_config; the at-most-one-of
    # cross-axis rejects supplying both.
    optional_keys=frozenset(
        {
            "arg_path_denylist",
            "path_denylist",
            "finding_marker_proximity_regex",
            "proximity_window_chars",
        }
    ),
    axes=(
        Axis(
            field_name="finding_marker_regex",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="finding_marker_regex",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="disposition_marker_regex",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="disposition_marker_regex",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="require_ask_user_question_between",
            constraint_kind="required",
            sub_key=None,
        ),
    ),
    cross_axes=(
        # Deprecation guard (ADR-PG-004): the canonical denylist key and its
        # deprecated alias are mutually exclusive (both = ambiguous intent),
        # but EITHER may be absent (the denylist is optional — P4-C08b default
        # is permissive). `at-most-one-of`, NOT `xor-one-of` — zero-present is
        # legal. Declared in the schema so `reguard` mirrors it at evaluate
        # time, closing the security-relevant evaluate-time fail-open the spec
        # warns about (ADR-PG-004 §3; triage-bypass is a security control,
        # Anderson). See the spec-wording deviation in build/handovers/P42-C02.md.
        CrossAxis(
            field_names=("arg_path_denylist", "path_denylist"),
            kind="at-most-one-of",
            id="arg_path_denylist vs path_denylist (deprecated alias)",
        ),
    ),
)

#: Deprecated config-key aliases (ADR-PG-004), consumed by the manifest loader
#: (`manifest._validate_predicate`): each deprecated key is normalised to its
#: canonical name after validate_config, with a stderr deprecation warning.
DEPRECATED_KEYS: Mapping[str, str] = MappingProxyType(
    {"path_denylist": "arg_path_denylist"}
)


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive re-guard — raises ConfigError on missing required keys
    # and shape violations, even when a caller bypassed validate_config
    # (ADR-CC-006 contract symmetry, encoded mechanically via
    # _shared.reguard + SCHEMA per ADR-RT-015).
    _shared.reguard(config, schema=SCHEMA)
    # Fail closed if a deprecated alias key reaches evaluate (ADR-PG-004): the
    # loader normalises it to the canonical key, so its presence here means
    # the loader was bypassed. triage-bypass is a SECURITY control — silently
    # reading only the canonical denylist key would disable the denylist and
    # count findings in denied paths (a fail-open; Anderson, ASR-1).
    _shared.reject_deprecated_keys(
        config, DEPRECATED_KEYS, predicate_type=_PREDICATE_TYPE
    )
    _check_imperative_remainders(config)

    require_auq: bool = config["require_ask_user_question_between"]
    finding_re = re.compile(config["finding_marker_regex"])
    disposition_re = re.compile(config["disposition_marker_regex"])

    # P4-C08b: optional finding-marker scope filters. Both default to
    # permissive — no behavioural change for P4-C08-era manifests that
    # don't set these keys.
    # Parse the optional arg-match denylist once into a typed descriptor
    # (ADR-PG-002, parse-don't-validate) — same shared matcher as
    # paired-file. Reads only the CANONICAL key (`arg_path_denylist`); the
    # loader has already normalised the deprecated `path_denylist` alias to it
    # (ADR-PG-004), so evaluate knows one contract (Brooks). Consumed whole at
    # the call site (its .patterns). Empty patterns ⇒ no path is ever denied.
    # arg-match by construction (mode hardcoded by arg_match_descriptor);
    # only `.patterns` is consumed below, so no cross-mode descriptor reaches a
    # resolver (review I-5, R30 — fs-glob boundary guarded in _shared.fs_glob).
    denylist_descriptor = _shared.arg_match_descriptor(
        config.get("arg_path_denylist")
    )
    proximity_regex_raw = config.get("finding_marker_proximity_regex")
    proximity_re: re.Pattern[str] | None = (
        re.compile(proximity_regex_raw) if proximity_regex_raw else None
    )
    proximity_window: int = int(
        config.get("proximity_window_chars", _DEFAULT_PROXIMITY_WINDOW_CHARS)
    )

    if not require_auq:
        # Rule author has explicitly disabled the triage gate. The
        # rule is still loaded (so audit observability continues); the
        # predicate simply records a vacuous pass.
        return PredicateResult(
            passed=True,
            reason="",
            context={"require_ask_user_question_between": False},
            pass_kind="vacuous",
        )

    # iter_records is called without acquire_lock=True: the runtime
    # sequences predicate-eval inside the writer's already-held window
    # per ADR-RT-001 (mirrors session_presence + parallel_dispatch).
    records: list[dict[str, Any]] = list(
        _audit_query.iter_records(
            event.audit_path,
            session_id=event.session_id,
        )
    )

    last_finding_idx: int | None = None
    auq_seen_since_finding: bool = False
    findings_seen_total: int = 0
    dispositions_seen_total: int = 0

    for i, rec in enumerate(records):
        ev = rec.get("event")
        if ev == _AUQ_EVENT:
            if last_finding_idx is not None:
                auq_seen_since_finding = True
            continue
        if not isinstance(ev, str) or ev not in _WRITE_EVENTS:
            continue
        corpus = _extract_content_corpus(rec)
        if not corpus:
            continue
        # P4-C08b: arg_path_denylist filters ONLY the finding-marker scan
        # (not the disposition scan). A finding in a denied path is
        # documentation, not a review report being acted on; a
        # disposition in any path still completes a triage cycle when
        # paired with a real finding from elsewhere in the session.
        finding_path_denied = _shared.arg_match(
            _extract_artefact_path(rec), denylist_descriptor.patterns
        )
        if not finding_path_denied:
            finding_match = finding_re.search(corpus)
            if finding_match and _proximity_satisfied(
                corpus, finding_match, proximity_re, proximity_window
            ):
                last_finding_idx = i
                auq_seen_since_finding = False
                findings_seen_total += 1
                # Finding takes precedence: a record classified as a
                # finding is NOT simultaneously treated as a disposition
                # in the same record. So a single Write carrying both a
                # finding marker AND a disposition marker opens a fresh
                # triage requirement rather than self-satisfying it —
                # fail-closed (Anderson). A disposition must arrive in a
                # LATER record, after an intervening AskUserQuestion.
                continue
        if last_finding_idx is not None and disposition_re.search(corpus):
            dispositions_seen_total += 1
            if not auq_seen_since_finding:
                reason = (
                    f"triage bypass: disposition write at session record "
                    f"index {i} followed finding write at index "
                    f"{last_finding_idx} with no intervening "
                    f"AskUserQuestion record"
                )
                context: dict[str, Any] = {
                    "finding_record_index": last_finding_idx,
                    "disposition_record_index": i,
                    "findings_seen_total": findings_seen_total,
                    "dispositions_seen_total": dispositions_seen_total,
                    "session_records_scanned": len(records),
                }
                return PredicateResult(
                    passed=False, reason=reason, context=context
                )
            # Triage gate satisfied for this finding/disposition pair —
            # reset state so a subsequent finding-write starts a fresh
            # AUQ requirement (multi-cycle support).
            last_finding_idx = None
            auq_seen_since_finding = False

    context = {
        "findings_seen_total": findings_seen_total,
        "dispositions_seen_total": dispositions_seen_total,
        "session_records_scanned": len(records),
    }
    if findings_seen_total == 0:
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="vacuous"
        )
    return PredicateResult(
        passed=True, reason="", context=context, pass_kind="active"
    )


def validate_config(config: Mapping[str, Any]) -> None:
    # Schema-derived perimeter covers the five axes (presence +
    # non-empty-string on each regex + presence on the bool flag, plus
    # implicit unknown-key rejection in _shared.validate_config).
    _shared.validate_config(config, schema=SCHEMA)
    _check_imperative_remainders(config)


# --- Helpers ---------------------------------------------------------


def _check_imperative_remainders(config: Mapping[str, Any]) -> None:
    """Imperative checks not expressible in the current schema kinds.

    - ``require_ask_user_question_between`` must be ``bool`` (rejecting
      ``int`` — Python's ``isinstance(True, int)`` is True, so the
      explicit type check matters).
    - ``finding_marker_regex`` and ``disposition_marker_regex`` must
      compile via ``re.compile``.
    """
    require_auq = config["require_ask_user_question_between"]
    if not isinstance(require_auq, bool):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="require_ask_user_question_between",
            reason=(
                f"must be a bool; got {type(require_auq).__name__} "
                f"({require_auq!r})"
            ),
        )

    for field_name in ("finding_marker_regex", "disposition_marker_regex"):
        pattern: str = config[field_name]
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=field_name,
                reason=f"not a compilable regex: {exc}",
            ) from exc

    # P4-C08b: type checks for the three new optional fields. Same
    # imperative-remainder pattern as the bool/regex checks above
    # (mirrors content_shape.must_match_regex precedent). The denylist shape
    # is checked under BOTH the canonical key (`arg_path_denylist`) and its
    # deprecated alias (`path_denylist`, ADR-PG-004) — whichever is present.
    # The at-most-one-of cross-axis (run earlier in validate_config / reguard)
    # guarantees at most one is present, so an empty/malformed deprecated
    # value is still rejected at load BEFORE the loader normalises it.
    #
    # Two call paths reach this function (review I-7, R30): validate_config
    # (load time) and evaluate. At LOAD time the `path_denylist` branch is
    # live — the loader has not yet normalised the alias. At EVALUATE time it
    # is intentionally DEAD: `reject_deprecated_keys` runs first (above) and
    # raises on any deprecated key, so only `arg_path_denylist` can reach here.
    # The dual-key loop therefore matters only for the validate_config path;
    # this is by design, not an oversight — the security invariant (a
    # deprecated key never silently disables the denylist) is enforced by
    # reject_deprecated_keys, and the load-time shape check covers the alias.
    for denylist_key in ("arg_path_denylist", "path_denylist"):
        if denylist_key not in config:
            continue
        raw_denylist = config[denylist_key]
        if not isinstance(raw_denylist, (list, tuple)):
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=denylist_key,
                reason=(
                    f"must be a list of strings; got "
                    f"{type(raw_denylist).__name__} ({raw_denylist!r})"
                ),
            )
        for i, entry in enumerate(raw_denylist):
            if not isinstance(entry, str) or not entry:
                raise ConfigError(
                    predicate_type=_PREDICATE_TYPE,
                    field_name=denylist_key,
                    reason=(
                        f"entry at index {i} must be a non-empty string; "
                        f"got {type(entry).__name__} ({entry!r})"
                    ),
                )

    if "finding_marker_proximity_regex" in config:
        proximity_raw = config["finding_marker_proximity_regex"]
        if proximity_raw is not None:
            if not isinstance(proximity_raw, str) or not proximity_raw:
                raise ConfigError(
                    predicate_type=_PREDICATE_TYPE,
                    field_name="finding_marker_proximity_regex",
                    reason=(
                        f"must be a non-empty string or null; got "
                        f"{type(proximity_raw).__name__} ({proximity_raw!r})"
                    ),
                )
            try:
                re.compile(proximity_raw)
            except re.error as exc:
                raise ConfigError(
                    predicate_type=_PREDICATE_TYPE,
                    field_name="finding_marker_proximity_regex",
                    reason=f"not a compilable regex: {exc}",
                ) from exc

    if "proximity_window_chars" in config:
        window_raw = config["proximity_window_chars"]
        # bool is an int subclass in Python — exclude it explicitly so a
        # config of `proximity_window_chars = true` doesn't quietly become 1.
        if not isinstance(window_raw, int) or isinstance(window_raw, bool):
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name="proximity_window_chars",
                reason=(
                    f"must be a positive integer; got "
                    f"{type(window_raw).__name__} ({window_raw!r})"
                ),
            )
        if window_raw <= 0:
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name="proximity_window_chars",
                reason=(
                    f"must be a positive integer; got {window_raw}"
                ),
            )


def _extract_content_corpus(record: Mapping[str, Any]) -> str:
    """Walk record.context.args and join every string value into a
    single newline-separated corpus.

    The corpus is the search surface for both finding and disposition
    regexes. Joining is depth-first; non-string values (dicts, lists,
    ints, None) are descended-into-or-skipped, never coerced to
    ``str()`` — coercion would create false-positive matches against
    ``dict.__repr__`` artefacts.

    Realistic-fixture tolerance (TDD-3, parsing domain):
    - Unicode strings pass through unchanged (NFC / NFD / mixed forms).
    - Nested list/tuple values are walked recursively.
    - Missing context / args / non-mapping shapes return ``""``.
    """
    context = record.get("context")
    if not isinstance(context, Mapping):
        return ""
    args = context.get("args")
    if not isinstance(args, Mapping):
        return ""
    parts: list[str] = []
    _walk_strings(args, parts)
    return _CORPUS_SEPARATOR.join(parts) if parts else ""


def _extract_artefact_path(record: Mapping[str, Any]) -> str:
    """Return ``context.args.file_path`` as a POSIX-form string, or ``""``.

    Used by P4-C08b ``arg_path_denylist`` filtering. Backslashes are
    normalised to forward slashes so Windows-style paths (rare in this
    codebase but possible in audit fixtures) match the POSIX-form
    glob patterns authors write in the manifest.

    Returns ``""`` when the record lacks a string-valued ``file_path``
    — the caller treats this as "no path" (never matches a denylist
    entry), preserving backward compatibility for write events that
    don't carry a file_path.
    """
    context = record.get("context")
    if not isinstance(context, Mapping):
        return ""
    args = context.get("args")
    if not isinstance(args, Mapping):
        return ""
    file_path = args.get("file_path")
    if not isinstance(file_path, str) or not file_path:
        return ""
    return file_path.replace("\\", "/")


def _proximity_satisfied(
    corpus: str,
    finding_match: re.Match[str],
    proximity_re: re.Pattern[str] | None,
    window_chars: int,
) -> bool:
    """Return ``True`` if the proximity constraint is met (or unset).

    When ``proximity_re`` is ``None``, no constraint applies — always
    ``True`` (backward-compat default). When set, the proximity pattern
    must match within ``window_chars`` of the finding-marker match
    position (either direction).
    """
    if proximity_re is None:
        return True
    start, end = finding_match.span()
    window_start = max(0, start - window_chars)
    window_end = end + window_chars
    return proximity_re.search(corpus, window_start, window_end) is not None


def _walk_strings(value: Any, out: list[str]) -> None:
    """Depth-first walk; append every string-valued leaf to ``out``."""
    if isinstance(value, str):
        if value:
            out.append(value)
        return
    if isinstance(value, Mapping):
        for v in value.values():
            _walk_strings(v, out)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _walk_strings(item, out)
        return
    # int / float / bool / None / bytes — skip silently. bytes is
    # deliberately not decoded (encoding unknown); authors who need
    # to match on a bytes-shape arg should fix the host adapter to
    # decode it upstream.
