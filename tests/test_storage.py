import os
import subprocess
from pathlib import Path

import pytest

from wizard.paths import WizardPaths
from wizard.storage import (
    StaleFileError,
    VerifyError,
    create_backup,
    default_zsh_check,
    file_hash,
    list_backups,
    read_secret_names,
    restore_backup,
    safe_save,
    write_secrets,
)
from wizard.zshrc.locate import locate_zshrc, login_files, read_zshrc, default_zsh_probe

TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "zshrc-template.zsh"


def ok_check(p):
    return True, ""


def make_wp(tmp_path):
    wp = WizardPaths(tmp_path / ".zsh-wizard")
    wp.ensure_tree()
    return wp


def test_locate_prefers_env_zdotdir(tmp_path):
    loc = locate_zshrc({"ZDOTDIR": str(tmp_path / "z")}, tmp_path, lambda: "/nope")
    assert loc.path == tmp_path / "z" / ".zshrc"
    assert not loc.exists


def test_locate_empty_env_uses_probe(tmp_path):
    loc = locate_zshrc({"ZDOTDIR": ""}, tmp_path, lambda: str(tmp_path / "p"))
    assert loc.path == tmp_path / "p" / ".zshrc"


def test_locate_uses_probe_when_env_missing(tmp_path):
    loc = locate_zshrc({}, tmp_path, lambda: str(tmp_path / "p"))
    assert loc.path == tmp_path / "p" / ".zshrc"
    loc = locate_zshrc({}, tmp_path, lambda: None)
    assert loc.path == tmp_path / ".zshrc"


