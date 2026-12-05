# Path-Matching Semantics — Refinement Spec

*Unifying the path-matching contract across all path-bearing predicates.*

This is a **refinement spec**: it does not introduce a new product capability. It corrects a conceptual-integrity defect in an existing contract — the `path_glob` / `primary_path_glob` / `path_denylist` config keys mean two genuinely different things across the predicate family, and the difference was invisible at the config surface. That invisibility produced the P4-C06b phantom gate: a globally-shipped `paired-file` rule whose relative glob (`specs/*.md`) could never match the absolute path it was tested against, so it was silently dead.

**Requirement provenance (not a new requirement).** The behaviour change in ADR-PG-003 (a relative arg-match pattern that previously matched nothing now fires) is **correction-to-spec against GE-3 and GE-7**, not a new capability. GE-7 requires a working `paired-file` predicate; GE-3 requires enforcement to execute when a predicate evaluates to a violation. A `paired-file` rule structurally incapable of ever matching its target was *failing* GE-3/GE-7 as-implemented. This spec restores conformance; it adds no stakeholder-facing requirement.

## Expert Panel

| Expert | Work | Role in This Document |
|--------|------|-----------------------|
| Frederick Brooks | *The Mythical Man-Month* | Conceptual integrity — one name must mean one concept; the two match modes must be named and distinct |
| Andrew Hunt & David Thomas | *The Pragmatic Programmer* | DRY — one authoritative implementation per match mode; today the arg-match logic lives in two diverged copies |
| Steve McConnell | *Code Complete* | Intention-revealing names; defensive programming — fail loud, never silently no-op |
| Robert C. Martin | *Clean Code* | No swallowed conditions — a rule that matches nothing must not be indistinguishable from a rule that passed |
| Bratus, Patterson & Sassaman | *Security Applications of Formal Language Theory* (LangSec) | A recognizer that accepts input but never matches it is a recognition defect; the recognizer is the spec |
| Alexis King | *Parse, don't validate* | Parse path config into a typed match descriptor at the boundary, so evaluate() cannot confuse the two modes |
| Michael Keeling | *Design It!* | ADR-style decision capture and supersession |
| George Fairbanks | *Just Enough Software Architecture* | Risk-proportional depth — thorough on the failure mode that shipped, light elsewhere |
| Ross Anderson | *Security Engineering* | The `triage-bypass` denylist is a security control; semantic changes must fail closed and be proven equivalent before the legacy path is removed |

## 1. Purpose

Several predicates accept a path-matching config key. Two distinct operations hide behind near-identical key names:

- **Filesystem-enumeration glob** — resolve a glob against the filesystem and return the set of existing files. Reads/inspects files that are on disk *now*.
- **Payload-argument path match** — test a single path *string* taken from the tool-call payload against a pattern, returning a boolean. The path is the path a tool is *about to* act on; it need not exist on disk.

These are not variants of one operation — one enumerates the filesystem, the other matches a string. But they were given the same-looking config key (`path_glob` / `primary_path_glob`) and never formally distinguished. This spec names the two modes, gives each a single authoritative implementation, makes the mode discoverable at the config surface, and eliminates the silent-failure mode that the collision produced.

This spec is the single source of truth for the path-matching contract (per shared rule 29). `rule-authoring.md` and `runtime-substrate.md` reference it by ID; they do not restate it.

> **Reading note — current vs target state.** §5 (config-surface table) and §6 (integration points) describe the **target** state *after* Phase 42 builds. Rows and sentences that describe the renamed keys (`primary_arg_glob`, `arg_path_denylist`) are explicitly tagged **[after P42-C02]**. The **current** code still uses the old keys (`primary_path_glob`, `path_denylist`); rows describing the as-built state are tagged **[current]**. Do not read an `[after P42-C02]` row as already implemented.

## 2. The Defect (evidence)

Observed across the predicate family at spec-authoring time (key names shown are the **current** as-built keys):

