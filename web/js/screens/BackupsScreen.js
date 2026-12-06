import * as api from "../api.js";
import { store, showToast } from "../store.js";

export default {
  data() { return { backups: [], loading: true, confirm: null, error: "" }; },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try {
        const b = await api.listBackups();
        this.backups = b.slice().sort((x, y) => (x.created < y.created ? 1 : -1));
      } catch (e) { this.error = e.message; }
      this.loading = false;
    },
    when(s) { const d = new Date(s); return isNaN(d) ? s : d.toLocaleString(); },
    async restore() {
      const b = this.confirm; this.confirm = null;
      try {
        const r = await api.restoreBackup(b.id);
        store.state = r.state; store.pending = []; store.warnings = [];
        showToast("Restored. Your .zshrc is back to that version.");
        await this.load();
      } catch (e) { showToast(`Restore failed: ${e.message}`, "error"); }
    },
  },
  template: `
  <section>
    <h1>Backups</h1>
    <p class="muted">A backup is made automatically before every save. Newest first.</p>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="loading">Loading…</p>
    <p v-else-if="!backups.length" class="muted">No backups yet.</p>
    <ul class="rows">
      <li v-for="b in backups" :key="b.id">
        <span class="grow">{{ when(b.created) }} <span class="muted">{{ b.label === "secrets" ? "secrets file" : b.label }}</span></span>
        <span v-if="b.label === 'secrets'" class="muted">secrets file backup — can't be restored here</span>
        <button v-else @click="confirm = b">Restore</button>
      </li>
    </ul>
    <div v-if="confirm" class="overlay">
      <div class="dialog small" role="alertdialog" aria-modal="true">
        <h2>Restore this backup?</h2>
        <p>Your current .zshrc will be replaced with the version from {{ when(confirm.created) }}. Any unsaved pending changes are discarded.</p>
        <div class="actions"><button class="primary" @click="restore">Restore</button><button @click="confirm = null">Cancel</button></div>
      </div>
    </div>
  </section>`,
};
