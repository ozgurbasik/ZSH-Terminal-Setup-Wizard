# Plan 4: Startup art and the "Get art" guide

**Goal:** Users can:
- pick a GIF, picture or text banner to greet them in new terminals, and preview it
- choose when it plays
- add art by drag-and-drop, by link, from Giphy, or with the built-in banner maker
- reuse an existing `chafa …` line from their .zshrc
- use a guide to good art sites, with the folder to save each kind of art in

**Spec:** §8.8 and §8.13 (Startup art).

## Tasks
- [x] **Startup script** (`assets/startup-art.zsh`, copied to `~/.zsh-wizard/scripts/`). It reads `config/art.zsh` and applies the "when it plays" rules:
  - interactive shells only
  - skipped over SSH and in VS Code, JetBrains, Emacs and Vim terminals
  - "first terminal after boot" mode, keyed on the boot id or boot time
  - random pick from the folder
  - `chafa` with size and duration for GIFs and images, `cat` for text
- [x] **Settings** in `config/art.json`, rendered to `config/art.zsh` with single-quote escaping. The chosen file must exist in the matching art folder.
- [x] **One `.zshrc` line in the wizard block**, via `startup_art.on` / `startup_art.off`.
  - The parser treats it as understood, so it never appears under "Other config".
  - `startup_art.on {replace}` comments out existing top-level art lines (`chafa`, `imgcat`, `neofetch`, `figlet`, …) instead of deleting them.
- [x] **Library.**
  - Lists the three folders.
  - Serves files only by exact name; symlinks are refused.
  - Uploads are sorted by real file content (GIF, PNG, JPG, WebP, UTF-8 text) and get safe, unique names. Limit: 20 MB.
- [x] **Adding art:**
  - from a link, including Giphy page links
  - by importing the file referenced by an existing `chafa` line
  - by deleting files, which is refused for the current art
- [x] **Text banners** with pyfiglet: 27 curated fonts and 256-color gradients. Shown via an ANSI-to-HTML preview.
- [x] **Giphy search.**
  - Uses the user's own key, stored in the secrets file (mode 600).
  - Results are limited to Giphy media hosts.
  - Errors never echo the key.
  - Shows "Powered by GIPHY" attribution.
- [x] **Terminal compatibility note**, based on `TERM_PROGRAM`/kitty/Windows Terminal and whether `chafa` is installed.
- [x] **UI.**
  - My art: type switch, thumbnails, drop zone, link box, Giphy and banner drawers, live terminal preview, auto-saved settings, "Show startup art" toggle through Review & save.
  - The library refreshes every 4 s, so saved files appear automatically.
  - "Get art" guide with Copy path and curated sites (from `assets/catalog/art-sites.json`).

## Verified by hand
- In a real pseudo-terminal, the installed script ran `chafa` on the GIF and printed about 725 KB of animation frames.
- With `TERM_PROGRAM=vscode`, it correctly showed nothing.
