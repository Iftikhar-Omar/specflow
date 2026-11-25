# File: lessons.py
# Directory: specflow-reference/
"""Scoped lessons: past mistakes, shown only to the jobs they apply to, and optionally enforced on replies.

A lesson file lives in the project's `lessons/` folder (setting `lessons_dir`). It starts with a small header:

    ---
    applies: kind=test,code; lang=rust; paths=crates/**
    reject:
      - GlobalAlloc|unsafe impl => The workspace forbids unsafe; do not write a counting allocator.
    ---
    - One short bullet per lesson, written as an instruction.

`applies` fields are optional; an empty field matches everything. `kind` is spec, test or code, `lang` comes from the
file extension, `paths` are globs on the target file. Only matching lessons reach a job's prompt (capped at BUDGET
characters, so a lesson for one field of work never taxes another). Each `reject` line is a regular expression and a
message: a reply that matches it is refused before anything runs, with the message as feedback."""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path

BUDGET = 24000
EXT_LANG = {".rs": "rust", ".ts": "ts", ".tsx": "ts", ".js": "ts", ".mjs": "ts", ".jsx": "ts", ".py": "python",
            ".astro": "astro", ".css": "css", ".html": "html", ".sql": "sql"}
KIND_ALIAS = {"describe": "spec", "chartest": "test"}


class Lesson:
    def __init__(self, name, kinds, langs, paths, rejects, body, fixes=()):
        self.name, self.kinds, self.langs, self.paths, self.rejects, self.body = name, kinds, langs, paths, rejects, body
        self.fixes = list(fixes)

    def applies(self, kind, path):
        kind = KIND_ALIAS.get(kind, kind)
        return ((not self.kinds or kind in self.kinds)
                and (not self.langs or lang_of(path) in self.langs)
                and (not self.paths or any(fnmatch.fnmatch(path, g) for g in self.paths)))


def lang_of(path) -> str:
    return EXT_LANG.get(Path(path).suffix.lower(), "")


