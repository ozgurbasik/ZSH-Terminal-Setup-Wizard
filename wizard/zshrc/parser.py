"""Recognise the few .zshrc line forms the wizard understands.

Conservative by design: anything not matching exactly is left as an
OtherRegion. Only top-level lines outside foreign blocks are candidates.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wizard.zshrc.model import (
    Alias,
    EnvVar,
    Line,
    OmpInit,
    OtherRegion,
    ParsedZshrc,
    PathEntry,
    PluginList,
    ThemeSetting,
)
from wizard.zshrc.scanner import scan

ART_LINE = '[ -f "$HOME/.zsh-wizard/scripts/startup-art.zsh" ] && source "$HOME/.zsh-wizard/scripts/startup-art.zsh"'
# A line that shows startup art with a tool the wizard knows (left as is unless replaced).
ART_CMD_RE = re.compile(r"^\s*(?:chafa|imgcat|catimg|viu|timg|neofetch|fastfetch|figlet|toilet|jp2a|kitty\s+\+kitten\s+icat)\b|\|\s*lolcat\b|^\s*cat\s+\S+\.(?:txt|ans|asc)\s*$")
_PLUGINS_OPEN_RE = re.compile(r"^plugins=\(")
_PLUGIN_NAME_RE = re.compile(r"^[\w.@+-]+$")
_THEME_RE = re.compile(r"""^ZSH_THEME=(?:"([^"\\$`]*)"|'([^']*)'|([\w./-]+))\s*$""")
_OMP_RE = re.compile(
    r"""^eval\s+"\$\(oh-my-posh\s+init\s+zsh\s+--config(?:=|\s+)"""
    r"""(?:'([^']*)'|([^\s'")]+))\)"\s*$"""
)
_PATH_RE = re.compile(r"^(?:export\s+)?PATH=(.*?)\s*$")
# The one alias-name rule, shared by the parser and the editor.
ALIAS_NAME_PATTERN = r"[A-Za-z0-9_.:+@][A-Za-z0-9_.:+@-]*"
_ALIAS_NAME_RE = re.compile(ALIAS_NAME_PATTERN)
_ALIAS_RE = re.compile(r"^alias\s+(" + ALIAS_NAME_PATTERN + r")=(.*?)\s*$")
_EXPORT_RE = re.compile(r"^export\s+([A-Za-z_][A-Za-z0-9_]*)=(.*?)\s*$")
_PATH_VAR_RE = re.compile(r"\$(?:\{PATH\}|PATH(?![A-Za-z0-9_]))")
_BARE_RE = re.compile(r"""^[^\s'"`;&|<>()\\]+$""")


def valid_alias_name(name: str) -> bool:
    """Allowed characters `[A-Za-z0-9_.:+@-]`, non-empty, not starting with `-`."""
    return _ALIAS_NAME_RE.fullmatch(name) is not None


def is_secret_name(name: str) -> bool:
    up = name.upper()
    # Also *_TOKEN_* / *_SECRET_*, e.g. AWS_BEARER_TOKEN_BEDROCK, AWS_SECRET_ACCESS_KEY.
    return (up.endswith(("_KEY", "_TOKEN", "_SECRET")) or "PASSWORD" in up
            or "_TOKEN_" in up or "_SECRET_" in up)


def _candidate(line: Line) -> bool:
    return line.top_level and line.foreign_block is None


def _unquote(raw: str) -> Optional[str]:
    r"""Value of a single-quoted, double-quoted or bare word; None if unsafe.

    Accepted escapes are exactly the ones the editor writes:
    - single quotes: `'...'` segments joined by `\'` (the `'\''` idiom);
    - double quotes: `\\`, `\"` and `` \` `` (unescaped).
    In double quotes, anything else with a backslash, an unescaped backtick,
    or `$(` is unsafe. In single quotes `$(` and backticks are literal text.
    `\$` stays unsafe: the unescaped value could not tell a literal `$` from
    an expanding one, so a later rewrite would silently change its meaning.
    """
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        value = _unquote_single(raw)
    elif len(raw) >= 2 and raw[0] == raw[-1] == '"':
        value = _unquote_double(raw[1:-1])
    elif not _BARE_RE.match(raw):
        return None
    else:
        return raw
    return value


def _unquote_single(raw: str) -> Optional[str]:
    out: List[str] = []
    pos, n = 0, len(raw)
    while True:
        if pos >= n or raw[pos] != "'":
            return None
        close = raw.find("'", pos + 1)
        if close == -1:
            return None
        out.append(raw[pos + 1:close])
        pos = close + 1
        if pos == n:
            return "".join(out)
        if raw.startswith("\\'", pos):
            out.append("'")
            pos += 2
            continue
        return None


def _unquote_double(inner: str) -> Optional[str]:
    out: List[str] = []
    i, n = 0, len(inner)
    while i < n:
        c = inner[i]
        if c == "\\":
            if i + 1 < n and inner[i + 1] in '\\"`':
                out.append(inner[i + 1])
                i += 2
                continue
            return None
        if c in '"`':
            return None
        if c == "$" and inner.startswith("$(", i):
            return None
        out.append(c)
        i += 1
    return "".join(out)


def valid_plugin_name(name: str) -> bool:
    return bool(_PLUGIN_NAME_RE.match(name))


def _parse_plugins(lines: List[Line], i: int) -> Optional[Tuple[PluginList, int]]:
    names: List[str] = []
    j = i
    first = True
    while j < len(lines):
        if "#" in lines[j].text:  # a rewrite would drop the comment
            return None
        body = lines[j].text
        if first:
            body = body[len("plugins=("):]
            first = False
        close = body.find(")")
        chunk = body if close == -1 else body[:close]
        for tok in chunk.split():
            if not _PLUGIN_NAME_RE.match(tok):
                return None
            names.append(tok)
        if close != -1:
            if body[close + 1:].strip():
                return None
            return PluginList(start=i, end=j, names=names), j
        j += 1
    return None


def _parse_path(line: Line) -> Optional[List[PathEntry]]:
    m = _PATH_RE.match(line.text)
    if not m:
        return None
    raw = m.group(1)
    if raw[:1] == "'":
        return None  # `$PATH` is literal inside single quotes: the line is already broken
    if raw[:1] == '"':
        value = _unquote(raw)
    elif raw and "$(" not in raw and not re.search(r"""[\s'"`;&|<>()\\]""", raw):
        value = raw
    else:
        value = None
    if value is None or "$(" in value or "`" in value:
        return None
    if len(_PATH_VAR_RE.findall(value)) != 1:
        return None
    parts = value.split(":")
    if any(p == "" for p in parts):
        return None
    var_pos = [k for k, p in enumerate(parts) if _PATH_VAR_RE.fullmatch(p)]
    if len(var_pos) != 1:
        return None
    pivot = var_pos[0]
    out: List[PathEntry] = []
    slot = 0
    for k, p in enumerate(parts):
        if k == pivot:
            continue
        out.append(
            PathEntry(
                id=f"path:{line.index}:{slot}",
                index=line.index,
                slot=slot,
                value=p,
                position="prepend" if k < pivot else "append",
                in_wizard_block=line.in_wizard_block,
            )
        )
        slot += 1
    return out


def parse(data: bytes) -> ParsedZshrc:
    scanned = scan(data)
    lines = scanned.lines
    plugins: Optional[PluginList] = None
    theme: Optional[ThemeSetting] = None
    omp: Optional[OmpInit] = None
    commented_theme: Optional[ThemeSetting] = None
    commented_omp: Optional[OmpInit] = None
    path_entries: List[PathEntry] = []
    aliases: List[Alias] = []
    env_vars: List[EnvVar] = []
    understood = set()
    art_lines: List[int] = []

    i = 0
    while i < len(lines):
        ln = lines[i]
        if not _candidate(ln):
            i += 1
            continue
        text = ln.text

        if text.strip() == ART_LINE:
            art_lines.append(ln.index)
            understood.add(ln.index)
            i += 1
            continue

        if _PLUGINS_OPEN_RE.match(text):
            res = _parse_plugins(lines, i)
            if res:
                pl, end = res
                plugins = pl  # last assignment wins
                understood.update(range(pl.start, pl.end + 1))
                i = end + 1
                continue
            i += 1
            continue

        stripped = text.lstrip()
        commented = False
        body = text
        if stripped.startswith("#"):
            commented = True
            body = stripped[1:].lstrip()

        m = _THEME_RE.match(body)
        if m:
            name = next(g for g in m.groups() if g is not None)
            t = ThemeSetting(index=ln.index, name=name, commented=commented)
            if commented:
                commented_theme = commented_theme or t
            else:
                theme = t
                understood.add(ln.index)
            i += 1
            continue
        m = _OMP_RE.match(body)
        if m:
            path = m.group(1) if m.group(1) is not None else m.group(2)
            o = OmpInit(index=ln.index, config_path=path, commented=commented)
            if commented:
                commented_omp = commented_omp or o
            else:
                omp = o
                understood.add(ln.index)
            i += 1
            continue
        if commented:
            i += 1
            continue

        entries = _parse_path(ln)
        if entries:
            path_entries.extend(entries)
            understood.add(ln.index)
            i += 1
            continue

        m = _ALIAS_RE.match(text)
        if m:
            v = _unquote(m.group(2))
            if v is not None:
                aliases.append(Alias(f"alias:{ln.index}", ln.index, m.group(1), v, ln.in_wizard_block))
                understood.add(ln.index)
            i += 1
            continue

        m = _EXPORT_RE.match(text)
        if m and m.group(1) != "PATH":
            v = _unquote(m.group(2))
            if v is not None:
                env_vars.append(
                    EnvVar(f"env:{ln.index}", ln.index, m.group(1), v, is_secret_name(m.group(1)), ln.in_wizard_block)
                )
                understood.add(ln.index)
        i += 1

    if theme is None:
        theme = commented_theme
    if omp is None:
        omp = commented_omp

    # Earlier duplicate uncommented theme/omp lines were marked understood; only
    # the last one is represented, so release the others back to "other".
    for ln in lines:
        if ln.index in understood and ln.index not in _represented(plugins, theme, omp, path_entries, aliases, env_vars) | set(art_lines):
            understood.discard(ln.index)

    other: List[OtherRegion] = []
    cur: List[Line] = []

    def flush() -> None:
        if cur:
            other.append(
                OtherRegion(start=cur[0].index, end=cur[-1].index, text="\n".join(c.text for c in cur))
            )
            cur.clear()

    for ln in lines:
        s = ln.text.strip()
        blank_or_comment = s == "" or s.startswith("#")
        if ln.index in understood:
            flush()
        elif blank_or_comment:
            if _candidate(ln):
                flush()
            elif cur or ln.foreign_block is not None:  # inside a construct or foreign block: keeps the region whole
                cur.append(ln)
        else:
            cur.append(ln)
    flush()

    return ParsedZshrc(scanned, plugins, theme, omp, path_entries, aliases, env_vars, other, art_lines)


def _represented(plugins, theme, omp, path_entries, aliases, env_vars):
    idx = set()
    if plugins:
        idx.update(range(plugins.start, plugins.end + 1))
    if theme and not theme.commented:
        idx.add(theme.index)
    if omp and not omp.commented:
        idx.add(omp.index)
    idx.update(e.index for e in path_entries)
    idx.update(a.index for a in aliases)
    idx.update(e.index for e in env_vars)
    return idx


def effective_path_order(entries: List[PathEntry]) -> List[str]:
    pre = sorted((e for e in entries if e.position == "prepend"), key=lambda e: (-e.index, e.slot))
    app = sorted((e for e in entries if e.position == "append"), key=lambda e: (e.index, e.slot))
    return [e.id for e in pre] + [e.id for e in app]


_HOME_VAR_RE = re.compile(r"\$\{HOME\}|\$HOME(?![A-Za-z0-9_])")


def path_exists(value: str, home: Path) -> Optional[bool]:
    """Whether the folder exists; None when it uses a variable we can't resolve.

    `~` / `~/` at the start and `$HOME` / `${HOME}` anywhere are expanded. Any
    other `$` (e.g. `$GOPATH/bin`) depends on the user's shell, so we can't tell.
    """
    if "$" in _HOME_VAR_RE.sub("", value):
        return None
    h = str(home)
    if value == "~" or value.startswith("~/"):
        value = h + value[1:]
    return Path(_HOME_VAR_RE.sub(lambda _m: h, value)).exists()
