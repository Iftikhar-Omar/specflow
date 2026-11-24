# File: adopt.py
# Directory: specflow-reference/
"""Workflow 3: bring an existing project under SpecFlow without a rewrite.

scan()   -> adoption report: what already follows the practices, what is missing, estimated token cost,
            and grouped, sized build-junk (nothing is deleted).
propose()-> a plan that maps existing files as they are (the platform bends: existing spec locations,
            test files and memory files are kept; circular modules are merged and reported, not rejected).
clean()  -> deletes exactly the previewed, still-untracked folders after you confirm."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import codedna
import compat
import plan as planlib

SKIP_DIRS = {".git", ".factory", "node_modules", "target", "__pycache__", ".venv", "venv", "dist", "build",
             ".next", ".cache", "vendor", "Docs", "docs", ".github"}
TEST_RX = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|_test\.[a-z]+$|\.test\.[a-z]+$|\.spec\.[jt]sx?$")
JUNK = [  # (group, label, matcher(dirpath, names) -> bool, removable by default)
    ("rust-target", "Rust build output (target/)", lambda d, n: d.name == "target" and
     ({"CACHEDIR.TAG", ".rustc_info.json"} & set(n) or {"debug", "release"} & set(n)), True),
    ("node-modules", "JavaScript packages (node_modules/) — reinstalled by npm install", lambda d, n: d.name == "node_modules", True),
    ("python-cache", "Python caches", lambda d, n: d.name in {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}, True),
    ("js-cache", "Frontend build caches", lambda d, n: d.name in {".next", ".turbo", ".parcel-cache", ".cache", ".vite"}, True),
    ("specflow-cache", "SpecFlow shared build cache (rebuilt automatically)",
     lambda d, n: d.parent.name == ".factory" and d.name == "build-cache", True),
]
# Full-path layouts first; stem guesses last (F-10). The project's configured spec folder is tried before all of them.
SPEC_GUESSES = ("{spec_dir}/{path}.spec.md", "Docs/specs/{path}.spec.md", "docs/specs/{path}.spec.md",
                "specs/{path}.spec.md", "spec/{path}.md", "docs/spec/{path}.md", "{path}.spec.md",
                "Docs/specs/{stem}.spec.md", "docs/specs/{stem}.spec.md", "specs/{stem}.spec.md", "specs/{stem}.md")


def _git(root, *a):
    p = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else ""


def _size(path: Path) -> tuple[int, int]:
    total = count = 0
    for d, dirs, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                total += os.lstat(os.path.join(d, f)).st_size; count += 1
            except OSError:
                pass
    return total, count


def junk(root: Path) -> dict:
    """Grouped, sized list of rebuildable folders. Folders containing Git-tracked files are never listed."""
    root = Path(root).resolve()
    tracked_dirs = set()
    for f in _git(root, "ls-files", "-z").split("\0"):
        parts = Path(f).parts
        for i in range(1, len(parts)):
            tracked_dirs.add("/".join(parts[:i]))
    groups = {g: {"label": label, "default": dflt, "items": [], "bytes": 0} for g, label, _, dflt in JUNK}
    for d, dirs, files in os.walk(root, followlinks=False):
        dp = Path(d)
        if dp != root and dp.name == ".git":
            dirs[:] = []; continue
        if dp == root:
            dirs[:] = [x for x in dirs if x != ".git"]
            continue
        if dp.parent.name == ".factory" and dp.parent.parent == root and dp.name != "build-cache":
            dirs[:] = []   # candidates, jobs, exports, integration: owned by SpecFlow's own lifecycle, never junk
            continue
        for g, _, match, _ in JUNK:
            if match(dp, dirs + files):
                rel = dp.relative_to(root).as_posix()
                if rel not in tracked_dirs and not dp.is_symlink() and not compat.protected(root, rel):
                    size, n = _size(dp)
                    groups[g]["items"].append({"path": rel, "bytes": size, "files": n})
                    groups[g]["bytes"] += size
                dirs[:] = []
                break
    groups = {k: v for k, v in groups.items() if v["items"]}
    for v in groups.values():
        v["items"].sort(key=lambda x: -x["bytes"])
    git_bytes = _size(root / ".git")[0] if (root / ".git").is_dir() else 0
    token = hashlib.sha256(json.dumps(groups, sort_keys=True).encode()).hexdigest()[:16]
    return {"groups": groups, "total_bytes": sum(v["bytes"] for v in groups.values()), "git_bytes": git_bytes,
            "token": token}


def clean(root: Path, token: str, groups: list[str]) -> dict:
    """Delete exactly what a fresh preview shows for the chosen groups, only if it matches the token you saw."""
    root = Path(root).resolve()
    now = junk(root)
    if now["token"] != token:
        raise ValueError("Folders changed since the preview. Preview again, then confirm")
    removed, freed = [], 0
    for g in groups:
        for it in now["groups"].get(g, {}).get("items", []):
            p = (root / it["path"])
            if (p.is_symlink() or not p.resolve().is_relative_to(root) or compat.protected(root, it["path"])
                    or _git(root, "ls-files", "--", it["path"]).strip()):
                continue
            shutil.rmtree(p)
            removed.append(it["path"]); freed += it["bytes"]
    return {"removed": removed, "freed_bytes": freed}


def _sources(root: Path) -> list[str]:
    out = []
    for f in _git(root, "ls-files").splitlines():
        p = Path(f)
        if p.suffix.lower() not in codedna.SOURCE_EXT or set(p.parts[:-1]) & SKIP_DIRS or TEST_RX.search(f):
            continue
        out.append(f)
    return sorted(out)


def _find_spec(root: Path, f: str) -> str | None:
    stem, sd = Path(f).stem, compat.spec_dir(root)
    for g in SPEC_GUESSES:
        rel = g.format(path=f, stem=stem, spec_dir=sd)
        if Path(rel).name.lower() in NAV_DOCS:   # a folder's INDEX/README is navigation, not a spec (F-21)
            continue
        hit = root / rel
        # exact name only: on a case-insensitive disk `specs/index.md` would otherwise match `specs/INDEX.md`
        if hit.is_file() and Path(rel).name in {c.name for c in hit.parent.iterdir()}:
            return rel
    return None


NAV_DOCS = compat.NAV_DOCS


def orphan_specs(root: Path, files: list[dict]) -> list[str]:
    """Spec files in the repository whose target is not in the plan, so the founder sees reviewed work the plan
    does not cover (F-23). Reported only; the plan's shape is unchanged."""
    bound = {f["spec"] for f in files}
    out = []
    for rel in _git(root, "ls-files").splitlines():
        if rel.endswith(".spec.md") and rel not in bound and Path(rel).name.lower() not in NAV_DOCS:
            out.append(rel)
    return sorted(out)


