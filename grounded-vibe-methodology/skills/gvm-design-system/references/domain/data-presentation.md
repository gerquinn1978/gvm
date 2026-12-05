---
tier: "2a"
file-id: "domain/data-presentation.md"
activation-signal: "Data-heavy UI, dashboards, reports"
---

## Stephen Few — Data Presentation

```roster-entry
canonical-name: "Stephen Few"
preferred-citation: "Few"
citation-aliases: ["Few", "Stephen Few", "Show Me the Numbers"]
tier: "2a"
classification: "Established"
activation-signals: ["data-heavy UI", "dashboards", "reports", "comparison tables", "quantitative data display"]
```

**Sources:**
- Stephen Few, *Show Me the Numbers* (2nd ed.), Analytics Press (2012)
- Stephen Few, *Information Dashboard Design* (2nd ed.), Analytics Press (2013)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 4 | 3 | 4 | 3 | **Established** |

**Work score — *Show Me the Numbers* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 3 | 4 | **Established** |

**Work score — *Information Dashboard Design* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 3 | 4 | **Established** |

### Role

Pragmatic data-display lens — tables for precise lookup, charts for trends, dashboard signal density.

**Evidence:** Authority — most rigorous practitioner voice post-Tufte. Adoption — standard in BI communities.

## Edward Tufte — Data Presentation (secondary)

```roster-entry
canonical-name: "Edward Tufte (data presentation)"
preferred-citation: "Tufte (data presentation)"
citation-aliases: ["Tufte (data presentation)", "Tufte VDQI", "Edward Tufte"]
tier: "2a"
classification: "Established"
activation-signals: ["data-ink ratio", "chartjunk", "small multiples", "sparklines"]
score-tables-ref: "domain/diagramming.md#edward-tufte-technical-diagramming"
```

**Source:** Edward Tufte, *The Visual Display of Quantitative Information* (2nd ed.), Graphics Press (2001)

*Edward Tufte expert score and work scores are canonical in `domain/diagramming.md`. Load those scores; do not re-score independently. This secondary entry exists to bind Tufte into the data-presentation activation signal set.*

### Role

Secondary entry — VDQI work-score lives here; expert score canonical in `domain/diagramming.md`.

**Key techniques to apply:**

- **Data-ink ratio** (Tufte): Maximise the share of ink devoted to data. Remove chartjunk — decorative borders, gradients, 3D effects, unnecessary gridlines.
- **Small multiples** (Tufte): When comparing across categories (e.g., candidate areas), use the same visual format repeated. Don't redesign the layout for each area.
- **Tables over charts when precision matters** (Few): If the user needs to read exact values (property prices, tax figures, school ratings), use a table. Charts are for trends and patterns.
- **Comparison is the core task** (Few): The user is comparing locations. Design every data display to facilitate comparison — aligned columns, consistent units, same scale.
- **Sparklines** (Tufte): Small, intense, word-sized graphics for trends (price trajectory, crime trends) embedded in text or tables.

**When specifying data-heavy views:**
- Define what data is compared and how
- Specify table structures: columns, alignment (left for text, right for numbers), sorting
- For trends, specify: time range, granularity, whether absolute or relative
- Reference the shared design system (Tufte/Few patterns are already in the CSS)
