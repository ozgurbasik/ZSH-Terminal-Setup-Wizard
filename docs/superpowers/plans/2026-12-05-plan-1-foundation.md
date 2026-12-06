# Plan 1 — Foundation: repo, launcher, server, `.zshrc` editor — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A user can clone the fresh repo, run `./start.sh` (or `start.bat` on Windows), and in the browser view their `.zshrc`, edit PATH entries, aliases and environment variables in place, see a masked before/after diff, save with backup + `zsh -n` verification, and restore backups.

**Architecture:** A Python package `wizard/` contains a pure, UI-independent `.zshrc` engine (`wizard/zshrc/`: scan → parse → edit → render, byte-exact round trip) that later plans and the `setup.sh` export reuse. A FastAPI app (`wizard/server/`) bound to 127.0.0.1 with a per-session token exposes it as JSON. A build-free Vue 3 frontend (`web/`, vendored ES module) renders screens.

**Tech Stack:** Python ≥ 3.9, FastAPI, uvicorn, pytest + httpx (dev), Vue 3 (vendored `vue.esm-browser.prod.js`, no Node), bash, Windows batch.

**Spec:** `docs/superpowers/specs/2026-12-05-zsh-setup-wizard-design.md` (§5, §7, §8.3, §8.5, §8.6, §8.10, §8.12, §9, §10)

**Roadmap (later plans, each written after the previous ships):** 2 Setup checklist & installers · 3 Plugin browser + own plugins · 4 Prompt themes + visual editor · 5 Startup art · 6 Claude section · 7 `setup.sh` export.

## Global Constraints

- Runtime needs only Python 3 (≥ 3.9). No Node, no build step; vendored JS is committed.
- Python deps install into `.venv/` in the repo, created by `start.sh`. Nothing global.
- Server binds `127.0.0.1` only; every `/api/*` request needs header `X-Wizard-Token` equal to the session token; requests whose `Host` isn't `127.0.0.1:<port>` or `localhost:<port>` are rejected (403).
- Tool root folder: `~/.zsh-wizard/` with the exact tree in spec §8.12.
- Wizard block markers, exactly: `# >>> zsh-wizard >>>` and `# <<< zsh-wizard <<<`.
- `.zshrc` is the only shell file edited. Understood lines are edited **in place**; only new items go into the wizard block; lines inside conditionals/functions/other tools' `# >>> x >>>` blocks are never edited.
- Parsing + rendering with no changes must reproduce the file **byte-for-byte**.
- Every save: masked diff shown → confirm → timestamped backup (perms `600`) → atomic write → `zsh -n` → auto-restore on failure.
- Secret-looking names (`*_KEY`, `*_TOKEN`, `*_SECRET`, `*PASSWORD*`, case-insensitive) have values masked (`••••` + last 4 chars, or `••••` if value < 8 chars) in **every** API response, diff, and error message. Secrets file: `~/.zsh-wizard/config/secrets.zsh`, perms `600`.
- Paths under the user's home are written as `$HOME/…`.
- No personal data (absolute `/Users/<name>` paths, usernames, the old Foundry URL) anywhere in the repo.

## Review Focus

1. **Ubuntu/WSL without `python3-venv`** (default on fresh Ubuntu): `start.sh` must say exactly what to install (`sudo apt install python3-venv`) and offer to run it, not dump a traceback. → Task 9 test `test_start_sh_reports_missing_venv`.
2. **Repo cloned on Windows with CRLF conversion**: `start.sh` with `\r` breaks inside WSL. → Task 1 `.gitattributes` + `test_shell_scripts_have_lf_endings`.
3. **`.zshrc` with CRLF endings, no trailing newline, or non-UTF-8 bytes**: must round-trip unchanged and edits must keep the file's newline style. → Task 3 `test_roundtrip_crlf_no_trailing_newline_latin1`, Task 5 `test_added_line_uses_file_newline_style`.
4. **`.zshrc` edited in another editor between preview and save**: save must refuse (409) and the UI must reload, never overwrite. → Task 7 `test_safe_save_rejects_stale_hash`, Task 8 `test_apply_stale_hash_409`.
5. **PATH entries with spaces, `~`, or `$HOME`** (e.g. a folder named `Graph Engine`): written quoted, existence check expands `~`/`$HOME`. → Task 4 `test_parse_path_quoted_with_space`, Task 5 `test_add_path_with_space_is_quoted`, Task 4 `test_path_exists_expands_home`.

---

## File Structure

