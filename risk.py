# File: risk.py
# Directory: specflow-reference/
"""Risk tiers for declared write paths, and a pre-send secret scan (labels only, never values)."""
import re

_HIGH_NAMES = re.compile(r"(?i)(^|/)(Dockerfile|Makefile|justfile|build\.rs|setup\.py|pyproject\.toml|Cargo\.toml|"
                         r"Cargo\.lock|package\.json|package-lock\.json|requirements[^/]*\.txt)$")
_HIGH_DIRS = re.compile(r"(?i)(^|/)(\.github|\.gitlab-ci[^/]*|\.circleci|migrations?|db/migrate)(/|$)")
_HIGH_EXT = re.compile(r"(?i)\.(sh|bat|ps1|cmd|sql)$")
_KEYWORDS = ("auth", "login", "session", "permission", "rbac", "acl", "payment", "billing", "invoice",
             "ledger", "tax", "crypt", "secret", "token", "password", "credential")  # conservative: false positives only add a checkbox

_SECRETS = {
    "AWS access key": r"AKIA[0-9A-Z]{16}",
    "private key block": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "Anthropic-style key": r"sk-ant-[A-Za-z0-9_-]{20,}",
    "API secret key": r"sk-[A-Za-z0-9]{32,}",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{36,}",
    "Slack token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    "JWT": r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}",
    "hard-coded credential": r"(?i)(api[_-]?key|secret|passw(or)?d|token)\s*[:=]\s*['\"][^'\"\s]{12,}['\"]",
}


def classify(paths):
    reasons = []
    for p in paths:
        low = p.lower()
        segs = [s for s in re.split(r"[/_.\-]", low) if s]
        if _HIGH_NAMES.search(p) or _HIGH_DIRS.search(p) or _HIGH_EXT.search(p):
            reasons.append(f"{p}: build, CI, script, or migration file (runs with your privileges)")
        elif any(s.startswith(k) for s in segs for k in _KEYWORDS):
            reasons.append(f"{p}: touches authentication, permissions, money, or secrets")
    tier = "high" if reasons else ("medium" if len(paths) > 3 else "low")
    return {"tier": tier, "reasons": reasons}


def scan_secrets(text):
    return sorted(label for label, rx in _SECRETS.items() if re.search(rx, text))
