# Build Prompt: P4-C01f-f — HTML §4.7 mirror MD (HTML-MD resync)

## Chunk Summary

Closes the open Surfaced Requirement from P4-C01f-e: `specs/rule-authoring.html` §4.7 `citation-extraction` diverges from `specs/rule-authoring.md` §4.7 on three points:

1. HTML omits `resolver_scripts_dir` bare key (MD has it).
2. HTML escapes `${captured}` as `\$\{captured\}` (forbidden per the Interpolation contract in MD §4.7 lines 624-625 / HTML §4.7 prose).
3. HTML shows `within_next_n_calls = 10`; MD shows `50`.

Spec edit only — no code, no test changes. HTML is brought into byte-equivalence with MD §4.7 fenced block.

## Expert Panel

| Expert | Work | Role |
|---|---|---|
| Brooks | Conceptual integrity | Paired files must say the same thing |
| Fagan | Inspection | Cross-reference paired sources before approval |

## Git Strategy

Current branch.

## Dependencies

- P4-C01f-e (commit a3f82d1) — §4.7 MD edits.

## Deliverables

- `specs/rule-authoring.html` — §4.7 fenced TOML block resync to MD.

## TDD Approach

`TDD-1 exempted: pure HTML/MD pairing fix — no behavioural surface change; HTML is mirroring existing MD §4.7 content. The MD content IS the contract; the HTML edit is the mirror operation.`

Smoke: `python -m gvm_hooks predicates lint --drift` continues to exit 0 with `0 drift findings` (the detector reads MD only — the HTML edit must not regress MD).

`realistic-fixture-not-applicable: pure HTML resync; no test surface.`

## Review Criteria

- HTML §4.7 fenced TOML block byte-equivalent (modulo HTML-escaping of `<`/`>`/`&` only) to MD §4.7 fenced TOML block.
- No regression: drift detector still clean.
- Parallel-site sweep (rule 26): grep for any OTHER paired sections in the spec where HTML and MD have diverged. Note divergences found but only fix the §4.7 instance — others go to a follow-on resync chunk if material.
