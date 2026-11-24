# File: test_architecture.py
# Directory: specflow-reference/tests/
"""Architecture templates, the copy/paste architecture brief, and founder-approved custom checks."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import architecture as archlib, cockpit, fleet, plan as planlib, providers, studio
from tests.test_workflows import PLAN, make_repo, git, responder

BRIEF = {
    "name": "Blog Engine", "summary": "A static blog built in CI and hosted on Cloudflare Pages, with an offline post script.",
    "components": [{"name": "post-admin", "responsibility": "create and publish posts", "tech": "Python 3.12", "runs_on": "cli"},
                   {"name": "site", "responsibility": "pages", "tech": "Eleventy 3", "runs_on": "build"},
                   {"name": "search", "responsibility": "client search", "tech": "vanilla JS", "runs_on": "browser"}],
    "languages": ["python", "javascript"], "data": "Markdown files with YAML front matter", "hosting": "Cloudflare Pages free tier",
    "build_and_ci": ["GitHub Actions builds on push", "deploy to Cloudflare Pages"],
    "module_boundaries": ["admin -> content only"], "testing": "unittest for the script", "constraints": ["free tier only"],
    "performance": {"concurrent_users": 20000, "latency_p95_ms": 80}, "non_goals": ["comments"],
    "open_questions": ["custom domain?"],
    "proposed_checks": [{"name": "site-build", "argv": ["python3", "-c", "print('built')"], "why": "builds the site"},
                        {"name": "lint-one", "argv": ["python3", "-m", "py_compile", "{test}"]}],
}


class Templates(unittest.TestCase):
    def test_default_and_static_templates(self):
        self.assertEqual(archlib.DEFAULT, "rust-modular-monolith")
        d = archlib.resolve(None)
        self.assertEqual(d["stack"]["database"], "turso"); self.assertIn("loose-boundary MVC", " ".join(d["rules"]))
        s = archlib.resolve({"template": "static-site-cicd"})
        self.assertIn("No runtime server", " ".join(s["rules"]))
        root = Path(tempfile.mkdtemp())
        p = json.loads(json.dumps(PLAN)); p["project"]["stack"] = {}
        p["project"]["architecture"] = {"template": "static-site-cicd"}
        v = planlib.validate(p, root)
        self.assertIn("static", v["project"]["stack"]["frontend"])            # no htmx/spa restriction
        self.assertEqual(v["project"]["performance"]["concurrent_users"], 10000)
        bp = planlib.blueprint_prompt({"title": "t"}, {}, {"template": "static-site-cicd"}, root=root)
        self.assertIn("Post management script", bp); self.assertNotIn("Cargo workspace crate", bp)
        bd = planlib.blueprint_prompt({"title": "t"}, {}, {"template": archlib.DEFAULT}, "spa-js", root=root)
        self.assertIn("Cargo workspace crate", bd); self.assertIn('"frontend": "spa-js"', bd)

    def test_export_prompt(self):
        pr = archlib.export_prompt("a blog")
        for frag in ("ARCHITECTURE WE AGREED ON", "proposed_checks", "runs_on", "{test}", "a blog", "open_questions"):
            self.assertIn(frag, pr)


class Brief(unittest.TestCase):
    def test_validate_and_reject(self):
        b = archlib.validate_brief(json.loads(json.dumps(BRIEF)))
        self.assertEqual(b["name"], "blog-engine")
        self.assertTrue(b["proposed_checks"][1]["per_file"])
        t = archlib.from_brief(b)
        self.assertIn("Cloudflare", " ".join(t["rules"])); self.assertEqual(t["stack"]["frontend"], "vanilla JS")
        for mutate, frag in ((lambda x: x["proposed_checks"].append({"name": "evil", "argv": ["sh", "-c", "rm -rf / && x"]}), "shell"),
                             (lambda x: x["components"].append({"name": "x", "runs_on": "moon"}), "runs_on"),
                             (lambda x: x.update(extra=1), "unknown keys"),
                             (lambda x: x["proposed_checks"].append({"name": "python-test", "argv": ["x"]}), "new lowercase name")):
            x = json.loads(json.dumps(BRIEF)); mutate(x)
            with self.assertRaises(ValueError) as cm:
                archlib.validate_brief(x)
            self.assertIn(frag, str(cm.exception))

    def test_custom_checks_need_approval(self):
        root = Path(tempfile.mkdtemp())
        p = json.loads(json.dumps(PLAN)); p["files"][0]["check"] = "lint-one"
        with self.assertRaises(ValueError) as cm:
            planlib.validate(p, root)
        self.assertIn("approve custom checks first", str(cm.exception))
        archlib.approve_checks(root, archlib.validate_brief(json.loads(json.dumps(BRIEF)))["proposed_checks"])
        planlib.validate(p, root)
        self.assertEqual(planlib.checks_for(root)["lint-one"]("tests/t.py"), ["python3", "-m", "py_compile", "tests/t.py"])
        self.assertIn("site-build", planlib.suite_for(root)); self.assertNotIn("lint-one", planlib.suite_for(root))
        with self.assertRaises(ValueError):
            studio.safe_path(root, "specflow.checks.json")              # models cannot write the approved list


class CockpitFlow(unittest.TestCase):
    def test_paste_architecture_approve_checks_and_plan(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_repo(t)
            d = studio.Desk(root, reserve_bytes=0)
            try:
                c = cockpit.get(d)
                c.w1_idea("a blog for my agro company with posts i write offline and publish for free")
                c.w1_reply(json.dumps({"title": "Agro blog", "problem": "p", "outcome": "o", "user_journey": [],
                                       "business_rules": [], "edge_cases": [], "ui_expectations": [], "questions": []}))
                self.assertIn("Agro blog", c.arch_prompt()["prompt"])
                r = c.arch_set(pasted="Sure!\n```json\n" + json.dumps(BRIEF) + "\n```")
                self.assertEqual([x["name"] for x in r["proposed_checks"]], ["site-build", "lint-one"])
                out = c.approve_checks(["site-build"])
                self.assertEqual(out["approved"], ["site-build"])
                self.assertIn("site-build", archlib.load_checks(c.fleet.integ))
                self.assertNotIn("lint-one", archlib.load_checks(c.fleet.integ))
                st = c.w1_answers({}, "")
                self.assertIn("Custom: blog-engine", st["prompt"]); self.assertIn("site-build", st["prompt"])
                plan = json.loads(json.dumps(PLAN)); plan["project"]["stack"] = {}
                plan["project"]["architecture"] = c.w1()["architecture"]
                st = c.w1_reply(json.dumps(plan))
                self.assertEqual(st["stage"], "review", st.get("errors"))
                c.w1_materialize()
                self.assertIn("Custom: blog-engine", c.board()["architecture"])
                state = (c.fleet.integ / "STATE.md").read_text()
                self.assertIn("80 ms", state)
            finally:
                d.close()

    def test_template_switch(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_repo(t)
            d = studio.Desk(root, reserve_bytes=0)
            try:
                c = cockpit.get(d)
                self.assertEqual(c.arch_set("static-site-cicd")["stack"]["backend"], "static site generator (build step only)")
                self.assertTrue(any(x["id"] == archlib.DEFAULT for x in c.arch_templates()))
                with self.assertRaises(ValueError):
                    c.arch_set("nonsense")
            finally:
                d.close()


if __name__ == "__main__":
    unittest.main()
