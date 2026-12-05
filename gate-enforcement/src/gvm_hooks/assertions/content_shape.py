"""`content-shape` tail-check assertion (cross-skill-contracts §5.1, §5.2).

Sibling to ``gvm_hooks.predicates.content_shape`` (Brooks conceptual
integrity — same four assertion kinds, same 1 MiB cap, same UTF-8 →
latin-1 fallback). The two are deliberately NOT a shared module because:

- The predicate carries three path-form keys (``path`` / ``path_glob`` /
  ``path_in_payload``) — the assertion's artefact comes from
  ``TailCheckSpec.artefact`` via the ``artefact`` kwarg.
- The predicate returns ``PredicateResult``; the assertion returns
  ``AssertionResult``.
- The predicate has ``on_missing_file`` semantics; the assertion treats
  missing-at-Stop as a fail.

Shared *logic* (regex / json / toml / latin-1 fallback) is internalised
per Hunt & Thomas DRY by re-implementing the small content-check branch
locally — extracting a cross-package shared helper is not warranted at
two sites.

Signature (cross-skill-contracts §5.2 + P7-C07 extension):

    evaluate(event, config, baseline_state, *, artefact: Path)
        -> AssertionResult

The keyword-only ``artefact`` is detected by ``_tail_check.run_all`` via
``inspect.signature`` and supplied by the dispatcher.  ``baseline_state``
is recorded in ``observed`` for audit diagnostics but does NOT gate the
assertion (content-shape is stateless — it measures the current file).

The signature extension is forward-noted at ``specs/forward-notes.md
§P7-C09`` and surfaced as a spec-amendment requirement for /gvm-tech-spec.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from gvm_hooks._types import AssertionResult, CanonicalEvent
from gvm_hooks.baselines import BaselineState
from gvm_hooks.errors import ConfigError


BASELINE_SHAPE: Literal["single"] = "single"

_PREDICATE_TYPE = "content-shape"  # error-field name; mirrors predicate naming

_CONTENT_READ_CAP_BYTES = 1024 * 1024  # 1 MiB — Stop-fire p95 budget

_ASSERTION_KEYS: frozenset[str] = frozenset(
    {
        "must_match_regex",
        "must_contain",
        "must_be_valid_json",
        "must_be_valid_toml",
    }
)

_STRING_ASSERTION_KEYS: frozenset[str] = frozenset(
    {"must_match_regex", "must_contain"}
)

_BOOL_ASSERTION_KEYS: frozenset[str] = frozenset(
    {"must_be_valid_json", "must_be_valid_toml"}
)

# Optional non-assertion keys. `skip_if_absent` (P7-C10c dogfood cleanup):
# opt-in conditional-on-existence — when True, a missing artefact PASSES
# (skip) instead of failing. For tail-checks whose intent is "WHEN <artefact>
# exists, assert ..." (e.g. output-md-author-attribution, which checks an
# artefact the session may legitimately not produce). Default-off preserves the
# existing missing-at-Stop = fail semantics for every other tail-check.
_OPTIONAL_KEYS: frozenset[str] = frozenset({"skip_if_absent"})


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
    baseline_state: BaselineState,
    *,
    artefact: Path,
) -> AssertionResult:
    # Defensive re-guard against callers bypassing validate_config.
    validate_config(config)

    assertion_key = next(k for k in _ASSERTION_KEYS if k in config)

    observed_common: dict[str, Any] = {
        "artefact": str(artefact),
        "assertion": assertion_key,
        "baseline_existed": baseline_state.existed,
        "baseline_line_count": baseline_state.line_count,
        "baseline_file_hash": baseline_state.file_hash,
    }

    if not artefact.exists():
        if config.get("skip_if_absent") is True:
            # Conditional-on-existence tail-check: the artefact legitimately may
            # not be produced this session → skip (pass) rather than fail.
            return AssertionResult(
                passed=True,
                reason=f"artefact absent; skipped (skip_if_absent): {artefact}",
                observed={**observed_common, "truncated": False, "skipped_absent": True},
            )
        return AssertionResult(
            passed=False,
            reason=f"artefact does not exist: {artefact}",
            observed={**observed_common, "truncated": False},
        )

    raw_bytes = artefact.read_bytes()
    truncated = len(raw_bytes) > _CONTENT_READ_CAP_BYTES
    content_bytes = raw_bytes[:_CONTENT_READ_CAP_BYTES]
    try:
        content = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        # Documented fallback (mirrors predicates/content_shape).
        content = content_bytes.decode("latin-1")

    passed, reason = _check_assertion(content, assertion_key, config)

    return AssertionResult(
        passed=passed,
        reason=reason,
        observed={**observed_common, "truncated": truncated},
    )


def validate_config(config: Mapping[str, Any]) -> None:
    """Raise ``ConfigError`` (ADR-CC-006) on malformed config.

    Schema (deliberately imperative — single-axis xor on the four
    assertion keys; no path-form to partition, no ``on_missing_file``):

    1. Reject unknown keys.
    2. Require exactly one of the four assertion keys.
    3. ``must_match_regex`` / ``must_contain``: non-empty string;
       regex compile-checks.
    4. ``must_be_valid_json`` / ``must_be_valid_toml``: ``True`` only
       (rejecting both ``False`` and non-bool).
    """
    if not isinstance(config, Mapping):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=None,
            reason=f"config must be a mapping; got {type(config).__name__}",
        )

    unknown = set(config) - _ASSERTION_KEYS - _OPTIONAL_KEYS
    if unknown:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=sorted(unknown)[0],
            reason=(
                f"unknown config key(s): {sorted(unknown)}. "
                f"content-shape assertion accepts only "
                f"{sorted(_ASSERTION_KEYS)} (plus optional "
                f"{sorted(_OPTIONAL_KEYS)}; no path-form keys — artefact is "
                "supplied by TailCheckSpec.artefact)"
            ),
        )

    # Optional `skip_if_absent`: bool only (reject non-bool, mirroring the
    # must_be_valid_* strictness — no truthy-string coercion).
    if "skip_if_absent" in config and not isinstance(config["skip_if_absent"], bool):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="skip_if_absent",
            reason=(
                f"skip_if_absent must be a boolean; got "
                f"{type(config['skip_if_absent']).__name__}"
            ),
        )

    # Sort so the error's field_name is deterministic across processes
    # (_ASSERTION_KEYS is a frozenset — iteration order is not stable).
    present = sorted(k for k in _ASSERTION_KEYS if k in config)
    if len(present) == 0:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=None,
            reason=(
                f"exactly one of {sorted(_ASSERTION_KEYS)} required; got none"
            ),
        )
    if len(present) > 1:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=present[1],
            reason=(
                f"exactly one of {sorted(_ASSERTION_KEYS)} required; "
                f"got {sorted(present)}"
            ),
        )

    key = present[0]
    value = config[key]

    if key in _STRING_ASSERTION_KEYS:
        if not isinstance(value, str) or value == "":
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=key,
                reason=f"must be a non-empty string; got {value!r}",
            )
        if key == "must_match_regex":
            try:
                re.compile(value)
            except re.error as exc:
                raise ConfigError(
                    predicate_type=_PREDICATE_TYPE,
                    field_name=key,
                    reason=f"not a compilable regex: {exc}",
                ) from exc
    else:
        # _BOOL_ASSERTION_KEYS: True-only.
        if not isinstance(value, bool):
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=key,
                reason=f"must be a bool; got {type(value).__name__}",
            )
        if value is False:
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=key,
                reason=(
                    "must be true (false is degenerate — to disable the "
                    "assertion, omit the key)"
                ),
            )


# --- helpers ---------------------------------------------------------


def _check_assertion(
    content: str, assertion_key: str, config: Mapping[str, Any]
) -> tuple[bool, str]:
    if assertion_key == "must_match_regex":
        pattern: str = config["must_match_regex"]
        if re.search(pattern, content) is not None:
            return True, ""
        return False, f"regex not found: {pattern!r}"

    if assertion_key == "must_contain":
        needle: str = config["must_contain"]
        if needle in content:
            return True, ""
        return False, f"substring not found: {needle!r}"

    if assertion_key == "must_be_valid_json":
        try:
            json.loads(content)
            return True, ""
        except json.JSONDecodeError as exc:
            return False, f"not valid JSON: {exc.msg} at pos {exc.pos}"

    # must_be_valid_toml
    try:
        tomllib.loads(content)
        return True, ""
    except tomllib.TOMLDecodeError as exc:
        return False, f"not valid TOML: {exc}"
