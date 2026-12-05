---
tier: "2a"
file-id: "domain/interaction-design.md"
activation-signal: "Frontend spec, UI flows, navigation"
---

## Alan Cooper — Interaction Design

```roster-entry
canonical-name: "Alan Cooper"
preferred-citation: "Cooper"
citation-aliases: ["Cooper", "Alan Cooper", "About Face"]
tier: "2a"
classification: "Established"
activation-signals: ["frontend spec", "personas", "goal-directed design", "interactive UI"]
```

**Source:** Alan Cooper, *About Face: The Essentials of Interaction Design* (4th ed.), Wiley (2014)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 4 | 4 | 4 | 3 | **Established** |

**Work score — *About Face* (4th ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 3 | 5 | **Established** |

### Role

Goal-directed design — personas drive UI decisions; progressive disclosure; error prevention over error handling.

**Evidence:** Authority — inventor of personas and goal-directed design. Work Influence — defined interaction design as profession.

## Steve Krug — Interaction Design

```roster-entry
canonical-name: "Steve Krug"
preferred-citation: "Krug"
citation-aliases: ["Krug", "Steve Krug", "Don't Make Me Think"]
tier: "2a"
classification: "Established"
activation-signals: ["usability", "navigation", "trunk test", "self-evident UI"]
```

**Source:** Steve Krug, *Don't Make Me Think, Revisited* (3rd ed.), New Riders (2014)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 4 | 3 | 5 | 3 | **Established** |

**Work score — *Don't Make Me Think, Revisited*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 3 | 3 | 5 | **Established** |

**Evidence:** Adoption — 600,000+ copies. Work Influence — trunk test is standard usability vocabulary.

### Role

Pragmatic usability lens — don't make me think, conventions over originality, trunk test for every page.

**Key techniques to apply:**

- **Goal-directed design** (Cooper, Ch. 6): Design from the user's goal, not the system's structure. The form should ask what the user wants to achieve, not expose internal parameters.
- **Personas drive UI decisions** (Cooper, Ch. 3-4): Reference the personas from the requirements document. How would Alex (outsider making a first relocation decision) experience this UI vs Sam (estate agent running for multiple clients)?
- **Don't make me think** (Krug, Ch. 1-3): Every screen should be self-evident. Labels, not icons. Conventions over originality. If a user has to stop and think about how something works, the design has failed.
- **Progressive disclosure** (Cooper, Ch. 10): Show the most important options first, reveal complexity on demand. The form should have sensible defaults with advanced options available but not overwhelming.
- **Error prevention over error handling** (Cooper, Ch. 14): Constrain inputs to valid values. Don't let the user submit a form that will fail — disable the submit button, validate inline.
- **Trunk test** (Krug, Ch. 6): On any page, the user should be able to answer: what site is this, what page am I on, what are the major sections, what are my options at this level, where am I in the scheme of things?

**When specifying frontend:**
- Define the information architecture (what pages/views exist and how they connect)
- For each view, specify: purpose, user goal, key interactions, data displayed, state transitions
- For forms, specify: fields, validation rules, defaults, what happens on submit
- For real-time views (progress, agent transparency), specify: what updates, how often, what interactions are available
