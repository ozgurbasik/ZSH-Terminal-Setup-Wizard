# Plan 8: Portable setup.sh export: Implementation Plan

**Goal:** An Export screen that downloads one self-contained `setup.sh`. The
script recreates the current setup on another macOS or Debian/Ubuntu/WSL
machine. It applies the user's choices as changes to whatever that machine
already has.

**Spec:** §8.11.

## Global constraints

- **Single, readable file.**
  - **Bash part:** OS checks, Python 3, and one commented `has_X` /
    `install_X` function pair per program, using the same catalog commands as
    the Setup screen.
  - **Setup description:** plain JSON in a quoted heredoc near the top.
  - **Payload:** at the end, a base64 zip with the wizard's own parser and
    editor (standard library only) plus the files to copy: theme, art, your
    plugins, the startup-art script.
- **Same logic as the app.** On the target, `wizard/export/apply.py` builds
  ordinary editor ops and saves with the app's safe save: backup, atomic write,
  `zsh -n`, automatic rollback.
- **No secrets in the file.** Only the names are included. Each secret is asked
  for with hidden input and can be skipped; without a terminal, all are skipped.
  The secrets file is backed up before it is written.
- **Personal paths:** paths under the home folder are written as `$HOME/…`.
  PATH entries that don't exist on the target are flagged in the plan.
- **Merge:**
  - By default it adds to what's there. Plugins, PATH entries and aliases
    already on the target are kept and listed as "kept".
  - `--replace` removes them.
  - Existing lines are edited in place; new ones go in the wizard block.
- **Flags:** `--dry-run`, `--yes`, `--replace`, `--no-install`, `--help`.
  `--yes` never runs `chsh`, which is offered only interactively.

## Tasks

### Task 1: Collect (`wizard/export/build.py`)
- [x] Programs: the catalog items installed here.
- [x] Default shell, plugins list, community plugins (name → repo), linked
  "my" plugins (files embedded).
- [x] Understood PATH entries, aliases and non-secret exports.
- [x] Secret names, from the secrets file and secret exports.
- [x] oh-my-posh theme file (embedded). A `ZSH_THEME` is noted.
- [x] Startup art settings and file(s). Claude settings: model, permission mode,
  `.env` rule.
- [x] Size warning above 5 MB of embedded files.

### Task 2: Render
- [x] Bash template.
- [x] Tool functions generated from `tools.json`; install keys are tried in the
  same order as the app (`mac brew any` / `wsl apt linux any`).
- [x] Manual installers print their steps and offer to run the command when
  there is a terminal.
- [x] Homebrew shellenv after installing Homebrew.

### Task 3: Apply on the target (`wizard/export/apply.py`)
- [x] `plan` prints the differences. `apply`:
  - asks for secrets;
  - copies files;
  - edits `.zshrc`;
  - clones community plugins and links "my" plugins once oh-my-zsh is there;
  - merges Claude `settings.json`;
  - prints a summary.
- [x] A missing `.zshrc` is started from the app's template.
- [x] Python 3.9 compatible: tested with macOS's `/usr/bin/python3`.

### Task 4: API and screen
- [x] `GET /api/export` (summary), `POST /api/export/setup.sh`. The download
  is also saved to `~/.zsh-wizard/exports/`.
- [x] Export screen:
  - a card per section;
  - warnings;
  - the download button;
  - "on the other machine" steps;
  - a notice when unsaved changes exist.

### Task 5: Tests and checks
- [x] `tests/test_export.py`:
  - the summary;
  - no secrets or home paths in the script;
  - `bash -n` and `--help`;
  - dry run, then apply, on a second temp home (Python 3.13 and 3.9);
  - a rerun is a no-op;
  - `--replace`;
  - a fresh home;
  - a damaged payload.
- [x] UI smoke test, plus a headless Chrome check of the screen and download.
