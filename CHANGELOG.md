# Changelog

## Unreleased

- **Multi-file job groups (Fleet)**: a plan file may declare an optional `"group"` (lowercase slug, 2–8 files, same module, all new). Grouped files get one job per phase (spec, test, code) instead of a job per file, each member keeping its own 1:1 spec and test. A group job carries a shared preimage packet (base commit + SHA-256 per output file); if any member changed on the integration branch since the packet was made, the whole group is rejected and nothing is integrated. The group is checked as a unit in one worktree (per-file checks, then the whole-project suite unless other tests are ahead of their code) and integrated as one commit. One-file-per-job stays the default. Groups are same-module only and the arbiter does not apply to group jobs.

## 0.14.0 — 2026-11-25

- **Streaming model calls** (profile setting `"stream": true`, `"idle_timeout"` seconds, default 90) for OpenAI-compatible servers.
  Before, a stalled request waited a full read timeout per attempt (up to 40 minutes with four tries); now a stream that sends
  nothing for `idle_timeout` seconds is retried, while a long reply that keeps arriving is allowed up to `timeout`.
- **Lesson `fix:` rules** (`- regex => replacement`, next to `reject:`): a purely mechanical mistake (a method that does not exist, one right
  spelling) is corrected in the reply before it is checked, and the log says how many were corrected. Comment lines are left alone.
- **Retries see everything**: every compiler error of the failed check as one line each, the real API of any type the compiler
  complained about (found in the lessons, e.g. a generated `lessons/api-<crate>.md`), all lesson violations (not only six), and a
  10,000-character failure tail. Lesson budget is 14,000 characters and the most specific lessons come first.

## 0.13.0 — 2026-11-25

- **`spec_parallel`** (project setting, default false): spec jobs no longer wait for the specs of the files they depend on, so
  all of them run at once. Measured on a 10-file batch: the spec phase kept 1.2 of 6 model streams busy because specs ran in a
  dependency chain, while one stream does about 100 tokens/s and 12 streams in parallel scale almost linearly.

## 0.12.1 — 2026-11-25

- **Failed attempts are kept** in `.factory/attempts/` and `agent attempt JOB` prints the last one, so a person can fix the
  few wrong lines and send the file back with `prompt` + `reply` instead of rewriting it from nothing.

## 0.12.0 — 2026-11-25

Less rework: the same mistakes no longer repeat, and a wrong test no longer burns five code attempts.
- **Scoped lessons** (`lessons/*.md`, folder set by `lessons_dir`): each file says which jobs it applies to (`kind`
  spec, test or code; `lang` by file extension; `paths` globs). Only matching lessons go into a job's prompt, capped at
  3,000 characters, so a lesson for Rust tests never reaches a TypeScript spec. `_proposed.md` and `README.md` are
  not applied. `agent lessons JOB` shows which lessons a job receives.
- **Reject patterns**: a lesson may list regular expressions with a message. A reply that matches one is refused before
  anything runs (the message names the lesson and the line), which costs one model call instead of a build.
- **Arbiter** (`arbiter_after` in `specflow.project.json`, 0 = off): when a code job fails its test `arbiter_after`
  times, the `debug` model is given the spec, test, code and failure output and decides whether the TEST, the CODE or
  the SPEC is wrong. A wrong test is corrected automatically (it may not drop more than 30% of the tests; approval is
  renewed; every edit is logged in `DEVLOG.md` with a `LESSON?` line to promote), wrong code gets the reasons as
  guidance, and a wrong spec stops the job at once instead of after five attempts. At most 2 arbiter calls per job.
- **`agent spec PATH FILE`**: a spec written by a person (or the lead agent) instead of a model. It passes the same spec
  checker, is committed, and the file's spec job is marked done, so tests and code start from it.
- 11 new tests (lessons, arbiter, lead specs); 185 tests pass.

## 0.11.0 — 2026-11-25

More flexible model profiles, mainly for reasoning models (their thinking counts against the output limit, and the
old fixed 16,000 cut replies off).
- **`max_tokens` per profile** (whole number, 256 to 1,000,000). It overrides the caller's limit for that profile.
  The "Reply was cut off" error now names the remedy.
- **`timeout` per profile** (seconds; 300 for API profiles, 900 for CLI profiles).
- **`extra_body` for API profiles**: extra JSON fields sent with every request, for provider switches such as a
  thinking toggle. The profile's own `model`, `max_tokens`, `system` and `messages` always win.
- **CLI profiles**: `env` (fixed, non-secret variables such as a base URL and model, for pointing `claude` or `qwen` at
  another provider) and `env_passthrough`. The `claude` and `qwen` presets pass the proxy and certificate variables
  (`HTTPS_PROXY`, `SSL_CERT_FILE`, `NODE_EXTRA_CA_CERTS`, ...), which a cloud sandbox needs. The `qwen` preset's flags
  are UNVERIFIED.
