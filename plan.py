# File: plan.py
# Directory: specflow-reference/
"""Workflow 1: unstructured idea -> brief -> founder decisions -> project plan -> 1:1 file specs.

The plan (specflow.plan.json) is the single structured schema every other part reads:
modules (loose-boundary, enabling sister products), files (each with a 1:1 spec and test),
dependencies, products, and ADRs."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sys

import compat
import protocol
import architecture as archlib
from studio import safe_path, safe_prefix

PLAN_FILE = "specflow.plan.json"
SPEC_FORMAT_MARK = "<!-- spec-format: 3 -->"
SPEC_FORMAT_V2 = "<!-- spec-format: 2 -->"
WEB_EXT = {".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".css"}
DB_WORDS = re.compile(r"(?i)\b(database|db|sql|query|queries|turso|table|tables)\b")
VAGUE_PERF = re.compile(r"(?i)\b(fast|quick|quickly|efficient|efficiently|optimi[sz]ed|performant|lightweight)\b")
DEFAULT_PERF = {"hardware": "laptop, 16 GB RAM, 8 cores", "concurrent_users": 50, "latency_p95_ms": 200,
                "memory_mb": 512, "rule": "Use every core and byte only where it pays; otherwise do less work."}
SPEC_SECTIONS = ("Metadata & Governance", "Requirements", "Data Shapes", "Public Interface", "Private Helpers",
                 "Module Links", "Dependencies & Side Effects", "Performance & Resources", "Acceptance Examples")
LEGACY_SECTIONS = ("Metadata & Governance", "Requirements & Domain Invariants", "Protocol / UI/UX Contract",
                   "Core Logic & Typed Function Signatures", "Inter-Module Communication", "Dependency Manifest",
                   "Performance Strategy", "Resource Efficiency Strategy")
PLACEHOLDER = "_(to be written)_"
FRONTENDS = ("htmx+js", "spa-js")

# Registered check templates: the plan picks a name; it never supplies a command. {test} is a validated path.
CHECKS = {
    "python-test": lambda test: [sys.executable, "-B", "-m", "unittest", "discover", "-q",
                                  "-s", str(Path(test).parent), "-p", Path(test).name],
    "cargo-test": lambda test: ["cargo", "test", "--quiet", "--test", Path(test).stem],
    "cargo-check": lambda test: ["cargo", "check", "--quiet"],
    "node-test": lambda test: ["node", "--test", test],
    "none": None,
}
def checks_for(root) -> dict:
    """Built-in checks plus the founder-approved custom checks of this project."""
    out = dict(CHECKS)
    py = compat.project_settings(root)["python"] if root is not None else ""
    if py:   # the project's own interpreter / venv (F-16)
        out["python-test"] = lambda test: [py, "-B", "-m", "unittest", "discover", "-q",
                                           "-s", str(Path(test).parent), "-p", Path(test).name]
    for name, c in archlib.load_checks(root).items():
        out[name] = (lambda argv: (lambda test: [str(test) if a == "{test}" else Path(str(test)).name if a == "{test_name}"
                                                 else a for a in argv]))(c["argv"])
    return out


def suite_for(root) -> dict:
    out = dict(SUITE)
    py = compat.project_settings(root)["python"] if root is not None else ""
    if py:
        out["python-test"] = [py, "-B", "-m", "unittest", "discover", "-q", "-s", "tests"]
    for name, c in archlib.load_checks(root).items():
        if not c["per_file"]:
            out[name] = list(c["argv"])
        elif c.get("suite_argv"):   # per-file checks run only their own test; checkpoints run the whole suite
            out[name] = list(c["suite_argv"])
    return out


SUITE = {"python-test": [sys.executable, "-B", "-m", "unittest", "discover", "-q", "-s", "tests"],
         "cargo-test": ["cargo", "test", "--quiet"], "cargo-check": ["cargo", "check", "--quiet"],
         "node-test": ["node", "--test"]}

VOICE = ("The founder often dictates by voice: expect run-on sentences, misheard words (e.g. 'Tarso' means Turso, "
         "'speak file' means spec file), and non-technical phrasing. Interpret intent; never invent requirements "
         "they did not express; list anything ambiguous as a question instead of guessing.")


def brief_prompt(idea: str, project_context: str = "") -> str:
    return f"""You are a senior product engineer turning a founder's raw idea into a structured brief.
{VOICE}

Return ONLY one JSON object:
{{"title": str, "problem": str, "outcome": str, "user_journey": [str], "business_rules": [str],
  "edge_cases": [str], "ui_expectations": [str],
  "questions": [{{"id": "q1", "question": str, "why_it_matters": str,
                 "options": [{{"label": str, "tradeoff": str}}], "recommended": str}}]}}
