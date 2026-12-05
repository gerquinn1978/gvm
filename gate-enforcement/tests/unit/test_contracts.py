"""Unit tests for ``gvm_hooks.contracts`` (P7-C04).

Value-type invariants, query-method behaviour (incl. path normalisation),
absent-file → empty registry, malformed-registry → RegistryCorruptError,
and a TDD-3 realistic-fixture variant (Windows backslash + mixed case, BOM,
duplicate consumer, tolerated unknown key).

No mocks — real TOML files on tmp_path through the real load() path.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gvm_hooks.baselines import normalise_artefact_path
from gvm_hooks.contracts import Contract, ContractRegistry, load
from gvm_hooks.errors import RegistryCorruptError


# --- value types (Brooks — mirror BaselineState/AssertionResult) --------


def test_contract_is_frozen_and_slotted() -> None:
    c = Contract(name="n", producer="p", artefact="a.md", consumers=("x",))
    assert hasattr(Contract, "__slots__")
    with pytest.raises(Exception):
        c.name = "other"  # type: ignore[misc]


def test_registry_is_frozen_and_slotted() -> None:
    r = ContractRegistry(schema_version=1, contracts=())
    assert hasattr(ContractRegistry, "__slots__")
    with pytest.raises(Exception):
        r.schema_version = 2  # type: ignore[misc]


def test_contract_description_defaults_none() -> None:
    c = Contract(name="n", producer="p", artefact="a.md", consumers=())
    assert c.description is None


# --- query methods ------------------------------------------------------


def _registry() -> ContractRegistry:
    return ContractRegistry(
        schema_version=1,
        contracts=(
            Contract("c1", "prodA", "specs/a.md", ("cons1", "cons2")),
            Contract("c2", "prodB", "specs/b.md", ("cons2",)),
        ),
    )


def test_for_consumer() -> None:
    r = _registry()
    assert [c.name for c in r.for_consumer("cons2")] == ["c1", "c2"]
    assert [c.name for c in r.for_consumer("cons1")] == ["c1"]
    assert r.for_consumer("absent") == ()


def test_for_producer() -> None:
    r = _registry()
    assert [c.name for c in r.for_producer("prodA")] == ["c1"]
    assert r.for_producer("absent") == ()


def test_for_artefact_exact() -> None:
    r = _registry()
    assert r.for_artefact("specs/a.md").name == "c1"
    assert r.for_artefact("specs/missing.md") is None


def test_for_artefact_normalises_argument() -> None:
    # Backslash + trailing-slash-free Windows-style lookup must resolve the
    # forward-slash stored key (DR6-C9).
    r = _registry()
    assert r.for_artefact("specs\\a.md").name == "c1"


# --- load() file behaviour ----------------------------------------------


def test_absent_file_returns_empty_registry(tmp_path: Path) -> None:
    reg = load(tmp_path / "does-not-exist.toml")
    assert reg.schema_version == 1
    assert reg.contracts == ()


def test_directory_at_path_raises(tmp_path: Path) -> None:
    # A directory occupying the registry path is NOT "absent" — open raises
    # IsADirectoryError (an OSError that is not FileNotFoundError) → corrupt,
    # not silently empty. Parity with test_global_rules' open-OSError test.
    d = tmp_path / "registry-is-a-dir.toml"
    d.mkdir()
    with pytest.raises(RegistryCorruptError):
        load(d)


def test_missing_schema_version_raises(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text(
        '[[contracts]]\nname="c"\nproducer="p"\nartefact="a.md"\nconsumers=[]\n'
    )
    with pytest.raises(RegistryCorruptError, match="schema_version"):
        load(p)


def test_wrong_schema_version_raises(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text("schema_version = 2\n")
    with pytest.raises(RegistryCorruptError, match="schema_version"):
        load(p)


def test_bool_schema_version_rejected(tmp_path: Path) -> None:
    # `True == 1` and `True in {1}` — exclude bool explicitly so a TOML
    # `schema_version = true` does not silently load as schema_version=True.
    p = tmp_path / "r.toml"
    p.write_text("schema_version = true\n")
    with pytest.raises(RegistryCorruptError, match="schema_version"):
        load(p)


def test_duplicate_contract_name_rejected(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text(
        "schema_version = 1\n"
        '[[contracts]]\nname="dup"\nproducer="p1"\nartefact="a.md"\nconsumers=[]\n'
        '[[contracts]]\nname="dup"\nproducer="p2"\nartefact="b.md"\nconsumers=[]\n'
    )
    with pytest.raises(RegistryCorruptError, match="duplicate contract name"):
        load(p)


def test_contracts_not_a_list_raises(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text('schema_version = 1\ncontracts = "not-a-table-array"\n')
    with pytest.raises(RegistryCorruptError, match="array of tables"):
        load(p)


def test_non_string_description_raises(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text(
        "schema_version = 1\n"
        '[[contracts]]\nname="c"\nproducer="p"\nartefact="a.md"\n'
        "consumers=[]\ndescription=123\n"
    )
    with pytest.raises(RegistryCorruptError, match="description"):
        load(p)


def test_malformed_toml_raises(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text("schema_version = = 1\n")  # invalid TOML
    with pytest.raises(RegistryCorruptError, match="not valid TOML"):
        load(p)


def test_contract_missing_required_field_raises(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text(
        'schema_version = 1\n[[contracts]]\nname="c"\nproducer="p"\nconsumers=[]\n'
    )  # no artefact
    with pytest.raises(RegistryCorruptError, match="artefact"):
        load(p)


def test_consumers_must_be_list_of_strings(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text(
        'schema_version = 1\n[[contracts]]\nname="c"\nproducer="p"\n'
        'artefact="a.md"\nconsumers="not-a-list"\n'
    )
    with pytest.raises(RegistryCorruptError, match="consumers"):
        load(p)


def test_empty_contracts_array_loads_clean(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text("schema_version = 1\n")
    reg = load(p)
    assert reg.contracts == ()


def test_env_var_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = tmp_path / "via-env.toml"
    p.write_text(
        'schema_version = 1\n[[contracts]]\nname="c"\nproducer="p"\n'
        'artefact="a.md"\nconsumers=["x"]\n'
    )
    monkeypatch.setenv("GVM_CONTRACT_REGISTRY_PATH", str(p))
    reg = load()  # no explicit path → resolves the env override
    assert [c.name for c in reg.contracts] == ["c"]


# --- TDD-3 realistic-fixture variant ------------------------------------


def test_load_realistic_fixture_shapes(tmp_path: Path) -> None:
    """Shapes outside the clean-POSIX happy path.

    - artefact written with Windows backslashes → must normalise to
      forward slashes (platform-independent) and round-trip through
      for_artefact regardless of the platform's case policy
      (case-preserving on POSIX, lowered on Windows)
    - UTF-8 BOM prefix (Windows hand-edit) → stripped, parses
    - a duplicate consumer entry → preserved verbatim (tuple keeps dupes;
      dedup is not this loader's job)
    - an unknown extra top-level / per-contract key → tolerated (registry
      is operator-hand-edited per GE-N3)
    """
    body = (
        "schema_version = 1\n"
        'extra_top_level = "tolerated"\n'
        "[[contracts]]\n"
        'name = "win-pair"\n'
        'producer = "gvm-tech-spec"\n'
        'artefact = "Specs\\\\Impl-Guide.md"\n'
        'consumers = ["gvm-build", "gvm-build"]\n'
        'note = "unknown per-contract key, tolerated"\n'
    )
    p = tmp_path / "realistic.toml"
    p.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))  # BOM prefix

    reg = load(p)

    assert len(reg.contracts) == 1
    c = reg.contracts[0]
    # Stored artefact is exactly what the canonical normaliser produces for
    # the backslash input (case policy is the normaliser's call — pinned to
    # its actual output, not a loose disjunction).
    assert c.artefact == normalise_artefact_path("Specs\\Impl-Guide.md")
    assert "\\" not in c.artefact
    # A backslash spelling of the same path resolves through for_artefact (DR6-C9).
    assert reg.for_artefact("Specs\\Impl-Guide.md") is c
    # Duplicate consumer preserved (not the loader's job to dedup).
    assert c.consumers == ("gvm-build", "gvm-build")
