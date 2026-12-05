---
schema_version: 1
---
# Boundaries

| name | type | chosen_provider | real_call_status | test_credentials_location | cost_model | sla_notes | production_sandbox_divergence |
|---|---|---|---|---|---|---|---|
| claude-code-hook-stdin | other | Claude Code hook protocol (PreToolUse, PostToolUse) | wired | n/a (stdin payload) | $0 (local IPC) | best-effort (host-process lifecycle) | n/a |
| audit-jsonl-write | filesystem | local POSIX filesystem (GVM_AUDIT_PATH) | wired | n/a (no auth) | $0 | n/a (synchronous local write) | n/a |
| manifest-toml-read | filesystem | local POSIX filesystem (GVM_MANIFEST_PATH) | wired | n/a (no auth) | $0 | n/a | n/a |
| artefact-existence-probe | filesystem | local POSIX filesystem (Path.exists / Path.glob) | wired | n/a (no auth) | $0 | n/a | n/a |
| env-var-config | other | OS environment (GVM_MANIFEST_PATH, GVM_AUDIT_PATH) | wired | n/a (process env) | $0 | n/a | n/a |

## Changelog

| Date | Change | Rationale |
|---|---|---|
| 2026-05-15 | Initial registry. 5 boundaries, all wired, all exercised by tests/integration/test_smoke_mvp1.py (P1-C08). | Gate-enforcement is a pure-local CLI tool; no HTTP / DB / cloud SDK / email. The Claude Code hook protocol is the only "external" boundary; filesystem + env-vars are its substrate. |
