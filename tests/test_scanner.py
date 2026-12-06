from __future__ import annotations

from pathlib import Path

import pytest

from wizard.zshrc.scanner import render, scan

FIX = Path(__file__).parent / "fixtures" / "zshrc"
ALL_FIXTURES = sorted(p.name for p in FIX.glob("*.zsh"))


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_roundtrip_is_byte_exact(name):
    data = (FIX / name).read_bytes()
    assert render(scan(data).lines) == data


def test_roundtrip_crlf_no_trailing_newline_latin1():
    data = b"alias a='1'\r\nexport X=\xe9\r\nalias b='2'"
    s = scan(data)
    assert render(s.lines) == data and s.newline == "\r\n" and s.lines[-1].ending == ""


def test_empty_and_default_newline():
    s = scan(b"")
    assert s.lines == [] and s.newline == "\n" and s.wizard_block is None
    assert render(s.lines) == b""


def test_nested_lines_are_not_top_level():
    s = scan((FIX / "nested.zsh").read_bytes())
    # each fixture line that must be non-top-level carries a trailing "# nested" comment
    marked = 0
    for l in s.lines:
        if l.text.rstrip().endswith("# nested"):
            marked += 1
            assert not l.top_level, l.text
    assert marked >= 15


def test_scanner_recovers_after_nested_constructs():
    s = scan((FIX / "nested.zsh").read_bytes())
    by_text = {l.text: l for l in s.lines}
    assert by_text["export BEFORE=1"].top_level
    assert by_text["export AFTER_NESTED=1"].top_level
    assert by_text["plugins=("].top_level
    assert not by_text["export LONG=a:\\"].top_level
    assert not by_text["EOF"].top_level


def test_author_fixture_is_top_level_outside_conda_block():
    s = scan((FIX / "author_sanitized.zsh").read_bytes())
    assert all(l.top_level for l in s.lines if l.foreign_block is None)
    nano = next(l for l in s.lines if "alias nano" in l.text)
    assert nano.top_level


def test_conda_block_is_foreign():
    s = scan((FIX / "author_sanitized.zsh").read_bytes())
    setup = next(l for l in s.lines if l.text.startswith("__conda_setup="))
    assert setup.foreign_block == "conda initialize"
    assert all(l.foreign_block is None for l in s.lines if "alias nano" in l.text)


def test_conda_markers_are_inside_the_foreign_block():
    s = scan((FIX / "author_sanitized.zsh").read_bytes())
    names = [l.foreign_block for l in s.lines]
    start = next(i for i, l in enumerate(s.lines) if l.text == "# >>> conda initialize >>>")
    end = next(i for i, l in enumerate(s.lines) if l.text == "# <<< conda initialize <<<")
    assert all(names[i] == "conda initialize" for i in range(start, end + 1))
    assert names[start - 1] is None and names[end + 1] is None


def test_wizard_block_detected():
    s = scan((FIX / "with_wizard_block.zsh").read_bytes())
    a, b = s.wizard_block
    assert s.lines[a].text == "# >>> zsh-wizard >>>" and s.lines[b].text == "# <<< zsh-wizard <<<"
    assert all(s.lines[i].in_wizard_block for i in range(a + 1, b))
    assert not s.lines[0].in_wizard_block and not s.lines[b + 2].in_wizard_block


def test_no_wizard_block():
    assert scan((FIX / "omz_default.zsh").read_bytes()).wizard_block is None


def test_unterminated_wizard_block_is_not_reported_and_stays_inert():
    s = scan(b"export A=1\n# >>> zsh-wizard >>>\nexport B=2\n")
    assert s.wizard_block is None
    assert s.lines[2].in_wizard_block


def test_unterminated_foreign_block_runs_to_eof():
    s = scan(b"# >>> foo >>>\nexport B=2\n")
    assert s.lines[1].foreign_block == "foo"


@pytest.mark.parametrize(
    "src, expected",
    [
        (b"export A=1\n", [True]),
        (b"# it's a comment\nexport A=1\n", [True, True]),
        (b"export A=\"it's\"\nexport B=1\n", [True, True]),
        (b"export A='unterminated\nexport B=1\n", [False, False]),
        (b"if true; then export A=1; fi\nexport B=1\n", [False, True]),
        (b"for x in a b; do\n  alias a=b\ndone\nexport B=1\n", [False, False, False, True]),
        (b"while true\ndo\n  export X=1\ndone\nexport B=1\n", [False, False, False, False, True]),
        (b"f()\n{\n  alias a=b\n}\nexport B=1\n", [False, False, False, False, True]),
        (b"function f {\n  alias a=b\n}\nexport B=1\n", [False, False, False, True]),
        (b"echo $((1<<2))\nexport B=1\n", [True, True]),
        (b"cat <<-'END'\n\talias a=b\n\tEND\nexport B=1\n", [False, False, False, True]),
        (b"(( $+commands[cat] )) && cat <<EOF\nexport X=1\nEOF\nexport B=1\n", [False, False, False, True]),
        (b"cat <<\"$D\"\nexport X=1\n$D\nexport B=1\n", [False, False, False, True]),
        (b"cat <<'EOF.txt'\nexport X=1\nEOF.txt\nexport B=1\n", [False, False, False, True]),
        (b"cat <<\nexport X=1\n", [False, False]),
        (b"done\nexport B=1\n", [False, True]),
        (b"export A=${B:-x}\nexport C=1\n", [True, True]),
        (b"export A=1 \\\n  B=2\nexport C=1\n", [False, False, True]),
    ],
)
def test_top_level_cases(src, expected):
    assert [l.top_level for l in scan(src).lines] == expected


def test_surrogateescape_bytes_survive():
    data = b"export X=\xff\xfe\n"
    assert render(scan(data).lines) == data


def test_here_string_is_not_a_heredoc():
    s = scan(b'cat <<< "$x"\nalias x=y\n# >>> zsh-wizard >>>\nalias z=1\n# <<< zsh-wizard <<<\n')
    assert [l.top_level for l in s.lines] == [True, True, True, True, True]
    assert s.wizard_block == (2, 4)
    assert scan(b"read a <<<'q'; alias b=c\nalias x=y\n").lines[1].top_level


@pytest.mark.parametrize("sep", [b"&", b"&!", b"&|"])
def test_background_operators_are_separators(sep):
    src = b"sleep 1 " + sep + b" if true; then\nalias x=y\nfi\nalias z=1\n"
    assert [l.top_level for l in scan(src).lines] == [False, False, False, True]


@pytest.mark.parametrize("pre", [b"noglob", b"nocorrect", b"coproc", b"builtin", b"command", b"exec"])
def test_precommand_keeps_command_position(pre):
    src = pre + b" while true; do\nalias x=y\ndone\nalias z=1\n"
    assert [l.top_level for l in scan(src).lines] == [False, False, False, True]


def test_redirections_with_ampersand_are_not_separators():
    src = b"echo hi 2>&1 done\necho x &>/dev/null fi\nalias z=1\n"
    assert [l.top_level for l in scan(src).lines] == [True, True, True]


def test_eof_top_level_flag():
    assert scan(b"alias a=1\n").eof_top_level
    assert scan(b"").eof_top_level
    assert not scan(b"if true; then\n").eof_top_level
    assert not scan(b"cat <<EOF\nx\n").eof_top_level
    assert scan(b"if true; then x; fi\n").eof_top_level
