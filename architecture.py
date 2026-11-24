# File: architecture.py
# Directory: specflow-reference/
"""Architecture templates and the "bring your own architecture" brief.

Default: Rust modular monolith, loosely coupled MVC, Turso. Other built-ins: static site + CI/CD on free
hosting. Anything else: copy the export prompt into the AI chat where you discussed the architecture, paste
its JSON answer back. The brief changes the planning rules, the stack line in every spec, the default
performance budget, and may PROPOSE extra check commands, which only run after you approve them
(saved to specflow.checks.json in your project)."""
from __future__ import annotations

import json
from pathlib import Path
import re

CHECKS_FILE = "specflow.checks.json"
SLUG = re.compile(r"[a-z][a-z0-9-]{1,40}")
# {test}: the test file's repository path. {test_name}: its file name only (for runners such as vitest whose
# filter matches paths relative to the app, not the repository).
PLACEHOLDERS = ("{test}", "{test_name}")
BUILTIN_CHECKS = ("python-test", "cargo-test", "cargo-check", "node-test", "none")
RUNS_ON = ("server", "browser", "build", "ci", "edge", "cli", "worker", "database")

TEMPLATES = {
    "rust-modular-monolith": {
        "title": "Rust modular monolith · Turso · loosely coupled MVC (default)",
        "stack": {"backend": "rust", "database": "turso", "frontend": "htmx+js"},
        "frontend_choices": ["htmx+js", "spa-js"],
        "performance": {"hardware": "laptop, 16 GB RAM, 8 cores", "concurrent_users": 50, "latency_p95_ms": 200,
                        "memory_mb": 512, "rule": "Use every core and byte only where it pays; otherwise do less work."},
        "rules": [
            "Modular monolith with loose-boundary MVC: each module owns a folder with its models (data + rules), controllers "
            "(request handling) and views (templates or JSON); modules talk only through the public functions listed in their specs.",
            "Each module is a Cargo workspace crate; each product is a thin binary crate depending on a subset of module crates, "
            "so any subset of modules can ship as a sister product.",
            "Database: Turso, latest stable release, version pinned in the manifest; one migrations folder per module; a small shared connection pool.",
            "Multi-threaded async runtime sized to the cores; blocking or CPU-heavy work off the async threads; data-parallel "
            "loops only above a stated size threshold; bounded queues only.",
            "Checks: cargo-test per file (one integration test file per source file, unique test names), cargo-check for manifests.",
        ],
    },
    "static-site-cicd": {
        "title": "Static site + CI/CD on free hosting (GitHub Pages / Cloudflare Pages)",
        "stack": {"backend": "static site generator (build step only)", "database": "content files in the repo (Markdown + front matter)",
                  "frontend": "static HTML/CSS + minimal JS"},
        "frontend_choices": [],
        "performance": {"hardware": "free CI runner and CDN edge", "concurrent_users": 10000, "latency_p95_ms": 100,
                        "memory_mb": 256, "rule": "No server at runtime; do work once at build time; ship the fewest bytes."},
        "rules": [
            "No runtime server: pages are built in CI and served from the host's CDN. Anything dynamic is either done at build "
            "time or by small client-side JS.",
            "Modules: content (posts, pages, front matter schema), build (generator config, templates, asset pipeline), "
            "admin (post management script: create/edit/publish posts as files and commit them), deploy (CI workflow).",
            "Post management script must work offline on the founder's machine and only touch content files; publishing = commit + push.",
            "CI: one workflow that builds on push to main and deploys to the chosen host; build must fail on broken links or invalid front matter.",
            "Respect free-tier limits (build minutes, file count, bandwidth) and state them in the deploy module's spec.",
            "Checks: unit tests for scripts (python-test or node-test); a full site build as an approved custom check if available.",
        ],
    },
}
DEFAULT = "rust-modular-monolith"

