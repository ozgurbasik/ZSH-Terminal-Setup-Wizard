"""A tiny headless-Chrome driver for user-flow tests (standard library only).

Talks the DevTools protocol over --remote-debugging-pipe (fd 3 = commands in,
fd 4 = replies out, messages end with a NUL byte), so no websocket library
or chromedriver is needed. Tests use it like a person would: open a screen,
type, click, wait for text.
"""

from __future__ import annotations

import fcntl
import json
import os
import select
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def find_chrome() -> Optional[str]:
    if Path(MAC).exists():
        return MAC
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        p = shutil.which(n)
        if p:
            return p
    return None


class BrowserError(AssertionError):
    pass


class Browser:
    def __init__(self, chrome: str, profile: Path, width: int = 1400, height: int = 1000) -> None:
        to_chrome_r, self._w = os.pipe()
        self._r, from_chrome_w = os.pipe()
        # Move the child's ends above 10 so renumbering them to 3 and 4 can't clash.
        high = []
        for fd in (to_chrome_r, from_chrome_w):
            h = fcntl.fcntl(fd, fcntl.F_DUPFD, 10)
            os.close(fd)
            high.append(h)
        to_chrome_r, from_chrome_w = high
        # Renumber the pipe ends to 3 and 4 in the child with the shell, then exec Chrome.
        script = f'exec "$0" "$@" 3<&{to_chrome_r} 4>&{from_chrome_w} {to_chrome_r}<&- {from_chrome_w}>&-'
        args = ["--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
                "--disable-gpu", "--no-sandbox", "--disable-extensions", f"--user-data-dir={profile}",
                f"--window-size={width},{height}", "about:blank"]
        self.proc = subprocess.Popen(["/bin/sh", "-c", script, chrome, *args], pass_fds=(to_chrome_r, from_chrome_w),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        os.close(to_chrome_r)
        os.close(from_chrome_w)
        self._buf = b""
        self._id = 0
        self.session: Optional[str] = None
        target = self.send("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.send("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    # --- protocol ------------------------------------------------------------------------

    def _read_message(self, deadline: float) -> dict:
        while b"\0" not in self._buf:
            left = deadline - time.monotonic()
            if left <= 0:
                raise BrowserError("Chrome didn't answer in time")
            ready, _, _ = select.select([self._r], [], [], left)
            if ready:
                chunk = os.read(self._r, 1 << 20)
                if not chunk:
                    raise BrowserError("Chrome closed the connection")
                self._buf += chunk
        raw, self._buf = self._buf.split(b"\0", 1)
        return json.loads(raw)

    def send(self, method: str, timeout: float = 30, **params: Any) -> dict:
        self._id += 1
        msg: dict = {"id": self._id, "method": method, "params": params}
        if self.session and not method.startswith("Target."):
            msg["sessionId"] = self.session
        os.write(self._w, json.dumps(msg).encode() + b"\0")
        deadline = time.monotonic() + timeout
        while True:
            r = self._read_message(deadline)
            if r.get("id") == self._id:
                if "error" in r:
                    raise BrowserError(f"{method}: {r['error']}")
                return r.get("result", {})

    # --- what tests use ----------------------------------------------------------------

    def open(self, url: str, ready: str = "document.querySelector('h1')") -> None:
        self.send("Page.navigate", url=url)
        self.wait(ready)

    def js(self, expr: str) -> Any:
        r = self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise BrowserError(f"JS error in {expr[:80]!r}: {r['exceptionDetails'].get('exception', {}).get('description')}")
        return r.get("result", {}).get("value")

    def wait(self, expr: str, timeout: float = 15) -> Any:
        """Wait until expr is truthy; returns its value."""
        deadline = time.monotonic() + timeout
        while True:
            v = self.js(f"(() => {{ try {{ const v = ({expr}); return v && typeof v === 'object' ? true : v; }}"
                        " catch (e) { return null; } })()")
            if v:
                return v
            if time.monotonic() > deadline:
                raise BrowserError(f"Timed out waiting for: {expr}")
            time.sleep(0.1)

    def wait_text(self, text: str, timeout: float = 15) -> None:
        self.wait(f"document.body.innerText.includes({json.dumps(text)})", timeout)

    def text(self, selector: str = "body") -> str:
        return self.js(f"(document.querySelector({json.dumps(selector)}) || {{}}).innerText || ''")

    def click(self, selector: str, text: Optional[str] = None) -> None:
        """Click the first element matching selector (and containing text, if given)."""
        found = self.wait(f"""(() => {{
            const els = [...document.querySelectorAll({json.dumps(selector)})]
              .filter(e => {json.dumps(text)} === null || e.textContent.includes({json.dumps(text)}));
            const e = els.find(x => !x.disabled);
            if (!e) return false;
            e.scrollIntoView({{block: 'center'}}); e.click(); return true; }})()""")
        assert found

    def type(self, selector: str, value: str) -> None:
        self.wait(f"document.querySelector({json.dumps(selector)})")
        self.js(f"""(() => {{ const e = document.querySelector({json.dumps(selector)});
            e.focus(); e.value = {json.dumps(value)}; e.dispatchEvent(new Event('input', {{bubbles: true}})); }})()""")

    def drop_file(self, selector: str, name: str, data: bytes) -> None:
        """Drop a file onto an element, as dragging it from the desktop would."""
        import base64
        b64 = base64.b64encode(data).decode()
        self.wait(f"document.querySelector({json.dumps(selector)})")
        self.js(f"""(() => {{ const b = atob('{b64}'); const u = new Uint8Array(b.length);
            for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i);
            const dt = new DataTransfer(); dt.items.add(new File([u], {json.dumps(name)}));
            document.querySelector({json.dumps(selector)}).dispatchEvent(
              new DragEvent('drop', {{dataTransfer: dt, bubbles: true, cancelable: true}})); }})()""")

    def close(self) -> None:
        try:
            self.send("Browser.close", timeout=5)
        except (BrowserError, OSError):
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        for fd in (self._r, self._w):
            try:
                os.close(fd)
            except OSError:
                pass
