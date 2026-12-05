"""`citation-extraction` built-in predicate (rule-authoring §4.7, ADR-RA-007).

Scans a source file for citations matching a configured regex, verifies each
captured expert name resolves against the registered roster, and asserts that
for each citation a Bash tool call invoked `log-expert.py --name=<captured>`
within `within_next_n_calls` audit-log records.

Pass semantics (mirrors `tool_sequence.py`):

- `pass_kind="vacuous"` — the source file produced zero citation matches.
  Nothing to assert against.
- `pass_kind="active"`  — at least one citation, every citation has a
  satisfying Bash log-expert call within the window AND every citation
  resolves cleanly against the roster.
- `passed=False`        — on the FIRST citation that either (a) does not
  resolve against the roster (unregistered or ambiguous) or (b) has no
  satisfying Bash log-expert call in the window. Brooks: one named site
  beats a cumulative count.

The roster parser and citation resolver live in the separate
`gvm-design-system/scripts/` source tree. This predicate reaches them by the
ADR-402 mechanism (mirrors `roster_validation.py`): the absolute scripts
directory is declared in predicate config (`resolver_scripts_dir`), placed on
`sys.path`, and the modules are imported lazily on the first `evaluate` call,
cached at module scope. A misconfigured `resolver_scripts_dir` surfaces as a
propagated `ImportError` on the first event rather than at predicate load.

The `${captured}` token in `expected_log_command_match.command_regex` is a
substitution placeholder, not a regex literal — `evaluate` substitutes it with
`re.escape(captured)` BEFORE compiling the per-citation search regex (R13 M-9
fix). Citation names may contain regex metacharacters (`.`, `&`, `-`, `'`);
`re.escape` is mandatory.

Per ADR-CC-006: `validate_config` raises typed `ConfigError` on malformed
config; `evaluate` re-guards on missing required keys so a caller that
bypassed `validate_config` still gets a typed exception rather than a raw
`KeyError`.

Roster-index cache caveat: the in-process CitationIndex cache is keyed by
(roster_root, root-directory mtime). Most filesystems do NOT update a
directory's mtime when a file inside it is edited (only when the directory
listing changes — add / remove / rename). A practitioner who edits a roster
.md file inside a long-running process can see stale resolution results
until the process restarts. The trade-off is intentional (parsing 33 roster
files per evaluate would be prohibitively expensive); a finer-grained
invalidation scheme is a forward optimisation. CI / hook invocations are
short-lived so the caveat does not surface in practice.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gvm_hooks._types import CanonicalEvent, PredicateResult
from gvm_hooks.audit import query as _audit_query
from gvm_hooks.errors import ConfigError
from gvm_hooks.predicates import _shared
from gvm_hooks.predicates._shared import Axis, CrossAxis, PredicateSchema

_PREDICATE_TYPE = "citation-extraction"

# Three path-form options (ADR-RA-007); exactly one must be set.
_PATH_FORM_KEYS: tuple[str, ...] = ("path", "path_glob", "path_in_payload")

#: Declarative config-validation contract (ADR-RT-015). Schema covers
#: required-key presence, unknown-key rejection, non-empty-string axes on
#: the string-typed required keys and the three path-form keys, a
#: match-block axis on `expected_log_command_match` (shape +
#: command_regex string-when-present), int-positive on
#: `within_next_n_calls`, and the path-form xor-one-of cross-axis.
#:
#: Imperative remainders below the schema call: command_regex REQUIRED-
#: presence inside the match block, ${captured} token presence,
#: command_regex post-substitution compilability, citation_pattern
#: compilability + exactly-one-capture-group.
SCHEMA: PredicateSchema = PredicateSchema(
    predicate_type=_PREDICATE_TYPE,
    required_keys=frozenset(
        {
            "citation_pattern",
            "allowed_expert_roster_path",
            "resolver_scripts_dir",
            "expected_log_command_match",
            "within_next_n_calls",
        }
    ),
    optional_keys=frozenset({"path", "path_glob", "path_in_payload"}),
    axes=(
        # Required + non-empty-string for the string-typed required keys.
        Axis(field_name="citation_pattern", constraint_kind="required", sub_key=None),
        Axis(
            field_name="citation_pattern",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="allowed_expert_roster_path",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="allowed_expert_roster_path",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        Axis(
            field_name="resolver_scripts_dir",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="resolver_scripts_dir",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
        # Match-block-shaped required key.
        Axis(
            field_name="expected_log_command_match",
            constraint_kind="required",
            sub_key=None,
        ),
        Axis(
            field_name="expected_log_command_match",
            constraint_kind="match-block",
            sub_key="command_regex",
        ),
        # Int-positive required key.
        Axis(
            field_name="within_next_n_calls", constraint_kind="required", sub_key=None
        ),
        Axis(
            field_name="within_next_n_calls",
            constraint_kind="int-positive",
            sub_key=None,
        ),
        # Optional path-form non-empty-string (when present).
        Axis(field_name="path", constraint_kind="non-empty-string", sub_key=None),
        Axis(
            field_name="path_glob", constraint_kind="non-empty-string", sub_key=None
        ),
        Axis(
            field_name="path_in_payload",
            constraint_kind="non-empty-string",
            sub_key=None,
        ),
    ),
    cross_axes=(
        CrossAxis(
            field_names=_PATH_FORM_KEYS,
            kind="xor-one-of",
            id="path-form",
        ),
    ),
)

# The substitution token in expected_log_command_match.command_regex.
_CAPTURED_TOKEN: str = "${captured}"

# Module-scope lazy-import caches (ADR-402 pattern; mirrors roster_validation).
# Keyed by resolver_scripts_dir so multiple scripts dirs across a process
# lifetime are each cached once; in practice there is one per project, but the
# key avoids stale-state surprises.
_resolver_modules_cache: dict[str, tuple[Any, Any]] = {}

# Module-scope cache for the parsed CitationIndex by roster_root. The index
# rebuilds when any file under roster_root mutates (mtime check on the root —
# coarse but cheap; a finer-grained scheme is a forward optimisation).
_roster_index_cache: dict[tuple[str, float], Any] = {}

# Module-scope cache for compiled citation patterns. Python's `re` module has
# its own LRU, but explicit caching here is consistent with the other two
# module-level caches and removes any dependency on Python's internal cache
# size (Hunt & Thomas: regexes compiled once, not per evaluate call).
_citation_pattern_cache: dict[str, re.Pattern[str]] = {}

# Module-scope cache for per-citation Bash command regexes. A source citing
# the same expert N times compiles N identical patterns without this cache;
# keying on (template, canonical_name) collapses the repeats to one compile.
_per_citation_regex_cache: dict[tuple[str, str], re.Pattern[str]] = {}


def evaluate(
    event: CanonicalEvent,
    config: Mapping[str, Any],
) -> PredicateResult:
    # Defensive re-guard via the schema (ADR-CC-006 symmetry by construction).
    # Catches: missing required keys, unknown keys, empty string axes,
    # match-block shape violations on expected_log_command_match,
    # non-int / non-positive within_next_n_calls, and the path-form
    # xor-one-of (zero or duplicate). Imperative remainders below the
    # schema-covered set still run inside validate_config; reguard scope
    # here is the structural subset.
    _shared.reguard(config, schema=SCHEMA)

    source_paths = _resolve_source_paths(event, config)
    if not source_paths:
        # Path-in-payload event with no resolvable file (e.g. a Stop event
        # carrying no args) — vacuous: there is no source to scan.
        return PredicateResult(
            passed=True,
            reason="no source path resolved from event",
            context={"source_paths": []},
            pass_kind="vacuous",
        )

    citation_re = _compile_citation_pattern(config["citation_pattern"])
    command_template: str = config["expected_log_command_match"]["command_regex"]
    window: int = config["within_next_n_calls"]
    roster_root = Path(config["allowed_expert_roster_path"]).expanduser().resolve()
    scripts_dir = config["resolver_scripts_dir"]

    parser_mod, resolver_mod = _load_resolver_modules(scripts_dir)
    index = _load_roster_index(roster_root, parser_mod, resolver_mod)

    # Materialise the session's record list once. iter_records is one-pass;
    # tool_sequence relies on the runtime sequencing predicate-eval inside
    # the writer's window.
    #
    # Window semantics: unlike tool_sequence (which has an in-log anchor —
    # the `after_tool` match — and walks `records[i+1:i+1+window]`), the
    # citation-extraction trigger is a file-write event with no
    # corresponding record in the audit log. The natural search scope is
    # the entire session: the satisfying `log-expert.py` Bash call may have
    # fired at any record position in the session leading up to the
    # file-write event. `within_next_n_calls` is honoured as an upper
    # safety cap — a session longer than the cap is searched only in its
    # most recent `window` records (where activity around the file-write
    # is most likely to live). This pins the spec's "within N calls"
    # language without inverting "next" into "first-N" (R1 Important).
    records: list[dict[str, Any]] = list(
        _audit_query.iter_records(
            event.audit_path,
            session_id=event.session_id,
        )
    )
    window_records: list[dict[str, Any]] = (
        records if len(records) <= window else records[-window:]
    )

    total_citations = 0
    for source_path in source_paths:
        try:
            content = source_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            # A source file referenced by an event but absent on disk by the
            # time we evaluate: treat as no-citations (vacuous-eligible).
            # Mirrors roster_validation's FileNotFoundError contract.
            continue
        for m in citation_re.finditer(content):
            total_citations += 1
            captured = m.group(1)

            resolution = resolver_mod.resolve(captured, index)
            if resolution.outcome == "unregistered":
                context = {
                    "source_path": str(source_path),
                    "citation": captured,
                    "resolution": "unregistered",
                }
                reason = (
                    f"citation {captured!r} in {source_path} is unregistered "
                    f"(no roster entry has it as a citation alias)"
                )
                return PredicateResult(passed=False, reason=reason, context=context)
            if resolution.outcome == "ambiguous":
                # ADR-203 disambiguation could not pick a single entry —
                # tracking activation against an ambiguous name is undefined.
                context = {
                    "source_path": str(source_path),
                    "citation": captured,
                    "resolution": "ambiguous",
                }
                reason = (
                    f"citation {captured!r} in {source_path} is ambiguous "
                    f"(resolver could not select a single canonical name)"
                )
                return PredicateResult(passed=False, reason=reason, context=context)

            # outcome == "resolved" — verify the activation evidence. The
            # `${captured}` token in command_regex is substituted with the
            # RESOLVED canonical name, not the raw captured form. Citations
            # in prose use short forms (`**Fowler**`) while activation logs
            # record by canonical name (`log-expert.py --name="Martin Fowler"`);
            # substituting the canonical form makes the per-citation search
            # robust to alias/canonical mismatch. The roster's
            # citation-aliases field is the bridge between the two.
            per_citation_re = _build_per_citation_regex(
                command_template, resolution.canonical_name
            )
            if not _window_has_log_call(window_records, per_citation_re):
                context = {
                    "source_path": str(source_path),
                    "citation": captured,
                    "canonical_name": resolution.canonical_name,
                    "window": window,
                    "records_scanned": len(window_records),
                }
                reason = (
                    f"citation {captured!r} (resolved to "
                    f"{resolution.canonical_name!r}) in {source_path} has no "
                    f"satisfying log-expert Bash call within window of "
                    f"{window} records — not observed"
                )
                return PredicateResult(passed=False, reason=reason, context=context)

    if total_citations == 0:
        return PredicateResult(
            passed=True,
            reason="source file(s) contain no citations",
            context={"source_paths": [str(p) for p in source_paths]},
            pass_kind="vacuous",
        )

    return PredicateResult(
        passed=True,
        reason="",
        context={
            "source_paths": [str(p) for p in source_paths],
            "citations_seen": total_citations,
        },
        pass_kind="active",
    )


def validate_config(config: Mapping[str, Any]) -> None:
    """Raise typed `ConfigError` on malformed config (ADR-CC-006).

    Runs once per rule at manifest load. Schema covers required-key
    presence, unknown-key rejection, non-empty-string axes,
    match-block shape on `expected_log_command_match`, int-positive on
    `within_next_n_calls`, and the path-form xor-one-of cross-axis. Four
    imperative remainders below the schema call: command_regex sub_key
    presence, ${captured} token presence, post-substitution compile,
    citation_pattern compile + capture-group count.
    """
    _shared.validate_config(config, schema=SCHEMA)

    # 1. expected_log_command_match.command_regex REQUIRED-presence.
    # The match-block axis enforces "string when present"; the sub_key
    # itself is structurally required here.
    match_block = config["expected_log_command_match"]
    if "command_regex" not in match_block:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="expected_log_command_match.command_regex",
            reason="missing required key",
        )
    command_regex = match_block["command_regex"]

    # 2. ${captured} substitution-token presence. A token-less template
    # degrades the per-citation check to a fixed regex — reject as an
    # authoring error.
    if _CAPTURED_TOKEN not in command_regex:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="expected_log_command_match.command_regex",
            reason=(
                f"must contain the substitution token {_CAPTURED_TOKEN!r}; "
                f"without it the per-citation check degrades to a fixed regex"
            ),
        )

    # 3. Post-substitution compilability — ${captured} is not legal regex
    # syntax on its own; substitute a placeholder before compiling.
    try:
        re.compile(command_regex.replace(_CAPTURED_TOKEN, "PLACEHOLDER"))
    except re.error as exc:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="expected_log_command_match.command_regex",
            reason=f"not a compilable regex after ${{captured}} substitution: {exc}",
        ) from exc

    # 4. citation_pattern compilability + exactly-one-capture-group.
    # Non-empty-string and required are schema-covered; compile-check and
    # group-count stay imperative (no `regex-one-group` constraint_kind).
    pattern = config["citation_pattern"]
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="citation_pattern",
            reason=f"not a compilable regex: {exc}",
        ) from exc
    if compiled.groups != 1:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="citation_pattern",
            reason=(f"must define exactly one capturing group; got {compiled.groups}"),
        )


# --- internals ------------------------------------------------------------


def _compile_citation_pattern(pattern: str) -> re.Pattern[str]:
    # validate_config has already checked compilability and capture-group
    # count. Cached at module scope so a long-lived process recompiles each
    # distinct pattern at most once (Hunt & Thomas DRY).
    cached = _citation_pattern_cache.get(pattern)
    if cached is not None:
        return cached
    compiled = re.compile(pattern)
    _citation_pattern_cache[pattern] = compiled
    return compiled


def _build_per_citation_regex(command_template: str, captured: str) -> re.Pattern[str]:
    """Substitute ${captured} → re.escape(captured) and compile.

    `re.escape` is mandatory — citation names carry regex metacharacters
    (`.`, `&`, `-`, `'`). `${captured}` may appear multiple times; all
    occurrences are replaced with the same escaped capture. Cached by
    (template, captured) so repeated citations in one document do not
    recompile the same pattern.
    """
    cache_key = (command_template, captured)
    cached = _per_citation_regex_cache.get(cache_key)
    if cached is not None:
        return cached
    compiled = re.compile(
        command_template.replace(_CAPTURED_TOKEN, re.escape(captured))
    )
    _per_citation_regex_cache[cache_key] = compiled
    return compiled


def _resolve_source_paths(
    event: CanonicalEvent, config: Mapping[str, Any]
) -> list[Path]:
    """Resolve the source files to scan, per the three ADR-RA-007 path forms.

    Returns:
      - For `path_in_payload`: the runtime path the event names, expanded
        and resolved (one path or empty if the dotted lookup fails).
      - For `path`: a single fixed path relative to the skill root — here
        the predicate honours absolute paths as-is and otherwise treats it
        as relative to the cwd (skill-root semantics live in the manifest
        loader; the predicate sees only the resolved string).
      - For `path_glob`: the predicate fires once per match.
    """
    if "path_in_payload" in config:
        # ADR-RA-007 specifies dotted-path lookup; in practice every existing
        # rule uses the single key "tool_input.file_path" which maps to the
        # CanonicalEvent's args["file_path"] after the host adapter's
        # canonicalisation (Slice A wiring). The runtime substrate already
        # flattens tool_input.* into args.*, so the predicate reads the leaf.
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
    # Glob is relative; cwd-anchored (anchor None) → sorted(Path.cwd().glob(...)).
    # (Skill-root resolution belongs to the manifest layer — the predicate sees
    # only what config says.)
    glob_pattern: str = config["path_glob"]
    return list(_shared.fs_glob(_shared.fs_glob_descriptor(glob_pattern)))


def _load_resolver_modules(scripts_dir: str) -> tuple[Any, Any]:
    """Lazily import _roster_parser and _citation_resolver from a bare-name
    scripts directory (ADR-402 cross-tree-import pattern).

    Cached at module scope keyed by scripts_dir. A bad scripts_dir surfaces as
    a propagated ImportError on the first evaluate call.
    """
    resolved = str(Path(scripts_dir).expanduser().resolve())
    cached = _resolver_modules_cache.get(resolved)
    if cached is not None:
        return cached

    # R16 Panel A+C confirmed Important: capture both modules in local
    # variables before any cache write. The previous form ran two sequential
    # bare-name imports inside the try; a failure on the SECOND import left
    # the first module in sys.modules under a bare name while sys.path was
    # rolled back — a silent contract trap for any future addition of a
    # third cross-tree module here. Localising both imports first means
    # either both modules succeed (cache write below) or neither is added
    # to the cache; sys.modules retention of partial imports is documented
    # inline so a future maintainer cannot trip the assumption blindly.
    # Note on `added` flag re-entrancy (R16 Panel A Minor): hook evaluation
    # is synchronous in this runtime, so the `added not in sys.path` →
    # `insert` → `remove` pattern cannot race with itself. The pattern
    # mirrors roster_validation._load_validate_file for symmetry with the
    # established sibling — see ADR-402.
    added = resolved not in sys.path
    if added:
        sys.path.insert(0, resolved)
    imported = False
    parser_local = None
    resolver_local = None
    try:
        # Parser first: it is the prerequisite for _load_roster_index;
        # if it fails the resolver never goes into sys.modules either.
        import _roster_parser  # type: ignore[import-not-found]
        import _citation_resolver  # type: ignore[import-not-found]

        parser_local = _roster_parser
        resolver_local = _citation_resolver
        imported = True
    finally:
        # A failed import must not leave a stale directory on sys.path
        # (pollutes every other bare-name import).
        if added and not imported:
            try:
                sys.path.remove(resolved)
            except ValueError:  # pragma: no cover — defensive
                pass

    _resolver_modules_cache[resolved] = (parser_local, resolver_local)
    return _resolver_modules_cache[resolved]


def _load_roster_index(roster_root: Path, parser_mod: Any, resolver_mod: Any) -> Any:
    """Walk *.md files under roster_root, parse them, and build a single
    CitationIndex. Cached by (roster_root, mtime-of-root-dir).
    """
    root_key = str(roster_root)
    try:
        mtime = roster_root.stat().st_mtime
    except FileNotFoundError as exc:
        raise ConfigError(
            predicate_type=_PREDICATE_TYPE,
            field_name="allowed_expert_roster_path",
            reason=f"roster root does not exist: {roster_root}",
        ) from exc

    cache_key = (root_key, mtime)
    cached = _roster_index_cache.get(cache_key)
    if cached is not None:
        return cached

    entries: list[Any] = []
    for md_path in sorted(roster_root.rglob("*.md")):
        result = parser_mod.parse(str(md_path))
        roster_file = result.roster_file
        if roster_file is None:
            continue
        entries.extend(roster_file.entries)

    index = resolver_mod.build_index(tuple(entries))
    _roster_index_cache[cache_key] = index
    return index


def _window_has_log_call(
    records: list[dict[str, Any]], per_citation_re: re.Pattern[str]
) -> bool:
    """True iff at least one record in the window is a Bash invocation whose
    command matches the per-citation regex. Records lacking the expected
    structural shape are non-matches, not errors (mirrors tool_sequence)."""
    for rec in records:
        rec_event = rec.get("event")
        if rec_event != "PreToolUse:Bash":
            continue
        context = rec.get("context")
        if not isinstance(context, Mapping):
            continue
        args = context.get("args")
        if not isinstance(args, Mapping):
            continue
        command = args.get("command")
        if isinstance(command, str) and per_citation_re.search(command):
            return True
    return False
