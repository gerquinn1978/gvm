"""CLI entry-point modules.

P3-C07 introduces this package to house the MVP-1 tracer-bullet
`fire` entry. The full 8-stage `dispatch` entry continues to live in
`gvm_hooks.runtime` (called via `__main__._cmd_dispatch`); the `cli/`
package is the home for any future thin user-facing entries that
should not pull in the dispatch pipeline at import time (cold-start
budget per runtime-substrate ADR-RT-001).
"""
