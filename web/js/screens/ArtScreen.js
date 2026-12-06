import { store } from "../store.js";

const FOLDERS = [
  { ico: "🎞", label: "Animated GIFs", path: "~/.zsh-wizard/art/gifs/", hint: "Small, looping GIFs look best." },
  { ico: "🖼", label: "Images and pixel art", path: "~/.zsh-wizard/art/images/", hint: "PNG or JPG." },
  { ico: "🔤", label: "Text and ASCII art", path: "~/.zsh-wizard/art/text/", hint: "A .txt file. Works in every terminal." },
];

export default {
  data() { return { folders: FOLDERS, copied: "" }; },
  computed: {
    // Startup art lines the wizard doesn't manage yet show up in "other" config.
    detected() {
      const out = [];
      for (const o of store.state.other || []) {
        for (const line of o.text.split("\n")) {
          if (/^\s*(chafa|imgcat|catimg|viu|neofetch|fastfetch|figlet|toilet|lolcat)\b/.test(line) || /\|\s*lolcat\b/.test(line)) out.push(line.trim());
        }
      }
      return out;
    },
  },
  methods: {
    async copy(p) {
      try { await navigator.clipboard.writeText(p); this.copied = p; setTimeout(() => { this.copied = ""; }, 1600); }
      catch (e) { this.copied = ""; }
    },
  },
  template: `
  <section>
    <div class="screen-head">
      <h1>Startup art</h1>
      <p class="muted">A GIF, picture or text banner that greets you when a new terminal opens.</p>
    </div>
    <div class="split">
      <div>
        <div class="notice info"><span aria-hidden="true">✦</span><div><b>The art picker and "Get art" guide are coming next.</b>
          You'll be able to pick, preview and turn on art here, with links to good GIF, pixel-art and ASCII-art sites.</div></div>
        <h2>Detected startup lines</h2>
        <p v-if="!detected.length" class="muted">None found in your .zshrc.</p>
        <ul v-else class="rows"><li v-for="l in detected"><code class="grow">{{ l }}</code><span class="badge">left as is</span></li></ul>
        <h2>Where to save art</h2>
        <p class="muted">Save downloaded art into these folders. The wizard will find it automatically.</p>
        <ul class="rows">
          <li v-for="f in folders" :key="f.path">
            <span aria-hidden="true">{{ f.ico }}</span>
            <span class="grow"><b>{{ f.label }}</b><br><code>{{ f.path }}</code> <span class="muted">{{ f.hint }}</span></span>
            <button @click="copy(f.path)">{{ copied === f.path ? "Copied ✓" : "Copy path" }}</button>
          </li>
        </ul>
      </div>
      <div class="term" aria-hidden="true">
        <div class="bar"><i></i><i></i><i></i></div>
        <div class="body">
          <pre style="margin:0 0 10px;color:var(--term-green);font-size:13px;line-height:1.25">╭─────────────────────────╮
│   ✦   welcome back   ✦  │
╰─────────────────────────╯</pre>
          <div class="line"><span class="prompt-sym">❯</span><span class="typed">git status</span><span class="caret"></span></div>
        </div>
      </div>
    </div>
  </section>`,
};
