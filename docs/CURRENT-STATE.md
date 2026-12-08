# SpecFlow 0.10 — current state (authoritative)

> 0.10 adds the field-test fixes listed in `field-tests/STATUS.md` (project-respecting Git, UTF-8/newline-exact I/O,
> header and spec preservation, provisioning, headless `agent` mode). Where this file and STATUS.md differ, STATUS.md
> is newer. Sections below describe 0.9 behaviour that 0.10 keeps.

This file replaces the "current state" claims in older sections of README, SECURITY, ARCHITECTURE and VISION-COVERAGE.
Labels: **tested** = automated test in this repo · **simulated** = tested with fakes · **unproven** = not yet run for real.

## What it does

| Area | Current behaviour | Evidence |
| --- | --- | --- |
| Architecture | Default template: Rust modular monolith, loosely coupled MVC, Turso. Built-in alternative: static site + CI/CD on GitHub/Cloudflare Pages. Any other: copy the architecture prompt into the chat where you discussed it, paste its JSON answer back. The template sets the planning rules, the stack line in every spec, and the default performance budget. | tested |
| Custom checks | A pasted architecture may propose check commands (no shell features). They run only after you tick and approve them; approved commands live in `specflow.checks.json`, which agents cannot write. | tested |
| Workflow 1 | Idea → brief → decisions → validated plan → STATE/STEPS/DEVLOG, ADRs, blueprint, 1:1 spec skeletons. Pasted AI answers may have chat text around the JSON. | tested (copy/paste path) |
| Workflow 2 | Parallel bounded agents; specs → tests → content-bound approval → code; per-role models; escalation; circuit breaker. | simulated (20 agents) |
| Workflow 3 | Scan, cost estimate, free CodeDNA headers, specs from code, characterisation tests. | tested |
| Specs | Requirements, data shapes, per-function contracts with examples, performance and concurrency rules; checked mechanically. | tested |

## Guarantees and their limits (after the 0.8 review)

| Area | What is now enforced | Still not guaranteed |
| --- | --- | --- |
| Exports | Product ids must be slugs; each export is a new numbered folder; nothing existing is replaced; symlink/escape refused. | — |
| Cleanup | Job worktrees are uniquely named and registered; only registered ones are removed, and only if Git agrees. Restart keeps unknown folders and reports them. Adoption cleanup never touches SpecFlow's own folders and refuses while agents or checks run. | External programs writing into the project during cleanup are not detected. |
| Acceptance | A batch is accepted only with passing whole-project evidence for its exact commit (checked automatically on Accept if missing). Sync, restore and manual edits create new commits with no evidence. Accepting a failed batch requires an explicit, recorded risk waiver; those versions are marked. Approval of specs/tests is tied to their exact content. | Evidence is only as good as the registered checks. |
| Spending | Each API call reserves its worst-case estimate before it is sent, so parallel calls cannot overspend the remaining budget. Missing usage is billed at the estimate; calls interrupted by a crash count as spent. | This is a local, estimate-based control, not provider billing. Set provider-side limits too. CLI subscriptions are tracked by calls only. |
| Module versions | Every accepted module change gets a version; readable copies are saved and their status shown per version. Restore puts a module back exactly (restores files, removes files added later) as a batch change that must pass checks. | Restoring a module whose contracts other modules now depend on can fail checks; that is reported, not auto-fixed. |
| Test gate | New tests must fail for the right reason: a missing target or failing assertions. Syntax errors, timeouts, cancellations, missing tools and unclear errors are rejected. | Patterns are heuristic for Rust and JS output. |
| Replies | Exactly one file per reply; second files, missing END markers, unclosed or extra code blocks are rejected. A Fleet job group replies with exactly one block per group file; a missing, extra, duplicated or incomplete block rejects the whole group. | — |
| Multi-file job groups | A plan file may declare an optional `group` (lowercase slug, 2–8 files, same module, all new). Grouped files get one job per phase (spec, test, code) instead of a job per file. Each member keeps its own 1:1 spec and test. A group job carries a shared preimage packet (base commit + SHA-256 per output file); if any member file changed on the integration branch since the packet was made, the whole group is rejected and nothing is integrated. The group is checked as a unit in one worktree (per-file checks, then the whole-project suite unless other tests are ahead of their code, F-39) and integrated as one commit. One-file-per-job stays the default; groups are opt-in. The Desk/Fleet disagreement is resolved: Desk allows up to 40 write paths in one task; Fleet now allows an explicit, bounded group of up to 8 files. | tested |
| Group limits | Groups are same-module only, and the arbiter is not applied to group jobs (a group failure goes to a person after the circuit breaker). Cross-module groups and group arbitration are open questions. | — |
| Context | If a job's required inputs do not fit, nothing is sent and the job asks you to split the file. | — |
| Memory | Checks wait when there is not enough free memory for even one; the cockpit shows this and offers "Run anyway". Check output is streamed to disk and bounded. | Not yet measured on real Rust builds or your hardware. |

## Deliberately not built yet

- Real runs: Rust/Turso project end to end, a strictly budgeted paid-provider trial, browser click-through, macOS/Windows.
- Automatic recovery of every interrupted state; interrupted work is preserved and shown instead.
- Cross-module job groups and arbiter support for group jobs (see "Group limits" above).

> Note: multi-file tasks used to be listed here. They are now built as opt-in job groups (see "Multi-file job groups" above): one spec, one test and one code job per declared group, integrated as one commit. The version banners in this file (0.10) still lag the code; fixing that is a separate docs task.
