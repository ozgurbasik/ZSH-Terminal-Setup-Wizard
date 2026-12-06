import { store } from "../store.js";

// Short "what you get" notes for common plugins. Plan 3 moves this into the
// catalog and adds the full marketplace.
const KNOWN = {
  git: ["built-in", "About 150 short git aliases, like gst for git status."],
  sudo: ["built-in", "Press Esc twice to put sudo in front of the last command."],
  z: ["built-in", "Jump to folders you use often: z proj."],
  fzf: ["built-in", "Fuzzy search history (Ctrl+R) and files (Ctrl+T). Needs fzf."],
  docker: ["built-in", "Completion and aliases for docker commands."],
  aws: ["built-in", "AWS profile helpers and CLI completion."],
  python: ["built-in", "Python aliases such as py and a virtualenv helper."],
  node: ["built-in", "node-docs to open Node.js docs for a module."],
  extract: ["built-in", "x file.tar.gz unpacks almost any archive."],
  autojump: ["built-in", "Jump to directories by name. Needs autojump."],
  "command-not-found": ["built-in", "Suggests the package to install when a command is missing."],
  "colored-man-pages": ["built-in", "Adds color to man pages."],
  history: ["built-in", "Short aliases for searching your history."],
  "zsh-autosuggestions": ["third-party", "Suggests commands as you type, from your history. Press → to accept."],
  "zsh-syntax-highlighting": ["third-party", "Colors commands green when valid and red when mistyped. Should be last."],
  "zsh-completions": ["third-party", "Extra completion definitions for hundreds of tools."],
  "zsh-history-substring-search": ["third-party", "Type part of a command, then ↑ to cycle through matches."],
  "fast-syntax-highlighting": ["third-party", "A faster syntax highlighter for zsh."],
  "you-should-use": ["third-party", "Reminds you when an alias exists for what you typed."],
};

export default {
  computed: {
    names() { return (store.state.plugins || []); },
    found() { return store.state.plugins !== null && store.state.plugins !== undefined; },
  },
  methods: {
    info(n) { return KNOWN[n] || [null, ""]; },
  },
  template: `
  <section>
    <div class="screen-head">
      <h1>Plugins</h1>
      <p class="muted">oh-my-zsh plugins add shortcuts, completions and helpers to your terminal.</p>
    </div>
    <div class="notice info"><span aria-hidden="true">✦</span><div><b>The plugin marketplace is coming in the next update.</b>
      It will let you turn plugins on and off, reorder them, and browse the most popular community plugins with "how it works" guides.
      For now this screen shows the plugins found in your .zshrc.</div></div>
    <h2>Detected in your .zshrc <span v-if="found" class="badge">{{ names.length }}</span></h2>
    <p v-if="!found" class="muted">No <code>plugins=(…)</code> line was found. If you use oh-my-zsh, the marketplace will help you add one.</p>
    <p v-else-if="!names.length" class="muted">Your <code>plugins=(…)</code> list is empty.</p>
    <div class="cards">
      <div v-for="(n, i) in names" :key="n" class="card">
        <h4><span class="order-num">{{ i + 1 }}</span>{{ n }}</h4>
        <p>{{ info(n)[1] || "A plugin from your list." }}</p>
        <div class="meta">
          <span v-if="info(n)[0] === 'third-party'" class="badge warn">third-party</span>
          <span v-else-if="info(n)[0]" class="badge ok">built-in</span>
          <span v-else class="badge">plugin</span>
          <span class="muted">load order {{ i + 1 }}</span>
        </div>
      </div>
    </div>
  </section>`,
};
