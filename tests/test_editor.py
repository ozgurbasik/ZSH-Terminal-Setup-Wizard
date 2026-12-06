from pathlib import Path

import pytest

from wizard.zshrc.editor import ChangeError, apply_changes
from wizard.zshrc.parser import parse

FIX = Path(__file__).parent / "fixtures" / "zshrc"
ALL_FIXTURES = sorted(p.name for p in FIX.glob("*.zsh"))
SOURCE = b'[ -f "$HOME/.zsh-wizard/config/secrets.zsh" ] && source "$HOME/.zsh-wizard/config/secrets.zsh"'


def ed(data, changes, home=Path("/home/u")):
    return apply_changes(parse(data), changes, home)


# --- tests from the brief (verbatim) -------------------------------------


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_no_changes_is_identity(name):
    data = (FIX / name).read_bytes()
    assert ed(data, []).data == data


def test_add_path_with_space_is_quoted(tmp_path):
    r = ed(b"alias a='1'\n", [{"op":"path.add","value":str(tmp_path/"My Tools"),"position":"append"}], home=tmp_path)
    assert b'export PATH="$PATH:$HOME/My Tools"\n' in r.data
    assert r.data.startswith(b"alias a='1'\n\n# >>> zsh-wizard >>>\n") and r.data.endswith(b"# <<< zsh-wizard <<<\n")


def test_alias_set_edits_in_place():
    r = ed(b"# top\nalias ll='ls -l'\n# bottom\n", [{"op":"alias.set","name":"ll","value":"ls -la"}])
    assert r.data == b"# top\nalias ll='ls -la'\n# bottom\n"


def test_alias_value_with_single_quote():
    r = ed(b"", [{"op":"alias.set","name":"say","value":"echo it's"}])
    assert b"alias say='echo it'\\''s'\n" in r.data


def test_nested_alias_untouched_and_new_one_added():
    src = b"if true; then\n  alias ll='ls'\nfi\n"
    r = ed(src, [{"op":"alias.set","name":"ll","value":"ls -la"}])
    assert r.data.startswith(src) and b"alias ll='ls -la'" in r.data


def test_path_remove_one_of_two_entries():
    r = ed(b'export PATH="$HOME/a:$HOME/b:$PATH"\n', [{"op":"path.remove","id":"path:0:0"}])
    assert r.data == b'export PATH="$HOME/b:$PATH"\n'


def test_path_move_across_lines_swaps_values():
    src = b'export PATH="$HOME/a:$PATH"\n# x\nexport PATH="$HOME/b:$PATH"\n'
    r = ed(src, [{"op":"path.move","id":"path:0:0","direction":"down"}])
    assert r.data == b'export PATH="$HOME/b:$PATH"\n# x\nexport PATH="$HOME/a:$PATH"\n'


def test_secret_env_goes_to_secrets_file():
    r = ed(b"", [{"op":"env.set","name":"ANTHROPIC_API_KEY","value":"sk-123456789"}])
    assert b"sk-123456789" not in r.data and r.secrets == {"ANTHROPIC_API_KEY":"sk-123456789"}
    assert b'source "$HOME/.zsh-wizard/config/secrets.zsh"' in r.data


def test_move_existing_secret():
    r = ed(b'export GH_TOKEN="abcdefgh1234"\n', [{"op":"env.move_to_secrets","name":"GH_TOKEN"}])
    assert b"abcdefgh1234" not in r.data and r.secrets == {"GH_TOKEN":"abcdefgh1234"}


def test_added_line_uses_file_newline_style():
    r = ed(b"alias a='1'\r\n", [{"op":"alias.set","name":"b","value":"2"}])
    assert b"\n" not in r.data.replace(b"\r\n", b"")


def test_invalid_names_rejected():
    for ch in [{"op":"alias.set","name":"a b","value":"x"}, {"op":"env.set","name":"PATH","value":"x"},
               {"op":"path.add","value":"a:b","position":"append"}, {"op":"path.remove","id":"path:99:0"}]:
        with pytest.raises(ChangeError): ed(b"", [ch])


