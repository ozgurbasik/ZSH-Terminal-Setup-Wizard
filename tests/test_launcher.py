import socket

from wizard.__main__ import browser_command, is_wsl, pick_port


def test_is_wsl():
    assert is_wsl("Linux version 5.15.90.1-microsoft-standard-WSL2")
    assert not is_wsl("Linux version 6.1 Debian")


def test_browser_command_wsl():
    assert browser_command("http://x", True)[:2] == ["cmd.exe", "/c"]
    assert browser_command("http://x", False) is None


def test_pick_port_free_returns_preferred():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    free = s.getsockname()[1]
    s.close()
    assert pick_port(free) == free


def test_pick_port_falls_back_when_busy():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    busy = s.getsockname()[1]
    try:
        got = pick_port(busy)
        assert got != busy and got > 0
    finally:
        s.close()


def test_start_bat_pauses_before_every_error_exit():
    from pathlib import Path

    raw = (Path(__file__).resolve().parents[1] / "start.bat").read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    lines = [l.strip() for l in raw.decode().split("\r\n")]
    exits = [i for i, l in enumerate(lines) if l.lower().startswith("exit /b")]
    assert exits
    for i in exits:
        if lines[i] == "exit /b %RC%":  # the launch path: pauses only if start.sh failed
            assert lines[i - 1].lower() == 'if not "%rc%"=="0" pause'
        else:
            assert lines[i - 1].lower() == "pause", lines[i]
