"""Tests for `_roster_index` — the roster index generator (P33-C01).

Covers schema ADR-107 (index contract) and migration ADR-306 (generator):
- `generate_index` first creation (current_index=None, STR-7),
- prose preservation around the two markers (TC-STR-3-02),
- column derivation (file / experts / activation signal / token estimate),
- uniform table shape across tiers, idempotence (TC-STR-4-02 round-trip),
- malformed half-marker rejection,
- `regenerate_all` writing the three indexes,
- the realistic-fixture variant (TDD-3 — parsing domain).
"""

from pathlib import Path

import pytest

from _roster_index import (
    MARKER_BEGIN,
    MARKER_END,
    IndexTarget,
    generate_index,
    index_targets,
    regenerate_all,
)

_FENCE = chr(96) * 3


def _roster(
    file_id: str, signal: str, experts: tuple[str, ...], tier: str = "2a"
) -> str:
    """Build a migrated-format roster file (schema §4.1 anatomy)."""
    lines = [
        "---",
        f'tier: "{tier}"',
        f'file-id: "{file_id}"',
        f'activation-signal: "{signal}"',
        "---",
        "",
        "# Heading — Specialist",
        "",
    ]
    for name in experts:
        lines += [
            f"## {name} — Role",
            "",
            f"{_FENCE}roster-entry",
            f'canonical-name: "{name}"',
            f'preferred-citation: "{name}"',
            f'citation-aliases: ["{name}"]',
            f'tier: "{tier}"',
            'classification: "Canonical"',
            f'activation-signals: ["{signal}"]',
            _FENCE,
            "",
        ]
    return "\n".join(lines)


def _write(base: Path, rel: str, content: str) -> str:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)


# --- first creation (STR-7) ------------------------------------------------


class TestGenerateIndexFirstCreation:
    def test_none_current_index_emits_markers_and_table(self, tmp_path):
        p = _write(
            tmp_path,
            "domain/refactoring.md",
            _roster("domain/refactoring.md", "refactoring", ("Martin Fowler",)),
        )
        out = generate_index("2a", (p,), None)
        assert MARKER_BEGIN in out
        assert MARKER_END in out
        assert out.index(MARKER_BEGIN) < out.index(MARKER_END)
        assert "domain/refactoring.md" in out
        assert "Martin Fowler" in out
        # a minimal prose header precedes the markers
        assert out.lstrip().startswith("#")
        assert out.index("#") < out.index(MARKER_BEGIN)

    def test_unparseable_roster_file_propagates_value_error(self, tmp_path):
        """F-10 / TDD-3 — `_table_row` raises `ValueError` when its target
        file does not parse. `generate_index` propagates that uncaught so
        a missing/malformed roster file fails the index regeneration loud
        rather than silently producing a row with empty fields. Pin the
        ValueError path; a regression that swallowed it would be invisible
        to the existing happy-path coverage."""
        # An unterminated frontmatter — `_roster_parser.parse` returns
        # `ParseResult.ok=False`, which `_table_row` lifts to ValueError.
        p = _write(
            tmp_path,
            "domain/broken.md",
            "---\nclassification: domain\n",  # no closing `---`
        )
        with pytest.raises(ValueError) as excinfo:
            generate_index("2a", (p,), None)
        assert "broken.md" in str(excinfo.value)

    def test_unknown_tier_uses_fallback_label(self, tmp_path):
        # generate_index is public; a tier outside _INDEXES still produces a
        # valid index via the _label_for_tier fallback
        p = _write(tmp_path, "domain/u.md", _roster("domain/u.md", "u", ("A",)))
        out = generate_index("99", (p,), None)
        assert "Tier 99" in out
        assert MARKER_BEGIN in out and MARKER_END in out


# --- prose preservation (ADR-107 / TC-STR-3-02) ----------------------------


