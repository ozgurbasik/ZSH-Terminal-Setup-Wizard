import * as api from "../api.js";

export default {
  props: { hasKey: Boolean, keyUrl: String },
  emits: ["close", "added", "key-saved"],
  data() { return { key: "", q: "", items: [], total: 0, loading: false, error: "", saving: "", keyError: "" }; },
  mounted() { document.addEventListener("keydown", this.onKey); this.$nextTick(() => { const i = this.$el.querySelector("input"); if (i) i.focus(); }); },
  beforeUnmount() { document.removeEventListener("keydown", this.onKey); },
  methods: {
    onKey(e) { if (e.key === "Escape") this.$emit("close"); },
    async saveKey() {
      this.keyError = "";
      try { await api.giphyKey(this.key.trim()); this.key = ""; this.$emit("key-saved"); }
      catch (e) { this.keyError = e.message; }
    },
    async search(more) {
      if (!this.q.trim()) return;
      this.loading = true; this.error = "";
      try {
        const r = await api.giphySearch(this.q, more ? this.items.length : 0);
        this.items = more ? this.items.concat(r.items) : r.items; this.total = r.total;
      } catch (e) { this.error = e.message; }
      finally { this.loading = false; }
    },
    async add(g) {
      this.saving = g.id;
      try { const r = await api.downloadArt(g.gif); this.$emit("added", r); }
      catch (e) { this.error = e.message; }
      finally { this.saving = ""; }
    },
  },
  template: `
  <div class="drawer-wrap">
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer wide" role="dialog" aria-modal="true" aria-label="Search Giphy">
      <button class="drawer-close" aria-label="Close" @click="$emit('close')">✕</button>
      <h3 class="plain">Search Giphy</h3>
      <template v-if="!hasKey">
        <p>Giphy search needs a free API key. It takes a minute:</p>
        <ol class="how">
          <li>Open the <a :href="keyUrl" target="_blank" rel="noopener noreferrer">Giphy developer dashboard ↗</a> and sign in.</li>
          <li>Click <b>Create an API key</b>, choose <b>API</b>, and give it any name.</li>
          <li>Copy the key and paste it here.</li>
        </ol>
        <form class="addform" @submit.prevent="saveKey">
          <input v-model="key" placeholder="Paste your Giphy API key" aria-label="Giphy API key" autocomplete="off">
          <button class="primary">Save key</button>
        </form>
        <p v-if="keyError" class="error">{{ keyError }}</p>
        <p class="muted small">The key is stored in your private secrets file (only you can read it) and is never shown again.</p>
      </template>
      <template v-else>
        <form class="addform" @submit.prevent="search(false)">
          <input v-model="q" placeholder="cats, retro, space, pixel…" aria-label="Search GIFs">
          <button class="primary" :disabled="loading">Search</button>
        </form>
        <p v-if="error" class="error">{{ error }}</p>
        <div class="gifgrid">
          <button v-for="g in items" :key="g.id" class="gif" :title="g.title" :disabled="!!saving" @click="add(g)">
            <img :src="g.preview" :alt="g.title" loading="lazy">
            <span class="over">{{ saving === g.id ? "Saving…" : "+ Add" }}</span>
          </button>
        </div>
        <div v-if="loading" class="gifgrid"><div v-for="i in 8" class="sk" style="height:110px"></div></div>
        <div v-if="items.length && items.length < total" class="more"><button :disabled="loading" @click="search(true)">More</button></div>
        <p class="muted small attribution">Powered by GIPHY</p>
      </template>
    </aside>
  </div>`,
};