```
.gitattributes .gitignore LICENSE README.md
requirements.txt              fastapi, uvicorn
requirements-dev.txt          -r requirements.txt, pytest, httpx
pyproject.toml                pytest config only (testpaths=tests)
start.sh  start.bat
assets/themes/clean-detailed.omp.json   (+ CREDITS.md)
assets/zshrc-template.zsh
wizard/__init__.py
wizard/__main__.py            launcher: port, token, browser
wizard/paths.py               ~/.zsh-wizard layout
wizard/zshrc/model.py         dataclasses
wizard/zshrc/scanner.py       line splitting, scope tracking
wizard/zshrc/parser.py        understood items
wizard/zshrc/editor.py        change ops → new text
wizard/zshrc/masking.py       secret masking + diff
wizard/zshrc/locate.py        ZDOTDIR, symlink
wizard/storage.py             backups, secrets file, safe save
wizard/server/app.py          FastAPI app, auth middleware
wizard/server/api.py          routes
web/index.html  web/css/app.css  web/vendor/vue.esm-browser.prod.js
web/js/main.js  web/js/api.js  web/js/components/ReviewDialog.js
web/js/screens/{PathScreen,AliasesScreen,EnvScreen,OtherScreen,BackupsScreen}.js
tests/fixtures/zshrc/*.zsh
tests/test_*.py
```

---

### Task 1: Fresh repo and skeleton

**Files:** Create everything at repo root listed above except `wizard/zshrc/*`, `wizard/server/*`, `web/js/*`; Create `tests/test_repo_hygiene.py`.

**Interfaces:** Produces: package `wizard` importable; `pytest` runs from repo root.

- [ ] **Step 1: Fresh repo (done by the controller before Task 1).** The user chose a new folder, `../zsh-wizard`, instead of rewriting the old one. It already contains `docs/`, `assets/themes/clean-detailed.omp.json`, `.claude/settings.json`, a `main` branch with one commit, and the working branch `plan-1-foundation`. The old folder is left untouched. Do not touch GitHub.

- [ ] **Step 2: Write `tests/test_repo_hygiene.py`**

```python
def test_gitattributes_forces_line_endings():
    text = (ROOT / ".gitattributes").read_text()
    assert "*.sh text eol=lf" in text
    assert "*.bat text eol=crlf" in text

def test_shell_scripts_have_lf_endings():
    for p in ROOT.rglob("*.sh"):
        if ".venv" in p.parts: continue
        assert b"\r" not in p.read_bytes(), p

def test_no_personal_data_in_repo():
    # 1) absolute home paths: regex /(Users|home)/<name>/ anywhere in the repo
    #    (docs/ included); only fake names u, user, user2 are allowed under tests/.
    # 2) banned tokens: the test keeps only sha256 digests of the banned
    #    lowercase tokens (username, private hostname fragment), tokenizes each
    #    line on [^a-z0-9-] and compares digests (also same-length windows inside
    #    longer tokens). Failures print file:line only, never the token.
    found = _personal_data_findings()
    assert not found, ", ".join(f"{f}:{n}" for f, n in found)
```

(`ROOT = Path(__file__).resolve().parents[1]`. No banned literal appears anywhere in the repo, this test included; the scan skips only `.git`, `.venv`, the git-ignored `.superpowers/`, caches, `web/vendor` and the test file itself.)

- [ ] **Step 3: Run, expect FAIL** — `python3 -m pytest tests/test_repo_hygiene.py -v` → FAIL (no `.gitattributes`).

- [ ] **Step 4: Create skeleton files.** `.gitattributes` with the two rules above plus `* text=auto`. `.gitignore`: `.venv/ __pycache__/ .pytest_cache/`. `LICENSE`: MIT, holder "ZSH Terminal Setup Wizard contributors". `assets/themes/CREDITS.md`: "clean-detailed.omp.json — from the oh-my-posh theme collection (https://github.com/JanDeDobbeleer/oh-my-posh), MIT License." — verify that theme exists upstream; if not, note the source as unknown and flag it to the user. `pyproject.toml` with `[tool.pytest.ini_options] testpaths=["tests"]`. `README.md`: one-paragraph description + "Run: `./start.sh` (macOS/Linux/WSL) or double-click `start.bat` (Windows)". `assets/zshrc-template.zsh`:

```zsh
# Created by ZSH Terminal Setup Wizard. Edit freely.
export ZSH="$HOME/.oh-my-zsh"
ZSH_THEME="robbyrussell"
plugins=(git)
[ -f "$ZSH/oh-my-zsh.sh" ] && source "$ZSH/oh-my-zsh.sh"
```

(The guard keeps the shell working before oh-my-zsh is installed.)

