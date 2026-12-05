"""P41-C02 unit coverage — global/per-skill composition (ADR-RT-018 §5).

Covers the pure override partition (`_partition_global_by_override`), the
deterministic-order-as-contract property (TC-GE-35-08 `[PROPERTY]`), a
realistic-fixture all-names-collide variant (TDD-3), and the promotion-history
key isolation between the `<global>` pseudo-skill and a same-named per-skill
rule (ADR-RT-017 keyed by manifest source).
"""

from __future__ import annotations

import json
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from gvm_hooks._global_rules import GLOBAL_SKILL_ID
from gvm_hooks._types import PredicateSpec, Rule
from gvm_hooks.registry import advance_promotion_history, load_registry
from gvm_hooks.runtime import _partition_global_by_override


def _mk_rule(name: str) -> Rule:
    """Minimal Rule — only `.name` matters for the override partition."""
    return Rule(
        name=name,
        event="PreToolUse:Write",
        predicate=PredicateSpec(type="artefact-existence", config={}),
        enforcement="warn",
        on_error="continue",
        failure_mode="other",
        gated_artefact_or_tool="Write",
        description=None,
        source_section=None,
    )


# --- override-set computation -------------------------------------------------


def test_partition_overrides_by_name_collision() -> None:
    """A global rule whose name is in the per-skill set is overridden; the rest
    evaluate."""
    g = [_mk_rule("shared"), _mk_rule("global-only"), _mk_rule("also-shared")]
    overridden, evaluated = _partition_global_by_override(
        g, {"shared", "also-shared", "unmatched-per-skill-rule"}
    )
    assert [r.name for r in overridden] == ["shared", "also-shared"]
    assert [r.name for r in evaluated] == ["global-only"]


def test_partition_collision_uses_full_per_skill_set_not_just_matches() -> None:
    """The override key is the FULL per-skill rule-name set — a per-skill rule
    owns its name even if it didn't match this event (here `dormant` is in the
    set but matched nothing, yet still suppresses the global `dormant`)."""
    g = [_mk_rule("dormant"), _mk_rule("live-global")]
    overridden, evaluated = _partition_global_by_override(g, {"dormant"})
    assert [r.name for r in overridden] == ["dormant"]
    assert [r.name for r in evaluated] == ["live-global"]


def test_partition_no_per_skill_rules_evaluates_all() -> None:
    g = [_mk_rule("a"), _mk_rule("b")]
    overridden, evaluated = _partition_global_by_override(g, set())
    assert overridden == []
    assert [r.name for r in evaluated] == ["a", "b"]


def test_partition_all_names_collide_realistic_fixture() -> None:
    """TDD-3 realistic-fixture variant: a global manifest where EVERY rule name
    collides with a per-skill rule → zero global evaluations, N override records.
    The engineer's happy path is "some globals evaluate"; the all-overridden
    shape is the data the mental model skips."""
    g = [_mk_rule("x"), _mk_rule("y"), _mk_rule("z")]
    overridden, evaluated = _partition_global_by_override(g, {"x", "y", "z"})
    assert [r.name for r in overridden] == ["x", "y", "z"]
    assert evaluated == []


# --- TC-GE-35-08 [PROPERTY]: deterministic-order-as-contract ------------------

_NAME_ALPHABET = st.text(alphabet="abcd", min_size=1, max_size=3)


@given(
    global_names=st.lists(_NAME_ALPHABET, max_size=12),
    per_skill_names=st.sets(_NAME_ALPHABET, max_size=6),
)
def test_partition_is_order_preserving_and_total(
    global_names: list[str], per_skill_names: set[str]
) -> None:
    """TC-GE-35-08 [PROPERTY]: for ANY global match list + per-skill name set,
    the partition (a) preserves global-manifest declaration order in BOTH parts,
    (b) is total (overridden ++ evaluated reconstructs the input by index, no
    overlap, no loss), and (c) every evaluated rule's name is absent from the
    per-skill set while every overridden rule's name is present. These are the
    invariants that make the dispatch evaluation order — (per-skill matches) ++
    (non-overridden global matches) — deterministic and fail-closed-observable."""
    g = [_mk_rule(n) for n in global_names]
    overridden, evaluated = _partition_global_by_override(g, set(per_skill_names))

    # (a) order preservation: each part is a subsequence of g in original order.
    assert [r.name for r in evaluated] == [
        n for n in global_names if n not in per_skill_names
    ]
    assert [r.name for r in overridden] == [
        n for n in global_names if n in per_skill_names
    ]

    # (b) total partition: lengths sum, identities disjoint, union == input.
    assert len(overridden) + len(evaluated) == len(g)
    overridden_ids = {id(r) for r in overridden}
    evaluated_ids = {id(r) for r in evaluated}
    assert overridden_ids.isdisjoint(evaluated_ids)
    assert overridden_ids | evaluated_ids == {id(r) for r in g}

    # (c) membership predicate holds both ways.
    assert all(r.name not in per_skill_names for r in evaluated)
    assert all(r.name in per_skill_names for r in overridden)


# --- promotion-history key isolation (<global> vs same-named per-skill) -------


def _write_registry_v2(path: Path, *, skills: dict) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "skills": skills,
                "sessions": {},
                "seen_outside_roots": [],
            }
        ),
        encoding="utf-8",
    )


def _entry(history: dict[str, str]) -> dict:
    return {
        "manifest_path": "/tmp/x",
        "last_seen_hash": "0" * 64,
        "first_registered_ts": "2026-05-01T00:00:00.000Z",
        "last_seen_ts": "2026-05-29T00:00:00.000Z",
        "rule_enforcement_history": history,
    }


def test_global_promotion_history_does_not_collide_with_per_skill(
    tmp_path: Path,
) -> None:
    """A global rule and a same-named per-skill rule keep SEPARATE enforcement
    histories — keyed by manifest source (GLOBAL_SKILL_ID vs the real skill_id).
    Draining the global rule must not perturb the per-skill rule's history."""
    registry_path = tmp_path / "registry.json"
    _write_registry_v2(
        registry_path,
        skills={
            "my-skill": _entry({"shared": "warn"}),
            GLOBAL_SKILL_ID: _entry({"shared": "warn"}),
        },
    )

    # Drain the GLOBAL rule's promotion only.
    advance_promotion_history(
        registry_path,
        skill_id=GLOBAL_SKILL_ID,
        rule_name="shared",
        new_enforcement="block",
    )

    reg = load_registry(registry_path)
    assert reg.skills[GLOBAL_SKILL_ID].rule_enforcement_history["shared"] == "block"
    # The same-named per-skill history is untouched.
    assert reg.skills["my-skill"].rule_enforcement_history["shared"] == "warn"