def test_override_warning():
    assert any("overrides" in w for w in ed(b"", [{"op":"alias.set","name":"ls","value":"eza"}]).warnings)


# --- additional coverage ---------------------------------------------------


def test_existing_block_gets_lines_before_end_marker():
    data = (FIX / "with_wizard_block.zsh").read_bytes()
    r = ed(data, [{"op":"env.set","name":"FOO","value":"bar"}])
    assert r.data == data.replace(b"# <<< zsh-wizard <<<\n", b'export FOO="bar"\n# <<< zsh-wizard <<<\n')
    assert r.secrets == {}


def test_secret_source_line_first_in_existing_block_and_not_duplicated():
    data = (FIX / "with_wizard_block.zsh").read_bytes()
    r = ed(data, [{"op":"env.set","name":"A_TOKEN","value":"t1"}])
    assert b"# >>> zsh-wizard >>>\n" + SOURCE + b"\n" in r.data
    r2 = ed(r.data, [{"op":"env.set","name":"B_TOKEN","value":"t2"}])
    assert r2.data == r.data and r2.secrets == {"B_TOKEN": "t2"}


def test_non_secret_does_not_add_source_line():
    r = ed(b"", [{"op":"env.set","name":"EDITOR","value":"vim"}])
    assert r.data == b'# >>> zsh-wizard >>>\nexport EDITOR="vim"\n# <<< zsh-wizard <<<\n'


def test_file_without_trailing_newline_gets_one_before_block():
    r = ed(b"alias a='1'", [{"op":"alias.set","name":"b","value":"2"}])
    assert r.data == b"alias a='1'\n\n# >>> zsh-wizard >>>\nalias b='2'\n# <<< zsh-wizard <<<\n"


def test_crlf_file_block_layout():
    r = ed(b"alias a='1'\r\n", [{"op":"alias.set","name":"b","value":"2"}])
    assert r.data == b"alias a='1'\r\n\r\n# >>> zsh-wizard >>>\r\nalias b='2'\r\n# <<< zsh-wizard <<<\r\n"


def test_edit_in_place_keeps_original_ending():
    r = ed(b"alias a='1'\nexport X=1", [{"op":"env.set","name":"X","value":"two words"}])
    assert r.data == b'alias a=\'1\'\nexport X="two words"'


def test_env_value_escaping_and_home_rewrite():
    r = ed(b"", [{"op":"env.set","name":"X","value":'/home/u/a "b" `c` \\d $e'}])
    assert b'export X="$HOME/a \\"b\\" \\`c\\` \\\\d $e"\n' in r.data


def test_home_rewrite_is_prefix_aware():
    r = ed(b"", [{"op":"path.add","value":"/home/user2/bin","position":"prepend"},
                 {"op":"path.add","value":"/home/u","position":"prepend"}])
    assert b'export PATH="/home/user2/bin:$PATH"\n' in r.data
    assert b'export PATH="$HOME:$PATH"\n' in r.data


def test_path_remove_last_entry_deletes_line():
    r = ed(b"# a\nexport PATH=\"$HOME/a:$PATH\"\n# b\n", [{"op":"path.remove","id":"path:1:0"}])
    assert r.data == b"# a\n# b\n"


def test_path_rewrite_keeps_bare_form_without_export():
    r = ed(b"PATH=~/a:$PATH:~/b\n", [{"op":"path.remove","id":"path:0:1"}])
    assert r.data == b"PATH=~/a:$PATH\n"


def test_path_move_within_line_swaps_slots():
    r = ed(b'export PATH="$HOME/a:$HOME/b:$PATH"\n', [{"op":"path.move","id":"path:0:1","direction":"up"}])
    assert r.data == b'export PATH="$HOME/b:$HOME/a:$PATH"\n'


def test_path_move_bare_tilde_into_quoted_line_keeps_meaning():
    src = b'PATH=~/a:$PATH\nexport PATH="$HOME/My Tools:$PATH"\n'
    r = ed(src, [{"op":"path.move","id":"path:0:0","direction":"down"}])
    assert r.data == b'PATH="$HOME/My Tools:$PATH"\nexport PATH="$HOME/a:$PATH"\n'


