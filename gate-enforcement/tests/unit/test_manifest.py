"""P2-C02 — full schema validator for SKILL.rules.toml.

Replaces P1-C04's stub tests. Covers ADR-RA-001 schema + ADR-RT-010
fail-fast invariants. TDD-3 parsing-domain realistic-fixture variants
included (malformed TOML w/ line numbers, UTF-8 BOM, very long fields,
mixed-encoding bytes).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks._types import PredicateSpec, Rule, RuleManifest
from gvm_hooks.errors import ManifestError
from gvm_hooks.manifest import load_manifest


_VALID_RULE = """\
[[rules]]
name = "log-experts-on-load"
event = "PreToolUse:Read"
enforcement = "block"
on_error = "fail-closed"
description = "experts must be logged before reading shared-rules"
failure_mode = "silent-skip"
gated_artefact_or_tool = "shared-rules.md"

  [rules.predicate]
  type = "tool-sequence"
    [rules.predicate.config]
    after_tool = "Read"
    within_next_n_calls = 5
"""

_HAPPY_TOML = "schema_version = 1\n" + _VALID_RULE


def _write(tmp_path: Path, body: bytes | str) -> Path:
    p = tmp_path / "SKILL.rules.toml"
    if isinstance(body, str):
        body = body.encode("utf-8")
    p.write_bytes(body)
    return p


# --- Happy paths -----------------------------------------------------


def test_load_manifest_happy_path(tmp_path: Path) -> None:
    path = _write(tmp_path, _HAPPY_TOML)
    manifest = load_manifest(path, skill_id="gvm-design-system")

    assert isinstance(manifest, RuleManifest)
    assert manifest.skill_id == "gvm-design-system"
    assert manifest.schema_version == 1
    # `tail_checks` defaults to () on RuleManifest, so asserting that here
    # is vacuously true regardless of file content. The load-bearing check
    # is that the validator did not silently fabricate entries from
    # nowhere — but the default-equals-empty path proves nothing about the
    # file. Until P7-C09 ships TailCheckSpec, this assertion documents
    # scope only. See P6-C05c parallel-site sweep (rule 26).
    assert manifest.tail_checks == ()
    assert len(manifest.rules) == 1

    rule = manifest.rules[0]
    assert isinstance(rule, Rule)
    assert rule.name == "log-experts-on-load"
    assert rule.event == "PreToolUse:Read"
    assert rule.enforcement == "block"
    assert rule.on_error == "fail-closed"
    assert rule.failure_mode == "silent-skip"
    assert rule.gated_artefact_or_tool == "shared-rules.md"
    assert isinstance(rule.predicate, PredicateSpec)
    assert rule.predicate.type == "tool-sequence"
    assert rule.predicate.config["after_tool"] == "Read"


def test_load_manifest_parses_all_rules_not_just_first(tmp_path: Path) -> None:
    body = _HAPPY_TOML + (
        "\n[[rules]]\n"
        'name = "second"\n'
        'event = "Stop"\n'
        'enforcement = "warn"\n'
        'failure_mode = "other"\n'
        'gated_artefact_or_tool = "*"\n'
        # P4-C07b retired 'noop' (unregistered) — minimal valid
        # tool-sequence config; the test asserts manifest shape, not
        # predicate behaviour.
        "[rules.predicate]\n"
        'type = "tool-sequence"\n'
        "[rules.predicate.config]\n"
        'after_tool = "Read"\n'
        "within_next_n_calls = 1\n"
    )
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert len(manifest.rules) == 2
    assert [r.name for r in manifest.rules] == ["log-experts-on-load", "second"]


def test_load_manifest_defaults_on_error_to_fail_closed(tmp_path: Path) -> None:
    body = _HAPPY_TOML.replace('on_error = "fail-closed"\n', "")
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert manifest.rules[0].on_error == "fail-closed"


def test_load_manifest_optional_fields_default_None(tmp_path: Path) -> None:
    body = (
        "schema_version = 1\n"
        "[[rules]]\n"
        'name = "r"\n'
        'event = "Stop"\n'
        'enforcement = "warn"\n'
        'failure_mode = "other"\n'
        'gated_artefact_or_tool = "*"\n'
        # P4-C07b retired 'noop' (unregistered) — minimal valid
        # tool-sequence config; the test asserts manifest shape, not
        # predicate behaviour.
        "[rules.predicate]\n"
        'type = "tool-sequence"\n'
        "[rules.predicate.config]\n"
        'after_tool = "Read"\n'
        "within_next_n_calls = 1\n"
    )
    rule = load_manifest(_write(tmp_path, body), skill_id="x").rules[0]
    assert rule.description is None
    assert rule.source_section is None


def test_load_manifest_accepts_utf8_bom(tmp_path: Path) -> None:
    path = _write(tmp_path, b"\xef\xbb\xbf" + _HAPPY_TOML.encode("utf-8"))
    manifest = load_manifest(path, skill_id="x")
    assert manifest.rules[0].name == "log-experts-on-load"


def test_load_manifest_predicate_config_is_immutable(tmp_path: Path) -> None:
    """Defensive boundary — mirrors host_adapter._freeze_mapping pattern."""
    rule = load_manifest(_write(tmp_path, _HAPPY_TOML), skill_id="x").rules[0]
    with pytest.raises(TypeError):
        rule.predicate.config["after_tool"] = "Write"  # type: ignore[index]


def test_load_manifest_parses_well_formed_tail_check_block(tmp_path: Path) -> None:
    """P7-C09 replaces the P2-C02 silent passthrough with typed parsing.

    Uses ``content-shape`` (the only registered assertion as of Slice I);
    ``file-line-count`` / ``paired-files`` land with their own chunks.
    """
    body = _HAPPY_TOML + (
        "\n[[tail_check]]\n"
        'name = "author-attribution"\n'
        'artefact = "output.md"\n'
        "[tail_check.assertion]\n"
        'type = "content-shape"\n'
        "[tail_check.assertion.config]\n"
        'must_contain = "[Author:"\n'
    )
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert len(manifest.tail_checks) == 1
    spec = manifest.tail_checks[0]
    assert spec.name == "author-attribution"
    assert str(spec.artefact) == "output.md"
    assert spec.assertion.type == "content-shape"
    assert spec.assertion.config["must_contain"] == "[Author:"


# --- Schema-version validation (ADR-RT-010 row 4) --------------------


def test_load_manifest_rejects_unknown_schema_version(tmp_path: Path) -> None:
    body = _HAPPY_TOML.replace("schema_version = 1", "schema_version = 99")
    with pytest.raises(ManifestError, match="schema_version"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_load_manifest_rejects_non_integer_schema_version(tmp_path: Path) -> None:
    body = _HAPPY_TOML.replace("schema_version = 1", 'schema_version = "1"')
    with pytest.raises(ManifestError, match="schema_version"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_load_manifest_rejects_missing_schema_version(tmp_path: Path) -> None:
    body = _HAPPY_TOML.replace("schema_version = 1\n", "")
    with pytest.raises(ManifestError, match="schema_version"):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- Rules array validation ------------------------------------------


def test_load_manifest_rejects_missing_rules_key(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="rules"):
        load_manifest(_write(tmp_path, b"schema_version = 1\n"), skill_id="x")


def test_load_manifest_rejects_empty_rules_array_with_marker_hint(
    tmp_path: Path,
) -> None:
    """Per ADR-RA-001 line 73 — error message names SKILL.no-rules marker."""
    body = b"schema_version = 1\nrules = []\n"
    with pytest.raises(ManifestError, match="SKILL.no-rules"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_load_manifest_rejects_duplicate_rule_names(tmp_path: Path) -> None:
    """Per ADR-RA-001: rule names unique within manifest."""
    body = _HAPPY_TOML + (
        "\n[[rules]]\n"
        'name = "log-experts-on-load"\n'  # duplicate
        'event = "Stop"\n'
        'enforcement = "warn"\n'
        'failure_mode = "other"\n'
        'gated_artefact_or_tool = "*"\n'
        # P4-C07b retired 'noop' (unregistered) — minimal valid
        # tool-sequence config; the test asserts manifest shape, not
        # predicate behaviour.
        "[rules.predicate]\n"
        'type = "tool-sequence"\n'
        "[rules.predicate.config]\n"
        'after_tool = "Read"\n'
        "within_next_n_calls = 1\n"
    )
    with pytest.raises(ManifestError, match="duplicate"):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- Per-rule field validation (ADR-RT-010 stage 4 fail-fast) --------


@pytest.mark.parametrize(
    "field",
    ["name", "event", "enforcement", "failure_mode", "gated_artefact_or_tool"],
)
def test_load_manifest_rejects_missing_required_per_rule_field(
    tmp_path: Path, field: str
) -> None:
    line_to_remove = {
        "name": 'name = "log-experts-on-load"\n',
        "event": 'event = "PreToolUse:Read"\n',
        "enforcement": 'enforcement = "block"\n',
        "failure_mode": 'failure_mode = "silent-skip"\n',
        "gated_artefact_or_tool": 'gated_artefact_or_tool = "shared-rules.md"\n',
    }[field]
    body = _HAPPY_TOML.replace(line_to_remove, "")
    with pytest.raises(ManifestError, match=field):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_load_manifest_rejects_missing_predicate_block(tmp_path: Path) -> None:
    body = (
        "schema_version = 1\n"
        "[[rules]]\n"
        'name = "r"\n'
        'event = "Stop"\n'
        'enforcement = "warn"\n'
        'failure_mode = "other"\n'
        'gated_artefact_or_tool = "*"\n'
    )
    with pytest.raises(ManifestError, match="predicate"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_load_manifest_rejects_missing_predicate_type(tmp_path: Path) -> None:
    body = _HAPPY_TOML.replace('type = "tool-sequence"\n', "")
    with pytest.raises(ManifestError, match="predicate.*type"):
        load_manifest(_write(tmp_path, body), skill_id="x")


def test_load_manifest_rejects_empty_predicate_type(tmp_path: Path) -> None:
    body = _HAPPY_TOML.replace('type = "tool-sequence"', 'type = ""')
    with pytest.raises(ManifestError, match="predicate.*type"):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- P4-C07b stage-4 hardening: registry-lookup + validate_config --------


def test_load_manifest_rejects_unregistered_predicate_type(tmp_path: Path) -> None:
    """ADR-RT-010 stage-4 mandate: predicate.type must be a registered type.
    A made-up name passes the non-empty-string check (P2-C02) but must be
    rejected at manifest load (P4-C07b) — otherwise the rule reaches dispatch
    where stage 5 raises a contextless KeyError."""
    body = _HAPPY_TOML.replace('type = "tool-sequence"', 'type = "made-up-predicate"')
    with pytest.raises(ManifestError) as exc_info:
        load_manifest(_write(tmp_path, body), skill_id="x")
    msg = str(exc_info.value)
    assert "unknown predicate type" in msg
    assert "made-up-predicate" in msg
    assert "log-experts-on-load" in msg  # rule name in context


def test_load_manifest_rejects_invalid_predicate_config(tmp_path: Path) -> None:
    """ADR-RT-010 stage-4 mandate: predicate config matches the predicate's
    schema (each predicate exports validate_config). A tool-sequence config
    missing the required after_tool key must be rejected at manifest load
    (P4-C07b) — currently the rule reaches evaluate which raises ConfigError
    only when the event fires."""
    # tool-sequence requires both after_tool and within_next_n_calls; strip
    # after_tool to drive validate_config to raise.
    body = _HAPPY_TOML.replace('    after_tool = "Read"\n', "")
    with pytest.raises(ManifestError) as exc_info:
        load_manifest(_write(tmp_path, body), skill_id="x")
    msg = str(exc_info.value)
    assert "predicate config invalid" in msg
    assert "after_tool" in msg
    assert "log-experts-on-load" in msg  # rule name in context


def test_load_manifest_accepts_every_registered_predicate(tmp_path: Path) -> None:
    """Every entry in REGISTRY must be acceptable in a manifest as long as
    its config validates. Catches accidental wedge between REGISTRY keys and
    the manifest validator (e.g. case mismatch on a future entry)."""
    # tool-sequence is the only one with a minimal valid config that does not
    # touch the filesystem (artefact-existence needs paths; roster-validation
    # needs a roster dir + scripts dir; citation-extraction needs the same +
    # a roster). Exercise tool-sequence happy path here; the other three have
    # dedicated tests under their own modules.
    body = _HAPPY_TOML
    manifest = load_manifest(_write(tmp_path, body), skill_id="x")
    assert manifest.rules[0].predicate.type == "tool-sequence"


# --- TDD-3 realistic-fixture variant: semantically-nonsense config -------


def test_load_manifest_surfaces_citation_extraction_validate_config_failure(
    tmp_path: Path,
) -> None:
    """End-to-end coverage of citation-extraction's validate_config invoked
    via the manifest load path (R16 Panel B Minor). The dedicated unit
    tests in test_citation_extraction.py call validate_config directly;
    this test exercises the ConfigError → ManifestError wrap for a
    different predicate than tool-sequence so a future change to either
    predicate's exception format cannot silently break the wrap."""
    body = (
        "schema_version = 1\n"
        "[[rules]]\n"
        'name = "experts-must-log"\n'
        'event = "Stop"\n'
        'enforcement = "block"\n'
        'on_error = "fail-closed"\n'
        'failure_mode = "silent-skip"\n'
        'gated_artefact_or_tool = "*"\n'
        "[rules.predicate]\n"
        'type = "citation-extraction"\n'
        # Intentionally omit required keys (resolver_scripts_dir,
        # allowed_expert_roster_path, citation_pattern, etc.) — validate_config
        # will raise ConfigError naming the first missing field.
        "[rules.predicate.config]\n"
    )
    with pytest.raises(ManifestError) as exc_info:
        load_manifest(_write(tmp_path, body), skill_id="x")
    msg = str(exc_info.value)
    assert "predicate config invalid" in msg
    assert "citation-extraction" in msg
    assert "experts-must-log" in msg  # rule name reaches the message


