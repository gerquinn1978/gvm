# MVP-1 — Minimum Viable Product First Ordering (Single-Source Contract)

This file is the canonical source of the MVP-1 contract per shared rule 29. `/gvm-tech-spec` Phase 5 (write-side, refuses the implementation-guide write) and `/gvm-build` Hard Gate 9 (read-side, refuses the implementation-guide read) both load this file at session start and reference its IDs (`MVP1-RULE`, `MVP1-CATEGORIES`, `MVP1-MARKER-FORM`, `MVP1-THREAD`, `MVP1-REFUSE`, `MVP1-FORMAT-EXAMPLE`, `MVP1-DESIGN-INTENT`, `MVP1-HORIZONTAL-ARCH`). Neither skill restates the rule text locally.

**Rule name.** MVP-FIRST ORDERING (where MVP = Minimum Viable Product).

**Rationale.** Cohn's vertical-slicing argument applied to phase ordering: short feedback loops on whether the team is building the right thing, not just a longer feedback loop on whether the layers integrate at the end.

**Three linked concepts.** MVP-1 is the *ordering rule*; the **tracer bullet** (Hunt & Thomas, *The Pragmatic Programmer*) is the *mechanism* that delivers each slice — a thin, complete, end-to-end thread of real code carrying one user-visible behaviour through every layer, kept rather than thrown away; the **walking skeleton** (Cockburn; Freeman & Pryce) wires the external boundaries the tracer bullet runs through. The skeleton proves it integrates; the tracer bullet fires one real behaviour through it; MVP-1 requires the first deliverable to *be* that tracer bullet and every later chunk another slice.

## MVP1-RULE — The ordering requirement

The first user-facing chunk in an implementation guide MUST constitute the smallest end-to-end shippable slice — exercising one user-visible behaviour through every layer it touches, not a layer or fragment that requires N additional chunks before anything is runnable. Subsequent chunks add slices, not layers.

**Tracer-bullet thread (position requirement).** The first user-facing chunk MUST complete the project's first *tracer bullet* — a thin but complete thread of real code carrying one user-visible behaviour from the user surface through every layer to the back end and back (see `MVP1-THREAD`). The chunks up to and including it must together form that single thread: each preceding chunk is the **bare-minimum slice** of a layer the thread requires, declared via an `MVP1-THREAD` marker, never a full-layer build. A non-user-facing chunk that builds more of a layer than the first thread needs is horizontal layering and is refused — this is what stops a build from completing several layers before the first user-visible behaviour appears.

**The checks:**
- *Shape* — "after the first user-facing chunk completes, is there a runnable product, however small, the user can interact with?" A fragment that needs N more chunks before anything runs fails.
- *Thread* — "do the chunks up to and including the first user-facing chunk form one tracer-bullet thread, with every preceding non-user-facing chunk declared a bare-minimum thread component?" Undeclared non-user-facing chunks ahead of the first slice are layer-first and refused.

A chunk satisfies MVP1-RULE iff its deliverables include a user-visible interaction (CLI invocation, HTTP route, UI flow), its acceptance test exercises that interaction against the walking-skeleton's wired boundaries, and no undeclared non-user-facing chunk precedes it.

## MVP1-CATEGORIES — Four named exemption categories

A project may claim exemption from MVP1-RULE by declaring itself as one of exactly four named shapes:

- **`library`** — no user-facing surface (SDK, CLI library, daemon consumed by other systems). The "smallest slice" framing does not apply because the consumer is another developer, not an interactive user.
- **`refactor`** — stable interface, implementation-only change. There is no user-visible change to slice; the contract is preserved.
- **`performance-driven`** — the architectural constraint (latency, throughput, concurrency) is the product. The first slice must exercise that constraint rather than a token user-visible behaviour that proves nothing about viability.
- **`fully-specified`** — regulatory/compliance rebuild where the spec is fixed externally and no learning loop is available. The MVP feedback gain is zero because nothing the user could say would change scope.

This set is closed — categories not in this list refuse the exemption marker.

## MVP1-MARKER-FORM — Literal exemption marker

Exemption is claimed via a literal in-guide marker placed in the implementation guide's "Build Phases" section header:

```
MVP-1 exempted: <category> — rationale: <why>
```

Where `<category>` is one of the four `MVP1-CATEGORIES` names and `<why>` is a non-empty rationale.

**Fagan rule:** An exemption with no rationale is treated as no exemption (silent skips are not skips). An exemption with a category not in `MVP1-CATEGORIES` is treated as no exemption.

## MVP1-THREAD — Tracer-bullet thread and its components

The first slice is built as a *tracer bullet* (Hunt & Thomas, *The Pragmatic Programmer*): a thin, complete, end-to-end thread of real code carrying one user-visible behaviour from the user surface through every layer to the back end and back. It is lean but **kept** — the framework subsequent slices flesh out, not a throwaway prototype. It is distinct from the walking skeleton, which wires the external boundaries; the tracer bullet runs the first real behaviour through them.

When the first thread spans more than one chunk, each chunk that precedes the user-facing chunk MUST declare itself a thread component — the bare-minimum portion of a layer the first behaviour requires:

```
MVP-1 thread: <layer> — bare minimum for first user behaviour: <what this adds and why no more>
```

A thread component builds only what the first user behaviour needs from that layer. Building a layer out beyond the first thread is horizontal layering and belongs in a later slice (Cohn: slices, not layers).

