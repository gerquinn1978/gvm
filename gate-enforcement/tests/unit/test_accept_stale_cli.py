"""Outside-in acceptance test for the ``accept-stale`` CLI (P7-C10b, TDD-1).

The user-facing surface this chunk delivers: an operator runs
``python -m gvm_hooks accept-stale <contract>`` and a single-use
``AcceptStaleOverride`` marker is written to the override store so the next
consumer dispatch proceeds past a failing upstream once (and only once).

This is the FIRST deliverable (Red→Green); the config / polling / dispatch
unit tests fall out from it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gvm_hooks.__main__ import _main
from gvm_hooks.consumer_block import load_overrides


@pytest.fixture
def override_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    store = tmp_path / "accept-stale-overrides.json"
    monkeypatch.setenv("GVM_ACCEPT_STALE_OVERRIDES_PATH", str(store))
    return store


def test_accept_stale_writes_override_marker(override_store: Path) -> None:
    rc = _main(["gvm_hooks", "accept-stale", "requirements-tail-check"])

    assert rc == 0
    assert override_store.exists()
    doc = json.loads(override_store.read_text("utf-8"))
    assert doc["schema_version"] == 1
    assert [o["contract_name"] for o in doc["overrides"]] == ["requirements-tail-check"]
    # captured_at present + parseable by the reader (round-trips through the
    # same value type the consumer-block consumes).
    overrides = load_overrides(override_store)
    assert len(overrides) == 1
    assert overrides[0].contract_name == "requirements-tail-check"
    assert overrides[0].captured_at  # non-empty ISO timestamp


def test_accept_stale_appends_not_clobbers(override_store: Path) -> None:
    assert _main(["gvm_hooks", "accept-stale", "alpha"]) == 0
    assert _main(["gvm_hooks", "accept-stale", "beta"]) == 0

    names = sorted(o.contract_name for o in load_overrides(override_store))
    assert names == ["alpha", "beta"]


def test_accept_stale_requires_contract_name(override_store: Path) -> None:
    rc = _main(["gvm_hooks", "accept-stale"])
    assert rc == 2  # usage error, no marker written
    assert not override_store.exists()


def test_accept_stale_duplicate_is_single_use_per_invocation(
    override_store: Path,
) -> None:
    # Two invocations for the same contract write two markers; consume_override
    # is single-use, so each invocation grants exactly one proceed.
    assert _main(["gvm_hooks", "accept-stale", "gamma"]) == 0
    assert _main(["gvm_hooks", "accept-stale", "gamma"]) == 0
    names = [o.contract_name for o in load_overrides(override_store)]
    assert names == ["gamma", "gamma"]
