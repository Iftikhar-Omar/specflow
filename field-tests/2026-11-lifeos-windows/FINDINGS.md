# SpecFlow v0.9 — Field-Test Findings & Lessons

**Audience:** the SpecFlow upstream maintainer. This is a feedback document, not LifeOS product
documentation. It lives outside the LifeOS repository on purpose.

**Purpose:** record every limitation found while field-testing SpecFlow Reference v0.9 against a
real, policy-governed Windows project (LifeOS), so the original SpecFlow can be upgraded. Each
finding has evidence, impact, a recommended upstream fix, and what the LifeOS fork did about it.

**Test subject:** `C:\Project\SpecFlow-LifeOS` — a patched fork.
**Pristine baseline:** `C:\Project\SpecFlow-Upstream-0.9` — unmodified, used for A/B comparison.
**Target project:** `C:\Project\LifeOS` (real, never mutated during this work) and
`C:\Project\LifeOS-sandbox` (disposable clone used for validation).

**Raw evidence:** [`evidence/`](evidence/) — `fork-suite-settled.out` (fork suite on the final code),
`validation-v4.out` / `validation-v6.out` (clone mutation checks), `gate-baseline.json` (pristine
clone, 0 errors), `gate-probe.json` (after adopt, 730 errors), `qoder-experiment/` (job packets,
replies, the real LifeOS gate output after each integrated job), plus the earlier
`compat-run.log` / `private-run.log`.