def _find_test(root: Path, f: str, tracked: set[str]) -> str | None:
    p = Path(f)
    stem = p.stem
    cands = [f"tests/test_{stem}.py", f"{p.parent}/test_{stem}.py", f"{p.parent}/tests/test_{stem}.py",
             f"{p.parent}/{stem}.test{p.suffix}", f"tests/{stem}.test{p.suffix}", f"{p.parent}/{stem}_test{p.suffix}"]
    crate = next((a for a in p.parents if (root / a / "Cargo.toml").exists()), None)
    if crate is not None:
        cands.append(f"{crate.as_posix().strip('.') + '/' if str(crate) != '.' else ''}tests/{stem}.rs")
    return next((c.lstrip("./") for c in cands if c.lstrip("./") in tracked), None)


def _check_for(f: str, root: Path) -> str:
    ext = Path(f).suffix.lower()
    if ext == ".py":
        return "python-test"
    if ext == ".rs":
        return "cargo-test"
    if ext in (".js", ".mjs"):
        return "node-test"
    return "none"


def _module_of(root: Path, f: str) -> tuple[str, str]:
    p = Path(f)
    crate = next((a for a in p.parents if str(a) != "." and (root / a / "Cargo.toml").exists()), None)
    if crate is not None:
        return re.sub(r"[^a-z0-9-]+", "-", crate.name.lower()).strip("-") or "core", crate.as_posix()
    parts = p.parts
    if len(parts) >= 3 and parts[0] in ("src", "app", "lib", "packages"):
        return re.sub(r"[^a-z0-9-]+", "-", parts[1].lower()).strip("-") or "core", f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2 and parts[0] != "src":
        return re.sub(r"[^a-z0-9-]+", "-", parts[0].lower()).strip("-") or "core", parts[0]
    return "core", ""


