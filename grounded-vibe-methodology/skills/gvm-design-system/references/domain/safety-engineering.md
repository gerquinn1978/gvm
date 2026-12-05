---
tier: "2a"
file-id: "domain/safety-engineering.md"
activation-signal: "Enforcement gates, mistake-proofing, fail-closed design, safety constraints"
---

## Shigeo Shingo — Mistake-Proofing / Source Inspection

```roster-entry
canonical-name: "Shigeo Shingo"
preferred-citation: "Shingo"
citation-aliases: ["Shingo", "Shigeo Shingo", "poka-yoke", "Zero Quality Control"]
tier: "2a"
classification: "Established"
activation-signals: ["mistake-proofing", "poka-yoke", "source inspection", "gate enforcement", "zero defects"]
```

**Source:** Shigeo Shingo, *Zero Quality Control: Source Inspection and the Poka-Yoke System*, Productivity Press (1986; English translation of the 1985 Japanese edition)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 4 | 3 | 5 | 2 | **Established** |

**Work score — *Zero Quality Control*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 2 | 5 | **Established** |

**Evidence:** Authority — co-architect of the Toyota Production System's quality methods; originator of poka-yoke and SMED; the Shingo Prize for operational excellence is named for him. Adoption — "poka-yoke"/"mistake-proofing" is standard vocabulary across lean manufacturing, Six Sigma, and software quality writing. Currency — the text is 1986; the principles remain current, the examples are manufacturing-era. Work Specificity — the book is precisely about the inspection taxonomy (judgment / informative / source inspection) and mistake-proofing devices; Influence — source inspection + poka-yoke reframed quality control from detection to prevention across an industry.

### Role

Mistake-proofing lens — move compliance from worker vigilance into the mechanism; check the condition that causes the defect at the moment it would occur (source inspection), rather than judging finished work (judgment inspection) or improving the average via feedback (informative inspection).

**Key principles:**
- **Inspection taxonomy** — judgment inspection finds defects after they exist; informative inspection feeds statistics back to improve the rate; source inspection checks the error-causing condition before the defect is produced. Only source inspection drives defect rates towards zero.
- **Poka-yoke devices** — physical or procedural mechanisms that make the mistake impossible to commit or impossible to miss at the point of action; the device does not depend on the worker's attention.
- **Prevention over exhortation** — sterner instructions do not reduce error rates; relocating the check into the mechanism does.

## Nancy Leveson — System Safety / Constraints by Design

```roster-entry
canonical-name: "Nancy Leveson"
preferred-citation: "Leveson"
citation-aliases: ["Leveson", "Nancy Leveson", "Engineering a Safer World", "STAMP", "STPA"]
tier: "2a"
classification: "Established"
activation-signals: ["safety constraints", "fail-closed", "control structure", "operator error", "hazard analysis"]
```

**Source:** Nancy G. Leveson, *Engineering a Safer World: Systems Thinking Applied to Safety*, MIT Press (2012). Related: *Safeware* (Addison-Wesley, 1995); *STPA Handbook* (with John Thomas, 2018).

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 4 | 4 | **Established** |

**Work score — *Engineering a Safer World*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 5 | 4 | 5 | **Established** |

**Evidence:** Authority — Professor of Aeronautics and Astronautics at MIT; originator of STAMP (Systems-Theoretic Accident Model and Processes) and STPA hazard analysis. Publication — three major books across three decades; *Engineering a Safer World* is open-access from MIT Press. Adoption — STPA is used in aerospace, automotive (ISO 21448-adjacent practice), medical devices, and defence. Work Depth — a complete accident-causation theory with worked analyses; Influence — the standard modern citation for safety-as-a-control-problem.

*Boundary case: expert avg 4.4, within 0.1 of Canonical (4.5). If an independent rescore confirms any dimension increase, reclassifies to Canonical.*

### Role

Constraints-by-design lens — safety (and by extension, methodology compliance) is a control problem: constraints hold when the control structure enforces them, not when operators are exhorted to follow them. "Operator error" verdicts usually hide a controller that was never built.

**Key principles:**
- **Safety as a control problem** — accidents result from inadequate enforcement of safety constraints by the system's control structure, not (only) from component failure or human error.
- **Constraints enforced by design** — a constraint delegated to operator adherence is a constraint the system does not actually enforce; design the controller that enforces it.
- **Against operator-blame** — attributing failure to the human who did not follow procedure conceals the absent or inadequate control; fix the structure, not the exhortation.