- [ ] **Step 5: Run, expect PASS.** Create `.venv` manually for dev: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`.

- [ ] **Step 6: Commit** — include the spec and this plan: `git add -A && git commit -m "chore: fresh repo skeleton, spec and plan 1"`.

---

### Task 2: Wizard folder layout

**Files:** Create `wizard/paths.py`, `tests/test_paths.py`.

**Interfaces:** Produces:
```python
@dataclass(frozen=True)
class WizardPaths:
    root: Path
    # properties: art_gifs, art_images, art_text, themes, plugins_my, plugins_community,
    # config, choices_file (config/choices.json), secrets_file (config/secrets.zsh),
    # scripts, exports, backups, cache
    @classmethod
    def default(cls) -> "WizardPaths"      # root = Path.home() / ".zsh-wizard"
    def ensure_tree(self) -> None           # mkdir -p all dirs; config/ and backups/ chmod 700
```

- [ ] **Step 1: Tests** — `test_ensure_tree_creates_spec_layout(tmp_path)`: after `WizardPaths(tmp_path/".zsh-wizard").ensure_tree()`, all of `art/gifs art/images art/text themes plugins/my plugins/community config scripts exports backups cache` exist; `stat(config).st_mode & 0o777 == 0o700`; calling twice doesn't raise.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS. **Step 5:** commit `feat: wizard folder layout`.

---

### Task 3: Scanner — lines, scopes, byte-exact round trip

**Files:** Create `wizard/zshrc/__init__.py`, `wizard/zshrc/model.py`, `wizard/zshrc/scanner.py`, `tests/test_scanner.py`, fixtures `tests/fixtures/zshrc/`: `omz_default.zsh` (oh-my-zsh's stock template, abbreviated: comments, `export ZSH`, `ZSH_THEME`, `plugins=(git)`, `source $ZSH/oh-my-zsh.sh`), `author_sanitized.zsh` (same shape as the author's old file — oh-my-posh eval, chafa line, multi-entry plugins line, conda block, `alias nano=…`, PATH appends incl. one with a space, `export CLAUDE_CODE_USE_FOUNDRY="1"` — with `$HOME` instead of personal paths and `https://example.invalid` instead of the gateway URL), `nested.zsh` (`if`/`fi` containing `export PATH`, a function `f() { alias x=y }`, `case`, a heredoc, a `\` continuation line, a multi-line `plugins=(` list), `with_wizard_block.zsh`.

**Interfaces:** Produces (in `model.py`):
```python
@dataclass
class Line:
    index: int
    text: str          # without line ending
    ending: str        # "\n", "\r\n", or "" (last line w/o newline)
    top_level: bool    # not inside if/for/while/case/function/heredoc/continuation/unbalanced quote
    foreign_block: Optional[str]   # name of enclosing "# >>> name >>>" block other than zsh-wizard
    in_wizard_block: bool

@dataclass
class ScannedFile:
    lines: List[Line]
    newline: str                   # dominant ending, default "\n"
    wizard_block: Optional[Tuple[int, int]]   # (marker_start_index, marker_end_index) inclusive
```
`scanner.py`: `scan(data: bytes) -> ScannedFile` and `render(lines: List[Line]) -> bytes`. Decode/encode with `utf-8` + `errors="surrogateescape"`.

- [ ] **Step 1: Tests**

```python
@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_roundtrip_is_byte_exact(name):
    data = (FIX / name).read_bytes()
    assert render(scan(data).lines) == data

def test_roundtrip_crlf_no_trailing_newline_latin1():
    data = b"alias a='1'\r\nexport X=\xe9\r\nalias b='2'"
    s = scan(data)
    assert render(s.lines) == data and s.newline == "\r\n" and s.lines[-1].ending == ""

def test_nested_lines_are_not_top_level():
    s = scan((FIX / "nested.zsh").read_bytes())
    # each fixture line that must be non-top-level carries a trailing "# nested" comment
    for l in s.lines:
        if l.text.rstrip().endswith("# nested"): assert not l.top_level, l.text

def test_conda_block_is_foreign():
    s = scan((FIX / "author_sanitized.zsh").read_bytes())
    setup = next(l for l in s.lines if l.text.startswith("__conda_setup="))
    assert setup.foreign_block == "conda initialize"
    assert all(l.foreign_block is None for l in s.lines if "alias nano" in l.text)

def test_wizard_block_detected():
    s = scan((FIX / "with_wizard_block.zsh").read_bytes())
    a, b = s.wizard_block
    assert s.lines[a].text == "# >>> zsh-wizard >>>" and s.lines[b].text == "# <<< zsh-wizard <<<"
    assert all(s.lines[i].in_wizard_block for i in range(a + 1, b))
```

- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement.** Scope tracking is a conservative line-based state machine, not a full zsh parser: track a depth counter incremented by lines starting (after whitespace) with `if `/`for `/`while `/`until `/`case `/`select ` or containing a function opener (`name() {`, `function name {`), decremented by `fi`/`done`/`esac`/`}` as first token; heredoc start `<<-?\s*['"]?(\w+)` → everything until the terminator line is non-top-level; a line ending in `\` makes the next line non-top-level; an odd number of unescaped `'` or `"` on a line makes following lines non-top-level until balanced. Foreign block: `^# >>> (.+?) >>>` to matching `^# <<< \1 <<<`. When unsure, mark non-top-level. **Rule: false "not understood" is fine; false "understood" is a bug.**
- [ ] **Step 4:** run → PASS. **Step 5:** commit `feat(zshrc): scanner with byte-exact round trip`.

---

### Task 4: Parser — understood items

**Files:** Create `wizard/zshrc/parser.py`, `tests/test_parser.py`. Modify `wizard/zshrc/model.py`.

**Interfaces:** Consumes `scan`, `Line`. Produces (add to `model.py`):
```python
Position = Literal["prepend", "append"]

@dataclass
class PluginList:  start: int; end: int; names: List[str]            # end inclusive; multi-line allowed
@dataclass
class ThemeSetting: index: int; name: str; commented: bool
@dataclass
class OmpInit:     index: int; config_path: str; commented: bool
@dataclass
class PathEntry:   id: str; index: int; slot: int; value: str; position: Position; in_wizard_block: bool
@dataclass
class Alias:       id: str; index: int; name: str; value: str; in_wizard_block: bool
@dataclass
class EnvVar:      id: str; index: int; name: str; value: str; is_secret: bool; in_wizard_block: bool
@dataclass
class OtherRegion: start: int; end: int; text: str                     # consecutive non-understood, non-blank, non-comment lines

@dataclass
class ParsedZshrc:
    scanned: ScannedFile
    plugins: Optional[PluginList]; theme: Optional[ThemeSetting]; omp: Optional[OmpInit]
    path_entries: List[PathEntry]; aliases: List[Alias]; env_vars: List[EnvVar]
    other: List[OtherRegion]
```
`parser.py`: `parse(data: bytes) -> ParsedZshrc`, `is_secret_name(name: str) -> bool`, `effective_path_order(entries: List[PathEntry]) -> List[str]` (ids; prepends in reverse file order, then the system `$PATH` placeholder omitted, then appends in file order), `path_exists(value: str, home: Path) -> bool` (expands leading `~`, `$HOME`, `${HOME}`).

IDs: `path:{index}:{slot}`, `alias:{index}`, `env:{index}` — valid only for the file version they were parsed from (the API pairs them with `base_hash`).

Understood forms — **top-level lines only, not in a foreign block** (wizard-block lines count):
- `plugins=(…)` possibly spanning lines until `)`.
- `ZSH_THEME="x"` / `'x'` / `x`; `# ZSH_THEME=…` → `commented=True` only if no uncommented one exists.
- `eval "$(oh-my-posh init zsh --config <path>)"` or `--config=<path>`, path optionally quoted; commented variant likewise.
- `export PATH=…` or `PATH=…` whose value, after removing surrounding quotes, splits on `:` into entries plus exactly one `$PATH`/`${PATH}`; entries before it are `prepend`, after it `append`. Anything else (two `$PATH`s, command substitution) → other.
- `alias name='v'` / `"v"` / bare word — one alias per line, no options (`-g`, `-s` → other).
- `export NAME=value` (NAME ≠ PATH), value single/double-quoted or bare without spaces; values containing `$(` or backticks → other.

- [ ] **Step 1: Tests** (inline strings unless noted)

```python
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
    assert [(e.value, e.position, e.slot) for e in p.path_entries] == [("$HOME/a","prepend",0), ("$HOME/b","prepend",1)]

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
```

- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS. **Step 5:** commit `feat(zshrc): parse understood items`.

---

### Task 5: Editor — change operations

**Files:** Create `wizard/zshrc/editor.py`, `tests/test_editor.py`.

**Interfaces:** Consumes `ParsedZshrc`, `render`. Produces:
```python
class ChangeError(ValueError): ...       # message is user-facing

def apply_changes(parsed: ParsedZshrc, changes: List[dict], home: Path) -> EditResult

@dataclass
class EditResult:
    data: bytes                     # new .zshrc bytes
    secrets: Dict[str, Optional[str]]   # NAME -> value to write to secrets file, None = delete
    warnings: List[str]
```
Change ops (JSON from the UI, validated here):
| op | fields | behaviour |
|---|---|---|
| `path.add` | `value`, `position` | new line in wizard block: `export PATH="<v>:$PATH"` or `export PATH="$PATH:<v>"` |
| `path.remove` | `id` | remove that entry from its line; if the line has no entries left, delete the line |
| `path.move` | `id`, `direction` (`up`/`down`) | swap value with the adjacent entry in file order (within a line: swap slots; across lines: swap values in place) |
| `alias.set` | `name`, `value` | edit existing top-level alias line in place (last one wins), else add to wizard block |
| `alias.remove` | `name` | delete understood alias line(s) with that name |
| `env.set` | `name`, `value` | existing understood line → edit in place; else if `is_secret_name` → `secrets[name]=value` and ensure source line; else add `export` to wizard block |
| `env.remove` | `name` | delete understood line; if secret in secrets file → `secrets[name]=None` |
| `env.move_to_secrets` | `name` | delete the line from `.zshrc`, `secrets[name]=<its value>`, ensure source line |

