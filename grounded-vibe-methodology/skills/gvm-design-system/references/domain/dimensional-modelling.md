---
tier: "2a"
file-id: "domain/dimensional-modelling.md"
activation-signal: "Analytical data models, data warehousing"
---

## Ralph Kimball — Dimensional Modelling

```roster-entry
canonical-name: "Ralph Kimball"
preferred-citation: "Kimball"
citation-aliases: ["Kimball", "Ralph Kimball", "Dimensional Modelling"]
tier: "2a"
classification: "Established"
activation-signals: ["dimensional modelling", "data warehousing", "star schema", "slowly changing dimensions", "BI data layer"]
```

**Source:** Ralph Kimball & Margy Ross, *The Data Warehouse Toolkit* (3rd ed.), Wiley (2013)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 5 | 3 | **Established** |

**Work score — *The Data Warehouse Toolkit* (3rd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 3 | 5 | **Canonical** |

**Evidence:** Authority — originator of dimensional modelling. Adoption — implemented in Snowflake, BigQuery, Redshift; dbt references Kimball. Work Depth — 600+ pages with 21 case studies. Work Influence — dbt built on Kimball principles.

### Role

Grounds analytical-schema decisions — fact/dimension tables, conformed dimensions, slowly-changing-dimension strategies for reporting and BI.

*Boundary case: avg 4.4, within 0.1 of Canonical boundary (4.5).*

## Margy Ross — Dimensional Modelling

```roster-entry
canonical-name: "Margy Ross"
preferred-citation: "Ross"
citation-aliases: ["Ross", "Margy Ross", "Kimball Group"]
tier: "2a"
classification: "Recognised"
activation-signals: ["dimensional modelling", "data warehousing", "fact tables", "conformed dimensions"]
```

**Source:** Ralph Kimball & Margy Ross, *The Data Warehouse Toolkit* (3rd ed.), Wiley (2013)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 2 | 4 | 3 | **Recognised** |

**Work score — *The Data Warehouse Toolkit* (3rd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 3 | 5 | **Canonical** |

**Evidence:** Authority — Kimball Group President; co-taught methodology workshops.

### Role

Co-author of the canonical dimensional-modelling reference; brings the case-study and workshop-driven framing alongside Kimball's foundational decomposition.

**Key techniques to apply:**

- **Star schema** (Ch. 1-3): Fact tables (events, measurements) surrounded by dimension tables (who, what, where, when). Identify facts vs dimensions for any analytical data model.
- **Grain definition** (Ch. 1): Every fact table must have a clearly defined grain — what one row represents. The grain must be defined before any other design decisions.
- **Slowly changing dimensions** (Ch. 5): For dimensions that change over time, define the SCD type: Type 1 (overwrite), Type 2 (versioned), or Type 3 (previous value column). The choice affects both storage and query complexity.
- **Conformed dimensions** (Ch. 4): Shared dimension tables across fact tables ensure consistent reporting. Identify which dimensions are shared across analytical domains.
- **Bus architecture** (Ch. 4): The enterprise data warehouse is built incrementally by conforming dimensions across subject areas. Each new fact table reuses existing conformed dimensions rather than creating new ones.

**When specifying analytical data models:**
- Define the grain for each fact table before designing columns
- Classify every entity as a fact or a dimension
- Identify which dimensions are shared (conformed) across fact tables
- Define SCD strategy for each dimension that changes over time
- Separate staging, integration, and presentation layers
