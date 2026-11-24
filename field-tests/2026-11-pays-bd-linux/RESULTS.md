<!--
File: RESULTS.md
Directory: field-tests/2026-11-pays-bd-linux/
Second field test: SpecFlow 0.10 driven headlessly on a disposable clone of the pays.bd monorepo (Astro + vitest, Linux).
-->

# Field test 2: pays.bd monorepo (Linux, 2026-11-24)

**Target:** a disposable clone of the pays.bd monorepo: five npm/Astro apps, Bangla UTF-8 content, and `File:` /
`Directory:` headers in every file. The real repository was not touched.
**Platform:** Linux, Python 3.13, Git 2.43, Node with vitest 5.
**Driver:** `specflow.py agent …` (headless). There was no browser.

## Set-up (as committed in the clone)

- `specflow.project.json`:
  - `spec_dir: docs/specs`
  - `header_style: file-directory`
  - `provision`: the five `apps/*/node_modules` folders
  - `immutable`: `docs/founder-notes/**`
- `specflow.checks.json`: one approved whole-app check per app (`npm --prefix apps/<id> test`).

## Run 1: manual seam (the lead agent writes the replies)

| Step | Observed |
| --- | --- |
| `plan-apply` | Plan, memory files, `docs/blueprints/blueprint.md` and `docs/specs/apps/hub/src/lib/slug.ts.spec.md` were written into the existing lowercase `docs/`. No `Docs/` was created. |
| spec reply | Attempt 1 was rejected by the spec gate (web files need a `- Payload:` line). Attempt 2 was integrated. |
| test reply | vitest ran inside a job worktree through the provisioned `node_modules`. The shift-left gate accepted "Cannot find module '../src/lib/slug'" as the right reason to fail. |
| code reply | The `File:` / `Directory:` / purpose header was added in `/* */` syntax. `hub-test` passed (8 tests). |
| checkpoint, accept | The whole-project `hub-test` passed. Accept fast-forwarded 8 files, and the clone's root stayed clean. |

## Run 2: automatic mode through the session proxy (DeepSeek, OpenAI-compatible)

- The profile was `type: openai`, `free: true`, `max_calls: 30`. The key environment variable held a dummy value; the network proxy injected the real credential.
- The spec, test and code for `apps/hub/src/lib/bdt.ts` (paisa to "Tk 1,23,456.78") were each written by the model, checked and integrated.
- The final whole-project check passed.
- Total: 4 calls, 10,062 input and 35,433 output tokens (from the run's own usage ledger).
- **F-39 was found here.** After the tests phase, the whole-project check ran the app suite, which fails by design until the code lands. That stopped the batch. Fixed in 0.10 (see `../STATUS.md`).

## Not covered

- Workflow 3 (`adopt`) on the whole monorepo. It would queue hundreds of describe jobs for existing pages and
  content, which is not how pays.bd should use SpecFlow.
- Alibaba Token Plan: there was no key in this session. Its endpoint and profile are tested only as far as loading and call caps.
