# File: routing.py
# Directory: specflow-reference/
"""Per-role model routing: which model writes specs, tests, code, and does the debugging.

Config file `specflow.models.json` in the project root (no secrets in it; keys come from environment
variables named by `key_env`). Profile types:
  anthropic  Anthropic-style API        openai  any OpenAI-compatible API (DeepSeek, OpenRouter, local)
  cli        a command-line agent you are logged into (e.g. `claude -p`), run in an EMPTY scratch folder
             so it can only see the prompt, never your project.
Roles: plan, spec, test, code, debug. `code` escalates to `debug` after `escalate_after` failed attempts."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

import compat
import providers
from providers import Budget, ProviderError

CONFIG_FILE = "specflow.models.json"
ROLES = ("plan", "spec", "test", "code", "debug")
KIND_ROLE = {"spec": "spec", "describe": "spec", "test": "test", "chartest": "test", "code": "code"}

TEMPLATE = {
    "_note": "No keys in this file. key_env names an environment variable. Fill in YOUR model names and prices.",
    "budget_usd": 20,
    "escalate_after": 3,
    "profiles": {
        "strong": {"type": "anthropic", "model": "YOUR-STRONG-MODEL-NAME", "key_env": "ANTHROPIC_API_KEY",
                   "price_in_per_mtok": 0, "price_out_per_mtok": 0, "max_parallel": 6},
        "cheap": {"type": "openai", "base_url": "https://YOUR-PROVIDER/v1", "model": "YOUR-CHEAP-MODEL-NAME",
                  "key_env": "YOUR_PROVIDER_API_KEY", "price_in_per_mtok": 0, "price_out_per_mtok": 0, "max_parallel": 20},
        "subscription-cli": {"type": "cli", "preset": "claude", "model": "", "max_parallel": 2, "max_calls": 200},
        "alibaba-token-plan": {"type": "openai", "base_url": "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1",
                               "model": "qwen3.8-max", "key_env": "ALIBABA_TOKEN_PLAN_API_KEY", "free": True,
                               "price_in_per_mtok": 0, "price_out_per_mtok": 0,
                               "max_parallel": 2, "max_calls": 300, "max_tokens": 32000, "timeout": 600,
                               "_note": "Plan quota, not per-token prices: max_calls caps a run. Check the plan's terms "
                                        "allow automated use before running a batch."},
    },
    "roles": {"plan": "strong", "spec": "strong", "test": "strong", "code": "cheap", "debug": "strong"},
}

# Variables a CLI needs to reach the network through a proxy and trust its certificate (names only, never values).
PROXY_ENV = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
             "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE")

CLI_PRESETS = {  # verify flags against `claude --help` on your machine; update here if they change
    "claude": {"command": ["claude", "-p", "--output-format", "json", "--permission-mode", "dontAsk"],
               "model_flag": "--model", "parse": "claude-json", "env_passthrough": PROXY_ENV},
    # Qwen Code (npm i -g @qwen-code/qwen-code). UNVERIFIED flags: check `qwen --help`, and the endpoint settings go in the
    # profile's "env" (OPENAI_BASE_URL, OPENAI_API_KEY, OPENAI_MODEL).
    "qwen": {"command": ["qwen", "-p"], "model_flag": "--model", "parse": "text", "env_passthrough": PROXY_ENV},
    "custom": {"command": [], "model_flag": "", "parse": "text"},
}


class CliProvider:
    """Runs a CLI agent with the prompt on stdin, in an empty temp folder, no shell, killable."""
    name = "cli"

    def __init__(self, command, model="", model_flag="", parse="text", timeout=900, env_passthrough=(),
                 max_calls=None, budget=None, tag="cli", env=None):
        if not command:
            raise ProviderError("CLI profile needs a command")
        self.command = compat.win_argv(list(command)) + ([model_flag, model] if model and model_flag else [])
        self.model, self.parse, self.timeout, self.max_calls = model or command[0], parse, timeout, max_calls
        self.env_passthrough, self.budget, self.tag, self.calls = tuple(env_passthrough), budget, tag, 0
        self.extra_env = {str(k): str(v) for k, v in (env or {}).items()}   # fixed, non-secret settings (base URL, model)
        self._lock = threading.Lock()

    def _env(self):
        keep = {"PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP",
                "LANG", "LC_ALL", "XDG_CONFIG_HOME"} | set(self.env_passthrough)
        env = {k: v for k, v in os.environ.items() if k in keep}
        env.update(self.extra_env)
        return env

    def complete(self, system, prompt, cancel=None, max_tokens=16000, **_):
        with self._lock:
            if self.max_calls is not None and self.calls >= self.max_calls:
                raise ProviderError(f"CLI call limit reached ({self.max_calls}). Raise max_calls to continue.")
            self.calls += 1
        full = system + "\n\n" + prompt
        scratch = tempfile.mkdtemp(prefix="specflow-cli-")
        try:
            try:
                p = subprocess.Popen(self.command, cwd=scratch, env=self._env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                     **compat.popen_kwargs())
            except FileNotFoundError:
                raise ProviderError(f"Command not found: {self.command[0]}. Install it and log in, then retry.") from None
            end, first = time.time() + self.timeout, True
            while True:
                try:
                    out, err = p.communicate(full if first else None, timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    first = False
                    if time.time() > end or (cancel is not None and cancel.is_set()):
                        compat.kill_tree(p)   # the agent and everything it started (F-05)
                        p.communicate()
                        raise ProviderError("Cancelled" if cancel is not None and cancel.is_set()
                                            else f"CLI agent timed out after {self.timeout}s") from None
            return self._parse(out, err, p.returncode)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _parse(self, out, err, rc):
        if self.parse == "claude-json":
            try:
                d = json.loads(out)
            except ValueError:
                raise ProviderError(f"CLI agent did not return JSON (exit {rc}): {(err or out)[-300:]}") from None
            if d.get("is_error") or rc:
                raise ProviderError("CLI agent reported an error: " + str(d.get("result", ""))[-300:])
            text = d.get("result") or ""
            u = d.get("usage") or {}
            tin = int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0))
            tout, cost = int(u.get("output_tokens", 0)), float(d.get("total_cost_usd") or 0)
        else:
            if rc:
                raise ProviderError(f"CLI agent failed (exit {rc}): {(err or out)[-300:]}")
            text, tin, tout, cost = out, 0, 0, 0.0
        if not text.strip():
            raise ProviderError("CLI agent returned no text")
        if self.budget is not None:  # tracked for visibility; subscriptions are not billed per call
            self.budget.record(0.0, tin, tout, self.tag)
        return {"text": text, "input_tokens": tin, "output_tokens": tout, "estimated_usd": cost}


class _Profile:
    def __init__(self, name, provider, max_parallel, max_tokens=None, max_context_chars=None):
        self.name, self.provider, self.sem = name, provider, threading.BoundedSemaphore(max(1, int(max_parallel)))
        self.max_tokens = max_tokens   # per-profile output limit; None = whatever the caller asks for
        self.max_context_chars = max_context_chars   # per-profile input limit; None = the fleet's default


class Router:
    """Drop-in provider: complete(system, prompt, role=..., attempt=...)."""

    def __init__(self, profiles, roles, escalate_after, budget):
        self.profiles, self.roles, self.escalate_after, self.budget = profiles, roles, int(escalate_after), budget
        self.name, self.model = "router", "mixed"
        self.routes = True

    def profile_for(self, role, attempt=1):
        role = role if role in ROLES else "code"
        if role == "code" and attempt > self.escalate_after and "debug" in self.roles:
            role = "debug"
        return self.profiles[self.roles.get(role) or self.roles["code"]]

    def context_limit(self, role, attempt=1):
        """Characters of required context this role's profile accepts, or None for the fleet default."""
        return self.profile_for(role, attempt).max_context_chars

    def label(self, role, attempt=1):
        p = self.profile_for(role, attempt)
        return f"{p.name} · {p.provider.model}"

    def complete(self, system, prompt, cancel=None, max_tokens=16000, role="code", attempt=1, **_):
        prof = self.profile_for(role, attempt)
        with prof.sem:
            r = prof.provider.complete(system, prompt, cancel=cancel, max_tokens=prof.max_tokens or max_tokens)
        r["profile"] = prof.name
        return r

    def describe(self):
        try:
            by = self.budget.summary().get("by", {})
        except ProviderError:
            by = {}
        return {"roles": {r: {"profile": self.roles[r], "model": self.profiles[self.roles[r]].provider.model,
                              "type": self.profiles[self.roles[r]].provider.name} for r in ROLES if r in self.roles},
                "escalate_after": self.escalate_after,
                "usage_by_profile": by}


