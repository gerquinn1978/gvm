"""Global cross-cutting rules manifest loader — P41-C01 (ADR-RT-018).

A second manifest tier, sibling to the per-skill ``SKILL.rules.toml``. The
framework ships a default ``~/.claude/gvm/global.rules.toml`` carrying rules
that apply to *every* GVM skill (shared rule 1's cited-expert discipline, the
operator panic kill-switch). ``runtime.dispatch`` loads it alongside the
per-skill manifest and evaluates both tiers.

Design (ADR-RT-018):
- **Grammar reuse, no new schema.** The global manifest is the *same* manifest
  grammar as ``SKILL.rules.toml``; validation is delegated wholesale to
  ``manifest.load_manifest`` (Hunt & Thomas — one authoritative validator).
- **``[[rules]]`` only.** A ``[[tail_check]]`` in the global manifest is a
  config-load rejection — cross-skill producer/consumer enforcement is the
  contract registry's job (ADR-CS-003/004), not the global rules tier.
- **Shared-lock read.** The read holds a ``_platform`` shared lock so a
  concurrent writer cannot tear the file mid-read (Kleppmann, DDIA Ch. 7) —
  the same posture as ``audit.query.iter_records`` and the registry read.
- **Absence is signalled, not raised.** A missing file returns ``None``. In
  P41-C01 the dispatch caller treats absence as benign and silent — the global
  tier simply contributes no rules, exactly as the absent contract registry
  does (ADR-CS-003). The audited ``global-manifest-absent`` outcome + first-seen
  stderr is deferred to P41-C03, when the shipped default makes absence
  operator-caused (see specs/forward-notes.md §P41-C03). Every *other* failure
  (malformed TOML, schema/grammar violation, ``[[tail_check]]`` present) raises
  ``ManifestError`` and the caller fail-closes (ADR-RT-005).

Composition/precedence (override-by-name, deterministic-order-as-contract,
promotion-history keying) is P41-C02, not this module.
"""

from __future__ import annotations

import dataclasses
import tomllib
from pathlib import Path

from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks._platform import (
    acquire_shared_lock,
    lockable_read_mode,
    release_lock,
)
from gvm_hooks._types import RuleManifest
from gvm_hooks.predicates import REGISTRY as _PREDICATE_REGISTRY
from gvm_hooks.errors import ManifestError
from gvm_hooks.manifest import load_manifest

# Synthetic skill_id stamped on the reused RuleManifest. It is internal: the
# audit record's skill_id is always the *enclosing* skill (the fire's cwd),
# and a global rule is distinguished by its ``context["rule_source"]`` tag, not
# by this id. The angle-bracket form is chosen so it practically never collides
# with a real skill id (skill ids derive from directory names, which almost
# never contain angle brackets) — P41-C02 registers this id as a pseudo-skill
# in the registry, so a real skill folder literally named ``<global>`` would
# be the (pathological) collision case.
GLOBAL_SKILL_ID = "<global>"


