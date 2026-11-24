# File: test_perf.py
# Directory: specflow-reference/tests/
"""Performance rules in specs, efficiency scanner, resource gate, budget in context."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fleet, perfscan, plan as planlib, providers, resources
from tests.test_workflows import PLAN, make_repo, git, responder
from tests.test_routing import good_spec


class SpecPerfRules(unittest.TestCase):
    def test_each_performance_rule(self):
        g = good_spec()
        self.assertEqual(planlib.spec_problems(g), [])
        cases = {
            "Performance must state complexity": g.replace("O(1) time and memory for any int up to 2**63", "very fast and efficient"),
            "Hot path must be 'yes' or 'no'": g.replace("- Hot path: no", "- Hot path: maybe"),
            "add '- Concurrency:'": g.replace("- Concurrency:", "- Threads:"),
            "add '- Memory:'": g.replace("- Memory: constant", "- Ram: constant"),
            "measurable '- P1": g.replace("- P1: fn_one finishes in at most 1 ms for any input", "- Note: fine"),
            "must contain a number": g.replace("at most 1 ms for any input", "as quickly as possible"),
            "P1 is not covered": g.replace("Covers: R1, P1", "Covers: R1"),
            "missing '- Performance:'": g.replace("- Performance: O(1) time and memory for any int up to 2**63\n", ""),
        }
        for frag, text in cases.items():
            self.assertTrue(any(frag in p for p in planlib.spec_problems(text)), (frag, planlib.spec_problems(text)))

    def test_hot_path_database_and_web_rules(self):
        g = good_spec().replace("- Hot path: no", "- Hot path: yes").replace("Covers: R1, P1", "Covers: R1")
        self.assertTrue(any("hot path, so Covers must include a P-id" in p for p in planlib.spec_problems(g)))
        db = good_spec().replace("- Side effects: none", "- Side effects: reads the users table in the database")
        self.assertTrue(any("add '- Queries:'" in p for p in planlib.spec_problems(db)))
        self.assertEqual(planlib.spec_problems(db.replace("- Hot path:", "- Queries: 1 per call, indexed by id, no N+1\n- Hot path:")), [])
        web = good_spec().replace("# Spec: `a.rs`", "# Spec: `web/page.js`")
        self.assertTrue(any("'- Payload:'" in p for p in planlib.spec_problems(web)))
        self.assertEqual(planlib.spec_problems(web.replace("- Memory:", "- Payload: 3 KB, rendered in browser, cached 1 day\n- Memory:")), [])

    def test_exemption_and_old_formats(self):
        g = good_spec()
        ex = g.replace(g[g.index("- Concurrency:"):g.index("## Acceptance")], "Not performance-sensitive: constants only.\n\n")
        self.assertEqual(planlib.spec_problems(ex.replace(", P1", "")), [])
        v2 = g.replace(planlib.SPEC_FORMAT_MARK, planlib.SPEC_FORMAT_V2)
        v2 = "\n".join(ln for ln in v2.splitlines() if not ln.startswith(("- Performance:", "- Hot path:", "- Concurrency", "- Memory", "- P1")))
        self.assertEqual(planlib.spec_problems(v2.replace(", P1", "")), [])

    def test_digest_and_budget_in_skeleton_and_state(self):
        self.assertIn("Performance: O(1)", planlib.interface_digest(good_spec()))
        p = planlib.validate(json.loads(json.dumps(PLAN)), Path(tempfile.mkdtemp()))
        self.assertEqual(p["project"]["performance"]["concurrent_users"], 50)
        sk = planlib.spec_skeleton(p["files"][0], p)
        self.assertIn("Performance budget:", sk); self.assertIn("8 cores", sk)
        self.assertIn("Performance budget", planlib.render_state(p))
        custom = json.loads(json.dumps(PLAN)); custom["project"]["performance"] = {"concurrent_users": 5000}
        self.assertIn("5000", planlib.perf_line(planlib.validate(custom, Path(tempfile.mkdtemp()))))


class ScannerTests(unittest.TestCase):
    def test_flags(self):
        py = "import time\nfor u in users:\n    cur.execute('select * from t where id=?', (u,))\n    time.sleep(1)\ndata = f.readlines()\n"
        f = " | ".join(perfscan.scan("svc.py", py))
        for frag in ("database call inside a loop", "SELECT *", "sleep blocks", "whole file"):
            self.assertIn(frag, f)
        js = "for (const u of us) {\n  const r = await fetch(u);\n}\nconst ok = await fetch('/x');\n"
        out = perfscan.scan("a.js", js)
        self.assertTrue(any("network call inside a loop" in x for x in out)); self.assertTrue(all("line 4" not in x for x in out))
        rs = "fn f() {\n    for id in ids {\n        let r = sqlx::query(\"x\");\n    }\n    let (tx, rx) = tokio::sync::mpsc::unbounded_channel();\n}\n" + "x.clone();\n" * 16
        out = perfscan.scan("a.rs", rs)
        self.assertTrue(any("inside a loop" in x for x in out)); self.assertTrue(any("unbounded queue" in x for x in out))
        self.assertTrue(any("clone()" in x for x in out))

    def test_clean_code_and_other_files_are_quiet(self):
        self.assertEqual(perfscan.scan("ok.py", "rows = cur.execute('select id, name from t').fetchall()\nfor r in rows:\n    print(r)\n"), [])
        self.assertEqual(perfscan.scan("style.css", "a { color: red }"), [])
        self.assertEqual(perfscan.scan("t.py", "for x in y:\n    pass\n# cur.execute(1)\n"), [])


class GateTests(unittest.TestCase):
    def test_slots_follow_free_memory(self):
        mem = {"avail": 10_000}
        g = resources.Gate(8, per_job_mb=1000, reserve_mb=1000, meminfo=lambda: (16_000, mem["avail"]))
        self.assertEqual(g.allowed(), 8)
        mem["avail"] = 3_500; self.assertEqual(g.allowed(), 2)
        mem["avail"] = 100; self.assertEqual(g.allowed(), 0)          # waits: not enough memory for one check
        g.override = True; self.assertEqual(g.allowed(), 1)             # founder chose to run anyway
        g.override = False
        self.assertEqual(resources.Gate(4, meminfo=lambda: (None, None)).allowed(), 4)

    def test_gate_blocks_then_releases(self):
        mem = {"avail": 2_500}
        g = resources.Gate(8, per_job_mb=1000, reserve_mb=1000, meminfo=lambda: (16_000, mem["avail"]))
        order = []
        def worker(n):
            with g:
                order.append(("in", n)); time.sleep(0.4); order.append(("out", n))
        ts = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        t0 = time.time(); [t.start() for t in ts]; time.sleep(0.15)
        self.assertEqual(g.running, 1)                                 # only one fits in memory
        mem["avail"] = 9_000                                           # memory frees; second one proceeds
        [t.join(10) for t in ts]
        self.assertEqual(g.running, 0)
        self.assertLess(time.time() - t0, 5)

    def test_cancel_unblocks(self):
        ev = threading.Event()
        g = resources.Gate(1, meminfo=lambda: (1000, 0), cancel=ev)
        g.running = 5
        threading.Timer(0.3, ev.set).start()
        with g:
            pass
        self.assertEqual(g.snapshot()["max"], 1)


class FleetPerfTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)
        planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        git(self.root, "add", "-A"); git(self.root, "commit", "-m", "plan")

    def tearDown(self):
        self.f.close(); self.tmp.cleanup()

    def test_budget_in_prompts_flags_surface_and_env(self):
        slow = {"core/util.py": "def add(a, b):\n    if a == 'never':\n        for i in range(1):\n            cur.execute('select * from t')\n    return a + b\n"}
        prov = providers.FakeProvider(responder(bad_code=slow))
        self.f = fleet.Fleet(self.root, provider=prov, llm_workers=4)
        for ph in ("specs", "tests", "code"):
            if ph == "code":
                self.f.approve(True)
            self.f.enqueue(ph); self.f.start(); self.f.thread.join(90)
        snap = self.f.snapshot()
        self.assertIn("database call inside a loop", " ".join(snap["efficiency"]["code:core/util.py"]))
        j = self.f.job("code:core/util.py")
        self.assertEqual(j["status"], "INTEGRATED"); self.assertIn("Efficiency notes", j["log"])
        self.assertNotIn("code:app/service.py", snap["efficiency"])
        self.assertTrue(all("PERFORMANCE BUDGET:" in p for p in prov.calls))
        tp = next(p for p in prov.calls if p.startswith("TASK: Write the test file"))
        self.assertIn("scaling test", tp)
        cp = next(p for p in prov.calls if p.startswith("TASK: Implement"))
        self.assertIn("no database or network calls inside loops", cp)
        self.assertGreaterEqual(snap["resources"]["allowed_now"], 1)
        self.assertNotIn("CARGO_BUILD_JOBS", self.f._env())
        (self.f.integ / "Cargo.toml").write_text("[package]\n"); self.f.rust = True
        self.assertEqual(self.f._env()["CARGO_BUILD_JOBS"], str(__import__("os").cpu_count() or 2))


if __name__ == "__main__":
    unittest.main()
