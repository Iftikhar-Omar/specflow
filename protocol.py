# File: protocol.py
# Directory: specflow-reference/
"""Complete-response parsing. Never salvage a valid prefix of a broken reply."""
import json
import re


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def json_object(value):
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or len(value.encode()) > 700000:
        raise ValueError("Expected a bounded JSON object")
    text = value.strip()
    fence = re.fullmatch(r"(`{3,})(?:json)?[ \t]*\r?\n(.*?)\r?\n\1", text, re.S)
    if fence:
        text = fence.group(2)
    try:
        result = json.loads(text, object_pairs_hook=_pairs,
                            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite JSON value")))
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON at line {e.lineno}, column {e.colno}; resend a complete response") from e
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def parse_reply_payload(value):
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or len(value.encode()) > 700000:
        raise ValueError("Response must be bounded text or a JSON object")
    text = value.strip()
    if text.startswith("{") or re.match(r"`{3,}(?:json)?[ \t]*\r?\n", text):
        return json_object(text)
    lines = value.lstrip().splitlines(keepends=True)
    headers = {}
    for expected in ("TASK_ID", "REVISION", "BASE_COMMIT"):
        if not lines:
            raise ValueError("Incomplete response metadata")
        m = re.fullmatch(expected + r":[ \t]*(\S+)[ \t]*", lines.pop(0).rstrip("\r\n"))
        if not m:
            raise ValueError("Expected exactly one " + expected + " header in order")
        headers[expected] = m.group(1)
    if not re.fullmatch(r"[1-9][0-9]*", headers["REVISION"]):
        raise ValueError("Invalid revision")
    changes = []
    while lines:
        if not lines[0].strip():
            lines.pop(0); continue
        m = re.fullmatch(r"=== WRITE_FILE: (\S+) \| EXPECTED_SHA256: (null|[a-f0-9]{64}) ===",
                         lines.pop(0).rstrip("\r\n"))
        if not m:
            raise ValueError("Unexpected text or malformed WRITE_FILE header; nothing accepted")
        if not lines:
            raise ValueError("Truncated code block")
        fence = re.fullmatch(r"(`{3,})[A-Za-z0-9_-]*[ \t]*", lines.pop(0).rstrip("\r\n"))
        if not fence:
            raise ValueError("Missing code fence")
        marker, content = fence.group(1), []
        while lines and lines[0].rstrip("\r\n") != marker:
            content.append(lines.pop(0))
        if not lines:
            raise ValueError("Unclosed code fence; resend the complete response")
        lines.pop(0)
        if not lines or lines.pop(0).rstrip("\r\n") != "=== END_WRITE_FILE ===":
            raise ValueError("Missing END_WRITE_FILE marker")
        changes.append({"path": m.group(1), "expected_sha256": None if m.group(2) == "null" else m.group(2),
                        "content": "".join(content)})
    if not changes:
        raise ValueError("No complete changes")
    return {"task_id": headers["TASK_ID"], "revision": int(headers["REVISION"]),
            "base_commit": headers["BASE_COMMIT"], "changes": changes}


def match_eol(new: str, original) -> str:
    """Return `new` using the original file's line endings (LF for new files)."""
    text = new.replace("\r\n", "\n")
    return text.replace("\n", "\r\n") if isinstance(original, str) and "\r\n" in original else text
