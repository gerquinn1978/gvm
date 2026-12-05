# Rule Authoring Specification — Gate Enforcement Framework

**Version:** 1.0 · **Date:** 2026-05-14 · **Cross-cutting reference:** `specs/cross-cutting.md` · **Runtime contract:** `specs/runtime-substrate.md`

The author-facing surface of the framework: how a skill author declares what events to gate, which predicates to apply, and how the runtime should react.

---

## Expert Panel

| Expert | Work | Role in this document |
|---|---|---|
| Michael Keeling | *Design It!* (Pragmatic 2017) | ADR format; explicit decision capture |
| Steve McConnell | *Code Complete* (2nd ed., 2004) | Manifest as configuration: fail at load not at use |
| Andrew Hunt & David Thomas | *Pragmatic Programmer* (Addison-Wesley 2019) | DRY across rules; convention over configuration |
| Luciano Ramalho | *Fluent Python* (2nd ed., 2022) | Predicate signature; dataclass config schemas |
| Robert C. Martin | *Clean Code* (2008) | Rule names as intention-revealing; one rule does one thing |
| Boris Beizer | *Software Testing Techniques* (2nd ed., 1990) | Predicate types map to testable patterns |

---

## 1. Purpose

Specifies the file-based author surface: the `SKILL.rules.toml` schema, the `SKILL.no-rules` marker convention, the eight built-in predicate types (GE-7), and the custom-predicate extension contract (GE-10, GE-23). Manifest discovery, loading, and registry mechanics live in `runtime-substrate.md`.

Requirements addressed: GE-7, GE-8, GE-9, GE-10, GE-14, GE-15, GE-16, GE-17, GE-18, GE-19, GE-20, GE-21, GE-22, GE-23, GE-N6. ADR-RA-012 and ADR-RA-013 act as CI invariant cross-checks on GE-8 (predicate signature) and GE-N2 (determinism) — the schema mechanism enforces both by construction (runtime-substrate ADR-RT-015); the lints catch authors who bypass the schema (`project_mechanical_refactor_pattern`).

---

## 2. Architecturally Significant Requirements

| ASR | Source | Architectural impact |
|---|---|---|
| ASR-RA-1 Hand-editability | GE-17, GE-N6 | TOML format; flat per-rule structure; predicate config is one nested table per rule |
| ASR-RA-2 Stdlib parsing | GE-17, GE-N3 | Schema validated by hand-rolled validator over `tomllib.load` output; no Pydantic, no jsonschema |
| ASR-RA-3 Predicate extensibility | GE-10, GE-23 | `custom:<dotted.path>` type string; same Predicate signature as built-ins |
| ASR-RA-4 Schema evolution | GE-15, GE-18 | `schema_version` integer top-level; rejects unknown versions explicitly (per ADR-RT-010) |
| ASR-RA-5 Rule-bearing-file scope | GE-14, GE-16, GE-19, GE-22, GE-23 | Predicates can target any `*.md` under the skill directory tree (SKILL.md + references/**/*.md), not just shared-rules.md |

---

## 3. Design Decisions (ADRs)

### ADR-RA-001 — Manifest top-level schema

**Status:** Accepted

**Decision:** A `SKILL.rules.toml` file at the skill root contains:

```toml
schema_version = 1
# Optional metadata for human readers
description = "Enforces the activation-logging discipline for this skill"

[[rules]]
name = "log-experts-on-load"
event = "PreToolUse:Read"
enforcement = "block"          # "block" | "warn"
on_error  = "fail-closed"      # "fail-closed" | "continue"
description = "Reading shared-rules.md must be followed by log-expert.py invocation"

  [rules.predicate]
  type = "tool-sequence"
    [rules.predicate.config]
    after_tool = "Read"
    after_arg_match = { path_regex = "shared-rules\\.md$" }
    within_next_n_calls = 5
    expected_command_match = { command_regex = "log-expert\\.py" }
```

Top-level keys:
- `schema_version` — required integer. Currently `1`. Unknown versions rejected (ADR-RT-010).
- `description` — optional string. Human reference only; ignored by runtime.
- `rules` — array of inline tables (`[[rules]]`). At least one entry, unless the file is empty in which case the parser rejects with "no rules; remove the file or add SKILL.no-rules marker instead".
- `[[tail_check]]` — optional array of inline tables. Each entry defines a tail-check assertion evaluated at the Stop event. **Schema and semantics are defined canonically in `cross-skill-contracts.md` ADR-CS-001 + §5.1 `TailCheckSpec`** (shared rule 29 — do not restate fields here). The manifest validator accepts any number of `[[tail_check]]` blocks, including zero.

Per-rule keys:
- `name` — required string, unique within manifest. Used in audit records, error messages, status reports.
- `event` — required string in `<HookKind>:<Tool>` or `<HookKind>` form. Recognised event strings are stage-4 validated; unknown events reject at manifest load (ADR-RT-010).
- `predicate` — required nested table. Must contain `type` and `config`.
- `enforcement` — required, `"block"` or `"warn"`.
- `on_error` — optional, default `"fail-closed"`. Either `"fail-closed"` or `"continue"`.
- `description` — optional string. Surfaced in stderr when this rule blocks/warns.
- `failure_mode` — required string. Classification of the methodology failure this rule guards against. Enumerated values: `silent-skip`, `schema-discipline`, `triage-bypass`, `protocol-drift`, `attribution-loss`, `contract-drift`, `coverage-gap`, `other`. Surfaced verbatim in the audit record's top-level `failure_mode` field (ADR-OB-001) so auditors can group violations by methodology failure mode. Per GE-15.
- `gated_artefact_or_tool` — required string. Names the artefact or tool that this rule gates (e.g. `shared-rules.md`, `Bash`, `requirements/requirements.md`, `*`). Surfaced verbatim in the audit record. The string is descriptive — the matching logic is in the predicate's config — but the explicit declaration is what makes the audit trail self-describing per GE-15.
- `source_section` — optional string. The rule-bearing-file section name (normalised via the algorithm in `gvm_hooks._text.normalise_section_name` — see canonical definition at end of this ADR) that this rule was migrated from or that documents its rationale. Used by ADR-RA-011's pre-commit hook to correlate manifest rules to Markdown sections. Free-form when authored by hand; populated automatically by the `migrate` tool. The pre-commit hook normalises BOTH the heading text AND the TOML-side value before comparison, so hand-authored values do not need to be pre-normalised. Example: `source_section = "Hard Gate 3"` (raw) becomes `hard-gate-3` after normalisation.

**Canonical normalisation function (DR3-I1):** the SINGLE authoritative implementation lives in `gvm_hooks/_text.py` as `normalise_section_name`. All sites (migration tool, pre-commit hook, manifest validator) import and call this function — no site re-implements the algorithm.

The function takes a raw heading string and returns a slug. The contract, in prose:

1. Unicode normalisation. Apply NFKD decomposition and drop combining marks, so accented characters collapse to their base form (e.g. `é` becomes `e`).
2. Case fold. Lowercase the result.
3. Strip punctuation EXCEPT the ASCII hyphen-minus. The hyphen-minus is the separator produced in step 4 and MUST be preserved both when it appears in the input (e.g. `fail-fast logging`) and after it is introduced in step 4. Other Unicode dash characters (en-dash U+2013, em-dash U+2014) are stripped: these are prose word-separators, not slug separators. This exception is the DR4-C6 fix — without it, the function strips its own separator and any input hyphen.
4. Collapse whitespace. Replace every run of whitespace (including non-breaking space) with a single hyphen-minus, after trimming leading and trailing whitespace.
5. Collapse hyphen runs. Replace every run of two or more hyphen-minus characters with a single hyphen-minus.

**Required test vectors** (asserted in `tests/unit/test_text.py` per DR4-C6):

| Input | Output | Note |
|---|---|---|
| `Hard Gate 3` | `hard-gate-3` | basic case |
| `fail-fast logging` | `fail-fast-logging` | input hyphen preserved |
| `Audit—Log Integrity` | `auditlog-integrity` | em-dash stripped |
| `Pre-commit Hook` | `pre-commit-hook` | input hyphen preserved |
| `foo--bar` | `foo-bar` | step 5 collapses |

This resolves the previous Unicode/ASCII ambiguity AND the DR4-C6 self-strip bug.

**Consequences:** Schema is flat per rule; no nesting beyond `[rules.predicate.config]`. Skill authors can hand-edit. Adding a new field requires a `schema_version` bump (ADR-RA-004).

---

### ADR-RA-002 — The `SKILL.no-rules` marker

**Status:** Accepted (referenced by runtime ADR-RT-008b)

**Decision:** A skill that intentionally has no enforcement creates an empty file `SKILL.no-rules` at its root. The file's contents are unused; only its presence matters.

The framework's `python -m gvm_hooks opt-out <skill_path>` command creates it. The framework's `python -m gvm_hooks init <skill_path>` instead scaffolds a `SKILL.rules.toml` with a stub (using a built-in string template; no `tomli-w` dependency). A skill folder must contain one or the other; runtime BLOCKs if both are missing (ADR-RT-008b).

When the marker is present, the runtime emits an `outcome=explicitly-no-rules` audit record per fire (see runtime-substrate ADR-RT-011 outcome enum). Skill authors querying the audit log for their own diagnostic purposes can filter on this outcome to confirm the opt-out is being honoured.

**Consequences:** New-skill ceremony is one CLI call. Authors cannot accidentally ship a skill with zero rules in a project where rules are expected. The marker is git-tracked, so opt-out is reviewable.

