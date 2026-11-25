# File: providers.py
# Directory: specflow-reference/
"""Model-provider adapters (Anthropic-style API, OpenAI-compatible API) with budget accounting.
Standard library only. Nothing is hard-coded: model name, prices and spending cap come from the
environment or specflow.models.json, so the numbers are yours. API keys are never logged or stored."""
import json
import math
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

REQUIRED = ("SPECFLOW_MODEL", "SPECFLOW_BUDGET_USD", "SPECFLOW_PRICE_IN_PER_MTOK", "SPECFLOW_PRICE_OUT_PER_MTOK")
RETRY_CODES = (429, 500, 502, 503, 504, 529)


class ProviderError(Exception):
    pass


class Budget:
    """Local, estimate-based spending control. Each call reserves its worst-case estimate BEFORE it is sent, so
    parallel calls cannot share the same remaining allowance; the reservation is settled with the actual usage.
    Reservations left by a crash are counted as spent (conservative). Provider-side limits are still advised."""

    def __init__(self, path, limit_usd):
        if not math.isfinite(float(limit_usd)) or float(limit_usd) < 0:
            raise ProviderError("Budget must be a finite, non-negative number")
        self.path, self.limit, self.lock = Path(path), float(limit_usd), threading.Lock()
        with self.lock:
            if self.path.exists():
                d = self._load()
                stale = sum(d.get("pending", {}).values())
                if stale:
                    d["spent_usd"] = float(d["spent_usd"]) + stale
                    u = d["by"].setdefault("interrupted (counted at estimate)", {"calls": 0, "spent_usd": 0.0, "input_tokens": 0, "output_tokens": 0})
                    u["calls"] += len(d["pending"]); u["spent_usd"] += stale
                    d["pending"] = {}
                    self._save(d)

    def _load(self):
        if not self.path.exists():
            return {"spent_usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "by": {}, "pending": {}}
        try:
            d = json.loads(self.path.read_text())
            if not math.isfinite(float(d["spent_usd"])):
                raise ValueError
            d.setdefault("by", {}); d.setdefault("pending", {})
            return d
        except (OSError, ValueError, KeyError, TypeError):
            raise ProviderError("Usage ledger is unreadable; refusing to spend until you inspect " + str(self.path))

    def _save(self, d):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d))
        os.replace(tmp, self.path)

    def admit(self, estimate):
        """Reserve `estimate` atomically. Returns a reservation id to pass to record()/release()."""
        if not math.isfinite(estimate) or estimate < 0:
            raise ProviderError("Invalid cost estimate")
        with self.lock:
            d = self._load()
            held = sum(d["pending"].values())
            spent = float(d["spent_usd"])
            if spent + held + estimate > self.limit:
                raise ProviderError(f"Budget limit reached (spent ${spent:.4f}, reserved by running calls ${held:.4f}, "
                                    f"this call may cost ${estimate:.4f}, limit ${self.limit:.2f}). Raise the budget to continue.")
            rid = os.urandom(6).hex()
            d["pending"][rid] = estimate
            self._save(d)
            return rid

    def release(self, rid):
        """Call failed before any usage was reported: drop the reservation."""
        with self.lock:
            d = self._load()
            if d["pending"].pop(rid, None) is not None:
                self._save(d)

    def record(self, cost, tin, tout, tag="default", rid=None):
        if not all(math.isfinite(x) and x >= 0 for x in (cost, tin, tout)):
            raise ProviderError("Provider reported invalid usage")
        with self.lock:
            d = self._load()
            if rid is not None:
                d["pending"].pop(rid, None)
            d.update(spent_usd=float(d["spent_usd"]) + cost, calls=d["calls"] + 1,
                     input_tokens=d["input_tokens"] + tin, output_tokens=d["output_tokens"] + tout)
            u = d["by"].setdefault(tag, {"calls": 0, "spent_usd": 0.0, "input_tokens": 0, "output_tokens": 0})
            u["calls"] += 1; u["spent_usd"] += cost; u["input_tokens"] += tin; u["output_tokens"] += tout
            self._save(d)

    def summary(self):
        d = self._load()
        d["limit_usd"] = self.limit
        d["reserved_usd"] = sum(d["pending"].values())
        return d