def test_load_manifest_wraps_positional_config_error_with_fallback_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A predicate that raises `ConfigError("free-form message")` positionally
    leaves the structured fields (`predicate_type`, `field_name`, `reason`)
    as None per ADR-CC-006. The manifest wrap must fall back to the
    registry-known ptype, '?' for field, and the exception's str() for
    reason — never produce 'None: field None — None' (R1 pass-2 Minor:
    coverage gap)."""
    import types as _types

    from gvm_hooks import predicates as _predicates_mod
    from gvm_hooks.errors import ConfigError

    fake = _types.SimpleNamespace(
        evaluate=lambda event, config: None,  # never called at manifest load
        validate_config=lambda config: (_ for _ in ()).throw(
            ConfigError("free-form positional message")
        ),
    )
    # Replace the registry entry only inside this test; monkeypatch restores.
    monkeypatch.setitem(_predicates_mod.REGISTRY, "tool-sequence", fake)

    with pytest.raises(ManifestError) as exc_info:
        load_manifest(_write(tmp_path, _HAPPY_TOML), skill_id="x")
    msg = str(exc_info.value)
    # Fallback labels reach the message; no literal "None" anywhere.
    assert "tool-sequence" in msg  # ptype fallback applied
    assert "'?'" in msg  # field-name fallback
    assert "free-form positional message" in msg  # str(exc) fallback
    assert "None" not in msg


def test_load_manifest_surfaces_validate_config_reason_for_invalid_tool_name(
    tmp_path: Path,
) -> None:
    """A TOML-legal but semantically-invalid value (an after_tool name not in
    the recognised Claude Code tool set) must surface via ConfigError →
    ManifestError wrap with the predicate's reason preserved."""
    body = _HAPPY_TOML.replace('after_tool = "Read"', 'after_tool = "DoesNotExist"')
    with pytest.raises(ManifestError) as exc_info:
        load_manifest(_write(tmp_path, body), skill_id="x")
    msg = str(exc_info.value)
    assert "predicate config invalid" in msg
    # The underlying tool_sequence ConfigError names "not a recognised Claude
    # Code tool" — that reason must reach the manifest-level error message.
    # Assert BOTH the offending value AND the reason text propagate — an OR
    # disjunction would let a regression silently drop one branch (R1 pass-1
    # Minor).
    assert "DoesNotExist" in msg
    assert "recognised" in msg.lower()