---

### ADR-RA-003 — Event grammar

**Status:** Accepted

**Decision:** Event strings are case-sensitive in two forms:

- `<HookKind>` alone — fires for every event of that kind. Used when the rule cares about the kind, not the specific tool. Example: `Stop` (no tool argument).
- `<HookKind>:<Tool>` — fires only when both match. Example: `PreToolUse:Read`, `PostToolUse:Write`.

Recognised `HookKind` values for v1: `PreToolUse`, `PostToolUse`, `Stop`. Recognised `Tool` values are of two classes: (a) the Claude Code **built-in** tool set (`Read`, `Write`, `Edit`, `Bash`, `Glob`, `Grep`, `Agent`, `TaskCreate`, etc.) — a closed set the manifest validator mirrors; and (b) **MCP tools**, whose names follow the `mcp__<server>__<tool>` convention and are dynamic — these cannot be enumerated in a closed allowlist, so any tool component containing `__` is accepted at manifest load (R14 CR6-4). A built-in `Tool` value outside the recognised set rejects at load; an `mcp__`-prefixed name is accepted, matching the host adapter's open-tool-set policy (P7-C01).

The built-in recognised set is centralised in `gvm_hooks/host_adapter/claude_code.py` (the only Claude-Code-aware module per GE-N5); the host adapter itself accepts ANY non-empty tool name (open tool set, P7-C01).

**Consequences:** Adding new event support means extending the recognised set in the host adapter, not changing manifest syntax.

---

### ADR-RA-004 — Schema versioning

**Status:** Accepted

**Context:** GE-15 requires manifest schema changes to be backward-compatible OR explicitly versioned. GE-18 requires the framework to refuse unknown schemas rather than silently best-effort.

**Decision:** `schema_version` is an integer, currently `1`. The framework ships with explicit support for one or more known versions in a registry table. A manifest with `schema_version` outside this set is rejected with: `gvm-hooks: schema_version <n> not supported by this gvm-hooks build (supports: 1). Upgrade gvm-hooks or downgrade your manifest.`

Forward-compatibility policy:
- Adding a NEW optional field to a rule → no version bump.
- Adding a NEW required field, changing field semantics, removing a field, changing default values → version bump.
- Adding a new built-in predicate type → no version bump (type strings live in a runtime registry).
- Changing the meaning of an existing predicate type's config → version bump.

**Consequences:** The framework can ship multiple schema versions simultaneously and refuse unknown ones loudly. Migrations are documented per version-bump.

---

### ADR-RA-005 — Predicate library: the eight built-in types

