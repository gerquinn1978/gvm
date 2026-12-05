"""Client wrapper for boundary 'manifest-toml-read'.

Status: wired. Writes a real TOML manifest to disk and exercises the
production loader against it — proves the tomllib read + parse path.
"""
from __future__ import annotations

import sys
import tempfile
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from gvm_hooks.manifest import load_manifest  # noqa: E402


_MANIFEST = textwrap.dedent(
    """\
    schema_version = 1

    [[rules]]
    name = "ws-probe"
    event = "PreToolUse:Read"
    enforcement = "block"
    failure_mode = "coverage-gap"
    gated_artefact_or_tool = "Read"

    [rules.predicate]
    type = "artefact-existence"

    [rules.predicate.config]
    must_exist = true
    path = "/tmp/walking-skeleton-probe"
    """
)


def exercise() -> None:
    with tempfile.TemporaryDirectory(prefix="ws-manifest-") as tmp:
        path = Path(tmp) / "SKILL.rules.toml"
        path.write_text(_MANIFEST, encoding="utf-8")
        manifest = load_manifest(path, skill_id="walking-skeleton")
        assert manifest.schema_version == 1
        assert len(manifest.rules) == 1
        assert manifest.rules[0].name == "ws-probe"
