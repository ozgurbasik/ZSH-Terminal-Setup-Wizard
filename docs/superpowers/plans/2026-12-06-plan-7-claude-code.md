# Plan 7: Claude Code section: Implementation Plan

**Goal:** A Claude Code screen that:
- shows whether Claude Code is installed;
- lets the user choose how it connects: Claude account, Anthropic API key,
  Amazon Bedrock, Google Vertex AI or Microsoft Foundry;
- manages a few common options in `~/.claude/settings.json`.

**Spec:** §8.9 (Claude Code) and §8.10 (secrets).

## Global constraints

- **Environment variable names come from the official docs.** Checked on
  2026-12-06 against code.claude.com/docs/en:
  - `env-vars`
  - `amazon-bedrock`
  - `google-vertex-ai`
  - `microsoft-foundry`
  - `settings`
  - `permission-modes`

  The names live in `assets/catalog/claude.json` and nowhere else.
- **The connection is ordinary `.zshrc` exports.** A choice becomes `env.set`
  and `env.remove` ops, queued for the usual Review & save: diff, backup,
  `zsh -n` check. Keys and tokens go to the secrets file.
- **Secret names:** `is_secret_name` now also matches `*_TOKEN_*` and
  `*_SECRET_*` (for example `AWS_BEARER_TOKEN_BEDROCK`). A test checks that
  every secret field in the catalog is a secret name for the editor.
- **Lines the wizard can't edit are left alone.** This covers lines inside an
  `if`, and the `env` block in `settings.json`. The screen warns when a variable
  is also set in one of those places.
- **`settings.json` rules:**
  - Only the keys the user changes are written; all other keys are kept.
  - The user sees a diff with env values masked.
  - Saving is refused if the file changed since it was loaded.
  - The previous file is backed up to `~/.zsh-wizard/backups/claude-settings/`,
    which the `.zshrc` backups list doesn't show.
  - The file is written atomically and keeps its permissions.
  - A file that isn't valid JSON is never rewritten.
  - `CLAUDE_CONFIG_DIR` is respected.
- **Permission modes offered:** `default`, `acceptEdits`, `plan`, `auto`.
  `bypassPermissions` and `dontAsk` are not offered. If one is already set, it
  is shown and kept.

## Tasks

### Task 1: Catalog (`assets/catalog/claude.json`)
- [x] Five methods. Each has:
  - fixed variables (`CLAUDE_CODE_USE_BEDROCK` / `_VERTEX` / `_FOUNDRY` = `1`);
  - fields (required, secret, one-of groups);
  - optional model pins (`ANTHROPIC_DEFAULT_OPUS_MODEL` / `_SONNET_` / `_HAIKU_`).
- [x] Permission modes and the `.env` deny rules.

### Task 2: Connection (`wizard/claude/connection.py`)
- [x] `current()`:
  - which method is active, and whether two providers are on at once;
  - where each variable is set: `.zshrc`, secrets file, `settings.json` env, or
    a line the wizard can't edit;
  - never returns secret values.
- [x] `plan()`:
  - validates the fields: required fields, Foundry resource name vs URL,
    https base URL, no line breaks;
  - a secret left empty keeps the saved one;
  - variables of other methods are removed.

### Task 3: Settings (`wizard/claude/settings.py`)
- [x] read, apply (model, `permissions.defaultMode`, `.env` deny rules),
  summary, masked text, diff, save with backup and hash check.

### Task 4: API
- [x] `GET /api/claude`
- [x] `POST /api/claude/connection` returns the ops to queue
- [x] `POST /api/claude/settings/preview`
- [x] `POST /api/claude/settings/save`

### Task 5: Claude Code screen
- [x] Shows the install status, with a link to Setup if Claude Code is missing.
- [x] Method cards, with fields only for the chosen method. Secret inputs say
  when a key is already saved.
- [x] Settings form with a live diff, Save and Undo, and a view of the current
  file with secrets masked.

### Task 6: Tests and checks
- [x] `tests/test_claude.py` and a UI smoke test.
- [x] Headless Chrome run with a temporary home:
  - API key → Foundry: the plaintext key line is removed, and the Foundry
    exports are added to the wizard block;
  - `settings.json` is merged with its other keys kept.
