# File: compat.py
# Directory: ./
"""Project-respecting helpers shared by every module (v0.10, from the LifeOS field test in field-tests/).

One place for the rules SpecFlow must follow when it touches someone else's repository:
- bytes-exact UTF-8 I/O that keeps each file's newline convention (F-18);
- POSIX paths whenever a path is compared with Git output (F-01);
- Git that runs the project's hooks, signing and identity (F-02, F-17, F-38);
- killing a whole process tree on timeout (F-05, F-38);
- the project's own settings in `specflow.project.json` (spec folder, protected paths, provisioned
  tooling, Python interpreter, header style) and Git's own attributes (F-03, F-10, F-15, F-16, F-22, F-24);
- never overriding pinned Cargo settings (F-06); reusing an existing folder's real casing (F-08).
Standard library only."""
from __future__ import annotations

import contextlib
import fnmatch
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import tempfile
import time

PROJECT_FILE = "specflow.project.json"
NAV_DOCS = {"index.md", "readme.md"}          # a directory's navigation page is never a 1:1 file spec (F-21)
PROTECTED_DIR_NAMES = {"private", ".venv", "venv", "env"}   # never offered as junk, never provisioned over (F-03)
IMMUTABLE_DIR_NAMES = {"vendor", "third_party", "migrations"}   # evidence, not editable source (F-22)
HEADER_STYLES = ("codedna", "file-directory", "none")
DEFAULTS = {"spec_dir": None, "docs_dir": None, "protected": [], "immutable": [], "provision": [], "python": "",
            "header_style": "codedna", "rewrite_existing_specs": False, "lessons_dir": "lessons", "arbiter_after": 0,
            "spec_parallel": False}


# ---------- text I/O (F-18) ----------
def read_source(path) -> tuple[str, str]:
    """Return (text with LF newlines, original newline). UTF-8 always; never the locale encoding."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    nl = "\r\n" if b"\r\n" in raw else "\n"
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n"), nl


def read_text(path, default: str = "") -> str:
    p = Path(path)
    return read_source(p)[0] if p.is_file() else default


def write_source(path, text: str, nl: str | None = None) -> None:
    """Write UTF-8 bytes. Keeps the existing file's newline convention unless `nl` is given; new files get LF."""
    p = Path(path)
    if nl is None:
        nl = read_source(p)[1] if p.is_file() else "\n"
    p.write_bytes(text.replace("\r\n", "\n").replace("\n", nl).encode("utf-8"))


# ---------- paths (F-01, F-08) ----------
def posix(p) -> str:
    s = str(p).replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def match_case(root: Path, rel: str) -> str:
    """Reuse the on-disk casing of existing folders, so `Docs/x` lands in an existing `docs/` instead of creating a
    second case variant. Works on every platform: Git is case-sensitive even where the filesystem is not."""
    parts = PurePosixPath(rel).parts
    out, cur = [], Path(root)
    for i, part in enumerate(parts):
        if i < len(parts) - 1 and cur.is_dir():
            if not (cur / part).is_dir() or (cur / part).resolve().name != part:
                hit = [c.name for c in cur.iterdir() if c.is_dir() and c.name.lower() == part.lower()]
                if len(hit) == 1:
                    part = hit[0]
        out.append(part)
        cur = cur / part
    return "/".join(out)


# ---------- project settings ----------
def project_settings(root) -> dict:
    """Owner-written `specflow.project.json` merged over defaults. Unknown keys are ignored, bad JSON is an error."""
    cfg = dict(DEFAULTS)
    p = Path(root) / PROJECT_FILE
    if p.is_file():
        try:
            data = json.loads(read_text(p))
        except ValueError as e:
            raise ValueError(f"{PROJECT_FILE} is not valid JSON: {e}") from None
        if not isinstance(data, dict):
            raise ValueError(f"{PROJECT_FILE} must be one JSON object")
        cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
    if cfg["header_style"] not in HEADER_STYLES:
        raise ValueError(f"{PROJECT_FILE}: header_style must be one of {HEADER_STYLES}")
    for k in ("protected", "immutable", "provision"):
        if not isinstance(cfg[k], list) or not all(isinstance(x, str) and x for x in cfg[k]):
            raise ValueError(f"{PROJECT_FILE}: {k} must be a list of relative paths or globs")
    return cfg


