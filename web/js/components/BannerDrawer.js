import * as api from "../api.js";
import { ansiToHtml } from "../ansi.js";

export default {
  props: { fonts: Array, colors: Array },
  emits: ["close", "added"],
  data() { return { text: "hello", font: "ansi_shadow", color: "ocean", hex: "#34d399", html: "", error: "", saving: false, timer: null }; },
  watch: { text: "queue", font: "queue", color: "queue", hex: "queue" },
  mounted() { this.render(); document.addEventListener("keydown", this.onKey); },
  beforeUnmount() { document.removeEventListener("keydown", this.onKey); clearTimeout(this.timer); },
  methods: {
    onKey(e) { if (e.key === "Escape") this.$emit("close"); },
    queue() { clearTimeout(this.timer); this.timer = setTimeout(this.render, 250); },
    body(save) { return { text: this.text, font: this.font, color: this.color, hex: this.hex, save }; },
    async render() {
      if (!this.text.trim()) { this.html = ""; return; }
      try { const r = await api.textArt(this.body(false)); this.html = ansiToHtml(r.art); this.error = ""; }
      catch (e) { this.error = e.message; }
    },
    async save() {
      this.saving = true;
      try { const r = await api.textArt(this.body(true)); this.$emit("added", { kind: r.kind, name: r.name }); }
      catch (e) { this.error = e.message; }
      finally { this.saving = false; }
    },
    label(c) { return { none: "No color", rainbow: "Rainbow", sunset: "Sunset", ocean: "Ocean", matrix: "Matrix", single: "One color" }[c] || c; },
  },
  template: `
  <div class="drawer-wrap">
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer wide" role="dialog" aria-modal="true" aria-label="Make a text banner">
      <button class="drawer-close" aria-label="Close" @click="$emit('close')">✕</button>
      <h3 class="plain">Make a text banner</h3>
      <div class="bannerform">
        <label>Text <input v-model="text" maxlength="40" aria-label="Banner text"></label>
        <label>Font <select v-model="font"><option v-for="f in fonts" :value="f">{{ f.replace(/_/g, " ") }}</option></select></label>
        <label>Color <select v-model="color"><option v-for="c in colors" :value="c">{{ label(c) }}</option></select></label>
        <label v-if="color === 'single'">Pick <input type="color" v-model="hex" aria-label="Banner color"></label>
      </div>
      <div class="term"><div class="bar"><i></i><i></i><i></i></div>
        <div class="body"><pre class="banner" v-html="html"></pre></div></div>
      <p v-if="error" class="error">{{ error }}</p>
      <div class="drawer-actions"><button class="primary" :disabled="saving || !html" @click="save">{{ saving ? "Saving…" : "Save to my art" }}</button>
        <button @click="$emit('close')">Cancel</button></div>
      <p class="muted small">Saved as a .txt file in your text-art folder. It shows instantly at startup, in every terminal.</p>
    </aside>
  </div>`,
};
