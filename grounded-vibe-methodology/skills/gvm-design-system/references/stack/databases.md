---
tier: "3"
file-id: "stack/databases.md"
activation-signal: "Database design, SQL performance, indexing"
---

## Markus Winand — SQL Performance

```roster-entry
canonical-name: "Markus Winand"
preferred-citation: "Winand"
citation-aliases: ["Winand", "Markus Winand", "use-the-index-luke", "SQL Performance Explained"]
tier: "3"
classification: "Established"
activation-signals: ["SQL indexing", "query performance", "keyset pagination", "N+1 avoidance"]
```

**Sources:**
- Markus Winand, *SQL Performance Explained*, self-published (2012)
- Markus Winand, use-the-index-luke.com

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 4 | 4 | 5 | 3 | **Established** |

**Work score — *SQL Performance Explained*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 2 | 5 | **Established** |

**Work score — use-the-index-luke.com:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 4 | 5 | **Canonical** |

### Role

SQL performance lens — index-first design, access patterns drive schema, keyset pagination.

**Evidence:** Authority — definitive SQL indexing voice. Adoption — de facto SQL performance reference.

## Brandur Leach — PostgreSQL Patterns

```roster-entry
canonical-name: "Brandur Leach"
preferred-citation: "Brandur"
citation-aliases: ["Brandur", "Brandur Leach", "brandur.org"]
tier: "3"
classification: "Recognised"
activation-signals: ["PostgreSQL", "transactional outbox", "idempotency keys", "advisory locks"]
```

**Source:** Brandur Leach, blog posts (brandur.org) on PostgreSQL, transactional patterns, idempotency

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 3 | 2 | 4 | 3 | 4 | **Recognised** |

**Work score — brandur.org blog:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 4 | 3 | **Established** |

### Role

PostgreSQL patterns lens — ACID as a feature, transactional outbox, idempotency keys, advisory locks.

**Evidence:** Work Specificity — implementation-specific schema designs and code patterns.

## Itzik Ben-Gan — Microsoft SQL Server

```roster-entry
canonical-name: "Itzik Ben-Gan"
preferred-citation: "Ben-Gan"
citation-aliases: ["Ben-Gan", "Itzik Ben-Gan", "T-SQL Fundamentals", "T-SQL Querying"]
tier: "3"
classification: "Established"
activation-signals: ["T-SQL", "SQL Server", "window functions", "temporal tables", "execution plans"]
```

**Sources:**
- Itzik Ben-Gan, *T-SQL Fundamentals* (4th ed.), Microsoft Press (2023)
- Itzik Ben-Gan, *T-SQL Querying*, Microsoft Press (2015)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 2 | 5 | 5 | **Established** |