def docs_dir(root) -> str:
    """The project's documentation folder: configured, else an existing top-level docs folder in its real casing,
    else `Docs` (the historical default)."""
    cfg = project_settings(root)
    if cfg["docs_dir"]:
        return str(cfg["docs_dir"]).strip("/")
    r = Path(root)
    if r.is_dir():
        hit = sorted(c.name for c in r.iterdir() if c.is_dir() and c.name.lower() == "docs")
        if hit:
            return hit[0]
    return "Docs"


def spec_dir(root=None) -> str:
    """Single source of truth for where 1:1 specs live (F-15, F-15a)."""
    if root is None:
        return "Docs/specs"
    cfg = project_settings(root)
    return str(cfg["spec_dir"]).strip("/") if cfg["spec_dir"] else docs_dir(root) + "/specs"


def _glob_hit(rel: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(rel, g) or rel == g.rstrip("/") or rel.startswith(g.rstrip("/") + "/")
               for g in patterns)


def protected(root, rel: str) -> bool:
    rel = posix(rel)
    parts = set(PurePosixPath(rel).parts)
    if parts & PROTECTED_DIR_NAMES:
        return True
    p = Path(root) / rel
    if p.is_dir() and (p / "pyvenv.cfg").exists():
        return True
    return _glob_hit(rel, project_settings(root)["protected"])


def git_attr_verbatim(root, paths) -> set[str]:
    """Paths Git was told to keep byte-for-byte (`-text` or `binary` in .gitattributes). One batched call."""
    paths = [posix(p) for p in paths]
    if not paths:
        return set()
    r = subprocess.run(["git", "check-attr", "--stdin", "-z", "text", "binary"], cwd=root, capture_output=True,
                       input=("\0".join(paths) + "\0").encode("utf-8"))
    if r.returncode:
        return set()
    f = r.stdout.decode("utf-8", "replace").split("\0")
    out = set()
    for i in range(0, len(f) - 2, 3):
        path, attr, val = f[i], f[i + 1], f[i + 2]
        if (attr == "text" and val == "unset") or (attr == "binary" and val == "set"):
            out.add(path)
    return out


def immutable_paths(root, paths) -> set[str]:
    """Files no job may ever rewrite: vendored code, migrations, Git-verbatim files, project-declared globs."""
    paths = [posix(p) for p in paths]
    globs = project_settings(root)["immutable"]
    out = {p for p in paths if set(PurePosixPath(p).parts[:-1]) & IMMUTABLE_DIR_NAMES or _glob_hit(p, globs)}
    return out | git_attr_verbatim(root, paths)


def ignored(root, paths) -> set[str]:
    paths = [posix(p) for p in paths]
    if not paths:
        return set()
    r = subprocess.run(["git", "check-ignore", "--stdin", "-z"], cwd=root, capture_output=True,
                       input=("\0".join(paths) + "\0").encode("utf-8"))
    return {x for x in r.stdout.decode("utf-8", "replace").split("\0") if x}


# ---------- processes (F-05, F-38) ----------
def popen_kwargs() -> dict:
    return {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x200}


def kill_tree(p) -> None:
    """Kill a process and every child it started (a timed-out `cargo`, `npm` or Git hook leaves grandchildren)."""
    if p.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15, check=False)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except Exception:
        pass
    with contextlib.suppress(Exception):
        if p.poll() is None:
            p.kill()


def win_argv(argv: list[str]) -> list[str]:
    """On Windows, npm-installed tools are .cmd shims that CreateProcess cannot start directly (F-34)."""
    if os.name != "nt" or not argv:
        return list(argv)
    exe = shutil.which(argv[0]) or argv[0]
    if exe.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/c", exe, *argv[1:]]
    return [exe, *argv[1:]]


# ---------- Git that respects the project (F-02, F-17, F-38) ----------
FALLBACK_NAME, FALLBACK_EMAIL = "SpecFlow", "specflow@localhost"
COMMIT_TIMEOUT, GIT_TIMEOUT = 600, 120


