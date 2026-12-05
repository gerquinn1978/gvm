# Build Prompt: Slice B live rule — citation-extraction dogfood (GE-7 2/8)

## Chunk Summary

Author the Slice B live rule into `./SKILL.rules.toml` (the gate-enforcement dogfood manifest) and verify it fires `active` (non-vacuous) without false-failing. The citation-extraction predicate (P4-C07) is already built and tested; this is rule-authoring + live dogfood, not a TDD code chunk.

**Slice B rule intent (impl-guide §2.2 row B):** every cited expert in a session output produces a corresponding `log-expert.py --name=<expert>` Bash call. Refines GE-1 activation rule; advances GE-7 to 2/8.

## Why this is NOT a normal TDD chunk

The code (predicate `src/gvm_hooks/predicates/citation_extraction.py`, 23 tests) exists and passes. The deliverable is:
1. A `[[rules]]` block appended to `./SKILL.rules.toml`.
2. `gvm-hooks validate .` exits 0 (manifest still parses + schema-validates).
3. Live verification: the rule fires `pass_kind="active"` on a real expert-citation document with the matching `log-expert.py` call present, and `pass_kind="vacuous"` (not `passed=False`) on ordinary writes.

## THE design tension to resolve (load-bearing)

The predicate fails (`passed=False`) on the FIRST captured citation that does not resolve against the roster (`citation_extraction.py:258`). The naive pattern `\*\*([A-Z][\w. &'-]+)\*\*` captures EVERY bold-capitalised phrase — `**Note:**`, `**Important**`, `**Status:**` — none of which resolve against the expert roster. On any document containing such bold text, the rule would false-fail.

**Resolution:** scope `citation_pattern` to the GVM expert-panel citation form, where a bold expert name is immediately followed by an italic work title:

```
\*\*([A-Z][\w. &'-]+)\*\*\s*\(\*
```

This matches `**Brooks** (*The Mythical Man-Month*)` but NOT standalone `**Note:**`. The expert-panel table (shared rule 17) is the canonical citation site; bold-followed-by-`(*italic*` is a reliable expert-citation signal. Verify against an actual review HTML / spec expert-panel block before committing.

**Residual risk to check during dogfood:** even within the panel form, a name might not resolve (typo, expert not in roster). Per warn-mode + on_error=continue, a `passed=False` records a `warn` audit record without blocking — acceptable for first dogfood. Promotion to block requires zero false-fails over a real session window.

## Anchor event + source scoping

- **Event:** `Stop` (consistent with the activation-logging sibling rule `log-expert-after-expert-reference-read`; the citation→log correspondence is a session-end property, and Stop lets the predicate scan the session's written outputs).
  - ALTERNATIVELY `PostToolUse:Write` with `path_in_payload = "tool_input.file_path"` scoped by a path_glob to citation-bearing outputs (review/spec HTML+md). Decide during authoring — Stop is simpler if the predicate's source-path resolution supports a glob at Stop; check `_resolve_source_paths`.
- **Source path form:** one of `path` / `path_glob` / `path_in_payload` (exactly one — CrossAxis "path-form"). For a Stop-anchored rule, `path_glob` over the documents that legitimately carry expert panels (e.g. `code-review/*.html`, `specs/*.md`) is the candidate. Confirm `_resolve_source_paths` glob semantics at Stop.

## Required config keys (from SCHEMA, citation_extraction.py:80-95)

| Key | Value for this rule |
|---|---|
| `citation_pattern` | `\*\*([A-Z][\w. &'-]+)\*\*\s*\(\*` (exactly ONE capture group — schema enforces) |
| `allowed_expert_roster_path` | installed roster root: `~/.claude/skills/gvm-design-system/references` (expanduser supported — line 213) |
| `resolver_scripts_dir` | installed scripts: `~/.claude/skills/gvm-design-system/scripts` |
| `expected_log_command_match` | `{ command_regex = "log-expert\\.py.*--name=${captured}" }` — `${captured}` is substituted with `re.escape(captured)` before compile (R13 M-9) |
| `within_next_n_calls` | 30 (match the sibling activation rule's window) |

Path-form: pick ONE of `path` / `path_glob` / `path_in_payload`.

## Warn-mode framing (match sibling rules)

```
enforcement   = "warn"          # first dogfood pass; observe, do not block
on_error      = "continue"      # resolver import / regex failures don't deadlock
failure_mode  = "silent-skip"   # shared rule 1 family — activation logging
```

Promotion to block: only after ≥1 real session produces `pass_kind="active"` (a genuine expert citation + matching log-expert call within window) AND zero false-fails from non-resolving captures.

## Deliverables

1. `./SKILL.rules.toml` — appended `[[rules]]` block `cited-expert-must-be-logged` with a full header comment block matching the style of the existing rules (motivation, anchor rationale, window justification, enforcement/on_error/failure_mode rationale, promotion criteria).
2. Verification: `python -m gvm_hooks validate .` exits 0.
3. Live-fire check: construct a fixture document with a real expert-panel citation (`**Brooks** (*...*)`) + a matching `log-expert.py --name=Brooks` audit record, drive the predicate (or a dispatch smoke), and confirm `pass_kind="active"`, `passed=True`. Then a negative-control: a document with `**Note:**` bold text confirms NO false-fail (vacuous, because the `(*` lookahead isn't satisfied).
4. Update the impl-guide Slice B row status to reflect the live rule shipped.

## Expert Panel (for self-review)

| Expert | Work | Role |
|---|---|---|
| Brooks | *MMM* | Conceptual integrity — rule name + comment style consistent with the 7 sibling rules in the manifest |
| McConnell | *Code Complete* | The citation_pattern scoping decision is a defensive-boundary choice — the `(*` lookahead is the guard against false-fail on non-expert bold |
| Fagan | inspection | Negative-control verification (non-expert bold ≠ failure) is the exit criterion |
| Hunt & Thomas | DRY | roster path + scripts dir are the canonical installed locations; don't fork |

## Review Criteria (self-review loop)

- Citation pattern has exactly ONE capture group (schema rejects 0 or 2+).
- `${captured}` token present in `command_regex` (predicate requires it).
- Exactly one path-form key set (CrossAxis enforces).
- Window (30) justified in the comment.
- Negative-control documented: non-expert bold text does NOT false-fail.
- warn/continue/silent-skip framing matches the sibling activation rule.
- Promotion criteria explicit (active pass + zero false-fail).
