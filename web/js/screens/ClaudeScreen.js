import { store, queue, showToast } from "../store.js";
import * as api from "../api.js";

const WHERE = { zshrc: ".zshrc", secrets: "secrets file", claude_settings: "Claude settings.json", other: "a line the wizard can't edit" };
const MODELS = ["opus", "sonnet", "haiku"];

export default {
  data() {
    return {
      WHERE, MODELS, ov: null, error: "", method: "account", values: {}, connError: "", connBusy: false,
      model: "", mode: "", protectEnv: false, diff: "", settingsError: "", saving: false, showFile: false,
    };
  },
  async mounted() { await this.load(); },
  computed: {
    store: () => store,
    m() { return this.ov ? this.ov.methods.find((x) => x.id === this.method) : null; },
    vars() { return this.ov ? this.ov.connection.vars : {}; },
    currentMethod() { return this.ov ? this.ov.methods.find((x) => x.id === this.ov.connection.method) : null; },
    elsewhere() {
      return Object.entries(this.vars).filter(([, v]) => v.where.includes("other") || v.where.includes("claude_settings"))
        .map(([n, v]) => ({ name: n, where: v.where.filter((w) => w === "other" || w === "claude_settings").map((w) => WHERE[w]).join(", ") }));
    },
    pendingConn() {
      const names = new Set(this.ov ? [...this.ov.methods.flatMap((x) => [...Object.keys(x.set), ...x.fields.map((f) => f.name)]), ...this.ov.pins.map((p) => p.name)] : []);
      return store.pending.some((c) => (c.op === "env.set" || c.op === "env.remove") && names.has(c.name));
    },
    s() { return this.ov ? this.ov.settings : null; },
    settingsChanges() {
      if (!this.s || !this.s.valid) return {};
      const cur = this.s.summary;
      const ch = {};
      if (this.model.trim() !== (cur.model || "")) ch.model = this.model.trim();
      if (this.mode !== (cur.default_mode || "")) ch.default_mode = this.mode;
      if (this.protectEnv !== !!cur.protect_env) ch.protect_env = this.protectEnv;
      return ch;
    },
    settingsDirty() { return Object.keys(this.settingsChanges).length > 0; },
    unknownMode() {
      const cur = this.s && this.s.summary.default_mode;
      return cur && !this.ov.permission_modes.some((p) => p.id === cur) ? cur : "";
    },
    diffLines() {
      return this.diff.split("\n").filter((l) => !l.startsWith("---") && !l.startsWith("+++")).map((l) => ({
        text: l, cls: l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "meta" : "" }));
    },
  },
  watch: {
    settingsChanges: { deep: true, handler() { this.previewSettings(); } },
  },
  methods: {
    async load() {
      try { this.ov = await api.claude(); this.error = ""; }
      catch (e) { this.error = e.message; return; }
      this.method = this.ov.connection.method;
      this.resetValues();
      const sm = this.ov.settings.summary || {};
      this.model = sm.model || ""; this.mode = sm.default_mode || ""; this.protectEnv = !!sm.protect_env;
      this.diff = "";
    },
    resetValues() {
      const v = {};
      if (this.m) for (const f of this.fieldsOf(this.m)) {
        const cur = this.vars[f.name];
        v[f.name] = f.secret ? "" : ((cur && cur.value) || "");
      }
      this.values = v; this.connError = "";
    },
    pick(id) { this.method = id; this.resetValues(); },
    fieldsOf(m) { return m.pins ? [...m.fields, ...this.ov.pins] : m.fields; },
    saved(f) { const c = this.vars[f.name]; return !!(c && (c.where.includes("secrets") || c.where.includes("zshrc"))); },
    async queueConnection() {
      this.connBusy = true; this.connError = "";
      try {
        const values = {};
        for (const [k, v] of Object.entries(this.values)) if (v.trim()) values[k] = v.trim();
        const r = await api.claudeConnection(this.method, values);
        if (!r.changes.length) { showToast("Already set up this way. Nothing to change."); return; }
        // Replace earlier queued connection edits instead of piling them up.
        const names = new Set(r.changes.map((c) => c.name));
        store.pending = store.pending.filter((c) => !((c.op === "env.set" || c.op === "env.remove") && names.has(c.name)));
        for (const c of r.changes) queue(c);
        for (const k of Object.keys(this.values)) if (this.m.fields.concat(this.ov.pins).some((f) => f.name === k && f.secret)) this.values[k] = "";
        showToast(`${r.changes.length} change${r.changes.length === 1 ? "" : "s"} queued. Review & save to update your .zshrc.`);
      } catch (e) { this.connError = e.message; }
      finally { this.connBusy = false; }
    },
    async previewSettings() {
      this.settingsError = "";
      if (!this.settingsDirty) { this.diff = ""; return; }
      try { this.diff = (await api.claudeSettingsPreview(this.settingsChanges)).diff; }
      catch (e) { this.settingsError = e.message; this.diff = ""; }
    },
    async saveSettings() {
      this.saving = true; this.settingsError = "";
      try {
        const r = await api.claudeSettingsSave(this.settingsChanges, this.s.hash);
        showToast(r.backup ? "Saved. The previous file was backed up." : "Saved.");
        this.ov = r.state; this.diff = "";
        const sm = this.ov.settings.summary || {};
        this.model = sm.model || ""; this.mode = sm.default_mode || ""; this.protectEnv = !!sm.protect_env;
      } catch (e) {
        this.settingsError = e.message;
        if (e.status === 409) await this.load();
      } finally { this.saving = false; }
    },
  },
  template: `
  <section class="claude">
    <div class="screen-head">
      <h1>Claude Code</h1>
      <p class="muted">Anthropic's coding assistant in your terminal. Choose how it connects and set a few common options.</p>
    </div>
    <div v-if="error" class="error" role="alert">{{ error }}</div>
    <div v-if="!ov && !error" class="rows"><div v-for="i in 4" class="sk" style="height:46px"></div></div>

    <template v-else-if="ov">
      <div class="notice" :class="ov.installed ? '' : 'warn'">
        <template v-if="ov.installed"><span class="badge ok">✓ installed</span> <code>{{ ov.installed }}</code></template>
        <template v-else>Claude Code isn't installed yet. <a href="#setup">Install it from Setup</a>.</template>
      </div>

      <h2>How do you connect to Claude?</h2>
      <p class="muted small">Now: <strong>{{ currentMethod ? currentMethod.label : "?" }}</strong>.
        These are environment variables in your .zshrc; keys go to the private secrets file.</p>
      <p v-if="ov.connection.conflict" class="notice warn">More than one provider is turned on. Pick one below to clean it up.</p>
      <div v-if="elsewhere.length" class="notice warn">
        <div v-for="e in elsewhere" :key="e.name"><code>{{ e.name }}</code> is also set in {{ e.where }}. The wizard leaves that alone, and it may override what you choose here.</div>
      </div>

      <div class="cmethods" role="radiogroup" aria-label="Connection">
        <label v-for="x in ov.methods" :key="x.id" class="radio">
          <input type="radio" name="claude-method" :value="x.id" :checked="method === x.id" @change="pick(x.id)">
          <span><strong>{{ x.label }}</strong> <span v-if="x.id === ov.connection.method" class="badge">current</span>
            <span class="muted small cdesc">{{ x.desc }}</span></span>
        </label>
      </div>

      <form v-if="m" class="cfields" @submit.prevent="queueConnection">
        <div v-for="f in fieldsOf(m)" :key="f.name" class="field">
          <label :for="'cf-' + f.name">{{ f.label }}<span v-if="f.required" aria-hidden="true"> *</span>
            <code class="cvar">{{ f.name }}</code></label>
          <input :id="'cf-' + f.name" v-model="values[f.name]" :type="f.secret ? 'password' : 'text'" autocomplete="off" spellcheck="false"
                 :placeholder="f.secret && saved(f) ? 'Saved. Leave empty to keep it' : (f.placeholder || '')">
          <div v-if="f.help" class="hint">{{ f.help }}</div>
        </div>
        <p v-if="m.pins" class="hint">Model fields are optional: pin the model or deployment names your account has, so Claude Code doesn't pick one that isn't enabled.</p>
        <div v-if="connError" class="error" role="alert">{{ connError }}</div>
        <div class="actions">
          <button class="primary" :disabled="connBusy">{{ method === ov.connection.method ? "Update connection" : "Switch to " + m.label }}</button>
          <span v-if="pendingConn" class="badge pend">queued: Review &amp; save below</span>
        </div>
      </form>

      <h2>Common settings</h2>
      <p class="muted small">Saved in <code>{{ s.path }}</code>. Only these keys change; everything else in the file is kept. A backup is made first.</p>
      <div v-if="!s.valid" class="error">This file isn't valid JSON ({{ s.error }}), so the wizard won't change it. Fix it by hand first.</div>
      <div v-else class="panel csettings">
        <div class="field">
          <label for="c-model">Default model</label>
          <input id="c-model" v-model="model" list="c-models" placeholder="Account default" spellcheck="false">
          <datalist id="c-models"><option v-for="x in MODELS" :value="x"></option></datalist>
          <div class="hint">An alias (opus, sonnet, haiku) or a full model ID. Empty: your account's default.</div>
        </div>
        <div class="field">
          <label for="c-mode">When Claude wants to change things</label>
          <select id="c-mode" v-model="mode">
            <option value="">Not set (asks first)</option>
            <option v-for="p in ov.permission_modes" :key="p.id" :value="p.id">{{ p.label }}: {{ p.desc }}</option>
            <option v-if="unknownMode" :value="unknownMode">{{ unknownMode }} (set by you)</option>
          </select>
        </div>
        <label class="check-row">
          <input type="checkbox" v-model="protectEnv">
          <span>Don't let Claude read <code>.env</code> files (adds deny rules)</span>
        </label>
        <div v-if="s.summary.env_names && s.summary.env_names.length" class="hint">
          This file also sets: <code v-for="n in s.summary.env_names" :key="n" class="cvar">{{ n }}</code>
        </div>
      </div>
      <div v-if="settingsError" class="error" role="alert">{{ settingsError }}</div>
      <pre v-if="diff" class="diff cdiff"><span v-for="(l, i) in diffLines" :key="i" :class="'dl ' + l.cls">{{ l.text }}
</span></pre>
      <div v-if="s.valid" class="actions">
        <button class="primary" :disabled="!settingsDirty || saving" @click="saveSettings">Save settings.json</button>
        <button v-if="settingsDirty" @click="load">Undo</button>
        <button v-if="s.text" class="link" @click="showFile = !showFile">{{ showFile ? "Hide" : "Show" }} current file</button>
      </div>
      <pre v-if="showFile && s.text" class="cmd cfile">{{ s.text }}</pre>
    </template>
  </section>`,
};
