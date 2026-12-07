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

### Get started
- **Setup checklist.** This is the first screen. It shows what a good terminal
  needs and detects what's already installed:
  - zsh as your login shell, git, oh-my-zsh and oh-my-posh;
  - a Nerd Font and chafa;
  - the essential plugins;
  - fzf, zoxide, bat, eza, nano and Claude Code.

  Tick what's missing and review every command before anything runs. Installs
  use Homebrew on macOS and apt on Debian/Ubuntu/WSL, with a live log. Your
  password is asked for only when sudo needs it, and it is never saved.
- **Claude Code.**
  - Choose how it connects: Claude account, Anthropic API key, Amazon Bedrock,
    Google Vertex AI or Microsoft Foundry. Only that option's fields are shown.
  - Set the default model, the permission mode and a "don't read `.env` files"
    rule in `~/.claude/settings.json`. Only those keys change, and you see a
    diff and get a backup first.

### Look & feel
- **Plugin marketplace.**
  - Turn oh-my-zsh plugins on and off, and drag them to reorder.
  - Browse curated essentials, all built-in plugins, and 1,000+ community
    plugins ranked by GitHub stars, with a README for each.
  - Install community plugins with one confirmed `git clone`.
  - Write your own plugins in `~/.zsh-wizard/plugins/my`.
- **Startup art.** Greet new terminals with a GIF, picture or text banner.
  - Drag files in, paste a link, search Giphy, or make a banner from any text
    in 27 fonts.
  - Live preview, and "when it plays" rules (for example, not in editors or
    over SSH).
- **Prompt theme editor.** A visual editor for oh-my-posh themes.
  - Click a segment in the live preview to change its colors, shape and text.
  - Drag segments to reorder them, and add segments such as git, time or
    Python.
  - A second preview is drawn by oh-my-posh itself, so it matches your
    terminal.
  - Undo/redo and a JSON tab. Save as a new theme or update your own.

### Shell config
- **PATH:** add, remove and reorder entries. Folders that don't exist are
  flagged, and you see the resulting search order. Entries from `.zprofile` /
  `.zshenv` are shown read-only.
- **Aliases and environment variables:** add, edit and remove. You get a
  warning when an alias overrides a common command.
- **Secrets kept out of `.zshrc`.** API keys and tokens are stored in a private
  file (`chmod 600`) and are always masked in the UI. This covers names like
  `*_KEY`, `*_TOKEN`, `*_SECRET`, `*_TOKEN_*`, `*_SECRET_*` and `*PASSWORD*`.
- **Backups:** one-click restore of any earlier version.
- **Your config stays yours.**
  - Lines the wizard doesn't fully understand (conditionals, functions, blocks
    managed by tools like conda) are shown read-only and never touched.
  - Understood lines are edited where they are.
  - Symlinked dotfiles work: the real file is edited and your link stays
    intact.

### Share
- **Setup package (`.zwpkg`).** Moves your whole setup to another machine in
  one file:
  - programs and plugins, including your own;
  - PATH, aliases and environment variables;
  - every prompt theme and the whole art library;
  - Claude settings.

  Open it in the app or with `./unpack.sh`. You see every change first.
- **Export `setup.sh`.** One readable bash script that recreates your setup on
  a machine that doesn't have the wizard.

Light and dark mode follows your system setting, with a switch in the sidebar.
Animations respect "reduce motion".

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

## How to use it

### The basics

- **Navigation.** The sidebar groups the screens: *Get started*, *Look & feel*,
  *Shell config* and *Share*.
- **Saving.** Changes to `.zshrc` (plugins, PATH, aliases, variables, theme,
  startup art) are not saved straight away. They collect in a bar at the
  bottom of the window.
- **Review & save.** Click **Review & save** to see the exact before/after
  diff, then **Save**. The wizard then:
  1. backs up your `.zshrc`;
  2. writes the new version;
  3. checks it with `zsh -n`, and puts the old version back if the check fails.
- **Seeing the result.** Open a new terminal window to see your changes.

