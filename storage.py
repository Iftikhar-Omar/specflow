# File: storage.py
# Directory: specflow-reference/
"""Bounded cleanup of registered generated work; never a generic folder sweeper.

The coordinator excludes its own jobs. The user must also stop external writers;
this local tool cannot lock arbitrary editors or Cargo processes.
"""
from __future__ import annotations
import compat
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import time
import uuid


def inventory(root: Path, content=True):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Generated root is missing, not a directory, or a symlink")
    result, total = {}, 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            p = Path(directory) / name
            if p.is_symlink():
                raise ValueError("Cleanup preserves trees containing symlinks")
        for name in files:
            p = Path(directory) / name
            rel = p.relative_to(root).as_posix()
            if rel == ".git":
                continue
            if p.is_symlink() or not p.is_file():
                raise ValueError("Cleanup preserves non-regular files")
            st = p.stat(); total += st.st_size
            if content and total > 64 * 1024**2:
                raise ValueError("Candidate too large for bounded cleanup review")
            checksum = hashlib.sha256(p.read_bytes()).hexdigest() if content else None
            result[rel] = [st.st_size, st.st_mtime_ns, st.st_ino, st.st_mode & 0o777, checksum]
    stamp = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return {"stamp": stamp, "bytes": total, "files": result}


class Storage:
    def __init__(self, desk):
        self.d = desk
        self.plans = {}

    def managed(self, path, candidate=False):
        d = self.d; path = Path(path)
        if d.state.is_symlink() or d.state.resolve() != d.root / ".factory":
            raise ValueError("Control directory changed")
        base = d.state / "candidates" if candidate else d.state
        if base.is_symlink() or path.is_symlink() or path.parent != base:
            raise ValueError("Not an owned direct generated child")
        if candidate and not re.fullmatch(r"[a-f0-9]{32}", path.name):
            raise ValueError("Unknown candidate directory name")
        if not path.resolve().is_relative_to(base.resolve()) or path.resolve() == base.resolve():
            raise ValueError("Unsafe generated path")
        return path

    def candidate_info(self, path):
        path = self.managed(path, candidate=True)
        with self.d.db() as c:
            row = c.execute("SELECT * FROM candidates WHERE path=?", (str(path),)).fetchone()
            protected = c.execute("SELECT id FROM tasks WHERE candidate=? AND status IN "
                                  "('REVIEW','VERIFYING','ACCEPTING','BLOCKED')", (str(path),)).fetchone()
        if row is None or row["state"] not in {"FAILED", "ACCEPTED"} or protected:
            raise ValueError("Unknown, active, or blocked candidate is preserved")
        records = self.d.git("worktree", "list", "--porcelain").strip().split("\n\n")
        entry = next((x for x in records if x.splitlines() and x.splitlines()[0].startswith("worktree ")
                      and Path(x.splitlines()[0][9:]).resolve() == path), None)
        if not entry or any(x.startswith(("locked", "prunable")) for x in entry.splitlines()):
            raise ValueError("Worktree is missing from Git, locked, or requires repair")
        if Path(self.d.git("rev-parse", "--show-toplevel", cwd=path).strip()).resolve() != path:
            raise ValueError("Candidate Git location changed")
        return dict(row)

    def remove_accepted(self, path):
        """Automatic removal is restricted to clean, merged, registered candidates."""
        path = Path(path)
        row = self.candidate_info(path)
        if row["state"] != "ACCEPTED":
            raise ValueError("Only accepted worktrees can be removed automatically")
        self.d.git("merge-base", "--is-ancestor", self.d.git("rev-parse", "HEAD", cwd=path).strip(), "HEAD")
        compat.unprovision(self.d.root, path)   # links to the project's tooling go first, never their targets
        if self.d.git("status", "--porcelain", "--untracked-files=all", cwd=path).strip() or self.d.git("ls-files", "--others", cwd=path).strip():
            raise ValueError("Candidate contains extra or modified files; review cleanup instead")
        self.d.git("worktree", "remove", str(path))  # Git refusal is final. No raw-delete fallback.
        with self.d.db() as c:
            c.execute("UPDATE candidates SET state='REMOVED' WHERE path=?", (str(path),))
        return {"removed": not path.exists()}

    def preview(self, groups):
        if not isinstance(groups, list) or not groups or len(set(groups)) != len(groups) or any(
            g not in {"candidates", "build-cache"} for g in groups
        ):
            raise ValueError("Select distinct candidates/build-cache groups")
        with self.d.lock:
            if self.d.busy:
                raise ValueError("Wait for the active operation")
            items, preserved = [], []
            if "candidates" in groups:
                root = self.d.state / "candidates"
                if root.is_symlink():
                    raise ValueError("Candidate root is a symlink")
                for p in root.iterdir() if root.exists() else []:
                    try:
                        row = self.candidate_info(p)
                        snap = inventory(p)
                        items.append({"group": "candidates", "path": str(p), "state": row["state"],
                                      "stamp": snap["stamp"], "bytes": snap["bytes"], "files": len(snap["files"]),
                                      "action": "save recovery copy, then remove worktree"})
                    except (ValueError, RuntimeError) as e:
                        preserved.append({"path": str(p), "reason": str(e)})
            if "build-cache" in groups:
                p = self.managed(self.d.state / "build-cache")
                if p.exists():
                    snap = inventory(p, content=False)
                    items.append({"group": "build-cache", "path": str(p), "stamp": snap["stamp"],
                                  "bytes": snap["bytes"], "files": len(snap["files"]),
                                  "action": "delete rebuildable cache after external writers stop"})
            key = secrets.token_hex(24)
            plan = {"plan_id": key, "expires_at": time.time() + 120, "groups": groups,
                    "items": items, "preserved": preserved,
                    "requires_external_writers_stopped": True}
            self.plans = {k: v for k, v in self.plans.items() if v["expires_at"] > time.time()}
            self.plans[key] = plan
            return plan

    def archive(self, path, snap):
        self.d.history_owner()
        used = sum(p.stat().st_size for p in self.d.history_dir.rglob("*") if p.is_file() and not p.is_symlink())
        if snap["bytes"] > 5 * 1024**2 or used + snap["bytes"] > 50 * 1024**2:
            raise ValueError("Recovery-copy budget reached; candidate preserved")
        if shutil.disk_usage(self.d.history_dir).free < self.d.reserve + snap["bytes"]:
            raise ValueError("No headroom for recovery copy; candidate preserved")
        dest = self.d.history_dir / "candidate-recovery" / (path.name + "-" + uuid.uuid4().hex[:8])
        if dest.parent.is_symlink():
            raise ValueError("Recovery root is a symlink")
        dest.mkdir(parents=True)
        for rel, info in snap["files"].items():
            data = (path / rel).read_bytes()
            if hashlib.sha256(data).hexdigest() != info[4]:
                raise ValueError("Candidate changed while archiving; original preserved")
            target = dest / "files" / rel
            target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(data)
            target.chmod(0o755 if info[3] & 0o111 else 0o644)
        (dest / "RECOVERY.json").write_text(json.dumps({"source": str(path), "files": snap["files"]}, indent=2), encoding="utf-8")
        return dest

    def execute(self, key, external_writers_stopped=False):
        with self.d.lock:
            plan = self.plans.pop(key, None)
            if plan is None or plan["expires_at"] <= time.time():
                raise ValueError("Cleanup preview expired or was already used")
            if external_writers_stopped is not True or self.d.busy:
                raise ValueError("Stop external builds/editors and wait for the active operation")
            # Validate the entire reviewed plan before deleting any item.
            for item in plan["items"]:
                p = Path(item["path"])
                self.managed(p, candidate=item["group"] == "candidates")
                if item["group"] == "candidates":
                    self.candidate_info(p)
                if inventory(p, content=item["group"] == "candidates")["stamp"] != item["stamp"]:
                    raise ValueError("Cleanup inputs changed; request a new preview")
            result = {"removed_apparent_bytes": 0, "preserved_copy_bytes": 0, "removed_worktrees": 0,
                      "completed": [], "failed": [], "recovery_copies": []}
            before = shutil.disk_usage(self.d.state).free
            for item in plan["items"]:
                p = Path(item["path"])
                try:
                    if item["group"] == "candidates":
                        snap = inventory(p); dest = self.archive(p, snap)
                        result["recovery_copies"].append(str(dest)); result["preserved_copy_bytes"] += snap["bytes"]
                        self.candidate_info(p)
                        if inventory(p)["stamp"] != snap["stamp"]:
                            raise ValueError("Candidate changed after recovery copy; original preserved")
                        self.d.git("worktree", "remove", "--force", str(p))
                        with self.d.db() as c:
                            c.execute("UPDATE candidates SET state='REMOVED',recovery=? WHERE path=?", (str(dest), str(p)))
                            self.d.event(c, None, "CANDIDATE_ARCHIVED_AND_REMOVED", json.dumps({"path":str(p),"recovery":str(dest)}))
                        result["removed_worktrees"] += 1
                    else:
                        # Only this reviewed direct tool-cache root, never arbitrary target folders.
                        self.managed(p)
                        if inventory(p, content=False)["stamp"] != item["stamp"]:
                            raise ValueError("Cache changed after preview")
                        shutil.rmtree(p)
                    if p.exists():
                        raise ValueError("Removal did not complete")
                    result["removed_apparent_bytes"] += item["bytes"]
                    result["completed"].append(str(p))
                except Exception as e:
                    result["failed"].append({"path": str(p), "error": str(e)})
            result["observed_free_space_delta"] = shutil.disk_usage(self.d.state).free - before
            result["space_note"] = "Apparent bytes removed are not net space reclaimed; recovery copies and other disk activity affect free space."
            return result
