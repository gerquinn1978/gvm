"""Acceptance test for the authored activation-tracking manifest — P6-C05c.

Loads `tests/fixtures/activation-tracking-skill/SKILL.rules.toml` via the
framework's own manifest validator and asserts the parsed rule matches the
spec excerpt in `specs/implementation-guide.md` §2.2 Slice A (lines 170–193).

This is the framework's first dogfood manifest: the rule it ships in this
file is the rule the framework will enforce against live Claude Code
traffic when the practitioner copies/symlinks the fixture to an active
skill directory and adds the parent path to `enabled_roots`.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from gvm_hooks.manifest import load_manifest


_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "activation-tracking-skill"
    / "SKILL.rules.toml"
)


def test_activation_tracking_manifest_parses_cleanly() -> None:
    """The authored manifest loads without error and produces exactly one rule."""
    manifest = load_manifest(_FIXTURE, skill_id="activation-tracking")

    assert manifest.skill_id == "activation-tracking"
    assert manifest.schema_version == 1
    assert len(manifest.rules) == 1


def test_authored_rule_matches_spec_excerpt() -> None:
    """Every field of the parsed rule matches the spec block in
    `implementation-guide.md` §2.2 Slice A. A spec drift here means the
    authored manifest has fallen out of sync with the impl-guide."""
    manifest = load_manifest(_FIXTURE, skill_id="activation-tracking")
    (rule,) = manifest.rules

    assert rule.name == "log-expert-after-shared-rules"
    assert rule.event == "Stop"
    assert rule.enforcement == "warn"
    assert rule.on_error == "continue"
    assert rule.failure_mode == "attribution-loss"
    assert rule.gated_artefact_or_tool == "log-expert.py"

    assert rule.predicate.type == "tool-sequence"
    config = rule.predicate.config
    assert config["after_tool"] == "Read"
    assert config["within_next_n_calls"] == 10
    assert config["expected_tool"] == "Bash"
    assert config["after_arg_match"]["path_regex"] == r"shared-rules\.md$"
    assert config["expected_command_match"]["command_regex"] == r"log-expert\.py"


def test_no_tail_checks_authored() -> None:
    """Slice A does not author tail-checks; they land in Slice I (P7-C09).

    Assert directly on the raw TOML rather than on `manifest.tail_checks` —
    the dataclass default is `()`, and the validator's key is singular
    (`tail_check`, per `_passthrough_tail_checks`), so an assertion on the
    parsed manifest would be vacuously true if a future author added a
    misspelled `[[tail_checks]]` block (plural). The raw-TOML check
    catches both spellings and is the load-bearing scope-marker for
    Slice A.
    """
    doc = tomllib.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert "tail_check" not in doc, (
        "Slice A authors zero tail-checks; remove the [[tail_check]] "
        "block (lands in Slice I / P7-C09)"
    )
    assert "tail_checks" not in doc, (
        "Slice A authors zero tail-checks; the validator's key is "
        "singular `tail_check` — a plural `[[tail_checks]]` block would "
        "be silently dropped at load (validator scope: P7-C09)"
    )