def test_ids_refer_to_original_parse_across_deletions():
    src = b'export PATH="$HOME/a:$PATH"\nexport PATH="$HOME/b:$PATH"\nexport PATH="$HOME/c:$PATH"\n'
    r = ed(src, [{"op":"path.remove","id":"path:0:0"}, {"op":"path.remove","id":"path:2:0"}])
    assert r.data == b'export PATH="$HOME/b:$PATH"\n'


def test_removed_id_cannot_be_used_again():
    with pytest.raises(ChangeError, match="reload"):
        ed(b'export PATH="$HOME/a:$PATH"\n', [{"op":"path.remove","id":"path:0:0"}, {"op":"path.remove","id":"path:0:0"}])


def test_alias_set_last_one_wins_and_remove_deletes_all():
    src = b"alias g='a'\nalias g='b'\n"
    assert ed(src, [{"op":"alias.set","name":"g","value":"c"}]).data == b"alias g='a'\nalias g='c'\n"
    assert ed(src, [{"op":"alias.remove","name":"g"}]).data == b""


def test_env_remove_secret_marks_deletion():
    r = ed(b'export GH_TOKEN="x"\nexport A=1\n', [{"op":"env.remove","name":"GH_TOKEN"}, {"op":"env.remove","name":"A"}])
    assert r.data == b"" and r.secrets == {"GH_TOKEN": None}


def test_move_to_secrets_adds_source_line_to_new_block():
    r = ed(b'export GH_TOKEN="abc"\nalias a=b\n', [{"op":"env.move_to_secrets","name":"GH_TOKEN"}])
    assert r.data == b"alias a=b\n\n# >>> zsh-wizard >>>\n" + SOURCE + b"\n# <<< zsh-wizard <<<\n"


def test_env_set_secret_with_existing_line_moves_it_to_secrets():
    src = b'export GH_TOKEN="old"\nalias a=b\nexport GH_TOKEN="older"\nif true; then\n  export GH_TOKEN="nested"\nfi\n'
    r = ed(src, [{"op":"env.set","name":"GH_TOKEN","value":"new"}])
    assert r.secrets == {"GH_TOKEN": "new"}
    assert r.data == (b'alias a=b\nif true; then\n  export GH_TOKEN="nested"\nfi\n\n'
                      b"# >>> zsh-wizard >>>\n" + SOURCE + b"\n# <<< zsh-wizard <<<\n")


def test_bad_ops_rejected():
    bad = [{"op":"nope"}, {"op":"path.add","value":"x","position":"middle"},
           {"op":"path.move","id":"path:0:0","direction":"left"}, {"op":"alias.set","name":"a"},
           {"op":"env.set","name":"1X","value":"v"}, {"op":"env.set","name":"X","value":"a\nb"},
           {"op":"path.add","value":"","position":"append"}, {"op":"alias.remove","name":"zz"},
           {"op":"env.move_to_secrets","name":"NOPE"}, "not a dict"]
    for ch in bad:
        with pytest.raises(ChangeError):
            ed(b'export PATH="$HOME/a:$PATH"\n', [ch])


def test_failed_batch_does_not_mutate_parsed():
    p = parse(b"alias a='1'\n")
    with pytest.raises(ChangeError):
        apply_changes(p, [{"op":"alias.set","name":"a","value":"2"}, {"op":"nope"}], Path("/home/u"))
    assert apply_changes(p, [], Path("/home/u")).data == b"alias a='1'\n"


# --- fix round 1 ---------------------------------------------------------------


def test_path_move_then_remove_hits_the_moved_entry():
    r = ed(b'export PATH="$HOME/a:$HOME/b:$PATH"\n',
           [{"op":"path.move","id":"path:0:0","direction":"down"}, {"op":"path.remove","id":"path:0:0"}])
    assert r.data == b'export PATH="$HOME/b:$PATH"\n'