# --- Enum validation -------------------------------------------------


@pytest.mark.parametrize("bad", ["allow", "BLOCK", "deny", ""])
def test_load_manifest_rejects_invalid_enforcement(tmp_path: Path, bad: str) -> None:
    body = _HAPPY_TOML.replace('enforcement = "block"', f'enforcement = "{bad}"')
    with pytest.raises(ManifestError, match="enforcement"):
        load_manifest(_write(tmp_path, body), skill_id="x")


@pytest.mark.parametrize("bad", ["fail_closed", "open", "skip", ""])
def test_load_manifest_rejects_invalid_on_error(tmp_path: Path, bad: str) -> None:
    body = _HAPPY_TOML.replace('on_error = "fail-closed"', f'on_error = "{bad}"')
    with pytest.raises(ManifestError, match="on_error"):
        load_manifest(_write(tmp_path, body), skill_id="x")


@pytest.mark.parametrize(
    "good",
    [
        "silent-skip",
        "schema-discipline",
        "triage-bypass",
        "protocol-drift",
        "attribution-loss",
        "contract-drift",
        "coverage-gap",
        "other",
    ],
)
def test_load_manifest_accepts_every_canonical_failure_mode(
    tmp_path: Path, good: str
) -> None:
    body = _HAPPY_TOML.replace(
        'failure_mode = "silent-skip"', f'failure_mode = "{good}"'
    )
    rule = load_manifest(_write(tmp_path, body), skill_id="x").rules[0]
    assert rule.failure_mode == good


