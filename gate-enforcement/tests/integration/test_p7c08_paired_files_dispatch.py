"""P7-C08 ★ paired-files tail-check acceptance test (TDD-1 outside-in).

Real-chain integration: a TOML manifest declaring a ``paired-files``
``[[tail_check]]`` is parsed by the real ``manifest.load_manifest``, then
the real ``tail_check.run_all`` dispatches the real
``assertions.paired_files`` module against fixture files on disk. No
internal mocks (TDD-2) — the only inputs that are constructed by hand are
the ``CanonicalEvent`` (a value, not a collaborator) and the empty
``baselines`` mapping (paired-files is stateless; baselines is diagnostic
only under the P7-C08 "read current FS at Stop" resolution).

Scenarios:

1. **Complete pairs pass** — every ``specs/*.md`` has a non-empty
   ``specs/*.html`` companion → ``run_all`` returns one passing
   ``TailCheckResult``.
2. **Missing pair fails** — a ``.md`` with no ``.html`` companion →
   failing result naming the missing pair.
3. **Empty pair fails** — a ``.html`` companion that exists but is 0 bytes
   → failing result.
4. **Zero glob matches fail-closed** — a glob that matches nothing → a
   failing result (no silent allow).

This is the FIRST deliverable in P7-C08 (TDD-1 mandatory; the assertion is
reachable end-to-end via the Stop-hook dispatch). Unit tests in
``tests/unit/test_assertions_paired_files.py`` fall out of this test's
structural failures (Freeman & Pryce, GOOS).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from gvm_hooks._types import CanonicalEvent
from gvm_hooks.manifest import load_manifest
from gvm_hooks.tail_check import run_all


_TAIL_CHECK_NAME = "specs-md-html-pairs-complete-at-stop"


def _stop_event(project_root: Path) -> CanonicalEvent:
    return CanonicalEvent(
        kind="Stop",
        tool=None,
        args={},
        result=None,
        session_id="p7c08-acceptance",
        session_start_ts="2026-06-02T12:00:00.000Z",
        audit_path=project_root / "audit.jsonl",
    )


def _manifest_text() -> str:
    # A single Stop-irrelevant PreToolUse rule keeps the manifest non-empty
    # (rules array cannot be empty per ADR-RA-001); the paired-files
    # tail-check is the unit under test. paired-files is NOT growth-style
    # (P7-C08), so no preceding baseline-capture rule is required.
    return textwrap.dedent(
        f"""\
        schema_version = 1
        description = "P7-C08 acceptance fixture — paired-files tail-check."

        [[rules]]
        name = "noop-pretooluse-bash"
        event = "PreToolUse:Bash"
        enforcement = "warn"
        failure_mode = "coverage-gap"
        gated_artefact_or_tool = "Bash"

        [rules.predicate]
        type = "tool-sequence"

        [rules.predicate.config]
        after_tool = "Read"
        within_next_n_calls = 10

        [[tail_check]]
        name = "{_TAIL_CHECK_NAME}"
        artefact = "specs"
        description = "Every specs/*.md has a non-empty .html companion at Stop."

        [tail_check.assertion]
        type = "paired-files"

        [tail_check.assertion.config]
        primary_glob = "specs/*.md"
        pair_suffix = ".html"
        """
    )


def _load(project_root: Path):
    manifest_path = project_root / "SKILL.rules.toml"
    manifest_path.write_text(_manifest_text(), encoding="utf-8")
    return load_manifest(manifest_path, skill_id="p7c08-fixture")


def _run(project_root: Path):
    manifest = _load(project_root)
    return run_all(manifest, _stop_event(project_root), None, project_root)


def test_complete_pairs_pass(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "a.md").write_text("# A\n", encoding="utf-8")
    (specs / "a.html").write_text("<h1>A</h1>\n", encoding="utf-8")
    (specs / "b.md").write_text("# B\n", encoding="utf-8")
    (specs / "b.html").write_text("<h1>B</h1>\n", encoding="utf-8")

    results = _run(tmp_path)

    assert len(results) == 1
    r = results[0]
    assert r.tail_check_name == _TAIL_CHECK_NAME
    assert r.passed is True, r.reason
    assert r.observed["match_count"] == 2


def test_missing_pair_fails(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "a.md").write_text("# A\n", encoding="utf-8")
    (specs / "a.html").write_text("<h1>A</h1>\n", encoding="utf-8")
    (specs / "b.md").write_text("# B\n", encoding="utf-8")  # no b.html

    results = _run(tmp_path)

    r = results[0]
    assert r.passed is False
    assert "b.html" in r.reason


def test_empty_pair_fails(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "a.md").write_text("# A\n", encoding="utf-8")
    (specs / "a.html").write_text("", encoding="utf-8")  # 0 bytes

    results = _run(tmp_path)

    r = results[0]
    assert r.passed is False
    assert "a.html" in r.reason


def test_zero_matches_fail_closed(tmp_path: Path) -> None:
    (tmp_path / "specs").mkdir()  # empty — glob matches nothing

    results = _run(tmp_path)

    r = results[0]
    assert r.passed is False
    assert "specs/*.md" in r.reason
