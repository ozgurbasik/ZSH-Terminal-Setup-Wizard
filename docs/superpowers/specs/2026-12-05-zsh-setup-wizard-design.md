# ZSH Terminal Setup Wizard — Design

Date: 2026-12-05
Status: Draft, awaiting approval

## 1. Intent

A free, public, open-source tool that anyone can `git clone` and run to set up
or change their zsh terminal through a friendly user interface, without
hand-editing `.zshrc`.

It serves two kinds of people equally:

- **Starting from zero:** someone on a fresh Mac, Linux machine, or Windows PC
  who wants a nice terminal but doesn't know what zsh, oh-my-zsh, plugins or
  PATH are. The tool installs what they pick and configures it.
- **Already set up:** someone with an existing, possibly hand-written `.zshrc`
  who wants to view and change plugins, PATH, aliases, prompt theme, startup
  art and Claude Code settings from one place.

Why: it's a public tool. Shell setup is a chore that beginners find scary and
experienced users find tedious. The author's own setup (oh-my-zsh, oh-my-posh
theme, `chafa` startup GIF, Claude Code via Azure Foundry) is the inspiration
and becomes one example preset.

## 2. Goals

1. Works on **macOS, Linux, and Windows (through WSL)** from a plain `git clone`
   with one start command.
2. Detects what is installed and installs what the user selects, always asking
   first and showing the exact commands.
3. Reads an existing `.zshrc` and lets the user edit what it safely understands,
   never damaging what it doesn't.
4. Covers: setup checklist, plugins, PATH, aliases and environment variables,
   prompt theme (with a visual oh-my-posh theme editor), startup art, and
   Claude Code.
5. Every change is reversible: backup before every save, before/after view, and
   one-click restore.
6. Exports the user's whole setup as a portable `setup.sh` that recreates it on
   another machine.

## 3. Non-goals (v1)

- PowerShell, bash, or fish configuration. zsh only. The code is structured so a
  PowerShell backend could be added later (see §6.2).
- Linux package managers other than apt (dnf, pacman, zypper). The catalog
  format allows adding them later.
- zsh frameworks other than oh-my-zsh (prezto, zinit, antigen, zplug), and
  plugins loaded with plain `source` lines.
- Presets or ready-made bundles. Users pick every item themselves.
- A pixel-art drawing editor.
- A native desktop app (Electron or Tauri) or a hosted website.
- Syncing configs between machines or accounts.

## 4. Anti-goals: failures even if everything "works"

- Losing, corrupting, or silently rewriting any part of the user's existing
  config.
- Running any install or system command the user didn't see and approve.
- Writing API keys into `.zshrc` or showing them in the UI after they are saved.
- Making every new terminal noticeably slower, for example a startup GIF that
  blocks every tab or editor terminal for 3 seconds by default.
- Anything from the author's personal machine (paths, usernames, the Foundry
  gateway URL) hardcoded into the tool.

## 5. Constraints

- **Starting must not require Node or a build step.** The only runtime needed is
  Python 3, which ships with Ubuntu and WSL and installs on first use on macOS
  via the Command Line Tools prompt. If the frontend uses a build tool, the
  built files are committed to the repo.
- **Python dependencies** install into a local virtual environment created by
  the start script. Nothing is installed globally for the tool itself.
- **Security:** the server listens only on `127.0.0.1` and requires a random
  per-session token, passed in the URL that the start script opens. This stops
  other websites open in the user's browser from calling the API, which can run
  installs.
- **Package managers:** Homebrew on macOS (offered as an install if missing) and
  apt on Debian, Ubuntu and WSL. Commands needing `sudo` are run in a way where
  the user enters their password in the terminal running the server, or in a
  password prompt in the UI. The builder picks which, but the password must
  never be stored.

## 6. Approaches

### 6.1 Interface: considered and chosen