def write_template(root):
    p = Path(root) / CONFIG_FILE
    if p.exists():
        raise ValueError(f"{CONFIG_FILE} already exists")
    p.write_text(json.dumps(TEMPLATE, indent=2) + "\n")
    return str(p)


def _num(v, name, problems, positive=False):
    try:
        f = float(v)
        if f != f or f in (float("inf"), float("-inf")) or f < 0 or (positive and f <= 0):
            raise ValueError
        return f
    except (TypeError, ValueError):
        problems.append(f"{name} must be a {'positive ' if positive else ''}number")
        return 0.0


def load(root, state_dir, env=os.environ):
    """Returns (provider or None, problems). Uses specflow.models.json if present, else the single-model env setup."""
    cfg_path = Path(root) / CONFIG_FILE
    if not cfg_path.exists():
        return providers.from_env(state_dir, env)
    try:
        cfg = json.loads(cfg_path.read_text())
    except ValueError as e:
        return None, [f"{CONFIG_FILE} is not valid JSON: {e}"]
    problems, profs = [], {}
    budget_usd = _num(cfg.get("budget_usd"), "budget_usd", problems, positive=True)
    budget = Budget(Path(state_dir) / "usage.json", budget_usd or 1)
    for name, c in (cfg.get("profiles") or {}).items():
        t = c.get("type")
        try:
            if t in ("anthropic", "openai"):
                key = env.get(c.get("key_env", ""))
                if not key:
                    problems.append(f"Profile '{name}': environment variable {c.get('key_env') or '(key_env missing)'} is not set")
                    continue
                free = c.get("free") is True   # plan/subscription quota: prices may be omitted; cap with max_calls
                pin = 0.0 if free and c.get("price_in_per_mtok") is None else _num(c.get("price_in_per_mtok"), f"{name}.price_in_per_mtok", problems)
                pout = 0.0 if free and c.get("price_out_per_mtok") is None else _num(c.get("price_out_per_mtok"), f"{name}.price_out_per_mtok", problems)
                if not c.get("free") and pin == 0 and pout == 0:
                    problems.append(f"Profile '{name}': set real prices (or \"free\": true), otherwise the budget cannot protect you")
                    continue
                if not c.get("model") or str(c["model"]).startswith("YOUR-"):
                    problems.append(f"Profile '{name}': set the model name")
                    continue
                if t == "anthropic":
                    prov = providers.AnthropicProvider(key, c["model"], pin, pout, budget, tag=name,
                                                       trusted=c.get("trusted_host") is True, max_calls=c.get("max_calls"),
                                                       timeout=c.get("timeout", 300), extra_body=c.get("extra_body"),
                                                       **({"url": c["url"]} if c.get("url") else {}))
                else:
                    if not c.get("base_url") or "YOUR-" in c["base_url"]:
                        problems.append(f"Profile '{name}': set base_url")
                        continue
                    prov = providers.OpenAICompatProvider(key, c["model"], pin, pout, budget, c["base_url"], tag=name,
                                                          trusted=c.get("trusted_host") is True, max_calls=c.get("max_calls"),
                                                          timeout=c.get("timeout", 300), extra_body=c.get("extra_body"),
                                                          stream=c.get("stream", False), idle=c.get("idle_timeout", 90))
            elif t == "cli":
                preset = CLI_PRESETS.get(c.get("preset", "custom"))
                if preset is None:
                    problems.append(f"Profile '{name}': unknown preset {c.get('preset')!r}")
                    continue
                command = c.get("command") or preset["command"]
                if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
                    problems.append(f"Profile '{name}': command must be a list of words")
                    continue
                if shutil.which(command[0]) is None:
                    problems.append(f"Profile '{name}': '{command[0]}' is not installed or not on PATH")
                    continue
                prov = CliProvider(command, c.get("model", ""), c.get("model_flag", preset["model_flag"]),
                                   c.get("parse", preset["parse"]), timeout=c.get("timeout", 900),
                                   env_passthrough=tuple(preset.get("env_passthrough", ())) + tuple(c.get("env_passthrough", ())),
                                   max_calls=c.get("max_calls"), budget=budget, tag=name, env=c.get("env"))
            else:
                problems.append(f"Profile '{name}': type must be anthropic, openai or cli")
                continue
        except ProviderError as e:
            problems.append(f"Profile '{name}': {e}")
            continue
        mt = c.get("max_tokens")
        if mt is not None and (not isinstance(mt, int) or isinstance(mt, bool) or not 256 <= mt <= 1_000_000):
            problems.append(f"Profile '{name}': max_tokens must be a whole number between 256 and 1000000")
            continue
        mc = c.get("max_context_chars")
        if mc is not None and (not isinstance(mc, int) or isinstance(mc, bool) or not 10_000 <= mc <= 4_000_000):
            problems.append(f"Profile '{name}': max_context_chars must be a whole number between 10000 and 4000000")
            continue
        profs[name] = _Profile(name, prov, c.get("max_parallel", 4 if t == "cli" else 8), mt, mc)
    roles = dict(cfg.get("roles") or {})
    for r in ("spec", "test", "code"):
        if r not in roles:
            problems.append(f"roles.{r} is missing")
    roles.setdefault("plan", roles.get("spec"))
    for r, pname in roles.items():
        if r not in ROLES:
            problems.append(f"Unknown role '{r}'")
        elif pname not in (cfg.get("profiles") or {}):
            problems.append(f"Role '{r}' uses unknown profile '{pname}'")
        elif pname not in profs:
            pass  # profile problem already reported
    if problems:
        return None, problems
    return Router(profs, roles, cfg.get("escalate_after", 3), budget), []