def test_path_move_twice_follows_the_entry():
    r = ed(b'export PATH="$HOME/a:$HOME/b:$HOME/c:$PATH"\n',
           [{"op":"path.move","id":"path:0:0","direction":"down"}, {"op":"path.move","id":"path:0:0","direction":"down"}])
    assert r.data == b'export PATH="$HOME/b:$HOME/c:$HOME/a:$PATH"\n'


def test_path_move_across_lines_and_positions_then_back():
    src = b'export PATH="$HOME/a:$PATH"\nexport PATH="$PATH:$HOME/b"\n'
    r = ed(src, [{"op":"path.move","id":"path:0:0","direction":"down"}])
    assert r.data == b'export PATH="$HOME/b:$PATH"\nexport PATH="$PATH:$HOME/a"\n'
    r = ed(src, [{"op":"path.move","id":"path:0:0","direction":"down"}, {"op":"path.move","id":"path:0:0","direction":"up"}])
    assert r.data == src


def test_path_move_duplicate_values_tracks_identity():
    r = ed(b'export PATH="$HOME/a:$HOME/a:$HOME/b:$PATH"\n',
           [{"op":"path.move","id":"path:0:1","direction":"down"}, {"op":"path.remove","id":"path:0:1"}])
    assert r.data == b'export PATH="$HOME/a:$HOME/b:$PATH"\n'


TRICKY = ['say "hi"', "a\\b", "it's", "it's 'quoted'", "with  spaces", "$HOME/x", "a\\\"b", "100%", "x=y;z"]


@pytest.mark.parametrize("value", TRICKY)
def test_alias_round_trip(value):
    ch = [{"op":"alias.set","name":"t","value":value}]
    r = ed(b"alias z='1'\n", ch)
    (a,) = [a for a in parse(r.data).aliases if a.name == "t"]
    assert a.value == value
    assert ed(r.data, ch).data == r.data


@pytest.mark.parametrize("value", TRICKY + ["a`b`", "tick\\`"])
def test_env_round_trip(value):
    ch = [{"op":"env.set","name":"T","value":value}]
    r = ed(b"alias z='1'\n", ch)
    (e,) = [e for e in parse(r.data).env_vars if e.name == "T"]
    assert e.value == value
    assert ed(r.data, ch).data == r.data


@pytest.mark.parametrize("value", ['/opt/say "hi"', "/opt/a\\b", "/opt/it's", "/opt/with  spaces", "$HOME/x"])
def test_path_add_round_trip(value):
    r = ed(b"", [{"op":"path.add","value":value,"position":"prepend"}])
    (p,) = parse(r.data).path_entries
    assert p.value == value
    # touching the line again (remove + re-add) is stable
    r2 = ed(r.data, [{"op":"path.remove","id":p.id}, {"op":"path.add","value":value,"position":"prepend"}])
    assert r2.data == r.data


# --- fix round 1b: read-back safety net ------------------------------------------


def test_unreadable_env_value_is_rejected():
    with pytest.raises(ChangeError, match=r"Can't save 'D': the wizard couldn't read this value back safely"):
        ed(b"", [{"op":"env.set","name":"D","value":"$(date)"}])


def test_unreadable_path_value_is_rejected_with_value_as_name():
    with pytest.raises(ChangeError, match=r"Can't save '/opt/a`b`'"):
        ed(b"", [{"op":"path.add","value":"/opt/a`b`","position":"append"}])


def test_alias_with_command_substitution_round_trips():
    src = b"alias myip='curl $(cat f)'\n"
    p = parse(src)
    assert [(a.name, a.value) for a in p.aliases] == [("myip", "curl $(cat f)")]
    r = ed(src, [{"op":"alias.set","name":"myip","value":"curl $(cat f) `x`"}])
    assert r.data == b"alias myip='curl $(cat f) `x`'\n"
    assert ed(r.data, [{"op":"alias.set","name":"myip","value":"curl $(cat f) `x`"}]).data == r.data


def test_set_then_remove_in_batch_is_not_checked():
    r = ed(b"", [{"op":"env.set","name":"D","value":"$(date)"}, {"op":"env.remove","name":"D"}])
    assert r.data == b""