| Approach | Trade-off | Decision |
|---|---|---|
| **Local web app**: Python server on the user's machine plus a browser UI | Rich, beginner-friendly UI (galleries, diffs, drag-reorder) and accurate terminal previews via an in-page terminal widget. Two parts to build. | **Chosen** |
| Terminal UI (Python Textual) | Fits the theme, works over SSH. Clumsy for gallery browsing, file picking and diffs, and intimidating to beginners. | Rejected |
| Desktop app (Electron or Tauri) | Polished, but needs separate builds per OS, and on Windows it would run outside WSL while the config lives inside it. | Rejected |

### 6.2 Windows: considered and chosen

| Approach | Decision |
|---|---|
| **zsh only. Windows users get zsh inside WSL.** | **Chosen** |
| zsh plus PowerShell profiles | Rejected for v1. Every feature would be built twice. Keep "where config is written" behind a backend interface so this can be added later. |

## 7. How it runs

```
git clone <repo> && cd <repo>
./start.sh          # macOS / Linux / inside WSL
start.bat           # Windows (double-click)
```

- `start.sh` checks for Python 3, creates or updates `.venv`, starts the server
  on a free local port, and opens the browser at
  `http://127.0.0.1:<port>/?token=<random>`. If it is running inside WSL, it
  opens the Windows browser.
