import { store, currentPlugins, setPlugins, showToast } from "../store.js";
import * as api from "../api.js";
import PluginDrawer, { fmtStars } from "../components/PluginDrawer.js";

const TABS = [
  { id: "essentials", label: "Essentials", ico: "✦" },
  { id: "installed", label: "Installed" },
  { id: "builtin", label: "Built-in" },
  { id: "community", label: "Community" },
  { id: "my", label: "My plugins" },
];
const PAGE = 60;
// Survives the screen re-mounting after a save.
const remembered = { tab: "essentials" };

export default {
  components: { PluginDrawer },
  data() {
    return {
      tabs: TABS, ov: null, error: "", tab: remembered.tab, q: "", sort: "stars", limit: PAGE,
      community: null, communityError: "", communityLoading: false,
      selectedKey: null, dragFrom: null, dragOver: null, myName: "", myError: "", myBusy: false,
    };
  },
  async mounted() {
    await this.load();
    if (this.tab === "community") this.loadCommunity(false);
  },
  computed: {
    store: () => store,
    missingTools() { return new Set(this.ov ? this.ov.missing_tools : []); },
    enabled() { return currentPlugins(); },
    enabledSet() { return new Set(this.enabled); },
    catalogBy() { const m = {}; for (const c of (this.ov ? this.ov.catalog : [])) m[c.name] = c; return m; },
    builtinNames() { return new Set((this.ov ? this.ov.builtin : []).map((b) => b.name)); },
    customBy() { const m = {}; for (const c of (this.ov ? this.ov.custom : [])) m[c.name] = c; return m; },
    // Every plugin the screen knows about, keyed by name.
    known() {
      const m = {};
      if (!this.ov) return m;
      const add = (it) => { m[it.name] = Object.assign({ key: it.name, installName: it.name }, m[it.name] || {}, it); };
      for (const c of this.ov.catalog) add({ ...c, installed: c.source === "builtin" ? this.builtinNames.has(c.name) : !!this.customBy[c.name] });
      for (const b of this.ov.builtin) {
        const cat = this.catalogBy[b.name];
        add({ name: b.name, source: "builtin", summary: (cat && cat.summary) || b.summary, installed: true });
      }
      for (const c of this.ov.custom) {
        const cat = this.catalogBy[c.name];
        add({ name: c.name, source: c.managed === "my" ? "my" : (cat ? "community" : "custom"), repo: c.repo || (cat && cat.repo),
              url: c.url || (cat && cat.url), managed: c.managed, installed: true, summary: (cat && cat.summary) || c.summary });
      }
      for (const p of this.ov.my) add({ name: p.name, source: "my", installed: p.linked, linked: p.linked, loadable: p.loadable, summary: p.summary || "Your own plugin." });
      for (const n of this.enabled) if (!m[n]) add({ name: n, source: "unknown", installed: false, summary: "Turned on in your .zshrc, but not found on this computer." });
      return m;
    },
    curatedRepos() { return new Set(Object.values(this.catalogBy).filter((c) => c.repo).map((c) => c.repo.toLowerCase())); },
    communityItems() {
      const curated = Object.values(this.known).filter((i) => i.source === "community" && i.stars !== undefined);
      let extra = [];
      if (this.community) {
        const installedRepos = new Set(Object.values(this.known).filter((i) => i.repo).map((i) => i.repo.toLowerCase()));
        extra = this.community.items
          .filter((c) => !this.curatedRepos.has(c.repo.toLowerCase()))
          .map((c) => {
            const k = installedRepos.has(c.repo.toLowerCase()) ? Object.values(this.known).find((i) => i.repo && i.repo.toLowerCase() === c.repo.toLowerCase()) : null;
            return k ? { ...k, key: "c:" + c.repo } : {
              key: "c:" + c.repo, name: c.name, installName: c.repo.split("/")[1], source: "community", repo: c.repo, url: c.url,
              summary: c.description, installed: false };
          });
      }
      const byStars = (a, b) => (b.stars || 0) - (a.stars || 0) || a.name.localeCompare(b.name);
      const byName = (a, b) => a.name.localeCompare(b.name);
      return this.sort === "name" ? [...curated, ...extra].sort(byName) : [...curated.sort(byStars), ...extra.sort(byName)];
    },
    tabItems() {
      const all = Object.values(this.known);
      const q = this.q.trim().toLowerCase();
      if (q) {
        const seen = new Set();
        return [...all, ...this.communityItems].filter((i) => {
          const hit = i.name.toLowerCase().includes(q) || (i.summary || "").toLowerCase().includes(q) || (i.category || "").toLowerCase().includes(q);
          const id = i.repo ? i.repo.toLowerCase() : i.name;
          if (!hit || seen.has(id)) return false;
          seen.add(id); return true;
        }).sort((a, b) => (this.enabledSet.has(b.name) - this.enabledSet.has(a.name)) || ((b.stars || 0) - (a.stars || 0)) || a.name.localeCompare(b.name));
      }
      if (this.tab === "essentials") return all.filter((i) => i.essential).sort((a, b) => ((b.stars || 0) - (a.stars || 0)) || a.name.localeCompare(b.name));
      if (this.tab === "builtin") return all.filter((i) => i.source === "builtin" && this.builtinNames.has(i.name)).sort((a, b) => a.name.localeCompare(b.name));
      if (this.tab === "community") return this.communityItems;
      if (this.tab === "my") return all.filter((i) => i.source === "my");
      return [];
    },
    shown() { return this.tabItems.slice(0, this.limit); },
    offOnDisk() {
      return Object.values(this.known).filter((i) => i.installed && i.source !== "builtin" && !this.enabledSet.has(i.name));
    },
    selected() {
      if (!this.selectedKey) return null;
      return this.known[this.selectedKey] || this.communityItems.find((i) => i.key === this.selectedKey) || null;
    },
    counts() { return { installed: this.enabled.length, builtin: this.builtinNames.size, my: this.ov ? this.ov.my.length : 0 }; },
    pending() { return store.pending.some((c) => c.op === "plugins.set"); },
  },
  watch: {
    tab(t) { remembered.tab = t; this.limit = PAGE; if (t === "community" && !this.community && !this.communityLoading) this.loadCommunity(false); },
    q() { this.limit = PAGE; },
  },
  methods: {
    fmtStars,
    async load() {
      try { this.ov = await api.plugins(); this.error = ""; }
      catch (e) { this.error = e.message; }
    },
    async loadCommunity(refresh) {
      this.communityLoading = true; this.communityError = "";
      try { this.community = await api.communityPlugins(refresh); }
      catch (e) { this.communityError = e.message; }
      finally { this.communityLoading = false; }
    },
    isOn(it) { return this.enabledSet.has(it.name); },
    turnOn(name) {
      const cur = this.enabled.filter((n) => n !== name);
      const lastIdx = cur.findIndex((n) => this.catalogBy[n] && this.catalogBy[n].last);
      if ((this.catalogBy[name] && this.catalogBy[name].last) || lastIdx < 0) cur.push(name); else cur.splice(lastIdx, 0, name);
      setPlugins(cur);
    },
    turnOff(name) { setPlugins(this.enabled.filter((n) => n !== name)); },
    toggle(it) {
      if (this.isOn(it)) return this.turnOff(it.name);
      if (!it.installed && it.source !== "unknown") { this.selectedKey = it.key; return; }
      this.turnOn(it.name);
    },
    move(i, d) {
      const cur = this.enabled.slice(); const j = i + d;
      if (j < 0 || j >= cur.length) return;
      [cur[i], cur[j]] = [cur[j], cur[i]]; setPlugins(cur);
    },
    onDrop(i) {
      if (this.dragFrom === null || this.dragFrom === i) { this.dragFrom = this.dragOver = null; return; }
      const cur = this.enabled.slice(); const [x] = cur.splice(this.dragFrom, 1); cur.splice(i, 0, x);
      this.dragFrom = this.dragOver = null; setPlugins(cur);
    },
    async onInstalled(name) {
      await this.load();
      this.turnOn(name);
      this.selectedKey = name;
      showToast(`Installed ${name} and turned it on. Review & save to update your .zshrc.`);
    },
    async onUninstalled() { this.selectedKey = null; await this.load(); },
    async createMy() {
      const n = this.myName.trim(); if (!n) return;
      this.myBusy = true; this.myError = "";
      try { await api.myPlugin(n, "create"); this.myName = ""; await this.load(); showToast(`Created ${n}. Edit its .plugin.zsh file, then turn it on.`); }
      catch (e) { this.myError = e.message; }
      finally { this.myBusy = false; }
    },
    async linkMy(name) {
      try { await api.myPlugin(name, "link"); await this.load(); showToast(`${name} is now visible to oh-my-zsh.`); }
      catch (e) { showToast(e.message, "error"); }
    },
    sourceBadge(it) {
      return { builtin: ["built-in", "ok"], community: ["community", "warn"], custom: ["third-party", "warn"], my: ["mine", "pend"], unknown: ["missing", "warn"] }[it.source] || [it.source, ""];
    },
  },
  template: `
  <section class="plugins">
    <div class="screen-head">
      <h1>Plugins</h1>
      <p class="muted">oh-my-zsh plugins add shortcuts, completions and helpers to your terminal. Turn them on here, then Review &amp; save.</p>
    </div>
    <div v-if="error" class="error">{{ error }}</div>
    <div v-if="ov && !ov.omz.installed" class="notice warn">oh-my-zsh wasn't found on this computer, so plugins can't load yet. You can still plan your list.</div>

    <div class="toolbar">
      <div class="tabs" role="tablist">
        <button v-for="t in tabs" :key="t.id" role="tab" class="tab" :class="{ act: tab === t.id && !q }" :aria-selected="tab === t.id && !q"
                @click="tab = t.id; q = ''">
          {{ t.ico ? t.ico + " " : "" }}{{ t.label }}<span v-if="counts[t.id] !== undefined" class="tcount">{{ counts[t.id] }}</span>
        </button>
      </div>
      <label class="search"><span aria-hidden="true">⌕</span><input v-model="q" type="search" placeholder="Search all plugins…" aria-label="Search plugins"></label>
    </div>

    <div v-if="!ov && !error" class="cards"><div v-for="i in 6" class="card"><div class="sk" style="height:16px;width:50%"></div><div class="sk" style="height:12px"></div><div class="sk" style="height:12px;width:70%"></div></div></div>

    <template v-else-if="ov">
      <!-- Installed: ordered, draggable list -->
      <template v-if="tab === 'installed' && !q">
        <p class="muted">Plugins load from top to bottom. Drag to reorder.</p>
        <p v-if="!enabled.length" class="muted">No plugins turned on yet. Start with <button class="link" @click="tab = 'essentials'">Essentials</button>.</p>
        <TransitionGroup name="list" tag="ul" class="rows plist">
          <li v-for="(n, i) in enabled" :key="n" draggable="true"
              :class="{ dragging: dragFrom === i, over: dragOver === i && dragFrom !== i }"
              @dragstart="dragFrom = i" @dragend="dragFrom = dragOver = null" @dragover.prevent="dragOver = i" @drop.prevent="onDrop(i)">
            <span class="grip" aria-hidden="true">⋮⋮</span>
            <span class="order-num">{{ i + 1 }}</span>
            <button class="pname link-like" @click="selectedKey = n">{{ n }}</button>
            <span class="badge" :class="sourceBadge(known[n] || {})[1]">{{ sourceBadge(known[n] || {})[0] }}</span>
            <span v-if="known[n] && !known[n].installed && known[n].source !== 'unknown'" class="badge warn">not installed</span>
            <span class="grow muted small">{{ (known[n] || {}).summary }}</span>
            <button class="icon" :disabled="i === 0" aria-label="Move up" @click="move(i, -1)">↑</button>
            <button class="icon" :disabled="i === enabled.length - 1" aria-label="Move down" @click="move(i, 1)">↓</button>
            <button class="toggle on" role="switch" aria-checked="true" :aria-label="'Turn off ' + n" @click="turnOff(n)"></button>
          </li>
        </TransitionGroup>
        <template v-if="offOnDisk.length">
          <h2>On this computer, turned off</h2>
          <div class="cards">
            <div v-for="it in offOnDisk" :key="it.key" class="card pcard" @click="selectedKey = it.key">
              <h4>{{ it.name }}</h4><p>{{ it.summary }}</p>
              <div class="meta"><span class="badge" :class="sourceBadge(it)[1]">{{ sourceBadge(it)[0] }}</span>
                <button class="toggle" role="switch" aria-checked="false" :aria-label="'Turn on ' + it.name" @click.stop="toggle(it)"></button></div>
            </div>
          </div>
        </template>
      </template>

      <template v-else>
        <div v-if="tab === 'community' && !q" class="subbar">
          <span class="muted small">Top picks ranked by GitHub stars (snapshot {{ ov.stars_snapshot }}).
            <template v-if="community"> Plus {{ community.items.length }} more from awesome-zsh-plugins.</template></span>
          <span class="grow"></span>
          <label class="small muted">Sort <select v-model="sort"><option value="stars">Most stars</option><option value="name">Name</option></select></label>
          <button v-if="community" class="small-btn" :disabled="communityLoading" @click="loadCommunity(true)">↻ Refresh list</button>
        </div>
        <div v-if="tab === 'community' && communityLoading" class="muted small loading-line"><span class="spinner"></span> Loading the full community list…</div>
        <p v-if="tab === 'community' && communityError" class="notice warn">{{ communityError }} Showing the curated picks only.</p>

        <div v-if="tab === 'my' && !q" class="mybox">
          <p class="muted">Your own plugins live in <code>{{ ov.folders.my }}</code>. Each one is a folder with a <code>name.plugin.zsh</code> file inside. The wizard links them into oh-my-zsh for you.</p>
          <form class="addform" @submit.prevent="createMy">
            <input v-model="myName" placeholder="new-plugin-name" aria-label="New plugin name">
            <button class="primary" :disabled="myBusy || !ov.omz.installed">Create plugin</button>
          </form>
          <p v-if="myError" class="error">{{ myError }}</p>
        </div>

        <p v-if="!shown.length" class="muted">{{ q ? "No plugins match “" + q + "”." : tab === 'my' ? "No plugins of your own yet." : "Nothing here yet." }}</p>
        <div class="cards">
          <div v-for="it in shown" :key="it.key" class="card pcard" :class="{ on: isOn(it) }" tabindex="0"
               @click="selectedKey = it.key" @keydown.enter="selectedKey = it.key">
            <h4>{{ it.name }}<span v-for="n in (it.needs || []).filter((t) => missingTools.has(t))" class="badge warn" :title="n + ' is not installed'">needs {{ n }}</span></h4>
            <p>{{ it.summary }}</p>
            <div v-if="it.demo" class="demo"><span class="prompt-sym">❯</span>{{ it.demo.typed }}<span class="ghost">{{ it.demo.ghost }}</span><span class="caret"></span></div>
            <div class="meta">
              <span class="metal">
                <span class="badge" :class="sourceBadge(it)[1]">{{ sourceBadge(it)[0] }}</span>
                <span v-if="it.stars">★ {{ fmtStars(it.stars) }}</span>
              </span>
              <button v-if="it.installed || isOn(it)" class="toggle" :class="{ on: isOn(it) }" role="switch" :aria-checked="isOn(it) ? 'true' : 'false'"
                      :aria-label="(isOn(it) ? 'Turn off ' : 'Turn on ') + it.name" @click.stop="toggle(it)"></button>
              <button v-else-if="it.source === 'my' && it.loadable" class="small-btn" @click.stop="linkMy(it.name)">Link</button>
              <button v-else-if="it.repo" class="small-btn" @click.stop="selectedKey = it.key">Get</button>
            </div>
          </div>
        </div>
        <div v-if="tabItems.length > limit" class="more"><button @click="limit += 60">Show more ({{ tabItems.length - limit }} left)</button></div>
      </template>

      <ul v-if="store.warnings.length && pending" class="warnings"><li v-for="w in store.warnings">{{ w }}</li></ul>
    </template>

      <PluginDrawer v-if="selected" :key="selected.key" :item="selected" :enabled="isOn(selected)" :has-git="ov.has_git" :omz-installed="ov.omz.installed" :missing-tools="ov.missing_tools"
                    @close="selectedKey = null" @toggle="toggle" @installed="onInstalled" @uninstalled="onUninstalled" />
  </section>`,
};
