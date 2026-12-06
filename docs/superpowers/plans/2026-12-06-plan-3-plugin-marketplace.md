# Plan 3: Plugin marketplace

**Goal:** From the Plugins screen, users can:
- turn oh-my-zsh plugins on and off, and reorder them (works on existing setups)
- browse curated Essentials, every built-in plugin, and community plugins ranked by GitHub stars
- read a "How it works" drawer with the plugin's README
- install community plugins with one confirmed `git clone`
- manage their own plugins

**Spec:** §8.4 and §8.13 (Plugin marketplace).

## Tasks
- [x] **`plugins.set {names}` change.**
  - It rewrites the last `plugins=(…)` in place, keeping the one-line or multi-line style, indentation and CRLF.
  - With no plugins line, it inserts one just before `source $ZSH/oh-my-zsh.sh`. Without oh-my-zsh, it refuses.
  - Names are validated and duplicates rejected. A read-back check runs after the edit.
- [x] **Inventory** (`wizard/plugins/inventory.py`).
  - `$ZSH` and `$ZSH_CUSTOM` are taken from the user's .zshrc, else the environment, else the defaults.
  - Scans built-ins (with a README summary), `$ZSH_CUSTOM/plugins` (managed or third-party, git remote) and `~/.zsh-wizard/plugins/my`.
- [x] **Curated catalog** (`assets/catalog/plugins.json`): essentials, how-to notes, demos, required tools, "must be last", and a star snapshot. Every curated community repo was checked for a loadable `<name>.plugin.zsh`.
- [x] **Community list** parsed from awesome-zsh-plugins (`## Plugins`). Cached; stays available offline once cached.
- [x] **GitHub stats.** Stars and last update, fetched on demand and cached for 6 h.
- [x] **READMEs** come from the local install first, else GitHub (cached for 24 h). They are rendered by a small, escape-first Markdown renderer.
- [x] **Install.**
  - A dry run shows the exact `git clone` command.
  - The clone goes to `~/.zsh-wizard/plugins/community/<name>` and is symlinked into `$ZSH_CUSTOM/plugins`.
  - Repos that ship `foo.plugin.zsh` under a different repo name are detected. Repos with no loadable file are rolled back.
  - Clashes with built-ins and existing folders are refused.
- [x] **Uninstall** only works for wizard-installed plugins that are turned off.
- [x] **My plugins:** create from a template, and link an existing folder.
- [x] **Preview warnings:**
  - plugins that aren't installed
  - a "must be last" plugin that isn't last
  - two syntax highlighters at once
  - required tools that are missing
- [x] **HTTPS** uses certifi's CA bundle, because python.org builds on macOS often can't verify certificates.
- [x] **UI.**
  - Tabs: Essentials, Installed (drag or ↑↓ to reorder), Built-in, Community (stars or name, plus the full list), My plugins.
  - Search across everything.
  - Spring toggles and the "How it works" drawer.
  - Plugins is now the default screen.

## Finding
Current oh-my-zsh releases bundle `zsh-autosuggestions` and `zsh-syntax-highlighting` as **built-in** plugins. The wizard shows what is really on disk, so with a recent oh-my-zsh they show as built-in and need no install.
