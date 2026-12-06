import { reactive, toRaw } from "../../vendor/vue.esm-browser.prod.js";
import { store, showToast, refreshWarnings } from "../store.js";
import * as api from "../api.js";
import { ansiToHtml } from "../ansi.js";
import * as omp from "../omp.js";
import PromptLines from "../components/PromptLines.js";
import ColorField from "../components/ColorField.js";
import ThemeBrowser from "../components/ThemeBrowser.js";

// Nerd Font cap glyphs (rounded, arrow, slants, flame) and "" for none.
const LEADING = ["\ue0b6", "\ue0b2", "\ue0ba", "\ue0be", "\ue0c2", "\ue0d4", ""];
const TRAILING = ["\ue0b4", "\ue0b0", "\ue0bc", "\ue0b8", "\ue0c0", "\ue0d2", ""];
const POWERLINE = ["\ue0b0", "\ue0b4", "\ue0bc", "\ue0b8", "\ue0c0", "\ue0c6"];
const SHAPES = [
  { id: "powerline", label: "Arrow", ico: "▶" },
  { id: "diamond", label: "Rounded", ico: "⬭" },
  { id: "plain", label: "Text only", ico: "Aa" },
];
const LAYOUTS = [
  { id: "one", label: "One line", ico: "⎯" },
  { id: "two", label: "Two lines", ico: "☰" },
  { id: "split", label: "Left + right", ico: "⇆" },
];

// The draft and its history survive the screen re-mounting (after a save, or
// visiting another screen), so work in progress is never lost by navigating.
const mem = reactive({ draft: null, meta: null, undo: [], redo: [], sel: null, tab: "visual", dirty: false });
let lastKey = null, lastAt = 0;
const ids = new WeakMap();
let nextId = 1;
const segId = (s) => { const r = toRaw(s); if (!ids.has(r)) ids.set(r, nextId++); return ids.get(r); };