class TestGenerateIndexProsePreservation:
    def test_prose_outside_markers_is_byte_preserved(self, tmp_path):
        p = _write(
            tmp_path,
            "domain/tdd.md",
            _roster("domain/tdd.md", "tdd", ("Kent Beck",)),
        )
        before = "# Domain Index\n\nHand-authored loading instructions.\n\n"
        after = "\n## Loading Instructions\n\nLoad via the path.\n"
        current = before + MARKER_BEGIN + "\n| OLD | TABLE |\n" + MARKER_END + after
        out = generate_index("2a", (p,), current)
        assert out.startswith(before)
        assert out.endswith(after)
        assert "| OLD | TABLE |" not in out
        assert "domain/tdd.md" in out


# --- column derivation -----------------------------------------------------


class TestTableRowDerivation:
    def test_columns_derived_from_per_file_source(self, tmp_path):
        p = _write(
            tmp_path,
            "domain/security.md",
            _roster("domain/security.md", "security", ("Ross Anderson", "OWASP")),
        )
        tokens = len(Path(p).read_bytes()) // 4
        out = generate_index("2a", (p,), None)
        row = next(ln for ln in out.splitlines() if "domain/security.md" in ln)
        assert "Ross Anderson, OWASP" in row
        assert "security" in row
        assert str(tokens) in row

    def test_uniform_columns_across_tiers(self, tmp_path):
        dom = _write(
            tmp_path, "domain/x.md", _roster("domain/x.md", "x", ("A",), tier="2a")
        )
        stk = _write(
            tmp_path, "stack/y.md", _roster("stack/y.md", "y", ("B",), tier="3")
        )
        out_dom = generate_index("2a", (dom,), None)
        out_stk = generate_index("3", (stk,), None)
        header = "| File | Experts | Activation Signal | ~Tokens |"
        assert header in out_dom
        assert header in out_stk

    def test_zero_entry_file_still_produces_a_row(self, tmp_path):
        p = _write(
            tmp_path,
            "domain/empty.md",
            _roster("domain/empty.md", "empty", ()),
        )
        out = generate_index("2a", (p,), None)
        row = next(ln for ln in out.splitlines() if "domain/empty.md" in ln)
        # a well-formed 4-column row even when the Experts cell is empty
        assert row.startswith("| ") and row.endswith(" |")
        assert row.count("|") == 5

    def test_pipe_in_a_field_value_is_escaped(self, tmp_path):
        # a literal pipe in a canonical name must not add a spurious column
        p = _write(
            tmp_path,
            "domain/pipe.md",
            _roster("domain/pipe.md", "sig", ("A|B Expert",)),
        )
        out = generate_index("2a", (p,), None)
        row = next(ln for ln in out.splitlines() if "domain/pipe.md" in ln)
        assert r"A\|B Expert" in row

    def test_multiple_files_produce_one_row_each_in_argument_order(self, tmp_path):
        paths = [
            _write(
                tmp_path, f"domain/{fid}.md", _roster(f"domain/{fid}.md", fid, ("E",))
            )
            for fid in ("gamma", "alpha", "beta")
        ]
        out = generate_index("2a", tuple(paths), None)
        body = out.split(MARKER_BEGIN, 1)[1].split(MARKER_END, 1)[0]
        data_rows = [ln for ln in body.splitlines() if ln.startswith("| domain/")]
        # one data row per file, preserving the argument order (not sorted)
        assert [r.split("|")[1].strip() for r in data_rows] == [
            "domain/gamma.md",
            "domain/alpha.md",
            "domain/beta.md",
        ]


# --- idempotence (TC-STR-4-02 round-trip) ----------------------------------


class TestIdempotence:
    def test_regenerating_own_output_is_stable(self, tmp_path):
        p = _write(tmp_path, "domain/r.md", _roster("domain/r.md", "r", ("A", "C")))
        out1 = generate_index("2a", (p,), None)
        out2 = generate_index("2a", (p,), out1)
        assert out1 == out2
        out3 = generate_index("2a", (p,), out2)
        assert out2 == out3