BRIEF_FIELDS = {
    "name": str, "summary": str, "components": list, "languages": list, "data": str, "hosting": str,
    "build_and_ci": list, "module_boundaries": list, "testing": str, "constraints": list,
    "performance": dict, "non_goals": list, "open_questions": list, "proposed_checks": list,
}


def export_prompt(context: str = "") -> str:
    """Prompt the founder pastes into the AI chat where the architecture was discussed."""
    schema = {
        "name": "short-slug-like-name", "summary": "2-3 sentences: what is built and how it runs",
        "components": [{"name": "post-admin", "responsibility": "create/edit/publish posts", "tech": "Python 3.12 script",
                        "runs_on": "cli"}],
        "languages": ["python", "javascript"], "data": "where data lives and in what format",
        "hosting": "where it runs and is deployed, including free-tier limits",
        "build_and_ci": ["each build/deploy step in order"],
        "module_boundaries": ["module -> what it owns; which modules it may use"],
        "testing": "how each kind of file is tested",
        "constraints": ["hard limits: cost, free tiers, offline use, privacy, devices"],
        "performance": {"hardware": "...", "concurrent_users": 1000, "latency_p95_ms": 100, "memory_mb": 256,
                        "rule": "one sentence efficiency rule"},
        "non_goals": ["things deliberately not built"], "open_questions": ["anything still undecided"],
        "proposed_checks": [{"name": "site-build", "argv": ["npx", "@11ty/eleventy", "--dryrun"], "per_file": False,
                             "why": "fails on broken templates"}],
    }
    return f"""We discussed a software architecture earlier in this chat. Summarise THE ARCHITECTURE WE AGREED ON (not a new
one) for a planning tool called SpecFlow. Return ONLY one JSON object with exactly these keys:

{json.dumps(schema, indent=1)}

Rules:
- Be concrete: name languages, frameworks, versions if decided, hosting, CI service, data formats.
- "runs_on" must be one of: {", ".join(RUNS_ON)}.
- "proposed_checks": commands that verify the project automatically (tests, build, lint). Each "argv" is a list of words
  (no shell features like pipes, &&, or $VARS). Use "{{test}}" as a word if the command runs one test file. Leave the list
  empty if unsure. The founder approves every command before it runs.
- Put anything not yet decided in "open_questions" instead of guessing.
- The founder is a non-engineer; keep "summary" plain-language.
{("Extra context from the founder:" + chr(10) + context[:4000]) if context else ""}"""


def _check_entry(c, errs):
    if not isinstance(c, dict) or not SLUG.fullmatch(str(c.get("name", ""))) or c["name"] in BUILTIN_CHECKS:
        errs.append(f"proposed check needs a new lowercase name: {c!r:.80}")
        return None
    argv = c.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
        errs.append(f"check {c['name']}: argv must be a non-empty list of words"); return None
    bad = [a for a in argv if re.search(r"[|;&`$<>]|\$\(", a)]
    if bad:
        errs.append(f"check {c['name']}: shell features are not allowed ({bad[0]!r})"); return None
    suite = c.get("suite_argv")
    if suite is not None:   # the whole-project form of a per-file check, run at checkpoints
        if (not isinstance(suite, list) or not suite or not all(isinstance(a, str) and a for a in suite)
                or any(re.search(r"[|;&`$<>]|\$\(", a) or a in PLACEHOLDERS for a in suite)):
            errs.append(f"check {c['name']}: suite_argv must be a list of plain words"); return None
    out = {"name": c["name"], "argv": argv, "per_file": bool(c.get("per_file")) or any(a in PLACEHOLDERS for a in argv),
           "why": str(c.get("why", ""))[:200]}
    if suite:
        out["suite_argv"] = suite
    return out


