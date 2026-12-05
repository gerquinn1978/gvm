"""P42-C04 (ADR-PG-005) — `detect_deprecated_keys` unit tests (the
integration-closure rewrite of the retired `test_stale_glob_detector.py`).

The retired `detect_stale_paired_globs` fired only on a *relative*
`primary_path_glob` on a `paired-file` rule — the P4-C06b "silently dead glob"
symptom. ADR-PG-003 makes a relative arg-match glob work, dissolving that
premise. This detector instead flags any **deprecated config key** (regardless
of glob shape), for every predicate that declares one.

Single-source (Hunt & Thomas, shared rule 29): the deprecated-key→canonical
mapping is NOT re-declared here — the detector aggregates each predicate's
`DEPRECATED_KEYS` map (the same maps `manifest._validate_predicate` consumes for
loader-time normalisation) via `predicates.REGISTRY`. Today that is
`paired_file` (`primary_path_glob`→`primary_arg_glob`) and `triage_bypass`
(`path_denylist`→`arg_path_denylist`); a future deprecation extends a predicate
map and this detector picks it up with NO change.
"""

from __future__ import annotations

import textwrap

from gvm_hooks._global_rules import DeprecatedKeyFinding, detect_deprecated_keys


def test_detects_deprecated_paired_key_any_glob_shape() -> None:
    """The deprecated KEY is flagged regardless of glob shape — including the
    `*/`-prefixed glob the retired (relative-only) detector deliberately ignored.
    The deprecation is about the key name, not the glob value."""
    for glob in ("specs/*.md", "*/specs/*.md", "/abs/specs/*.md"):
        manifest = textwrap.dedent(
            f"""\
            schema_version = 1
            [[rules]]
            name = "specs-md-must-have-html-companion"
            event = "Stop"
            enforcement = "warn"
            [rules.predicate]
            type = "paired-file"
            [rules.predicate.config]
            primary_path_arg = "file_path"
            primary_suffix = ".md"
            pair_suffix = ".html"
            within_next_n_writes = 20
            primary_path_glob = "{glob}"
            """
        )
        assert detect_deprecated_keys(manifest) == [
            DeprecatedKeyFinding(
                rule_name="specs-md-must-have-html-companion",
                deprecated_key="primary_path_glob",
                suggested="primary_arg_glob",
            )
        ], f"glob {glob!r} must be flagged for its deprecated KEY"


def test_detects_deprecated_triage_key() -> None:
    """Coverage the retired detector never had: `triage-bypass`'s deprecated
    `path_denylist` → canonical `arg_path_denylist`."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        name = "triage-guard"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "triage-bypass"
        [rules.predicate.config]
        finding_marker_regex = "FINDING-\\\\d+"
        disposition_marker_regex = "DISPOSITION:"
        require_ask_user_question_between = true
        path_denylist = ["vendor/*"]
        """
    )
    assert detect_deprecated_keys(manifest) == [
        DeprecatedKeyFinding(
            rule_name="triage-guard",
            deprecated_key="path_denylist",
            suggested="arg_path_denylist",
        )
    ]


def test_canonical_keys_not_flagged() -> None:
    """A manifest already on the canonical keys produces no findings."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        name = "r"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "paired-file"
        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 3
        primary_arg_glob = "specs/*.md"
        """
    )
    assert detect_deprecated_keys(manifest) == []


def test_non_deprecating_predicate_path_glob_not_flagged() -> None:
    """`content-shape` declares NO `DEPRECATED_KEYS`; its `path_glob` (a
    cwd-relative filesystem glob where a bare `specs/[!f]*.md` is correct) must
    never be flagged — the detector is scoped to predicates that declare a
    deprecated-key map."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        name = "changelog"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "content-shape"
        [rules.predicate.config]
        on_missing_file = "skip"
        path_glob = "specs/[!f]*.md"
        must_contain = "## Changelog"
        """
    )
    assert detect_deprecated_keys(manifest) == []


def test_unknown_predicate_type_skipped() -> None:
    """A rule whose predicate type is not in the REGISTRY skips cleanly (the
    raw-TOML detector does not validate; an unknown type simply has no
    deprecated-key map to consult)."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        name = "r"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "not-a-real-predicate"
        [rules.predicate.config]
        primary_path_glob = "specs/*.md"
        """
    )
    assert detect_deprecated_keys(manifest) == []


