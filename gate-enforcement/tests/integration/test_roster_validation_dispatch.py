"""TC-VAL-6 — outside-in acceptance tests for the roster-validation hook.

Gate-enforcement chunk: P9-C01 (roster-validation contract cleanup).

Drives the full `gvm_hooks` 8-stage dispatch end-to-end against the
`gvm-design-system` `SKILL.rules.toml` manifest (the P35-C02 gvm-plugin
deliverable). Each test pipes a Claude-Code-shaped
`PostToolUse:Write`/`Edit` payload pointing at a `tmp_path`
roster fixture to `python -m gvm_hooks dispatch`, then asserts BOTH the exit
code (block vs allow) AND the audit record's `outcome` / `reason` / `rule_name`
— the two together are the observable surface confirming the `roster-validation`
predicate evaluated (hook-integration spec §8).

The dispatch manifest is **rendered from the real deliverable manifest's
rules** — only `[rules.predicate.config]` is swapped for test paths. A missing
or malformed `SKILL.rules.toml` therefore makes every test here go Red, which
is the TDD-1 outside-in acceptance contract for the gate-enforcement
integration of the P35-C02 gvm-plugin deliverable.

Subprocess-driven via the PYTHONPATH-injection pattern of
`test_dispatch_e2e.py`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src"

# Shared cross-tree paths (Hunt & Thomas DRY) — single source of truth in
# `tests/_paths.py`. `_REAL_MANIFEST` points at the live P35-C02 gvm-plugin deliverable
# manifest in the plugin source tree; `_RESOLVER_SCRIPTS_DIR` is the directory
# `validate_file` (P31-C01) lives in, passed as the predicate's
# `resolver_scripts_dir` so dispatch reaches the real validator.
from _paths import REAL_MANIFEST as _REAL_MANIFEST  # noqa: E402
from _paths import RESOLVER_SCRIPTS_DIR as _RESOLVER_SCRIPTS_DIR  # noqa: E402


# --- Roster fixtures (mirror P31-C01 / P35-C01 validator-test fixtures) ----

_F = chr(96) * 3  # ``` — fence for a roster-entry block

_EXPERT_TABLE = (
    "| Authority | Publication | Breadth | Adoption | Currency | Classification |\n"
    "|---|---|---|---|---|---|\n"
    "| 5 | 5 | 5 | 5 | 5 | Canonical |\n"
)
_WORK_TABLE = (
    "| Specificity | Depth | Currency | Influence | Classification |\n"
    "|---|---|---|---|---|\n"
    "| 5 | 5 | 4 | 5 | Canonical |\n"
)

# A roster file fully clean under the P30-C03 / P31-C01 structural checks.
_CLEAN_ROSTER = f"""---
tier: "2a"
file-id: "domain/refactoring.md"
activation-signal: "refactoring"
---

# Refactoring — Domain Specialist

## Martin Fowler — Refactoring

{_F}roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler"]
tier: "2a"
classification: "Canonical"
activation-signals: ["refactoring", "code smell"]
{_F}

{_EXPERT_TABLE}
{_WORK_TABLE}
### Role