# --- malformed marker pair -------------------------------------------------


class TestMalformedMarkers:
    def test_opening_marker_without_closing_raises(self, tmp_path):
        p = _write(tmp_path, "domain/m.md", _roster("domain/m.md", "m", ("A",)))
        bad = "# Prose\n\n" + MARKER_BEGIN + "\n| stale |\n"
        with pytest.raises(ValueError, match="marker"):
            generate_index("2a", (p,), bad)

    def test_closing_marker_without_opening_raises(self, tmp_path):
        p = _write(tmp_path, "domain/m2.md", _roster("domain/m2.md", "m", ("A",)))
        bad = "# Prose\n\n| stale |\n" + MARKER_END + "\n"
        with pytest.raises(ValueError, match="marker"):
            generate_index("2a", (p,), bad)

    def test_duplicated_marker_raises_rather_than_truncating_prose(self, tmp_path):
        # a marker literal quoted in hand-authored prose must NOT be mistaken
        # for the real region and silently discard the prose between them
        p = _write(tmp_path, "domain/d.md", _roster("domain/d.md", "d", ("A",)))
        bad = (
            "# Prose quoting the marker: " + MARKER_BEGIN + "\n\n"
            "Keep this hand-authored paragraph.\n\n"
            + MARKER_BEGIN
            + "\n| real |\n"
            + MARKER_END
            + "\n"
        )
        with pytest.raises(ValueError, match="exactly one"):
            generate_index("2a", (p,), bad)

    def test_reversed_marker_order_raises(self, tmp_path):
        p = _write(tmp_path, "domain/rev.md", _roster("domain/rev.md", "r", ("A",)))
        bad = "# Prose\n\n" + MARKER_END + "\n| stale |\n" + MARKER_BEGIN + "\n"
        with pytest.raises(ValueError, match="reverse order"):
            generate_index("2a", (p,), bad)


# --- regenerate_all --------------------------------------------------------


class TestRegenerateAll:
    def test_writes_three_indexes_and_returns_paths(self, tmp_path):
        _write(tmp_path, "domain/a.md", _roster("domain/a.md", "a", ("A",), "2a"))
        _write(tmp_path, "stack/b.md", _roster("stack/b.md", "b", ("B",), "3"))
        _write(tmp_path, "industry/c.md", _roster("industry/c.md", "c", ("C",), "2b"))
        written = regenerate_all(str(tmp_path))
        assert len(written) == 3
        for name in (
            "domain-specialists.md",
            "stack-specialists.md",
            "industry-specialists.md",
        ):
            idx = tmp_path / name
            assert idx.exists()
            assert MARKER_BEGIN in idx.read_text(encoding="utf-8")

    def test_creates_industry_index_when_absent(self, tmp_path):
        _write(tmp_path, "domain/a.md", _roster("domain/a.md", "a", ("A",), "2a"))
        assert not (tmp_path / "industry-specialists.md").exists()
        regenerate_all(str(tmp_path))
        assert (tmp_path / "industry-specialists.md").exists()

    def test_existing_index_prose_preserved_on_regenerate(self, tmp_path):
        p = _write(tmp_path, "domain/a.md", _roster("domain/a.md", "a", ("A",), "2a"))
        prose = "# Domain\n\nKeep this prose.\n\n"
        (tmp_path / "domain-specialists.md").write_text(
            prose + MARKER_BEGIN + "\n| OLD |\n" + MARKER_END + "\n",
            encoding="utf-8",
        )
        regenerate_all(str(tmp_path))
        out = (tmp_path / "domain-specialists.md").read_text(encoding="utf-8")
        assert out.startswith(prose)
        assert "| OLD |" not in out
        assert p  # path used


# --- realistic-fixture variant (TDD-3 — parsing domain) --------------------


