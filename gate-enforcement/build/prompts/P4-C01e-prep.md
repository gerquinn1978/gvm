# Build Prompt: P4-C01e-prep — Extend `PredicateSchema` with new constraint kinds (Path B)

## Chunk Summary

Prep sub-chunk for P4-C01e fan-out. Extends `predicates/_shared.py` with new `constraint_kind` values that absorb the high-frequency imperative validation surface across the 4 remaining predicates (`paired_file`, `roster_validation`, `content_shape`, `citation_extraction`). Adds a `CrossAxis` record + `cross_axes` field on `PredicateSchema` for axes whose constraint spans two or more named fields. Schema entrypoints (`validate_config`, `reguard`) extended to walk `cross_axes` after the per-`Axis` dispatch.

Amends ADR-RT-015 (additive — new constraint_kind values + CrossAxis record; existing 4-value enum and Axis record shape preserved for backwards-compatibility with `tool_sequence` and `session_presence`).

Internal refactor — no user-facing surface change. TDD-1 exempted (ADR-MH-04). Hard Gate 8 exempted (ADR-MH-04).

## Deliverables

### `_shared.py` — new single-axis constraint kinds

Extend the `_ConstraintKind` Literal:

- `"non-empty-string"` — string + non-empty. Covers `primary_path_arg` (paired_file), `primary_suffix` (paired_file — combined with `prefix` below), `pair_suffix` (paired_file — same), `resolver_scripts_dir` (roster_validation), `roster_root` (roster_validation).
- `"int-positive"` — int (rejecting bool) ≥ 1. Covers `within_next_n_calls` (tool_sequence — backfills the I-3 imperative guard into the schema), `within_next_n_writes` (paired_file).
- `"prefix"` — string starts with a configured literal prefix. Covers `primary_suffix` / `pair_suffix` `.`-prefix check (paired_file). Requires a new `prefix: str | None` field on the `Axis` record (defaults to `None`; only consulted for `"prefix"` axes; backwards-compatible with existing axes that don't set it).

### `_shared.py` — new `CrossAxis` record + `cross_axes` field

`CrossAxis` is a NamedTuple with three fields:

- `field_names: tuple[str, ...]` — names of the config fields the constraint references.
- `kind: Literal["must-differ", "xor-one-of"]` — the cross-axis constraint type.
- `id: str` — a short identifier used in the raised `ConfigError`'s `field_name` (e.g. `"primary_suffix vs pair_suffix"` for `must-differ`).

`"must-differ"` semantics: all named fields must hold pairwise-distinct values. ConfigError raised when any two are equal.

`"xor-one-of"` semantics: exactly one of the named fields must be present in config. ConfigError raised when zero or more-than-one are present.

`PredicateSchema` gains a `cross_axes: tuple[CrossAxis, ...] = ()` field. Schema entrypoints walk `cross_axes` AFTER the per-`Axis` dispatch returns silently, raising the first cross-axis violation found. `reguard` walks the same `cross_axes` list, with reason text suffixed `(validate_config not called?)` for the bypass-hint convention.

### Tests in `tests/unit/test_shared.py`

For each new constraint kind, parametrised happy-path + violation-path tests, mirroring the existing pattern (validate_config + reguard, with the bypass-hint suffix check on the reguard side). For cross-axes, separate parametrise for must-differ + xor-one-of.

TDD-3 realistic-fixture variants: empty string for `non-empty-string`, `True` for `int-positive`, `0` for `int-positive`, missing-prefix for `prefix`, two-equal-values for `must-differ`, zero-or-two for `xor-one-of`.

### ADR-RT-015 amendment

Spec section in `specs/runtime-substrate.md` (and the paired `.html`) updated. Adds:

1. A row to the `PredicateSchema` field table for `cross_axes: tuple[CrossAxis, ...]`.
2. A `CrossAxis` record description matching the `Axis` style.
3. Three new entries in the `constraint_kind` Literal description naming `non-empty-string`, `int-positive`, `prefix` with semantics.
4. A `prefix: str | None` field on the `Axis` record (default None; required-only-for-prefix-kind).
5. Forward-pointer to P4-C01e for the consumer migrations that exercise the new kinds.

The amendment is additive — existing predicates (`tool_sequence`, `session_presence`) need no changes. The `Axis` NamedTuple gains an optional `prefix` field with default `None` (Python NamedTuple supports default values).

### Optional: tool_sequence backfill

The I-3 imperative guard in `tool_sequence.evaluate()` for `within_next_n_calls` can be absorbed into the schema via the new `int-positive` constraint_kind. This is a free win once `int-positive` exists. Whether to do it in this chunk or in a follow-up: decide during self-review based on diff size. If trivial, do it here and remove the imperative guard; if non-trivial, leave forward-note in handover.

## Spec Excerpt

ADR-RT-015 (existing) — `PredicateSchema` mechanism, `Axis` record (`field_name`, `constraint_kind`, `sub_key`), schema-driven entrypoints (`validate_config`, `reguard`), authoring decision rule, replace-not-decorate migration semantics.

ADR-RT-015 (this chunk amends) — extends `constraint_kind` enum, adds `CrossAxis` record + `cross_axes` field, adds `prefix` field to `Axis` record. Backwards-compatible — existing predicates' schemas unchanged.

## TDD Approach

ADR-MH-04 exemption — TDD-1 exempted: internal helper / schema extension, no user-facing surface change.

Per-deliverable Red→Green:

1. Write tests for new single-axis kinds (`non-empty-string`, `int-positive`, `prefix`) against the not-yet-extended schema. Red.
2. Extend `_ConstraintKind` Literal + add `prefix` field to `Axis` + add dispatch branches in `_dispatch_axis`. Green.
3. Write tests for `CrossAxis` + `cross_axes` walk. Red.
4. Add `CrossAxis` NamedTuple + extend `PredicateSchema` with `cross_axes` field + extend `validate_config`/`reguard` to walk it. Green.
5. (Optional) Backfill `tool_sequence` SCHEMA with `int-positive` axis; remove the I-3 imperative guard; re-run full suite.
6. Independent review convergence loop.

## Review Criteria (for Self-Review Loop)

- **Brooks** — single mechanism handles all single-axis kinds (one `_dispatch_axis` switch); cross-axes get their own clean walker. No duplication between Axis and CrossAxis.
- **Hunt & Thomas** — DRY: shared validators (`validate_tool`, `validate_match_block`, `compile_match`) get a sibling `validate_non_empty_string`, `validate_int_positive`, `validate_prefix` — all callable per-axis.
- **Fowler** — extension absorbs the imperative-layer surface the P4-C01e fan-out would otherwise duplicate per predicate. Authoring decision rule from ADR-RT-015 now covers a wider net.
- **McConnell** — every new constraint_kind has its dispatch branch; the `_dispatch_axis` switch has an exhaustive-over-enum guard (raise on unhandled).
- **Fagan** — defect-class checklist:
  - References: every new symbol exported; every new dispatch branch tested.
  - Contracts: `ConfigError` shape unchanged (4-field); new reasons follow the established `(validate_config not called?)` convention on reguard side.
  - Completeness: tests parametrise over EVERY new constraint kind AND every cross-axis kind, not a subset.
  - Naming: constraint_kind literal values match ADR-RT-015 spec text exactly (no drift).
- **Beck** — Red→Green per-kind; backwards-compat preserved (tool_sequence + session_presence regression suites stay green).
- **Martin** — `CrossAxis` is a 3-field record with a clear single purpose. New validators are small, single-responsibility, named for what they check.
- **Fairbanks** — risk-isolation: this prep chunk lands the schema extension in isolation; P4-C01e then resumes with the extended schema as a clean fan-out.

**Known patterns to avoid:**

- I-1 lesson: every schema raise uses `rule_name=None` (constructor default); do not set explicitly to `""`.
- I-3 lesson: cross-axis constraints in the imperative layer must mirror at reguard top — but `cross_axes` IS the schema-encoded version of cross-axis constraints, so once a predicate uses `cross_axes`, the imperative-layer duplication is gone for that constraint.
- `feedback_no_silent_allows`: every new validator MUST raise on invalid input rather than silently degrade.

## Carried Notes from Prior Chunks (forward-notes)

- `## P4-C01e mid-chunk pause` (just written) — names this chunk as Path B. Consumed when this chunk lands the schema extension; amend with `[consumed by P4-C01e-prep on 2026-05-23 — ...]` in the handover step.

## Hard Gate 8

Hard Gate 8 exempted: ADR-MH-04 internal helper / refactor — no user-facing surface change. The schema extension is exercised by the new unit tests (Red→Green per kind) and by the existing predicates whose schemas remain valid under the extended `_ConstraintKind` Literal (backwards-compatible).