def load_global_rules(path: Path) -> RuleManifest | None:
    """Load + validate the global rules manifest at ``path``.

    Returns the validated ``RuleManifest`` on success, or ``None`` when the
    file is absent. In P41-C01 the caller treats ``None`` as benign (the global
    tier contributes no rules); the audited ``global-manifest-absent`` first-seen
    path is deferred to P41-C03 (see specs/forward-notes.md §P41-C03).

    Raises:
        ManifestError: malformed TOML, schema/grammar violation, or a
            ``[[tail_check]]`` declaration (global manifest is ``[[rules]]``-only
            per ADR-RT-018 §2). The dispatch caller fail-closes on this.
    """
    try:
        # Mode via `_platform.lockable_read_mode` — CRT `_locking` needs
        # write access on the fd it locks, POSIX stays "rb".
        handle = open(path, lockable_read_mode())
    except FileNotFoundError:
        # Absent → not an error. In P41-C01 the caller treats this as benign
        # and silent (the global tier contributes no rules). The audited
        # `global-manifest-absent` outcome + first-seen path is deferred to
        # P41-C03 — see specs/forward-notes.md §P41-C03.
        return None
    except OSError as exc:
        # Same McConnell barricade as the lock/load block below: a NON-absent
        # open() failure (permission denied, ENFILE, I/O error on a FUSE/NFS
        # mount) is a non-absent load failure, so present ONE error type. The
        # earlier code wrapped only the lock/load block — a raw OSError from
        # open() itself (PermissionError is NOT FileNotFoundError) escaped past
        # the dispatch caller's `except ManifestError` into the generic
        # catch-all, losing the manifest path (review R27 I-2 / I-/M-1,
        # ADR-RT-005).
        raise ManifestError(
            f"{path}: could not open global rules manifest: {exc}"
        ) from exc

    # McConnell barricade: present ONE error type for every non-absent load
    # failure. `load_manifest` already raises `ManifestError`; a lock timeout
    # (`TimeoutError`) or an I/O failure (`OSError`, e.g. permission denied)
    # is converted here too, so the dispatch caller's `except ManifestError`
    # gives the structured fail-closed path (with manifest_path) rather than
    # the generic catch-all that loses the path (review I-/M-1, ADR-RT-005).
    try:
        acquire_shared_lock(handle.fileno())
        try:
            # Read through the LOCK-OWNER handle and hand the bytes to
            # the parser. `load_manifest(path)` would re-open the path —
            # a second handle that cannot read the mandatorily-locked
            # region on Windows (R34 C-1; sibling of the audit/query.py
            # single-handle fix).
            manifest = load_manifest(
                path, skill_id=GLOBAL_SKILL_ID, raw=handle.read()
            )
        finally:
            release_lock(handle.fileno())
    except ManifestError:
        raise
    except (TimeoutError, OSError) as exc:
        raise ManifestError(
            f"{path}: could not read global rules manifest: {exc}"
        ) from exc
    finally:
        handle.close()

    if manifest.tail_checks:
        offending = [tc.name for tc in manifest.tail_checks]
        raise ManifestError(
            f"{path}: global rules manifest must not declare [[tail_check]] "
            f"(global manifest is [[rules]]-only per ADR-RT-018 §2); found "
            f"{len(offending)}: {offending}"
        )

    return manifest


