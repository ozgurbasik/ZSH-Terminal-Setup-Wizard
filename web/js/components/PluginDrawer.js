import * as api from "../api.js";
import { renderMarkdown } from "../markdown.js";
import { showToast } from "../store.js";

export function fmtStars(n) {
  if (n === null || n === undefined) return "";
  return n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(/\.0$/, "") + "k" : String(n);
}

const SOURCE_LABEL = { builtin: "Built-in", community: "Community", custom: "Third-party", my: "My plugin", unknown: "Not found" };

export default {
  props: { item: { type: Object, required: true }, enabled: Boolean, hasGit: Boolean, omzInstalled: Boolean, missingTools: { type: Array, default: () => [] } },
  emits: ["close", "toggle", "installed", "uninstalled"],
  data() {
    return { readme: "", readmeState: "loading", readmeError: "", gh: null, plan: null, planError: "", busy: false, confirmUninstall: false };
  },
  computed: {
    html() { return renderMarkdown(this.readme); },
    sourceLabel() { return SOURCE_LABEL[this.item.source] || this.item.source; },
    stars() { return fmtStars(this.gh && this.gh.stars !== undefined ? this.gh.stars : this.item.stars); },
    url() { return (this.gh && this.gh.url) || this.item.url || ""; },
    canInstall() { return !this.item.installed && !!this.item.repo; },
    thirdParty() { return ["community", "custom"].includes(this.item.source); },
  },
  async mounted() {
    document.addEventListener("keydown", this.onKey);
    const it = this.item;
    const lookupName = it.installed ? it.name : "";
    try {
      const r = await api.pluginReadme(lookupName, it.installed ? "" : (it.repo || ""));
      this.readme = r.text || ""; this.readmeState = this.readme ? "ok" : "empty";
    } catch (e) { this.readmeState = "error"; this.readmeError = e.message; }
    if (it.repo) {
      try { this.gh = await api.githubStats(it.repo); } catch (e) { /* offline or rate-limited: keep the snapshot */ }
    }
  },
  beforeUnmount() { document.removeEventListener("keydown", this.onKey); },
  methods: {
    onKey(e) { if (e.key === "Escape") this.$emit("close"); },
    async preparePlan() {
      this.planError = "";
      try { this.plan = await api.installPlugin(this.item.installName || this.item.name, this.item.repo, true); }
      catch (e) { this.planError = e.message; }
    },
    async install() {
      this.busy = true; this.planError = "";
      try {
        const r = await api.installPlugin(this.item.installName || this.item.name, this.item.repo, false);
        this.$emit("installed", r.name);
      } catch (e) { this.planError = e.message; }
      finally { this.busy = false; }
    },
    async uninstall() {
      this.busy = true;
      try { await api.uninstallPlugin(this.item.name); showToast(`Removed ${this.item.name}.`); this.$emit("uninstalled", this.item.name); }
      catch (e) { showToast(e.message, "error"); }
      finally { this.busy = false; this.confirmUninstall = false; }
    },
  },
  template: `
  <div class="drawer-wrap">
  <div class="scrim" @click="$emit('close')"></div>
  <aside class="drawer" role="dialog" aria-modal="true" :aria-label="item.name + ' details'">
    <button class="drawer-close" aria-label="Close" @click="$emit('close')">✕</button>
    <h3>{{ item.name }}</h3>
    <div class="chips">
      <span v-if="enabled && !item.installed" class="badge warn">On, but not installed</span>
      <span v-else-if="enabled" class="badge ok">On</span>
      <span v-else-if="item.installed" class="badge">Installed, off</span>
      <span v-else class="badge">Not installed</span>
      <span class="badge" :class="{ warn: thirdParty }">{{ sourceLabel }}</span>
      <span v-if="stars" class="badge">★ {{ stars }}</span>
      <span v-if="item.category" class="badge">{{ item.category }}</span>
      <span v-for="n in item.needs || []" class="badge" :class="missingTools.includes(n) ? 'warn' : 'ok'">{{ missingTools.includes(n) ? "needs " + n + " (missing)" : "uses " + n + " ✓" }}</span>
      <span v-if="gh && gh.archived" class="badge warn">archived</span>
    </div>

    <div v-if="item.demo" class="term demo-term" aria-hidden="true"><div class="body">
      <span class="prompt-sym">❯</span><span class="typed" :style="{ '--n': item.demo.typed.length }">{{ item.demo.typed }}</span><span class="ghost">{{ item.demo.ghost }}</span><span class="caret"></span>
    </div></div>

    <h5>What it does</h5>
    <p>{{ item.summary || (gh && gh.description) || "No description yet. See the README below." }}</p>
    <template v-if="item.how && item.how.length">
      <h5>How to use it</h5>
      <ul class="how"><li v-for="h in item.how">{{ h }}</li></ul>
    </template>
    <p v-if="item.last" class="notice warn">Keep this plugin last in your list. The wizard does that for you when you turn it on.</p>
    <p v-if="gh && gh.pushed_at" class="muted small">Last updated {{ gh.pushed_at }}</p>

    <div class="drawer-actions">
      <button v-if="item.installed" :class="enabled ? '' : 'primary'" @click="$emit('toggle', item)">{{ enabled ? "Turn off" : "Turn on" }}</button>
      <button v-else-if="canInstall && !plan" class="primary" :disabled="!omzInstalled || !hasGit" @click="preparePlan">Install…</button>
      <a v-if="url" class="btn" :href="url" target="_blank" rel="noopener noreferrer">View on GitHub ↗</a>
      <button v-if="item.managed === 'community'" class="danger" :disabled="enabled || busy" :title="enabled ? 'Turn it off and save first' : ''"
              @click="confirmUninstall = true">Uninstall</button>
    </div>
    <p v-if="!item.installed && canInstall && !omzInstalled" class="muted small">Install oh-my-zsh first to add community plugins.</p>
    <p v-else-if="!item.installed && canInstall && !hasGit" class="muted small">git isn't installed, so community plugins can't be downloaded yet.</p>
    <p v-if="!item.installed && !item.repo && item.source !== 'builtin'" class="muted small">This plugin isn't installed and the wizard doesn't know where to get it.</p>

    <div v-if="plan" class="install-box">
      <h5>Install</h5>
      <p class="notice warn">This is third-party code from GitHub. It runs every time a terminal starts. Only install plugins you trust.</p>
      <p class="small">The wizard will run:</p>
      <pre class="cmd">{{ plan.command }}</pre>
      <p class="small muted">Then it links <code>{{ plan.link }}</code> so oh-my-zsh can find it, and turns it on. You still review and save the change to your .zshrc.</p>
      <div class="drawer-actions">
        <button class="primary" :disabled="busy" @click="install">{{ busy ? "Installing…" : "Install and turn on" }}</button>
        <button :disabled="busy" @click="plan = null">Cancel</button>
      </div>
    </div>
    <div v-if="planError" class="error" role="alert">{{ planError }}</div>

    <div v-if="confirmUninstall" class="install-box">
      <p>Remove <b>{{ item.name }}</b> from your computer? Its folder and link are deleted.</p>
      <div class="drawer-actions"><button class="danger" :disabled="busy" @click="uninstall">Uninstall</button><button @click="confirmUninstall = false">Cancel</button></div>
    </div>

    <h5>README</h5>
    <div v-if="readmeState === 'loading'"><div class="sk" style="height:14px;width:90%"></div><div class="sk" style="height:14px;width:75%"></div><div class="sk" style="height:14px;width:82%"></div></div>
    <p v-else-if="readmeState === 'error'" class="muted">{{ readmeError }}</p>
    <p v-else-if="readmeState === 'empty'" class="muted">No README found.</p>
    <div v-else class="readme" v-html="html"></div>
  </aside>
  </div>`,
};
