"""Apply UI change operations to a parsed .zshrc.

Safety model: the original lines are copied, never mutated. Only lines that
hold an understood item are ever rewritten or deleted; everything else is
rendered byte-for-byte. New lines go into the wizard block. Any invalid change
raises ChangeError and nothing is produced (the batch is all-or-nothing).

Ids in `changes` refer to the parse that was handed in. Deletions are only
marked during the batch and dropped when rendering, so indices never shift.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wizard.zshrc.model import Line, ParsedZshrc
from wizard.zshrc.parser import ART_CMD_RE, ART_LINE, is_secret_name, parse, valid_alias_name, valid_plugin_name
from wizard.zshrc.scanner import render

START_MARKER = "# >>> zsh-wizard >>>"
END_MARKER = "# <<< zsh-wizard <<<"
SOURCE_LINE = '[ -f "$HOME/.zsh-wizard/config/secrets.zsh" ] && source "$HOME/.zsh-wizard/config/secrets.zsh"'
RELOAD = "This item changed — reload"

_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PATH_LINE_RE = re.compile(r"^(\s*)((?:export\s+)?PATH=)(.*?)\s*$")
_PATH_VAR_RE = re.compile(r"\$(?:\{PATH\}|PATH(?![A-Za-z0-9_]))")
_HOME_VAR_RE = re.compile(r"\$\{HOME\}|\$HOME(?![A-Za-z0-9_])")
_BARE_OMP_RE = re.compile(r"(?:~|\$HOME|\$\{HOME\})?[A-Za-z0-9_./+@:-]+")
_OMZ_SOURCE_RE = re.compile(r"""^\s*(?:source|\.)\s+["']?(?:\$ZSH|\$\{ZSH\})/oh-my-zsh\.sh["']?\s*(?:#.*)?$""")

OVERRIDE_NAMES = {
    "ls", "cd", "rm", "cp", "mv", "cat", "git", "sudo", "grep", "find",
    "ssh", "python", "python3", "pip", "echo", "test", "which",
}


class ChangeError(ValueError):
    """Invalid change; the message is shown to the user."""


@dataclass
class EditResult:
    data: bytes
    secrets: Dict[str, Optional[str]]
    warnings: List[str]


# --- quoting -----------------------------------------------------------------


def _dq(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`") + '"'


def _sq(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def _tilde_to_home(value: str) -> str:
    """`~` does not expand inside double quotes, so write a leading `~` as `$HOME`."""
    if value == "~" or value.startswith("~/"):
        return "$HOME" + value[1:]
    return value


def _home_rewrite(value: str, home: Path) -> str:
    h = str(home).rstrip("/")
    if not h:
        return value
    if value == h:
        return "$HOME"
    if value.startswith(h + "/"):
        return "$HOME" + value[len(h):]
    return value


# --- working records -----------------------------------------------------------


@dataclass(eq=False)  # identity semantics: list.index / `in` must find this object
class _PathSlot:
    value: str
    position: str  # "prepend" / "append"
    origin: str  # quote style of the line the value came from: '"', "" (bare) or "new"
    line: Optional["_PathLine"] = None
    removed: bool = False
    requested: Optional[str] = None  # user's value for a path.add (for the read-back check)


@dataclass(eq=False)  # identity semantics: list.index / `in` must find this object
class _PathLine:
    index: Optional[int]  # original line index; None for an added line
    indent: str
    prefix: str  # "export PATH=" / "PATH=" as written
    var: str  # "$PATH" or "${PATH}" as written
    style: str  # original quote style
    slots: List[_PathSlot] = field(default_factory=list)
    dirty: bool = False

    def live(self) -> List[_PathSlot]:
        return [s for s in self.slots if not s.removed]

    def render(self) -> Optional[str]:
        live = self.live()
        if not live:
            return None
        pre = [s for s in live if s.position == "prepend"]
        app = [s for s in live if s.position == "append"]
        ordered = pre + [None] + app
        if self.style == "" and all(s.origin == "" for s in live):
            body = ":".join(self.var if s is None else s.value for s in ordered)
        else:
            body = '"' + ":".join(self.var if s is None else _for_dq(s) for s in ordered) + '"'
        return self.indent + self.prefix + body


def _for_dq(slot: _PathSlot) -> str:
    """Escaped value that means inside double quotes what it meant in its original line."""
    v = slot.value
    if slot.origin == "":
        v = _tilde_to_home(v)  # bare `~` expanded; inside double quotes it would not
    return _dq(v)[1:-1]


@dataclass(eq=False)  # identity semantics: list.index / `in` must find this object
class _Item:
    """An understood alias / env line (original or added)."""

    kind: str  # "alias" / "env"
    name: str
    value: str
    index: Optional[int]  # original line index; None for an added line
    indent: str = ""
    changed: bool = False
    deleted: bool = False

    def render(self) -> str:
        if self.kind == "alias":
            return f"{self.indent}alias {self.name}={_sq(self.value)}"
        return f"{self.indent}export {self.name}={_dq(self.value)}"


class _Editor:
    def __init__(self, parsed: ParsedZshrc, home: Path) -> None:
        self.parsed = parsed
        self.home = home
        self.lines = parsed.scanned.lines
        self.newline = parsed.scanned.newline
        self.secrets: Dict[str, Optional[str]] = {}
        self.warnings: List[str] = []
        self.need_source = False
        self.added: List[object] = []  # _PathLine / _Item in insertion order
        self.plugins_new: Optional[List[str]] = None
        self.art_on: Optional[bool] = None
        self.art_replace: set = set()
        self.omp_new: Optional[str] = None
        self.clear_zsh_theme = False

        # PATH lines and the id -> slot map (ids from the original parse).
        self.path_lines: Dict[int, _PathLine] = {}
        self.slot_by_id: Dict[str, _PathSlot] = {}
        for e in parsed.path_entries:
            pl = self.path_lines.get(e.index)
            if pl is None:
                pl = self._path_line_from_text(e.index)
                self.path_lines[e.index] = pl
            if e.slot != len(pl.slots):  # parser emits slots in order; anything else is a bug
                raise ChangeError(RELOAD)
            slot = _PathSlot(e.value, e.position, pl.style, pl)
            pl.slots.append(slot)
            self.slot_by_id[e.id] = slot

        self.items: List[_Item] = []
        for a in parsed.aliases:
            self.items.append(_Item("alias", a.name, a.value, a.index, _indent(self.lines[a.index].text)))
        for v in parsed.env_vars:
            self.items.append(_Item("env", v.name, v.value, v.index, _indent(self.lines[v.index].text)))
        self.items.sort(key=lambda it: it.index)  # file order; "last one wins"

    def _path_line_from_text(self, index: int) -> _PathLine:
        m = _PATH_LINE_RE.match(self.lines[index].text)
        if not m:
            raise ChangeError(RELOAD)
        raw = m.group(3)
        if raw[:1] == "'":  # the parser never understands single-quoted PATH lines
            raise ChangeError(RELOAD)
        style = '"' if raw[:1] == '"' else ""
        var = _PATH_VAR_RE.search(raw)
        if var is None:
            raise ChangeError(RELOAD)
        return _PathLine(index, m.group(1), m.group(2), var.group(0), style)

    # --- helpers ---------------------------------------------------------------

    def _ordered_slots(self) -> List[_PathSlot]:
        """Live PATH slots in file order (added lines sit at the end of the wizard block)."""
        block = self.parsed.scanned.wizard_block
        anchor = block[1] - 0.5 if block else float("inf")
        keyed: List[Tuple[Tuple[float, int, int], _PathSlot]] = []
        for idx, pl in self.path_lines.items():
            for k, s in enumerate(pl.slots):
                keyed.append(((float(idx), 0, k), s))
        seq = 0
        for obj in self.added:
            if isinstance(obj, _PathLine):
                for k, s in enumerate(obj.slots):
                    keyed.append(((anchor, seq, k), s))
                seq += 1
        keyed.sort(key=lambda t: t[0])
        return [s for _, s in keyed if not s.removed]

    def _slot(self, ch: dict) -> _PathSlot:
        sid = _field(ch, "id")
        slot = self.slot_by_id.get(sid)
        if slot is None or slot.removed:
            raise ChangeError(RELOAD)
        return slot

    def _live_items(self, kind: str, name: str) -> List[_Item]:
        return [it for it in self.items if it.kind == kind and it.name == name and not it.deleted]

    def _add_item(self, item: _Item) -> None:
        self.items.append(item)
        self.added.append(item)

    # --- ops -------------------------------------------------------------------

    def apply(self, ch: object) -> None:
        if not isinstance(ch, dict):
            raise ChangeError("Invalid change")
        op = ch.get("op")
        handler = {
            "path.add": self._path_add,
            "path.remove": self._path_remove,
            "path.move": self._path_move,
            "alias.set": self._alias_set,
            "alias.remove": self._alias_remove,
            "env.set": self._env_set,
            "env.remove": self._env_remove,
            "env.move_to_secrets": self._env_move_to_secrets,
            "plugins.set": self._plugins_set,
            "startup_art.on": self._art_enable,
            "startup_art.off": self._art_disable,
            "theme.omp_set": self._omp_set,
            "note.add": self._note_add,
        }.get(op)  # type: ignore[arg-type]
        if handler is None:
            raise ChangeError(f"Unknown change: {op!r}")
        handler(ch)

    def _note_add(self, ch: dict) -> None:
        """Comment lines for the wizard block. Only comments, so they never change what runs."""
        lines = ch.get("lines")
        if not isinstance(lines, list) or not lines or not all(isinstance(t, str) for t in lines):
            raise ChangeError("Missing or invalid 'lines'")
        for t in lines:
            if not t.startswith("#") or "\n" in t or "\r" in t or "\0" in t:
                raise ChangeError("A note must be one comment line")
            self.added.append(_Raw(t))

    def _plugins_set(self, ch: dict) -> None:
        names = ch.get("names")
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ChangeError("Missing or invalid 'names'")
        seen = set()
        for n in names:
            if not valid_plugin_name(n):
                raise ChangeError(f"Invalid plugin name: {n!r}")
            if n in seen:
                raise ChangeError(f"Plugin listed twice: {n}")
            seen.add(n)
        self.plugins_new = list(names)

    def _art_enable(self, ch: dict) -> None:
        replace = ch.get("replace", [])
        if not isinstance(replace, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in replace):
            raise ChangeError("Missing or invalid 'replace'")
        for i in replace:
            if not 0 <= i < len(self.lines):
                raise ChangeError(RELOAD)
            ln = self.lines[i]
            t = ln.text.strip()
            if (not ln.top_level or ln.foreign_block is not None or t.startswith("#")
                    or not ART_CMD_RE.search(ln.text)):
                raise ChangeError("That startup line can't be replaced automatically. Edit it by hand.")
            self.art_replace.add(i)
        if self.art_on is not True and not self.parsed.art_lines:
            self.added.append(_Raw(ART_LINE))
        self.art_on = True

    def _art_disable(self, ch: dict) -> None:
        self.added = [o for o in self.added if not (isinstance(o, _Raw) and o.text == ART_LINE)]
        self.art_replace.clear()
        self.art_on = False

    def _omp_set(self, ch: dict) -> None:
        path = _field(ch, "config")
        if not path or any(c in path for c in "\n\r\0'\"`\\"):
            raise ChangeError("Invalid theme file path")
        if not path.endswith(".json"):
            raise ChangeError("The theme must be an oh-my-posh .json file")
        if "$" in _HOME_VAR_RE.sub("", path):
            raise ChangeError("The theme path can only use $HOME as a variable")
        self.omp_new = path
        disable = ch.get("disable_zsh_theme", True)
        if not isinstance(disable, bool):
            raise ChangeError("Invalid 'disable_zsh_theme'")
        t = self.parsed.theme
        self.clear_zsh_theme = bool(disable and t is not None and not t.commented and t.name)

    def _omp_text(self) -> str:
        path = self.omp_new or ""
        arg = path if _BARE_OMP_RE.fullmatch(path) else _sq(path)
        return f'eval "$(oh-my-posh init zsh --config {arg})"'

    def _plugins_text(self) -> str:
        names = self.plugins_new or []
        pl = self.parsed.plugins
        if pl is None or pl.start == pl.end:
            return "plugins=(" + " ".join(names) + ")"
        indent = "  "
        for ln in self.lines[pl.start + 1: pl.end + 1]:
            if ln.text.strip() and not ln.text.strip().startswith(")"):
                indent = _indent(ln.text) or indent
                break
        body = "".join(self.newline + indent + n for n in names)
        return "plugins=(" + body + self.newline + ")"

    def _omz_source_index(self) -> int:
        for ln in self.lines:
            if ln.top_level and ln.foreign_block is None and _OMZ_SOURCE_RE.match(ln.text):
                return ln.index
        raise ChangeError(
            "Your .zshrc doesn't load oh-my-zsh (no 'source $ZSH/oh-my-zsh.sh' line), "
            "so plugins can't be turned on yet."
        )

    def _path_add(self, ch: dict) -> None:
        value = _field(ch, "value")
        position = _field(ch, "position")
        if position not in ("prepend", "append"):
            raise ChangeError("PATH position must be 'prepend' or 'append'")
        if value.strip() == "":
            raise ChangeError("PATH entry can't be empty")
        if ":" in value or "\n" in value or "\r" in value:
            raise ChangeError("PATH entry can't contain ':' or line breaks")
        if not (value.startswith(("/", "$", "~/")) or value == "~"):
            raise ChangeError("Use a full folder path (starting with / or ~).")
        value = _tilde_to_home(_home_rewrite(value, self.home))
        pl = _PathLine(None, "", "export PATH=", "$PATH", '"')
        pl.slots.append(_PathSlot(value, position, "new", pl, requested=_field(ch, "value")))
        self.added.append(pl)

    def _path_remove(self, ch: dict) -> None:
        slot = self._slot(ch)
        slot.removed = True
        slot.line.dirty = True  # type: ignore[union-attr]

    def _path_move(self, ch: dict) -> None:
        slot = self._slot(ch)
        direction = _field(ch, "direction")
        if direction not in ("up", "down"):
            raise ChangeError("Direction must be 'up' or 'down'")
        order = self._ordered_slots()
        i = order.index(slot)
        j = i - 1 if direction == "up" else i + 1
        if j < 0 or j >= len(order):
            return  # already at the edge: nothing to do
        other = order[j]
        # Swap the entries themselves (not their values) so ids keep tracking the same entry.
        a_line, b_line = slot.line, other.line
        assert a_line is not None and b_line is not None
        ai, bi = a_line.slots.index(slot), b_line.slots.index(other)
        a_line.slots[ai], b_line.slots[bi] = other, slot
        slot.line, other.line = b_line, a_line
        slot.position, other.position = other.position, slot.position
        a_line.dirty = b_line.dirty = True

    def _alias_set(self, ch: dict) -> None:
        name = _alias_name(ch)
        value = _text_value(ch)
        if name in OVERRIDE_NAMES:
            self.warnings.append(f"alias '{name}' overrides the '{name}' command")
        value = _home_rewrite(value, self.home)
        live = self._live_items("alias", name)
        if live:
            live[-1].value = value
            live[-1].changed = True
        else:
            self._add_item(_Item("alias", name, value, None))

    def _alias_remove(self, ch: dict) -> None:
        live = self._live_items("alias", _alias_name(ch))
        if not live:
            raise ChangeError(RELOAD)
        for it in live:
            it.deleted = True

    def _env_set(self, ch: dict) -> None:
        name = _env_name(ch)
        value = _text_value(ch)
        live = self._live_items("env", name)
        if is_secret_name(name):
            # Secrets never go into .zshrc: drop understood plaintext lines, store in secrets file.
            for it in live:
                it.deleted = True
            self.secrets[name] = value
            self.need_source = True
        else:
            value = _tilde_to_home(_home_rewrite(value, self.home))
            if live:
                live[-1].value = value
                live[-1].changed = True
            else:
                self._add_item(_Item("env", name, value, None))

    def _env_remove(self, ch: dict) -> None:
        name = _env_name(ch)
        live = self._live_items("env", name)
        secret = is_secret_name(name)
        if not live and not secret:
            raise ChangeError(RELOAD)
        for it in live:
            it.deleted = True
        if secret:
            self.secrets[name] = None

    def _env_move_to_secrets(self, ch: dict) -> None:
        name = _env_name(ch)
        live = self._live_items("env", name)
        if not live:
            raise ChangeError(RELOAD)
        self.secrets[name] = live[-1].value
        for it in live:
            it.deleted = True  # an earlier duplicate would leave the secret in plain text
        self.need_source = True

    # --- read-back check ------------------------------------------------------

    def verify(self, data: bytes) -> None:
        """Every item set in this batch must parse back as understood with exactly its value.

        Otherwise it would vanish from the UI (and a later set would duplicate it).
        """
        reparsed = parse(data)
        for it in self.items:
            if it.deleted or not (it.changed or it.index is None):
                continue
            found = reparsed.aliases if it.kind == "alias" else reparsed.env_vars
            same = [x for x in found if x.name == it.name]
            if not same or same[-1].value != it.value:
                raise ChangeError(_unreadable(it.name))
        if self.art_on is not None and bool(reparsed.art_lines) != self.art_on:
            raise ChangeError(_unreadable("startup art"))
        if self.omp_new is not None:
            o = reparsed.omp
            if o is None or o.commented or o.config_path != self.omp_new:
                raise ChangeError(_unreadable("prompt theme"))
            if self.clear_zsh_theme and (reparsed.theme is None or reparsed.theme.name != ""):
                raise ChangeError(_unreadable("ZSH_THEME"))
        if self.plugins_new is not None:
            if reparsed.plugins is None or reparsed.plugins.names != self.plugins_new:
                raise ChangeError(_unreadable("plugins"))
        values = {e.value for e in reparsed.path_entries}
        for obj in self.added:
            if isinstance(obj, _PathLine):
                for s in obj.slots:
                    if s.requested is not None and s.value not in values:
                        raise ChangeError(_unreadable(s.requested))

    # --- output ----------------------------------------------------------------

    def _check_insertion_point(self, add_source: bool) -> None:
        """New lines may only go where the file is at top level."""
        scanned = self.parsed.scanned
        block = scanned.wizard_block
        if block is not None:
            start, end = block
            ok = self.lines[end].top_level and (not add_source or self.lines[start].top_level)
            limit = end
        else:
            ok = scanned.eof_top_level
            limit = len(self.lines)
        if ok:
            return
        last_top = -1
        for ln in self.lines[:limit]:
            if ln.top_level:
                last_top = ln.index
        line_no = last_top + 2  # first line after the last top-level one, 1-based
        raise ChangeError(
            f"Something earlier in your .zshrc isn't closed (around line {line_no}), so the wizard "
            "can't add lines safely. Edits to existing items still work."
        )

    def render(self) -> bytes:
        out: List[Line] = []
        by_index: Dict[int, _Item] = {it.index: it for it in self.items if it.index is not None}
        pl = self.parsed.plugins if self.plugins_new is not None else None
        insert_plugins_at = (self._omz_source_index()
                             if self.plugins_new is not None and pl is None else None)
        for ln in self.lines:
            text: Optional[str] = ln.text
            if pl is not None and pl.start <= ln.index <= pl.end:
                if ln.index == pl.start:
                    end = self.lines[pl.end]
                    out.append(Line(ln.index, self._plugins_text(), end.ending, ln.top_level,
                                    ln.foreign_block, ln.in_wizard_block))
                continue
            if self.omp_new is not None and self.parsed.omp is not None and ln.index == self.parsed.omp.index:
                text = self._omp_text()  # the parser only reads unindented lines as active
            elif self.clear_zsh_theme and ln.index == self.parsed.theme.index:  # type: ignore[union-attr]
                text = 'ZSH_THEME=""'
            if ln.index in self.art_replace:
                text = "# [zsh-wizard: replaced by startup art] " + ln.text
            elif self.art_on is False and ln.index in self.parsed.art_lines:
                continue
            if ln.index == insert_plugins_at:
                out.append(Line(-1, self._plugins_text(), self.newline, True, None, False))
            if ln.index in self.path_lines:
                if self.path_lines[ln.index].dirty:
                    text = self.path_lines[ln.index].render()
            elif ln.index in by_index:
                it = by_index[ln.index]
                if it.deleted:
                    text = None
                elif it.changed:
                    text = it.render()
            if text is not None:
                out.append(Line(ln.index, text, ln.ending, ln.top_level, ln.foreign_block, ln.in_wizard_block))

        new_texts: List[str] = []
        if self.omp_new is not None and self.parsed.omp is None:
            new_texts.append(self._omp_text())
        for obj in self.added:
            t = obj.render()  # type: ignore[attr-defined]
            if t is not None and not (isinstance(obj, _Item) and obj.deleted):
                new_texts.append(t)
        add_source = self.need_source and not any(l.text.strip() == SOURCE_LINE for l in out)
        if not new_texts and not add_source:
            return render(out)

        self._check_insertion_point(add_source)
        nl = self.newline
        block = self.parsed.scanned.wizard_block
        if block is not None:
            start, end = block
            result: List[Line] = []
            for ln in out:
                if ln.index == end:
                    result.extend(_new(t, nl) for t in new_texts)
                result.append(ln)
                if ln.index == start and add_source:
                    result.append(_new(SOURCE_LINE, nl))
            return render(result)

        if out:
            last = out[-1]
            if last.ending == "":
                out[-1] = Line(last.index, last.text, nl, last.top_level, last.foreign_block, last.in_wizard_block)
            out.append(_new("", nl))
        out.append(_new(START_MARKER, nl))
        if add_source:
            out.append(_new(SOURCE_LINE, nl))
        out.extend(_new(t, nl) for t in new_texts)
        out.append(_new(END_MARKER, nl))
        return render(out)


class _Raw:
    """A fixed new line for the wizard block."""

    def __init__(self, text: str) -> None:
        self.text = text

    def render(self) -> str:
        return self.text


def _unreadable(name: str) -> str:
    return (
        f"Can't save '{name}': the wizard couldn't read this value back safely. "
        "Try a simpler value or edit .zshrc by hand."
    )


def _new(text: str, nl: str) -> Line:
    return Line(-1, text, nl, True, None, True)


def _indent(text: str) -> str:
    return text[: len(text) - len(text.lstrip())]


def _field(ch: dict, key: str) -> str:
    v = ch.get(key)
    if not isinstance(v, str):
        raise ChangeError(f"Missing or invalid '{key}'")
    return v


def _text_value(ch: dict) -> str:
    v = _field(ch, "value")
    if "\n" in v or "\r" in v or "\0" in v:
        raise ChangeError("Value can't contain line breaks")
    return v


def _alias_name(ch: dict) -> str:
    name = _field(ch, "name")
    if not valid_alias_name(name):
        raise ChangeError(f"Invalid alias name: {name!r}")
    return name


def _env_name(ch: dict) -> str:
    name = _field(ch, "name")
    if not _ENV_NAME_RE.fullmatch(name) or name == "PATH":
        raise ChangeError(f"Invalid variable name: {name!r}")
    return name


def apply_changes(parsed: ParsedZshrc, changes: List[dict], home: Path) -> EditResult:
    if not isinstance(changes, list):
        raise ChangeError("Invalid change list")
    ed = _Editor(parsed, home)
    for ch in changes:
        ed.apply(ch)
    data = ed.render()
    ed.verify(data)
    return EditResult(data=data, secrets=ed.secrets, warnings=ed.warnings)