### Set up a new machine (Setup screen)

1. Open **Setup**. Everything already installed is ticked off.
2. Tick what you want, or click **Select all missing**. Picking something also
   picks anything it needs.
3. Click **Review & install** to see every command that will run. Enter your
   password if sudo needs it.
4. Watch the live log. When it finishes, turn on the plugins you just
   installed with one click.

Some installers need you at the keyboard, such as Homebrew itself or fonts on
WSL. These are shown as commands to copy into a terminal.

### Plugins

- **Essentials / Built-in / Community:** browse plugins and read their README.
  Click **Get** to install a community plugin (one `git clone`, shown first).
- **Installed:** turn plugins on or off and drag them into order. Then
  **Review & save**.
- **My plugins:** **Create plugin** makes a folder in
  `~/.zsh-wizard/plugins/my` for your own shell code. **Link** makes it
  available to oh-my-zsh.

### Startup art

1. Pick a kind: **GIF**, **Image** or **Text art**.
2. Add art in one of three ways:
   - drop files onto *My art*;
   - paste a link or search Giphy;
   - type text to make a banner.

   **Get art** lists good sites and says which folder to save each kind in.
3. Choose the art and when it plays, then **Review & save**.

GIFs and pictures need `chafa`, which the Setup screen installs.

### Prompt theme

1. Start from your current theme, a bundled one, an oh-my-posh theme, or an
   imported `.omp.json`.
2. Edit the theme:
   - click a segment in the preview to edit it;
   - drag segments to reorder them;
   - **Add** new segments;
   - switch the layout (one line, two lines, left + right).
3. Click **Save theme…** to save it as a new theme or update yours. Then switch
   your prompt to it and **Review & save**.

Icons need a Nerd Font. The screen tells you if one is missing.

### PATH, aliases, environment

- **PATH:** add a folder (at the start or the end), remove one, or use ↑ / ↓ to
  change the search order. *Resulting order* shows what zsh will actually search.
- **Aliases** and **Environment:** add or edit names and values.
- **Secret values:** variables whose names look secret (API keys, tokens,
  passwords) go to the private secrets file instead of `.zshrc`.
- **Other config:** shows the lines the wizard leaves alone, so you know
  they're there.

### Claude Code

1. Under **How do you connect to Claude?**, pick a method and fill in its
   fields. Then **Switch to …** / **Update connection** and **Review & save**.
   Keys go to the secrets file.
2. Under **Common settings**, choose the model and permission mode, then
   **Save settings.json**. A diff is shown, and a backup is made first.

### Undo a change (Backups)

Every save makes a backup. Open **Backups**, pick a version and **Restore** it.
The restore itself is backed up too, so you can always go back.

### Move your setup to another machine

There are two ways. Both show the differences first, add to what's already
there instead of replacing it, never include secrets (they're asked for), and
back everything up.

| | **Setup package** (`.zwpkg`) | **`setup.sh`** |
|---|---|---|
| Contains | Everything: all themes, the whole art library, all your own plugins | Your current theme, startup art and linked plugins |
| Open it with | The wizard (app or `./unpack.sh`) | Just bash: no wizard needed on the other machine |
| Best for | Moving to your own new machine, or sharing a full setup | A quick one-file setup for a fresh machine |

#### With a setup package

**On this machine:** open **Setup package** and click **Download package
(.zwpkg)**, or run:

```bash
./pack.sh                      # writes zsh-setup-<date>.zwpkg in this folder
./pack.sh -o ~/my-setup.zwpkg  # or choose the file name
```

**On the other machine:** get the wizard (clone this repository). Then do one
of the following.

**In the app:** run `./start.sh`, open **Setup package**, and drop the file in.
The screen shows:
- what's in the package, and the programs that aren't installed (with a button
  to install them on the Setup screen; do this first);
- every `.zshrc` change, and the exact diff;
- a **Replace instead of merge** switch, which also removes plugins, PATH
  entries and aliases that aren't in the package;
- **Not found on this machine:** entries that point at absolute paths missing
  here. You choose to add them as comment lines to fix by hand (the default),
  leave them out, or add them as they are;
- a box to also add the package's own plugins. This is off by default: they're
  shell code, so only tick it if you trust whoever made the package;
- boxes for any secrets. Leave a box empty to skip that secret.

Click **Apply** and you get a report of what was done.

**From the command line:**

```bash
./unpack.sh ~/my-setup.zwpkg --dry-run   # show what would change; changes nothing
./unpack.sh ~/my-setup.zwpkg             # install missing programs, ask, then apply
```

| Option | What it does |
|---|---|
| `--dry-run` | Show the changes only |
| `--yes`, `-y` | Don't ask for confirmation (secrets are still asked for if there's a terminal) |
| `--replace` | Make plugins, PATH entries and aliases match the package exactly |
| `--no-install` | Only change config files; install no programs |
| `--with-my-plugins` | Add the package's own plugins without asking |
| `--abs-paths comment\|skip\|add` | What to do with absolute paths missing on this machine (default `comment`) |

