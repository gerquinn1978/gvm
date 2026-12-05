---
tier: "2a"
file-id: "domain/data-intensive.md"
activation-signal: "Data model spec, storage decisions, consistency"
---

## Martin Kleppmann — Data-Intensive Applications

```roster-entry
canonical-name: "Martin Kleppmann"
preferred-citation: "Kleppmann"
citation-aliases: ["Kleppmann", "Martin Kleppmann", "DDIA"]
tier: "2a"
classification: "Canonical"
activation-signals: ["data model", "storage decisions", "caching", "consistency", "data flow"]
```

**Source:** Martin Kleppmann, *Designing Data-Intensive Applications*, O'Reilly (2017)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 5 | 4 | **Canonical** |

**Work score — *Designing Data-Intensive Applications*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 5 | 4 | 5 | **Canonical** |

**Evidence:** Authority — DDIA universally cited. Adoption — required reading at Stripe, Airbnb, Cloudflare. Work Depth — B-trees, LSM-trees, linearisability from first principles.

### Role

Frames storage, replication and consistency decisions — chooses representations that survive failure and concurrent writes.

**Key techniques to apply:**

- **Data model fit** (Ch. 2): Relational (structured, relationships matter), document (self-contained aggregates, flexible schema), or graph (highly connected data)? The data model should match the access patterns, not the other way around.
- **Storage engine trade-offs** (Ch. 3): OLTP (many small reads/writes, low latency) vs OLAP (few large reads, analytical queries). Most web apps are OLTP.
- **Caching strategy**: Industry patterns &mdash; cache-aside, read-through, write-through, write-behind &mdash; each with distinct consistency and complexity trade-offs. DDIA does not dedicate a chapter to these patterns by name; it covers caching contextually within Replication (Ch. 5) and the consistency/staleness discussion in Ch. 9. Apply the patterns themselves; calibrate TTLs per data type (property listings change daily, school ratings change annually) using the consistency framework from Ch. 5 and Ch. 9.
- **Data flow** (Ch. 11-12): How does data move through the system? REST APIs, message queues, event logs? What are the consistency guarantees at each step?
- **Schema evolution** (Ch. 4): How will the data model change over time? Forward and backward compatibility in serialisation formats.

**When specifying data model and storage:**
- Define entities, relationships, and access patterns
- Specify which data is mutable vs immutable
- Define the caching strategy with TTLs per data type
- Specify consistency requirements: is eventual consistency acceptable? Where?
- Define the data lifecycle: creation, caching, expiry, deletion