@pytest.mark.parametrize("bad", ["silent_skip", "unknown", "drift", ""])
def test_load_manifest_rejects_invalid_failure_mode(tmp_path: Path, bad: str) -> None:
    body = _HAPPY_TOML.replace(
        'failure_mode = "silent-skip"', f'failure_mode = "{bad}"'
    )
    with pytest.raises(ManifestError, match="failure_mode"):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- Event grammar (ADR-RA-003) --------------------------------------


@pytest.mark.parametrize("good", ["PreToolUse:Read", "PostToolUse:Write", "Stop"])
def test_load_manifest_accepts_recognised_event_strings(
    tmp_path: Path, good: str
) -> None:
    body = _HAPPY_TOML.replace('event = "PreToolUse:Read"', f'event = "{good}"')
    rule = load_manifest(_write(tmp_path, body), skill_id="x").rules[0]
    assert rule.event == good


@pytest.mark.parametrize(
    "mcp_event",
    [
        "PreToolUse:mcp__claude_ai_Atlassian__getJiraIssue",
        "PostToolUse:mcp__server__tool",
    ],
)
def test_load_manifest_accepts_mcp_tool_event_CR6_4(
    tmp_path: Path, mcp_event: str
) -> None:
    """R14 CR6-4 — MCP tool names are dynamic (`mcp__<server>__<tool>`)
    and not enumerable in the closed `_HOOK_TOOLS` mirror. The host
    adapter (P7-C01) accepts any non-empty tool name; the manifest
    validator must not reject what the adapter would parse fine."""
    body = _HAPPY_TOML.replace('event = "PreToolUse:Read"', f'event = "{mcp_event}"')
    rule = load_manifest(_write(tmp_path, body), skill_id="x").rules[0]
    assert rule.event == mcp_event