**Fagan rule.** A thread marker with no rationale is treated as no marker — the chunk counts as undeclared horizontal layering and triggers `MVP1-REFUSE`. Whether a *declared* thread component over-builds its layer is a design-review (Panel D) and code-review judgement, not a mechanical check.

## MVP1-REFUSE — Refusal rule

The gate refuses if **either** condition holds:

- **Shape failure** — the first user-facing chunk does not satisfy `MVP1-RULE`'s shape check AND the implementation guide does not carry a properly-formed project-level `MVP1-MARKER-FORM`.
- **Position failure** — a non-user-facing chunk precedes the first user-facing chunk AND that chunk does not carry a properly-formed `MVP1-THREAD` marker (it is undeclared horizontal layering).

Schema mismatch (neither a runnable first slice, nor a properly-formed exemption, nor a properly-formed thread declaration) is not a silent-pass condition.

Both gates compose: `/gvm-tech-spec` Phase 5 refuses the impl-guide write, `/gvm-build` Hard Gate 9 refuses the impl-guide read. An exemption-with-rationale form, and a thread declared component-by-component, each pass both gates and survive as the audit trail reviewers can challenge during code review.

## MVP1-FORMAT-EXAMPLE — Canonical exemption example

```
## Build Phases

MVP-1 exempted: library — rationale: this project ships a CLI library consumed by other developers; the "first user-facing slice" framing does not apply because the consumer is another build, not an interactive user. Each chunk delivers an importable API surface verified by integration tests against representative consumer scripts.
```

## MVP1-DESIGN-INTENT — Sequencing intent (gated by thread, refined by judgement)

When sequencing chunks for a new project, optimise for the earliest runnable user-visible slice, built as a tracer bullet. Ask: "what is the smallest user behaviour we can carry end-to-end on top of the walking skeleton, and what is the bare minimum each layer must contribute to it?" Build that thread first, then add slices.

Avoid the pattern where Phase 1 is "all auth and data model", Phase 2 is "all services", Phase 3 is the first user-visible behaviour — that is layer-first thinking even when each chunk is internally vertical. The walking skeleton handles boundary wiring; everything after should compound user-visible value, not infrastructure depth.

Position is gated, not merely advisory: `MVP1-REFUSE` refuses non-user-facing chunks placed ahead of the first user-facing slice unless each carries an `MVP1-THREAD` marker. The thread may legitimately span a few thin chunks; what is gated is that nothing ahead of the first user-facing chunk builds more of a layer than the thread needs. The judgement the practitioner owns — and a reviewer can challenge in code review — is whether each declared thread component is genuinely the bare minimum the first behaviour requires, or a layer build in disguise. Requiring the declaration is the point: every chunk placed ahead of the first value slice has to say why it is part of the thread.

## MVP1-HORIZONTAL-ARCH — Horizontal architecture, vertical sequence

MVP-1 governs the *delivery sequence*; the cross-cutting spec and the architecture overview govern the *patterns* every slice is built against. Slice 5 uses the same data-access conventions, error-handling approach, logging discipline, and naming rules as slice 1 — Brooks's conceptual integrity.

The first slice exercises *one user behaviour* through *the architecture the spec already defined*; subsequent slices inherit those patterns rather than reinvent them. The walking skeleton establishes the boundary contracts; the cross-cutting spec establishes everything between the boundaries. MVP-1 does not change either — it changes the order in which user-visible value reaches the practitioner.

A practitioner who reads "vertical slice first" as licence to invent slice-local architecture is misreading the rule; if slice N's data-access pattern diverges from slice 1's, the divergence is a code-review finding regardless of whether each slice individually shipped a green smoke gate.

## Producer side (`/gvm-tech-spec` Phase 5)

The producer enforces at impl-guide *write* time. Before writing the implementation guide, scan the first user-facing chunk (the first chunk whose deliverables include any UI, CLI surface, HTTP endpoint, or other interactive surface). Confirm it satisfies `MVP1-RULE` against the walking skeleton's wired boundaries, and confirm every non-user-facing chunk preceding it carries a properly-formed `MVP1-THREAD` marker. If the first user-facing chunk delivers only a layer fragment, restructure it into a thin end-to-end slice or record an `MVP1-MARKER-FORM` with one of the `MVP1-CATEGORIES`; if a preceding chunk is undeclared horizontal layering, fold it into the thread or declare it `MVP1-THREAD`. Refuse per `MVP1-REFUSE` otherwise.

## Consumer side (`/gvm-build` Hard Gate 9)

The consumer enforces at impl-guide *read* time. When `/gvm-build` opens an implementation guide, before generating any chunk prompt, verify (a) the first user-facing chunk satisfies `MVP1-RULE`'s shape check OR the guide carries a properly-formed `MVP1-MARKER-FORM`, AND (b) every non-user-facing chunk preceding the first user-facing chunk carries a properly-formed `MVP1-THREAD` marker. On refusal per `MVP1-REFUSE`, show the practitioner which chunk was inspected and why it failed — for a shape failure, e.g. "first user-facing chunk P1-C03 produces only data-model migrations; no acceptance test exercises a user-visible interaction" (plus the four `MVP1-CATEGORIES`); for a position failure, e.g. "chunk P1-C02 precedes the first user-facing chunk P1-C03 but carries no `MVP-1 thread:` marker — fold it into the first slice or declare it a bare-minimum thread component". Hard Gate 9 verifies once, at impl-guide read time, before any chunk prompt is generated.