Include a question on expected users, devices and data size if the idea does not say (they set the performance budget).
Ask 5 to 7 questions: only decisions that change architecture, data, cost, or user experience.
Write options in plain language for a non-engineer; put the recommended option first.

Existing project context (may be empty):
{project_context[:6000]}

Founder's idea:
{idea[:20000]}"""


def blueprint_prompt(brief: dict, answers: dict, architecture: dict, frontend: str = "",
                     existing_plan: dict | None = None, root=None) -> str:
    tpl = archlib.resolve(architecture)
    stack = dict(tpl["stack"])
    if frontend and frontend in tpl["frontend_choices"]:
        stack["frontend"] = frontend
    checks = [c for c in (checks_for(root) if root else CHECKS) if c != "none"]
    rust = architecture.get("template", archlib.DEFAULT) == archlib.DEFAULT
    ex = ("crates/core", "crates/billing", "crates/billing/src/invoice.rs", "crates/billing/tests/invoice.rs", "cargo-test") \
        if rust else ("content", "admin", "admin/new_post.py", "tests/test_new_post.py", "python-test")
    example = {
        "project": {"name": "acme", "summary": "...", "stack": stack, "architecture": architecture,
                    "performance": dict(tpl["performance"])},
        "modules": [{"id": "core", "title": "Core", "summary": "...", "path": ex[0], "depends_on": []},
                    {"id": "feature", "title": "Feature", "summary": "...", "path": ex[1], "depends_on": ["core"]}],
        "files": [{"path": ex[2], "module": "feature", "purpose": "one sentence", "test": ex[3], "check": ex[4],
                   "depends_on": []}],
        "products": [{"id": "full", "title": "Full product", "modules": ["core", "feature"]}],
        "adrs": [{"id": "0001", "title": "...", "context": "...", "decision": "...", "consequences": "..."}],
    }
    arch_rules = "\n".join("- " + r for r in tpl["rules"])
    return f"""You are the software architect. Produce the complete project plan as ONE JSON object shaped like this example:
{json.dumps(example, indent=1)}

Architecture: {tpl["title"]}. Keep project.architecture exactly as given. Follow these architecture rules:
{arch_rules}

General rules (all architectures):
- Each module owns a folder ("path"); every file lives under its module path. Product ids are lowercase slugs.
- A file may depend only on files in its own module or in modules listed in its module's depends_on (no cycles).
  This is what lets any subset of modules ship as a sister product.
- One source file per entry. Every source file gets exactly one test file and one check from: {", ".join(checks)}, or "none" for files that cannot be unit-tested (templates, styles, config, CI workflow files).
- Files that change together as one unit may declare an optional "group" (lowercase slug, 2-8 files, same module, all new): grouped files are written together as one job per phase (spec, test, code) and integrated as one commit, with a shared preimage packet — one stale file rejects the whole group. Only group files that genuinely change as one unit.
- Keep files small and single-purpose (target under 300 lines) so one agent can write each in one pass.
- Stack: {stack["backend"]} · data: {stack["database"]} · frontend: {stack["frontend"]}. Pin exact versions of every tool and library in the manifests; use the latest stable releases.
- Include build manifests and config files as files with check "none".
- project.performance: start from the example values and adjust to the founder's answers (users, devices, data size).
- products: offer at least the full product; add sister products only if the brief suggests them.
{"- This plan EXTENDS the existing plan below; keep existing file paths unchanged." if existing_plan else ""}

Brief:
{json.dumps(brief, indent=1)[:20000]}

Founder decisions (question id -> chosen option):
{json.dumps(answers, indent=1)[:6000]}
{("Existing plan:" + chr(10) + json.dumps(existing_plan)[:30000]) if existing_plan else ""}"""


def spec_path(file_path: str, root=None) -> str:
    """Where a file's 1:1 spec lives. The folder comes from compat.spec_dir (one source of truth, F-15)."""
    return f"{compat.spec_dir(root)}/{file_path}.spec.md"


# Multi-file job groups (Fleet, P1): a group is a declared set of files that change as one
# unit. Each member keeps its own 1:1 spec and test; the group only changes how jobs run:
# one job per phase (spec, test, code) writes all members together and integrates them as
# one commit. One-file-per-job stays the default; a group is opt-in, declared in the plan.
GROUP_SLUG = re.compile(r"[a-z][a-z0-9-]{1,40}")
MAX_GROUP_FILES = 8


def group_of(f: dict) -> str | None:
    return f.get("group") or None


def group_files(plan: dict, group: str) -> list[dict]:
    return [f for f in plan.get("files", []) if f.get("group") == group]


