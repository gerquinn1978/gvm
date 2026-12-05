"""`python -m gvm_hooks` CLI entry — P2-C05 wholesale rewrite.

Wholesale-replaces the P1-C07 spike (Fowler Replace Algorithm). Adds
`init`, `opt-out`, and `unregister` subcommands per ADR-RA-002 + the
ADR-RT-009 unregister safety valve. Preserves the `dispatch` subcommand
verbatim from the spike — full 8-stage wiring is owned by P2-C08; the
spike's env-var path wiring continues to drive smoke tests.

No `argparse` dependency: manual subcommand dispatch keeps the binary
small and the failure paths obvious (Brooks conceptual integrity with
the spike).

P2-C07 adds `repair-config` per ADR-RT-008c — the actuator the
`load_config` ConfigError points at.

Out of scope (deferred):
- `validate <skill_path>` subcommand → ADR-RT-010 mandates it but no
  Phase-2 chunk owns it.
- Stage-0 `load_config` integration into `dispatch` → P2-C08.
- Auto-registration at stage 3 → P2-C08.
"""

from __future__ import annotations

import os
import re
import sys
import tomllib
from pathlib import Path

from gvm_hooks._atomic import atomic_write_bytes
from gvm_hooks._global_rules import bootstrap_global_rules, detect_deprecated_keys
from gvm_hooks._paths import (
    UTF8_BOM,
    default_config_path,
    default_global_rules_path,
    default_registry_path,
)
from gvm_hooks.observability.cli import (
    audit_handler,
    status_handler,
    validate_handler,
    visibility_handler,
)
from gvm_hooks.registry import load_registry, unregister_skill
from gvm_hooks.runtime import dispatch as runtime_dispatch
from gvm_hooks.skill_resolution import (
    SKILL_NO_RULES_FILENAME,
    SKILL_RULES_FILENAME,
    has_manifest,
)


# --- Stub template (per ADR-RA-002 — single source) ----------------------

_INIT_STUB_TEMPLATE = """\
schema_version = 1
description = "TODO: describe what this skill enforces"

[[rules]]
name = "example-rule"
event = "PreToolUse:Read"
enforcement = "block"
failure_mode = "schema-discipline"
gated_artefact_or_tool = "Read"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = true
path = "TODO: replace with the artefact path this rule gates"
"""


_USAGE = (
    "usage: python -m gvm_hooks <subcommand> [...]\n"
    "subcommands:\n"
    "  init <skill_path>           scaffold SKILL.rules.toml\n"
    "  init-global [--force]       write the default global rules manifest to the GVM home; --force re-syncs a drifted manifest (ADR-RT-018)\n"
    "  opt-out <skill_path>        touch SKILL.no-rules marker\n"
    "  enable <root_path>          add a directory to enabled_roots in config.toml\n"
    "  unregister <skill_id>       remove a skill from the registry\n"
    "  repair-config [--yes]       remove broken enabled_roots entries\n"
    "  status [--since DUR] [--exit-on-error] [--json]   summary report; exit 1 on error\n"
    "  audit [--since DUR] [--outcome X] [--skill S] [--rule R] [--limit N] [--json]\n"
    "                              query the audit log (GE-26, Slice A2)\n"
    "  visibility emit             UserPromptSubmit hook entry (stdin payload; GE-33, Slice J)\n"
    "  visibility confirm-ready    set [visibility].surface_ready = true (GE-34, Slice J)\n"
    "  dispatch                    run the hook dispatch loop (stdin payload)\n"
    "  fire                        MVP-1 dogfood entry — write one observability record (stdin payload)\n"
    "  predicates lint             ADR-RA-012 schema invariant lint (AST-only; CI-blocking)\n"
    "  migrate <skill_path> [--also-scan <path>]...\n"
    "                              scan prose for contract-shaped sentences and emit draft manifest (GE-19/20)\n"
    "  precommit [<file>...] [--scan <file>]\n"
    "                              flag contract-shaped prose without a matching manifest entry (GE-22/23)\n"
    "  coverage <skill_dir>        the coverage map: which sections are mechanically enforced vs judgement-only (ADR-RA-011 Check 3)\n"
    "  validate <skill_path>       author-time manifest validation (ADR-RT-010); exit 0 iff clean\n"
    "  new-rule <skill_path> [--finish <draft>] [--target-file <path>]\n"
    "                              scaffold a rule from the template (GE-21, ADR-RA-010)\n"
    "  accept-stale <contract_name>\n"
    "                              record a single-use override to proceed past a failing upstream tail-check (ADR-CS-004)\n"
)


