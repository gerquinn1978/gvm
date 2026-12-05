# Domain Specialists — Tier 2a Reference Index

Load individual domain files based on what the project needs. Do not load this entire index into context.

## Activation Rules

Tier 2a specialists activate based on signals in the domain being specified. Load only the files whose activation signals match the current project. (Industry-domain specialists are Tier 2b — see `industry/` files.)

## Domain Files

| File | Experts | Activation Signal | ~Tokens |
|------|---------|-------------------|---------|
| `domain/diagramming.md` | Tufte, Fowler, Purchase, Ware | Specs contain diagrams | 2,000 |
| `domain/interaction-design.md` | Cooper, Krug | UI/UX requirements | 600 |
| `domain/data-presentation.md` | Tufte, Few | Data-heavy UI, dashboards, reports | 550 |
| `domain/layout-typography.md` | Muller-Brockmann, Bringhurst | Brochure spec, designed output | 400 |
| `domain/integration-patterns.md` | Hohpe, Woolf | Service integration, message passing | 500 |
| `domain/data-intensive.md` | Kleppmann | Data model spec, storage decisions | 400 |
| `domain/resilience-operations.md` | Nygard | External API dependencies, deployment | 400 |
| `domain/service-boundaries.md` | Newman | Multi-service architecture, API design | 400 |
| `domain/refactoring.md` | Fowler | Code smells, refactoring, enterprise patterns | 300 |
| `domain/legacy-code.md` | Feathers | Legacy codebase, testability, seams | 450 |
| `domain/security.md` | Anderson, Zalewski, Hoffman, OWASP | Auth, input handling, credentials | 1,000 |
| `domain/safety-engineering.md` | Shingo, Leveson | Enforcement gates, mistake-proofing, fail-closed design | 1,350 |
| `domain/accessibility.md` | Pickering, W3C WCAG, Deque | Frontend UI, forms, interactive components | 950 |
| `domain/dimensional-modelling.md` | Kimball, Ross | Analytical data models, data warehousing | 500 |
| `domain/user-documentation.md` | Baker, Podmajersky | User docs, help systems, microcopy | 800 |
| `domain/performance.md` | Gregg, Grigorik | Performance requirements, load testing | 750 |
| `domain/document-structure.md` | Minto | Document structure, business writing | 450 |
| `domain/presentation-design.md` | Atkinson, Duarte, Reynolds | Presentations, slide decks, keynotes | 1,250 |
| `domain/strategy.md` | Rumelt, Lafley & Martin, Osterwalder | Strategy documents, competitive analysis | 1,200 |
| `domain/newsletter.md` | Handley | Newsletters, email content, web copy | 450 |
| `domain/training.md` | Clark & Mayer, Dirksen | Training materials, instructional design | 1,000 |

## Loading Instructions

Load individual files using: `~/.claude/skills/gvm-design-system/references/domain/{filename}.md`

For tech-spec Phase 3: load `domain/diagramming.md` (always for specs) + domain files matching the project's requirements domains.
For code-review: load domain files matching the changed code's domain.
For doc-write: load `domain/document-structure.md` (always) + type-specific file (presentation-design, strategy, newsletter, or training).

<!-- GVM-ROSTER-INDEX:GENERATED-TABLE START - do not edit by hand -->
| File | Experts | Activation Signal | ~Tokens |
|------|---------|-------------------|---------|
| domain/accessibility.md | Heydon Pickering, W3C WCAG 2.1, Deque/axe-core | Accessibility, frontend forms, interactive components | 1741 |
| domain/data-intensive.md | Martin Kleppmann | Data model spec, storage decisions, consistency | 722 |
| domain/data-presentation.md | Stephen Few, Edward Tufte (data presentation) | Data-heavy UI, dashboards, reports | 896 |
| domain/diagramming.md | Edward Tufte, Martin Fowler (diagramming), Helen Purchase, Di Battista et al., Colin Ware | Specs containing diagrams | 4262 |
| domain/dimensional-modelling.md | Ralph Kimball, Margy Ross | Analytical data models, data warehousing | 989 |
| domain/document-structure.md | Barbara Minto | Document structure, business writing, executive communication | 749 |
| domain/integration-patterns.md | Gregor Hohpe, Bobby Woolf | Service integration, message passing | 1000 |
| domain/interaction-design.md | Alan Cooper, Steve Krug | Frontend spec, UI flows, navigation | 990 |
| domain/layout-typography.md | Josef Muller-Brockmann, Robert Bringhurst | Brochure spec, designed output | 783 |
| domain/legacy-code.md | Michael Feathers | Legacy assessment, testability, change risk | 679 |
| domain/newsletter.md | Ann Handley | Newsletters, email content, content marketing | 701 |
| domain/performance.md | Brendan Gregg, Ilya Grigorik | Performance requirements, scalability, web latency | 1241 |
| domain/presentation-design.md | Cliff Atkinson, Nancy Duarte, Garr Reynolds | Presentation content, slide decks, keynotes | 2060 |
| domain/refactoring.md | Martin Fowler | Code smells, refactoring, enterprise patterns | 582 |
| domain/resilience-operations.md | Michael Nygard | External API dependencies, deployment, graceful degradation | 636 |
| domain/safety-engineering.md | Shigeo Shingo, Nancy Leveson | Enforcement gates, mistake-proofing, fail-closed design, safety constraints | 1339 |
| domain/security.md | Ross Anderson, Michal Zalewski, Andrew Hoffman, OWASP | Authentication, input handling, credentials | 1912 |
| domain/service-boundaries.md | Sam Newman | Multi-service architecture, API design | 664 |
| domain/strategy.md | Richard Rumelt, A.G. Lafley & Roger Martin, Alexander Osterwalder | Strategy documents, strategic plans, value proposition | 2152 |
| domain/training.md | Ruth Colvin Clark & Richard E. Mayer, Julie Dirksen | Training materials, e-learning, instructional design | 1609 |
| domain/user-documentation.md | Mark Baker, Torrey Podmajersky | User documentation, help systems, microcopy | 1276 |
<!-- GVM-ROSTER-INDEX:GENERATED-TABLE END -->