export default {
  components: { PromptLines, ColorField, ThemeBrowser },
  data() {
    return {
      mem, ov: null, error: "", gallery: {}, exact: null, exactError: "", exactBusy: false, browsing: false,
      fresh: null, dragFrom: null, dragOver: null, jsonText: "", jsonError: "", jsonFocused: false,
      saving: null, saveBusy: false, addAll: false, propKey: "", propVal: "",
      shapes: SHAPES, layouts: LAYOUTS, leading: LEADING, trailing: TRAILING, powerline: POWERLINE,
      symbols: omp.PROMPT_SYMBOLS,
    };
  },
  async mounted() {
    window.addEventListener("keydown", this.onKey);
    try {
      this.ov = await api.theme();
    } catch (e) {
      this.error = e.message;
      return;
    }
    if (!mem.draft) {
      const a = this.ov.active;
      await this.open(a && a.exists ? "active" : "bundled:clean-detailed.omp.json", true);
    }
    this.syncJson();
    this.loadGallery();
    this.scheduleExact(0);
  },
  unmounted() {
    window.removeEventListener("keydown", this.onKey);
    clearTimeout(this.exactTimer);
  },
  computed: {
    store: () => store,
    catalog() { const m = {}; for (const s of (this.ov ? this.ov.segments : [])) m[s.type] = s; return m; },
    groups() {
      const g = {};
      for (const s of (this.ov ? this.ov.segments : [])) (g[s.group] = g[s.group] || []).push(s);
      return g;
    },
    quickAdd() { return ["path", "git", "time", "python", "node", "status", "executiontime", "battery"].map((t) => this.catalog[t]).filter(Boolean); },
    selParts() { return mem.sel ? mem.sel.split(":").map(Number) : null; },
    seg() {
      const p = this.selParts;
      if (!p || !mem.draft) return null;
      const b = mem.draft.blocks[p[0]];
      return (b && b.segments && b.segments[p[1]]) || null;
    },
    segEntry() { return this.seg ? this.catalog[this.seg.type] : null; },
    layout() { return mem.draft ? omp.layoutOf(mem.draft) : "one"; },
    symbol() { return mem.draft ? omp.currentSymbol(mem.draft) : null; },
    galleryItems() {
      if (!this.ov) return [];
      const out = [];
      const a = this.ov.active;
      if (a && a.exists) out.push({ id: "active", label: a.name.replace(/\.omp\.json$/, ""), tag: "current" });
      for (const t of this.ov.themes.mine) if (!(a && a.source === "mine" && a.name === t.file)) out.push({ ...t, tag: "yours" });
      for (const t of this.ov.themes.bundled) if (!(a && a.source === "bundled" && a.name === t.file)) out.push({ ...t, tag: "" });
      return out;
    },
    pendingTheme() { return store.pending.find((c) => c.op === "theme.omp_set") || null; },
    exactLines() {
      if (!this.exact) return null;
      return (this.exact.primary || "").replace(/^\n+/, "").split("\n").map((l) => ansiToHtml(l));
    },
    exactRight() { return this.exact && this.exact.right ? ansiToHtml(this.exact.right) : ""; },
    exactTransient() { return this.exact && this.exact.transient && mem.draft.transient_prompt ? ansiToHtml(this.exact.transient) : ""; },
    activeZshTheme() {
      const t = this.ov && this.ov.zsh_theme;
      return t && !t.commented && t.name ? t.name : null;
    },
    canUndo() { return mem.undo.length > 0; },
    canRedo() { return mem.redo.length > 0; },
    props() { return this.seg && this.seg.properties ? Object.entries(this.seg.properties) : []; },
  },
  watch: {
    "mem.draft": { deep: true, handler() { this.scheduleExact(); if (mem.tab === "json" && !this.jsonFocused) this.syncJson(); } },
  },
  methods: {
    segId,
    blockName(bi) { return omp.blockName(mem.draft, bi); },
    segLabel(s) { return omp.segLabel(s, this.catalog); },
    segIcon(s) { return omp.segIcon(s, this.catalog); },
    swatch(s) {
      const c = s.style === "plain" || !s.background || s.background === "transparent" ? s.foreground : s.background;
      return omp.resolveColor(c, mem.draft, {}) || "var(--muted)";
    },

    // --- loading -------------------------------------------------------------
    async open(id, quiet) {
      if (!quiet && mem.dirty && !confirm("Discard your unsaved changes to this theme?")) return;
      try {
        const r = await api.loadTheme(id);
        mem.draft = r.theme;
        mem.meta = { id: r.id, label: r.label, file: r.file, source: r.source, writable: r.writable };
        mem.undo = []; mem.redo = []; mem.dirty = false; mem.sel = null; lastKey = null;
        this.syncJson();
        const first = (mem.draft.blocks || []).findIndex((b) => (b.segments || []).length);
        if (first >= 0) mem.sel = `${first}:0`;
        if (!quiet) showToast(`Loaded ${r.label}`);
      } catch (e) {
        showToast(e.message, "warn");
      }
    },
    loadGallery() {
      for (const t of this.galleryItems) {
        if (t.id in this.gallery) continue;
        this.gallery[t.id] = null;
        api.loadTheme(t.id).then((r) => { this.gallery[t.id] = r.theme; }).catch(() => {});
      }
    },
    pickOfficial(t) { this.browsing = false; this.open(t.id); },
    importFile(e) {
      const f = e.target.files && e.target.files[0];
      e.target.value = "";
      if (!f) return;
      if (mem.dirty && !confirm("Discard your unsaved changes to this theme?")) return;
      f.text().then((text) => {
        let t;
        try { t = JSON.parse(text); } catch (err) { showToast("That file isn't valid JSON. Only .omp.json themes can be imported.", "warn"); return; }
        if (!t || !Array.isArray(t.blocks)) { showToast("That file has no 'blocks', so it isn't an oh-my-posh theme.", "warn"); return; }
        mem.draft = t;
        mem.meta = { id: null, label: f.name.replace(/\.(omp\.)?json$/i, ""), file: f.name, source: "import", writable: false };
        mem.undo = []; mem.redo = []; mem.dirty = true; mem.sel = null; lastKey = null;
        this.syncJson();
        showToast(`Imported ${f.name}. Save it to keep it.`);
      });
    },
    exportFile() {
      const blob = new Blob([JSON.stringify(mem.draft, null, 2) + "\n"], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = (mem.meta && mem.meta.file) || "theme.omp.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    },

    // --- editing + history ---------------------------------------------------
    // Typing into one field within 1.5s counts as one undo step.
    mutate(fn, key) {
      const now = Date.now();
      if (!(key && key === lastKey && now - lastAt < 1500)) {
        mem.undo.push(JSON.stringify(mem.draft));
        if (mem.undo.length > 100) mem.undo.shift();
        mem.redo = [];
      }
      lastKey = key || null; lastAt = now;
      fn(mem.draft);
      mem.dirty = true;
    },
    undo() {
      if (!mem.undo.length) return;
      mem.redo.push(JSON.stringify(mem.draft));
      mem.draft = JSON.parse(mem.undo.pop());
      lastKey = null; mem.dirty = true; this.fixSel(); this.syncJson();
    },
    redo() {
      if (!mem.redo.length) return;
      mem.undo.push(JSON.stringify(mem.draft));
      mem.draft = JSON.parse(mem.redo.pop());
      lastKey = null; mem.dirty = true; this.fixSel(); this.syncJson();
    },
    fixSel() { if (!this.seg) mem.sel = null; },
    onKey(e) {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || "");
      if (typing || !(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "z") return;
      e.preventDefault();
      if (e.shiftKey) this.redo(); else this.undo();
    },
    setSeg(field, value, key) {
      const seg = this.seg;
      this.mutate(() => {
        if (value === undefined || value === "") delete seg[field];
        else seg[field] = value;
      }, key || `${mem.sel}:${field}`);
    },
    setStyle(style) { const seg = this.seg; this.mutate(() => omp.applyStyle(seg, style)); },
    setProp(k, v) { const seg = this.seg; this.mutate(() => { seg.properties = { ...(seg.properties || {}), [k]: v }; }, `${mem.sel}:prop:${k}`); },
    delProp(k) {
      const seg = this.seg;
      this.mutate(() => { const p = { ...seg.properties }; delete p[k]; if (Object.keys(p).length) seg.properties = p; else delete seg.properties; });
    },
    addProp() {
      const k = this.propKey.trim();
      if (!/^[A-Za-z_]\w*$/.test(k)) { showToast("Option names use letters, digits and _ only.", "warn"); return; }
      let v = this.propVal.trim();
      if (v === "true" || v === "false") v = v === "true";
      else if (v !== "" && !isNaN(+v)) v = +v;
      this.setProp(k, v);
      this.propKey = ""; this.propVal = "";
    },
    propInput(k, old, e) {
      const raw = e.target.value;
      this.setProp(k, typeof old === "number" ? (raw === "" || isNaN(+raw) ? raw : +raw) : raw);
    },
    insertPlaceholder(ph) {
      const el = this.$refs.tpl;
      const cur = String(this.seg.template ?? "");
      const at = el && typeof el.selectionStart === "number" ? el.selectionStart : cur.length;
      const ins = `{{ ${ph} }}`;
      this.setSeg("template", cur.slice(0, at) + ins + cur.slice(at), `${mem.sel}:template`);
      this.$nextTick(() => { if (el) { el.focus(); el.setSelectionRange(at + ins.length, at + ins.length); } });
    },
    select(key) { mem.sel = key; },
    flash(key) { this.fresh = key; clearTimeout(this.freshTimer); this.freshTimer = setTimeout(() => { this.fresh = null; }, 900); },

    addSegment(entry) {
      let bi, si;
      const sym = omp.symbolSegment(mem.draft);
      if (this.selParts && this.seg && !(sym && sym.bi === this.selParts[0] && sym.si === this.selParts[1])) {
        [bi, si] = [this.selParts[0], this.selParts[1] + 1];
      } else {
        bi = Math.max(0, (mem.draft.blocks || []).findIndex((b) => b.alignment !== "right" && b.type !== "rprompt"));
        if (sym && sym.bi === bi) si = sym.si;
        else si = ((mem.draft.blocks[bi] || {}).segments || []).length;
      }
      this.mutate((d) => {
        if (!d.blocks.length) d.blocks.push({ type: "prompt", alignment: "left", segments: [] });
        const b = d.blocks[bi];
        b.segments = b.segments || [];
        b.segments.splice(si, 0, omp.newSegment(entry));
      });
      mem.sel = `${bi}:${si}`;
      this.flash(mem.sel);
    },
    removeSeg() {
      const [bi, si] = this.selParts;
      this.mutate((d) => { d.blocks[bi].segments.splice(si, 1); });
      const n = mem.draft.blocks[bi].segments.length;
      mem.sel = n ? `${bi}:${Math.min(si, n - 1)}` : null;
    },
    duplicateSeg() {
      const [bi, si] = this.selParts;
      this.mutate((d) => { d.blocks[bi].segments.splice(si + 1, 0, omp.clone(d.blocks[bi].segments[si])); });
      mem.sel = `${bi}:${si + 1}`;
      this.flash(mem.sel);
    },
    moveSeg(dir) {
      const [bi, si] = this.selParts;
      const segs = mem.draft.blocks[bi].segments;
      const j = si + dir;
      if (j < 0 || j >= segs.length) return;
      this.mutate(() => { const [s] = segs.splice(si, 1); segs.splice(j, 0, s); });
      mem.sel = `${bi}:${j}`;
    },
    // Drag and drop in the segment list; a drop on a block header appends to it.
    dragStart(bi, si, e) {
      this.dragFrom = [bi, si];
      if (e.dataTransfer) { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", `${bi}:${si}`); }
    },
    dragEnter(bi, si) { if (this.dragFrom) this.dragOver = `${bi}:${si}`; },
    drop(bi, si) {
      const from = this.dragFrom;
      this.dragFrom = null; this.dragOver = null;
      if (!from) return;
      const [fb, fs] = from;
      if (fb === bi && (fs === si || si === fs + 1)) return;
      let to = si;
      this.mutate((d) => {
        const [s] = d.blocks[fb].segments.splice(fs, 1);
        if (fb === bi && fs < si) to = si - 1;
        d.blocks[bi].segments = d.blocks[bi].segments || [];
        d.blocks[bi].segments.splice(to, 0, s);
      });
      mem.sel = `${bi}:${to}`;
      this.flash(mem.sel);
    },
    dragEnd() { this.dragFrom = null; this.dragOver = null; },

    setLayout(id) {
      if (id === this.layout) return;
      this.mutate((d) => omp.setLayout(d, id));
      mem.sel = null;
    },
    setSymbol(s) { if (s) this.mutate((d) => omp.setSymbol(d, s), "symbol"); },
    toggleTransient() {
      this.mutate((d) => {
        if (d.transient_prompt) delete d.transient_prompt;
        else d.transient_prompt = { background: "transparent", foreground: "#34d399", template: (this.symbol || "❯") + " " };
      });
    },

    // --- JSON tab ------------------------------------------------------------
    syncJson() { this.jsonText = mem.draft ? JSON.stringify(mem.draft, null, 2) : ""; this.jsonError = ""; },
    onJson(e) {
      this.jsonText = e.target.value;
      clearTimeout(this.jsonTimer);
      this.jsonTimer = setTimeout(() => {
        let t;
        try { t = JSON.parse(this.jsonText); } catch (err) { this.jsonError = err.message; return; }
        if (!t || typeof t !== "object" || !Array.isArray(t.blocks)) { this.jsonError = "A theme needs a \"blocks\" list."; return; }
        this.jsonError = "";
        this.mutate(() => { mem.draft = t; }, "json");
        this.fixSel();
      }, 350);
    },
    setTab(t) { mem.tab = t; if (t === "json") this.syncJson(); },

    // --- exact preview -------------------------------------------------------
    scheduleExact(delay = 450) {
      if (!this.ov || !this.ov.omp.installed || !mem.draft) return;
      clearTimeout(this.exactTimer);
      this.exactTimer = setTimeout(() => this.renderExact(), delay);
    },
    async renderExact() {
      const mine = (this.exactSeq = (this.exactSeq || 0) + 1);
      this.exactBusy = true;
      const el = this.$refs.exactBox;
      const m = this.$refs.measure;
      const cw = m && m.getBoundingClientRect().width ? m.getBoundingClientRect().width / 20 : 7.83;
      // Some glyphs draw wider in the browser than oh-my-posh counts them, so
      // the width shrinks by what the last render overflowed.
      const scale = this.widthScale || 1;
      const width = el ? Math.max(40, Math.min(200, Math.floor(((el.clientWidth - 40) / cw) * scale))) : 100;
      try {
        const r = await api.renderTheme(JSON.parse(JSON.stringify(mem.draft)), width);
        if (mine !== this.exactSeq) return;
        if (r.error) { this.exactError = r.error; } else { this.exact = r; this.exactError = ""; }
        await this.$nextTick();
        const lines = [...this.$el.querySelectorAll(".exact-out .xline")];
        const over = Math.max(0, ...lines.map((x) => x.scrollWidth / Math.max(1, x.clientWidth)));
        if (over > 1.01 && scale > 0.6 && !this.refit) {
          this.widthScale = scale / over;
          this.refit = true;
          this.renderExact().finally(() => { this.refit = false; });
          return;
        }
      } catch (e) {
        if (mine === this.exactSeq) this.exactError = e.message;
      } finally {
        if (mine === this.exactSeq) this.exactBusy = false;
      }
    },

    // --- saving --------------------------------------------------------------
    startSave() {
      const m = mem.meta || {};
      const base = (m.label || "my-theme").replace(/\s+/g, "-").toLowerCase();
      this.saving = {
        target: m.writable ? "same" : "mine",
        name: m.source === "mine" || m.source === "import" ? base : base + "-custom",
        use: !(this.ov.active && !this.ov.active.commented && m.id === "active"),
        error: "",
      };
    },
    async doSave() {
      const s = this.saving, m = mem.meta || {};
      this.saveBusy = true; s.error = "";
      const body = { theme: JSON.parse(JSON.stringify(mem.draft)) };
      if (s.target === "same" && m.id === "active") body.target = "active";
      else if (s.target === "same") Object.assign(body, { target: "mine", name: m.file, overwrite: true });
      else Object.assign(body, { target: "mine", name: s.name });
      try {
        const r = await api.saveTheme(body);
        mem.meta = { id: r.id, label: r.name.replace(/\.omp\.json$/, ""), file: r.name, source: r.id === "active" ? "active" : "mine", writable: true };
        mem.dirty = false;
        this.ov.themes = r.themes;
        delete this.gallery[r.id];
        const a = this.ov.active;
        const alreadyActive = a && !a.commented && (r.id === "active" || a.config_path === r.config);
        let queued = false;
        if (s.use && !alreadyActive) {
          store.pending = store.pending.filter((c) => c.op !== "theme.omp_set");
          store.pending.push({ op: "theme.omp_set", config: r.config });
          refreshWarnings();
          queued = true;
        }
        this.saving = null;
        this.loadGallery();
        showToast(queued ? `Saved ${r.name}. Click “Review & save” to switch your prompt to it.`
          : `Saved ${r.name}${r.backup ? " (the old version is backed up)" : ""}. Open a new terminal tab to see it.`);
      } catch (e) {
        s.error = e.message;
      } finally {
        this.saveBusy = false;
      }
    },
    async deleteMine(t) {
      if (!confirm(`Delete your theme ${t.file}? A backup copy is kept.`)) return;
      try {
        const r = await api.deleteTheme(t.id);
        this.ov.themes = r.themes;
        showToast(`Deleted ${t.file}`);
      } catch (e) { showToast(e.message, "warn"); }
    },
    copy(text) { if (navigator.clipboard) navigator.clipboard.writeText(text).then(() => showToast("Copied")); },
  },
  template: `
  <section class="theme-ed">
    <div class="screen-head th-head">
      <div>
        <h1>Prompt theme</h1>
        <p class="muted">The prompt is the line you type commands on. Pick a theme, then change its colors, shapes and the info it shows.
          <span v-if="mem.meta"> Editing <code>{{ mem.meta.file }}</code><span v-if="mem.dirty" class="badge pend" style="margin-left:6px">unsaved</span></span></p>
      </div>
      <div class="th-actions" v-if="mem.draft && ov">
        <label class="btnlike" title="Open an .omp.json file">⇪ Import<input type="file" accept=".json,application/json" @change="importFile" hidden></label>
        <button @click="exportFile" title="Download this theme as .omp.json">⇩ Export</button>
        <button @click="undo" :disabled="!canUndo" title="Undo (⌘Z)" aria-label="Undo">↶</button>
        <button @click="redo" :disabled="!canRedo" title="Redo (⇧⌘Z)" aria-label="Redo">↷</button>
        <button class="primary" @click="startSave">Save theme…</button>
      </div>
    </div>

    <div v-if="error" class="notice warn"><span aria-hidden="true">!</span><div>{{ error }}</div></div>
    <div v-else-if="!ov || !mem.draft" aria-busy="true"><div class="sk" style="height:84px;margin-bottom:14px"></div><div class="sk" style="height:140px"></div></div>
    <template v-else>
      <div v-if="!ov.omp.installed" class="notice warn"><span aria-hidden="true">!</span><div>
        <b>oh-my-posh isn't installed.</b> You can still design a theme here with the quick preview, but your terminal needs oh-my-posh to show it.
        Install it with <code class="cmdline">{{ ov.install.omp }}</code> <button class="link" @click="copy(ov.install.omp)">copy</button></div></div>
      <div v-if="pendingTheme" class="notice info"><span aria-hidden="true">↻</span><div>Your prompt will switch to <code>{{ pendingTheme.config }}</code> when you click <b>Review &amp; save</b>.</div></div>

      <div class="tgallery" role="list" aria-label="Themes">
        <div v-for="(t, i) in galleryItems" :key="t.id" role="listitem" class="tcard" :class="{ on: mem.meta && mem.meta.id === t.id }"
             :style="{ animationDelay: i * 0.05 + 's' }" tabindex="0" @click="open(t.id)" @keydown.enter="open(t.id)">
          <div class="tprev"><PromptLines v-if="gallery[t.id]" :theme="gallery[t.id]" :catalog="catalog" /><div v-else class="sk" style="height:12px;width:70%"></div></div>
          <span class="tname">{{ t.label }} <span v-if="t.tag" class="tag">{{ t.tag }}</span></span>
          <button v-if="t.tag === 'yours'" class="tdel" @click.stop="deleteMine(t)" :aria-label="'Delete ' + t.label">✕</button>
        </div>
        <button v-if="ov.themes.official.length" class="tcard more" @click="browsing = true">
          <span class="plus" aria-hidden="true">＋</span><span class="tname">{{ ov.themes.official.length }} oh-my-posh themes</span>
        </button>
      </div>

      <div class="term tpreview" aria-label="Prompt preview">
        <div class="bar"><i></i><i></i><i></i><span class="tlabel">Live preview · click a segment to edit it</span></div>
        <div class="body">
          <PromptLines :theme="mem.draft" :catalog="catalog" :selected="mem.sel" :fresh="fresh" interactive caret @pick="select" />
        </div>
        <div class="exact" ref="exactBox">
          <span class="measure" ref="measure" aria-hidden="true">MMMMMMMMMMMMMMMMMMMM</span>
          <div class="exact-head">
            <span>Exactly as oh-my-posh draws it</span>
            <span v-if="exactBusy" class="spinner" aria-label="Updating"></span>
            <span v-if="ov.omp.version" class="ver">v{{ ov.omp.version }}</span>
          </div>
          <div v-if="!ov.omp.installed" class="xnote">Install oh-my-posh to see the exact preview.</div>
          <div v-else-if="exactError" class="exact-err">{{ exactError }}</div>
          <div v-else-if="exactLines" class="exact-out" :class="{ stale: exactBusy }">
            <div v-for="(l, i) in exactLines" :key="i" class="xline"><span v-html="l"></span><span class="pfill"></span><span v-if="i === 0 && exactRight" v-html="exactRight"></span></div>
            <div v-if="exactTransient" class="xnote">After a command runs, the old prompt shrinks to: <span class="xinline" v-html="exactTransient"></span></div>
          </div>
        </div>
      </div>

      <div class="kindseg" role="tablist" style="margin-top:16px">
        <button role="tab" :class="{ act: mem.tab === 'visual' }" :aria-selected="mem.tab === 'visual'" @click="setTab('visual')">✎ Visual editor</button>
        <button role="tab" :class="{ act: mem.tab === 'json' }" :aria-selected="mem.tab === 'json'" @click="setTab('json')">{ } JSON</button>
      </div>

      <div v-if="mem.tab === 'json'" class="panel jsonpanel">
        <p class="muted small">The whole theme as oh-my-posh reads it. Edits here update the preview as soon as the JSON is valid. Fields the visual editor doesn't know are kept.</p>
        <textarea class="jsonedit" :value="jsonText" @input="onJson" @focus="jsonFocused = true" @blur="jsonFocused = false" spellcheck="false" aria-label="Theme JSON"></textarea>
        <div v-if="jsonError" class="exact-err">{{ jsonError }}</div>
      </div>

      <div v-else class="tgrid">
        <div class="panel tpanel">
          <h4>Segments <span class="muted">· drag to reorder</span></h4>
          <div v-for="(b, bi) in mem.draft.blocks" :key="bi" class="tblock">
            <div class="bhead" :class="{ over: dragOver === bi + ':end' }" @dragover.prevent="dragEnter(bi, 'end')" @drop.prevent="drop(bi, (b.segments || []).length)">{{ blockName(bi) }}</div>
            <TransitionGroup name="list" tag="ul" class="layers">
              <li v-for="(s, si) in (b.segments || [])" :key="segId(s)" class="layer" draggable="true"
                  :class="{ sel: mem.sel === bi + ':' + si, over: dragOver === bi + ':' + si, dragging: dragFrom && dragFrom[0] === bi && dragFrom[1] === si }"
                  @click="select(bi + ':' + si)" @dragstart="dragStart(bi, si, $event)" @dragend="dragEnd"
                  @dragover.prevent="dragEnter(bi, si)" @drop.prevent="drop(bi, si)" tabindex="0" @keydown.enter="select(bi + ':' + si)">
                <i class="sw" :style="{ background: swatch(s) }"></i>
                <span class="lico" aria-hidden="true">{{ segIcon(s) }}</span>
                <span class="lname">{{ segLabel(s) }}</span>
                <span class="grip" aria-hidden="true">⋮⋮</span>
              </li>
            </TransitionGroup>
            <div v-if="!(b.segments || []).length" class="empty-drop" :class="{ over: dragOver === bi + ':end' }" @dragover.prevent="dragEnter(bi, 'end')" @drop.prevent="drop(bi, 0)">Drop a segment here</div>
          </div>
          <h4 style="margin-top:16px">Add segment</h4>
          <div class="addgrid">
            <button v-for="e in quickAdd" :key="e.type" class="addchip" :title="e.desc" @click="addSegment(e)"><span class="aico">{{ e.icon }}</span>{{ e.label }}</button>
          </div>
          <button class="link small" @click="addAll = !addAll" style="margin-top:8px">{{ addAll ? 'Fewer' : 'All segment types' }} ▾</button>
          <div v-if="addAll" class="addall">
            <div v-for="(list, g) in groups" :key="g"><h5>{{ g }}</h5>
              <button v-for="e in list" :key="e.type" class="addrowbtn" @click="addSegment(e)"><span class="aico">{{ e.icon }}</span><span><b>{{ e.label }}</b><br><span class="muted">{{ e.desc }}</span></span></button>
            </div>
            <p class="muted small">oh-my-posh has many more segment types. Add them in the JSON tab; the list is at <code>{{ ov.install.docs }}</code>.</p>
          </div>
        </div>

        <div class="panel tpanel">
          <Transition name="fade-swap" mode="out-in">
          <div v-if="seg" :key="mem.sel">
            <div class="selhead">
              <h4>Selected: <span class="selname">{{ segIcon(seg) }} {{ segLabel(seg) }}</span></h4>
              <div class="selbtns">
                <button class="mini" @click="moveSeg(-1)" aria-label="Move left" title="Move left">←</button>
                <button class="mini" @click="moveSeg(1)" aria-label="Move right" title="Move right">→</button>
                <button class="mini" @click="duplicateSeg" title="Duplicate" aria-label="Duplicate">⧉</button>
                <button class="mini danger" @click="removeSeg" title="Remove" aria-label="Remove segment">✕</button>
              </div>
            </div>
            <p v-if="segEntry" class="muted small" style="margin-top:0">{{ segEntry.desc }}</p>
            <p v-if="seg.type === 'command'" class="notice warn small">This segment runs a program. The preview never runs it.</p>
            <div class="field">
              <div class="flabel">Shape</div>
              <div class="shapes">
                <button v-for="sh in shapes" :key="sh.id" class="shape" :class="{ on: (seg.style || 'plain') === sh.id }" @click="setStyle(sh.id)"><b>{{ sh.ico }}</b>{{ sh.label }}</button>
              </div>
            </div>
            <ColorField v-if="seg.style && seg.style !== 'plain'" label="Background" :value="seg.background" :palette="mem.draft.palette" @update="setSeg('background', $event)" />
            <ColorField label="Text color" kind="fg" :value="seg.foreground" :palette="mem.draft.palette" allow-none @update="setSeg('foreground', $event)" />
            <div v-if="seg.style === 'diamond'" class="field">
              <div class="flabel">Start and end caps</div>
              <div class="glyphs"><button v-for="g in leading" :key="'l' + g" class="glyph" :class="{ on: (seg.leading_diamond || '') === g }" @click="setSeg('leading_diamond', g || undefined, 'cap')" :aria-label="g ? 'Start cap' : 'No start cap'">{{ g || '∅' }}</button></div>
              <div class="glyphs"><button v-for="g in trailing" :key="'t' + g" class="glyph" :class="{ on: (seg.trailing_diamond || '') === g }" @click="setSeg('trailing_diamond', g || undefined, 'cap')" :aria-label="g ? 'End cap' : 'No end cap'">{{ g || '∅' }}</button></div>
            </div>
            <div v-if="seg.style === 'powerline' || seg.style === 'accordion'" class="field">
              <div class="flabel">Arrow shape</div>
              <div class="glyphs"><button v-for="g in powerline" :key="g" class="glyph" :class="{ on: (seg.powerline_symbol || '') === g }" @click="setSeg('powerline_symbol', g, 'cap')" aria-label="Arrow shape">{{ g }}</button></div>
            </div>
            <div class="field">
              <div class="flabel">Text template</div>
              <input ref="tpl" class="tplin" :value="seg.template ?? ''" @input="setSeg('template', $event.target.value)" spellcheck="false" aria-label="Template">
              <div v-if="segEntry && segEntry.placeholders.length" class="phs">
                <button v-for="ph in segEntry.placeholders" :key="ph[0]" class="ph" :title="ph[0]" @click="insertPlaceholder(ph[0])">+ {{ ph[1] }}</button>
              </div>
              <div class="hint">Text in <code v-pre>{{ }}</code> is filled in by oh-my-posh, such as <code v-pre>{{ .Path }}</code>.</div>
            </div>
            <div class="field">
              <div class="flabel">Options <span class="muted">(properties)</span></div>
              <div v-for="[k, v] in props" :key="k" class="proprow">
                <code class="pk">{{ k }}</code>
                <button v-if="typeof v === 'boolean'" class="toggle" :class="{ on: v }" role="switch" :aria-checked="v" :aria-label="k" @click="setProp(k, !v)"></button>
                <input v-else-if="typeof v !== 'object'" :type="typeof v === 'number' ? 'number' : 'text'" :value="v" @input="propInput(k, v, $event)" :aria-label="k">
                <span v-else class="muted small">edit in JSON</span>
                <button class="mini" @click="delProp(k)" :aria-label="'Remove ' + k">✕</button>
              </div>
              <div class="proprow add">
                <input v-model="propKey" placeholder="name" aria-label="New option name">
                <input v-model="propVal" placeholder="value" aria-label="New option value" @keydown.enter="addProp">
                <button class="mini" @click="addProp" :disabled="!propKey.trim()">Add</button>
              </div>
            </div>
          </div>
          <div v-else class="nosel" key="none">
            <div class="hand" aria-hidden="true">☝</div>
            <p class="muted">Click a segment in the preview or the list to change it.</p>
          </div>
          </Transition>
        </div>

        <div class="panel tpanel">
          <h4>Theme-wide</h4>
          <div class="field">
            <div class="flabel">Layout</div>
            <div class="shapes"><button v-for="l in layouts" :key="l.id" class="shape" :class="{ on: layout === l.id }" @click="setLayout(l.id)"><b>{{ l.ico }}</b>{{ l.label }}</button></div>
          </div>
          <div class="field">
            <div class="flabel">Prompt symbol</div>
            <div class="shapes"><button v-for="s in symbols" :key="s" class="shape sym" :class="{ on: symbol === s }" @click="setSymbol(s)" :aria-label="'Prompt symbol ' + s"><b>{{ s }}</b></button></div>
          </div>
          <div class="field toggle-row">
            <span><b>Short old prompts</b><br><span class="muted small">After each command, shrink the previous prompt to just the symbol.</span></span>
            <button class="toggle" :class="{ on: !!mem.draft.transient_prompt }" role="switch" :aria-checked="!!mem.draft.transient_prompt" aria-label="Short old prompts" @click="toggleTransient"></button>
          </div>
          <div class="field">
            <div class="flabel">Icon font check</div>
            <div v-if="ov.nerd_fonts.length" class="fontok">✓ Found {{ ov.nerd_fonts.slice(0, 2).join(', ') }}<span v-if="ov.nerd_fonts.length > 2"> +{{ ov.nerd_fonts.length - 2 }} more</span>.
              <span class="muted">Set it as your terminal's font so the icons show up.</span></div>
            <div v-else class="fontwarn">No Nerd Font found, so icons will show as boxes in your terminal.
              <template v-if="ov.install.font"><br>Install one: <code class="cmdline">{{ ov.install.font }}</code> <button class="link" @click="copy(ov.install.font)">copy</button></template></div>
          </div>
          <div class="hint">Saved themes go to <code>{{ ov.folders.mine }}</code>. Overwriting keeps a backup in <code>{{ ov.folders.mine }}/.backups</code>.</div>
          <div v-if="activeZshTheme" class="hint" style="margin-top:8px">Your oh-my-zsh theme <code>{{ activeZshTheme }}</code> is turned off when you switch to an oh-my-posh theme.</div>
        </div>
      </div>
    </template>

    <ThemeBrowser v-if="browsing" :list="ov.themes.official" :catalog="catalog" :folder="ov.folders.official" @close="browsing = false" @pick="pickOfficial" />

    <div v-if="saving" class="overlay" @click.self="saving = null">
      <div class="dialog small" role="dialog" aria-label="Save theme">
        <h2>Save theme</h2>
        <label v-if="mem.meta && mem.meta.writable" class="radio"><input type="radio" value="same" v-model="saving.target">
          <span><b>Update {{ mem.meta.file }}</b><br><span class="muted small">The current version is backed up first.</span></span></label>
        <label class="radio"><input type="radio" value="mine" v-model="saving.target">
          <span><b>Save as a new theme</b><br><span class="muted small">In <code>{{ ov.folders.mine }}</code></span></span></label>
        <input v-if="saving.target === 'mine'" v-model="saving.name" class="namein" aria-label="Theme name" placeholder="my-theme" @keydown.enter="doSave">
        <label class="check-row" style="margin-top:12px"><input type="checkbox" v-model="saving.use">
          <span>Use it as my prompt <span class="muted small">(changes your .zshrc after you review it)</span></span></label>
        <p v-if="saving.use && activeZshTheme" class="muted small">This also turns off the oh-my-zsh theme <code>{{ activeZshTheme }}</code>.</p>
        <div v-if="saving.error" class="exact-err">{{ saving.error }}</div>
        <div class="actions">
          <button @click="saving = null">Cancel</button>
          <button class="primary" :disabled="saveBusy || (saving.target === 'mine' && !saving.name.trim())" @click="doSave">{{ saveBusy ? 'Saving…' : 'Save' }}</button>
        </div>
      </div>
    </div>
  </section>`,
};
