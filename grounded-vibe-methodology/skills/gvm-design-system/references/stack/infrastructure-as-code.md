---
tier: "3"
file-id: "stack/infrastructure-as-code.md"
activation-signal: "Cloud infrastructure, Terraform, IaC"
---

## Yevgeniy Brikman — Infrastructure as Code

```roster-entry
canonical-name: "Yevgeniy Brikman"
preferred-citation: "Brikman"
citation-aliases: ["Brikman", "Yevgeniy Brikman", "Terraform Up and Running", "Gruntwork"]
tier: "3"
classification: "Established"
activation-signals: ["Terraform", "infrastructure as code", "state management", "modules", "environment isolation"]
```

**Source:** Yevgeniy Brikman, *Terraform: Up and Running* (3rd ed.), O'Reilly (2022)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 5 | 3 | 4 | 4 | **Established** |

**Work score — *Terraform: Up and Running* (3rd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 4 | 5 | **Canonical** |

**Evidence:** Authority — co-founder Gruntwork; former LinkedIn, TripAdvisor; active speaker and blogger. Publication — O'Reilly top-tier. Breadth — Terraform-focused; narrower domain. Adoption — de facto Terraform learning resource; Gruntwork modules used by hundreds of companies; referenced in HashiCorp's own learning resources. Currency — 3rd ed. 2022, Terraform 1.x. Work Specificity — modules, state management, testing, team workflows each treated as discrete practice. Work Influence — most recommended Terraform book.

### Role

Infrastructure-as-code lens — IaC discipline, state management, modules as units of reuse, environment isolation.

**Key principles to apply in specs:**
- **Infrastructure as code** (Ch. 1): Define all infrastructure in version-controlled code. The spec should reference the IaC tool and repository location; no manual console configuration.
- **State management** (Ch. 3): Remote state with locking is the critical complexity. The spec should define the state backend and workspace isolation strategy.
- **Modules as the unit of reuse** (Ch. 4): Modules should be small, composable, and independently versionable.
- **Testing infrastructure code** (Ch. 9): Validate with `terraform plan` in CI, policy-as-code (Sentinel/OPA) for guardrails, and integration tests against ephemeral environments.
- **Environment isolation** (Ch. 3, 5): Separate environments via workspaces or directory structure, never via manual configuration drift.