# Default shipped global manifest (P41-C03, ADR-RT-018 §1). Mirrors the way
# `__main__._INIT_STUB_TEMPLATE` scaffolds a per-skill manifest and the way
# ADR-CS-003 ships a default contract registry: a stock install gets
# cross-cutting enforcement out of the box. The grammar forbids an empty
# `[[rules]]` array (manifest._validate_rules), so the default must carry at
# least one genuinely cross-cutting rule — the operator panic kill-switch is
# the natural seed: an emergency halt should apply to EVERY skill, it is
# warn-mode (zero enforcement risk), and it is the proven Slice H rule. The
# remaining cross-cutting dogfood rules migrate here in P41-C04; this is only
# the seed. WARN-mode; promotion to block is gated by ADR-RT-017.
# Raw string: the migrated cross-cutting rules (P41-C04) carry regex configs
# whose backslashes must reach the written file verbatim (TOML `\\.` → regex
# `\.`). A raw literal lets the TOML be pasted exactly as it lived in
# gate-enforcement/SKILL.rules.toml — a behaviour-preserving move (Fowler), no
# double-escaping drift. The 6 rules below were migrated from the per-skill
# dogfood manifest per the user's cross-cutting/project-local split (2026-05-30);
# `expect-parallel-agent-dispatch` + the output-md tail-check stayed project-local.
_DEFAULT_GLOBAL_RULES_TEMPLATE = r"""schema_version = 1
description = "GVM global cross-cutting rules (framework default, ADR-RT-018). Applies to every enabled skill. Carries the operator panic kill-switch + the cross-cutting subset of the methodology rules (shared rule 1 activation-logging, shared rule 28 triage, phantom-gate write check, specs MD<->HTML pairing + Changelog discipline). Per-skill rules of the same name override these (per-skill wins, audited as global-rule-overridden)."

# Operator emergency-halt: while a `GVM_PANIC` sentinel file exists (relative
# to the dispatch cwd), every PreToolUse:Write trips this rule. WARN-mode.
[[rules]]
name = "panic-sentinel-halts-writes"
event = "PreToolUse:Write"
enforcement = "warn"
on_error = "continue"
failure_mode = "other"
gated_artefact_or_tool = "Write (operator panic kill-switch)"
description = "While a `GVM_PANIC` sentinel file exists (relative to the dispatch cwd), every PreToolUse:Write trips this rule. Operator emergency-halt via the artefact-existence predicate (must_exist=false). Plugin-wide default per ADR-RT-018."

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "GVM_PANIC"

# shared rule 1 activation-logging is carried here SOLELY by the citation-level
# rule below (`cited-expert-must-be-logged`). The Read-anchored variant
# (`log-expert-after-expert-reference-read`) was REMOVED from the global manifest
# on 2026-06-05: a bare `Read` of an expert-reference file cannot distinguish
# grounding (which owes a log-expert.py call) from inspection (which does not), so
# at GLOBAL scope it false-fired on every non-pipeline session (e.g. a build/debug
# session that merely opened the roster). The citation rule covers the real
# failure — citing an expert in a written output without logging it — and
# self-limits to genuine grounding outputs, so it stays silent outside the
# pipeline. Re-homing the Read proxy into the grounding pipeline skills'
# (doc-write/code-review/…) own manifests is forward-noted (specs/forward-notes.md
# §dogfood-2026-06-05); it must NOT return to global or to any project that also
# runs non-grounding sessions (gate-enforcement included).

# shared rule 1 (citation level) — every expert cited in a freshly-written panel
# table must have a positional log-expert.py activation. STAYS WARN until its D2
# gate clears (a real enabled-root captured log-expert.py call), even in the
# global manifest — global residence does not bypass ADR-RT-017.
[[rules]]
name = "cited-expert-must-be-logged"
event = "PostToolUse:Write"
enforcement = "warn"
on_error = "continue"
failure_mode = "silent-skip"
gated_artefact_or_tool = "shared rule 1 activation-logging (citation level)"
description = "Every expert cited in a freshly-written session output (expert-panel table row `| Name | *Work* |`) must have a positional log-expert.py activation call for its canonical name within 30 records. Citation-level refinement of GE-1. WARN-mode; promotion to block gated on a real captured log-expert.py call (D2)."

[rules.predicate]
type = "citation-extraction"

[rules.predicate.config]
path_in_payload = "tool_input.file_path"
citation_pattern = "\\|\\s*([A-Z][A-Za-z.,&'\\- ]+?)\\s*\\|\\s*\\*"
allowed_expert_roster_path = "~/.claude/skills/gvm-design-system/references"
resolver_scripts_dir = "~/.claude/skills/gvm-design-system/scripts"
within_next_n_calls = 30
expected_log_command_match = { command_regex = "log-expert\\.py\\s+\\S+\\s+\\S+\\s+[\"']?${captured}" }

# shared rule 28 (review-finding triage is user-owned) — a Write carrying a
# [Critical]/[Important] finding requires an AskUserQuestion before any later
# Write carries fix/defer/dismiss. Surface-agnostic; process-doc paths denylisted.
[[rules]]
name = "disposition-write-requires-auq-after-finding"
event = "Stop"
enforcement = "warn"
on_error = "continue"
failure_mode = "triage-bypass"
gated_artefact_or_tool = "review finding triage (shared rule 28)"
description = "Every Write carrying a `[Critical]` or `[Important]` finding marker requires an AskUserQuestion record before any subsequent Write carries `fix`/`defer`/`dismiss`. Mechanically enforces shared rule 28 against the session audit log."

[rules.predicate]
type = "triage-bypass"

[rules.predicate.config]
finding_marker_regex = "\\[(Critical|Important)\\]"
disposition_marker_regex = "\\b(fix|defer|dismiss)\\b"
require_ask_user_question_between = true
arg_path_denylist = [
    "build/prompts/**",
    "build/handovers/**",
    "specs/**",
    "code-review/**",
    "design-review/**",
    "reviews/**",
]

# phantom-gate guard (the framework's core failure mode) — a claimed Write must
# produce a file on disk with mtime within the session window. Generic; no
# project-specific path.
[[rules]]
name = "write-must-actually-produce-file"
event = "PostToolUse:Write"
enforcement = "warn"
on_error = "continue"
failure_mode = "contract-drift"
gated_artefact_or_tool = "Write"
description = "Every PostToolUse:Write must produce a file on disk whose mtime falls within 3600s of session_start_ts. Closes the phantom-gate loop for the Write tool."

[rules.predicate]
type = "side-effect"

[rules.predicate.config]
after_tool = "Write"
target_path_from_arg = "file_path"
expected_change = "modified"
within_seconds = 3600

# MD<->HTML pairing discipline (every GVM project produces specs/*.md with HTML
# companions via /gvm-tech-spec). Catches "MD updated, HTML forgotten".
[[rules]]
name = "specs-md-must-have-html-companion"
event = "Stop"
enforcement = "warn"
on_error = "continue"
failure_mode = "coverage-gap"
gated_artefact_or_tool = "specs/*.md <-> specs/*.html paired surfaces"
description = "Every Write to specs/*.md must be followed by a Write to its .html sibling within 20 subsequent Writes. Catches MD-HTML drift proactively at session end."

[rules.predicate]
type = "paired-file"

[rules.predicate.config]
primary_path_arg = "file_path"
# Arg-match glob (`primary_arg_glob`; ADR-PG-004 names the mode in the key).
# `paired-file` matches it against the RAW `file_path` arg, which the host
# records as an ABSOLUTE path. Since the matcher is relative-tolerant and
# segment-anchored (path-glob-semantics ADR-PG-003), a bare relative
# `specs/*.md` matches an absolute `/…/specs/x.md` at the `/specs/` boundary
# and excludes paths with no `/specs/` component (e.g. `build/**/*.md`) — the
# P4-C06b "silently dead relative glob" trap is structurally gone, so the
# former `*/` prefix is no longer needed. Over-match caution (ADR-PG-003):
# fnmatch `*` spans `/`, so a NESTED `specs/<sub>/*.md` also matches; GVM
# specs dirs are flat in practice and the rule is warn-mode (advisory), so a
# stray nested anchor is tolerable noise, not a block.
primary_arg_glob = "specs/*.md"
primary_suffix = ".md"
pair_suffix = ".html"
within_next_n_writes = 20

# shared rule 22 (Changelog discipline) — every spec under specs/ (except the
# free-form forward-notes.md) must carry a ## Changelog section at session end.
[[rules]]
name = "specs-md-must-have-changelog-section"
event = "Stop"
enforcement = "warn"
on_error = "continue"
failure_mode = "coverage-gap"
gated_artefact_or_tool = "specs/*.md ## Changelog section (shared rule 22)"
description = "Every spec under specs/ (except forward-notes.md) must contain a `## Changelog` section at session end. Catches Changelog-authoring slips against shared rule 22."

[rules.predicate]
type = "content-shape"

[rules.predicate.config]
on_missing_file = "skip"
path_glob = "specs/[!f]*.md"
must_contain = "## Changelog"
"""