@pytest.mark.parametrize("name", ["..", "...", "g+"])
def test_alias_names_with_dots_and_plus_edit_and_remove(name):
    src = f"alias {name}='x'\n".encode()
    r = ed(src, [{"op": "alias.set", "name": name, "value": "cd .."}])
    assert r.data == f"alias {name}='cd ..'\n".encode()
    assert ed(src, [{"op": "alias.remove", "name": name}]).data == b""
    r = ed(b"", [{"op": "alias.set", "name": name, "value": "y"}])
    assert f"alias {name}='y'".encode() in r.data


def test_alias_name_starting_with_dash_rejected():
    with pytest.raises(ChangeError):
        ed(b"", [{"op": "alias.set", "name": "-g", "value": "x"}])


def test_here_string_then_additions_work():
    src = b'cat <<< "$x"\nalias x=y\n'
    r = ed(src, [{"op": "alias.set", "name": "n", "value": "1"}])
    assert r.data.startswith(src) and b"alias n='1'" in r.data
    assert parse(r.data).aliases[-1].name == "n"


def test_unclosed_if_at_eof_gives_clear_message():
    src = b"alias a='1'\nif true; then\n  echo hi\n"
    with pytest.raises(ChangeError) as e:
        ed(src, [{"op": "alias.set", "name": "n", "value": "1"}])
    assert str(e.value) == (
        "Something earlier in your .zshrc isn't closed (around line 2), so the wizard can't add "
        "lines safely. Edits to existing items still work.")
    # editing an existing item still works
    assert ed(src, [{"op": "alias.set", "name": "a", "value": "2"}]).data.startswith(b"alias a='2'\n")


def test_unclosed_if_before_wizard_block_gives_clear_message():
    src = b"alias a='1'\nexport B=1\nif true; then\n# >>> zsh-wizard >>>\n# <<< zsh-wizard <<<\n"
    with pytest.raises(ChangeError) as e:
        ed(src, [{"op": "env.set", "name": "N", "value": "1"}])
    assert "(around line 3)" in str(e.value)


def test_env_set_tilde_becomes_home():
    r = ed(b"export GOPATH=~/go\n", [{"op": "env.set", "name": "GOPATH", "value": "~/go2"}])
    assert r.data == b'export GOPATH="$HOME/go2"\n'
    r = ed(b"", [{"op": "env.set", "name": "H", "value": "~"}, {"op": "env.set", "name": "T", "value": "a~/b"}])
    assert b'export H="$HOME"\n' in r.data and b'export T="a~/b"\n' in r.data


def test_secret_env_tilde_kept_literally():
    r = ed(b"", [{"op": "env.set", "name": "A_TOKEN", "value": "~/tok"}])
    assert r.secrets == {"A_TOKEN": "~/tok"}


@pytest.mark.parametrize("value", [".", "bin", "./bin", "go/bin", "..", "~user/bin"])
def test_path_add_relative_rejected(value):
    with pytest.raises(ChangeError) as e:
        ed(b"", [{"op": "path.add", "value": value, "position": "append"}])
    assert str(e.value) == "Use a full folder path (starting with / or ~)."


@pytest.mark.parametrize("value", ["/opt/x", "~", "~/bin", "$HOME/bin", "$GOPATH/bin"])
def test_path_add_absolute_forms_accepted(value):
    ed(b"", [{"op": "path.add", "value": value, "position": "append"}])


# --- plugins.set ------------------------------------------------------------

def _ps(names):
    return [{"op": "plugins.set", "names": names}]


def test_plugins_set_single_line_in_place():
    data = b"export ZSH=x\nplugins=(git docker)\nsource $ZSH/oh-my-zsh.sh\n"
    r = ed(data, _ps(["git", "zsh-autosuggestions", "docker"]))
    assert r.data == b"export ZSH=x\nplugins=(git zsh-autosuggestions docker)\nsource $ZSH/oh-my-zsh.sh\n"


