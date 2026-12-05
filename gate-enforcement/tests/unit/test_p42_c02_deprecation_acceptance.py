"""P42-C02 outside-in acceptance — symmetric rename + deprecation aliases
(path-glob-semantics ADR-PG-004, §8).

The user-facing behaviour C02 delivers: a manifest author who still uses an
old arg-match key (``primary_path_glob`` / ``path_denylist``) loads
successfully, sees a stderr deprecation warning naming the rule + the
canonical replacement, and the rule still fires (the deprecated key is
normalised to the canonical key at load — ADR-PG-004 "no silent break on
migration"). A manifest using the canonical key (``primary_arg_glob`` /
``arg_path_denylist``) loads silently. Supplying BOTH the canonical and the
deprecated key is an ambiguous-intent ``ConfigError`` — enforced declaratively
in the schema so the evaluate-time ``reguard`` mirrors it (ADR-PG-004 §3).

These tests drive ``load_manifest`` end-to-end (the outside-in surface) and
then exercise the loaded, normalised config through the predicate's
``evaluate`` to prove the alias actually fires — not merely that it parses.

DEVIATION NOTE: ADR-PG-004 names the both-keys guard a ``xor-one-of``
CrossAxis, but ``xor-one-of`` means *exactly one present* (zero raises) and is
load-bearing for the fs-glob path-form constraints. The arg-match keys are
optional (a glob-less rule is the legacy default), so the guard is the new
``at-most-one-of`` kind (0 or 1 → pass; 2+ → error). The spec's actual
requirement — a declarative, reguard-mirrored both-keys guard — is satisfied.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from types import MappingProxyType

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.errors import ConfigError
from gvm_hooks.manifest import ManifestError, load_manifest
from gvm_hooks.predicates import paired_file, triage_bypass

_SESSION = "p42-c02-acceptance"
_ABS = "/Users/dev/projects/proj"


# --- manifest builders (parametric on the arg-match key name) --------


def _paired_manifest(*, glob_key: str | None, glob_value: str = "specs/*.md") -> str:
    glob_line = f'{glob_key} = "{glob_value}"' if glob_key else ""
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "paired-file deprecation acceptance"

        [[rules]]
        name = "specs-md-must-have-html-companion"
        event = "Stop"
        enforcement = "warn"
        on_error = "continue"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "specs/*.md"

        [rules.predicate]
        type = "paired-file"

        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 20
        {glob_line}
        """
    )


def _paired_manifest_both_keys(*, value_a: str, value_b: str) -> str:
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "paired-file both-keys"

        [[rules]]
        name = "specs-md-must-have-html-companion"
        event = "Stop"
        enforcement = "warn"
        on_error = "continue"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "specs/*.md"

        [rules.predicate]
        type = "paired-file"

        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 20
        primary_arg_glob = "{value_a}"
        primary_path_glob = "{value_b}"
        """
    )


def _triage_manifest(*, denylist_key: str | None) -> str:
    denylist_line = (
        f'{denylist_key} = ["build/prompts/**"]' if denylist_key else ""
    )
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "triage-bypass deprecation acceptance"

        [[rules]]
        name = "disposition-write-requires-auq-after-finding"
        event = "Stop"
        enforcement = "warn"
        on_error = "continue"
        failure_mode = "triage-bypass"
        gated_artefact_or_tool = "review finding triage"

        [rules.predicate]
        type = "triage-bypass"

        [rules.predicate.config]
        finding_marker_regex = "\\\\[(Critical|Important)\\\\]"
        disposition_marker_regex = "\\\\b(fix|defer|dismiss)\\\\b"
        require_ask_user_question_between = true
        {denylist_line}
        """
    )


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _stop_event(tmp_path: Path, write_records: list[dict]) -> CanonicalEvent:
    audit = tmp_path / "audit.jsonl"
    with audit.open("w", encoding="utf-8") as fh:
        for rec in write_records:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    return CanonicalEvent(
        kind="Stop",  # type: ignore[arg-type]
        tool=None,
        args=MappingProxyType({}),
        result=None,
        session_id=_SESSION,
        session_start_ts="2026-06-02T10:00:00.000Z",
        audit_path=audit,
    )


def _write_rec(file_path: str, *, index: int, content: str | None = None) -> dict:
    args: dict = {"file_path": file_path}
    if content is not None:
        args["content"] = content
    return {
        "v": 1,
        "ts": f"2026-06-02T10:00:{index:02d}.000Z",
        "outcome": "pass",
        "event": "PreToolUse:Write",
        "session_id": _SESSION,
        "context": {"args": args},
    }


# --- paired-file: primary_path_glob -> primary_arg_glob --------------