@dataclasses.dataclass(frozen=True)
class DeprecatedKeyFinding:
    """A manifest rule whose predicate config carries a **deprecated** config
    key (ADR-PG-004). ``suggested`` is the canonical replacement the operator
    should rename to.

    Supersedes the P4-C06b ``StaleGlobFinding`` (ADR-PG-005). The original
    detector fired only on a *relative* ``primary_path_glob`` — the
    "silently dead glob" symptom that ADR-PG-003 dissolved (the arg-match
    matcher is now relative-tolerant, so the glob is not dead). What remains is
    the deprecated **key name**, and the rename is symmetric across both
    arg-match keys (``primary_path_glob``→``primary_arg_glob``,
    ``path_denylist``→``arg_path_denylist``). Glob shape is irrelevant; the
    finding is about the key."""

    rule_name: str
    deprecated_key: str
    suggested: str


def detect_deprecated_keys(manifest_text: str) -> list[DeprecatedKeyFinding]:
    """Find rules in ``manifest_text`` whose predicate config carries a
    deprecated config key (ADR-PG-005, supersedes ``detect_stale_paired_globs``).

    Single-source (Hunt & Thomas, shared rule 29): the deprecated-key→canonical
    mapping is NOT re-declared here. Each predicate that has deprecations
    exports a module-level ``DEPRECATED_KEYS`` map — the *same* map
    ``manifest._validate_predicate`` consumes for loader-time normalisation. This
    detector resolves each rule's ``predicate.type`` through the predicate
    ``REGISTRY`` and reads that module's ``DEPRECATED_KEYS``. A future
    deprecation extends a predicate's own map and this detector picks it up with
    no change here. Today: ``paired-file`` (``primary_path_glob``) and
    ``triage-bypass`` (``path_denylist``); other predicates declare none and are
    skipped. Glob shape is never inspected — the deprecation is about the key.

    Pure — no I/O; the caller reads the manifest file. A malformed manifest
    returns ``[]`` (malformed TOML is fail-closed by ``load_global_rules``
    elsewhere; the warning path must not crash on it)."""
    try:
        doc = tomllib.loads(manifest_text)
    except tomllib.TOMLDecodeError:
        return []
    findings: list[DeprecatedKeyFinding] = []
    rules = doc.get("rules")
    if not isinstance(rules, list):
        return []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        predicate = rule.get("predicate")
        if not isinstance(predicate, dict):
            continue
        ptype = predicate.get("type")
        module = _PREDICATE_REGISTRY.get(ptype) if isinstance(ptype, str) else None
        if module is None:
            continue
        deprecated_map = getattr(module, "DEPRECATED_KEYS", None)
        if not deprecated_map:
            continue
        config = predicate.get("config")
        if not isinstance(config, dict):
            continue
        rule_name = str(rule.get("name", "<unnamed>"))
        for old_key, canonical in deprecated_map.items():
            if old_key in config:
                findings.append(
                    DeprecatedKeyFinding(
                        rule_name=rule_name,
                        deprecated_key=old_key,
                        suggested=canonical,
                    )
                )
    return findings


