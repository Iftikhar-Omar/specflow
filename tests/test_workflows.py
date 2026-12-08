# File: test_workflows.py
# Directory: specflow-reference/tests/
"""End-to-end tests for the three workflows using a deterministic fake AI (no network)."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adopt, cockpit, codedna, doctor, fleet, plan as planlib, providers, studio

GOOD = {"Requirements": "- R1: the file does its one job correctly",
        "Data Shapes": "No custom types.",
        "Public Interface": "### `fn_one`\n- Signature: `def fn_one(x: int) -> int`\n- Purpose: example\n- Inputs: any int\n"
                            "- Returns: an int\n- Errors: none\n- Side effects: none\n"
                            "- Performance: O(1) time and memory for any int up to 2**63\n- Hot path: no\n- Covers: R1, P1\n\n"
                            "| input | expected output |\n| --- | --- |\n| 1 | 1 |\n| 0 | 0 |\n| -1 | -1 |",
        "Performance & Resources": "- Concurrency: single-threaded; the work is one constant-time step, so parallelism would cost more than it saves\n"
                                   "- Memory: constant, under 1 MB\n- P1: fn_one finishes in at most 1 ms for any input",
        "Private Helpers": "None.", "Module Links": "Uses nothing beyond what is listed above.",
        "Dependencies & Side Effects": "Standard library only.",
        "Acceptance Examples": "Calling fn_one(1) returns 1 (R1)."}
SPEC_BODY = "".join(f"\n## {s}\n\n{GOOD.get(s, 'Filled in with concrete content for this section of the file.')}\n"
                    for s in planlib.SPEC_SECTIONS if s != "Metadata & Governance")
SPEC_BODY = "\n## Metadata & Governance\n\nFile facts.\n" + SPEC_BODY.replace("", "", 0)
SPEC_BODY = planlib.SPEC_FORMAT_MARK + "\n" + SPEC_BODY
SOURCES = {
    "core/util.py": "def add(a, b):\n    return a + b\n",
    "app/service.py": "from core.util import add\n\ndef total(xs):\n    out = 0\n    for x in xs:\n        out = add(out, x)\n    return out\n",
}
TESTS = {
    "tests/test_util.py": "import unittest\nfrom core.util import add\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n",
    "tests/test_service.py": "import unittest\nfrom app.service import total\nclass T(unittest.TestCase):\n    def test_total(self):\n        self.assertEqual(total([1, 2, 3]), 6)\n",
}


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@i", "-c", "commit.gpgsign=false", *a],
                          cwd=root, capture_output=True, text=True, check=True).stdout


def make_repo(tmp):
    root = Path(tmp) / "proj"
    doctor.init_project(root)
    return root


PLAN = {
    "project": {"name": "demo", "summary": "adds numbers", "stack": {"backend": "rust", "database": "turso", "frontend": "htmx+js"}},
    "modules": [{"id": "core", "title": "Core", "summary": "math", "path": "core", "depends_on": []},
                {"id": "app", "title": "App", "summary": "service", "path": "app", "depends_on": ["core"]}],
    "files": [{"path": "core/util.py", "module": "core", "purpose": "adds", "test": "tests/test_util.py", "check": "python-test"},
              {"path": "app/service.py", "module": "app", "purpose": "totals", "test": "tests/test_service.py",
               "check": "python-test", "depends_on": ["core/util.py"]}],
    "products": [{"id": "core-lite", "title": "Core only", "modules": ["core"]}, {"id": "full", "modules": ["app"]}],
    "adrs": [{"id": "0001", "title": "Use unittest", "context": "c", "decision": "d", "consequences": "e"}],
}


def responder(bad_code=None):
    def r(prompt, n):
        out = re.search(r"=== FILE: (.+?) ===", prompt).group(1)
        task = prompt.split("\n", 1)[0]
        if out.endswith(".spec.md"):
            target = re.search(r"TARGET FILE: (\S+)", prompt).group(1)
            body = f"# Spec: `{target}`\n" + SPEC_BODY
        elif out in TESTS:
            body = TESTS[out]
        else:
            body = (bad_code or {}).get(out, SOURCES.get(out, ""))
        return f"Sure.\n=== FILE: {out} ===\n```python\n{body}```\n=== END ===\n"
    return r


class CodeDnaTests(unittest.TestCase):
    def test_header_idempotent_and_shebang(self):
        t = "#!/usr/bin/env python3\nimport os\n\ndef run():\n    pass\nclass Box: pass\n"
        a = codedna.apply_header("x.py", t, purpose="does x", spec="Docs/specs/x.py.spec.md", uses=["y.py"])
        self.assertTrue(a.startswith("#!/usr/bin/env python3\n# CodeDNA:"))
        self.assertIn("exports: run, Box", a)
        self.assertEqual(codedna.apply_header("x.py", a, purpose="does x", spec="Docs/specs/x.py.spec.md", uses=["y.py"]), a)
        self.assertEqual(codedna.strip_header(a, "x.py"), t)
        self.assertLessEqual(len(codedna.read_header(a, "x.py").splitlines()), codedna.MAX_LINES)

    def test_rust_and_js_graph(self):
        texts = {"src/lib.rs": "pub mod db;\npub fn go() {}\n", "src/db.rs": "pub struct Pool;\npub fn open() -> Pool { Pool }\n",
                 "src/api.rs": "use crate::db::open;\npub fn handler() {}\n",
                 "web/a.js": "import { b } from './b.js';\nexport function a() {}\n", "web/b.js": "export const b = 1;\n"}
        g = codedna.graph(texts)
        self.assertEqual(g["src/api.rs"], ["src/db.rs"])
        self.assertEqual(g["web/a.js"], ["web/b.js"])
        self.assertIn("src/api.rs", codedna.impacted(g, "src/db.rs"))
        self.assertEqual(codedna.exports("src/db.rs", texts["src/db.rs"]), ["Pool", "open"])


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = make_repo(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_boundaries_cycles_and_names(self):
        bad = json.loads(json.dumps(PLAN))
        bad["modules"][1]["depends_on"] = []          # app may no longer use core
        bad["files"].append({"path": "core/util.py", "module": "core"})
        bad["files"].append({"path": "app/x.py", "module": "app", "check": "magic"})
        with self.assertRaises(ValueError) as cm:
            planlib.validate(bad, self.root)
        msg = str(cm.exception)
        for frag in ("may not use", "listed twice", "check must be one of"):
            self.assertIn(frag, msg)
        cyc = json.loads(json.dumps(PLAN))
        cyc["modules"][0]["depends_on"] = ["app"]
        with self.assertRaises(ValueError) as cm:
            planlib.validate(cyc, self.root)
        self.assertIn("cycle", str(cm.exception))

    def test_materialize_keeps_founder_text(self):
        (self.root / "STATE.md").write_text("# My notes\nKeep me.\n")
        planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        st = (self.root / "STATE.md").read_text()
        self.assertIn("Keep me.", st); self.assertIn("## Modules", st)
        planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        self.assertEqual((self.root / "STATE.md").read_text().count(planlib.BEGIN_MARK), 1)
        spec = (self.root / "Docs/specs/core/util.py.spec.md").read_text()
        self.assertTrue(planlib.spec_problems(spec))
        self.assertTrue((self.root / "Docs/adr/0001-use-unittest.md").exists())
        self.assertIn("- [ ] code: `app/service.py`", (self.root / "STEPS.md").read_text())

    def test_extract_file(self):
        self.assertEqual(fleet.extract_file("=== FILE: a.py ===\n```py\nx = 1\n```\n=== END ===", "a.py"), "x = 1\n")
        self.assertEqual(fleet.extract_file("Here:\n```\ny\n```", "a.py"), "y\n")
        for bad in ("no code", "=== FILE: b.py ===\n```\nx\n```\n=== END ===", "```\na\n```\n```\nb\n```"):
            with self.assertRaises(ValueError):
                fleet.extract_file(bad, "a.py")


class FleetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)
        (self.root / "SECRET_NOTES.txt").write_text("UNRELATED-MARKER-42\n")
        planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        git(self.root, "add", "-A"); git(self.root, "commit", "-m", "plan")

    def tearDown(self):
        if hasattr(self, "f"):
            self.f.close()
        self.tmp.cleanup()

    def fl(self, resp, **kw):
        self.prov = providers.FakeProvider(resp)
        self.f = fleet.Fleet(self.root, provider=self.prov, llm_workers=4, **kw)
        return self.f

    def run_phase(self, phase):
        self.f.enqueue(phase); self.f.start(); self.f.thread.join(60)
        self.assertFalse(self.f.thread.is_alive())

    def status(self):
        return {j["id"]: j["status"] for j in self.f.snapshot()["jobs"]}

    def test_full_greenfield_pipeline(self):
        f = self.fl(responder())
        with self.assertRaises(ValueError):
            f.enqueue("tests")                         # specs must come first
        self.run_phase("specs")
        self.assertTrue(all(v == "INTEGRATED" for v in self.status().values()), self.f.snapshot()["jobs"])
        self.run_phase("tests")
        self.assertTrue(all(v == "INTEGRATED" for v in self.status().values()), [j for j in f.snapshot()["jobs"]])
        with self.assertRaises(ValueError):
            f.enqueue("code")                          # founder approval gate
        f.approve(True)
        self.run_phase("code")
        st = self.status()
        self.assertEqual(st["code:app/service.py"], "INTEGRATED", f.job("code:app/service.py")["log"])
        self.assertFalse((self.root / "core/util.py").exists())        # main untouched until accept
        code_prompts = [p for p in self.prov.calls if p.startswith("TASK: Implement")]
        self.assertTrue(code_prompts)
        for p in self.prov.calls:
            self.assertNotIn("UNRELATED-MARKER-42", p)                  # bounded context
        svc = next(p for p in code_prompts if "TARGET FILE: app/service.py" in p)
        self.assertIn("UPSTREAM CONTRACTS", svc); self.assertIn("core/util.py", svc)
        self.assertEqual(f.snapshot()["state"], "idle")
        r = f.accept_batch()
        self.assertEqual(r["versions"], {"app": 1, "core": 1})
        self.assertIn("# CodeDNA:", (self.root / "core/util.py").read_text())
        self.assertIn("- [x] code: `core/util.py`", (self.root / "STEPS.md").read_text())
        self.assertIn("integrated", (self.root / "DEVLOG.md").read_text())
        # per-feature versioning: change core only, then restore it to v1
        (f.integ / "core/util.py").write_text("def add(a, b):\n    return b + a\n")
        f._commit("tweak core", ["core/util.py"]); f.accept_batch()
        self.assertEqual([v["version"] for v in f.versions() if v["module"] == "core"], [1, 2])
        self.assertEqual([v["version"] for v in f.versions() if v["module"] == "app"], [1])
        f.restore_module("core", 1); f.accept_batch()
        self.assertIn("return a + b", (self.root / "core/util.py").read_text())
        # sister product export: only core module
        out = planlib.package(self.root, "core-lite", Path(self.tmp.name) / "lite")
        self.assertEqual(out["modules"], ["core"])
        self.assertTrue((Path(out["path"]) / "core/util.py").exists())
        self.assertFalse((Path(out["path"]) / "app/service.py").exists())
        self.assertEqual(planlib.product_files(planlib.load(self.root), "full")[1], ["app", "core"])

    def test_tests_that_pass_too_early_are_rejected(self):
        f = self.fl(responder())
        self.run_phase("specs")
        TESTS_SAVE = dict(TESTS)
        try:
            TESTS["tests/test_util.py"] = "import unittest\nclass T(unittest.TestCase):\n    def test_nothing(self):\n        pass\n"
            f.enqueue("tests"); f.start(); f.thread.join(60)
        finally:
            TESTS.clear(); TESTS.update(TESTS_SAVE)
        j = f.job("test:tests/test_util.py" if False else "test:core/util.py")
        self.assertEqual(j["status"], "NEEDS_HUMAN")
        self.assertIn("PASSED before the code exists", j["log"])

    def test_circuit_breaker_and_devlog(self):
        f = self.fl(responder(bad_code={"core/util.py": "def add(a, b):\n    return a - b\n"}))
        self.run_phase("specs"); self.run_phase("tests"); f.approve(True); self.run_phase("code")
        j = f.job("code:core/util.py")
        self.assertEqual(j["status"], "NEEDS_HUMAN"); self.assertEqual(j["attempts"], 5)
        self.assertIn("YOUR PREVIOUS ATTEMPT FAILED", self.prov.calls[-1])
        self.assertEqual(f.job("code:app/service.py")["status"], "QUEUED")         # blocked on its dependency
        self.assertIn("code:core/util.py", next(x for x in f.snapshot()["jobs"] if x["id"] == "code:app/service.py")["waiting_on"])
        self.assertIn("FAILED code `core/util.py`", (f.integ / "DEVLOG.md").read_text())

    def test_manual_copy_paste_mode_and_override(self):
        f = fleet.Fleet(self.root, provider=None)
        self.f = f
        f.enqueue("specs")
        with self.assertRaises(ValueError):
            f.start()
        p = f.manual_prompt("spec:core/util.py")
        self.assertIn("TARGET FILE: core/util.py", p)
        r = f.manual_reply("spec:core/util.py", responder()(p, 1))
        self.assertTrue(r["ok"], r)
        f.manual_prompt("spec:app/service.py")
        r = f.manual_reply("spec:app/service.py", "not a file")
        self.assertFalse(r["ok"]); self.assertEqual(f.job("spec:app/service.py")["status"], "QUEUED")
        f.set_status("spec:app/service.py", "INTEGRATED")
        self.assertEqual(f.job("spec:app/service.py")["status"], "INTEGRATED")

    def test_checkpoint_failure_and_revert(self):
        f = self.fl(responder())
        self.run_phase("specs"); self.run_phase("tests"); f.approve(True); self.run_phase("code")
        good = f.meta("last_good")
        (f.integ / "core/util.py").write_text("def add(a, b):\n    return 0\n")
        f._commit("break it", ["core/util.py"])
        f.run_checkpoint()
        self.assertEqual(f.meta("state"), "checkpoint_failed")
        with self.assertRaises(ValueError):
            f.accept_batch()
        f.revert_to_last_good()
        self.assertEqual(f._git("rev-parse", "HEAD", cwd=f.integ).strip(), good)
        self.assertEqual(f.meta("state"), "idle")

    def test_secrets_never_sent(self):
        planned = json.loads(json.dumps(PLAN))
        f = self.fl(responder())
        sp = f.integ / "Docs/specs/core/util.py.spec.md"
        sp.write_text(sp.read_text() + '\napi_key = "abcdefghijklmnopqrstuvwxyz"\n')
        f._commit("leak", ["Docs/specs/core/util.py.spec.md"])
        self.run_phase("specs")
        j = f.job("spec:core/util.py")
        self.assertEqual(j["status"], "NEEDS_HUMAN"); self.assertIn("secrets", j["log"])
        self.assertFalse(any("TARGET FILE: core/util.py" in p for p in self.prov.calls))


# ---------- multi-file job groups ----------
GROUP_PLAN = {
    "project": {"name": "pay", "summary": "pay rates", "stack": {"backend": "rust", "database": "turso", "frontend": "htmx+js"}},
    "modules": [{"id": "pay", "title": "Pay", "summary": "pay rates", "path": "pay", "depends_on": []}],
    "files": [{"path": "pay/rates.py", "module": "pay", "purpose": "rate table", "test": "tests/test_rates.py",
               "check": "python-test", "group": "rates-change"},
              {"path": "pay/summary.py", "module": "pay", "purpose": "totals from rates", "test": "tests/test_summary.py",
               "check": "python-test", "group": "rates-change", "depends_on": ["pay/rates.py"]},
              {"path": "pay/rates.json", "module": "pay", "purpose": "rate table as data", "check": "none",
               "group": "rates-change"}],
    "products": [{"id": "full", "modules": ["pay"]}],
    "adrs": [],
}
GROUP_SOURCES = {
    "pay/rates.py": "RATES = {\"standard\": 100, \"overtime\": 150}\n\ndef rate(kind):\n    return RATES[kind]\n",
    "pay/summary.py": "from pay.rates import rate\n\ndef total(kind, n):\n    return rate(kind) * n\n",
    "pay/rates.json": "{\"standard\": 100, \"overtime\": 150}\n",
}
GROUP_TESTS = {
    "tests/test_rates.py": ("import json, unittest\nfrom pay.rates import rate, RATES\n"
                            "class T(unittest.TestCase):\n"
                            "    def test_rate(self):\n        self.assertEqual(rate(\"standard\"), 100)\n"
                            "    def test_data_matches(self):\n"
                            "        self.assertEqual(json.load(open(\"pay/rates.json\")), RATES)\n"),
    "tests/test_summary.py": ("import unittest\nfrom pay.summary import total\nclass T(unittest.TestCase):\n"
                              "    def test_total(self):\n        self.assertEqual(total(\"standard\", 3), 300)\n"),
}


def group_responder(prompt, n):
    """Fake AI for group jobs: one === FILE: === block per output file in the prompt's
    OUTPUT FILES list. Falls back to the single-file responder for other prompts."""
    m = re.search(r"OUTPUT FILES \(one === FILE: === block each, in this order\):\n((?:- .+\n)+)", prompt)
    if not m:
        return responder()(prompt, n)
    outs = [ln[2:].strip() for ln in m.group(1).strip().splitlines()]
    blocks = []
    for out in outs:
        if out.endswith(".spec.md"):
            target = out[len("Docs/specs/"):-len(".spec.md")]
            body = f"# Spec: `{target}`\n" + SPEC_BODY
        elif out in GROUP_TESTS:
            body = GROUP_TESTS[out]
        else:
            body = GROUP_SOURCES.get(out, "")
        blocks.append(f"=== FILE: {out} ===\n```\n{body}```\n=== END ===")
    return "Sure.\n" + "\n".join(blocks) + "\n"


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)
        planlib.materialize(self.root, json.loads(json.dumps(GROUP_PLAN)))
        git(self.root, "add", "-A"); git(self.root, "commit", "-m", "plan")

    def tearDown(self):
        if hasattr(self, "f"):
            self.f.close()
        self.tmp.cleanup()

    def fl(self, resp, **kw):
        self.prov = providers.FakeProvider(resp)
        self.f = fleet.Fleet(self.root, provider=self.prov, llm_workers=4, **kw)
        return self.f

    def run_phase(self, phase):
        self.f.enqueue(phase); self.f.start(); self.f.thread.join(60)
        self.assertFalse(self.f.thread.is_alive())

    def status(self):
        return {j["id"]: j["status"] for j in self.f.snapshot()["jobs"]}

    def test_group_happy_path_integrates_as_one_commit(self):
        f = self.fl(group_responder)
        self.run_phase("specs")
        st = self.status()
        self.assertEqual(st, {"group:spec:rates-change": "INTEGRATED"})
        self.run_phase("tests")
        st = self.status()
        self.assertIn("group:test:rates-change", st)
        self.assertEqual(st["group:test:rates-change"], "INTEGRATED")
        f.approve(True)
        self.run_phase("code")
        st = self.status()
        self.assertEqual(st["group:code:rates-change"], "INTEGRATED", f.job("group:code:rates-change")["log"])
        self.assertIn("Whole-project check python-test passed.", f.job("group:code:rates-change")["log"])
        # One commit for the whole group, not one per file.
        head_msg = f._git("log", "-1", "--format=%s", cwd=f.integ).strip()
        self.assertEqual(head_msg, "SpecFlow group code: rates-change (3 files)")
        self.assertIn("return RATES[kind]", (f.integ / "pay/rates.py").read_text())
        self.assertIn("def total", (f.integ / "pay/summary.py").read_text())
        self.assertEqual(json.loads((f.integ / "pay/rates.json").read_text()), {"standard": 100, "overtime": 150})
        self.assertIn("- [x] code: `pay/rates.py`", (f.integ / "STEPS.md").read_text())
        self.assertIn("- [x] code: `pay/summary.py`", (f.integ / "STEPS.md").read_text())
        self.assertIn("- [x] code: `pay/rates.json`", (f.integ / "STEPS.md").read_text())
        r = f.accept_batch()
        self.assertEqual(r["versions"], {"pay": 1})
        self.assertIn("def total", (self.root / "pay/summary.py").read_text())

    def test_stale_preimage_on_one_file_rejects_the_whole_group(self):
        f = self.fl(group_responder)
        self.run_phase("specs"); self.run_phase("tests"); f.approve(True)
        f.enqueue("code")
        jid = "group:code:rates-change"
        prompt = f.manual_prompt(jid)   # records the preimage packet
        self.assertIn("OUTPUT FILES", prompt)
        # Someone else changes one member file on the integration branch meanwhile.
        (f.integ / "pay").mkdir(parents=True, exist_ok=True)
        (f.integ / "pay/rates.py").write_text("RATES = {\"standard\": 999}\n\ndef rate(kind):\n    return RATES[kind]\n")
        f._commit("outside change to rates.py", ["pay/rates.py"])
        r = f.manual_reply(jid, group_responder(prompt, 1))
        self.assertFalse(r["ok"])
        self.assertIn("Stale preimage", r["log"])
        self.assertIn("pay/rates.py", r["log"])
        self.assertEqual(f.job(jid)["status"], "QUEUED")
        # Nothing from the group was integrated: the other members are still absent,
        # and rates.py still holds the outside change, not the reply's content.
        self.assertFalse((f.integ / "pay/summary.py").exists())
        self.assertIn("999", (f.integ / "pay/rates.py").read_text())

    def test_group_validation_rejects_bad_groups(self):
        bad = json.loads(json.dumps(GROUP_PLAN))
        bad["modules"].append({"id": "other", "title": "Other", "summary": "o", "path": "other", "depends_on": []})
        bad["files"][1]["module"] = "other"
        with self.assertRaises(ValueError) as cm:
            planlib.validate(bad, self.root)
        self.assertIn("spans modules", str(cm.exception))
        bad = json.loads(json.dumps(GROUP_PLAN))
        bad["files"] = bad["files"][:1]
        with self.assertRaises(ValueError) as cm:
            planlib.validate(bad, self.root)
        self.assertIn("at least 2 files", str(cm.exception))
        bad = json.loads(json.dumps(GROUP_PLAN))
        bad["files"][1]["test"] = "tests/test_rates.py"
        with self.assertRaises(ValueError) as cm:
            planlib.validate(bad, self.root)
        self.assertIn("distinct test files", str(cm.exception))
        bad = json.loads(json.dumps(GROUP_PLAN))
        bad["files"][2]["existing"] = True
        with self.assertRaises(ValueError) as cm:
            planlib.validate(bad, self.root)
        self.assertIn("existing file", str(cm.exception))

    def test_extract_files_rejects_incomplete_groups(self):
        good = ("=== FILE: a.py ===\n```\nx = 1\n```\n=== END ===\n"
                "=== FILE: b.py ===\n```\ny = 2\n```\n=== END ===\n")
        self.assertEqual(fleet.extract_files(good, ["a.py", "b.py"]), {"a.py": "x = 1\n", "b.py": "y = 2\n"})
        for bad, paths in [
            ("=== FILE: a.py ===\n```\nx\n```\n=== END ===\n", ["a.py", "b.py"]),
            ("=== FILE: a.py ===\n```\nx\n```\n=== END ===\n=== FILE: c.py ===\n```\ny\n```\n=== END ===\n", ["a.py", "b.py"]),
            ("=== FILE: a.py ===\n```\nx\n```\n", ["a.py"]),
        ]:
            with self.assertRaises(ValueError):
                fleet.extract_files(bad, paths)


class AdoptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = make_repo(self.tmp.name)
        files = {"core/util.py": SOURCES["core/util.py"], "app/service.py": SOURCES["app/service.py"],
                 "app/loop.py": "from core.helper import h\n", "core/helper.py": "from app.loop import x\ndef h(): pass\n",
                 "tests/test_util.py": TESTS["tests/test_util.py"],
                 "Docs/specs/service.spec.md": "# Service spec\nTotals a list.\n", ".gitignore": ".factory/\ntarget/\nnode_modules/\n__pycache__/\n"}
        for k, v in files.items():
            (r / k).parent.mkdir(parents=True, exist_ok=True); (r / k).write_text(v)
        git(r, "add", "-A"); git(r, "commit", "-m", "existing")
        (r / "target/debug").mkdir(parents=True); (r / "target/CACHEDIR.TAG").write_text("x" * 5000)
        (r / "web/node_modules/lib").mkdir(parents=True); (r / "web/node_modules/lib/a.js").write_text("y" * 3000)
        (r / "core/__pycache__").mkdir(); (r / "core/__pycache__/u.pyc").write_bytes(b"z" * 100)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_propose_and_clean(self):
        s = adopt.scan(self.root, 3.0, 15.0)
        self.assertEqual(s["files"], 4)
        self.assertGreater(s["score_percent"], 0); self.assertLess(s["score_percent"], 100)
        self.assertTrue(any("depend on each other" in n for n in s["notes"]))
        self.assertIsNotNone(s["work"]["estimated_cost_usd"])
        p, _ = adopt.propose(self.root)
        svc = next(f for f in p["files"] if f["path"] == "app/service.py")
        self.assertEqual(svc["spec"], "Docs/specs/service.spec.md")                   # platform bends to existing spec
        self.assertEqual(next(f for f in p["files"] if f["path"] == "core/util.py")["test"], "tests/test_util.py")
        j = s["junk"]
        self.assertEqual(set(j["groups"]), {"rust-target", "node-modules", "python-cache"})
        with self.assertRaises(ValueError):
            adopt.clean(self.root, "wrong", ["rust-target"])
        out = adopt.clean(self.root, j["token"], ["rust-target", "python-cache"])
        self.assertFalse((self.root / "target").exists()); self.assertTrue((self.root / "web/node_modules").exists())
        self.assertEqual(sorted(out["removed"]), ["core/__pycache__", "target"])
        self.assertTrue((self.root / "core/util.py").exists())

    def test_cockpit_adopt_runs_free_header_jobs(self):
        d = studio.Desk(self.root, reserve_bytes=0)
        try:
            c = cockpit.get(d)
            out = c.adopt_apply()
            self.assertEqual(out["files"], 4)
            st = {j["id"]: j["status"] for j in c.fleet.snapshot()["jobs"]}
            self.assertEqual(st["header:core/util.py"], "QUEUED")   # F-11: header jobs wait for an explicit run
            c.fleet.run_header_jobs()
            st = {j["id"]: j["status"] for j in c.fleet.snapshot()["jobs"]}
            self.assertEqual(st["header:core/util.py"], "INTEGRATED")
            self.assertNotIn("describe:app/service.py", st)   # F-20: the project's own spec is kept as written
            self.assertEqual((c.fleet.integ / "Docs/specs/service.spec.md").read_text(), "# Service spec\nTotals a list.\n")
            self.assertIn("# CodeDNA:", (c.fleet.integ / "core/util.py").read_text())
            prompt = c.fleet.manual_prompt("describe:app/loop.py")
            self.assertIn("CURRENT SOURCE", prompt)
            with self.assertRaises(ValueError):
                c.adopt_apply()
        finally:
            d.close()


class Workflow1Tests(unittest.TestCase):
    def test_copy_paste_idea_to_plan(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_repo(t)
            d = studio.Desk(root, reserve_bytes=0)
            try:
                c = cockpit.get(d)
                st = c.w1_idea("uh so basically a app that adds numbers for shop keepers, like totals")
                self.assertEqual(st["stage"], "brief"); self.assertIn("dictate", st["prompt"])
                brief = {"title": "Totals", "problem": "p", "outcome": "o", "user_journey": [], "business_rules": [],
                         "edge_cases": [], "ui_expectations": [],
                         "questions": [{"id": "q1", "question": "Store history?", "why_it_matters": "cost",
                                        "options": [{"label": "No", "tradeoff": "simple"}], "recommended": "No"}]}
                c.w1_reply("```json\n" + json.dumps(brief) + "\n```")
                st = c.w1_answers({"q1": "No"}, "spa-js")
                self.assertIn("spa-js", st["prompt"])
                broken = json.loads(json.dumps(PLAN)); broken["files"][1]["depends_on"] = ["nope.py"]
                st = c.w1_reply(json.dumps(broken))
                self.assertEqual(st["stage"], "plan"); self.assertIn("unlisted file", st["errors"])
                self.assertIn("was rejected", st["prompt"])
                st = c.w1_reply(json.dumps(PLAN))
                self.assertEqual(st["stage"], "review")
                out = c.w1_materialize()
                self.assertEqual(out["files"], 2)
                self.assertTrue((c.fleet.integ / "Docs/specs/app/service.py.spec.md").exists())
                self.assertTrue((c.fleet.integ / "Docs/briefs/totals.brief.md").exists())
                self.assertFalse((root / planlib.PLAN_FILE).exists())        # lands in the batch, not main
                self.assertEqual(c.fleet.enqueue("specs")["queued"], 2)
                b = c.board()
                self.assertEqual(b["plan"]["files"], 2); self.assertGreaterEqual(b["batch_commits"], 1)
            finally:
                d.close()

    def test_http_cockpit_and_board(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_repo(t)
            d = studio.Desk(root, reserve_bytes=0)
            from http.server import ThreadingHTTPServer
            srv = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler(d, 0, "tok"))
            port = srv.server_port
            srv.RequestHandlerClass = studio.handler(d, port, "tok")
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                h = {"Host": f"127.0.0.1:{port}"}
                page = urlopen(Request(f"http://127.0.0.1:{port}/cockpit", headers=h)).read().decode()
                self.assertIn("SpecFlow Cockpit", page)
                b = json.load(urlopen(Request(f"http://127.0.0.1:{port}/api/board", headers={**h, "X-Studio-Token": "tok"})))
                self.assertIn("jobs", b)
                req = Request(f"http://127.0.0.1:{port}/api/fleet/enqueue", method="POST", data=b'{"phase":"specs"}',
                              headers={**h, "X-Studio-Token": "tok", "Content-Type": "application/json"})
                with self.assertRaises(Exception) as cm:
                    urlopen(req)
                self.assertIn("400", str(cm.exception))      # no plan yet -> plain error, not a crash
            finally:
                srv.shutdown(); srv.server_close(); d.close()


if __name__ == "__main__":
    unittest.main()