| Predicate | Config key (current) | Resolution mechanism | Mode | Relative pattern against an absolute path |
|---|---|---|---|---|
| `content-shape` | `path_glob` | `Path.cwd().glob()` (`_shared.compile_match`) | filesystem-enumeration (cwd-relative) | **correct** — relative is the intended form |
| `citation-extraction` | `path_glob` | `Path.cwd().glob()` | filesystem-enumeration (cwd-relative) | **correct** |
| `artefact-existence` | `path_glob` | `anchor.glob()`, anchor `expanduser()`-resolved | filesystem-enumeration (anchor-relative) | **correct** |
| `paired-file` | `primary_path_glob` | `fnmatch` against the **raw absolute** `file_path` arg | payload-arg match | **silently dead** — never matches |
| `triage-bypass` | `path_denylist` | `fnmatch` against the path arg, **and** a segment-anchored `**/`-prefixed retry | payload-arg match | **works** — relative-tolerant |

Three distinct inconsistencies (all three are resolved by this spec — see §4):

1. **One name, two operations.** `path_glob` means "enumerate the filesystem relative to cwd" in three predicates and "fnmatch a payload string (absolute)" in `paired-file` (`primary_path_glob`). Brooks: a name that means two things is a conceptual-integrity defect. *Resolved by ADR-PG-001 + ADR-PG-004 (rename to `primary_arg_glob`).*
2. **Name divergence inside the arg-match family.** The same operation is called `primary_path_glob` (`paired-file`) and `path_denylist` (`triage-bypass`). *Resolved by ADR-PG-004 (both renamed to mode-marked `…_arg_…` keys).*
3. **Behaviour divergence inside the arg-match family — the actual trap.** `triage-bypass` defensively retries each pattern segment-anchored (so a relative pattern still matches the tail of an absolute path); `paired-file` does not. A relative pattern on `paired-file` therefore matches nothing, forever, and is indistinguishable from "no anchors this session." McConnell/Martin: this is a swallowed condition wearing the costume of a pass. *Resolved by ADR-PG-003 (one relative-tolerant shared matcher).*

The P4-C06b fix (`specs/*.md` → `*/specs/*.md`) corrected one instance by hand. It did not remove the trap: the next author writing a relative pattern on an arg-match predicate falls into the same hole.

## 3. Architecturally Significant Requirements

- **ASR-1 (fail-loud / just-work).** A relative pattern on any path-bearing predicate MUST NOT silently produce zero matches. Either it works (arg-match becomes relative-tolerant) or it is rejected at validation with a clear message. The "silently dead rule" outcome is forbidden. Restores GE-3/GE-7 conformance (§1). *Drives ADR-PG-003.*
- **ASR-2 (mode discoverability).** A practitioner reading a manifest MUST be able to tell which match mode a key uses without reading predicate source — for **every** path-bearing key, with no exceptions. *Drives ADR-PG-001, ADR-PG-004.*
- **ASR-3 (single implementation per mode).** Each match mode MUST have exactly one authoritative implementation in `_shared`; no predicate re-implements matching inline. *Drives ADR-PG-002.*
- **ASR-4 (no silent break on migration).** Renaming a config key MUST NOT silently break existing manifests — the global template, project `SKILL.rules.toml`, and already-installed `~/.claude/gvm/global.rules.toml`. A legacy key is honoured **and** announced (no silent allow, no loud break). *Drives ADR-PG-004, ADR-PG-005.*

## 4. Design Decisions

### ADR-PG-001 — Two named match modes

**Status:** Accepted

**Context.** The path-matching keys conflate filesystem enumeration with payload-string matching (§2). The two operations differ in what they read (disk vs a payload string), when the target exists (now vs about-to-be-written), and what they return (a set of paths vs a boolean).

**Options.**
1. Leave them conflated, document the difference in prose (status quo + P4-C06b caveat). Rejected — the caveat did not stop the defect; it relies on every author reading it.
2. Collapse both into one operation. Rejected — they are genuinely different operations; forcing one mechanism would either touch the filesystem when it must not (arg-match runs at PreToolUse for a file not yet written) or fail to enumerate when it must.
3. **Formally recognise two named modes.** Chosen.