`./unpack.sh` needs only the system `python3`; it doesn't need `./start.sh` to
have been run.

**What ends up where:**
- Themes, art and your plugins are copied into `~/.zsh-wizard/`. Art files you
  already have with the same name are kept.
- The wizard's block in `.zshrc` gets a short comment listing where your
  themes, art, plugins, scripts and secrets live.

**Opening packages from other people is safe to try.** A package is checked
before anything is read from it:
- only the expected files are allowed (no paths outside the package, no links);
- sizes are limited, and every setting is validated;
- no script from the package is ever run.

#### With setup.sh

Open **Export setup.sh** and click **Download setup.sh**. Copy it to the other
machine (macOS or Debian/Ubuntu/WSL), then:

```bash
bash setup.sh --dry-run   # see what it would change
bash setup.sh             # apply (asks first; asks for any secrets)
```

It takes the same `--yes`, `--replace`, `--no-install` and
`--abs-paths=comment|skip|add` options. It's plain, commented bash, so you can
read exactly what it does.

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
- **Packages and setup.sh follow the same rules.** They preview first, back up,
  check with `zsh -n`, and never contain secrets.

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

The tests come in three kinds:

| Kind | Files | What they check |
|---|---|---|
| Unit | `test_parser.py`, `test_editor.py`, `test_export_units.py`, `test_core_units.py`, … | Single functions and edge cases: parsing, editing, package checks, the apply engine, the CLI's prompts |
| Integration | `test_api.py`, `test_package.py`, `test_journeys.py`, … | Whole tasks through the API on temporary home folders. Examples: set up machine A, pack, unpack on machine B, compare; an import while `.zshrc` is edited elsewhere; rollback when `zsh -n` fails; `setup.sh` and a package give the same `.zshrc` |
| User | `test_user_flows.py`, `test_ui_smoke.py` | A person clicking through the real UI in headless Chrome: add an alias and save, restore a backup, install from the checklist, connect Claude, import a package, drop a hostile file |

The user tests drive Chrome with the standard library only (`tests/browser.py`,
over `--remote-debugging-pipe`), and are skipped when Chrome isn't installed.
Every test uses a temporary home folder. Nothing is ever installed: the Setup
screen gets a fake installer that only records the commands.

```
wizard/
  zshrc/        .zshrc engine: scanner, parser, editor, masking, locate
  storage.py    backups, secrets file, safe save
  plugins/      plugin inventory, catalog, community list, install
  art/          startup art library, settings, text banners, Giphy
  setup/        setup checklist: platform detection, install plans, runner
  claude/       Claude Code connection and settings.json
  export/       setup.sh export, .zwpkg packages, shared apply engine, pack/unpack CLI
  server/       FastAPI app and JSON API
web/            browser UI (Vue 3, vendored — no build step)
pack.sh         make a .zwpkg of this machine's setup
unpack.sh       apply a .zwpkg to this machine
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