def test_locate_expands_tilde(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    loc = locate_zshrc({"ZDOTDIR": "~/zd"}, tmp_path, lambda: None)
    assert loc.path == tmp_path / "zd" / ".zshrc"


def test_default_probe_returns_optional_str():
    r = default_zsh_probe()
    assert r is None or isinstance(r, str)


def test_login_files(tmp_path):
    (tmp_path / ".zshenv").write_text("x")
    (tmp_path / ".zlogin").write_text("x")
    loc = locate_zshrc({}, tmp_path, lambda: None)
    assert [p.name for p in login_files(loc)] == [".zshenv", ".zlogin"]


def test_missing_zshrc_reads_template(tmp_path):
    loc = locate_zshrc({}, tmp_path, lambda: None)
    assert read_zshrc(loc, TEMPLATE) == TEMPLATE.read_bytes()


def test_symlink_target_written_and_link_kept(tmp_path):
    wp = make_wp(tmp_path)
    real = tmp_path / "dotfiles" / "zshrc"
    real.parent.mkdir()
    real.write_bytes(b"a\n")
    link = tmp_path / ".zshrc"
    link.symlink_to(real)
    loc = locate_zshrc({}, tmp_path, lambda: None)
    assert loc.is_symlink
    safe_save(loc, b"b\n", file_hash(b"a\n"), wp, ok_check)
    assert link.is_symlink() and real.read_bytes() == b"b\n"


def test_safe_save_rejects_stale_hash(tmp_path):
    wp = make_wp(tmp_path)
    (tmp_path / ".zshrc").write_bytes(b"orig\n")
    loc = locate_zshrc({}, tmp_path, lambda: None)
    with pytest.raises(StaleFileError):
        safe_save(loc, b"x", file_hash(b"other"), wp, ok_check)
    assert (tmp_path / ".zshrc").read_bytes() == b"orig\n"


def test_verify_failure_restores_and_masks(tmp_path):
    wp = make_wp(tmp_path)
    t = tmp_path / ".zshrc"
    t.write_bytes(b"orig\n")
    loc = locate_zshrc({}, tmp_path, lambda: None)
    bad = lambda p: (False, 'line 1: export OPENAI_API_KEY="sk-abcdefghijklmnop1234"')
    with pytest.raises(VerifyError) as ei:
        safe_save(loc, b"if\n", file_hash(b"orig\n"), wp, bad)
    assert t.read_bytes() == b"orig\n"
    assert "sk-abcdefghijklmnop1234" not in ei.value.stderr


def test_new_file_success_and_failure(tmp_path):
    wp = make_wp(tmp_path)
    loc = locate_zshrc({}, tmp_path, lambda: None)
    with pytest.raises(VerifyError):
        safe_save(loc, b"if\n", file_hash(b""), wp, lambda p: (False, "bad"))
    assert not (tmp_path / ".zshrc").exists()
    r = safe_save(loc, b"ok\n", file_hash(b""), wp, ok_check)
    assert r.backup_id is None and r.verified
    assert oct((tmp_path / ".zshrc").stat().st_mode & 0o777) == "0o644"


def test_existing_file_mode_kept_and_backup_made(tmp_path):
    wp = make_wp(tmp_path)
    t = tmp_path / ".zshrc"
    t.write_bytes(b"a\n")
    t.chmod(0o600)
    loc = locate_zshrc({}, tmp_path, lambda: None)
    r = safe_save(loc, b"b\n", file_hash(b"a\n"), wp, ok_check)
    assert oct(t.stat().st_mode & 0o777) == "0o600"
    assert r.backup_id and (wp.backups / r.backup_id).read_bytes() == b"a\n"


def test_zsh_missing_warns(tmp_path):
    wp = make_wp(tmp_path)
    loc = locate_zshrc({}, tmp_path, lambda: None)

    def missing(p):
        raise FileNotFoundError("zsh")

    r = safe_save(loc, b"b\n", file_hash(b""), wp, missing)
    assert r.verified is False
    assert r.warning == "zsh not installed — syntax not checked"
    assert (tmp_path / ".zshrc").read_bytes() == b"b\n"


def test_backup_perms_and_restore(tmp_path):
    wp = make_wp(tmp_path)
    t = tmp_path / ".zshrc"
    t.write_bytes(b"old\n")
    b = create_backup(wp, t, "manual")
    assert oct(b.stat().st_mode & 0o777) == "0o600"
    t.write_bytes(b"new\n")
    nb = restore_backup(wp, b.name, t)
    assert t.read_bytes() == b"old\n"
    assert nb.read_bytes() == b"new\n" and nb != b
    ids = [i.id for i in list_backups(wp)]
    assert b.name in ids and nb.name in ids
    assert ids == sorted(ids, reverse=True)


def test_backup_label_sanitized(tmp_path):
    wp = make_wp(tmp_path)
    t = tmp_path / "f"
    t.write_bytes(b"x")
    b = create_backup(wp, t, "../evil label")
    assert b.parent == wp.backups
    assert "/" not in b.name


@pytest.mark.parametrize("bad", ["../x", "a/b", "a\\b", "..", "nonexistent"])
def test_restore_rejects_bad_ids(tmp_path, bad):
    wp = make_wp(tmp_path)
    t = tmp_path / "f"
    t.write_bytes(b"x")
    with pytest.raises((ValueError, FileNotFoundError)):
        restore_backup(wp, bad, t)
    assert t.read_bytes() == b"x"


def test_secrets_file_merge_and_perms(tmp_path):
    wp = make_wp(tmp_path)
    assert read_secret_names(wp) == []
    write_secrets(wp, {"A_KEY": "1"})
    write_secrets(wp, {"B_TOKEN": "2"})
    write_secrets(wp, {"A_KEY": None})
    assert read_secret_names(wp) == ["B_TOKEN"]
    assert oct(wp.secrets_file.stat().st_mode & 0o777) == "0o600"
    assert wp.secrets_file.read_text().startswith("# Managed by ZSH Terminal Setup Wizard")


def test_secrets_values_literal_in_zsh(tmp_path):
    wp = make_wp(tmp_path)
    val = 'a"b$c`d\\e $(x)'
    write_secrets(wp, {"Z_KEY": val, "Y_KEY": "2"})
    assert read_secret_names(wp) == ["Z_KEY", "Y_KEY"]
    write_secrets(wp, {"Y_KEY": "3"})
    assert read_secret_names(wp) == ["Z_KEY", "Y_KEY"]
    try:
        out = subprocess.run(
            ["zsh", "-c", f'source "{wp.secrets_file}"; printf %s "$Z_KEY"'],
            capture_output=True, text=True,
        ).stdout
    except FileNotFoundError:
        pytest.skip("no zsh")
    assert out == val


def test_default_zsh_check(tmp_path):
    f = tmp_path / "z"
    f.write_text("echo hi\n")
    try:
        ok, _ = default_zsh_check(f)
    except FileNotFoundError:
        pytest.skip("no zsh")
    assert ok
    f.write_text("if\n")
    ok, err = default_zsh_check(f)
    assert not ok and err


@pytest.mark.parametrize("bad", ["X=1; echo PWNED #", "1A", "A B", "", "A\n"])
def test_secret_bad_name_rejected_whole_batch(tmp_path, bad):
    wp = make_wp(tmp_path)
    with pytest.raises(ValueError):
        write_secrets(wp, {"GOOD": "1", bad: "v"})
    assert read_secret_names(wp) == []


@pytest.mark.parametrize("bad", ["a\nb", "a\rb", "a b", "a\x00b", "a\x0bb", "a\x85b"])
def test_secret_bad_value_rejected(tmp_path, bad):
    wp = make_wp(tmp_path)
    write_secrets(wp, {"KEEP": "1"})
    with pytest.raises(ValueError):
        write_secrets(wp, {"C": bad})
    assert read_secret_names(wp) == ["KEEP"]


def test_restore_onto_missing_target(tmp_path):
    wp = make_wp(tmp_path)
    src = tmp_path / "s"
    src.write_bytes(b"old\n")
    b = create_backup(wp, src, "m")
    t = tmp_path / "newdir" / ".zshrc"
    assert restore_backup(wp, b.name, t) is None
    assert t.read_bytes() == b"old\n"
    assert oct(t.stat().st_mode & 0o777) == "0o644"


def test_restore_onto_dangling_symlink(tmp_path):
    wp = make_wp(tmp_path)
    src = tmp_path / "s"
    src.write_bytes(b"old\n")
    b = create_backup(wp, src, "m")
    real = tmp_path / "dot" / "zshrc"
    link = tmp_path / ".zshrc"
    link.symlink_to(real)
    assert restore_backup(wp, b.name, link) is None
    assert link.is_symlink() and real.read_bytes() == b"old\n"


def _fake_zsh(tmp_path, monkeypatch, body):
    d = tmp_path / "fakebin"
    d.mkdir()
    z = d / "zsh"
    z.write_bytes(b"#!/bin/sh\n" + body)
    z.chmod(0o755)
    monkeypatch.setenv("PATH", str(d) + os.pathsep + os.environ.get("PATH", ""))


def test_default_zsh_check_tolerates_non_utf8_stderr(tmp_path, monkeypatch):
    _fake_zsh(tmp_path, monkeypatch, b"printf 'z:1: parse error near `\\351'\"'\"'\\n' >&2\nexit 1\n")
    f = tmp_path / "z"
    f.write_bytes(b"x=\xe9(\n")
    ok, err = default_zsh_check(f)
    assert not ok and "parse error" in err and "�" in err


def test_default_zsh_check_timeout_rolls_back(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="zsh", timeout=10)

    monkeypatch.setattr(subprocess, "run", boom)
    wp = make_wp(tmp_path)
    t = tmp_path / ".zshrc"
    t.write_bytes(b"orig\n")
    loc = locate_zshrc({}, tmp_path, lambda: None)
    with pytest.raises(VerifyError) as ei:
        safe_save(loc, b"new\n", file_hash(b"orig\n"), wp, default_zsh_check)
    assert ei.value.stderr == "zsh syntax check timed out"
    assert t.read_bytes() == b"orig\n"


def test_custom_check_timeout_rolls_back(tmp_path):
    def slow(p):
        raise subprocess.TimeoutExpired(cmd="zsh", timeout=10)

    wp = make_wp(tmp_path)
    loc = locate_zshrc({}, tmp_path, lambda: None)
    with pytest.raises(VerifyError) as ei:
        safe_save(loc, b"new\n", file_hash(b""), wp, slow)
    assert ei.value.stderr == "zsh syntax check timed out"
    assert not (tmp_path / ".zshrc").exists()


def test_write_secrets_keeps_unrecognised_lines_in_place(tmp_path):
    wp = make_wp(tmp_path)
    original = (
        "# Managed by ZSH Terminal Setup Wizard. Do not share this file.\n"
        "# my own note\n"
        'export A_KEY="1"\n'
        "export HAND_TOKEN='single quoted'\n"
        'export B_KEY="2"\n'
        "alias x='y'\n"
        'export C_KEY="3"\n'
    )
    wp.secrets_file.write_text(original)
    write_secrets(wp, {"A_KEY": "one", "B_KEY": None, "D_KEY": "4"})
    assert wp.secrets_file.read_text() == (
        "# Managed by ZSH Terminal Setup Wizard. Do not share this file.\n"
        "# my own note\n"
        'export A_KEY="one"\n'
        "export HAND_TOKEN='single quoted'\n"
        "alias x='y'\n"
        'export C_KEY="3"\n'
        'export D_KEY="4"\n'
    )
    assert oct(wp.secrets_file.stat().st_mode & 0o777) == "0o600"


def test_write_secrets_keeps_odd_lines_and_bytes(tmp_path):
    wp = make_wp(tmp_path)
    raw = b'# caf\xe9\nexport A="x"; echo "y"\nexport A="old"\nno newline at end'
    wp.secrets_file.write_bytes(raw)
    write_secrets(wp, {"A": "new"})
    assert wp.secrets_file.read_bytes() == (
        b'# caf\xe9\nexport A="x"; echo "y"\nexport A="new"\nno newline at end\n'
    )


def test_write_secrets_duplicate_managed_lines_collapse(tmp_path):
    wp = make_wp(tmp_path)
    wp.secrets_file.write_text('export A_KEY="1"\n# keep\nexport A_KEY="2"\n')
    write_secrets(wp, {"A_KEY": "3"})
    assert wp.secrets_file.read_text() == 'export A_KEY="3"\n# keep\n'


def test_restore_rejects_case_variant_of_secrets_backup(tmp_path):
    # On a case-insensitive filesystem "-SECRETS" opens the "-secrets" file but
    # would slip past the secrets-only guard. Only exact names are accepted.
    wp = make_wp(tmp_path)
    s = tmp_path / "secrets.zsh"
    s.write_bytes(b'export K="v"\n')
    b = create_backup(wp, s, "secrets")
    t = tmp_path / ".zshrc"
    t.write_bytes(b"keep\n")
    variant = b.name[: -len("secrets")] + "SECRETS"
    with pytest.raises((ValueError, FileNotFoundError)):
        restore_backup(wp, variant, t)
    assert t.read_bytes() == b"keep\n"