**Start here:** [Adoption readiness](#adoption-readiness) for the current verdict,
[Index](#index) for all 42 finding entries (F-01 … F-38, including sub-findings).
(`F-19` is an unused number, not a missing finding.)

---

## Provenance and environment

| Item | Value |
| --- | --- |
| Source archive | `SpecFlow-Reference-v0_9.zip` |
| Archive SHA-256 | `03bb2ed50af40e94028a244a064eeea1bcc52e476d2ad3068693e2762fed3231` |
| Zip entries | 47 (41 source files + manifest + docs) |
| Manifest verification | **41/41 hashes matched, 0 mismatched, 0 missing** |
| Zip path safety | passed — no absolute, drive-letter, or `..` entries |
| Licence | MIT |
| Upstream test platform | Linux, Python 3.13.7, Git 2.51.1 |
| Field-test platform | Windows 11 (10.0.26200), Python 3.13.7, Git 2.51.1.windows.1 |

Same interpreter and Git major/minor as upstream, so platform — not version drift — explains the
Windows-only failures below.

### Windows baseline (unpatched upstream)

```
Ran 154 tests in 276.844s
FAILED (failures=1, errors=1, skipped=3)
```

Upstream's own recorded Linux baseline: **154 passed in 64.193s**.
So on Windows: 150 pass, 1 fail, 1 error, 3 skip — and the suite is **~4.3x slower**.

The slowdown is dominated by process spawn cost (`git`, `cargo`, `taskkill`) and NTFS
small-file I/O, not by SpecFlow's algorithms. Worth noting for anyone budgeting fleet runtime on
Windows: upstream's published timings are Linux timings.

---

## Severity legend

- **BLOCKER** — unsafe or silently wrong against a real governed project; must fix before use.
- **HIGH** — produces incorrect results or data loss in common configurations.
- **MEDIUM** — portability, correctness or policy gap with a workaround.
- **LOW** — ergonomics, documentation or performance.

Findings marked **[upstream]** are general defects in SpecFlow itself and should be fixed in the
original. Findings marked **[adaptation]** are LifeOS-specific conventions; upstream may support
them via configuration but they are not bugs.

---

## Index

| ID | Severity | Kind | Summary | Status |
| --- | --- | --- | --- | --- |
| F-01 | BLOCKER | [upstream] | Python dependency graph silently empty on Windows (`str(Path)` vs git `/`) | fixed |
| F-02 | BLOCKER | [upstream] | Every Git call disables hooks and signing, then merges into the user's branch | fixed |
| F-03 | BLOCKER | [upstream] | `adopt.clean` can delete gitignored virtualenvs and tooling | fixed |
| F-04 | HIGH | [upstream] | CodeDNA prepends a second, incompatible header over existing project headers | fixed |
| F-04a | BLOCKER | [upstream] | Hand-picked style list missed the dominant form: 5 of 108 real Python headers detected | fixed |
| F-05 | HIGH | [upstream] | `p.kill()` orphans grandchildren on Windows; handles block worktree removal | fixed |
| F-06 | HIGH | [upstream] | Cargo env overrides defeat the project's pinned `target-dir` and `jobs` | fixed |
| F-07 | HIGH | [upstream] | `accept_batch(waive=True)` merges a batch whose checks failed | fixed |
| F-08 | MEDIUM | [upstream] | `Docs/` vs `docs/` case collision on Windows/macOS | fixed |
| F-08a | HIGH | [upstream] | Write path was case-corrected but the staging path was not; blueprint never committed | fixed |
| F-09 | MEDIUM | [upstream] | Test leaks a SQLite handle; POSIX hides it, Windows raises `WinError 32` | fixed |
| F-10 | MEDIUM | [upstream] | `SPEC_GUESSES` misses common spec layouts | fixed |
| F-11 | MEDIUM | [upstream] | `run_header_jobs()` fires automatically on adopt with no confirmation | fixed |
| F-12 | LOW | [upstream] | Custom check `argv[0]` unrestricted; only shell metacharacters filtered | noted |
| F-13 | LOW | [upstream] | Provider `base_url` / `check_url` accept any HTTPS host | noted |
| F-14 | LOW | [adaptation] | Root `STEPS.md` / `DEVLOG.md` compete with the project's own memory files | staged |
| F-15 | LOW | [adaptation] | Spec path convention is hardcoded to `Docs/specs/` | fixed |
| F-15a | MEDIUM | [upstream] | Agent prompt duplicates the spec dir; changing it points agents at the wrong place | fixed |
| F-15b | LOW | [upstream] | Tests hardcode the spec convention, so retargeting it looks like 4 regressions | fixed |
| F-16 | LOW | [upstream] | Python checks pinned to `sys.executable -I`; no project venv | noted |
| F-17 | LOW | [upstream] | `doctor` misreports a failed hook-gated commit as "already committed" | fixed |
| F-18 | BLOCKER | [upstream] | Locale encoding mojibakes UTF-8; text-mode writes convert LF to CRLF | fixed |
| F-20 | BLOCKER | [upstream] | Adopt queues `describe` jobs that overwrite existing reviewed project specs | fixed |
| F-21 | HIGH | [upstream] | Stem-based spec guesses match a directory's `INDEX.md` as a file spec | fixed |
| F-22 | BLOCKER | [adaptation] | Adopt queues header jobs that rewrite byte-immutable migrations/reference snapshots | fixed |
| F-23 | MEDIUM | [upstream] | Source enumeration drops tests and extensionless scripts, orphaning their reviewed specs | noted |
| F-24 | BLOCKER | [upstream] | Integration worktree lacks gitignored tooling, so the project's own hook rejects every commit | fixed (mechanism) |
| F-25 | BLOCKER | [upstream] | Generated files are not registered in the project's catalog/navigation; admission gate goes 0 → 730 errors | fixed (mechanism) |
| F-25a | LOW | [adaptation] | Re-registration bumped the generated header's date on every run for shebang files | fixed |
| F-26 | LOW | [upstream] | Working-tree gate inventories `.factory/` and crashes on its SQLite files | noted |
| F-27 | MEDIUM | [adaptation] | Provider availability, not the adapter, decides whether any job runs; free tiers differ wildly | adapter shipped |
| F-28 | HIGH (batches) | [environment] | Gemini free tier is 20 requests/day/model; the chain then has no live backend | noted |
| F-29 | LOW | [upstream] | `Fleet.__init__` re-queues `WAITING_MANUAL` jobs, so copy/paste dies on restart | fixed |
| F-30 | HIGH | [upstream + LifeOS] | Generated code files are invisible to governance; the hook rejects them with export/rules drift | fixed (mechanism) |
| F-31 | MEDIUM | [LifeOS] | The target's header parser imports `codedna_tool`, which exists only in the project's pinned venv | fixed |
| F-32 | HIGH | [upstream + LifeOS] | A new static importer makes an existing file's `used_by` stale and the commit is rejected | fixed (Python) |
| F-33 | MEDIUM | [upstream + LifeOS] | Generated document headers keep calling an authored spec a "placeholder"; HTML headers also lose their provenance date on every run | fixed |
| F-34 | MEDIUM | [upstream] | CLI profiles cannot start npm `.cmd` shims on Windows; Qoder CLI wired as a preset with owner-selectable models | fixed |
| F-35 | MEDIUM | [upstream] | Header pass commits once per preserved file, paying the project's full admission hook each time — 114 no-op commits on LifeOS | open |
| F-36 | HIGH (adoption coverage) | [upstream] | Single-call describe refuses files over 40,000 characters — 20 of 131 LifeOS describe targets, each also blocking its chartest | fixed (chunked describe) |
| F-37 | MEDIUM | [upstream] | Chartest prompt never names the check framework; pytest-style output runs 0 tests under `unittest discover`, and credential-looking fixtures trip the retry secret scan | fixed (prompt hint) |
| F-38 | HIGH | [upstream] | `_git` hard-codes a 120 s timeout, but a commit runs the project's 60–110 s admission hook; under load it times out and orphans the hook process tree | fixed (commit headroom + tree kill) |

---

## F-01 — Python dependency graph is silently empty on Windows

**Severity: BLOCKER. [upstream]**

### Evidence

`codedna.resolve()` builds candidate paths with `str(Path(...))`, which is platform-native, then
membership-tests them against a set of paths obtained from `git ls-files`, which Git **always**
emits with forward slashes.

`codedna.py:125`:

```python
cands += [str(r / (mod + ".py")), str(r / mod / "__init__.py")]
```

Reproduced directly on Windows:

```
platform: win32
imports: ['core.helper']
resolve: None
candidate string: 'core\\helper.py'
graph: {'app/loop.py': [], 'core/helper.py': []}
```

Two files that import each other produce an **empty graph**. No exception, no warning.

### Impact

This is the most serious finding because it fails *silently and analytically*, not loudly:

- `adopt.propose()` records `depends_on: []` for every Python file, so the generated plan misstates
  the architecture.
- Module cycle detection never fires; circular modules are not merged or reported.
- `codedna.impacted()` — the reverse-closure blast-radius helper — returns nothing, so any risk or
  impact reasoning built on it is vacuous.
- Agent context packing omits real dependencies, so workers get incomplete packets.

A Windows user would see a plausible-looking plan and never know the analysis was empty.

Note the inconsistency: the JavaScript branch (`codedna.py:136`) already normalises with
`"/".join(norm)`, and the Rust branch uses f-strings with `/`. **Only the Python branch is broken.**

### Recommended upstream fix

Normalise every candidate to POSIX form before the membership test, in all three branches:

```python
for c in cands:
    c = c.replace("\\", "/").lstrip("./")
    if c in files and c != path:
        return c
```

Better: add a single `_posix(p)` helper and use it wherever a `Path` is stringified for comparison
against Git output. Add a regression test that asserts a known Python import cycle resolves on
**both** path conventions, and a test that feeds backslash-style `files` keys to prove the
normalisation is symmetric.

Also audit the rest of the codebase for `str(Path(...))` compared against Git output — the same
class of bug can recur anywhere.

### Fork action

Pending. Will normalise in `codedna.resolve()` and add a Windows-explicit regression test.

---

## F-02 — Git hooks and signing are unconditionally disabled

**Severity: BLOCKER. [upstream]**

### Evidence

`studio.py:247-250`:

```python
def git(self, *args, cwd=None):
    hooks_dir = (self.root / ".factory" / "empty-hooks") if hasattr(self, "state") else (Path(__file__).parent / "empty-hooks")
    return run(["git", "-c", "core.hooksPath=" + str(hooks_dir),
                "-c", "commit.gpgsign=false", *args], cwd or self.root, timeout=60)
```

`fleet.py:203-211` does the same and additionally forces a synthetic identity:

```python
p = subprocess.run(["git", "-c", f"core.hooksPath={hooks}", "-c", "commit.gpgsign=false",
                    "-c", "user.name=SpecFlow", "-c", "user.email=specflow@localhost", *args], ...)
```

`fleet.py:792` then merges the integration branch into the user's working branch:

```python
self._git("merge", "--ff-only", BRANCH)
```

### Impact

SpecFlow is designed to be pointed at an existing repository. Many real repositories enforce
policy in `pre-commit` hooks — linting, secret scanning, licence checks, specification admission
gates, signed-commit requirements. SpecFlow bypasses **all** of them on **every** Git operation,
including the final merge into the user's own branch.

Consequences:

1. Commits that the project's own rules would reject land on the user's branch anyway.
2. `commit.gpgsign=false` silently downgrades a signing policy the owner deliberately configured.
3. The forced `SpecFlow <specflow@localhost>` identity erases real attribution.
4. The user gets no warning that their gates were skipped.

LifeOS is a concrete instance: it has a mandatory specification-first pre-commit admission gate
(`tools/file_specs.py check --staged --with-codedna`). Under upstream SpecFlow that gate would
never run, and unreviewed code would be merged into the owner's branch.

### Recommended upstream fix

Make hook/signing behaviour **respect the project by default**, with bypass as an explicit,
logged opt-in:

- Default: plain `git` argv. Let the repository's hooks and signing config apply.
- Supply a fallback identity **only** when `git config user.name` / `user.email` are unset, so
  commits still work in fresh clones and CI without erasing a configured identity.
- If bypass is ever offered, require an explicit flag, print a prominent warning, and record it in
  the job log and DEVLOG entry.
- If a hook rejects a commit, surface that as a normal check failure (`NEEDS_HUMAN`), not as
  something to route around.

There is a real design tension worth documenting upstream: hooks that depend on **gitignored**
tooling (a project-local venv, a licensed binary) cannot run inside a fresh Git worktree, because
the worktree does not contain ignored files. The honest answer is to fail closed and tell the
user, not to silently disable the hook. SpecFlow should detect this case and report it clearly.

### Fork action

Pending. `lifeos.git_argv()` (already written in `lifeos.py`) returns plain `git` argv and adds an
identity only when the repository has none configured. `studio.git()` and `fleet._git()` will use
it; the `empty-hooks` directory creation will be removed.

---

## F-03 — `adopt.clean` can delete gitignored virtualenvs and required tooling

**Severity: BLOCKER. [upstream]**

### Evidence

`adopt.py` `JUNK` includes a `python-env` group that matches any directory containing
`pyvenv.cfg`. `junk()` walks the whole repo and its only protection is:

```python
rel not in tracked_dirs and not dp.is_symlink()
```

`clean()` re-previews, requires a matching token, checks `is_symlink()`, checks
`resolve().is_relative_to(root)`, and then runs:

```python
_git(root, "ls-files", "--", it["path"])
```

**For a gitignored directory `git ls-files` returns empty output**, which the guard treats as
"not tracked, therefore safe to remove". It then calls `shutil.rmtree(p)`.

### Impact

The guard is inverted for exactly the directories most likely to be precious. Gitignored paths
are disproportionately:

- virtualenvs and tool installs needed to run the project's own hooks and tests,
- local databases and runtime state,
- caches of accepted evidence, exports, and fixtures,
- private material the owner deliberately kept out of Git.

In LifeOS, `private/` is gitignored and holds ~17 GB including `private/tools/codedna-venv`,
which the installed pre-commit hook **depends on**. Upstream `adopt.clean` would offer it as
deletable junk and, on confirmation, remove it — breaking the project's admission gate.

The `python-env` group defaults to `False`, which mitigates but does not fix this: the underlying
`git ls-files` guard is still wrong for every other group, and a user ticking one box reasonably
assumes the tool has verified safety.

### Recommended upstream fix

1. **Never offer a gitignored path as junk by default.** Query `git check-ignore` and exclude
   ignored paths, or require a separate explicit opt-in that names them.
2. Maintain a hard protected list that cannot be selected at all: `private`, `.venv`, `venv`,
   anything containing `pyvenv.cfg`, anything the project's hooks reference.
3. Drop the `python-env` junk group entirely. A virtualenv is **tooling**, not build junk. If
   disk reclamation is wanted, offer it as a separate, clearly-labelled "reinstallable
   environments" action that states the reinstall cost.
4. Keep the existing good parts: expiring single-use preview tokens, recovery copies, containment
   and symlink checks. Those are well designed.

### Fork action

Pending. `lifeos.py` already defines `PROTECTED_DIRS = {"private"}`, `REGENERABLE`, and
`ignored_top_level(root)` (uses `git check-ignore`). `adopt.junk()`/`clean()` will consult them,
and the `python-env` group will be removed.

---

## F-04 — CodeDNA prepends a second, incompatible header

**Severity: HIGH. [upstream]**

### Evidence

`codedna.py:16` defines the marker pair `BEGIN, END = "CodeDNA:", "/CodeDNA"`.
`strip_header()` (`codedna.py:49-59`) requires the first content line to be **exactly**
`f"{c} {BEGIN}"`. `read_header()` returns `None` if stripping changed nothing.
`apply_header()` (`codedna.py:90-97`) then **prepends** a new header when none matched.

Empirically confirmed against real LifeOS files: `read_header()` returned `None` for both
`tools/file_specs.py` and `src/audio_budget.rs`, even though both carry substantial CodeDNA
headers. None of LifeOS's styles matches SpecFlow's exact `# CodeDNA:` / `# /CodeDNA` block, so
all of them are treated as headerless.

### Impact

`apply_header()` prepends a SpecFlow-format header **above** the project's existing one. The file
now has two headers in different formats. Downstream tooling that parses the project's format
reads the wrong block or fails; the file's documented invariants are duplicated and can drift
apart. This is corruption of curated documentation, and it happens mechanically with zero tokens
so it looks like a harmless success in the job log.

Compounded by **F-11**: the header jobs run automatically during adopt.

### Recommended upstream fix

1. Before writing, detect whether the file **already** has a header in any recognised style. If
   it does, **do not touch it** — report "existing project header preserved" and mark the job
   done. Never prepend a second header.
2. Make header styles pluggable, and derive the style list from the target project rather than
   from hand-written examples. Detection must handle a preamble (`#!`, `@echo off`, `<!doctype>`),
   both `// name — …` and `// CodeDNA: name — …`, `#`/`rem` comment blocks, HTML comments, and
   Python module docstrings.
3. Bound each header by its **own closing delimiter**, never by an arbitrary line budget.
4. Treat header rewriting as a **content change requiring review**, not a free mechanical action.
5. Add regression tests using real-world header samples, asserting byte-for-byte preservation.

### F-04a — A hand-picked style list silently misses the project's dominant style

**This is the most important lesson in this record about how to validate a compatibility fix.**

The first fork detector was written against four styles sampled by opening a few interesting
files. It passed its own regression tests and was recorded as "fixed". Running it across **every
tracked file** in a real clone showed it recognised **5 of 108** Python headers:

| Python header form | Count | First detector |
| --- | --- | --- |
| `"""<name>.py — purpose` + `exports:/used_by:/rules:/agent:` | 101 | **missed** |
| `"""CodeDNA: <name>.py — purpose` | 5 | recognised |
| no docstring header | 2 | n/a |

The samples had been drawn from the *minority* form. Three further gaps only appeared at scale:

- **Headers that do not repeat the filename.** `meeting_studio/rooms.py` opens
  `"""Receipt-transaction room and reservation domain actions.` and then carries the full
  `exports:/used_by:/rules:/agent:` block. Requiring `token == basename` rejected it. The
  structured field block is the stronger signal; the filename is optional.
- **Headers longer than the scan window.** `meeting_studio/contracts.py` closes its docstring at
  line **74** because `used_by:` lists dozens of callers. A `min(len(lines), start + 40)` cap
  silently failed to find the terminator. Real headers are not short.
- **`// CodeDNA: name — …` in JavaScript.** The `//` branch handled the bare Rust form
  `// app.js — …` but not the marked form, so `confirmations.js` and `voice-updates.js` were
  treated as headerless and would have received a duplicate.
- **`rem CodeDNA:` after `@echo off`.** All four Windows `.cmd` launchers use batch `rem`
  comments behind a required directive line. Neither the comment token nor the preamble was
  handled.

**Measured consequence if left unfixed:** `apply_header()` on `meeting_studio/__init__.py`
prepends `# CodeDNA:` — a *hash comment* — into a file whose header is a *module docstring*.
Wrong syntax, duplicate metadata, 101 reviewed files affected.

**Recommended upstream fix:** never claim a header detector works from examples you chose.
Enumerate the target repository, classify every file's actual opening lines, and require the
detector to account for 100% of files that demonstrably carry a header. Report the residual
unrecognised list explicitly instead of letting it default to "headerless".

**Fork action:** fixed. `lifeos.project_header_lines()` now recognises all of the above, shares
`lifeos.header_start()` with `codedna.read_header()` so preamble skipping cannot desynchronise
the two, and bounds each form by its own delimiter. Measured on the clone: **108/108 Python
headers, 4/4 `.cmd` headers**, and `apply_header()` rewrites **zero** header-bearing files.
Regressions: `F04HeaderPreservation` (real samples for every form, long-header, preamble,
no-filename docstring, and a negative case for an ordinary docstring).

---

## F-05 — `p.kill()` orphans grandchildren on Windows

**Severity: HIGH. [upstream]**

### Evidence

`fleet.py:62` (`_exec`, the check runner):

```python
os.killpg(p.pid, signal.SIGKILL) if os.name != "nt" else p.kill()
```

`routing.py:92` (`CliProvider.complete`, the agent runner) has the same pattern.

On POSIX, `start_new_session=True` plus `os.killpg` kills the whole process group. On Windows,
`creationflags=0x200` (`CREATE_NEW_PROCESS_GROUP`) is set but `p.kill()` terminates **only the
direct child**. `cargo` spawns `rustc`; `npm` spawns `node`; a shell spawns the real tool. Those
grandchildren survive.

### Impact

- A cancelled or timed-out check keeps compiling in the background, consuming CPU and RAM after
  the UI reports it stopped. The user cannot actually stop work.
- Surviving `rustc`/`link.exe` processes hold open handles inside the integration worktree and
  the build cache. Subsequent `git worktree remove` and temp-dir cleanup then fail with
  `WinError 32` — the same class of failure seen in F-09.
- Repeated timeouts accumulate orphaned compilers until the machine is unusable.

Note `studio.run()` (`studio.py:131-168`) **already does this correctly**, using
`taskkill /PID <pid> /T /F` at line 151. So the fix exists in the codebase; two call sites just
don't use it. That inconsistency is itself worth removing upstream.

### Recommended upstream fix

Centralise one `kill_tree(p)` helper and use it at **all three** sites:

```python
if os.name == "nt":
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=15, check=False)
else:
    os.killpg(p.pid, signal.SIGKILL)
```

Fall back to `p.kill()` if the tree kill fails. Add a Windows test that spawns a child which
spawns a grandchild, cancels it, and asserts the grandchild is gone.

### Fork action

Pending. `lifeos.kill_tree()` is already written; `fleet._exec`, `routing.CliProvider.complete`
and `studio.run` will all call it.

---

## F-06 — Cargo env overrides defeat the project's pinned configuration

**Severity: HIGH. [upstream]**

### Evidence

`studio.py:117-124` (`build_check_env`) unconditionally sets:

```python
env["CARGO_TARGET_DIR"] = str(state_dir / "build-cache")
```

`fleet.py:521` unconditionally sets:

```python
env["CARGO_BUILD_JOBS"] = str(os.cpu_count() or 2)
```

Cargo's precedence is **env var > `.cargo/config.toml`**. So these silently override whatever the
project pinned.

### Impact

LifeOS pins, in `.cargo/config.toml`:

```toml
[build]
target-dir = "private/build-cache"
jobs = 2
```

and tunes `[profile.dev]` / `[profile.test]` (`debug = 0`, `incremental = false`, selective
`opt-level = 2`) to fit a deliberate resource envelope: one warm cache, two jobs, a 4 GiB cache
allowance and a >=3 GiB free-space reserve.

Under upstream SpecFlow:

- Every check builds into `.factory/build-cache` instead, **discarding the warm cache** and
  creating a second multi-GB cache. On a machine already near its disk reserve this is the
  difference between working and failing.
- `CARGO_BUILD_JOBS = os.cpu_count()` can be 16-32x the pinned value, exhausting RAM and blowing
  the resource envelope the owner measured.
- The project's own performance evidence becomes invalid, because the build no longer runs under
  the configuration that evidence was gathered with.

More generally: a tool that runs a project's checks should run them **as the project runs them**.
Overriding build configuration changes what is being verified.

### Recommended upstream fix

Read `.cargo/config.toml` (and the legacy `.cargo/config`) before setting any Cargo env var. If
the project pins `target-dir`, **do not** set `CARGO_TARGET_DIR`. If it pins `jobs`, **do not** set
`CARGO_BUILD_JOBS`. Only supply SpecFlow's own values when the project has expressed no preference.
Apply the same principle to any other build system whose configuration can be overridden by env
(e.g. `npm_config_cache`, `PYTHONDONTWRITEBYTECODE`).

### Fork action

Pending. `lifeos.cargo_settings()` and `lifeos.check_env()` are already written and implement
exactly this precedence. `studio.build_check_env` and `fleet.py:521` will use them.

---

## F-07 — `accept_batch(waive=True)` merges a batch whose checks failed

**Severity: HIGH. [upstream]**

### Evidence

`fleet.py:788-795` exposes `accept_batch(waive=True)`, which proceeds to
`self._git("merge", "--ff-only", BRANCH)` at line 792 even when the batch's checks did not pass,
recording a waiver.

### Impact

A waiver is a legitimate founder decision — but merging known-failing code into the working
branch is a different act from recording that the founder saw the failure. Combining them means
one flag both acknowledges and integrates. On a project where the branch is the source of truth,
that puts broken code into the canonical history with a single call.

### Recommended upstream fix

Separate the two decisions:

- `accept_batch()` should refuse when checks failed, full stop.
- Offer an explicit `accept_batch_with_recorded_waiver(reason=...)` that **requires a non-empty
  reason**, writes it to DEVLOG and the job log, and is surfaced prominently in the UI as
  "integrating KNOWN-FAILING code".
- Never let a bare boolean default path reach a failed merge.

### Fork action

Pending. Will require an explicit reason string and refuse otherwise.

---

## F-08 — `Docs/` versus `docs/` case collision

**Severity: MEDIUM. [upstream]**

### Evidence

`plan.py:537-565` (`materialize`) writes `Docs/briefs/…`, `Docs/adr/…`,
`Docs/blueprints/blueprint.md`; `plan.py:137` returns `Docs/specs/{path}.spec.md`.

LifeOS already has a lowercase `docs/` tree containing its canonical workflow, planning, product
and history documents.

### Impact

Windows and macOS default to case-insensitive filesystems. `Docs/` and `docs/` are **the same
directory**. SpecFlow therefore writes into the project's existing documentation tree, mixing
generated artifacts with curated canonical documents. Git, however, is case-sensitive in its
index, so the repository can end up recording both `Docs/adr/x.md` and `docs/adr/x.md` as distinct
paths pointing at one file — a state that checks out differently on Linux than on Windows.

`studio.safe_path()` normalises case via `resolve()`, so it does not catch this: `Docs/…` resolves
onto the existing `docs/…` and passes validation.

### Recommended upstream fix

Detect an existing directory that case-insensitively matches the intended one and **reuse its
actual on-disk casing**. Never create a second case variant. Add a test that pre-creates `docs/`
and asserts SpecFlow writes into `docs/`, not `Docs/`, and that Git's index contains only one
casing.

**Implementation trap found while fixing this:** the obvious guard does not work. Checking
`if not (parent / part).exists()` before searching for a case variant is useless on a
case-insensitive filesystem, because `parent / "Docs"` **already reports `exists() == True`** when
only `docs/` is on disk. The first version of this fix silently did nothing and its regression test
caught it.

What does work is `Path.resolve()`, which reports the true casing of existing components and
leaves a not-yet-created tail alone:

```
(root / "Docs").exists()          -> True      # wrong casing, but "exists"
(root / "Docs").resolve().name    -> 'docs'    # the real name
(root / "Docs/specs").resolve()   -> ...\docs\specs   # non-existent tail keeps its parent's real casing
```

So compare `(parent / part).resolve().name` against `part`, and substitute only when they differ
**only by case** (guarding against a symlink resolving somewhere else entirely). This is also
cheaper than `iterdir()` on every path component. Gate the whole thing on
`os.path.normcase("A") != "A"` so case-sensitive filesystems are untouched.

### Fork action

Fixed. `lifeos.match_case()` implements the resolve-based comparison and `studio.safe_path()` calls
it per component, so every validated write path reuse the real casing. Regression class
`F08CaseCollision` covers reuse, non-creation when absent, and unchanged path hardening.

### F-08a — Correcting the write path is not enough; the *staging* path must be corrected too

**Severity: HIGH. [upstream]** Found only by running adopt against a real clone.

Fixing F-08 made `safe_path()` write to the real `docs/` directory, and the on-disk result looked
correct. But `plan.materialize()` builds its return list from the **requested** literals:

```python
_w(root, "Docs/blueprints/blueprint.md", ...)      # writes docs/blueprints/blueprint.md
out.append("Docs/blueprints/blueprint.md")          # returns the wrong spelling
```

`fleet._commit()` then filters and stages that list:

```python
self._git("add", "--", *[x for x in paths if (self.integ / x).exists()], cwd=self.integ)
```

On a case-insensitive filesystem `(integ / "Docs/blueprints/blueprint.md").exists()` is **True**,
so the path survives the filter — but Git's index is case-sensitive, and `git add Docs/…` does not
match the file actually sitting at `docs/…`.

**Evidence.** After a real `adopt_apply()` on the clone:

```
$ git status --short
 M DEVLOG.md
?? docs/blueprints/          <- written, never committed
$ git ls-files docs/blueprints/ Docs/blueprints/
                              <- empty: the blueprint is not in the batch
```

The adopt commit silently omitted the blueprint. No error, no warning; the job reported success.
The same class of defect affected `Docs/adr/…`, and `Docs/briefs/…` was worse — upstream never
appended briefs to the return list at all, so a written brief was never staged on any platform.

**Impact.** Generated artifacts are left untracked in the integration worktree. They are absent
from the batch commit, so they vanish on worktree cleanup, are invisible to review, and are not
part of the evidence the founder accepts. Because the failure is silent, it presents as a missing
file much later.

**Recommended upstream fix:** the function that resolves a write path must also be the source of
the path used for staging. Return the resolved relative path from the write helper and append
*that* to the commit list — never re-append the requested literal. Add a test asserting that every
path returned by `materialize()` is stageable verbatim (`set(written) <= set(git diff --cached
--name-only)`), which fails on any spelling mismatch regardless of platform.

**Fork action:** fixed. `plan._w()` now returns the repository-relative path it actually wrote
(or `None` when skipped), and every `materialize()` caller appends that value; briefs are now
staged too. Regressions: `F08aStagingPathsMatchDisk` (helper returns resolved spelling; every
returned path stages verbatim). Confirmed on the clone: `docs/blueprints/blueprint.md` is in the
adopt commit and the worktree has no untracked generated files.

---

## F-09 — Test leaks a SQLite handle; Windows refuses to unlink it

**Severity: MEDIUM. [upstream] — test-only defect, but it blocks the Windows suite**

### Evidence

`tests/test_studio.py:528`:

```python
with sqlite3.connect(self.root/'.factory/factory.db') as c: c.execute('DROP TABLE candidates')
```

`sqlite3.Connection.__exit__` **commits or rolls back the transaction; it does not close the
connection.** This is a long-standing Python gotcha. The connection stays open.

Reproduced in isolation with `python -X dev -m unittest …`:

```
PermissionError: [WinError 32] The process cannot access the file because it is being used by
another process: 'C:\…\Temp\tmp475n0atb\project\.factory\factory.db'
  … tempfile.py:910 onexc → shutil.rmtree → _rmtree_unsafe → os.unlink
ResourceWarning: unclosed database in <sqlite3.Connection object at 0x…>
```

The `ResourceWarning` confirms the leaked handle.

### Audit result: product code is clean

Every production connection site closes deterministically:

| Site | Closes? |
| --- | --- |
| `studio.py:232` (`Desk.db`) | yes — `finally: c.close()` |
| `fleet.py:189` (`Fleet.db`) | yes — `finally: c.close()` |
| `studio.py:184` (`Desk.guard`) | yes — `Desk.close()` |
| `tests/test_studio.py:528` | **no** |

So this is a test bug, not a product bug. Worth stating explicitly so upstream does not go
hunting for a connection leak in `studio.py`.

### Impact

On POSIX, unlinking an open file succeeds, so the leak is invisible and the suite passes. On
Windows the teardown raises and the test errors. One leaked handle is enough to fail the suite,
which undermines confidence in any Windows run.

### Recommended upstream fix

```python
with contextlib.closing(sqlite3.connect(self.root / '.factory/factory.db')) as c:
    c.execute('DROP TABLE candidates')
```

Add `-X dev` (or `PYTHONWARNDEFAULTENCODING`/`-W error::ResourceWarning`) to CI so unclosed
resources fail loudly on **every** platform rather than only on Windows. Consider a shared test
helper for "open a DB, mutate schema, close" so the pattern cannot recur.

### Fork action

Pending. One-line test fix.

---

## F-10 — `SPEC_GUESSES` misses common spec layouts

**Severity: MEDIUM. [upstream]**

### Evidence

`adopt.py:23-37`:

```python
SPEC_GUESSES = ("Docs/specs/{path}.spec.md", "Docs/specs/{stem}.spec.md",
                "docs/specs/{path}.spec.md", "docs/specs/{stem}.spec.md",
                "specs/{stem}.md", "specs/{stem}.spec.md", "{path}.spec.md")
```

LifeOS's canonical convention is `specs/{path}.spec.md` — the **full relative path**, not the
stem, under a top-level `specs/`. That exact form is absent.

### Impact

`adopt.propose()` fails to find existing, reviewed specifications and instead generates fresh
skeletons. On a specification-first project this is worse than useless: it creates a competing
unreviewed spec next to the canonical reviewed one, and the plan points at the wrong document.
The whole value of brownfield adoption — *bend to what the project already has* — is lost.

Note the existing test `tests/test_workflows.py:303` asserts exactly this bending behaviour for
`Docs/specs/service.spec.md`, so the intent is right; the guess list is just too narrow.

### Recommended upstream fix

1. Add `specs/{path}.spec.md` and a few other common layouts (`spec/{path}.md`,
   `docs/spec/{path}.md`, `{path}.md` alongside source).
2. Better: make the convention **configurable** in `specflow.plan.json` (e.g. a `spec_pattern`
   field) so any project can declare its own layout once instead of relying on a guess list.
3. When multiple candidates match, prefer the most specific (full path over stem) and report the
   choice rather than silently picking.

### Fork action

Pending. Will add the LifeOS pattern and make `plan.spec_path()` configurable.

---

## F-11 — Header jobs run automatically on adopt, with no confirmation

**Severity: MEDIUM. [upstream]**

### Evidence

`cockpit.py:182-193` (`adopt_apply`):

```python
planlib.materialize(...)
self._git("add", "-A")
self._commit(...)
q = self.fleet.enqueue("adopt")
self.fleet.run_header_jobs()      # ← no confirmation
```

### Impact

Adopt is the brownfield entry point — the moment a user is pointing SpecFlow at a repository they
already care about. It is exactly the wrong moment to silently rewrite source files. Combined
with F-04, this prepends incompatible CodeDNA headers across the whole codebase in one
unconfirmed action, then commits the result with `git add -A`.

`git add -A` is itself worth flagging: it stages everything untracked and ignored-checking aside,
so any stray local file in the repo gets committed.

### Recommended upstream fix

1. Split adopt into **plan** (read-only, produces a proposal) and **apply** (mutates). Require
   explicit confirmation for apply, and show a diff preview of what will change.
2. Make header jobs a separate, opt-in action. Never bundle them into adopt.
3. Replace `git add -A` with an explicit list of the files SpecFlow actually generated.

### Fork action

Pending. Will remove the automatic `run_header_jobs()` call and stage explicit paths.

---

## F-12 — Custom check `argv[0]` is unrestricted

**Severity: LOW. [upstream]**

`architecture.py:108` validates custom checks by rejecting shell metacharacters
(`| ; & \` $ < >`) but places no constraint on `argv[0]`. Since checks run without a shell the
metacharacter filter is largely redundant, while the actual risk — an arbitrary executable being
named — is unaddressed.

This is bounded by the fact that checks come from a file the **founder** approves, not from a
model, so it is not a remote-code-execution path. Still worth documenting: approving
`specflow.checks.json` means approving arbitrary local program execution. The UI should say so
plainly, and the approval step should display the full argv.

**Fork action:** noted; no change planned beyond clearer approval text.

---

## F-13 — Provider base URL is unconstrained

**Severity: LOW. [upstream]**

`providers.py:104-107`: `check_url` accepts any HTTPS host; `base_url` / `SPECFLOW_API_URL` are
unconstrained. API keys come from the environment only and are never written to disk — that part
is good.

Risk: a typo or a malicious local config can point the provider at an attacker-controlled host,
and the key is sent there. Consider an allowlist of known provider hosts, or at minimum a
first-use confirmation showing the exact host that will receive the key.

**Fork action:** noted; LifeOS use is offline copy/paste, so no provider is configured.

---

## F-14 — Competing root memory files

**Severity: LOW. [adaptation]**

`plan.py:537-565` writes root `STATE.md` (appended via `merge_block`, which is the right
behaviour), `STEPS.md`, `DEVLOG.md`, plus `Docs/adr/` and `Docs/blueprints/`.

LifeOS already keeps canonical equivalents at `docs/planning/STEPS.md`, `docs/history/DEVLOG.md`
and a heavily curated root `STATE.md`. Two checklists and two logs for the same work is a
maintenance hazard and violates the project's one-canonical-document-per-concern rule.

**Upstream lesson:** memory-file locations should be configurable, and SpecFlow should detect and
offer to reuse an existing project checklist/log rather than creating a parallel one.

**Fork action:** staged. Fully isolating these into `.factory/` breaks ~13 upstream assertions
and `studio.safe_path()` rejects `.factory` as a path part, so this is deferred until the safety
patches are validated. Tracked as Stage B.

---

## F-15 — Spec path convention hardcoded

**Severity: LOW. [adaptation]**

`plan.py:137`: `def spec_path(file_path): return f"Docs/specs/{file_path}.spec.md"`.

LifeOS requires `specs/{file_path}.spec.md`. Related to F-10 but distinct: F-10 is about *finding*
existing specs, this is about *naming new* ones.

**Fork action:** fixed. `plan.spec_path()` delegates to `lifeos.spec_path()`, which now derives from
a single `lifeos.SPEC_DIR` constant.

### F-15a — Changing the convention silently desynchronises the agent prompt

Found while fixing F-15, and worth reporting upstream as a latent defect independent of any fork.

**Evidence.** `plan.render_state()` writes the agent reading order into the project's `STATE.md`:

```
1. This file. 2. Your task's 1:1 spec in `Docs/specs/`. 3. CodeDNA headers of the files your spec depends on.
Do not scan the repository. Do not read files outside your task context.
```

That directory is a **second, independent hardcoded literal**. `spec_path()` is the only thing that
decides where specs are actually written. After retargeting `spec_path()` to `specs/`, the generated
STATE still instructed every agent to read `Docs/specs/` — and the very next line forbids them from
scanning the repository or reading outside their task context, so an agent cannot discover the
mistake on its own. It would read a missing or stale spec and proceed confidently.

Nothing in the upstream suite caught this: no test asserts that the prompt and the path generator
agree.

**Impact.** Any project that customises the spec location (or any future upstream refactor of it)
gets agents pointed at the wrong directory, with an explicit instruction not to look elsewhere.
Silent, and it degrades output quality rather than raising an error.

**Recommended upstream fix:** derive every user-facing mention of the spec directory from the same
function/constant that generates spec paths. More generally, audit prompt templates for literals
that duplicate a configurable value — prompts are code, and duplicated config in a prompt is a bug
that no type checker or linter will find.

**Fork action:** fixed. Added `lifeos.SPEC_DIR`; `spec_path()`, `render_state()`'s reading order and
`adopt.SPEC_GUESSES[0]` all derive from it. Regression:
`F10SpecConventions.test_agent_reading_order_matches_where_specs_are_written` asserts the rendered
STATE names the root that `spec_path()` actually writes under.

### F-15b — Upstream tests hardcode the convention, so retargeting it breaks four of them

**Evidence.** Changing `spec_path()` alone produced exactly four failures in an otherwise green
191-test suite, all of them tests asserting a literal `Docs/specs/...` path rather than calling
`spec_path()`:

| Test | Line |
| --- | --- |
| `test_review_fixes.F3Acceptance.test_approval_is_bound_to_content` | 141 |
| `test_workflows.FleetTests.test_secrets_never_sent` | 268, 270 |
| `test_workflows.PlanTests.test_materialize_keeps_founder_text` | 133 |
| `test_workflows.Workflow1Tests.test_copy_paste_idea_to_plan` | 360 |

**Impact.** These are not product bugs — the product behaved correctly. But the suite encodes the
convention twice, so a legitimate configuration change looks like four regressions and costs a
debugging cycle to distinguish. It also discourages exactly the customisation brownfield projects
need.

**Recommended upstream fix:** have tests build expected paths with `planlib.spec_path(rel)` instead
of literals. Keep literal paths only in fixtures that deliberately represent *someone else's*
existing layout (e.g. `AdoptTests`' `Docs/specs/service.spec.md`, which tests that the platform bends
to a pre-existing spec — that one is correct as a literal and was left alone).

**Fork action:** fixed. The four sites now call `planlib.spec_path()`. All four pass.

---

## F-16 — Python checks pinned to the running interpreter

**Severity: LOW. [upstream]**

`studio.py:42-51`: the `python-tests` check runs `sys.executable -I -B -c …` (unittest discovery
over `tests`, requiring a non-empty suite). `ALLOWED_CHECK_ENV_KEYS` (`studio.py:52-57`) strips
`VIRTUAL_ENV`.

So checks always run under **whichever interpreter launched SpecFlow**, isolated from
`PYTHONPATH`, with no way to select the project's own venv. A project whose dependencies live in
`private/tools/my-venv` will fail every Python check with `ModuleNotFoundError`, and the failure
looks like a code problem rather than a configuration problem.

**Recommended upstream fix:** add a `python_interpreter` setting (per-plan or per-check) that
defaults to `sys.executable` but can name a project venv. When a check fails with
`ModuleNotFoundError`, say explicitly which interpreter ran and suggest configuring it.

**Fork action:** noted. LifeOS's active Python track has its own venv; will configure if used.

---

## F-17 — `doctor` misreports a hook-gated commit failure

**Severity: LOW. [upstream]**

`doctor.py:94-117` (`init_project`) appends `.factory/` to `.gitignore`, creates `STATE.md` if
absent, runs `git add STATE.md .gitignore`, and commits via plain `_run` — so here the **real
hook does fire** (inconsistent with F-02, where every other Git call bypasses hooks).

If the hook rejects the commit, `doctor.py:116` reports **"Setup files already committed"**. The
user is told setup succeeded when it did not, and the repository is left with staged-but-uncommitted
files.

**Recommended upstream fix:** check the actual return code and `git status`; report the hook's
real stderr. Never translate a failure into a success message.

**Fork action:** fixed. `doctor.init_project` now uses `lifeos.git_argv` (no signing bypass),
checks `git diff --cached --quiet` to distinguish "nothing to commit" from "commit rejected", and
raises with the hook's real output instead of claiming success. `.gitignore` and `STATE.md` are
read/written through the UTF-8 byte helpers so the project's CodeDNA header survives.

---

## F-18 — Locale encoding and text-mode writes corrupt source on Windows

**Severity: BLOCKER. [upstream]**

This was found only because F-04's fix appeared to work in isolation and then failed in the real
code path. It is the highest-impact Windows defect in SpecFlow.

### Evidence, part A: encoding

SpecFlow reads project source with `Path.read_text(errors="replace")` and no `encoding=`.
Python's default is the **locale** encoding, which on this Windows machine is `cp1252`:

```
preferred encoding: cp1252   utf8_mode: 0
```

LifeOS source is UTF-8. Measured across the repository:

```
tracked files scanned: 453
non-ASCII UTF-8 files: 396      (87% of the repo)
files that are not valid UTF-8: 0
```

Reading UTF-8 bytes as cp1252 does not raise — it produces **mojibake**. An em-dash `—`
(UTF-8 `E2 80 94`) becomes `â€”`. Re-encoding happens to round-trip the bytes, so a naive
"does it round-trip?" check passes while the *text* is wrong.

The consequence is not cosmetic. Demonstrated on the real `src/audio_budget.rs`:

```
header detected from default read_text(): False
header detected from explicit utf-8 read: True
apply_header changed the file:            True
```

So **F-04's header-preservation guard is defeated by the encoding bug**: the em-dash that
identifies the Rust header style is mojibaked, detection fails, and a second incompatible header
gets prepended to a file that already had one. The two bugs had to be fixed together.

Mojibake also reaches the model: `fleet.py:440`'s `read` lambda packs agent context from
`read_text(errors="replace")`, so workers receive corrupted source and corrupted specs.

### Evidence, part B: newlines

`Path.write_text()` opens in text mode with `newline=None`, which translates every `\n` to
`os.linesep`. On Windows that is `\r\n`. Demonstrated:

```
LF in  -> bytes out: b'// a\r\n// b\r\n// c\r\n'
os.linesep: '\r\n'
```

So **every file SpecFlow writes on Windows becomes CRLF**, including files that were LF.
LifeOS has `core.autocrlf=false` and 31 tracked CRLF files among 422 LF files. With autocrlf off,
Git records a **whole-file diff** for every touched file even when nothing semantic changed.
That destroys reviewability, inflates history, and invalidates any "only these lines changed"
claim.

The upstream tests do not catch this because they read back with `read_text()`, which translates
CRLF back to LF — the corruption is invisible to a text-mode round-trip assertion.

### Impact

- Curated project documents (LifeOS `STATE.md`, `.gitignore`, both of which carry UTF-8 CodeDNA
  headers) are mojibaked on read and rewritten with mixed encoding.
- Header preservation silently fails, causing the F-04 corruption.
- Agent context is corrupted, so model output is derived from wrong input.
- Every written file gets a whole-file line-ending diff.

### Recommended upstream fix

Never use implicit-encoding text I/O for project files. Read and write **bytes**, decode UTF-8
explicitly, and carry the file's original newline convention through the edit:

```python
def read_source(path):
    raw = Path(path).read_bytes()
    nl = "\r\n" if b"\r\n" in raw else "\n"
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n"), nl

def write_source(path, text, nl="\n"):
    Path(path).write_bytes(text.replace("\r\n", "\n").replace("\n", nl).encode("utf-8"))
```

Normalising to LF internally keeps existing regexes working; restoring the original convention on
write keeps Git diffs minimal. Audit **every** `read_text`/`write_text`/`open()` call that touches
project files — there were ~20 in v0.9.

Running the whole process with `-X utf8` fixes part A but **not** part B, and does not propagate to
check subprocesses launched with `-I` (which implies `-E`, ignoring `PYTHONUTF8`). It is not a
sufficient fix on its own.

Add tests that assert on **bytes**, not on `read_text()`, and that cover a non-ASCII UTF-8 file in
both LF and CRLF forms.

### Fork action

Fixed. `lifeos.read_source()` / `lifeos.write_source()` added and applied to every project-facing
I/O site in `fleet.py` (header jobs, integration writes, worktree candidate writes, DEVLOG append,
STEPS ticking, agent-context reads, spec reads), `plan.py` (`_w`, `merge_block` input),
`adopt.py` (source, spec and header reads), `doctor.py` (`STATE.md`, `.gitignore`) and
`cockpit.py` (`STATE.md` context). `_integrate` preserves an existing destination's newline
convention and defaults new files to LF. Regression class `F18SourceEncoding` asserts byte-level
round-trips for both conventions and for Bengali + em-dash content.

---

## F-20 — Adopt overwrites existing reviewed project specifications

**Severity: BLOCKER. [upstream]**

Found by running `adopt.scan` / `adopt.propose` against a real clone of LifeOS, not by reading
code. This is the most damaging behaviour for any specification-first project.

### Evidence

`fleet.py:313-315` (v0.9 line numbers):

```python
spec_exists = (self.integ / f["spec"]).exists() and not planlib.spec_problems((self.integ / f["spec"]).read_text())
if not spec_exists:
    new.append(("describe", f, []))
```

`planlib.spec_problems()` validates against **SpecFlow's own section template**
(`Metadata & Governance`, `Requirements & Domain Invariants`, `Protocol / UI/UX Contract`,
`Core Logic & Typed Function Signatures`, …). A project that already has its own spec schema
fails that check even when its specs are complete, reviewed and frozen.

Measured on the real LifeOS clone:

```
specs/tools/file_specs.py.spec.md      -> 25,640 bytes, 8 "problems"
specs/tests/test_file_specs.py.spec.md -> 13,429 bytes, 8 "problems"
     missing section: Metadata & Governance
     missing section: Requirements & Domain Invariants
     missing section: Protocol / UI/UX Contract
     missing section: Core Logic & Typed Function Signatures
```

Both are canonical, independently reviewed specifications with frozen review receipts under
`specs/reviews/<path>/<digest>.review.json`.

### Impact

The chain is: template mismatch → `spec_exists = False` → a `describe` job is queued → a model
regenerates the spec from source → `_integrate()` writes it to `f["spec"]` **unconditionally**.

So adopting a governed project would:

1. **Overwrite reviewed, frozen specifications** with model-generated prose in a foreign format.
2. Invalidate the digest-keyed review receipts, so the project's own admission gate then rejects
   every affected file.
3. Report this as normal progress ("describe job integrated"), with no warning that owner-authored
   canonical work was replaced.

`planlib.materialize()` correctly uses `overwrite=False` for spec skeletons, which shows the
intent to preserve existing specs — but the describe-job path bypasses that protection entirely.

### Recommended upstream fix

Distinguish **a spec the project already had** from **a skeleton SpecFlow just generated**.
Record it in the plan (the fork adds `spec_existing: bool` per file, set from whether `_find_spec`
matched on disk). Then:

- If the spec pre-existed, **never** queue a describe job for it and never write to it. A template
  mismatch is a convention difference to *report*, not work to *do*.
- If SpecFlow generated the skeleton, filling it is legitimate and unchanged.
- Surface the mismatch to the founder as a note and in DEVLOG, naming the file and saying it was
  left untouched.
- More generally: `_integrate()` should refuse to overwrite an owner-authored file without an
  explicit, per-file confirmation.

Also consider making the spec template pluggable so an existing project schema can be validated
on its own terms instead of being scored as 0% complete.

### Fork action

Fixed. `adopt.propose()` records `spec_existing`; `plan.validate()` defaults it;
`fleet.enqueue("adopt")` treats an existing owner-authored spec as satisfied and appends a DEVLOG
note when its template differs; `adopt.scan()` excludes those files from `describe_jobs` and
reports the count as a note. Regression class `F20ExistingSpecsAreNeverRegenerated` asserts the
spec's bytes are unchanged, no describe job is queued, and a generated skeleton still gets one.

---

## F-21 — Stem-based spec guesses match a directory's navigation index

**Severity: HIGH. [upstream]**

### Evidence

`SPEC_GUESSES` includes `specs/{stem}.md`. For `meeting_studio/web/index.html` the stem is
`index`, so the candidate is `specs/index.md`. LifeOS keeps a navigation index at
`specs/INDEX.md`, and on a case-insensitive filesystem `(root / "specs/index.md").is_file()` is
**True**.

Observed in the real clone's generated plan:

```
PROPOSE specs that ALREADY EXIST on disk: 2
    meeting_studio/web/index.html -> specs/index.md          <-- WRONG: this is specs/INDEX.md
    tools/file_specs.py           -> specs/tools/file_specs.py.spec.md   <-- correct
```

### Impact

The plan binds a source file to a **directory navigation document** as its 1:1 specification.
`scan` counts it as "spec present", inflating the alignment score. Combined with F-20, a describe
job would then be queued against that path — and on a case-insensitive filesystem writing
`specs/index.md` lands on `specs/INDEX.md`, **overwriting the specs directory's index**.

Any project that uses per-directory `INDEX.md` or `README.md` files (a common documentation
convention) and has a source file named `index.*` or `readme.*` hits this. `index.html`,
`index.js`, `index.ts` and `__init__`-adjacent entry points are extremely common.

### Recommended upstream fix

A directory's own index or readme is navigation, never a 1:1 file specification. Exclude those
basenames from stem-based guessing:

```python
NAV_DOCS = {"index.md", "readme.md"}
...
if Path(rel).name.lower() in NAV_DOCS:
    continue
```

Prefer full-path patterns (`specs/{path}.spec.md`) over stem patterns, and consider validating
that a candidate actually looks like a spec before binding it.

### Fork action

Fixed. `adopt.NAV_DOCS` added and `_find_spec()` skips those basenames. Regression class
`F21NavigationDocsAreNotSpecs` covers `INDEX.md`, `README.md`, and confirms a real
`specs/web/index.html.spec.md` is still found.

---

## F-22 — Adopt offers to rewrite byte-immutable provenance files

**Severity: BLOCKER. [adaptation], with an [upstream] design gap**

Found by enumerating what a real `adopt_apply()` actually proposed on the clone.

### Evidence

`adopt.propose()` offered **133 files**, including:

- **7** `migrations/*.sql` — each opening directly with `CREATE TABLE` / `CREATE INDEX`, no header
- **4** `references/eduos/EXCERPT-*.rs` / `.css` — third-party reference snapshots

For every one of these, `codedna.comment_for()` returns a comment token (`--` for SQL, `//` for
Rust), so `fleet.enqueue("adopt")` queued a **header job**. Running it would call `apply_header()`,
which — seeing no existing header — prepends one:

```
migrations/0001_s1.sql   ->  "-- CodeDNA:\n-- file: migrations/0001_s1.sql\n…" + original bytes
```

LifeOS's own authority, `tools/codedna.py:91`, defines exactly which files may carry headers:

```python
return path.suffix in {".rs", ".py", ".js", ".mjs", ".cjs", ".css"} \
    and parts[0] not in {"references", "assets", "migrations"} and "vendor" not in parts
```

Everything else gets **catalog metadata plus an `immutable_sha256`**, and the gate *refuses*
enrichment when those bytes change (`tools/codedna.py:246`, `:391`). The repository's
`.gitattributes` reinforces this with `references/** -text` and `static/vendor/** -text`.

### Impact

Prepending a header to a migration changes its bytes, invalidates its recorded immutable digest,
and hard-fails the project's admission gate — after the provenance baseline has already been
destroyed. Migrations and reference snapshots are evidence; they are not editable source. This is
the same failure mode as F-20 (overwriting reviewed specs) but for a different class of protected
artifact, and it is irreversible without restoring from Git.

The upstream design gap: SpecFlow has **no concept of a file that must never be rewritten**. It
classifies files as "existing" vs "new" and assumes every existing source file is a legitimate
header target. Vendored dependencies, generated lock files, binary-ish assets, migrations and
reference excerpts are all common in real repositories and all must be exempt.

### Recommended upstream fix

1. Add an explicit immutable/exempt classification, consulted before queueing any job that writes
   to an existing file. Derive it from signals the project already publishes rather than a
   hardcoded list: `.gitattributes` entries marked `-text` or `binary`, vendored directories,
   migration/schema-history directories, and any project-declared protected paths.
2. `git check-attr --stdin -z text binary` is a cheap authoritative way to ask Git which paths it
   has been told to preserve verbatim; batch it once per scan rather than per file.
3. Report exempt files separately in the scan/adopt summary so the founder can see they were
   deliberately skipped, and exclude them from the CodeDNA coverage score denominator — otherwise
   immutable files permanently depress the score and imply work that must never be done.
4. Never let a "mechanical, 0 tokens" job write to a file the project has marked immutable.

### Fork action

Fixed for the corruption path. `lifeos.IMMUTABLE_TOP_DIRS` / `lifeos.header_exempt()` encode the
project's authoritative rule (`references`, `assets`, `migrations` top-level; any `vendor`
component), and `fleet.enqueue("adopt")` no longer queues header jobs for exempt paths.
`fleet._header_job()` re-checks the exemption at execution time as well, so a job queued by an
older build cannot rewrite provenance after an upgrade (item 4). Regression:
`F22ImmutableProvenance` — classification, no header job queued, migration bytes unchanged after
an explicit `run_header_jobs()`, and an already-queued job row inserted directly into `fleet.db`
still leaves the migration untouched.

Item 3 was split. The **work estimate** is fixed: `adopt.scan()`'s `header_jobs_zero_tokens` now
applies the same exemption as the queue, so the advertised count matches what is actually queued
(it previously said 126 while 117 jobs were created — the estimate promised work on files the
executor then silently skipped). Confirmed on the clone: **35 exempt tracked files**, zero header
jobs queued for them, zero bytes changed.

**Residual, noted not fixed:** `adopt.scan()` still counts exempt files in the CodeDNA coverage
denominator, so the clone's adoption score is depressed by files that must never carry a header.
This is a reporting inaccuracy, not a safety issue. Changing it moves the headline score, which
is an owner-visible number, so it is recorded rather than quietly adjusted.

---

## F-23 — Source enumeration orphans reviewed specs for tests and extensionless scripts

**Severity: MEDIUM. [upstream] design gap**

### Evidence

`adopt._sources()` (`adopt.py:125`) admits a tracked file only if all three hold:

```python
if p.suffix.lower() not in codedna.SOURCE_EXT or set(p.parts[:-1]) & SKIP_DIRS or TEST_RX.search(f):
    continue
```

So it drops every file without a recognised extension, and every file matching `TEST_RX`
(`tests/…`, `test_…`, `…_test.py`, `…test.js`). Tests exist in the plan only as the `test` field
attached to a source file, never as entries in their own right.

LifeOS's specification-first policy requires a canonical companion spec for **every** code file,
explicitly including tests and platform scripts. The clone has three real file specs (the other
tracked `specs/` entries are `INDEX.md` navigation and review receipts):

| Reviewed spec | Target | In proposed plan? |
| --- | --- | --- |
| `specs/tools/file_specs.py.spec.md` | `tools/file_specs.py` | yes |
| `specs/tools/pre-commit.spec.md` | `tools/pre-commit` | **no** — extensionless, fails `SOURCE_EXT` |
| `specs/tests/test_file_specs.py.spec.md` | `tests/test_file_specs.py` | **no** — matches `TEST_RX` |

`adopt.scan()` therefore reports `specs.present: 1` for a project with three reviewed specs, and
the generated blueprint omits two specified artifacts entirely.

### Impact

The plan misrepresents the project, and the misrepresentation is silent. Two reviewed, frozen
specs are orphaned: not listed in the blueprint, not linked to a module, not counted in the
alignment score, and not protected by the F-20 "keep existing specs" path because their target
file was never proposed. A founder reading the scan output would conclude the project has almost
no specification coverage when it has reviewed coverage for its admission gate itself.

Extensionless executables are common (`tools/pre-commit`, `scripts/deploy`, git hooks, `Makefile`
targets). Detecting them by extension alone systematically excludes a repository's operational
scripts — often the highest-risk files.

### Recommended upstream fix

1. Admit extensionless files that are demonstrably executable: Git's mode bit (`100755`) or a
   `#!` shebang on the first line. Both are cheap and authoritative.
2. Make test-as-first-class-entry a project setting. When the project specs its tests, enumerate
   them as plan entries with their own `spec`, and keep the existing `test` attachment for
   projects that do not.
3. Regardless of (1) and (2), **report orphaned specs**: spec files present in the repository
   whose target is not in the plan. A coverage number that silently ignores existing reviewed
   work is worse than no number.

### Fork action

**Noted, not fixed.** Items (1) and (2) change the shape and counts of the plan and break upstream
assertions such as `out["files"] == 4`; they need the same deliberate treatment as F-14 rather
than a quiet behavioural change. Item (3) is a safe additive report and is the recommended first
step upstream. Recorded here so the owner can decide before the fork is pointed at the real
repository.

---

## F-24 — The integration worktree cannot run the project's own Git hook

**Severity: BLOCKER. [upstream] design gap**

### Evidence

F-02 correctly stopped SpecFlow from disabling hooks. That fix is necessary, and it immediately
exposes a second problem: **the hook now runs, and it fails.**

SpecFlow commits from a linked worktree at `.factory/integration`. Git does not copy ignored files
into a worktree, so the project's local tooling is absent there:

```
$ cd .factory/integration && git rev-parse --show-toplevel
C:/Project/LifeOS-sandbox/.factory/integration

$ ls -d private/tools/codedna-venv
ls: cannot access 'private/tools/codedna-venv': No such file or directory
```

LifeOS's `pre-commit` hook resolves its interpreter relative to that toplevel:

```bash
ROOT="$(git rev-parse --show-toplevel)"
PYTHON="$ROOT/private/tools/codedna-venv/Scripts/python.exe"
if [[ ! -f "$PYTHON" ]]; then
    echo "LifeOS CodeDNA environment missing. Follow tooling/CODEDNA.md setup." >&2
    exit 1
fi
```

Installing the project's real hook into the disposable clone and attempting an ordinary commit:

```
$ git commit -m "probe: real admission gate"
LifeOS CodeDNA environment missing. Follow tooling/CODEDNA.md setup.
COMMIT_EXIT=1
```

**Every** SpecFlow commit fails this way — not just the first. The fleet would queue work, run it,
and then be unable to land any of it.

### Why the earlier validation missed this

`validate_clone.py` installs a marker hook (`printf 'hook fired'; exit 0`) to prove F-02 — that
hooks are invoked rather than bypassed. It proves invocation, **not passage**. A no-op hook cannot
detect that the real hook is unsatisfiable in a worktree. This is lesson #1 again, one level up:
a spy proves a call happened, not that the call succeeds.

### Impact

This is not LifeOS-specific. Any project whose hook depends on gitignored local state hits it:
a Python venv, `node_modules`, a downloaded binary, a `.env`-driven config, a pre-commit framework
cache. That is most real projects. Upstream's original `core.hooksPath=/dev/null` accidentally
"worked" here precisely because it bypassed the gate — which is why F-02 was a blocker. Fixing
F-02 honestly converts a silent bypass into a loud, total inability to commit.

### Recommended upstream fix

1. Treat "the project's hook cannot run in this worktree" as a first-class, actionable failure.
   Surface the hook's stderr to the founder verbatim; never retry, never bypass, never mark the
   job accepted.
2. Before queueing work, run a **hook preflight**: attempt one trivial commit in the integration
   worktree and report the result. Finding this out after 117 jobs is wasteful; finding it out
   before any job runs is cheap.
3. Offer an explicit, owner-approved provisioning step for the project's declared local tooling
   (e.g. recreate the venv in the worktree, or let the project configure a shared absolute path).
   Do not guess, and do not copy credentials or runtime state.
4. Document that a project whose hook resolves tooling via `git rev-parse --show-toplevel` needs
   either a worktree-independent path or provisioning. This is a compatibility requirement, not a
   project bug.

### Fork action

**Fixed (mechanism).** `governance.provision_hook_env()` reads an owner-editable
`.factory/hook-env.json` and links each declared gitignored directory from the project root into
the integration worktree (Windows directory junction). It refuses a tracked path, a path that
escapes the worktree, a source that is not an existing directory, and a destination whose existing
content differs. For LifeOS the single entry is
`"private/tools/codedna-venv": "C:/Project/LifeOS/private/tools/codedna-venv"`. Verified: the
project's real `pre-commit` hook now passes in `.factory/integration` and the job commit landed.
Nothing is bypassed; an unsatisfiable hook still fails loudly.

---

## F-25 — Generated files are invisible to the project's own admission gate

**Severity: BLOCKER. [upstream] design gap**

### Evidence

Even with the interpreter problem worked around (`LIFEOS_CODEDNA_PYTHON`, a documented override),
LifeOS's mandatory gate rejects SpecFlow's output. Same clone, same interpreter, same command —
the only difference is whether SpecFlow has adopted it:

| Gate run | Files | Errors | Result |
| --- | --- | --- | --- |
| Pristine clone at `25b12d1` | 453 | **0** | `passed: true` |
| After SpecFlow adopt | 589 | **730** | `passed: false` |

SpecFlow took a repository whose admission gate passes cleanly and made it fail. Error taxonomy:

| Count | Error | Cause |
| --- | --- | --- |
| 270 | `missing or stale document header` | 135 new documents carry no LifeOS CodeDNA header (reported by two gate passes) |
| 137 | `stale file context review` | new files have no review receipt; `STATE.md` was modified |
| 136 | `missing file context` | no entry in `tooling/FILE-CONTEXT.json` |
| 136 | `not reachable from STATE` | new files are not linked from canonical navigation |
| 21 | `stale or incomplete detailed index` | 4 existing `INDEX.md` made stale; 17 expected in new directories |
| 15 | `missing directory purpose` | new directories undeclared |
| 15 | `directory lacks INDEX` | new directories have no index |

Attribution was checked against `git diff --name-status 25b12d1 HEAD`: **136 added, 1 modified
(`STATE.md`), 0 pre-existing source files touched.** Every error is caused by SpecFlow's own
additions. Nothing existing was damaged — the F-04/F-20/F-22 preservation fixes hold. The damage
is entirely of the form "created a file the project's rules require to be registered, and did not
register it."

Four existing navigation documents were made stale by the additions: `INDEX.md`, `docs/INDEX.md`,
`specs/INDEX.md`, `specs/tools/INDEX.md`. Note that `specs/` is LifeOS's **real, pre-existing**
specification directory: SpecFlow injected 133 skeletons into it and invalidated its index.

### Impact

SpecFlow's model is "write files, commit them." LifeOS's model — and any project with a real
admission gate — is "a file exists only once it is catalogued, headered, indexed and reachable
from the canonical entry point." SpecFlow satisfies none of those, so its output is uncommittable
by construction under the project's own rules.

This is the deeper version of F-14. F-14 said the root memory files *compete*; F-25 says the
generated artifacts are *rejected*. The practical consequence is identical and total: adopt
cannot land.

It also interacts with the project's specification-first policy. The 133 generated spec skeletons
are placeholders, not reviewed specifications; writing them into `specs/` alongside three real
frozen specs mixes unreviewed scaffolding into a directory whose contents are supposed to be
authoritative.

### Recommended upstream fix

1. **Detect the project's admission gate and run it before proposing.** If `pre-commit` exists,
   the plan is not adoptable until its output can pass it. Report this as a precondition, not a
   surprise at commit time.
2. **Integrate with the project's catalog instead of ignoring it.** Where a project publishes a
   machine-readable file catalog and navigation indexes, a generated file must be added to them
   in the same commit. Where it does not, SpecFlow's own `STATE.md` block is sufficient.
3. **Never write into a directory the project already uses for authoritative artifacts** without
   an explicit owner decision. `specs/` here is not empty scratch space.
4. **Make placeholder generation opt-in for brownfield repos.** A project that already specs its
   files does not want 133 skeletons; it wants its 3 real specs recognised (see F-23) and the
   gaps reported.

### Fork action

**Fixed (mechanism), as a project-agnostic registration pass.** `governance.register()` runs
after every integration commit when the target publishes the catalog/validator pair
(`tooling/FILE-CONTEXT.json`, `tools/codedna.py`, `tools/validate_seed.py`). It loads the target's
own tools so formats cannot drift, authors only missing catalog entries and directory purposes,
labels everything as generated and unreviewed, refreshes the target's own indexes, and adds the
document header to generated artifacts only — source-code carriers and reviewed specs are never
touched. Verified on the integration worktree: after registering the generated files and
integrating a new `describe` job, the project gate reports **606 files, 0 errors, `passed: true`**.

---

### F-25a — Re-registering a generated artifact changed its header date on every run

**Severity: LOW. Kind: [adaptation]. Status: fixed.**

The registration pass decides whether a generated header is already present by testing whether the
file text starts with that header's first line. For a script that starts with `#!`, the test is
always false, so the header was rebuilt with the current date on every commit. The first commit made
after F-25 landed changed `tools/pre-commit` by exactly one line:
`agent: specflow-adopt | local | 2026-11-08 | ...` became `... 2026-11-09 ...`.

Fixed in `governance.register()`: an existing `specflow-adopt` date is reused, and the presence test
now looks past the shebang. Verified by running `register()` twice against the integration
worktree — both runs returned `[]` and left `git status` clean. Without this, every future batch
commit would carry an unrelated one-line diff in the project's hook.

---

## F-26 — The working-tree gate inventories `.factory/` and crashes on its databases

**Severity: LOW. Kind: [upstream]. Status: noted.**

`validate_seed.SKIP` excludes `.git`, `private`, `__pycache__`, `target`, `node_modules`, `.venv` and
`.codedna.lock`, but not `.factory`. The cockpit lives inside the target repository and keeps
`factory.db` / `fleet.db` there. In a project that does not already ignore `.factory`, the
working-tree form of the project's gate (`python tools/codedna.py gate`) inventories the SQLite
files as text and dies with `UnicodeDecodeError: 0x8a` before reporting anything.

Evidence: `evidence/gate-worktree-factory.json`. The staged form (`gate --staged`) is index-only and
therefore immune, and the commit path uses that form, so this never blocks a batch.

**Fork action taken:** none. Adding `.factory` to the target's `.gitignore` would be a project
change rather than a compatibility fix. Recorded so upstream can add its own state directory to the
enumeration skip when it runs inside a target repository.

---

## F-27 — Provider availability, not the adapter, decides whether any job runs

**Severity: MEDIUM. Kind: [adaptation]. Status: adapter shipped; credentials remain owner actions.**

Field notes from wiring every installed coding CLI into one failover chain on 2026-11-09. Every row
was measured, not assumed.

| Backend | Headless form | Observed state | Verdict |
| --- | --- | --- | --- |
| Gemini CLI | `gemini -m <model> -o json -p <prompt>` | answers `PROBE_OK`; latency 10 s → 170 s on the free tier | works |
| Gemini native API | `POST /v1beta/models/<m>:generateContent` | HTTP 200 | works |
| Gemini OpenAI-compatible alias | `POST /v1beta/openai/chat/completions` | 60 s timeout, 0 bytes | unusable |
| Qoder CLI 1.1.85 | `qodercli -p ... -o json --model ...` | "Not logged in" | needs interactive login |
| Command Code 1.88.5 | `command-code -p ... --output-format json` | "Not authenticated" — **even with `CMD_LOCAL_ONLY=1`, `--local-only` and a configured BYOK provider** | needs account login first |
| OpenCode 2.2.6 | `opencode run -m ... --format json` | Zen free models: `429 FreeUsageLimitError`, retry after ~21 h. `-m google/gemini-3.8-flash`: answered `OC_OK` interactively; headless run hit `ECONNRESET` and retried until killed | works interactively; not a reliable fallback |
| Claude Code 2.1.251 | `claude -p --output-format json` | no `ANTHROPIC_API_KEY` | unconfigured |
| Qwen Code 0.18.0 | `qwen -p ... --auth-type openai` | "No auth type is selected" | unconfigured |

Two name-level traps worth passing upstream. First, installed Gemini CLI defaults
(`gemini-2.5-flash-lite`, `gemini-2.5-pro`) return 404 "no longer available to new users", so a
"working install" fails on the first call until `-m` names a current model. Second, the DeepSeek key
present in the environment has no balance (`Insufficient Balance`); a key being set says nothing
about whether a call will succeed. Free-model lists also move: OpenRouter's live catalogue had 16
zero-priced models, none of them the id that was assumed from documentation.

Two backend behaviours matter for a launcher. Command Code refuses to route to a BYOK provider until
the account itself is logged in, so its documented "local-only, never contact our backend" mode is
not usable without an interactive login (measured). OpenCode answered `OC_OK` interactively with
`-m google/gemini-3.8-flash`, then under the launcher hit `ECONNRESET` and retried instead of
exiting, so it was still running when the per-backend timeout killed it. Retry-forever is a normal
agent behaviour and the launcher's timeout is the correct boundary — but a backend that never exits
cannot be trusted as a fallback without one.

**Fork action taken:** `chain.py` (in-process provider chain) and `cli_agent.py` (CLI and subagent
launcher) share one failover policy: try in order, record the refusal reason, cool a failed member
down with doubling backoff, answer from the next. A CLI member adapts into the same provider
contract, so `SPECFLOW_CHAIN=cli:qodercli,gemini` is valid, and `routing.load()` uses the chain
automatically when `SPECFLOW_CHAIN` is set. Proven on 2026-11-09: `qodercli` failed on auth and the
same call answered from `gemini` with `FAILOVER_OK`.

Two launcher defects found by doing it for real: `gemini -p` also reads piped stdin and blocks
forever on a parent's inherited pipe (fixed with `stdin=DEVNULL`), and a CLI that answers in 10 s can
take 170 s minutes later, so the per-backend timeout must be generous and the chain must be able to
move on.

**Still an owner action:** `qodercli login`, `cmd login` (or a funded DeepSeek key), and
`OPENROUTER_API_KEY` if OpenRouter's free models are wanted. Until then the only live path is the
Gemini free tier.

---

## F-28 — The Gemini free tier is 20 requests per day per model

**Severity: HIGH for batch work. Kind: [environment]. Status: noted; no adapter can manufacture
quota.**

The only backend that answered without an owner action turned out to have a hard daily ceiling.
After roughly a dozen probes the API returned, verbatim:

- `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, with quota dimensions
  `location: global`, `model: gemini-3.8-flash`, `quotaValue: "20"`;
- a `google.rpc.RetryInfo` with `retryDelay: "2737s"`.

So a free-tier key buys 20 model calls per day **per model**, not 20 per minute, and the retry
hint is tens of minutes away because the window is the calendar day. A file-by-file adoption of a
real project needs hundreds of calls; one batch can consume the whole day before a single module is
finished. OpenCode surfaced the identical quota body through its own Gemini provider, which
confirms the limit is attached to the key and model, not to a CLI.

What the chain did was correct: Gemini cooled down, the next member was tried, every refusal reason
was recorded, and the job was left in `WAITING_MANUAL` rather than being reported as sent. Recorded
as environment because failover moves work; it does not create capacity. Practical guidance for the
upstream docs: treat a free tier as suitable for evaluation and single jobs, not for a multi-file
adoption; cap jobs per day at the published quota and prefer one strong model per meaningful task
over per-file retries.

---

## F-29 — `Fleet.__init__` re-queues jobs that are waiting for a human

**Severity: LOW. Kind: [upstream]. Status: fixed, with a regression test.**

Restart recovery re-queues jobs that were `RUNNING`, `CHECKING` or `INTEGRATING` — and, in the same
`UPDATE`, `WAITING_MANUAL`. The last one is not an interrupted machine run: it is a person holding
the prompt and about to paste a reply. Any later `Fleet` construction (a second process, a script
that calls `manual_reply` on its own, the cockpit reopening the project) silently moves that job
back to `QUEUED`, and the reply is then rejected with "Copy this job's prompt first".

Hit twice during the 2026-11-09 field test; the integrated job's own log opens with
`Interrupted; re-queued.` twice before the successful attempt. The workaround was to call
`manual_prompt` and `manual_reply` inside one process. Fixed by excluding `WAITING_MANUAL` from the
recovery `UPDATE` (`fleet.py:173-177`). Regression test
`tests/test_review_fixes.py::F29ManualRestart` creates a manual-mode job, leaves it waiting,
constructs a new `Fleet` on the same root, and asserts the job is still waiting.

---

## F-30 — Generated code files are not admissible by default

**Severity: HIGH. Kind: [upstream + LifeOS integration]. Status: fixed in the fork.**

F-25 taught governance to register generated *documents*. Generated *code* — the whole point of
`chartest` and `code` jobs — was silently skipped by `register()`'s inventory loop, which only
handled files with a document carrier. A `chartest` reply therefore reached the project's hook in
one of two states, both rejected:

| Gate message | Cause |
| --- | --- |
| `missing file context` / `not reachable` | no catalog entry, no directory purpose, no index row |
| `missing semantic CodeDNA` | the raw reply has no docstring carrier at all |
| `export_drift` (`missing=['PackageMarkerTest', 'ROOT', ...]`) | a hand-written `exports: none` over real public symbols |
| `source rules differ from catalog` | header rules and catalog rules were authored independently |

The sequence that exposed it was itself a fork bug: the first commit attempt failed *after*
writing a carrier and catalog entry; the retry re-wrote the reply's raw text over that carrier,
and the skip rule ("an entry exists, so a human reviewed this") then preserved the raw text
forever.

Fixed in `governance.py`:

- code files go through the same registration as documents: catalog entry, directory purpose,
  navigation row, source-header carrier;
- the carrier's `exports:` list is derived from the module AST with the project verifier's own
  rules (public functions/classes and uppercase constants), never a hard-coded `none`;
- an entry this module authored is marked `generated_by: specflow-adopt` (or recognised by its
  exact generated purpose/rules), so a generated file is always re-registerable, while an entry
  with any other provenance is never rewritten;
- `Fleet._commit` stages outputs **before** calling `register()`, because the project's inventory
  is `git ls-files`-based and a brand-new file would otherwise be invisible.

Verified end-to-end: `chartest:meeting_studio/__init__.py` integrated as commit `70b9193` with
6 passing tests, a derived `exports` line, and the project's own `verify` + seed gate green
(607 files, 0 errors).

---

## F-31 — The target's header parser needs the project's venv, not the cockpit interpreter

**Severity: MEDIUM. Kind: [LifeOS integration]. Status: fixed in the fork.**

`governance.register()` reads existing carriers through the target's own
`tools/codedna.py::header_fields`, deliberately: the project's formats are the authority. That
function imports `codedna_tool`, which LifeOS installs only in its pinned
`private/tools/codedna-venv` — absent from the interpreter that runs SpecFlow. Registration
therefore raised `ModuleNotFoundError: No module named 'codedna_tool'` partway through a commit.

Fixed by making the project venv importable only for the duration of that call
(`governance._target_header_fields`). If the venv is missing, the function returns `None` and no
code carrier is rewritten: the project's gate cannot run without it either, so guessing would be
worse than refusing.

---

## F-32 — A new importer makes an existing file's `used_by` stale, and the commit is rejected

**Severity: HIGH. Kind: [upstream + LifeOS integration]. Status: fixed in the fork (Python carriers).**

LifeOS's `verify` derives `used_by` from real imports and rejects a commit when a carrier omits
a caller (`used_by_drift ... missing=['tests\test_record_lifecycle.py']`). Any generated
characterization test that statically imports the module it pins therefore makes that module's
existing header false — and that header belongs to a pre-existing, human-reviewed file.

The project's own repair path is `codedna enrich`, which calls a model; the project forbids model
calls on commit. So the compatibility layer must refresh this one structural field deterministically:

- it runs the project's own `_scan_repository` to obtain the real caller map;
- it appends only the missing caller lines to the `used_by:` block, byte-preserving everything else;
- Windows paths are written with doubled backslashes because the carrier is a Python string
  literal and the verifier compares the AST value, where one escape level is consumed.

The first attempt to "fix" this by hand wrote a single backslash and the verifier read `\t` as a
tab — evidence that the escaping rule is real, not stylistic. Non-Python carriers are not
repaired yet; no generated non-Python imports exist in the current plan.

---

## F-33 — An authored spec keeps calling itself a placeholder

**Severity: MEDIUM (honesty/metadata, not delivery). Kind: [upstream + LifeOS integration]. Status: fixed.**

Generated spec carriers are registered once, from the plan, before anyone has written a spec.
When the `describe` job later lands real content, the carrier's purpose and rules still say
"Companion specification placeholder … Unreviewed SpecFlow placeholder". The project's gate
accepts it (the catalog and carrier agree), so the false statement is durable: every reviewer
linking from the index reads "placeholder" over a finished specification.

A second defect surfaced while fixing it: re-registration only preserved the provenance date for
Markdown carriers (`# agent: …`). HTML-comment carriers (`<!-- … agent: … -->`, used by every
generated `.md` file in LifeOS) gained the current date on each run — invisible today because
both runs happened on the same day, but every future re-registration would rewrite every
generated Markdown file across the repository.