@pytest.mark.parametrize(
    "bad",
    [
        "pretooluse:Read",  # case-sensitive
        "PreToolUse:read",  # tool case-sensitive
        "Unknown",  # unknown HookKind
        "PreToolUse:",  # missing tool
        ":Read",  # missing kind
        "PreToolUse:Bash:Extra",  # wrong arity
        "",  # empty
    ],
)
def test_load_manifest_rejects_unrecognised_event(tmp_path: Path, bad: str) -> None:
    body = _HAPPY_TOML.replace('event = "PreToolUse:Read"', f'event = "{bad}"')
    with pytest.raises(ManifestError, match="event"):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- TDD-3 parsing-domain realistic-fixture variants -----------------


def test_load_manifest_malformed_TOML_surfaces_line_number(tmp_path: Path) -> None:
    """ADR-RT-010 row 2: TOML syntax error → ManifestError with line."""
    body = b"schema_version = 1\n[[rules\nname = 'r'\n"
    with pytest.raises(ManifestError) as exc_info:
        load_manifest(_write(tmp_path, body), skill_id="x")
    msg = str(exc_info.value)
    assert "line" in msg.lower() or "2" in msg


def test_load_manifest_handles_very_long_field_value(tmp_path: Path) -> None:
    """TDD-3 parsing-domain catalogue: very long fields."""
    long_value = "x" * 10_000
    body = _HAPPY_TOML.replace(
        'description = "experts must be logged before reading shared-rules"',
        f'description = "{long_value}"',
    )
    rule = load_manifest(_write(tmp_path, body), skill_id="x").rules[0]
    assert rule.description == long_value


def test_load_manifest_rejects_latin1_encoded_bytes(tmp_path: Path) -> None:
    """TDD-3 parsing-domain catalogue: mixed encodings.

    A Latin-1 file with a non-ASCII byte (0xe9 = 'é') is not valid UTF-8.
    Manifest must fail-closed rather than silently corrupt the field.
    """
    body = _HAPPY_TOML.replace(
        'description = "experts must be logged before reading shared-rules"',
        'description = "caf\xe9"',
    ).encode("latin-1")
    with pytest.raises(ManifestError):
        load_manifest(_write(tmp_path, body), skill_id="x")


