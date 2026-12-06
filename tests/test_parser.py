from pathlib import Path

from wizard.zshrc.parser import effective_path_order, is_secret_name, parse, path_exists

FIX = Path(__file__).parent / "fixtures" / "zshrc"


def test_parse_author_fixture():
    p = parse((FIX / "author_sanitized.zsh").read_bytes())
    assert p.plugins.names[:3] == ["git", "aws", "python"]
    assert p.omp.config_path.endswith("clean-detailed.omp.json") and not p.omp.commented
    assert p.theme.commented
    assert [a.name for a in p.aliases] == ["nano"]
    assert any(e.name == "CLAUDE_CODE_USE_FOUNDRY" and e.value == "1" for e in p.env_vars)
    assert any("conda" in r.text for r in p.other)


def test_parse_path_quoted_with_space():
    p = parse(b'export PATH="$PATH:$HOME/Graph Engine/Api"\n')
    (e,) = p.path_entries
    assert e.value == "$HOME/Graph Engine/Api" and e.position == "append"


def test_parse_multi_entry_prepend():
    p = parse(b'export PATH="$HOME/a:$HOME/b:$PATH"\n')
    assert [(e.value, e.position, e.slot) for e in p.path_entries] == [("$HOME/a", "prepend", 0), ("$HOME/b", "prepend", 1)]


def test_nested_items_are_other():
    p = parse(b'if true; then\n  export PATH="$HOME/x:$PATH"\n  alias a=b\nfi\n')
    assert p.path_entries == [] and p.aliases == [] and len(p.other) == 1


def test_command_substitution_is_other():
    p = parse(b'export FOO="$(date)"\nexport PATH="$(brew --prefix)/bin:$PATH"\n')
    assert p.env_vars == [] and p.path_entries == []


def test_secret_detection():
    assert is_secret_name("ANTHROPIC_API_KEY") and is_secret_name("gh_token") and is_secret_name("DB_PASSWORD_X")
    assert not is_secret_name("KEYBOARD") and not is_secret_name("EDITOR")


def test_effective_path_order():
    p = parse(b'export PATH="$HOME/a:$PATH"\nexport PATH="$HOME/b:$PATH"\nexport PATH="$PATH:$HOME/c"\n')
    vals = {e.id: e.value for e in p.path_entries}
    assert [vals[i] for i in effective_path_order(p.path_entries)] == ["$HOME/b", "$HOME/a", "$HOME/c"]


def test_path_exists_expands_home(tmp_path):
    (tmp_path / "bin x").mkdir()
    assert path_exists("$HOME/bin x", tmp_path) and path_exists("~/bin x", tmp_path)
    assert not path_exists("$HOME/nope", tmp_path)


def test_multiline_plugins_and_other_forms():
    p = parse((FIX / "nested.zsh").read_bytes())
    assert p.plugins is None  # the list carries comments, so it is left alone
    assert any(e.name == "AFTER_NESTED" for e in p.env_vars)
    assert not any(e.name in ("LONG", "MSG") for e in p.env_vars)


def test_theme_and_omp_variants():
    p = parse(b"# ZSH_THEME=\"a\"\nZSH_THEME='b'\n# eval \"$(oh-my-posh init zsh --config='/x y.json')\"\n")
    assert (p.theme.name, p.theme.commented) == ("b", False)
    assert p.omp.commented and p.omp.config_path == "/x y.json"


def test_rejected_forms_are_other():
    p = parse(b"alias -g L='| less'\nexport PATH=\"$PATH:$HOME/a:$PATH\"\nexport A=b c\nexport K=`x`\n")
    assert p.aliases == [] and p.env_vars == [] and p.path_entries == []
    assert len(p.other) == 1 and p.other[0].start == 0 and p.other[0].end == 3