Fowler grounds refactoring reviews.
"""

# `classification` removed — a missing-required-field schema violation
# (kind == "schema_violation", which blocks per ADR-004 / ADR-405).
_BAD_ROSTER = _CLEAN_ROSTER.replace('classification: "Canonical"\n', "")

# TDD-3 realistic-fixture variant (parsing domain): non-ASCII + trailing
# whitespace — data shapes a happy-path fixture omits.
_UNICODE_BAD_ROSTER = _BAD_ROSTER.replace(
    "Fowler grounds refactoring reviews.",
    "Fowler grounds refactoring reviews — café, naïve, 日本語の専門知識.   \n"
    "Trailing-whitespace line below.\t  ",
)


# --- Manifest rendering ---------------------------------------------------


def _emit_manifest(doc: dict) -> str:
    """Re-emit a parsed manifest dict as TOML.

    `tomllib` is read-only and the stdlib has no TOML writer; this hand-emits
    the constrained `SKILL.rules.toml` shape (top-level scalars + `[[rules]]`
    with string fields + a `[rules.predicate]` / `[rules.predicate.config]`
    sub-table). `json.dumps` produces a valid TOML basic string for every
    scalar — TOML basic-string escaping is a superset-compatible subset of
    JSON string escaping for the path/glob values used here.
    """
    lines: list[str] = [f"schema_version = {doc['schema_version']}"]
    if "description" in doc:
        lines.append(f"description = {json.dumps(doc['description'])}")
    lines.append("")
    for rule in doc["rules"]:
        lines.append("[[rules]]")
        # Emit every string-valued rule field generically — including any
        # optional field a future manifest revision adds (`description`,
        # `source_section`) — so the rendered test manifest never silently
        # diverges from the real deliverable. A non-string, non-`predicate`
        # field is unsupported by this constrained emitter: fail loud rather
        # than drop it (McConnell — defensive boundary).
        for key, value in rule.items():
            if key == "predicate":
                continue
            if not isinstance(value, str):
                raise ValueError(
                    f"_emit_manifest: rule field {key!r} has unsupported type "
                    f"{type(value).__name__}; the emitter handles string rule "
                    f"fields plus the [rules.predicate] table only"
                )
            lines.append(f"{key} = {json.dumps(value)}")
        lines.append("")
        predicate = rule["predicate"]
        lines.append("[rules.predicate]")
        lines.append(f"type = {json.dumps(predicate['type'])}")
        lines.append("")
        lines.append("[rules.predicate.config]")
        for ckey, cval in predicate["config"].items():
            if isinstance(cval, list):
                inner = ", ".join(json.dumps(item) for item in cval)
                lines.append(f"{ckey} = [{inner}]")
            else:
                lines.append(f"{ckey} = {json.dumps(cval)}")
        lines.append("")
    return "\n".join(lines) + "\n"


def _render_test_manifest(
    skill_folder: Path,
    *,
    roster_root: Path,
    roster_globs: list[str],
) -> None:
    """Write a `SKILL.rules.toml` into `skill_folder` carrying the real
    deliverable's rules with `[rules.predicate.config]` swapped for test
    paths.

    Reads the real `SKILL.rules.toml` — before the P35-C02 gvm-plugin deliverable exists
    this raises `FileNotFoundError`, taking every test in this file Red
    (the TDD-1 outside-in contract)."""
    doc = tomllib.loads(_REAL_MANIFEST.read_text(encoding="utf-8"))
    for rule in doc["rules"]:
        rule["predicate"]["config"] = {
            "resolver_scripts_dir": str(_RESOLVER_SCRIPTS_DIR),
            "roster_root": str(roster_root),
            "roster_globs": list(roster_globs),
        }
    skill_folder.mkdir(parents=True, exist_ok=True)
    (skill_folder / "SKILL.rules.toml").write_text(
        _emit_manifest(doc), encoding="utf-8"
    )


# --- Subprocess + fixture helpers (pattern: test_dispatch_e2e.py) ---------


def _run_dispatch(
    *, payload: dict, cwd: Path, env_extra: dict[str, str]
) -> subprocess.CompletedProcess[bytes]:
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(_SRC_ROOT)
    )
    env = {**os.environ, "PYTHONPATH": pythonpath}
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", "dispatch"],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=str(cwd),
        timeout=30,
        check=False,
    )


def _write_config(config: Path, *, enabled_roots: list[Path]) -> None:
    config.parent.mkdir(parents=True, exist_ok=True)
    roots_literal = ", ".join(f'"{r.as_posix()}"' for r in enabled_roots)
    config.write_text(
        f"schema_version = 1\nenabled_roots = [{roots_literal}]\n",
        encoding="utf-8",
    )


def _make_env(*, config: Path, registry: Path, audit: Path) -> dict[str, str]:
    return {
        "GVM_CONFIG_PATH": str(config),
        "GVM_REGISTRY_PATH": str(registry),
        "GVM_AUDIT_PATH": str(audit),
    }


def _read_audit_records(audit_path: Path) -> list[dict]:
    text = audit_path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _payload(*, event: str, tool: str, file_path: str) -> dict:
    """A Claude-Code `PostToolUse:<tool>` payload pointing at `file_path`."""
    return {
        "hook_event_name": event,
        "tool_name": tool,
        "tool_input": {"file_path": file_path},
        "tool_response": {},
        "session_id": "sess-val6",
    }


def _write_roster(roster_root: Path, content: str, rel: str) -> Path:
    target = roster_root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target.resolve()


def _setup(tmp_path: Path, *, roster_globs: list[str]) -> dict:
    """Build the config + skill folder + manifest + audit/registry paths."""
    enabled_root = tmp_path / "skills"
    skill_folder = enabled_root / "gvm-design-system"
    roster_root = tmp_path / "references"
    roster_root.mkdir(parents=True, exist_ok=True)
    _render_test_manifest(
        skill_folder, roster_root=roster_root, roster_globs=roster_globs
    )
    gvm = tmp_path / "gvm"
    config = gvm / "config.toml"
    _write_config(config, enabled_roots=[enabled_root])
    return {
        "skill_folder": skill_folder,
        "roster_root": roster_root,
        "env": _make_env(
            config=config,
            registry=gvm / "registered-skills.json",
            audit=gvm / "hook-audit.jsonl",
        ),
        "audit": gvm / "hook-audit.jsonl",
    }


# --- TC-VAL-6-01 — Write event ------------------------------------------


def test_val6_01_write_blocks_schema_violation(tmp_path):
    """TC-VAL-6-01: a `PostToolUse:Write` to a roster file with a
    `schema_violation` blocks — exit 1, audit `outcome=block`, the
    `roster-validation-on-write` rule named, `reason` names the violation."""
    ctx = _setup(tmp_path, roster_globs=["*.md", "domain/*.md"])
    bad = _write_roster(ctx["roster_root"], _BAD_ROSTER, "architecture-specialists.md")

    result = _run_dispatch(
        payload=_payload(event="PostToolUse", tool="Write", file_path=str(bad)),
        cwd=ctx["skill_folder"],
        env_extra=ctx["env"],
    )

    assert result.returncode == 1, result.stderr.decode("utf-8", "replace")
    records = _read_audit_records(ctx["audit"])
    assert len(records) == 1
    record = records[0]
    assert record["outcome"] == "block"
    assert record["event"] == "PostToolUse:Write"
    assert record["rule_name"] == "roster-validation-on-write"
    assert "blocking roster violation" in record["reason"]


def test_val6_01_write_passes_clean_roster(tmp_path):
    """TC-VAL-6-01 (clean half): a `PostToolUse:Write` to a clean roster file
    passes — exit 0, audit `outcome=pass`, `pass_kind=active`."""
    ctx = _setup(tmp_path, roster_globs=["*.md", "domain/*.md"])
    clean = _write_roster(
        ctx["roster_root"], _CLEAN_ROSTER, "architecture-specialists.md"
    )

    result = _run_dispatch(
        payload=_payload(event="PostToolUse", tool="Write", file_path=str(clean)),
        cwd=ctx["skill_folder"],
        env_extra=ctx["env"],
    )

    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    record = _read_audit_records(ctx["audit"])[0]
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "active"
    assert record["rule_name"] == "roster-validation-on-write"


# --- TC-VAL-6-02 — Edit event -------------------------------------------


def test_val6_02_edit_blocks_schema_violation(tmp_path):
    """TC-VAL-6-02: the hook fires on a `PostToolUse:Edit` event too — the
    second `[[rules]]` entry (`roster-validation-on-edit`) covers Edit."""
    ctx = _setup(tmp_path, roster_globs=["*.md", "domain/*.md"])
    bad = _write_roster(ctx["roster_root"], _BAD_ROSTER, "architecture-specialists.md")

    result = _run_dispatch(
        payload=_payload(event="PostToolUse", tool="Edit", file_path=str(bad)),
        cwd=ctx["skill_folder"],
        env_extra=ctx["env"],
    )

    assert result.returncode == 1, result.stderr.decode("utf-8", "replace")
    record = _read_audit_records(ctx["audit"])[0]
    assert record["outcome"] == "block"
    assert record["event"] == "PostToolUse:Edit"
    assert record["rule_name"] == "roster-validation-on-edit"


# --- TC-VAL-6-03 — event-keyed, not skill-keyed --------------------------


def test_val6_03_fires_on_nested_domain_write(tmp_path):
    """TC-VAL-6-03: a roster-file Write a skill such as `gvm-experts` would
    issue (a nested `domain/*.md` entry-format file) still fires the hook —
    the rule is keyed on the Write/Edit *event*, not the editing skill
    (ADR-403). Precondition: cwd resolves to the `gvm-design-system` skill
    folder, which `_setup` establishes."""
    ctx = _setup(tmp_path, roster_globs=["*.md", "domain/*.md"])
    bad = _write_roster(ctx["roster_root"], _BAD_ROSTER, "domain/refactoring.md")

    result = _run_dispatch(
        payload=_payload(event="PostToolUse", tool="Write", file_path=str(bad)),
        cwd=ctx["skill_folder"],
        env_extra=ctx["env"],
    )

    assert result.returncode == 1, result.stderr.decode("utf-8", "replace")
    record = _read_audit_records(ctx["audit"])[0]
    assert record["outcome"] == "block"
    assert record["rule_name"] == "roster-validation-on-write"


# --- ADR-406 — a non-roster Write is a vacuous pass ----------------------


def test_non_roster_write_is_vacuous_pass(tmp_path):
    """A `PostToolUse:Write` to a path matching no `roster_globs` pattern is a
    vacuous pass — `validate_file` is never called (ADR-406)."""
    ctx = _setup(tmp_path, roster_globs=["domain/*.md"])  # *.md root NOT included
    stray = _write_roster(ctx["roster_root"], _CLEAN_ROSTER, "notes.txt")

    result = _run_dispatch(
        payload=_payload(event="PostToolUse", tool="Write", file_path=str(stray)),
        cwd=ctx["skill_folder"],
        env_extra=ctx["env"],
    )

    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    record = _read_audit_records(ctx["audit"])[0]
    assert record["outcome"] == "pass"
    assert record["pass_kind"] == "vacuous"


# --- TDD-3 realistic-fixture variant (parsing domain) --------------------


def test_val6_blocks_unicode_trailing_whitespace_roster(tmp_path):
    """TDD-3: a roster file with mixed Unicode + trailing whitespace and a
    schema violation still blocks end-to-end through `dispatch()` — the edge
    shapes do not mask the violation."""
    ctx = _setup(tmp_path, roster_globs=["*.md", "domain/*.md"])
    bad = _write_roster(
        ctx["roster_root"], _UNICODE_BAD_ROSTER, "domain/refactoring.md"
    )

    result = _run_dispatch(
        payload=_payload(event="PostToolUse", tool="Write", file_path=str(bad)),
        cwd=ctx["skill_folder"],
        env_extra=ctx["env"],
    )

    assert result.returncode == 1, result.stderr.decode("utf-8", "replace")
    record = _read_audit_records(ctx["audit"])[0]
    assert record["outcome"] == "block"
    assert "blocking roster violation" in record["reason"]
