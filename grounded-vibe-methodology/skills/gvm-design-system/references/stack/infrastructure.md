---
tier: "3"
file-id: "stack/infrastructure.md"
activation-signal: "Infrastructure, observability, Kubernetes"
---

## Charity Majors — Observability

```roster-entry
canonical-name: "Charity Majors"
preferred-citation: "Majors"
citation-aliases: ["Majors", "Charity Majors", "Honeycomb", "Observability Engineering"]
tier: "3"
classification: "Established"
activation-signals: ["observability", "structured events", "distributed tracing", "SLOs"]
```

**Source:** Charity Majors, Liz Fong-Jones, George Miranda, *Observability Engineering*, O'Reilly (2022)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 3 | 4 | 4 | **Established** |

**Work score — *Observability Engineering*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 4 | 5 | **Established** |

### Role

Observability-engineering lens — structured events with high cardinality, distributed tracing, SLOs over uptime.

**Evidence:** Authority — co-founder Honeycomb; coined modern observability. Work Influence — shifted industry practice.

## Kelsey Hightower — Container Patterns

```roster-entry
canonical-name: "Kelsey Hightower"
preferred-citation: "Hightower"
citation-aliases: ["Hightower", "Kelsey Hightower", "Kubernetes Up and Running"]
tier: "3"
classification: "Established"
activation-signals: ["Kubernetes", "containers", "12-factor app", "simplicity"]
```

**Sources:**
- Kelsey Hightower, *Kubernetes Up and Running* (with Burns & Beda), O'Reilly
- Conference talks on simplicity and platform engineering

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 4 | 4 | 5 | 3 | **Established** |

**Work score — *Kubernetes Up and Running*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 3 | 3 | 5 | **Established** |

### Role

Container-patterns lens — containers as deployment unit, 12-Factor App, simplicity over premature K8s.

**Evidence:** Authority — most influential K8s educator. Adoption — standard introductory K8s text. Work Influence — canonical; co-authored by K8s creators.

**Activation signals:** Infrastructure, DevOps, observability, structured events, distributed tracing, SLOs, containers, Kubernetes, 12-factor app

**Key principles to apply in specs:**
- **Structured events over logs** (Majors, Ch. 4): Emit structured events with high cardinality fields, not printf-style log lines. The spec should define key event schemas.
- **Traces for distributed systems** (Majors, Ch. 5): For multi-component systems, define trace propagation. Each request should be traceable across services/agents.
- **SLOs over uptime** (Majors, Ch. 9): Define Service Level Objectives rather than vague "high availability" requirements.
- **Containers as deployment unit** (Hightower): Each component should be containerisable. The spec should define what runs in each container.
- **12-Factor App** (Hightower, 12factor.net): Configuration via environment variables, stateless processes, disposable instances.
- **Don't overcomplicate** (Hightower): If a single container with a database is sufficient, don't add Kubernetes. Match infrastructure complexity to actual needs.