**Decision.** Define two modes as first-class concepts:

- **`fs-glob` (filesystem-enumeration).** Resolves a glob against the filesystem and returns the sorted set of existing paths. Anchor is either the current working directory (`content-shape`, `citation-extraction`) or an `expanduser()`-resolved anchor (`artefact-existence`). A relative pattern is the intended, correct form.
- **`arg-match` (payload-argument match).** Tests a path string drawn from the tool-call payload against one or more patterns and returns a boolean. The path is typically absolute; the file may not exist on disk yet (`paired-file`, `triage-bypass`).

**Consequences.** Every path-bearing predicate declares which mode it is in. The mode is part of the contract, not an implementation accident. Documentation, config-key naming (ADR-PG-004), and the shared implementation (ADR-PG-002) all organise around this distinction.

### ADR-PG-002 — One authoritative implementation per mode

**Status:** Accepted

**Context.** `fs-glob` is already centralised for two of three predicates in `_shared.compile_match`, but `artefact-existence` resolves its own `anchor.glob()`. `arg-match` exists in two diverged copies: inline in `paired-file` and as `_path_matches_denylist` in `triage-bypass`. The divergence is exactly what allowed behaviour to drift (ADR-PG-003).

**Decision.** `_shared` exposes exactly one entry point per mode, and every predicate routes through it:

- **`fs-glob`** — a single resolver that takes the **full glob string** and returns the sorted matched paths. Anchor splitting (the longest metacharacter-free prefix becomes the anchor, the remainder becomes the relative pattern) is **internal to the resolver**, not the caller's responsibility; `artefact-existence` passes its whole `path_glob` value and the resolver applies `expanduser()` to the split anchor before calling `.glob()`. The cwd-anchored callers pass their glob unchanged.
- **`arg-match`** — a single matcher that takes a candidate path string and one-or-more patterns and returns a boolean. `paired-file` and `triage-bypass` both call it. No predicate calls `fnmatch` directly.

Per Hunt & Thomas, the match operation is *knowledge* with one authoritative representation. Per Alexis King, predicate config is parsed once at validation time into a **typed match descriptor** (see §5), so `evaluate()` works only with the typed descriptor and cannot re-inspect raw keys or pick the wrong mode. This continues the project's full-machine-readability / parse-don't-validate pattern.

**Chunk ownership (resolves the build-sequencing question).** **P42-C01 introduces the typed match descriptor for the `arg-match` mode** and migrates `paired-file` and `triage-bypass` `evaluate()` onto it. **P42-C03 extends the descriptor with the `fs-glob` variant** and migrates the three fs-glob predicates. This keeps P42-C02 (paired-file schema + rename + global template) and P42-C03 (`_shared` fs-glob + fs-glob predicates) on disjoint source files, preserving the share-nothing parallelism claim.

**Consequences.** Behaviour is defined once; a change to match semantics (e.g. ADR-PG-003) lands in one place and reaches every consumer. The `arg-match` divergence that caused the defect becomes structurally impossible.

### ADR-PG-003 — Arg-match is relative-tolerant and segment-anchored

**Status:** Accepted

**Context.** ASR-1. `paired-file`'s arg-match has no relative-tolerance; `triage-bypass`'s does. The tolerant behaviour is the correct one and already proven in production.

**Decision.** The shared `arg-match` matcher treats a candidate path as matched by a pattern when **either**:

- the pattern matches the candidate directly, **or**
- the pattern matches the candidate *segment-anchored at a path boundary* — implemented by retrying the pattern with a leading `**/` prefix (the exact form used by the proven `triage-bypass` implementation being lifted).

So `specs/*.md` matches `/a/b/specs/x.md`, and does **not** match `/a/my-specs/x.md` — the anchoring is provided by the literal separator in the `**/`-prefixed retry (the path must contain `/specs/` as a true boundary substring; `/a/my-specs/x.md` does not). This has been verified empirically against the stdlib.

