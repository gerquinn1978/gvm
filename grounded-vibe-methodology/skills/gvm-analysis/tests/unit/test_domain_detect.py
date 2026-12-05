"""Unit tests for ``_shared/domain_detect.py`` (ADR-105)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _shared import domain_detect as dd


def _write_industry(
    dir_path: Path,
    *,
    filename: str,
    domain: str,
    activation: list[str],
    strong: list[str] | None = None,
) -> Path:
    """Write a canonical-roster-frontmatter industry file (schema v2.6.0).

    `activation` populates `column-signals:`; `strong` populates
    `strong-signals:`; `domain` populates `domain-name:`. The body carries
    one minimal valid expert entry so the canonical roster parser accepts
    the file.
    """
    col_signals = ", ".join(f'"{s}"' for s in activation)
    frontmatter = [
        "---",
        'tier: "2b"',
        f'file-id: "industry/{filename}"',
        f'activation-signal: "{domain} industry specialists"',
        f"column-signals: [{col_signals}]",
    ]
    if strong:
        strong_list = ", ".join(f'"{s}"' for s in strong)
        frontmatter.append(f"strong-signals: [{strong_list}]")
    frontmatter.append(f'domain-name: "{domain}"')
    frontmatter.append("---")
    body = [
        "",
        f"## {domain.replace('_', ' ').title()} Expert",
        "",
        "```roster-entry",
        f'canonical-name: "{domain.replace("_", " ").title()} Expert"',
        f'preferred-citation: "{domain.title().replace("_", "")}"',
        f'citation-aliases: ["{domain.title().replace("_", "")}"]',
        'tier: "2b"',
        'classification: "Recognised"',
        'activation-signals: ["any"]',
        "```",
        "",
        "**Source:** Test fixture",
        "",
        "**Expert score:**",
        "",
        "| Authority | Publication | Breadth | Adoption | Currency | Classification |",
        "|-----------|-------------|---------|----------|----------|----------------|",
        "| 3 | 3 | 3 | 3 | 3 | **Recognised** |",
        "",
        "**Work score — *Test*:**",
        "",
        "| Specificity | Depth | Currency | Influence | Classification |",
        "|-------------|-------|----------|-----------|----------------|",
        "| 3 | 3 | 3 | 3 | **Recognised** |",
        "",
        "### Role",
        "",
        "Test fixture entry.",
    ]
    (dir_path / filename).write_text("\n".join(frontmatter + body))
    return dir_path / filename


@pytest.fixture()
def credit_risk_dir(tmp_path):
    _write_industry(
        tmp_path,
        filename="credit-risk.md",
        domain="credit_risk",
        activation=["pd_pit", "pd_ttc", "lgd", "ead", "default_indicator"],
        strong=["rwa", "basel_iii"],
    )
    return tmp_path


# ---------------------------------------------------------------------------
# TC-AN-6-01 + TC-AN-6-02
# ---------------------------------------------------------------------------


def test_tc_an_6_01_credit_risk_match(credit_risk_dir):
    result = dd.detect(
        ["borrower_id", "loan_amount", "pd_pit", "lgd", "fico_score"],
        industry_dir=credit_risk_dir,
    )
    assert result["matched"] == "credit_risk"


def test_tc_an_6_02_signals_include_matching_columns(credit_risk_dir):
    result = dd.detect(
        ["borrower_id", "loan_amount", "pd_pit", "lgd", "fico_score"],
        industry_dir=credit_risk_dir,
    )
    assert "pd_pit" in result["signals"]
    assert "lgd" in result["signals"]
    assert len(result["signals"]) >= 2


def test_single_activation_signal_not_enough(credit_risk_dir):
    """A single activation signal should NOT confirm a match."""
    result = dd.detect(
        ["borrower_id", "loan_amount", "pd_pit", "fico_score"],
        industry_dir=credit_risk_dir,
    )
    assert result["matched"] is None


def test_strong_signal_single_match_confirms(credit_risk_dir):
    """A single `strong_signals` hit confirms the match."""
    result = dd.detect(
        ["borrower_id", "rwa"],  # rwa is strong
        industry_dir=credit_risk_dir,
    )
    assert result["matched"] == "credit_risk"
    assert result["signals"] == ["rwa"]


# ---------------------------------------------------------------------------
# TC-AN-8-01 unidentifiable
# ---------------------------------------------------------------------------


def test_tc_an_8_01_unidentifiable(credit_risk_dir):
    result = dd.detect(
        ["x", "y", "z", "value_1", "value_2"], industry_dir=credit_risk_dir
    )
    assert result["matched"] is None
    assert result["candidate_domain"] is None
    assert result["signals"] == []


# ---------------------------------------------------------------------------
# TC-AN-7-01 identifiable-but-no-file candidate
# ---------------------------------------------------------------------------


def test_tc_an_7_01_clinical_candidate_no_file(credit_risk_dir):
    # No clinical industry file, but clinical-signal columns present
    result = dd.detect(
        ["patient_id", "hba1c", "ldl", "triglycerides", "creatinine"],
        industry_dir=credit_risk_dir,
    )
    assert result["matched"] is None
    assert result["candidate_domain"] == "clinical"


# ---------------------------------------------------------------------------
# Malformed frontmatter
# ---------------------------------------------------------------------------


def test_missing_domain_name_skipped_with_warning(tmp_path, capsys):
    """A file with `column-signals` but no `domain-name` is rejected with a
    warning whose reason names `domain-name` specifically (independent of
    field-check order)."""
    (tmp_path / "bad.md").write_text(
        "---\ntier: \"2b\"\nfile-id: \"industry/bad.md\"\n"
        "activation-signal: \"x\"\ncolumn-signals: [\"foo\"]\n---\n"
    )
    result = dd.detect(["foo"], industry_dir=tmp_path)
    assert result["matched"] is None
    err = capsys.readouterr().err
    assert "skipping malformed industry file" in err
    assert "domain-name" in err


def test_missing_column_signals_skipped_with_warning(tmp_path, capsys):
    """A file with `domain-name` but no `column-signals` is rejected with a
    warning whose reason names `column-signals` specifically (independent of
    field-check order)."""
    (tmp_path / "bad.md").write_text(
        "---\ntier: \"2b\"\nfile-id: \"industry/bad.md\"\n"
        "activation-signal: \"x\"\ndomain-name: \"x\"\n---\n"
    )
    result = dd.detect(["foo"], industry_dir=tmp_path)
    assert result["matched"] is None
    err = capsys.readouterr().err
    assert "skipping malformed industry file" in err
    assert "column-signals" in err


def test_no_frontmatter_skipped_with_warning(tmp_path, capsys):
    (tmp_path / "narrative.md").write_text("# Just narrative\nNo frontmatter.\n")
    result = dd.detect(["foo"], industry_dir=tmp_path)
    assert result["matched"] is None
    assert "skipping malformed industry file" in capsys.readouterr().err


def test_malformed_file_does_not_block_match_in_sibling_file(tmp_path, capsys):
    """A broken credit-risk.md must not stop a market_risk match in market-risk.md."""
    (tmp_path / "broken.md").write_text("# no frontmatter\n")
    _write_industry(
        tmp_path,
        filename="market-risk.md",
        domain="market_risk",
        activation=["var", "delta", "pnl"],
    )
    result = dd.detect(["trade_id", "var", "delta"], industry_dir=tmp_path)
    assert result["matched"] == "market_risk"
    assert "skipping malformed industry file" in capsys.readouterr().err


def test_parse_industry_file_still_raises_for_direct_callers(tmp_path):
    """The low-level parser keeps the strict contract — only the loader skips."""
    bad = tmp_path / "bad.md"
    bad.write_text("# no frontmatter\n")
    with pytest.raises(dd.MalformedIndustryFileError):
        dd._parse_industry_file(bad)


# ---------------------------------------------------------------------------
# Case insensitivity
# ---------------------------------------------------------------------------


def test_case_insensitive_match(credit_risk_dir):
    result = dd.detect(["Borrower_Id", "PD_PIT", "LGD"], industry_dir=credit_risk_dir)
    assert result["matched"] == "credit_risk"
    # Original-case echo preserved in signals output.
    assert "PD_PIT" in result["signals"]
    assert "LGD" in result["signals"]


def test_whitespace_padded_columns_match(credit_risk_dir):
    result = dd.detect(["  PD_PIT  ", " lgd"], industry_dir=credit_risk_dir)
    assert result["matched"] == "credit_risk"
    # Original (padded) spelling echoed back.
    assert "  PD_PIT  " in result["signals"]


def test_duplicate_normalised_columns_use_first_spelling(credit_risk_dir):
    result = dd.detect(["PD_PIT", "pd_pit", "LGD"], industry_dir=credit_risk_dir)
    assert result["matched"] == "credit_risk"
    assert "PD_PIT" in result["signals"]
    assert "pd_pit" not in result["signals"]


def test_bom_prefixed_industry_file_parses(tmp_path):
    _write_industry(
        tmp_path,
        filename="credit-risk.md",
        domain="credit_risk",
        activation=["pd_pit", "lgd"],
    )
    # Re-write with a BOM prefix to confirm utf-8-sig handling survives.
    raw = (tmp_path / "credit-risk.md").read_text()
    (tmp_path / "credit-risk.md").write_text("\ufeff" + raw, encoding="utf-8")
    # Confirm the BOM IS physically on disk \u2014 otherwise this test passes
    # trivially regardless of the parser's BOM-tolerance contract.
    on_disk = (tmp_path / "credit-risk.md").read_bytes()
    assert on_disk[:3] == b"\xef\xbb\xbf", (
        "fixture must carry a BOM for the test to exercise utf-8-sig"
    )
    result = dd.detect(["pd_pit", "lgd"], industry_dir=tmp_path)
    assert result["matched"] == "credit_risk"


def test_strong_signals_absent_parses_as_empty(tmp_path):
    _write_industry(
        tmp_path,
        filename="x.md",
        domain="x",
        activation=["a", "b"],
    )
    result = dd.detect(["a", "b"], industry_dir=tmp_path)
    assert result["matched"] == "x"


def test_malformed_strong_signals_in_file_does_not_crash(tmp_path, capsys):
    """A file whose `strong-signals` is malformed in the canonical inline-list
    form (e.g. unquoted item) is rejected by the roster parser before the
    detector ever sees it. The detector treats it as malformed-skip rather
    than crashing — same contract as v2.5.0 had for legacy YAML."""
    (tmp_path / "bad.md").write_text(
        "---\ntier: \"2b\"\nfile-id: \"industry/bad.md\"\n"
        "activation-signal: \"x\"\ncolumn-signals: [\"a\", \"b\"]\n"
        "strong-signals: [unquoted_item]\n"  # malformed: list items must be quoted
        "domain-name: \"x\"\n---\n"
    )
    result = dd.detect(["a", "b"], industry_dir=tmp_path)
    # The file is malformed at the parser level — domain_detect must skip
    # gracefully, not crash and not match.
    assert result["matched"] is None
    err = capsys.readouterr().err
    assert "skipping malformed industry file" in err


# ---------------------------------------------------------------------------
# Deterministic ordering
# ---------------------------------------------------------------------------


def test_deterministic_first_match_when_two_domains_fit(tmp_path):
    _write_industry(
        tmp_path,
        filename="alpha.md",
        domain="alpha_domain",
        activation=["shared_a", "shared_b"],
    )
    _write_industry(
        tmp_path,
        filename="beta.md",
        domain="beta_domain",
        activation=["shared_a", "shared_b"],
    )
    result = dd.detect(["shared_a", "shared_b"], industry_dir=tmp_path)
    # Sorted directory order — "alpha.md" comes first
    assert result["matched"] == "alpha_domain"


# ---------------------------------------------------------------------------
# CLI smoke test
# ---------------------------------------------------------------------------


def test_cli_emits_expected_json_schema(tmp_path, credit_risk_dir):
    csv = tmp_path / "input.csv"
    csv.write_text("borrower_id,pd_pit,lgd,fico_score\n1,0.05,0.4,720\n")

    skill_root = Path(__file__).resolve().parents[2]
    script = skill_root / "scripts" / "domain_detect_cli.py"
    env_src = skill_root / "scripts"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(env_src) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--input",
            str(csv),
            "--industry-dir",
            str(credit_risk_dir),
        ],
        capture_output=True,
        text=True,
        cwd=str(skill_root),
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert set(payload.keys()) == {"matched", "signals", "candidate_domain"}
    assert payload["matched"] == "credit_risk"
