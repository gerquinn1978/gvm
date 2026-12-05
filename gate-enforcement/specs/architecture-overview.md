# Architecture Overview — Gate Enforcement Framework

**Version:** 1.0 · **Date:** 2026-05-14

System-level synthesis across the four domain specs (`cross-cutting`, `runtime-substrate`, `rule-authoring`, `observability`). This document does not duplicate decisions — it indexes them, draws the container picture, captures cross-skill contracts (GE-28..31), and applies Brooks's conceptual-integrity lens.

---

## Expert Panel

| Expert | Work | Role in this document |
|---|---|---|
| Simon Brown | *Software Architecture for Developers*; C4 Model | Container diagram structure |
| Paul Clements | *Documenting Software Architectures* (2nd ed., 2010) | Architecture views; stakeholder concerns mapped to specs |
| Frederick Brooks | *The Mythical Man-Month*; *The Design of Design* | Conceptual integrity review (Phase 4 mandate) |
| Bass, Clements, Kazman | *Software Architecture in Practice* (4th ed., 2021) | Quality-attribute summary |
| George Fairbanks | *Just Enough Software Architecture* | Risk-proportional depth — confirms specs allocate effort where risk lives |

---

## 1. System Context (C4 Level 1)

The framework runs on a practitioner's machine alongside Claude Code. It has no network surface, no remote dependencies, and no shared multi-user state.

```
  ┌──────────────────────────────────────────────────────────────────────────────┐
  │  Practitioner's machine (macOS / Linux / Windows)                            │
  │                                                                              │
  │   ┌─────────────────┐         ┌──────────────────────────┐                   │
  │   │  Claude Code    │ ─hook─▶ │  gvm-hooks runtime       │                   │
  │   │  (LLM agent)    │ ◀exit── │  (Python 3.11+ stdlib)   │                   │
  │   └─────────────────┘         └──────────┬───────────────┘                   │
  │            ▲                             │                                   │
  │            │                             ▼                                   │
  │            │       ┌──────────────────────────────────────────────────────┐  │
  │            │       │  ~/.claude/gvm/                                      │  │
  │            │       │   ├── config.toml                                    │  │
  │            │       │   ├── registered-skills.json                         │  │
  │            │       │   ├── contract-registry.toml                         │  │
  │            │       │   ├── accept-stale-overrides.json                    │  │
  │            │       │   ├── baselines/<skill>-<session>.json               │  │
  │            │       │   ├── hook-audit.jsonl                               │  │
  │            │       │   └── hook-audit-*.jsonl.gz                          │  │
  │            │       └──────────────────────────────────────────────────────┘  │
  │            │                                                                 │
  │            │       ┌──────────────────────────────────────────────────────┐  │
  │            │       │  Skill folder                                        │  │
  │            └──auth─│   ├── SKILL.md                                       │  │
  │                    │   ├── SKILL.rules.toml                               │  │
  │                    │   ├── SKILL.no-rules                                 │  │
  │                    │   ├── predicates/  (custom)                          │  │
  │                    │   └── references/*.md                                │  │
  │                    └──────────────────────────────────────────────────────┘  │
  │                                                                              │
  │   ┌─────────────────┐                                                        │
  │   │  Practitioner   │ ──── gvm-hooks status / audit / drift                  │
  │   │  (CLI)          │                                                        │
  │   └─────────────────┘                                                        │
  └──────────────────────────────────────────────────────────────────────────────┘
```

**Actors:**
- **Claude Code** (LLM agent) — invokes the runtime via hook scripts; receives block/allow as exit code.
- **Practitioner** (CLI) — authors skill manifests; runs `gvm-hooks status / audit / drift` to inspect framework state.

**Not actors (out of scope):** other AI hosts (deferred per GE-N4); remote services; multi-user environments.

---

## 2. Container Diagram (C4 Level 2)

The framework is a single Python package distributed via PyPI, invoked as a subprocess per hook fire. There is no daemon, no service, no message bus — just files, the OS file system, and the Python interpreter.