# Hosts an API key may be sent to without an explicit opt-in (F-13). Anything else needs "trusted_host": true in the
# profile (or SPECFLOW_TRUSTED_HOSTS=host1,host2), so a typo or a planted config cannot ship your key elsewhere.
KNOWN_HOSTS = {
    "api.anthropic.com", "api.openai.com", "api.deepseek.com", "openrouter.ai", "api.mistral.ai", "api.groq.com",
    "generativelanguage.googleapis.com", "api.together.xyz", "api.fireworks.ai",
    # Alibaba Cloud Model Studio (Qwen): Token Plan, Coding Plan and pay-as-you-go endpoints
    "token-plan.ap-southeast-1.maas.aliyuncs.com", "token-plan.cn-beijing.maas.aliyuncs.com",
    "coding-intl.dashscope.aliyuncs.com", "coding.dashscope.aliyuncs.com",
    "dashscope-intl.aliyuncs.com", "dashscope.aliyuncs.com",
}


def check_url(url, trusted=False):
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    if u.scheme == "http" and host in ("127.0.0.1", "localhost"):
        return
    if u.scheme != "https":
        raise ProviderError("Provider URL must be https (http only for localhost)")
    extra = {h.strip().lower() for h in os.environ.get("SPECFLOW_TRUSTED_HOSTS", "").split(",") if h.strip()}
    if not (trusted or host in KNOWN_HOSTS or host in extra or host.endswith(".maas.aliyuncs.com")):
        raise ProviderError(f"Provider host {host!r} is not a known model API. If it is yours, add \"trusted_host\": true "
                            "to the profile (or list it in SPECFLOW_TRUSTED_HOSTS); your API key would be sent there.")


CUT_OFF_MESSAGE = ("Reply was cut off (too long). A reasoning model spends part of max_tokens on its thinking: raise "
                   "\"max_tokens\" on this profile in specflow.models.json (e.g. 32000), or split the task into smaller pieces.")


def post_json(url, headers, body, timeout, backoff, cancel=None):
    """POST with retries on transient errors. Errors never include the request headers (keys)."""
    data = None
    for attempt in range(4):
        if cancel is not None and cancel.is_set():
            raise ProviderError("Cancelled")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers, method="POST"),
                                        timeout=timeout) as r:
                return json.loads(r.read(5_000_000))
        except urllib.error.HTTPError as e:
            msg = e.read(500).decode("utf-8", "replace")
            if e.code in RETRY_CODES and attempt < 3:
                time.sleep(backoff * 2 ** attempt); continue
            raise ProviderError(f"Provider returned HTTP {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            if attempt < 3:
                time.sleep(backoff * 2 ** attempt); continue
            raise ProviderError("Could not get a valid provider response: " + str(getattr(e, "reason", e))) from None
    return data


def post_stream(url, headers, payload, idle, total, backoff, cancel=None):
    """Streaming POST for /chat/completions servers. Returns the same dict shape as a non-streaming reply, plus `_secs`.

    A stalled connection is noticed after `idle` seconds without a byte (instead of one long read timeout per attempt),
    and a reply that keeps arriving is still stopped after `total` seconds. Retries like post_json."""
    body = json.dumps({**payload, "stream": True, "stream_options": {"include_usage": True}}).encode()
    for attempt in range(4):
        if cancel is not None and cancel.is_set():
            raise ProviderError("Cancelled")
        t0 = time.time()
        text, finish, usage, done = [], None, {}, False
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=idle) as r:
                for raw in r:
                    if cancel is not None and cancel.is_set():
                        raise ProviderError("Cancelled")
                    if time.time() - t0 > total:
                        raise TimeoutError("total time limit")
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        done = True
                        break
                    try:
                        ev = json.loads(chunk)
                    except ValueError:
                        continue
                    if ev.get("usage"):
                        usage = ev["usage"]
                    for ch in ev.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("content"):
                            text.append(d["content"])
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
            if finish is None and not done:
                raise OSError("stream ended early")   # a cut connection must be retried, never returned as a short reply
            return {"choices": [{"message": {"content": "".join(text)}, "finish_reason": finish}], "usage": usage,
                    "_secs": time.time() - t0}
        except urllib.error.HTTPError as e:
            msg = e.read(500).decode("utf-8", "replace")
            if e.code in RETRY_CODES and attempt < 3:
                time.sleep(backoff * 2 ** attempt); continue
            raise ProviderError(f"Provider returned HTTP {e.code}: {msg}") from None
        except ProviderError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            if attempt < 3:
                time.sleep(backoff * 2 ** attempt); continue
            raise ProviderError("Could not get a valid provider response: " + str(getattr(e, "reason", e))) from None
    return {}