- **`max_context_chars` per profile** (10,000 to 4,000,000; default 60,000): the input limit for models with large windows.
- **`agent sync`**: the headless CLI had no way to bring a batch up to date after a commit to main, so `accept` could not
  finish. It rebases the batch onto main; run `checkpoint` again before `accept`.
- 6 new tests.


## 0.10.1 — 2026-11-24

- Custom checks: `{test_name}` placeholder (the test file's name, for runners such as vitest that filter relative to
  the app) and optional `suite_argv` (the whole-project form a per-file check uses at checkpoints). Without per-file
  checks, a multi-file plan's code jobs fail on the other files' new tests, which are meant to fail. 181 tests.

## 0.10 — 2026-11-24

Upgrade from the LifeOS field test (`field-tests/2026-11-lifeos-windows/FINDINGS.md`) and a second field test on the
pays.bd monorepo. Every finding's status is listed in `field-tests/STATUS.md`.
- **Respects the project:**
  - The project's Git hooks, signing and identity apply (no bypass), and a rejecting hook is reported.
  - Commits get time for slow hooks, and process trees are killed on timeout.
  - Pinned Cargo settings win over SpecFlow's defaults.
  - Existing headers, existing specs, vendored files, migrations and `-text` files are never rewritten.
  - Protected folders are never offered as junk.
- **Correct on every platform:**
  - UTF-8 bytes with each file's own newlines.
  - Git-style `/` paths before any comparison with Git output.
  - Existing `docs/` casing is reused, and the path written is the path staged.
- **New `compat.py` and `specflow.project.json`:**
  - spec folder, docs folder and header style (`codedna` / `file-directory` / `none`);
  - provisioning of gitignored tooling (e.g. `node_modules`) into worktrees;
  - protected and immutable globs, and the Python interpreter.
- **Headless agent mode (`specflow.py agent …`):** plan-apply, enqueue, prompt/reply, run, approve, checkpoint, accept, status, continue. See `docs/AGENT-USE.md`.
- **Checks:** founder-approved whole-project checks (e.g. `npm --prefix apps/x test`) also work for single Desk tasks. Logs are plain (`NO_COLOR`).
- **Models:**
  - API keys go only to known model hosts, Alibaba Model Studio (Qwen Token Plan) included, unless a profile is marked trusted.
  - `max_calls` and `free: true` profiles support plan quotas.
  - A Token Plan template profile is included.
- **Waivers** need a written reason. **Adopt** stages exactly what it wrote and no longer runs header jobs unasked.
- **F-39 (new):** the whole-project check no longer fails between the tests and code phases.
- 180 tests (154 + 26 new in `tests/test_v010_findings.py`).

## 0.9 — 2026-11-03

Architecture templates, and repairs for every finding in the 0.8 review (`docs/CURRENT-STATE.md` has the exact guarantees).
- **Architectures**: Rust modular monolith (Turso, loosely coupled MVC) is the default template; static site + CI/CD on GitHub/Cloudflare Pages is built in; any other is brought in with a one-click "Copy architecture prompt" and paste-back. Pasted architectures can propose check commands, which run only after approval (`specflow.checks.json`, not writable by agents).
- **Review fixes**: safe numbered exports (1); registered, uniquely named job worktrees, Git refusal respected, cleanup coordinated (2); acceptance bound to passing evidence for the exact commit, recorded risk waiver, content-bound approval (3); atomic budget reservations, crash and missing-usage accounting, finite-price validation (4); readable module history fixed and shown, exact module restore (5); test gate rejects broken tests, timeouts and unclear failures (6); strict one-file reply grammar (7); low-memory waiting with explicit override, streamed bounded logs, no silent context truncation (8).
- Pasting AI answers tolerates chat text around the JSON. 154 tests.

## 0.8 — 2026-11-03

Performance and resource efficiency, in the specs and in the harness.
- **Spec format v3** (v2 and older specs still accepted): project performance budget copied into every spec; each public function states time/memory complexity with a largest input, and whether it is a hot path; database functions state queries per call, indexes and N+1 avoidance; each file states its concurrency plan (or why it stays single-threaded), memory bound and numbered measurable limits (P1, P2…); web files state payload and browser/server split. All checked mechanically; vague words alone fail.
- **Tests**: hot-path functions get scaling tests (work counted, never wall-clock).
- **Efficiency scanner** (`perfscan.py`): zero-token warnings on integrated code (database/network calls in loops, sequential awaits, whole-file reads, unbounded queues, blocking sleeps, SELECT *). Shown in the cockpit; never blocks.
- **Resource gate** (`resources.py`): check workers = min(cores, free memory ÷ per-check memory), re-evaluated continuously; Cargo gets all cores for one build at a time. Cockpit shows slots, cores, free memory.
- 131 tests.

## 0.7 — 2026-11-03

