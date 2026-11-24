# File: recovery.py
# Directory: specflow-reference/
"""Plain-language diagnosis and safe, server-verified recovery for blocked tasks."""
import json


def _merged(desk, commit):
    if not commit:
        return False
    try:
        desk.git("merge-base", "--is-ancestor", commit, "HEAD")
        return True
    except Exception:
        return False


def _recommend(desk, t, head):
    if _merged(desk, t["commit_id"]):
        return "mark_accepted", "This change is already in your project (the run was interrupted after it was applied)."
    if head and t["base"] and head != t["base"]:
        return "requeue", "Your project changed after this task started. Re-queue it; a fresh candidate will be built on the current code."
    return "requeue", "The run was interrupted before finishing. Your project was not changed. Re-queue to try again."


def diagnose(desk):
    items = []
    with desk.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM tasks WHERE status='BLOCKED'")]
    try:
        head = desk.head()
    except Exception:
        head = None
    for t in rows:
        action, text = _recommend(desk, t, head)
        items.append({"id": t["id"], "revision": t["rev"], "action": action,
                      "title": json.loads(t["spec"]).get("title", ""), "text": text})
    try:
        if not desk.clean():
            items.append({"id": None, "revision": 0, "action": "info", "title": "Uncommitted changes",
                          "text": "Your project has uncommitted changes. SpecFlow never touches them; commit or stash them before starting a task."})
    except Exception:
        pass
    return items


def recover(desk, tid, rev, action):
    with desk.lock, desk.db() as c:
        t = desk.task(c, tid)
        if desk.busy or t["status"] != "BLOCKED" or t["rev"] != rev:
            raise ValueError("Task changed or work is active; refresh first")
        try:
            head = desk.head()
        except Exception:
            head = None
        want, _ = _recommend(desk, t, head)
        if action != want:
            raise ValueError("That recovery action is not safe for this task right now")
        if want == "mark_accepted":
            desk.update(c, t, "ACCEPTED", log=t["log"] + "\nRecovered: change was already applied; marked accepted.")
            if t["candidate"]:
                c.execute("UPDATE candidates SET state='ACCEPTED' WHERE path=?", (t["candidate"],))
        else:
            desk.update(c, t, "QUEUED", log=t["log"] + "\nRecovered: re-queued. Previous candidate is preserved for cleanup.")
    desk.export()
    return {"recovered": want}