**Status:** Accepted (resolves GE-7's enumeration)

**Decision:** The framework ships these eight predicate types. Each is a Python module under `gvm_hooks/predicates/`. Each module exports two callables — `evaluate` (the predicate evaluation entry point) and `validate_config` (the per-rule config schema check). The exact signature contract is given in §5.2 below; the AST-lint constraints on predicate code are owned by `runtime-substrate.md` ADR-RT-008.

| Type string | Module | Purpose | Fires on (typical) |
|---|---|---|---|
| `tool-sequence` | `tool_sequence.py` | Assert tool A's invocation is followed (within N calls) by tool B with a config-matching arg/result | `PreToolUse:*`, `Stop` |
| `side-effect` | `side_effect.py` | Assert a file or directory exists/changes after a particular tool fires | `PostToolUse:*` |
| `artefact-existence` | `artefact_existence.py` | Assert a named artefact (file path, glob match) exists at hook fire | any event |
| `content-shape` | `content_shape.py` | Read a file (or audit-log filter) and assert content matches regex / contains substring / has expected JSON shape | any event |
| `parallel-dispatch` | `parallel_dispatch.py` | Assert N concurrent Agent invocations were dispatched within a single Agent batch | `PreToolUse:Agent` |
| `paired-file` | `paired_file.py` | Assert a `.md` write is followed by a corresponding `.html` write within N calls | `PostToolUse:Write` |
| `citation-extraction` | `citation_extraction.py` | Scan a file or response for citation patterns; assert every citation matches the registered expert roster | `PostToolUse:Write`, `Stop` |
| `triage-bypass` | `triage_bypass.py` | Assert review-finding triage went through AskUserQuestion before disposition (shared rule 28) | `Stop`, `PreToolUse:Edit` |

Each type's config schema is documented in its module's docstring AND in §4 below. The registry (`gvm_hooks/predicates/__init__.py`) is the type-string → module map.

**Consequences:** GE-7 is satisfied at minimum; new built-in types ship via PR (no schema bump). Custom types (ADR-RA-006) extend without modifying the registry.

---

### ADR-RA-006 — Custom predicate extension

**Status:** Accepted (resolves GE-10, GE-23)

**Decision:** A rule may set `predicate.type = "custom:<dotted.path>"` where the dotted path resolves to a Python module importable from the skill directory (which is added to `sys.path` at runtime). The module must export `evaluate` and `validate_config` with the same signatures as built-ins.

At manifest load (stage 4), the runtime:
1. `importlib.util.find_spec(dotted_path)` — fails BLOCK if not found.
2. `importlib.import_module(dotted_path)` — fails BLOCK on `ImportError`.
3. Verify `evaluate` and `validate_config` are callable with the documented signatures (introspect with `inspect.signature`). Mismatched signature fails BLOCK with the offending parameter listed.
4. Run the AST import lint (ADR-RT-008) against the module's source.
5. Call `validate_config(config)` for every rule using this type. Failure BLOCKs.

**Consequences:** Custom predicates live alongside the skill, not in `~/.claude/gvm/`. They are git-tracked with the skill. The skill's `SKILL.rules.toml` and its custom predicate modules ship together — review them together.

---

### ADR-RA-007 — Rule-bearing-file scope

**Status:** Accepted (resolves GE-22, GE-23)

**Context:** GVM rules live in many files within a skill, not just `shared-rules.md`. The framework must enable rules to operate on any `*.md` within the skill directory tree.

**Decision:** Predicates that target files (`content-shape`, `paired-file`, `artefact-existence`, `citation-extraction`) accept path config in one of three forms:

- `path = "SKILL.md"` — relative to the skill root.
- `path_glob = "references/**/*.md"` — glob pattern relative to the skill root; predicate fires once per match.
- `path_in_payload = "tool_input.file_path"` — dotted path into the CanonicalEvent.args; predicate uses the runtime path the tool is reading/writing.

This enables rules like "every references/*.md that cites an expert must trigger log-expert.py within N calls" — the rule writes once, fires across all reference files automatically.

**Consequences:** Globs are resolved at predicate eval time using `pathlib.Path.glob`. No `**` traversal escapes the skill directory (validated at config-load). Glob expansion cost is bounded by the skill's file count; recorded in audit context for benchmarking against GE-N1.

---

### ADR-RA-008 — Rule naming conventions

**Status:** Accepted

**Decision:** Rule `name` values are kebab-case strings describing the assertion in declarative form. Recommended pattern: `<subject>-<verb>-<object>`. Examples:

- `experts-logged-after-shared-rules-read`
- `md-html-pair-written-together`
- `agent-batch-runs-in-parallel`

Avoid: `rule1`, `check`, `enforce-something`, `tmp-rule`. The name appears in stderr text when the rule blocks; it is the practitioner's first cue about what failed and why.

**Consequences:** Clean Code Ch. 11 — intention-revealing names. No runtime enforcement of the convention (it would constrain author freedom); the spec records it as authoring guidance.

---

### ADR-RA-009 — Migration tool: scan prose Hard Gates, emit draft manifests

**Status:** Accepted (resolves GE-19)

**Context:** Existing GVM skills declare rules in prose (in `SKILL.md` Hard Gates sections, `shared-rules.md`, skill-local `references/*.md`). Migrating all skills by hand is infeasible; the framework needs a tool that produces a starting-point manifest per skill.

**Decision:** Ship `python -m gvm_hooks migrate <skill_path>` (alias of the `gvm-hooks migrate` CLI subcommand). The migration tool:

1. Walks the skill directory tree collecting every `*.md` file (SKILL.md + `references/**/*.md`). The CLI also accepts a `--also-scan <path>` flag (zero or more) for rule-bearing files outside any skill folder — most commonly `shared-rules.md` at the GVM top level. The flag is required-when-applicable: if `shared-rules.md` (or any other top-level rule-bearing file per GE-14) is not under any skill tree, the migration's coverage is incomplete without `--also-scan`. The user-facing docs name `--also-scan ~/.claude/shared-rules.md` as the canonical invocation when migrating against a full GVM installation. DR7-PA-BLIND-R7-03.
2. For each file, scans line-by-line for "mechanical-sounding contract" sentences — sentences containing any of the contract verb tokens in §4 of `ADR-RA-011` (`MUST`, `SHALL`, `always`, `never`, `before`, `after`, `do not`) AND a target token (`tool`, `read`, `write`, `audit`, `manifest`, `file`, etc.).
3. For each match, classifies the sentence as one of three categories using a deterministic ruleset (no LLM):
   - **`auto`** — sentence matches a known pattern (`After reading X, log <expert> via Y`) the migration tool can map to a built-in predicate type with concrete config.
   - **`judgement`** — sentence is contract-shaped but requires human judgement (`prefer X over Y`, `consider Z`). Output as a manifest comment, not a rule.
   - **`ambiguous`** — neither auto nor clearly judgement. Output as a `TODO` placeholder rule with the source line cited.
4. Writes a draft `SKILL.rules.toml` to `<skill_path>/SKILL.rules.toml.draft` (never overwrites an existing manifest). Author reviews + renames to activate.
5. Writes a per-skill report (see ADR-RA-009b).

**Tool contract.** The CLI entry point is the `migrate` callable in `gvm_hooks/migrate.py`. It takes a skill path plus optional flags for whether to write the draft manifest and where to write the report, and returns a `MigrationReport` value. The three frozen record types it produces — `MigratedRule`, `FlaggedSentence`, and `MigrationReport` — are defined as immutable dataclasses in `gvm_hooks/migrate.py`. Their fields are:

**`MigratedRule`** (one per auto-classified sentence):

| Field | Type | Meaning |
|---|---|---|
| `source_file` | path relative to skill root | file the sentence lives in |
| `source_line` | 1-based integer | line number in `source_file` |
| `source_section` | normalised slug or `None` | nearest preceding `##`/`###` heading, normalised via `gvm_hooks._text.normalise_section_name` |
| `sentence` | string | verbatim contract-shaped sentence |
| `predicate_type` | string | one of the eight built-in types (§4) |
| `predicate_config` | mapping | validated against the predicate's `validate_config` |
| `confidence` | `"high"` \| `"medium"` \| `"low"` | from the §6 pattern table |
| `pattern_id` | string | the §6 pattern ID that matched |

**`FlaggedSentence`** (one per judgement-only or ambiguous sentence):

| Field | Type | Meaning |
|---|---|---|
| `source_file` | path relative to skill root | file the sentence lives in |
| `source_line` | 1-based integer | line number |
| `source_section` | normalised slug or `None` | nearest preceding heading |
| `sentence` | string | verbatim contract-shaped sentence |
| `reason` | string | human-readable explanation of the classification |

**`MigrationReport`** (the return value):

| Field | Type | Meaning |
|---|---|---|
| `skill_id` | string | derived from `skill_path` directory name |
| `files_scanned` | tuple of paths | every `*.md` file walked |
| `auto_rules` | tuple of `MigratedRule` | auto-classified |
| `judgement_rules` | tuple of `FlaggedSentence` | judgement-only |
| `ambiguous_rules` | tuple of `FlaggedSentence` | ambiguous |
| `draft_manifest_path` | path or `None` | where the draft was written, if any |

**§6 Classifier pattern table.** The auto-classifier walks every contract-shaped sentence (matched by the verb list in ADR-RA-011 §4) against the patterns below, in order. The FIRST matching pattern determines the predicate type and confidence. The patterns are implemented as a constants table in `gvm_hooks/migrate.py` and unit-tested in `tests/unit/test_migrate.py`; the spec describes the matching semantics so the implementation has a contract to satisfy, but the spec does NOT carry verbatim regex literals (every R3/R4/R5 critical defect against the prior draft was a copy-paste regex error). The set is conservative — anything not matching falls to `ambiguous`.

| ID | Match semantics (case-insensitive) | Predicate type | Confidence | Captured config keys |
|---|---|---|---|---|
| P-CITE | Sentence shaped: "after reading/loading `<path>.md` … log [every cited] expert(s)". | `citation-extraction` | high | `path` = captured path (literal filename, not a glob) |
| P-PAIR | Sentence shaped: "every/each `.md` write/edit/file must/shall have / be paired with … `.html`". | `paired-file` | high | `primary_suffix=.md`, `pair_suffix=.html` |
| P-TOOLSEQ | Sentence shaped: "after `<Tool>` … within `<N>` calls/tools … `<Tool>`", where the two `<Tool>` slots come from the Claude Code tool set (Read, Write, Edit, Bash, Glob, Grep, Agent). | `tool-sequence` | high | `after_tool`, `expected_tool`, `within_next_n_calls` parsed from the sentence |
| P-EXIST | Sentence shaped: "produces/generates/creates `<path>` with extension `.md`, `.json`, `.toml`, `.html`, or `.jsonl`". | `artefact-existence` | medium | `path` = captured path, `must_exist=true` |
| P-PARALLEL | Sentence shaped: "dispatch/invoke/run `<N>` (or multiple/several/all) agents/subagents … in parallel / concurrently / same message". | `parallel-dispatch` | high | `min_concurrent_agents` from `<N>` (default 2) |
| P-CONTENT | Sentence shaped: "`<path>.md` must/shall contain/include/have `<token>`", where `<token>` is quoted or backticked. | `content-shape` | medium | `path` = captured path, `must_contain` = captured token |
| P-TRIAGE | Sentence shaped: "critical/important finding(s) must/shall be triaged OR require AskUserQuestion". The matching alternation MUST use real regex alternation between `critical` and `important`; an earlier draft used a literal-pipe-escape form that matched zero prose and silently disabled this pattern — `tests/unit/test_migrate.py` carries the regression case. | `triage-bypass` | high | `finding_marker_regex` matching `[Critical]` or `[Important]` as bracketed markers; `require_ask_user_question_between=true` |
| P-JUDGEMENT | Sentence contains a hedging cue (prefer / consider / avoid / when possible / generally), regardless of contract verb. | (judgement) | n/a | classified as judgement-only; no rule emitted |

Any contract-shaped sentence that matches NONE of the seven auto patterns AND does not match the judgement pattern is classified `ambiguous`. The eighth built-in predicate type (`side-effect`) has no auto pattern in v1 — sentences targeting it fall to `ambiguous` and the author writes the rule by hand. This is deliberate: `side-effect` rules need a tool-target-mode triple that prose rarely states verbatim. A future v1.1 adds patterns as observed in real skill content.

**Pattern testability:** every pattern has at least one example case in `tests/unit/test_migrate.py` (added in P5-C05), including the P-TRIAGE regression case for the literal-pipe-escape bug. The classifier is deterministic — same input produces same output, no LLM, no environment dependency.

**Consequences:** Migration is reproducible. The draft is never auto-activated; the author must rename and review. Per-skill effort drops from ~2 hours to ~15 minutes (review + rename + fill TODOs). The pattern table is the framework's contract with its skill-author user — adding a pattern in a future version is non-breaking; changing or removing one is a schema-bump event (ADR-RA-004).

---

### ADR-RA-009b — Per-skill migration report

**Status:** Accepted (resolves GE-20)

**Decision:** `migrate` writes a human-readable report alongside the draft manifest. Default path: `<skill_path>/SKILL.rules.migration-report.md`. Format:

```markdown
# Migration Report — <skill_id>

## Summary
- Files scanned: N
- Auto-migrated rules: A
- Judgement-only sentences (flagged as comments): J
- Ambiguous sentences (TODO placeholders): T

## Auto-migrated rules
| Source file:line | Sentence | Predicate type | Confidence |
|---|---|---|---|
| SKILL.md:42 | "After reading shared-rules.md, log every cited expert" | citation-extraction | high |

## Judgement-only (no rule emitted)
| Source file:line | Sentence | Reason |
|---|---|---|

## Ambiguous (TODO placeholders in draft)
| Source file:line | Sentence | Why ambiguous |
|---|---|---|
```

**Consequences:** Author can review all three classifications in one place. Confidence column documents the heuristic's hit pattern so the author knows what to double-check. Report is git-tracked alongside the draft manifest.

---

### ADR-RA-010 — Rule-authoring template

**Status:** Accepted (resolves GE-21)

**Context:** New shared rules and Hard Gates are routinely added to GVM skills. Without a template, authors write rules in prose that the framework cannot enforce mechanically.

**Decision:** Ship `~/.claude/gvm/templates/rule-template.md` as part of the framework install. Required structure:

```markdown
## Rule N — <short imperative title>

**Statement:** <one-sentence imperative, in present tense, using exactly one contract verb from the allowed set: MUST, SHALL>

**When it fires (event):** <`PreToolUse:Read` | `PostToolUse:Write` | `Stop` | ... or judgement-only>

**Predicate type:** <one of the eight built-in types | `custom:<dotted.path>` | judgement-only>

**Enforcement:** <`block` | `warn` | judgement-only>

**Rationale:** <2-3 sentences explaining the failure mode this rule prevents>

**Examples:**
- ✓ <a passing example>
- ✗ <a failing example that triggers the rule>

**Judgement-only marker (if applicable):**
> This rule requires human judgement and is not mechanically enforceable. The migration tool will record it as a comment, not a rule.
```

The `judgement-only` marker is the explicit opt-out for rules that cannot be mechanically enforced. The pre-commit hook (ADR-RA-011) treats sentences inside a section bearing this marker as legitimately non-mechanical.

**CLI affordance:** `python -m gvm_hooks new-rule <skill_path> [--finish <draft_path>]` opens an editor on a copy of the template. The author fills the placeholders and saves; `new-rule` then appends the result to the appropriate rule-bearing file.

**`--finish <draft_path>` flag (DR3-I5):** the second-pass entry for the headless / no-editor case. Used after the fallback path (algorithm step 4) when the user manually edited the template file at `<draft_path>`. The command reads `<draft_path>`, validates that all required template placeholders have been filled (no remaining `<TODO>` markers), determines the appropriate rule-bearing file (default: append to `SKILL.md` under a new `## Rule N` section; configurable via `--target-file`), appends the content, and deletes `<draft_path>`. Exit 0 on success; exit 1 if `<draft_path>` does not exist or still contains unfilled placeholders.

**Editor selection algorithm (cross-platform):**

1. `os.environ.get("GVM_HOOKS_EDITOR")` — explicit override (used by tests + CI).
2. `os.environ.get("EDITOR")` — standard Unix convention.
3. Platform default:
   - POSIX: `vi` (universally available on macOS / Linux).
   - Windows: `notepad.exe` (universally available on Windows; respects `start /wait` semantics).
4. Final fallback: do NOT raise. Print the template file path to stdout with the message `gvm-hooks: no editor available; edit <path> manually and re-run \`python -m gvm_hooks new-rule --finish <path>\` to append.` Exit 0. The `--finish` flag is the explicit second-pass entry point for the no-editor case. The invocation form in the message must be the canonical `python -m gvm_hooks new-rule` (matching `__main__.py:_USAGE`) — a bare `new-rule` is not a registered console script and would fail with `command not found`.

The fallback path is mandatory: headless CI environments (Docker, GitHub Actions) often lack any TTY editor. `new-rule` must not raise an unhandled exception there.

**Consequences:** Every new rule passes through the template (or carries the judgement-only marker). The pre-commit hook (ADR-RA-011) enforces template compliance for diff-added contract-shaped sentences.

---

### ADR-RA-011 — Pre-commit hook for contract-shaped prose

**Status:** Accepted (resolves GE-22 and GE-23 jointly — both are pre-commit-time checks on rule-bearing files)

**Context:** Skill authors edit `SKILL.md` and `references/*.md` regularly. Without a pre-commit guard, a new mechanical-sounding contract sentence ships with no enforceable manifest entry, and the framework silently lacks coverage.

**Decision:** A pre-commit hook `gvm-hooks-precommit` installable via either `pre-commit` framework (the popular Python pre-commit tool) or as a raw git `pre-commit` script. Installation:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: gvm-hooks-precommit
        name: GVM rule-bearing file guard
        entry: python -m gvm_hooks precommit
        language: system
        files: '\.md$'
```

OR for raw git hook:

```bash
$ python -m gvm_hooks install-precommit <repo_root>
```

The hook runs two checks against the staged diff:

**Check 1 — Contract-shaped sentences without a manifest entry (GE-22).** For every `*.md` file in the staged diff, scan added/modified lines for any token from the contract verb set. The verb set, owned by `gvm_hooks/migrate.py` and shared with the migration tool, is: `MUST`, `SHALL`, `always`, `never`, `before`, `after`, `do not`, `shall not`, `must not`. (Authoritative literal lives in code; the spec lists the members for review purposes.) For each match, locate the enclosing section (the nearest preceding `##` or `###` heading). Normalise the heading text using the same rule as ADR-RA-001's `source_section` field: lowercase, strip ASCII punctuation, replace whitespace runs with `-`. Check whether the same section bears the judgement-only marker (per ADR-RA-010). If not, check whether any rule in the skill's `SKILL.rules.toml` has `source_section` equal to the normalised heading (the explicit-correlation path). If still no match, check whether any rule's `description` field contains the offending sentence as a substring (the fallback-correlation path). If neither: emit a warning naming the file:line and the offending sentence.

**Check 2 — Manifest entries pointing at non-existent rule-bearing sections (GE-23).** Parse the skill's `SKILL.rules.toml`. For each rule whose `source_section` field (top-level optional field per ADR-RA-001) is non-empty, walk the corresponding rule-bearing files (SKILL.md + `references/**/*.md`) collecting normalised heading text. If the rule's `source_section` value does not appear in the collected set: emit a warning with the manifest file:line of the dangling reference AND the closest matching heading (if any, by string edit distance) as a "did you mean?" suggestion.

**Failure-mode policy:** The hook produces **warnings, not blocks**. The author sees the warnings in their commit output but the commit proceeds. The rationale: blocking would force authors to either disable the hook or add `judgement-only` markers carelessly. Warnings preserve author velocity while making the gap visible. A future strict mode (`--block-on-warning`) is exposed but defaults off.

**Output format:**

```
gvm-hooks-precommit: 2 warnings

  SKILL.md:42 — "After every Write, the runtime MUST log..." has no matching rule
                in SKILL.rules.toml. Consider running `gvm_hooks new-rule` or adding
                the judgement-only marker.

  SKILL.rules.toml:18 — rule "audit-log-shape-check" references source_section
                       "Hard Gate 7" but SKILL.md has no such section (last edited 2026-05-12).
```

**Consequences:** Skill authors get a fast feedback loop on rule/prose drift. The hook is opt-in by install (we ship it; the author runs `install-precommit` to activate per-repo). Misuse-resistant: warnings, not blocks, prevent the hook from being disabled out of frustration. GE-22 and GE-23 fold into one hook because both are diff-time consistency checks on the same source set.

### ADR-RA-012 — `gvm-hooks predicates lint` — schema invariant cross-check

**Status:** Accepted (2026-05-23). Composes with runtime-substrate ADR-RT-015 (`predicates/_shared.py` + `PredicateSchema`).

**Context:** ADR-RT-015 enforces the ADR-CC-006 contract-symmetry sub-rule by construction — `validate_config` and `evaluate`'s defensive re-guard layer both derive from the same `PredicateSchema` instance. Construction-time enforcement is the primary mechanism. A CI-time invariant check is still warranted because: (1) a predicate author may bypass the schema (e.g. add an ad-hoc check inside `evaluate` that has no corresponding axis in the schema), and (2) the lint is the CI surface that catches the bypass mechanically (LLM judges; mechanical code enforces — `project_mechanical_refactor_pattern`).

**Decision:** A CLI subcommand `gvm-hooks predicates lint` runs three checks against every predicate module in `src/gvm_hooks/predicates/`:

- **Check L1 — Schema present.** Every predicate module exports a `PredicateSchema` instance under the canonical attribute name `SCHEMA` (per runtime-substrate ADR-RT-015 — `SCHEMA: PredicateSchema = PredicateSchema(...)` at module scope). Modules without a `SCHEMA` attribute fail L1.
- **Check L2 — Symmetry invariant.** "Axis" is the canonical `Axis` record defined in runtime-substrate ADR-RT-015: a `(field_name, constraint_kind, sub_key, prefix, choices)` 5-tuple where `constraint_kind ∈ {"required", "tool", "match-block", "regex", "non-empty-string", "int-positive", "prefix", "enum"}` (8 values; the last four were added by P4-C01e-prep and P4-C02 respectively — see ADR-RT-015 for the canonical enumeration). L2 asserts a **bijection** between the schema's declared axis set (`SCHEMA.axes`) and the set of `ConfigError`-raising sites inside the predicate's `evaluate` function. The bijection rule: each `Axis` tuple maps to exactly one `ConfigError` raise statement whose `field_name` argument equals the axis `field_name` (or `f"{field_name}.{sub_key}"` for nested-key axes). Mismatch (missing site, extra site, or wrong `field_name`) → fail; the lint reports the asymmetric axis with file:line. The canonical-identifier comparison uses the full 5-tuple — `prefix` and `choices` are identity-distinguishing (two axes that differ only in `choices` are distinct and must each have their own raise site).
- **Check L3 — Registry presence.** Every predicate registered in `predicates/__init__.py::REGISTRY` MUST have a `SCHEMA` attribute (composes with L1).

The lint reads each predicate module via Python AST walk only (no import, no execution). Specifically: parse the module with `ast.parse(source)`; walk for `ClassDef` of `PredicateSchema` instances or `Assign` nodes assigning to `SCHEMA`; walk for `Raise` nodes whose value is a `ConfigError` constructor call. The lint never executes module code. The lint reports failures as `predicate-type:axis-name: <reason>` with severity Critical (blocks CI).

**Composition with `gvm-hooks predicates lint --drift` (ADR-RA-013):** the same CLI subcommand carries an additional flag activating the spec/code drift check. The two checks share the parse pass on `validate_config` (more precisely: on the `PredicateSchema` instance derived from it). One CLI invocation runs both checks when `--drift` is set; the symmetry check (L1–L3) runs unconditionally.

**Failure-mode policy:** The lint produces **blocks, not warnings** — symmetry-gap shipping silently is exactly the defect class ADR-RT-015 exists to prevent. Block on any L1/L2/L3 failure. Distinguish from ADR-RA-011 (pre-commit warnings, opt-in install) by surface: ADR-RA-011 governs author-side prose; ADR-RA-012 governs framework-side predicate modules and runs in CI.

**Consequences:** The schema mechanism's by-construction guarantee is backed by a CI invariant check. A future predicate author who hand-codes a re-guard inside `evaluate` without declaring it in the schema gets a CI fail. The lint is fast (AST walk over 6–8 small modules) and independent of the manifest tooling — it operates on framework source, not on user skills.

### ADR-RA-013 — Spec/code drift detector for predicate manifests

**Status:** Accepted (2026-05-23). Composes with ADR-RA-012 (`predicates lint` CLI).

**Context:** P4-C01c pass-1 review found the chunk's prompt declared a 4-key XOR config schema; the implementation shipped a 2-key both-optional schema. Reconciled in pass-1 by amending the prompt. **The gate-enforcement project — built to mechanically prevent spec/code drift — exhibited the exact failure mode it exists to prevent.** The 2026-05-23 expert sweep recorded this as the highest-priority dogfood signal of the session (`## Recursive irony` forward-note). The framework's premise is that reviewer judgement should be backstopped by mechanical checks; the spec/code drift detector is the backstop for predicate-schema drift between this spec (§4) and the predicate code modules.

**Decision:** A CI check, surfaced as `gvm-hooks predicates lint --drift`, that for each predicate module compares the schema declared by the predicate's `PredicateSchema` instance (per ADR-RT-015) against the schema documented in this spec's §4 subsection for the same predicate type. The check reads §4's TOML config-schema fenced blocks (the canonical authored form, per rule 16 single-source contracts — `feedback_single_source_contracts`) and asserts:

- **Check D1 — Accepted keys equal.** The set of TOML keys in §4's fenced block MUST equal the schema's accepted-keys set (`SCHEMA.required_keys | SCHEMA.optional_keys`). Extra keys on either side → fail; the report names the offending key and the divergent side.
- **Check D2 — Required-vs-optional alignment.** A §4 fenced-block key annotated `# required` (or `# required: <prose>` — colon-tolerant) MUST appear in `SCHEMA.required_keys`; `# optional` (or `# optional: <prose>`) MUST appear in `SCHEMA.optional_keys`. **Annotation grammar:** `^\s*#\s*(required|optional)\b(:.*)?$` — bare keyword, optionally followed by a colon and free-form prose. The parser is colon-tolerant; existing §4.1 `tool-sequence` annotations (which use the `# required: <prose>` colon form) are valid without normalisation.
- **D2 launch precondition:** §4 schemas that carry no `# required` / `# optional` annotations on ANY key skip D2 silently for that predicate, with a one-line stderr note `D2 skipped for <predicate>: no annotations in §4 fenced block`. The skip is intentional — D2 is opt-in per predicate. Authors who want D2 coverage annotate §4 progressively. D2 activates per predicate as soon as any §4.x fenced-block key carries a `# required` / `# optional` trailing comment. The set of D2-active predicates is surfaced as the complement of the `D2 skipped for: ...` stderr line on every `predicates lint --drift` run; that CLI output is the single source of truth, not this prose.

The check intentionally does not assert type-equality between spec prose and code (TOML types in prose are inherently ambiguous beyond key shape). Type contracts are owned by the schema; the spec prose names the type informally.

**Composition with ADR-RA-012:** the symmetry check (L1–L3) and the drift check (D1–D2) share the AST parse of each predicate module. One pass over the source produces both reports. The `--drift` flag is opt-in for two reasons: (1) it adds spec-file IO that the pure symmetry check does not need, and (2) drift can be temporarily expected during a chunk where spec and code are migrating together — the `--drift` flag is omitted in that chunk's CI pin, with a Changelog row recording the deliberate skip. **CI-pin location:** the project's CI configuration (Makefile or CI YAML — currently neither is in scope; the convention will be fixed when P4-C01f wires the lint into CI). Until CI lands, the convention is documented and the flag toggle is manual.

**Failure-mode policy:** The drift check produces **blocks when `--drift` is set, suppressed otherwise** — when active, drift is a class of bug, not a warning candidate. The opt-in flag is the consent mechanism (per `feedback_no_silent_allows`: every exit-0 path has prior explicit user config).

**Consequences:** Spec §4 and the predicate code modules are kept in lock-step mechanically when CI activates `--drift`. The recursive-irony defect class is closed by construction. Future predicates added to §4 must ship a matching `PredicateSchema`; future schema changes must update §4. The single-source authority remains the schema (per `feedback_specs_avoid_implementation` and `feedback_single_source_contracts`); §4 is the human-readable mirror that the drift check validates.

---

### ADR-RA-014 — `parallel-dispatch`: first-fire-of-session exemption + project-local scope

**Status:** Accepted (2026-06-01). Closes forward-notes §P41-C04 ("Revisit globalising `expect-parallel-agent-dispatch`") and supersedes that note's premise that globalisation was blocked only by first-fire warn noise.

**Context.** The `parallel-dispatch` predicate (§4.5) warns when a `PreToolUse:Agent` fire observes a cluster of fewer than `min_concurrent_agents` in-window Agent records (self + prior). Two problems surfaced when the live dogfood rule `expect-parallel-agent-dispatch` was considered for promotion into the framework-shipped global manifest (runtime-substrate ADR-RT-018):

1. **First-fire-of-batch warn (a correctness defect).** At PreToolUse time the currently-firing event's record is not yet written (ADR-RT-001), and the FIRST member of a legitimate parallel batch cannot observe its siblings — they have not written their records yet either. The first member of a real three-agent panel therefore sees `cluster_size = 1`, identical to a lone dispatch, and warns. Asserting `cluster ≥ min_concurrent` on the session's first Agent dispatch is structurally unsatisfiable on a legitimate batch.

2. **Globalisation is unsound on two independent grounds.**
   - *Premise-not-universal (Brooks — conceptual integrity).* "Agent dispatch ought to be parallel" is the contract of panel-dispatch skills only (`/gvm-code-review`, `/gvm-design-review`, `/gvm-doc-review` — Hard Gate 1 in each). It is false for solo task agents and for `/gvm-build`'s per-pass review loop, which dispatch single agents by design. A rule in the global manifest would assert, plugin-wide, a premise that holds in a minority of dispatch contexts.
   - *cwd-scope ≠ running-skill (mechanical).* `skill_id` is resolved from the cwd-enclosing skill folder (dispatch stage 2 / ADR-RT-018:787), not from the skill that is executing; the host payload exposes no running-skill signal. A rule placed in a panel skill's own `SKILL.rules.toml` therefore fires only when cwd is inside that skill folder (i.e. when the skill's source is being edited), never when the skill RUNS against another project. No scope axis means "while a panel skill executes." The only context in which the parallel premise reliably holds is a project the operator has deliberately opted in as panel-dispatch territory.

