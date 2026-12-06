import { store, showToast } from "../store.js";
import * as api from "../api.js";

function kb(n) { return n < 1024 * 1024 ? Math.max(1, Math.round(n / 1024)) + " KB" : (n / 1024 / 1024).toFixed(1) + " MB"; }

export default {
  data() { return { ov: null, error: "", busy: false, saved: "", fileName: "" }; },
  async mounted() {
    try { this.ov = await api.exportSummary(); }
    catch (e) { this.error = e.message; }
  },
  computed: {
    store: () => store,
    pendingCount() { return store.pending.length; },
    sections() {
      const o = this.ov;
      if (!o) return [];
      const cs = Object.entries(o.claude_settings).map(([k, v]) => `${k}: ${v}`);
      return [
        { title: "Programs", items: o.tools, empty: "None", note: o.default_shell_zsh ? "Offers to make zsh the default shell." : "" },
        { title: "Plugins", items: o.plugins, empty: "None",
          note: o.community_plugins.length ? "Cloned from GitHub: " + o.community_plugins.join(", ") : "" },
        { title: "Your own plugins", items: o.my_plugins, empty: "None" },
        { title: "PATH entries", items: o.path, empty: "None", mono: true },
        { title: "Aliases", items: o.aliases, empty: "None", mono: true },
        { title: "Environment", items: o.env, empty: "None", mono: true },
        { title: "Secrets (asked for, never included)", items: o.secrets, empty: "None", mono: true },
        { title: "Prompt theme", items: o.theme ? [o.theme] : [], empty: "None" },
        { title: "Startup art", items: o.startup_art || [], empty: "Off" },
        { title: "Claude settings", items: cs, empty: "None", mono: true },
      ];
    },
  },
  methods: {
    kb,
    async download() {
      this.busy = true; this.error = "";
      try {
        const res = await api.exportScript();
        const blob = await res.blob();
        const cd = res.headers.get("Content-Disposition") || "";
        const m = cd.match(/filename="([^"]+)"/);
        this.fileName = m ? m[1] : "setup.sh";
        this.saved = res.headers.get("X-Saved-Copy") || "";
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = this.fileName; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
        showToast("setup.sh downloaded.");
      } catch (e) { this.error = e.message; }
      finally { this.busy = false; }
    },
  },
  template: `
  <section class="export">
    <div class="screen-head">
      <h1>Export setup.sh</h1>
      <p class="muted">One file that recreates this setup on another Mac or Debian/Ubuntu/WSL machine: programs, plugins, PATH, aliases, prompt theme, startup art and Claude settings. Open it in an editor to read exactly what it does.</p>
    </div>
    <div v-if="error" class="error" role="alert">{{ error }}</div>
    <p v-if="pendingCount" class="notice warn">You have {{ pendingCount }} unsaved change{{ pendingCount === 1 ? "" : "s" }}. The export uses your saved .zshrc, so Review &amp; save first to include them.</p>
    <div v-if="!ov && !error" class="cards"><div v-for="i in 6" class="card"><div class="sk" style="height:16px;width:50%"></div><div class="sk" style="height:12px"></div></div></div>

    <template v-else-if="ov">
      <ul v-if="ov.warnings.length" class="warnings"><li v-for="w in ov.warnings">{{ w }}</li></ul>
      <p v-if="ov.large" class="notice warn">The embedded files (art, theme, plugins) add up to {{ kb(ov.embedded_bytes) }}, so the script will be large.</p>
      <div class="cards xcards">
        <div v-for="s in sections" :key="s.title" class="card xcard">
          <h4>{{ s.title }} <span class="tcount">{{ s.items.length }}</span></h4>
          <p v-if="!s.items.length" class="muted small">{{ s.empty }}</p>
          <div v-else class="chips"><span v-for="i in s.items" :key="i" class="badge" :class="{ mono: s.mono }">{{ i }}</span></div>
          <p v-if="s.note" class="small xnote">{{ s.note }}</p>
        </div>
      </div>

      <div class="xdl">
        <button class="primary" :disabled="busy" @click="download"><span v-if="busy" class="spinner"></span> Download setup.sh</button>
        <span class="muted small">No passwords or API keys are put in the file. Paths in your home folder are written as $HOME.</span>
      </div>
      <p v-if="saved" class="small ok">A copy was also saved to <code>{{ saved }}</code>.</p>

      <h2>On the other machine</h2>
      <ol class="xsteps">
        <li>Copy the file over, then see what it would change:<code class="cmd">bash {{ fileName || "setup.sh" }} --dry-run</code></li>
        <li>Run it. It asks before changing anything, and asks for any secrets (you can skip them):<code class="cmd">bash {{ fileName || "setup.sh" }}</code></li>
        <li>Options: <code>--yes</code> (don't ask), <code>--replace</code> (remove plugins, PATH entries and aliases that aren't in this setup), <code>--no-install</code> (config files only).</li>
      </ol>
    </template>
  </section>`,
};
