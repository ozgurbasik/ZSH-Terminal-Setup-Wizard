import re
from pathlib import Path

from fastapi.testclient import TestClient

from tests.test_api import make

WEB = Path(__file__).resolve().parent.parent / "web"


def test_static_main_js_served(tmp_path):
    c, _ = make(tmp_path)
    assert c.get("/static/js/main.js").status_code == 200
    assert c.get("/static/vendor/vue.esm-browser.prod.js").status_code == 200


def test_index_references_assets():
    html = (WEB / "index.html").read_text()
    assert "vendor/vue.esm-browser.prod.js" in html
    assert "js/main.js" in html
    assert 'id="app"' in html


def test_no_external_urls():
    pat = re.compile(r"https?://")
    for f in WEB.rglob("*"):
        if not f.is_file() or "vendor" in f.relative_to(WEB).parts:
            continue
        text = f.read_text(errors="replace")
        if f.name == "index.html":
            text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        # XML namespace declarations are identifiers, never fetched.
        text = re.sub(r'xmlns(:\w+)?="http://www\.w3\.org/[^"]*"', "", text)
        assert not pat.search(text), f


def test_review_dialog_lists_other_files():
    js = (WEB / "js" / "components" / "ReviewDialog.js").read_text()
    assert "r.other_files" in js
    # a batch with only secrets-file changes is not "No textual changes"
    assert '<span v-if="!lines.length && !otherFiles.length" class="muted">No textual changes.</span>' in js


def test_secrets_backups_have_no_restore_button():
    js = (WEB / "js" / "screens" / "BackupsScreen.js").read_text()
    assert "b.label === 'secrets'" in js and '<button v-else @click="confirm = b">Restore</button>' in js


def test_saved_toast_mentions_backup_only_when_one_was_made():
    js = (WEB / "js" / "components" / "ReviewDialog.js").read_text()
    assert 'const saved = r.backup_id ? "Saved. Backup created." : "Saved.";' in js
