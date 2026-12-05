"""`content-shape` built-in predicate (rule-authoring §4.4, ADR-RA-005).

Reads a configured file (capped at 1 MiB to bound latency per the spec)
and evaluates one of four content assertions:

- `must_match_regex` — `re.search` against the file content. NOT
  `re.fullmatch` (per spec §4.4 explicit choice).
- `must_contain` — literal substring search.
- `must_be_valid_json` — `json.loads` succeeds.
- `must_be_valid_toml` — `tomllib.loads` succeeds (Python 3.11+ stdlib).

Path resolution follows the ADR-RA-007 three-form pattern, mirroring
`citation_extraction._resolve_source_paths`:
- `path` (literal, single file)
- `path_glob` (glob, predicate fires once per match — Brooks: first-fail
  diagnostic)
- `path_in_payload` (dotted key into `event.args` — runtime path the
  current tool is reading/writing)

Missing-file branch (`on_missing_file`):
- `"fail"` → block, reason names the missing path.
- `"skip"` → continue to the next path; if all paths skip, the
  predicate returns `pass_kind="vacuous"`.

Latency cap. `_CONTENT_READ_CAP_BYTES = 1 MiB`. Files larger than this
are silently truncated at read time; the truncation is recorded in
audit context so reviewers can distinguish "assertion ran against the
full file" from "assertion ran against the first 1 MiB only" — Brooks
diagnosability over silent partial-state evaluation.

Encoding fallback. UTF-8 first, fall back to latin-1 on
UnicodeDecodeError. Most text files are UTF-8; binary or legacy files
decode as latin-1 byte-for-byte rather than crash the predicate. The
`must_be_valid_json` / `must_be_valid_toml` paths still operate on the
decoded string; an undecodable file is decoded as latin-1 and the
parser is allowed to fail naturally.

Per ADR-RA-006 + ADR-CC-006: `validate_config` raises `ConfigError` on
malformed config; `evaluate` re-guards on missing required keys so a
caller bypassing `validate_config` still gets a typed exception rather
than a raw `KeyError`. After P4-C01e-c the symmetry is enforced by
construction via the shared `PredicateSchema` mechanism; imperative
remainders (traversal / glob-metachar / regex-compile / JSON-TOML-bool /
on_missing-enum) layer below the schema delegate.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, CrossAxis, PredicateSchema


_CONTENT_READ_CAP_BYTES = 1024 * 1024  # 1 MiB

_PREDICATE_TYPE = "content-shape"

_PATH_FORM_KEYS: frozenset[str] = frozenset(
    {"path", "path_glob", "path_in_payload"}
)

_ASSERTION_KEYS: frozenset[str] = frozenset(
    {
        "must_match_regex",
        "must_contain",
        "must_be_valid_json",
        "must_be_valid_toml",
    }
)

_VALID_ON_MISSING: frozenset[str] = frozenset({"fail", "skip"})

_GLOB_METACHARS = _shared.FS_GLOB_METACHARS  # single source (ADR-PG-002)


#: Declarative config-validation contract (ADR-RT-015). Schema covers:
#: required `on_missing_file`; non-empty-string on each path-form key
#: and on the two string-valued assertion keys (`must_match_regex`,
#: `must_contain`); xor-one-of cross-axes for the path-form and the
#: assertion-kind partitions. Imperative remainders below the schema
#: call: traversal / glob-metachar / regex-compile / JSON-TOML-bool /
#: `on_missing_file` enum.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type=_PREDICATE_TYPE,
    required_keys=frozenset({"on_missing_file"}),
    optional_keys=frozenset(
        {
            "path",
            "path_glob",
            "path_in_payload",
            "must_match_regex",
            "must_contain",
            "must_be_valid_json",
            "must_be_valid_toml",
        }
    ),
    axes=(
        Axis(field_name="on_missing_file", constraint_kind="required", sub_key=None),
        Axis(
            field_name="path", constraint_kind="non-empty-string", sub_key=None
        ),
        Axis(
            field_name="path_glob", constraint_kind="non-empty-string", sub_key=None
        ),
        Axis(
            field_name="path_in_payload",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="must_match_regex",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="must_contain",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
    ),
    cross_axes=(
        CrossAxis(
            field_names=("path", "path_glob", "path_in_payload"),
            kind="xor-one-of",
            id="path-form",
        ),
        CrossAxis(
            field_names=(
                "must_match_regex",
                "must_contain",
                "must_be_valid_json",
                "must_be_valid_toml",
            ),
            kind="xor-one-of",
            id="assertion-kind",
        ),
    ),
)


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive re-guard via the schema (ADR-CC-006 symmetry by construction).
    # Catches: missing `on_missing_file`, unknown keys, missing/duplicate
    # path-form, missing/duplicate assertion-kind, and empty string values
    # on the string-valued path/assertion keys.
    _shared.reguard(config, schema=SCHEMA)

    on_missing: str = config["on_missing_file"]
    assertion_key: str = next(k for k in _ASSERTION_KEYS if k in config)
    paths = _resolve_source_paths(event, config)

    anchors_checked = 0
    first_failing_path: str | None = None
    first_fail_reason: str | None = None
    any_file_truncated = False  # Tracked across the loop regardless of
                                 # pass/fail so a reviewer auditing a pass
                                 # record can still see that the assertion
                                 # ran against only the first 1 MiB of any
                                 # resolved file (spec §4.4 + prompt
                                 # §Algorithm: truncation must surface
                                 # whether the outcome is pass or fail).

    for resolved_path in paths:
        if not resolved_path.exists():
            if on_missing == "skip":
                continue
            # fail mode
            anchors_checked += 1
            first_failing_path = str(resolved_path)
            first_fail_reason = "file does not exist"
            break

        anchors_checked += 1
        raw_bytes = resolved_path.read_bytes()
        truncated = len(raw_bytes) > _CONTENT_READ_CAP_BYTES
        if truncated:
            any_file_truncated = True
        content_bytes = raw_bytes[:_CONTENT_READ_CAP_BYTES]
        try:
            content = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            # Documented fallback — latin-1 decodes any byte sequence.
            content = content_bytes.decode("latin-1")

        ok, fail_reason = _check_assertion(content, assertion_key, config)
        if not ok:
            first_failing_path = str(resolved_path)
            first_fail_reason = fail_reason
            break

    context: dict[str, Any] = {
        "assertion": assertion_key,
        "anchors_checked": anchors_checked,
        "first_failing_path": first_failing_path,
        "first_fail_reason": first_fail_reason,
        "truncated": any_file_truncated,
    }

    if first_failing_path is not None:
        truncation_note = (
            " (file truncated at 1 MiB for latency cap)" if any_file_truncated else ""
        )
        reason = (
            f"content-shape assertion {assertion_key!r} failed at "
            f"{first_failing_path!r}: {first_fail_reason}{truncation_note}"
        )
        return PredicateResult(passed=False, reason=reason, context=context)

    if anchors_checked == 0:
        return PredicateResult(
            passed=True, reason="", context=context, pass_kind="vacuous"
        )

    return PredicateResult(passed=True, reason="", context=context)


def validate_config(config: Mapping[str, Any]) -> None:
    """Raise `ConfigError` (typed, per ADR-CC-006) on malformed predicate config.

    Schema covers required/optional partitioning, unknown-key rejection,
    non-empty-string axes, and the two xor-one-of cross-axes for the
    path-form and assertion-kind partitions. Five imperative remainders
    layer below the schema call.
    """
    _shared.validate_config(config, schema=SCHEMA)

    # 1. Path-form imperatives — traversal + glob-metachar.
    # Schema xor guarantees exactly one path key is present.
    path_key = next(k for k in _PATH_FORM_KEYS if k in config)
    path_value = config[path_key]
    if path_key in ("path", "path_glob") and _has_traversal(path_value):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=path_key,
            reason=f"must not contain '..' traversal segments; got {path_value!r}",
        )
    if path_key == "path_glob" and not any(
        c in _GLOB_METACHARS for c in path_value
    ):
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name=path_key,
            reason=(
                f"'path_glob' must contain a glob metacharacter "
                f"(one of {sorted(_GLOB_METACHARS)}); use 'path' for literal paths"
            ),
        )

    # 2. Assertion-value imperatives. Schema xor guarantees exactly one
    # assertion key is present.
    assertion_key = next(k for k in _ASSERTION_KEYS if k in config)
    assertion_value = config[assertion_key]

    if assertion_key == "must_match_regex":
        # Non-empty-string already enforced by schema axis. Compile-check
        # stays imperative — the existing `regex` constraint_kind requires
        # a sub_key inside a match block, but here the value is a flat string.
        try:
            re.compile(assertion_value)
        except re.error as exc:
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=assertion_key,
                reason=f"not a compilable regex: {exc}",
            ) from exc
    elif assertion_key in ("must_be_valid_json", "must_be_valid_toml"):
        # Boolean True only. Reject bool=False (degenerate) and non-bool
        # types. No schema constraint_kind covers "bool-true-only".
        if not isinstance(assertion_value, bool):
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=assertion_key,
                reason=f"must be a bool; got {type(assertion_value).__name__}",
            )
        if assertion_value is False:
            raise ConfigError(
                predicate_type=_PREDICATE_TYPE,
                field_name=assertion_key,
                reason=(
                    "must be true (false is degenerate — to disable the "
                    "assertion, omit the key)"
                ),
            )
    # must_contain: non-empty-string schema axis is sufficient.

    # 3. `on_missing_file` enum check — no constraint_kind for "enum membership" yet.
    on_missing = config["on_missing_file"]
    if not isinstance(on_missing, str) or on_missing not in _VALID_ON_MISSING:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="on_missing_file",
            reason=(
                f"must be one of {sorted(_VALID_ON_MISSING)}; got {on_missing!r}"
            ),
        )


# --- Helpers ---------------------------------------------------------


def _resolve_source_paths(
    event: CanonicalEvent, config: Mapping[str, Any]
) -> list[Path]:
    """Resolve source files per the three ADR-RA-007 path forms.

    Mirrors `citation_extraction._resolve_source_paths`. Path forms:

    - `path_in_payload`: dotted lookup into `event.args`. The runtime
      flattens `tool_input.*` into `args.*`, so the predicate reads the
      leaf segment of the dotted key.
    - `path`: a single literal path; `expanduser()` applied.
    - `path_glob`: glob resolved against cwd; predicate fires once per
      match (Brooks: first-fail diagnostic at the loop level).
    """
    if "path_in_payload" in config:
        dotted: str = config["path_in_payload"]
        leaf = dotted.rsplit(".", 1)[-1]
        raw = event.args.get(leaf) if event.args is not None else None
        if not isinstance(raw, str) or raw == "":
            return []
        return [Path(raw).expanduser()]

    if "path" in config:
        raw_path: str = config["path"]
        return [Path(raw_path).expanduser()]

    # path_glob — resolved through the single fs-glob resolver (ADR-PG-002).
    # cwd-anchored: anchor None → sorted(Path.cwd().glob(...)), absolute,
    # no `~` expansion (legacy behaviour preserved byte-for-byte).
    glob_pattern: str = config["path_glob"]
    return list(_shared.fs_glob(_shared.fs_glob_descriptor(glob_pattern)))


def _check_assertion(
    content: str,
    assertion_key: str,
    config: Mapping[str, Any],
) -> tuple[bool, str]:
    """Run the named assertion. Returns (passed, fail_reason).

    fail_reason is "" on pass; on fail it names the absent
    pattern/substring or the parser's error.
    """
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


def _has_traversal(value: str) -> bool:
    """Per ADR-RA-007: no `..` traversal escapes the skill directory.

    Mirrors `artefact_existence._has_traversal` — splits on both POSIX
    and Windows separators so the check is platform-agnostic.
    """
    return any(seg == ".." for seg in value.replace("\\", "/").split("/"))
