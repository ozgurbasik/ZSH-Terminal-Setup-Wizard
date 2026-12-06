import * as api from "../api.js";
import PromptLines from "./PromptLines.js";

// Drawer listing the themes that came with oh-my-posh, previewed a page at a time.
const PAGE = 18;

export default {
  components: { PromptLines },
  props: { list: Array, catalog: Object, folder: String },
  emits: ["close", "pick"],
  data() { return { q: "", shown: PAGE, page: PAGE, themes: {}, failed: {} }; },
  computed: {
    filtered() {
      const q = this.q.trim().toLowerCase();
      return (this.list || []).filter((t) => !q || t.label.toLowerCase().includes(q) || t.file.toLowerCase().includes(q));
    },
    visible() { return this.filtered.slice(0, this.shown); },
  },
  watch: { visible: { handler() { this.fetchVisible(); }, immediate: true } },
  mounted() { window.addEventListener("keydown", this.onKey); },
  unmounted() { window.removeEventListener("keydown", this.onKey); },
  methods: {
    onKey(e) { if (e.key === "Escape") this.$emit("close"); },
    async fetchVisible() {
      for (const t of this.visible) {
        if (t.id in this.themes || this.failed[t.id]) continue;
        this.themes[t.id] = null;
        api.loadTheme(t.id).then((r) => { this.themes[t.id] = r.theme; })
          .catch(() => { this.failed[t.id] = true; delete this.themes[t.id]; });
      }
    },
  },
  template: `
  <div class="drawer-wrap">
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer wide" role="dialog" aria-label="oh-my-posh themes">
      <button class="drawer-close" @click="$emit('close')" aria-label="Close">✕</button>
      <h3 class="plain">oh-my-posh themes</h3>
      <p class="muted small">{{ list.length }} themes came with your oh-my-posh install<span v-if="folder"> (<code>{{ folder }}</code>)</span>.
        Pick one to start from. Nothing changes until you save.</p>
      <div class="search" style="margin:12px 0 14px"><span aria-hidden="true">⌕</span><input v-model="q" placeholder="Search themes" aria-label="Search themes"></div>
      <div class="tbrowse">
        <button v-for="(t, i) in visible" :key="t.id" class="tcard" :style="{ animationDelay: Math.min(i, 12) * 0.03 + 's' }" @click="$emit('pick', t)">
          <div class="tprev">
            <PromptLines v-if="themes[t.id]" :theme="themes[t.id]" :catalog="catalog" />
            <div v-else-if="failed[t.id]" class="muted small">Can't preview this one</div>
            <div v-else class="sk" style="height:14px;width:80%"></div>
          </div>
          <span class="tname">{{ t.label }}</span>
        </button>
      </div>
      <p v-if="!filtered.length" class="muted">No theme matches “{{ q }}”.</p>
      <button v-if="filtered.length > shown" @click="shown += page" style="margin-top:12px">Show more ({{ filtered.length - shown }} left)</button>
    </aside>
  </div>`,
};
