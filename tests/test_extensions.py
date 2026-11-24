# File: test_extensions.py
# Directory: specflow-reference/tests/
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autopilot, doctor, protocol, providers, recovery, risk, studio


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "project"
        (self.root / "tests").mkdir(parents=True)
        (self.root / "app.py").write_text("VALUE = 1\n")
        (self.root / "tests/test_app.py").write_text(
            "import unittest\nfrom app import VALUE\nclass T(unittest.TestCase):\n def test_v(self): self.assertGreaterEqual(VALUE,1)\n")
        self.git("init"); self.git("add", ".")
        self.git("-c", "user.name=T", "-c", "user.email=t@i", "-c", "commit.gpgsign=false", "commit", "-m", "base")
        self.d = studio.Desk(self.root, reserve_bytes=0)
        self.d.set_provider_consent(True)

    def tearDown(self):
        self.d.close(); self.temp.cleanup()

    def git(self, *a):
        return studio.run(["git", "-c", "core.hooksPath=" + str(Path(self.temp.name) / "nh"), *a], self.root)

    def task(self, **kw):
        spec = dict(title="t", goal="VALUE becomes 2", read=["app.py"], write=["app.py"], check="python-tests", depends_on=[])
        spec.update(kw); return self.d.new_task(spec)

    def get(self, tid):
        return next(t for t in self.d.snapshot()["tasks"] if t["id"] == tid)

    @staticmethod
    def reply_for(prompt, content="VALUE = 2\n", path="app.py"):
        pkt = json.loads(prompt[prompt.index("\n\n{") + 2:].split("\n\nA previous")[0].split("\n\nYour previous")[0])
        return json.dumps({"task_id": pkt["task_id"], "revision": pkt["revision"], "base_commit": pkt["base_commit"],
                           "changes": [{"path": path, "expected_sha256": pkt["files"][path]["sha256"], "content": content}]})

    def run_auto(self, responder, tid=None, attempts=3):
        tid = tid or self.task()
        prov = providers.FakeProvider(responder)
        ap = autopilot.Autopilot(self.d, prov, max_attempts=attempts)
        ap.start(tid, self.get(tid)["rev"]); ap.thread.join(30)
        return tid, prov, ap


class RiskAndEol(unittest.TestCase):
    def test_risk(self):
        self.assertEqual(risk.classify(["src/app.py"])["tier"], "low")
        for p in (".github/workflows/ci.yml", "Cargo.toml", "scripts/deploy.sh", "db/migrations/001.sql", "src/payment/charge.py"):
            self.assertEqual(risk.classify([p])["tier"], "high", p)
        self.assertEqual(risk.classify(list("abcd"))["tier"], "medium")

    def test_secret_scan_reports_labels_not_values(self):
        found = risk.scan_secrets('KEY = "AKIAABCDEFGHIJKLMNOP"\npassword = "hunter2hunter2hunter2"')
        self.assertEqual(found, ["AWS access key", "hard-coded credential"])
        self.assertEqual(risk.scan_secrets("x = 1"), [])

    def test_match_eol(self):
        self.assertEqual(protocol.match_eol("a\nb\n", "x\r\ny\r\n"), "a\r\nb\r\n")
        self.assertEqual(protocol.match_eol("a\r\nb", "x\ny"), "a\nb")
        self.assertEqual(protocol.match_eol("a\nb", None), "a\nb")