def test_deprecated_primary_path_glob_loads_warns_normalises_and_fires(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path / "SKILL.rules.toml", _paired_manifest(glob_key="primary_path_glob")
    )
    manifest = load_manifest(path, skill_id="acc")

    err = capsys.readouterr().err
    assert "primary_path_glob" in err and "primary_arg_glob" in err, (
        f"deprecation warning must name the deprecated key + canonical "
        f"replacement; stderr={err!r}"
    )
    assert "specs-md-must-have-html-companion" in err, (
        f"warning must name the rule; stderr={err!r}"
    )

    cfg = manifest.rules[0].predicate.config
    assert cfg.get("primary_arg_glob") == "specs/*.md", (
        f"deprecated key must be normalised to the canonical key; cfg={dict(cfg)!r}"
    )
    assert "primary_path_glob" not in cfg, (
        f"deprecated key must be dropped after normalisation; cfg={dict(cfg)!r}"
    )

    # ...and the normalised rule still fires: a bare relative glob matches the
    # host's absolute file_path (ADR-PG-003) and warns on the missing companion.
    event = _stop_event(
        tmp_path,
        [
            _write_rec(f"{_ABS}/specs/x.md", index=1),
            _write_rec(f"{_ABS}/notes.txt", index=2),
        ],
    )
    result = paired_file.evaluate(event, cfg)
    assert result.passed is False
    assert result.context["anchors_seen"] == 1


def test_canonical_primary_arg_glob_loads_silent_and_fires(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path / "SKILL.rules.toml", _paired_manifest(glob_key="primary_arg_glob")
    )
    manifest = load_manifest(path, skill_id="acc")

    err = capsys.readouterr().err
    assert "deprecat" not in err.lower(), (
        f"canonical key must load with no deprecation warning; stderr={err!r}"
    )
    cfg = manifest.rules[0].predicate.config
    assert cfg.get("primary_arg_glob") == "specs/*.md"

    event = _stop_event(tmp_path, [_write_rec(f"{_ABS}/specs/x.md", index=1)])
    result = paired_file.evaluate(event, cfg)
    assert result.passed is False
    assert result.context["anchors_seen"] == 1


def test_both_primary_keys_present_raises_at_load(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "SKILL.rules.toml",
        _paired_manifest_both_keys(value_a="specs/*.md", value_b="specs/*.md"),
    )
    with pytest.raises(ManifestError, match="primary_arg_glob"):
        load_manifest(path, skill_id="acc")


def test_both_primary_keys_present_raises_in_reguard(tmp_path: Path) -> None:
    # The both-keys guard is declarative (cross-axis), so the evaluate-time
    # reguard mirrors it even for a hand-built config that bypassed
    # validate_config (ADR-PG-004 §3 — no evaluate-time fail-open).
    config = {
        "primary_path_arg": "file_path",
        "primary_suffix": ".md",
        "pair_suffix": ".html",
        "within_next_n_writes": 20,
        "primary_arg_glob": "specs/*.md",
        "primary_path_glob": "specs/*.md",
    }
    event = _stop_event(tmp_path, [_write_rec(f"{_ABS}/specs/x.md", index=1)])
    with pytest.raises(ConfigError):
        paired_file.evaluate(event, config)


# --- triage-bypass: path_denylist -> arg_path_denylist ---------------


def test_deprecated_path_denylist_loads_warns_normalises_and_fires(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path / "SKILL.rules.toml", _triage_manifest(denylist_key="path_denylist")
    )
    manifest = load_manifest(path, skill_id="acc")

    err = capsys.readouterr().err
    assert "path_denylist" in err and "arg_path_denylist" in err, (
        f"deprecation warning must name the deprecated key + canonical; "
        f"stderr={err!r}"
    )

    cfg = manifest.rules[0].predicate.config
    assert cfg.get("arg_path_denylist") == ["build/prompts/**"], (
        f"deprecated denylist must be normalised; cfg={dict(cfg)!r}"
    )
    assert "path_denylist" not in cfg

    # A finding in a denied path is NOT counted (the denylist still applies
    # through the normalised key).
    event = _stop_event(
        tmp_path,
        [
            _write_rec(
                f"{_ABS}/build/prompts/P1.md", index=1, content="[Critical] bug"
            )
        ],
    )
    result = triage_bypass.evaluate(event, cfg)
    assert result.context["findings_seen_total"] == 0, (
        "finding in a denied path must be excluded via the normalised denylist"
    )


def test_canonical_arg_path_denylist_loads_silent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path / "SKILL.rules.toml",
        _triage_manifest(denylist_key="arg_path_denylist"),
    )
    manifest = load_manifest(path, skill_id="acc")
    err = capsys.readouterr().err
    assert "deprecat" not in err.lower(), f"canonical key must be silent; err={err!r}"
    cfg = manifest.rules[0].predicate.config
    assert cfg.get("arg_path_denylist") == ["build/prompts/**"]


def test_both_denylist_keys_present_raises_in_reguard(tmp_path: Path) -> None:
    config = {
        "finding_marker_regex": r"\[(Critical|Important)\]",
        "disposition_marker_regex": r"\b(fix|defer|dismiss)\b",
        "require_ask_user_question_between": True,
        "arg_path_denylist": ["build/prompts/**"],
        "path_denylist": ["build/prompts/**"],
    }
    event = _stop_event(tmp_path, [_write_rec(f"{_ABS}/specs/x.md", index=1)])
    with pytest.raises(ConfigError):
        triage_bypass.evaluate(event, config)