Rules:
- Wizard block created at end of file on first need (preceded by one blank line), with the file's newline style.
- Source line (exact): `[ -f "$HOME/.zsh-wizard/config/secrets.zsh" ] && source "$HOME/.zsh-wizard/config/secrets.zsh"` — first line in the wizard block.
- Value quoting: PATH/env values in double quotes, escaping `\`, `"` and backtick; `$` left as is. Alias values in single quotes, `'` → `'\''`. A value starting with the absolute home path is rewritten to `$HOME/…`.
- Validation (`ChangeError`): alias name `^[A-Za-z_][A-Za-z0-9_.-]*$`; env name `^[A-Za-z_][A-Za-z0-9_]*$` and not `PATH`; path values must not contain `:` or newlines; unknown `id` → error "This item changed — reload".
- Warning when an alias name is in `{"ls","cd","rm","cp","mv","cat","git","sudo","grep","find","ssh","python","python3","pip","echo","test","which"}`: `"alias '<name>' overrides the '<name>' command"`.

- [ ] **Step 1: Tests**

```python
def test_no_changes_is_identity(): assert ed(FIXTURE_BYTES, []).data == FIXTURE_BYTES   # every fixture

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
```
(`ed(data, changes, home=Path("/home/u"))` = `apply_changes(parse(data), changes, home)`.)

- [ ] **Step 2:** run → FAIL. **Step 3:** implement (apply ops to a list of `Line`s; re-parse between ops so ids from the original parse are mapped by `index` before any line deletion — process deletions last, in descending index order). **Step 4:** run → PASS. **Step 5:** commit `feat(zshrc): in-place editor with wizard block and secrets`.

---

### Task 6: Masking and diff

**Files:** Create `wizard/zshrc/masking.py`, `tests/test_masking.py`.

**Interfaces:** Produces `mask_value(v: str) -> str`, `mask_text(text: str) -> str` (masks the value in any `NAME=value` / `export NAME=value` / `NAME="value"` occurrence where `is_secret_name(NAME)`), `masked_diff(old: bytes, new: bytes, label: str) -> str` (unified diff, 3 lines context, both sides passed through `mask_text`).

- [ ] **Step 1: Tests** — `mask_value("sk-ant-abcdef1234") == "••••1234"`; `mask_value("short") == "••••"`; `mask_text('export OPENAI_API_KEY="sk-zzzz9999"\nexport EDITOR=vim')` contains `••••9999` and `EDITOR=vim` and not `sk-zzzz`; `masked_diff` of a change to a secret line contains no raw value on either `-` or `+` side.
- [ ] **Steps 2–5:** FAIL → implement → PASS → commit `feat(zshrc): secret masking and diff`.

---

### Task 7: Locate, backups, secrets file, safe save

**Files:** Create `wizard/zshrc/locate.py`, `wizard/storage.py`, `tests/test_storage.py`.

