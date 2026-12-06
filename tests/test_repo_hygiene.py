import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# .superpowers/ is git-ignored working notes; everything that ships (docs/ included) is scanned.
SKIP_DIRS = {".git", ".venv", ".superpowers", "__pycache__", ".pytest_cache"}
BINARY_EXT = {".gif", ".png", ".jpg", ".jpeg", ".ico", ".woff", ".woff2", ".pyc"}
SELF = Path(__file__).resolve()


def tracked_text_files():
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.resolve() == SELF:
            continue
        rel = p.relative_to(ROOT).parts
        if set(rel) & SKIP_DIRS or rel[:2] == ("web", "vendor"):
            continue
        if p.suffix.lower() in BINARY_EXT:
            continue
        yield p


def test_gitattributes_forces_line_endings():
    text = (ROOT / ".gitattributes").read_text()
    assert "*.sh text eol=lf" in text
    assert "*.bat text eol=crlf" in text


def test_shell_scripts_have_lf_endings():
    for p in ROOT.rglob("*.sh"):
        if ".venv" in p.parts:
            continue
        assert b"\r" not in p.read_bytes(), p


# Absolute home-folder paths. Tests may use a few obviously fake home names.
_HOME_PATH_RE = re.compile(r"/(?:Users|home)/([^/\s]+)/")
_FAKE_HOMES = {"u", "user", "user2"}

# sha256 of banned lowercase tokens (an author's username, a private hostname
# fragment). Only digests live in the repo so the test can't leak them itself.
_BANNED_SHA256 = {
    10: {"baf3ee7f90569c7e05f7a8429a566c662fb65ddc4aa4f780822682757986f578"},
    13: {"b1ff4d1aa98c677606d39f3925cfa133aa1dbc996467d8a89da0e618170feace"},
}
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9-]+")


def _has_banned_token(line: str) -> bool:
    """Tokenize on non-[a-z0-9-]; check every token, and every same-length window
    inside a longer token (so `<token>-suffix` or `<token>2` is caught too)."""
    for tok in _TOKEN_SPLIT_RE.split(line.lower()):
        for n, digests in _BANNED_SHA256.items():
            for i in range(len(tok) - n + 1):
                if hashlib.sha256(tok[i:i + n].encode()).hexdigest() in digests:
                    return True
    return False


def _personal_data_findings():
    """(file, line number) pairs; the offending text itself is never reported."""
    found = []
    for p in tracked_text_files():
        rel = p.relative_to(ROOT)
        in_tests = rel.parts[0] == "tests"
        text = p.read_text(errors="ignore")
        for no, line in enumerate(text.splitlines(), 1):
            for m in _HOME_PATH_RE.finditer(line):
                if not (in_tests and m.group(1) in _FAKE_HOMES):
                    found.append((str(rel), no))
            if _has_banned_token(line):
                found.append((str(rel), no))
    return found


def test_no_personal_data_in_repo():
    found = _personal_data_findings()
    assert not found, "personal data at (file, line): " + ", ".join(f"{f}:{n}" for f, n in found)


def test_personal_data_checks_work():
    assert _HOME_PATH_RE.search("see /Users/someone/x") and _HOME_PATH_RE.search("/home/bob/.zshrc")
    assert not _HOME_PATH_RE.search("/Users/<name> paths") and not _HOME_PATH_RE.search('Path("/home/u")')
    assert not _has_banned_token("nothing personal here: user, home, gateway")