def _split(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def parse(name: str, text: str) -> Lesson | None:
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return Lesson(name, [], [], [], [], text.strip())
    try:
        end = lines.index("---", 1)
    except ValueError:
        return None
    kinds, langs, paths, rejects, fixes, mode = [], [], [], [], [], ""
    for ln in lines[1:end]:
        s = ln.strip()
        if s.startswith("applies:"):
            mode = ""
            for field in s[len("applies:"):].split(";"):
                k, _, v = field.partition("=")
                {"kind": kinds, "lang": langs, "paths": paths}.get(k.strip(), []).extend(_split(v))
        elif s.startswith("reject:"):
            mode = "reject"
        elif s.startswith("fix:"):
            mode = "fix"
        elif mode and s.startswith("- "):
            pattern, _, message = s[2:].partition("=>")
            try:
                rx = re.compile(pattern.strip())
            except re.error:
                continue   # a broken pattern must never block work
            if mode == "reject":
                rejects.append((rx, message.strip() or "matches a known mistake"))
            else:
                fixes.append((rx, message.strip()))   # the replacement text (may use \1 groups)
        elif s:
            mode = ""
    return Lesson(name, kinds, langs, paths, rejects, "\n".join(lines[end + 1:]).strip(), fixes)


def load(root, dirname="lessons") -> list[Lesson]:
    d = Path(root) / dirname
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.md")):
        if p.name.startswith(("_", "README")):
            continue   # `_proposed.md` holds unreviewed ideas; they are not applied until promoted
        try:
            lz = parse(p.stem, p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if lz is not None:
            out.append(lz)
    return out


def select(lessons, kind, path) -> list[Lesson]:
    return [lz for lz in lessons if lz.applies(kind, path)]


def render(lessons, budget=BUDGET) -> str:
    """The prompt block for the matching lessons, trimmed to the budget (whole lessons first, then a clipped one)."""
    if not lessons:
        return ""
    lessons = sorted(lessons, key=lambda lz: (not lz.paths, not lz.langs))   # the most specific lessons first, so a trim never drops them
    out, used = ["LESSONS FROM EARLIER WORK ON THIS PROJECT (each is a mistake already made once; do not repeat it):"], 0
    for lz in lessons:
        if not lz.body:
            continue
        block = f"[{lz.name}]\n{lz.body}"
        if used + len(block) > budget:
            block = block[: max(0, budget - used)].rsplit("\n", 1)[0]
            if block:
                out.append(block + "\n[more lessons trimmed]")
            break
        out.append(block)
        used += len(block)
    return "\n".join(out) if len(out) > 1 else ""


def violations(lessons, kind, path, content) -> list[str]:
    """Messages for every reject pattern of an applicable lesson that the reply content matches."""
    found = []
    for lz in select(lessons, kind, path):
        for rx, message in lz.rejects:
            m = rx.search(content)
            if m:
                line = content.count("\n", 0, m.start()) + 1
                found.append(f"[{lz.name}] line {line}: {message}")
    return found


_NO_ITEM = re.compile(r"no [^`\n]*named\s+`[^`]+`\s+(?:found )?(?:for|on)\s+(?:reference\s+`&?|struct\s+`|enum\s+`|trait\s+`|type\s+`|union\s+`)([^`]+)`")


def api_hints(lessons, failure: str, cap: int = 3000) -> str:
    """When the compiler says "no method named `get` found for struct `Paisa`", find the real API of that type in the
    lessons (a line starting "- `impl Paisa`", "- `enum PaymentStatus`" ...) and return those lines, so the next attempt
    sees the true names instead of guessing again."""
    names = []
    for m in _NO_ITEM.finditer(failure or ""):
        t = re.split(r"[<:]", m.group(1).strip().lstrip("&"))
        t = [x for x in re.split(r"::", m.group(1).split("<")[0].strip().lstrip("&")) if x]
        if t and t[-1] not in names:
            names.append(t[-1])
    out, used = [], 0
    for name in names:
        for lz in lessons:
            for line in lz.body.splitlines():
                if re.match(rf"- `(?:impl|enum|struct|trait) {re.escape(name)}\b", line) and line not in out and used + len(line) < cap:
                    out.append(line); used += len(line)
    return ("THE REAL API OF THE TYPES YOUR COMPILER ERRORS ARE ABOUT (use these names, they are generated from the source):\n"
            + "\n".join(out)) if out else ""


_RUSTC_ERR = re.compile(r"^error(?:\[(E\d+)\])?: ([^\n]+)\n\s*--> ([^\n]+)", re.M)


def compact_errors(failure: str, cap: int = 6000) -> str:
    """Every compiler error of a failed check as one short line (`file:line message`), de-duplicated. The raw log tail
    is cut at a few thousand characters, so a retry used to see only the last few of 20 or 40 errors and fixed those."""
    seen, lines = set(), []
    for code, msg, where in _RUSTC_ERR.findall(failure or ""):
        if msg.startswith("aborting due to") or msg.startswith("could not compile"):
            continue
        line = f"{where.strip()}: {msg.strip()}" + (f" [{code}]" if code else "")
        if line not in seen:
            seen.add(line); lines.append(line)
    text = "\n".join(lines)
    return ("EVERY COMPILER ERROR OF THE LAST ATTEMPT (fix all of them, not only the last few):\n" + text[:cap]) if lines else ""


def autofix(lessons, kind, path, content) -> tuple[str, int]:
    """Apply the `fix:` rules of every applicable lesson (regex => replacement, not on comment lines).
    A mistake that is purely mechanical (a method that does not exist, with one right spelling) is corrected instead of
    bounced back to a model that keeps repeating it. Returns the new text and how many substitutions were made."""
    total = 0
    for lz in select(lessons, kind, path):
        for rx, repl in lz.fixes:
            out = []
            for line in content.split("\n"):
                if line.lstrip().startswith("//"):
                    out.append(line)
                    continue
                new, n = rx.subn(repl, line)
                total += n
                out.append(new)
            content = "\n".join(out)
    return content, total