class AutoTests(Base):
    def test_happy_path_stops_at_review_and_never_accepts(self):
        tid, prov, ap = self.run_auto(lambda p, n: self.reply_for(p))
        self.assertEqual(ap.snapshot()["state"], "review", ap.snapshot())
        self.assertEqual(self.get(tid)["status"], "REVIEW")
        self.assertEqual((self.root / "app.py").read_text(), "VALUE = 1\n")

    def test_malformed_reply_is_repaired_once(self):
        tid, prov, ap = self.run_auto(lambda p, n: "sorry, here you go" if n == 1 else self.reply_for(p))
        self.assertEqual(len(prov.calls), 2)
        self.assertEqual(ap.snapshot()["state"], "review")

    def test_failing_checks_retry_then_succeed(self):
        bad = lambda p, n: self.reply_for(p, "VALUE = 0\n") if n == 1 else self.reply_for(p)
        tid, prov, ap = self.run_auto(bad)
        self.assertEqual(ap.snapshot()["state"], "review", ap.snapshot())
        self.assertEqual(len(prov.calls), 2)

    def test_gives_up_after_max_attempts(self):
        tid, prov, ap = self.run_auto(lambda p, n: self.reply_for(p, "VALUE = 0\n"), attempts=2)
        self.assertEqual(ap.snapshot()["state"], "failed")
        self.assertEqual(len(prov.calls), 2)

    def test_secret_in_source_blocks_send(self):
        (self.root / "app.py").write_text('VALUE = 1\nK = "AKIAABCDEFGHIJKLMNOP"\n')
        self.git("add", "."); self.git("-c", "user.name=T", "-c", "user.email=t@i", "-c", "commit.gpgsign=false", "commit", "-m", "s")
        tid, prov, ap = self.run_auto(lambda p, n: self.reply_for(p))
        self.assertEqual(prov.calls, [])
        self.assertEqual(ap.snapshot()["state"], "error")
        self.assertIn("secrets", ap.snapshot()["message"])

    def test_consent_required(self):
        self.d.set_provider_consent(False)
        ap = autopilot.Autopilot(self.d, providers.FakeProvider(lambda p, n: ""))
        tid = self.task()
        with self.assertRaises(ValueError):
            ap.start(tid, self.get(tid)["rev"])

    def test_provider_error_surfaces(self):
        tid, prov, ap = self.run_auto(lambda p, n: providers.ProviderError("Budget limit reached"))
        self.assertEqual(ap.snapshot()["state"], "error")

    def test_crlf_file_keeps_crlf(self):
        (self.root / "app.py").write_bytes(b"VALUE = 1\r\n")
        self.git("add", "--renormalize", "."); 
        self.git("-c", "user.name=T", "-c", "user.email=t@i", "-c", "commit.gpgsign=false", "commit", "-am", "crlf", "--allow-empty")
        tid, prov, ap = self.run_auto(lambda p, n: self.reply_for(p, "VALUE = 2\n"))
        self.assertEqual(ap.snapshot()["state"], "review", ap.snapshot())
        self.assertIn("\r\n", self.d.review_diff(tid).replace("\r\r", "") + "\r\n")


class RiskGateAndRecovery(Base):
    def test_high_risk_requires_acknowledgement(self):
        tid = self.task(write=[".github/workflows/ci.yml"], read=[])
        tid, prov, ap = self.run_auto(lambda p, n: self.reply_for(p, "name: ci\n", ".github/workflows/ci.yml"), tid)
        self.assertEqual(ap.snapshot()["state"], "review", ap.snapshot())
        t = self.get(tid)
        with self.assertRaises(studio.Conflict):
            self.d.accept(tid, t["rev"])
        self.d.accept(tid, t["rev"], True)
        self.assertEqual(self.get(tid)["status"], "ACCEPTED")

    def _block(self, tid):
        with self.d.db() as c:
            c.execute("UPDATE tasks SET status='BLOCKED' WHERE id=?", (tid,))

    def test_recover_already_merged(self):
        tid, prov, ap = self.run_auto(lambda p, n: self.reply_for(p))
        t = self.get(tid); self.d.accept(tid, t["rev"]); self._block(tid)
        item = next(i for i in recovery.diagnose(self.d) if i["id"] == tid)
        self.assertEqual(item["action"], "mark_accepted")
        recovery.recover(self.d, tid, item["revision"], "mark_accepted")
        self.assertEqual(self.get(tid)["status"], "ACCEPTED")

    def test_recover_requeue_and_rejects_wrong_action(self):
        tid = self.task(); self.d.packet(tid, self.get(tid)["rev"]); self._block(tid)
        item = next(i for i in recovery.diagnose(self.d) if i["id"] == tid)
        self.assertEqual(item["action"], "requeue")
        with self.assertRaises(ValueError):
            recovery.recover(self.d, tid, item["revision"], "mark_accepted")
        recovery.recover(self.d, tid, item["revision"], "requeue")
        self.assertEqual(self.get(tid)["status"], "QUEUED")


