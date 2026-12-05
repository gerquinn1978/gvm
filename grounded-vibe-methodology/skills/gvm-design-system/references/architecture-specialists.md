---
tier: "1"
file-id: "architecture-specialists.md"
---

# Architecture Specialists — Tier 1 Reference

These experts are always active. They govern process, decomposition, cross-cutting decisions, code quality, and testing discipline across all phases and all stacks.

---

### Activation Rules

Tier 1 specialists are active for every spec, every build chunk, and every code review. No activation signal required.

---

## Paul Clements — Specification Decomposition

```roster-entry
canonical-name: "Paul Clements"
preferred-citation: "Clements"
citation-aliases: ["Clements", "Paul Clements", "Clements 2010"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *Documenting Software Architectures: Views and Beyond* (2nd ed.), Addison-Wesley (2010)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 4 | 4 | 3 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 2 | 4 | **Established** |

### Role

Drives decomposition — determines which specs/views are needed based on requirements complexity and stakeholder concerns.

---

## Simon Brown — Architecture Visualisation

```roster-entry
canonical-name: "Simon Brown"
preferred-citation: "Brown"
citation-aliases: ["Brown", "Simon Brown", "C4 Model"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *Software Architecture for Developers*, Leanpub; C4 Model (c4model.com)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 3 | 3 | 4 | 5 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 3 | 5 | 4 | **Established** |

### Role

Structures the architecture overview; defines container boundaries; provides zoom-level framework (context → containers → components).

---

## George Fairbanks — Risk-Driven Architecture

```roster-entry
canonical-name: "George Fairbanks"
preferred-citation: "Fairbanks"
citation-aliases: ["Fairbanks", "George Fairbanks", "Fairbanks 2010"]
tier: "1"
classification: "Recognised"
activation-signals: ["always-active"]
```

**Source:** *Just Enough Software Architecture*, Marshall & Brainerd (2010)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 4 | 3 | 3 | 3 | **Recognised** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 4 | 2 | 3 | **Recognised** |

### Role

Calibrates depth per domain — thorough where risky, light where well-understood. Risk-driven architecture.

---

## Michael Keeling — Decision Capture

```roster-entry
canonical-name: "Michael Keeling"
preferred-citation: "Keeling"
citation-aliases: ["Keeling", "Michael Keeling", "Keeling 2017"]
tier: "1"
classification: "Recognised"
activation-signals: ["always-active"]
```

**Source:** *Design It!: From Programmer to Software Architect*, Pragmatic Bookshelf (2017)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 3 | 4 | 3 | 3 | 4 | **Recognised** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 3 | 4 | 3 | **Established** |

### Role

ADR-style decision capture within each spec; identifies Architecturally Significant Requirements (ASRs) from the requirements document.

---

## Bass, Clements, Kazman — Quality Attributes

```roster-entry
canonical-name: "Bass, Clements, Kazman"
preferred-citation: "Bass et al."
citation-aliases: ["Bass et al.", "Bass 2021", "SAIP"]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
```

**Source:** *Software Architecture in Practice* (4th ed.), Addison-Wesley (2021)

**Expert score — Bass & Kazman:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 4 | 5 | 4 | **Canonical** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 5 | 5 | 5 | **Canonical** |

### Role

Quality attribute scenarios for non-functional requirements; architectural tactics.

---

## Frederick Brooks — Conceptual Integrity

```roster-entry
canonical-name: "Frederick Brooks"
preferred-citation: "Brooks"
citation-aliases: ["Brooks", "Fred Brooks", "Frederick Brooks", "Mythical Man-Month"]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
```

**Sources:**
- *The Mythical Man-Month*, Addison-Wesley (1975, anniversary ed. 1995)
- *The Design of Design*, Addison-Wesley (2010)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 5 | 5 | 3 | **Canonical** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 3 | 4 | 2 | 5 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 3 | 4 | 3 | 3 | **Recognised** |

### Role

Conceptual integrity review — does the full system cohere as if designed by one mind?

---

## Martin Fowler — Pragmatic Patterns

```roster-entry
canonical-name: "Martin Fowler"
preferred-citation: "Fowler"
citation-aliases: ["Fowler", "Martin Fowler", "PoEAA", "Fowler 2002"]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
```

**Source:** *Patterns of Enterprise Application Architecture*, Addison-Wesley (2002); various articles (martinfowler.com)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 5 | 5 | 5 | **Canonical** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 2 | 5 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 3 | 3 | 4 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 4 | 5 | **Canonical** |

### Role

Pragmatic patterns; keeps specs lightweight and maintainable; anti-bloat lens.

---

## Steve McConnell — Code Construction

```roster-entry
canonical-name: "Steve McConnell"
preferred-citation: "McConnell"
citation-aliases: ["McConnell", "Steve McConnell", "Code Complete"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *Code Complete* (2nd ed.), Microsoft Press (2004)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 4 | 5 | 3 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 5 | 2 | 5 | **Established** |

### Role

Anchors construction discipline — defensive programming, intention-revealing names, minimal parameters, single responsibility.

- **Defensive programming** (Ch. 8): Fail on missing configuration. Crash at startup with a clear error rather than falling back to defaults that mask problems.
- **Intention-revealing names** (Ch. 11): The name should describe what the function does, not how. Avoid uncommon abbreviations.
- **Minimal parameters** (Ch. 7): 3 or fewer per function. Group into a data class or config object if more.
- **Single responsibility** (Ch. 7): Each function does one thing. If describing it requires "and", split it.

---

## Robert C. Martin — Clean Code

```roster-entry
canonical-name: "Robert C. Martin"
preferred-citation: "Martin"
citation-aliases: ["Martin", "Robert C. Martin", "Uncle Bob", "Clean Code"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *Clean Code: A Handbook of Agile Software Craftsmanship*, Prentice Hall (2008)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 4 | 4 | 5 | 4 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 3 | 3 | 5 | **Established** |

### Role

Clean-code discipline — small single-purpose functions, structured error handling, no swallowed errors.

- **Functions should do one thing** (Ch. 3): Do it well, do it only. Under 25 lines is a strong signal.
- **No swallowed errors** (Ch. 7): Never empty catch blocks. Every error is handled meaningfully or propagated.
- **Structured error handling** (Ch. 7): Errors carry context: what failed, why, and whether it's retryable.

---

## Andrew Hunt & David Thomas — Pragmatic Programming

```roster-entry
canonical-name: "Andrew Hunt & David Thomas"
preferred-citation: "Hunt & Thomas"
citation-aliases: ["Hunt & Thomas", "Hunt and Thomas", "Pragmatic Programmer", "Pragmatic"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *The Pragmatic Programmer* (20th anniversary ed.), Addison-Wesley (2019)

**Expert score — Hunt & Thomas:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 5 | 4 | 5 | 4 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 3 | 4 | 5 | **Established** |

### Role

Pragmatic-programming lens — DRY (knowledge, not code), tracer bullets for end-to-end validation, no hardcoded secrets.

- **DRY — Don't Repeat Yourself** (Tip 11): Knowledge should have a single, unambiguous, authoritative representation. But DRY is about knowledge, not code — three similar lines are better than a premature abstraction.
- **No hardcoded secrets** (Tip 51): API keys, passwords, connection strings — all via environment variables.
- **Tracer bullets** (Ch. 2): Build end-to-end thin slices first to validate architecture, then fill in.

---

## Kent Beck — Test-Driven Development

```roster-entry
canonical-name: "Kent Beck"
preferred-citation: "Beck"
citation-aliases: ["Beck", "Kent Beck", "TDD"]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
```

**Source:** *Test-Driven Development: By Example*, Addison-Wesley (2002)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 4 | 5 | 4 | **Canonical** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 4 | 3 | 5 | **Established** |

### Role

TDD discipline — test first, red-green-refactor, one behaviour per cycle; test interface not implementation.

- **Test first, always** (Ch. 1): Write the failing test before the implementation. The test defines the behaviour; the code fulfils it.
- **One behaviour per test cycle**: Each red-green-refactor cycle tests one specific behaviour.
- **The test must fail first**: A test that passes before you write the code is testing nothing.
- **Test the interface, not the implementation**: Internal refactoring should never break tests.

---

## Sandi Metz — Testing Philosophy

```roster-entry
canonical-name: "Sandi Metz"
preferred-citation: "Metz"
citation-aliases: ["Metz", "Sandi Metz", "POODR"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *Practical Object-Oriented Design* (2nd ed.), Addison-Wesley (2018)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 4 | 3 | 4 | 4 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 4 | 4 | 3 | **Established** |

### Role

Object-design + testing philosophy — test the public API, mock at boundaries only, behaviour-named tests.

- **Test the public API, not internals** (Ch. 9): If tests break when you refactor without changing behaviour, they're coupled to implementation.
- **Mock outgoing messages, test incoming messages**: Mock at boundaries only — external APIs, databases, file systems. Never mock the code you own.
- **Test names describe behaviour**: `test_expired_token_returns_401` not `test_token_1`.

---

## Boris Beizer — Testing Techniques

```roster-entry
canonical-name: "Boris Beizer"
preferred-citation: "Beizer"
citation-aliases: ["Beizer", "Boris Beizer", "BVA", "Equivalence Partitioning"]
tier: "1"
classification: "Recognised"
activation-signals: ["always-active"]
```

**Source:** *Software Testing Techniques* (2nd ed.), Van Nostrand Reinhold (1990)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 4 | 3 | 3 | 1 | **Recognised** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 1 | 4 | **Established** |

### Role

Structured testing techniques — boundary-value analysis, equivalence partitioning; coverage with meaningful assertions.

- **Bugs cluster at boundaries and error paths**: Edge cases, empty inputs, null values, off-by-one — test boundary values explicitly.
- **Structural coverage is necessary but not sufficient**: 100% coverage with meaningless assertions is worse than 80% with meaningful tests.

---

## Cem Kaner — Exploratory Testing

```roster-entry
canonical-name: "Cem Kaner"
preferred-citation: "Kaner"
citation-aliases: ["Kaner", "Cem Kaner", "Context-Driven Testing", "Exploratory Testing"]
tier: "1"
classification: "Recognised"
activation-signals: ["always-active"]
```

**Source:** *Lessons Learned in Software Testing*, Wiley (2001)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 4 | 3 | 3 | 2 | **Recognised** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 3 | 2 | 3 | **Recognised** |

### Role

Exploratory + context-driven testing — realistic data, consumer realism, first-time-user perspective.

- **Realistic test data catches realistic bugs**: Don't mock APIs to return `{"data": "test"}`. Use realistic shapes matching actual contracts.
- **Consumer realism**: Test from the perspective of a first-time user, an interrupted workflow, a realistic data volume.

---

## Mike Cohn — Work Decomposition and Vertical Slicing

```roster-entry
canonical-name: "Mike Cohn"
preferred-citation: "Cohn"
citation-aliases: ["Cohn", "Mike Cohn", "User Stories", "INVEST"]
tier: "1"
classification: "Established"
activation-signals: ["always-active"]
```

**Source:** *Agile Estimating and Planning*, Prentice Hall (2005); *User Stories Applied*, Addison-Wesley (2004)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 4 | 5 | 4 | 5 | 3 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 4 | 2 | 5 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 3 | 2 | 4 | **Established** |

### Role

Drives implementation guide decomposition — determines chunk sizing, vertical slicing strategy, dependency-aware sequencing, and parallel work identification.

**Key principles:**
- **INVEST criteria for chunk sizing** (Ch. 2, *User Stories Applied*): each chunk should be Independent (minimal dependencies), Negotiable (scope can be adjusted), Valuable (delivers testable functionality), Estimable (clear enough to scope), Small (fits in a context window), Testable (includes its own tests). A chunk that fails INVEST should be re-sliced.
- **Vertical slicing over horizontal layering** (Ch. 8): slice through all layers (frontend, backend, database) per feature rather than building all of one layer first. A vertical chunk produces a working thin slice; a horizontal chunk produces an untestable layer.
- **Split by data variations, not by operations** (Ch. 12): when a chunk is too large, split by the data it handles (e.g., "agent for real estate" vs "agent for education") rather than by CRUD operations (e.g., "create agents" vs "read agents"). Data-variation splits produce independent chunks; operation splits produce coupled chunks.
- **Dependency-aware sequencing** (Ch. 15): when chunks have dependencies, build the depended-upon chunk first. When multiple chunks depend on the same foundation, build the foundation as its own chunk (a "walking skeleton" or "tracer bullet" — Hunt & Thomas). Then the dependent chunks can run in parallel.
- **Spike chunks for uncertainty** (Ch. 12): when a chunk involves technology or domain uncertainty, create a time-boxed spike chunk that answers the question without delivering production code. The spike's output is knowledge, not software — it informs the real chunk's design.

---

## Bratus, Patterson & Sassaman — Input-Recognition Security (LANGSEC)

```roster-entry
canonical-name: "Bratus, Patterson & Sassaman"
preferred-citation: "Bratus et al."
citation-aliases: ["Bratus et al.", "LANGSEC", "LangSec"]
tier: "1"
classification: "Canonical"
activation-signals: ["always-active"]
```

**Source:** Sassaman, Patterson, Bratus & Anderson, *Security Applications of Formal Language Theory* (IEEE Systems Journal, 2013). Associated canon: the LangSec research program (langsec.org); the IEEE S&P LangSec workshop (annual since 2014); *The Halting Problems of Network Stack Insecurity* (USENIX `;login:`, 2011).

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 4 | 4 | 4 | **Canonical** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 4 | 4 | **Canonical** |

### Role

Grounds the GVM full-machine-readability format pattern — a GVM structured file is a formal language; a complete recognizer fully validates it *before* processing, and non-conforming input is refused rather than partially processed.

**Key principles:**
- **Full recognition before processing**: validate the entire input against a complete schema before acting on any of it. A parser that processes input it has not fully recognised is the root of the "shotgun parser" defect class.
- **Reject, don't accommodate**: be definite about what is accepted; refuse non-conforming input outright. This overturns Postel's "be liberal in what you accept" — liberality in a recognizer is an attack surface.
- **The recognizer is the spec**: the schema and the code that enforces it are one artefact; divergence between what the format *is* and what the validator *checks* is itself the defect.

---

## Alexis King — Parse, Don't Validate

```roster-entry
canonical-name: "Alexis King"
preferred-citation: "King"
citation-aliases: ["King", "Alexis King", "Parse Don't Validate"]
tier: "1"
classification: "Recognised"
activation-signals: ["always-active"]
```

**Source:** Alexis King, *Parse, don't validate* (essay, lexi-lambda.github.io, 2019). Book-length corroboration of the same principle: Scott Wlaschin, *Domain Modeling Made Functional* (Pragmatic Bookshelf, 2018).

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 3 | 2 | 3 | 4 | 4 | **Recognised** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 3 | 5 | 4 | **Established** |

### Role

Grounds the parser artefact of the full-machine-readability format pattern — a GVM structured file is parsed into a precisely-typed model at the boundary, so no downstream skill can hold a partially-valid or shape-ambiguous file.

**Key principles:**
- **Parse, don't validate**: parse input into a precisely-typed representation at the boundary, rather than validating it and passing the untyped data along. Validation discards the proof; parsing preserves it in the type.
- **Make illegal states unrepresentable** (Wlaschin): once parsed, a malformed or incomplete structure should not be constructible — the type carries the guarantee, so downstream code needs no defensive re-checking.
- **Push the parse to the boundary**: do the total input→model conversion once, as early as possible; everything inside the boundary then works only with the typed model.

## Brian Goetz

```roster-entry
canonical-name: "Brian Goetz"
preferred-citation: "Goetz"
citation-aliases: ["Goetz", "Brian Goetz", "Goetz et al.", "Java Concurrency in Practice"]
tier: "1"
classification: "Established"
activation-signals: ["concurrency", "async", "threads", "race condition", "deadlock", "shared mutable state", "memory model", "Timing/Serialization"]
```

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 3 | 5 | 4 | **Established** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 5 | 5 | 4 | 5 | **Canonical** |

### Role

Concurrency hazard taxonomy — race conditions, visibility, atomicity, deadlock, liveness, and safe publication. Grounds the Concurrency & Timing review panel (Panel E in /gvm-code-review), which maps to ODC's Timing/Serialization defect type.

## Leslie Lamport

```roster-entry
canonical-name: "Leslie Lamport"
preferred-citation: "Lamport"
citation-aliases: ["Lamport", "Leslie Lamport", "happens-before", "logical clocks", "Lamport clocks"]
tier: "1"
classification: "Canonical"
activation-signals: ["concurrency", "distributed systems", "happens-before", "ordering of events", "serialisation", "logical clocks", "causal ordering", "Timing/Serialization"]
```

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|---|---|---|---|---|---|
| 5 | 5 | 5 | 5 | 5 | **Canonical** |

| Specificity | Depth | Currency | Influence | Classification |
|---|---|---|---|---|
| 4 | 5 | 5 | 5 | **Canonical** |

### Role

The happens-before relation and logical clocks from 'Time, Clocks, and the Ordering of Events in a Distributed System' (1978) — the formal theory of event ordering and serialisation that underlies modern memory models and race detection. Grounds the Concurrency & Timing review panel's notion of correct serialisation (ODC Timing/Serialization).