| Container | Type | Responsibilities | Spec |
|---|---|---|---|
| `gvm-hooks` Python package | Subprocess (per hook fire) | Parse hook payload, load manifest, evaluate predicates, write audit, decide block/allow | `runtime-substrate.md` |
| `~/.claude/gvm/config.toml` | File | enabled_roots list | `runtime-substrate.md` ADR-RT-008b |
| `~/.claude/gvm/registered-skills.json` | File | Per-skill registration + manifest hash + seen-outside-roots set | `runtime-substrate.md` ADR-RT-009 |
| `~/.claude/gvm/contract-registry.toml` | File (hand-edited; flock-protected reads/writes) | Producer/consumer artefact contracts across pipeline skills | `cross-skill-contracts.md` ADR-CS-003 |
| `~/.claude/gvm/accept-stale-overrides.json` | File (flock-protected) | Single-use override markers consuming `tail-check-fail` for one consumer run | `cross-skill-contracts.md` ADR-CS-004 |
| `~/.claude/gvm/baselines/<skill>-<session>.json` | File (per-session, cleaned at Stop) | Baseline state (line counts, file hashes) for tail-check growth assertions | `cross-skill-contracts.md` ADR-CS-002b |
| `~/.claude/gvm/hook-audit.jsonl` | File (append-only) | One record per hook fire; rotated to `.jsonl.gz` at 100 MB | `observability.md` |
| `SKILL.rules.toml` / `SKILL.no-rules` | Per-skill file | Author's explicit opt-in/out and rule set | `rule-authoring.md` |
| Custom predicate modules | Per-skill Python modules | Author-supplied predicate logic | `rule-authoring.md` ADR-RA-006 |
| `gvm-hooks <subcommand>` CLI | Subprocess (operator-invoked) | `validate`, `status`, `audit`, `drift`, `init`, `opt-out`, `enable`, `repair-config`, `archives` | `observability.md` ADR-OB-004 |

Communication is via the file system (no IPC, no sockets). Atomicity guarantees come from `fcntl.flock` (audit + registry) and `O_EXCL` (new audit-file create after rotation).

---

## 3. Cross-Skill Contracts (GE-28..31)

Requirements GE-28..31 govern how the framework interacts with multiple skills authored by independent practitioners. Folded into this overview rather than its own spec because the surface is small (4 reqs).

### 3.1 Manifest discovery (GE-28)

The runtime resolves `skill_id` from the cwd by walking parents until it finds a directory containing one of: `SKILL.md`, `SKILL.rules.toml`, or `SKILL.no-rules`. The first such directory IS the skill folder; its name IS the `skill_id`. (Implementation: `gvm_hooks.cross_skill.discovery.resolve_skill(cwd)`.)

If no enclosing skill folder exists under any `enabled_roots` entry → BLOCK (ADR-RT-008b). The walk terminates at any `enabled_roots` entry boundary; it does not escape upward.

### 3.2 Skill ID uniqueness (GE-29)

Skill IDs are directory names. Two skills with the same name in different parent paths produce a registry collision at registration time. The registry (`registered-skills.json`) rejects the second registration with an explicit error naming both paths. The practitioner renames one folder.

### 3.3 Rule namespacing (GE-30)

Rule audit records carry `(skill_id, rule_name)` jointly. The display form is `<skill_id>/<rule_name>` (e.g., `gvm-design-system/experts-logged-after-shared-rules-read`). No global rule namespace; rule names need only be unique within their skill manifest.

### 3.4 Self-enforcement (GE-31)

The framework's own repository ships with `SKILL.rules.toml` declaring rules the framework holds itself to. The same runtime evaluates them. Dogfooding is explicit:

| Rule (planned) | Purpose |
|---|---|
| `every-predicate-has-validate-config` | content-shape against `src/gvm_hooks/predicates/*.py` checks for `def validate_config` |
| `every-public-function-has-type-hints` | content-shape regex over `src/gvm_hooks/**/*.py` for un-annotated `def` |
| `audit-writer-uses-flock` | content-shape against `src/gvm_hooks/audit/writer.py` requires `fcntl.flock` literal |
| `paired-md-html-specs` | paired-file rule across `specs/*.md` and `specs/*.html` |

The framework cannot test itself with rules that have not yet been built (chicken-and-egg). The build phase order (in `implementation-guide.md`) lands the runtime first, then turns it on its own manifests at the appropriate phase.

---

## 4. Key Cross-Cutting Decisions (summary)

Pulled from the four domain specs. Numbers reference the source ADR.

| Decision | Source ADR | Why it matters at system level |
|---|---|---|
| Python 3.11+ stdlib only on hot path | cross-cutting ADR-CC-001, GE-N3 | Determines the runtime's portability and predicate constraints |
| TOML for manifests, JSONL for audit | cross-cutting ADR-CC-002, ADR-CC-003 | Human-edit / machine-stream split is structural; chosen to make hand-editing safe |
| Platform-conditional stdlib locking (`fcntl.flock` / `msvcrt.locking`) | cross-cutting ADR-CC-004 | All three OSes supported via `_platform.py` dispatch |
| 8-stage dispatch pipeline | runtime-substrate ADR-RT-002 | Single named flow; every error has a stage |
| Explicit opt-in/opt-out (rules.toml OR no-rules marker) | runtime-substrate ADR-RT-008b | No silent allows on new/missing skills |
| Auto-registration on first manifest load | runtime-substrate ADR-RT-009 | Manifest deletion becomes BLOCK |
| One-record-per-rule-evaluation audit invariant | runtime-substrate ADR-RT-011 | Closes silent-allow paths in observability |
| Active surfacing via `status --exit-on-error` | runtime-substrate ADR-RT-012 | CI integration; framework state visible without inspection |
| 100 MB log rotation with async gzip | observability ADR-OB-005 | Latency-neutral, no operator burden |
| 8 named predicate types as floor (not ceiling) | rule-authoring ADR-RA-005, GE-7 | Built-ins for common patterns; `custom:<path>` for the rest |

