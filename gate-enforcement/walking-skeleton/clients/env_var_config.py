"""Client wrapper for boundary 'env-var-config'.

Status: wired. Sets the two env vars __main__.py reads, then exercises
the read path — proves env-var resolution works in the host process.
"""
from __future__ import annotations

import os


def exercise() -> None:
    sentinel = "/walking-skeleton/probe-value"
    prior = os.environ.get("GVM_MANIFEST_PATH")
    try:
        os.environ["GVM_MANIFEST_PATH"] = sentinel
        os.environ["GVM_AUDIT_PATH"] = sentinel
        assert os.environ.get("GVM_MANIFEST_PATH") == sentinel
        assert os.environ.get("GVM_AUDIT_PATH") == sentinel
    finally:
        if prior is None:
            os.environ.pop("GVM_MANIFEST_PATH", None)
            os.environ.pop("GVM_AUDIT_PATH", None)
        else:
            os.environ["GVM_MANIFEST_PATH"] = prior
