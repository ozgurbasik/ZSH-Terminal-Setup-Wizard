"""Runs an approved install plan in the background and streams its output.

- One job at a time. Steps run in order; a failed item is marked failed and the
  next item still runs (steps of the same item after a failure are skipped).
- The sudo password, if needed, lives only in this job object while it runs.
  It is written to sudo's stdin (`sudo -S`) and never logged or stored.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
import uuid
from typing import Callable, Dict, List, Mapping, Optional

from wizard.setup.checklist import Plan, Step

# (argv, env, stdin_text, on_line) -> exit code
Exec = Callable[[List[str], Dict[str, str], Optional[str], Callable[[str], None]], int]
STEP_TIMEOUT = 30 * 60


def default_exec(argv: List[str], env: Dict[str, str], stdin: Optional[str], on_line: Callable[[str], None]) -> int:
    p = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    if stdin is not None:
        try:
            p.stdin.write(stdin.encode())  # type: ignore[union-attr]
            p.stdin.close()  # type: ignore[union-attr]
        except BrokenPipeError:
            pass
    timer = threading.Timer(STEP_TIMEOUT, p.kill)
    timer.start()
    try:
        for raw in iter(p.stdout.readline, b""):  # type: ignore[union-attr]
            on_line(raw.decode("utf-8", "replace").rstrip("\r\n"))
        return p.wait()
    finally:
        timer.cancel()


def sudo_check(password: Optional[str], exec_: Exec = default_exec) -> bool:
    """True if sudo works (without a password, or with this one)."""
    sink: List[str] = []
    if password is None:
        return exec_(["sudo", "-n", "true"], dict(os.environ), None, sink.append) == 0
    return exec_(["sudo", "-S", "-p", "", "-v"], dict(os.environ), password + "\n", sink.append) == 0


class Job:
    def __init__(self, plan: Plan, env: Mapping[str, str], password: Optional[str],
                 plugin_install: Callable[[Step, Callable[[str], None]], None], exec_: Exec = default_exec) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.plan = plan
        self.env = dict(env)
        self._password = password
        self.plugin_install = plugin_install
        self.exec = exec_
        self.lines: List[Dict[str, str]] = []
        self.status: Dict[str, str] = {i: "waiting" for i in plan.items}
        if any(s.item == "apt-update" for s in plan.steps):
            self.status = {"apt-update": "waiting", **self.status}
        self.errors: Dict[str, str] = {}
        self.done = False
        self.started = time.time()
        self._lock = threading.Lock()

    def _log(self, item: str, text: str, kind: str = "out") -> None:
        if self._password and self._password in text:
            text = text.replace(self._password, "••••")
        with self._lock:
            self.lines.append({"item": item, "kind": kind, "text": text[:2000]})
            if len(self.lines) > 20000:
                del self.lines[:5000]

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        try:
            for step in self.plan.steps:
                if self.status.get(step.item) == "failed":
                    continue
                self.status[step.item] = "running"
                self._log(step.item, "$ " + step.label, "cmd")
                try:
                    if step.plugin:
                        self.plugin_install(step, lambda t, i=step.item: self._log(i, t))
                        rc = 0
                    elif step.sudo:
                        rc = self.exec(["sudo", "-S", "-p", "", "bash", "-c", step.cmd or "true"], self.env,
                                       (self._password + "\n") if self._password else "", lambda t, i=step.item: self._log(i, t))
                    else:
                        rc = self.exec(["bash", "-c", step.cmd or "true"], self.env, None, lambda t, i=step.item: self._log(i, t))
                except Exception as e:  # noqa: BLE001 - reported to the user, the next item still runs
                    rc = -1
                    self._log(step.item, str(e), "err")
                if rc != 0:
                    self.status[step.item] = "failed"
                    self.errors[step.item] = f"exit code {rc}" if rc > 0 else "could not run"
                    self._log(step.item, f"✗ failed ({self.errors[step.item]})", "err")
                elif not any(s.item == step.item for s in self.plan.steps[self.plan.steps.index(step) + 1:]):
                    self.status[step.item] = "ok"
                    self._log(step.item, "✓ done", "ok")
        finally:
            self._password = None
            self.done = True

    def snapshot(self, since: int = 0) -> Dict[str, object]:
        with self._lock:
            lines = self.lines[since:]
            total = len(self.lines)
        return {"id": self.id, "status": dict(self.status), "errors": dict(self.errors), "done": self.done,
                "lines": lines, "next": total}