def group_job_id(kind: str, group: str) -> str:
    return f"group:{kind}:{group}"


def file_job_id(kind: str, path: str, plan: dict | None = None) -> str:
    """The job id that writes `path` in phase `kind`: the group job if the file is grouped,
    otherwise the usual per-file job id."""
    if plan:
        for f in plan.get("files", []):
            if f["path"] == path and f.get("group"):
                return group_job_id(kind, f["group"])
    return f"{kind}:{path}"


def parse_json_reply(text):
    """One complete JSON object; chat prose around it (or around a single ```json block) is tolerated."""
    if isinstance(text, str):
        try:
            v = protocol.json_object(text)
        except ValueError as first:
            blocks = re.findall(r"^(`{3,})(?:json)?[ \t]*\n(.*?)\n\1[ \t]*$", text, re.M | re.S)
            if len(blocks) == 1:
                v = protocol.json_object(blocks[0][1])
            elif not blocks and "{" in text and "}" in text:
                v = protocol.json_object(text[text.index("{"):text.rindex("}") + 1])
            else:
                raise first
        return parse_json_reply(v)
    v = text
    if not isinstance(v, dict):
        raise ValueError("Expected one JSON object")
    return v


def _cycle(nodes: dict[str, list[str]]) -> list[str] | None:
    state, path = {}, []

    def visit(n):
        state[n] = 1
        path.append(n)
        for d in nodes.get(n, []):
            if state.get(d) == 1:
                return path[path.index(d):] + [d]
            if not state.get(d):
                r = visit(d)
                if r:
                    return r
        state[n] = 2
        path.pop()
        return None

    for n in nodes:
        if not state.get(n):
            r = visit(n)
            if r:
                return r
    return None


