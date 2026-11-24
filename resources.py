# File: resources.py
# Directory: specflow-reference/
"""Harness resource gate: run as many checks in parallel as the machine can really afford, no more.

Slots = min(max_slots, free_memory / per_job_memory). Re-evaluated on every wait, so a memory-hungry
browser or build elsewhere makes the harness back off, and it speeds up again when memory frees."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading


def memory_mb():
    """(total_mb, available_mb) best effort; (None, None) when unknown."""
    try:
        if sys.platform.startswith("linux"):
            info = {}
            with open("/proc/meminfo") as fh:
                for ln in fh:
                    k, v = ln.split(":", 1)
                    info[k] = int(v.split()[0])
            return info["MemTotal"] // 1024, info.get("MemAvailable", info["MemFree"]) // 1024
        if sys.platform == "darwin":
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout)
            vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = int(vm.split("page size of ")[1].split()[0])
            n = {k.strip(): int(v.strip().rstrip(".")) for k, v in (ln.split(":") for ln in vm.splitlines()[1:] if ":" in ln)}
            free = (n.get("Pages free", 0) + n.get("Pages inactive", 0) + n.get("Pages speculative", 0)) * page
            return total // 2**20, free // 2**20
        if os.name == "nt":
            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong),
                            ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = M(); m.l = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.tp // 2**20, m.ap // 2**20
    except Exception:
        pass
    return None, None


class Gate:
    def __init__(self, max_slots, per_job_mb=300, reserve_mb=1024, meminfo=memory_mb, cancel=None):
        self.max_slots, self.per_job_mb, self.reserve_mb = max(1, int(max_slots)), per_job_mb, reserve_mb
        self.meminfo, self.cancel = meminfo, cancel
        self.cond, self.running, self.waiting, self.override = threading.Condition(), 0, 0, False

    def allowed(self):
        _, avail = self.meminfo()
        if avail is None:
            return self.max_slots
        fit = max(0, min(self.max_slots, int((avail - self.reserve_mb) // self.per_job_mb)))
        return max(1, fit) if self.override else fit

    def __enter__(self):
        with self.cond:
            self.waiting += 1
            try:
                while self.running >= self.allowed() and not (self.cancel is not None and self.cancel.is_set()):
                    self.cond.wait(1.0)
            finally:
                self.waiting -= 1
            self.running += 1
        return self

    def __exit__(self, *exc):
        with self.cond:
            self.running -= 1
            self.cond.notify_all()

    def snapshot(self):
        total, avail = self.meminfo()
        allowed = self.allowed()
        return {"running": self.running, "allowed_now": allowed, "max": self.max_slots, "waiting": self.waiting,
                "low_memory": allowed == 0, "override": self.override,
                "cores": os.cpu_count() or 1, "ram_total_mb": total, "ram_free_mb": avail}
