<!--
File: STATUS.md
Directory: field-tests/
What SpecFlow 0.10 did about each field-test finding: fixed here, fixed differently, or still open (and why).
-->

# Finding status in 0.10

Source: [2026-11-lifeos-windows/FINDINGS.md](2026-11-lifeos-windows/FINDINGS.md) (F-01 … F-38) and
[2026-11-pays-bd-linux/RESULTS.md](2026-11-pays-bd-linux/RESULTS.md) (F-39).

The LifeOS fork's own code was not available, so every fix below was written upstream from the findings' descriptions.
Each fix is generic: no fix is specific to LifeOS. Regression tests are in `tests/test_v010_findings.py`, unless a
row says otherwise.

| ID | Status in 0.10 | What changed |
| --- | --- | --- |
| F-01 | fixed | `compat.posix()` normalises every candidate path before it is compared with Git output (`codedna.resolve`). |
| F-02 | fixed | `compat.git()` runs plain Git: the project's hooks and signing apply, and an identity is added only where none is configured. The `empty-hooks` bypass is gone from `studio` and `fleet`. |
| F-03 | fixed | The `python-env` junk group was removed. Protected folders (`private`, `.venv`, `venv`, `env`, anything holding `pyvenv.cfg`, and the project's own `protected` globs) are never listed or deleted. |
| F-04 / F-04a | fixed | A file that already opens with any comment block or module docstring keeps it byte-for-byte. Detection skips the preamble (`#!`, `@echo off`, doctype, directives) and reads the block up to its own closing delimiter, with no 40-line cap. |
| F-05 | fixed | `compat.kill_tree()` is used for checks, CLI agents and Git. |
| F-06 | fixed | `CARGO_TARGET_DIR` and `CARGO_BUILD_JOBS` are set only if `.cargo/config.toml` does not pin `target-dir` or `jobs`. |
| F-07 | fixed | A waiver needs `waive=True` and a written reason, and the reason is recorded. The cockpit button asks for it. |
| F-08 / F-08a | fixed (differently) | SpecFlow writes into an existing `docs/` folder in its real casing on every platform. Git is case-sensitive even where the disk is not. `plan._w()` returns the path it actually wrote, and only that path is staged; briefs are staged too. |
| F-09 | fixed | The test uses `contextlib.closing`. Run the suite with `-W error::ResourceWarning`. |
| F-10 | fixed | More spec layouts are recognised, and full-path layouts are tried before stem-only guesses. The configured `spec_dir` is tried first. |
| F-11 | fixed | Adopt stages exactly the files it wrote. Header jobs wait for an explicit "run header jobs" or `agent headers` step. |
| F-12 | noted | Approving a check still means approving a local program. The approval text says so. |
| F-13 | fixed | API keys are sent only to known model hosts (Alibaba Model Studio included) unless the profile has `"trusted_host": true` or the host is in `SPECFLOW_TRUSTED_HOSTS`. |
| F-14 | open | The memory files (`STATE.md`, `STEPS.md`, `DEVLOG.md`) still live at the root. Moving them changes owner-visible files and about 13 assertions, so it needs an owner decision. |
| F-15 / 15a / 15b | fixed | `compat.spec_dir()` is the single source of truth. Spec paths and the agent reading order both use it. The default is the existing `docs/` (in its real casing) or `Docs/`, plus `specs`. |
| F-16 | fixed | `"python"` in `specflow.project.json` sets the interpreter for `python-test`. |
| F-17 | fixed | `init` tells "nothing to commit" apart from "commit rejected", and reports the hook's real output. |
| F-18 | fixed | All project text I/O goes through `compat.read_source` / `write_source`: UTF-8 bytes that keep each file's own newlines; new files get LF. |
| F-20 | fixed | A spec the project already had is never queued for `describe` and never overwritten. Opt in with `"rewrite_existing_specs": true`. |
| F-21 | fixed | `INDEX.md` and `README.md` are never bound as a file's spec, and spec names must match exactly. |
| F-22 | fixed | Vendored files, migrations, `-text`/`binary` files in `.gitattributes`, and project `immutable` globs are never given header jobs. This is checked again when the job runs, and such files are listed in `scan`. |
| F-23 | partly | `scan` reports `orphan_specs`. Tests and extensionless scripts still do not become plan entries; that changes the plan's shape, so it needs an owner decision. |
| F-24 | fixed (mechanism) | `"provision"` links declared gitignored tooling (`node_modules`, a venv) into integration, job and candidate worktrees, and unlinks it before removal. Tracked paths are refused. |
| F-25, F-30–F-33 | not applicable upstream | These are LifeOS catalog registration. Projects without such a catalog are unaffected. A generic "registration hook" is future work. |
| F-26 | noted | `init` already ignores `.factory/`. |
| F-27 / F-28 | partly | Profiles can cap calls (`max_calls`), and plan quota profiles (`"free": true`) need no prices. A failover chain is future work. |
| F-29 | fixed | A restart no longer requeues `WAITING_MANUAL` jobs. |
| F-34 | fixed | `compat.win_argv()` starts `.cmd` / `.bat` shims through `cmd.exe /c`. |
| F-35 | fixed | A header job that changes nothing is marked integrated with no DEVLOG line, no commit and no hook run. |
| F-36 | open | Files over 40,000 characters still cannot be described in one pass. Chunked describe is future work. |
| F-37 | fixed | The chartest prompt names the test framework and asks for obviously fake fixture values. |
| F-38 | fixed | Commits, merges and rebases get 600 s, other Git calls 120 s, and a timeout kills the whole process tree. |
| F-39 (new) | fixed | The whole-project check no longer runs (and fails) between the tests phase and the code phase, while new tests are meant to fail. |

Not validated here: Windows itself. The suite ran on Linux only; the Windows-specific code paths (junctions, `taskkill`,
`.cmd` shims) follow the findings but were not executed.
