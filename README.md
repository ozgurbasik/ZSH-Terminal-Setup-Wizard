<p align="center">
  <img src="docs/images/icon.svg" width="128" height="128" alt="ZSH Terminal Setup Wizard icon">
</p>

<h1 align="center">ZSH Terminal Setup Wizard</h1>

<p align="center">
  Set up and edit your zsh terminal from a friendly browser UI — safely, on your own machine.
</p>

<p align="center">
  <img alt="Platforms" src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows%20(WSL)-informational">
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Status" src="https://img.shields.io/badge/status-early%20development-orange">
</p>

---

Hand-editing `~/.zshrc` is a chore for experienced users and intimidating for
beginners. **ZSH Terminal Setup Wizard** reads your existing configuration,
shows it as clear, editable lists, and writes your changes back **in place** —
with a preview of every change, an automatic backup, and a syntax check before
anything is saved.

It runs as a small local web app: nothing is hosted, nothing leaves your
computer.

<p align="center">
  <img src="docs/images/screenshot-plugins-light.png" alt="The Plugins screen in light mode" width="430">
  <img src="docs/images/screenshot-path-dark.png" alt="The PATH screen in dark mode" width="430">
</p>
<p align="center">
  <img src="docs/images/screenshot-theme-light.png" alt="The prompt theme editor with a live preview" width="870">
</p>

## Features

**Available now**

- **Setup checklist** — the first screen. It shows what a nice terminal needs:
  zsh as your login shell, git, oh-my-zsh, oh-my-posh, a Nerd Font, chafa, the
  essential plugins, fzf, zoxide, bat, eza, nano and Claude Code. It detects
  what's already installed. Tick the rest and review every command before
  anything runs; your password is asked for only when sudo needs it, and it is
  never saved. The installs run with a live log, using Homebrew on macOS and
  apt on Debian/Ubuntu/WSL. Installers that need you at the keyboard (Homebrew
  itself, fonts on WSL) are shown as commands you can copy.
- **PATH editor** — list, add, remove and reorder PATH entries; flags folders that
  don't exist and shows the resulting search order. Entries from `.zprofile` /
  `.zshenv` are shown read-only.
- **Aliases and environment variables** — add, edit and remove, with warnings
  when an alias overrides a common command.
- **Secrets kept out of `.zshrc`** — API keys and tokens (`*_KEY`, `*_TOKEN`,
  `*_SECRET`, `*_TOKEN_*`, `*_SECRET_*`, `*PASSWORD*`) are stored in a private file (`chmod 600`) and are
  always masked in the UI.
- **Your config stays yours** — lines the wizard doesn't fully understand
  (conditionals, functions, blocks managed by tools like conda) are shown
  read-only and never touched. Understood lines are edited where they are.
- **Safe saving** — every save shows a before/after diff, creates a timestamped
  backup, writes atomically, and verifies the result with `zsh -n`. If the check
  fails, the previous file is restored automatically.
- **One-click restore** of any earlier backup.
- **Symlinked dotfiles supported** — edits go to the real file; your link stays
  intact.
- **Plugin marketplace** — turn oh-my-zsh plugins on and off and drag to reorder
  them; browse curated essentials, all built-in plugins and 1,000+ community
  plugins ranked by GitHub stars; read a "how it works" guide and the README for
  each; install community plugins with one confirmed `git clone`; create your
  own plugins in `~/.zsh-wizard/plugins/my`.
- **Startup art** — greet new terminals with a GIF, picture or text banner.
  Drag files in, paste a link, search Giphy, or make a banner from any text in
  27 fonts. Live preview, "when it plays" rules (not in editors or over SSH),
  and a "Get art" guide that links good GIF, pixel-art and ASCII-art sites and
  tells you which folder to save each kind in. An existing `chafa` line in your
  `.zshrc` can be imported and replaced.
- **Claude Code** — see whether it's installed, choose how it connects
  (Claude account, Anthropic API key, Amazon Bedrock, Google Vertex AI or
  Microsoft Foundry) and only that option's fields are shown. The variables go
  in your `.zshrc` through the usual review, with keys in the secrets file. Set
  the default model, the permission mode and a "don't read `.env` files" rule
  in `~/.claude/settings.json`: only those keys change, with a diff and a
  backup first.
- **Export `setup.sh`** — download one readable file that recreates your setup
  on another Mac or Debian/Ubuntu/WSL machine: programs, plugins, PATH,
  aliases, environment, prompt theme, startup art and Claude settings. It shows
  the differences first (`--dry-run`), adds to what's already there (or matches
  exactly with `--replace`), backs everything up, and checks the result with
  `zsh -n`. Secrets are never put in the file; it asks for them when it runs.
- **Setup packages** — move everything to another machine in one `.zwpkg`
  file: programs, plugins (your own too), PATH, aliases, environment, every
  prompt theme, the whole art library and Claude settings. Make one on the
  *Setup package* screen or with `./pack.sh`; open it on the other machine on
  the same screen (drop the file in) or with `./unpack.sh FILE` (`--dry-run`,
  `--yes`, `--replace`, `--no-install`, `--with-my-plugins`). You see every
  change and the exact `.zshrc` diff first. Secrets are never included, only
  their names, so you're asked for them. Your own plugins are shell code, so
  they're only added if you say so. Themes, art and own plugins that are links
  in your wizard folders are packed as the files they point to. PATH entries,
  variables and aliases that point at absolute paths missing on the other
  machine are added as comment lines to fix by hand (or left out, or added as
  they are: `--abs-paths comment|skip|add`), and `.zshrc` gets a short comment
  saying where your themes, art and plugins live. Packages from someone else are checked
  strictly before anything is read from them (no paths outside the package,
  no links, size limits, every setting validated).
