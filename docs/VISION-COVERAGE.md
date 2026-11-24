# Vision coverage — SpecFlow 0.6

> **Current state:** see `docs/CURRENT-STATE.md` (0.9). Version sections below are history.


What each founder pain point and requirement maps to, what is proven, and what is still open.
Evidence labels: **tested** (automated test in this repo), **smoke** (run once by hand), **untested**.

## Pain points

| Pain point | What 0.6 does | Evidence |
| --- | --- | --- |
| Single chat thread burning billions of tokens | No master thread. Each agent gets one file's task, its 1:1 spec, its test, and upstream contracts (headers + signatures), capped at 60k characters, then ends. | tested (prompt contains no unrelated file) |
| Status questions derail the coder | The cockpit board reads the database, never an agent. Inbox notes never enter a job's context. | tested |
| 150 GB projects | Job worktrees are deleted after each job; one shared build cache; grouped, sized junk preview; deletes only after you tick groups, and only what the preview showed. | tested (no worktrees left after 72 jobs) |
| AI refusing to clean up | Cleanup is mechanical code, not an AI decision. | tested |
| Opaque progress | Live board: per-module progress per phase, which agent is on which file, what waits on what, spend vs budget (parallel calls reserve their estimate first). STEPS.md and DEVLOG.md update themselves. | tested + smoke |
| All-or-nothing rollbacks | Each module gets its own version on every accepted batch; restore one module exactly (later-added files removed) without touching others; the restore must pass checks before acceptance. | tested |

## Your three workflows

| Workflow | Implemented | Evidence |
| --- | --- | --- |
| 1. Idea → brief → 5–7 plain-language decisions → plan → STATE/STEPS/DEVLOG, ADRs, blueprint, 1:1 spec skeletons | Yes. Voice-tolerant prompts; plan validated (module boundaries, cycles, ownership, unique test names); invalid plans auto-sent back for repair (up to 2 times); later ideas extend the plan without touching existing files. | tested (copy/paste path) |
| 2. Parallel bounded agents | Yes. Phases specs → tests (must fail first) → your approval → code (must pass). Up to 30 agents (`SPECFLOW_AGENTS`, default 8). Dependency-aware. 5-attempt circuit breaker logs to DEVLOG. Acceptance requires passing evidence for the exact batch commit (or a recorded waiver); one-click undo. Results land on a batch branch; main changes only on "Accept batch". | tested (20 concurrent, 72 jobs) |
| 3. Import existing projects | Yes. Score of how aligned the project already is, token/cost estimate, free CodeDNA headers, specs written from existing code (keeps facts from existing specs), characterization tests, junk cleanup. Keeps existing spec/test locations; merges circular modules instead of rejecting the project. | tested |

## Decisions where I differ from, or extend, your plan — please review

1. **Batch acceptance instead of per-task review.** With 20 agents, approving each file is impractical. Agents' verified work collects on a separate batch branch; you accept the batch once. Your gates are: approving specs/tests before code, and the whole-project check. *Alternative:* per-module acceptance.
2. **Agents run in parallel; Rust compiles do not.** One laptop cannot compile 20 Rust candidates at once (memory, and Cargo locks the shared build folder). AI calls run fully in parallel; Rust checks queue one at a time (Python up to 4). Disk stays flat. This is the honest ceiling on a 16 GB machine.
3. **No DeepSeek super-agent.** Following your last instruction: native parallel workers instead. The provider adapter is the swap point if you want to try another engine later.
4. **Spec path is `Docs/specs/<file path>.spec.md`** (one per file, mirroring the tree) rather than `<module>.spec.md`, so the 1:1 mapping is never ambiguous. Existing projects keep their own spec locations.
5. **Turso is named in every plan and spec, but not verified.** I cannot confirm current Turso capabilities or the latest stable version from here; plans instruct agents to pin the latest stable release. Verify before the first build.

## Still to build or prove (in priority order)

1. **Run it on your machine with a real provider.** The provider adapter has only been tested against a fake server. Request format, cost tracking and long replies need one real run.
2. **Real Rust + Turso project end to end.** All end-to-end tests use Python because the test machine has no Rust toolchain. Check templates exist for `cargo test`; they are unproven.
3. **Model routing is built (0.7)** but only tested with fake servers. Real DeepSeek-style and CLI runs are unproven.
4. **"Change this feature" from the inbox.** New features extend the plan, but revising one existing file's behaviour still means editing its spec by hand (or via Workflow 1), then re-queuing.
5. **Sister-product builds.** Export copies the right modules, specs and tests; it does not yet generate the product's Cargo workspace. Plans are told to make each module a crate so this is straightforward.
6. **Windows/macOS, Python 3.11, browser clicking.** Not exercised.
7. **Agents cannot run tools or read beyond their context.** That is deliberate (bounded tokens), but it means a file whose spec is wrong fails 5 times and lands on your desk. The DEVLOG entry tells you which spec.


## Performance and resource efficiency (0.8)

| Goal | Built | Evidence |
| --- | --- | --- |
| Specs state performance and resource strategy | Budget in every spec; per-function complexity and hot-path flag; concurrency plan; memory bound; measurable P-limits; DB query rules; web payload rules; all checked | tested |
| Multithreading where it pays | Spec must name how work uses cores and a size threshold below which it stays single-threaded; Rust guidance in the plan prompt | prompt/spec rules tested; generated code quality unproven |
| Efficient generated code | Scaling tests for hot paths; zero-token scanner for common structural problems (warnings) | tested |
| Harness uses machine fully, wastes nothing | Check parallelism follows cores and free memory; Cargo uses all cores | tested with simulated memory; not yet measured on real Rust builds |

Not proven: actual milliseconds and megabytes of a real product (needs a benchmark run on your hardware), and the scanner is heuristic (misses some, flags some false alarms).


## Architecture flexibility (0.9)

| Goal | Built | Evidence |
| --- | --- | --- |
| Rust modular monolith (Turso, loosely coupled MVC) as the default | Default template; drives planning rules, stack, performance budget | tested |
| Other architectures (e.g. static site + CI/CD on free hosting) | Built-in static-site template; any other via copy-prompt → paste-back architecture brief | tested |
| Their checks | Proposed by the brief, run only after founder approval | tested |
