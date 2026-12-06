import * as api from "../api.js";
import { store, queue, unqueue, showToast } from "../store.js";
import { ansiToHtml } from "../ansi.js";
import ArtThumb from "../components/ArtThumb.js";
import GiphyDrawer from "../components/GiphyDrawer.js";
import BannerDrawer from "../components/BannerDrawer.js";

const KINDS = [
  { id: "gif", label: "GIF", ico: "🎞" },
  { id: "image", label: "Image", ico: "🖼" },
  { id: "text", label: "Text art", ico: "🔤" },
];
const SIZES = [{ v: 30, l: "Small (30 columns)" }, { v: 40, l: "Medium (40 columns)" }, { v: 60, l: "Large (60 columns)" }, { v: 0, l: "Full width" }];
const WHEN = [{ v: "new", l: "New terminal windows (not in editors or SSH)" }, { v: "login", l: "Only the first terminal after the computer starts" },
  { v: "always", l: "Every new shell, everywhere" }];
const remembered = { tab: "mine", kind: null };

export default {
  components: { ArtThumb, GiphyDrawer, BannerDrawer },
  data() {
    return {
      kinds: KINDS, sizes: SIZES, whens: WHEN, tab: remembered.tab, ov: null, error: "",
      kind: remembered.kind, draft: null, saveState: "", saveTimer: null, poll: null, known: null, fresh: new Set(),
      link: "", busy: "", dragging: false, giphy: false, banner: false, preview: { src: "", html: "" }, replaceOld: true, copied: "",
    };
  },
  async mounted() {
    await this.load(true);
    this.poll = setInterval(() => this.load(false), 4000);
  },
  beforeUnmount() { clearInterval(this.poll); clearTimeout(this.saveTimer); },
  computed: {
    store: () => store,
    lib() { return this.ov ? this.ov.library[this.kind] || [] : []; },
    pendingIdx() { return store.pending.findIndex((c) => c.op === "startup_art.on" || c.op === "startup_art.off"); },
    enabled() {
      const i = this.pendingIdx;
      return i >= 0 ? store.pending[i].op === "startup_art.on" : !!(this.ov && this.ov.enabled);
    },
    ready() { return !!(this.draft && (this.draft.file || this.draft.random)); },
    term() { return this.ov ? this.ov.terminal : null; },
    compat() {
      const t = this.term; if (!t) return null;
      if (this.draft && this.draft.kind === "text") return { ok: true, text: "Text art works in every terminal." };
      if (!t.chafa) return { ok: false, text: "GIFs and images are drawn by a small tool called chafa, which isn't installed yet. Install it with brew install chafa (macOS) or sudo apt install chafa (Linux). Text art works without it." };
      if (t.quality === "full") return { ok: true, text: `${t.name} can show real pictures, so your art will look sharp, and GIFs play.` };
      if (t.quality === "good") return { ok: true, text: `${t.name} shows pictures well. GIFs play.` };
      return { ok: true, text: `${t.name} will draw your art with small colored blocks. It's recognisable, and GIFs still play, but it looks pixelated. For sharp pictures use iTerm2, WezTerm, kitty or Ghostty.` };
    },
    previewWidth() { const s = this.draft ? this.draft.size : 40; return s === 0 ? "100%" : Math.min(100, Math.round((s / 80) * 100)) + "%"; },
  },
  watch: {
    tab(t) { remembered.tab = t; },
    kind(k) { remembered.kind = k; },
  },
  methods: {
    async load(first) {
      try {
        const ov = await api.art();
        if (this.known) {
          for (const k of ["gif", "image", "text"]) for (const it of ov.library[k]) {
            if (!this.known.has(k + "/" + it.name)) { this.fresh.add(k + "/" + it.name); setTimeout(() => this.fresh.delete(k + "/" + it.name), 2500); }
          }
        }
        this.known = new Set(["gif", "image", "text"].flatMap((k) => ov.library[k].map((it) => k + "/" + it.name)));
        this.ov = ov;
        if (first) {
          this.draft = { ...ov.settings };
          if (!this.kind) this.kind = ov.settings.file ? ov.settings.kind : (ov.library.gif.length ? "gif" : ov.library.text.length ? "text" : ov.library.image.length ? "image" : "gif");
          this.refreshPreview();
        }
        this.error = "";
      } catch (e) { if (first) this.error = e.message; }
    },
    async refreshPreview() {
      const d = this.draft; this.preview = { src: "", html: "" };
      if (!d || !d.file) return;
      try {
        if (d.kind === "text") this.preview = { src: "", html: ansiToHtml(await api.artText(d.file)) };
        else {
          const it = (this.ov.library[d.kind] || []).find((x) => x.name === d.file);
          this.preview = { src: await api.artBlobUrl(d.kind, d.file, it && it.mtime), html: "" };
        }
      } catch (e) { /* file vanished: the list refresh shows it */ }
    },
    pick(item) {
      this.draft = { ...this.draft, kind: this.kind, file: item.name, random: false };
      this.refreshPreview(); this.saveSoon();
    },
    change(field, value) {
      this.draft = { ...this.draft, [field]: value };
      if (field === "random" && value) this.draft.kind = this.kind;
      this.saveSoon();
    },
    saveSoon() {
      clearTimeout(this.saveTimer);
      if (!this.ready) return;
      this.saveState = "saving";
      this.saveTimer = setTimeout(async () => {
        try { const r = await api.saveArtSettings(this.draft); this.ov.settings = r.settings; this.saveState = "saved"; }
        catch (e) { this.saveState = ""; showToast(e.message, "error"); }
      }, 350);
    },
    toggleEnabled() {
      if (this.pendingIdx >= 0) unqueue(this.pendingIdx);
      const want = !this.enabled;
      if (want === !!this.ov.enabled) return; // back to the saved state
      if (want) {
        if (!this.ready) { showToast("Pick a piece of art first.", "warn"); return; }
        const replace = this.replaceOld ? this.ov.existing.map((x) => x.index) : [];
        queue({ op: "startup_art.on", replace });
      } else queue({ op: "startup_art.off" });
    },
    async uploadFiles(files) {
      for (const f of files) {
        this.busy = "upload";
        try { const r = await api.uploadArt(f, this.kind); await this.added(r); }
        catch (e) { showToast(`${f.name}: ${e.message}`, "error"); }
      }
      this.busy = "";
    },
    onDrop(e) { this.dragging = false; this.uploadFiles([...e.dataTransfer.files]); },
    onPickFile(e) { this.uploadFiles([...e.target.files]); e.target.value = ""; },
    async fromLink() {
      const u = this.link.trim(); if (!u) return;
      this.busy = "link";
      try { const r = await api.downloadArt(u); this.link = ""; await this.added(r); }
      catch (e) { showToast(e.message, "error"); }
      finally { this.busy = ""; }
    },
    async added(r) {
      await this.load(false);
      this.kind = r.kind;
      this.pick({ name: r.name });
      showToast(`Added ${r.name} to your ${r.kind === "text" ? "text art" : r.kind === "gif" ? "GIFs" : "images"}.`);
    },
    async onGiphyAdded(r) { this.giphy = false; await this.added(r); },
    async onBannerAdded(r) { this.banner = false; await this.added(r); },
    async remove(item) {
      if (!confirm(`Delete ${item.name}?`)) return;
      try { await api.deleteArt(this.kind, item.name); await this.load(false); }
      catch (e) { showToast(e.message, "error"); }
    },
    async importLine(x) {
      try { const r = await api.importArt(x.index); await this.added(r); }
      catch (e) { showToast(e.message, "error"); }
    },
    async copy(p) {
      try { await navigator.clipboard.writeText(p); this.copied = p; setTimeout(() => { this.copied = ""; }, 1600); }
      catch (e) { showToast("Couldn't copy. Select the path and copy it by hand.", "warn"); }
    },
    count(k) { return this.ov ? this.ov.library[k].length : 0; },
  },
  template: `
  <section class="art">
    <div class="screen-head">
      <h1>Startup art</h1>
      <p class="muted">A GIF, picture or text banner that greets you when a new terminal opens.</p>
    </div>
    <div class="toolbar">
      <div class="tabs" role="tablist">
        <button class="tab" role="tab" :class="{ act: tab === 'mine' }" :aria-selected="tab === 'mine'" @click="tab = 'mine'">My art</button>
        <button class="tab" role="tab" :class="{ act: tab === 'get' }" :aria-selected="tab === 'get'" @click="tab = 'get'">✦ Get art guide</button>
      </div>
    </div>
    <div v-if="error" class="error">{{ error }}</div>
    <div v-if="!ov && !error" class="split"><div><div v-for="i in 3" class="sk" style="height:90px"></div></div><div class="sk" style="height:260px"></div></div>

    <Transition name="screen" mode="out-in">
    <div v-if="ov && tab === 'mine'" key="mine" class="split art-split">
      <div>
        <div class="kindseg" role="tablist" aria-label="Art type">
          <button v-for="k in kinds" :key="k.id" role="tab" :class="{ act: kind === k.id }" :aria-selected="kind === k.id" @click="kind = k.id">
            <span aria-hidden="true">{{ k.ico }}</span> {{ k.label }} <span class="tcount">{{ count(k.id) }}</span></button>
        </div>

        <div class="lib">
          <div class="drop" :class="{ over: dragging, busy: busy === 'upload' }" @dragover.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="onDrop">
            <label class="droplabel"><input type="file" multiple :accept="kind === 'text' ? '.txt,.ans,.asc,text/plain' : 'image/gif,image/png,image/jpeg,image/webp'" @change="onPickFile">
              <span class="big" aria-hidden="true">⤓</span><b>{{ busy === 'upload' ? "Adding…" : "Drop files here" }}</b><span class="muted small">or click to choose</span></label>
          </div>
          <button v-if="kind === 'gif'" class="tile-action" @click="giphy = true"><span class="big" aria-hidden="true">⌕</span><b>Search Giphy</b><span class="muted small">find a GIF</span></button>
          <button v-if="kind === 'text'" class="tile-action" @click="banner = true"><span class="big" aria-hidden="true">Aa</span><b>Make a banner</b><span class="muted small">from any text</span></button>
          <ArtThumb v-for="it in lib" :key="kind + it.name + it.mtime" :kind="kind" :item="it"
                    :selected="draft && draft.kind === kind && draft.file === it.name && !draft.random" :is-new="fresh.has(kind + '/' + it.name)"
                    @pick="pick" @remove="remove" />
        </div>
        <form class="addform" @submit.prevent="fromLink">
          <input v-model="link" placeholder="…or paste a link to a GIF, image or Giphy page" aria-label="Link to art">
          <button :disabled="busy === 'link' || !link.trim()">{{ busy === 'link' ? "Downloading…" : "Add from link" }}</button>
        </form>
        <div class="watching"><span class="pulse" aria-hidden="true"></span>Watching <code>{{ ov.folders[kind] }}</code>. Files you save there show up here automatically.</div>

        <div v-if="ov.existing.length" class="existing">
          <h2>Startup lines already in your .zshrc</h2>
          <ul class="rows">
            <li v-for="x in ov.existing" :key="x.index">
              <code class="grow">{{ x.text }}</code>
              <button v-if="x.file_exists" class="small-btn" @click="importLine(x)">Import {{ x.file }}</button>
              <span v-else-if="x.file" class="badge warn">{{ x.file }} not found</span>
            </li>
          </ul>
          <label class="check-row"><input type="checkbox" v-model="replaceOld"> When I turn on startup art, comment out these lines so the art doesn't show twice</label>
        </div>
      </div>

      <div class="art-side">
        <div class="term preview-term">
          <div class="bar"><i></i><i></i><i></i></div>
          <div class="body">
            <Transition name="fade-swap" mode="out-in">
              <img v-if="preview.src && !draft.random" :key="preview.src" :src="preview.src" class="art-img" :style="{ width: previewWidth }" alt="Selected art">
              <pre v-else-if="preview.html && !draft.random" :key="draft.file" class="banner" v-html="preview.html"></pre>
              <div v-else-if="draft && draft.random" key="r" class="muted small">🎲 A random {{ draft.kind === 'text' ? 'text art' : draft.kind }} from your folder each time</div>
              <div v-else key="none" class="muted small">Pick some art on the left to preview it here.</div>
            </Transition>
            <div class="line"><span class="prompt-sym">❯</span><span class="typed" :key="draft && draft.file">git status</span><span class="caret"></span></div>
          </div>
        </div>

        <div class="panel settings">
          <div class="row">
            <span><b>Show startup art</b><br><span class="muted small">{{ enabled ? "On" : "Off" }}{{ pendingIdx >= 0 ? " (not saved yet: Review & save)" : "" }}</span></span>
            <button class="toggle" :class="{ on: enabled }" role="switch" :aria-checked="enabled ? 'true' : 'false'" aria-label="Show startup art" @click="toggleEnabled"></button>
          </div>
          <div class="row"><span>When it plays</span>
            <select :value="draft.when" @change="change('when', $event.target.value)"><option v-for="w in whens" :value="w.v">{{ w.l }}</option></select></div>
          <div v-if="draft.kind !== 'text'" class="row"><span>Size</span>
            <select :value="draft.size" @change="change('size', +$event.target.value)"><option v-for="s in sizes" :value="s.v">{{ s.l }}</option></select></div>
          <div v-if="draft.kind === 'gif'" class="row"><span>Play GIF for</span>
            <select :value="draft.duration" @change="change('duration', +$event.target.value)"><option v-for="d in [1, 2, 3, 5, 8]" :value="d">{{ d }} second{{ d > 1 ? "s" : "" }}</option></select></div>
          <label class="row check-row"><span>Random pick from my {{ kind === 'text' ? 'text art' : kind === 'gif' ? 'GIFs' : 'images' }} each time</span>
            <input type="checkbox" :checked="draft.random" @change="change('random', $event.target.checked)"></label>
          <div class="savestate" aria-live="polite"><span v-if="saveState === 'saving'" class="muted small">Saving…</span>
            <span v-else-if="saveState === 'saved'" class="ok small">✓ Settings saved</span></div>
        </div>
        <div v-if="compat" class="notice" :class="compat.ok ? 'info' : 'warn'"><span aria-hidden="true">{{ compat.ok ? "✦" : "⚠" }}</span><div>{{ compat.text }}</div></div>
      </div>
    </div>

    <div v-else-if="ov && tab === 'get'" key="get" class="guide">
      <div class="steps">
        <div class="step"><span class="n">1</span><b>Find something you like</b><p class="muted">Use one of the sites below, search Giphy right here, or make a text banner.</p></div>
        <div class="step"><span class="n">2</span><b>Save it to the right folder</b><p class="muted">Click <i>Copy path</i> and paste it into your browser's "Save as" dialog. You can also drop files onto My art.</p></div>
        <div class="step"><span class="n">3</span><b>It shows up in My art</b><p class="muted">The wizard picks up new files automatically. Select one and turn on startup art.</p></div>
      </div>
      <div class="cols">
        <div v-for="col in ov.sites.columns" :key="col.kind" class="col">
          <h3><span aria-hidden="true">{{ col.icon }}</span> {{ col.title }}</h3>
          <div class="folder"><code>{{ ov.folders[col.kind] }}</code><button class="small-btn" @click="copy(ov.folders[col.kind])">{{ copied === ov.folders[col.kind] ? "Copied ✓" : "Copy path" }}</button></div>
          <a v-for="s in col.sites" :key="s.url" class="site" :href="s.url" target="_blank" rel="noopener noreferrer">
            <b>{{ s.name }} <span aria-hidden="true">↗</span></b><span>{{ s.note }}</span></a>
          <button v-if="col.kind === 'gif'" class="site builtin" @click="tab = 'mine'; kind = 'gif'; giphy = true"><b>Search Giphy here <span aria-hidden="true">✦</span></b><span>Needs a free API key. The wizard shows you how.</span></button>
          <button v-if="col.kind === 'text'" class="site builtin" @click="tab = 'mine'; kind = 'text'; banner = true"><b>Built-in banner maker <span aria-hidden="true">✦</span></b><span>Type any text and pick a font and colors. No website needed.</span></button>
          <p class="muted small">{{ col.tip }}</p>
        </div>
      </div>
      <p class="muted small">Check each site's license before you share art you downloaded.</p>
    </div>
    </Transition>

    <GiphyDrawer v-if="giphy" :has-key="ov.giphy_key" :key-url="ov.sites.giphy_key_url" @close="giphy = false" @added="onGiphyAdded" @key-saved="load(false)" />
    <BannerDrawer v-if="banner" :fonts="ov.fonts" :colors="ov.colors" @close="banner = false" @added="onBannerAdded" />
  </section>`,
};
