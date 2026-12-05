"""P41-C01 unit tests — global cross-cutting rules manifest (ADR-RT-018).

Covers the loader's branches (present / absent / malformed / tail-check
rejection / realistic fixture / shared-lock coexistence), the audit-record
`rule_source` tag, the registry seen-set, and the outcome-enum additions.
These characterise the units the outside-in acceptance test
(tests/integration/test_global_rules_dispatch.py) drives end-to-end.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from types import MappingProxyType

from gvm_hooks import _global_rules
from gvm_hooks._audit_record import build_full_audit_record
from gvm_hooks._platform import acquire_shared_lock, release_lock
from gvm_hooks._types import CanonicalEvent, DispatchPlanBuilder, Rule
from gvm_hooks.errors import ManifestError

_RULES_ONLY = """\
schema_version = 1

[[rules]]
name = "global-guard"
event = "PreToolUse:Write"
enforcement = "warn"
failure_mode = "other"
gated_artefact_or_tool = "Write"

[rules.predicate]
type = "artefact-existence"

[rules.predicate.config]
must_exist = false
path = "/nonexistent/sentinel"
"""

# A well-formed [[tail_check]] (content-shape is stateless — passes
# load_manifest's reachability check) so the loader's OWN rejection fires,
# not a load_manifest schema error.
_WITH_TAIL_CHECK = (
    _RULES_ONLY
    + """
[[tail_check]]
name = "author-attribution"
artefact = "output.md"
[tail_check.assertion]
type = "content-shape"
[tail_check.assertion.config]
must_contain = "[Author:"
"""
)


def _write(path: Path, text: str, *, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding)
    return path


# --- loader: present / absent -------------------------------------------


def test_load_present_returns_manifest(tmp_path: Path) -> None:
    path = _write(tmp_path / "global.rules.toml", _RULES_ONLY)
    manifest = _global_rules.load_global_rules(path)
    assert manifest is not None
    assert [r.name for r in manifest.rules] == ["global-guard"]
    assert manifest.skill_id == _global_rules.GLOBAL_SKILL_ID


def test_load_absent_returns_none(tmp_path: Path) -> None:
    # Absence is signalled by None (NOT an exception) so the caller can run
    # the audited first-seen path rather than fail-closing.
    assert _global_rules.load_global_rules(tmp_path / "does-not-exist.toml") is None


# --- loader: fail-closed branches ---------------------------------------


def test_load_malformed_toml_raises(tmp_path: Path) -> None:
    path = _write(tmp_path / "global.rules.toml", "schema_version = 1\n[[rules\n")
    with pytest.raises(ManifestError):
        _global_rules.load_global_rules(path)


def test_load_open_oserror_raises_manifest_error(tmp_path: Path) -> None:
    """Review R27 I-2: a NON-FileNotFoundError OSError from open() itself
    (here IsADirectoryError — the path is a directory) is converted to the
    same structured ManifestError as a lock/parse failure, so the dispatch
    caller's `except ManifestError` keeps the path-carrying fail-closed surface
    rather than leaking a raw OSError to the generic catch-all (ADR-RT-005)."""
    path = tmp_path / "global.rules.toml"
    path.mkdir()  # open(path, "rb") → IsADirectoryError (OSError, not FNF)
    with pytest.raises(ManifestError, match="could not open"):
        _global_rules.load_global_rules(path)


def test_load_tail_check_is_rejected(tmp_path: Path) -> None:
    """TC-GE-35-03: a [[tail_check]] in the global manifest is a config-load
    rejection — the global tier is [[rules]]-only (ADR-RT-018 §2)."""
    path = _write(tmp_path / "global.rules.toml", _WITH_TAIL_CHECK)
    with pytest.raises(ManifestError, match="tail_check"):
        _global_rules.load_global_rules(path)


# --- loader: realistic fixture (TDD-3, parsing domain) ------------------


def test_load_realistic_fixture_bom_crlf_trailing_ws(tmp_path: Path) -> None:
    """TDD-3 realistic-fixture variant (parsing domain): a global manifest
    saved by an editor that prepends a UTF-8 BOM, uses CRLF line endings, and
    leaves trailing whitespace still loads — these are the shapes a hand-edited
    file picks up in the wild, not the engineer's clean happy-path fixture."""
    gnarly = "﻿" + _RULES_ONLY.replace("\n", "  \r\n")
    path = tmp_path / "global.rules.toml"
    path.write_bytes(gnarly.encode("utf-8"))
    manifest = _global_rules.load_global_rules(path)
    assert manifest is not None
    assert [r.name for r in manifest.rules] == ["global-guard"]


def test_load_succeeds_while_shared_lock_held(tmp_path: Path) -> None:
    """A concurrent reader holding a shared lock must not block the loader —
    the read uses a SHARED lock posture (readers coexist), not exclusive.
    Real lock, no mock (the external boundary is the OS lock; mocking it would
    be a TDD-2 internal-collaborator violation)."""
    path = _write(tmp_path / "global.rules.toml", _RULES_ONLY)
    holder = open(path, "rb")
    try:
        acquire_shared_lock(holder.fileno())
        manifest = _global_rules.load_global_rules(path)  # must not deadlock/timeout
        assert manifest is not None
    finally:
        release_lock(holder.fileno())
        holder.close()


# --- audit-record rule_source tag ---------------------------------------


