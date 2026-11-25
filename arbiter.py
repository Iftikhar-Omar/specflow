# File: arbiter.py
# Directory: specflow-reference/
"""The arbiter: when a code job keeps failing its own test, ask a model whether the TEST or the CODE contradicts the
SPEC, instead of burning every attempt on code that was never wrong.

Pure helpers only (prompt, verdict parsing, safety guards); the fleet decides when to call it and applies the result."""
from __future__ import annotations

import json
import re

MAX_PER_JOB = 2
FAILURE = re.compile(r"test result: FAILED|panicked at|AssertionError|FAIL\s+\S*tests?/|Tests\s+\d+ failed|"
                     r"error(\[E\d+\])?:[^\n]*\n\s*-->\s*\S*tests?/")
VERDICT = re.compile(r"\{[^{}]*\"verdict\"[^{}]*\}", re.S)
TEST_MARKERS = re.compile(r"#\[test\]|\bit\(|\btest\(|\bit\.each\(|\btest\.each\(")


def looks_like_test_failure(log: str) -> bool:
    return bool(FAILURE.search(log or ""))


def prompt(spec: str, test_path: str, test_text: str, code: str, failure: str) -> str:
    return (
        "You are the ARBITER. A test file and the code written for it disagree, and the code job keeps failing.\n"
        "The SPEC is the only authority. For each failing assertion or compile error decide who contradicts the spec:\n"
        "- TEST wrong: the expected value, input or helper is not what the spec says (wrong arithmetic, a rule "
        "misread, an API that does not exist, an unstable or forbidden feature, an ambiguous call).\n"
        "- CODE wrong: the test follows the spec and the code does not.\n"
        "- SPEC wrong: the spec contradicts itself or is impossible; only a person can fix that.\n"
        "Do not change an expected value that the spec states verbatim in an example row. Do not delete tests to make "
        "failures go away; keep every test that the spec supports.\n\n"
        'Start your reply with one line of JSON: {"verdict": "test"|"code"|"spec"|"both", "reasons": ["R-id or spec '
        'quote and what is wrong, one short string per failure"], "lesson": "one general sentence that would have '
        'prevented this class of mistake, or empty"}\n'
        f"If the verdict is test or both, then give the COMPLETE corrected test file exactly as:\n"
        f"=== FILE: {test_path} ===\n```\n<complete file content>\n```\n=== END ===\n"
        "Otherwise give no file.\n\n"
        f"SPEC:\n{spec[:40_000]}\n\nTEST ({test_path}):\n{test_text[:60_000]}\n\n"
        f"CURRENT CODE:\n{code[:30_000]}\n\nFAILURE OUTPUT:\n{failure[-5000:]}\n")


def parse_verdict(reply: str) -> dict:
    """The JSON verdict, or {} when the reply has none; verdict is lower-cased and limited to the known values."""
    m = VERDICT.search(reply or "")
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    v = str(data.get("verdict", "")).lower()
    if v not in ("test", "code", "spec", "both"):
        return {}
    raw = data.get("reasons")
    raw = raw if isinstance(raw, list) else ([raw] if isinstance(raw, str) and raw else [])   # a bare string is one reason
    reasons = [str(x)[:300] for x in raw if isinstance(x, (str, int, float))][:12]
    return {"verdict": v, "reasons": reasons, "lesson": str(data.get("lesson") or "")[:300]}


def keeps_enough_tests(old: str, new: str, floor: float = 0.7) -> bool:
    """A corrected test may not quietly drop the suite: at least `floor` of the test markers and of the length stay."""
    n_old, n_new = len(TEST_MARKERS.findall(old)), len(TEST_MARKERS.findall(new))
    if n_old and n_new < floor * n_old:
        return False
    return len(new) >= floor * len(old)
