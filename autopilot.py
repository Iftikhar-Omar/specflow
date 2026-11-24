# File: autopilot.py
# Directory: specflow-reference/
"""Optional automatic mode: packet -> provider -> submit -> checks, with bounded retries.
It never accepts a candidate; a human always reviews and accepts."""
import json
import threading

import protocol
import risk

SYSTEM = ("You are a careful senior software engineer working from a task packet. Reply with ONLY the requested "
          "structured response, no commentary. Never invent APIs; if required context is missing, say so briefly.")


class AutoError(ValueError):
    pass


class Autopilot:
    def __init__(self, desk, provider, max_attempts=3, verify_timeout=900):
        self.desk, self.provider, self.max_attempts, self.verify_timeout = desk, provider, max_attempts, verify_timeout
        self.lock, self.stop, self.thread = threading.Lock(), threading.Event(), None
        self.status = {"state": "idle", "task": None, "attempt": 0, "message": ""}

    def snapshot(self):
        with self.lock:
            return dict(self.status)

    def _set(self, state, message, **kw):
        with self.lock:
            self.status.update(state=state, message=message, **kw)

    def _task(self, tid):
        with self.desk.db() as c:
            return self.desk.task(c, tid)

    def start(self, tid, rev):
        if not self.desk.provider_consent():
            raise AutoError("Tick the box allowing your files to be sent to the AI provider first")
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                raise AutoError("An automatic run is already in progress")
            if self._task(tid)["rev"] != rev:
                raise AutoError("Task changed; refresh and try again")
            self.stop.clear()
            self.status = {"state": "working", "task": tid, "attempt": 0, "message": "Starting"}
            self.thread = threading.Thread(target=self._run, args=(tid,), daemon=True)
            self.thread.start()

    def cancel(self):
        self.stop.set()
        self.desk.cancel.set()

    def _run(self, tid):
        d, feedback = self.desk, ""
        try:
            for attempt in range(1, self.max_attempts + 1):
                if self.stop.is_set():
                    return self._set("stopped", "Stopped by you.")
                self._set("working", f"Attempt {attempt} of {self.max_attempts}: preparing the task packet", attempt=attempt)
                prompt = d.packet(tid, self._task(tid)["rev"]) + feedback
                leaks = risk.scan_secrets(prompt)
                if leaks:
                    raise AutoError("Possible secrets in the files to be sent (" + ", ".join(leaks) +
                                    "). Nothing was sent. Remove them or narrow the task's read list.")
                rev = self._task(tid)["rev"]
                text, msg, err = None, prompt, ""
                for _ in range(2):
                    self._set("working", f"Attempt {attempt} of {self.max_attempts}: waiting for the AI")
                    text_try = self.provider.complete(SYSTEM, msg, cancel=self.stop)["text"]
                    try:
                        protocol.parse_reply_payload(text_try)
                        text = text_try
                        break
                    except ValueError as e:
                        err = str(e)
                        msg = prompt + f"\n\nYour previous reply was rejected ({err}). Resend one complete, valid response only."
                if text is None:
                    raise AutoError("The AI's reply was unusable twice: " + err)
                self._set("working", f"Attempt {attempt} of {self.max_attempts}: running checks in an isolated copy")
                try:
                    d.submit(tid, rev, text)
                except ValueError as e:
                    if type(e).__name__ == "Conflict":
                        raise
                    feedback = f"\n\nA previous attempt was rejected: {e}. Follow the declared write paths and hashes exactly."
                    continue
                d.thread.join(timeout=self.verify_timeout)
                if d.thread.is_alive():
                    d.cancel.set()
                    raise AutoError("Checks took too long and were cancelled")
                status = self._task(tid)["status"]
                if status == "REVIEW":
                    return self._set("review", "Ready for your review. Open the diff, then Accept.")
                if status != "FAILED":
                    raise AutoError("Stopped in state " + status + "; see the task log")
                feedback = ""  # the next packet carries the failing check output
            self._set("failed", f"Checks still failing after {self.max_attempts} attempts. See the task log; refine the task goal.")
        except Exception as e:
            self._set("error", str(e))