def _builder_with_event() -> DispatchPlanBuilder:
    builder = DispatchPlanBuilder(monotonic_ns_start=1)
    builder.event = CanonicalEvent(
        kind="PreToolUse",
        tool="Write",
        args=MappingProxyType({"file_path": "./x.txt"}),
        result=None,
        session_id="s1",
        session_start_ts="2026-05-29T10:00:00.000Z",
        audit_path=Path("/tmp/audit.jsonl"),
    )
    builder.skill_id = "some-skill"
    return builder


def _rule() -> Rule:
    from gvm_hooks._types import PredicateSpec

    return Rule(
        name="r1",
        event="PreToolUse:Write",
        predicate=PredicateSpec(type="artefact-existence", config={}),
        enforcement="warn",
        on_error="fail-closed",
        failure_mode="other",
        gated_artefact_or_tool="Write",
        description=None,
        source_section=None,
    )


def test_per_skill_record_has_no_rule_source_key() -> None:
    rec = build_full_audit_record(
        _builder_with_event(),
        outcome="pass",
        reason="",
        rule=_rule(),
        result=None,
        latency_ms=0,
    )
    assert "rule_source" not in rec["context"], (
        "default rule_source=None must leave context unchanged so per-skill "
        "records and the 15-field schema are byte-for-byte as before"
    )


def test_global_record_tags_rule_source_in_context() -> None:
    rec = build_full_audit_record(
        _builder_with_event(),
        outcome="pass",
        reason="",
        rule=_rule(),
        result=None,
        latency_ms=0,
        rule_source="global",
    )
    assert rec["context"]["rule_source"] == "global"
    # The tag lives in the free-form context, NOT as a 16th top-level field.
    assert "rule_source" not in rec


# --- P41-C03: bootstrap_global_rules (default shipped manifest, ADR-RT-018 §1)
# The audited `global-manifest-absent` outcome + first-seen stderr (end-to-end)
# live in tests/integration/test_global_rules_cli.py; the registry seen-set
# (`mark_global_absent`) lives in tests/unit/test_registry.py.


def test_bootstrap_writes_default_when_absent(tmp_path: Path) -> None:
    path = tmp_path / "gvm" / "global.rules.toml"
    assert not path.exists()
    wrote = _global_rules.bootstrap_global_rules(path)
    assert wrote is True
    assert path.exists()


def test_bootstrap_default_round_trips_and_carries_panic_rule(tmp_path: Path) -> None:
    """The shipped default must load through the real validator (schema-valid,
    non-empty rules) and carry the operator panic kill-switch seed."""
    path = tmp_path / "gvm" / "global.rules.toml"
    _global_rules.bootstrap_global_rules(path)
    manifest = _global_rules.load_global_rules(path)
    assert manifest is not None
    names = [r.name for r in manifest.rules]
    assert "panic-sentinel-halts-writes" in names, names
    # [[rules]]-only — a default carrying a [[tail_check]] would be rejected by
    # load_global_rules, so this also guards the §2 scope restriction.
    assert not manifest.tail_checks


def test_bootstrap_is_idempotent_no_clobber(tmp_path: Path) -> None:
    """A second bootstrap must NOT overwrite an operator-edited manifest."""
    path = tmp_path / "gvm" / "global.rules.toml"
    _global_rules.bootstrap_global_rules(path)
    path.write_text(
        path.read_text(encoding="utf-8") + "\n# operator edit\n", encoding="utf-8"
    )
    edited = path.read_text(encoding="utf-8")
    wrote = _global_rules.bootstrap_global_rules(path)
    assert wrote is False, "second bootstrap must not clobber"
    assert path.read_text(encoding="utf-8") == edited, "operator edit must survive"


def test_bootstrap_force_overwrites_drifted_manifest(tmp_path: Path) -> None:
    """force=True re-syncs a drifted manifest to the shipped template and returns
    True — the supported remedy for install drift (template evolves after the
    one-time init, so the no-clobber default would leave a stale copy)."""
    path = tmp_path / "gvm" / "global.rules.toml"
    _global_rules.bootstrap_global_rules(path)
    path.write_text("schema_version = 1\n# hand-drifted\n", encoding="utf-8")

    wrote = _global_rules.bootstrap_global_rules(path, force=True)
    assert wrote is True, "force must overwrite and report a write"
    restored = path.read_text(encoding="utf-8")
    assert "# hand-drifted" not in restored, "force must replace the stale copy"
    assert restored == _global_rules._DEFAULT_GLOBAL_RULES_TEMPLATE, (
        "force must write the exact shipped template"
    )


# --- P41-C03: _maybe_warn_global_absent fault containment (review R27 M-3d) ---


def test_warn_global_absent_is_fault_contained_on_registry_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review R27 M-3(d): when the seen-set registry write raises (here the
    registry path's parent is a FILE → OSError on open/mkdir), the absent-manifest
    helper must NOT propagate — it reports to stderr and returns, so dispatch's
    exit code and the already-evaluated per-skill tier are untouched (Brooks
    fault containment; `feedback_no_silent_allows` — the error IS surfaced)."""
    from gvm_hooks.runtime import _maybe_warn_global_absent

    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    registry_path = blocker / "registered-skills.json"  # parent is a file → OSError
    audit_path = tmp_path / "audit.jsonl"

    # Must not raise.
    _maybe_warn_global_absent(
        _builder_with_event(),
        audit_path,
        registry_path=registry_path,
        global_rules_path=tmp_path / "global.rules.toml",
        cwd=tmp_path,
    )

    err = capsys.readouterr().err
    assert "global-manifest-absent registry error" in err, err
    # Bailed before the audit write — no record, and certainly no crash.
    assert not audit_path.exists() or audit_path.read_text(encoding="utf-8") == ""
