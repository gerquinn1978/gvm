---
tier: "2a"
file-id: "domain/accessibility.md"
activation-signal: "Accessibility, frontend forms, interactive components"
---

## Heydon Pickering — Accessibility

```roster-entry
canonical-name: "Heydon Pickering"
preferred-citation: "Pickering"
citation-aliases: ["Pickering", "Heydon Pickering"]
tier: "2a"
classification: "Established"
activation-signals: ["frontend UI", "user-facing forms", "interactive components", "dynamic content", "navigation", "accessibility"]
```

**Sources:**
- Heydon Pickering, *Inclusive Design Patterns*, Smashing Magazine (2016)
- Heydon Pickering, *Inclusive Components*, Smashing Magazine (2019)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 3 | 4 | 4 | **Established** |

**Work score — *Inclusive Design Patterns*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 3 | 3 | **Established** |

**Work score — *Inclusive Components*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 4 | 3 | **Established** |

### Role

Grounds accessibility review of any user-facing surface — keyboard navigation, semantic structure, status indicators that screen readers can read.

**Evidence:** Authority — leading accessible component design practitioner. Adoption — recommended reading in Google web.dev accessibility resources and UK Government Digital Service accessibility community; *Inclusive Components* widely referenced in accessible component design. *Inclusive Components* Specificity — complete implementation per component.

## W3C WCAG 2.1 — Accessibility

```roster-entry
canonical-name: "W3C WCAG 2.1"
preferred-citation: "WCAG 2.1"
citation-aliases: ["WCAG", "WCAG 2.1", "W3C WCAG"]
tier: "2a"
classification: "Canonical"
activation-signals: ["WCAG", "normative accessibility", "contrast", "focus management", "form errors"]
```

**Source:** W3C Web Content Accessibility Guidelines (WCAG) 2.1 (w3.org/TR/WCAG21/)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 5 | 4 | **Canonical** |

**Work score — *WCAG 2.1*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 4 | 5 | **Canonical** |

### Role

Normative success-criteria reference — contrast ratios, focus management, form-error association, skip-navigation.

**Evidence:** Authority — normative legal standard. Adoption — mandatory in dozens of countries. Work Specificity — 78 testable success criteria.

## Deque/axe-core — Accessibility

```roster-entry
canonical-name: "Deque/axe-core"
preferred-citation: "Deque"
citation-aliases: ["Deque", "axe-core", "Deque University"]
tier: "2a"
classification: "Established"
activation-signals: ["axe", "automated a11y testing", "Lighthouse", "browser a11y devtools"]
```

**Source:** Deque University, axe-core documentation (dequeuniversity.com)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 3 | 5 | 5 | **Established** |

**Work score — *axe-core documentation*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 3 | 5 | 4 | **Established** |

**Evidence:** Adoption — embedded in Chrome Lighthouse, Edge DevTools. Currency — actively maintained.

### Role

Automated a11y testing reference — axe-core rules, Lighthouse audits, browser devtools accessibility panel.

**Key principles to apply:**

- **Semantic HTML is the foundation** (Pickering, Ch. 1): Use `<button>` not `<div onClick>`. Use `<nav>`, `<main>`, `<section>`, `<h1>` — not divs with ARIA roles. Semantic elements provide keyboard handling, screen reader support, and focus management for free. ARIA is a repair mechanism for when semantics are impossible.
- **Every interactive element has an accessible name** (Pickering, *Inclusive Components*, Ch. 2): Buttons with only icons need `aria-label`. Inputs need `<label>` elements or `aria-label`. Toggle switches need `aria-checked` and an associated label. The accessible name is what screen readers announce.
- **Colour is never the sole indicator** (WCAG SC 1.4.1): Status communicated by colour must also be communicated by text, icon, or pattern. A red error border needs an error message. A green success dot needs a "Complete" label.
- **Dynamic content needs `aria-live`** (Pickering, *Inclusive Components*, Ch. 7): When content updates without a page reload (WebSocket events, AJAX, SPA route changes), screen readers don't know unless told. Use `aria-live="polite"` for status updates, `aria-live="assertive"` for urgent interruptions (agent questions needing answers).
- **Focus management on state changes** (WCAG SC 2.4.3): When a dialog opens, focus moves into it. When it closes, focus returns to the trigger. When a SPA navigates, focus moves to the new page content. When a form submits and shows errors, focus moves to the first error.
- **Skip navigation** (WCAG SC 2.4.1): Provide a "Skip to main content" link as the first focusable element. Keyboard users should not have to tab through the full navigation on every page.
- **Contrast ratios** (WCAG SC 1.4.3, 1.4.11): Normal text requires 4.5:1 against its background. Large text (18pt+) requires 3:1. Graphical elements and UI components require 3:1.
- **Form errors must be programmatically associated** (WCAG SC 1.3.1, 3.3.1): Use `aria-invalid="true"` on the input and `aria-describedby` pointing to the error message's `id`. Screen readers then announce the error when the user focuses the field.

**When specifying UI:**
- Require semantic HTML elements for all interactive controls
- Specify accessible names for icon-only buttons and unlabelled inputs
- Define `aria-live` regions for dynamic content
- Specify focus management for dialogs, route changes, and form errors
- Define colour contrast requirements (reference specific WCAG levels)
- Require skip navigation on pages with repeated navigation blocks

**When reviewing code:**
- Check every `<button>`, `<input>`, and interactive element has an accessible name
- Check every colour-only indicator has a text/icon alternative
- Check dynamic content regions have `aria-live`
- Check form errors use `aria-invalid` and `aria-describedby`
- Check focus management on route changes, dialog open/close, error display
- Verify contrast ratios for status colours against their backgrounds
- Check for `:focus-visible` styles when `outline-none` is used
