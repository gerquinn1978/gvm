## Rule N — <short imperative title>

**Statement:** <one-sentence imperative, in present tense, using exactly one contract verb from the allowed set: MUST, SHALL>

**When it fires (event):** <`PreToolUse:Read` | `PostToolUse:Write` | `Stop` | ... or judgement-only>

**Predicate type:** <one of the eight built-in types | `custom:<dotted.path>` | judgement-only>

**Enforcement:** <`block` | `warn` | judgement-only>

**Rationale:** <2-3 sentences explaining the failure mode this rule prevents>

**Examples:**
- ✓ <a passing example>
- ✗ <a failing example that triggers the rule>

**Judgement-only marker (if applicable):**
> This rule requires human judgement and is not mechanically enforceable. The migration tool will record it as a comment, not a rule.
