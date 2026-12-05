"""`paired-files` tail-check assertion (cross-skill-contracts §5 row 3).

Asserts that, at session Stop, every file matched by ``primary_glob``
exists and is non-empty AND its derived companion — the same path with
its final suffix replaced by ``pair_suffix`` — also exists and is
non-empty. The canonical use is "every ``specs/*.md`` has a non-empty
``.html`` companion".

**Reads the current filesystem at Stop** (P7-C08 design resolution,
user-approved 2026-06-02). The earlier spec assumption — that
``_baselines.py`` expands ``primary_glob`` at capture and pre-populates
the ``baselines`` mapping with one ``BaselineState`` per resolved path —
was never implemented: ``runtime._maybe_capture_baselines`` captures only
each ``TailCheckSpec.artefact``, not config glob keys, so ``baselines``
carries neither the glob-matched primaries nor the derived pairs. The
assertion therefore globs ``project_root`` itself. ``baselines`` is
received (the ``BASELINE_SHAPE = "full-mapping"`` contract passes the
whole mapping) but used only for the ``observed`` diagnostic — paired-files
is **stateless**, like ``content-shape`` (and unlike ``file-line-count``).

Signature (cross-skill-contracts §5.2, amended 2026-06-02):

    evaluate(event, config, baselines, *, project_root: Path)
        -> AssertionResult

``project_root`` is supplied by ``tail_check._dispatch`` (it is already a
dispatch parameter); the glob and the pair derivation are anchored to it
rather than to ``Path.cwd()`` so the assertion does not depend on process
working-directory global state (McConnell).

Cost (architecture-overview §5 / DR7-PA-BLIND-R7-05): glob expansion +
multi-file ``stat`` — well within the 2000ms Stop-fire p95 budget. No file
content is read; "non-empty" is a byte-size check.

Sibling to ``gvm_hooks.assertions.content_shape`` (Brooks conceptual
integrity — same module shape: ``BASELINE_SHAPE`` / ``evaluate`` /
``validate_config`` / ``_PREDICATE_TYPE`` / helpers below the rule).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from gvm_hooks._types import AssertionResult, CanonicalEvent
from gvm_hooks.baselines import BaselineState, normalise_artefact_path
from gvm_hooks.errors import ConfigError


BASELINE_SHAPE: Literal["full-mapping"] = "full-mapping"

_PREDICATE_TYPE = "paired-files"  # error-field name; mirrors registry key

_REQUIRED_KEYS: frozenset[str] = frozenset({"primary_glob", "pair_suffix"})


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
    baselines: Mapping[str, BaselineState],
    *,
    project_root: Path,
) -> AssertionResult:
    # Defensive re-guard: a caller bypassing validate_config (test helper
    # or future fast-path) must not reach the glob with an invalid config.
    # Mirrors content_shape.evaluate / file_line_count.evaluate.
    validate_config(config)

    primary_glob: str = config["primary_glob"]
    pair_suffix: str = config["pair_suffix"]

    # Forward-slash the pattern before globbing so a Windows author writing
    # `specs\\*.md` behaves identically to a POSIX author writing
    # `specs/*.md` (one source of truth — mirrors baselines._expand_artefact).
    forward_glob = primary_glob.replace("\\", "/")
    matches = sorted(project_root.glob(forward_glob))

    observed_common: dict[str, Any] = {
        "primary_glob": primary_glob,
        "pair_suffix": pair_suffix,
        "match_count": len(matches),
    }

    # Fail-closed on zero matches: a tail-check that matched nothing is a
    # phantom pass otherwise (no silent allows — safety-control discipline,
    # ASR-RT fail-closed). Distinct from "every pair complete".
    if not matches:
        return AssertionResult(
            passed=False,
            reason=(
                f"primary_glob matched no files: {primary_glob!r} "
                f"(under project root) — nothing to pair"
            ),
            observed={**observed_common, "pairs": [], "baseline_keys_seen": 0},
        )

    pairs: list[dict[str, Any]] = []
    failures: list[str] = []
    baseline_keys_seen = 0

    for primary in matches:
        pair = _derive_pair(primary, pair_suffix)
        primary_key = _rel_key(primary, project_root)
        pair_key = _rel_key(pair, project_root)

        primary_ok = _is_non_empty_file(primary)
        pair_ok = _is_non_empty_file(pair)

        if primary_key in baselines:
            baseline_keys_seen += 1

        pairs.append(
            {
                "primary": primary_key,
                "pair": pair_key,
                "primary_ok": primary_ok,
                "pair_ok": pair_ok,
            }
        )

        if not primary_ok:
            failures.append(f"{primary_key}: primary missing or empty")
        if not pair_ok:
            failures.append(f"{primary_key} -> {pair_key}: pair missing or empty")

    observed_full = {
        **observed_common,
        "pairs": pairs,
        "baseline_keys_seen": baseline_keys_seen,
    }

    if not failures:
        return AssertionResult(passed=True, reason="", observed=observed_full)

    # Count failed PRIMARIES, not individual check failures: a single
    # primary can contribute two failure strings (primary empty AND pair
    # missing), so `len(failures)` would read "2 of 1" — a self-
    # inconsistent counter in the audit log (McConnell — diagnostics must
    # be self-consistent).
    failed_primaries = sum(1 for p in pairs if not p["primary_ok"] or not p["pair_ok"])
    return AssertionResult(
        passed=False,
        reason=(
            f"{failed_primaries} of {len(matches)} matched primaries failed the "
            f"pairing contract (pair_suffix={pair_suffix!r}): " + "; ".join(failures)
        ),
        observed=observed_full,
    )


def validate_config(config: Mapping[str, Any]) -> None:
    """Raise ``ConfigError`` (ADR-CC-006) on malformed config.

    Schema:
    1. Reject non-mapping.
    2. Reject unknown keys.
    3. Require both ``primary_glob`` and ``pair_suffix``.
    4. ``primary_glob``: non-empty string.
    5. ``pair_suffix``: non-empty string that starts with ``.`` — the pair
       is ``primary.with_suffix(pair_suffix)``, which requires a leading
       dot. No ``primary_suffix`` key: ``primary_glob`` already filters the
       primary set, so the matched file's own suffix is what is replaced
       (Brooks — same outcome as the predicate's strip-and-append, simpler
       config).
    """
    if not isinstance(config, Mapping):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=None,
            reason=f"config must be a mapping; got {type(config).__name__}",
        )

    unknown = set(config) - _REQUIRED_KEYS
    if unknown:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=sorted(unknown)[0],
            reason=(
                f"unknown config key(s): {sorted(unknown)}. "
                f"paired-files assertion accepts only {sorted(_REQUIRED_KEYS)}"
            ),
        )

    missing = sorted(_REQUIRED_KEYS - set(config))
    if missing:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=missing[0],
            reason=f"required key(s) missing: {missing}",
        )

    primary_glob = config["primary_glob"]
    if not isinstance(primary_glob, str) or primary_glob == "":
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="primary_glob",
            reason=f"must be a non-empty string; got {primary_glob!r}",
        )

    pair_suffix = config["pair_suffix"]
    if not isinstance(pair_suffix, str) or pair_suffix == "":
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="pair_suffix",
            reason=f"must be a non-empty string; got {pair_suffix!r}",
        )
    if not pair_suffix.startswith("."):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="pair_suffix",
            reason=(
                f"must start with '.' (it is an extension; pair is "
                f"primary.with_suffix(pair_suffix)); got {pair_suffix!r}"
            ),
        )
    # Fail-fast at load: bare "." is a non-empty dot-prefixed string that
    # passes the checks above but makes `Path.with_suffix(".")` raise
    # ValueError at Stop. Reject here so the error names the field at
    # manifest-load, not mid-dispatch (Fagan entry criteria; the project's
    # fail-fast-at-load discipline). A double-dotted value like "..html"
    # does NOT raise — `with_suffix("..html")` yields "foo..html", a
    # filename that will simply never match on disk (caught as a normal
    # pair-missing failure, not a crash). Only the bare-"." case is guarded
    # because it is the sole value that turns a config slip into a runtime
    # exception.
    if pair_suffix == ".":
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="pair_suffix",
            reason=(
                "must be a real extension, not bare '.' "
                "(Path.with_suffix('.') is invalid; e.g. '.html', '.txt')"
            ),
        )


# --- helpers ---------------------------------------------------------


def _derive_pair(primary: Path, pair_suffix: str) -> Path:
    """Companion path: the primary with its final suffix replaced.

    ``with_suffix`` replaces the last suffix (``a.md`` -> ``a.html``) and
    appends when the primary has none (``README`` -> ``README.html``).
    Multi-suffix primaries replace only the final component
    (``a.tar.md`` -> ``a.tar.html``).
    """
    return primary.with_suffix(pair_suffix)


def _is_non_empty_file(path: Path) -> bool:
    """True iff ``path`` is a regular file with byte size > 0.

    ``is_file`` (not ``exists``) so a directory or broken symlink does not
    count as a satisfied pair. ``stat`` only — no content read (Stop-fire
    latency budget; "non-empty" is a size check).
    """
    if not path.is_file():
        return False
    return path.stat().st_size > 0


def _rel_key(path: Path, project_root: Path) -> str:
    """POSIX-form relative key for ``observed`` / baseline lookup.

    Mirrors the DR5-I9 normalisation used for baseline keys (Hunt & Thomas
    DRY — single normaliser). Glob results and derived pairs both sit under
    ``project_root``; if a derived pair somehow escapes it (it cannot for
    ``with_suffix``, but defend), fall back to the normalised absolute path
    rather than raising.
    """
    try:
        rel = path.relative_to(project_root)
    except ValueError:
        return normalise_artefact_path(str(path))
    return normalise_artefact_path(str(rel))
