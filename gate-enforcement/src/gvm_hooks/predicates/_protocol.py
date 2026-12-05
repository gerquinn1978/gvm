"""Canonical `Predicate` structural protocol (ADR-RA-006, ADR-RT-004).

Every built-in or custom predicate is duck-typed against this protocol.
**Conforming implementations may be either modules with module-level
callables OR class instances** \u2014 the runtime calls `predicate.evaluate(...)`
and `predicate.validate_config(...)` regardless of which surface backs the
attribute access. The `runtime_checkable` Protocol's `isinstance` check is
purely structural (attribute presence). The `self` parameters in the
declared methods are required by Python's Protocol declaration syntax for
instance-method shape but do NOT mandate a class-instance implementation
\u2014 module-level functions satisfy the structural check.

At manifest load (stage 4), the runtime verifies `evaluate` and
`validate_config` match the documented signatures via `inspect.signature`
\u2014 that check lands in P5-C03. This module owns the protocol definition.

The contract:
- `evaluate(event, config) -> PredicateResult` is a pure function. The
  authoritative forbidden-symbol list (no `time.*`, `random.*`, `socket`,
  `subprocess`, `os.environ`, etc.) is enforced by the AST lint in
  runtime-substrate ADR-RT-008 (lint lands in P5-C02). On missing required
  config keys, `evaluate` MUST raise `ConfigError` (defensive guard against
  callers that bypassed `validate_config`).
- `validate_config(config) -> None` raises `ConfigError` on malformed config
  (typed exception per ADR-CC-006).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from gvm_hooks._types import CanonicalEvent, PredicateResult


@runtime_checkable
class Predicate(Protocol):
    def evaluate(
        self, event: CanonicalEvent, config: Mapping[str, Any]
    ) -> PredicateResult: ...

    def validate_config(self, config: Mapping[str, Any]) -> None: ...
