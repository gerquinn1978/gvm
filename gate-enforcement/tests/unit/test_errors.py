"""P2-C01 — typed exception hierarchy per ADR-RT-005 / spec line 556.

Internal-helper chunk: tests instantiation, inheritance, message
round-trip, and the discriminating field on AuditCorruptError.
"""

from __future__ import annotations

import pytest

from gvm_hooks.errors import (
    AuditCorruptError,
    AuditLockError,
    ConfigError,
    EnforcementError,
    GvmError,
    ManifestError,
    RegistryCorruptError,
)


def test_GvmError_is_an_Exception_not_BaseException() -> None:
    # BaseException catches KeyboardInterrupt / SystemExit; dispatch's
    # catch-all must not swallow those — so GvmError must root at Exception.
    assert issubclass(GvmError, Exception)
    assert not issubclass(GvmError, BaseException) or issubclass(
        Exception, BaseException
    )  # the second clause is trivially true; the first should hold


@pytest.mark.parametrize(
    "cls",
    [
        ManifestError,
        ConfigError,
        EnforcementError,
        AuditLockError,
        RegistryCorruptError,
    ],
)
def test_subclass_inherits_from_GvmError(cls: type[GvmError]) -> None:
    assert issubclass(cls, GvmError)


def test_AuditCorruptError_inherits_from_GvmError() -> None:
    # Tested separately because it has a non-default __init__.
    assert issubclass(AuditCorruptError, GvmError)


def test_ConfigError_inherits_from_ManifestError() -> None:
    # Spec line 556: ConfigError(ManifestError). Three-level chain matters
    # because callers may catch ManifestError to handle both manifest +
    # config violations uniformly.
    assert issubclass(ConfigError, ManifestError)
    assert issubclass(ConfigError, GvmError)


def test_message_round_trips_through_str() -> None:
    err = ManifestError("malformed TOML at line 7")
    assert str(err) == "malformed TOML at line 7"


def test_AuditCorruptError_carries_failing_check_field() -> None:
    err = AuditCorruptError(failing_check="read-failed")
    assert err.failing_check == "read-failed"


def test_AuditCorruptError_failing_check_is_keyword_only() -> None:
    # Per spec line 241: callers always raise with `failing_check=...`.
    # Positional misuse should fail loudly at construction.
    with pytest.raises(TypeError):
        AuditCorruptError("read-failed")  # type: ignore[misc]


def test_AuditCorruptError_str_includes_failing_check() -> None:
    # The audit machinery surfaces the reason to stderr; failing_check
    # must appear in str() so the operator sees which check tripped.
    err = AuditCorruptError(failing_check="tail-mismatch")
    assert "tail-mismatch" in str(err)


def test_each_error_class_is_independently_raisable() -> None:
    for cls, kwargs in [
        (GvmError, {}),
        (ManifestError, {}),
        (ConfigError, {}),
        (EnforcementError, {}),
        (AuditLockError, {}),
        (RegistryCorruptError, {}),
    ]:
        with pytest.raises(cls):
            raise cls("test", **kwargs)
    with pytest.raises(AuditCorruptError):
        raise AuditCorruptError(failing_check="probe")
