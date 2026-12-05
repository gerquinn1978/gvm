"""Typed exception hierarchy — P2-C01.

Per ADR-RT-005 fail-closed semantics + spec line 556 declaration:
single base `GvmError`, six subclasses (one of which inherits via
ManifestError, not directly).

Consumers:
- P2-C02 manifest validator → ManifestError / ConfigError
- P2-C04 registry → RegistryCorruptError
- P3-C02 audit writer + P3-C04 rotation + P3-C04b query →
  AuditCorruptError / AuditLockError (all three raise the typed pair)
- P3-C01 `_platform` lock primitives → raise bare TimeoutError that
  the writer / rotation / query layers convert to AuditLockError
- P2-C08 dispatch + P3-C07 fire CLI → catch the hierarchy, map to
  audit outcomes + stderr (corruption diagnostic via
  `_audit_stderr.format_audit_corrupt_stderr`, P3-C06)

Brooks: one hierarchy. Hunt & Thomas: single source of truth for what
this framework can fail with. McConnell: AuditCorruptError carries
`failing_check` because verify_tail can fail in distinct ways
("read-failed", "tail-mismatch", etc.) and the operator needs to see
which one tripped on stderr.
"""

from __future__ import annotations

from pathlib import Path


class GvmError(Exception):
    """Root of the framework's error hierarchy.

    Inherits from ``Exception`` (not ``BaseException``) so dispatch's
    catch-all does not swallow ``KeyboardInterrupt`` / ``SystemExit``.
    """


class ManifestError(GvmError):
    """A SKILL.rules.toml manifest is malformed or invalid."""


class ConfigError(ManifestError):
    """A ``config.toml`` or predicate config is malformed or invalid.

    Per ADR-CC-006 (cross-cutting \u00a74.1): carries ``rule_name``,
    ``predicate_type``, ``field_name``, ``reason`` so consumers
    inspecting the typed exception can produce discriminating diagnostics
    (DR3-I9 / PB-06-BLIND). All four are optional with ``None`` defaults
    so callers raising ``ConfigError`` for non-predicate config (e.g.
    ``config.toml`` itself) can pass only the fields they have.

    The string message is constructed from whatever subset is supplied
    so that ``str(exc)`` always has actionable content even when fields
    are ``None``.
    """

    def __init__(
        self,
        message: str = "",
        *,
        rule_name: str | None = None,
        predicate_type: str | None = None,
        field_name: str | None = None,
        reason: str | None = None,
    ) -> None:
        # Compose the exception message: prefer the explicit `message`
        # argument (positional, used by config.py-style callers); else
        # synthesise from the structured fields.
        if message:
            text = message
        else:
            parts: list[str] = []
            if rule_name is not None:
                parts.append(f"rule={rule_name!r}")
            if predicate_type is not None:
                parts.append(f"predicate={predicate_type!r}")
            if field_name is not None:
                parts.append(f"field={field_name!r}")
            if reason is not None:
                parts.append(f"reason={reason!r}")
            text = "ConfigError: " + ", ".join(parts) if parts else "ConfigError"
        super().__init__(text)
        self.rule_name = rule_name
        self.predicate_type = predicate_type
        self.field_name = field_name
        self.reason = reason


