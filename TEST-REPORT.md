# Verification report — SpecFlow Reference 0.4

> **Current state:** see `docs/CURRENT-STATE.md` (0.9). Version sections below are history.


Date: 2 November 2026. Actual local environment: Linux, Python 3.12.14, SQLite 3.53.1, Git 2.51.1.

## Input evidence

The supplied v0.2 ZIP's 16 manifest entries matched their file bytes. Its unchanged suite ran 41 tests and passed here. That confirms those cases, not the blanket claim that every safety invariant held.

Five additional original-code behaviors were reproduced in disposable repositories: unknown-folder deletion by prune; bypassing a Git worktree lock via recursive-delete fallback; pruning blocked work; accepting a valid prefix of a truncated structured reply; and exporting changed live bytes under an earlier source commit.

## Upgrade evidence

The v0.4 suite contains 68 tests. It is run against the source tree and again against the extracted release archive. TEST-OUTPUT.txt contains the source-tree run. The accompanying review records the independent extracted-archive rerun. The release manifest identifies the packaged bytes.

Inherited cleanup tests were adapted to the mandatory preview/confirmation protocol; the environment fixture now restores its temporary variables. New coverage includes:

- Preservation of unknown, blocked, active, locked, and symlinked cleanup targets.
- Exact-plan requirement, expiration, single use, stale-plan rejection, and external-writer acknowledgement.
- Recovery-copy preservation of manual files before failed-candidate removal; Git refusal reporting without raw deletion fallback.
- Successful local acceptance surviving optional cleanup failure.
- Complete structured-response parsing, final-newline behavior, duplicate metadata/JSON rejection, and fenced task import.
- Exact committed history despite a same-size live mutation; separate whole-project/module latest pointers.
- Canonical relative module scopes and covering all write paths.
- Nonempty discovered Python suites; detection of staged-tree changes during checks.
- A valid planner check example, a clear instruction/packet boundary, and additive upgrade of retained v0.2 task/candidate state.
- Authenticated HTTP cleanup preview/execution alongside the inherited Host/Origin/token tests.

Existing coverage still exercises candidate staging, preimage/scope/revision checks, serialized submission, dependency checks, instance locking, ordinary readable history and recovery, cancellation/timeouts, and preservation of authored STATE.md.

Frontend JavaScript and the optional browser-smoke script receive syntax checks. Syntax and HTTP behavior are not browser interaction evidence.

## Unverified boundaries

No Chromium executable is installed, so browser rendering, button click-through, mobile layout, clipboard behavior, and accessibility interaction were not exercised. Rust/Cargo are absent; preserving environment keys is configuration coverage, not proof of an actual Rust build. Python 3.11, Windows, and macOS were not executed here.

No OS sandbox, security certification, exhaustive crash/race proof, full filesystem retention solution, paid model adapter, production deployment, tenant database, or external process-discovery service is provided. Cleanup requires external writers to remain stopped. Partial interruptions are visibly blocked for assisted recovery.

Apparent removal size is not net disk-space reclamation. Source recovery copies consume space, and unrelated disk activity can affect free-space observations.

More passing tests do not prove every behavior correct. This report records specific evidence and remaining gaps.


## 0.5
91 tests pass (Linux, Python 3.12.3, Git 2.43). New coverage: risk tiers, secret scan, EOL matching, autopilot (happy path, repair, retry, give-up, secrets, consent, provider error, CRLF), high-risk gate, recovery, provider adapter against a local fake HTTP API (headers, retries, truncation, budget, corrupt ledger, key not leaked), doctor/init. Also smoke-tested: CLI, live server `/api/state`, and `node --check` on the UI script.
Not covered: real provider API, browser clicking, Windows/macOS, Python 3.11, real Rust builds.


## 0.6
106 tests pass (Linux, Python 3.13). New: CodeDNA/graph, plan validation and materialization, reply extraction, full greenfield pipeline with fake AI (bounded context, approval gate, CodeDNA, STEPS/DEVLOG, accept, per-module versions, restore, sister-product export), shift-left rejection, circuit breaker, copy/paste mode and manual override, checkpoint failure + undo, secret blocking, brownfield scan/propose/clean and cockpit import, Workflow 1 copy/paste with plan repair, cockpit HTTP. Smoke: 20 concurrent agents over 72 jobs, no leftover worktrees; live cockpit page and `node --check` on its script.
Not covered: real provider, Rust/Turso end to end, browser clicking, Windows/macOS.


## 0.7
121 tests pass (Linux, Python 3.13). New: spec format rules and digest, OpenAI-compatible adapter against a local fake server, CLI adapter against a fake agent (empty scratch folder, no inherited secrets, error/limit/cancel), router config validation and plain-language problems, escalation (cheap model fails 3 times, strong model fixes on attempt 4 and sees the failed code), consent gate.
Not covered: real DeepSeek/Anthropic calls, real `claude`/`codex` CLIs, their rate limits and terms.


## 0.8
131 tests pass (Linux, Python 3.13, 2 cores). New: performance rules in specs (complexity, hot path, concurrency, memory, P-limits, DB queries, web payload, exemption, v2/legacy compatibility), efficiency scanner, resource gate with simulated memory pressure and cancel, efficiency notes surfaced end to end, budget and scaling-test instructions in prompts, 20-agent regression run.
Not covered: real Rust builds, real memory pressure, measured runtime of generated software.


## 0.9
154 tests pass (Linux, Python 3.13). New: one regression test per 0.8 review finding (export traversal/overwrite/symlink; restart preservation, locked worktree, unique job dirs, adoption cleanup scope and refusal while running; unchecked/broken batch refused, waiver recorded, approval tied to content, sync/restore need fresh evidence; concurrent and restart-safe budget reservations; readable history saved; exact restore; test-gate classifier and broken test end to end; strict reply grammar; context too large spends nothing; bounded logs) and architecture tests (templates, export prompt, brief validation and shell-feature rejection, approval-gated custom checks, cockpit paste flow, template switch). Smoke: live cockpit endpoints; 20 concurrent agents, 74 files accepted with passing evidence, no leftover folders.
Not covered: real Rust/Turso, real providers, browser clicking, macOS/Windows.