def validate(plan: dict, root: Path) -> dict:
    """Normalize and validate. Raises ValueError with every problem listed (plain language)."""
    errs = []
    if not isinstance(plan, dict):
        raise ValueError("Plan must be a JSON object")
    proj = plan.setdefault("project", {})
    try:
        proj["spec_dir"], proj["docs_dir"] = compat.spec_dir(root), compat.docs_dir(root)
    except ValueError as e:
        errs.append(str(e))
        proj.setdefault("spec_dir", "Docs/specs"); proj.setdefault("docs_dir", "Docs")
    arch = proj.setdefault("architecture", {"template": archlib.DEFAULT})
    try:
        tpl = archlib.resolve(arch)
    except ValueError as e:
        errs.append(str(e)); tpl = archlib.TEMPLATES[archlib.DEFAULT]
    stack = proj.setdefault("stack", {})
    for k, v in tpl["stack"].items():
        stack.setdefault(k, v)
    if tpl["frontend_choices"] and stack["frontend"] not in tpl["frontend_choices"]:
        errs.append(f"frontend must be one of {tpl['frontend_choices']}")
    perf = proj.setdefault("performance", {})
    if not isinstance(perf, dict):
        errs.append("project.performance must be an object")
    else:
        for k, v in {**DEFAULT_PERF, **tpl["performance"]}.items():
            perf.setdefault(k, v)
    known_checks = checks_for(root)
    mods = plan.setdefault("modules", [])
    files = plan.setdefault("files", [])
    plan.setdefault("products", [])
    plan.setdefault("adrs", [])
    mid = {}
    for m in mods:
        if not isinstance(m, dict) or not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", str(m.get("id", ""))):
            errs.append(f"Module id must be lowercase letters/digits/dashes: {m!r:.80}")
            continue
        if m["id"] in mid:
            errs.append(f"Duplicate module {m['id']}")
        m.setdefault("depends_on", [])
        m.setdefault("title", m["id"])
        if m.get("path"):
            try:
                m["path"] = m["path"].rstrip("/")
                safe_prefix(m["path"])
            except ValueError as e:
                errs.append(f"Module {m['id']} path: {e}")
        mid[m["id"]] = m
    for m in mid.values():
        for d in m["depends_on"]:
            if d not in mid:
                errs.append(f"Module {m['id']} depends on unknown module {d}")
    c = _cycle({k: v["depends_on"] for k, v in mid.items()})
    if c:
        errs.append("Module dependency cycle: " + " -> ".join(c))
    reach = {}

    def allowed(m):
        if m not in reach:
            reach[m] = {m}
            for d in mid[m]["depends_on"]:
                if d in mid:
                    reach[m] |= allowed(d)
        return reach[m]

    fmap, owned = {}, set()
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str):
            errs.append(f"File entry needs a path: {f!r:.80}")
            continue
        p = f["path"]
        try:
            safe_path(root, p)
        except ValueError as e:
            errs.append(f"{p}: {e}")
            continue
        if p.casefold() in owned:
            errs.append(f"{p} is listed twice (each file has exactly one owner)")
        owned.add(p.casefold())
        if f.get("module") not in mid:
            errs.append(f"{p}: unknown module {f.get('module')!r}")
        elif mid[f["module"]].get("path") and not p.startswith(mid[f["module"]]["path"].rstrip("/") + "/"):
            errs.append(f"{p}: must live under module folder {mid[f['module']]['path']}")
        f.setdefault("purpose", "")
        f.setdefault("depends_on", [])
        f.setdefault("check", "none")
        f.setdefault("existing", False)
        f.setdefault("spec_existing", False)
        f["spec"] = f.get("spec") or spec_path(p, root)
        if f["check"] not in known_checks:
            errs.append(f"{p}: check must be one of {list(known_checks)} (approve custom checks first)")
        if f["check"] != "none":
            if not f.get("test"):
                errs.append(f"{p}: needs a test file for check {f['check']}")
        for k in ("spec", "test"):
            if f.get(k):
                try:
                    safe_path(root, f[k])
                except ValueError as e:
                    errs.append(f"{p} {k}: {e}")
        fmap[p] = f
    for p, f in fmap.items():
        for d in f["depends_on"]:
            if d not in fmap:
                errs.append(f"{p} depends on unlisted file {d}")
            elif f.get("module") in mid and fmap[d].get("module") not in allowed(f["module"]):
                errs.append(f"{p} (module {f['module']}) may not use {d} (module {fmap[d]['module']}): "
                            f"add the module dependency or move the file")
    # Multi-file job groups: a declared, coherent file set that is written together.
    # Same module only (versions and acceptance are per module), 2-8 files, all new, and
    # distinct spec/test paths so one job never writes the same file twice.
    groups: dict[str, list[dict]] = {}
    for f in fmap.values():
        g = f.get("group")
        if g is None:
            continue
        if not isinstance(g, str) or not GROUP_SLUG.fullmatch(g):
            errs.append(f"{f['path']}: group must be a lowercase slug (letters, digits, dashes): {g!r}")
            continue
        groups.setdefault(g, []).append(f)
    for g, members in groups.items():
        if len(members) < 2:
            errs.append(f"Group {g!r} needs at least 2 files (one file needs no group)")
        if len(members) > MAX_GROUP_FILES:
            errs.append(f"Group {g!r} has {len(members)} files; at most {MAX_GROUP_FILES} may change together")
        if len({m["module"] for m in members}) > 1:
            errs.append(f"Group {g!r} spans modules {[m['module'] for m in members]}; a group must live in one module")
        if any(m.get("existing") for m in members):
            errs.append(f"Group {g!r} contains an existing file; groups are for new files only")
        if len({m["spec"] for m in members}) != len(members):
            errs.append(f"Group {g!r}: members must have distinct spec files")
        tests = [m.get("test") for m in members if m.get("test")]
        if len(tests) != len(set(tests)):
            errs.append(f"Group {g!r}: members must have distinct test files")
    c = _cycle({p: [d for d in f["depends_on"] if d in fmap] for p, f in fmap.items()})
    if c:
        errs.append("File dependency cycle: " + " -> ".join(c))
    stems = {}
    for p, f in fmap.items():
        if f["check"] == "cargo-test" and f.get("test"):
            st = Path(f["test"]).stem
            if st in stems:
                errs.append(f"Rust test name '{st}' is used by {stems[st]} and {p}; test file names must be unique")
            stems[st] = p
    pids = set()
    for pr in plan["products"]:
        if not isinstance(pr, dict) or not archlib.SLUG.fullmatch(str(pr.get("id", ""))) or pr["id"] in pids:
            errs.append(f"Product needs a unique lowercase id (letters, digits, dashes): {pr!r:.80}")
            continue
        pids.add(pr["id"])
        for m in pr.get("modules", []):
            if m not in mid:
                errs.append(f"Product {pr['id']}: unknown module {m}")
    if errs:
        raise ValueError("Plan has problems:\n- " + "\n- ".join(errs[:60]))
    return plan


def load(root: Path) -> dict | None:
    p = Path(root) / PLAN_FILE
    return json.loads(compat.read_text(p)) if p.exists() else None


