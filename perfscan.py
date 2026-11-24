# File: perfscan.py
# Directory: specflow-reference/
"""Mechanical efficiency review of generated code (zero tokens). Warnings only: heuristics, not proof.

Finds structural problems cheap models commonly write: database or network calls inside loops (N+1),
sequential awaits, whole-file reads, unbounded queues, blocking sleeps, SELECT *."""
from __future__ import annotations

from pathlib import Path
import re

LOOP_START = re.compile(r"^\s*(?:async\s+)?(?:for|while|loop)\b|\.(?:forEach|for_each|map|flatMap)\s*\(")
DB_CALL = re.compile(r"\.(?:execute|executemany|query|query_row|query_one|fetch_one|fetch_all|fetch_optional|prepare)\s*\(|"
                     r"\bsqlx::query|\bsession\.(?:get|query)\(|\bcursor\.")
NET_CALL = re.compile(r"\brequests\.(?:get|post|put|delete)\(|\bfetch\(|\breqwest::|\bhttpx\.|\burllib\.request\.urlopen\(|\baxios\.")
BRACE_EXT = {".rs", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".go", ".java", ".kt", ".swift", ".c", ".cpp"}


def _loop_lines(lines: list[str], ext: str) -> set[int]:
    inside: set[int] = set()
    if ext == ".py":
        for i, ln in enumerate(lines):
            if re.match(r"^\s*(?:async\s+)?(?:for|while)\b.*:\s*(?:#.*)?$", ln):
                ind = len(ln) - len(ln.lstrip())
                for j in range(i + 1, len(lines)):
                    t = lines[j]
                    if t.strip() and len(t) - len(t.lstrip()) <= ind:
                        break
                    inside.add(j)
        return inside
    depth, stack = 0, []
    for i, ln in enumerate(lines):
        code = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', '""', ln.split("//")[0])
        if stack:
            inside.add(i)
        if LOOP_START.search(code) and "{" in code:
            stack.append(depth)
        depth += code.count("{") - code.count("}")
        while stack and depth <= stack[-1]:
            stack.pop()
    return inside


def scan(path: str, text: str) -> list[str]:
    ext = Path(path).suffix.lower()
    if ext not in BRACE_EXT | {".py"} | {".sql"}:
        return []
    lines = text.split("\n")
    loops = _loop_lines(lines, ext) if ext != ".sql" else set()
    flags: list[str] = []

    def add(i, msg):
        if len(flags) < 12:
            flags.append(f"line {i + 1}: {msg}")

    clones = 0
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith(("#", "//", "*", "/*")):
            continue
        if i in loops and DB_CALL.search(ln):
            add(i, "database call inside a loop (N+1 risk): fetch everything needed in one query")
        elif i in loops and NET_CALL.search(ln):
            add(i, "network call inside a loop: batch the requests or run them concurrently with a limit")
        if i in loops and ext in {".js", ".mjs", ".ts", ".tsx", ".jsx"} and re.search(r"\bawait\b", ln) and not re.search(r"Promise\.all", ln):
            add(i, "await inside a loop runs one at a time: use Promise.all (bounded) if the items are independent")
        if re.search(r"(?i)select\s+\*", ln):
            add(i, "SELECT * reads every column: list only the columns needed")
        if ext == ".py" and re.search(r"\.readlines\(\)|\bread_text\(\)|\.read\(\)\s*\.split", ln):
            add(i, "reads a whole file into memory: iterate line by line if the file can be large")
        if ext == ".rs" and re.search(r"\bread_to_string\(|\bfs::read\(", ln):
            add(i, "reads a whole file into memory: stream it if the file can be large")
        if ext in {".js", ".mjs", ".ts"} and re.search(r"\breadFileSync\(", ln):
            add(i, "synchronous read blocks the server thread")
        if re.search(r"\btime\.sleep\(|thread::sleep\(|\bsleep\(\s*\d", ln) and "test" not in path.lower():
            add(i, "sleep blocks a worker: use an event, timer, or async wait")
        if ext == ".rs" and re.search(r"unbounded_channel|mpsc::channel\(\)|crossbeam_channel::unbounded", ln):
            add(i, "unbounded queue can grow without limit: use a bounded channel")
        if ext == ".rs" and re.search(r"\bblock_on\(", ln):
            add(i, "block_on inside async code can stall the runtime")
        if ext in BRACE_EXT and re.search(r"innerHTML\s*\+=", ln) and i in loops:
            add(i, "innerHTML += in a loop rebuilds the page each time: build once, then insert")
        if ext == ".rs":
            clones += ln.count(".clone()")
    if clones > 15:
        flags.append(f"{clones} clone() calls: check for copies that borrowing would avoid")
    return flags