class PromotionBlockedError(ManifestError):
    """A rule's warn→block promotion was refused at manifest-load stage 4
    because the LLM-actor visibility surface is not ready.

    Per cross-cutting ADR-CC-006 + runtime-substrate ADR-RT-017 (GE-34):
    raised when a rule's ``enforcement = "block"`` follows a previously-
    recorded ``"warn"`` for the same ``(skill_id, rule_name)`` pair AND
    ``~/.claude/gvm/config.toml``'s ``[visibility].surface_ready`` is not
    ``true``. Subclass of ``ManifestError`` so the stage-4 caller's
    existing ``except ManifestError`` catches it cleanly (same composition
    pattern as ``ConfigError``).

    Carries ``rule_name``, ``skill_id``, ``prior_enforcement`` (``"warn"``),
    ``proposed_enforcement`` (``"block"``), ``manifest_path``. The composed
    message ALWAYS includes the literal remediation command
    ``gvm-hooks visibility confirm-ready`` so the practitioner sees the
    fix path verbatim in stderr regardless of which caller formats the
    output.
    """

    def __init__(
        self,
        message: str = "",
        *,
        rule_name: str,
        skill_id: str,
        prior_enforcement: str,
        proposed_enforcement: str,
        manifest_path: Path,
    ) -> None:
        if message:
            text = message
        else:
            text = (
                f"warn→block promotion blocked: rule {rule_name!r} in skill "
                f"{skill_id!r} (manifest: {manifest_path}); "
                f"prior={prior_enforcement!r}, proposed={proposed_enforcement!r}; "
                f"visibility surface not ready (GE-34). "
                f"Run `gvm-hooks visibility confirm-ready` to enable promotion."
            )
        super().__init__(text)
        self.rule_name = rule_name
        self.skill_id = skill_id
        self.prior_enforcement = prior_enforcement
        self.proposed_enforcement = proposed_enforcement
        self.manifest_path = manifest_path


class EnforcementError(GvmError):
    """The configured enforcement function raised, OR predicate
    evaluation failure routed through enforcement.

    Per ADR-CC-006: carries ``rule_name``, ``event``, ``context_snapshot``
    so consumers inspecting the typed exception can correlate the
    enforcement failure with the originating rule + event payload.
    """

    def __init__(
        self,
        message: str = "",
        *,
        rule_name: str | None = None,
        event: str | None = None,
        context_snapshot: dict[str, object] | None = None,
    ) -> None:
        if message:
            text = message
        else:
            parts: list[str] = []
            if rule_name is not None:
                parts.append(f"rule={rule_name!r}")
            if event is not None:
                parts.append(f"event={event!r}")
            text = (
                "EnforcementError: " + ", ".join(parts) if parts else "EnforcementError"
            )
        super().__init__(text)
        self.rule_name = rule_name
        self.event = event
        self.context_snapshot = context_snapshot if context_snapshot is not None else {}


class AuditCorruptError(GvmError):
    """`verify_tail` detected a corrupt audit-log tail.

    Carries ``failing_check`` to discriminate which integrity check
    tripped (per runtime-substrate ADR-RT-006 step 7 / cross-cutting
    ADR-CC-006 enum). The dispatch caller
    routes this through ``_audit_stderr.format_audit_corrupt_stderr`` to
    produce the TC-GE-N8 stderr line (audit path + contract phrase
    naming the failing check), then exits 1 BLOCK. The discriminator
    ``shape:missing-<field>`` namespace is consumed by the formatter's
    translation table — new failing-check codes added here MUST be
    registered in ``_AUDIT_CORRUPT_PHRASES`` or they fall through to
    the generic fallback phrase (P3-C06).
    """

    def __init__(self, *, failing_check: str) -> None:
        super().__init__(f"audit corrupt: failing_check={failing_check}")
        self.failing_check = failing_check


class AuditLockError(GvmError, OSError):
    """The audit-writer's flock retry budget was exhausted (5× per
    ADR-RT-006 step 7 wrapper). Exit 1 BLOCK; surface to stderr.

    Also an `OSError` subclass (R34 I-1): the Windows lock primitive's
    size-ceiling check raises this from inside the GENERIC
    `_platform.acquire_*_lock` surface, which the Windows port wires
    into registry / contract-registry / global-rules / override-store
    paths whose handlers name only `OSError`-family tuples. The dual
    base routes the structured diagnostic through those existing
    handlers instead of letting it escape to generic catch-alls."""


class RegistryCorruptError(GvmError):
    """The ``registered-skills.json`` (or ``contract-registry.toml``)
    is malformed or unreadable. Stage-0/3 of dispatch fails closed."""


class BaselineFileCorruptError(GvmError):
    """A session ``BaselineFile`` JSON is malformed or violates the
    cross-skill-contracts §5.1 schema. Tail-check read fails closed —
    operators must see schema corruption (ADR-RT-010 fail-fast)."""
