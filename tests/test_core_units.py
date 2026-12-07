"""Unit tests for small building blocks: the install runner's process handling,
the HTTPS fetcher and the launcher."""

import io
import socket
import sys
import urllib.error

import pytest

import wizard.__main__ as launcher
from wizard.plugins import net
from wizard.setup import runner
from wizard.setup.checklist import Plan, Step


# --- runner -----------------------------------------------------------------------------------------

def test_default_exec_streams_output_and_stdin():
    lines = []
    rc = runner.default_exec(["bash", "-c", "echo out; echo err >&2; read x; echo got $x; exit 3"],
                             {"PATH": "/usr/bin:/bin"}, "hello\n", lines.append)
    assert rc == 3 and lines == ["out", "err", "got hello"]


def test_default_exec_without_stdin_and_a_program_that_ignores_it():
    lines = []
    assert runner.default_exec(["bash", "-c", "printf 'a\\r\\nb'"], {"PATH": "/usr/bin:/bin"}, None, lines.append) == 0
    assert lines == ["a", "b"]
    # Lots of input to a program that never reads it: no BrokenPipeError escapes.
    assert runner.default_exec(["true"], {"PATH": "/usr/bin:/bin"}, "x" * 1_000_000, lines.append) == 0


def test_sudo_check_uses_the_password_only_on_stdin():
    seen = []

    def fake(argv, env, stdin, on_line):
        seen.append((argv, stdin))
        return 0 if stdin == "right\n" or argv[:2] == ["sudo", "-n"] else 1
    assert runner.sudo_check(None, fake) is True
    assert runner.sudo_check("right", fake) is True and runner.sudo_check("wrong", fake) is False
    assert all("right" not in " ".join(a) for a, _ in seen), "the password is never in the command line"


def test_job_masks_the_password_and_stops_a_failed_item():
    def fake(argv, env, stdin, on_line):
        on_line(f"echoing {stdin.strip()}" if stdin else "no input")
        return 1 if "bad" in argv[-1] else 0
    plan = Plan(steps=[Step("a", "sudo do a", "do-a", sudo=True), Step("b", "do bad", "bad"),
                       Step("b", "then more", "more"), Step("c", "plugin", None, plugin="x/y")], items=["a", "b", "c"])
    installed = []
    job = runner.Job(plan, {}, "s3cret", lambda step, log: (installed.append(step.plugin), log("cloned")), fake)
    job.run()
    text = "\n".join(l["text"] for l in job.lines)
    assert "s3cret" not in text and "echoing ••••" in text
    assert job.status == {"a": "ok", "b": "failed", "c": "ok"} and job.done
    assert "then more" not in text, "later steps of a failed item are skipped"
    assert installed == ["x/y"]


# --- net ----------------------------------------------------------------------------------------------

class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_fetch_only_https():
    with pytest.raises(net.FetchError, match="only https"):
        net.fetch("http://example.com")


def test_fetch_reads_with_a_limit(monkeypatch):
    seen = {}

    def urlopen(req, timeout, context):
        seen["ua"] = req.get_header("User-agent")
        seen["accept"] = req.get_header("Accept")
        return FakeResponse(b"x" * 20)
    monkeypatch.setattr(net.urllib.request, "urlopen", urlopen)
    assert net.fetch("https://example.com/a", accept="application/json", max_bytes=20) == b"x" * 20
    assert seen == {"ua": "zsh-wizard", "accept": "application/json"}
    with pytest.raises(net.FetchError, match="too large"):
        net.fetch("https://example.com/a", max_bytes=19)


def test_fetch_wraps_network_errors(monkeypatch):
    def urlopen(req, timeout, context):
        raise urllib.error.URLError("no route to host")
    monkeypatch.setattr(net.urllib.request, "urlopen", urlopen)
    with pytest.raises(net.FetchError, match="no route to host"):
        net.fetch("https://example.com")


# --- launcher -------------------------------------------------------------------------------------------

def test_pick_port_falls_back_when_busy():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        busy = s.getsockname()[1]
        port = launcher.pick_port(busy)
    assert port != busy and port > 0


def test_wsl_detection_and_browser_command():
    assert launcher.is_wsl("Linux version 5.15.90.1-microsoft-standard-WSL2")
    assert not launcher.is_wsl("Darwin Kernel Version 24.6.0")
    assert launcher.browser_command("http://x", True) == ["cmd.exe", "/c", "start", "", "http://x"]
    assert launcher.browser_command("http://x", False) is None


def test_open_browser_never_raises(monkeypatch):
    def boom(*a, **k):
        raise OSError("no browser")
    monkeypatch.setattr(launcher.webbrowser, "open", boom)
    monkeypatch.setattr(launcher.subprocess, "Popen", boom)
    launcher._open_browser("http://x", False)
    launcher._open_browser("http://x", True)


@pytest.mark.parametrize("cmd", ["pack", "unpack"])
def test_pack_and_unpack_dispatch_without_the_server(monkeypatch, cmd):
    from wizard.export import commands
    got = []
    monkeypatch.setattr(commands, "main", lambda argv: got.append(argv) or 7)
    monkeypatch.setattr(sys, "argv", ["wizard", cmd, "x"])
    monkeypatch.setitem(sys.modules, "uvicorn", None)  # importing it would fail: it must not be needed
    with pytest.raises(SystemExit) as e:
        launcher.main()
    assert e.value.code == 7 and got == [[cmd, "x"]]
