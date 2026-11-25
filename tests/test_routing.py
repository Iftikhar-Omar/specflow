# File: test_routing.py
# Directory: specflow-reference/tests/
"""Spec format checks, per-role routing, escalation, CLI isolation, OpenAI-compatible adapter."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fleet, plan as planlib, providers, routing
from tests.test_workflows import PLAN, SOURCES, TESTS, GOOD, SPEC_BODY, make_repo, git, responder


def good_spec():
    sk = {"project": {"stack": {"backend": "rust", "database": "turso", "frontend": "htmx+js"}},
          "modules": [{"id": "core", "summary": "s"}],
          "files": [{"path": "a.rs", "module": "core", "purpose": "p", "depends_on": [], "check": "none"}]}
    t = planlib.spec_skeleton(sk["files"][0], sk)
    for sec, body in GOOD.items():
        t = t.replace(f"## {sec}\n\n{planlib.PLACEHOLDER}", f"## {sec}\n\n{body}")
    return t.replace(planlib.PLACEHOLDER, "Calls nothing; nothing calls it yet.")


class SpecFormatTests(unittest.TestCase):
    def test_good_spec_passes_and_skeleton_does_not(self):
        self.assertEqual(planlib.spec_problems(good_spec()), [])
        self.assertTrue(planlib.spec_problems(good_spec().replace("Calls nothing; nothing calls it yet.", planlib.PLACEHOLDER)))

    def test_each_rule_is_enforced(self):
        g = good_spec()
        cases = {
            "needs at least 3 example rows": g.replace("| 0 | 0 |\n| -1 | -1 |", ""),
            "missing '- Errors:'": g.replace("- Errors: none\n", ""),
            "covers unknown requirement R9": g.replace("Covers: R1", "Covers: R9"),
            "Requirements: write at least one": g.replace("- R1: the file does its one job correctly", "nothing"),
            "Signature must be written in backticks": g.replace("`def fn_one(x: int) -> int`", "def fn_one"),
            "missing section: Data Shapes": g.replace("## Data Shapes", "## Shapes"),
        }
        for frag, text in cases.items():
            self.assertTrue(any(frag in p for p in planlib.spec_problems(text)), (frag, planlib.spec_problems(text)))
        extra = g.replace("- R1: the file does its one job correctly", "- R1: the file does its one job correctly\n- R2: second rule")
        self.assertTrue(any("R2 is not covered" in p for p in planlib.spec_problems(extra)))
        self.assertEqual(planlib.spec_problems(extra.replace("(R1).", "(R1, R2).")), [])
        none = g.replace(GOOD["Public Interface"], "No public interface: this file is a stylesheet.")
        self.assertEqual(planlib.spec_problems(none), [])

    def test_digest_has_contracts_but_no_examples(self):
        d = planlib.interface_digest(good_spec())
        self.assertIn("Signature: `def fn_one", d); self.assertIn("Returns", d); self.assertIn("Errors", d)
        self.assertNotIn("| input |", d); self.assertNotIn("Purpose", d)

    def test_old_template_specs_still_accepted(self):
        old = "# Spec\n" + "".join(f"\n## {s}\n\nreal content here for this old style section\n" * 1 for s in planlib.LEGACY_SECTIONS)
        old += "x" * 600
        self.assertEqual(planlib.spec_problems(old), [])


class FakeOpenAI(BaseHTTPRequestHandler):
    script, seen = [], []

    def log_message(self, *_): pass

    def do_POST(self):
        FakeOpenAI.seen.append((dict(self.headers), self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        code, body = FakeOpenAI.script.pop(0)
        data = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)


class OpenAICompatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.srv = HTTPServer(("127.0.0.1", 0), FakeOpenAI)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        FakeOpenAI.script, FakeOpenAI.seen = [], []
        self.base = f"http://127.0.0.1:{self.srv.server_port}/v1"

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()

    def prov(self, limit=1.0):
        return providers.OpenAICompatProvider("k-open", "m-cheap", 0.3, 1.2,
                                              providers.Budget(Path(self.tmp.name) / "u.json", limit), self.base,
                                              backoff=0.01, tag="cheap")

    def ok(self, text="done", reason="stop"):
        return 200, {"choices": [{"message": {"content": text}, "finish_reason": reason}],
                     "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}

    def test_request_shape_and_accounting(self):
        FakeOpenAI.script = [self.ok()]
        p = self.prov(); r = p.complete("sys", "hi", max_tokens=100)
        self.assertEqual(r["text"], "done")
        h, path, body = FakeOpenAI.seen[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual({k.lower(): v for k, v in h.items()}["authorization"], "Bearer k-open")
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        s = p.budget.summary()
        self.assertAlmostEqual(s["by"]["cheap"]["spent_usd"], 1000 * 0.3 / 1e6 + 500 * 1.2 / 1e6)

    def test_truncation_retry_and_bad_shape(self):
        FakeOpenAI.script = [self.ok(reason="length")]
        with self.assertRaises(providers.ProviderError):
            self.prov().complete("s", "p", max_tokens=10)
        FakeOpenAI.script = [(503, {}), self.ok("again")]
        self.assertEqual(self.prov().complete("s", "p", max_tokens=10)["text"], "again")
        FakeOpenAI.script = [(200, {"weird": 1})]
        with self.assertRaises(providers.ProviderError):
            self.prov().complete("s", "p", max_tokens=10)

    def test_extra_body_is_sent_and_cut_off_message_names_the_remedy(self):
        FakeOpenAI.script = [self.ok(), self.ok(reason="length")]
        p = providers.OpenAICompatProvider("k", "m", 0, 0, providers.Budget(Path(self.tmp.name) / "u.json", 1.0), self.base,
                                           backoff=0.01, tag="t", extra_body={"enable_thinking": False, "model": "ignored"})
        p.complete("s", "p", max_tokens=10)
        body = FakeOpenAI.seen[0][2]
        self.assertIs(body["enable_thinking"], False)
        self.assertEqual(body["model"], "m")                       # the profile's own fields always win
        with self.assertRaises(providers.ProviderError) as cm:
            p.complete("s", "p", max_tokens=10)
        self.assertIn("max_tokens", str(cm.exception))

    def test_https_rule(self):
        with self.assertRaises(providers.ProviderError):
            providers.OpenAICompatProvider("k", "m", 1, 1, None, "http://example.com/v1")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.script = Path(self.tmp.name) / "fake_agent.py"
        self.script.write_text(
            "import sys, os, json, time\n"
            "mode = sys.argv[1]\n"
            "prompt = sys.stdin.read()\n"
            "if mode == 'info':\n"
            "    print(json.dumps({'result': json.dumps({'cwd_files': os.listdir('.'), 'has_secret': 'SECRET_X' in os.environ, "
            "'prompt_len': len(prompt), 'cwd': os.getcwd()}), 'usage': {'input_tokens': 7, 'output_tokens': 3}, 'total_cost_usd': 0.01}))\n"
            "elif mode == 'fail': print(json.dumps({'is_error': True, 'result': 'not logged in'})); sys.exit(1)\n"
            "elif mode == 'text': print('plain reply')\n"
            "elif mode == 'sleep': time.sleep(30)\n")
        os.environ["SECRET_X"] = "1"

    def tearDown(self):
        os.environ.pop("SECRET_X", None); self.tmp.cleanup()

    def prov(self, mode, **kw):
        return routing.CliProvider([sys.executable, str(self.script), mode], parse=kw.pop("parse", "claude-json"), **kw)

    def test_runs_in_empty_scratch_dir_without_secrets(self):
        r = self.prov("info").complete("sys", "prompt body")
        info = json.loads(r["text"])
        self.assertEqual(info["cwd_files"], []); self.assertFalse(info["has_secret"])
        self.assertGreater(info["prompt_len"], 10)
        self.assertFalse(Path(info["cwd"]).exists())                  # scratch removed afterwards
        self.assertEqual((r["input_tokens"], r["output_tokens"]), (7, 3))

    def test_errors_text_mode_limit_and_cancel(self):
        with self.assertRaises(providers.ProviderError) as cm:
            self.prov("fail").complete("s", "p")
        self.assertIn("not logged in", str(cm.exception))
        self.assertEqual(self.prov("text", parse="text").complete("s", "p")["text"].strip(), "plain reply")
        lim = self.prov("text", parse="text", max_calls=1)
        lim.complete("s", "p")
        with self.assertRaises(providers.ProviderError):
            lim.complete("s", "p")
        ev = threading.Event(); threading.Timer(0.8, ev.set).start()
        t0 = time.time()
        with self.assertRaises(providers.ProviderError):
            self.prov("sleep").complete("s", "p", cancel=ev)
        self.assertLess(time.time() - t0, 10)
        with self.assertRaises(providers.ProviderError):
            routing.CliProvider(["definitely-not-a-real-command-xyz"]).complete("s", "p")


class CliEnvTests(unittest.TestCase):
    def test_profile_env_is_set_and_only_named_variables_pass(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        script = Path(tmp.name) / "env_agent.py"
        script.write_text("import os, sys, json\nsys.stdin.read()\n"
                          "print(json.dumps({'result': json.dumps({k: os.environ.get(k) for k in ('BASE_X', 'HTTPS_PROXY', 'SECRET_Y')})}))\n")
        os.environ["HTTPS_PROXY"] = "http://proxy.invalid:1"; os.environ["SECRET_Y"] = "s"
        self.addCleanup(os.environ.pop, "HTTPS_PROXY", None); self.addCleanup(os.environ.pop, "SECRET_Y", None)
        prov = routing.CliProvider([sys.executable, str(script)], parse="claude-json", env={"BASE_X": "https://e.invalid"},
                                   env_passthrough=("HTTPS_PROXY",))
        got = json.loads(prov.complete("s", "p")["text"])
        self.assertEqual(got, {"BASE_X": "https://e.invalid", "HTTPS_PROXY": "http://proxy.invalid:1", "SECRET_Y": None})


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def cfg(self, **over):
        c = {"budget_usd": 5, "escalate_after": 3,
             "profiles": {"strong": {"type": "anthropic", "model": "m-strong", "key_env": "K_STRONG",
                                     "price_in_per_mtok": 3, "price_out_per_mtok": 15},
                          "cheap": {"type": "openai", "base_url": "https://api.example.com/v1", "model": "m-cheap", "trusted_host": True,
                                    "key_env": "K_CHEAP", "price_in_per_mtok": 0.3, "price_out_per_mtok": 1}},
             "roles": {"spec": "strong", "test": "strong", "code": "cheap", "debug": "strong"}}
        c.update(over); (Path(self.tmp.name) / routing.CONFIG_FILE).write_text(json.dumps(c))

    def load(self, env):
        return routing.load(self.tmp.name, self.tmp.name, env)

    def test_load_and_pick(self):
        self.cfg()
        r, probs = self.load({"K_STRONG": "a", "K_CHEAP": "b"})
        self.assertEqual(probs, [])
        self.assertEqual(r.profile_for("spec").name, "strong"); self.assertEqual(r.profile_for("plan").name, "strong")
        self.assertEqual([r.profile_for("code", n).name for n in (1, 2, 3, 4, 5)], ["cheap"] * 3 + ["strong"] * 2)
        self.assertEqual(r.label("code", 1), "cheap · m-cheap")
        self.assertEqual(routing.KIND_ROLE["describe"], "spec"); self.assertEqual(routing.KIND_ROLE["chartest"], "test")
        self.assertEqual(r.describe()["roles"]["code"]["model"], "m-cheap")

    def test_problems_are_plain_language(self):
        self.cfg()
        _, probs = self.load({})
        self.assertTrue(any("K_STRONG" in p for p in probs) and any("K_CHEAP" in p for p in probs))
        c = json.loads((Path(self.tmp.name) / routing.CONFIG_FILE).read_text())
        c["profiles"]["strong"]["price_in_per_mtok"] = 0; c["profiles"]["strong"]["price_out_per_mtok"] = 0
        c["profiles"]["cheap"]["model"] = "YOUR-CHEAP-MODEL-NAME"; c["roles"]["code"] = "ghost"
        (Path(self.tmp.name) / routing.CONFIG_FILE).write_text(json.dumps(c))
        _, probs = self.load({"K_STRONG": "a", "K_CHEAP": "b"})
        text = " | ".join(probs)
        for frag in ("set real prices", "set the model name", "unknown profile 'ghost'"):
            self.assertIn(frag, text)
        (Path(self.tmp.name) / routing.CONFIG_FILE).write_text("{oops")
        self.assertIn("not valid JSON", self.load({})[1][0])

    def test_template_never_loads_silently(self):
        routing.write_template(self.tmp.name)
        with self.assertRaises(ValueError):
            routing.write_template(self.tmp.name)
        r, probs = self.load({"ANTHROPIC_API_KEY": "x", "YOUR_PROVIDER_API_KEY": "y"})
        self.assertIsNone(r); self.assertTrue(probs)

    def test_falls_back_to_single_model_env(self):
        r, probs = routing.load(self.tmp.name, self.tmp.name, {})
        self.assertIsNone(r); self.assertIn("SPECFLOW_MODEL", probs[0])


class EscalationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)
        planlib.materialize(self.root, json.loads(json.dumps(PLAN)))
        git(self.root, "add", "-A"); git(self.root, "commit", "-m", "plan")

    def tearDown(self):
        if hasattr(self, "f"):
            self.f.close()
        self.tmp.cleanup()

    def router(self):
        strong = providers.FakeProvider(responder()); strong.model = "m-strong"
        bad = {"core/util.py": "def add(a, b):\n    return a - b\n"}
        cheap = providers.FakeProvider(responder(bad_code=bad)); cheap.model = "m-cheap"
        budget = providers.Budget(Path(self.tmp.name) / "u.json", 5)
        r = routing.Router({"strong": routing._Profile("strong", strong, 4), "cheap": routing._Profile("cheap", cheap, 4)},
                           {"plan": "strong", "spec": "strong", "test": "strong", "code": "cheap", "debug": "strong"}, 3, budget)
        return r, strong, cheap

    def test_cheap_codes_strong_specs_and_debugs(self):
        r, strong, cheap = self.router()
        self.f = fleet.Fleet(self.root, provider=r, llm_workers=4)
        for ph in ("specs", "tests", "code"):
            if ph == "code":
                self.f.approve(True)
            self.f.enqueue(ph); self.f.start(); self.f.thread.join(90)
        st = {j["id"]: j for j in self.f.snapshot()["jobs"]}
        self.assertTrue(all(j["status"] == "INTEGRATED" for j in st.values()), {k: v["status"] for k, v in st.items()})
        self.assertEqual(st["code:app/service.py"]["attempts"], 1)               # cheap model got it right
        self.assertEqual(st["code:core/util.py"]["attempts"], 4)                 # 3 cheap failures, then escalated
        self.assertTrue(all("Implement" not in p for p in strong.calls if "TARGET FILE: app/service.py" in p))
        spec_calls = [p for p in strong.calls if p.startswith("TASK: Write the complete 1:1 spec")]
        self.assertEqual(len(spec_calls), 2); self.assertIn("SPEC FORMAT", spec_calls[0])
        self.assertFalse(any(p.startswith("TASK: Write the complete") for p in cheap.calls))
        fix = next(p for p in strong.calls if p.startswith("TASK: Implement") and "TARGET FILE: core/util.py" in p)
        self.assertIn("THE LAST ATTEMPT AT core/util.py", fix); self.assertIn("return a - b", fix)
        self.assertEqual(sum("TARGET FILE: core/util.py" in p and p.startswith("TASK: Implement") for p in cheap.calls), 3)
        self.assertEqual(self.f.snapshot()["provider"], "mixed")

    def test_consent_required_before_agents_start(self):
        class Desk:
            def provider_consent(self): return False
        r, _, _ = self.router()
        self.f = fleet.Fleet(self.root, provider=r, desk=Desk())
        self.f.enqueue("specs")
        with self.assertRaises(ValueError) as cm:
            self.f.start()
        self.assertIn("Tick the box", str(cm.exception))


class ProfileLimitsTests(unittest.TestCase):
    def test_profile_max_tokens_overrides_the_callers_and_config_is_validated(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        asked = []
        class P(providers.FakeProvider):
            def complete(self, system, prompt, cancel=None, max_tokens=16000, **kw):
                asked.append(max_tokens); return super().complete(system, prompt, cancel, max_tokens, **kw)
        wide = routing._Profile("wide", P(lambda p, n: "x"), 2, max_tokens=32000)
        plain = routing._Profile("plain", P(lambda p, n: "x"), 2)
        budget = providers.Budget(Path(tmp.name) / "u.json", 1.0)
        r = routing.Router({"wide": wide, "plain": plain}, {"spec": "wide", "test": "plain", "code": "plain", "debug": "plain"}, 3, budget)
        r.complete("s", "p", max_tokens=16000, role="spec"); r.complete("s", "p", max_tokens=16000, role="test")
        self.assertEqual(asked, [32000, 16000])
        root = Path(tmp.name)
        def load(mt):
            cfg = {"budget_usd": 1, "profiles": {"a": {"type": "openai", "base_url": "https://x.maas.aliyuncs.com/v1",
                   "model": "m", "key_env": "K_TEST", "free": True, "max_tokens": mt, "timeout": 600,
                   "extra_body": {"enable_thinking": False}}}, "roles": {"spec": "a", "test": "a", "code": "a"}}
            (root / routing.CONFIG_FILE).write_text(json.dumps(cfg))
            return routing.load(root, root / "state", env={"K_TEST": "k"})
        prov, problems = load(32000)
        self.assertEqual(problems, []); self.assertEqual(prov.profiles["a"].max_tokens, 32000)
        self.assertEqual(prov.profiles["a"].provider.timeout, 600)
        self.assertEqual(prov.profiles["a"].provider.extra_body, {"enable_thinking": False})
        for bad in (10, "big", True, 5_000_000):
            self.assertTrue(any("max_tokens" in x for x in load(bad)[1]), bad)

    def test_profile_context_limit(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        budget = providers.Budget(Path(tmp.name) / "u.json", 1.0)
        big = routing._Profile("big", providers.FakeProvider(lambda p, n: "x"), 1, max_context_chars=300_000)
        small = routing._Profile("small", providers.FakeProvider(lambda p, n: "x"), 1)
        r = routing.Router({"big": big, "small": small}, {"spec": "small", "test": "small", "code": "big", "debug": "big"}, 3, budget)
        self.assertEqual((r.context_limit("code"), r.context_limit("spec")), (300_000, None))
        cfg = {"budget_usd": 1, "profiles": {"a": {"type": "openai", "base_url": "https://x.maas.aliyuncs.com/v1", "model": "m",
               "key_env": "K_TEST", "free": True, "max_context_chars": 5}}, "roles": {"spec": "a", "test": "a", "code": "a"}}
        root = Path(tmp.name); (root / routing.CONFIG_FILE).write_text(json.dumps(cfg))
        self.assertTrue(any("max_context_chars" in x for x in routing.load(root, root / "s", env={"K_TEST": "k"})[1]))


if __name__ == "__main__":
    unittest.main()
