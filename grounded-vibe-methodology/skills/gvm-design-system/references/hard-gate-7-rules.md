# Hard Gate 7 — Code-in-Spec Rules (Single-Source Contract)

This file is the canonical source of the Hard Gate 7 contract per shared rule 29. Both `/gvm-tech-spec` (producer, enforces on write) and `/gvm-design-review` Panel C Pass 3 (consumer, flags on read) load this file at session start and reference its IDs (`HG7-CAT-1` … `HG7-CAT-6`, `HG7-EX-KEEP`, `HG7-EX-LEGACY`, `HG7-MIGRATION`, `HG7-REFIRE`). Neither skill restates the rule text locally — they cite by ID and quote excerpts only for reader convenience.

**Rule name.** SPECS DESCRIBE DECISIONS AND CONTRACTS, NOT IMPLEMENTATIONS.

**Rationale.** Empirical evidence from 5 dual-review rounds of the gate-enforcement framework spec phase: every critical defect across rounds R3–R5 was executable code embedded in markdown that compiled cleanly but didn't do what its prose claimed — a regex with a literal-pipe escape, a string-normaliser that stripped its own separator, a predicate referencing a non-existent dataclass field, an enum count that drifted across four specs. Markdown has no compiler. Putting code in markdown traps the author into having to be perfect without the toolchain. Expert vote (Fairbanks, Brooks, McConnell, Fowler, Hunt & Thomas, Bass & Kazman, Keeling): unanimous.

## Forbidden in spec markdown

