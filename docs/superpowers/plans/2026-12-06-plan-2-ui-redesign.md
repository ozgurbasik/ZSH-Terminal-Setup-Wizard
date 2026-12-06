# Plan 2: UI redesign (Soft Light + dark mode + motion): Implementation Plan

**Goal:** The whole UI uses the approved "Soft Light" visual style
(`docs/superpowers/mockups/`), with a dark mode, micro-animations, and an app
shell. The shell already lists Plugins, Startup art and Prompt theme, and those
three screens show what was detected in the user's existing `.zshrc`. The two
security issues parked from Plan 1 are fixed.

**Spec:** §8.13 (visual design, motion, existing setups). Parked issues come
from the Plan 1 final review.

**Tech:** Same as Plan 1. Vue 3 is vendored, there is no build step, and there
is no animation library: only CSS transitions and keyframes, plus Vue
`<Transition>` and `<TransitionGroup>`.

## Global constraints

- **No external URLs** in `web/` (enforced by `test_no_external_urls`). No web
  fonts are fetched.
- **Colors** come only from CSS custom properties defined under `:root` and
  `:root[data-theme="dark"]`.
- **Reduced motion:** `@media (prefers-reduced-motion: reduce)` disables
  non-essential animation and transitions.
- **Appearance setting:** stored in `localStorage["wizard-appearance"]`
  (`"light"` or `"dark"`). With no stored value, the theme follows
  `prefers-color-scheme`. The theme is applied before Vue mounts, to avoid a
  flash of the wrong theme.
- **No regressions:** every existing smoke-test string still renders, and the
  existing screens keep their behaviour.

## Tasks

### Task 1: Parked security fixes
- [ ] `restore_backup` accepts a backup id only if it **exactly** matches a
  name returned by `os.listdir(paths.backups)`. This closes the bypass on
  case-insensitive filesystems where a different case reaches a secrets backup.
  Test: `test_restore_rejects_case_variant_of_secrets_backup`.
- [ ] In `apply`, a failure of `restore_secrets` during rollback returns a
  JSON 500. The message names the secrets file and says a backup exists in
  `~/.zsh-wizard/backups/`; it is not a bare 500.
  Test: `test_apply_rollback_secrets_failure_is_json_500`.

### Task 2: Design tokens and base stylesheet
- [ ] Rewrite `web/css/app.css` around light and dark token sets:
  bg, panel, line, text, muted, hover, accent, accent-soft, accent-text,
  success, warn, danger, code-bg, shadows and scrim.
- [ ] Restyle everything with the tokens:
  - layout, sidebar and header
  - buttons: primary, ghost and danger
  - inputs, rows/cards, badges and pills, tables
  - diff, dialogs, toast, sticky bar and notices
- [ ] Add keyframes: `rise`, `pop`, `fade`, `shimmer` (skeleton), `blink`
  (caret) and `toast-in`. Add a reduced-motion block.
- [ ] Tests (static):
  - both token sets exist
  - a reduced-motion media query exists
  - no hard-coded hex colors outside the token blocks

### Task 3: Appearance (dark mode)
- [ ] `web/js/appearance.js`: `initAppearance()` runs before mount, and
  `toggleAppearance()` / `appearance` are reactive.
- [ ] Sidebar `AppearanceSwitch` component: the sun knob rolls into a moon and
  stars fade in. It is a `button` with `aria-pressed` and an accessible label.
- [ ] Smoke test: toggling sets `data-theme="dark"` on `<html>` (checked
  through the stored value on reload).

### Task 4: App shell and navigation
- [ ] Sidebar with brand (icon), an icon for each item, and an active state.
  Order:
  - Plugins, Startup art, Prompt theme
  - a divider
  - PATH, Aliases, Environment, Other config, Backups
- [ ] **The default screen stays PATH** until Plan 3 makes Plugins functional.
- [ ] Header "file chip" showing the edited path and symlink note.
- [ ] Screen cross-fade on navigation (`<Transition mode="out-in">`).
- [ ] Sticky "pending changes" bar slides up. The review dialog scales in over
  the scrim. Toasts slide up from the bottom right with an icon and auto-hide.
- [ ] Skeleton shimmer while state loads (replaces "Loading…").
- [ ] `location.hash` stays in sync with the current screen (back and forward
  work).

### Task 5: Detected-setup screens (read-only preview of Plans 3–5)
- [ ] **Plugins:** shows the detected `plugins=(…)` as animated cards. Cards
  are tagged "built-in" or "third-party" when that can be told from a small
  built-in list; otherwise they are untagged. A banner says the marketplace
  (enable, disable and browse) is coming in the next update.
- [ ] **Startup art:** the save folders `~/.zsh-wizard/art/{gifs,images,text}`
  and a "coming next" note.
- [ ] **Prompt theme:**
  - the detected oh-my-posh config path or `ZSH_THEME` (with commented-out
    state)
  - a static styled prompt preview
  - a "coming next" note for the editor
- [ ] Smoke tests: each screen renders the detected values from the fixture
  (`zsh-syntax-highlighting`, `clean-detailed.omp.json`).

### Task 6: Restyle existing screens and add list motion
- [ ] PATH, Aliases, Env, Other and Backups use cards, rows and pills, and
  rows enter with a staggered `rise`.
- [ ] Removed rows animate to the struck state.
- [ ] Buttons get press feedback (scale 0.97).
- [ ] Toggles and inputs get focus rings in the accent color.

### Task 7: Docs
- [ ] Refresh the README screenshot from a demo config, never the real
  `~/.zshrc`.
- [ ] Update the README feature list and roadmap order.

## Definition of done
- The full test suite passes, including the headless-Chrome smoke tests.
- Light and dark modes are both readable on every screen. This is checked by
  screenshots against a demo config.
