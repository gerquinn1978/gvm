"""Client wrapper for boundary 'artefact-existence-probe'.

Status: wired. Creates a real file and a missing path; exercises the
predicate against both — proves the Path.exists / Path.glob path.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from gvm_hooks.predicates import artefact_existence  # noqa: E402


def exercise() -> None:
    with tempfile.TemporaryDirectory(prefix="ws-artefact-") as tmp:
        present = Path(tmp) / "present.md"
        present.write_text("x", encoding="utf-8")
        missing = Path(tmp) / "missing.md"

        ok = artefact_existence.evaluate(
            event=None,  # type: ignore[arg-type]  # predicate ignores event
            config={"must_exist": True, "path": str(present)},
        )
        assert ok.passed

        bad = artefact_existence.evaluate(
            event=None,  # type: ignore[arg-type]
            config={"must_exist": True, "path": str(missing)},
        )
        assert not bad.passed
