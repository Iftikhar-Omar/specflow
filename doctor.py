# File: doctor.py
# Directory: specflow-reference/
"""Preflight checks and one-command project setup, written for non-engineers."""
import platform
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys

import compat
import providers

TEMPLATE = """# Project state

- What this product does, in one sentence:
- Who it is for:
- Must never happen:
- Current focus:
"""


def _run(argv, cwd=None):
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=30)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:
        return 127, str(e)


def checks(repo, port=4400, env=None):
    repo, out = Path(repo).resolve(), []

    def add(level, name, message, fix=""):
        out.append({"level": level, "name": name, "message": message, "fix": fix})

    add("OK" if sys.version_info >= (3, 11) else "FAIL", "Python", sys.version.split()[0], "Install Python 3.11 or newer")
    rc, o = _run(["git", "--version"])
    m = re.search(r"(\d+)\.(\d+)", o)
    if rc or not m:
        add("FAIL", "Git", "Git was not found", "Install Git from git-scm.com")
    else:
        add("OK" if (int(m[1]), int(m[2])) >= (2, 20) else "FAIL", "Git", o, "Update Git to 2.20 or newer")
        rc, top = _run(["git", "rev-parse", "--show-toplevel"], repo)
        if rc:
            add("FAIL", "Project", "This folder is not a Git project", "Run:  python specflow.py init --repo \"" + str(repo) + "\"")
        elif Path(top).resolve() != repo:
            add("FAIL", "Project", "Folder is inside a larger Git project", "Point --repo at the repository root: " + top)
        else:
            if _run(["git", "rev-parse", "HEAD"], repo)[0]:
                add("FAIL", "Project", "No commits yet", "Make a first commit (or run init)")
            else:
                add("OK", "Project", "Git project with history")
            rc, o = _run(["git", "status", "--porcelain", "--untracked-files=all", "--", ".", ":(exclude).factory"], repo)
            add("WARN" if o.strip() else "OK", "Uncommitted changes",
                "Present" if o.strip() else "None", "Commit or stash them; SpecFlow will not start tasks until clean")
            if _run(["git", "ls-files", "--", ".factory"], repo)[1].strip():
                add("FAIL", ".factory", "Local state is tracked by Git", "Run: git rm -r --cached .factory")
            rc, o = _run(["git", "ls-files", "--eol"], repo)
            if "w/crlf" in o:
                add("INFO", "Line endings", "Windows-style (CRLF) files found; replies are matched to each file's style automatically")
    if platform.system() == "Windows":
        add("WARN", "Windows", "Windows has not been tested", "If anything misbehaves, use WSL2")
    if (repo / "Cargo.toml").exists():
        add("OK" if shutil.which("cargo") else "FAIL", "Rust", "cargo found" if shutil.which("cargo") else "cargo not found",
            "Install Rust from rustup.rs")
    elif not list((repo / "tests").glob("test*.py")):
        add("WARN", "Checks", "No Cargo.toml and no tests/test_*.py, so no check can pass", "Add at least one real test")
    free = shutil.disk_usage(repo).free
    add("OK" if free > 2 * 1024**3 else "WARN", "Disk", f"{free / 1024**3:.1f} GB free", "Free space; SpecFlow keeps a 2 GB reserve")
    with socket.socket() as s:
        busy = s.connect_ex(("127.0.0.1", port)) == 0
    add("FAIL" if busy else "OK", "Port", f"{port} in use" if busy else f"{port} free", "Choose another with --port")
    if (repo / "specflow.models.json").exists():
        add("INFO", "AI models", "specflow.models.json found (per-role models); problems, if any, appear in the cockpit's Models panel")
        return out
    miss = providers.missing_env(env if env is not None else __import__("os").environ)
    add("INFO", "AI provider", "Not configured: manual copy/paste mode" if miss else "Configured (automatic mode available)",
        ("Optional. Set: " + ", ".join(miss)) if miss else "")
    return out


def render(items):
    lines = []
    for i in items:
        lines.append(f"[{i['level']:<4}] {i['name']}: {i['message']}" + (f"\n         -> {i['fix']}" if i["fix"] and i["level"] in ("FAIL", "WARN", "INFO") else ""))
    return "\n".join(lines)


def ok(items):
    return not any(i["level"] == "FAIL" for i in items)


def init_project(path):
    p = Path(path).resolve()
    p.mkdir(parents=True, exist_ok=True)
    msgs = []
    if not (p / ".git").exists():
        rc, o = _run(["git", "init"], p)
        if rc:
            raise RuntimeError("git init failed: " + o)
        msgs.append("Created Git repository")
    elif _run(["git", "status", "--porcelain"], p)[1].strip():
        raise RuntimeError("Project has uncommitted changes; commit or stash them first")
    if not (p / "STATE.md").exists():
        compat.write_source(p / "STATE.md", TEMPLATE)
        msgs.append("Created STATE.md")
    gi = p / ".gitignore"
    txt = compat.read_text(gi)
    if ".factory/" not in txt.split():
        compat.write_source(gi, txt + ("" if not txt or txt.endswith("\n") else "\n") + ".factory/\n")
        msgs.append("Ignored .factory/ local state")
    _run(["git", "add", "STATE.md", ".gitignore"], p)
    if _run(["git", "diff", "--cached", "--quiet"], p)[0] == 0:
        msgs.append("Setup files already committed")
        return msgs
    # The project's hooks and signing apply (F-02). A rejected commit is reported as a failure, never as success (F-17).
    rc, o = _run(compat.git_argv(p, "commit", "-m", "Add SpecFlow project files"), p)
    if rc:
        raise RuntimeError("Could not commit the setup files (a project hook or signing rule refused?). "
                           "They are staged, not committed. Git said:\n" + o[-2000:])
    msgs.append("Committed setup files")
    return msgs