def test_realistic_mixed_manifest_flags_each_deprecated_key() -> None:
    """TDD-3 realistic fixture (parsing domain): a real-shaped manifest mixing a
    deprecated paired-file key, a deprecated triage-bypass key, a canonical
    paired-file key, and a non-deprecating content-shape rule. Exactly two
    findings, one per deprecated key, each naming its own canonical."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1

        [[rules]]
        name = "specs-pairing"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "paired-file"
        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 20
        primary_path_glob = "specs/*.md"

        [[rules]]
        name = "triage-guard"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "triage-bypass"
        [rules.predicate.config]
        finding_marker_regex = "FINDING-\\\\d+"
        disposition_marker_regex = "DISPOSITION:"
        require_ask_user_question_between = true
        path_denylist = ["vendor/*"]

        [[rules]]
        name = "already-canonical"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "paired-file"
        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".rst"
        pair_suffix = ".html"
        within_next_n_writes = 5
        primary_arg_glob = "docs/*.rst"

        [[rules]]
        name = "changelog"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "content-shape"
        [rules.predicate.config]
        on_missing_file = "skip"
        path_glob = "specs/[!f]*.md"
        must_contain = "## Changelog"
        """
    )
    findings = detect_deprecated_keys(manifest)
    assert {(f.rule_name, f.deprecated_key, f.suggested) for f in findings} == {
        ("specs-pairing", "primary_path_glob", "primary_arg_glob"),
        ("triage-guard", "path_denylist", "arg_path_denylist"),
    }


def test_both_deprecated_and_canonical_in_one_rule_flags_only_deprecated() -> None:
    """Human-error edge: the operator adds the canonical key but forgets to
    delete the deprecated one. The manifest loader's at-most-one-of cross-axis
    rejects this at validation, but the raw-TOML detector runs pre-validation —
    it must emit exactly ONE finding (for the deprecated key it should remove),
    not two, and not crash."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        name = "double-keyed"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "paired-file"
        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 3
        primary_arg_glob = "specs/*.md"
        primary_path_glob = "specs/*.md"
        """
    )
    assert detect_deprecated_keys(manifest) == [
        DeprecatedKeyFinding(
            rule_name="double-keyed",
            deprecated_key="primary_path_glob",
            suggested="primary_arg_glob",
        )
    ]


def test_unnamed_rule_uses_unnamed_sentinel() -> None:
    """TDD-3 (parsing — unnamed entry): a rule with no `name` key falls back to
    the '<unnamed>' sentinel in the finding (review I-9, R30)."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "paired-file"
        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 20
        primary_path_glob = "specs/*.md"
        """
    )
    findings = detect_deprecated_keys(manifest)
    assert len(findings) == 1
    assert findings[0].rule_name == "<unnamed>"
    assert findings[0].deprecated_key == "primary_path_glob"


def test_empty_value_deprecated_key_still_flagged() -> None:
    """TDD-3 (parsing — empty/zero-length): the deprecation is about the KEY's
    presence, not its value; an empty-string deprecated glob is still flagged
    (review I-9, R30)."""
    manifest = textwrap.dedent(
        """\
        schema_version = 1
        [[rules]]
        name = "empty-glob"
        event = "Stop"
        enforcement = "warn"
        [rules.predicate]
        type = "paired-file"
        [rules.predicate.config]
        primary_path_arg = "file_path"
        primary_suffix = ".md"
        pair_suffix = ".html"
        within_next_n_writes = 20
        primary_path_glob = ""
        """
    )
    findings = detect_deprecated_keys(manifest)
    assert findings == [
        DeprecatedKeyFinding(
            rule_name="empty-glob",
            deprecated_key="primary_path_glob",
            suggested="primary_arg_glob",
        )
    ]


def test_bom_prefixed_manifest_returns_empty_not_crash() -> None:
    """TDD-3 (parsing — UTF-8 BOM/mixed encoding): a manifest text carrying a
    leading BOM is invalid TOML (`tomllib` rejects a BOM); the detector returns
    [] without crashing the init-global warning path. `atomic_write_bytes` can
    emit a BOM, so this is a genuine field shape (review I-9, R30)."""
    assert detect_deprecated_keys("﻿schema_version = 1\n") == []


def test_malformed_toml_returns_empty_not_crash() -> None:
    """A malformed manifest is a different concern (load_global_rules fails
    closed elsewhere); the detector must not crash the init-global warning."""
    assert detect_deprecated_keys("this is = = not valid toml [[[") == []


def test_rules_not_a_list_returns_empty() -> None:
    """A manifest whose top-level `rules` is absent or malformed yields no
    findings (defensive — McConnell)."""
    assert detect_deprecated_keys("schema_version = 1\n") == []
    assert detect_deprecated_keys('schema_version = 1\nrules = "oops"\n') == []
