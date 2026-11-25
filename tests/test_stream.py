# File: test_stream.py
# Directory: tests/
# Streaming model calls: the reply is rebuilt from server-sent events, usage is kept, and a stalled stream fails fast.
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import providers  # noqa: E402


def server(handler_body):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
            handler_body(self)
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def ev(wfile, obj):
    wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n"); wfile.flush()


class StreamTests(unittest.TestCase):
    def prov(self, srv, **kw):
        b = providers.Budget(Path(tempfile.mkdtemp()) / "b.json", 10)
        return providers.OpenAICompatProvider("k", "m", 0, 0, b, f"http://127.0.0.1:{srv.server_port}", stream=True,
                                              trusted=True, **kw)

    def test_reply_is_rebuilt_and_usage_kept(self):
        def body(h):
            ev(h.wfile, {"choices": [{"delta": {"reasoning_content": "thinking"}}]})
            ev(h.wfile, {"choices": [{"delta": {"content": "Hel"}}]})
            ev(h.wfile, {"choices": [{"delta": {"content": "lo"}, "finish_reason": "stop"}]})
            ev(h.wfile, {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 5}})
            h.wfile.write(b"data: [DONE]\n\n")
        srv = server(body)
        r = self.prov(srv).complete("s", "p")
        self.assertEqual((r["text"], r["input_tokens"], r["output_tokens"]), ("Hello", 7, 5))
        srv.shutdown()

    def test_cut_off_reply_is_reported(self):
        def body(h):
            ev(h.wfile, {"choices": [{"delta": {"content": "abc"}, "finish_reason": "length"}]})
            h.wfile.write(b"data: [DONE]\n\n")
        srv = server(body)
        with self.assertRaises(providers.ProviderError) as cm:
            self.prov(srv).complete("s", "p")
        self.assertIn("cut off", str(cm.exception))
        srv.shutdown()

    def test_a_stream_that_ends_without_finish_is_retried_then_fails(self):
        def body(h):
            ev(h.wfile, {"choices": [{"delta": {"content": "partial"}}]})   # connection closes: no finish_reason, no [DONE]
        srv = server(body)
        with self.assertRaises(providers.ProviderError):
            self.prov(srv, backoff=0.01).complete("s", "p")
        srv.shutdown()

    def test_a_stalled_stream_fails_after_the_idle_time(self):
        def body(h):
            ev(h.wfile, {"choices": [{"delta": {"content": "a"}}]})
            time.sleep(3)
        srv = server(body)
        p = self.prov(srv, idle=0.4, backoff=0.01)
        t = time.time()
        with self.assertRaises(providers.ProviderError):
            p.complete("s", "p")
        self.assertLess(time.time() - t, 12)
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