SPEC_GUIDE = """SPEC FORMAT (keep these exact '## ' headings, in this order):
## Metadata & Governance      (already filled; add nothing unless needed)
## Requirements               one line each: '- R1: <one testable statement>' . Number R1, R2, ... Add '- Non-goal: ...' lines.
## Data Shapes               every struct/table/message/enum this file defines or exchanges: field names, types, allowed values, units.
## Public Interface          one '### `name`' block per PUBLIC function/type/route/component, each with exactly these lines:
   - Signature: `<full typed signature>`
   - Purpose: <one sentence>
   - Inputs: <each parameter: meaning, valid range, what happens at the limits>
   - Returns: <exact output shape and meaning>
   - Errors: <each failure: condition -> exact error/behaviour>  (write 'none' only if truly impossible)
   - Side effects: <reads/writes/network/state, or 'none'>
   - Performance: <time and memory complexity AND the largest expected input, e.g. 'O(n log n) time, O(n) memory, n up to 100,000'>
   - Hot path: <yes if called per request / in a loop / on large data, otherwise no>
   - Queries: <ONLY if it touches the database: queries per call, indexes used, how N+1 is avoided>
   - Covers: R1, R2, P1
   then a markdown table '| input | expected output |' with AT LEAST 3 rows: typical, boundary, and failure cases.
   If the file has no public functions (template, style, config) write 'No public interface' and explain what it contains.
## Private Helpers            only helpers whose behaviour is non-obvious; the coder may add others but must not change the public interface.
## Module Links              for each upstream file: which exact functions this file calls and why; for each downstream file: which functions it must expose to them.
## Dependencies & Side Effects   allowed packages (nothing else), files/network/env touched, global state (prefer none).
## Performance & Resources    the project's PERFORMANCE BUDGET (in your context) applied to THIS file:
   - Concurrency: <how work is spread over cores: threads / async / worker pool sized to cores / none, and WHY; parallelise only work big enough to pay for the overhead; name the threshold>
   - Memory: <peak memory bound; what is streamed, paged, cached, or capped; no unbounded queues or collections>
   - P1: <measurable limit with a number, e.g. 'listing 10,000 rows takes at most 50 ms and 20 MB'>   (P2, P3 ... as needed; each must be covered by a function's Covers:)
   - Payload: <web files only: bytes sent, what runs in the browser vs the server, caching headers>
   - or one line 'Not performance-sensitive: <reason>' for templates/config/constants.
## Acceptance Examples       2-5 end-to-end scenarios in plain words, naming the R-ids they prove.
Every requirement R-id must be covered by at least one function (Covers:) or one acceptance example. Be concrete; no vague words like 'appropriate' or 'handle errors'."""


def perf_line(plan: dict) -> str:
    b = {**DEFAULT_PERF, **(plan.get('project', {}).get('performance') or {})}
    return (f"{b['hardware']}; ~{b['concurrent_users']} concurrent users; p95 latency {b['latency_p95_ms']} ms; "
            f"memory {b['memory_mb']} MB; {b['rule']}")


def spec_skeleton(f: dict, plan: dict) -> str:
    mod = next(m for m in plan["modules"] if m["id"] == f["module"])
    files = {g["path"]: g for g in plan["files"]}
    used_by = [g for g in plan["files"] if f["path"] in g["depends_on"]]
    up = "\n".join(f"- `{d}` — {files[d]['purpose']}" for d in f["depends_on"] if d in files) or "- (nothing)"
    down = "\n".join(f"- `{g['path']}` — {g['purpose']}" for g in used_by) or "- (nothing yet)"
    meta = (f"- File: `{f['path']}`\n- Module: **{mod['id']}** — {mod.get('summary', '')}\n- Purpose: {f['purpose']}\n"
            f"- Test: `{f.get('test') or 'n/a'}` · Check: `{f['check']}`\n- Stack: {plan['project']['stack']['backend']} / "
            f"{plan['project']['stack']['database']} / {plan['project']['stack']['frontend']}\n"
            f"- Performance budget: {perf_line(plan)}")
    links = f"Upstream (this file uses):\n{up}\n\nDownstream (these files use this one):\n{down}\n\n{PLACEHOLDER}"
    pre = {"Metadata & Governance": meta, "Module Links": links}
    body = "".join(f"\n## {s}\n\n{pre.get(s, PLACEHOLDER)}\n" for s in SPEC_SECTIONS)
    return f"# Spec: `{f['path']}`\n\n{SPEC_FORMAT_MARK}\n{body}"


