import { store, showToast, reload } from "../store.js";
import * as api from "../api.js";

function diffClass(text) {
  if (text.startsWith("+++") || text.startsWith("---") || text.startsWith("@@")) return "meta";
  if (text.startsWith("+")) return "add";
  if (text.startsWith("-")) return "del";
  return "ctx";
}

// Survives the remount that follows a .zshrc change (screens are keyed on its hash).
const remembered = { report: null };

export default {
  data() {
    return {
      packing: false, saved: "", packError: "",
      dragging: false, opening: false, fileName: "", importError: "",
      view: null, replace: false, includeMy: false, absPaths: "comment", secrets: {}, replanning: false,
      applying: false, report: remembered.report, showDiff: false,
    };
  },
  computed: {
    pendingCount() { return store.pending.length; },
    s() { return this.view && this.view.summary; },
    plan() { return this.view && this.view.plan; },
    diffLines() {
      if (!this.plan || !this.plan.diff) return [];
      return this.plan.diff.split("\n").filter((l) => l !== "").map((text) => ({ text, cls: diffClass(text) }));
    },
    artCount() { return this.s ? Object.values(this.s.art).reduce((n, v) => n + v.length, 0) : 0; },
    nothingToDo() {
      const p = this.plan;
      return p && !p.lines.length && !p.files.length && !p.secrets_needed.length;
    },
    installable() { return this.view ? this.view.missing_tools.filter((t) => t.available) : []; },
  },
  methods: {
    async pack() {
      this.packing = true; this.packError = "";
      try {
        const res = await api.packageExport();
        const blob = await res.blob();
        const m = (res.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/);
        this.saved = res.headers.get("X-Saved-Copy") || "";
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = m ? m[1] : "zsh-setup.zwpkg"; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
        showToast("Package downloaded.");
      } catch (e) { this.packError = e.message; }
      finally { this.packing = false; }
    },
    onDrop(e) { this.dragging = false; const f = e.dataTransfer.files[0]; if (f) this.open(f); },
    onPick(e) { const f = e.target.files[0]; e.target.value = ""; if (f) this.open(f); },
    async open(file) {
      this.opening = true; this.importError = ""; this.view = null; this.report = remembered.report = null;
      this.fileName = file.name; this.replace = false; this.includeMy = false; this.absPaths = "comment"; this.secrets = {}; this.showDiff = false;
      try { this.setView(await api.packageImport(file)); }
      catch (e) { this.importError = e.message; }
      finally { this.opening = false; }
    },
    setView(v) {
      this.view = v;
      const keep = {};
      for (const n of (v.plan ? v.plan.secrets_needed : [])) keep[n] = this.secrets[n] || "";
      this.secrets = keep;
    },
    async replan() {
      if (!this.view) return;
      this.replanning = true; this.importError = "";
      try { this.setView(await api.packagePlan({ id: this.view.id, replace: this.replace, include_my_plugins: this.includeMy, abs_paths: this.absPaths })); }
      catch (e) { this.importError = e.message; if (e.status === 404) this.view = null; }
      finally { this.replanning = false; }
    },
    async applyIt() {
      this.applying = true; this.importError = "";
      try {
        const r = await api.packageApply({ id: this.view.id, hash: this.plan.hash, replace: this.replace,
          include_my_plugins: this.includeMy, abs_paths: this.absPaths, secrets: this.secrets });
        this.report = remembered.report = r;
        this.view = null;  // the server removes the opened package once it is applied
        if (r.state) await reload();
        showToast(r.ok ? "Package applied." : "Package applied with problems.", r.ok ? "ok" : "warn");
      } catch (e) {
        this.importError = e.message;
        if (e.status === 409) await this.replan();
        if (e.status === 404) this.view = null;
      } finally { this.applying = false; }
    },
    installMissing() {
      store.setupPick = this.installable.map((t) => t.id);
      location.hash = "#setup";
    },
    reset() { this.view = null; this.report = remembered.report = null; this.importError = ""; this.fileName = ""; },
  },
  template: `
  <section class="package">
    <div class="screen-head">
      <h1>Setup package</h1>
      <p class="muted">Move your whole setup to another machine in one file: programs, plugins (your own too), PATH, aliases, variables, every prompt theme, your art library and Claude settings. Open the file here on the other machine, or with <code>./unpack.sh</code>.</p>
    </div>

    <h2>Make a package</h2>
    <p v-if="pendingCount" class="notice warn">You have {{ pendingCount }} unsaved change{{ pendingCount === 1 ? "" : "s" }}. The package uses your saved .zshrc, so Review &amp; save first to include them.</p>
    <div class="xdl">
      <button class="primary" :disabled="packing" @click="pack"><span v-if="packing" class="spinner"></span> Download package (.zwpkg)</button>
      <span class="muted small">Passwords and API keys are never put in it: only their names, so you're asked for them on the other machine.</span>
    </div>
    <div v-if="packError" class="error" role="alert">{{ packError }}</div>
    <p v-if="saved" class="small ok">A copy was also saved to <code>{{ saved }}</code>.</p>

    <h2>Open a package</h2>
    <div v-if="!view && !report" class="drop pkdrop" :class="{ over: dragging, busy: opening }"
         @dragover.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="onDrop">
      <label class="droplabel"><input type="file" accept=".zwpkg,application/zip" @change="onPick">
        <b>{{ opening ? "Opening " + fileName + "…" : "Drop a .zwpkg file here" }}</b>
        <span class="muted small">or click to choose one. Nothing changes until you press Apply.</span>
      </label>
    </div>
    <div v-if="importError" class="error" role="alert">{{ importError }}</div>

    <template v-if="view && view.error">
      <p class="notice warn">{{ view.error }}</p>
      <button @click="reset">Choose another file</button>
    </template>

    <template v-else-if="view">
      <div class="pkhead">
        <div><b>{{ fileName }}</b><span class="muted small"> · made {{ s.created || "on an unknown date" }}</span></div>
        <button class="small-btn" @click="reset">Close</button>
      </div>
      <div class="chips pkstats">
        <span class="badge">{{ s.plugins.length }} plugins</span>
        <span class="badge">{{ s.my_plugins.length }} own plugins</span>
        <span class="badge">{{ s.path.length }} PATH entries</span>
        <span class="badge">{{ s.aliases.length }} aliases</span>
        <span class="badge">{{ s.env.length }} variables</span>
        <span class="badge">{{ s.themes.length }} themes</span>
        <span class="badge">{{ artCount }} art files</span>
        <span v-if="Object.keys(s.claude_settings).length" class="badge">Claude settings</span>
      </div>
      <p v-if="pendingCount" class="notice warn">You have {{ pendingCount }} unsaved change{{ pendingCount === 1 ? "" : "s" }} in the wizard. Applying the package reloads your .zshrc and discards them.</p>

      <div v-if="view.missing_tools.length" class="card pkcard">
        <h4>Programs not installed here</h4>
        <div class="chips"><span v-for="t in view.missing_tools" class="badge" :class="{ muted: !t.available }">{{ t.name }}<span v-if="!t.available"> (install by hand)</span></span></div>
        <p class="small muted">The package doesn't install programs by itself. Use the Setup checklist; plugins and themes that need them are set up either way.</p>
        <button v-if="installable.length" class="small-btn" @click="installMissing">Install in Setup…</button>
      </div>

      <div class="card pkcard">
        <h4>Changes to {{ plan.zshrc }}<span v-if="!plan.exists" class="muted small"> (new file)</span></h4>
        <p v-if="!plan.lines.length" class="muted small">None. It already matches.</p>
        <ul v-else class="pklist"><li v-for="l in plan.lines" class="mono">{{ l }}</li></ul>
        <p v-if="plan.kept.length" class="small muted">Kept, though not in the package: {{ plan.kept.join("; ") }}</p>
        <label class="pkopt"><input type="checkbox" v-model="replace" @change="replan" :disabled="replanning">
          Replace instead of merge: also remove plugins, PATH entries and aliases that aren't in the package</label>
        <div v-if="plan.not_here.length" class="pkabs">
          <p class="small"><b>Not found on this machine.</b> These point at folders or files outside your home folder that don't exist here:</p>
          <ul class="pklist"><li v-for="x in plan.not_here" :key="x.kind + x.name"><span class="mono">{{ x.kind === "PATH" ? "PATH " + x.value : x.kind + " " + x.name + " = " + x.value }}</span></li></ul>
          <div class="pkradios" role="radiogroup" aria-label="What to do with them">
            <label><input type="radio" value="comment" v-model="absPaths" @change="replan" :disabled="replanning"> Add as comment lines, to fix by hand</label>
            <label><input type="radio" value="skip" v-model="absPaths" @change="replan" :disabled="replanning"> Leave them out</label>
            <label><input type="radio" value="add" v-model="absPaths" @change="replan" :disabled="replanning"> Add them as they are</label>
          </div>
        </div>
        <button v-if="diffLines.length" class="small-btn" @click="showDiff = !showDiff">{{ showDiff ? "Hide" : "Show" }} the exact .zshrc changes</button>
        <pre v-if="showDiff" class="diff pkdiff"><span v-for="l in diffLines" :class="'dl ' + l.cls">{{ l.text }}
</span></pre>
      </div>

      <div class="card pkcard">
        <h4>Files</h4>
        <p v-if="!plan.files.length" class="muted small">None.</p>
        <ul v-else class="pklist"><li v-for="l in plan.files">{{ l }}</li></ul>
        <label v-if="s.my_plugins.length" class="pkopt warnopt"><input type="checkbox" v-model="includeMy" @change="replan" :disabled="replanning">
          Also add its own plugins ({{ s.my_plugins.join(", ") }}). They are shell code that runs in every new terminal, so only do this if you trust whoever made the package.</label>
      </div>

      <div v-if="plan.secrets_needed.length" class="card pkcard">
        <h4>Secrets</h4>
        <p class="small muted">The package only has their names. Fill in the ones you have; empty ones are skipped. They go to <code>~/.zsh-wizard/config/secrets.zsh</code>, readable only by you.</p>
        <label v-for="n in plan.secrets_needed" :key="n" class="field pksecret"><span class="mono">{{ n }}</span>
          <input type="password" autocomplete="off" v-model="secrets[n]" :aria-label="n"></label>
      </div>

      <ul v-if="plan.warnings.length" class="warnings"><li v-for="w in plan.warnings">{{ w }}</li></ul>

      <div class="xdl">
        <button class="primary" :disabled="applying || replanning" @click="applyIt"><span v-if="applying" class="spinner"></span> {{ nothingToDo ? "Apply anyway" : "Apply" }}</button>
        <span class="muted small">Your .zshrc is backed up first, and checked with <code>zsh -n</code>; if the check fails it's put back.</span>
      </div>
    </template>

    <div v-if="report" class="card pkcard pkreport">
      <h4>{{ report.ok ? "Done" : "Done, with problems" }}</h4>
      <ul class="pklist"><li v-for="l in report.report" :class="{ bad: l.startsWith('✗') }">{{ l }}</li></ul>
      <p class="small muted">Open a new terminal window to see your setup.</p>
      <button class="small-btn" @click="reset">Open another package</button>
    </div>

    <h2>Or from the command line</h2>
    <ol class="xsteps">
      <li>Make a package on this machine:<code class="cmd">./pack.sh</code></li>
      <li>On the other machine, with this folder copied or cloned there, see what it would change:<code class="cmd">./unpack.sh zsh-setup-….zwpkg --dry-run</code></li>
      <li>Apply it. It installs missing programs, asks for secrets and asks before adding own plugins:<code class="cmd">./unpack.sh zsh-setup-….zwpkg</code></li>
      <li>Options: <code>--yes</code>, <code>--replace</code>, <code>--no-install</code>, <code>--with-my-plugins</code>, <code>--abs-paths comment|skip|add</code>.</li>
    </ol>
  </section>`,
};