# --- realistic-fixture variant (TDD-3, security-validation domain) ---


def test_both_keys_identical_values_still_raise_no_silent_dedup(
    tmp_path: Path,
) -> None:
    """Realistic-fixture (security-validation): a naive normaliser might dedupe
    two identical-valued keys and silently accept. The guard is presence-based,
    not value-based — identical values still raise (ambiguous intent)."""
    path = _write(
        tmp_path / "SKILL.rules.toml",
        _paired_manifest_both_keys(value_a="specs/*.md", value_b="specs/*.md"),
    )
    with pytest.raises(ManifestError):
        load_manifest(path, skill_id="acc")


def test_deprecated_key_empty_string_rejected_before_normalisation(
    tmp_path: Path,
) -> None:
    """Realistic-fixture (security-validation, length-edge): an empty-string
    deprecated value is rejected by the non-empty-string axis at load — the
    shape check fires before normalisation, so a blank glob never silently
    becomes a canonical no-op filter."""
    path = _write(
        tmp_path / "SKILL.rules.toml",
        _paired_manifest(glob_key="primary_path_glob", glob_value=""),
    )
    with pytest.raises(ManifestError):
        load_manifest(path, skill_id="acc")


# --- pass-1 review fixes: fail-closed deprecated-key-at-evaluate ----------


def test_paired_deprecated_key_at_evaluate_fails_closed(tmp_path: Path) -> None:
    """A direct evaluate() call with the deprecated key (loader bypassed) must
    fail closed — evaluate reads only the canonical key, so silently honouring
    a bare deprecated `primary_path_glob` would drop the glob filter without
    warning (ASR-1 silent-dead)."""
    config = {
        "primary_path_arg": "file_path",
        "primary_suffix": ".md",
        "pair_suffix": ".html",
        "within_next_n_writes": 20,
        "primary_path_glob": "specs/*.md",  # deprecated only; loader bypassed
    }
    event = _stop_event(tmp_path, [_write_rec(f"{_ABS}/specs/x.md", index=1)])
    with pytest.raises(ConfigError, match="primary_path_glob"):
        paired_file.evaluate(event, config)


def test_triage_deprecated_key_at_evaluate_fails_closed_security(
    tmp_path: Path,
) -> None:
    """triage-bypass is a security control: a direct evaluate() with the
    deprecated `path_denylist` (loader bypassed) must fail closed — silently
    reading only the canonical key would disable the denylist and count
    findings in denied paths (fail-open; Anderson)."""
    config = {
        "finding_marker_regex": r"\[(Critical|Important)\]",
        "disposition_marker_regex": r"\b(fix|defer|dismiss)\b",
        "require_ask_user_question_between": True,
        "path_denylist": ["build/prompts/**"],  # deprecated only; loader bypassed
    }
    event = _stop_event(
        tmp_path,
        [_write_rec(f"{_ABS}/build/prompts/P1.md", index=1, content="[Critical] x")],
    )
    with pytest.raises(ConfigError, match="path_denylist"):
        triage_bypass.evaluate(event, config)


def test_both_denylist_keys_present_raises_at_load(tmp_path: Path) -> None:
    """§8 completeness: both denylist keys → ConfigError asserted at LOAD
    (the validate_config path), not only in reguard."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        description = "triage both denylist keys"

        [[rules]]
        name = "disposition-write-requires-auq-after-finding"
        event = "Stop"
        enforcement = "warn"
        on_error = "continue"
        failure_mode = "triage-bypass"
        gated_artefact_or_tool = "review finding triage"

        [rules.predicate]
        type = "triage-bypass"

        [rules.predicate.config]
        finding_marker_regex = "\\\\[(Critical|Important)\\\\]"
        disposition_marker_regex = "\\\\b(fix|defer|dismiss)\\\\b"
        require_ask_user_question_between = true
        arg_path_denylist = ["build/prompts/**"]
        path_denylist = ["build/prompts/**"]
        """
    )
    path = _write(tmp_path / "SKILL.rules.toml", manifest)
    with pytest.raises(ManifestError, match="arg_path_denylist"):
        load_manifest(path, skill_id="acc")


def test_deprecation_warning_deduplicated_within_process(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The deprecation warning is throttled to once per (file, rule, key) per
    process — load_manifest runs once per hook dispatch, so an un-throttled
    warning would storm stderr every event."""
    path = _write(
        tmp_path / "SKILL.rules.toml", _paired_manifest(glob_key="primary_path_glob")
    )
    load_manifest(path, skill_id="acc")
    first = capsys.readouterr().err
    assert "deprecated key" in first

    load_manifest(path, skill_id="acc")
    second = capsys.readouterr().err
    assert "deprecated key" not in second, (
        f"same (path, rule, key) must warn once per process; got {second!r}"
    )