- **Light and dark mode** — follows your system setting, with a switch in the
  sidebar; smooth, subtle animations that respect "reduce motion".
- **Prompt theme editor** — a visual editor for oh-my-posh themes. Start from
  your current theme, a bundled one, any of the themes that come with
  oh-my-posh, or an imported `.omp.json`. Click a segment in the live preview
  to change its colors, shape (arrow, rounded, text only), caps and text; drag
  segments to reorder them or move them between lines; add segments such as
  git, time, Python or battery; switch layout and prompt symbol. A second
  preview is drawn by oh-my-posh itself, so it matches your terminal. A JSON
  tab, undo/redo, and unknown fields are always kept. Save as a new theme or
  update yours (with a backup), then switch your prompt to it through the
  usual reviewed `.zshrc` change. It also checks for a Nerd Font.

See the [design document](docs/superpowers/specs/2026-12-05-zsh-setup-wizard-design.md)
for the full picture.

## Requirements

| | |
|---|---|
| **macOS** | Python 3.9+ (installed with the Command Line Tools: `xcode-select --install`) |
| **Linux** | Debian/Ubuntu with `python3` and `python3-venv` |
| **Windows** | WSL with a Linux distribution (e.g. Ubuntu) — the wizard configures zsh inside WSL |
| **Browser** | Any current Chrome, Firefox, Safari or Edge |

No Node.js, no build step, nothing installed globally — Python dependencies go
into a local `.venv` inside the project folder.

## Quick start

```bash
git clone <this-repository-url> zsh-wizard
cd zsh-wizard
./start.sh
```

On **Windows**, double-click **`start.bat`**. It checks for WSL (and offers to
install it), then starts the wizard inside WSL and opens your Windows browser.

The terminal prints an address like `http://127.0.0.1:8765/?token=…` and your
browser opens it. Keep the terminal open while you use the wizard; press
`Ctrl+C` to stop it.

> **Tip — try it on a copy first.** Point the wizard at a copy of your config to
> explore without touching the real one:
>
> ```bash
> mkdir -p /tmp/zw && cp ~/.zshrc /tmp/zw/.zshrc
> ZDOTDIR=/tmp/zw ./start.sh
> ```

## How it keeps your setup safe

- **Localhost only.** The server listens on `127.0.0.1` and requires a random
  per-session token, so other websites and other machines can't reach it.
- **Preview first.** Nothing is written until you review the exact diff and
  click *Save*. Installs work the same way: you see every command first, and
  only commands from the wizard's own catalog can run.
- **Backups.** Every save and restore creates a timestamped backup in
  `~/.zsh-wizard/backups/`.
- **Verified writes.** After writing, the file is checked with `zsh -n`; a
  failing check rolls the change back automatically.
- **Hands off what it doesn't understand.** Anything ambiguous is left exactly
  as you wrote it.
- **Stale-file protection.** If `.zshrc` changes in another editor while the
  wizard is open, saving is refused and the view reloads instead of overwriting
  your edit.

## Where things live

| Path | Contents |
|---|---|
| `~/.zshrc` | Your config. New items go inside a clearly marked `# >>> zsh-wizard >>>` block |
| `~/.zsh-wizard/config/secrets.zsh` | API keys and tokens (private, `chmod 600`) |
| `~/.zsh-wizard/backups/` | Timestamped backups |
| `~/.zsh-wizard/exports/` | Copies of the `setup.sh` files and `.zwpkg` packages you made (private) |
| `~/.zsh-wizard/` | Everything else the wizard manages (art, themes, plugins, cache) |

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The UI smoke tests render every screen in headless Chrome and are skipped
automatically when Chrome isn't installed.

```
wizard/
  zshrc/        .zshrc engine: scanner, parser, editor, masking, locate
  storage.py    backups, secrets file, safe save
  plugins/      plugin inventory, catalog, community list, install
  art/          startup art library, settings, text banners, Giphy
  server/       FastAPI app and JSON API
web/            browser UI (Vue 3, vendored — no build step)
assets/         config template, startup script, themes, plugin and art catalogs
tests/          pytest suite and .zshrc fixtures
```

## Contributing

Issues and pull requests are welcome. Please include tests for changes to the
`.zshrc` engine — the rule of thumb is that the wizard may decline to edit a
line it isn't sure about, but must never edit one it misunderstands.

## License

[MIT](LICENSE). Bundled theme `clean-detailed.omp.json` is from the
[oh-my-posh](https://github.com/JanDeDobbeleer/oh-my-posh) theme collection
(MIT) — see [assets/themes/CREDITS.md](assets/themes/CREDITS.md). The editor
shows icons with the Symbols Nerd Font from
[Nerd Fonts](https://github.com/ryanoasis/nerd-fonts) (MIT), bundled in
`web/fonts/` with its license.
