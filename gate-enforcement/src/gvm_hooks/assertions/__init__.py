"""Built-in tail-check assertion registry (P7-C07 onwards).

Mirrors ``gvm_hooks.predicates.REGISTRY``. P7-C07 ships only
``content-shape``. P7-C06 (`file-line-count`) and P7-C08
(`paired-files`) insert their entries alphabetically between the
sentinel markers when they land — same insertion-point convention used
for predicates, conflict-free under parallel branches (DR-I13).

Each registered module MUST expose:

- ``BASELINE_SHAPE: Literal["single", "full-mapping"]`` — read by
  ``_tail_check.run_all`` to choose dispatch shape (cross-skill-contracts
  §5.2).
- ``evaluate(...)`` — returns ``AssertionResult``. Signature depends on
  ``BASELINE_SHAPE`` (cross-skill-contracts §5.2):
  - ``"single"``: ``evaluate(event, config, baseline_state, *, artefact=...)``.
    ``artefact`` is keyword-only and present on assertions that read file
    content; the dispatcher discovers it via ``inspect.signature``
    (surfaced for /gvm-tech-spec — see ``specs/forward-notes.md §P7-C09``).
  - ``"full-mapping"`` (``paired_files``): ``evaluate(event, config,
    baselines, *, project_root: Path)`` — the whole baselines mapping plus
    the project root the assertion globs against (P7-C08).
- ``validate_config(config) -> None`` — raises ``ConfigError`` on
  malformed config.
"""

from __future__ import annotations

from types import ModuleType

from gvm_hooks.assertions import content_shape, file_line_count, paired_files

# <gvm-assertion-registry> SORTED INSERTION POINT
REGISTRY: dict[str, ModuleType] = {
    "content-shape": content_shape,  # P7-C07
    "file-line-count": file_line_count,  # P7-C06
    "paired-files": paired_files,  # P7-C08
}
# </gvm-assertion-registry>

__all__ = [
    "REGISTRY",
    "content_shape",
    "file_line_count",
    "paired_files",
]
