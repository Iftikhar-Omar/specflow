# Security and trust boundaries — 0.4

> **Current state:** see `docs/CURRENT-STATE.md` (0.9). Version sections below are history.


Use this reference with trusted local repositories and one coordinating operating-system user. Bind only to loopback. It is not a hosted multiuser service or an OS sandbox.

Tests, build scripts, procedural macros, and tool configuration can execute code as your user. A linked checkout separates ordinary edits; it cannot prevent hostile code reading credentials or writing elsewhere. Use external isolation for unfamiliar repositories.

Local API operations validate the session token, Host/Origin, JSON body, task revision, scope, and relevant source state. They do not lock arbitrary external editors or compilers. Keep external writers stopped during acceptance and confirmed cleanup.

Automatic candidate deletion is restricted to eligible clean accepted work. Manual cleanup uses a short-lived, single-use exact-path plan. Unknown/active/blocked/locked candidates are preserved; eligible retained source is copied before removal. Git refusal is not bypassed with raw deletion. Only the reviewed managed cache root can be recursively cache-deleted.

The file/path protections are not a complete secret scanner. Review packets before sending source to a model. Provider APIs, remote uploads, deployment, and tenant administration are not implemented.

Git and the ledger do not share one atomic transaction. Interrupted work is blocked for inspection; no exhaustive crash recovery or filesystem race protection is claimed. See TEST-REPORT.md for actual evidence and platform gaps.

No private reporting address or security response SLA is established by this initial source package. Before public deployment of a fork, its maintainer should provide a private reporting channel. Never put credentials, customer information, or somebody else's private source into a public issue.


## 0.5 additions
- Automatic mode sends task files to a third-party provider only after per-project consent; packets containing recognizable secrets are never sent. The scan is pattern-based and will miss some secrets.
- The API key is read from the environment, never written to disk or logs, and not passed to project checks.
- A model can still write plausible but wrong code, including in HIGH-risk files. The acknowledgement box is a speed bump, not a review.


## 0.7 additions
- CLI agents are started without a shell, in an empty temporary folder, with only PATH/HOME-style variables (plus any you list in `env_passthrough`). A CLI agent that loads your own global settings or hooks may still behave beyond what SpecFlow intends; check its documentation.
- Provider errors never include request headers. `specflow.models.json` holds no secrets; do not put keys in it.