**Decision.**

1. **First-fire-of-session exemption.** When the predicate observes no prior `PreToolUse:Agent` record for the current `session_id`, it returns a passing result with `pass_kind = "vacuous"` (cross-cutting §4.3 — **no enum change**) and a `reason` naming the exemption, instead of a deficit warn. `vacuous` is the exact existing category: the predicate's precondition — an observable batch to cluster against — has not materialised, identical in kind to a `tool-sequence` predicate firing against an event outside its window. The exemption is recorded in the audit (no silent pass — `feedback_no_silent_allows`). The cluster is still asserted on the 2nd…Nth members, which can observe it. The implementation lives in `gvm_hooks/predicates/parallel_dispatch.py` (the predicate already counts prior in-session Agent records via `prior_agent_records_in_session`; the exemption is the zero-prior branch).

2. **The rule stays project-local.** `expect-parallel-agent-dispatch` is NOT migrated to the global manifest and is NOT relocated to any skill folder's manifest. It remains in `gate-enforcement/SKILL.rules.toml`, where the project is a deliberate panel-dispatch opt-in. Operators extend the rule to another project only by adding it to that project's manifest — an explicit per-project consent (ADR-RT-008b: no implicit-allow / no implicit-enforce).

3. **Residual false-positive, bounded and accepted.** A 2nd-or-later SOLO dispatch in a session (e.g. a sequential review loop) still warns. Under the project-local opt-in this is acceptable: the operator carries the rule only where Agent dispatches are expected to be parallel panels. A general-purpose project that mixes panel and solo dispatch must not carry the rule. The exemption fixes the structurally-unsatisfiable case (first member); it deliberately does NOT suppress all solo dispatches, which would empty the rule of signal.

