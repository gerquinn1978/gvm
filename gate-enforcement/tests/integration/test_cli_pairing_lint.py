"""P4-C01g — Outside-in acceptance tests for `gvm-hooks pairing lint`.

Synthetic-fixture tests prove the lint detects section-body drift between
paired MD and HTML files. Real-tree dogfood signal is surfaced by the
smoke step in the chunk handover, not asserted here.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src"


def _run_cli(*args: str) -> subprocess.CompletedProcess[bytes]:
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{_SRC_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(_SRC_ROOT)
    )
    env = {**os.environ, "PYTHONPATH": pythonpath}
    return subprocess.run(
        [sys.executable, "-m", "gvm_hooks", *args],
        capture_output=True,
        env=env,
        timeout=10,
        check=False,
    )


_CLEAN_MD = """\
# Title

Intro paragraph.

## Section A

Body text here with several words to give the similarity ratio room.

## Section B

More body text here, also with several words.
"""

_CLEAN_HTML = """\
<!DOCTYPE html>
<html><body>
<h1>Title</h1>
<p>Intro paragraph.</p>
<h2>Section A</h2>
<p>Body text here with several words to give the similarity ratio room.</p>
<h2>Section B</h2>
<p>More body text here, also with several words.</p>
</body></html>
"""

_DRIFT_HTML = """\
<!DOCTYPE html>
<html><body>
<h1>Title</h1>
<p>Intro paragraph.</p>
<h2>Section A</h2>
<p>Half.</p>
<h2>Section B</h2>
<p>More body text here, also with several words.</p>
</body></html>
"""


def _write_pair(tmp_path: Path, name: str, md: str, html: str) -> Path:
    md_path = tmp_path / f"{name}.md"
    html_path = tmp_path / f"{name}.html"
    md_path.write_text(md)
    html_path.write_text(html)
    return md_path


def test_pairing_lint_clean_fixture_exits_zero(tmp_path: Path) -> None:
    """Clean fixture (identical bodies) MUST report 0 drift findings,
    exit 0, and stdout MUST contain the count line so a crashed lint
    is distinguishable from clean (per feedback_no_silent_allows)."""
    md_path = _write_pair(tmp_path, "fixture-clean", _CLEAN_MD, _CLEAN_HTML)
    result = _run_cli("pairing", "lint", str(md_path))
    assert result.returncode == 0, (
        f"clean fixture expected exit 0 but got {result.returncode}\n"
        f"stdout: {result.stdout.decode()}\nstderr: {result.stderr.decode()}"
    )
    assert "0 drift findings" in result.stdout.decode()


def test_pairing_lint_drift_fixture_surfaces_findings(tmp_path: Path) -> None:
    """Drift fixture (Section A body half the words) MUST report
    `section-body-drift` in stderr and exit non-zero."""
    md_path = _write_pair(tmp_path, "fixture-drift", _CLEAN_MD, _DRIFT_HTML)
    result = _run_cli("pairing", "lint", str(md_path))
    stderr = result.stderr.decode()
    assert result.returncode != 0, (
        f"drift fixture expected exit != 0 but got 0\n"
        f"stdout: {result.stdout.decode()}\nstderr: {stderr}"
    )
    assert "section-body-drift" in stderr, stderr
    assert "section a" in stderr.lower(), stderr


def test_pairing_lint_missing_html_pair_exits_nonzero(tmp_path: Path) -> None:
    """If the paired HTML is absent, exit 1 with a clear stderr line
    naming the expected path (no silent allow)."""
    md_path = tmp_path / "lonely.md"
    md_path.write_text("# Title\n\nbody\n")
    result = _run_cli("pairing", "lint", str(md_path))
    assert result.returncode == 1
    stderr = result.stderr.decode()
    assert "paired HTML not found" in stderr, stderr
    assert "lonely.html" in stderr, stderr


def test_pairing_lint_no_args_exits_usage(tmp_path: Path) -> None:
    """`pairing lint` with no MD path → exit 2 + usage."""
    result = _run_cli("pairing", "lint")
    assert result.returncode == 2
