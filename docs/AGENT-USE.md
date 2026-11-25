<!--
File: AGENT-USE.md
Directory: docs/
How a coding agent (for example Claude Code in a cloud session) drives SpecFlow 0.10 without the browser cockpit: project settings, checks, model profiles and the headless command loop.
-->

# Driving SpecFlow from a coding agent (0.10)

SpecFlow stays outside the project. A lead agent runs it against the project with `--repo`:

```bash
python3 /path/to/specflow/specflow.py agent --repo /path/to/project status
```

Every `agent` command prints one JSON object. Nothing is pushed or deployed. `accept` only fast-forwards the
project's local branch, so the lead agent still commits, pushes and opens pull requests in its usual way.

## 1. One-time project set-up (commit these files in the project)

**`specflow.project.json`**: the project's own rules. Agents cannot write it.

| Key | Meaning | Default |
| --- | --- | --- |
| `spec_dir` | Where 1:1 specs live. | The existing `docs/` (in its real casing), else `Docs`, plus `/specs`. |
| `docs_dir` | Where ADRs, briefs and blueprints go. | The existing `docs/`, else `Docs`. |
| `header_style` | `codedna`, `file-directory` (`File:` / `Directory:` / purpose) or `none`. An existing header is never duplicated. | `codedna` |
| `provision` | Gitignored tool folders linked into every worktree, so checks and hooks work (e.g. `apps/web/node_modules`). | `[]` |
| `protected` | Globs never offered as junk or deleted. | `[]` |
| `immutable` | Globs no job may rewrite (plus vendor, migrations, `-text` / `binary` in `.gitattributes`). | `[]` |
| `python` | Interpreter for `python-test`. | the one running SpecFlow |
| `rewrite_existing_specs` | Allow `describe` to restructure specs the project already had. | `false` |

**`specflow.checks.json`**: the founder-approved commands. Write it with `architecture.approve_checks()` or from the cockpit. The
commands use no shell. For example, an npm monorepo app:

```json
{"checks": [{"name": "web-test", "argv": ["npm", "--prefix", "apps/web", "test", "--", "{test_name}"],
             "suite_argv": ["npm", "--prefix", "apps/web", "test"]}]}
```
Prefer per-file checks (`{test}` = repository path, `{test_name}` = file name) with a `suite_argv`. A whole-suite check
fails every code job while other new tests are still waiting for their code.

**`specflow.models.json`**: which model does what. It holds no keys; `key_env` names an environment variable.

```json
{"budget_usd": 5, "escalate_after": 3,
 "profiles": {"qwen": {"type": "openai",
                       "base_url": "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1",
                       "model": "qwen3.8-max", "key_env": "ALIBABA_TOKEN_PLAN_API_KEY",
                       "free": true, "max_calls": 300, "max_parallel": 2}},
 "roles": {"plan": "qwen", "spec": "qwen", "test": "qwen", "code": "qwen", "debug": "qwen"}}
```

- Optional per profile: `max_tokens` (raise it for reasoning models, e.g. 32000), `max_context_chars` (default 60000; raise it
  for models with large windows), `timeout` (seconds), and for API
  profiles `extra_body` (extra JSON fields sent with each request, for example a provider's thinking switch).
- A `cli` profile runs an agent such as `claude -p` in an empty scratch folder. Point it at another provider with
  `env`, for example `{"ANTHROPIC_BASE_URL": "...", "ANTHROPIC_AUTH_TOKEN": "dummy", "ANTHROPIC_MODEL": "..."}`. A CLI
  adds start-up time and a large built-in prompt to every job, so prefer an API profile for single-file jobs.
- `agent spec PATH FILE` accepts a spec you wrote (same checker as a model's spec) and marks that spec job done.
- `lessons/` (project folder): scoped lessons, one markdown file each. Header: `applies: kind=test,code; lang=rust;
  paths=crates/**` and optional `reject:` lines (`- regex => message`). Only matching lessons reach a job; a reply that
  matches a reject pattern is refused before it runs. `agent lessons JOB` shows what a job would receive.
- `arbiter_after` in `specflow.project.json` (for example 2): after that many failed code attempts a model decides
  whether the test, the code or the spec is wrong, and corrects a wrong test by itself (logged in `DEVLOG.md`).
- `free: true` is for plan or subscription quota: no prices are needed, and `max_calls` caps a run.
- Keys go only to known model hosts unless a profile says `"trusted_host": true`.
- In a cloud session whose network proxy injects the credential, set the key variable to any dummy value; the proxy replaces it.

Then run `python3 specflow.py init --repo PROJECT` once. It adds `.factory/` to `.gitignore` and creates `STATE.md`.

## 2. The loop for new work (Workflow 1 without the browser)

1. The lead agent writes the plan JSON (modules, files, tests, checks, dependencies) and runs `agent plan-apply plan.json`.
   An existing plan is extended, never replaced.
2. Run `agent enqueue specs`, then `agent run --consent` (models answer) or, per job, `agent prompt JOB` and `agent reply JOB FILE`
   (the lead or a subagent answers).
3. Run `agent enqueue tests` and run again. Each new test must fail for the right reason before it counts.
4. The lead reviews the specs and tests in `.factory/integration`, then runs `agent approve`. Approval is tied to their exact content.
5. Run `agent enqueue code` and run again. Each file must pass its check in its own worktree.
6. Run `agent checkpoint`, then `agent accept`. If `accept` says main moved (you committed during the batch), run `agent sync`, then `agent checkpoint` again, then `accept`. Merging failing code needs `--waive-reason "<why>"`, which is recorded.
7. Use `agent status` at any time. `needs_human` lists jobs that stopped, each with the end of its log.

Workflow 3 (`agent enqueue adopt`, `agent headers`) brings existing files under SpecFlow. Run `python3 specflow.py scan --repo PROJECT` first to see the cost.

## 3. Rules the harness enforces (so the lead agent need not)

- A job sees only its own spec, test and the contracts of the files it depends on.
- Possible secrets in a job's context stop the job before anything is sent.
- The project's Git hooks run on every commit. A rejecting hook stops the job with the hook's own words.
- Model output is integrated only after the file's check passes. A batch reaches the branch only with passing whole-project evidence for that exact commit.