def _section(text: str, name: str) -> str:
    m = re.search(rf"^## {re.escape(name)}\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def interface_digest(text: str) -> str:
    """Contracts without examples: data shapes plus each function's signature, returns, errors."""
    if SPEC_FORMAT_MARK not in text and SPEC_FORMAT_V2 not in text:
        return (_section(text, "Core Logic & Typed Function Signatures") + "\n" +
                _section(text, "Inter-Module Communication")).strip()
    keep = [ln for ln in _section(text, "Public Interface").splitlines()
            if ln.startswith(("### ", "- Signature", "- Returns", "- Errors", "- Performance", "- Hot path"))]
    return (("Data shapes:\n" + _section(text, "Data Shapes") + "\n\n") if _section(text, "Data Shapes") else "") + "\n".join(keep)


def spec_problems(text: str) -> list[str]:
    v3 = SPEC_FORMAT_MARK in text
    if not v3 and SPEC_FORMAT_V2 not in text:  # specs written under the older 8-section template
        probs = [f"missing section: {s}" for s in LEGACY_SECTIONS if f"## {s}" not in text]
        if PLACEHOLDER in text:
            probs.append("still has unwritten placeholder sections")
        if len(text) < 600:
            probs.append("too short to be a usable spec")
        return probs
    probs = [f"missing section: {s}" for s in SPEC_SECTIONS if f"## {s}" not in text]
    if PLACEHOLDER in text:
        probs.append("still has unwritten placeholder sections")
    if probs:
        return probs
    reqs = re.findall(r"^- (R\d+):\s*\S", _section(text, "Requirements"), re.M)
    if not reqs:
        probs.append("Requirements: write at least one line like '- R1: <testable statement>'")
    iface = _section(text, "Public Interface")
    acc = _section(text, "Acceptance Examples")
    covered = set(re.findall(r"R\d+", acc))
    pcovered, perf = set(), _section(text, "Performance & Resources")
    perf_ids = re.findall(r"^- (P\d+):\s*\S", perf, re.M)
    exempt = bool(re.search(r"(?i)not performance-sensitive:\s*\S", perf))
    if v3 and not exempt:
        if not re.search(r"^- Concurrency:\s*\S.{9,}", perf, re.M):
            probs.append("Performance & Resources: add '- Concurrency:' (how work uses the cores, or why it stays single-threaded)")
        if not re.search(r"^- Memory:\s*\S", perf, re.M):
            probs.append("Performance & Resources: add '- Memory:' (peak bound; streaming/paging/caching)")
        if not perf_ids:
            probs.append("Performance & Resources: add at least one measurable '- P1: ...' limit with a number (or 'Not performance-sensitive: <reason>')")
        for pid_line in re.findall(r"^- P\d+:\s*(.*)$", perf, re.M):
            if not re.search(r"\d", pid_line):
                probs.append("Performance limits must contain a number: " + pid_line[:60])
        m = re.search(r"# Spec: `([^`]+)`", text)
        if m and Path(m.group(1)).suffix.lower() in WEB_EXT and not re.search(r"^- Payload:\s*\S", perf, re.M):
            probs.append("Performance & Resources: web files need '- Payload:' (bytes, browser vs server work, caching)")
    if re.search(r"(?i)no public interface", iface):
        covered |= set(reqs)
    else:
        blocks = re.split(r"^### ", iface, flags=re.M)[1:]
        if not blocks:
            probs.append("Public Interface: add one '### `name`' block per public function (or say 'No public interface')")
        for b in blocks:
            name = b.splitlines()[0].strip()[:60]
            for field in ("Signature", "Purpose", "Inputs", "Returns", "Errors", "Side effects", "Covers") + (("Performance", "Hot path") if v3 else ()):
                if not re.search(rf"^- {field}:\s*\S", b, re.M):
                    probs.append(f"{name}: missing '- {field}:' line")
            if not re.search(r"^- Signature:.*`[^`]+`", b, re.M):
                probs.append(f"{name}: Signature must be written in backticks")
            rows = [ln for ln in b.splitlines() if ln.strip().startswith("|") and not re.fullmatch(r"[|\s:-]+", ln.strip())]
            if len(rows) - 1 < 3 and not re.search(r"(?i)examples?:\s*n/a", b):
                probs.append(f"{name}: needs at least 3 example rows (typical, boundary, failure)")
            covl = "".join(re.findall(r"^- Covers:.*$", b, re.M))
            cov = re.findall(r"R\d+", covl)
            for r in cov:
                if r not in reqs:
                    probs.append(f"{name}: covers unknown requirement {r}")
            covered |= set(cov)
            if v3:
                pl = (re.search(r"^- Performance:\s*(.*)$", b, re.M) or [None, ""])[1]
                if pl and not re.search(r"O\(|\d", pl):
                    probs.append(f"{name}: Performance must state complexity like O(n) and the largest input (vague words are not enough)")
                hot = re.search(r"^- Hot path:\s*(yes|no)\b", b, re.M | re.I)
                if re.search(r"^- Hot path:\s*\S", b, re.M) and not hot:
                    probs.append(f"{name}: Hot path must be 'yes' or 'no'")
                side = (re.search(r"^- Side effects:\s*(.*)$", b, re.M) or [None, ""])[1]
                if DB_WORDS.search(side + " " + (re.search(r"^- Purpose:\s*(.*)$", b, re.M) or [None, ""])[1]) \
                        and not re.search(r"^- Queries:\s*\S", b, re.M):
                    probs.append(f"{name}: touches the database, so add '- Queries:' (queries per call, indexes, how N+1 is avoided)")
                pcov = set(re.findall(r"P\d+", covl))
                pcovered |= pcov
                if hot and hot.group(1).lower() == "yes" and perf_ids and not pcov:
                    probs.append(f"{name}: hot path, so Covers must include a P-id (a measurable limit)")
    for r in reqs:
        if r not in covered:
            probs.append(f"{r} is not covered by any function or acceptance example")
    if v3 and not exempt and not re.search(r"(?i)no public interface", iface):
        for pid in perf_ids:
            if pid not in pcovered:
                probs.append(f"{pid} is not covered by any function (add it to a Covers: line)")
    return probs[:25]


BEGIN_MARK, END_MARK = "<!-- specflow:begin (generated; edit outside these markers) -->", "<!-- specflow:end -->"


def merge_block(existing: str | None, block: str, keep_ticks=False) -> str:
    """Put generated content between markers; keep everything the founder wrote outside them."""
    if keep_ticks and existing:
        for line in re.findall(r"^- \[x\] .+$", existing, re.M):
            block = block.replace(line.replace("[x]", "[ ]", 1), line)
    wrapped = f"{BEGIN_MARK}\n{block.rstrip()}\n{END_MARK}\n"
    if not existing:
        return wrapped
    if BEGIN_MARK in existing and END_MARK in existing:
        a, rest = existing.split(BEGIN_MARK, 1)
        return a + wrapped + rest.split(END_MARK, 1)[1].lstrip("\n")
    return existing.rstrip() + "\n\n" + wrapped


def _w(root: Path, rel: str, text: str, overwrite=True) -> str | None:
    """Write UTF-8 (keeping an existing file's newlines). Returns the repository-relative path ACTUALLY written, in
    the on-disk casing of existing folders, so the caller stages exactly that path (F-08a); None if skipped."""
    rel = compat.match_case(root, rel)
    p = safe_path(root, rel)
    if p.exists() and not overwrite:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    compat.write_source(p, text)
    return rel


def render_state(plan: dict) -> str:
    st = plan["project"]["stack"]
    mods = "\n".join(f"- **{m['id']}** (`{m.get('path', '')}`): {m.get('summary', '')} — uses: {', '.join(m['depends_on']) or 'nothing'}"
                     for m in plan["modules"])
    prods = "\n".join(f"- **{p['id']}**: {', '.join(p.get('modules', []))}" for p in plan["products"]) or "- (full product only)"
    return f"""# STATE — {plan['project'].get('name', 'project')}

{plan['project'].get('summary', '')}

## Reading order for agents
1. This file. 2. Your task's 1:1 spec in `{plan['project'].get('spec_dir', 'Docs/specs')}/`. 3. The headers of the files your spec depends on.
Do not scan the repository. Do not read files outside your task context.

## Stack
Backend: {st['backend']} · Database: {st['database']} (latest stable, pinned) · Frontend: {st['frontend']}

## Performance budget (every spec applies this to its file)
{perf_line(plan)}

## Modules
{mods}

## Products (sister products are module subsets)
{prods}

## Memory files
`specflow.plan.json` (source of truth) · `STEPS.md` (checklist) · `DEVLOG.md` (append-only log) · `{plan['project'].get('docs_dir', 'Docs')}/adr/` · `{plan['project'].get('docs_dir', 'Docs')}/blueprints/`
"""


def render_steps(plan: dict) -> str:
    rows = ["# STEPS", "", "Ticked automatically by SpecFlow as work is integrated.", ""]
    for kind in ("spec", "test", "code"):
        rows.append(f"## {kind.title()}s")
        for f in plan["files"]:
            if kind == "test" and f["check"] == "none":
                continue
            if f.get("existing") and kind == "code":
                continue
            rows.append(f"- [ ] {kind}: `{f['path']}`")
        rows.append("")
    return "\n".join(rows)


def materialize(root: Path, plan: dict, brief: dict | None = None) -> list[str]:
    """Write plan, memory files, ADRs, blueprint and spec skeletons. Never overwrites written specs or code."""
    root = Path(root)
    plan = validate(plan, root)
    out = []
    docs = plan["project"].get("docs_dir") or compat.docs_dir(root)
    out.append(_w(root, PLAN_FILE, json.dumps(plan, indent=2) + "\n"))
    for name, text, ticks in (("STATE.md", render_state(plan), False), ("STEPS.md", render_steps(plan), True)):
        fp = safe_path(root, name)
        out.append(_w(root, name, merge_block(compat.read_text(fp) if fp.exists() else None, text, keep_ticks=ticks)))
    out.append(_w(root, "DEVLOG.md", "# DEVLOG\n\nAppend-only. Newest last.\n", overwrite=False))
    if brief:
        slug = re.sub(r"[^a-z0-9]+", "-", brief.get("title", "feature").lower()).strip("-")[:50] or "feature"
        out.append(_w(root, f"{docs}/briefs/{slug}.brief.md", "# Brief: " + brief.get("title", "") + "\n\n```json\n" +
                      json.dumps(brief, indent=2) + "\n```\n", overwrite=False))   # briefs are staged too (F-08a)
    for a in plan["adrs"]:
        rel = f"{docs}/adr/{a.get('id', '0000')}-{re.sub(r'[^a-z0-9]+', '-', a.get('title', '').lower()).strip('-')[:50]}.md"
        out.append(_w(root, rel, f"# ADR {a.get('id')}: {a.get('title')}\n\n## Context\n{a.get('context', '')}\n\n## Decision\n"
                      f"{a.get('decision', '')}\n\n## Consequences\n{a.get('consequences', '')}\n", overwrite=False))
    bp = ["# Blueprint", "", "| File | Module | Purpose | Test | Depends on |", "| --- | --- | --- | --- | --- |"]
    bp += [f"| `{f['path']}` | {f['module']} | {f['purpose']} | `{f.get('test') or '-'}` | {', '.join(f['depends_on']) or '-'} |"
           for f in plan["files"]]
    out.append(_w(root, f"{docs}/blueprints/blueprint.md", "\n".join(bp) + "\n"))
    for f in plan["files"]:
        if not f.get("spec_existing"):
            out.append(_w(root, f["spec"], spec_skeleton(f, plan), overwrite=False))
    return [x for x in out if x]


def product_files(plan: dict, product_id: str) -> tuple[list[str], list[str]]:
    """Files and modules for a product, closing over module dependencies automatically."""
    pr = next((p for p in plan["products"] if p["id"] == product_id), None)
    if not pr:
        raise ValueError(f"Unknown product {product_id}")
    mid = {m["id"]: m for m in plan["modules"]}
    mods, stack = [], list(pr.get("modules", []))
    while stack:
        m = stack.pop()
        if m not in mods:
            mods.append(m)
            stack += mid[m]["depends_on"]
    keep = [f["path"] for f in plan["files"] if f["module"] in mods]
    for f in plan["files"]:
        if f["module"] in mods:
            keep += [x for x in (f["spec"], f.get("test")) if x]
    return sorted(set(keep)), sorted(mods)


def package(root: Path, product_id: str, export_root: Path) -> dict:
    """Export a sister product's files (plus specs and tests) as a NEW numbered version under export_root.
    Never deletes or overwrites an existing folder; CURRENT.txt names the newest export."""
    root, export_root = Path(root), Path(export_root)
    if not archlib.SLUG.fullmatch(str(product_id)):
        raise ValueError("Product id must be a lowercase slug")
    plan = validate(load(root) or {}, root)
    files, mods = product_files(plan, product_id)
    export_root.mkdir(parents=True, exist_ok=True)
    base = export_root / product_id
    if export_root.is_symlink() or base.is_symlink() or not base.resolve().is_relative_to(export_root.resolve()):
        raise ValueError("Export path is a symlink or escapes the export folder")
    base.mkdir(exist_ok=True)
    n = 1 + max([int(m.group(1)) for d in base.iterdir() if (m := re.fullmatch(r"v(\d+)", d.name))] or [0])
    stage = base / f".staging-v{n}"
    if stage.exists():
        raise ValueError(f"An interrupted export left {stage}; inspect or remove it, then retry")
    stage.mkdir()
    copied, missing = [], []
    for rel in files:
        src = safe_path(root, rel)
        if src.exists():
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, stage / rel)
            copied.append(rel)
        else:
            missing.append(rel)
    sub = dict(plan, modules=[m for m in plan["modules"] if m["id"] in mods],
               files=[f for f in plan["files"] if f["module"] in mods],
               products=[p for p in plan["products"] if p["id"] == product_id])
    (stage / PLAN_FILE).write_text(json.dumps(sub, indent=2) + "\n")
    final = base / f"v{n}"
    stage.rename(final)
    (base / "CURRENT.txt").write_text(f"v{n}\n")
    return {"path": str(final), "version": n, "modules": mods, "copied": len(copied), "missing": missing}


