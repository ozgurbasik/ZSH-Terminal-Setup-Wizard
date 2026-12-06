"""Secret masking for anything shown to the user."""
from __future__ import annotations

import difflib
import re
from typing import List, Tuple

from wizard.zshrc.parser import is_secret_name

_MASK = "••••"

_NAME_RE = re.compile(r"(?<![A-Za-z0-9_])(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?P<op>\+?=)")
_STOP = set(" \t\r\n;'\"()|&<>`\\")


def mask_value(v: str) -> str:
    if len(v) < 8:
        return _MASK
    return _MASK + v[-4:]


def _eol(text: str, i: int) -> int:
    j = text.find("\n", i)
    return len(text) if j < 0 else j


def _scan_quoted(text: str, i: int, q: str, esc: bool) -> int:
    """Index of the closing quote searching from i, or -1."""
    n = len(text)
    while i < n:
        c = text[i]
        if esc and c == "\\":
            i += 2
            continue
        if c == q:
            return i
        i += 1
    return -1


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", r"\1", s, flags=re.S)


def _value_run(text: str, i: int) -> Tuple[int, str, str]:
    """Scan a shell value run at i. Returns (end, unquoted content, started_quoted)."""
    n = len(text)
    if text.startswith(("$(", "${", "`", "("), i):
        end = _eol(text, i)
        if text[i] in "($":
            depth = 0
            for j in range(i, n):
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        end = _eol(text, j)
                        break
        return end, text[i:end], ""
    quoted = text[i] if i < n and text[i] in "'\"" else ""
    content: List[str] = []
    while i < n:
        c = text[i]
        if c == "'" or (c == "$" and text.startswith("$'", i)):
            dollar = c == "$"
            start = i + (2 if dollar else 1)
            j = _scan_quoted(text, start, "'", dollar)
            if j < 0:
                end = _eol(text, i)
                content.append(text[start:end])
                return end, "".join(content), quoted or "'" if dollar else quoted
            inner = text[start:j]
            content.append(_unescape(inner) if dollar else inner)
            i = j + 1
        elif c == '"':
            j = _scan_quoted(text, i + 1, '"', True)
            if j < 0:
                end = _eol(text, i)
                content.append(text[i + 1:end])
                return end, "".join(content), quoted
            content.append(_unescape(text[i + 1:j]))
            i = j + 1
        elif c == "\\":
            if i + 1 >= n:
                i += 1
            elif text[i + 1] == "\n":
                i += 2
                while i < n:  # mask continuation lines entirely
                    e = _eol(text, i)
                    line = text[i:e]
                    if line.endswith("\\") and e < n:
                        content.append(line[:-1])
                        i = e + 1
                    else:
                        content.append(line)
                        i = e
                        break
            else:
                content.append(text[i + 1])
                i += 2
        elif c in _STOP:
            break
        else:
            content.append(c)
            i += 1
    return i, "".join(content), quoted


def mask_text(text: str) -> str:
    out: List[str] = []
    pos = 0
    while True:
        m = _NAME_RE.search(text, pos)
        if not m:
            break
        if not is_secret_name(m.group("name")):
            out.append(text[pos:m.end()])
            pos = m.end()
            continue
        end, content, quoted = _value_run(text, m.end())
        if end == m.end():  # empty value
            out.append(text[pos:m.end()])
            pos = m.end()
            continue
        masked = mask_value(content)
        if quoted:
            masked = f"{quoted}{masked}{quoted}"
        out.append(text[pos:m.end()] + masked)
        pos = end
    out.append(text[pos:])
    return "".join(out)


def masked_diff(old: bytes, new: bytes, label: str) -> str:
    """Unified diff (3 context lines); both sides masked before diffing.

    Decodes as utf-8 with errors="replace" (display only).
    """
    a = mask_text(old.decode("utf-8", errors="replace")).splitlines(keepends=True)
    b = mask_text(new.decode("utf-8", errors="replace")).splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(a, b, fromfile=f"a/{label}", tofile=f"b/{label}", n=3)
    )
