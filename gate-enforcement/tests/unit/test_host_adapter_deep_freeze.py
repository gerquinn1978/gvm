"""Recursive-freeze contract for the full host adapter — P7-C01.

TDD-3 realistic-fixture variant (parsing domain — nested-structure
shapes). An earlier shallow freeze wrapped only the top-level `args`
dict in `MappingProxyType`; a nested `dict` or `list` inside `tool_input`
stayed mutable, so a buggy predicate could corrupt a payload another
predicate later reads.

P7-C01 resolves runtime-substrate §5.1 in favour of recursive freeze
(option a). These tests assert immutability holds at EVERY nesting
level for the realistic shapes Claude Code actually sends — a
`MultiEdit`-style `tool_input` whose `edits` key is a list of dicts.

Every test here drives the contract through the public `parse()` entry
point except `test_deep_freeze_renders_set_immutable`: JSON has no set
type, so the set branch of `_deep_freeze` cannot be reached via `parse()`
and is the one deliberate direct-import exception (R14 CR6-6).
"""

from __future__ import annotations

import json
from types import MappingProxyType

import pytest

from gvm_hooks.host_adapter.claude_code import _deep_freeze, parse


def _encode(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


def _multiedit_payload() -> dict:
    """A nested `tool_input`: a list of edit dicts under `edits`, plus a
    nested `metadata` dict — the shape a closed shallow freeze leaves
    mutable below the top level."""
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "MultiEdit",
        "tool_input": {
            "file_path": "/tmp/x.py",
            "edits": [
                {"old_string": "a", "new_string": "b"},
                {"old_string": "c", "new_string": "d"},
            ],
            "metadata": {"reviewer": {"name": "Fowler"}},
        },
        "session_id": "deep-freeze-sess",
    }


def test_top_level_args_is_read_only() -> None:
    event = parse(_encode(_multiedit_payload()))
    assert isinstance(event.args, MappingProxyType)
    with pytest.raises(TypeError):
        event.args["file_path"] = "/tmp/hacked.py"  # type: ignore[index]


def test_nested_list_becomes_immutable_tuple() -> None:
    """`tool_input.edits` is a JSON array — after recursive freeze it is
    a `tuple`, which has no `append` and rejects item assignment."""
    event = parse(_encode(_multiedit_payload()))
    edits = event.args["edits"]
    assert isinstance(edits, tuple)
    assert not hasattr(edits, "append")
    with pytest.raises(TypeError):
        edits[0] = {}  # type: ignore[index]


def test_dict_inside_nested_list_is_read_only() -> None:
    """Each edit dict inside the `edits` list is itself frozen — the
    shallow-freeze gap was exactly this level: a predicate could mutate
    `edits[0]` under the stub."""
    event = parse(_encode(_multiedit_payload()))
    first_edit = event.args["edits"][0]
    assert isinstance(first_edit, MappingProxyType)
    with pytest.raises(TypeError):
        first_edit["old_string"] = "tampered"  # type: ignore[index]


def test_deeply_nested_dict_is_read_only() -> None:
    """`metadata.reviewer` is two levels deep — recursion reaches it."""
    event = parse(_encode(_multiedit_payload()))
    reviewer = event.args["metadata"]["reviewer"]
    assert isinstance(reviewer, MappingProxyType)
    with pytest.raises(TypeError):
        reviewer["name"] = "tampered"  # type: ignore[index]


def test_posttooluse_result_is_deep_frozen() -> None:
    """`result` (PostToolUse tool_response) gets the same recursive
    freeze as `args`."""
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
        "tool_response": {"output": {"lines": ["a", "b"]}},
        "session_id": "deep-freeze-post",
    }
    event = parse(_encode(payload))
    assert event.result is not None
    nested = event.result["output"]
    assert isinstance(nested, MappingProxyType)
    assert isinstance(nested["lines"], tuple)
    with pytest.raises(TypeError):
        nested["lines"] = ()  # type: ignore[index]


def test_deep_freeze_renders_set_immutable() -> None:
    """`_deep_freeze` cannot see a `set` from a JSON payload (JSON has no
    set type), but its contract is "render immutable" — a set passed by a
    synthetic/in-Python caller must come back as a `frozenset`, not slip
    through still mutable (P7-C01 Pass 1 M-1)."""
    frozen = _deep_freeze({"tags": {"a", "b", "c"}})
    tags = frozen["tags"]
    assert isinstance(tags, frozenset)
    assert tags == frozenset({"a", "b", "c"})
    with pytest.raises(AttributeError):
        tags.add("d")  # type: ignore[attr-defined]


def test_scalar_values_pass_through_unchanged() -> None:
    """Recursion only re-wraps containers; scalars survive verbatim."""
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": "/tmp/f", "limit": 100, "force": True},
        "session_id": "scalar-sess",
    }
    event = parse(_encode(payload))
    assert event.args["file_path"] == "/tmp/f"
    assert event.args["limit"] == 100
    assert event.args["force"] is True
