# Plan 6: Setup checklist and installers: Implementation Plan

**Goal:** A Setup screen, now the first and default screen. It shows what a
good terminal needs (zsh, zsh as the login shell, git, oh-my-zsh, oh-my-posh, a
Nerd Font, chafa, the essential plugins, everyday tools and Claude Code),
detects what is already installed, and installs the rest. Every command is shown
before it runs.

**Spec:** §8.1 (setup checklist), §6 (platforms).

## Global constraints

- **Only catalog commands run.** Commands come from
  `assets/catalog/tools.json`. The plan for a selection is built on the server,
  shown in full, and then run exactly as shown. The browser only sends item IDs.
- **Platforms:**
  - macOS with Homebrew;
  - Debian/Ubuntu with apt, including WSL.
  Other systems still see the detection results; they are offered no installs.
- **sudo password:**
  - It is asked for only when a step needs sudo and `sudo -n true` fails.
  - It is checked with `sudo -S -v`.
  - It is piped to `sudo -S` for each step.
  - It is never logged, stored or written to disk, and it is cleared from the
    job when the job ends. Any output that echoes it is masked.
- **chsh** needs its own confirmation tick.
- **Steps run without prompts:**
  - environment `NONINTERACTIVE=1`, `DEBIAN_FRONTEND=noninteractive`;
  - oh-my-zsh is installed with `--unattended --keep-zshrc`, so `.zshrc` is
    never replaced.
- **Interactive installers** are shown as manual, copyable commands and are not
  run:
  - the Homebrew installer;
  - Nerd Fonts on WSL, which must be installed in Windows.

## Tasks

### Task 1: Catalog (`assets/catalog/tools.json`)
- [x] 17 items in five groups. Each item has:
  - detection: commands, or a special check;
  - install entries per platform key (`mac`/`brew`/`wsl`/`apt`/`linux`/`any`), tried most specific first;
  - `requires`, `confirm` and notes.

### Task 2: Platform detection (`wizard/setup/platform.py`)
- [x] Platform: mac, Linux, or WSL (via `/proc/version` or `WSL_DISTRO_NAME`).
- [x] Distro, from `/etc/os-release`.
- [x] Package manager: brew, or apt on Debian-like systems.
- [x] Search path: `PATH`, plus the places installers use, such as
  `~/.local/bin` and the Homebrew prefixes.

### Task 3: Checklist (`wizard/setup/checklist.py`)
- [x] Detection:
  - commands on the search path;
  - the login shell, from the passwd entry;
  - oh-my-zsh, using the same `$ZSH` rules as the plugin screen;
  - Nerd Fonts;
  - plugins, from the plugin inventory.
- [x] Overview rows:
  - available, with their commands and a sudo flag;
  - manual, with a copyable command;
  - blocked, e.g. "Install Homebrew first".
- [x] Plan:
  - validate the IDs;
  - check that every missing prerequisite is also selected;
  - order the steps as in the catalog;
  - run `apt-get update` first when any apt install is included.
- [x] Default shell step:
  - `test -x` on the zsh path;
  - add zsh to `/etc/shells` if it is missing;
  - run `chsh -s` for the current user, under sudo.
- [x] Plugins: installed by the existing plugin installer (`git clone` into
  `~/.zsh-wizard/plugins/community`, then linked into oh-my-zsh). The label
  shows the exact clone command.

### Task 4: Runner (`wizard/setup/runner.py`)
- [x] One background job at a time.
- [x] Each step runs as `bash -c` or `sudo -S -p '' bash -c`; output is
  streamed line by line.
- [x] Each item gets a status: waiting, running, ok or failed. A failed item
  doesn't stop the others.
- [x] Each step times out after 30 minutes.

### Task 5: API
- [x] `GET /api/setup`
- [x] `POST /api/setup/plan`
- [x] `POST /api/setup/install`:
  - 422 with `need_password` or `need_confirm`;
  - 423 while a job is running.
- [x] `GET /api/setup/job/{id}?since=N`
- [x] The exec function, platform and login shell can be injected for tests.

### Task 6: Setup screen
- [x] Rows are grouped. Installed items show a badge and their path.
- [x] Ticking an item also ticks its missing prerequisites.
- [x] "Select all missing" leaves out chsh.
- [x] Review dialog:
  - the numbered list of commands;
  - the chsh confirmation;
  - the sudo password field.
- [x] Live log and a status badge on each row. The checklist is re-detected
  after a run.
- [x] Plugins installed in a run can be turned on with a queued, reviewed
  `plugins.set`.

### Task 7: Tests and checks
- [x] `tests/test_setup.py` covers:
  - platform detection;
  - catalog checks;
  - overview and plan for each platform;
  - the runner, including the failure path and that the password never reaches
    the log;
  - the API flow, with fake execution.
- [x] The UI smoke test renders the Setup screen, which is the default.
- [x] Checked in headless Chrome against a temporary home with a fake installer:
  - select items, review, install, live log;
  - password required, then a wrong one rejected;
  - the chsh confirmation gate.