_PREDICATES_USAGE = (
    "usage: python -m gvm_hooks predicates <action> [flags]\n"
    "actions:\n"
    "  lint            run ADR-RA-012 schema invariant checks (L1+L2+L3)\n"
    "    --drift       additionally run ADR-RA-013 spec/code drift checks (D1+D2)\n"
)


_PAIRING_USAGE = (
    "usage: python -m gvm_hooks pairing lint <md-path>\n"
    "  audits MD↔HTML paired-file content equivalence at section-body granularity\n"
)


# Path resolvers single-sourced in `gvm_hooks._paths` (BC-5 fix). Aliased
# here so existing call sites need no structural change.
_default_registry_path = default_registry_path
_default_config_path = default_config_path


# --- Subcommand handlers -------------------------------------------------


def _cmd_init(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: python -m gvm_hooks init <skill_path>\n")
        return 2
    skill_dir = Path(argv[0])
    skill_dir.mkdir(parents=True, exist_ok=True)
    manifest = skill_dir / SKILL_RULES_FILENAME
    if manifest.exists():
        sys.stderr.write(
            f"error: {manifest} already exists; refusing to overwrite. "
            f"Edit the existing manifest or delete it first.\n"
        )
        return 1
    manifest.write_text(_INIT_STUB_TEMPLATE, encoding="utf-8")
    sys.stdout.write(f"wrote stub manifest: {manifest}\n")
    return 0


def _cmd_init_global(argv: list[str]) -> int:
    """Bootstrap the framework-shipped default global rules manifest into the
    GVM home (ADR-RT-018 §1). No skill path — the global manifest is
    framework-owned, sibling to config.toml. Refuses to clobber an existing
    manifest (operator edits survive), mirroring `init`'s no-overwrite posture.

    This is the ONLY path that writes the global manifest; the dispatch loop
    never creates it (auto-recreation would defeat the global-manifest-absent
    audit, ADR-RT-018 §4).

    `--force` re-syncs an already-initialised manifest from the current shipped
    template — the supported remedy for install drift (the default no-clobber
    leaves a stale copy in place when the template evolves)."""
    force = False
    extra = list(argv)
    if "--force" in extra:
        force = True
        extra.remove("--force")
    if extra:
        sys.stderr.write("usage: python -m gvm_hooks init-global [--force]\n")
        return 2
    path = default_global_rules_path()
    wrote = bootstrap_global_rules(path, force=force)
    if force:
        sys.stdout.write(f"re-synced default global rules manifest: {path}\n")
        return 0
    if not wrote:
        # No-clobber (operator edits survive). But warn if the existing
        # manifest carries any deprecated arg-match config key — the
        # source-template rename never reaches an already-initialised install,
        # so nudge the operator to rename it (ADR-PG-005: the deprecated-key
        # detector replaces the P4-C06b stale-glob detector; it fires on the
        # key name regardless of glob shape, across both renamed keys).
        try:
            deprecated = detect_deprecated_keys(path.read_text(encoding="utf-8"))
        except OSError as exc:
            # No silent allow: the deprecated-key scan is advisory, but a read
            # failure here (e.g. permissions) must be surfaced, not swallowed —
            # otherwise the operator sees only the no-clobber refusal and never
            # learns the scan itself could not run.
            sys.stderr.write(
                f"warning: could not read {path} for deprecated-key scan: {exc}\n"
            )
            deprecated = []
        for finding in deprecated:
            sys.stderr.write(
                f"warning: global rule {finding.rule_name!r} uses the "
                f"deprecated key {finding.deprecated_key!r}; rename it to "
                f"{finding.suggested!r} in {path} (path-glob-semantics "
                f"ADR-PG-004).\n"
            )
        sys.stderr.write(
            f"error: {path} already exists; refusing to overwrite. "
            f"Edit the existing manifest or delete it first.\n"
        )
        return 1
    sys.stdout.write(f"wrote default global rules manifest: {path}\n")
    return 0


def _cmd_opt_out(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: python -m gvm_hooks opt-out <skill_path>\n")
        return 2
    skill_dir = Path(argv[0])
    skill_dir.mkdir(parents=True, exist_ok=True)
    if has_manifest(skill_dir):
        sys.stderr.write(
            f"error: {skill_dir / SKILL_RULES_FILENAME} already exists; "
            f"a skill folder cannot have both {SKILL_RULES_FILENAME} and "
            f"{SKILL_NO_RULES_FILENAME} (ADR-RT-008b). Remove the manifest "
            f"first if you intend to opt out.\n"
        )
        return 1
    marker = skill_dir / SKILL_NO_RULES_FILENAME
    marker.touch()
    sys.stdout.write(f"opted out: {marker}\n")
    return 0


def _cmd_unregister(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: python -m gvm_hooks unregister <skill_id>\n")
        return 2
    skill_id = argv[0]
    registry_path = _default_registry_path()
    # registry.unregister_skill is a no-op when the id is absent. The
    # pre-call load_registry surfaces the distinction ("was not registered"
    # vs "unregistered") to the user. There IS a TOCTOU window between
    # this read and the write below — a concurrent process could register
    # or unregister the id between them, making the stdout message stale.
    # The window is acceptable: the message is advisory only, and the
    # filesystem state ends correct regardless (unregister_skill is
    # idempotent under its own lock). If the message ever becomes
    # safety-critical, fold the read inside the same lock window via a
    # new registry helper.
    pre = load_registry(registry_path)
    was_present = skill_id in pre.skills
    unregister_skill(registry_path, skill_id=skill_id)
    if was_present:
        sys.stdout.write(f"{skill_id} unregistered\n")
    else:
        sys.stdout.write(f"{skill_id} was not registered (no-op)\n")
    return 0


def _cmd_fire(argv: list[str]) -> int:
    """P3-C07 MVP-1 dogfood entry. Reads stdin, parses via
    `host_adapter.claude_code`, writes one observability-only audit
    record via `audit.writer.append`. No rule evaluation. Wired into
    Claude Code by patching `~/.claude/settings.json` PreToolUse hook
    (practitioner-applied step — see P3-C07 handover)."""
    if argv:
        sys.stderr.write("usage: python -m gvm_hooks fire < payload.json\n")
        return 2
    # Lazy import keeps cold-start budget intact for the other
    # subcommands; the `fire` path itself pays the import cost.
    from gvm_hooks.cli.fire import main as fire_main

    payload_bytes = sys.stdin.buffer.read()
    return fire_main(payload_bytes)


def _cmd_dispatch(argv: list[str]) -> int:
    """Drives the full 8-stage pipeline (P2-C08). Paths are resolved
    inside `runtime.dispatch` from env vars (GVM_CONFIG_PATH,
    GVM_REGISTRY_PATH, GVM_AUDIT_PATH) with sensible defaults under
    `~/.claude/gvm/`."""
    if argv:
        sys.stderr.write("usage: python -m gvm_hooks dispatch < payload.json\n")
        return 2
    payload_bytes = sys.stdin.buffer.read()
    return runtime_dispatch(payload_bytes)


# --- repair-config -------------------------------------------------------

# Single-line `enabled_roots = ["a", "b", ...]` form, optionally
# followed by an inline `# comment`. Multi-line arrays (bracket on
# its own line) are detected separately and refused with a
# "format unsupported" error rather than corrupted by a partial
# rewrite — atomic-write discipline (McConnell): a partial write to
# config.toml permanently bricks the framework (every hook fires
# fail-closed with "config malformed").
_ENABLED_ROOTS_INLINE = re.compile(
    r"^enabled_roots\s*=\s*\[(?P<body>[^\]\n]*)\](?P<trailer>\s*(?:#[^\n]*)?)$",
    re.MULTILINE,
)


def _read_config_text(path: Path) -> str:
    """Read config.toml as UTF-8 text with single-step BOM stripping.

    R9 C-3 fix: previously `repair-config` and `_cmd_enable` had divergent
    BOM-stripping (one used `read_bytes()` + byte-level prefix check, the
    other used `read_text` + `lstrip('\\ufeff')` which strips ALL leading
    copies). This single helper ensures both subcommands handle the BOM
    identically.

    R10 I-6: catch UnicodeDecodeError and re-raise as a discriminating
    ValueError (mirrors `config.load_config`'s pattern). Without this
    guard, a Latin-1 encoded config produced a raw traceback instead
    of a usable error message.
    """
    raw_bytes = path.read_bytes()
    if raw_bytes.startswith(UTF8_BOM):
        raw_bytes = raw_bytes[len(UTF8_BOM) :]
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"{path}: file is not valid UTF-8 ({exc.reason} at byte {exc.start})"
        ) from exc


def _is_path_broken(raw: str) -> bool:
    expanded = Path(raw).expanduser()
    return not (expanded.is_dir() and os.access(expanded, os.R_OK))


def _atomic_write_text(path: Path, text: str) -> None:
    """Atomic-write a text file with full POSIX durability.

    Thin wrapper over `_atomic.atomic_write_bytes` (P9-C03 DRY closure)
    delegating the lock-write-fsync-rename-fsyncdir durability recipe
    (Kleppmann *DDIA* Ch. 7). This codebase's safety story claims partial
    writes to config.toml permanently brick the framework, so the
    durability primitive matches the registry's exactly.
    """
    atomic_write_bytes(path, text.encode("utf-8"), mode=0o600)


def _cmd_repair_config(argv: list[str]) -> int:
    apply = False
    for arg in argv:
        if arg == "--yes":
            apply = True
        else:
            sys.stderr.write(
                f"usage: python -m gvm_hooks repair-config [--yes]\n"
                f"unknown flag: {arg}\n"
            )
            return 2

    config_path = _default_config_path()
    if not config_path.exists():
        sys.stderr.write(f"error: config file not found: {config_path}\n")
        return 1

    # R12-9: catch the ValueError that `_read_config_text` raises on
    # non-UTF-8 input. Prior behaviour propagated a bare traceback to
    # stderr instead of the structured `error: ... is not valid UTF-8`
    # diagnostic the function emits.
    try:
        raw_text = _read_config_text(config_path)
    except ValueError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1

    try:
        parsed = tomllib.loads(raw_text)
    except tomllib.TOMLDecodeError as exc:
        sys.stderr.write(f"error: failed to parse {config_path}: {exc}\n")
        return 1

    enabled_roots = parsed.get("enabled_roots", [])
    if not isinstance(enabled_roots, list):
        sys.stderr.write(f"error: {config_path}: 'enabled_roots' must be a list\n")
        return 1

    # Refuse to rewrite heterogeneous arrays. Silently dropping
    # non-string elements would mutate config.toml outside this
    # subcommand's documented mandate ("remove broken enabled_roots
    # entries"); a TOML schema mistake the user would otherwise have
    # caught at next load_config would vanish unreported.
    non_strings = [r for r in enabled_roots if not isinstance(r, str)]
    if non_strings:
        sys.stderr.write(
            f"error: {config_path}: 'enabled_roots' contains non-string "
            f"elements ({non_strings!r}); repair-config will not rewrite "
            f"a heterogeneous array. Edit config.toml manually to fix the "
            f"types first.\n"
        )
        return 1

    broken = [r for r in enabled_roots if _is_path_broken(r)]
    if not broken:
        sys.stdout.write("no broken enabled_roots entries; config.toml unchanged\n")
        return 0

    if not apply:
        sys.stdout.write("broken enabled_roots entries (would remove with --yes):\n")
        for entry in broken:
            sys.stdout.write(f"  - {entry}\n")
        sys.stdout.write("re-run with --yes to apply\n")
        return 0

    # Apply mode: locate the inline `enabled_roots = [...]` form and
    # rewrite it. Refuse multi-line arrays — silent corruption beats
    # the user's expectations far worse than a loud refusal.
    match = _ENABLED_ROOTS_INLINE.search(raw_text)
    if match is None:
        sys.stderr.write(
            f"error: {config_path}: 'enabled_roots' uses an unsupported "
            f"multi-line or otherwise non-inline format. "
            f"Edit config.toml manually to remove the broken entries:\n"
        )
        for entry in broken:
            sys.stderr.write(f"  - {entry}\n")
        return 1

    # M-4 fix: derive `kept` from the already-computed `broken` set
    # rather than re-stat every entry (TOCTOU window + double work).
    broken_set = set(broken)
    kept = [r for r in enabled_roots if r not in broken_set]
    new_body = ", ".join(f'"{entry}"' for entry in kept)
    new_line = f"enabled_roots = [{new_body}]"
    new_text = raw_text[: match.start()] + new_line + raw_text[match.end() :]
    _atomic_write_text(config_path, new_text)

    sys.stdout.write("removed broken enabled_roots entries:\n")
    for entry in broken:
        sys.stdout.write(f"  - {entry}\n")
    sys.stdout.write(f"wrote: {config_path}\n")
    return 0


# --- Dispatch table ------------------------------------------------------


def _cmd_enable(argv: list[str]) -> int:
    """Append a path to `enabled_roots` in `~/.claude/gvm/config.toml`.

    The actuator the first-seen-outside-roots stderr warning points at
    (`outside_roots.format_first_seen_warning` per ADR-RT-008c).
    Idempotent: re-running with an already-enabled path is a no-op.
    Refuses to enable a path that doesn't exist on disk (mirrors
    `load_config`'s validation \u2014 enabling a non-directory just bricks
    the framework on the next fire).
    """
    if len(argv) != 1:
        sys.stderr.write("usage: python -m gvm_hooks enable <root_path>\n")
        return 2
    raw = argv[0]
    new_root = Path(raw).expanduser()
    if not new_root.exists():
        sys.stderr.write(
            f"error: {new_root} does not exist on disk; refusing to enable.\n"
        )
        return 1
    if not new_root.is_dir():
        sys.stderr.write(f"error: {new_root} is not a directory; refusing to enable.\n")
        return 1
    config_path = _default_config_path()
    if not config_path.exists():
        # Bootstrap a minimal config rather than refuse \u2014 the user is
        # explicitly opting in to enforcement here.
        config_path.parent.mkdir(parents=True, exist_ok=True)
        body = f'schema_version = 1\nenabled_roots = ["{new_root.as_posix()}"]\n'
        _atomic_write_text(config_path, body)
        sys.stdout.write(f"created: {config_path} with enabled_roots=[{new_root}]\n")
        return 0
    # R12-9: catch ValueError from _read_config_text (non-UTF-8 input)
    # so the structured diagnostic surfaces rather than a bare traceback.
    try:
        raw_text = _read_config_text(config_path)
    except ValueError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    try:
        parsed = tomllib.loads(raw_text)
    except tomllib.TOMLDecodeError as exc:
        sys.stderr.write(f"error: failed to parse {config_path}: {exc}\n")
        return 1
    existing = parsed.get("enabled_roots", [])
    if not isinstance(existing, list):
        sys.stderr.write(f"error: {config_path}: 'enabled_roots' must be a list\n")
        return 1
    # R9 C-3 fix: refuse heterogeneous arrays (mirrors `repair-config`'s
    # guard). Previously `_cmd_enable` silently dropped non-string entries
    # during the string_entries comprehension below, mutating config beyond
    # the subcommand's mandate. Surface the schema error explicitly.
    non_strings = [r for r in existing if not isinstance(r, str)]
    if non_strings:
        sys.stderr.write(
            f"error: {config_path}: 'enabled_roots' contains non-string "
            f"elements ({non_strings!r}); enable will not rewrite a "
            f"heterogeneous array. Edit config.toml manually to fix the "
            f"types first.\n"
        )
        return 1
    new_root_str = new_root.as_posix()
    # Idempotency: compare against the expanded form of every existing entry.
    for entry in existing:
        if Path(entry).expanduser().resolve() == new_root.resolve():
            sys.stdout.write(f"{new_root_str} already in enabled_roots; no change.\n")
            return 0
    # Rewrite using the same single-line form `repair-config` produces.
    match = _ENABLED_ROOTS_INLINE.search(raw_text)
    if match is None:
        sys.stderr.write(
            f"error: {config_path}: 'enabled_roots' uses an unsupported "
            f"multi-line format. Edit config.toml manually to add: "
            f"{new_root_str}\n"
        )
        return 1
    # All entries are strings by the non_strings guard above.
    string_entries = list(existing) + [new_root_str]
    new_body = ", ".join(f'"{e}"' for e in string_entries)
    new_line = f"enabled_roots = [{new_body}]"
    new_text = raw_text[: match.start()] + new_line + raw_text[match.end() :]
    _atomic_write_text(config_path, new_text)
    sys.stdout.write(f"enabled: {new_root_str}\nwrote: {config_path}\n")
    return 0


def _cmd_predicates(argv: list[str]) -> int:
    """`predicates <action>` dispatcher (P4-C01f-a/b/c — ADR-RA-012/013)."""
    if len(argv) < 1:
        sys.stderr.write(_PREDICATES_USAGE)
        return 2
    action = argv[0]
    if action != "lint":
        sys.stderr.write(f"error: unknown predicates action {action!r}\n")
        sys.stderr.write(_PREDICATES_USAGE)
        return 2
    # Parse flags after `lint`. Single recognised flag today: --drift.
    drift = False
    for arg in argv[1:]:
        if arg == "--drift":
            drift = True
        else:
            sys.stderr.write(f"error: unknown flag for `predicates lint`: {arg!r}\n")
            sys.stderr.write(_PREDICATES_USAGE)
            return 2
    # Import locally to keep cold-start budget for unrelated subcommands
    # unaffected (per runtime-substrate ADR-RT-001).
    from gvm_hooks.predicates import REGISTRY
    from gvm_hooks.predicates.lint import (
        drift_lint,
        lint,
        render_drift_report,
        render_report,
    )

    predicates_dir = Path(__file__).resolve().parent / "predicates"
    report = lint(predicates_dir, REGISTRY)
    stdout, stderr = render_report(report)
    sys.stdout.write(stdout)
    if stderr:
        sys.stderr.write(stderr)
    exit_code = report.exit_code

    if drift:
        spec_path = _resolve_spec_path()
        if spec_path is None:
            sys.stderr.write(
                "error: --drift requires `specs/rule-authoring.md` reachable "
                "from the gvm_hooks package; not found. The drift check is a "
                "dev/CI-mode tool that reads the project's spec source. Run "
                "from a source checkout.\n"
            )
            return 1
        drift_report = drift_lint(predicates_dir, REGISTRY, spec_path)
        d_stdout, d_stderr = render_drift_report(drift_report)
        sys.stdout.write(d_stdout)
        if d_stderr:
            sys.stderr.write(d_stderr)
        if drift_report.exit_code != 0:
            exit_code = drift_report.exit_code
    return exit_code


def _resolve_spec_path() -> Path | None:
    """Walk up from this file looking for `specs/rule-authoring.md`.

    The drift check is a dev/CI-mode tool — installed packages do not
    ship `specs/`. Returns None when the spec is unreachable; the
    caller surfaces a clear refusal (per feedback_no_silent_allows).
    """
    here = Path(__file__).resolve()
    for parent in (here, *here.parents):
        candidate = parent / "specs" / "rule-authoring.md"
        if candidate.is_file():
            return candidate
    return None


def _cmd_pairing(argv: list[str]) -> int:
    """`pairing <action>` dispatcher (P4-C01g — MD↔HTML content lint)."""
    if len(argv) < 1:
        sys.stderr.write(_PAIRING_USAGE)
        return 2
    action = argv[0]
    if action != "lint":
        sys.stderr.write(f"error: unknown pairing action {action!r}\n")
        sys.stderr.write(_PAIRING_USAGE)
        return 2
    if len(argv) < 2:
        sys.stderr.write(_PAIRING_USAGE)
        return 2
    md_path = Path(argv[1])
    if not md_path.is_file():
        sys.stderr.write(f"error: MD path not found: {md_path}\n")
        return 2
    from gvm_hooks.pairing.lint import pairing_lint, render_report

    report = pairing_lint(md_path)
    stdout, stderr = render_report(report)
    sys.stdout.write(stdout)
    if stderr:
        sys.stderr.write(stderr)
    return report.exit_code


def _cmd_migrate(argv: list[str]) -> int:
    if not argv:
        sys.stderr.write("error: migrate requires <skill_path>\n")
        return 2
    skill_path = Path(argv[0])
    also_scan: list[Path] = []
    i = 1
    while i < len(argv):
        if argv[i] == "--also-scan":
            if i + 1 >= len(argv):
                sys.stderr.write("error: --also-scan requires a path argument\n")
                return 2
            also_scan.append(Path(argv[i + 1]))
            i += 2
        else:
            sys.stderr.write(f"error: unknown migrate flag {argv[i]!r}\n")
            return 2
    from gvm_hooks.migrate import migrate as _migrate

    try:
        report = _migrate(skill_path, also_scan=tuple(also_scan))
    except (FileNotFoundError, NotADirectoryError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(
        f"Migrated {len(report.auto_rules)} rules; "
        f"{len(report.judgement_rules)} judgement-only; "
        f"{len(report.ambiguous_rules)} ambiguous.\n"
    )
    if report.draft_manifest_path is not None:
        sys.stdout.write(f"Draft manifest: {report.draft_manifest_path}\n")
    return 0


def _cmd_precommit(argv: list[str]) -> int:
    from gvm_hooks.precommit import main as precommit_main

    return precommit_main(argv)


def _cmd_coverage(argv: list[str]) -> int:
    """`gvm-hooks coverage <skill_dir>` — the generated coverage map: which
    sections are mechanically enforced (and by which rules) vs. judgement-only,
    with any manifest/badge conflicts. Read-only. Exits 1 if a visible enforced
    marker has drifted from the manifest, or a section is both enforced and
    judgement-marked (Check 3 / ADR-RA-011)."""
    if len(argv) != 1 or not argv[0]:
        sys.stderr.write("usage: python -m gvm_hooks coverage <skill_dir>\n")
        return 2

    from gvm_hooks.precommit import (
        _load_manifest_result,
        audit_enforced_markers,
        enforcement_map,
    )

    skill_dir = Path(argv[0])
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        sys.stderr.write(f"gvm-hooks coverage: no SKILL.md at {skill_dir}\n")
        return 2
    # F-MANIFEST (R35): load through the single canonical parser so the
    # `isinstance(rules, list)` guard + tuple normalisation (and the
    # TOMLDecodeError-as-warning policy) are applied identically to the hook —
    # a `[rules]` table (valid TOML, wrong shape) must not silently zero the map.
    load_result = _load_manifest_result(skill_dir)
    if load_result.parse_warning is not None:
        sys.stderr.write(f"gvm-hooks coverage: {load_result.parse_warning.message}\n")
        return 2
    manifest = load_result.manifest

    # F-TOCTOU (R35): guard the is_file()->read window; a vanished/rewritten
    # SKILL.md yields a clean error + exit 2, not a traceback.
    try:
        file_lines = skill_md.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, UnicodeDecodeError) as exc:
        sys.stderr.write(f"gvm-hooks coverage: cannot read {skill_md} ({exc})\n")
        return 2

    rows = enforcement_map(file_lines, manifest)
    enforced = sum(1 for r in rows if r[0] == "enforced")
    judged = sum(1 for r in rows if r[0] == "judgement")
    conflicts = sum(1 for r in rows if r[0] == "conflict")
    # Title matches the `coverage` subcommand verb (F-NAMING3, R35).
    sys.stdout.write(f"Coverage map — {skill_dir.name}\n")
    summary = f"  \U0001f512 enforced: {enforced}   \U0001f9e0 judgement: {judged}"
    if conflicts:
        summary += f"   ⚠ conflict: {conflicts}"
    sys.stdout.write(summary + "\n\n")
    _badges = {
        "enforced": "\U0001f512 enforced ",
        "judgement": "\U0001f9e0 judgement",
        "conflict": "⚠ conflict ",
    }
    for status, section, detail in rows:
        badge = _badges.get(status, status)
        sys.stdout.write(f"  {badge}  {section[:44]:44}  {detail}\n")

    drift = audit_enforced_markers(skill_md, file_lines, manifest)
    if drift:
        sys.stdout.write("\n  DRIFT (enforced marker != manifest):\n")
        for w in drift:
            sys.stdout.write(f"    - {w.message}\n")
        return 1
    return 0


def _cmd_new_rule(argv: list[str]) -> int:
    from gvm_hooks.new_rule import main as new_rule_main

    return new_rule_main(argv)


def _cmd_accept_stale(argv: list[str]) -> int:
    """Write a single-use accept-stale override for <contract_name>.

    The user-facing relaxation of the cross-skill consumer-block (ADR-CS-004):
    one marker grants exactly one consumer proceed past a failing upstream
    tail-check. Writes via `consumer_block.add_override` (exclusive flock +
    atomic rename); the next matching consumer dispatch consumes it once.
    """
    from gvm_hooks._paths import default_accept_stale_overrides_path, iso_now
    from gvm_hooks.consumer_block import AcceptStaleOverride, add_override

    if len(argv) != 1 or not argv[0]:
        sys.stderr.write(
            "usage: python -m gvm_hooks accept-stale <contract_name>\n"
            "  writes a single-use override so the next consumer dispatch may\n"
            "  proceed past a failing upstream tail-check for <contract_name>\n"
        )
        return 2

    contract_name = argv[0]
    override = AcceptStaleOverride(contract_name=contract_name, captured_at=iso_now())
    store_path = default_accept_stale_overrides_path()
    try:
        add_override(store_path, override)
    except (OSError, TimeoutError) as exc:
        sys.stderr.write(
            f"gvm-hooks: could not write accept-stale override for "
            f"{contract_name!r} to {store_path} ({exc})\n"
        )
        return 1

    sys.stderr.write(
        f"gvm-hooks: accept-stale override recorded for contract "
        f"{contract_name!r} (single-use; expires 24h after capture)\n"
    )
    return 0


_HANDLERS = {
    "init": _cmd_init,
    "init-global": _cmd_init_global,
    "opt-out": _cmd_opt_out,
    "enable": _cmd_enable,
    "unregister": _cmd_unregister,
    "repair-config": _cmd_repair_config,
    "status": status_handler,
    "audit": audit_handler,
    "visibility": visibility_handler,
    "dispatch": _cmd_dispatch,
    "fire": _cmd_fire,
    "predicates": _cmd_predicates,
    "pairing": _cmd_pairing,
    "migrate": _cmd_migrate,
    "precommit": _cmd_precommit,
    "coverage": _cmd_coverage,
    "validate": validate_handler,
    "new-rule": _cmd_new_rule,
    "accept-stale": _cmd_accept_stale,
}


def _main(argv: list[str]) -> int:
    if len(argv) < 2:
        sys.stderr.write(_USAGE)
        return 2
    subcommand = argv[1]
    handler = _HANDLERS.get(subcommand)
    if handler is None:
        sys.stderr.write(f"error: unknown subcommand {subcommand!r}\n")
        sys.stderr.write(_USAGE)
        return 2
    return handler(argv[2:])


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
