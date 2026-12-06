# Plan 5: Visual prompt theme editor (oh-my-posh): Implementation Plan

**Goal:** The Prompt theme screen becomes a visual editor for oh-my-posh themes,
following the approved mockup (`docs/superpowers/mockups/prompt-theme-editor.html`).
The user can start from their current theme, a bundled theme, a theme that came
with oh-my-posh, or an imported `.omp.json`. They can change it visually or as
JSON, see it exactly as oh-my-posh draws it, save it, and make it their prompt
through the usual reviewed `.zshrc` change.

**Spec:** §8.7.1 (editor) and §8.13 (layout, build order).

## Global constraints

- **The theme JSON is the source of truth.** The editor changes fields in place,
  so unknown fields in imported themes are never dropped.
- **No program runs from a previewed theme.** Segments of type `command` are
  replaced with a placeholder before oh-my-posh renders the preview. Rendering
  happens in a sandbox home (`~/.zsh-wizard/cache/theme-preview`) holding a
  sample git project, with a minimal environment.
- **`.zshrc` changes only through the editor engine:** a new op
  (`theme.omp_set`) that is reviewed, backed up and verified like every other
  op.
- **No external URLs in `web/`:** install commands and the docs link come from
  the API. The bundled icon font is local.

## Tasks

### Task 1: `.zshrc` op `theme.omp_set`
- [x] Rewrite the existing oh-my-posh init line in place, uncommenting it if it
  was commented out. Otherwise add the line to the wizard block.
- [x] Paths:
  - `$HOME`/`~` paths are written bare.
  - Paths with spaces are single-quoted.
  - Quotes, backticks, backslashes, other variables and non-`.json` files are
    refused.
- [x] An active `ZSH_THEME="…"` becomes `ZSH_THEME=""` unless
  `disable_zsh_theme: false` is passed.
- [x] Read-back verification of the new path and of the cleared theme.

### Task 2: Theme library (`wizard/theme/`)
- [x] `library.py`:
  - theme ids (`active`, `bundled:`, `mine:`, `official:`)
  - the official themes folder, found via `POSH_THEMES_PATH`, the oh-my-posh
    binary location, or the install script folders
  - listing, plus a resolve step that only accepts names from a real directory
    listing
- [x] Theme handling in `library.py`:
  - check the shape (blocks and segment types, size and count limits)
  - load
  - slug names
  - save with a backup in `themes/.backups`
- [x] `render.py`: `oh-my-posh print primary|right|transient` with the zsh
  escapes stripped (`%{ %}`, `%%`), a 10 s timeout and temp-file cleanup.
- [x] `fonts.py`: Nerd Font detection in macOS, Linux and WSL font folders.
- [x] Three original bundled themes (Sunset powerline, Rounded pills, Minimal)
  plus credits.
- [x] Segment catalog `assets/catalog/omp-segments.json`, with 24 types. Each
  has a default segment, placeholders and sample values.

### Task 3: API
- [x] `GET /api/theme`:
  - oh-my-posh installed and version, plus active theme info (source, writable)
  - `ZSH_THEME`, theme lists and folders
  - Nerd Fonts, segment catalog and install hints
- [x] `GET /api/theme/load?id=`, `POST /api/theme/render`,
  `POST /api/theme/save` (`target: mine | active`, `overwrite`), and
  `POST /api/theme/delete` (own themes only, never the active one).
- [x] `/api/preview` warns when oh-my-posh isn't installed or the theme file is
  missing.
- [x] Overwriting the active file is allowed only for a regular, writable
  `.json` file that is neither bundled nor official.

### Task 4: Editor UI
- [x] `omp.js` quick preview:
  - a Go-template approximation with sample values: `if`, `else`, `with`,
    `range`, comparisons, `and`/`or`/`not`, math and pipes
  - colors: palette refs, named colors, `parent*` and `transparent`
  - inline `<fg,bg>` tags; powerline, diamond and plain drawing
- [x] Layout transforms (one line, two lines, left + right) and prompt-symbol
  detection and replacement (decorations like `╰─` are kept).
- [x] Gallery strip (current, yours, bundled) plus a drawer listing the themes
  that came with oh-my-posh, with search and paged lazy previews.
- [x] Live preview: click a segment to select it, and new segments slide in.
  An exact preview from oh-my-posh sits under it. It is debounced, and it
  shrinks the width it asks for when the browser draws glyphs wider than
  oh-my-posh counted them.
- [x] Segments panel:
  - drag and drop within and between lines, with a drop zone for empty blocks
  - move, duplicate and remove buttons
  - Add-segment chips, plus "All segment types" grouped with descriptions
- [x] Selected-segment panel:
  - shape and colors: swatches, palette, custom picker, hex, and special
    values per kind
  - caps and arrow glyph pickers
  - template with placeholder insert
  - typed property editor
- [x] Theme-wide panel: layout, prompt symbol, short old prompts (transient),
  Nerd Font check with install command.
- [x] JSON tab (applied when valid), undo/redo (⌘Z / ⇧⌘Z, typing grouped),
  Import, Export.
- [x] Save dialog: update the file (backup) or save as a new theme, then
  "Use it as my prompt", which queues `theme.omp_set` for Review & save.
- [x] Bundled Symbols Nerd Font Mono (woff2, MIT license file next to it),
  limited by `unicode-range` to icon code points.

### Task 5: Tests and docs
- [x] `tests/test_theme.py`:
  - the op
  - library rules
  - safe render (fake runner, and the real oh-my-posh when installed: the
    command segment never runs)
  - API flows
- [x] `tests/test_omp_js.py`: the approximation, layouts and symbol, run under
  node when it is installed.
- [x] Smoke test for the editor screen. CDP walkthrough on a demo home:
  - select, recolor, shape, add, drag, layout, undo, symbol
  - JSON tab, the official theme drawer
  - save, then Review & save into `.zshrc`
  - checked in light and dark modes
- [x] README features and credits.

## Definition of done
- The full test suite passes, including headless Chrome.
- The editor is checked in light and dark modes against a demo home, never the
  real `~/.zshrc`.