**Interfaces:** Produces:
```python
# locate.py
@dataclass
class ZshrcLocation: path: Path; real_path: Path; is_symlink: bool; exists: bool
def locate_zshrc(env: Mapping[str, str], home: Path, zsh_probe: Callable[[], Optional[str]]) -> ZshrcLocation
#   ZDOTDIR from env; else from zsh_probe() (default probe runs `zsh -c 'printf %s "$ZDOTDIR"'`, 3 s timeout,
#   None if zsh missing); else home. path = dir/".zshrc"; real_path = os.path.realpath(path).
def default_zsh_probe() -> Optional[str]
def read_zshrc(loc: ZshrcLocation, template: Path) -> bytes      # file bytes, or template bytes if missing
def login_files(loc: ZshrcLocation) -> List[Path]                  # existing .zshenv, .zprofile, .zlogin in the same dir

# storage.py
def file_hash(data: bytes) -> str                                  # sha256 hex
def create_backup(paths: WizardPaths, src: Path, label: str) -> Path   # backups/<YYYYmmdd-HHMMSS-ffffff>-<label>, perms 600
def list_backups(paths: WizardPaths) -> List[BackupInfo]           # newest first; BackupInfo(id: str, label: str, created: datetime)
def restore_backup(paths: WizardPaths, backup_id: str, target: Path) -> Path   # backs up current target first, returns that new backup
def read_secret_names(paths: WizardPaths) -> List[str]
def write_secrets(paths: WizardPaths, updates: Dict[str, Optional[str]]) -> None  # merge; perms 600; atomic
class StaleFileError(Exception): ...
class VerifyError(Exception): stderr: str                          # stderr already masked
@dataclass
class SaveResult: backup_id: Optional[str]; verified: bool; warning: Optional[str]
def default_zsh_check(path: Path) -> Tuple[bool, str]             # runs `zsh -n path`; raises FileNotFoundError if zsh missing
def safe_save(loc: ZshrcLocation, new_data: bytes, expected_hash: str, paths: WizardPaths,
              zsh_check: Callable[[Path], Tuple[bool, str]]) -> SaveResult
```
`safe_save` order: read current bytes (empty if missing) → hash ≠ expected → `StaleFileError` → backup if exists → write temp file in `real_path.parent`, copy mode of original (or `0o644` new), `os.replace` onto `real_path` (symlink preserved) → `zsh_check(real_path)`; default check runs `zsh -n`; if zsh missing return `verified=False, warning="zsh not installed — syntax not checked"` → on failure restore backup bytes (or delete if file was new) and raise `VerifyError`.

- [ ] **Step 1: Tests**

```python
def test_locate_prefers_env_zdotdir(tmp_path): ...       # env {"ZDOTDIR": str(tmp_path/"z")} → path == tmp_path/"z"/".zshrc"
def test_locate_uses_probe_when_env_missing(tmp_path): ...
def test_symlink_target_written_and_link_kept(tmp_path):
    real = tmp_path/"dotfiles"/"zshrc"; real.parent.mkdir(); real.write_bytes(b"a\n")
    link = tmp_path/".zshrc"; link.symlink_to(real)
    loc = locate_zshrc({}, tmp_path, lambda: None)
    safe_save(loc, b"b\n", file_hash(b"a\n"), wp, ok_check)
    assert link.is_symlink() and real.read_bytes() == b"b\n"
def test_safe_save_rejects_stale_hash(tmp_path):
    ... with pytest.raises(StaleFileError): safe_save(loc, b"x", file_hash(b"other"), wp, ok_check)
    assert target unchanged
def test_verify_failure_restores(tmp_path):
    bad = lambda p: (False, "syntax error near ')'")
    with pytest.raises(VerifyError): safe_save(loc, b"if\n", h, wp, bad)
    assert target.read_bytes() == original
def test_backup_perms_and_restore(tmp_path): ...          # perms 600; restore writes old bytes and returns a new backup of the replaced file
def test_secrets_file_merge_and_perms(tmp_path):
    write_secrets(wp, {"A_KEY": "1"}); write_secrets(wp, {"B_TOKEN": "2"}); write_secrets(wp, {"A_KEY": None})
    assert read_secret_names(wp) == ["B_TOKEN"] and oct(wp.secrets_file.stat().st_mode & 0o777) == "0o600"
def test_missing_zshrc_reads_template(tmp_path): ...
```

- [ ] **Steps 2–5:** FAIL → implement → PASS → commit `feat: locate, backups, secrets file, safe save`.

---

### Task 8: Server and API

**Files:** Create `wizard/server/__init__.py`, `wizard/server/app.py`, `wizard/server/api.py`, `tests/test_api.py`.

**Interfaces:** Consumes Tasks 2–7. Produces:
```python
def create_app(token: str, port: int, paths: WizardPaths, home: Path, env: Mapping[str,str],
               repo_root: Path, zsh_check=default_zsh_check, zsh_probe=default_zsh_probe) -> FastAPI
```
- Middleware: `Host` header must be `127.0.0.1:{port}` or `localhost:{port}` (403 otherwise, all routes). `/api/*` requires `X-Wizard-Token` (compare with `secrets.compare_digest`; 401 otherwise). `/` serves `web/index.html`; `/static` serves `web/`.
- `GET /api/state` → `{"zshrc": {"path", "real_path", "is_symlink", "exists"}, "base_hash", "path_entries": [{"id","value","position","exists","in_wizard_block"}], "effective_order": [ids], "aliases": [{"id","name","value","in_wizard_block"}], "env_vars": [{"id","name","value","is_secret","location": "zshrc"|"secrets"}], "other": [{"start","end","text"}], "plugins": [names]|null, "theme": {...}|null, "omp": {...}|null, "login_path_entries": [{"file","value","position","exists"}]}`. `login_path_entries` come from `parse()` of each `login_files()` file (path entries only, read-only, never edited) — spec §8.3. Secret values → `mask_value`; secrets-file entries listed with value `"••••"`; `other[].text` through `mask_text`.
- `POST /api/preview` body `{"base_hash", "changes"}` → `{"diff", "warnings"}`; 409 `{"detail":"stale"}` if hash differs; 422 `{"detail": <ChangeError message>}`.
- `POST /api/apply` same body → applies `EditResult`: secrets written first, then `safe_save` → `{"backup_id","verified","warning","state"}`; 409 on `StaleFileError`; 422 `{"detail":"zsh syntax check failed — nothing was changed", "stderr": ...}` on `VerifyError`.
- `GET /api/backups` → `[{"id","label","created"}]`; `POST /api/backups/{id}/restore` → `{"state"}` (404 unknown id; reject ids containing `/` or `..`).
- `POST /api/path/check` `{"value"}` → `{"exists"}`.
- `ensure_tree()` on startup.