class TestRealisticFixture:
    def test_prose_with_table_like_content_and_bom_and_zero_entries(self, tmp_path):
        # a roster file with a UTF-8 BOM prefix
        bom_content = _roster("domain/bom.md", "bom", ("Bom Expert",))
        bom_path = tmp_path / "domain" / "bom.md"
        bom_path.parent.mkdir(parents=True, exist_ok=True)
        bom_path.write_bytes(b"\xef\xbb\xbf" + bom_content.encode("utf-8"))
        # a zero-entry roster file
        empty = _write(tmp_path, "domain/empty.md", _roster("domain/empty.md", "e", ()))
        # current_index: no markers, prose contains its own pipe-table and a
        # near-miss line that resembles but is not a real marker
        near_miss = "<!-- GENERATED-TABLE -->"
        assert near_miss != MARKER_BEGIN
        prose = (
            "# Domain Index\n\n"
            "| Legacy | Table |\n|--------|-------|\n| keep | this |\n\n"
            f"{near_miss}\n\nMore hand-authored prose.\n"
        )
        out = generate_index("2a", (str(bom_path), empty), prose)
        # judgement call 2: no-marker current_index is preserved whole
        assert "| Legacy | Table |" in out
        assert "| keep | this |" in out
        assert near_miss in out
        # the generated table is appended with real markers
        assert MARKER_BEGIN in out
        assert MARKER_END in out
        # BOM does not leak into the expert cell
        assert "Bom Expert" in out
        assert "\ufeff" not in out  # U+FEFF byte-order mark, escaped for readability
        # zero-entry file still has a row
        assert "domain/empty.md" in out


# --- index_targets (P33-C02 — shared discovery for VAL-4) ------------------


class TestIndexTargets:
    def test_returns_three_targets_with_discovered_files(self, tmp_path):
        _write(tmp_path, "domain/a.md", _roster("domain/a.md", "a", ("A",), "2a"))
        _write(tmp_path, "domain/b.md", _roster("domain/b.md", "b", ("B",), "2a"))
        _write(tmp_path, "stack/s.md", _roster("stack/s.md", "s", ("S",), "3"))
        targets = index_targets(str(tmp_path))
        assert len(targets) == 3
        assert all(isinstance(t, IndexTarget) for t in targets)
        by_tier = {t.tier: t for t in targets}
        assert set(by_tier) == {"2a", "3", "2b"}
        dom = by_tier["2a"]
        assert dom.index_path.endswith("domain-specialists.md")
        assert len(dom.roster_files) == 2
        assert dom.roster_files == tuple(sorted(dom.roster_files))
        assert dom.current_index is None  # no index file on disk yet
        assert by_tier["2b"].roster_files == ()  # no industry/ directory

    def test_current_index_is_read_when_the_index_file_exists(self, tmp_path):
        _write(tmp_path, "domain/a.md", _roster("domain/a.md", "a", ("A",), "2a"))
        (tmp_path / "domain-specialists.md").write_text(
            "# Existing prose\n", encoding="utf-8"
        )
        dom = next(t for t in index_targets(str(tmp_path)) if t.tier == "2a")
        assert dom.current_index == "# Existing prose\n"


def test_indexes_drift_guard_fires_on_subdir_divergence(tmp_path):
    """The module-load drift guard in `_roster_index` raises RuntimeError if
    `_INDEXES`' subdir set diverges from `_roster_schema.TIER_SUBDIRECTORIES`
    (ADR-109 single source). Exercised in a subprocess so a deliberately
    broken import cannot pollute this interpreter's module cache."""
    import subprocess
    import sys

    script = (
        "import _roster_schema\n"
        "_roster_schema.TIER_SUBDIRECTORIES = ('domain', 'stack')\n"
        "try:\n"
        "    import _roster_index\n"
        "except RuntimeError as exc:\n"
        "    assert 'TIER_SUBDIRECTORIES' in str(exc), str(exc)\n"
        "    print('GUARD_FIRED')\n"
        "else:\n"
        "    raise SystemExit('drift guard did not fire')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(Path(__file__).parent),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "GUARD_FIRED" in result.stdout
