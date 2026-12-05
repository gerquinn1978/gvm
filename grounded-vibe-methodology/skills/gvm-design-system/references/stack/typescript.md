---
tier: "3"
file-id: "stack/typescript.md"
activation-signal: "TypeScript frontend specs, React patterns"
---

## Dan Abramov — React Patterns

```roster-entry
canonical-name: "Dan Abramov"
preferred-citation: "Abramov"
citation-aliases: ["Abramov", "Dan Abramov", "React core team", "react.dev", "overreacted.io"]
tier: "3"
classification: "Canonical"
activation-signals: ["React", "component composition", "server components", "useEffect synchronisation"]
```

**Sources:**
- React official documentation (react.dev), especially "Thinking in React" and "Server Components"
- Dan Abramov, blog posts on React philosophy (overreacted.io)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 4 | 4 | 5 | 5 | **Canonical** |

**Work score — react.dev:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 5 | 5 | **Canonical** |

**Work score — overreacted.io:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 3 | 5 | 3 | 4 | **Established** |

### Role

React philosophy lens — component composition, server/client split, state lifting, effects as synchronisation.

**Evidence:** Authority — React core team; co-authored Hooks; led react.dev. Adoption — React dominant frontend framework. Work(react.dev) Currency — maintained for React 18/19.

## Kent C. Dodds — Testing & Component Patterns

```roster-entry
canonical-name: "Kent C. Dodds"
preferred-citation: "Dodds"
citation-aliases: ["Dodds", "Kent C. Dodds", "Testing Library", "Epic React"]
tier: "3"
classification: "Established"
activation-signals: ["React Testing Library", "test user behaviour", "compound components", "custom hooks"]
```

**Sources:**
- Kent C. Dodds, *Testing Library* (testing-library.com)
- Kent C. Dodds, *Epic React* workshop series

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 3 | 5 | 4 | **Established** |

**Work score — Testing Library:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 5 | 5 | **Canonical** |

**Work score — Epic React:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 4 | 3 | **Established** |

### Role

React testing & component-patterns lens — test user behaviour not implementation, compound components, custom hooks.

**Evidence:** Adoption — 18M+ weekly npm downloads. Work(TL) Influence — displaced Enzyme.

## Robin Wieruch — React Ecosystem

```roster-entry
canonical-name: "Robin Wieruch"
preferred-citation: "Wieruch"
citation-aliases: ["Wieruch", "Robin Wieruch", "Road to React"]
tier: "3"
classification: "Established"
activation-signals: ["data fetching", "TanStack Query", "state management", "feature-based structure"]
```

**Sources:**
- Robin Wieruch, *The Road to React* (2024)
- Robin Wieruch, blog posts (robinwieruch.de)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 3 | 3 | 4 | 3 | 5 | **Established** |

**Work score — *The Road to React* (2024):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 3 | 5 | 3 | **Established** |

### Role

React ecosystem lens — data-fetching patterns, state-management choice, feature-based project structure.

**Evidence:** Currency — 2024; annually updated.

## Dan Vanderkam — TypeScript

```roster-entry
canonical-name: "Dan Vanderkam"
preferred-citation: "Vanderkam"
citation-aliases: ["Vanderkam", "Dan Vanderkam", "Effective TypeScript"]
tier: "3"
classification: "Established"
activation-signals: ["TypeScript types", "discriminated unions", "avoid any", "narrow types"]
```

**Source:** Dan Vanderkam, *Effective TypeScript* (2nd ed.), O'Reilly (2024)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 5 | 3 | 4 | 5 | **Established** |

**Work score — *Effective TypeScript* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 5 | 5 | 5 | **Canonical** |

### Role

TypeScript type-discipline lens — types as documentation, narrow types, avoid any, discriminated unions.

**Evidence:** Publication — O'Reilly 2nd ed 2024. Work Specificity — 83 actionable items. Work Depth — comprehensive type system. Work Currency — TypeScript 5.x.

**Activation signals:** TypeScript frontend specs, React patterns, component composition, server vs client components, React testing, TypeScript type discipline

**Key principles to apply in specs:**
- **Component composition** (Abramov, docs: Thinking in React): Break UI into a component hierarchy based on the single responsibility principle.
- **Server vs Client Components** (Abramov, docs: Server Components): Default to server components. Use client components only for interactivity.
- **State lifting** (Abramov, docs: Managing State): State should live at the lowest common ancestor of the components that need it.
- **Unidirectional data flow** (Abramov): Data flows down through props, events flow up through callbacks.
- **Effects are for synchronisation** (Abramov, docs: Synchronizing with Effects): useEffect is for syncing with external systems, not for derived state or event handling.
- **Test user behaviour, not implementation** (Dodds, Testing Library philosophy): Tests should interact with components the way users do — find by role, label, text.
- **Render, then assert** (Dodds, Testing Library): render with props, simulate user interaction, assert on the result.
- **Compound components** (Dodds, Epic React): For complex UI elements, use the compound component pattern.
- **Custom hooks for shared logic** (Dodds, Epic React): Extract shared stateful logic into custom hooks.
- **Data fetching patterns** (Wieruch): TanStack Query (React Query) for server state, or SWR.
- **State management** (Wieruch): For most apps, React's built-in state + context is sufficient. Zustand for complex client state.
- **Project structure** (Wieruch): Feature-based organisation over layer-based.
- **Types as documentation** (Vanderkam, Items 1-5): TypeScript types are the spec's API contracts made executable.
- **Prefer interfaces over type aliases** (Vanderkam, Item 13): For object shapes that others will extend, use interfaces.
- **Narrow types** (Vanderkam, Items 22-23): Use discriminated unions and literal types rather than broad types.
- **Avoid any** (Vanderkam, Items 38-43): `unknown` is almost always better than `any`.