# --- File-not-found -------------------------------------------------


def test_load_manifest_propagates_FileNotFoundError(tmp_path: Path) -> None:
    """Stage-3 (registry) detects missing file; stage-4 (this module)
    propagates raw FileNotFoundError so the caller distinguishes
    'file missing' from 'file malformed'."""
    with pytest.raises(FileNotFoundError):
        load_manifest(tmp_path / "nope.toml", skill_id="x")


# --- TDD-3 realistic-fixture: trailing whitespace + Windows line endings (I-7 fix) ---


def test_load_manifest_handles_trailing_whitespace(tmp_path):
    """Some editors leave trailing spaces on TOML field lines. tomllib
    handles this; assert explicitly so a future tomllib version can't
    silently break it (Bach & Bolton realistic-fixture)."""
    manifest = tmp_path / "SKILL.rules.toml"
    manifest.write_text(
        "schema_version = 1   \n"
        "\n"
        "[[rules]]   \n"
        'name = "trailing-ws-rule"   \n'
        'event = "PreToolUse:Read"   \n'
        'enforcement = "block"   \n'
        'failure_mode = "schema-discipline"   \n'
        'gated_artefact_or_tool = "Read"   \n'
        "\n"
        "[rules.predicate]   \n"
        'type = "artefact-existence"   \n'
        "\n"
        "[rules.predicate.config]   \n"
        "must_exist = true   \n"
        'path = "/tmp/x"   \n',
        encoding="utf-8",
    )
    from gvm_hooks.manifest import load_manifest

    result = load_manifest(manifest, skill_id="s")
    assert result.rules[0].name == "trailing-ws-rule"


def test_load_manifest_handles_crlf_line_endings(tmp_path):
    """Windows editors produce \\r\\n line endings. tomllib normalises
    these on parse; assert so a regression on Windows CI surfaces here."""
    manifest = tmp_path / "SKILL.rules.toml"
    body = (
        "schema_version = 1\r\n"
        "\r\n"
        "[[rules]]\r\n"
        'name = "crlf-rule"\r\n'
        'event = "PreToolUse:Read"\r\n'
        'enforcement = "block"\r\n'
        'failure_mode = "schema-discipline"\r\n'
        'gated_artefact_or_tool = "Read"\r\n'
        "\r\n"
        "[rules.predicate]\r\n"
        'type = "artefact-existence"\r\n'
        "\r\n"
        "[rules.predicate.config]\r\n"
        "must_exist = true\r\n"
        'path = "/tmp/x"\r\n'
    )
    manifest.write_bytes(body.encode("utf-8"))
    from gvm_hooks.manifest import load_manifest

    result = load_manifest(manifest, skill_id="s")
    assert result.rules[0].name == "crlf-rule"


# --- R10 I-4: producer/consumer alignment between manifest validator
# and host adapter. Pre-P7-C01 the stub adapter parsed a SUBSET of the
# manifest's allowed tools, so the invariant was "adapter ⊆ manifest"
# (a manifest the validator accepts must not reach a tool the adapter
# rejects). P7-C01 made the adapter's tool set OPEN — it parses any
# non-empty tool name. The relationship inverted: every tool the
# manifest validator allows is now parseable, and so are tools it does
# not (MCP tools, future tools). The R10 I-4 failure mode — validator
# accepts a rule the adapter rejects — can no longer occur. The test
# below asserts the surviving direction of the contract.


def test_every_manifest_allowed_tool_parses_through_adapter():
    """Every tool the manifest validator allows in an `event` string
    MUST parse cleanly through the host adapter (R10 I-4, post-P7-C01
    direction). The adapter's open tool set means this holds today; the
    test is the regression guard against a future re-narrowing of the
    adapter that would silently strand a validator-accepted rule."""
    import json

    from gvm_hooks.host_adapter.claude_code import parse
    from gvm_hooks.manifest import _HOOK_TOOLS

    for tool in sorted(_HOOK_TOOLS):
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": {},
            "session_id": "subset-check",
        }
        event = parse(json.dumps(payload).encode("utf-8"))
        assert event.tool == tool, (
            f"manifest validator allows PreToolUse:{tool} but the host "
            f"adapter did not round-trip it"
        )