- [ ] **Step 1: Tests** (TestClient with `base_url=f"http://127.0.0.1:{PORT}"`, tmp home, fake check/probe)

```python
def test_api_requires_token(): assert client.get("/api/state").status_code == 401
def test_bad_host_rejected(): assert client.get("/", headers={"host": "evil.com"}).status_code == 403
def test_index_served_without_token(): assert "<div id=\"app\">" in client.get("/").text
def test_state_masks_secrets():   # .zshrc has export ANTHROPIC_API_KEY="sk-abcdefgh9999"
    body = client.get("/api/state", headers=H).text
    assert "sk-abcdefgh" not in body and "••••9999" in body
def test_preview_then_apply_round_trip():
    s = get_state(); r = post("/api/preview", {"base_hash": s["base_hash"], "changes": [ADD_ALIAS]})
    assert "+alias gs='git status'" in r.json()["diff"]
    a = post("/api/apply", {...same...}).json()
    assert a["backup_id"] and any(x["name"] == "gs" for x in a["state"]["aliases"])
def test_login_file_paths_are_read_only():   # .zprofile has export PATH="$HOME/zp:$PATH"
    s = get_state(); assert s["login_path_entries"][0]["file"].endswith(".zprofile")
    assert all(e["value"] != "$HOME/zp" for e in s["path_entries"])
def test_apply_stale_hash_409(): ...   # write file between state and apply → 409, file has external content
def test_apply_verify_failure_422_keeps_file(): ...
def test_restore_rejects_path_traversal(): assert post("/api/backups/..%2Fx/restore").status_code in (404, 422)
```

- [ ] **Steps 2–5:** FAIL → implement → PASS → commit `feat(server): local API with token and host checks`.

---

### Task 9: Launcher — `python -m wizard`, `start.sh`, `start.bat`

**Files:** Create `wizard/__main__.py`, `start.sh`, `start.bat`, `tests/test_launcher.py`, `tests/test_start_sh.py`.

**Interfaces:** Produces `pick_port(preferred: int = 8765) -> int` (preferred if free on 127.0.0.1 else OS-assigned), `is_wsl(proc_version: str) -> bool` (`"microsoft"` in lowercased text), `browser_command(url: str, wsl: bool) -> Optional[List[str]]` (WSL → `["cmd.exe", "/c", "start", "", url]`; else None = use `webbrowser.open`). `main()` generates `secrets.token_urlsafe(24)`, builds the app, prints `Open: http://127.0.0.1:<port>/?token=<t>` and opens the browser once uvicorn has started; Ctrl-C exits cleanly.

`start.sh` (bash, `set -euo pipefail`, `cd "$(dirname "$0")"`):
1. No `python3` → print per-OS install hint (macOS: `xcode-select --install`; Debian/Ubuntu/WSL: `sudo apt install python3 python3-venv`) and exit 1.
2. Python < 3.9 → message, exit 1.
3. `.venv` missing → `python3 -m venv .venv`; on failure print exactly `Python's venv module is missing. Install it with: sudo apt install python3-venv` and ask `Run it now? [y/N]`; on `y` run it and retry once; otherwise exit 1.
4. `pip install -q -r requirements.txt` when `requirements.txt` is newer than `.venv/.installed` (then touch the marker).
5. `exec .venv/bin/python -m wizard "$@"`.

`start.bat`: `wsl.exe --status` fails or `wsl.exe -l -q` lists nothing → explain WSL is required, ask `Install WSL now? (needs admin, then a restart) [y/N]`; on `y` run `powershell -Command "Start-Process wsl -ArgumentList '--install' -Verb RunAs"`, tell the user to restart and run `start.bat` again, exit. Otherwise `wsl.exe --cd "%~dp0" -- bash ./start.sh`.

- [ ] **Step 1: Tests**

