# File: test_review_fixes.py
# Directory: specflow-reference/tests/
"""Regression tests for the v0.8 review findings (each test names its finding)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adopt, cockpit, fleet, plan as planlib, providers, resources, studio
from tests.test_workflows import PLAN, make_repo, git, responder


def fresh(tmp, plan=None):
    root = make_repo(tmp)
    planlib.materialize(root, json.loads(json.dumps(plan or PLAN)))
    git(root, "add", "-A"); git(root, "commit", "-m", "plan")
    return root


def full_run(f):
    for ph in ("specs", "tests", "code"):
        if ph == "code":
            f.approve(True)
        f.enqueue(ph); f.start(); f.thread.join(90)


class F1Export(unittest.TestCase):
    def test_traversal_rejected_and_exports_never_overwrite(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            bad = json.loads(json.dumps(PLAN)); bad["products"][0]["id"] = "../../../victim"
            with self.assertRaises(ValueError):
                planlib.validate(bad, root)
            exp = Path(t) / "exports"
            with self.assertRaises(ValueError):
                planlib.package(root, "../victim", exp)
            a = planlib.package(root, "core-lite", exp)
            (Path(a["path"]) / "MY-NOTES.txt").write_text("keep me")
            b = planlib.package(root, "core-lite", exp)
            self.assertEqual((a["version"], b["version"]), (1, 2))
            self.assertEqual((Path(a["path"]) / "MY-NOTES.txt").read_text(), "keep me")
            self.assertEqual((exp / "core-lite" / "CURRENT.txt").read_text().strip(), "v2")
            outside = Path(t) / "elsewhere"; outside.mkdir()
            (exp / "full").symlink_to(outside)
            with self.assertRaises(ValueError):
                planlib.package(root, "full", exp)


class F2Lifecycle(unittest.TestCase):
    def test_restart_preserves_unknown_and_git_refusal_is_respected(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            f = fleet.Fleet(root)
            note = f.jobs_dir / "interrupted-notes"; note.mkdir(); (note / "x.txt").write_text("evidence")
            locked = f.jobs_dir / "lockedwt"
            f._git("worktree", "add", "--detach", str(locked), fleet.BRANCH)
            f._git("worktree", "lock", str(locked))
            with f.db() as c:
                c.execute("INSERT INTO worktrees VALUES(?,?,?)", (str(locked), "x", 0))
            f.close()
            f2 = fleet.Fleet(root)                                   # restart
            self.assertEqual((note / "x.txt").read_text(), "evidence")
            self.assertTrue(locked.exists())                         # git refused; no raw delete
            self.assertIn(str(note), f2.preserved_worktrees())
            f2.close()

    def test_job_dirs_are_unique_and_cleaned(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            f = fleet.Fleet(root, provider=providers.FakeProvider(responder()))
            full_run(f)
            self.assertEqual(f.preserved_worktrees(), [])
            with f.db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM worktrees").fetchone()[0], 0)
            f.close()

    def test_adoption_cleanup_never_lists_specflow_work(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            for d in ("jobs/abc", "exports/p/v1", "candidates/c1", "build-cache/debug"):
                (root / ".factory" / d).mkdir(parents=True, exist_ok=True)
                (root / ".factory" / d / "f").write_text("x" * 100)
            groups = adopt.junk(root)["groups"]
            paths = [i["path"] for g in groups.values() for i in g["items"]]
            self.assertEqual(paths, [".factory/build-cache"])

    def test_cleanup_refused_while_running(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            d = studio.Desk(root, reserve_bytes=0)
            try:
                f = cockpit.get(d).fleet
                f.inflight["x"] = "agent"
                with self.assertRaises(ValueError):
                    cockpit.route(d, "/api/adopt/clean", {"token": "t", "groups": []})
            finally:
                f.inflight.clear(); d.close()


class F3Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fresh(self.tmp.name)
        self.f = fleet.Fleet(self.root, provider=providers.FakeProvider(responder()))
        full_run(self.f)

    def tearDown(self):
        self.f.close(); self.tmp.cleanup()

    def test_unchecked_broken_commit_cannot_be_accepted_without_waiver(self):
        f = self.f
        (f.integ / "core/util.py").write_text("def add(a, b:\n")      # syntax error, never checked
        f._commit("manual break", ["core/util.py"])
        with self.assertRaises(ValueError) as cm:
            f.accept_batch()
        self.assertIn("failed for this exact batch", str(cm.exception))
        self.assertFalse((self.root / "core/util.py").exists())
        f.continue_anyway()                                          # clearing the state is not a pass
        with self.assertRaises(ValueError):
            f.accept_batch()
        with self.assertRaises(ValueError):                         # F-07: a bare flag is not a waiver
            f.accept_batch(waive=True)
        r = f.accept_batch(waive=True, reason="Founder accepts: demo branch, failure is a known flaky fixture.")
        self.assertFalse(r["verified"])
        self.assertTrue(all(v["verified"] == 0 for v in f.versions()))

    def test_good_batch_accepts_after_automatic_check(self):
        r = self.f.accept_batch()
        self.assertTrue(r["verified"]); self.assertIn("return a + b", (self.root / "core/util.py").read_text())

    def test_approval_is_bound_to_content(self):
        f = self.f
        self.assertTrue(f.approved())
        sp = f.integ / "Docs/specs/core/util.py.spec.md"
        sp.write_text(sp.read_text() + "\nchanged\n"); f._commit("edit spec", [str(sp.relative_to(f.integ))])
        self.assertFalse(f.approved())
        with self.assertRaises(ValueError):
            f.enqueue("code")

    def test_sync_and_restore_need_fresh_evidence(self):
        f = self.f
        f.accept_batch()
        self.assertTrue(f.sync()["needs_check"])
        (f.integ / "core/extra.py").write_text("X = 1\n")
        f._commit("extra", ["core/extra.py"])
        plan = planlib.load(f.integ)
        plan["files"].append({"path": "core/extra.py", "module": "core", "purpose": "x", "check": "none"})
        (f.integ / planlib.PLAN_FILE).write_text(json.dumps(plan))
        f._commit("plan extra", [planlib.PLAN_FILE])
        f.accept_batch()
        v1 = min(v["version"] for v in f.versions() if v["module"] == "core")
        r = f.restore_module("core", v1)
        self.assertIn("core/extra.py", r["removed_files"])                 # finding 5: later file removed
        self.assertFalse((f.integ / "core/extra.py").exists())
        self.assertIsNone(f.evidence(f._git("rev-parse", "HEAD", cwd=f.integ).strip()))


class F4Budget(unittest.TestCase):
    def test_parallel_reservations_restart_and_missing_usage(self):
        with tempfile.TemporaryDirectory() as t:
            led = Path(t) / "u.json"
            b = providers.Budget(led, 1.0)
            r1 = b.admit(1.0)
            with self.assertRaises(providers.ProviderError):
                b.admit(0.01)                                         # in-flight reservation counts
            b.record(0.4, 10, 10, "x", r1)
            self.assertAlmostEqual(b.summary()["spent_usd"], 0.4); self.assertEqual(b.summary()["reserved_usd"], 0)
            r2 = b.admit(0.5)                                        # crash with this in flight
            b2 = providers.Budget(led, 1.0)                          # restart
            self.assertAlmostEqual(b2.summary()["spent_usd"], 0.9)
            with self.assertRaises(providers.ProviderError):
                providers.AnthropicProvider("k", "m", float("nan"), 1, b2)

    def test_concurrent_admission_is_atomic(self):
        with tempfile.TemporaryDirectory() as t:
            b = providers.Budget(Path(t) / "u.json", 1.0)
            ok, errs = [], []
            def go():
                try:
                    ok.append(b.admit(1.0))
                except providers.ProviderError as e:
                    errs.append(e)
            ts = [threading.Thread(target=go) for _ in range(8)]
            [x.start() for x in ts]; [x.join() for x in ts]
            self.assertEqual(len(ok), 1); self.assertEqual(len(errs), 7)


class F5History(unittest.TestCase):
    def test_accept_saves_readable_module_history(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            d = studio.Desk(root, reserve_bytes=0)
            try:
                d.set_provider_consent(True)
                f = cockpit.get(d).fleet
                f.provider = providers.FakeProvider(responder())
                full_run(f)
                r = f.accept_batch()
                self.assertEqual(r["readable_history"], {"app": "saved", "core": "saved"}, r)
                self.assertTrue(all(v["snapshot"] == "saved" for v in f.versions()))
            finally:
                d.close()


class F6InitialFailure(unittest.TestCase):
    def test_classifier(self):
        ok, _ = fleet.initial_failure(1, "ModuleNotFoundError: No module named 'core.util'", "core/util.py", "tests/t.py")
        self.assertTrue(ok)
        self.assertTrue(fleet.initial_failure(1, "AssertionError: 1 != 2\nFAILED (failures=1)", "a.py", "t.py")[0])
        for rc, log in ((1, "SyntaxError: invalid syntax"), (124, "x\nTimed out after 5s."), (127, "Tool not found"),
                        (1, "PermissionError: denied"), (0, "OK")):
            self.assertFalse(fleet.initial_failure(rc, log, "core/util.py", "t.py")[0], log)

    def test_broken_test_file_rejected_end_to_end(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            def resp(prompt, n):
                if "Write the test file tests/test_util.py" in prompt:
                    return "=== FILE: tests/test_util.py ===\n```\ndef invalid_test(:\n    pass\n```\n=== END ==="
                return responder()(prompt, n)
            f = fleet.Fleet(root, provider=providers.FakeProvider(resp), max_attempts=1)
            f.enqueue("specs"); f.start(); f.thread.join(60)
            f.enqueue("tests"); f.start(); f.thread.join(60)
            j = f.job("test:core/util.py")
            self.assertEqual(j["status"], "NEEDS_HUMAN"); self.assertIn("syntax error", j["log"])
            f.close()


class F7Parser(unittest.TestCase):
    def test_strict_grammar(self):
        good = "Here you go:\n=== FILE: a.py ===\n```python\nx = 1\n```\n=== END ===\nHope that helps."
        self.assertEqual(fleet.extract_file(good, "a.py"), "x = 1\n")
        bad = {
            "two files": "=== FILE: a.py ===\n```\nx\n```\n=== END ===\n=== FILE: b.py ===\n```\ny",
            "truncated": "=== FILE: a.py ===\n```\nx = 1\n",
            "unclosed fence": "```python\nx = 1\n",
            "code after END": "=== FILE: a.py ===\n```\nx\n```\n=== END ===\n```\nmore\n```",
            "two fences": "```\na\n```\ntext\n```\nb\n```",
        }
        for name, text in bad.items():
            with self.assertRaises(ValueError, msg=name):
                fleet.extract_file(text, "a.py")


class F8LimitsAndContext(unittest.TestCase):
    def test_context_too_large_spends_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            root = fresh(t)
            prov = providers.FakeProvider(responder())
            f = fleet.Fleet(root, provider=prov)
            old = fleet.MAX_CONTEXT
            fleet.MAX_CONTEXT = 500
            try:
                f.enqueue("specs"); f.start(); f.thread.join(60)
            finally:
                fleet.MAX_CONTEXT = old
            self.assertEqual(prov.calls, [])
            j = f.job("spec:core/util.py")
            self.assertEqual(j["status"], "NEEDS_HUMAN"); self.assertIn("Nothing was sent", j["log"])
            f.close()

    def test_bounded_log(self):
        rc, out = fleet._exec([sys.executable, "-c", "print('x' * 500000)"], tempfile.gettempdir(), dict(os.environ), 30, keep=1000)
        self.assertEqual(rc, 0); self.assertLessEqual(len(out), 1000)


if __name__ == "__main__":
    unittest.main()