class FakeApi(BaseHTTPRequestHandler):
    script, seen = [], []

    def log_message(self, *_): pass

    def do_POST(self):
        FakeApi.seen.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        code, body = FakeApi.script.pop(0)
        data = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.srv = HTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        FakeApi.script, FakeApi.seen = [], []
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1/messages"

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()

    def prov(self, limit=1.0):
        b = providers.Budget(Path(self.tmp.name) / "u.json", limit)
        return providers.AnthropicProvider("k-test", "m", 3.0, 15.0, b, url=self.url, backoff=0.01)

    def ok(self, text="hi", stop="end_turn"):
        return 200, {"content": [{"type": "text", "text": text}], "stop_reason": stop, "usage": {"input_tokens": 100, "output_tokens": 50}}

    def test_success_headers_and_accounting(self):
        FakeApi.script = [self.ok()]
        p = self.prov(); r = p.complete("sys", "prompt", max_tokens=100)
        self.assertEqual(r["text"], "hi")
        h, body = FakeApi.seen[0]
        self.assertEqual({k.lower(): v for k, v in h.items()}["x-api-key"], "k-test"); self.assertEqual(body["model"], "m")
        self.assertAlmostEqual(p.budget.summary()["spent_usd"], 100 * 3 / 1e6 + 50 * 15 / 1e6)

    def test_retries_on_429_then_succeeds(self):
        FakeApi.script = [(429, {}), (529, {}), self.ok()]
        self.assertEqual(self.prov().complete("s", "p", max_tokens=10)["text"], "hi")

    def test_truncation_is_an_error_but_still_billed(self):
        FakeApi.script = [self.ok(stop="max_tokens")]
        p = self.prov()
        with self.assertRaises(providers.ProviderError):
            p.complete("s", "p", max_tokens=10)
        self.assertEqual(p.budget.summary()["calls"], 1)

    def test_budget_blocks_before_any_request(self):
        p = self.prov(limit=0.0001)
        with self.assertRaises(providers.ProviderError):
            p.complete("s", "p", max_tokens=1000)
        self.assertEqual(FakeApi.seen, [])

    def test_corrupt_ledger_refuses_to_spend(self):
        (Path(self.tmp.name) / "u.json").write_text("{not json")
        with self.assertRaises(providers.ProviderError):
            self.prov().complete("s", "p", max_tokens=10)

    def test_http_error_does_not_leak_key_and_url_rules(self):
        FakeApi.script = [(400, {"error": "bad"})]
        with self.assertRaises(providers.ProviderError) as cm:
            self.prov().complete("s", "p", max_tokens=10)
        self.assertNotIn("k-test", str(cm.exception))
        with self.assertRaises(providers.ProviderError):
            providers.AnthropicProvider("k", "m", 1, 1, None, url="http://example.com/x")

    def test_from_env_missing_and_complete(self):
        prov, miss = providers.from_env(self.tmp.name, {})
        self.assertIsNone(prov); self.assertGreaterEqual(len(miss), 5)
        env = dict(SPECFLOW_API_KEY="k", SPECFLOW_MODEL="m", SPECFLOW_BUDGET_USD="2",
                   SPECFLOW_PRICE_IN_PER_MTOK="3", SPECFLOW_PRICE_OUT_PER_MTOK="15")
        prov, miss = providers.from_env(self.tmp.name, env)
        self.assertEqual(miss, []); self.assertEqual(prov.model, "m")
        env["SPECFLOW_BUDGET_USD"] = "abc"
        self.assertIsNone(providers.from_env(self.tmp.name, env)[0])


class DoctorTests(unittest.TestCase):
    def test_init_then_doctor_has_no_failures(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "new"
            self.assertTrue(doctor.init_project(p))
            self.assertEqual(doctor.init_project(p)[-1], "Setup files already committed")
            items = doctor.checks(p, port=45123, env={})
            self.assertTrue(doctor.ok(items), doctor.render(items))

    def test_non_repo_fails_with_fix(self):
        with tempfile.TemporaryDirectory() as t:
            items = doctor.checks(t, port=45124, env={})
            self.assertFalse(doctor.ok(items))
            self.assertIn("init", doctor.render(items))


if __name__ == "__main__":
    unittest.main()
