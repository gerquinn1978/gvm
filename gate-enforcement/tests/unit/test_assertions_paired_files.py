"""Unit tests for ``gvm_hooks.assertions.paired_files`` (P7-C08).

Covers the config schema (``validate_config``) and the ``evaluate``
branches: zero-match fail-closed, all-pairs-complete pass, missing pair,
empty pair, empty primary, plus a TDD-3 realistic-fixture variant
(filesystem shapes that break the happy-path mental model).

TDD-2: no mocks — real files on ``tmp_path`` and the real module. The
``baselines`` mapping is a value, not a collaborator.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.assertions import paired_files
from gvm_hooks.baselines import BaselineState
from gvm_hooks.errors import ConfigError


def _event(project_root: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="unit",
        session_start_ts="2026-06-02T12:00:00.000Z",
        audit_path=project_root / "audit.jsonl",
    )


def _evaluate(project_root: Path, config: dict, baselines=None):
    return paired_files.evaluate(
        _event(project_root),
        config,
        baselines or {},
        project_root=project_root,
    )


_CFG = {"primary_glob": "specs/*.md", "pair_suffix": ".html"}


# --- module shape (Brooks conceptual integrity) -------------------------


def test_baseline_shape_is_full_mapping() -> None:
    assert paired_files.BASELINE_SHAPE == "full-mapping"


def test_evaluate_signature_has_keyword_only_project_root() -> None:
    import inspect

    param = inspect.signature(paired_files.evaluate).parameters.get("project_root")
    assert param is not None
    assert param.kind == inspect.Parameter.KEYWORD_ONLY


# --- validate_config -----------------------------------------------------


def test_validate_rejects_non_mapping() -> None:
    with pytest.raises(ConfigError, match="must be a mapping"):
        paired_files.validate_config(["not", "a", "mapping"])  # type: ignore[arg-type]


def test_validate_rejects_unknown_key() -> None:
    with pytest.raises(ConfigError, match="unknown config key"):
        paired_files.validate_config({**_CFG, "primary_suffix": ".md"})


@pytest.mark.parametrize("missing", ["primary_glob", "pair_suffix"])
def test_validate_rejects_missing_required(missing: str) -> None:
    cfg = {k: v for k, v in _CFG.items() if k != missing}
    with pytest.raises(ConfigError, match="required key"):
        paired_files.validate_config(cfg)


@pytest.mark.parametrize("bad", ["", 123, None])
def test_validate_rejects_bad_primary_glob(bad) -> None:
    with pytest.raises(ConfigError, match="primary_glob"):
        paired_files.validate_config({"primary_glob": bad, "pair_suffix": ".html"})


@pytest.mark.parametrize("bad", ["", 123, None])
def test_validate_rejects_bad_pair_suffix_type(bad) -> None:
    with pytest.raises(ConfigError, match="pair_suffix"):
        paired_files.validate_config({"primary_glob": "specs/*.md", "pair_suffix": bad})


def test_validate_rejects_pair_suffix_without_leading_dot() -> None:
    with pytest.raises(ConfigError, match="must start with"):
        paired_files.validate_config(
            {"primary_glob": "specs/*.md", "pair_suffix": "html"}
        )


def test_validate_rejects_bare_dot_pair_suffix() -> None:
    # ".": non-empty, dot-prefixed — passes the prior checks but
    # Path.with_suffix(".") raises at runtime. Must fail-fast at load.
    with pytest.raises(ConfigError, match="bare '.'"):
        paired_files.validate_config({"primary_glob": "specs/*.md", "pair_suffix": "."})


def test_validate_accepts_well_formed() -> None:
    paired_files.validate_config(_CFG)  # no raise


# --- evaluate branches ---------------------------------------------------


def _make_specs(tmp_path: Path) -> Path:
    specs = tmp_path / "specs"
    specs.mkdir()
    return specs


def test_zero_matches_fail_closed(tmp_path: Path) -> None:
    _make_specs(tmp_path)
    r = _evaluate(tmp_path, _CFG)
    assert r.passed is False
    assert "matched no files" in r.reason
    assert r.observed["match_count"] == 0
    assert r.observed["pairs"] == []


def test_all_pairs_complete_pass(tmp_path: Path) -> None:
    specs = _make_specs(tmp_path)
    (specs / "a.md").write_text("x\n", encoding="utf-8")
    (specs / "a.html").write_text("<x/>\n", encoding="utf-8")
    r = _evaluate(tmp_path, _CFG)
    assert r.passed is True
    assert r.reason == ""
    assert r.observed["match_count"] == 1
    assert r.observed["pairs"][0]["primary"] == "specs/a.md"
    assert r.observed["pairs"][0]["pair"] == "specs/a.html"


def test_missing_pair_fails(tmp_path: Path) -> None:
    specs = _make_specs(tmp_path)
    (specs / "a.md").write_text("x\n", encoding="utf-8")  # no a.html
    r = _evaluate(tmp_path, _CFG)
    assert r.passed is False
    assert "specs/a.html" in r.reason
    assert r.observed["pairs"][0]["pair_ok"] is False


def test_empty_pair_fails(tmp_path: Path) -> None:
    specs = _make_specs(tmp_path)
    (specs / "a.md").write_text("x\n", encoding="utf-8")
    (specs / "a.html").write_text("", encoding="utf-8")  # 0 bytes
    r = _evaluate(tmp_path, _CFG)
    assert r.passed is False
    assert "specs/a.html" in r.reason


def test_empty_primary_fails(tmp_path: Path) -> None:
    specs = _make_specs(tmp_path)
    (specs / "a.md").write_text("", encoding="utf-8")  # 0-byte primary
    (specs / "a.html").write_text("<x/>\n", encoding="utf-8")
    r = _evaluate(tmp_path, _CFG)
    assert r.passed is False
    assert "specs/a.md: primary missing or empty" in r.reason


def test_reason_counts_primaries_not_checks(tmp_path: Path) -> None:
    # One primary failing BOTH legs (empty primary AND missing pair) must
    # read "1 of 1", not "2 of 1" — the counter is over primaries.
    specs = _make_specs(tmp_path)
    (specs / "a.md").write_text("", encoding="utf-8")  # empty primary, no a.html
    r = _evaluate(tmp_path, _CFG)
    assert r.passed is False
    assert r.reason.startswith("1 of 1 ")


def test_baselines_used_for_diagnostic_only(tmp_path: Path) -> None:
    specs = _make_specs(tmp_path)
    (specs / "a.md").write_text("x\n", encoding="utf-8")
    (specs / "a.html").write_text("<x/>\n", encoding="utf-8")
    # A baseline entry keyed by the primary's rel path — diagnostic count
    # reflects it, but the pass/fail decision does not depend on it.
    baselines = {"specs/a.md": BaselineState(existed=True, line_count=1, file_hash="h")}
    r = _evaluate(tmp_path, _CFG, baselines)
    assert r.passed is True
    assert r.observed["baseline_keys_seen"] == 1


# --- TDD-3 realistic-fixture variant ------------------------------------


def test_evaluate_realistic_fixture_shapes(tmp_path: Path) -> None:
    """Filesystem shapes outside the ``specs/foo.md`` happy path.

    - primary with NO extension (``README`` -> ``README.html``)
    - Unicode filename
    - nested match (``docs/sub/x.md`` via ``docs/**/*.md``)
    - a directory whose name matches the glob (must NOT count as a file)
    - a pair that exists but is a directory (``is_file`` must reject it)
    """
    docs = tmp_path / "docs"
    (docs / "sub").mkdir(parents=True)

    # No-extension primary with a matching .txt pair.
    (tmp_path / "README").write_text("readme\n", encoding="utf-8")
    (tmp_path / "README.txt").write_text("pair\n", encoding="utf-8")

    # Unicode-named pair, complete.
    (docs / "naïve.md").write_text("u\n", encoding="utf-8")
    (docs / "naïve.txt").write_text("u-pair\n", encoding="utf-8")

    # Nested primary whose pair is a DIRECTORY (not a regular file) → fail.
    (docs / "sub" / "x.md").write_text("n\n", encoding="utf-8")
    (docs / "sub" / "x.txt").mkdir()  # directory, not a file

    # Glob that also structurally matches a directory entry: ensure a dir
    # ending in .md is not treated as a satisfied primary file.
    (docs / "folder.md").mkdir()

    cfg = {"primary_glob": "docs/**/*.md", "pair_suffix": ".txt"}
    r = _evaluate(tmp_path, cfg)

    # naïve.md ok; sub/x.md pair is a dir → fail; folder.md is a dir → fail.
    assert r.passed is False
    by_primary = {p["primary"]: p for p in r.observed["pairs"]}
    assert by_primary["docs/naïve.md"]["pair_ok"] is True
    assert by_primary["docs/sub/x.md"]["pair_ok"] is False  # pair is a dir
    assert by_primary["docs/folder.md"]["primary_ok"] is False  # primary is a dir

    # Separately: the no-extension primary at the root pairs cleanly.
    r2 = _evaluate(tmp_path, {"primary_glob": "README", "pair_suffix": ".txt"})
    assert r2.passed is True
    assert r2.observed["pairs"][0]["primary"] == "README"
    assert r2.observed["pairs"][0]["pair"] == "README.txt"
