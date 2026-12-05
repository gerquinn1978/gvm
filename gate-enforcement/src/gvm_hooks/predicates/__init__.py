"""Built-in predicate registry (P4-C01..C08).

Each P4 chunk inserts its registration line ALPHABETICALLY between the
sentinel markers below. Sort order is deterministic; concurrent parallel
branches merge by alphabetical sort, conflict-free per DR-I13.

P4-C01 lands the scaffold + `tool-sequence` AND a forward-line for
`artefact-existence` (the P1-C06 stub already satisfies the structural
Predicate protocol; P4-C03 will replace the underlying module wholesale,
but the registry line need not move).
"""

from __future__ import annotations

from gvm_hooks.predicates import (
    artefact_existence,
    citation_extraction,
    content_shape,
    paired_file,
    parallel_dispatch,
    roster_validation,
    session_presence,
    side_effect,
    tool_sequence,
    triage_bypass,
)
from gvm_hooks.predicates._protocol import Predicate

# <gvm-predicate-registry> SORTED INSERTION POINT
REGISTRY: dict[str, Predicate] = {
    "artefact-existence": artefact_existence,  # P4-C03 (stub from P1-C06)
    "citation-extraction": citation_extraction,  # P4-C07
    "content-shape": content_shape,  # P4-C04
    "paired-file": paired_file,  # P4-C06
    "parallel-dispatch": parallel_dispatch,  # P4-C05
    "roster-validation": roster_validation,  # P35-C01
    "session-presence": session_presence,  # P4-C01c
    "side-effect": side_effect,  # P4-C02
    "tool-sequence": tool_sequence,  # P4-C01
    "triage-bypass": triage_bypass,  # P4-C08
}
# </gvm-predicate-registry>

__all__ = [
    "REGISTRY",
    "artefact_existence",
    "citation_extraction",
    "content_shape",
    "paired_file",
    "parallel_dispatch",
    "roster_validation",
    "session_presence",
    "side_effect",
    "tool_sequence",
    "triage_bypass",
]
