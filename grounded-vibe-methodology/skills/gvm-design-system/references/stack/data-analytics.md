---
tier: "3"
file-id: "stack/data-analytics.md"
activation-signal: "Data analytics, pipelines, lakehouse, scientific Python"
---

## Wes McKinney — Data Processing with Python

```roster-entry
canonical-name: "Wes McKinney"
preferred-citation: "McKinney"
citation-aliases: ["McKinney", "Wes McKinney", "pandas", "Apache Arrow"]
tier: "3"
classification: "Canonical"
activation-signals: ["pandas", "DataFrames", "vectorised operations", "Apache Arrow"]
```

**Source:** Wes McKinney, *Python for Data Analysis* (3rd ed.), O'Reilly (2022); creator of pandas and Apache Arrow

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 5 | 5 | **Canonical** |

**Work score — *Python for Data Analysis* (3rd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 5 | 5 | **Canonical** |

### Role

Pandas/Arrow lens — DataFrame as core abstraction, vectorised operations, Arrow zero-copy interop.

**Evidence:** Authority — created pandas and Apache Arrow. Adoption — 40M+ monthly downloads.

## Maxime Beauchemin — Data Pipeline Architecture

```roster-entry
canonical-name: "Maxime Beauchemin"
preferred-citation: "Beauchemin"
citation-aliases: ["Beauchemin", "Maxime Beauchemin", "Airflow", "Apache Superset"]
tier: "3"
classification: "Established"
activation-signals: ["Airflow", "DAG orchestration", "idempotent tasks", "backfill"]
```

**Sources:**
- Maxime Beauchemin (creator of Apache Airflow and Apache Superset)
- Maxime Beauchemin, *The Rise of the Data Engineer* (blog)
- Airflow documentation

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 3 | 4 | 5 | 3 | **Established** |

**Work score — blog + Airflow documentation:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 3 | 4 | 4 | **Established** |

### Role

Data-pipeline lens — DAG-based orchestration, idempotent tasks, backfill capability, data quality checks.

**Evidence:** Authority — created Airflow and Superset. Adoption — 35,000+ GitHub stars.

## Martin Kleppmann — Stream & Batch Processing (secondary)

```roster-entry
canonical-name: "Martin Kleppmann (stream/batch)"
preferred-citation: "Kleppmann (stream/batch)"
citation-aliases: ["Kleppmann (stream/batch)", "DDIA Ch. 10-12"]
tier: "3"
classification: "Canonical"
activation-signals: ["stream processing", "batch processing", "exactly-once", "derived data"]
score-tables-ref: "domain/data-intensive.md#martin-kleppmann-data-intensive-applications"
```

**Source:** Martin Kleppmann, *Designing Data-Intensive Applications*, O'Reilly (2017), Ch. 10-12

### Role

Stream-and-batch processing lens — DDIA Ch. 10-12 scope; activation for pipeline architecture decisions.

*Martin Kleppmann expert score and *DDIA* work score are canonical in `domain/data-intensive.md`. Classification: Canonical (avg 4.6 / 4.5). Load those scores; do not re-score independently. Chapters 10-12 (stream processing, batch processing) are the activation scope for this entry.*

## Holden Karau — Scalable Data Processing

```roster-entry
canonical-name: "Holden Karau"
preferred-citation: "Karau"
citation-aliases: ["Karau", "Holden Karau", "High Performance Spark", "Learning Spark"]
tier: "3"
classification: "Established"
activation-signals: ["Spark", "distributed processing", "partition strategy", "narrow vs wide transformations"]
```

**Sources:**
- Holden Karau & Rachel Warren, *High Performance Spark* (2nd ed.), O'Reilly (2017)
- Holden Karau (with Damji, Wenig, Das), *Learning Spark* (2nd ed.), O'Reilly (2020)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 4 | 3 | 4 | 3 | **Established** |

**Work score — *High Performance Spark*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 2 | 3 | **Recognised** |

**Work score — *Learning Spark* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 4 | 4 | **Established** |

### Role

Spark distributed-processing lens — partitioning, narrow vs wide transformations, caching strategy.

**Evidence:** Karau — Spark committer. Work(LS) Currency — 2020; Spark 3.0.

## Rachel Warren — Scalable Data Processing

```roster-entry
canonical-name: "Rachel Warren"
preferred-citation: "Warren"
citation-aliases: ["Warren", "Rachel Warren", "HPS co-author"]
tier: "3"
classification: "Emerging"
activation-signals: ["Spark optimisation", "Spark tuning"]
```

**Source:** Holden Karau & Rachel Warren, *High Performance Spark* (2nd ed.), O'Reilly (2017)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 3 | 3 | 2 | 2 | 2 | **Emerging** |

**Work score — *High Performance Spark*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 2 | 3 | **Recognised** |

### Role

Co-author of *High Performance Spark* — optimisation and tuning lens for distributed Spark jobs.

**Evidence:** Co-author of *High Performance Spark*; contributes the optimisation and tuning lens.

## Dremio — Lakehouse Query Engine

```roster-entry
canonical-name: "Dremio"
preferred-citation: "Dremio"
citation-aliases: ["Dremio", "Dremio docs"]
tier: "3"
classification: "Established"
activation-signals: ["data lakehouse", "Apache Iceberg", "reflections", "virtual datasets", "Arrow Flight"]
```

**Source:** Dremio official documentation (docs.dremio.com), *Apache Arrow and Dremio* technical guides, Tomer Shiran (Dremio founder) talks on data lakehouse architecture

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 4 | 3 | 5 | **Established** |

**Work score — Dremio documentation:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 3 | 5 | 3 | **Established** |

### Role

Lakehouse query-engine lens — Iceberg ACID tables, reflections for acceleration, Arrow Flight for high-perf access.

**Evidence:** Authority — Apache Arrow and Iceberg contributors.

## Jake VanderPlas — Data Visualisation & Scientific Python

```roster-entry
canonical-name: "Jake VanderPlas"
preferred-citation: "VanderPlas"
citation-aliases: ["VanderPlas", "Jake VanderPlas", "Python Data Science Handbook", "Altair"]
tier: "3"
classification: "Canonical"
activation-signals: ["NumPy", "Matplotlib", "Seaborn", "scikit-learn"]
```

**Source:** Jake VanderPlas, *Python Data Science Handbook* (2nd ed.), O'Reilly (2023)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 5 | 5 | 5 | 4 | **Canonical** |

**Work score — *Python Data Science Handbook* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 5 | 5 | **Canonical** |

### Role

Scientific Python lens — NumPy for numerical computation, Matplotlib/Seaborn for static viz, scikit-learn API patterns.

**Evidence:** Authority — created Altair. Publication — O'Reilly 2nd ed 2023; free on GitHub. Adoption — most assigned data science text.

**Activation signals:** Data analytics, data pipelines, pandas, Airflow, Spark, lakehouse, scientific Python, data visualisation

**Key principles to apply in specs:**
- **DataFrame as the core abstraction** (McKinney, Ch. 5-7): For tabular data processing, pandas DataFrames are the standard.
- **Vectorised operations over loops** (McKinney, Ch. 4): Never iterate rows in Python.
- **Memory management** (McKinney, Ch. 7): For large datasets, specify chunked reading, dtype optimisation, and when to use categorical types.
- **Apache Arrow for interop** (McKinney): Arrow columnar format for zero-copy data sharing between systems.
- **DAG-based orchestration** (Beauchemin): Define data pipelines as directed acyclic graphs.
- **Idempotent tasks** (Beauchemin): Every pipeline task should be safe to re-run.
- **Backfill capability** (Beauchemin): Pipelines should be able to reprocess historical data.
- **Data quality checks** (Beauchemin): Define validation steps within the pipeline — row counts, null checks, schema validation, business rule assertions.
- **Batch vs stream** (Kleppmann, Ch. 10-11): Batch for periodic aggregation and reporting; stream for real-time updates.
- **Exactly-once semantics** (Kleppmann, Ch. 11): For critical data pipelines, define the exactly-once delivery strategy.
- **Derived data** (Kleppmann, Ch. 12): Distinguish between system-of-record data and derived views.
- **Lambda vs Kappa architecture** (Kleppmann, Ch. 11): Lambda uses separate batch and stream paths; Kappa uses stream for everything.
- **Partition strategy** (Karau & Warren, Ch. 4-5): For distributed processing, define how data is partitioned.
- **Narrow vs wide transformations** (Karau & Warren): Narrow (map, filter) don't shuffle data; wide (groupBy, join) do.
- **Caching strategy** (Karau & Warren): Identify which intermediate results should be cached/persisted vs recomputed.
- **Data lakehouse layer** (Dremio): Dremio sits between object storage and consumers, providing SQL query federation without moving data.
- **Apache Iceberg integration** (Dremio): Native Iceberg support enables ACID transactions on data lake tables.
- **Reflections for acceleration** (Dremio): Dremio reflections accelerate queries without denormalising the source data.
- **Virtual datasets** (Dremio): Define virtual datasets (views) as the semantic layer between raw data and consumers — raw → curated → business-ready.
- **Arrow Flight for high-performance access** (Dremio): For Python/pandas consumers, use Arrow Flight protocol instead of JDBC/ODBC for zero-copy data transfer.
- **Role-based access** (Dremio): Define data access policies at the dataset level.
- **NumPy for numerical computation** (VanderPlas, Ch. 2): For heavy numerical work, specify NumPy arrays over Python lists.
- **Matplotlib/Seaborn for static visualisation** (VanderPlas, Ch. 4): For generated reports and brochures, define chart types and data mappings.
- **Scikit-learn patterns** (VanderPlas, Ch. 5): For ML-adjacent tasks, follow scikit-learn's fit/transform/predict API pattern.