def propose(root: Path) -> tuple[dict, list[str]]:
    """Plan that describes the project as it is. Returns (plan, notes for the founder)."""
    root = Path(root).resolve()
    tracked = set(_git(root, "ls-files").splitlines())
    srcs = _sources(root)
    texts = {f: compat.read_text(root / f) for f in srcs if (root / f).stat().st_size < 400_000}
    g = codedna.graph(texts)
    notes, mod_of, mod_path = [], {}, {}
    for f in srcs:
        m, mp = _module_of(root, f)
        mod_of[f] = m
        mod_path.setdefault(m, mp)
    # module graph from file graph; merge strongly connected modules (bend, do not reject)
    mdeps = {m: set() for m in mod_path}
    for f, ds in g.items():
        for d in ds:
            if mod_of[d] != mod_of[f]:
                mdeps[mod_of[f]].add(mod_of[d])
    alias = {m: m for m in mdeps}

    def find(m):
        while alias[m] != m:
            m = alias[m]
        return m
    changed = True
    while changed:
        changed = False
        cyc = planlib._cycle({find(m): sorted({find(d) for d in ds} - {find(m)}) for m, ds in mdeps.items()})
        if cyc:
            keep = sorted(set(cyc))[0]
            for m in set(cyc):
                alias[find(m)] = keep
            notes.append(f"Modules {', '.join(sorted(set(cyc)))} depend on each other, so they are treated as one module "
                         f"'{keep}' for now. Splitting them is a refactor you can plan later.")
            changed = True
    modules = {}
    for m in mdeps:
        k = find(m)
        mm = modules.setdefault(k, {"id": k, "title": k, "summary": "", "path": mod_path[k] if k == m else "", "depends_on": set()})
        if k != m:
            mm["path"] = ""
        mm["depends_on"] |= {find(d) for d in mdeps[m]} - {k}
    files, broken = [], 0
    edges = {f: list(ds) for f, ds in g.items()}
    while True:
        cyc = planlib._cycle(edges)
        if not cyc:
            break
        a, b = cyc[-2], cyc[-1]
        edges[a].remove(b)
        broken += 1
        notes.append(f"Circular import between {a} and {b}: recorded, not enforced.") if broken <= 10 else None
    for f in srcs:
        spec = _find_spec(root, f)
        test = _find_test(root, f, tracked)
        ck = _check_for(f, root)
        if not test and ck != "none":
            test = {"python-test": f"tests/test_{Path(f).stem}.py", "node-test": f"tests/{Path(f).stem}.test.js",
                    "cargo-test": None}.get(ck)
            if ck == "cargo-test":
                crate = next((a for a in Path(f).parents if str(a) != "." and (root / a / "Cargo.toml").exists()), None)
                test = f"{crate.as_posix()}/tests/{Path(f).stem}.rs" if crate else None
                ck = "cargo-test" if test else "none"
        files.append({"path": f, "module": find(mod_of[f]), "purpose": "", "existing": True,
                      "spec": spec or planlib.spec_path(f, root), "spec_existing": bool(spec),
                      "test": test, "check": ck if test else "none", "depends_on": edges.get(f, [])})
    seen = {}
    for f in files:  # cargo --test names must be unique across the workspace
        if f["check"] == "cargo-test":
            stem = Path(f["test"]).stem
            if stem in seen and seen[stem] != f["test"]:
                f["test"] = str(Path(f["test"]).with_name(f"{f['module']}_{stem}.rs"))
            seen[Path(f["test"]).stem] = f["test"]
    stack = {"backend": "rust" if (root / "Cargo.toml").exists() else ("python" if any(s.endswith(".py") for s in srcs) else "javascript"),
             "database": "turso", "frontend": "htmx+js"}
    if stack["backend"] != "rust":
        notes.append(f"Backend detected as {stack['backend']}, not Rust. SpecFlow works with it; migrating is a separate decision.")
    plan = {"project": {"name": root.name, "summary": "", "stack": stack},
            "modules": [dict(m, depends_on=sorted(m["depends_on"])) for m in modules.values()],
            "files": files, "products": [{"id": "full", "title": "Full product", "modules": sorted(modules)}], "adrs": []}
    for m in plan["modules"]:
        if not m["path"]:
            m.pop("path")
    return planlib.validate(plan, root), notes