def test_plugins_set_multi_line_keeps_style_and_crlf():
    data = b"plugins=(\r\n    git\r\n    docker\r\n)\r\nsource $ZSH/oh-my-zsh.sh\r\n"
    r = ed(data, _ps(["docker", "sudo"]))
    assert r.data == b"plugins=(\r\n    docker\r\n    sudo\r\n)\r\nsource $ZSH/oh-my-zsh.sh\r\n"


def test_plugins_set_empty_list():
    r = ed(b"plugins=(git)\n", _ps([]))
    assert r.data == b"plugins=()\n"


def test_plugins_set_inserts_before_omz_source_when_missing():
    data = b'export ZSH="$HOME/.oh-my-zsh"\nsource "$ZSH/oh-my-zsh.sh"\nalias a=b\n'
    r = ed(data, _ps(["git"]))
    assert r.data == b'export ZSH="$HOME/.oh-my-zsh"\nplugins=(git)\nsource "$ZSH/oh-my-zsh.sh"\nalias a=b\n'
    assert parse(r.data).plugins.names == ["git"]


def test_plugins_set_without_omz_is_refused():
    with pytest.raises(ChangeError, match="oh-my-zsh"):
        ed(b"alias a=b\n", _ps(["git"]))


@pytest.mark.parametrize("names", [["git", "git"], ["bad name"], ["a;rm"], ["$(x)"], "git", [1]])
def test_plugins_set_rejects_bad_names(names):
    with pytest.raises(ChangeError):
        ed(b"plugins=(git)\n", [{"op": "plugins.set", "names": names}])


def test_plugins_set_last_assignment_is_edited():
    data = b"plugins=(a)\nplugins=(b)\n"
    r = ed(data, _ps(["c"]))
    assert r.data == b"plugins=(a)\nplugins=(c)\n"


def test_plugins_set_on_author_fixture_round_trips():
    data = (FIX / "author_sanitized.zsh").read_bytes()
    names = parse(data).plugins.names
    new = [n for n in names if n != "aws"] + ["zsh-autosuggestions"]
    r = ed(data, _ps(new))
    assert parse(r.data).plugins.names == new
    assert r.data.count(b"\n") == data.count(b"\n")


# --- startup art --------------------------------------------------------------

ART = b'[ -f "$HOME/.zsh-wizard/scripts/startup-art.zsh" ] && source "$HOME/.zsh-wizard/scripts/startup-art.zsh"'


def test_art_on_adds_line_to_wizard_block_once():
    r = ed(b"alias a=b\n", [{"op": "startup_art.on"}, {"op": "startup_art.on"}])
    assert r.data.count(ART) == 1
    assert r.data.endswith(ART + b"\n# <<< zsh-wizard <<<\n")
    p = parse(r.data)
    assert p.art_lines and all(ART.decode() not in o.text for o in p.other)


def test_art_on_is_noop_when_present_and_off_removes():
    data = b"alias a=b\n" + ART + b"\n"
    assert ed(data, [{"op": "startup_art.on"}]).data == data
    assert ed(data, [{"op": "startup_art.off"}]).data == b"alias a=b\n"


def test_art_on_replaces_existing_chafa_line_by_commenting():
    data = b"export ZSH=x\nchafa --duration=3 $HOME/art/t.gif\n"
    r = ed(data, [{"op": "startup_art.on", "replace": [1]}])
    assert b"# [zsh-wizard: replaced by startup art] chafa --duration=3 $HOME/art/t.gif\n" in r.data
    assert ART in r.data


@pytest.mark.parametrize("data,idx", [
    (b"alias a=b\n", 0),                       # not an art line
    (b"# chafa x.gif\n", 0),                    # already a comment
    (b"if true; then\n  chafa x.gif\nfi\n", 1),  # not top level
    (b"chafa x.gif\n", 5),                      # out of range
])
def test_art_replace_rejects_unsafe_lines(data, idx):
    with pytest.raises(ChangeError):
        ed(data, [{"op": "startup_art.on", "replace": [idx]}])


def test_art_on_then_off_in_same_batch():
    assert ed(b"alias a=b\n", [{"op": "startup_art.on"}, {"op": "startup_art.off"}]).data == b"alias a=b\n"