The fix makes generated metadata track content without ever redeeming a human claim:

- `_describe` reads the spec file: placeholder wording survives only while `_(to be written)_`
  remains (or the file is empty/missing); otherwise the purpose is "Companion specification for
  …, describing current behaviour and awaiting independent review" and the rules say it is not
  reviewed acceptance.
- Catalog entries carry `generated_by: specflow-adopt`; older generated entries (recognized by
  the exact phrasings this module has always emitted) are refreshed once and marked, while a
  human-authored purpose is never touched.
- A document whose leading carrier names a non-`specflow-adopt` agent is never rewritten at all;
  when such a carrier has no catalog entry, the catalog is created from the carrier's own
  declared purpose and rules instead of inventing metadata over reviewed work.
- Directory purposes use neutral wording ("generated companion specifications … review status is
  recorded per file") instead of claiming every spec is still unwritten.
- `_provenance` recognizes both header formats, so the provenance date survives every
  re-registration.

Verified in the sandbox: one registration rewrote the two authored spec headers, the 17 spec
directory indexes and the catalog; a second registration returned `[]` twice. Committed as
`424d695` on the integration branch — the project's real hook and seed gate accepted it
(**608 files, 0 errors**). Regression coverage: `F33SpecHeader` in `tests/test_review_fixes.py`.

---

## F-34 — CLI profiles cannot start npm `.cmd` shims on Windows

**Severity: MEDIUM (blocks every subscription-CLI profile on Windows). Kind: [upstream]. Status: fixed.**

`routing.CliProvider` passed the preset command straight to `subprocess.Popen`. On Windows,
npm-installed agents (`claude`, `qodercli`, …) are `.cmd` shims, and `CreateProcess` cannot start
a `.cmd` directly — every `cli` profile failed with `FileNotFoundError` before the agent ever ran.
The subagent layer (`cli_agent._argv0`) already routed shims through `cmd.exe /c`; the routing
layer did not.

**Fix:** `CliProvider.__init__` resolves `command[0]` with `shutil.which` and, on Windows, wraps
`.cmd`/`.bat` targets in `cmd.exe /c` — the same rule as `cli_agent._argv0`. Unknown commands keep
their existing `ProviderError` path.

**Qoder wiring (owner request, wired 2026-11-15):** added the `qoder` preset
(`qodercli -p -o json --no-session-persistence --tools ""`, `--model` flag, `claude-json` parse —
the installed CLI's result/usage shape was verified against its bundle), a `qoder-cli` template
profile, and `Qwen4-Max-Preview` as the default model in both the preset template and the
`cli_agent` backend (overridable via `SPECFLOW_QODER_MODEL` / `QODER_MODEL`, or per profile in
`specflow.models.json`). `--tools ""` keeps headless calls text-only so no permission prompt can
stall a job. The CLI needs a one-time interactive `qodercli login`; until then jobs fail with the
CLI's own "Not logged in" message — never a silent substitution. Model availability could not be
verified before login (`qodercli --list-models` refuses unauthenticated).

Regression coverage: `QoderCliTests` in `tests/test_routing.py` (preset shape, per-role routing,
a real `.cmd` shim executed end to end, backend defaults and flags). Full fork suite after the
change: **218 tests, OK, 3 skipped**, 507.9 s (`evidence/fork-suite-qoder.out`, 2026-11-15).

---

## F-35 — Header pass pays the project's full admission hook once per no-op file

**Severity: MEDIUM (efficiency at scale). Kind: [upstream]. Status: open — observed on the real
adoption; the fork was deliberately left unchanged mid-run.**

`_header_job` routes every file — including files whose existing CodeDNA header is preserved
byte-for-byte — through `_integrate`, which appends one DEVLOG line and commits. On a project
with a heavy pre-commit hook, every such no-op commit pays the full admission cost.

Observed on the real LifeOS adoption (2026-11-15, `specflow/integration` from `25b12d1`):
117 header jobs, of which only 3 files actually lacked a header
(`Check-Meeting-Studio.sh`, `Install-Meeting-Studio.sh`, `Start-Meeting-Studio.sh`). The other
114 are preserved no-ops, yet each still produces a devlog-only commit that runs LifeOS's real
hook (codedna verify + seed gate over 609 files). Measured pace: 60–110 s per commit, so a pass
that changes 3 source files takes roughly 2–3 hours and adds 114 noise commits to the branch.

**Recommended upstream fix:** when a mechanical job produces no file output and no STEPS.md
change, mark it INTEGRATED against the current HEAD without a devlog line or a commit; or batch
all no-op header jobs into a single commit with one devlog entry. The audit trail loses nothing:
the preserved bytes are already the evidence.

Why the fork was not patched mid-run: the running adoption had already imported the old code,
and restarting would mix two behaviours in one branch's evidence. The sandbox adoption shows
the same pattern (200 commits), so the two runs remain comparable.

---

## F-36 — Single-call describe cannot adopt large existing files

**Severity: HIGH (adoption coverage). Kind: [upstream]. Status: fixed — chunked describe.**

`fleet.context()` refused any describe target larger than 40,000 characters ("File is too large
to describe in one pass; split it into smaller files first"). On the real LifeOS adoption,
**20 of the 131 queued describe targets** are 40,050–344,975 characters
(`meeting_studio/web/app.js` 344,975; `meeting_studio/store.py` 158,126; `src/audio_media.rs`
123,814; … down to `src/audio_job_execution.rs` 40,050). Splitting real product source is not an
option for brownfield adoption, and every blocked describe also blocks its dependent chartest
job, so the pass could never complete. The limit was hard-coded, not configurable.

**Fix (this fork):** files above the limit are described in bounded parts instead of refused:

- `split_source_chunks` splits the source into ≤15,000-character chunks at line boundaries
  (hard-splitting pathological single lines); joining the chunks reproduces the source exactly.
  The chunk is kept small so a part's spec reply stays inside the provider's output cap.
- One provider call per part returns Requirements / Data Shapes / Public Interface / Private
  Helpers for the declarations visible in that part, oriented by a bounded whole-file
  declaration index (`source_outline`) and the CodeDNA header. R-ids are renumbered mechanically
  across parts (`renumber_requirements`), including Covers references; example-table values are
  never rewritten. If the provider cuts a part reply off, `_part_reply` asks once for the exact
  continuation and stitches before extracting — partial output is still never integrated.
- `ensure_p_coverage` mechanically guarantees the spec's P-id invariants (every hot-path function
  covers a P-id; at least one P-id is covered), because the model does not reliably apply that
  rule from the prompt alone.
- One finalize call writes the whole-file sections (Module Links, Dependencies & Side Effects,
  Performance & Resources, Acceptance Examples) from the merged requirements and a
  signatures-only digest, and is told exactly which P-ids to define.
- `assemble_large_spec` merges everything into the one canonical spec; the same `spec_problems`
  check and integration path as single-call describe apply, with one bounded repair call (correct
  `=== FILE ===` reply grammar) on format failure. Every prompt stays under `MAX_CONTEXT`; secret
  scanning runs per part before anything is sent; cancellation re-queues the job between parts.

The manual copy/paste seam still refuses oversized files (one prompt cannot hold them); its
error now points at the automatic chunked path. `adopt.work` token estimates count the extra
calls.

**Chartest follows the same pattern:** a target over the limit is characterized in parts
(`_chartest_large_job`): each part sees its source chunk plus the spec requirements and the
interface blocks whose names occur in that chunk, and returns a test fragment named
`TestPartN_*`; `merge_test_fragments` deduplicates the import/require preamble and concatenates
the bodies into one test file, which then runs the project's real check before integration.
This is required for completeness, not just context: `meeting_studio/web/app.js` has ~469
declarations — no single 16k-token reply can characterize them. A small source whose full spec
overflows the prompt falls back to requirements + interface digest (`interface_digest`) instead
of failing. Known limitation: a part only tests declarations visible in its chunk.

**Validation:** 24 new regression tests (`tests/test_large_describe.py`): splitter round-trip
and bounds, long-line hard split, renumbering (continuity, Covers, table values untouched,
gap/duplicate normalization), outline cap, assembly passing `spec_problems`, missing-section
detection, mechanical P-id coverage, secret blocking before any provider call, the manual-seam
message, an end-to-end fleet run where a 53,610-character file is described in four parts and
integrated as one canonical spec through the real commit path, context-overflow routing for a
small file with bulky upstream contracts, a format failure repaired with the correct reply
grammar, a truncated part reply continued and stitched, test-fragment merging (Python and JS),
and an end-to-end chunked chartest whose merged file passes the real `unittest discover` check.
Full fork suite: SUITE_RESULT. Field validation on a fresh disposable clone
(`LifeOS-sandbox-v7` at `25b12d1`): FIELD_RESULT.

The first field runs (before the prompt fixes) earned three corrections, each now covered by a
regression test: (1) part specs marked functions hot-path without covering a P-id — fixed
mechanically by `ensure_p_coverage` rather than trusting the prompt; (2) the repair call's prompt
omitted the `=== FILE ===` reply grammar, so its reply was rejected; (3) a 28k-char part's spec
reply exceeded the provider's output cap and was cut off — fixed by shrinking chunks to 15k and
adding a one-shot continuation that stitches the reply before extraction.

---

## F-37 — Chartest prompt does not name the check framework

**Severity: MEDIUM. Kind: [upstream]. Status: fixed — prompt hint.**

Observed on the real LifeOS adoption: `chartest:meeting_studio/__main__.py` produced a test file
that ran **0 tests** under the project's check (`python -B -m unittest discover -q -s tests -p
<file>`), because the prompt never said which framework the runner uses. The retry then appended
the failed attempt to the next prompt, and a credential-looking fixture in that attempt tripped
`risk.scan_secrets` ("hard-coded credential"), stopping the job at NEEDS_HUMAN. The source and
spec themselves were clean — the false positive came from the model's own retry material.

**Fix:** the chartest task now names the runner per check (`python-test` → unittest.TestCase
classes, pytest-style functions are not discovered; `cargo-test` → `#[test]`; `node-test` →
node:test) and instructs obviously-fake short fixture values so the secret scanner is not tripped
by test data. The secret scan itself is unchanged — it remains a hard block.

**Validation:** regression test asserts the framework hint and the fixture warning are present in
the chartest prompt; full suite green.

---

## F-38 — `_git` timeout is shorter than the project's admission hook

**Severity: HIGH. Kind: [upstream]. Status: fixed — commit headroom + process-tree kill.**

`_git` hard-coded `timeout=120` for every Git operation. A `git commit` runs the project's
pre-commit admission hook, which F-35 measured at **60–110 s** on LifeOS. That leaves only
10–60 s of headroom, so under concurrent load (two fleet workers + checks) the hook overruns
120 s and the commit fails. Observed live: `describe:meeting_studio/analysis_result.py` and
`describe:meeting_studio/analysis_prompt.py` both stopped at NEEDS_HUMAN with
"git commit … timed out after 120 seconds", and the sandbox field run hit the same wall.

Worse, `subprocess.run(timeout=…)` kills only the direct child; the hook's `bash`/`python`
grandchildren survive as orphans holding handles (several were found still running after a
timeout), which can then block worktree removal.

**Fix:** `_git` now gives `commit` a 600 s default (other ops keep 120 s), and on timeout kills the
whole process tree via `lifeos.kill_tree`. Output is streamed to a temp file rather than pipes
(mirroring `_exec`) so killing the tree cannot block on a grandchild holding a pipe. Hooks and
signing are never disabled (`lifeos.git_argv` is unchanged).

**Validation:** regression tests install a slow pre-commit hook and assert a short-timeout commit
raises promptly and a fast op still succeeds; the 27 large-file tests (which commit through the
real hook) and the full suite stay green.

---

## Field validation — one real job end to end (2026-11-09)

The first file SpecFlow produced on a real project instead of a fixture. Target:
`C:\Project\LifeOS-sandbox`, a disposable clone of LifeOS at `25b12d1`; integration worktree on
`specflow/integration`. Raw evidence is in `evidence/qoder-experiment/`.

| Step | Observed |
| --- | --- |
| Packet | `describe:meeting_studio/__init__.py`; 5,478-character context from `manual_prompt` |
| Chain dispatch | all six installed backends refused: Gemini quota (F-28), `qodercli` not logged in, Command Code not authenticated, OpenCode proxying Gemini into the same quota, Claude and Qwen unconfigured. Every reason recorded; no silent substitution |
| Author | the packet was answered by a Qoder subagent; 13,058-character reply |
| Reply grammar | the manual seam uses `fleet.extract_file` (`=== FILE: <path> ===`, one fenced block, `=== END ===`, prose allowed); `protocol.parse_reply_payload` belongs to the autopilot/studio agent loops and is not involved |
| Spec check | `plan.spec_problems` clean — "all required sections and rules satisfied" |
| `manual_reply` | `ok: true`, first attempt |
| Integration | commit `8024220f1c2c`, status `INTEGRATED`, 1 attempt |
| Project gate after integration | 606 files, 0 errors, `passed: true` — the F-25 fix holds with a freshly generated file |
| Re-registration | `governance.register()` run twice returned `[]` both times, worktree clean (F-25a fix) |

This proves the loop: queue → contract packet → reply → parse → spec gate → commit → project
admission, on a real project, with the reply-grammar question settled in favour of
`fleet.extract_file`.

### The first generated code, end to end (2026-11-10)

The next job on the same clone was `chartest:meeting_studio/__init__.py` — the first time SpecFlow
produced executable code rather than a document.

| Step | Observed |
| --- | --- |
| Reply author | Qoder subagent; a 6-test `unittest` module pinning the package marker's current behaviour |
| Admissibility | rejected three times before F-30/F-31 were fixed (no carrier, `export_drift`, rules mismatch, then `codedna_tool` missing) — each rejection came from the project's real hook, never a waiver |
| Integration | attempt 5, commit `70b9193`, status `INTEGRATED`; `Ran 6 tests … OK` in the job's own check |
| Carrier | `exports: PackageMarkerTest \| ROOT \| TARGET \| tree` derived from the AST; `agent: specflow-adopt`, labeled unreviewed |
| Project gate after integration | `verify` 216 files ok; seed gate **607 files, 0 errors**, `passed: true` |

What remains unproven is unattended operation (no live API backend) and the `code` phase for
brand-new files; the plan's files all exist, so `chartest` is where executable output starts.
A second concurrent job is also still untested.

A second chartest — `chartest:meeting_studio/record_lifecycle.py`, a pure SQL-fragment module —
integrated at `b17e8f9` with 10 passing tests after F-32 added the new importer to that module's
existing human-written `used_by` block (one line added, everything else byte-identical). The
project's real pre-commit hook accepted the commit; the seed gate reports **608 files, 0 errors**.

Repeating the pattern exposed one operational edge: a repair written outside a job is not staged
by the next job's `_commit`, so the commit is rejected even though the working tree is correct.
Inside the normal flow the fault does not occur — the repair is made and staged by the same
commit — but a crashed commit that leaves a repair unstaged needs one manual `git add`.

A third chartest — `chartest:meeting_studio/identity_queries.py`, a bounded History query over
injected `sqlite3` — integrated at `a23a580` with 9 passing tests (validation errors before any
read, 404 for an unknown person, latest-ledger-per-device, NULL-device exclusion, cross-person
exclusion, 50/51-device truncation boundary, callback passthrough). F-32 then declared the new
importer automatically in both upstream carriers (`identity_queries.py` and `contracts.py`), with
no manual edit; the real hook accepted the commit.

Its companion `describe` then landed at `8dccf6f` on the first attempt (`Spec check: all required
sections and rules satisfied`), producing a complete format-v3 spec from the current source. That
is the second live confirmation of F-33: the generated header says "Companion specification for
…, describing current behaviour and awaiting independent review" rather than "placeholder". The
seed gate reports **609 files, 0 errors** (`qoder-experiment/gate-after-identity-describe.json`).

After these jobs the sandbox queue holds **123 INTEGRATED and 186 QUEUED** jobs
(`evidence/qoder-experiment/jobs-after-identity-artifacts.json`): every mechanical header and
registration job plus every manually answered job landed through the project's real hook; the
remainder is the describe/chartest backlog that has no live model backend (F-27/F-28).

---

## Measured impact on a real repository

A/B run against `C:\Project\LifeOS-sandbox`, a disposable clone of LifeOS at `25b12d1`
(453 tracked files; 133 recognised source files; 87% of tracked files contain non-ASCII UTF-8).
Same machine, same interpreter, same clone — only SpecFlow differs.

| Metric | Upstream v0.9 on Windows | Patched fork |
| --- | --- | --- |
| CodeDNA headers detected | **0** | **117** |
| Dependency edges detected | 50 | **161** |
| Python files with dependencies | **0 of 47** | **36 of 47** |
| Python headers recognised (of 108 files) | 0 | **108** |
| Circular-module notes | 0 | 0 (none present) |
| Alignment score | 6% | 19% |
| Existing specs bound correctly | 1 (and it was `INDEX.md`) | 1 real spec, index excluded |
| Immutable files offered for header rewrite | 11 | **0** |
| Generated files left untracked after adopt | blueprint (+ briefs) | **0** |

Upstream's brownfield analysis was **substantially vacuous** on Windows: it found no CodeDNA
headers at all in a repository where 117 source files carry them, and no Python dependency edges
at all across 47 Python files. Both failures were silent — the scan returned a confident-looking
6% score and a complete plan.

This is the strongest argument for upstream adding Windows to CI. Every one of these defects
(F-01, F-04, F-18) is invisible on Linux.

### What the fork could not do, and now can

Safety and usefulness are different claims. The fork was already safe — it preserved headers, specs
and immutable bytes, and it no longer bypassed hooks. It is now also able to land and admit its own
output on LifeOS:

| Check | Result |
| --- | --- |
| Project `pre-commit` hook invoked (F-02) | yes — verified with a marker hook |
| Project `pre-commit` hook **passes** (F-24) | **yes** — worktree tooling provisioned through `.factory/hook-env.json`; every integrated job's commit was made by the real hook |
| Project admission gate on pristine clone | **0 errors**, `passed: true` |
| Project admission gate after adopt + integrated jobs (F-25) | **609 files, 0 errors**, `passed: true` |
| Pre-existing source files damaged by adopt | **0** (136 added, 1 modified: `STATE.md`) |

Both blockers were fixed in the fork rather than waived: F-24 by provisioning the project's
declared gitignored tooling into the integration worktree, F-25 by running the project's own
catalog/validator tools from a registration pass. Neither bypasses the project's rules.

---

## Adoption readiness

**Verified safe to run against a disposable clone. Not yet pointed at the real repository.**

| Gate | Status |
| --- | --- |
| Archive provenance (41/41 manifest hashes) | pass |
| Fork test suite on Windows | **214 tests, OK, 3 skipped, exit 0** (upstream baseline: 154 ran, 1 fail, 1 error) |
| Mutation validation on disposable clone | **26/26 checks** — v4, then the settled-code v6 re-run: 412 headers preserved, 0 damaged, 0 immutable bytes changed, clone root unchanged |
| Real LifeOS repo unmutated | verified — `codex/lifeos-a0` @ `25b12d1`, no `.factory`, hook intact |
| Can land a commit in LifeOS (F-24) | **pass** — real hook accepts the worktree commit |
| Output passes LifeOS admission (F-25) | **pass** — **609 files, 0 errors** after adopt, six integrated artifacts and the F-33 repair |
| Competing root memory files (F-14) | open owner decision |
| Reviewed specs orphaned by enumeration (F-23) | open owner decision |

The remaining work before pointing the fork at `C:\Project\LifeOS` is owner decisions, not
bug-fixing. F-14 (competing root memory files) and F-23 (reviewed specs orphaned by enumeration)
change owner-visible behaviour — root files and plan shape — and need an owner decision.

---

## Lessons about validating a compatibility fix

These are process lessons, not product defects. They are the reason several findings above were
caught at all, and they are worth adopting upstream regardless of platform.

**1. A read-only scan cannot validate a write path.** The first A/B comparison ran `scan` and
`propose` only. It looked excellent and proved almost nothing about safety. F-08a (unstaged
blueprint), F-20 (overwritten reviewed spec) and F-22 (rewritten migrations) were **all** invisible
until adopt actually wrote and committed to a real clone. Budget for a mutation run against a
disposable clone; it is not optional.

**2. Enumerate the population; do not sample it.** F-04a is the clearest case: a detector written
against four hand-picked files passed its own tests and was recorded as fixed, while recognising
5 of 108 real headers. The samples came from the minority style. Classify every tracked file's
actual opening lines and require the detector to account for all of them.

**3. The validation harness inherits the same platform traps as the product.** Three assertions
in this session's own validation script were wrong in exactly the ways the findings describe:

- `(integ / "Docs").exists()` was used to prove no case variant was created — on a
  case-insensitive filesystem that is True when only `docs/` exists. It reported a failure that
  was not real. Compare actual directory names from `iterdir()`.
- A header-preservation check assumed every `.py` file has a header, and flagged 40-odd files
  that legitimately have none. Compare against the baseline, not against an assumption.
- A "nothing was rewritten" check flagged `STATE.md`, which is *deliberately* merged. The correct
  invariant is that the header is byte-identical and the merge is purely additive (`0` deleted
  lines), not that the file is unchanged.

A platform-compatibility test suite has to be platform-aware itself, or it manufactures false
failures and trains you to ignore it.

**4. Silent success is the dangerous failure mode.** Every defect in this record reported
success: a confident 6% alignment score with an empty dependency graph; a header job logged as
"mechanical (0 tokens)"; an adopt commit that omitted a file it had just written; a describe job
that overwrote a frozen reviewed spec. None raised an error. Prefer invariants that assert
positive facts about the result (this exact path is in the index; these bytes are unchanged; this
job was *not* queued) over checks that merely confirm nothing threw.

**5. Even knowing the trap, you fall into it.** The validation script's own repository-root guard
compared `git rev-parse --show-toplevel` output to `str(Path(root))` and refused to run — F-01,
reproduced by the author of the F-01 fix, in brand-new code. Normalise through `Path(...).resolve()`
at every Git boundary, and treat any raw string comparison against Git output as a bug.

**6. A spy proves a call happened, not that it succeeded.** The marker hook installed to verify
F-02 logged every invocation and exited 0. That correctly proved hooks are no longer bypassed —
and completely hid F-24, where the project's real hook fails on every commit because its gitignored
interpreter does not exist in a linked worktree. F-25 hid behind the same no-op: 730 admission
errors that the marker hook waved through. When validating "we now respect the project's rules,"
run the project's actual rules at least once. A test double that always succeeds validates the
plumbing and nothing else.

**7. Establish the baseline before attributing blame.** The gate reported 730 errors after adopt.
Run against the pristine clone it reported **0**, which is what makes the number meaningful — and
the per-file attribution (136 added, 1 modified, 0 pre-existing source touched) is what shows the
damage is unregistered *new* files rather than corrupted old ones. Without both, "730 errors"
would have been an accusation instead of a diagnosis.

**8. A missing credential is not a code failure.** Seven CLIs were installed and five of them could
not complete a single call: two need an interactive login, one has an exhausted free tier, one has a
key with no balance, one needs an auth type. None of that is visible from `--version` or from the
binary being on `PATH`, and all of it looks identical from inside the pipeline — an empty reply. A
launcher has to classify the *reason* (missing binary, missing credential, refused, over quota,
timeout) and report it, because "provider failed" sends the owner looking for a bug that is not there.

**9. Verify the free tier before designing around it.** Model names expire (the installed Gemini CLI
defaults now 404), free-model catalogues rotate (OpenRouter's live list did not contain the id the
docs implied), quotas reset on timers the provider controls (`retryAfterMs` ≈ 21 hours), and latency
on a free tier varies by an order of magnitude within one session (10 s → 170 s). Free quota is a
bonus path, not a foundation: the chain must be able to move on, and the timeout must assume the slow
case rather than the one just measured.

---

## Strengths worth preserving upstream

These were verified and should not be lost in any refactor:

- **Fully offline path.** Copy/paste workflow needs zero provider configuration. No network is
  required to get value, which is rare and genuinely good.
- **Consent defaults off.** Nothing sends data anywhere until explicitly configured.
- **No destructive Git.** No force-push, no `--amend`, no `git clean` anywhere in the codebase.
- **`STATE.md` is appended, not replaced** (`merge_block`). Respects existing curated content.
- **Cleanup is well-guarded in mechanism:** expiring (120 s) single-use preview tokens, recovery
  copies before deletion, symlink refusal, root-containment checks, and a `managed()` containment
  helper in `storage.py:179,189`. The *policy* bug is F-03; the *machinery* is sound.
- **`studio.run()` already kills Windows process trees correctly** — the fix for F-05 exists
  in-tree, it just needs to be used consistently.
- **Secrets are checked before leaving the machine.** `tests/test_workflows.py:265-274` asserts a
  planted `api_key` blocks the job and that the target file content is never sent to the provider.
  That is a real, tested guarantee.
- **Path hardening is thorough.** `safe_path`/`safe_prefix` reject `.git`, `.factory`, `.env*`,
  `.gitmodules`, `.gitattributes`, SpecFlow's own config files, Windows reserved device names
  (`con`, `NUL.txt`, `aux.py`, `COM1`, `lpt9.log`), trailing-dot and trailing-space aliases. There
  is a dedicated test for it (`tests/test_studio.py:536-546`).

---

## Change log

| Date | Event |
| --- | --- |
| 2026-11-08 | Archive provenance verified (41/41 manifest hashes). 7 blockers reported to owner. |
| 2026-11-08 | Windows baseline measured: 154 ran, 1 fail, 1 error, 3 skip, 276.844 s. |
| 2026-11-08 | Both Windows failures root-caused: F-01 (path separator, reproduced directly) and F-09 (leaked SQLite handle, confirmed via `-X dev` ResourceWarning). |
| 2026-11-08 | Findings record created. `lifeos.py` compatibility helper written; no other fork file patched yet. |
| 2026-11-08 | Safety patches applied across `studio/fleet/adopt/plan/doctor/cockpit/routing/codedna`; F-18 (UTF-8/CRLF) and F-20/F-21 found by interaction testing on the real clone. |
| 2026-11-08 | F-15 retargeted to `specs/{path}.spec.md`; exposed F-15a (agent prompt pointed at the old directory) and F-15b (four tests hardcoded the convention). Both fixed; single `lifeos.SPEC_DIR` source of truth. |
| 2026-11-09 | First full mutation validation on the disposable clone (`validate_clone.py`, 23 checks). Found F-08a (blueprint written but never staged) and F-04a (detector recognised only 5 of 108 real Python headers). |
| 2026-11-09 | F-04a root-caused at scale: bare-docstring form, headers that omit the filename, headers longer than the 40-line scan window, `// CodeDNA:` in JS, and `rem CodeDNA:` behind `@echo off`. Detector now 108/108 Python and 4/4 `.cmd`. |
| 2026-11-09 | F-22 found by enumerating the proposed plan: 7 migrations + 4 reference snapshots queued for header rewriting, violating the project's `immutable_sha256` gate. Exemption added; 35 exempt files verified untouched. |
| 2026-11-09 | Fixed an off-by-one the new preamble handling introduced in `codedna.read_header()`; shared `lifeos.header_start()` between detector and reader. |
| 2026-11-09 | F-23 recorded: `_sources()` drops tests and extensionless scripts, orphaning 2 of the clone's 3 reviewed specs. Noted, not fixed — changes plan shape. |
| 2026-11-09 | F-22 completed: header-job work estimate now applies the same exemption as the queue (was 126 advertised vs 117 queued); `_header_job()` re-checks exemption at execution time so a pre-upgrade queued job cannot rewrite provenance. |
| 2026-11-09 | Final mutation validation: **25/25 checks**, 412 existing headers preserved, 0 files gained a header, 0 damaged, 0 immutable bytes changed. |
| 2026-11-09 | Full fork suite green on Windows: **206 tests, OK, 3 skipped, exit 0**, 382.991 s. |
| 2026-11-09 | F-24 found by replacing the validation marker hook with LifeOS's real hook: every commit fails `environment missing` because the gitignored venv does not exist in the linked worktree. Noted, not fixed. |
| 2026-11-09 | F-25 found by running the project's admission gate with its documented interpreter override: pristine clone **0 errors / passed**, after adopt **730 errors / failed**. Attribution: 136 added, 1 modified (`STATE.md`), 0 pre-existing source files touched. Noted, not fixed. |
| 2026-11-09 | Sandbox probe reverted; real hook left installed in the clone. Real LifeOS re-verified unmutated: `codex/lifeos-a0` @ `25b12d1`, only `.qoder/` untracked, no `.factory`, hook intact. |
| 2026-11-09 | F-26 recorded: `.factory/` is neither gitignored nor in the gate's skip list, so the working-tree gate dies on its SQLite files. Staged gate is immune; no blocker. |
| 2026-11-09 | Installed Command Code 1.88.5 and OpenCode 2.2.6. Command Code BYOK configured with `$ENV_VAR` key references only (no secrets in the file); OpenRouter free ids taken from the live catalogue, not from docs. |
| 2026-11-09 | F-27 recorded: measured every installed CLI headlessly. Only the Gemini free tier answered; Qoder and Command Code need interactive login, OpenCode's free tier is exhausted for ~21 h, DeepSeek's key has no balance, Claude/Qwen are unconfigured. |
| 2026-11-09 | Provider failover shipped: `chain.py` (API + CLI members, doubling cooldown, honest skip notes) and `cli_agent.py` (headless launcher, reason classification, `stdin=DEVNULL`). Forced-failure test: `qodercli` auth error → same call answered by `gemini`. |
| 2026-11-09 | Measured the remaining paths: Command Code rejects BYOK routing until the account is logged in (even `CMD_LOCAL_ONLY=1`); OpenCode answers interactively with `google/gemini-3.8-flash` but retries forever on `ECONNRESET` headless. Fork suite still green: **206 tests, OK, 3 skipped**. |
| 2026-11-09 | Fork suite green after the governance and F-29 fixes: **207 tests, OK, 3 skipped, exit 0**, 545.7 s. |
| 2026-11-09 | F-28 recorded: the Gemini free tier is 20 requests/day/model (`quotaValue: "20"`, `retryDelay: "2737s"`); with no other live backend a batch exhausts the day's capacity. Environment, not adapter. |
| 2026-11-09 | F-29 found during the first real job: `Fleet.__init__` re-queued `WAITING_MANUAL`, so a reply was refused ("Copy this job's prompt first"). Excluded from recovery; regression test `F29ManualRestart` added. |
| 2026-11-09 | F-25a fixed: shebang files had their generated header date bumped on every registration. Existing date reused, presence test now looks past `#!`; two runs of `register()` return `[]` and leave the worktree clean. |
| 2026-11-09 | First real job completed end to end: `describe:meeting_studio/__init__.py` answered by a Qoder subagent, `manual_reply` accepted on attempt 1, integrated at `8024220f1c2c`; project gate afterwards **606 files, 0 errors, passed**. Evidence in `evidence/qoder-experiment/`. |
| 2026-11-10 | F-30/F-31 found while integrating the first `chartest`: generated code had no carrier/catalog entry, a hard-coded `exports: none` drifted from real symbols, a retry re-wrote the raw reply and the "entry exists" skip then preserved it, and the target's parser needed the project venv. Fixed: AST-derived exports, stage-before-register, `generated_by` provenance, venv-scoped parsing. `chartest:meeting_studio/__init__.py` integrated at `70b9193` (6 tests pass); project gate **607 files, 0 errors**. |
| 2026-11-10 | `validate_clone.py` F-20 check fixed: generated `specs/**/INDEX.md` navigation files are not reviewed specs; they are now excluded from that check and covered by a stricter "only add rows" assertion. |
| 2026-11-10 | F-32 found with the second chartest: a static importer makes the target's existing `used_by` stale and `verify` rejects the commit. Governance now refreshes only that structural field from the project's own scan, byte-preserving the rest, with the project's doubled-backslash rule. Second chartest integrated at `b17e8f9` (10 tests pass); gate **608 files, 0 errors**. |
| 2026-11-10 | F-33 found after integrating `describe:meeting_studio/record_lifecycle.py` (`80954ef`): the authored spec's carrier still said "placeholder", and HTML headers lost their provenance date on re-registration. Generated metadata now tracks content, generated catalog entries are marked and refreshed, human entries are never touched. Repaired sandbox branch at `424d695`; gate **608 files, 0 errors**. |
| 2026-11-10 | Mutation validation v4 on a fresh clone (`validation-v4.out`): **all 26 checks passed** — adopt of 133 files/11 modules with 309 jobs queued, project hook fired, 0 pre-existing source files rewritten, 412 headers preserved, 1 gained, 0 damaged, immutable bytes unchanged, reviewed specs untouched, navigation indexes additive-only. |
| 2026-11-10 | Fork suite on the settled code (`fork-suite-settled.out`): **214 tests, OK, 3 skipped, exit 0**, 287.8 s — includes F-33 and the human-carrier guard. Real LifeOS gate at the F-33 integration head (`qoder-experiment/gate-after-f33.json`): **608 files, 0 errors**, `passed: true`. |
| 2026-11-10 | Third field artifact pair: `chartest:meeting_studio/identity_queries.py` integrated at `a23a580`, 9 tests pass; F-32 declared the new caller in both upstream carriers with no manual edit; its companion describe landed at `8dccf6f` on the first attempt. Gate **609 files, 0 errors** (`qoder-experiment/jobs-after-identity-artifacts.json`). |
| 2026-11-10 | Mutation validation re-run on the settled fork (`validation-v6.out`, fresh clone of `25b12d1`): **all 26 checks passed**, header pass 412 preserved / 1 gained / 0 damaged, clone root unchanged — matches v4, so the F-33 and human-carrier changes introduced no regression. |
| 2026-11-15 | F-34 fixed: CLI profiles could not start npm `.cmd` shims on Windows; `routing.CliProvider` now resolves the executable and routes shims through `cmd.exe /c`. Qoder CLI wired in (`qoder` preset + `qoder-cli` template profile + `cli_agent` backend, default `Qwen4-Max-Preview`, owner-selectable via `specflow.models.json`); requires one-time `qodercli login`, model availability unverified until then. Suite re-run: **218 tests, OK** (3 skipped) including 4 new tests (`fork-suite-qoder.out`). Launcher `Start-SpecFlow-LifeOS.cmd` added for the LifeOS dashboard. |
| 2026-11-15 | Real adoption started on `C:\Project\LifeOS` (integration worktree `.factory/integration`, branch `specflow/integration` from `25b12d1`): `adopt_apply` queued 309 jobs over 133 files / 11 modules; mechanical header pass running. F-35 observed: 114 of 117 header jobs are preserved no-ops that still each pay the full admission hook (~60–110 s per commit). Main worktree tracked files untouched; no merge into `codex/lifeos-a0`. |
| 2026-11-15 | F-36 found and fixed while steering the real adoption: 20 of 131 describe targets exceed the hard-coded 40,000-character single-call limit (up to 344,975 chars), each also blocking its chartest; one more small file (`meeting_studio/app.py`, 20 upstream contracts) overflows the 60k prompt limit and routes to chunks too. Chunked describe shipped (≤15k-char parts, mechanical R-id renumbering, P-id coverage, truncation continuation, grammar retries, one finalize call, same spec gate and integration). F-37 fixed alongside: chartest prompt now names the check framework after `chartest:meeting_studio/__main__.py` ran 0 tests and its retry tripped the secret scan on a fixture. F-38 fixed after live commits timed out: `_git` gave commits only 120 s against a 60–110 s hook and orphaned the hook tree; commits now get 600 s and a tree kill. 27 new regression tests; full suite **243 OK** (3 skipped). Developed in a scratch copy while the pass ran, applied to the frozen fork only during planned pauses. |