*Contract note on the prefix form (not implementation):* under stdlib `fnmatch`, `*/` and `**/` are **behaviourally identical** as prefixes, because `fnmatch`'s `*` is **not** path-separator-aware (`*` spans `/`). The retry therefore uses `**/` to match the existing production code in `_path_matches_denylist` exactly; `*/` would behave the same but would gratuitously diverge in notation from the code being lifted. The implementation lives in `_shared`; this clause specifies only the observable contract.

**Consequences.** A relative pattern on an arg-match predicate can no longer be silently dead — ASR-1 is satisfied by the just-work branch rather than the reject branch. The P4-C06b failure mode is structurally eliminated, not merely patched. Per LangSec, the recognizer no longer accepts a pattern it can never act on.

**Over-match caution.** The genuine over-match risk is a pattern with **no path-separator context** — e.g. a bare `*.md` matches any `.md` file at any depth, because `fnmatch`'s `*` spans `/` (both in the direct match and after the `**/` prefix). The segment-anchored retry does **not** introduce over-match; it *restricts* matching to paths that contain the named directory component as a true boundary. Authors who want a tightly-scoped pattern should include the parent directory (`book/chapters/*.md`, not `*.md`). This is a documentation obligation on `rule-authoring.md` (discharged by P42-C04) plus an optional defence-in-depth validation warning (see §7), not a behaviour change — the relative-tolerant default is strictly safer than the silent-death default it replaces.

### ADR-PG-004 — Intention-revealing key names + back-compatible aliases (symmetric across the arg-match family)

**Status:** Accepted (supersedes the P4-C06b naming caveat in `rule-authoring.md` §4.6)

**Context.** ASR-2, ASR-4. Both arg-match keys are misleading or mode-silent: `paired-file.primary_path_glob` is spelled like the `fs-glob` family's `path_glob` but is an `arg-match` key; `triage-bypass.path_denylist` carries no mode marker at all. Leaving either un-renamed would only half-resolve inconsistency #2 (§2) — the very defect class this spec exists to eliminate.

**Decision.**

- `fs-glob` family keeps `path_glob` — the name is accurate; it *is* a filesystem glob.
- `paired-file.primary_path_glob` → **`primary_arg_glob`** — the `arg` segment names the mode; `primary` keeps its existing role meaning (the anchor file).
- `triage-bypass.path_denylist` → **`arg_path_denylist`** — the `arg` segment names the mode; `denylist` keeps its role meaning (a list of deny patterns). Renaming this key (rather than keeping it for anti-bloat) is the decision that makes inconsistency #2 *fully* resolved and the "corrects the defect" claim in §1/§2 literally true. *(Trade-off accepted by the practitioner on 2026-06-01: a second breaking rename + migration in exchange for complete conceptual integrity.)*

**Both renames use the identical migration mechanism (ASR-4):**

