# SpecFlow Reference 0.4

> **Current state:** see `docs/CURRENT-STATE.md` (0.10), `field-tests/STATUS.md`, and `docs/AGENT-USE.md` for headless use by coding agents. Version sections below are history.


A local cockpit for short AI coding tasks: inbox → planner prompt → exact-source packet → isolated candidate check → review → local acceptance. Git works underneath; readable folders remain available for people who prefer files.

Requires Python 3.11+, Git, and the selected project's tools. No third-party Python runtime packages or paid model API are required. Use only your own trusted local repositories. This is not an OS sandbox or a hosted multiuser service.

## Try the disposable demo

```bash
python launch_demo.py
```

On Windows, `py -3 launch_demo.py` can be used if that launcher is installed. Open the printed `http://127.0.0.1:4400` address. The demo creates a temporary repository, not a copy of an existing personal project. One baseline test deliberately fails until the whitespace bug is fixed.

1. Import the prefilled task.
2. Generate and copy its packet into a coding AI.
3. Paste the complete reply as JSON, fenced JSON, or the documented WRITE_FILE format.
4. Create the candidate and inspect the check result.
5. Show the review diff. Use a reviewer AI when the change warrants it.
6. Accept locally. Nothing is deployed or pushed.

Inbox notes have a Copy Planner Prompt action to help generate task JSON. Filename lists and STATE excerpts are navigation context, not evidence that the planner has inspected every file.

## Use a real project

Keep this tool outside the project's source and run:

```bash
python studio.py --repo /absolute/path/to/project
```

The target must have a clean committed baseline. Have your normal coding agent establish that without force-committing secrets, unrelated files, or unfinished work. Do not edit accepted source concurrently through another tool during dispatch or acceptance.

Task JSON uses `title`, `goal`, `read`, `write`, `check`, `depends_on`, and optional `module_scope`. The module scope is a relative folder and must cover every declared write path; use whole-project history for cross-module work. Fenced task JSON can be pasted directly into the import box.

Registered checks are `cargo-check`, `cargo-tests`, and `python-tests`. Cargo uses `--workspace --locked`; establish the toolchain, dependencies, and usable Cargo.lock first. Python discovers tests under `tests/` and requires a nonempty suite. Passing checks establish only what those checks assert.

The environment preserves relevant home/toolchain and proxy/CA settings. Provider credentials are not broadly forwarded. This is compatibility configuration, not isolation from local files or credentials accessible to the OS user.

## Reply format

JSON replies contain exactly `task_id`, integer `revision`, `base_commit`, and `changes`. Each change has a permitted `path`, the `expected_sha256` from the packet (null for a new file), and `content`. Only changed files should be returned. Empty file content is allowed; source deletions and renames are not supported.

The alternate block protocol begins with these headers in order:

```text
TASK_ID: <actual task id>
REVISION: <actual integer revision>
BASE_COMMIT: <actual commit>
=== WRITE_FILE: <declared path> | EXPECTED_SHA256: <actual 64-character hash or null> ===
```

Follow each WRITE_FILE header with a fenced code block and `=== END_WRITE_FILE ===`. The newline immediately before the closing code fence belongs to the file. Use JSON for a file with no final newline; use a longer backtick fence when the content contains shorter fences. The packet provides actual identifiers and file hashes.

The whole response must parse. Duplicate metadata/JSON keys, incomplete blocks, unexpected text, stale identifiers, and wrong preimages are rejected. The tool does not guess repairs to malformed source strings. For large files or complex refactors, use a normal coding harness with surgical diffs.

## Git and readable history together

`.factory/factory.db` owns tasks and events. `.factory/PROGRESS.md` is generated; authored `STATE.md` is preserved. Candidates are linked Git worktrees under `.factory/candidates/`.

A visible sibling `<project>-File-History` provides normal folders:

- `versions/`: labeled committed-source exports, whole-project or scoped.
- `recovered/`: separate copies from Copy this version.
- `candidate-recovery/`: source preserved before manual cleanup of an eligible retained candidate.
- `START-HERE.txt`: version index.
- `LATEST.txt`: latest successful whole-project export.
- `LATEST-MODULES.json`: latest successful exports by module.

The `files/` folder in a version stays clean: it contains source, not nested older versions. Exports come from exact Git objects, not a later read of mutable working files. Hashes, modes, scope, and omissions are recorded. A module export is partial and may not run by itself. Latest pointers may lag accepted source if export fails or is disabled.

Automatic readable copies are on by default and can be disabled. Git continues either way. Manual accepted-source saves remain available. Default source-copy budgets are 5 MiB per version and 50 MiB across saved/recovered data. Reaching a limit preserves data and reports the issue; it does not automatically prune source history.

Source history does not include runtime databases, unsaved work, all external dependencies, or a complete environment backup. Restoring behavior into a live product requires data/contract compatibility checks. Copy this version leaves the active project unchanged.

## Cleanup without losing source

Clean accepted candidates may be removed automatically after integration. Git locks/refusals are honored. Extra files or cleanup failures preserve the candidate and leave a successful task accepted with a warning.

