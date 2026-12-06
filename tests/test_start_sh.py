import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _setup(tmp_path, fake_python3):
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copy(ROOT / "start.sh", repo / "start.sh")
    (repo / "requirements.txt").write_text("fastapi\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    # minimal PATH: symlink the tools start.sh needs, but not python3
    for tool in ("bash", "dirname", "uname", "cat", "touch", "env", "rm"):
        found = shutil.which(tool)
        if found:
            (bindir / tool).symlink_to(found)
    if fake_python3:
        py = bindir / "python3"
        py.write_text(fake_python3)
        py.chmod(0o755)
    return repo, bindir


def _run(repo, bindir, stdin):
    env = {"PATH": str(bindir), "HOME": str(repo)}
    return subprocess.run(
        [shutil.which("bash"), "start.sh"], cwd=repo, env=env,
        input=stdin, capture_output=True, text=True, timeout=30,
    )


def _tool(bindir, name, body):
    t = bindir / name
    t.write_text("#!/bin/sh\n" + body)
    t.chmod(0o755)


FAKE_PY3_NO_VENV = (
    "#!/bin/sh\n"
    'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then echo "ensurepip is not available" >&2; exit 1; fi\n'
    'if [ "$1" = "-c" ]; then echo 3.10; exit 0; fi\n'
    "exit 0\n"
)


def test_start_sh_reports_missing_venv(tmp_path):
    repo, bindir = _setup(tmp_path, FAKE_PY3_NO_VENV)
    _tool(bindir, "apt-get", "exit 0\n")
    proc = _run(repo, bindir, "n\n")
    assert proc.returncode == 1
    assert "sudo apt install python3-venv" in proc.stdout + proc.stderr


def test_start_sh_without_apt_explains_and_shows_venv_error(tmp_path):
    repo, bindir = _setup(tmp_path, FAKE_PY3_NO_VENV)
    proc = _run(repo, bindir, "y\n")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert ("Python's venv module isn't working. Reinstall Python 3 (macOS: xcode-select --install "
            "or brew install python) and run start.sh again.") in out
    assert "ensurepip is not available" in out
    assert "apt" not in out and "Run it now?" not in out


def test_start_sh_apt_fix_updates_then_installs(tmp_path):
    fake = (
        "#!/bin/sh\n"
        'if [ "$1" = "-c" ]; then echo 3.10; exit 0; fi\n'
        'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then\n'
        '  if [ ! -f "$HOME/sudo.log" ]; then echo "ensurepip is not available" >&2; exit 1; fi\n'
        '  mkdir -p "$3/bin"\n'
        '  printf \'#!/bin/sh\\necho launched\\nexit 0\\n\' > "$3/bin/python"\n'
        '  chmod +x "$3/bin/python"\n'
        "  exit 0\n"
        "fi\n"
        "exit 0\n"
    )
    repo, bindir = _setup(tmp_path, fake)
    for tool in ("mkdir", "chmod", "printf"):
        (bindir / tool).symlink_to(shutil.which(tool))
    _tool(bindir, "apt-get", "exit 0\n")
    _tool(bindir, "sudo", 'echo "$*" >> "$HOME/sudo.log"\nexit 0\n')
    proc = _run(repo, bindir, "y\n")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0 and "launched" in out, out
    assert (repo / "sudo.log").read_text() == "apt update\napt install -y python3-venv\n"


def test_start_sh_apt_fix_failure_stops(tmp_path):
    repo, bindir = _setup(tmp_path, FAKE_PY3_NO_VENV)
    _tool(bindir, "apt-get", "exit 0\n")
    _tool(bindir, "sudo", 'echo "$*" >> "$HOME/sudo.log"\nexit 1\n')
    proc = _run(repo, bindir, "y\n")
    assert proc.returncode == 1
    assert (repo / "sudo.log").read_text() == "apt update\n"  # install not attempted after a failed update


def test_start_sh_eof_on_prompt_means_no(tmp_path):
    repo, bindir = _setup(tmp_path, FAKE_PY3_NO_VENV)
    _tool(bindir, "apt-get", "exit 0\n")
    _tool(bindir, "sudo", 'echo "$*" >> "$HOME/sudo.log"\nexit 0\n')
    proc = _run(repo, bindir, "")
    assert proc.returncode == 1
    assert not (repo / "sudo.log").exists()


def test_start_sh_reports_missing_python(tmp_path):
    repo, bindir = _setup(tmp_path, None)
    proc = _run(repo, bindir, "")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert "xcode-select --install" in out
    assert "sudo apt install python3 python3-venv" in out


def test_start_sh_rejects_old_python(tmp_path):
    fake = '#!/bin/sh\nif [ "$1" = "-c" ]; then echo 3.8; exit 0; fi\nexit 0\n'
    repo, bindir = _setup(tmp_path, fake)
    proc = _run(repo, bindir, "")
    assert proc.returncode == 1
    assert "3.9" in proc.stdout + proc.stderr


FAKE_PY3_OK = (
    "#!/bin/sh\n"
    'if [ "$1" = "-c" ]; then echo 3.10; exit 0; fi\n'
    'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then\n'
    '  mkdir -p "$3/bin"\n'
    '  printf \'#!/bin/sh\\necho launched\\nexit 0\\n\' > "$3/bin/python"\n'
    '  chmod +x "$3/bin/python"\n'
    "  exit 0\n"
    "fi\n"
    "exit 0\n"
)


def test_start_sh_rebuilds_partial_venv(tmp_path):
    repo, bindir = _setup(tmp_path, FAKE_PY3_OK)
    (bindir / "mkdir").symlink_to(shutil.which("mkdir"))
    (bindir / "chmod").symlink_to(shutil.which("chmod"))
    (bindir / "printf").symlink_to(shutil.which("printf"))
    (repo / ".venv").mkdir()  # exists, but no bin/python
    proc = _run(repo, bindir, "")
    out = proc.stdout + proc.stderr
    assert "Rebuilding the Python environment (.venv)..." in out
    assert proc.returncode == 0 and "launched" in out
    assert (repo / ".venv" / "bin" / "python").exists()


def test_start_sh_pip_failure_message(tmp_path):
    repo, bindir = _setup(tmp_path, FAKE_PY3_OK)
    vbin = repo / ".venv" / "bin"
    vbin.mkdir(parents=True)
    py = vbin / "python"
    py.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then exit 1; fi\n'
        "exit 0\n"
    )
    py.chmod(0o755)
    proc = _run(repo, bindir, "")
    assert proc.returncode == 1
    assert "Installing dependencies failed. Check your internet connection (or proxy)" in proc.stdout + proc.stderr
    assert not (repo / ".venv" / ".installed").exists()