```python
def test_is_wsl(): assert is_wsl("Linux version 5.15.90.1-microsoft-standard-WSL2") and not is_wsl("Linux version 6.1 Debian")
def test_browser_command_wsl(): assert browser_command("http://x", True)[:2] == ["cmd.exe", "/c"]
def test_pick_port_falls_back_when_busy(): ...   # bind 8765 in the test, assert pick_port() != 8765

def test_start_sh_reports_missing_venv(tmp_path):
    # fake python3 on PATH: prints 3.10 for version check, exits 1 for "-m venv"
    # copy start.sh + requirements.txt into tmp repo; run `bash start.sh` with stdin "n\n"
    assert proc.returncode == 1 and "sudo apt install python3-venv" in proc.stdout + proc.stderr
def test_start_sh_reports_missing_python(tmp_path): ...  # PATH without python3 → hint text, exit 1
```

- [ ] **Steps 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Manual check** — `./start.sh` on this Mac: browser opens, page loads (blank app is fine at this point), `curl -s http://127.0.0.1:<port>/api/state` → 401.
- [ ] **Step 6:** commit `feat: launcher scripts for macOS, Linux, WSL and Windows`.

---

### Task 10: Web UI — PATH, aliases, env, other config, backups

**Files:** Create `web/index.html`, `web/css/app.css`, `web/vendor/vue.esm-browser.prod.js` (Vue 3.5.x, downloaded from the official npm/unpkg dist, version noted in a comment at the top of `index.html`), `web/js/main.js`, `web/js/api.js`, `web/js/components/ReviewDialog.js`, `web/js/screens/PathScreen.js`, `AliasesScreen.js`, `EnvScreen.js`, `OtherScreen.js`, `BackupsScreen.js`.

**Interfaces:** Consumes the Task 8 API. `api.js` exports `getState()`, `preview(changes)`, `apply(changes)`, `listBackups()`, `restoreBackup(id)`, `checkPath(value)`; reads `token` from `location.search` on first load, stores it in `sessionStorage`, removes it from the URL with `history.replaceState`, and sends it as `X-Wizard-Token`. On 409 every call shows "Your .zshrc changed outside the wizard — reloaded" and refetches state, discarding pending changes.

Behaviour:
- Layout: left sidebar (PATH · Aliases · Environment · Other config · Backups), header showing the `.zshrc` path and, if symlinked, "edits go to <real_path>". Sidebar entries for later plans are not shown yet.
- Edits are queued as change ops (Task 5 table) in a pending list; the screens show pending state inline. A sticky bar shows "N pending changes — Review & save".
- **PATH:** entries in file order with prepend/append badge, "missing folder" warning when `exists` false, up/down buttons (`path.move`), remove, add form (text + prepend/append; calls `checkPath` and warns but allows a missing folder). Read-only "Resulting order" list from `effective_order`. A read-only "Set in login files" group lists `login_path_entries` with their file name.
- **Aliases / Environment:** table with inline edit, remove, add row; secret values shown masked with a "Replace" action only; "Move to secrets file" button for secret vars with `location == "zshrc"`; preview warnings shown under the row.
- **Other config:** `other` regions as read-only monospace blocks, heading "Left as is — the wizard doesn't change these lines".
- **ReviewDialog:** calls `preview`, shows the diff with +/- coloring and warnings, buttons "Save" (→ `apply`) and "Cancel". After save: toast "Saved. Backup created." or the zsh error text; pending list cleared and state reloaded.
- **Backups:** list newest first with "Restore" (confirm dialog) → reload state.

- [ ] **Step 1: Test** — `tests/test_web_static.py`: `GET /static/js/main.js` 200; `index.html` references `vendor/vue.esm-browser.prod.js` and `js/main.js`; no `http://` or `https://` URLs in `web/` outside the version comment (the UI must work offline).
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS.
- [ ] **Step 5: Manual verification (use the `run` skill).** With a throwaway `ZDOTDIR` pointing at a copy of `tests/fixtures/zshrc/author_sanitized.zsh`: (a) PATH shows the `Graph Engine` entry with a missing-folder warning; (b) add alias `gs` → review shows a single `+` line inside a new wizard block → save → backup appears; (c) edit the file in another editor, then save from the UI → "changed outside" reload; (d) the conda block appears under Other config; (e) restore the first backup → file is byte-identical to the fixture (`cmp`).
- [ ] **Step 6:** commit `feat(web): PATH, aliases, env, other config and backups screens`.

---

## Definition of done for Plan 1

`python3 -m pytest` passes; `./start.sh` on macOS and inside WSL Ubuntu opens a working UI; the manual checks in Task 10 Step 5 pass; no secret value appears in any network response (check in the browser devtools Network tab with a test key).