def bootstrap_global_rules(path: Path, *, force: bool = False) -> bool:
    """Write the default global manifest to ``path``.

    By default writes iff ``path`` does not exist; returns ``True`` if the
    default was written, ``False`` if a manifest was already present (no
    clobber — operator edits survive). The atomic write mirrors the
    registry/config writers (``_atomic.atomic_write_bytes``), mode 0o644
    because the manifest is operator-editable config, not a secret.

    ``force=True`` overwrites an existing manifest with the current shipped
    template and always returns ``True``. This is the supported remedy for
    install drift: ``bootstrap_global_rules`` writes only on first init, so a
    template that evolves after an install (renamed config keys, an improved
    glob, a removed rule) never reaches an already-initialised manifest. Rather
    than hand-patching the stale copy (which silently re-creates the drift), the
    operator runs ``gvm-hooks init-global --force`` to re-sync. The atomic
    write means a concurrent dispatch read never sees a half-written file.

    Invoked ONLY on an explicit operator action (``gvm-hooks init-global``),
    never at dispatch entry: auto-recreating at dispatch would make absence
    unobservable and defeat the ``global-manifest-absent`` audit (ADR-RT-018
    §4). The dispatch loop only ever READS this file.
    """
    if path.exists() and not force:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, _DEFAULT_GLOBAL_RULES_TEMPLATE.encode("utf-8"), mode=0o644)
    return True