- `start.bat` checks whether WSL and a Linux distribution are installed. If not,
  it explains and offers to run `wsl --install`, which needs admin rights and
  usually a reboot, then asks the user to run it again. Once WSL is ready, it
  runs `start.sh` inside WSL from the repo path (or a copy of the repo inside
  the WSL home if the path isn't reachable) and the Windows browser opens.
- **Windows-specific step:** fonts and terminal appearance are rendered by the
  Windows terminal, not by WSL. The Nerd Font install on Windows must install
  the font on the Windows side and tell the user how to select it in Windows
  Terminal (or set it automatically if feasible).

## 8. Features

### 8.1 Setup checklist (first screen)

- Detects OS (macOS, Debian/Ubuntu, WSL), package manager, and each catalog item:
  installed, missing, or outdated if cheap to detect.
- **Core group:** zsh, set zsh as the default shell, oh-my-zsh.
- **Optional group** (from the catalog): oh-my-posh, Nerd Font, `chafa`, plugins
  (zsh-syntax-highlighting, zsh-autosuggestions, zsh-completions, fzf,
  autojump or zoxide, …), handy tools (bat, eza, nano with syntax colors), and
  Claude Code.
- Each item shows a one-line, beginner-friendly description.
- The user ticks items, then sees a confirmation listing every command to be
  run, then installs. Live output is streamed to the UI.
- One failed item doesn't stop the others. The summary shows what succeeded and
  what failed, with the error.
- Changing the default shell (`chsh`) and anything needing `sudo` get their own
  explicit confirmation.

### 8.2 Catalog

- A data file in the repo (YAML or JSON) listing installable system tools (id,
  name, description, category, per-OS install commands, detection command) and
  curated notes for plugins. The full plugin list itself is fetched from
  oh-my-zsh and community sources (§8.4), not maintained by hand.
- Contributors add items with a pull request, without code changes.

### 8.3 Reading and editing an existing `.zshrc`

The tool parses `.zshrc` into two groups:

- **Understood (editable):** `plugins=(…)`, `ZSH_THEME=…`, oh-my-posh
  `eval "$(oh-my-posh init zsh --config …)"`, simple `export PATH=…` lines,
  simple `alias name='…'` lines, simple `export VAR=value` lines, and the
  tool's own startup-art and secrets lines.
- **Not understood (left untouched):** everything else, including conditionals,
  functions, `eval`s, and blocks managed by other tools such as
  `# >>> conda initialize >>>`. Shown read-only in an "Other config, left as is"
  panel.

Rules:

- Understood lines are edited **in place**, so the file still looks like the
  user's own.
- New items the user adds go inside a marked block:
  `# >>> zsh-wizard >>>` … `# <<< zsh-wizard <<<`.
- Lines inside conditionals or other tools' blocks are never edited, even if
  they look understood.
- Every save: show a before/after diff → user confirms → timestamped backup →
  write → verify with `zsh -n ~/.zshrc` (syntax check). If the check fails,
  restore the backup automatically and show the error.
- A Backups screen lists backups with one-click restore.
- If the user has no `.zshrc`, start from a clean, commented template, not the
  author's personal file.

**Which files (builder's call, approved with this doc):**

- `.zshrc` is the only file the tool **edits**. It honours `ZDOTDIR` if set.
- `.zshenv`, `.zprofile` and `.zlogin` are **read** so the PATH screen can show
  entries from them (marked "set in .zprofile, read-only"), but never written.
  The exception is the Homebrew install step, which writes `brew shellenv` to
  `.zprofile` the way Homebrew's own installer does, with a backup and
  confirmation.
- If `.zshrc` is a symlink, for example into a dotfiles repo, the tool edits the
  file it points to, keeps the symlink intact, and tells the user it did so.

**Secrets already in `.zshrc` (builder's call):** values of secret-looking
variables (`*_KEY`, `*_TOKEN`, `*_SECRET`, `*PASSWORD*`) are masked everywhere
`.zshrc` content is displayed, including diffs and the "Other config" panel.
The tool offers, but never forces, a one-click "move to secrets file". Backups
are written with permissions `600`.

### 8.4 Plugins

**Framework:** oh-my-zsh is the framework. It is a required core item in the
setup checklist, and all plugin management goes through oh-my-zsh's
`plugins=(…)` list. Users with other frameworks (prezto, zinit, antigen, zplug)
or plain `source` plugin lines see them in the "Other config, left as is" panel.
Managing them is out of scope.

**Plugin browser.** Users can browse every available plugin, see its details,
and enable it. The list comes from two sources:

1. **Built-in oh-my-zsh plugins** (about 300+). They are read from the user's
   local oh-my-zsh install (`$ZSH/plugins/*/README.md`), so the list matches the
   user's installed version exactly and works offline. If oh-my-zsh isn't
   installed yet, the list is fetched from the `ohmyzsh/ohmyzsh` GitHub repo
   (`plugins/` folder and each plugin's README), the same source the oh-my-zsh
   wiki's Plugins page links to.
2. **Community plugins.** These are fetched from the oh-my-zsh wiki's "External
   plugins" page and the community list `unixorn/awesome-zsh-plugins` (the
   plugins section). They are parsed from their markdown into name, repo URL and
   one-line description. Installed by `git clone` into
   `~/.zsh-wizard/plugins/community/<name>`, linked into oh-my-zsh (§8.12), and
   then added to `plugins=(…)`.

- **List view:** search, filter by source (built-in or community) and by status
  (enabled, installed, available), plus category where it can be inferred.
- **Detail view:** the plugin's README rendered, with the aliases and functions
  it adds where the README lists them, a link to its source, and for community
  plugins the GitHub repo, stars and last-updated date (fetched on demand when
  the detail view opens, to stay within GitHub's anonymous rate limit).
- **Community plugins are third-party code.** The detail view says so, shows
  the exact clone command, and requires confirmation. A plugin whose repo
  doesn't contain `<name>.plugin.zsh` (or another file oh-my-zsh can load) is
  marked "needs manual setup" and links to its README instead of offering
  one-click install.
- **Caching:** fetched lists and READMEs are cached in
  `~/.zsh-wizard/cache/` with a "refresh" button. The tool works
  with the cached list when offline.
- **Curated overrides:** the repo's catalog file (§8.2) can add hand-tuned
  notes to specific plugins, for example "must be last" for
  zsh-syntax-highlighting, extra tools a plugin needs (`fzf`, `autojump`), and a
  "recommended" badge for beginner-friendly picks. These take priority over
  fetched data.

**Enabled plugins** are shown as an ordered list that can be reordered, enabled
and disabled. Enabling a community plugin clones it first. Plugins in the
user's list that the tool doesn't recognise are shown and kept. If an enabled
plugin needs a system tool that's missing (for example the `fzf` plugin without
the `fzf` binary), the tool warns and offers to install it.

### 8.5 PATH

Lists PATH entries added by `.zshrc` (not the system defaults), in effective
order. Users can add (with a folder picker or typed path), remove, reorder, and
choose prepend or append. Folders that don't exist are flagged. Paths are
written with `$HOME` instead of the literal home folder when possible.

### 8.6 Aliases and environment variables

List, add, edit and remove simple aliases and exports, with a check against
names that override common commands. Secret-looking variables (`*_KEY`,
`*_TOKEN`, `*_SECRET`) go to the secrets file (§8.9).

### 8.7 Prompt theme

- Choose between the oh-my-zsh `ZSH_THEME` and an oh-my-posh theme (bundled or
  from oh-my-posh's official theme list).
- The author's `clean-detailed.omp.json` ships as a bundled theme. It comes
  from oh-my-posh's official theme set (MIT), so it ships with attribution.
- Preview the prompt in the in-page terminal widget before applying.
- Only one prompt system is active at a time. When switching, the other one's
  line is commented out, not deleted.
- Theme files are copied to `~/.zsh-wizard/themes/`.

### 8.7.1 Visual prompt theme editor

A visual editor for **oh-my-posh** themes (`.omp.json`). oh-my-zsh `ZSH_THEME`
themes are shell code and are not editable visually.

- **Import:** the user's current oh-my-posh theme, any official oh-my-posh
  theme, or any `.omp.json` file.
- **Layout:** blocks (left, right, new line) containing segments, reordered by
  drag and drop. Segments can be moved between blocks.
- **Add segment:** a picker of oh-my-posh segment types (os, shell, path, git,
  time, python, node, executiontime, battery, status, …), each with a short
  description and sensible default template and colors.
- **Edit segment:** style (powerline, diamond, plain, accordion), leading and
  trailing symbols chosen from a Nerd Font symbol picker, foreground and
  background color pickers (including oh-my-posh's `transparent` and
  `parentBackground`-style values), the template text with insert-a-placeholder
  helpers, and the main type-specific `properties` (for example the per-OS
  icons in the `os` segment).
- **Live preview** rendered by oh-my-posh itself (`oh-my-posh print …` with the
  draft config) and shown in the in-page terminal widget, so it matches the
  real terminal.
- **Raw JSON tab** for advanced users. Edits in either view stay in sync, and
  unknown fields in imported themes are preserved, never dropped.
- **Save** as a new theme (in `~/.zsh-wizard/themes/`) or overwrite
  the original after a backup. "Apply" sets it as the active prompt.
- The page bundles a Nerd Font web font so symbols render in the browser.

```
┌ Segments ──────────────┐ ┌ Preview ─────────────────────────────┐
│ ☰ OS icon        [edit]│ │  zsh   ~/code/project    main ✓   │
│ ☰ Shell          [edit]│ └──────────────────────────────────────┘
│ ☰ Path           [edit]│ ┌ Edit: Path ──────────────────────────┐
│ ☰ Git            [edit]│ │ Style: (●) diamond ( ) powerline      │
│ [+ add segment]        │ │ Shapes:  ◖ start   ◗ end              │
└────────────────────────┘ │ Text ■ #011627   Background ■ #FEF5ED │
                           └──────────────────────────────────────┘
```

### 8.8 Startup art

Three kinds of art, all previewed in the UI:

1. **Animated GIF**, shown with `chafa`. Sources:
   - **Giphy search** in the UI. Needs the user's own free Giphy API key, asked
     for on first use with a link to get one and stored in the secrets file.
     Results show a terminal-style preview of how they'll look through `chafa`.
   - **Paste a GIF link** to download it.
   - **Local file** picker.
   - A few bundled starter GIFs we're allowed to redistribute (see §10).
2. **Static image** (PNG or JPG), shown with `chafa` without animation. Local
   file or link.
3. **Text art:** type text, choose a font style (generated by the tool, e.g.
   with a FIGlet-style library), optionally add color, and save it as a text
   file. Shown at startup with plain `cat`, so it adds nothing to startup time.

Settings: duration (for GIFs), size, and "random from my art folder."

**When it plays** (setting, default shown in bold):

- **New interactive terminals only, but not inside editors (VS Code, JetBrains)
  and not over SSH.**
- Only the first terminal after login.
- Every new terminal.
- Off.

Downloaded and selected art lives in `~/.zsh-wizard/art/` (`gifs/`, `images/`,
`text/`). The `.zshrc` gets one
line inside the wizard block that calls a small startup script, which applies
the "when it plays" rules, so `.zshrc` stays readable.

### 8.9 Claude Code

1. **Install** Claude Code if missing, using the official installer.
2. **How do you connect to Claude?** Only the chosen option's fields are shown:
   - Anthropic account (Pro, Max, Team or Enterprise): no fields, and the user
     logs in on first run.
   - Anthropic API key: key.
   - Amazon Bedrock: region and AWS profile (or credentials method).
   - Google Vertex AI: project ID and region.
   - Microsoft Azure Foundry: resource name or base URL, plus an optional API
     key.
   The builder must take exact environment variable names from the current
   official Claude Code docs, not from memory or the author's `.zshrc`.
3. **Common settings** in `~/.claude/settings.json`: default model and basic
   permissions. Existing settings are shown before any change and merged, never
   overwritten wholesale.

### 8.10 Secrets

- API keys and tokens (Anthropic, Foundry, Giphy, etc.) are stored in
  `~/.zsh-wizard/config/secrets.zsh` with permissions `600`, sourced from
  `.zshrc` by one line in the wizard block.
- The UI shows saved secrets masked (`••••abcd`) and only lets the user replace
  or delete them, never view them.
- Secrets never appear in diffs, logs or backups shown in the UI.

### 8.11 Export: portable `setup.sh`

Purpose: take a finished setup to **other machines** (a new laptop, a server, a
friend's computer) without cloning the tool. The tool itself still installs
directly on the current machine. The script is an export, not the apply
mechanism.

- **"Download setup.sh"** button, available any time. It captures the user's
  current choices: catalog items, plugins, PATH entries, aliases and
  environment variables, prompt theme, startup art and its settings, and
  Claude Code connection method and settings.
- **Self-contained single file:** the theme JSON, startup art files (base64)
  and config are embedded. It downloads only the tools being installed. If
  embedded art makes it very large, the UI warns before export.
- **No secrets inside.** For each secret the setup needs (API keys, Giphy key),
  the script prompts with hidden input when it runs, or the user can skip it.
- **Personal paths:** PATH entries and art paths under the user's home are
  written as `$HOME/…`. Entries pointing at folders that may not exist on the
  target are kept but flagged in the run summary.
- **When run, it detects the target machine's setup and applies the user's
  choices as changes to it:**
  1. Detects OS (macOS, Debian/Ubuntu, WSL) and stops with a clear message on
     unsupported systems. Makes sure Python 3 is available. On macOS this may
     trigger the Command Line Tools install, which Homebrew needs anyway.
  2. **Detects the current setup:** installed tools, whether oh-my-zsh is
     present, the existing `.zshrc` (plugins list, theme, PATH, aliases,
     exports, startup art), and `~/.claude/settings.json`. This uses the same
     parser rules as the tool (§8.3).
  3. **Shows the differences** between the machine's current state and the
     user's choices, for example "install: fzf, chafa · plugins: add fzf,
     docker · theme: robbyrussell → clean-detailed (oh-my-posh) · PATH: add 2
     entries · Claude: connection Anthropic API → Azure Foundry". Lines the
     parser doesn't understand are listed as "left as is". `--dry-run` stops
     here.
  4. Asks for confirmation (`--yes` skips this). Then it backs up `.zshrc` and
     other touched files, installs missing items (skipping ones already
     present), and **edits existing lines in place**, for example the
     `plugins=(…)` line, an existing `ZSH_THEME`, or an existing alias with the
     same name. Only items that don't exist yet go into the marked wizard
     block. It never replaces the whole file.
  5. Asks for any secrets the setup needs (hidden input, skippable), writes
     theme, art, startup-art script, secrets file and merged
     `~/.claude/settings.json`, and offers to set zsh as the default shell.
  6. Verifies with `zsh -n`, restores the backup automatically on failure, and
     prints a summary of what succeeded and what failed.
  Afterwards the user can clone and open the tool on that machine to keep
  editing. It reads the result like any other setup.
- **Merge semantics:** the user's choices are the desired state for the
  sections the tool manages (plugins, theme, PATH entries the user chose,
  aliases and exports the user chose, startup art, Claude settings). The
  default is additive: plugins, PATH entries and aliases already on the target
  machine but not in the user's choices are **kept**, and the diff lists them
  as "kept". A `--replace` mode (also offered as a question during the run)
  removes them so the machine matches the export exactly.
- **Implementation:** the `.zshrc` parser and editor are a Python module shared
  by the tool and the script. The export embeds that module in `setup.sh`, so
  both use identical detection and editing logic. The bash part does
  OS checks, Python bootstrap and package installs. Python does detection,
  diffing and file edits. The script is still a single file.
- The script and the in-app installer use the same catalog install commands.
- The script is readable: commented sections per feature, so people can review
  it before running and share it like dotfiles.

### 8.12 Folder structure and your own plugins

Everything the tool manages lives in one folder, `~/.zsh-wizard/` (name can
change with the final project name):

```
~/.zsh-wizard/
├── art/
│   ├── gifs/          downloaded + user's own GIFs
│   ├── images/        static images
│   └── text/          generated text art
├── themes/            oh-my-posh themes (incl. ones made in the editor)
├── plugins/
│   ├── my/            user's own plugins
│   └── community/     community plugins cloned from GitHub
├── config/
│   ├── choices.json   everything the user picked (source for setup.sh export)
│   └── secrets.zsh    API keys (permissions 600)
├── scripts/
│   └── startup-art.zsh
├── exports/           generated setup.sh files
├── backups/           timestamped .zshrc / settings backups (permissions 600)
└── cache/             fetched plugin lists, READMEs
```

The tool creates this tree on first run, and so does `setup.sh` on target
machines.

**User's own plugins (`plugins/my/`):**

- A plugin is a folder `plugins/my/<name>/` containing `<name>.plugin.zsh`,
  following oh-my-zsh's convention. Users can drop folders in by hand or click
  **"New plugin"**, which creates the folder with a commented starter file and
  opens it in their editor.
- The tool scans `plugins/my/` on load and on refresh, and shows the plugins in
  a **"My plugins"** tab of the plugin browser with an enable switch. Folders
  without a loadable `<name>.plugin.zsh` are shown with a "not loadable" hint.
- **Enabling** creates a symlink `$ZSH_CUSTOM/plugins/<name>` →
  `~/.zsh-wizard/plugins/my/<name>` and adds `<name>` to `plugins=(…)`.
  Disabling removes it from the list and removes the symlink. Files are never
  moved or deleted. Community plugins in `plugins/community/` are linked the
  same way.
- Name clashes with a built-in oh-my-zsh plugin or an existing folder in
  `$ZSH_CUSTOM/plugins` are detected and the user is asked to rename.
- Plugins an existing user already has directly in `$ZSH_CUSTOM/plugins` are
  detected, shown, and left where they are.
- `setup.sh` exports embed enabled `plugins/my/` plugins and the list of
  community plugins (re-cloned on the target), and recreate the links there.

### 8.13 Visual design, motion and existing setups (revision 2026-12-06)

Added after the first release. Users found the Plan 1 UI plain, and with an
existing setup they couldn't reach plugins, startup art or the prompt theme.
Mockups were approved in the visual companion and are kept in
`docs/superpowers/mockups/` as the visual reference for implementation.

**Existing setups first.** The Plugins, Startup art and Prompt theme screens
work from what the parser finds in the current `.zshrc`:
`plugins=(…)`, `ZSH_THEME`, the `oh-my-posh init` line, and an existing art or
`chafa` line. None of them needs the wizard block or the setup checklist to
have run. Unrecognised items are shown read-only, never hidden.

**Visual style: "Soft Light" with a dark mode.**

- The light theme is airy: white panels on `#f7f7fb`, soft shadows, and indigo
  accents (`#6366f1`). The dark theme keeps the same layout with deep grey
  panels (`#0f1117` / `#171a23`) and softer indigo (`#818cf8`).
- All colors are CSS custom properties, and dark mode swaps the token set on
  the root element.
- **Appearance switch** at the bottom of the sidebar: the sun knob rolls into
  a crescent moon and stars fade in, while the whole UI cross-fades (about
  0.45 s).
- On the first visit, the theme follows `prefers-color-scheme`. After that,
  the choice is stored in `localStorage`.
- Sidebar navigation has an icon per screen. The active item has a tinted
  background.
- The order is Plugins, Startup art, Prompt theme, PATH, Aliases,
  Environment, Backups, then later Setup, Claude and Export.

**Motion and micro-animations.**

- Cards and list items fade and rise in with a short stagger (about 60 ms
  each).
- Cards lift and get an accent glow on hover. Sidebar items nudge right on
  hover.
- Toggles spring (overshoot easing).
- Screens cross-fade on navigation.
- Detail drawers slide in from the right over a dimmed scrim.
- "Saved · backup created" is a toast that slides up and auto-hides.
- Small terminal demos type themselves out with a blinking caret.
- Loading uses skeleton shimmer, not spinners.
- Everything is pure CSS transitions and keyframes, with no animation library.
- `prefers-reduced-motion: reduce` turns off all non-essential motion.

**Plugin marketplace** (extends §8.4).

- **Tabs:**
  - **Essentials:** a curated list from the catalog file, each with a
    one-line "what you get".
  - **Installed:** the user's `plugins=(…)`, in order, with enable/disable
    toggles and drag to reorder. This tab also lists third-party plugins found
    in `$ZSH_CUSTOM/plugins`.
  - **Built-in:** all oh-my-zsh plugins.
  - **Community:** sorted by GitHub stars (top used) by default, with
    "recently updated" as an alternative sort.
  - **My plugins:** `~/.zsh-wizard/plugins/my/`.
- **Search** filters across all tabs.
- **Cards:** name, one-line description, badges (`needs fzf`, `community`,
  star count) and an inline enable toggle. Toggling adds the change to the
  normal review-diff flow.
- **"How it works" drawer** opens from a card. It shows:
  - a short animated demo (curated plugins only)
  - "What it does"
  - "How to use it", listing keys and aliases (curated, otherwise taken from
    the README)
  - "Install", with the exact clone command for community plugins and the
    third-party warning
  - Enable/Disable and "View on GitHub"
  - the rendered README below that
- **Star counts** come from a cached snapshot shipped in the catalog, refreshed
  through the GitHub API on demand, so the list ranks offline and without
  hitting rate limits.

**Startup art** (extends §8.8).

- **My art:**
  - A type switch: GIF, Image, Text art or None, each with a count.
  - A thumbnail library of `~/.zsh-wizard/art/{gifs,images,text}`, re-scanned
    every few seconds while the screen is open, so newly saved files appear on
    their own ("Watching …" indicator).
  - A drop zone for drag-and-drop upload.
  - A live terminal preview (art, then a prompt that types itself) and the
    settings from §8.8.
  - A **terminal compatibility note**: detected from `TERM_PROGRAM` /
    `TERM` and the tools found, it says what the user's terminal will actually
    show (animated, still frame, or colored blocks).
- **Get art guide:**
  - Three steps: find, save to folder, it appears.
  - Three columns (GIFs, Images and pixel art, Text and ASCII art), each with
    its target folder, a **Copy path** button and curated site links:
    - GIFs: Giphy, Tenor, Pixilart
    - Images: OpenGameArt, itch.io free assets, Lospec
    - Text: TAAG text-to-ASCII generator, ASCII Art Archive, plus the
      built-in banner generator
  - Format tips for each type.
- **Links live in the catalog data** (`assets/`), not hard-coded in `web/`, so
  the "no external URLs in the web bundle" rule still holds. External links
  open in a new tab with `rel="noopener noreferrer"`.

**Prompt theme editor** (refines §8.7.1). Layout from top to bottom:

1. A gallery strip: current theme plus bundled themes.
2. The live preview, using real oh-my-posh output when available and an
   in-browser approximation while dragging.
3. Three panels:
   - **Segments:** list with drag-to-reorder, plus an "Add segment" grid.
   - **Selected segment:** background and text swatches with a custom color
     picker, shape (Arrow = powerline, Rounded = diamond, Text only = plain),
     and the template with placeholder insert.
   - **Theme-wide:** layout (one line, two lines, left + right), prompt
     symbol, and Nerd Font check.

Clicking a segment in the preview selects it, and edits animate in the
preview. Import, Export, Undo and "Review & save" sit in the header.

**Build order** (replaces the roadmap in Plan 1):

1. **Plan 2:** UI redesign (design tokens, dark mode, motion, app shell), plus
   the two parked Plan 1 security fixes.
2. **Plan 3:** Plugin marketplace.
3. **Plan 4:** Startup art and the Get art guide.
4. **Plan 5:** Prompt theme editor.
5. **Then:** setup checklist and installers, Claude Code, and `setup.sh`
   export.

## 9. Files the tool writes on the user's machine

| Path | What |
|---|---|
| `~/.zshrc` | In-place edits of understood lines plus the wizard block |
| `~/.zsh-wizard/` | Everything the tool manages (layout in §8.12) |
| `~/.claude/settings.json` | Merged Claude Code settings |
| `$ZSH_CUSTOM/plugins/<name>` | Symlinks to plugins in `~/.zsh-wizard/plugins/` |

## 10. Repo housekeeping

The current GitHub repo's first commit contains the author's personal `.zshrc`
(absolute paths, private Azure Foundry gateway URL). **Decision: start a fresh
repo.** The project is built in a new repository with clean history, and the
old GitHub repo is deleted by the author. Nothing from the old commit is copied
over except:

- `clean-detailed.omp.json`, which goes into the bundled themes with credit to
  oh-my-posh.
- The author's setup, re-created as a sanitized example (no personal paths, no
  gateway URL), if useful for docs or tests.

The tornado GIFs were downloaded from a website and can't be redistributed, so
**they are not included**. Bundled starter art is limited to art we can
license: text-art samples generated by the tool and a few images or GIFs made
for the project or under a license that allows redistribution (CC0 or
similar), each credited. The Giphy search covers everything else.

## 11. Left to the builder

- Python web framework, frontend approach and terminal-preview widget (subject
  to the no-Node-at-runtime constraint in §5).
- `.zshrc` parser implementation, with a strong test suite of real-world
  `.zshrc` samples (oh-my-zsh default template, conda, nvm, Homebrew shellenv,
  conditionals).
- How `sudo` passwords are collected (§5), as long as they're never stored.
- UI layout details within the visual direction fixed in §8.13.
- Text-art font library.
- Project name and license.
