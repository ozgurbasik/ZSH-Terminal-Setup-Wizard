"""Conservative, line-based .zshrc scanner.

This is NOT a zsh parser. It splits a file into lines (byte-exact round trip)
and decides, per line, whether it is a plain top-level statement. Whenever the
scanner is unsure it marks a line non-top-level: a false "not understood" is
fine, a false "understood" is a bug.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from wizard.zshrc.model import Line, ScannedFile

_ENC = "utf-8"
_ERR = "surrogateescape"

WIZARD_NAME = "zsh-wizard"
_OPEN_RE = re.compile(r"# >>> (.+?) >>>")
_CLOSE_RE = re.compile(r"# <<< (.+?) <<<")
_HEREDOC_RE = re.compile(r"<<(-?)[ \t]*(?:(['\"])(.+?)\2|\\?(\w+))")
# `&`, `&!`, `&|` end a command like `;`. `>&`, `<&`, `&>`, `&>>` are redirections
# and stay inside the word.
_TOKEN_RE = re.compile(
    r";;&?|;&|;|&&|&!|&\||&(?!>)|\|\||\||\(|\)|(?:&>>?|[<>]&|[^\s;&|()])+"
)
_SEPARATORS = {";;", ";;&", ";&", ";", "&&", "&", "&!", "&|", "||", "|", "(", ")"}
_FUNC_HEADER_RE = re.compile(r"^\s*(?:function\s+[^\s(){};]+|[^\s(){};=]+\s*\(\s*\))")
_PLUGINS_OPEN_RE = re.compile(r"^plugins=\(")

_OPENERS = {"if", "while", "until", "case", "select", "for", "foreach", "repeat"}
_CLOSERS = {"fi", "done", "esac", "end"}
_KEEP_CMDPOS = {
    "if", "while", "until", "then", "do", "else", "elif", "!", "time", "{",
    "noglob", "nocorrect", "coproc", "builtin", "command", "exec",
}


def _split_lines(text: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pos = 0
    n = len(text)
    while pos < n:
        nl = text.find("\n", pos)
        if nl == -1:
            out.append((text[pos:], ""))
            break
        if nl > pos and text[nl - 1] == "\r":
            out.append((text[pos:nl - 1], "\r\n"))
        else:
            out.append((text[pos:nl], "\n"))
        pos = nl + 1
    return out


def _scan_chars(text: str, in_s: bool, in_d: bool):
    """Return (code, in_single, in_double, continues, heredocs, unknown).

    `unknown` is True when a `<<` outside arithmetic could not be parsed as a
    heredoc; the caller then treats the rest of the file as non-top-level.

    `code` has quoted text replaced by "x" and comments removed.
    """
    code: List[str] = []
    heredocs: List[Tuple[bool, str]] = []
    cont = False
    unknown = False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if in_s:
            if c == "'":
                in_s = False
            code.append("x")
            i += 1
        elif in_d:
            if c == "\\":
                if i + 1 >= n:
                    cont = True
                code.append("x")
                i += 2
                continue
            if c == '"':
                in_d = False
            code.append("x")
            i += 1
        else:
            if c == "\\":
                if i + 1 >= n:
                    cont = True
                    i += 1
                else:
                    code.append("xx")
                    i += 2
                continue
            if c == "'":
                in_s = True
                code.append("x")
            elif c == '"':
                in_d = True
                code.append("x")
            elif c == "#" and (i == 0 or text[i - 1] in " \t"):
                break
            elif c == "<" and text.startswith("<<<", i):
                code.append("<<<")  # here-string: single line, nothing to track
                i += 3
                continue
            elif c == "<" and text.startswith("<<", i):
                sofar = "".join(code)
                if sofar.count("((") - sofar.count("))") > 0:
                    code.append(c)  # arithmetic shift inside an unclosed ((
                else:
                    m = _HEREDOC_RE.match(text, i)
                    if m:
                        heredocs.append((m.group(1) == "-", m.group(3) or m.group(4)))
                        code.append("x")
                        i = m.end()
                        continue
                    unknown = True
                    code.append(c)
            else:
                code.append(c)
            i += 1
    return "".join(code), in_s, in_d, cont, heredocs, unknown


def _count_structure(code: str) -> Tuple[int, int, bool]:
    """Return (opens, closes, header) for if/for/.../fi/done/{ } structure."""
    header = False
    m = _FUNC_HEADER_RE.match(code)
    if m:
        header = True
        code = code[m.end():]
    tokens = _TOKEN_RE.findall(code)
    has_brace = "{" in tokens
    opens = closes = 0
    cmdpos = True
    for tok in tokens:
        if tok in _SEPARATORS:
            cmdpos = True
            continue
        if tok == "{":
            opens += 1
            cmdpos = True
        elif tok == "}":
            closes += 1
            cmdpos = False
        elif cmdpos and tok in _OPENERS:
            if not (tok == "repeat" and has_brace):
                opens += 1
            cmdpos = tok in _KEEP_CMDPOS
        elif cmdpos and tok in _CLOSERS:
            closes += 1
            cmdpos = False
        else:
            cmdpos = cmdpos and tok in _KEEP_CMDPOS
    return opens, closes, header


def scan(data: bytes) -> ScannedFile:
    text = data.decode(_ENC, errors=_ERR)
    raw = _split_lines(text)

    crlf = sum(1 for _, e in raw if e == "\r\n")
    lf = sum(1 for _, e in raw if e == "\n")
    newline = "\r\n" if crlf > lf else "\n"

    lines: List[Line] = []
    in_s = in_d = False
    cont_in = False
    depth = 0
    paren = 0
    unknown = False  # sticky: unparseable `<<` seen
    pending_heredocs: List[Tuple[bool, str]] = []
    foreign: Optional[str] = None
    in_wizard = False
    wiz_start: Optional[int] = None
    wizard_block: Optional[Tuple[int, int]] = None

    for idx, (ltext, ending) in enumerate(raw):
        # Heredoc body: everything up to the terminator is opaque.
        if pending_heredocs:
            strip_tabs, delim = pending_heredocs[0]
            candidate = ltext.lstrip("\t") if strip_tabs else ltext
            if candidate == delim:
                pending_heredocs.pop(0)
            lines.append(Line(idx, ltext, ending, False, foreign, in_wizard))
            continue

        clean_start = not (in_s or in_d or cont_in or paren > 0)

        # Block markers (only recognised from a clean state).
        block_foreign = foreign
        block_wizard = in_wizard
        stripped = ltext.rstrip()
        if clean_start:
            if not in_wizard and foreign is None:
                m = _OPEN_RE.fullmatch(stripped)
                if m:
                    if m.group(1) == WIZARD_NAME:
                        in_wizard = block_wizard = True
                        wiz_start = idx
                    else:
                        foreign = block_foreign = m.group(1)
            else:
                m = _CLOSE_RE.fullmatch(stripped)
                if m:
                    if in_wizard and m.group(1) == WIZARD_NAME:
                        if wizard_block is None and wiz_start is not None:
                            wizard_block = (wiz_start, idx)
                        in_wizard = False  # marker line itself still flagged
                    elif foreign is not None and m.group(1) == foreign:
                        foreign = None  # marker line itself still flagged

        code, new_s, new_d, cont_out, heredocs, unk = _scan_chars(ltext, in_s, in_d)
        opens, closes, header = _count_structure(code)

        net_paren = code.count("(") - code.count(")")
        plugins_open = (
            paren == 0 and net_paren > 0 and _PLUGINS_OPEN_RE.match(code) is not None
        )

        if unk:
            unknown = True
        top = not unknown
        if in_s or in_d or cont_in or paren > 0:
            top = False
        if new_s or new_d or cont_out or heredocs:
            top = False
        if depth != 0 or opens or closes or header:
            top = False
        if depth + opens - closes < 0:
            top = False
        if net_paren < 0 and paren == 0:
            top = False
        if net_paren > 0 and paren == 0 and not plugins_open:
            top = False

        depth = max(0, depth + opens - closes)
        paren = max(0, paren + net_paren)
        in_s, in_d, cont_in = new_s, new_d, cont_out
        pending_heredocs.extend(heredocs)

        lines.append(
            Line(
                idx,
                ltext,
                ending,
                top,
                block_foreign,
                block_wizard,
            )
        )

    eof_top_level = not (
        unknown or pending_heredocs or in_s or in_d or cont_in or paren > 0 or depth > 0
    )
    return ScannedFile(
        lines=lines, newline=newline, wizard_block=wizard_block, eof_top_level=eof_top_level
    )


def render(lines: List[Line]) -> bytes:
    return "".join(l.text + l.ending for l in lines).encode(_ENC, errors=_ERR)
