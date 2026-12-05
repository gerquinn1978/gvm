---
tier: "2a"
file-id: "domain/integration-patterns.md"
activation-signal: "Service integration, message passing"
---

## Gregor Hohpe — Integration Patterns

```roster-entry
canonical-name: "Gregor Hohpe"
preferred-citation: "Hohpe"
citation-aliases: ["Hohpe", "Gregor Hohpe", "EIP"]
tier: "2a"
classification: "Canonical"
activation-signals: ["service integration", "message passing", "event-driven", "agent orchestration"]
```

**Sources:**
- Gregor Hohpe & Bobby Woolf, *Enterprise Integration Patterns*, Addison-Wesley (2003)
- Gregor Hohpe, *The Software Architect Elevator*, O'Reilly (2020)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 5 | 4 | **Canonical** |

**Work score — *Enterprise Integration Patterns*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 3 | 5 | **Canonical** |

**Work score — *The Software Architect Elevator*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 3 | 3 | 5 | 3 | **Established** |

### Role

Grounds integration patterns — channel, message, router, transformer; matches integration shape to coupling requirements.

**Evidence:** Authority — co-created enterprise integration pattern vocabulary. Adoption — patterns in Apache Camel, Spring Integration, MuleSoft. *EIP* Depth — 65 patterns at implementation level. Publication=5 reflects EIP plus conference talks, blog posts, and *The Software Architect Elevator*.

## Bobby Woolf — Integration Patterns

```roster-entry
canonical-name: "Bobby Woolf"
preferred-citation: "Woolf"
citation-aliases: ["Woolf", "Bobby Woolf"]
tier: "2a"
classification: "Recognised"
activation-signals: ["service integration", "message passing", "event-driven"]
```

**Source:** Gregor Hohpe & Bobby Woolf, *Enterprise Integration Patterns*, Addison-Wesley (2003)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 2 | 4 | 2 | **Recognised** |

**Work score — *Enterprise Integration Patterns*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 3 | 5 | **Canonical** |

**Evidence:** Authority — co-author of EIP. Publication=3 reflects that his sole major credit is *Enterprise Integration Patterns* as co-author — no independent body of published work.

### Role

Co-author of the canonical integration-patterns vocabulary — partners with Hohpe on the EIP catalogue.

**Key techniques to apply:**

- **Message channel** (Ch. 3): How do components communicate? Point-to-point, publish-subscribe, or request-reply?
- **Message router** (Ch. 7): How are messages directed to the right handler? Content-based routing, recipient list, splitter/aggregator.
- **Orchestration vs choreography**: Orchestration — a central controller directs the workflow (easier to reason about, single point of failure). Choreography — each component reacts to events independently (more resilient, harder to debug).
- **Idempotent receiver** (Ch. 10): In async systems, messages may be delivered more than once. Handlers must be safe to re-execute.
- **Process manager** (Ch. 7): For long-running processes (like a 15-20 minute analysis run), a process manager tracks state and handles failures.

**When specifying agent/service communication:**
- Define the communication pattern (sync HTTP, async queue, WebSocket, SSE)
- Specify message formats and contracts
- Define the orchestration model: who decides what happens next?
- Specify failure handling: what happens when a component is slow or unresponsive?
- Define idempotency requirements for operations that may be retried
