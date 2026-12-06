# Plan 9: Setup packages (.zwpkg): Implementation Plan

**Goal:** Move a whole setup to another machine as one file. A packager
collects everything; a depackager opens the file, shows how this machine
differs, and applies it. The depackager is available both in the app and on
the command line. `setup.sh` (Plan 8) stays as it is.

## Global constraints

- **One apply engine.** The `Target` class from `setup.sh` moves to
  `wizard/export/engine.py` and is shared by `setup.sh`, `./unpack.sh` and the
  app's import screen, so all three plan and apply the same way: editor ops,
  safe save (backup, atomic write, `zsh -n`, rollback), merge by default and
  `--replace` to match exactly.
- **Everything, no secrets.** The package has what `setup.sh` has, plus every
  prompt theme, the whole art library and all of your own plugins. Secrets are
  listed by name only and asked for when applying.
- **Untrusted input.** A package may come from someone else, so opening one:
  - allows only `manifest.json`, `files/themes/*.json`,
    `files/art/{gifs,images,text}/*` and `files/plugins/my/<name>/…`;
  - rejects `..`, absolute paths, backslashes, links and special files;
  - limits size (300 MB total, 100 MB per file, 5000 entries) and checks it
    while extracting;
  - validates every manifest field: names, repos, aliases, no secrets or PATH
    in the environment, theme and art files present, Claude settings keys from
    the catalog only;
  - never runs scripts from the package: the startup-art script comes from the
    wizard's own copy.
- **Own plugins are opt-in.** They're shell code that runs in every terminal,
  so they're only copied when the user ticks the box, answers yes, or passes
  `--with-my-plugins` (`--yes` alone doesn't).
- **Programs.** The app sends missing programs to the Setup checklist,
  preselected. `./unpack.sh` installs them with the catalog commands unless
  `--no-install`.

## Tasks

### Task 1: Engine refactor
- [x] `wizard/export/engine.py` (`Target`) and `wizard/export/cli.py`
  (printing, hidden secret prompts); `apply.py` becomes a thin entry point.
- [x] Copy all themes (backing up differing ones) and all art (keeping files
  with the same name); `trust_scripts` only for `setup.sh`.

### Task 2: Package format (`wizard/export/package.py`)
- [x] `collect_full`, `pack`, `open_package`, `validate_manifest`, `summary`.

### Task 3: Command line
- [x] `python -m wizard pack|unpack` (`wizard/export/commands.py`), plus the
  `pack.sh` / `unpack.sh` wrappers (system `python3`, standard library only).

### Task 4: API
- [x] `POST /api/package/export` (download, copy kept in `exports/`).
- [x] `POST /api/package/import` (one import at a time, in the cache),
  `/api/package/plan` (replace, own plugins), `/api/package/apply` (hash check,
  409 if `.zshrc` changed; only the asked-for secrets are accepted).

### Task 5: Screen
- [x] *Setup package* under Share: download, drop a file, summary, `.zshrc`
  changes with the exact diff, replace toggle, own-plugins opt-in, secrets,
  missing programs → Setup, apply report.

### Task 6: Links, absolute paths, folder note
- [x] Packing follows links in the themes, art and own-plugin folders (the
  files they point to are included; broken links are skipped, link loops are
  walked once). The package itself still never contains links.
- [x] PATH entries, variables and aliases with absolute paths (outside $HOME,
  URLs ignored) that don't exist on this machine: `comment` (default: a
  `# [zsh-wizard: not found on this machine: …]` line to fix by hand), `skip`,
  or `add`. A choice on the import screen, `--abs-paths` for `./unpack.sh` and
  `setup.sh`.
- [x] A comment in the wizard block lists the wizard's folders (themes, art,
  own plugins, scripts, secrets); added once. New editor op `note.add` takes
  comment lines only.

### Task 6: Tests and docs
- [x] `tests/test_package.py`: contents and secrets, unsafe paths, links, bad
  manifests, import → plan → apply, 409, CLI pack/unpack on a temp home (with
  the system Python too).
- [x] UI smoke test; README.
