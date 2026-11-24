#!/usr/bin/env python3
# File: specflow.py
# Directory: specflow-reference/
"""Friendly entry point:  init | doctor | start | scan | package | models | agent  (see README).

start opens the cockpit (three workflows, live board, inbox, versions, storage)."""
import argparse
from pathlib import Path
import sys

import doctor


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["agent"]:   # headless commands for coding agents: see agentcli.py
        import agentcli
        return agentcli.main(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "init", "start", "scan", "package", "models"):
        sp = sub.add_parser(name)
        sp.add_argument("--repo", type=Path, default=Path("."))
        if name in ("doctor", "start"):
            sp.add_argument("--port", type=int, default=4400)
    sub.choices["package"].add_argument("--product", required=True)
    sub.choices["start"].add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "init":
        for m in doctor.init_project(a.repo):
            print("-", m)
        return 0
    if a.cmd == "models":
        import routing
        print("Created", routing.write_template(a.repo), "— edit model names, prices and key variable names.")
        return 0
    if a.cmd == "scan":
        import json, adopt
        r = adopt.scan(a.repo)
        r["junk"] = {g: f"{v['bytes'] / 1e9:.2f} GB in {len(v['items'])} folders" for g, v in r["junk"]["groups"].items()}
        print(json.dumps(r, indent=2))
        return 0
    if a.cmd == "package":
        import json, plan
        print(json.dumps(plan.package(a.repo, a.product), indent=2))
        return 0
    items = doctor.checks(a.repo, a.port)
    print(doctor.render(items))
    if a.cmd == "doctor" or not doctor.ok(items):
        return 0 if doctor.ok(items) else 1
    import studio
    sys.argv = ["studio.py", "--repo", str(a.repo), "--port", str(a.port)] + ([] if a.no_browser else ["--open"])
    studio.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