class _ApiProvider:
    def __init__(self, key, model, price_in, price_out, budget, url, timeout, backoff, tag, trusted=False, max_calls=None):
        check_url(url, trusted)
        self.max_calls, self.calls, self._calls_lock = max_calls, 0, threading.Lock()
        if not all(math.isfinite(float(x)) and float(x) >= 0 for x in (price_in, price_out)):
            raise ProviderError("Prices must be finite, non-negative numbers")
        self._key, self.model, self.url, self.tag = key, model, url, tag
        self.pin, self.pout, self.budget, self.timeout, self.backoff = price_in, price_out, budget, timeout, backoff

    def _estimate(self, system, prompt, max_tokens):
        return ((len(system) + len(prompt)) / 3) * self.pin / 1e6 + max_tokens * self.pout / 1e6

    def _call(self, system, prompt, max_tokens, send):
        """Reserve, send, settle. Missing usage is billed at the reserved estimate, never as free."""
        with self._calls_lock:   # plan quotas (e.g. a token plan) are counted in calls, not dollars
            if self.max_calls is not None and self.calls >= int(self.max_calls):
                raise ProviderError(f"Call limit reached for this profile ({self.max_calls}). Raise max_calls to continue.")
            self.calls += 1
        est = self._estimate(system, prompt, max_tokens)
        rid = self.budget.admit(est)
        try:
            data = send()
        except ProviderError as e:
            if "HTTP 4" in str(e) and "HTTP 429" not in str(e):
                self.budget.release(rid)   # rejected request: not billed
            else:
                self.budget.record(est, 0, 0, self.tag + " (uncertain)", rid)   # may have been billed
            raise
        return data, est, rid

    def _settle(self, est, rid, tin, tout):
        cost = tin * self.pin / 1e6 + tout * self.pout / 1e6 if (tin or tout) else est
        self.budget.record(cost, tin, tout, self.tag if (tin or tout) else self.tag + " (no usage reported)", rid)


