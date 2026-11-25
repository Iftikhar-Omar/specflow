# File: agentcli.py
# Directory: ./
"""Headless commands so a coding agent (or a person in a terminal) can drive SpecFlow without the browser cockpit.

    python specflow.py agent --repo PATH status
    python specflow.py agent --repo PATH plan-apply plan.json      # validate + write a plan on the integration branch
    python specflow.py agent --repo PATH enqueue specs|tests|code|adopt
    python specflow.py agent --repo PATH prompt JOB_ID             # print a job's exact context packet
    python specflow.py agent --repo PATH reply JOB_ID FILE|-       # check + integrate a reply (manual seam)
    python specflow.py agent --repo PATH run [--consent]           # dispatch queued jobs to the configured models
    python specflow.py agent --repo PATH approve | checkpoint | headers | continue | sync   # sync: main moved, rebase the batch
    python specflow.py agent --repo PATH lessons JOB_ID            # which scoped lessons this job's prompt receives
    python specflow.py agent --repo PATH spec FILE_PATH SPEC.md    # a spec you wrote: checked, committed, spec job done
    python specflow.py agent --repo PATH accept [--waive-reason TEXT]

Every command prints one JSON object. Nothing is pushed or deployed; `accept` only fast-forwards the local branch."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

import cockpit
import compat
import plan as planlib
import routing
import studio


def _open(repo: Path):
    desk = studio.Desk(repo.resolve(), reserve_bytes=0)
    desk.provider, desk.provider_missing = routing.load(desk.root, desk.state)
    return desk, cockpit.get(desk)


def _status(c) -> dict:
    snap = c.fleet.snapshot()
    counts = {}
    for j in snap["jobs"]:
        counts[j["status"]] = counts.get(j["status"], 0) + 1
    stuck = [{"id": j["id"], "log_tail": c.fleet.job(j["id"])["log"][-600:]} for j in snap["jobs"] if j["status"] == "NEEDS_HUMAN"]
    ready = [j["id"] for j in snap["jobs"] if j["status"] == "QUEUED" and not j["waiting_on"]]
    return {"state": snap["state"], "counts": counts, "ready": ready[:50], "needs_human": stuck[:20],
            "approved": snap["approved"], "batch": snap["batch_evidence"], "batch_commits": snap["batch_commits"],
            "provider": snap["provider"], "usage": snap["usage"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="specflow.py agent", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=Path("."))
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("status", "approve", "checkpoint", "headers", "continue", "sync"):
        sub.add_parser(n)
    sub.add_parser("plan-apply").add_argument("file", type=Path)
    sub.add_parser("lessons").add_argument("job")
    sub.add_parser("attempt").add_argument("job")
    r = sub.add_parser("spec"); r.add_argument("path"); r.add_argument("file")
    sub.add_parser("enqueue").add_argument("phase", choices=("specs", "tests", "code", "adopt"))
    sub.add_parser("prompt").add_argument("job")
    r = sub.add_parser("reply"); r.add_argument("job"); r.add_argument("file")
    r = sub.add_parser("run"); r.add_argument("--consent", action="store_true",
                                              help="allow sending job context to the configured model provider")
    r.add_argument("--timeout", type=int, default=3600)
    sub.add_parser("accept").add_argument("--waive-reason", default="")
    a = ap.parse_args(argv)
    desk, c = _open(a.repo)
    try:
        if a.cmd == "status":
            out = _status(c)
        elif a.cmd == "plan-apply":
            plan = planlib.parse_json_reply(compat.read_text(a.file))
            existing = planlib.load(c.fleet.integ)
            if existing:   # extend: existing entries stay exactly as they are
                have = {f["path"] for f in existing["files"]}
                plan["files"] = existing["files"] + [f for f in plan.get("files", []) if f["path"] not in have]
                mids = {m["id"] for m in existing["modules"]}
                plan["modules"] = existing["modules"] + [m for m in plan.get("modules", []) if m["id"] not in mids]
                pids = {p["id"] for p in existing.get("products", [])}
                plan["products"] = existing.get("products", []) + [p for p in plan.get("products", []) if p["id"] not in pids]
                plan["adrs"] = existing.get("adrs", []) + plan.get("adrs", [])
            with c.fleet.integrate_lock:
                written = planlib.materialize(c.fleet.integ, plan)
                commit = c.fleet._commit("SpecFlow plan: " + str(plan.get("project", {}).get("name", "project")), written)
            out = {"written": written, "commit": commit}
        elif a.cmd == "enqueue":
            out = c.fleet.enqueue(a.phase)
        elif a.cmd == "headers":
            c.fleet.run_header_jobs(); out = _status(c)
        elif a.cmd == "prompt":
            print(c.fleet.manual_prompt(a.job)); return 0
        elif a.cmd == "reply":
            text = sys.stdin.read() if a.file == "-" else compat.read_text(a.file)
            out = c.fleet.manual_reply(a.job, text)
        elif a.cmd == "run":
            if desk.provider is None:
                out = {"error": "No model provider configured", "missing": desk.provider_missing}
            else:
                if a.consent:
                    desk.set_provider_consent(True)
                c.fleet.start()
                end = time.time() + a.timeout
                while c.fleet.thread.is_alive() and time.time() < end:
                    time.sleep(2)
                if c.fleet.thread.is_alive():
                    c.fleet.pause(); c.fleet.thread.join(timeout=600)
                out = _status(c)
        elif a.cmd == "spec":   # a spec written by the lead: checked, committed, spec job done
            text = sys.stdin.read() if a.file == "-" else compat.read_text(a.file)
            out = c.fleet.accept_lead_spec(a.path, text)
        elif a.cmd == "attempt":   # print the last failed attempt of a job (fix a few lines, then prompt + reply)
            print(c.fleet.last_attempt(a.job)); return 0
        elif a.cmd == "lessons":   # which lessons would this job receive?
            names, text = c.fleet.lessons_for(a.job)
            out = {"job": a.job, "lessons": names, "characters": len(text)}
        elif a.cmd == "sync":   # main moved during the batch (for example the lead committed a setting): rebase, then re-check
            out = c.fleet.sync()
        elif a.cmd == "approve":
            c.fleet.approve(True); out = {"approved": c.fleet.approved()}
        elif a.cmd == "checkpoint":
            out = c.fleet.run_checkpoint()
        elif a.cmd == "continue":   # clears a failed-checkpoint stop; the failed evidence stays recorded
            c.fleet.continue_anyway(); out = _status(c)
        else:   # accept
            out = c.fleet.accept_batch(waive=bool(a.waive_reason), reason=a.waive_reason)
        print(json.dumps(out, indent=2, default=str))
        return 0
    except (ValueError, RuntimeError) as e:
        print(json.dumps({"error": str(e)[-3000:]}, indent=2))
        return 1
    finally:
        c.fleet.close()
        desk.close()


if __name__ == "__main__":
    raise SystemExit(main())
