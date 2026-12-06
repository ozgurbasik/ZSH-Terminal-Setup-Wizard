from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal, Optional, Tuple


@dataclass
class Line:
    index: int
    text: str  # without line ending
    ending: str  # "\n", "\r\n", or "" (last line without a newline)
    top_level: bool  # not inside if/for/while/case/function/heredoc/continuation/unbalanced quote
    foreign_block: Optional[str]  # name of enclosing "# >>> name >>>" block other than zsh-wizard
    in_wizard_block: bool


@dataclass
class ScannedFile:
    lines: List[Line]
    newline: str  # dominant ending, default "\n"
    wizard_block: Optional[Tuple[int, int]]  # (marker_start_index, marker_end_index) inclusive
    eof_top_level: bool = True  # False when something is still open at end of file


Position = Literal["prepend", "append"]


@dataclass
class PluginList:
    start: int
    end: int  # inclusive; may span several lines
    names: List[str]


@dataclass
class ThemeSetting:
    index: int
    name: str
    commented: bool


@dataclass
class OmpInit:
    index: int
    config_path: str
    commented: bool


@dataclass
class PathEntry:
    id: str  # "path:{index}:{slot}"
    index: int
    slot: int
    value: str
    position: Position
    in_wizard_block: bool


@dataclass
class Alias:
    id: str  # "alias:{index}"
    index: int
    name: str
    value: str
    in_wizard_block: bool


@dataclass
class EnvVar:
    id: str  # "env:{index}"
    index: int
    name: str
    value: str
    is_secret: bool
    in_wizard_block: bool


@dataclass
class OtherRegion:
    start: int
    end: int
    text: str  # consecutive non-understood, non-blank, non-comment lines


@dataclass
class ParsedZshrc:
    scanned: ScannedFile
    plugins: Optional[PluginList]
    theme: Optional[ThemeSetting]
    omp: Optional[OmpInit]
    path_entries: List[PathEntry]
    aliases: List[Alias]
    env_vars: List[EnvVar]
    other: List[OtherRegion]
    art_lines: List[int] = field(default_factory=list)  # lines sourcing the wizard's startup-art script
