from wizard.zshrc.masking import mask_text, mask_value, masked_diff


def test_mask_value():
    assert mask_value("sk-ant-abcdef1234") == "••••1234"
    assert mask_value("short") == "••••"
    assert mask_value("12345678") == "••••5678"


def test_mask_text_basic():
    out = mask_text('export OPENAI_API_KEY="sk-zzzz9999"\nexport EDITOR=vim')
    assert "••••9999" in out and "EDITOR=vim" in out and "sk-zzzz" not in out
    assert 'OPENAI_API_KEY="••••9999"' in out


def test_mask_text_forms():
    out = mask_text("typeset -x GH_TOKEN='ghp_abcdefgh1234'; A_SECRET=bare12345678 X=1")
    assert "ghp_abc" not in out and "bare1234" not in out
    assert "GH_TOKEN='••••1234'" in out and "A_SECRET=••••5678" in out
    assert "X=1" in out


def test_mask_text_mid_line_multiple_and_diff_prefix():
    out = mask_text("+export A_KEY=aaaaaaaa1111 B_KEY=bbbbbbbb2222\n-DB_PASSWORD=hunter2hunter2")
    assert "aaaaaaaa" not in out and "bbbbbbbb" not in out and "hunter2h" not in out
    assert out.startswith("+export A_KEY=••••1111 B_KEY=••••2222")
    assert "-DB_PASSWORD=••••ter2" in out


def test_masked_diff():
    old = b'export EDITOR=vim\nexport API_KEY="oldsecret0001"\n'
    new = b'export EDITOR=vim\nexport API_KEY="newsecret0002"\n'
    d = masked_diff(old, new, ".zshrc")
    assert "--- a/.zshrc" in d and "+++ b/.zshrc" in d
    assert "oldsecret" not in d and "newsecret" not in d
    assert '-export API_KEY="••••0001"' in d and '+export API_KEY="••••0002"' in d


def test_masked_diff_identical_empty():
    assert masked_diff(b"a\n", b"a\n", "x") == ""


import pytest

_PROBES = [
    ('export A_KEY="ab\\"cdefgh1234"', "abcdefgh1234"),
    ("export A_KEY='abc'\\''defgh1234'", "defgh1234"),
    ('A_KEY="abc"defgh12345xyz', "defgh12345xyz"),
    ("A_KEY=$(pass show supersecretvalue1234)", "supersecretvalue"),
    ("export A_KEY=abc\\ defgh12345", "defgh12345"),
    ("export A_KEY=\\\nabcdefgh12345\nB=1", "abcdefgh12345"),
    ("# other\nexport A_KEY=\\\nabcdefgh12345", "abcdefgh12345"),
    ("A_KEY=(abcdefgh12345 zzzzzzzzzz)", "zzzzzzzzzz"),
    ("A_KEY=$'abcd\\'efgh12345'", "efgh12345"),
    ("export A_KEY+=abcdefgh12345", "abcdefgh12345"),
]


@pytest.mark.parametrize("src,secret", _PROBES)
def test_probe_no_leak(src, secret):
    out = mask_text(src)
    assert "••••" in out
    for k in range(len(secret) - 4):
        assert secret[k:k + 5] not in out, out
    if "\nB=1" in src:
        assert out.endswith("B=1")
