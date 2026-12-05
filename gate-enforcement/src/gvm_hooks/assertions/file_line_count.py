"""`file-line-count` tail-check assertion (cross-skill-contracts §5 row 1).

First *growth-style* assertion. Compares the artefact's line count at
Stop against the baseline line count captured at first PreToolUse and
fails if growth is below ``expect_growth_at_least``.

Sibling to ``gvm_hooks.assertions.content_shape`` (Brooks conceptual
integrity — same ``BASELINE_SHAPE``, same dispatch shape via
``inspect.signature``). Unlike ``content_shape``, this module does NOT
decode the artefact — line counting is encoding-agnostic and operates
on raw ``b"\\n"`` byte counts via ``baselines.count_lines_for_baseline``.
That shared helper is the single source of truth for capture-time and
Stop-time line counts (P7-C06 review pass 1: divergence between the
two sites produced phantom growth on CR-only files).

Signature (cross-skill-contracts §5.2 amendment 2026-05-25):

    evaluate(event, config, baseline_state, *, artefact: Path)
        -> AssertionResult

The keyword-only ``artefact`` is detected by ``tail_check._dispatch``
via ``inspect.signature`` and supplied by the dispatcher.

``baseline_state.line_count`` is the "before" value. If the baseline
recorded ``existed=False`` (artefact absent at capture-time), the
assertion fails — there is no meaningful growth measurement against an
absent baseline. The manifest-load fail-fast in
``manifest._check_baseline_capture_reachability`` already rejects
manifests that declare ``file-line-count`` without a preceding
PreToolUse rule; this module's evaluate handles the within-session
edge where capture fired but the artefact did not exist yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from gvm_hooks._types import AssertionResult, CanonicalEvent
from gvm_hooks.baselines import BaselineState, count_lines_for_baseline
from gvm_hooks.errors import ConfigError


BASELINE_SHAPE: Literal["single"] = "single"

_PREDICATE_TYPE = "file-line-count"  # error-field name; mirrors registry key

_BASELINE_KINDS: frozenset[str] = frozenset({"session_start", "previous_value"})


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
    baseline_state: BaselineState,
    *,
    artefact: Path,
) -> AssertionResult:
    # Defensive re-guard: a caller who bypasses validate_config (test
    # helper or a future fast-path) must not reach the comparison with
    # an invalid threshold (zero, negative, bool). validate_config
    # raises here before arithmetic. Mirrors content_shape.evaluate.
    validate_config(config)

    expect_growth_at_least: int = config["expect_growth_at_least"]
    baseline_kind: str = config["baseline"]

    observed_common: dict[str, Any] = {
        "artefact": str(artefact),
        "baseline_existed": baseline_state.existed,
        "baseline_line_count": baseline_state.line_count,
        "expect_growth_at_least": expect_growth_at_least,
        "baseline_kind": baseline_kind,
    }

    if not baseline_state.existed or baseline_state.line_count is None:
        return AssertionResult(
            passed=False,
            reason=(
                f"baseline not captured for artefact {artefact} "
                f"(existed={baseline_state.existed}, "
                f"line_count={baseline_state.line_count})"
            ),
            observed={**observed_common, "current_line_count": None, "growth": None},
        )

    if not artefact.exists():
        return AssertionResult(
            passed=False,
            reason=f"artefact does not exist at Stop: {artefact}",
            observed={**observed_common, "current_line_count": None, "growth": None},
        )

    current_line_count = _count_lines(artefact)
    growth = current_line_count - baseline_state.line_count

    observed_full = {
        **observed_common,
        "current_line_count": current_line_count,
        "growth": growth,
    }

    if growth >= expect_growth_at_least:
        return AssertionResult(passed=True, reason="", observed=observed_full)

    return AssertionResult(
        passed=False,
        reason=(
            f"growth={growth} below expect_growth_at_least="
            f"{expect_growth_at_least} "
            f"(baseline_line_count={baseline_state.line_count}, "
            f"current_line_count={current_line_count})"
        ),
        observed=observed_full,
    )


def validate_config(config: Mapping[str, Any]) -> None:
    """Raise ``ConfigError`` (ADR-CC-006) on malformed config.

    Schema:
    1. Reject non-mapping.
    2. Reject unknown keys.
    3. Require both ``expect_growth_at_least`` and ``baseline``.
    4. ``expect_growth_at_least``: positive ``int`` (bool excluded).
    5. ``baseline``: string in ``_BASELINE_KINDS``.
    """
    if not isinstance(config, Mapping):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=None,
            reason=f"config must be a mapping; got {type(config).__name__}",
        )

    allowed = frozenset({"expect_growth_at_least", "baseline"})
    unknown = set(config) - allowed
    if unknown:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=sorted(unknown)[0],
            reason=(
                f"unknown config key(s): {sorted(unknown)}. "
                f"file-line-count assertion accepts only {sorted(allowed)}"
            ),
        )

    missing = sorted(allowed - set(config))
    if missing:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=missing[0],
            reason=f"required key(s) missing: {missing}",
        )

    growth = config["expect_growth_at_least"]
    # ``bool`` is a subclass of ``int`` in Python — exclude explicitly.
    if isinstance(growth, bool) or not isinstance(growth, int) or growth < 1:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="expect_growth_at_least",
            reason=f"must be a positive int (≥1); got {growth!r}",
        )

    baseline_kind = config["baseline"]
    if not isinstance(baseline_kind, str) or baseline_kind not in _BASELINE_KINDS:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="baseline",
            reason=(
                f"must be one of {sorted(_BASELINE_KINDS)}; got {baseline_kind!r}"
            ),
        )


# --- helpers ---------------------------------------------------------


def _count_lines(artefact: Path) -> int:
    """Count lines via the canonical baseline algorithm (round-trip parity).

    Delegates to ``baselines.count_lines_for_baseline`` so both legs of
    the growth comparison (capture-time and Stop-time) use the same
    counting rule. Counting newline bytes directly avoids the
    ``str.splitlines`` divergence on CR-only artefacts that surfaced in
    P7-C06 review pass 1 (Critical — phantom growth).

    Examples:
    - empty file → 0 lines
    - ``b"abc"`` → 1 line (no trailing newline still counts)
    - ``b"abc\\n"`` → 1 line
    - ``b"abc\\ndef"`` → 2 lines
    - ``b"line1\\r\\nline2\\r\\n"`` → 2 lines
    - ``b"line1\\rline2\\r"`` → 1 line (CR alone is NOT a terminator;
      consistent with baseline capture).

    Reads the whole file at once. The Stop-fire latency budget (2000ms
    p95) easily tolerates this — even 100 MiB reads + counts in well
    under 100ms; realistic skill artefacts are orders of magnitude
    smaller.
    """
    return count_lines_for_baseline(artefact.read_bytes())