def scan(root: Path, price_in=None, price_out=None) -> dict:
    root = Path(root).resolve()
    proposed, notes = propose(root)
    files = proposed["files"]
    n = len(files) or 1
    with_spec = [f for f in files if (root / f["spec"]).exists()]
    good_spec = [f for f in with_spec if not planlib.spec_problems(compat.read_text(root / f["spec"]))]
    with_test = [f for f in files if f.get("test") and (root / f["test"]).exists()]
    texts = {f["path"]: compat.read_text(root / f["path"]) for f in files}
    with_dna = [f for f in files if codedna.comment_for(f["path"]) and
                (codedna.read_header(texts[f["path"]], f["path"]) or codedna.leading_comment(texts[f["path"]], f["path"]))]
    frozen = compat.immutable_paths(root, [f["path"] for f in files])
    style = compat.project_settings(root)["header_style"]
    memory = {k: (root / k).exists() for k in ("STATE.md", "STEPS.md", "DEVLOG.md", planlib.PLAN_FILE)}
    score = round(100 * (len(with_spec) / n * .35 + len(with_test) / n * .3 + len(with_dna) / n * .15 + sum(memory.values()) / 4 * .2))
    describe = [f for f in files if f not in good_spec and not f.get("spec_existing")]
    chartest = [f for f in files if f["check"] != "none" and f not in with_test]
    est_in = sum(min((root / f["path"]).stat().st_size, 40_000) // 3 + 2500 for f in describe + chartest)
    est_out = len(describe) * 2500 + len(chartest) * 3000
    cost = None
    if price_in is not None and price_out is not None:
        cost = round(est_in * price_in / 1e6 + est_out * price_out / 1e6, 2)
    return {"files": len(files), "modules": [m["id"] for m in proposed["modules"]], "score_percent": score,
            "specs": {"present": len(with_spec), "complete": len(good_spec)}, "tests": len(with_test),
            "codedna": len(with_dna), "memory_files": memory, "notes": notes,
            "existing_specs_kept": [f["spec"] for f in files if f.get("spec_existing")],
            "protected_files": sorted(frozen), "orphan_specs": orphan_specs(root, files),
            "work": {"describe_jobs": len(describe), "chartest_jobs": len(chartest),
                     "header_jobs_zero_tokens": 0 if style != "codedna" else sum(
                         1 for f in files if codedna.comment_for(f["path"]) and f["path"] not in frozen
                         and not codedna.read_header(texts[f["path"]], f["path"])
                         and not codedna.has_foreign_header(texts[f["path"]], f["path"])),
                     "estimated_input_tokens": est_in, "estimated_output_tokens": est_out, "estimated_cost_usd": cost},
            "junk": junk(root)}