For retained candidates or the managed build cache:

1. Choose a cleanup action in the dashboard.
2. Review the exact expiring plan: paths, counts, bytes, actions, and preserved paths.
3. Stop other builds/editors using those generated folders.
4. Confirm the plan. The server revalidates it before action.

Unknown, active, locked, and blocked candidates are preserved. Eligible failed/retained candidates receive a verified ordinary-folder recovery copy before force-removal is attempted. If preservation cannot complete within the budget, the original remains. Git refusal is reported; raw recursive deletion is never a fallback for worktree removal.

Only the exact `.factory/build-cache` root can be cache-cleaned. The controller knows its own activity; it cannot discover or stop every external process. Confirmation is not an OS-wide lock. Do not resume external writers during cleanup.

Plans expire after 120 seconds and are single-use. Changed inputs require a new preview. The response distinguishes completed and failed paths, apparent bytes removed, recovery-copy bytes, and observed free-space change. Archiving source can retain almost as many bytes as deleting its worktree releases.

The five-candidate cap and 2 GiB free-space reserve are admission limits, not a universal disk ceiling or peak-use guarantee. Preserved/blocked candidates may still require assisted review. No generic target-folder sweeper is implemented.

## Upgrading from 0.2

Stop the old process and let its workers finish. Preserve a closed-state or SQLite-backup copy of `.factory/factory.db` and your normal Git backup. Start this release against the same repository. The schema upgrade is additive and registers retained task candidates. Interrupted work is BLOCKED for inspection; it is not assumed disposable.

Cleanup API consumers must use `/api/cleanup-preview` followed by `/api/cleanup-execute`, supplying `plan_id` and `external_writers_stopped: true`. The old direct deletion calls no longer delete without a reviewed plan. The browser follows this protocol automatically.

## Limits and tests

- Trusted local use only; candidate tests/build scripts run with local OS privileges.
- Relative ASCII task paths; no symlink paths, source renames/deletions, or binary candidate edits; individual text files are limited to 100 KB.
- Path protection is not a complete secret scanner. Review context before sending it to a provider.
- No paid adapters, parallel implementation scheduler, deployment, tenant administration, or automatic resolution of every interrupted operation.
- Tests have bounded time/output. Shutdown retains the controller lock if its worker has not stopped.
- Windows/macOS, actual Rust builds, browser interaction, and hostile-repository isolation were not verified here. See TEST-REPORT.md.

Run the controller tests from this folder:

```bash
python -m unittest discover -s tests -v
```

The optional `tests/browser_smoke.cjs` requires Node, Playwright, and its Chromium binary as development tools. They are not dashboard runtime dependencies. That browser test has not been executed in this environment.

MIT license. Keep a working release pinned if useful; evaluate fixes or forks through the tests and your real workflow. No repository was published and no social messages were sent by creating this package.


## Quick start (0.5)

```
python specflow.py init   --repo path/to/project   # creates repo, STATE.md, ignores .factory/
python specflow.py doctor --repo path/to/project   # explains anything that needs fixing
python specflow.py start  --repo path/to/project   # opens the browser UI
```

Automatic mode is optional. Set these environment variables before `start`; you supply the numbers:
`SPECFLOW_API_KEY` (or `ANTHROPIC_API_KEY`), `SPECFLOW_MODEL`, `SPECFLOW_BUDGET_USD`, `SPECFLOW_PRICE_IN_PER_MTOK`, `SPECFLOW_PRICE_OUT_PER_MTOK`.
In the UI, tick the consent box, select a task, press **Generate and verify with AI**, read the diff, then Accept. High-risk files need the review box ticked.


## The cockpit (0.6)

```
python specflow.py init  --repo path/to/new-project     # or skip for an existing Git project
python specflow.py start --repo path/to/project         # opens the cockpit in your browser
```
1. **Idea → Plan**: dictate the idea, answer the plain-language questions, press *Write the project files*.
2. **Build**: *Queue specs* → *Run agents* → *Queue tests* → *Run agents* → review → *Approve* → *Queue code* → *Run agents* → *Accept batch*.
3. **Import project**: *Scan*, read the score and cost, *Import into SpecFlow*, then *Build → Run agents*.

Agents: set `SPECFLOW_AGENTS` (1–30, default 8). Without a provider every step offers *Copy prompt* / paste-answer instead.


## Choosing models per role (0.7)

```
python specflow.py models --repo path/to/project     # writes specflow.models.json
```
Edit model names, prices, and `key_env` (the NAME of the environment variable holding each key). Typical split: a strong model for `plan`, `spec`, `test` and `debug`; a cheap fast model for `code`. A `cli` profile uses a command-line agent you are already logged into; check its flags with `claude --help` and check your plan's terms before running it unattended or in parallel.


## Performance (0.8)
Workflow 1 sets a project performance budget (hardware, users, latency, memory). Every spec must turn it into per-function complexity, a concurrency plan, memory bounds and measurable limits; the harness checks the spec has them, and tests the work growth of hot paths. Real speed on your hardware still has to be measured by running the product.