Model routing and stricter specs.
- **Per-role models** (`routing.py`, `specflow.models.json`): choose the model for plan / spec / test / code / debug. Profile types: Anthropic-style API, any OpenAI-compatible API (e.g. DeepSeek), or a logged-in CLI agent (`claude -p` preset). No keys in the file; prices and model names are yours. `code` escalates to `debug` after N failed attempts (default 3), and the stronger model sees the failed code and log.
- **CLI agents run in an empty scratch folder** with a minimal environment and a per-profile parallel cap and call cap, so they cannot read the project or other API keys.
- **Spec format v2**: requirements with IDs, data shapes, per-function blocks (signature, inputs, returns, errors, side effects, covers, 3+ example rows), module links, dependencies, acceptance examples. Mechanically checked before a spec can be integrated; downstream agents receive a digest (signatures, returns, errors) instead of whole specs. Older 8-section specs are still accepted.
- Failed attempts now show the model its own last code. Agents will not start until consent is ticked. Cockpit: Models panel, consent box, template button. CLI: `specflow.py models`. 121 tests.

## 0.6 — 2026-11-03

The three founder workflows and the cockpit. See `docs/VISION-COVERAGE.md` for what maps to each pain point and what is still open.
- **Cockpit** (`/cockpit`, opened by `specflow.py start`): live board (modules × phases, agents → files, waits, spend), Workflow 1/2/3 tabs, inbox with "Send to Workflow 1", per-module versions with restore, sister-product export, grouped junk cleanup.
- **Workflow 1** (`plan.py`): idea → brief with 5–7 decision questions → validated plan (`specflow.plan.json`) → STATE/STEPS/DEVLOG (generated blocks between markers; your text kept), ADRs, blueprint, 1:1 spec skeletons. Works automatically or by copy/paste.
- **Workflow 2** (`fleet.py`): up to 30 parallel bounded agents; specs → tests (must fail first) → approval → code (must pass); dependency-aware; 5-attempt circuit breaker; batch branch + whole-project check + one-click undo; accept batch; per-module versions and restore; secret scan before every send.
- **Workflow 3** (`adopt.py`): alignment score, cost estimate, mechanical CodeDNA headers (0 tokens), specs from code, characterization tests, junk preview/clean by token.
- **CodeDNA/CodeGraph** (`codedna.py`): headers and import graph for Python, Rust, JS/TS.
- CLI: `scan`, `package --product`. 106 tests.

## 0.5 — 2026-11-03

Features (offline-tested on Linux; live provider calls untested against the real API):
- **Easy start:** `specflow.py init | doctor | start` — plain-language preflight (Python, Git, repo state, disk, port, Rust, provider) with a fix for each problem.
- **Automatic mode (optional):** `providers.py` + `autopilot.py` send the task packet to your model provider, repair one malformed reply, retry failed checks (max 3), and stop at REVIEW. It never accepts. Needs explicit consent, a hard spending cap, and user-supplied model name and prices; blocks sending if secrets are detected in the packet; unreadable usage ledger refuses to spend.
- **Risk tiers:** build/CI/script/migration/auth/payment paths are HIGH; accepting them requires a review acknowledgement.
- **Line endings:** replies are converted to each file's existing style (CRLF/LF).
- **Guided recovery:** BLOCKED tasks get a plain explanation and one server-verified action (mark accepted if already merged, or re-queue).
- 91 tests (23 new), including an end-to-end run against a local fake provider API.

## 0.4 — 2026-11-02

Hardening release; no workflow or API changes. Path validation now rejects Windows aliases (trailing dots such as `.git.`, reserved device names like `con`/`nul`/`com1`) and `.gitmodules`/`.gitattributes`, which a model reply could otherwise use to alter repository behavior or, on Windows, reach `.git`. Adds a regression test (68 total) and `File:`/`Directory:` headers on source files. Still Linux/Python-only evidence.

## 0.3 — 2026-11-02

Keeps the v0.2 planner bridge, Cargo configuration support, clean accepted-candidate lifecycle, and module history. Adds complete-response parsing, fenced task import, exact committed source exports, distinct latest pointers, registered cleanup ownership, expiring reviewed plans, source preservation before manual candidate removal, Git refusal handling, truthful storage results, nonempty test-suite enforcement, and staged-tree verification.

Cleanup API callers must use the new preview/confirmation protocol. Retained legacy task state is adopted additively. Interrupted work is preserved for inspection. The release contains 67 regression/integration tests; see TEST-REPORT.md for actual platform and toolchain limits.

## 0.2

Input release added candidate maintenance, toolchain environment preservation, response wrappers, module scope, planner prompts, and grouped cleanup. The supplied 41-test baseline passed in this review; new adverse cases identified gaps repaired above.

## 0.1

Initial clipboard workflow with a local dashboard, persistent tasks, isolated candidates, review/local acceptance, and optional readable source history.