class AnthropicProvider(_ApiProvider):
    name = "anthropic"

    def __init__(self, key, model, price_in, price_out, budget, url="https://api.anthropic.com/v1/messages",
                 timeout=300, backoff=2.0, tag="default", trusted=False, max_calls=None, extra_body=None):
        super().__init__(key, model, price_in, price_out, budget, url, timeout, backoff, tag, trusted, max_calls)
        self.extra_body = dict(extra_body or {})

    def complete(self, system, prompt, cancel=None, max_tokens=16000, **_):
        body = json.dumps({**self.extra_body, "model": self.model, "max_tokens": max_tokens, "system": system,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        headers = {"x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        data, est, rid = self._call(system, prompt, max_tokens,
                                    lambda: post_json(self.url, headers, body, self.timeout, self.backoff, cancel))
        usage = data.get("usage") or {}
        tin, tout = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        self._settle(est, rid, tin, tout)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if data.get("stop_reason") == "max_tokens":
            raise ProviderError(CUT_OFF_MESSAGE)
        if not text.strip():
            raise ProviderError("Provider returned no text")
        return {"text": text, "input_tokens": tin, "output_tokens": tout}


class OpenAICompatProvider(_ApiProvider):
    """Any server speaking the common /chat/completions format (DeepSeek, OpenRouter, local servers…)."""
    name = "openai-compatible"

    def __init__(self, key, model, price_in, price_out, budget, base_url, timeout=300, backoff=2.0, tag="default",
                 trusted=False, max_calls=None, extra_body=None, stream=False, idle=90):
        super().__init__(key, model, price_in, price_out, budget, base_url.rstrip("/") + "/chat/completions",
                         timeout, backoff, tag, trusted, max_calls)
        self.extra_body = dict(extra_body or {})
        self.stream, self.idle = bool(stream), float(idle)

    def complete(self, system, prompt, cancel=None, max_tokens=16000, **_):
        payload = {**self.extra_body, "model": self.model, "max_tokens": max_tokens,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        headers = {"authorization": "Bearer " + self._key, "content-type": "application/json"}
        if self.stream:   # streaming: a stalled call fails after `idle` seconds, not after four full timeouts
            call = lambda: post_stream(self.url, headers, payload, self.idle, self.timeout, self.backoff, cancel)
        else:
            body = json.dumps(payload).encode()
            call = lambda: post_json(self.url, headers, body, self.timeout, self.backoff, cancel)
        data, est, rid = self._call(system, prompt, max_tokens, call)
        usage = data.get("usage") or {}
        tin, tout = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        self._settle(est, rid, tin, tout)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError("Provider reply had an unexpected shape") from None
        if choice.get("finish_reason") == "length":
            raise ProviderError(CUT_OFF_MESSAGE)
        if not text.strip():
            raise ProviderError("Provider returned no text")
        return {"text": text, "input_tokens": tin, "output_tokens": tout}


class FakeProvider:
    """Deterministic provider for tests: responder(prompt, call_number) -> text or Exception."""
    name, model = "fake", "fake"

    def __init__(self, responder):
        self.responder, self.calls, self.kwargs = responder, [], []
        self._lock = threading.Lock()

    def complete(self, system, prompt, cancel=None, max_tokens=16000, **kw):
        with self._lock:
            self.calls.append(prompt); self.kwargs.append(kw); n = len(self.calls)
        r = self.responder(prompt, n)
        if isinstance(r, Exception):
            raise r
        return {"text": r, "input_tokens": 0, "output_tokens": 0}


def missing_env(env=os.environ):
    miss = [k for k in REQUIRED if not env.get(k)]
    if not (env.get("SPECFLOW_API_KEY") or env.get("ANTHROPIC_API_KEY")):
        miss.append("SPECFLOW_API_KEY (or ANTHROPIC_API_KEY)")
    return miss


def from_env(state_dir, env=os.environ):
    """Single-model setup from environment variables. Returns (provider or None, missing_settings)."""
    miss = missing_env(env)
    if miss:
        return None, miss
    try:
        pin, pout, limit = (float(env["SPECFLOW_PRICE_IN_PER_MTOK"]), float(env["SPECFLOW_PRICE_OUT_PER_MTOK"]),
                            float(env["SPECFLOW_BUDGET_USD"]))
        if min(pin, pout) < 0 or limit <= 0:
            raise ValueError
    except ValueError:
        return None, ["SPECFLOW_* price/budget values must be numbers (budget > 0)"]
    key = env.get("SPECFLOW_API_KEY") or env.get("ANTHROPIC_API_KEY")
    try:
        prov = AnthropicProvider(key, env["SPECFLOW_MODEL"], pin, pout, Budget(Path(state_dir) / "usage.json", limit),
                                 url=env.get("SPECFLOW_API_URL", "https://api.anthropic.com/v1/messages"))
    except ProviderError as e:
        return None, [str(e)]
    return prov, []