**Work score — *T-SQL Fundamentals* (4th ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 5 | 5 | **Canonical** |

**Work score — *T-SQL Querying*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 2 | 4 | **Established** |

**Evidence:** Authority — foremost T-SQL authority; MVP since 1999. Work(Fund) Currency — 4th ed 2023; SQL Server 2022.

### Role

T-SQL/SQL Server lens — window functions, set-based thinking, temporal tables, execution-plan awareness.

*Boundary case: avg 4.4, within 0.1 of Canonical boundary (4.5). If an independent rescore confirms any dimension increase, reclassifies to Canonical.*

## Baron Schwartz — MySQL

```roster-entry
canonical-name: "Baron Schwartz"
preferred-citation: "Schwartz"
citation-aliases: ["Schwartz", "Baron Schwartz", "High Performance MySQL", "Percona"]
tier: "3"
classification: "Established"
activation-signals: ["MySQL", "InnoDB", "indexing strategy", "replication", "MVCC"]
```

**Source:** Baron Schwartz, Peter Zaitsev, Vadim Tkachenko, *High Performance MySQL* (4th ed.), O'Reilly (2021)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 3 | 5 | 4 | **Established** |

**Work score — *High Performance MySQL* (4th ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 4 | 5 | **Canonical** |

### Role

MySQL/InnoDB lens — schema design for performance, clustered vs secondary indexes, replication and scaling.

**Evidence:** Authority — Percona creator. Work Depth — InnoDB source-code level. Work Influence — cited in MySQL docs.

*Boundary case: avg 4.4, within 0.1 of Canonical boundary (4.5). If an independent rescore confirms any dimension increase, reclassifies to Canonical.*

## Joe Celko — SQL Design Patterns

```roster-entry
canonical-name: "Joe Celko"
preferred-citation: "Celko"
citation-aliases: ["Celko", "Joe Celko", "SQL for Smarties", "Trees and Hierarchies"]
tier: "3"
classification: "Established"
activation-signals: ["declarative SQL", "hierarchical data", "nested sets", "temporal patterns"]
```

**Sources:**
- Joe Celko, *SQL for Smarties* (5th ed.), Morgan Kaufmann (2014)
- Joe Celko, *Trees and Hierarchies in SQL*, Morgan Kaufmann (2012)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 5 | 4 | 2 | **Established** |

**Work score — *SQL for Smarties* (5th ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 5 | 2 | 4 | **Established** |

**Work score — *Trees and Hierarchies in SQL*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 2 | 4 | **Established** |

### Role

Declarative SQL lens — hierarchical data models, temporal patterns, constraint-driven design.

**Evidence:** Authority — ANSI SQL standards committee; originated nested sets.

**Activation signals:** Database design, SQL performance, indexing strategy, PostgreSQL, MySQL, T-SQL, hierarchical data, declarative schema design

**Key principles to apply in specs:**
- **Index-first design** (Winand, Ch. 1-3): Design indexes alongside the schema, not as an afterthought.
- **Access patterns drive schema** (Winand, Ch. 2): Understand the queries before designing the tables.
- **Avoid N+1** (Winand, Ch. 4): Join where possible, avoid querying in loops.
- **Pagination design** (Winand, Ch. 6): For list views, specify keyset pagination over offset pagination.
- **ACID as a feature** (Brandur): Use database transactions for consistency. Don't reinvent transactional guarantees in application code.
- **Transactional outbox** (Brandur): For reliable event publishing, write events to an outbox table within the same transaction as the data change.
- **Idempotency keys** (Brandur): For operations that may be retried, use idempotency keys to prevent double-processing.
- **Advisory locks** (Brandur): For operations that must not run concurrently, use PostgreSQL advisory locks.
- **Window functions** (Ben-Gan, *T-SQL Querying*, Ch. 4): Use window functions for ranking, running totals, and analytical queries.
- **Set-based thinking** (Ben-Gan): SQL Server performs best with set-based operations, not row-by-row cursors.
- **Temporal tables** (Ben-Gan, *T-SQL Fundamentals*, Ch. 9): For data that needs history tracking, consider system-versioned temporal tables.
- **Execution plan awareness** (Ben-Gan, *T-SQL Querying*, Ch. 3): Key queries should be designed with the execution plan in mind.
- **Schema design for performance** (Schwartz, Ch. 4): Choose data types carefully — smaller is faster.
- **Indexing strategy** (Schwartz, Ch. 5): Understand clustered vs secondary indexes in InnoDB. Design composite indexes for common query patterns.
- **Query optimization** (Schwartz, Ch. 6): Structure queries to leverage indexes.
- **Replication and scaling** (Schwartz, Ch. 10-11): For read-heavy workloads, consider read replicas.
- **InnoDB specifics** (Schwartz, Ch. 1): Understand InnoDB's MVCC, row-level locking, and clustered index structure.
- **Declarative thinking** (Celko): Express what you want, not how to get it.
- **Hierarchical data** (Celko, *Trees and Hierarchies*): Choose the right model — adjacency list, nested sets, or materialised path based on read/write patterns.
- **Temporal data patterns** (Celko, *SQL for Smarties*, Ch. 29): For time-varying data, define how time dimensions are modelled.
- **Constraint-driven design** (Celko): Use CHECK constraints, UNIQUE constraints, and foreign keys to encode business rules in the schema.