1. **Surviving the schema gate.** `_shared.validate_config` rejects unknown keys (computed from the schema's accepted-key set) *before* any predicate-level logic runs; `reguard` does the same at evaluate-time. So the deprecated key MUST remain in the predicate schema's accepted **optional** keys for the deprecation window. The predicate then, *after* schema validation, normalises the deprecated key to the canonical key and emits the deprecation warning. (This is the mechanism; without it, P42-C02 would raise `ConfigError: unknown config key(s)` on every legacy manifest — a loud break violating ASR-4.)
2. **Deprecation warning.** When the deprecated key is used, the predicate emits a **stderr deprecation warning** naming the rule and the canonical key. A legacy key is honoured *and* announced — no silent allow.
3. **Both keys present → error, enforced structurally.** Supplying both the canonical and the deprecated key is an ambiguous-intent error. It MUST be encoded as an **`at-most-one-of` cross-axis constraint** (a `CrossAxis` kind, ADR-CC-006) on the `(canonical, deprecated)` pair — **not** as an imperative check — so that the evaluate-time `reguard` backstop mirrors it by construction. An imperative-only check would be absent from `reguard`, leaving an evaluate-time fail-open for a security-relevant key (see Panel E, design-review-012). **`at-most-one-of`, not `xor-one-of` (P42-C02 deviation, user-approved 2026-06-02):** the arg-match glob/denylist is *optional* — a glob-less `paired-file` and a denylist-less `triage-bypass` are the legacy defaults — so the guard must pass on **zero** keys present. The project's `xor-one-of` means *exactly one present* (zero raises) and is load-bearing for the genuinely-required fs-glob path-forms; reusing it here would reject every glob-less rule (a large regression). `at-most-one-of` (0 or 1 → pass; 2+ → raise) is the correct semantics and the shipped mechanism (`_shared.CrossAxis` kind `at-most-one-of`).
4. **Deprecation window.** The window and removal release are governed by a release-gated constant named `_DEPRECATED_PATH_KEY_REMOVAL` (an ISO-date string, consistent with the existing self-versioning release-date constants), recorded in `runtime-substrate.md` and set at release-cut. Until that release, the deprecated keys are honoured-with-warning; at/after it, they are rejected.

**Consequences.** Existing manifests keep working and tell their operator to migrate; new manifests use the mode-revealing names. No flag-day break. Both arg-match keys now carry the `arg` mode marker, fully satisfying ASR-2.

### ADR-PG-005 — Retire the stale-glob correctness detector; repurpose as a deprecated-key detector

**Status:** Accepted (supersedes the correctness rationale for `detect_stale_paired_globs`, P4-C06b)

**Context.** `detect_stale_paired_globs` (P4-C06b) exists because a relative `arg-match` glob was *dead*. ADR-PG-003 makes a relative arg-match glob *work*. The detector's correctness premise therefore dissolves — the dogfood symptom-patch is rendered unnecessary by the root-cause fix.

**Decision.** Replace the stale-glob *correctness* detector with a **deprecated-key detector**: at `init-global` time, scan an existing manifest for the deprecated keys (`primary_path_glob`, `path_denylist`) and emit a non-destructive stderr warning suggesting the canonical replacement (`primary_arg_glob`, `arg_path_denylist`). The init-global no-clobber warning *surface* (the mechanism and call site) is retained; only its *reason for firing* changes from "this glob is dead" to "this key name is deprecated." The detector's input/output contract (raw TOML text in → list of findings out) is preserved; only the predicate-key lookup changes from "relative glob on a `paired-file` rule" to "any deprecated key for the rule's predicate type." **Single-source over the deprecated-key map (P42-C04 deviation from the original "module-level constant" wording).** Rather than declaring a separate aggregate constant, `detect_deprecated_keys` resolves each rule's `predicate.type` through the predicate `REGISTRY` and reads that predicate module's own `DEPRECATED_KEYS` map — the same map the manifest loader consumes for normalisation (shared rule 29; `feedback_single_source_contracts`). A future deprecation is added to the relevant predicate's `DEPRECATED_KEYS` and the detector picks it up with no change to the detector itself — strictly better than a central constant for the "extend without a caller-signature change" goal the original wording sought.

**Consequences.** The init-global upgrade path keeps earning its keep, now aligned with the rename rather than with a failure mode that no longer exists. This is the satisfying closure of the dogfood loop: fixing the root cause obsoletes the patch the dogfood forced.

## 5. Component Design (contract level)

The contract, expressed without implementation (per Hard Gate 7 — `_shared` owns the code):

**`fs-glob` resolver.** Inputs: the full glob pattern (string) and an optional anchor override (defaults to cwd; `artefact-existence` relies on the resolver's internal anchor-split + `expanduser()`). Output: a sorted sequence of existing matched paths. Anchor splitting is internal (ADR-PG-002). Used by `content-shape`, `citation-extraction`, `artefact-existence`.

**`arg-match` matcher.** Inputs: a candidate path string and one-or-more patterns. Output: boolean — true if any pattern matches per ADR-PG-003 (direct or `**/`-segment-anchored). Used by `paired-file` (single pattern, `primary_arg_glob`) and `triage-bypass` (pattern list, `arg_path_denylist`). The single-pattern caller wraps its scalar as a one-element sequence before calling; the matcher's "one-or-more patterns" input is its internal abstraction. Empty candidate path → false; empty pattern set → false (see §7).

**Typed match descriptor (parse-don't-validate).** Predicate config validation parses the path-config into a descriptor consumed by `evaluate()` instead of raw config keys. Contract (type lives in `_shared`; no executable definition here):

| Field | Type | Meaning |
|---|---|---|
| `mode` | one of `"fs-glob"` / `"arg-match"` (a `Literal`) | which matching operation applies |
| `patterns` | tuple of strings | the one-or-more patterns (a scalar key is wrapped as a one-tuple) |
| `anchor` | path or `None` | fs-glob only; `None` means cwd resolved at match time; arg-match leaves this `None` |

The descriptor is a frozen record (the project's `NamedTuple`/frozen-dataclass convention for declarative schema types, as used for `Axis`/`PredicateSchema`). **P42-C01 defines it for `arg-match`; P42-C03 extends it for `fs-glob`** (ADR-PG-002).

**Config-surface summary** *(path-matching keys only — each predicate has additional non-path config keys; the full key set per predicate is documented in `rule-authoring.md`)*:

| Predicate | Path key — [current] | Path key — [after P42-C02] | Mode | Cardinality |
|---|---|---|---|---|
| `content-shape` | `path_glob` | `path_glob` (unchanged) | `fs-glob` (cwd) | one |
| `citation-extraction` | `path_glob` | `path_glob` (unchanged) | `fs-glob` (cwd) | one |
| `artefact-existence` | `path_glob` | `path_glob` (unchanged) | `fs-glob` (anchor) | one |
| `paired-file` | `primary_path_glob` | `primary_arg_glob` (old name = deprecated alias) | `arg-match` | one |
| `triage-bypass` | `path_denylist` | `arg_path_denylist` (old name = deprecated alias) | `arg-match` | list |

## 6. Integration Points

States both **[current]** sites that must be migrated and the migration owner. The two renames (`primary_path_glob`→`primary_arg_glob`, `path_denylist`→`arg_path_denylist`) MUST each be propagated to **every** call site below in the same chunk (BC-1 fix-propagation discipline — a rename that updates the schema declaration but misses an `evaluate()` read leaves the warning firing while the filter silently no-ops):

- **`_shared`** — owns both resolvers, the matcher, the descriptor type, and the descriptor parser. Single point of change for match semantics.
- **`paired-file` (`predicates/paired_file.py`)** — migration sites for the `primary_path_glob`→`primary_arg_glob` rename: the schema `optional_keys` entry and the corresponding `Axis` (current `:71`, `:122`); the `evaluate()` read `config.get("primary_path_glob")` (current `:154`) and the `fnmatch` read (current `:196`–`197`, replaced by the shared matcher in P42-C01). **Owner: P42-C01 routes through the shared matcher; P42-C02 performs the rename + alias.**
- **`triage-bypass` (`predicates/triage_bypass.py`)** — migration sites for the `path_denylist`→`arg_path_denylist` rename: the schema key + `Axis`, and the read in `evaluate()` (the value currently passed to `_path_matches_denylist`, which P42-C01 replaces with the shared matcher). **Owner: P42-C01 routes through the shared matcher; P42-C02 performs the rename + alias.**
- **`_global_rules` template** — the default `specs-md-must-have-html-companion` rule key (current `_global_rules.py:282`, `primary_path_glob = "*/specs/*.md"`) → `primary_arg_glob` **[after P42-C02]**; and the now-stale rationale comment block (current `_global_rules.py:272`–`282`, which explains why a leading `*/` is needed) must be updated/removed — ADR-PG-003 makes that rationale obsolete. **Owner: P42-C02.**
- **Live `~/.claude/gvm/global.rules.toml`** — already corrected to `*/specs/*.md` (P4-C06b). It continues to function via the deprecated alias (runtime no-break); the alias **does not rewrite the file**. The operator migrates the key to `primary_arg_glob` by re-running `gvm-hooks init-global` (whose P42-C04 deprecated-key detector prompts for it) or by hand-editing.
- **`init-global`** — deprecated-key detector (ADR-PG-005) replaces the stale-glob detector. **Owner: P42-C04.**
- **`rule-authoring.md` §4.6** — restated as a reference to this spec; the absolute-path caveat is superseded by the relative-tolerant contract, and the over-match caution (ADR-PG-003) is added. **Owner: P42-C04 doc-supersession.**
- **`runtime-substrate.md`** — references this spec for match semantics; holds the `_DEPRECATED_PATH_KEY_REMOVAL` release constant. **Owner: P42-C04.**

## 7. Error Handling & Edge Cases

- **Empty candidate path** → `arg-match` returns false (no path, no match). For `triage-bypass` this is the **fail-closed** behaviour: a write event with no `file_path` is treated as *not* denylist-excluded, so the finding scan still runs. This MUST be a named security invariant test (§8), not an incidental property — a future refactor that turned empty-path into an error or a true would silently open the control.
- **Empty pattern list** (`triage-bypass`) → false (zero-cost no-op), unchanged.
- **Over-broad relative pattern** (bare separator-less pattern such as `*.md`) → matches at any depth because `*` spans `/`. Documented obligation in `rule-authoring.md` (ADR-PG-003 caution) plus an **optional defence-in-depth validation warning**: at `validate_config` time, an arg-match pattern containing no path separator MAY emit a non-fatal "pattern matches at any depth; anchor it to a parent directory if scope matters" warning. This preserves the over-match signal that the retired stale-glob detector no longer provides.
- **Deprecated key present** → honoured + stderr deprecation warning (ADR-PG-004); never silently accepted, never silently rejected.
- **Both canonical and deprecated key present** → `ConfigError` (ambiguous intent), enforced via an `at-most-one-of` `CrossAxis` so the evaluate-time `reguard` mirrors it (ADR-PG-004 §3). The manifest must use at most one; zero is permitted (glob-less / denylist-less legacy default).

## 8. Testing Strategy

The acceptance-level intents below drive the build chunks (formal TC-IDs assigned when `/gvm-test-cases` next runs for this round):

- **Relative-tolerance acceptance (P42-C01).** A `paired-file` rule with a bare relative pattern fires against an absolute `file_path` — the case that was silently dead must now match (`specs/*.md` vs `/a/b/specs/x.md`). Segment-anchoring negative: `/a/my-specs/x.md` does **not** match. The C01 acceptance test asserts on the predicate's `PredicateResult` against a real `CanonicalEvent` fixture (the dispatch runtime records the audit outcome — the test verifies the predicate layer, not the full stack).
- **Shared-matcher parity (P42-C01).** `paired-file` and `triage-bypass` produce identical match decisions for the same (path, pattern) pair — proves the single implementation (ADR-PG-002).
- **Legacy-equivalence security regression (P42-C01 — gates deletion).** The shared `arg-match` matcher produces **byte-for-byte identical** boolean results to the current `_path_matches_denylist` across adversarial vectors: empty path; path with `..` traversal components; path with no separator; path matching only via the literal form; path matching only via the `**/` retry; cross-pattern (matches pattern A literally, pattern B only via retry). Deletion of `_path_matches_denylist` is **gated** on this test passing — `triage-bypass` is a security control, so a behaviour change is a potential denylist bypass (Anderson).
- **Empty-path fail-closed (P42-C01 — named security invariant).** Empty candidate path against a non-empty denylist returns false (denylist does not exclude the scan). Marked as a security invariant in the test docstring so it survives future refactors.
- **Deprecation aliases — three single scenarios per renamed key (P42-C02).** For each of `primary_arg_glob`/`primary_path_glob` and `arg_path_denylist`/`path_denylist`: (1) the deprecated alias loads + warns (stderr) + fires; (2) the canonical key fires silent; (3) both keys present → `ConfigError` (via the `at-most-one-of` CrossAxis, asserted to fire in both `validate_config` and `reguard`).
- **Migration regression (P42-C02).** A `paired-file` rule with a pre-C01 relative pattern that matched nothing now fires — documented as the expected behaviour change (GE-3/GE-7 conformance restoration), not a defect.
- **fs-glob regression (P42-C03).** `content-shape` / `citation-extraction` / `artefact-existence` behaviour is unchanged by the refactor (regression guard — these were always correct).
- **init-global deprecated-key detector (P42-C04).** An existing manifest with `primary_path_glob` *or* `path_denylist` triggers the non-destructive warning naming the canonical replacement; one with `primary_arg_glob` / `arg_path_denylist` does not.

Existing tests to migrate/retire: `test_stale_glob_detector.py` (correctness premise retired per ADR-PG-005 → rewritten as deprecated-key-detector tests covering both keys); `paired_file` and `triage_bypass` matcher tests re-pointed at the shared matcher.

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-06-02 | **P42-C04 integration closure.** ADR-PG-004 §3/§7 + §8 wording reconciled `xor-one-of` → `at-most-one-of` (the shipped mechanism; the arg-match pair is optional, so the guard must pass on zero keys — P42-C02 deviation, user-approved). ADR-PG-005 detector retirement built: `detect_stale_paired_globs` → `detect_deprecated_keys` (fires on any deprecated key regardless of glob shape, aggregating per-predicate `DEPRECATED_KEYS` via the predicate registry — single-source, a deviation from the ADR's literal "module-level constant" wording). `rule-authoring.md §4.6` superseded to a single-source pointer; `_DEPRECATED_PATH_KEY_REMOVAL` recorded in `runtime-substrate.md` (unset, TBD at release-cut). | Forward-notes §P42-C04 notes 1 (`xor`-reconcile) + 2 (detector broaden) consumed; note 3 (`_resolve_source_paths` full migration) deferred — out of ADR-PG-005 scope. |
| 2026-06-01 | **Design-review-012 (R29) fixes applied + scope expansion.** ADR-PG-004 made **symmetric**: now renames both `primary_path_glob`→`primary_arg_glob` AND `path_denylist`→`arg_path_denylist` (resolves the I1 residual conceptual-integrity finding fully — practitioner chose full resolution over softening the claim). Added: §1 GE-3/GE-7 backlink (I5); §1 current-vs-target reading note + §5/§6 `[current]`/`[after P42-C02]` tags (C1); ADR-PG-004 alias-survives-`validate_config` mechanism (C2) + `xor-one-of` CrossAxis for both-keys + `_DEPRECATED_PATH_KEY_REMOVAL` constant (C3a, I4); §8 legacy-equivalence security-regression deletion gate + empty-path fail-closed invariant (C3b, S3); §5 typed-match-descriptor field table + chunk ownership (I2); §6 BC-1 call-site enumeration for both renames (I3); ADR-PG-003 retry stated as `**/` + `*/≡**/` note + rewritten over-match caution (I6); §5 fs-glob resolver takes full glob / internal split (M6) + scope note (M1); §6 accurate "alias warns, does not rewrite" (M2); §7 bare-pattern validation warning (S4); §8 split alias intents (S1). | R29 dual design review (5 calibrated + 5 blind). One Critical refuted (a blind panel's fnmatch trace was wrong; segment-anchoring verified correct empirically). |
| 2026-06-01 | Initial creation. ADR-PG-001..005. Supersedes the P4-C06b naming caveat (`rule-authoring.md` §4.6) and the `detect_stale_paired_globs` correctness rationale. | Root-cause fix for the cross-predicate `path_glob` semantic-collision phantom gate. |

---

*Developed using the Grounded Vibe Methodology*
