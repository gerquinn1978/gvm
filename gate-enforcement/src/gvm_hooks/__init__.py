"""gvm-hooks runtime package.

`__version__` is read by `_audit_record.py` and stamped into every audit
record's `runtime_version` field. Single-sourced from package metadata
when installed (R9 I-1 fix \u2014 was previously diverging from
`pyproject.toml`'s `0.1.0`); falls back to a literal when the package
is run from source without installation (e.g. via PYTHONPATH).
"""

from importlib.metadata import PackageNotFoundError, version as _pkg_version

try:
    __version__ = _pkg_version("gvm-hooks")
except PackageNotFoundError:
    # Source-only execution path (PYTHONPATH-driven); keep in sync with
    # pyproject.toml's `[project] version` field manually until install.
    __version__ = "0.1.0"