- **HG7-CAT-1 — Language-level data-shape definitions.** Any Python `@dataclass` block (full or partial), Pydantic `BaseModel`, Zod schema, TypeScript interface with method signatures, Go struct definition, or other language-level data-shape definition. Replace with a markdown field table: `Field | Type | Required | Description`. The actual definition lives in code.
- **HG7-CAT-2 — Verbatim regex literals.** A literal opening `r"` / `r'` / `re.compile(` / a `/…/` JS regex literal form, OR a fenced or inline-backtick string of ≥3 characters where ≥50% of **non-whitespace** characters are regex metacharacters from the enumerated list: `\s`, `\S`, `\b`, `\B`, `\d`, `\D`, `\w`, `\W`, character classes `[...]`, alternation `|` inside a regex string, named groups `(?P<...>)`, lookarounds `(?=...)` / `(?!...)`. Markdown table pipes, prose alternation in natural-language ("A or B"), and prose enumeration of metacharacter names do NOT fire. Describe the matching semantics in prose ("matches sentences of the form: after-reading X, log expert Y"). The regex lives in code + has unit tests.
- **HG7-CAT-3 — Algorithm bodies > 5 lines.** Any fenced code block whose language tag is an executable language (`python`, `py`, `ts`, `tsx`, `js`, `jsx`, `go`, `rust`, `rs`, `java`, `sql`, `sh`, `bash`) OR is empty-tagged with **≥50% of body lines containing one of** `=`, `def`, `function`, `func`, `{`, `;`, AND has more than 5 body lines. Markdown table blocks (` ```md ` containing `|`-separated rows), ASCII-diagram blocks, plaintext blocks, and the spec's own format-example blocks are NOT flagged regardless of length. Describe the algorithm in numbered steps; reference the code module that owns the implementation.
- **HG7-CAT-4 — Magic-number constant assignments.** Any fenced or inline-backtick occurrence of `<NAME> = <value>` where `<NAME>` is SCREAMING_SNAKE_CASE and `<value>` is a literal (hex `0x[0-9A-Fa-f]+`, decimal-with-units `\d+(\.\d+)?(ms|s|m|h|MB|KB|GB|B)`, or a quoted string). Bare-name references (`` `LOCK_POLL_DEADLINE_SEC` ``) and prose threshold descriptions (`` `p95 ≤ 200ms` ``, `` `SLA 24h` ``) do NOT fire — those are Allowed-list module references and quality-attribute scenarios. State the decision in prose; the named constant lives in the relevant code module.
- **HG7-CAT-5 — Function signatures with body.** Any function or method signature with parameter type annotations OR default values, AND a body (defined as **≥1 non-pass, non-docstring statement after the signature line**). A bare signature with `pass` or a docstring-only body does not fire — those are contract illustrations. Describe the function's contract: inputs, outputs, raises. The signature + body lives in code.
- **HG7-CAT-6 — Realistic-fixture JSON/YAML.** Any `\`\`\`json` or `\`\`\`yaml` block longer than 15 body lines (body lines exclude opening and closing fences), OR containing realistic values. **Placeholder canon:** a value is a placeholder iff (a) it matches `<[^>]+>` (angle-bracket form) OR (b) it is a quoted string whose content matches `placeholder`, `example`, `sample`, `foo`, `bar`, `baz`, `tagN`, `valueN`, or `[a-z]+\d+`. Realistic values that fire HG7-CAT-6: UUIDs (`xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`), real-shaped emails (`[^@]+@[^.]+\.[^.]+`), ISO timestamps not matching the placeholder canon (e.g. `2024-01-15T10:00:00Z` fires; `<ISO-8601>` does not; `YYYY-MM-DDTHH:MM:SSZ` is a format-string placeholder and does not fire), populated arrays of 3+ items whose values are non-placeholders. A 3-item placeholder array like `["<tag1>","<tag2>","<tag3>"]` or `["tag1","tag2","tag3"]` is permitted.

## Allowed in spec markdown

- Decisions and their rationale (ADR Context / Options / Decision / Consequences).
- Sequences and contracts in numbered prose ("8-step audit-write: open → lock → verify_tail → write → fsync → unlock → close → emit").
- Schemas as markdown field tables (`Field | Type | Required | Description`).
- Trade-offs and quality-attribute scenarios with named thresholds described in prose ("p95 ≤ 200ms carved out for cross-skill polling-wait").
- Module names, file paths, CLI subcommand names ("`contracts.py` exposes `load()` returning a `ContractRegistry`").
- Function or method names with one-line input → output → raises descriptions ("`load(path) → ContractRegistry, raises ContractError`").
- One-line code references ("normalisation algorithm: see `<package>/text.py:normalise_section_name`").

## Exemption mechanisms

- **HG7-EX-KEEP — Keep marker.** A literal in-spec HTML-comment marker exempts a specific block. Two placement forms:
  - For a fenced block: `<!-- Hard-Gate-7-keep: <rationale> -->` on the line immediately above the opening fence.
  - For an inline-backtick hit: `<!-- Hard-Gate-7-keep:hit-id=<sha1(hit_text)[:8]>: <rationale> -->` immediately preceding the offending token.
  - For hits nested inside a Kept fenced block: the outer marker exempts the entire block contents — no inner marker needed.
  - One marker per hit (or one outer marker for one fenced block). An exemption without non-empty rationale is treated as no exemption (Fagan: silent skips are not skips).

- **HG7-EX-LEGACY — Legacy-acknowledgement Changelog row.** A Changelog row on the spec acknowledging it pre-dates Hard Gate 7, of the form `<ISO date> — Hard Gate 7 acknowledged as legacy; baseline blob = <hash>; existing blocks exempt; new blocks subject to gate`. The acknowledgement exempts blocks present at the baseline hash; blocks added or modified since the baseline fire normally per the Migration diff rule (HG7-MIGRATION).

## Producer side (write-time, /gvm-tech-spec Hard Gate 7)

**HG7-REFUSAL — write-time refusal.** Immediately before the AskUserQuestion approval for each spec (Phase 2 cross-cutting, every Phase 3 domain spec), AND at end of Phase 6 and Phase 6b for any spec edited in those phases, the skill scans the spec markdown for all six HG7-CAT-N categories using the pattern-based detectors above. For each hit the skill prompts via AskUserQuestion with three branches:

- **"Extract"** (default) — remove the block, insert a one-line reference + contract-level replacement (field table for HG7-CAT-1, prose for HG7-CAT-2/3/5, decision-prose for HG7-CAT-4, field table + ≤15-line shape JSON for HG7-CAT-6).
- **"Keep — contract: `<rationale>`"** — record an HG7-EX-KEEP marker.
- **"Abort spec write"** — spec not approved; control returns to the practitioner with the hit list as a Phase-{N} TODO. The gate does NOT retry indefinitely (one prompt per hit per phase invocation). Dismissing the prompt without choosing is treated as Abort (no silent acceptance).

Refusal: the gate refuses the spec approval if any hit has neither been extracted, carries the literal HG7-EX-KEEP marker, nor falls under HG7-EX-LEGACY.

**HG7-REFIRE — Re-fire on Phase 6 / 6b edits.** When Phase 6 or Phase 6b edits any previously-approved spec, Hard Gate 7 re-fires on that spec. Scope depends on HG7-EX-LEGACY state:
- *No legacy-acknowledgement row present:* Re-fire scans the whole spec.
- *Legacy-acknowledgement row present:* Re-fire scans only blocks added or modified since the acknowledged baseline (HG7-MIGRATION diff rule).

**HG7-MIGRATION — First encounter on a pre-Hard-Gate-7 spec.** When the gate re-fires on a spec that (a) has no HG7-EX-KEEP markers anywhere AND (b) carries no HG7-EX-LEGACY Changelog row, the skill presents all hits as a batched AskUserQuestion: "This spec pre-dates Hard Gate 7. {N} blocks match. Resolve in one pass?" Three options:
- **"Extract all"** — extract every hit.
- **"Mark all as Keep (per-block rationale)"** — for each hit, prompt for a per-block rationale (one rationale spanning N blocks of different categories is rejected). Each accepted rationale produces an HG7-EX-KEEP marker.
- **"Acknowledge as legacy"** — record the HG7-EX-LEGACY Changelog row with the spec's current git blob hash (or equivalent content hash if git is unavailable). **Migration diff rule:** a block fires the gate iff its normalised text (whitespace-collapsed, fences-included) is not present in the acknowledged baseline. Moved-unchanged blocks remain exempt; modified or added blocks fire normally.

## Consumer side (read-time, /gvm-design-review Panel C Pass 3)

**HG7-READ — over-specification scan.** Pass 3 scans each spec for all six HG7-CAT-N categories using the same detectors as the producer side. Severity per round:

- **R1 (liberal):** every hit is `[BORDERLINE]` — passed through the borderline filter in synthesis.
- **R2+ (strict):** a hit fires as **Important** only when **observable drift** is present:
  - *Post-build phases (code module exists):* embedded constant value differs from the code value; dataclass/Pydantic/Zod field is absent in the named module; regex doesn't match its prose description.
  - *Pre-build phases (no code module yet):* intra-spec contradiction only — a constant referenced with two different values across specs, or prose contract directly contradicting the embedded block in the same spec.

  Pure presence without drift stays `[BORDERLINE]` in R2+ regardless of phase — the write-side gate already refused on write; read-side promotion requires consumer-FAIL evidence per the Criteria-by-Round strict rule.

**HG7-READ-EXEMPT — Producer-side exemption awareness.** Pass 3 mirrors both exemption mechanisms at read time:
- When a hit is preceded by a properly-formatted HG7-EX-KEEP marker with non-empty rationale, demote the hit to `[BORDERLINE]` and surface the rationale to the reviewer for challenge.
- When the spec's Changelog carries an HG7-EX-LEGACY row, demote any hit on a block whose normalised text matches the acknowledged baseline blob per HG7-MIGRATION. Blocks added or modified since acknowledgement fire normally.

If neither exemption applies, the hit fires per the severity rules above.

## Naming clarifications

- This is Hard Gate 7 of `/gvm-tech-spec` — the code-in-spec gate. The code-in-spec read-side mirror is `/gvm-design-review` Panel C Pass 3 (HG7-READ).
- The unrelated `/gvm-build` Hard Gate 7 is the **wiring-matrix** read-side mirror, a different skill's gate enforcing the matrix from `/gvm-tech-spec` Hard Gate 6.
