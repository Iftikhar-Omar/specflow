# File: fleet.py
# Directory: specflow-reference/
"""Workflow 2: run many bounded agents in parallel against the pre-planned specs.

Each job = one target file. Its context is only: the task line, its 1:1 spec, its test (code jobs),
upstream contracts (spec signatures + CodeDNA headers), and its own current content on retries.
Jobs run in disposable Git worktrees; verified results are committed one file at a time to the
`specflow/integration` branch. Your main branch changes only when you press "Accept batch".

Phases: specs -> tests -> (founder approves) -> code.  Brownfield: describe / chartest / header."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import uuid
import threading
import time

import codedna
import compat
import plan as planlib
import perfscan
import arbiter
import lessons
import resources
import risk
import routing
from studio import build_check_env, safe_path

BRANCH = "specflow/integration"
TERMINAL = {"INTEGRATED", "NEEDS_HUMAN"}
LLM_KINDS = {"spec", "test", "code", "describe", "chartest"}
MAX_CONTEXT = 60_000
MAX_OUTPUT = 120_000
FRAMEWORK_HINT = {  # the runner decides what counts as a test (F-37)
    "python-test": "The check runs `python -m unittest discover`: write unittest.TestCase classes with test_* methods "
                   "(pytest-style bare functions are NOT discovered and would run 0 tests). ",
    "cargo-test": "The check runs `cargo test --test <file>`: an integration test file with #[test] functions. ",
    "node-test": "The check runs `node --test`: import test from 'node:test' and assert from 'node:assert/strict'. ",
}


def _exec(argv, cwd, env, timeout, cancel=None, keep=20000):
    """Run a check without a shell. Output streams to a temp file (bounded memory); returns (rc, last `keep` chars).
    rc 124 = timed out or cancelled, 127 = tool missing."""
    with tempfile.TemporaryFile() as out:
        try:
            p = subprocess.Popen(compat.win_argv(argv), cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, **compat.popen_kwargs())
        except FileNotFoundError:
            return 127, f"Tool not found: {argv[0]} (install it, then retry)"
        end, note = time.time() + timeout, ""
        while True:
            try:
                rc = p.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.time() > end or (cancel is not None and cancel.is_set()):
                    compat.kill_tree(p)   # the whole tree: cargo->rustc, npm->node (F-05)
                    p.wait()
                    rc = 124
                    note = "\nCancelled." if cancel is not None and cancel.is_set() else f"\nTimed out after {timeout}s."
                    break
        size = out.seek(0, 2)
        out.seek(max(0, size - keep))
        return rc, out.read().decode("utf-8", "replace") + note


FILE_HEAD = re.compile(r"^===\s*FILE:\s*(.+?)\s*===[ \t]*$", re.M)
FENCE_LINE = re.compile(r"^(`{3,}|~{3,})", re.M)


def extract_file(text: str, path: str) -> str:
    """Pull exactly one file out of a model reply. Prose around the block is fine; a second file, a missing
    END marker, an unclosed fence, or code after END is rejected so partial output is never integrated."""
    heads = FILE_HEAD.findall(text)
    if len(heads) > 1:
        raise ValueError(f"Reply contains {len(heads)} file blocks; expected exactly one ({path})")
    if heads:
        m = re.search(r"^===\s*FILE:\s*(.+?)\s*===[ \t]*\n(.*?)\n===\s*END\s*===[ \t]*$", text, re.M | re.S)
        if not m:
            raise ValueError("File block is incomplete (no === END === line); the reply was probably cut off. Resend the whole file")
        if m.group(1).strip().strip("`") != path:
            raise ValueError(f"Reply wrote {m.group(1).strip()!r}, expected {path!r}")
        if FENCE_LINE.search(text[m.end():]) or "===" in text[m.end():]:
            raise ValueError("Unexpected code after === END ===; send exactly one file")
        body = m.group(2)
    else:
        body = text
    fm = re.search(r"^(`{3,}|~{3,})[^\n]*\n(.*?)\n\1[ \t]*$", body, re.M | re.S)
    if fm:
        outside = body[:fm.start()] + body[fm.end():]
        if FENCE_LINE.search(outside):
            raise ValueError("Reply contains more than one code block, or an unclosed one; expected exactly one file")
        body = fm.group(2) + "\n"
    elif FENCE_LINE.search(body):
        raise ValueError("Code block is not closed; the reply was probably cut off. Resend the whole file")
    elif not heads:
        raise ValueError("Reply had no === FILE === block or code block")
    if not body.strip():
        raise ValueError("Reply file is empty")
    if len(body) > MAX_OUTPUT:
        raise ValueError("Reply file is too large; split the file in the plan")
    return body if body.endswith("\n") else body + "\n"


def extract_files(text: str, paths: list[str]) -> dict[str, str]:
    """Pull exactly the expected files out of a model reply, one === FILE: === block each.
    A missing, extra, duplicated or incomplete block rejects the WHOLE reply — nothing is
    salvaged, exactly as extract_file does for a single file. Returns {path: content}."""
    expected = list(paths)
    if len(set(expected)) != len(expected):
        raise ValueError("Duplicate output paths in the group")
    blocks = re.findall(r"^===\s*FILE:\s*(.+?)\s*===[ \t]*\n(.*?)(?=^===\s*FILE:\s*|\Z)",
                        text, re.M | re.S)
    found = [h.strip().strip("`") for h, _ in blocks]
    if len(found) != len(set(found)):
        raise ValueError("Reply contains a duplicated file block")
    if sorted(found) != sorted(expected):
        missing = sorted(set(expected) - set(found))
        extra = sorted(set(found) - set(expected))
        raise ValueError("Reply must contain exactly one block per group file"
                         + (f"; missing: {', '.join(missing)}" if missing else "")
                         + (f"; unexpected: {', '.join(extra)}" if extra else ""))
    out: dict[str, str] = {}
    for path in expected:
        # Isolate this file's block (header + body + END) and reuse the single-file parser,
        # so fence handling, END-marker and trailing-code checks are identical.
        m = re.search(r"^===\s*FILE:\s*" + re.escape(path) + r"\s*===[ \t]*\n(.*?)\n===\s*END\s*===[ \t]*$",
                      text, re.M | re.S)
        if not m:
            raise ValueError(f"File block for {path} is incomplete (no === END === line); resend the whole group")
        after = text[m.end():]
        if re.search(r"^===\s*FILE:\s*", after, re.M):
            # Another file block follows: trailing text after it is checked when that block is parsed.
            pass
        elif FENCE_LINE.search(after) or "===" in after:
            raise ValueError(f"Unexpected code after the {path} block; send exactly the group files")
        out[path] = extract_file(m.group(0), path)
    return out


class ContextTooLarge(ValueError):
    pass


MISSING_TARGET = re.compile(r"ModuleNotFoundError|ImportError|cannot import name|No module named|AttributeError: module|"
                            r"unresolved import|cannot find (?:function|value|struct|type|module|crate)|could not find `|"
                            r"failed to resolve|Cannot find module|ERR_MODULE_NOT_FOUND|is not defined")
BEHAVIOUR_FAIL = re.compile(r"AssertionError|FAILED \(failures=|assertion `?left == right|assertion failed|"
                            r"test result: FAILED|ERR_ASSERTION|^not ok \d+", re.M)
BROKEN_TEST = re.compile(r"SyntaxError|IndentationError|TabError|error: expected|error: unexpected|Unexpected token|ParseError")


def initial_failure(rc: int, log: str, target: str, test: str) -> tuple[bool, str]:
    """Shift-left gate: tests must fail for the RIGHT reason before the code exists."""
    if rc == 0:
        return False, ("Shift-left check: the new tests PASSED before the code exists, so they test nothing. "
                       "Make them exercise the spec's behaviour.\n" + log[-3000:])
    if rc in (124, 127) or "Cancelled." in log[-200:] or "Timed out after" in log[-200:]:
        return False, "Check could not run properly (timeout, cancellation, or missing tool); not counted as a valid failure.\n" + log[-2000:]
    if BROKEN_TEST.search(log):
        return False, f"The test file itself is broken (syntax or parse error), so its failure proves nothing. Fix {test}.\n" + log[-3000:]
    stem, dotted = Path(target).stem, Path(target).with_suffix("").as_posix().replace("/", ".")
    if MISSING_TARGET.search(log) and (stem in log or dotted in log):
        return True, "Shift-left check: tests fail because the target is not implemented yet (missing-interface policy).\n" + log[-1500:]
    if BEHAVIOUR_FAIL.search(log):
        return True, "Shift-left check: tests fail on assertions before implementation.\n" + log[-1500:]
    return False, ("Tests failed for an unclear reason (not a missing target, not an assertion), so the failure proves "
                   "nothing. Check the test setup.\n" + log[-3000:])


class Fleet:
    def __init__(self, root: Path, provider=None, llm_workers=8, check_workers=None, max_attempts=5,
                 check_timeout=600, desk=None):
        self.root, self.provider, self.desk = Path(root).resolve(), provider, desk
        self.state_dir = self.root / ".factory"
        self.state_dir.mkdir(exist_ok=True)
        self.jobs_dir = self.state_dir / "jobs"
        self.integ = self.state_dir / "integration"
        self.llm_workers = max(1, min(int(llm_workers), 30))
        self.max_attempts, self.check_timeout = max(1, min(int(max_attempts), 5)), check_timeout
        rust = (self.root / "Cargo.toml").exists()
        self.rust = rust
        cores = os.cpu_count() or 2
        # Cargo already uses every core inside one build, so Rust checks run one at a time; other checks run up to
        # one per core, as far as free memory allows (re-evaluated on every wait).
        self.check_sem = resources.Gate(check_workers or (1 if rust else min(cores, 8)), per_job_mb=1500 if rust else 300)
        self.integrate_lock, self.lock = threading.Lock(), threading.RLock()
        self.stop, self.cancel = threading.Event(), threading.Event()
        self.check_sem.cancel = self.cancel
        self.thread, self.inflight, self.last_try, self.active_worktrees = None, {}, {}, set()
        with self.db() as c:
            for stmt in """
              CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT, path TEXT, module TEXT, deps TEXT,
                status TEXT, attempts INTEGER DEFAULT 0, agent TEXT DEFAULT '', tin INTEGER DEFAULT 0,
                tout INTEGER DEFAULT 0, log TEXT DEFAULT '', commit_id TEXT DEFAULT '', created REAL, updated REAL);
              CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
              CREATE TABLE IF NOT EXISTS worktrees(path TEXT PRIMARY KEY, job TEXT, created REAL);
              CREATE TABLE IF NOT EXISTS versions(module TEXT, version INTEGER, commit_id TEXT, created REAL,
                PRIMARY KEY(module, version));
              CREATE TABLE IF NOT EXISTS evidence(commit_id TEXT PRIMARY KEY, ok INTEGER, kind TEXT, checks TEXT,
                log TEXT, created REAL);
              CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, job TEXT, action TEXT, detail TEXT, created REAL);""".split(";"):
                if stmt.strip():
                    c.execute(stmt)
            c.execute("UPDATE jobs SET status='QUEUED', agent='', log=log||'\nInterrupted; re-queued.' "
                      "WHERE status IN ('RUNNING','CHECKING','INTEGRATING')")   # a person holding a prompt keeps it (F-29)
            for col in ("verified INTEGER DEFAULT 1", "snapshot TEXT DEFAULT ''"):
                with contextlib.suppress(sqlite3.OperationalError):
                    c.execute("ALTER TABLE versions ADD COLUMN " + col)
            c.execute("INSERT OR IGNORE INTO meta VALUES('state','idle')")
            c.execute("UPDATE meta SET value='idle' WHERE key='state' AND value='running'")
        self._git("worktree", "prune")
        self.jobs_dir.mkdir(exist_ok=True)
        self._reconcile_worktrees()
        self._ensure_integration()

    # ---------- plumbing ----------
    @contextlib.contextmanager
    def db(self):
        c = sqlite3.connect(self.state_dir / "fleet.db", timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.execute("COMMIT")
        except Exception:
            with contextlib.suppress(sqlite3.Error):
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def _git(self, *args, cwd=None, check=True):
        """Project hooks, signing and identity apply (F-02); commits get time for a slow hook (F-38)."""
        return compat.git(self.root, *args, cwd=cwd or self.root, check=check)

    def meta(self, key, default=None):
        with self.db() as c:
            r = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r and r[0] not in ("idle", "running", "paused") else (r[0] if r else default)

    def set_meta(self, key, value, c=None):
        v = value if isinstance(value, str) and value in ("idle", "running", "paused") else json.dumps(value)
        if c is not None:
            c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, v)); return
        with self.db() as c2:
            c2.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, v))

    def event(self, c, job, action, detail=""):
        c.execute("INSERT INTO events(job,action,detail,created) VALUES(?,?,?,?)", (job, action, detail[:2000], time.time()))

    def _set(self, jid, **f):
        f["updated"] = time.time()
        with self.db() as c:
            c.execute(f"UPDATE jobs SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), jid))
            if "status" in f:
                self.event(c, jid, f["status"], f.get("log", "")[-300:])

    def job(self, jid):
        with self.db() as c:
            r = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not r:
            raise ValueError("Unknown job")
        return dict(r)

    def _ensure_integration(self):
        if not self._git("rev-parse", "--verify", "-q", "HEAD", check=False).strip():
            raise ValueError("Project has no commits yet; run init first")
        if not self._git("rev-parse", "--verify", "-q", BRANCH, check=False).strip():
            self._git("branch", BRANCH, "HEAD")
        if not (self.integ / ".git").exists():
            if self.integ.exists():  # never delete: keep whatever is there for inspection
                self.integ.rename(self.integ.with_name(f"integration.broken-{int(time.time())}"))
            self._git("worktree", "add", str(self.integ), BRANCH)
        compat.provision(self.root, self.integ)   # the project's hook and checks need its gitignored tooling (F-24)
        if self.meta("last_good") is None:
            self.set_meta("last_good", self._git("rev-parse", BRANCH).strip())

    def _reconcile_worktrees(self):
        """Remove only worktrees SpecFlow registered, and only if Git agrees. Everything else is preserved."""
        with self.db() as c:
            rows = [r["path"] for r in c.execute("SELECT path FROM worktrees")]
        for path in rows:
            self._drop_worktree(Path(path))

    def _drop_worktree(self, work: Path) -> bool:
        compat.unprovision(self.root, work)
        if work.exists():
            r = subprocess.run(["git", "worktree", "remove", "--force", str(work)], cwd=self.root,
                               capture_output=True, text=True)
            if r.returncode and work.exists():
                with self.db() as c:
                    self.event(c, None, "WORKTREE_PRESERVED", f"{work}: {(r.stderr or r.stdout).strip()[:300]}")
                return False
        with self.db() as c:
            c.execute("DELETE FROM worktrees WHERE path=?", (str(work),))
        return True

    def preserved_worktrees(self):
        with self.db() as c:
            reg = {r["path"] for r in c.execute("SELECT path FROM worktrees")}
        busy = set(self.active_worktrees)
        return sorted(str(d) for d in self.jobs_dir.iterdir() if str(d) not in busy) if self.jobs_dir.exists() else []

    def plan(self):
        p = planlib.load(self.integ) or planlib.load(self.root)
        if not p:
            raise ValueError("No specflow.plan.json yet. Finish Workflow 1 (or import a project) first")
        return planlib.validate(p, self.integ)

    # ---------- queueing ----------
    def enqueue(self, phase: str) -> dict:
        p = self.plan()
        files = {f["path"]: f for f in p["files"]}
        with self.db() as c:
            done = {r["id"]: r["status"] for r in c.execute("SELECT id,status FROM jobs")}
        def all_done(kind, cond=lambda f: True):
            return all(done.get(planlib.file_job_id(kind, f["path"], p)) == "INTEGRATED"
                       for f in files.values() if cond(f))
        # new entries are (kind, job id, path, module, deps). Grouped files get one job
        # per phase for the whole group instead of a job per file; intra-group dependencies
        # are satisfied by the group job itself, so they never block it.
        groups = {}
        for f in files.values():
            if f.get("group") and not f["existing"]:
                groups.setdefault(f["group"], []).append(f)
        grouped = {f["path"] for ms in groups.values() for f in ms}

        def group_deps(kind, members, external_kind):
            deps = []
            for f in members:
                for d in f["depends_on"]:
                    if d in {m["path"] for m in members} or files[d]["existing"]:
                        continue
                    jid = planlib.file_job_id(external_kind, d, p)
                    if jid not in deps:
                        deps.append(jid)
            return deps

        new = []
        if phase == "specs":
            for g, members in groups.items():
                # spec_parallel: every spec job may start at once; the dependency's interface is then whatever its
                # spec already holds (the plan's purposes carry the contract), instead of waiting for it (F-speed).
                deps = [] if compat.project_settings(self.root).get("spec_parallel") else group_deps("spec", members, "spec")
                new.append(("spec", planlib.group_job_id("spec", g), g, members[0]["module"], deps))
            for f in files.values():
                if not f["existing"] and f["path"] not in grouped:
                    new.append(("spec", f"spec:{f['path']}", f["path"], f["module"],
                                [] if compat.project_settings(self.root).get("spec_parallel")
                                else [f"spec:{d}" for d in f["depends_on"]]))
        elif phase == "tests":
            if not all_done("spec", lambda f: not f["existing"]):
                raise ValueError("Write and integrate all specs before tests (specs come first)")
            for g, members in groups.items():
                if any(f["check"] != "none" for f in members):
                    new.append(("test", planlib.group_job_id("test", g), g, members[0]["module"],
                                [planlib.group_job_id("spec", g)]))
            for f in files.values():
                if not f["existing"] and f["check"] != "none" and f["path"] not in grouped:
                    new.append(("test", f"test:{f['path']}", f["path"], f["module"], [f"spec:{f['path']}"]))
        elif phase == "code":
            if not self.approved():
                raise ValueError("Review the specs and tests, then press Approve, before coding starts")
            for g, members in groups.items():
                deps = [planlib.group_job_id("spec", g)]
                if any(f["check"] != "none" for f in members):
                    deps.append(planlib.group_job_id("test", g))
                new.append(("code", planlib.group_job_id("code", g), g, members[0]["module"],
                            deps + group_deps("code", members, "code")))
            for f in files.values():
                if not f["existing"] and f["path"] not in grouped:
                    deps = [f"spec:{f['path']}"] + ([f"test:{f['path']}"] if f["check"] != "none" else [])
                    new.append(("code", f"code:{f['path']}", f["path"], f["module"],
                                deps + [f"code:{d}" for d in f["depends_on"] if not files[d]["existing"]]))
        elif phase == "adopt":
            frozen = compat.immutable_paths(self.integ, [f["path"] for f in files.values() if f["existing"]])
            style = compat.project_settings(self.root)["header_style"]
            kept = []
            for f in files.values():
                if not f["existing"]:
                    continue
                if codedna.comment_for(f["path"]) and f["path"] not in frozen and style == "codedna":
                    new.append(("header", f"header:{f['path']}", f["path"], f["module"], []))
                spec_file = self.integ / f["spec"]
                if f.get("spec_existing") and spec_file.exists() and not compat.project_settings(self.root)["rewrite_existing_specs"]:
                    # The project's own spec: satisfied as it is, even in another template (F-20).
                    spec_exists = True
                    if planlib.spec_problems(compat.read_text(spec_file)):
                        kept.append(f["spec"])
                else:
                    spec_exists = spec_file.exists() and not planlib.spec_problems(compat.read_text(spec_file))
                if not spec_exists:
                    new.append(("describe", f"describe:{f['path']}", f["path"], f["module"], []))
                if f["check"] != "none" and f.get("test") and not (self.integ / f["test"]).exists():
                    new.append(("chartest", f"chartest:{f['path']}", f["path"], f["module"],
                                [f"describe:{f['path']}"] if not spec_exists else []))
            if kept:
                with self.integrate_lock:
                    self._append_devlog(f"Adopt kept {len(kept)} existing project spec(s) untouched although they use "
                                        f"another template: {', '.join(kept[:20])}{' …' if len(kept) > 20 else ''}")
                    self._commit("DEVLOG: existing specs kept as written", ["DEVLOG.md"])
        else:
            raise ValueError("phase must be specs, tests, code or adopt")
        added = 0
        with self.db() as c:
            for kind, jid, path, module, deps in new:
                st = done.get(jid)
                if st == "INTEGRATED":
                    continue
                if st in (None, "NEEDS_HUMAN"):
                    c.execute("INSERT OR REPLACE INTO jobs(id,kind,path,module,deps,status,attempts,created,updated) "
                              "VALUES(?,?,?,?,?,'QUEUED',0,?,?)", (jid, kind, path, module, json.dumps(deps),
                                                                  time.time(), time.time()))
                    added += 1
        return {"queued": added, "phase": phase}

    def _approval_digest(self):
        h = hashlib.sha256()
        for f in sorted(self.plan()["files"], key=lambda x: x["path"]):
            if f["existing"]:
                continue
            for rel in (f["spec"], f.get("test")):
                if rel:
                    fp = self.integ / rel
                    h.update(rel.encode() + b"\0" + (fp.read_bytes() if fp.exists() else b"<missing>") + b"\0")
        return h.hexdigest()

    def approved(self) -> bool:
        a = self.meta("approved")
        if not isinstance(a, str):
            return False
        try:
            return a == self._approval_digest()
        except ValueError:   # no plan yet: nothing can be approved
            return False

    def approve(self, value: bool = True):
        """Approval covers the exact current specs and tests; any later change to them needs a new approval."""
        if value:
            with self.db() as c:
                open_ = c.execute("SELECT COUNT(*) FROM jobs WHERE kind IN ('spec','test') AND status!='INTEGRATED'").fetchone()[0]
            if open_:
                raise ValueError(f"{open_} spec/test jobs are not finished yet")
        self.set_meta("approved", self._approval_digest() if value else None)

    def retry(self, jid):
        j = self.job(jid)
        if j["status"] != "NEEDS_HUMAN":
            raise ValueError("Only stopped jobs can be retried")
        self._set(jid, status="QUEUED", attempts=0, log=j["log"] + "\nRetry requested by founder.")

    def set_status(self, jid, status):
        """Manual override (e.g. you finished a step outside SpecFlow)."""
        if status not in ("QUEUED", "INTEGRATED", "NEEDS_HUMAN"):
            raise ValueError("Status must be QUEUED, INTEGRATED or NEEDS_HUMAN")
        if jid in self.inflight:
            raise ValueError("Job is running; stop it first")
        self._set(jid, status=status, log=self.job(jid)["log"] + f"\nStatus manually set to {status}.")

    def _ready(self):
        with self.db() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM jobs WHERE status='QUEUED' ORDER BY created, id")]
            st = {r["id"]: r["status"] for r in c.execute("SELECT id,status FROM jobs")}
        return [r for r in rows if r["id"] not in self.inflight
                and all(st.get(d, "INTEGRATED") == "INTEGRATED" for d in json.loads(r["deps"]))]

    # ---------- running ----------
    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("Already running")
            if self.meta("state") == "checkpoint_failed":
                raise ValueError("The last whole-project check failed. Revert to last good or continue anyway first")
            if self.provider is None:
                raise ValueError("No AI provider configured: use the per-job Copy prompt / Paste reply buttons")
            if self.desk is not None and not self.desk.provider_consent():
                raise ValueError("Tick the box allowing your files to be sent to the AI provider first")
            self.stop.clear(); self.cancel.clear()
            self.set_meta("state", "running")
            self.thread = threading.Thread(target=self._loop, daemon=True, name="fleet-dispatch")
            self.thread.start()

    def pause(self):
        self.stop.set()

    def cancel_all(self):
        self.stop.set(); self.cancel.set()

    def _loop(self):
        n = 0
        try:
            with ThreadPoolExecutor(max_workers=self.llm_workers, thread_name_prefix="agent") as pool:
                while True:
                    if not self.stop.is_set():
                        for j in self._ready()[: self.llm_workers - len(self.inflight)]:
                            n += 1
                            role = routing.KIND_ROLE.get(j["kind"], "code")
                            agent = f"agent-{(n - 1) % self.llm_workers + 1} · " + (
                                self.provider.label(role, j["attempts"] + 1) if hasattr(self.provider, "label")
                                else getattr(self.provider, "model", "?"))
                            with self.lock:
                                self.inflight[j["id"]] = agent
                            self._set(j["id"], status="RUNNING", agent=agent)
                            pool.submit(self._guard, j["id"])
                    if not self.inflight and (self.stop.is_set() or not self._ready()):
                        break
                    time.sleep(0.3)
            if not self.stop.is_set():
                self._checkpoint()
        finally:
            if self.meta("state") == "running":
                self.set_meta("state", "paused" if self.stop.is_set() else "idle")

    def _guard(self, jid):
        try:
            self._run_job(jid)
        except Exception as e:
            self._set(jid, status="NEEDS_HUMAN", log=self.job(jid)["log"] + f"\nInternal error: {e}")
        finally:
            with self.lock:
                self.inflight.pop(jid, None)

    # ---------- multi-file job groups ----------
    def _is_group_job(self, j) -> bool:
        # _headed is also called with a partial {"path": ...} dict by _arbitrate;
        # a dict without an id is never a group job.
        return isinstance(j, dict) and str(j.get("id", "")).startswith("group:")

    def _group_members(self, j):
        p = self.plan()
        members = planlib.group_files(p, j["path"])
        if not members:
            raise ValueError(f"Group {j['path']!r} has no files in the plan")
        return members

    def _group_outputs(self, j, members=None) -> list[str]:
        """Output files a group job writes, in plan order, for its phase."""
        members = members if members is not None else self._group_members(j)
        if j["kind"] in ("spec", "describe"):
            return [f["spec"] for f in members]
        if j["kind"] in ("test", "chartest"):
            return [f["test"] for f in members if f.get("test") and f["check"] != "none"]
        return [f["path"] for f in members]

    def _preimage_packet(self, j, outputs):
        """Shared preimage packet for a group job: base commit + SHA-256 of each output
        file's current content on the integration branch (None = new file). Stored in meta
        so _finish_group can reject the whole group if any file moved since."""
        # A prompt already issued (WAITING_MANUAL) keeps its packet: manual_reply calls
        # context() again, and re-recording there would erase a change that happened
        # between the prompt and the reply — exactly what the preimage check must catch.
        existing = self.meta(f"preimage:{j['id']}")
        if isinstance(existing, dict) and existing.get("group") == j["path"] and j.get("status") == "WAITING_MANUAL":
            return existing
        base = self._git("rev-parse", BRANCH).strip()
        files = {}
        for rel in outputs:
            p = self.integ / rel
            data = p.read_bytes() if p.exists() else None
            files[rel] = {"sha256": hashlib.sha256(data).hexdigest() if data is not None else None}
        packet = {"group": j["path"], "kind": j["kind"], "base_commit": base, "files": files}
        self.set_meta(f"preimage:{j['id']}", packet)
        return packet

    def _check_preimages(self, j, outputs) -> list[str]:
        """Re-read every output file from the integration branch and compare with the
        stored packet. Returns the stale paths (empty = all match). A missing packet is
        itself a rejection: never integrate a group whose base was not recorded."""
        packet = self.meta(f"preimage:{j['id']}")
        if not isinstance(packet, dict) or packet.get("group") != j["path"]:
            raise ValueError("No preimage packet recorded for this group job; regenerate the prompt and retry")
        stale = []
        for rel in outputs:
            p = self.integ / rel
            data = p.read_bytes() if p.exists() else None
            now = hashlib.sha256(data).hexdigest() if data is not None else None
            if now != packet["files"].get(rel, {}).get("sha256"):
                stale.append(rel)
        return stale

    def _group_context(self, j):
        p = self.plan()
        members = self._group_members(j)
        files = {f["path"]: f for f in p["files"]}
        kind = j["kind"]
        outputs = self._group_outputs(j, members)
        packet = self._preimage_packet(j, outputs)
        read = lambda rel: compat.read_text(self.integ / rel) if rel else ""
        if kind == "test":
            members = [f for f in members if f.get("test") and f["check"] != "none"]
        st = p["project"]["stack"]
        parts = [f"PROJECT: {p['project'].get('name', '')} — {p['project'].get('summary', '')}",
                 f"STACK: backend {st['backend']}; database {st['database']} (latest stable); frontend {st['frontend']}",
                 f"PERFORMANCE BUDGET: {planlib.perf_line(p)}",
                 f"GROUP: {j['path']} — {len(members)} files that change as one unit. Reply with one === FILE: === block "
                 "for EACH output file below, in this order. If any file's preimage below has changed, say so instead of writing it.",
                 "PREIMAGES (base_commit " + packet["base_commit"][:10] + "; SHA-256 of each output file's current "
                 "content, null = new file):\n" + "\n".join(f"- {rel}: {packet['files'][rel]['sha256']}" for rel in outputs)]
        upstream = []
        for f in members:
            for d in f["depends_on"]:
                if d in {m["path"] for m in members}:
                    continue
                sd = read(files[d]["spec"])
                sig = planlib.interface_digest(sd)
                hdr = codedna.read_header(read(d), d) or codedna.leading_comment(read(d), d) or ""
                upstream.append(f"--- {d} ---\n{hdr}\n{sig.strip()}"[:6000])
        if upstream:
            parts.append("UPSTREAM CONTRACTS (headers + signatures only):\n" + "\n".join(upstream))
        for f in members:
            own_spec = read(f["spec"])
            block = [f"--- TARGET FILE: {f['path']} ---",
                     f"MODULE: {f['module']} — " + next(m.get('summary', '') for m in p['modules'] if m['id'] == f['module']),
                     f"PURPOSE: {f['purpose']}"]
            if kind == "spec":
                block.append("SPEC SKELETON:\n" + (own_spec or planlib.spec_skeleton(f, p)))
            elif kind == "test":
                block.append("SPEC:\n" + own_spec)
            elif kind == "code":
                block += ["SPEC:\n" + own_spec, f"TEST ({f.get('test')}):\n" + read(f.get("test"))]
                if read(f["path"]):
                    block.append(f"CURRENT CONTENT OF {f['path']}:\n" + read(f["path"])[:30_000])
            parts.append("\n".join(block))
        task = {
            "spec": ("Write the complete 1:1 spec for EACH target file below, in the SPEC FORMAT. One spec per file; "
                     "each must satisfy the spec checker on its own. Replace every placeholder."),
            "test": ("Write the test file for EACH target file below, derived ONLY from its spec. The target files do "
                     "not exist yet, so these tests must fail now and pass once they are correctly implemented. "
                     "Every row of every example table becomes at least one test case; every Errors entry becomes a test."),
            "code": ("Implement EACH target file below so its test passes and every spec statement holds. Implement "
                     "the Public Interface exactly as signed; you may add private helpers but may not change or add "
                     "public items. Every example row must hold. Use only the upstream contracts shown and the allowed "
                     "dependencies; do not invent other project APIs."),
        }.get(kind)
        if task is None:
            raise ValueError(f"Group jobs do not support kind {kind!r}")
        if kind == "spec":
            parts = [planlib.SPEC_GUIDE] + parts
        picked = []
        for out in outputs:
            for lz in lessons.select(self._lessons(), kind, out):
                if lz.name not in {x.name for x in picked}:
                    picked.append(lz)
        lz_block = lessons.render(picked)
        if lz_block:
            parts.append(lz_block)
        if j["log"] and j["attempts"]:
            if self.last_try.get(j["id"]):
                parts.append(f"THE LAST ATTEMPT (it failed):\n" + self.last_try[j["id"]][:30_000])
            parts.append("YOUR PREVIOUS ATTEMPT FAILED. Fix exactly this:\n" + j["log"][-10000:])
        body = "\n\n".join(parts)
        if len(body) > MAX_CONTEXT:
            raise ContextTooLarge(f"This group's required context is {len(body):,} characters; the limit is {MAX_CONTEXT:,}. "
                                  "Nothing was sent. Split the group into smaller groups, or split a file in the plan.")
        out_list = "\n".join(f"- {rel}" for rel in outputs)
        prompt = (f"TASK: {task}\nWork only from the context below; do not ask to see other files.\n"
                  f"OUTPUT FILES (one === FILE: === block each, in this order):\n{out_list}\n"
                  "Reply with exactly:\n=== FILE: <path> ===\n```\n<complete file content>\n```\n=== END ===\n"
                  "(repeat that block once per output file)\n\n" + body)
        return prompt, outputs

    def context(self, j) -> str:
        if self._is_group_job(j):
            return self._group_context(j)
        p = self.plan()
        files = {f["path"]: f for f in p["files"]}
        f = files[j["path"]]
        read = lambda rel: compat.read_text(self.integ / rel) if rel else ""   # UTF-8, never the locale (F-18)
        st = p["project"]["stack"]
        parts = [f"PROJECT: {p['project'].get('name', '')} — {p['project'].get('summary', '')}",
                 f"STACK: backend {st['backend']}; database {st['database']} (latest stable); frontend {st['frontend']}",
                 f"MODULE: {f['module']} — " + next(m.get('summary', '') for m in p['modules'] if m['id'] == f['module']),
                 f"PERFORMANCE BUDGET: {planlib.perf_line(p)}",
                 f"TARGET FILE: {f['path']}", f"PURPOSE: {f['purpose']}"]
        kind, upstream = j["kind"], []
        for d in f["depends_on"]:
            sd = read(files[d]["spec"])
            sig = planlib.interface_digest(sd)
            hdr = codedna.read_header(read(d), d) or codedna.leading_comment(read(d), d) or ""
            upstream.append(f"--- {d} ---\n{hdr}\n{sig.strip()}"[:6000])
        own_spec = read(f["spec"])
        if kind == "spec":
            task = ("Write the complete 1:1 spec for the target file in the SPEC FORMAT below. Replace every "
                    f"'{planlib.PLACEHOLDER}'. Define every public function completely (typed signature, inputs, returns, "
                    "errors, side effects, 3+ examples). Include what the downstream files need from this one. "
                    "No implementation code beyond signatures.")
            parts += [planlib.SPEC_GUIDE, "SPEC SKELETON:\n" + (own_spec or planlib.spec_skeleton(f, p))]
            out = f["spec"]
        elif kind == "test":
            task = (f"Write the test file {f['test']} for the target file, derived ONLY from the spec. The target file does "
                    "not exist yet, so these tests must fail now and pass once it is correctly implemented. Every row of every "
                    "example table becomes at least one test case; every Errors entry becomes a test; name or comment each "
                    "test with the R-id it proves. For every function marked 'Hot path: yes', also add a scaling test: run it at size n "
                    "and 4n and assert the WORK (operation counter, query count, items touched) grows no worse than the stated "
                    "complexity; never assert wall-clock time. Deterministic; no network; no sleeps. Do not test private helpers.")
            parts += ["SPEC:\n" + own_spec]
            out = f["test"]
        elif kind == "code":
            task = ("Implement the target file so the test passes and every spec statement holds. Implement the Public "
                    "Interface exactly as signed (names, types, errors); you may add private helpers but may not change or "
                    "add public items. Every example row must hold. Use only the upstream contracts shown and the allowed "
                    "dependencies; do not invent other project APIs. Meet the Performance lines and P-limits in the spec: stated "
                    "complexity, bounded memory, the stated concurrency plan (parallelise only above its threshold), no database "
                    "or network calls inside loops. Keep it small and readable.")
            parts += ["SPEC:\n" + own_spec, f"TEST ({f.get('test')}):\n" + read(f.get("test"))]
            out = f["path"]
        elif kind == "describe":
            src = read(f["path"])
            if len(src) > 40_000:
                raise ValueError("File is too large to describe in one pass; split it into smaller files first")
            task = (f"This file already exists. Write its 1:1 spec in the SPEC FORMAT below, describing what it DOES today "
                    f"(not what it should do). Replace each '{planlib.PLACEHOLDER}'. Derive example rows from the code. "
                    "Note suspected bugs as an extra requirement line starting 'Observed:' after the R lines.")
            parts.append(planlib.SPEC_GUIDE)
            parts.append("SPEC SKELETON:\n" + planlib.spec_skeleton(f, p))
            if own_spec and planlib.PLACEHOLDER not in own_spec:
                parts.append("EXISTING SPEC (restructure it into the skeleton; keep every fact it states):\n" + own_spec[:20000])
            parts.append(f"CURRENT SOURCE ({f['path']}):\n" + src)
            out = f["spec"]
        else:  # chartest
            task = (f"Write characterization tests in {f['test']} that pin down the CURRENT behaviour of the existing file "
                    "(they must pass now). Use only its public API. Deterministic; no network. "
                    + FRAMEWORK_HINT.get(f["check"], f"The check that runs this file is '{f['check']}'; write tests it discovers. ")
                    + "Use short, obviously fake fixture values (never strings that look like keys or passwords).")
            parts += ["SPEC:\n" + own_spec, f"CURRENT SOURCE ({f['path']}):\n" + read(f["path"])[:40_000]]
            out = f["test"]
        if upstream:
            parts.append("UPSTREAM CONTRACTS (headers + signatures only):\n" + "\n".join(upstream))
        required = "\n\n".join(parts)
        limit = MAX_CONTEXT
        if hasattr(self.provider, "context_limit"):   # a profile may set its own (models with large windows)
            limit = self.provider.context_limit(routing.KIND_ROLE.get(kind, "code"), j["attempts"] + 1) or MAX_CONTEXT
        if len(required) > limit:
            raise ContextTooLarge(f"This job's required context is {len(required):,} characters; the limit is {limit:,}. "
                                  "Nothing was sent. Split this file or its upstream files into smaller files in the plan, "
                                  "or raise \"max_context_chars\" on the profile if the model's window allows it.")
        lz_block = lessons.render(lessons.select(self._lessons(), kind, out))
        if lz_block:
            parts.append(lz_block)
        if kind in ("code", "chartest") and read(out):
            parts.append(f"CURRENT CONTENT OF {out}:\n" + read(out)[:30_000])
        if j["log"] and j["attempts"]:
            if self.last_try.get(j["id"]):
                parts.append(f"THE LAST ATTEMPT AT {out} (it failed):\n" + self.last_try[j["id"]][:30_000])
            parts.append("YOUR PREVIOUS ATTEMPT FAILED. Fix exactly this:\n" + j["log"][-10000:])
            allerr = lessons.compact_errors(j["log"][-60_000:])
            if allerr:
                parts.append(allerr)
            hints = lessons.api_hints(lessons.select(self._lessons(), kind, out), j["log"][-60_000:])
            if hints:
                parts.append(hints)
        body = "\n\n".join(parts)
        if len(body) > MAX_CONTEXT:  # only optional retry material can push past the limit: trim that, say so
            body = body[:MAX_CONTEXT] + "\n[older retry material trimmed]"
        return (f"TASK: {task}\nWork only from the context below; do not ask to see other files. "
                f"Reply with exactly:\n=== FILE: {out} ===\n```\n<complete file content>\n```\n=== END ===\n\n" + body), out

    def _env(self):
        env = build_check_env(self.state_dir, self.root)
        if self.rust and "jobs" not in compat.cargo_settings(self.root):   # a pinned value always wins (F-06)
            env["CARGO_BUILD_JOBS"] = str(os.cpu_count() or 2)
        return env

    def _check(self, j, out_rel, content):
        """Verify in a disposable, uniquely named worktree. Returns (ok, log)."""
        p = self.plan()
        f = next(x for x in p["files"] if x["path"] == j["path"])
        if j["kind"] in ("spec", "describe"):
            probs = planlib.spec_problems(content)
            return (not probs), ("Spec check: " + ("; ".join(probs) if probs else "all required sections and rules satisfied"))
        if j["kind"] == "code" and f["check"] == "none":
            return True, "No check registered for this file (template/config); integrated without a test."
        if j["kind"] in ("test", "chartest") and out_rel.endswith(".py"):
            try:
                compile(content, out_rel, "exec")
            except SyntaxError as e:
                return False, f"The test file has a syntax error (line {e.lineno}): {e.msg}. Fix it before it can count."
        checks = planlib.checks_for(self.integ)
        if f["check"] not in checks:
            return False, f"Check {f['check']!r} is not registered or approved in this project"
        work = self.jobs_dir / f"{uuid.uuid4().hex[:12]}"
        with self.db() as c:
            c.execute("INSERT INTO worktrees VALUES(?,?,?)", (str(work), j["id"], time.time()))
        self.active_worktrees.add(str(work))
        try:
            self._git("worktree", "add", "--detach", str(work), BRANCH)
            compat.provision(self.root, work)
            dest = safe_path(work, out_rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            compat.write_source(dest, content)
            argv = checks[f["check"]](f["test"])
            with self.check_sem:
                rc, log = _exec(argv, work, self._env(), self.check_timeout, self.cancel)
            if rc == 127:
                return False, log
            if re.search(r"Ran 0 tests|NO TESTS RAN|running 0 tests|# tests 0\b", log):
                return False, "No tests were found in the file. Write real test cases.\n" + log[-2000:]
            if j["kind"] == "test":
                return initial_failure(rc, log, f["path"], f["test"])
            return rc == 0, (f"Check {f['check']} {'passed' if rc == 0 else 'FAILED'} (exit {rc}).\n") + log
        finally:
            self.active_worktrees.discard(str(work))
            self._drop_worktree(work)

    def _check_group(self, j, outputs):
        """Verify a whole group in ONE disposable worktree: per-file checks for every
        member, then the whole-project suite in the same worktree (unless the F-39
        tests-ahead skip applies). Returns (ok, log)."""
        members = self._group_members(j)
        if j["kind"] in ("spec", "describe"):
            probs = []
            for rel, content in outputs.items():
                probs += [f"{rel}: {x}" for x in planlib.spec_problems(content)]
            return (not probs), ("Spec check: " + ("; ".join(probs) if probs else "all required sections and rules satisfied"))
        if j["kind"] in ("test", "chartest"):
            for rel, content in outputs.items():
                if rel.endswith(".py"):
                    try:
                        compile(content, rel, "exec")
                    except SyntaxError as e:
                        return False, f"The test file {rel} has a syntax error (line {e.lineno}): {e.msg}. Fix it before it can count."
        checks = planlib.checks_for(self.integ)
        for f in members:
            if f["check"] == "none":
                continue
            if f["check"] not in checks:
                return False, f"Check {f['check']!r} is not registered or approved in this project"
        work = self.jobs_dir / f"{uuid.uuid4().hex[:12]}"
        with self.db() as c:
            c.execute("INSERT INTO worktrees VALUES(?,?,?)", (str(work), j["id"], time.time()))
        self.active_worktrees.add(str(work))
        try:
            self._git("worktree", "add", "--detach", str(work), BRANCH)
            compat.provision(self.root, work)
            for rel, content in outputs.items():
                dest = safe_path(work, rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                compat.write_source(dest, content)
            logs = []
            for f in members:
                if f["check"] == "none":
                    continue
                argv = checks[f["check"]](f["test"])
                with self.check_sem:
                    rc, log = _exec(argv, work, self._env(), self.check_timeout, self.cancel)
                if rc == 127:
                    return False, log
                if re.search(r"Ran 0 tests|NO TESTS RAN|running 0 tests|# tests 0\b", log):
                    return False, f"No tests were found in {f['test']}. Write real test cases.\n" + log[-2000:]
                if j["kind"] in ("test", "chartest"):
                    ok, msg = initial_failure(rc, log, f["path"], f["test"])
                    if not ok:
                        return False, f"{f['path']}: {msg}"
                    logs.append(f"{f['path']}: {msg.splitlines()[0]}")
                elif rc != 0:
                    return False, f"Check {f['check']} FAILED for {f['path']} (exit {rc}).\n" + log
                else:
                    logs.append(f"{f['path']}: check {f['check']} passed.")
            if j["kind"] == "code":
                # Whole-project suite in the same worktree — unless other files' tests are
                # ahead of their code (F-39), in which case the checkpoint runs it later.
                # The group's own tests do not count as "ahead": they are being checked now.
                p = self.plan()
                with self.db() as c:
                    st = {r["id"]: r["status"] for r in c.execute("SELECT id,status FROM jobs")}
                group_paths = {f["path"] for f in members}
                ahead = [x["path"] for x in p["files"] if x["path"] not in group_paths and not x["existing"]
                         and st.get(planlib.file_job_id("test", x["path"], p)) == "INTEGRATED"
                         and st.get(planlib.file_job_id("code", x["path"], p)) != "INTEGRATED"]
                if ahead:
                    logs.append("Whole-project suite deferred to checkpoint: new tests for "
                                f"{', '.join(ahead[:10])} intentionally fail until their code is integrated.")
                else:
                    suite = planlib.suite_for(self.integ)
                    for ck in sorted({f["check"] for f in p["files"] if f["check"] in suite}):
                        with self.check_sem:
                            rc, out = _exec(suite[ck], work, self._env(), self.check_timeout * 2, self.cancel)
                        if rc != 0:
                            return False, f"Whole-project check {ck} FAILED (exit {rc}).\n" + out[-6000:]
                        logs.append(f"Whole-project check {ck} passed.")
            return True, "\n".join(logs)
        finally:
            self.active_worktrees.discard(str(work))
            self._drop_worktree(work)

    def _finish_group(self, j, outputs_list, reply_text):
        parsed: dict[str, str] = {}
        try:
            parsed = extract_files(reply_text, outputs_list)
            self.last_try[j["id"]] = reply_text
            fixed = 0
            for rel, content in list(parsed.items()):
                new, n = lessons.autofix(self._lessons(), j["kind"], rel, content)
                parsed[rel] = new
                fixed += n
                bad = lessons.violations(self._lessons(), j["kind"], rel, new)
                if bad:
                    raise ValueError(f"{rel}: known mistake from lessons/ (nothing was run): " + "; ".join(bad[:60]))
            if j["kind"] in ("code", "test", "chartest"):
                parsed = {rel: self._headed(j, rel, c) for rel, c in parsed.items()}
            stale = self._check_preimages(j, outputs_list)
            if stale:
                raise ValueError("Stale preimage: " + ", ".join(stale) + " changed on the integration branch since "
                                 "this group's packet was made; the whole group is rejected, nothing integrated")
            ok, log = self._check_group(j, parsed)
        except (ValueError, RuntimeError) as e:
            ok, log = False, f"Reply rejected: {e}"
            fixed = 0
        if fixed:
            log = f"(auto-corrected {fixed} known mistakes from lessons/ before checking)\n" + log
        attempt_log = (self.job(j["id"])["log"] + f"\n[attempt {j['attempts']}] {log}")[-20000:]
        if not ok and parsed:
            for rel, content in parsed.items():
                self._keep_attempt(f"{j['id']}:{rel}", content)
        if ok:
            self._integrate(j, parsed, attempt_log)
        else:
            self._set(j["id"], log=attempt_log, status="CHECKING")
        return ok, attempt_log

    def _run_group_job(self, jid):
        """Group version of _run_job: same attempt loop, but one prompt, one reply and
        one commit for the whole group. No arbiter: a group failure is a spec/test/group
        problem, not a single-file verdict, so it goes to a person after the circuit breaker."""
        j = self.job(jid)
        log = j["log"]
        while j["attempts"] < self.max_attempts:
            if self.cancel.is_set():
                return self._set(jid, status="QUEUED", agent="", log=log + "\nCancelled.")
            try:
                prompt, outputs = self.context(j)
            except ContextTooLarge as e:
                return self._set(jid, status="NEEDS_HUMAN", agent="", log=log + "\n" + str(e))
            leaks = risk.scan_secrets(prompt)
            if leaks:
                return self._set(jid, status="NEEDS_HUMAN", agent="", log=log + "\nNot sent: possible secrets in this "
                                 "job's context (" + ", ".join(leaks) + "). Move them to environment variables, then retry.")
            r = self.provider.complete("You are a precise senior engineer working on exactly the files in this group.",
                                       prompt, cancel=self.cancel, max_tokens=16000,
                                       role=routing.KIND_ROLE.get(j["kind"], "code"), attempt=j["attempts"] + 1)
            j["attempts"] += 1
            self._set(jid, attempts=j["attempts"], tin=j["tin"] + r.get("input_tokens", 0),
                      tout=j["tout"] + r.get("output_tokens", 0), status="CHECKING",
                      agent=(self.provider.label(routing.KIND_ROLE.get(j["kind"], "code"), j["attempts"] + 1)
                             if hasattr(self.provider, "label") else j["agent"]))
            j = self.job(jid)
            ok, log = self._finish_group(j, outputs, r["text"])
            if ok:
                return
            j["log"] = log
        self._fail(jid, log)

    def _run_job(self, jid):
        j = self.job(jid)
        if j["kind"] == "header":
            return self._header_job(j)
        if self._is_group_job(j):
            return self._run_group_job(jid)
        log = j["log"]
        while j["attempts"] < self.max_attempts:
            if self.cancel.is_set():
                return self._set(jid, status="QUEUED", agent="", log=log + "\nCancelled.")
            try:
                prompt, out_rel = self.context(j)
            except ContextTooLarge as e:
                return self._set(jid, status="NEEDS_HUMAN", agent="", log=log + "\n" + str(e))
            leaks = risk.scan_secrets(prompt)
            if leaks:
                return self._set(jid, status="NEEDS_HUMAN", agent="", log=log + "\nNot sent: possible secrets in this "
                                 "job's context (" + ", ".join(leaks) + "). Move them to environment variables, then retry.")
            r = self.provider.complete("You are a precise senior engineer working on exactly one file.", prompt,
                                       cancel=self.cancel, max_tokens=16000, role=routing.KIND_ROLE.get(j["kind"], "code"),
                                       attempt=j["attempts"] + 1)
            j["attempts"] += 1
            self._set(jid, attempts=j["attempts"], tin=j["tin"] + r.get("input_tokens", 0),
                      tout=j["tout"] + r.get("output_tokens", 0), status="CHECKING",
                      agent=(self.provider.label(routing.KIND_ROLE.get(j["kind"], "code"), j["attempts"] + 1)
                             if hasattr(self.provider, "label") else j["agent"]))
            j = self.job(jid)
            ok, log = self._finish(j, out_rel, r["text"])
            if ok:
                return
            after = self._arbiter_after()
            if j["kind"] == "code" and after and j["attempts"] in (after, after + 2):
                act, log = self._arbitrate(jid, out_rel, log)
                if act == "stop":
                    return
                if act == "fixed":
                    j = self.job(jid)   # the test was corrected: fresh attempts against it
                    continue
            j["log"] = log
        self._fail(jid, log)

    # ---------- lessons and the arbiter ----------
    def _lessons(self):
        try:
            return lessons.load(self.root, compat.project_settings(self.root)["lessons_dir"])
        except (ValueError, OSError):
            return []

    def accept_lead_spec(self, path, text):
        """A spec written by the lead (a person or the lead agent) instead of a model: checked with the same checker,
        committed, and the file's spec job marked done so its tests and code can start."""
        f = next((x for x in self.plan()["files"] if x["path"] == path and not x["existing"]), None)
        if f is None:
            raise ValueError(f"{path} is not a new file of the plan")
        if f.get("group"):
            raise ValueError(f"{path} is in group {f['group']!r}; write the group's spec with the group spec job instead")
        probs = planlib.spec_problems(text)
        if probs:
            raise ValueError("The spec does not pass the checker: " + "; ".join(probs[:8]))
        jid = f"spec:{path}"
        with self.db() as c:
            c.execute("INSERT OR REPLACE INTO jobs(id,kind,path,module,deps,status,attempts,agent,created,updated) "
                      "VALUES(?,?,?,?,?,'CHECKING',1,'lead',?,?)",
                      (jid, "spec", path, f["module"], json.dumps([f"spec:{d}" for d in f["depends_on"]]), time.time(), time.time()))
        self._integrate(self.job(jid), {f["spec"]: text}, "Spec written by the lead; the spec checker passed.")
        return {"integrated": jid}

    def lessons_for(self, jid):
        """(names, prompt text) of the lessons a job would receive; for checking that scoping works."""
        j = self.job(jid)
        if self._is_group_job(j):
            picked = []
            for out in self._group_outputs(j):
                for lz in lessons.select(self._lessons(), j["kind"], out):
                    if lz.name not in {x.name for x in picked}:
                        picked.append(lz)
            return [lz.name for lz in picked], lessons.render(picked)
        f = next(x for x in self.plan()["files"] if x["path"] == j["path"])
        out = {"spec": f["spec"], "describe": f["spec"], "test": f.get("test") or f["path"],
               "chartest": f.get("test") or f["path"]}.get(j["kind"], f["path"])
        picked = lessons.select(self._lessons(), j["kind"], out)
        return [lz.name for lz in picked], lessons.render(picked)

    def _arbiter_after(self):
        try:
            return max(0, int(compat.project_settings(self.root)["arbiter_after"]))
        except (ValueError, TypeError):
            return 0

    def _arbitrate(self, jid, out_rel, log):
        """A code job keeps failing its test: ask whether the test or the code contradicts the spec. Returns
        (action, log): "fixed" (the test was corrected), "stop" (the spec itself looks wrong) or None (carry on,
        with the arbiter's reasons added to the log as guidance)."""
        j = self.job(jid)
        f = next(x for x in self.plan()["files"] if x["path"] == j["path"])
        test_rel = f.get("test")
        counts = self.meta("arbiter") or {}
        if not test_rel or counts.get(jid, 0) >= arbiter.MAX_PER_JOB or not arbiter.looks_like_test_failure(log):
            return None, log
        counts[jid] = counts.get(jid, 0) + 1
        self.set_meta("arbiter", counts)
        rd = lambda rel: compat.read_text(self.integ / rel) if rel and (self.integ / rel).exists() else ""
        try:
            r = self.provider.complete("You are a strict reviewer. The spec is the only authority.",
                                       arbiter.prompt(rd(f["spec"]), test_rel, rd(test_rel), self.last_try.get(jid, ""), log),
                                       cancel=self.cancel, max_tokens=16000, role="debug", attempt=1)
        except Exception:   # an arbiter failure must never break the job it is trying to help
            return None, log
        self._set(jid, tin=j["tin"] + r.get("input_tokens", 0), tout=j["tout"] + r.get("output_tokens", 0))
        v = arbiter.parse_verdict(r["text"])
        if not v:
            return None, log
        note = f"ARBITER says {v['verdict']}: " + "; ".join(v["reasons"])
        with self.integrate_lock:
            self._append_devlog(f"{note[:700]} (job {jid})")
            if v["lesson"]:
                self._append_devlog(f"LESSON? {v['lesson']} (promote into lessons/ if general)")
            self._commit(f"DEVLOG: arbiter on {jid}", ["DEVLOG.md"])
        log = (log + "\n" + note)[-20000:]
        if v["verdict"] == "spec":
            self._set(jid, status="NEEDS_HUMAN", agent="", log=log + "\nArbiter: the spec itself looks wrong; a person must fix it.")
            return "stop", log
        if v["verdict"] in ("test", "both"):
            try:
                new = extract_file(r["text"], test_rel)
                new = self._headed({"path": j["path"]}, test_rel, new)
                old = rd(test_rel)
                if (new != old and arbiter.keeps_enough_tests(old, new)
                        and not lessons.violations(self._lessons(), "test", test_rel, new)):
                    with self.integrate_lock:
                        was = self.approved()
                        compat.write_source(safe_path(self.integ, test_rel), new)
                        self._append_devlog(f"ARBITER corrected test `{test_rel}` (job {jid}).")
                        self._commit(f"SpecFlow arbiter: fix test {test_rel}", [test_rel, "DEVLOG.md"])
                    if was:
                        self.approve(True)   # same reviewed intent, corrected expectations; recorded in DEVLOG
                    self._set(jid, attempts=0, log=log + "\nArbiter corrected the test; retrying the code against it.")
                    return "fixed", log
            except ValueError:
                pass   # no usable corrected file: fall through to guidance only
        return None, log

    def _finish(self, j, out_rel, reply_text):
        fixed = 0
        try:
            content = extract_file(reply_text, out_rel)
            content, fixed = lessons.autofix(self._lessons(), j["kind"], out_rel, content)
            self.last_try[j["id"]] = content
            bad = lessons.violations(self._lessons(), j["kind"], out_rel, content)
            if bad:
                raise ValueError("known mistake from lessons/ (nothing was run): " + "; ".join(bad[:60]))
            if j["kind"] in ("code", "test", "chartest"):
                content = self._headed(j, out_rel, content)
            ok, log = self._check(j, out_rel, content)
        except (ValueError, RuntimeError) as e:
            ok, log = False, f"Reply rejected: {e}"
        if fixed:
            log = f"(auto-corrected {fixed} known mistakes from lessons/ before checking)\n" + log
        attempt_log = (self.job(j["id"])["log"] + f"\n[attempt {j['attempts']}] {log}")[-20000:]
        if not ok and j["kind"] in ("code", "test") and self.last_try.get(j["id"]):
            self._keep_attempt(j["id"], self.last_try[j["id"]])
        if ok and j["kind"] == "code":
            flags = perfscan.scan(out_rel, content)
            eff = self.meta("efficiency") or {}
            if flags:
                eff[j["id"]] = flags
                attempt_log += "\nEfficiency notes (warnings, not blocking):\n- " + "\n- ".join(flags)
            else:
                eff.pop(j["id"], None)
            self.set_meta("efficiency", eff)
        if ok:
            self._integrate(j, {out_rel: content}, attempt_log)
        else:
            self._set(j["id"], log=attempt_log, status="CHECKING")
        return ok, attempt_log

    def _keep_attempt(self, jid, content):
        """The last failed attempt is kept on disk, so a person can fix the few wrong lines instead of rewriting the file."""
        try:
            d = self.state_dir / "attempts"
            d.mkdir(exist_ok=True)
            compat.write_source(d / (re.sub(r"[^A-Za-z0-9._-]+", "_", jid) + ".txt"), content)
        except OSError:
            pass

    def last_attempt(self, jid):
        p = self.state_dir / "attempts" / (re.sub(r"[^A-Za-z0-9._-]+", "_", jid) + ".txt")
        if not p.exists():
            raise ValueError("No failed attempt is kept for this job")
        return compat.read_text(p)

    def _fail(self, jid, log):
        j = self.job(jid)
        first = next((ln for ln in log.splitlines()[::-1] if ln.strip()), "unknown")[:200]
        self._set(jid, status="NEEDS_HUMAN", agent="", log=log + f"\nStopped after {j['attempts']} attempts (circuit breaker).")
        with self.integrate_lock:
            self._append_devlog(f"FAILED {j['kind']} `{j['path']}` after {j['attempts']} attempts — likely spec ambiguity: {first}")
            self._commit(f"DEVLOG: {j['kind']} {j['path']} needs founder input", ["DEVLOG.md"])

    def _headed(self, j, out_rel, content):
        """New code and tests get the project's header style; an existing header is never duplicated (F-04)."""
        style = compat.project_settings(self.root)["header_style"]
        if style == "none" or not codedna.comment_for(out_rel) and Path(out_rel).suffix.lower() not in (".css", ".html"):
            return content
        if codedna.read_header(content, out_rel) or codedna.leading_comment(content, out_rel):
            return content
        if self._is_group_job(j):
            # A group job writes several files: head each one by its own plan entry.
            f = next((x for x in self.plan()["files"]
                      if out_rel in (x["path"], x.get("spec"), x.get("test"))), None)
            if f is None:
                return content
        else:
            f = next(x for x in self.plan()["files"] if x["path"] == j["path"])
        purpose = f["purpose"] if out_rel == f["path"] else f"Tests for {f['path']}."
        if style == "file-directory":
            lines = content.split("\n")
            i = 1 if lines and lines[0].startswith("#!") else 0
            return "\n".join(lines[:i]) + ("\n" if i else "") + codedna.file_directory_header(out_rel, purpose) + "\n".join(lines[i:])
        if out_rel != f["path"]:
            return content
        return codedna.apply_header(out_rel, content, purpose=f["purpose"], spec=f["spec"], uses=f["depends_on"])

    def _header_job(self, j):
        f = next(x for x in self.plan()["files"] if x["path"] == j["path"])
        src = self.integ / f["path"]
        if not src.exists():
            return self._set(j["id"], status="NEEDS_HUMAN", log="File not found on the integration branch")
        if compat.immutable_paths(self.integ, [f["path"]]):   # re-checked at run time, not only when queued (F-22)
            return self._set(j["id"], status="INTEGRATED", agent="mechanical (0 tokens)", attempts=1,
                             log="Protected file (vendored, migration or byte-verbatim): left untouched.")
        text, nl = compat.read_source(src)
        if compat.project_settings(self.root)["header_style"] != "codedna" or codedna.has_foreign_header(text, f["path"]):
            new = text
        else:
            new = codedna.apply_header(f["path"], text, purpose=f["purpose"], spec=f["spec"], uses=f["depends_on"])
        if new == text:   # nothing to write: no DEVLOG line, no commit, no hook run (F-35)
            head = self._git("rev-parse", "HEAD", cwd=self.integ).strip()
            return self._set(j["id"], status="INTEGRATED", agent="mechanical (0 tokens)", attempts=1, commit_id=head,
                             log="Existing project header preserved byte-for-byte; nothing to commit.")
        self._set(j["id"], agent="mechanical (0 tokens)", status="CHECKING", attempts=1)
        self._integrate(j, {f["path"]: new}, "CodeDNA header written mechanically.")

    def _append_devlog(self, line):
        p = self.integ / "DEVLOG.md"
        old = compat.read_text(p, "# DEVLOG\n\n")
        compat.write_source(p, old + ("" if old.endswith("\n") else "\n") + f"- {compat.now()} {line}\n")

    def _commit(self, msg, paths):
        self._git("add", "--", *[x for x in paths if (self.integ / x).exists()], cwd=self.integ)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=self.integ).returncode == 0:
            return None
        self._git("commit", "-m", msg, cwd=self.integ)
        return self._git("rev-parse", "HEAD", cwd=self.integ).strip()

    def _owner_path(self, rel: str) -> str:
        """The plan file that owns an output path: the source file itself, or the file
        whose spec/test it is. Falls back to the path itself."""
        for f in self.plan()["files"]:
            if rel in (f["path"], f.get("spec"), f.get("test")):
                return f["path"]
        return rel

    def _integrate(self, j, outputs: dict, log):
        with self.integrate_lock:
            self._set(j["id"], status="INTEGRATING")
            f = next((x for x in self.plan()["files"] if x["path"] == j["path"]), {})
            for rel, content in outputs.items():
                if (f.get("spec_existing") and rel == f.get("spec")   # never replace an owner-authored spec (F-20)
                        and not compat.project_settings(self.root)["rewrite_existing_specs"]):
                    self._set(j["id"], status="NEEDS_HUMAN", agent="", log=log[-18000:] + f"\nRefused: {rel} is the "
                              "project's own specification; SpecFlow never overwrites it.")
                    return
                dest = safe_path(self.integ, rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                compat.write_source(dest, content)   # keeps the file's newline convention; new files get LF (F-18)
            steps = self.integ / "STEPS.md"
            touched = list(outputs)
            label = {"describe": "spec", "chartest": "test"}.get(j["kind"], j["kind"])
            if steps.exists():
                s = compat.read_text(steps)
                # A group job ticks one STEPS line per member file; a single-file job ticks its own.
                tick = [self._owner_path(rel) for rel in outputs] if self._is_group_job(j) else [j["path"]]
                s2 = s
                for owner in tick:
                    s2 = s2.replace(f"- [ ] {label}: `{owner}`", f"- [x] {label}: `{owner}`")
                if s2 != s:
                    compat.write_source(steps, s2); touched.append("STEPS.md")
            if self._is_group_job(j):
                self._append_devlog(f"{j['kind']} group `{j['path']}` integrated ({len(outputs)} files, attempt "
                                    f"{j['attempts']}, {j['agent'] or 'manual'}).")
                msg = f"SpecFlow group {j['kind']}: {j['path']} ({len(outputs)} files)"
            else:
                self._append_devlog(f"{j['kind']} `{j['path']}` integrated (attempt {j['attempts']}, {j['agent'] or 'manual'}).")
                msg = f"SpecFlow {j['kind']}: {j['path']}"
            touched.append("DEVLOG.md")
            commit = self._commit(msg, touched) or self._git("rev-parse", "HEAD", cwd=self.integ).strip()
            self._set(j["id"], status="INTEGRATED", agent="", commit_id=commit, log=log[-20000:])

    # ---------- manual (copy/paste) mode ----------
    def manual_prompt(self, jid):
        j = self.job(jid)
        if j["status"] not in ("QUEUED", "WAITING_MANUAL", "CHECKING") or j["kind"] == "header":
            raise ValueError("Job is not waiting for a reply")
        prompt, _ = self.context(j)
        self._set(jid, status="WAITING_MANUAL", agent="you (copy/paste)")
        return prompt

    def manual_reply(self, jid, text):
        j = self.job(jid)
        if j["status"] != "WAITING_MANUAL":
            raise ValueError("Copy this job's prompt first")
        _, out_rel = self.context(j)
        j["attempts"] += 1
        self._set(jid, attempts=j["attempts"], status="CHECKING")
        if isinstance(out_rel, list):   # group job: one reply, several files
            ok, log = self._finish_group(self.job(jid), out_rel, text)
        else:
            ok, log = self._finish(self.job(jid), out_rel, text)
        if not ok:
            if j["attempts"] >= self.max_attempts:
                self._fail(jid, log)
            else:
                self._set(jid, status="QUEUED", agent="")
        return {"ok": ok, "log": log[-3000:]}

    def run_header_jobs(self):
        """Mechanical jobs need no AI; run them all now."""
        for j in [r for r in self._ready() if r["kind"] == "header"]:
            self._header_job(j)

    # ---------- checkpoint, accept, versions ----------
    def evidence(self, commit):
        with self.db() as c:
            r = c.execute("SELECT * FROM evidence WHERE commit_id=?", (commit,)).fetchone()
        return dict(r) if r else None

    def _record(self, commit, ok, kind, checks, log):
        with self.db() as c:
            c.execute("INSERT OR REPLACE INTO evidence VALUES(?,?,?,?,?,?)",
                      (commit, int(ok), kind, json.dumps(checks), log[-12000:], time.time()))
            self.event(c, None, "CHECKPOINT_" + ("PASSED" if ok else "FAILED"), f"{commit[:10]} {kind}")

    def _checkpoint(self):
        """Whole-project evidence for the exact current batch commit (phase-aware)."""
        head = self._git("rev-parse", "HEAD", cwd=self.integ).strip()
        if self.evidence(head):
            return self.evidence(head)
        p = self.plan()
        with self.db() as c:
            code_done = c.execute("SELECT COUNT(*) FROM jobs WHERE kind='code' AND status='INTEGRATED'").fetchone()[0]
            st = {r["id"]: r["status"] for r in c.execute("SELECT id,status FROM jobs")}
        # New tests are verified to FAIL until their code lands, so a whole-project run in between proves nothing
        # and would block the batch (F-39, found running pays.bd through SpecFlow).
        ahead = [f["path"] for f in p["files"] if not f["existing"]
                 and st.get(planlib.file_job_id("test", f["path"], p)) == "INTEGRATED"
                 and st.get(planlib.file_job_id("code", f["path"], p)) != "INTEGRATED"]
        if ahead:
            self._record(head, True, "tests-ahead-of-code", [], "Whole-project suite not run: new tests for "
                         f"{', '.join(ahead[:10])} intentionally fail until their code is integrated. Each was verified "
                         "to fail for the right reason. The suite runs after the code phase.")
            return self.evidence(head)
        has_code = code_done > 0 or any(f["existing"] for f in p["files"])
        suite = planlib.suite_for(self.integ)
        checks = sorted({f["check"] for f in p["files"] if f["check"] in suite})
        if not has_code:
            self._record(head, True, "specs-and-tests", [], "No code yet: each spec passed the format check and each test "
                         "was verified to fail for the right reason before implementation.")
        elif not checks:
            self._record(head, True, "no-suite", [], "No whole-project check is registered for this architecture; "
                         "each file passed its own check.")
        else:
            logs, ok = [], True
            for ck in checks:
                with self.check_sem:
                    rc, out = _exec(suite[ck], self.integ, self._env(), self.check_timeout * 2, self.cancel)
                ok &= rc == 0
                logs.append(f"$ {ck}: exit {rc}\n{out[-6000:]}")
            self._record(head, ok, "checks", checks, "\n".join(logs))
            self.set_meta("checkpoint_log", "\n".join(logs))
        ev = self.evidence(head)
        if ev["ok"]:
            self.set_meta("last_good", head)
        else:
            self.set_meta("state", "checkpoint_failed")
        return ev

    def run_checkpoint(self):
        if self.inflight:
            raise ValueError("Wait for running agents to finish (or pause) first")
        with self.integrate_lock:
            ev = self._checkpoint()
        return {"state": self.meta("state"), "ok": bool(ev["ok"]), "kind": ev["kind"], "log": ev["log"]}

    def revert_to_last_good(self):
        if self.inflight:
            raise ValueError("Stop running agents first")
        good = self.meta("last_good")
        with self.integrate_lock:
            changed = self._git("diff", "--name-only", good, "HEAD", cwd=self.integ).split()
            self._git("reset", "--hard", good, cwd=self.integ)
            with self.db() as c:
                for r in c.execute("SELECT id, commit_id FROM jobs WHERE status='INTEGRATED' AND commit_id!=''").fetchall():
                    if subprocess.run(["git", "merge-base", "--is-ancestor", r["commit_id"], "HEAD"], cwd=self.integ).returncode:
                        c.execute("UPDATE jobs SET status='QUEUED', attempts=0, log=log||? WHERE id=?",
                                  ("\nRe-queued: batch reverted after a failed whole-project check.", r["id"]))
        self.set_meta("state", "idle")
        return {"reverted_files": changed}

    def continue_anyway(self):
        """Lets agents run again. The failed evidence stays: accepting this batch then needs an explicit risk waiver."""
        self.set_meta("state", "idle")

    def _root_clean(self):
        return not self._git("status", "--porcelain", "--untracked-files=all", "--", ".", ":(exclude).factory").strip()

    def accept_batch(self, waive: bool = False, reason: str = "") -> dict:
        """Fast-forward main to the batch, but only with passing evidence for this exact commit. Integrating
        known-failing code needs `waive=True` AND a written reason, which is recorded (F-07)."""
        reason = " ".join(str(reason or "").split())[:500]
        if waive and len(reason) < 10:
            raise ValueError("A risk waiver needs a written reason (at least a sentence): why is merging "
                             "KNOWN-FAILING code acceptable now?")
        with self.integrate_lock:
            if self.inflight or (self.thread is not None and self.thread.is_alive()):
                raise ValueError("Wait for running agents to finish (or pause) first")
            if not self._root_clean():
                raise ValueError("Your project folder has uncommitted changes; commit or stash them first")
            main = self._git("rev-parse", "HEAD").strip()
            integ = self._git("rev-parse", BRANCH).strip()
            if main == integ:
                return {"accepted": 0}
            if subprocess.run(["git", "merge-base", "--is-ancestor", main, integ], cwd=self.root).returncode:
                raise ValueError("Your main branch moved since the batch started. Press Sync, then accept")
            ev = self.evidence(integ) or self._checkpoint()
            if not ev["ok"] and waive is not True:
                raise ValueError("The whole-project check failed for this exact batch. Fix it, undo the batch, "
                                 "or accept with a recorded risk waiver")
            names = self._git("diff", "--name-only", main, integ).split()
            self._git("merge", "--ff-only", BRANCH)
            if not ev["ok"]:
                with self.db() as c:
                    self.event(c, None, "ACCEPTED_WITH_WAIVER", f"{integ[:10]}: KNOWN-FAILING batch integrated. Reason: {reason}")
        p = self.plan()
        owner = {}
        for f in p["files"]:
            for rel in (f["path"], f["spec"], f.get("test")):
                if rel:
                    owner[rel] = f["module"]
        mods = sorted({owner[n] for n in names if n in owner})
        bumped = {}
        with self.db() as c:
            for m in mods:
                v = (c.execute("SELECT MAX(version) FROM versions WHERE module=?", (m,)).fetchone()[0] or 0) + 1
                c.execute("INSERT INTO versions(module,version,commit_id,created,verified,snapshot) VALUES(?,?,?,?,?,?)",
                          (m, v, integ, time.time(), int(bool(ev["ok"])), ""))
                bumped[m] = v
        snaps = {}
        if self.desk is not None:
            for m in mods:
                path = (next((x.get("path") for x in p["modules"] if x["id"] == m), "") or "").rstrip("/")
                try:
                    r = self.desk.save_history(f"{m} v{bumped[m]}", automatic=True, scope_prefix=path)
                    snaps[m] = ("not saved: " + r["history_warning"]) if r.get("history_warning") else \
                        ("saved" if r.get("path") or r.get("id") else ("off" if r.get("skipped") or r.get("disabled") else "saved"))
                except Exception as e:  # visible, never silent
                    snaps[m] = "failed: " + str(e)[:200]
                with self.db() as c:
                    c.execute("UPDATE versions SET snapshot=? WHERE module=? AND version=?", (snaps[m], m, bumped[m]))
        return {"accepted": len(names), "versions": bumped, "verified": bool(ev["ok"]), "readable_history": snaps}

    def sync(self):
        """Bring the batch up to date with main. The rebased commit has no evidence until checked again."""
        if self.inflight:
            raise ValueError("Pause agents first")
        with self.integrate_lock:
            main = self._git("rev-parse", "HEAD").strip()
            r = subprocess.run(compat.git_argv(self.integ, "rebase", main), cwd=self.integ, capture_output=True, text=True)
            if r.returncode:
                subprocess.run(["git", "rebase", "--abort"], cwd=self.integ)
                raise ValueError("Main and the batch changed the same files; accept or revert the batch first")
        return {"synced": True, "needs_check": True}

    def versions(self):
        with self.db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM versions ORDER BY module, version")]

    def _module_paths(self, plan, module):
        out = set()
        for f in (plan or {}).get("files", []):
            if f.get("module") == module:
                out |= {x for x in (f.get("path"), f.get("spec") or planlib.spec_path(f.get("path", ""), self.integ), f.get("test")) if x}
        return out

    def restore_module(self, module: str, version: int):
        """Put ONE module back exactly as it was in that version: restores its files and removes files it gained later.
        Other modules are untouched. The result lands in the batch and needs a passing check before acceptance."""
        if self.inflight:
            raise ValueError("Pause agents first")
        with self.db() as c:
            r = c.execute("SELECT commit_id FROM versions WHERE module=? AND version=?", (module, int(version))).fetchone()
        if not r:
            raise ValueError(f"No version {version} for module {module}")
        old = r[0]
        try:
            old_plan = json.loads(self._git("show", f"{old}:{planlib.PLAN_FILE}", cwd=self.integ))
        except (RuntimeError, ValueError):
            old_plan = None
        paths = self._module_paths(self.plan(), module) | self._module_paths(old_plan, module)
        in_old = set(self._git("ls-tree", "-r", "--name-only", old, cwd=self.integ).split())
        in_now = set(self._git("ls-tree", "-r", "--name-only", "HEAD", cwd=self.integ).split())
        restore = sorted(x for x in paths if x in in_old)
        remove = sorted(x for x in paths if x not in in_old and x in in_now)
        with self.integrate_lock:
            if restore:
                self._git("checkout", old, "--", *restore, cwd=self.integ)
            if remove:
                self._git("rm", "-q", "--", *remove, cwd=self.integ)
            self._append_devlog(f"Module `{module}` restored to v{version} ({len(restore)} restored, {len(remove)} removed).")
            self._git("add", "--", "DEVLOG.md", cwd=self.integ)
            commit = self._commit(f"Restore module {module} to v{version}", restore + ["DEVLOG.md"])
        return {"restored_files": len(restore), "removed_files": remove, "commit": commit, "needs_check": True}

    # ---------- board ----------
    def snapshot(self):
        with self.db() as c:
            jobs = [dict(r) for r in c.execute("SELECT id,kind,path,module,deps,status,attempts,agent,tin,tout,commit_id,updated "
                                               "FROM jobs ORDER BY module, path, kind")]
            events = [dict(r) for r in c.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 60")]
        st = {j["id"]: j["status"] for j in jobs}
        for j in jobs:
            j["waiting_on"] = [d for d in json.loads(j.pop("deps")) if st.get(d, "INTEGRATED") != "INTEGRATED"]
        summary = {}
        for j in jobs:
            summary.setdefault(j["module"], {}).setdefault(j["kind"], {}).setdefault(j["status"], 0)
            summary[j["module"]][j["kind"]][j["status"]] += 1
        usage = self.provider.budget.summary() if self.provider is not None and hasattr(self.provider, "budget") else None
        try:
            ahead = int(self._git("rev-list", "--count", f"HEAD..{BRANCH}").strip() or 0)
        except RuntimeError:
            ahead = 0
        return {"state": self.meta("state"), "approved": self.approved(), "jobs": jobs,
                "summary": summary, "events": events, "inflight": dict(self.inflight), "llm_workers": self.llm_workers,
                "checkpoint_log": self.meta("checkpoint_log") or "", "versions": self.versions(), "usage": usage,
                "resources": self.check_sem.snapshot(), "efficiency": self.meta("efficiency") or {},
                "batch_evidence": self._batch_evidence(), "preserved_worktrees": self.preserved_worktrees(),
                "batch_commits": ahead, "provider": getattr(self.provider, "model", None)}

    def _batch_evidence(self):
        try:
            head = self._git("rev-parse", BRANCH).strip()
        except RuntimeError:
            return None
        ev = self.evidence(head)
        return {"commit": head[:10], "checked": ev is not None, "ok": bool(ev and ev["ok"]),
                "kind": ev["kind"] if ev else None}

    def allow_low_memory(self, on: bool = True):
        self.check_sem.override = bool(on)

    def close(self):
        self.cancel_all()
        if self.thread:
            self.thread.join(timeout=10)