def test_foreign_block_and_wizard_block():
    p = parse((FIX / "with_wizard_block.zsh").read_bytes())
    assert [(a.name, a.in_wizard_block) for a in p.aliases] == [("ll", True)]
    assert {e.name: e.in_wizard_block for e in p.env_vars} == {"ZSH": False, "EDITOR": True, "AFTER": False}
    assert [r.text for r in p.other] == ["source $ZSH/oh-my-zsh.sh"]


def test_foreign_block_lines_not_understood():
    p = parse(b"# >>> conda initialize >>>\nexport FOO=1\n# <<< conda initialize <<<\nexport BAR=2\n")
    assert [e.name for e in p.env_vars] == ["BAR"]
    assert "FOO=1" in p.other[0].text


def test_plugins_with_comments_are_other():
    for src in (b"plugins=(git aws) # my plugins\n", b"plugins=(\n  git  # vcs\n  aws\n)\n"):
        p = parse(src)
        assert p.plugins is None
        assert len(p.other) == 1 and p.other[0].start == 0


def test_conda_block_is_one_region():
    p = parse((FIX / "author_sanitized.zsh").read_bytes())
    (r,) = [r for r in p.other if "conda" in r.text]
    assert r.text.startswith("# >>> conda initialize >>>")
    assert r.text.endswith("# <<< conda initialize <<<")


def test_if_body_with_blank_line_is_one_region():
    p = parse(b"if true; then\n  echo a\n\n  # note\n  echo b\nfi\n\nexport X=1\n")
    assert len(p.other) == 1 and (p.other[0].start, p.other[0].end) == (0, 5)
    assert [e.name for e in p.env_vars] == ["X"]


def test_editor_escapes_are_understood():
    p = parse(b"alias a='it'\\''s'\nexport B=\"x \\\"y\\\" \\\\ \\`z\\`\"\nalias c='a\\b'\n")
    assert [(a.name, a.value) for a in p.aliases] == [("a", "it's"), ("c", "a\\b")]
    assert [(e.name, e.value) for e in p.env_vars] == [("B", 'x "y" \\ `z`')]


def test_other_escapes_still_rejected():
    p = parse(b"export A=\"\\$x\"\nexport B=\"\\n\"\nexport C=\"a`b`\"\nexport D=\"$(x)\"\n"
              b"alias f='a'b'\nalias g='a'\\''\nexport H=\"a\\\"\n")
    assert p.aliases == [] and p.env_vars == []


def test_alias_names_with_dots_and_plus_are_understood():
    p = parse(b"alias ..='cd ..'\nalias ...='cd ../..'\nalias g+='git add'\nalias -g L='| less'\n")
    assert [a.name for a in p.aliases] == ["..", "...", "g+"]


def test_alias_name_validator_shared():
    from wizard.zshrc import editor, parser
    from wizard.zshrc.parser import valid_alias_name

    assert editor.valid_alias_name is parser.valid_alias_name
    for good in ["..", "...", "g+", "a:b", "x@y", "ll", "_a", "1a", "a-b"]:
        assert valid_alias_name(good), good
    for bad in ["", "-g", "a b", "a=b", "a'b", "a/b", "é"]:
        assert not valid_alias_name(bad), bad


def test_single_quoted_path_is_other():
    p = parse(b"export PATH='/opt/a:$PATH'\nPATH='$PATH:/opt/b'\n")
    assert p.path_entries == []
    assert len(p.other) == 1 and (p.other[0].start, p.other[0].end) == (0, 1)


def test_path_exists_unknown_for_other_variables(tmp_path):
    (tmp_path / "b").mkdir()
    for v in ["$BUN_INSTALL/bin", "$GOPATH/bin", "${ZSH_CUSTOM}/x", "$HOMEBREW_PREFIX/bin", "$HOME/$X"]:
        assert path_exists(v, tmp_path) is None, v
    assert path_exists("${HOME}/b", tmp_path) is True
    assert path_exists("$HOME/b", tmp_path) is True
    assert path_exists("/definitely/not/here", tmp_path) is False