def git_argv(root, *args) -> list[str]:
    """Plain `git`: the project's hooks and signing apply. An identity is supplied only where none is configured."""
    have = subprocess.run(["git", "config", "user.email"], cwd=root, capture_output=True, text=True).stdout.strip()
    ident = [] if have else ["-c", f"user.name={FALLBACK_NAME}", "-c", f"user.email={FALLBACK_EMAIL}"]
    return ["git", *ident, *args]


def git(root, *args, cwd=None, check=True, timeout=None) -> str:
    """Run Git with bounded time. Commits get room for a slow pre-commit hook; on timeout the whole tree is killed.
    A failure raises RuntimeError carrying Git's (or the hook's) own words."""
    if timeout is None:
        timeout = COMMIT_TIMEOUT if args and args[0] in ("commit", "merge", "rebase") else GIT_TIMEOUT
    argv = git_argv(cwd or root, *args)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        p = subprocess.Popen(argv, cwd=cwd or root, stdout=out, stderr=err, stdin=subprocess.DEVNULL, **popen_kwargs())
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p)
            with contextlib.suppress(Exception):
                p.wait(timeout=15)
            raise RuntimeError(f"git {args[0]} timed out after {timeout} seconds (a slow project hook?); "
                               "the process tree was stopped. Nothing was bypassed.") from None
        out.seek(0); err.seek(0)
        so, se = out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
    if check and rc:
        raise RuntimeError(f"git {args[0]} failed (exit {rc}): {(se or so).strip()[-1500:]}")
    return so


# ---------- build settings (F-06) ----------
def cargo_settings(root) -> dict:
    """`[build]` target-dir / jobs pinned in .cargo/config.toml (or .cargo/config)."""
    out = {}
    for name in ("config.toml", "config"):
        p = Path(root) / ".cargo" / name
        if not p.is_file():
            continue
        section = ""
        for line in read_text(p).splitlines():
            s = line.split("#", 1)[0].strip()
            if s.startswith("["):
                section = s.strip("[]").strip()
                continue
            m = re.match(r"(target-dir|jobs)\s*=\s*(.+)$", s)
            if section == "build" and m:
                out[m.group(1)] = m.group(2).strip().strip('"\'')
        break
    return out


# ---------- tooling the project's checks and hooks need inside worktrees (F-24) ----------
def provision(root, work) -> list[str]:
    """Link the owner-declared, gitignored tool folders (e.g. node_modules, a venv) from the project into a
    worktree. Refuses tracked paths, paths that leave the repository, and destinations that already hold
    something else. Returns the linked relative paths."""
    root, work = Path(root).resolve(), Path(work)
    linked = []
    for rel in project_settings(root)["provision"]:
        rel = posix(rel).strip("/")
        if not rel or ".." in PurePosixPath(rel).parts or rel.startswith("/"):
            raise ValueError(f"{PROJECT_FILE}: provision entry {rel!r} must be a relative path inside the project")
        src = root / rel   # may itself be a link the owner made (e.g. a shared node_modules); it is linked as declared
        if not src.is_dir():
            continue   # not installed yet: the check will say what is missing
        if subprocess.run(["git", "ls-files", "--error-unmatch", "--", rel], cwd=root, capture_output=True).returncode == 0:
            raise ValueError(f"{PROJECT_FILE}: provision entry {rel!r} is tracked by Git; only gitignored tooling can be linked")
        dest = work / rel
        if dest.is_symlink() or dest.exists():
            if dest.is_symlink() and Path(os.readlink(dest)) == src:
                linked.append(rel)
                continue
            raise ValueError(f"Cannot provision {rel}: something else is already there in {work}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(dest), str(src)], check=True,
                           capture_output=True)
        else:
            os.symlink(src, dest, target_is_directory=True)
        linked.append(rel)
    return linked


def unprovision(root, work) -> None:
    """Remove the links before a worktree is deleted, so removal can never follow them into the real folder."""
    for rel in project_settings(root)["provision"]:
        dest = Path(work) / posix(rel).strip("/")
        with contextlib.suppress(OSError):
            if dest.is_symlink():
                dest.unlink()
            elif os.name == "nt" and getattr(os.path, "isjunction", lambda _: False)(dest):
                os.rmdir(dest)   # removes the junction only, never its target


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")
