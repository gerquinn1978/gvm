"""P7-C04 ★ contract-registry loader acceptance test (TDD-1 surface).

The outermost surface of this library chunk is `contracts.load()` reading a
real `contract-registry.toml` from disk through the real shared-flock +
tomllib path. This test writes a registry file and asserts the loaded
`ContractRegistry` value and its query methods — no mocks (the file IS the
boundary).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from gvm_hooks.contracts import load


_REGISTRY = textwrap.dedent(
    """\
    schema_version = 1

    [[contracts]]
    name = "requirements-to-test-cases"
    producer = "gvm-requirements"
    artefact = "requirements/requirements.md"
    consumers = ["gvm-test-cases", "gvm-tech-spec"]
    description = "Requirements doc consumed downstream."

    [[contracts]]
    name = "specs-to-build"
    producer = "gvm-tech-spec"
    artefact = "specs/implementation-guide.md"
    consumers = ["gvm-build"]
    """
)


def _write(tmp_path: Path) -> Path:
    p = tmp_path / "contract-registry.toml"
    p.write_text(_REGISTRY, encoding="utf-8")
    return p


def test_load_reads_registry_from_disk(tmp_path: Path) -> None:
    reg = load(_write(tmp_path))

    assert reg.schema_version == 1
    assert len(reg.contracts) == 2
    names = {c.name for c in reg.contracts}
    assert names == {"requirements-to-test-cases", "specs-to-build"}


def test_for_consumer_returns_matching_contracts(tmp_path: Path) -> None:
    reg = load(_write(tmp_path))

    tc = reg.for_consumer("gvm-test-cases")
    assert [c.name for c in tc] == ["requirements-to-test-cases"]
    assert reg.for_consumer("nobody") == ()


def test_for_producer_returns_matching_contracts(tmp_path: Path) -> None:
    reg = load(_write(tmp_path))

    prod = reg.for_producer("gvm-tech-spec")
    assert [c.name for c in prod] == ["specs-to-build"]


def test_for_artefact_returns_owner_or_none(tmp_path: Path) -> None:
    reg = load(_write(tmp_path))

    owner = reg.for_artefact("specs/implementation-guide.md")
    assert owner is not None
    assert owner.producer == "gvm-tech-spec"
    assert reg.for_artefact("nonexistent/path.md") is None
