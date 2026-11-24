# File: test_v010_findings.py
# Directory: tests/
"""Regression tests for the v0.10 fixes, one class per finding in field-tests/2026-11-lifeos-windows/FINDINGS.md.
Each test asserts a positive fact about the result (bytes unchanged, path staged, job NOT queued), per lesson 4."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import adopt, cockpit, codedna, compat, doctor, fleet, plan as planlib, providers, routing, studio  # noqa: E402
from test_workflows import PLAN, git, make_repo  # noqa: E402

BANGLA = "করনামা — আয়কর\n"


def write(root, rel, text, mode=None):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    if mode:
        p.chmod(mode)
    return p


def hook(root, body):
    write(root, ".git/hooks/pre-commit", "#!/bin/sh\n" + body + "\n", 0o755)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def commit_all(self, msg="files"):
        git(self.root, "add", "-A"); git(self.root, "commit", "-q", "-m", msg)


class F18Encoding(unittest.TestCase):
    def test_crlf_and_utf8_survive_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.md"
            raw = ("# শিরোনাম — title\r\n" + BANGLA.replace("\n", "\r\n")).encode("utf-8")
            p.write_bytes(raw)
            text, nl = compat.read_source(p)
            self.assertEqual(nl, "\r\n"); self.assertNotIn("\r", text); self.assertIn("করনামা", text)
            compat.write_source(p, text)
            self.assertEqual(p.read_bytes(), raw)
            q = Path(t) / "new.md"
            compat.write_source(q, "a\r\nb\n")
            self.assertEqual(q.read_bytes(), b"a\nb\n")   # new files are LF


class F01Paths(unittest.TestCase):
    def test_posix_and_python_graph(self):
        self.assertEqual(compat.posix(".\\core\\helper.py"), "core/helper.py")
        g = codedna.graph({"app/loop.py": "from core.helper import h\n", "core/helper.py": "def h(): pass\n"})
        self.assertEqual(g["app/loop.py"], ["core/helper.py"])


class F04Headers(unittest.TestCase):
    CASES = {
        "apps/tax/src/lib/x.ts": "/*\nFile: x.ts\nDirectory: apps/tax/src/lib/\nComputes tax.\n*/\nexport const A = 1;\n",
        "tools/x.py": "#!/usr/bin/env python3\n\"\"\"x.py — purpose\nexports: run\nused_by: a\n\"\"\"\nimport os\n",
        "web/app.js": "// CodeDNA: app.js — the app\n// exports: start\nexport function start() {}\n",
        "run.sh": "#!/bin/sh\n# File: run.sh\n# Directory: ./\n# Starts it.\necho hi\n",
        "long.py": '"""Receipt rooms.\n' + "".join(f"used_by: f{i}.py\n" for i in range(80)) + '"""\nX = 1\n',
    }

    def test_existing_project_headers_are_never_duplicated(self):
        for path, text in self.CASES.items():
            with self.subTest(path=path):
                self.assertTrue(codedna.has_foreign_header(text, path))
                self.assertEqual(codedna.apply_header(path, text, purpose="p"), text)

    def test_headerless_file_gets_one_and_refresh_is_idempotent(self):
        once = codedna.apply_header("m.py", "import os\n", purpose="p")
        self.assertTrue(once.startswith("# CodeDNA:"))
        self.assertEqual(codedna.apply_header("m.py", once, purpose="p"), once)

    def test_file_directory_style_is_recognised_as_a_header(self):
        h = codedna.file_directory_header("apps/hub/src/x.ts", "Hub helper.")
        self.assertIn("File: x.ts", h); self.assertIn("Directory: apps/hub/src/", h)
        self.assertTrue(codedna.has_foreign_header(h + "export {}\n", "apps/hub/src/x.ts"))


class F02GitRespectsProject(Base):
    def test_hook_runs_and_configured_identity_is_kept(self):
        git(self.root, "config", "user.name", "Owner"); git(self.root, "config", "user.email", "owner@example.invalid")
        hook(self.root, f"touch '{self.root}/.git/hook-fired'")
        write(self.root, "a.txt", "a\n"); git(self.root, "add", "a.txt")
        compat.git(self.root, "commit", "-m", "x")
        self.assertTrue((self.root / ".git/hook-fired").exists())
        self.assertEqual(git(self.root, "log", "-1", "--format=%ae").strip(), "owner@example.invalid")

    def test_rejecting_hook_is_reported_not_bypassed(self):
        hook(self.root, "echo 'gate says no' >&2; exit 1")
        write(self.root, "b.txt", "b\n"); git(self.root, "add", "b.txt")
        with self.assertRaises(RuntimeError) as cm:
            compat.git(self.root, "commit", "-m", "x")
        self.assertIn("gate says no", str(cm.exception))

    def test_slow_hook_times_out_promptly_and_tree_is_killed(self):   # F-38
        hook(self.root, "sleep 30")
        write(self.root, "c.txt", "c\n"); git(self.root, "add", "c.txt")
        t0 = time.time()
        with self.assertRaises(RuntimeError) as cm:
            compat.git(self.root, "commit", "-m", "x", timeout=1)
        self.assertLess(time.time() - t0, 15); self.assertIn("timed out", str(cm.exception))


class F17DoctorReportsRejectedCommit(unittest.TestCase):
    def test_init_raises_when_hook_rejects(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "p"; root.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            hook(root, "exit 1")
            with self.assertRaises(RuntimeError):
                doctor.init_project(root)


class F03ProtectedNeverJunk(Base):
    def test_venv_and_private_are_not_offered(self):
        write(self.root, ".venv/lib/__pycache__/a.pyc", "x")
        write(self.root, "private/tools/node_modules/a.js", "x")
        write(self.root, "web/node_modules/a.js", "x")
        items = [i["path"] for g in adopt.junk(self.root)["groups"].values() for i in g["items"]]
        self.assertIn("web/node_modules", items)
        self.assertFalse(any(i.startswith((".venv", "private")) for i in items))
        self.assertNotIn("python-env", {g for g, *_ in adopt.JUNK})


class F06Cargo(Base):
    def test_pinned_target_dir_and_jobs_win(self):
        write(self.root, ".cargo/config.toml", '[build]\ntarget-dir = "private/build-cache"\njobs = 2\n')
        env = studio.build_check_env(self.root / ".factory", self.root)
        self.assertNotIn("CARGO_TARGET_DIR", env)
        self.assertEqual(compat.cargo_settings(self.root), {"target-dir": "private/build-cache", "jobs": "2"})


class F08CasingAndStaging(Base):
    def test_existing_docs_folder_is_reused_and_every_written_path_stages(self):
        write(self.root, "docs/notes.md", "n\n"); self.commit_all()
        written = planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        self.assertFalse((self.root / "Docs").exists())
        self.assertTrue(any(p.startswith("docs/specs/") for p in written))
        self.assertIn("docs/blueprints/blueprint.md", written)
        git(self.root, "add", "--", *written)
        untracked = [ln for ln in git(self.root, "status", "--porcelain", "--untracked-files=all").splitlines()
                     if ln.startswith("??")]
        self.assertEqual(untracked, [])


class F15SpecDirSingleSource(Base):
    def test_configured_spec_dir_drives_paths_and_agent_prompt(self):
        write(self.root, "specflow.project.json", json.dumps({"spec_dir": "specs"}))
        p = planlib.validate(json.loads(json.dumps(PLAN)), self.root)
        self.assertTrue(all(f["spec"].startswith("specs/") for f in p["files"]))
        self.assertIn("spec in `specs/`", planlib.render_state(p))


class F20F21F22F23Adopt(Base):
    def setUp(self):
        super().setUp()
        write(self.root, "specflow.project.json", json.dumps({"spec_dir": "specs"}))
        write(self.root, "core/util.py", "def add(a, b):\n    return a + b\n")
        write(self.root, "web/index.js", "export const x = 1;\n")
        write(self.root, "specs/core/util.py.spec.md", "# Reviewed spec, our own format\nAdds.\n")
        write(self.root, "specs/INDEX.md", "# Index of specs\n")
        write(self.root, "specs/tools/gone.py.spec.md", "# Spec for a file not in the plan\n")
        write(self.root, "vendor/lib.py", "X = 1\n")
        write(self.root, "db/migrations/0001.sql", "CREATE TABLE t(x);\n")
        write(self.root, "ref/excerpt.rs", "fn a() {}\n")
        write(self.root, ".gitattributes", "ref/** -text\n")
        self.commit_all()

    def test_propose_binds_real_specs_and_skips_navigation(self):
        p, _ = adopt.propose(self.root)
        files = {f["path"]: f for f in p["files"]}
        self.assertEqual(files["core/util.py"]["spec"], "specs/core/util.py.spec.md")
        self.assertTrue(files["core/util.py"]["spec_existing"])
        self.assertNotEqual(files["web/index.js"]["spec"].lower(), "specs/index.md")
        self.assertFalse(files["web/index.js"]["spec_existing"])

    def test_scan_reports_protected_and_orphans(self):
        s = adopt.scan(self.root)
        self.assertIn("specs/tools/gone.py.spec.md", s["orphan_specs"])
        self.assertIn("specs/core/util.py.spec.md", s["existing_specs_kept"])
        self.assertTrue({"db/migrations/0001.sql", "ref/excerpt.rs"} <= set(s["protected_files"]))
        self.assertNotIn("vendor/lib.py", {f["path"] for f in adopt.propose(self.root)[0]["files"]})   # never planned

    def test_adopt_never_rewrites_existing_specs_or_protected_files(self):
        before = {r: (self.root / r).read_bytes() for r in ("specs/core/util.py.spec.md", "vendor/lib.py",
                                                            "db/migrations/0001.sql", "ref/excerpt.rs")}
        d = studio.Desk(self.root, reserve_bytes=0)
        try:
            c = cockpit.get(d)
            c.adopt_apply()
            st = {j["id"]: j["status"] for j in c.fleet.snapshot()["jobs"]}
            self.assertNotIn("describe:core/util.py", st)
            for r in ("vendor/lib.py", "db/migrations/0001.sql", "ref/excerpt.rs"):
                self.assertNotIn("header:" + r, st)
            c.fleet.run_header_jobs()
            for r, b in before.items():
                self.assertEqual((c.fleet.integ / r).read_bytes(), b, r)
            self.assertIn("describe:web/index.js", st)   # a generated skeleton still gets its describe job
        finally:
            d.close()


class F24Provision(Base):
    def test_gitignored_tooling_is_linked_into_worktrees_and_unlinked_safely(self):
        write(self.root, ".gitignore", ".factory/\nnode_modules/\n")
        write(self.root, "specflow.project.json", json.dumps({"provision": ["web/node_modules"]}))
        self.commit_all()
        write(self.root, "web/node_modules/tool/index.js", "module.exports = 1;\n")
        work = Path(self.tmp.name) / "wt"
        git(self.root, "worktree", "add", "--detach", str(work))
        self.assertEqual(compat.provision(self.root, work), ["web/node_modules"])
        self.assertTrue((work / "web/node_modules").is_symlink())
        self.assertTrue((work / "web/node_modules/tool/index.js").exists())
        compat.unprovision(self.root, work)
        self.assertFalse((work / "web/node_modules").exists())
        self.assertTrue((self.root / "web/node_modules/tool/index.js").exists())   # the real folder is untouched

    def test_tracked_paths_are_refused(self):
        write(self.root, "specflow.project.json", json.dumps({"provision": ["core"]}))
        write(self.root, "core/a.py", "x = 1\n"); self.commit_all()
        with self.assertRaises(ValueError):
            compat.provision(self.root, Path(self.tmp.name))


class F29AndF35Fleet(Base):
    def setUp(self):
        super().setUp()
        write(self.root, "core/util.py", "# File: util.py\n# Directory: core/\n# Adds.\ndef add(a, b):\n    return a + b\n")
        self.commit_all()

    def test_preserved_header_needs_no_commit_and_waiting_manual_survives_restart(self):
        d = studio.Desk(self.root, reserve_bytes=0)
        try:
            c = cockpit.get(d)
            c.adopt_apply()
            head = c.fleet._git("rev-parse", "HEAD", cwd=c.fleet.integ).strip()
            c.fleet.run_header_jobs()
            self.assertEqual(c.fleet.job("header:core/util.py")["status"], "INTEGRATED")
            self.assertEqual(c.fleet._git("rev-parse", "HEAD", cwd=c.fleet.integ).strip(), head)   # F-35: no commit
            c.fleet.manual_prompt("describe:core/util.py")
            again = fleet.Fleet(self.root)
            self.assertEqual(again.job("describe:core/util.py")["status"], "WAITING_MANUAL")   # F-29
        finally:
            d.close()


class F37ChartestNamesFramework(unittest.TestCase):
    def test_hint_text(self):
        self.assertIn("unittest.TestCase", fleet.FRAMEWORK_HINT["python-test"])
        self.assertIn("node:test", fleet.FRAMEWORK_HINT["node-test"])


class F13ProviderHostsAndAlibaba(unittest.TestCase):
    def test_unknown_host_needs_opt_in(self):
        with self.assertRaises(providers.ProviderError):
            providers.check_url("https://api.attacker.invalid/v1")
        providers.check_url("https://api.attacker.invalid/v1", trusted=True)
        providers.check_url("https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1")

    def test_token_plan_profile_loads_and_call_cap_applies(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = {"budget_usd": 5, "profiles": {"qwen": routing.TEMPLATE["profiles"]["alibaba-token-plan"]},
                   "roles": {"spec": "qwen", "test": "qwen", "code": "qwen"}}
            Path(t, routing.CONFIG_FILE).write_text(json.dumps(cfg))
            r, problems = routing.load(t, t, env={"ALIBABA_TOKEN_PLAN_API_KEY": "dummy"})
            self.assertEqual(problems, [])
            prov = r.profiles["qwen"].provider
            self.assertTrue(prov.url.startswith("https://token-plan.ap-southeast-1.maas.aliyuncs.com/"))
            prov.calls = prov.max_calls
            with self.assertRaises(providers.ProviderError) as cm:
                prov.complete("s", "p")
            self.assertIn("Call limit", str(cm.exception))


class DeskCustomChecks(Base):
    def test_approved_whole_project_check_is_a_desk_check(self):
        import architecture
        architecture.approve_checks(self.root, [{"name": "npm-tax", "argv": ["npm", "--prefix", "apps/tax", "test"]}])
        self.assertEqual(studio.desk_checks(self.root)["npm-tax"], ["npm", "--prefix", "apps/tax", "test"])


if __name__ == "__main__":
    unittest.main()


class F39TestsAheadOfCode(Base):
    """Found running pays.bd through SpecFlow: the whole-project check ran between the tests and code phases."""
    def test_checkpoint_does_not_fail_on_tests_that_must_fail(self):
        planlib.materialize(self.root, json.loads(json.dumps(PLAN))); self.commit_all("plan")
        f = fleet.Fleet(self.root)
        try:
            now = time.time()
            with f.db() as c:
                for jid, kind, st in (("test:core/util.py", "test", "INTEGRATED"), ("code:core/util.py", "code", "QUEUED")):
                    c.execute("INSERT INTO jobs(id,kind,path,module,deps,status,created,updated) VALUES(?,?,?,?,?,?,?,?)",
                              (jid, kind, "core/util.py", "core", "[]", st, now, now))
            ev = f._checkpoint()
            self.assertEqual(ev["kind"], "tests-ahead-of-code"); self.assertTrue(ev["ok"])
        finally:
            f.close()


class FreePlanProfiles(unittest.TestCase):
    def test_free_profile_needs_no_prices(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = {"budget_usd": 1, "profiles": {"ds": {"type": "openai", "base_url": "https://api.deepseek.com/v1",
                                                        "model": "deepseek-flash", "key_env": "K", "free": True, "max_calls": 3}},
                   "roles": {"spec": "ds", "test": "ds", "code": "ds"}}
            Path(t, routing.CONFIG_FILE).write_text(json.dumps(cfg))
            r, problems = routing.load(t, t, env={"K": "dummy"})
            self.assertEqual(problems, []); self.assertEqual(r.profiles["ds"].provider.max_calls, 3)


class StatusWithoutPlan(Base):
    def test_agent_status_works_before_any_plan(self):
        f = fleet.Fleet(self.root)
        try:
            self.assertFalse(f.approved())
            self.assertIn("jobs", f.snapshot())
        finally:
            f.close()


class PerFileCustomChecks(Base):
    """pays.bd needs per-file vitest runs: a whole-app suite would fail every file while other new tests must fail."""
    def test_test_name_placeholder_and_suite_form(self):
        import architecture
        architecture.approve_checks(self.root, [{"name": "web-file", "argv": ["npm", "--prefix", "apps/web", "test", "--", "{test_name}"],
                                                 "suite_argv": ["npm", "--prefix", "apps/web", "test"]}])
        c = architecture.load_checks(self.root)["web-file"]
        self.assertTrue(c["per_file"])
        argv = planlib.checks_for(self.root)["web-file"]("apps/web/tests/money-format.test.ts")
        self.assertEqual(argv[-1], "money-format.test.ts")
        self.assertEqual(planlib.suite_for(self.root)["web-file"], ["npm", "--prefix", "apps/web", "test"])
        with self.assertRaises(ValueError):
            architecture.approve_checks(self.root, [{"name": "bad-one", "argv": ["x", "{test}"], "suite_argv": ["y", "{test}"]}])
