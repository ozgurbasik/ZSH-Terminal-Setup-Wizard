import * as api from "../api.js";
import { store, reload, showToast } from "../store.js";

export default {
  emits: ["close"],
  data() { return { diff: "", warnings: [], otherFiles: [], error: "", stderr: "", loading: true, saving: false }; },
  computed: {
    lines() {
      return this.diff.split("\n").filter((l) => l !== "").map((text) => {
        let cls = "ctx";
        if (text.startsWith("+++") || text.startsWith("---")) cls = "meta";
        else if (text.startsWith("+")) cls = "add";
        else if (text.startsWith("-")) cls = "del";
        else if (text.startsWith("@@")) cls = "meta";
        return { text, cls };
      });
    },
  },
  async mounted() {
    try {
      const r = await api.preview(store.state.base_hash, store.pending);
      this.diff = r.diff;
      this.warnings = r.warnings || [];
      this.otherFiles = r.other_files || [];
    } catch (e) {
      if (e.status === 409) return this.$emit("close");
      this.fail(e);
    } finally { this.loading = false; }
  },
  methods: {
    fail(e) {
      this.error = e.status === 422 ? e.message : `Something went wrong: ${e.message}`;
      this.stderr = (e.data && e.data.stderr) || "";
    },
    async save() {
      this.saving = true; this.error = ""; this.stderr = "";
      try {
        const r = await api.apply(store.state.base_hash, store.pending);
        store.state = r.state; store.pending = []; store.warnings = [];
        const saved = r.backup_id ? "Saved. Backup created." : "Saved.";
        showToast(r.warning ? `${saved} ${r.warning}` : saved);
        this.$emit("close");
      } catch (e) {
        if (e.status === 409) return this.$emit("close");
        this.fail(e);
      } finally { this.saving = false; }
    },
  },
  template: `
  <div class="overlay" @keydown.esc="$emit('close')">
    <div class="dialog" role="dialog" aria-modal="true" aria-label="Review changes">
      <h2>Review changes</h2>
      <p class="muted">Nothing is written until you press Save. A backup is made first.</p>
      <p v-if="loading">Loading preview…</p>
      <div v-if="error" class="error" role="alert">
        <strong>{{ error }}</strong>
        <pre v-if="stderr">{{ stderr }}</pre>
      </div>
      <ul v-if="warnings.length" class="warnings"><li v-for="w in warnings">{{ w }}</li></ul>
      <pre v-if="!loading && !error || diff" class="diff"><span v-for="l in lines" :class="'dl ' + l.cls">{{ l.text }}
</span><span v-if="!lines.length && !otherFiles.length" class="muted">No textual changes.</span><span v-if="!lines.length && otherFiles.length" class="muted">No changes to your .zshrc text.</span></pre>
      <div v-if="otherFiles.length" class="otherfiles">
        <h3>Other files</h3>
        <ul>
          <template v-for="f in otherFiles">
            <li v-for="c in f.changes">{{ f.label || f.path }}: {{ c.action }} <code>{{ c.name }}</code> <span class="muted">({{ f.path }})</span></li>
          </template>
        </ul>
        <p class="muted">Secret values are never shown here.</p>
      </div>
      <div class="actions">
        <button class="primary" :disabled="loading || saving || !!error" @click="save">{{ saving ? "Saving…" : "Save" }}</button>
        <button @click="$emit('close')">Cancel</button>
      </div>
    </div>
  </div>`,
};