def validate_brief(brief) -> dict:
    if not isinstance(brief, dict):
        raise ValueError("Architecture must be one JSON object")
    errs = []
    unknown = set(brief) - set(BRIEF_FIELDS)
    if unknown:
        errs.append("unknown keys: " + ", ".join(sorted(unknown)))
    for k, t in BRIEF_FIELDS.items():
        brief.setdefault(k, t())
        if not isinstance(brief[k], t):
            errs.append(f"{k} must be a {t.__name__}")
    if not brief["summary"].strip() or not brief["components"]:
        errs.append("summary and at least one component are required")
    for c in brief["components"] if isinstance(brief["components"], list) else []:
        if not isinstance(c, dict) or not c.get("name") or c.get("runs_on") not in RUNS_ON:
            errs.append(f"component needs a name and runs_on in {RUNS_ON}: {c!r:.80}")
    checks = []
    for c in brief["proposed_checks"] if isinstance(brief["proposed_checks"], list) else []:
        e = _check_entry(c, errs)
        if e:
            checks.append(e)
    if errs:
        raise ValueError("Architecture has problems:\n- " + "\n- ".join(errs[:30]))
    brief["proposed_checks"] = checks
    brief["name"] = re.sub(r"[^a-z0-9-]+", "-", (brief["name"] or "custom").lower()).strip("-")[:40] or "custom"
    return brief


def from_brief(brief: dict) -> dict:
    """Turn a validated brief into a template-shaped dict."""
    langs = ", ".join(map(str, brief["languages"])) or "as described"
    rules = [f"Architecture: {brief['summary']}"]
    rules += [f"Component {c['name']} ({c.get('tech', '')}, runs on {c['runs_on']}): {c.get('responsibility', '')}" for c in brief["components"]]
    rules += [f"Module boundary: {m}" for m in brief["module_boundaries"]]
    rules += [f"Build/CI step: {s}" for s in brief["build_and_ci"]]
    rules += [f"Constraint: {s}" for s in brief["constraints"]]
    rules += [f"Non-goal: {s}" for s in brief["non_goals"]]
    if brief["testing"]:
        rules.append("Testing: " + brief["testing"])
    if brief["open_questions"]:
        rules.append("Still open (do not guess; plan around them): " + "; ".join(map(str, brief["open_questions"])))
    perf = {k: v for k, v in brief["performance"].items() if k in ("hardware", "concurrent_users", "latency_p95_ms", "memory_mb", "rule")}
    return {"title": f"Custom: {brief['name']}", "stack": {"backend": langs, "database": brief["data"] or "as described",
            "frontend": next((c.get("tech", "") for c in brief["components"] if c["runs_on"] == "browser"), "as described") or "as described"},
            "frontend_choices": [], "performance": perf, "rules": rules, "hosting": brief["hosting"]}


def resolve(arch: dict | None) -> dict:
    """arch = {"template": id} or {"template": "custom", "brief": {...}} -> template dict."""
    arch = arch or {}
    if arch.get("template") == "custom":
        return from_brief(validate_brief(json.loads(json.dumps(arch.get("brief") or {}))))
    return TEMPLATES.get(arch.get("template") or DEFAULT, TEMPLATES[DEFAULT])


# ---------- founder-approved custom checks ----------
def load_checks(root) -> dict:
    p = Path(root) / CHECKS_FILE
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except ValueError:
        return {}
    out, errs = {}, []
    for c in data.get("checks", []):
        e = _check_entry(c, errs)
        if e:
            out[e["name"]] = e
    return out


def approve_checks(root, checks: list[dict]) -> dict:
    errs, clean = [], []
    for c in checks:
        e = _check_entry(c, errs)
        if e:
            clean.append(e)
    if errs:
        raise ValueError("; ".join(errs))
    p = Path(root) / CHECKS_FILE
    have = load_checks(root)
    for c in clean:
        have[c["name"]] = c
    p.write_text(json.dumps({"_note": "Commands SpecFlow may run as checks. Approved by the founder. No shell.",
                             "checks": list(have.values())}, indent=2) + "\n")
    return {"approved": [c["name"] for c in clean], "file": str(p)}