**Consequences.**

- No `pass_kind` enum change, no schema bump, no new predicate or event kind. The cross-cutting §4.3 enum (`active` | `vacuous`) and the runtime cap-and-collapse priority ordering (runtime-substrate §4.4) are unchanged — first-fire passes fold into the existing `vacuous` (priority-0) category.
- **The rule is empirically near-dormant.** Across 414 `PreToolUse:Agent` records in the live audit log it has produced zero pass/warn/block (only `registered-no-match` tracer records) — the cwd ∩ Agent-dispatch intersection is narrow. This refinement is therefore correctness-oriented (do not warn on a legitimate panel's first member when the rule does fire), not noise reduction for an observed problem.
- **Promotion to `block` stays out of scope.** The residual 2nd-solo warn and the premise-locality mean a `block` enforcement would still mis-fire on legitimate solo dispatch; the ADR-RT-017 `surface_ready` guard would also gate it. The rule remains warn-mode.
- **Forward-note §P41-C04 is closed**, not deferred — globalisation is rejected, not pending a future refinement.

**Options considered.**
- *Migrate to global with documented accepted false-positives* — rejected: warns on legitimate solo/sequential dispatch across every project; dilutes the framework's warn signal platform-wide (the cost the forward note itself feared).
- *Relocate to the three panel skills' manifests* — rejected: mechanically cannot fire for the target case (cwd-scope ≠ running-skill).
- *Exempt all `cluster_size == 1` (full solo tolerance)* — rejected: empties the rule of signal (it would never warn), defeating the phantom-gate purpose.
- *Add a dedicated `first-fire-exempt` pass_kind* — rejected: a needless enum extension; the case is semantically `vacuous` already.

---

## 4. Predicate Library — Config Schemas

Each subsection defines the `[rules.predicate.config]` schema for one built-in type. All schemas are TOML-native (string, integer, boolean, array, inline table). No JSON Schema dependency.

### 4.1 `tool-sequence`

```toml
[rules.predicate.config]
after_tool = "Read"                           # required: tool name
after_arg_match = { path_regex = "..." }      # optional: tool args predicate
within_next_n_calls = 5                       # required: integer ≥ 1
expected_tool = "Bash"                        # optional: required follow-up tool
expected_command_match = { command_regex = "..." }  # optional: follow-up tool args
```

Semantics: the predicate consults the audit log (via `audit.query.iter_records(event.audit_path, session_id=event.session_id)`) for prior records matching `after_tool` with the configured args. For each match within the last `within_next_n_calls` calls, the predicate searches the same session's subsequent records for a tool invocation matching `expected_tool` + `expected_command_match`. The runtime is stateless per fire (fresh process per call — ADR-RT-001); the audit log IS the scoreboard. The predicate passes on a `Stop` event (or on the Nth subsequent `PreToolUse` if `within_next_n_calls` is `1`) iff the expected follow-up appeared within the window.

Validation: `after_tool` and (if present) `expected_tool` must be in the host adapter's recognised tool list.

### 4.2 `side-effect`

```toml
[rules.predicate.config]
after_tool = "Write"                         # required: CanonicalEvent.tool to gate on
target_path_from_arg = "file_path"           # required: CanonicalEvent.args key holding the target path
expected_change = "created"                  # required: "created" | "modified" | "deleted"
within_seconds = 5                           # required: mtime/ctime window in seconds (int ≥ 1)
```

Semantics (DR4-C15 redesign — stateless-compatible):

The predicate fires on `PostToolUse:<after_tool>` events. It does NOT need a "before" snapshot because it can decide from PostToolUse-time observations alone:

- **`created`:** the target path exists at PostToolUse time AND its `os.stat().st_ctime` is within `within_seconds` of `event.session_start_ts` (parsed as ISO-8601 UTC to a POSIX epoch float via `datetime.fromisoformat(event.session_start_ts.rstrip("Z")).replace(tzinfo=timezone.utc).timestamp()` — `datetime` is permitted in predicate code via ADR-RT-008's `datetime`-allowed exception when called only on a string literal from `CanonicalEvent`). Pass iff both conditions hold. The `session_start_ts` field (cross-cutting §4.1 / runtime-substrate ADR-RT-003) is the stable session anchor; predicates never call `time.*` themselves (the lint forbids it).
- **`modified`:** the target path exists AND its `os.stat().st_mtime` is at or after the `session_start_ts` epoch value (computed as above). Pass iff both hold. `within_seconds` in this case is interpreted relative to session start, not absolute current time — a file modified at any point during the session counts.
- **`deleted`:** the target path does NOT exist at PostToolUse time. Pass iff true. (Note: `within_seconds` doesn't apply to deletion — the absence is the observation.)

The previous "hash before AND after" design assumed cross-fire state that the stateless per-fire runtime cannot provide. The mtime-window check is functionally equivalent for the common cases (a tool ran, changed a file at approximately this moment) without requiring baseline-state infrastructure scoped to tail-checks (which is for `[[tail_check]]` blocks at Stop, not per-fire predicates).

**Limitation honestly named:** the mtime-window check cannot detect "the tool wrote the file then immediately reverted it"; in that case both ctime and mtime are recent but the content matches the prior state. For audit-level scrutiny that fine-grained, use a `tail_check` (cross-skill-contracts ADR-CS-001) with the `content-shape` assertion at Stop instead.

### 4.3 `artefact-existence`

```toml
[rules.predicate.config]
must_exist = true                            # required: true | false
# Path form (exactly one of path / path_glob / path_in_payload — ADR-RA-007):
path = "specs/architecture-overview.md"
path_glob = "specs/*.md"
path_in_payload = "tool_input.file_path"
```

Used to assert that a pipeline-stage artefact has been produced (or absent until a stage runs). Pure file-stat check; fast. `path_in_payload` form (P4-C03 Slice H) resolves the dotted-key leaf against `event.args` per ADR-RA-007 — when the named arg is absent or empty, the predicate emits a vacuous pass under `must_exist=true` and an active pass under `must_exist=false` (mirrors `content-shape` semantics).

### 4.4 `content-shape`

```toml
[rules.predicate.config]
on_missing_file = "fail"                     # required: "fail" | "skip"
# Path form (exactly one of — ADR-RA-007):
path = "SKILL.md"
path_glob = "docs/*.md"
path_in_payload = "tool_input.file_path"
# Assertion (exactly one of):
must_match_regex = "## Hard Gates"
must_contain = "Hard Gates"
must_be_valid_json = true
must_be_valid_toml = true
```

Reads the file (max 1 MiB to bound latency), evaluates the named assertion. `must_be_valid_json` parses; `must_match_regex` is `re.search` not `re.fullmatch`.

### 4.5 `parallel-dispatch`

```toml
[rules.predicate.config]
min_concurrent_agents = 2
within_n_calls = 1                           # 1 = same Agent batch
```

**First-fire-of-session exemption (ADR-RA-014).** The session's first `PreToolUse:Agent` fire cannot observe its batch siblings (their records are not yet written — ADR-RT-001), so it passes as `vacuous` (cross-cutting §4.3) rather than warning on the structurally-unsatisfiable `cluster_size = 1`; the cluster is still asserted on the 2nd…Nth members. The rule that uses this predicate (`expect-parallel-agent-dispatch`) is deliberately **project-local**, not global — see ADR-RA-014 for the scope rationale (the parallel premise holds only for panel-dispatch contexts, and `skill_id` is cwd-derived, not running-skill-derived).

Watches `PreToolUse:Agent` events. The runtime's audit-log query (`audit.query.iter_records`) reveals whether multiple Agent invocations were dispatched in one batch. **Detection rule (DR6-IM-D-22 — cross-process clock fix):** `monotonic_ns` is per-process and not comparable across hook fires (each fire is a fresh process with its own monotonic origin per ADR-RT-001). The predicate compares wall-clock `ts` strings instead: two `PreToolUse:Agent` records are "same batch" iff they share `session_id` AND their `ts` ISO-8601 strings differ by less than the configured window. The comparison parses both `ts` values via `datetime.fromisoformat` (permitted under ADR-RT-008 string-parser carve-out) and computes the absolute delta in milliseconds. The threshold is operator-settable via `~/.claude/gvm/config.toml` key `[predicates] parallel_dispatch_batch_window_ms`, default 100. Empirically: Claude Code dispatches multiple Agent calls in one tool-call batch within ~10ms of each other; 100ms is comfortably above wall-clock skew between concurrent host writes while well below human-perceptible latency. The wall-clock path tolerates the same ~60s skew bound documented in observability ADR-OB-002 tail-window optimisation.

### 4.6 `paired-file`

```toml
[rules.predicate.config]
primary_path_arg = "file_path"               # required: CanonicalEvent.args key holding the path
primary_suffix = ".md"                       # required: anchor suffix (must start with ".")
pair_suffix = ".html"                        # required: expected companion suffix (must differ from primary)
within_next_n_writes = 3                     # required: int ≥ 1, window counted in Write records only
primary_arg_glob = "specs/*.md"              # optional: arg-match fnmatch filter, relative-tolerant (ADR-PG-003); when set, anchor must also match (AND, not OR)
primary_path_glob = "specs/*.md"             # DEPRECATED alias of primary_arg_glob (ADR-PG-004) — set ONE, never both; normalised + warned at load
```

When a Write with `primary_suffix` fires, the predicate records the path and expects a corresponding Write to the same stem with `pair_suffix` within the window. The optional `primary_arg_glob` scopes which paths qualify as anchors — without it, every `.md` write in the session is an anchor; with it, only paths matching the glob count, so handovers / prompts / unrelated `.md` files in the same session are silently ignored.

> **Arg-match matching — see `specs/path-glob-semantics.md` (the single source of truth for path-matching, shared rule 29).** `primary_arg_glob` is matched with `fnmatch.fnmatchcase` against the **raw** `args[primary_path_arg]` string, which the host records as an **absolute** path. Since P42 the matcher is relative-tolerant and segment-anchored (ADR-PG-003): a bare `specs/*.md` matches an absolute `/…/specs/x.md` at the `/specs/` boundary — no leading `*/` is needed. The former P4-C06b "silently dead relative glob" caveat (which advised the `*/` prefix) is **superseded** by that contract and is no longer authoritative. Over-match caution (ADR-PG-003): fnmatch `*` spans `/`, so a separator-less pattern matches at any depth; anchor to a parent segment if scope matters. The deprecated `primary_path_glob` alias is normalised to `primary_arg_glob` at manifest load with a stderr warning; supplying both is a `ConfigError`. The deprecated-key window is governed by `_DEPRECATED_PATH_KEY_REMOVAL` (`runtime-substrate.md`).

### 4.7 `citation-extraction`

```toml
[rules.predicate.config]
# Path form (exactly one of — ADR-RA-007):
path = "skill.md"
path_glob = "skills/*.md"
path_in_payload = "tool_input.file_path"
citation_pattern = "\\*\\*([A-Z][\\w. &'-]+)\\*\\*"  # capture group 1 = expert name
allowed_expert_roster_path = "~/.claude/skills/gvm-design-system/references"
resolver_scripts_dir = "~/.claude/skills/gvm-design-system/scripts"
expected_log_command_match = { command_regex = "log-expert\\.py.*--name=${captured}" }
within_next_n_calls = 50
```

Scans the file for citations. For each citation captured by the regex, the predicate resolves the captured form against the registered roster (via `_citation_resolver.resolve`) and asserts that within the window a `Bash` tool call invoked `log-expert.py` with the resolved canonical name. This is the activation-tracking rule type (shared rule 1) — the original motivating use case for the framework.

**Config schema:**

| Field | Type | Required | Purpose |
|---|---|---|---|
| `path` / `path_glob` / `path_in_payload` | str | exactly one | The source file(s) to scan. Three forms per ADR-RA-007. |
| `citation_pattern` | str (regex) | yes | The citation match pattern. MUST define exactly one capture group; the captured text is the citation form (e.g. `Fowler`). |
| `allowed_expert_roster_path` | str (dir path) | yes | Directory containing roster `.md` files (architecture/ domain/ industry/ stack/). Walked recursively. |
| `resolver_scripts_dir` | str (dir path) | yes | Directory containing the canonical `_roster_parser.py` + `_citation_resolver.py` modules. Imported lazily on first `evaluate` call (mirrors P35-C01 `roster-validation`'s ADR-402 cross-tree-import pattern). |
| `expected_log_command_match.command_regex` | str (regex template) | yes | Per-citation Bash-command search pattern. MUST contain the `${captured}` substitution token; without it the per-citation check degrades to a fixed single-expert filter and `validate_config` rejects. |
| `within_next_n_calls` | int ≥ 1 | yes | Upper bound on session-record search scope. See "Window semantics" below. |

**Resolution semantics.** For each citation match in the source file, the predicate calls `_citation_resolver.resolve(captured, citation_index)` where `citation_index` is built once per (roster_root, mtime) by walking `*.md` files under `allowed_expert_roster_path`, calling `_roster_parser.parse` on each, and feeding all entries to `_citation_resolver.build_index`. Three resolution outcomes:

- `outcome="resolved"` — the captured form maps to exactly one canonical roster entry. The canonical name is used for the audit-log search (see Interpolation contract).
- `outcome="unregistered"` — the captured form matches no roster `citation-aliases` entry. The predicate returns `passed=False` with reason naming the citation.
- `outcome="ambiguous"` — the captured form maps to multiple canonicals and ADR-203 disambiguation could not select one. `passed=False`; tracking activation against an ambiguous name is undefined.

**Interpolation contract.** The `${captured}` token in `expected_log_command_match.command_regex` is a substitution placeholder, NOT a regex literal — it is replaced BEFORE the per-citation regex is compiled. Authors MUST NOT escape it as `\$\{captured\}`; the literal 11-character form `${captured}` is the substitution sigil.

| Property | Value |
|---|---|
| Accepted tokens | `${captured}` only (no `${capture_group_N}` or other forms in v1). |
| Substitution value | The RESOLVED CANONICAL NAME of the citation (`re.escape`d), NOT the raw captured alias. Citations in prose use short forms (`**Fowler**`); activation logs record by canonical name (`log-expert.py --name="Martin Fowler"`); the roster's `citation-aliases` field is the bridge. The captured form is used only as the resolver lookup key. |
| Substitution point | Inside `evaluate`, AFTER scanning the source file for citation matches AND AFTER resolving each citation to a canonical name. For each resolved citation, the predicate constructs the per-citation regex via `command_regex.replace("${captured}", re.escape(resolution.canonical_name))`. `re.escape` is mandatory — canonical names carry regex metacharacters (`.`, `&`, `-`, `'`). |
| Multiple substitution sites | `${captured}` may appear more than once; all occurrences are replaced with the same `re.escape`d canonical name. |
| No matches in source | If the source file produces zero citation matches, the predicate returns vacuous pass. |
| Missing `${captured}` token | If `command_regex` does not contain the substitution token, `validate_config` rejects at manifest load (`ConfigError(field_name="expected_log_command_match.command_regex", reason="must contain the substitution token '${captured}'…")`). A token-less template degrades the per-citation check to a fixed filter. |
| Absent capture group | If `citation_pattern` has no capture group, `validate_config` rejects (`ConfigError(field_name="citation_pattern", reason="must define exactly one capturing group")`). |
| Literal `$` in the command regex | If the command regex genuinely needs a literal `$` (rare — e.g. shell end-anchor), authors escape it as `\$`; `${captured}` substitution scans only for the exact 11-character token form `${captured}`. |

**Window semantics.** Unlike `tool-sequence` (which has an in-log anchor — the `after_tool` match — and walks `records[i+1:i+1+window]`), `citation-extraction`'s trigger is a file-write event with no corresponding record in the audit log. The predicate honours `within_next_n_calls` as an **upper safety cap** on session records searched, applied as a tail window: when the session has more than `within_next_n_calls` records, only the most recent `within_next_n_calls` records are searched; otherwise the entire session is searched. This pins the spec's "within N calls" language without inverting "next" into "first-N" for an anchor-less predicate.

### 4.8 `roster-validation`

```toml
[rules.predicate.config]
resolver_scripts_dir = "~/.claude/skills/gvm-design-system/scripts"
roster_root = "~/.claude/skills/gvm-design-system/references"
roster_globs = ["architecture/*.md", "domain/*.md", "stack/*.md"]
```

Walks the roster `.md` files under `roster_root` matching `roster_globs`, parses each via `_roster_parser.parse` (lazy-imported from `resolver_scripts_dir`), and asserts the resulting roster index passes structural validation (no ambiguous canonical names, no orphan citation-aliases, no malformed entries). Companion gate to `citation-extraction` — the lookup table the resolver depends on.

### 4.9 `session-presence`

```toml
[rules.predicate.config]
anchor_tool = "Write"                        # required: tool name that anchors the search
expected_tool = "Bash"                       # required: tool that must appear in the same session
anchor_arg_match = { path_regex = "..." }    # optional: anchor-tool args predicate
expected_command_match = { command_regex = "..." }  # optional: expected-tool args predicate
```

Asserts that within the current session, at least one `anchor_tool` invocation matching `anchor_arg_match` exists AND at least one `expected_tool` invocation matching `expected_command_match` exists. Unlike `tool-sequence`, this predicate has no ordering or call-window constraint — it is a presence check across the session as a whole.

### 4.10 `triage-bypass`

```toml
[rules.predicate.config]
finding_marker_regex = "\\[(Critical|Important)\\]"
disposition_marker_regex = "\\b(fix|defer|dismiss)\\b"
require_ask_user_question_between = true
# Optional refinements (P4-C08b):
arg_path_denylist = ["build/prompts/**", "specs/**"]  # arg-match denylist (ADR-PG-004)
path_denylist = ["build/prompts/**", "specs/**"]      # DEPRECATED alias of arg_path_denylist — set ONE, never both; normalised + warned at load
finding_marker_proximity_regex = "Severity:|File:Line"
proximity_window_chars = 200
```

<!-- HG7-EX-KEEP: schema-illustration regex values, not implementation —
keep the literal regex examples so authors can copy-paste a working
rule. -->

For shared rule 28 enforcement. When a file is written containing a `finding_marker_regex` match, the predicate asserts that between that write and any subsequent file write containing `disposition_marker_regex`, an `AskUserQuestion` tool call occurred.

**Config fields:**

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `finding_marker_regex` | string (regex) | yes | — | Matches finding markers in written content. Author SHOULD use bracket-anchored shape (`\\[(Critical\|Important)\\]`) to avoid matching the bare word `critical` in ordinary prose. |
| `disposition_marker_regex` | string (regex) | yes | — | Matches disposition tokens in written content. Author MUST use word-anchored form (`\\b(fix\|defer\|dismiss)\\b`); the unanchored alternation matches inside `prefix`, `fixing`, `unfixable`, etc. and produces false-positive fires on ordinary prose. The earlier draft of this section showed the unanchored form; that draft is superseded (P4-C08b). |
| `require_ask_user_question_between` | boolean | yes | — | When `true`, an intervening `AskUserQuestion` record between finding-write and disposition-write satisfies the predicate. |
| `arg_path_denylist` | list[string] (glob) | no | `[]` | Path globs (POSIX-form, relative to skill root) whose writes are EXCLUDED from finding-marker scanning. The triage-bypass contract enforces shared rule 28 on **review reports being acted on**, not on documentation that references findings as literal data. Writes to chunk prompts (`build/prompts/**`), specs (`specs/**`), or other process documentation legitimately contain severity tokens as documentation, not as findings staged for fix-or-defer. Excluding those paths is the structural fix; the alternative (matching `Severity:` adjacency) is a heuristic that the optional `finding_marker_proximity_regex` field provides as belt-and-braces. Both fields compose — a finding marker is counted only when (a) its containing write's path is NOT in `arg_path_denylist` AND (b) `finding_marker_proximity_regex` is unset OR a proximity match occurs within `proximity_window_chars` of the finding-marker match. Brooks single-concept-single-name: a "finding being acted on" is identified by the producing artefact's path, not by substring presence anywhere in the session. |
| `path_denylist` | list[string] (glob) | no | — | **DEPRECATED alias** of `arg_path_denylist` (ADR-PG-004). Honoured during the deprecation window: normalised to `arg_path_denylist` at manifest load with a stderr warning; supplying both is a `ConfigError` (`at-most-one-of`). New rules MUST use `arg_path_denylist`. |
| `finding_marker_proximity_regex` | string (regex) \| null | no | `null` | When set, tightens the finding-marker match: a finding is counted only when the proximity pattern matches within `proximity_window_chars` of the finding-marker match (either direction). The intent is to require structural review-report shape — e.g. a `Severity:` line or a `File:Line` pointer near the bracket-token. When `null` (default), no proximity constraint is applied; the `arg_path_denylist` alone governs scope. |
| `proximity_window_chars` | integer | no | `200` | Window (in characters) for the `finding_marker_proximity_regex` match. Only consulted when `finding_marker_proximity_regex` is non-null. |

**Refinement rationale (P4-C08b — Brooks + Fagan).** The original schema (`finding_marker_regex` + `disposition_marker_regex` + `require_ask_user_question_between`) treats every Write event as in-scope and matches by substring. Live dogfood (P7-C09 build + code-review-012 session, both 2026-05-25) observed two consecutive false-positive fires on chunk prompts and AskUserQuestion option labels that contain severity tokens as documentation. The structural fix is path-scoping (rule-29 single-source-of-truth: "in-scope for triage-bypass" = "this artefact is a review report being acted on", encoded by path); the optional proximity constraint is the secondary tightening. Both default to permissive so existing manifests (P4-C08 Slice G live rule) remain backward-compatible — authors opt in.

**Per-skill default recommendation (rule-authoring guidance).** Skill authors writing a fresh `triage-bypass` rule SHOULD set `arg_path_denylist = ["build/prompts/**", "specs/**"]` (the canonical key — ADR-PG-004; the deprecated `path_denylist` alias must not be used in new rules) and leave `finding_marker_proximity_regex` null unless the skill's review reports have a distinctive shape worth pinning. The framework's own Slice G manifest entry adopts this default — see `SKILL.rules.toml` after P4-C08b lands.

---

## 5. API Boundary Contracts

### 5.1 Manifest load API

The manifest loader is the `load` callable in `gvm_hooks/manifest.py`. It takes a skill path, loads and validates `SKILL.rules.toml`, and returns a `RuleManifest` value (the dataclass defined in `cross-cutting.md` §4.1). On any validation failure it raises `ManifestError`. Caller: `runtime.dispatch` stage 4.

### 5.2 Predicate module contract

Each predicate module under `gvm_hooks/predicates/` (and every `custom:<dotted.path>` module) exports two callables:

- `evaluate` — takes a `CanonicalEvent` and a config mapping; returns a `PredicateResult`. Pure function. MUST satisfy the AST lint defined in `runtime-substrate.md` ADR-RT-008 (the authoritative forbidden-symbol list — forbidden imports, attribute accesses, and call nodes). See ADR-RT-004 for the broader signature contract; ADR-RT-008 for the exact lint rules.
- `validate_config` — takes a config mapping; returns `None`. Raises `ConfigError` if the config is malformed. Called once per rule at manifest load.

Exact type annotations and the canonical function signature live in `gvm_hooks/predicates/_protocol.py`. Custom predicates are checked at load time via `inspect.signature` against that protocol (per ADR-RA-006 step 3).

### 5.3 Manifest example — full

```toml
schema_version = 1
description = "Activation-tracking rule for gvm-design-system skill"

[[rules]]
name = "experts-logged-after-shared-rules-read"
event = "Stop"
enforcement = "block"
on_error = "fail-closed"
description = "Every expert cited in a markdown file written this session must be log-expert.py'd"

  [rules.predicate]
  type = "citation-extraction"
    [rules.predicate.config]
    path_glob = "**/*.md"
    citation_pattern = "\\*\\*([A-Z][\\w. &'-]+)\\*\\*"
    allowed_expert_roster_path = "~/.claude/skills/gvm-design-system/references"
    resolver_scripts_dir = "~/.claude/skills/gvm-design-system/scripts"
    expected_log_command_match = { command_regex = "log-expert\\.py.*--name=${captured}" }
    within_next_n_calls = 50
```

---

## 6. Integration Points

| With | Direction | Contract |
|---|---|---|
| Author (human) | inbound (file editing) | TOML at skill root + optional custom predicate modules |
| `runtime-substrate.md` (load stage) | outbound | `RuleManifest` dataclass |
| `runtime-substrate.md` (predicate dispatch) | outbound | predicate module's `evaluate()` call |
| `observability.md` (audit-log query) | inbound (read) | predicate uses `audit.query` to look up prior records |

---

## 7. Error Handling & Edge Cases

| Scenario | Behaviour |
|---|---|
| Unknown predicate type string | Stage 4 BLOCK with "'predicate.type' is unknown predicate type '<x>'; registered types: [<sorted list of REGISTRY keys>]" (P4-C07b — the dynamic list reflects the live REGISTRY, including any `custom:<path>` entries once P5-C03 lands custom-predicate loading) |
| Predicate config field missing | Stage 4 BLOCK; `validate_config` reports field name |
| Predicate config field wrong type | Stage 4 BLOCK; report expected vs got |
| Custom predicate module imports forbidden symbol | Stage 4 BLOCK; AST lint reports file:line + symbol |
| Custom predicate signature mismatch | Stage 4 BLOCK; report expected vs got parameters |
| Empty manifest (zero `[[rules]]`) | Stage 4 BLOCK; suggest `SKILL.no-rules` marker if intentional |
| `schema_version` missing | Stage 4 BLOCK; explicit message |
| `schema_version` unsupported | Stage 4 BLOCK; lists supported versions |
| Glob pattern attempts traversal outside skill dir | Stage 4 BLOCK; reject `..` in path or path_glob |

---

## 8. Testing Strategy

| Concern | Tests |
|---|---|
| Manifest schema happy path | TC-GE-14-* |
| Schema validation: missing required field | TC-GE-15-* |
| Schema versioning: unknown version rejected | TC-GE-18-* |
| Each built-in predicate (config validation) | TC-GE-7-01..08 |
| Each built-in predicate (evaluation happy path) | TC-GE-7-01..08 |
| Custom predicate happy path | TC-GE-10-01 |
| Custom predicate signature mismatch | TC-GE-23-* |
| Path-glob expansion | TC-GE-22-* |
| SKILL.no-rules marker recognition | TC-GE-N6-* |
| Hand-edit reload (no generator path) | TC-GE-N6-* |

---

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-06-01 | **ADR-RA-014 added — `parallel-dispatch` first-fire-of-session exemption + project-local scope.** The session's first `PreToolUse:Agent` fire passes as `vacuous` (no `pass_kind` enum change) rather than warning on the structurally-unsatisfiable `cluster_size = 1`; the cluster is still asserted on later batch members. §4.5 prose updated. The ADR also records that `expect-parallel-agent-dispatch` is NOT globalised — rejected on two grounds (premise-not-universal; cwd-scope ≠ running-skill) — and stays in `gate-enforcement/SKILL.rules.toml`. Closes forward-notes §P41-C04. | `/gvm-tech-spec` session 2026-06-01, expert panel (Brooks conceptual integrity, Bass et al. detection trade-off, Keeling ASR, Fairbanks risk, Hunt & Thomas single-source). Grounded in the live audit log (414 Agent dispatches, 0 pass/warn/block — the rule is near-dormant; this is a correctness fix, not noise reduction) and ADR-RT-018:787 (`skill_id` is cwd-derived). |
| 2026-05-25 | **§4.10 `triage-bypass` schema extended (P4-C08b — predicate refinement).** Added optional `path_denylist: list[str]` (default `[]`), `finding_marker_proximity_regex: str \| null` (default `null`), `proximity_window_chars: int` (default `200`). Fixed the disposition example to show the word-anchored form `\\b(fix\|defer\|dismiss)\\b` (the unanchored form matches inside `prefix`, `fixing`, `unfixable` and produces false-positive fires on ordinary prose). Backward compatible — existing manifests behave unchanged when the new fields are absent. Consumes forward-notes `## Predicate refinement candidates (post-P7-C09 dogfood)` and `## Spec §4.10 example uses unanchored disposition regex (P4-C08-wire pass-2)` — both surfaced and triaged 2026-05-25. | Two consecutive live-dogfood false-positive fires (2026-05-25, on the P7-C09 build session and the code-review-012 session) confirmed the original substring-match-anywhere semantics over-fire on process documentation. Path-scoping is the Brooks structural fix; the proximity constraint is the Fagan belt-and-braces secondary check. Both default to permissive — authors opt in. |
| 2026-05-24 | **§4.3 `artefact-existence` fenced block extended to list `path_in_payload` as a third path form (P4-C03 Slice H).** Brings the spec into parity with the SCHEMA emitted by the predicate after P4-C03's Fowler Replace Algorithm upgrade. ADR-RA-013 drift detector caught the spec→code lag (`drift-extra-key-code: SCHEMA accepted_keys includes 'path_in_payload' but spec §4 fenced block does not`); spec edit is the canonical fix. HTML companion updated in the same commit. | Spec is the contract surface; SCHEMA derives from it (rule-authoring §4 → ADR-RT-015 PredicateSchema). When upgrading a predicate, the spec is the first deliverable, not an afterthought. |
| 2026-05-23 | **ADR-RA-012 added — `gvm-hooks predicates lint` symmetry invariant cross-check. ADR-RA-013 added — spec/code drift detector (`--drift` flag).** Both compose with runtime-substrate ADR-RT-015 (`PredicateSchema`). The symmetry lint backstops ADR-RT-015's by-construction guarantee; the drift detector closes the recursive-irony defect class (gate-enforcement project itself exhibited spec/code drift in P4-C01c pass-1). Ships in chunk P4-C01f. Consumes forward-note `## Recursive irony — spec/code drift in the dogfood project` (2026-05-23). | LLM judges, mechanical code enforces (`project_mechanical_refactor_pattern`). Schema-derivation prevents the symmetry-gap; the CI invariant check catches authors who bypass the schema; the drift detector keeps §4 and the code in lock-step. |
| 2026-05-14 | Initial draft | Defines manifest schema, 8 built-in predicates, custom-predicate contract, SKILL.no-rules marker |
