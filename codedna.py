# File: codedna.py
# Directory: specflow-reference/
"""CodeDNA headers and CodeGraph: mechanical (zero-token) dependency facts for bounded agent context.

A CodeDNA header is a short comment block at the top of a source file that lists what the file exports,
what it uses, and its spec. Agents read headers of upstream files instead of whole files."""
from __future__ import annotations

from pathlib import Path
import re

COMMENT = {".rs": "//", ".js": "//", ".mjs": "//", ".ts": "//", ".tsx": "//", ".jsx": "//", ".go": "//",
           ".c": "//", ".cpp": "//", ".h": "//", ".java": "//", ".kt": "//", ".swift": "//", ".css": None,
           ".py": "#", ".sh": "#", ".rb": "#", ".toml": "#", ".yml": "#", ".yaml": "#", ".sql": "--", ".html": None}
SOURCE_EXT = {e for e in COMMENT if e not in (".toml", ".yml", ".yaml")}
BEGIN, END = "CodeDNA:", "/CodeDNA"
MAX_LINES = 12

_EXPORTS = {
    ".rs": r"^\s*pub(?:\([^)]*\))?\s+(?:async\s+)?(?:unsafe\s+)?(?:fn|struct|enum|trait|type|const|static|mod)\s+([A-Za-z_]\w*)",
    ".py": r"^(?:async\s+)?(?:def|class)\s+([A-Za-z]\w*)|^([A-Z][A-Z0-9_]+)\s*=",
    ".js": r"^\s*export\s+(?:default\s+)?(?:async\s+)?(?:function\*?|class|const|let|var)\s+([A-Za-z_$][\w$]*)",
}
_EXPORTS.update({e: _EXPORTS[".js"] for e in (".mjs", ".ts", ".tsx", ".jsx")})
_USES = {
    ".rs": r"^\s*(?:pub\s+)?use\s+(crate|super|self)?(?:::)?([\w:]+)|^\s*(?:pub\s+)?mod\s+(\w+)\s*;",
    ".py": r"^\s*from\s+(\.*[\w.]*)\s+import|^\s*import\s+([\w.]+)",
    ".js": r"""(?:import\s[^'"]*from\s*|import\s*\(?\s*|require\(\s*)['"]([^'"]+)['"]""",
}
_USES.update({e: _USES[".js"] for e in (".mjs", ".ts", ".tsx", ".jsx")})


def comment_for(path: str):
    return COMMENT.get(Path(path).suffix.lower())


def exports(path: str, text: str) -> list[str]:
    rx = _EXPORTS.get(Path(path).suffix.lower())
    if not rx:
        return []
    out = []
    for m in re.finditer(rx, text, re.M):
        name = next((g for g in m.groups() if g), None)
        if name and name not in out:
            out.append(name)
    return out[:40]


def strip_header(text: str, path: str) -> str:
    c = comment_for(path)
    if not c:
        return text
    lines = text.split("\n")
    start = 1 if lines and lines[0].startswith("#!") else 0
    if len(lines) > start and lines[start].strip() == f"{c} {BEGIN}":
        for i in range(start + 1, min(len(lines), start + MAX_LINES + 4)):
            if lines[i].strip() == f"{c} {END}":
                return "\n".join(lines[:start] + lines[i + 1:])
    return text


def read_header(text: str, path: str) -> str | None:
    c = comment_for(path)
    if not c:
        return None
    body = strip_header(text, path)
    if body == text:
        return None
    lines = text.split("\n")
    start = 1 if lines[0].startswith("#!") else 0
    n = len(lines) - len(body.split("\n"))
    return "\n".join(lines[start:start + n])


def make_header(path: str, text: str, purpose: str = "", spec: str = "", uses=()) -> str:
    c = comment_for(path)
    if not c:
        raise ValueError(f"No comment syntax known for {path}")
    exp = ", ".join(exports(path, strip_header(text, path))) or "(none detected)"
    rows = [BEGIN, f"file: {path}"]
    if purpose:
        rows.append("purpose: " + " ".join(purpose.split())[:150])
    rows += [f"exports: {exp}"[:200], ("uses: " + ", ".join(uses))[:200] if uses else "uses: (none)"]
    if spec:
        rows.append(f"spec: {spec}")
    rows.append(END)
    return "\n".join(f"{c} {r}" for r in rows) + "\n"


def apply_header(path: str, text: str, **kw) -> str:
    """Insert or refresh the header, preserving a shebang. Idempotent."""
    body = strip_header(text, path)
    lines = body.split("\n", 1) if body.startswith("#!") else None
    hdr = make_header(path, body, **kw)
    if lines:
        return lines[0] + "\n" + hdr + (lines[1] if len(lines) > 1 else "")
    return hdr + body


def imports(path: str, text: str) -> list[str]:
    rx = _USES.get(Path(path).suffix.lower())
    if not rx:
        return []
    out = []
    for m in re.finditer(rx, text, re.M):
        parts = [g for g in m.groups() if g]
        if parts:
            out.append("::".join(parts) if Path(path).suffix == ".rs" else parts[0])
    return out


def resolve(path: str, ref: str, files: set[str]) -> str | None:
    """Best-effort mapping of an import reference to a project file (regex-level, not a compiler)."""
    p = Path(path)
    ext = p.suffix.lower()
    cands = []
    if ext == ".py":
        dots = len(ref) - len(ref.lstrip("."))
        mod = ref.lstrip(".").replace(".", "/")
        base = p.parent
        for _ in range(max(dots - 1, 0)):
            base = base.parent
        roots = [base] if dots else [Path(""), Path("src")]
        for r in roots:
            cands += [str(r / (mod + ".py")), str(r / mod / "__init__.py")]
    elif ext in (".js", ".mjs", ".ts", ".tsx", ".jsx"):
        if ref.startswith("."):
            t = Path(*(p.parent / ref).parts)
            t = Path(re.sub(r"(^|/)\./", r"\1", str(t)))
            norm = []
            for part in t.parts:
                if part == "..":
                    norm and norm.pop()
                elif part != ".":
                    norm.append(part)
            t = "/".join(norm)
            cands += [t] + [t + e for e in (".js", ".ts", ".mjs", ".tsx", ".jsx")] + [t + "/index.js", t + "/index.ts"]
    elif ext == ".rs":
        segs = [s for s in ref.split("::") if s and s not in ("crate", "self", "super")]
        crate_root = next((str(a) for a in p.parents if (a / "Cargo.toml").name and str(a).endswith("src")), "src")
        for i in range(len(segs), 0, -1):
            stem = "/".join(segs[:i])
            for root in {crate_root, str(p.parent)}:
                cands += [f"{root}/{stem}.rs", f"{root}/{stem}/mod.rs"]
    for c in cands:
        c = c.lstrip("./") if c.startswith("./") else c
        if c in files and c != path:
            return c
    return None


def graph(texts: dict[str, str]) -> dict[str, list[str]]:
    """{file: [project files it uses]} from source texts."""
    files = set(texts)
    g = {}
    for f, t in texts.items():
        deps = []
        for ref in imports(f, t):
            r = resolve(f, ref, files)
            if r and r not in deps:
                deps.append(r)
        g[f] = deps
    return g


def impacted(g: dict[str, list[str]], target: str) -> list[str]:
    """Every file that directly or transitively depends on `target` (reverse closure)."""
    rev = {}
    for f, ds in g.items():
        for d in ds:
            rev.setdefault(d, []).append(f)
    seen, stack = [], [target]
    while stack:
        for u in rev.get(stack.pop(), []):
            if u not in seen and u != target:
                seen.append(u)
                stack.append(u)
    return sorted(seen)
