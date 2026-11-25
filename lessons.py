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

BUDGET = 3000
EXT_LANG = {".rs": "rust", ".ts": "ts", ".tsx": "ts", ".js": "ts", ".mjs": "ts", ".jsx": "ts", ".py": "python",
            ".astro": "astro", ".css": "css", ".html": "html", ".sql": "sql"}
KIND_ALIAS = {"describe": "spec", "chartest": "test"}


class Lesson:
    def __init__(self, name, kinds, langs, paths, rejects, body):
        self.name, self.kinds, self.langs, self.paths, self.rejects, self.body = name, kinds, langs, paths, rejects, body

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
    kinds, langs, paths, rejects, in_reject = [], [], [], [], False
    for ln in lines[1:end]:
        s = ln.strip()
        if s.startswith("applies:"):
            in_reject = False
            for field in s[len("applies:"):].split(";"):
                k, _, v = field.partition("=")
                {"kind": kinds, "lang": langs, "paths": paths}.get(k.strip(), []).extend(_split(v))
        elif s.startswith("reject:"):
            in_reject = True
        elif in_reject and s.startswith("- "):
            pattern, _, message = s[2:].partition("=>")
            try:
                rejects.append((re.compile(pattern.strip()), message.strip() or "matches a known mistake"))
            except re.error:
                continue   # a broken pattern must never block work
        elif s:
            in_reject = False
    return Lesson(name, kinds, langs, paths, rejects, "\n".join(lines[end + 1:]).strip())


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
