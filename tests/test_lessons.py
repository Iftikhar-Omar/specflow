# File: test_lessons.py
# Directory: specflow-reference/tests/
"""Scoped lessons (selection, budget, reject patterns) and the arbiter (verdicts, guards, an end-to-end fix)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import arbiter, fleet, lessons, plan as planlib, providers
from tests.test_workflows import PLAN, TESTS, SOURCES, SPEC_BODY, make_repo, git, responder

RUST_TESTS = """---
applies: kind=test; lang=rust; paths=crates/**
reject:
  - GlobalAlloc|unsafe impl => The workspace forbids unsafe.
  - use (ids|ledger)::[a-z_]+:: => Import from the crate root.
---
- Call trait methods through the trait name.
"""
MONEY = """---
applies: paths=packages/money/**,crates/money/**
---
- Lakh-crore grouping: 12345678.90 is 1,23,45,678.90.
"""


class LessonModuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name) / "lessons"; d.mkdir()
        (d / "rust-tests.md").write_text(RUST_TESTS); (d / "money.md").write_text(MONEY)
        (d / "_proposed.md").write_text("- an unreviewed idea\n"); (d / "README.md").write_text("how to use")
        self.all = lessons.load(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_reviewed_lessons_load_and_scope_selects(self):
        self.assertEqual(sorted(l.name for l in self.all), ["money", "rust-tests"])
        pick = lambda kind, path: sorted(l.name for l in lessons.select(self.all, kind, path))
        self.assertEqual(pick("test", "crates/ids/tests/ids_kind.rs"), ["rust-tests"])
        self.assertEqual(pick("code", "crates/ids/src/kind.rs"), [])                  # wrong kind
        self.assertEqual(pick("test", "apps/hub/tests/x.test.ts"), [])                # wrong language and path
        self.assertEqual(pick("spec", "packages/money/src/paisa.ts"), ["money"])      # path-only lesson
        self.assertEqual(pick("describe", "crates/money/src/paisa.rs"), ["money"])    # aliases: describe is a spec
        self.assertEqual(pick("chartest", "crates/ids/tests/a.rs"), ["rust-tests"])   # chartest is a test

    def test_render_has_only_matching_text_and_respects_the_budget(self):
        text = lessons.render(lessons.select(self.all, "test", "crates/ids/tests/a.rs"))
        self.assertIn("Call trait methods through the trait name", text)
        self.assertNotIn("Lakh-crore", text)
        self.assertEqual(lessons.render([]), "")
        many = [lessons.Lesson(f"l{i}", [], [], [], [], "- " + "x" * 400) for i in range(30)]
        self.assertLessEqual(len(lessons.render(many, budget=1000)), 1200)

    def test_reject_patterns_name_the_lesson_and_the_line(self):
        bad = "fn a() {}\nunsafe impl GlobalAlloc for X {}\nuse ids::typed::OrderId;\n"
        found = lessons.violations(self.all, "test", "crates/ids/tests/a.rs", bad)
        self.assertEqual(len(found), 2)
        self.assertIn("rust-tests", found[0]); self.assertIn("line 2", found[0]); self.assertIn("line 3", found[1])
        self.assertEqual(lessons.violations(self.all, "code", "crates/ids/src/a.rs", bad), [])   # not a test: not enforced
        self.assertEqual(lessons.violations(self.all, "test", "crates/ids/tests/a.rs", "use ids::OrderId;\n"), [])

    def test_broken_patterns_and_files_never_block_work(self):
        lz = lessons.parse("x", "---\napplies: kind=test\nreject:\n  - ([unclosed => nope\n---\n- body\n")
        self.assertEqual(lz.rejects, []); self.assertEqual(lz.body, "- body")
        self.assertIsNone(lessons.parse("y", "---\nnever closed\n"))
        self.assertEqual(lessons.load(Path(self.tmp.name) / "missing"), [])


class ArbiterHelperTests(unittest.TestCase):
    def test_failure_detection(self):
        self.assertTrue(arbiter.looks_like_test_failure("test result: FAILED. 3 passed; 1 failed"))
        self.assertTrue(arbiter.looks_like_test_failure("error[E0308]: mismatched\n   --> crates/ids/tests/ids_kind.rs:9:1"))
        self.assertFalse(arbiter.looks_like_test_failure("error[E0308]: mismatched\n   --> crates/ids/src/kind.rs:9:1"))
        self.assertFalse(arbiter.looks_like_test_failure("Reply rejected: no file"))

    def test_verdict_parsing_is_strict(self):
        ok = arbiter.parse_verdict('Sure.\n{"verdict": "TEST", "reasons": ["R3 says 45"], "lesson": "count bytes"}\n```x```')
        self.assertEqual(ok, {"verdict": "test", "reasons": ["R3 says 45"], "lesson": "count bytes"})
        self.assertEqual(arbiter.parse_verdict('{"verdict": "maybe"}'), {})
        self.assertEqual(arbiter.parse_verdict("no json here"), {})
        self.assertEqual(arbiter.parse_verdict('{"verdict": "code", "reasons": "oops"}')["reasons"], ["oops"])   # a bare string is one reason

    def test_a_correction_may_not_quietly_drop_the_suite(self):
        old = "".join(f"#[test]\nfn t{i}() {{ assert!(true); }}\n" for i in range(10))
        self.assertTrue(arbiter.keeps_enough_tests(old, old.replace("true", "false", 2)))
        self.assertFalse(arbiter.keeps_enough_tests(old, old[: len(old) // 2]))
        self.assertFalse(arbiter.keeps_enough_tests(old, "fn main() {}\n" * 40))


class FleetLessonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)
        planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        self.saved = dict(TESTS)

    def tearDown(self):
        TESTS.clear(); TESTS.update(self.saved)
        if hasattr(self, "f"):
            self.f.close()
        self.tmp.cleanup()

    def commit(self, msg="setup"):
        git(self.root, "add", "-A"); git(self.root, "commit", "-m", msg)

    def fleet(self, resp):
        self.prov = providers.FakeProvider(resp)
        self.f = fleet.Fleet(self.root, provider=self.prov, llm_workers=4)
        return self.f

    def run_phase(self, phase):
        self.f.enqueue(phase); self.f.start(); self.f.thread.join(90)
        self.assertFalse(self.f.thread.is_alive())

    def test_matching_lessons_reach_the_prompt_and_a_repeat_is_refused(self):
        d = self.root / "lessons"; d.mkdir()
        (d / "py-code.md").write_text("---\napplies: kind=code; lang=python; paths=core/**\nreject:\n  - sneaky_import => Do not import sneaky.\n---\n- Keep functions pure.\n")
        (d / "ts-only.md").write_text("---\napplies: lang=ts\n---\n- TS ONLY LESSON\n")
        self.commit()
        bad = {"core/util.py": "import sneaky_import\ndef add(a, b):\n    return a + b\n"}
        f = self.fleet(responder(bad_code=bad))
        self.run_phase("specs"); self.run_phase("tests"); f.approve(True); self.run_phase("code")
        code_prompts = [p for p in self.prov.calls if p.startswith("TASK: Implement") and "TARGET FILE: core/util.py" in p]
        self.assertTrue(code_prompts)
        self.assertTrue(all("Keep functions pure" in p for p in code_prompts))
        self.assertFalse(any("TS ONLY LESSON" in p for p in self.prov.calls))
        j = f.job("code:core/util.py")
        self.assertEqual(j["status"], "NEEDS_HUMAN")
        self.assertIn("known mistake from lessons/", j["log"]); self.assertIn("Do not import sneaky", j["log"])
        self.assertIn("import sneaky_import", f.last_attempt("code:core/util.py"))          # the failed attempt is kept
        spec_prompts = [p for p in self.prov.calls if p.startswith("TASK: Write the complete")]
        self.assertFalse(any("Keep functions pure" in p for p in spec_prompts))      # a code lesson never reaches spec jobs

    def test_arbiter_corrects_a_wrong_test_and_the_code_then_passes(self):
        (self.root / "specflow.project.json").write_text(json.dumps({"arbiter_after": 2}))
        self.commit()
        TESTS["tests/test_util.py"] = TESTS["tests/test_util.py"].replace("5)", "6)")      # the test is wrong: 2 + 3 is 5
        base = responder()
        def resp(prompt, n):
            if prompt.startswith("You are the ARBITER"):
                good = self.saved["tests/test_util.py"]
                return ('{"verdict": "test", "reasons": ["R1: add(2, 3) is 5, not 6"], "lesson": "check expected arithmetic"}\n'
                        f"=== FILE: tests/test_util.py ===\n```python\n{good}```\n=== END ===\n")
            return base(prompt, n)
        f = self.fleet(resp)
        self.run_phase("specs"); self.run_phase("tests"); f.approve(True); self.run_phase("code")
        self.assertEqual(f.job("code:core/util.py")["status"], "INTEGRATED")
        self.assertEqual(f.job("code:app/service.py")["status"], "INTEGRATED")
        self.assertTrue(f.approved())                                                 # re-approved after the correction
        devlog = (f.integ / "DEVLOG.md").read_text()
        self.assertIn("ARBITER says test", devlog); self.assertIn("ARBITER corrected test", devlog)
        self.assertIn("LESSON? check expected arithmetic", devlog)
        self.assertEqual((f.integ / "tests/test_util.py").read_text().count("6)"), 0)

    def test_arbiter_stops_early_when_the_spec_itself_is_wrong(self):
        (self.root / "specflow.project.json").write_text(json.dumps({"arbiter_after": 2}))
        self.commit()
        TESTS["tests/test_util.py"] = TESTS["tests/test_util.py"].replace("5)", "6)")
        base = responder()
        def resp(prompt, n):
            if prompt.startswith("You are the ARBITER"):
                return '{"verdict": "spec", "reasons": ["the spec contradicts itself"], "lesson": ""}'
            return base(prompt, n)
        f = self.fleet(resp)
        self.run_phase("specs"); self.run_phase("tests"); f.approve(True); self.run_phase("code")
        j = f.job("code:core/util.py")
        self.assertEqual(j["status"], "NEEDS_HUMAN"); self.assertEqual(j["attempts"], 2)   # stopped, not five attempts
        self.assertIn("the spec itself looks wrong", j["log"])

    def test_a_spec_written_by_the_lead_replaces_the_spec_job(self):
        self.commit()
        f = self.fleet(responder())
        good = "# Spec: `core/util.py`\n" + SPEC_BODY
        with self.assertRaises(ValueError):
            f.accept_lead_spec("core/util.py", "# Spec\nnot a spec")                      # the checker still applies
        with self.assertRaises(ValueError):
            f.accept_lead_spec("core/missing.py", good)                                 # only files of the plan
        self.assertEqual(f.accept_lead_spec("core/util.py", good), {"integrated": "spec:core/util.py"})
        self.assertEqual(f.job("spec:core/util.py")["status"], "INTEGRATED")
        self.assertEqual(f.job("spec:core/util.py")["agent"], "")                       # integrate clears the live agent label
        spec_rel = next(x for x in f.plan()["files"] if x["path"] == "core/util.py")["spec"]
        self.assertIn("Spec: `core/util.py`", (f.integ / spec_rel).read_text())
        f.enqueue("specs"); f.start(); f.thread.join(60)                                  # only the other file needs a model
        self.assertEqual(sum(p.startswith("TASK: Write the complete") for p in self.prov.calls), 1)
        self.assertEqual(f.job("spec:app/service.py")["status"], "INTEGRATED")

    def test_spec_parallel_removes_the_wait_between_specs(self):
        (self.root / "specflow.project.json").write_text(json.dumps({"spec_parallel": True}))
        self.commit()
        f = self.fleet(responder())
        f.enqueue("specs")
        deps = [json.loads(f.job(f"spec:{x['path']}")["deps"]) for x in f.plan()["files"] if not x["existing"]]
        self.assertTrue(deps and all(d == [] for d in deps))
        self.assertTrue(any(x["depends_on"] for x in f.plan()["files"]))   # the plan itself still has the dependency

    def test_compiler_errors_pull_in_the_real_api_of_the_type(self):
        lz = lessons.parse("api", "---\napplies: lang=rust\n---\n- `impl Paisa`: fn new(value: i64) -> Paisa; fn value(self) -> i64\n- `enum Currency` variants: Bdt\n")
        log = "error[E0599]: no method named `get` found for struct `Paisa` in the current scope\n" \
              "error[E0599]: no variant or associated item named `Taka` found for enum `Currency` in the current scope\n" \
              "error[E0599]: no method named `x` found for reference `&domain::Order` in the current scope\n"
        out = lessons.api_hints([lz], log)
        self.assertIn("fn value(self) -> i64", out)
        self.assertIn("variants: Bdt", out)
        self.assertEqual(lessons.api_hints([lz], "all good"), "")

    def test_every_compiler_error_is_listed_once(self):
        log = "error[E0599]: no method named `get` found for struct `Paisa`\n  --> src/a.rs:10:5\n   |\nerror[E0599]: no method named `get` found for struct `Paisa`\n  --> src/a.rs:10:5\nerror: could not compile `x` due to 2 previous errors\nerror[E0308]: mismatched types\n  --> src/b.rs:3:1\n"
        out = lessons.compact_errors(log)
        self.assertEqual(out.count("src/a.rs:10:5"), 1)
        self.assertIn("src/b.rs:3:1: mismatched types [E0308]", out)
        self.assertNotIn("could not compile", out)
        self.assertEqual(lessons.compact_errors("ok"), "")

    def test_fix_rules_rewrite_mechanical_mistakes_but_not_comments(self):
        lz = lessons.parse("fixes", "---\napplies: lang=rust\nfix:\n  - \\b(amount|price)\\.get\\(\\) => \\1.value()\n---\n- body\n")
        text, n = lessons.autofix([lz], "code", "a.rs", "let a = x.amount.get();\n// price.get() stays\nlet b = y.price.get();")
        self.assertEqual(n, 2)
        self.assertEqual(text, "let a = x.amount.value();\n// price.get() stays\nlet b = y.price.value();")
        self.assertEqual(lessons.autofix([lz], "code", "a.py", "x.amount.get()")[1], 0)   # lang scope still applies


if __name__ == "__main__":
    unittest.main()