---

## 5. Quality Attribute Summary

| Quality attribute | Target (from requirements) | How achieved | ADR(s) |
|---|---|---|---|
| Latency (per-call hooks: PreToolUse / PostToolUse) | ≤200ms p95 per hook fire (GE-N1) | stdlib-only hot path; lazy predicate import; sync rotation step is microseconds | ADR-CC-001, ADR-RT-001, ADR-OB-005 |
| Latency (consumer-block polling-wait, exception path) | ≤ `wait_timeout_ms + wait_extend_for_busy_producer_ms` (default 30s + 60s = 90s p95 ceiling); GE-N1 budget SUSPENDED for this branch only (DR5-C9). Surfaced separately because cross-skill enforcement correctness wins over single-fire latency. | bounded polling; first-run tolerance after deadline | cross-skill-contracts ADR-CS-004 |
| Latency (Stop fire — accumulates rule evals + tail-checks + summary write) | ≤2000ms p95 (separate budget from GE-N1's per-call ceiling; DR6-IM-C-09). Stop fires once per Claude Code session, not per tool call, so the higher ceiling is acceptable. | bounded N tail-checks + bounded summary read; iter_records uses tail-seek hint | observability ADR-OB-002, ADR-OB-004 |
| Determinism | identical input → identical output (GE-N2) | pure-functional predicate signature; AST lint forbids time/random/network | ADR-RT-004, ADR-RT-008 |
| Reliability — no silent failures | every silent path requires prior explicit user config (GE-4, ADR-RT-011) | one-record-per-rule-evaluation; SKILL.no-rules marker; first-seen warning; status exit code | ADR-RT-008b, ADR-RT-008c, ADR-RT-011, ADR-RT-012 |
| Audit integrity | concurrent atomicity + corruption detection (GE-N7..N9) | flock; verify_tail; fsync; rotation inside same flock | ADR-RT-006, ADR-RT-007, ADR-OB-005 |
| Modifiability — host portability | Claude-Code-specific symbols in one module (GE-N5) | grep-verifiable host_adapter/claude_code.py boundary | ADR-RT-003 |
| Testability | every component testable in isolation | DispatchPlan dataclass between stages; predicates are pure | ADR-RT-002, ADR-RT-004 |
| Authoring ergonomics | hand-edit in vim/code without a generator (GE-N6) | TOML; flat rule shape; init/opt-out CLI scaffolds | ADR-CC-002, ADR-RA-001, ADR-RA-002 |

---

## 6. Conceptual Integrity Review (Brooks)

Applying the Phase 4 checklist from `architecture-techniques.md`:

**1. Consistent vocabulary.** Across all four specs the same terms are used the same way:
- "skill" — a directory containing `SKILL.md` and one of (`SKILL.rules.toml` | `SKILL.no-rules`).
- "rule" — a named entry in a manifest.
- "predicate" — the callable logic a rule references.
- "manifest" — the `SKILL.rules.toml` file specifically (never `config`, never `policy`).
- "audit record" — one line in `hook-audit.jsonl`.
- "registry" — `registered-skills.json`.
- "enabled_roots" — the configured directory scope.

No drift detected.

**2. Consistent patterns.** Error handling follows the same shape everywhere: McConnell's "fail at startup" + Clean Code "no swallowed errors". Every error surface either exits 1 + writes audit + writes stderr, OR (for the audit-corruption case where audit is itself unavailable) exits 1 + writes stderr. There is no "best effort recovery" path anywhere — confirmed by ADR-RT-010.

**3. No contradictions.** Cross-spec checks:
- `cross-cutting.md` ADR-CC-002 says TOML manifest; `rule-authoring.md` ADR-RA-001 specifies the TOML schema. ✓
- `cross-cutting.md` ADR-CC-003 says JSONL audit; `observability.md` ADR-OB-001 specifies the JSONL record. ✓
- `runtime-substrate.md` ADR-RT-006 says lock+verify+write+fsync; `observability.md` ADR-OB-005 rotation step sits inside the same flock window. ✓
- `runtime-substrate.md` ADR-RT-009 registry includes seen_outside_roots; `runtime-substrate.md` ADR-RT-008c uses that field. ✓
- `runtime-substrate.md` ADR-RT-011 outcomes match `observability.md` ADR-OB-001 `outcome` enum. ✓

**4. Unified mental model.** Someone reading this overview can predict each domain spec's structure:
- `cross-cutting.md` = stack + project layout + cross-cutting ADRs.
- `runtime-substrate.md` = dispatch pipeline + audit writer + registry + fail-fast discipline.
- `rule-authoring.md` = manifest schema + predicate library.
- `observability.md` = audit format + query + drift + CLI.

The mental model: **the framework is a stateless Python script invoked per hook fire, reading explicit per-skill manifests, producing an explicit per-fire audit record, and exposing operator-facing CLI affordances.** Each domain spec materialises one face of that single image.

**5. Proportional complexity.** Fairbanks's risk lens applied:
- Runtime substrate is the deepest spec (12 ADRs, 8-stage pipeline, registry, fail-fast discipline). Justified: this is where concurrency, fail-closed semantics, and silent-failure avoidance live.
- Observability is medium-depth (5 ADRs). Justified: schema versioning + drift heuristics + rotation are real concerns; CLI surface is wide but each subcommand is shallow.
- Rule-authoring is moderate (8 ADRs). Justified: hand-edit surface needs care, but TOML carries most of the work.
- Cross-cutting is the smallest (8 ADRs, mostly stack choices). Justified: most cross-cutting work is "use stdlib, document conventions."

No domain is hand-waved; no domain is over-engineered.

---

## 7. Quality Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation | Spec reference |
|---|---|---|---|---|
| Advisory locks degrade silently on network-mounted home (NFS on POSIX, SMB on Windows) | Low (most practitioners are local) | High (audit corruption possible) | Framework refuses to start if `~/.claude` is detected as a network mount (planned v1 check) | cross-cutting.md ADR-CC-004 |
| Background gzip process orphaned | Low | Low (operator finds uncompressed archive) | Archives remain readable as plain JSONL; CLI lists them either way | observability.md ADR-OB-005 |
| Manifest hash drift not detected | Low | Medium (rule changes go unaudited) | Registry tracks `last_seen_hash`; could add hash-mismatch audit event in v2 | runtime-substrate.md ADR-RT-009 |
| Predicate authors find AST lint too restrictive | Medium | Medium (custom-predicate adoption drops) | Document the forbidden list; provide an audit-log-query helper that doesn't require time/network imports | runtime-substrate.md ADR-RT-008 |
| Practitioner runs Claude Code outside `enabled_roots` and assumes coverage | Medium | High (framework silently uncovers them) | First-seen stderr warning + `status` surface | runtime-substrate.md ADR-RT-008c |
| `~/.claude/gvm/config.toml` itself corrupt | Low | High (framework refuses every hook) | Same fail-loud posture; `repair-config` CLI | runtime-substrate.md ADR-RT-008b, ADR-RT-008c |

---

## 8. Domain Spec Index

| Spec | Reqs covered | Length | Read first if... |
|---|---|---|---|
| `cross-cutting.md` | GE-N1, GE-N2, GE-N3, GE-N5, GE-N6, GE-N7, GE-N8, GE-N9 | 8 ADRs | You're setting up the project or making stack decisions |
| `runtime-substrate.md` | GE-1..GE-13, GE-4, GE-5, GE-N5 | 15 ADRs (incl. 008b, 008c) | You're implementing the runtime, registry, or audit writer |
| `rule-authoring.md` | GE-7..GE-10, GE-14..GE-23 | 11 ADRs (RA-001..008 + RA-009/009b/010/011) | You're a skill author or extending the predicate library |
| `cross-skill-contracts.md` | GE-28..GE-31 | 6 ADRs (CS-001..CS-006) | You're declaring tail-checks or wiring producer/consumer contracts |
| `observability.md` | GE-11, GE-12, GE-24..GE-27, GE-N7..N9 | 5 ADRs | You're consuming the audit log or wiring CI |

Total: 45 ADRs across 5 domain specs covering 45 requirements (was 36 ADRs / 40 reqs in the original draft — counts updated after R1/R2/R3 fix rounds added Domain 2 ADRs RA-009/009b/010/011, GE-32/N10/N11/N12/27a, and the new cross-skill-contracts.md with 6 ADRs CS-001..CS-006).

---

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-05-14 | Initial draft | Synthesises domain specs; captures cross-skill contracts; conceptual integrity confirmed |
