# Build Prompt: Slice-H-live-rule — artefact-existence dogfood (GE-7 8/8)

## Chunk Summary

Author the 8th predicate-type live rule in the dogfood manifest
(`gate-enforcement/SKILL.rules.toml`): an `artefact-existence` panic
kill-switch. This is the dogfood-completeness half of Slice H — the
spec half (the `artefact-existence` predicate upgrade to full
ADR-RA-005 semantics) already shipped under **P4-C03** (handover
`build/handovers/P4-C03.md`, 34 tests passing), and the impl-guide
attributes GE-7 closure to that upgrade. This chunk exercises the last
predicate type against real traffic so that all 8 types have a live
dogfood rule (the pattern Slice B established).

**No production code is written.** The `artefact-existence` predicate
(`src/gvm_hooks/predicates/artefact_existence.py`) shipped under P4-C03.
This chunk authors manifest config + verifies it live. **TDD-1 exempt**
(rule-authoring / live-dogfood chunk; the predicate it activates is
already covered by P4-C03's 34 tests).

## Rule design (grounded)

- **name:** `panic-sentinel-halts-writes`
- **event:** `PreToolUse:Write` — fires before every Write; promoted to
  block, it would actually halt writes while the panic sentinel exists.
- **predicate:** `artefact-existence`, `must_exist = false`,
  `path = "GVM_PANIC"` (relative sentinel; resolves against the dispatch
  cwd). Sentinel ABSENT → `passed=True` (normal operation); sentinel
  PRESENT → `passed=False` → rule fires.
- **enforcement = "warn"** — first dogfood pass; a warn-mode kill-switch
  warns rather than blocks (dogfood-honest until promoted; promotion to
  block is Slice J territory, gated per `feedback_no_silent_allows`).
- **on_error = "continue"** — a file-stat can fail benignly; don't
  deadlock the session.
- **failure_mode = "other"** — the kill-switch is an operational control,
  not a guard against an enumerated methodology failure mode. `other` is
  the honest label from the validator's `_FAILURE_MODES` set.

**Design provenance:** impl-guide line 289 (P3-C08) prescribes exactly
this pattern — "block … while `GVM_PANIC` sentinel file exists, via
`artefact-existence` predicate with `must_exist = false`". P3-C08 used
`PreToolUse:Read` in a scoped playground; this dogfood rule uses
`PreToolUse:Write` (the meaningful "halt changes" surface) on the
gate-enforcement enabled roots.

## Path-resolution caveat (documented, not fixed)

`artefact_existence.py`'s `path` branch (line 124) calls
`Path(path_str).exists()` with **no `expanduser`** — only the
`path_in_payload` branch expanduser's. The module docstring (line 9)
claims the `path` form does expanduser; this is doc/code drift in shipped
P4-C03 code. This rule sidesteps it by using a relative sentinel
(`GVM_PANIC`, no `~`). The drift is surfaced (see handover Surfaced
Requirements) for user-owned triage — out of this chunk's scope.

## Deliverables

- `SKILL.rules.toml` — append the 8th `[[rules]]` block
  `panic-sentinel-halts-writes` with full header-comment rationale,
  matching the existing seven blocks' comment convention. **Committed.**
- `build/prompts/Slice-H-live-rule.md` (this file). Not committed.
- `build/handovers/Slice-H-live-rule.md`. Not committed (build doc).

## Spec Excerpt (rule-authoring §4.3 `artefact-existence`)

```toml
[rules.predicate.config]
must_exist = true                            # required: true | false
# Path form (exactly one of path / path_glob / path_in_payload — ADR-RA-007):
path = "specs/architecture-overview.md"
path_glob = "specs/*.md"
path_in_payload = "tool_input.file_path"
```

Used to assert that a pipeline-stage artefact has been produced (or
absent until a stage runs). Pure file-stat check; fast.

## Framework Reference

- `src/gvm_hooks/predicates/artefact_existence.py` — `evaluate` /
  `validate_config`. `path` branch: `Path(path_str).exists()`;
  pass iff `exists == must_exist`.
- `src/gvm_hooks/manifest.py` — `_FAILURE_MODES` (line 68),
  `_HOOK_KINDS`/`_HOOK_TOOLS` event grammar (line 85+), per-rule
  schema validation. `validate` CLI: `python3 -m gvm_hooks validate .`.

## TDD Approach

**TDD-1 exempted: rule-authoring + live-dogfood chunk — no production
code (the `artefact-existence` predicate shipped under P4-C03 with 34
tests). User-facing behaviour is verified by the live-fire below, not a
new acceptance test.**

1. Author the `[[rules]]` block.
2. `python3 -m gvm_hooks validate .` → exit 0, reports 8 rules.
3. Fixture live-fire (call `evaluate` directly with the authored config):
   - NORMAL (sentinel absent) → `passed=True`.
   - FIRING (sentinel present) → `passed=False`, reason names the path.
4. Regression: predicate test suite still green.

## Review Criteria (Self-Review Loop — not construction)

Expert panel (same as Slice B):
- **Brooks** — conceptual integrity: the rule must mean what its name
  says; `must_exist=false` semantics must match "sentinel present →
  fire".
- **McConnell** — defensive boundary: `on_error=continue` absorbs
  file-stat edge cases; relative sentinel avoids the expanduser drift.
- **Fagan** — author preparation: validate + live-fire evidence in the
  handover, not narrative claims.
- **Hunt & Thomas** — orthogonality: the rule is independent of repo
  state except the single sentinel path.
- **Freeman & Pryce** — the warn→block promotion path is explicit and
  gated.

Known-pattern checks: failure_mode is a valid enum member; event arity
correct (`PreToolUse:Write`); exactly one path-form key; `must_exist`
is a bool.
