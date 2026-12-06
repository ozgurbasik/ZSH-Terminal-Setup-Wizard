import { store, queue } from "../store.js";

export default {
  data() { return { edits: {}, replacing: {}, name: "", value: "" }; },
  computed: {
    store: () => store,
    vars() { return store.state.env_vars; },
    removed() { return new Set(store.pending.filter((c) => c.op === "env.remove").map((c) => c.name)); },
    moving() { return new Set(store.pending.filter((c) => c.op === "env.move_to_secrets").map((c) => c.name)); },
    pendingSets() {
      const m = {};
      store.pending.filter((c) => c.op === "env.set").forEach((c) => { m[c.name] = c; });
      return m;
    },
    newOnes() {
      const have = new Set(this.vars.map((v) => v.name));
      return Object.keys(this.pendingSets).filter((n) => !have.has(n));
    },
  },
  methods: {
    shown(v) { return v.name in this.edits ? this.edits[v.name] : v.value; },
    save(v) {
      const x = this.edits[v.name];
      if (x !== undefined && x !== v.value) queue({ op: "env.set", name: v.name, value: x });
      delete this.edits[v.name];
    },
    replace(v) {
      const x = (this.replacing[v.name] || "").trim();
      if (!x) return;
      queue({ op: "env.set", name: v.name, value: x });
      delete this.replacing[v.name];
    },
    remove(v) { queue({ op: "env.remove", name: v.name }); },
    toSecrets(v) { queue({ op: "env.move_to_secrets", name: v.name }); },
    add() {
      const n = this.name.trim();
      if (!n || !this.value) return;
      queue({ op: "env.set", name: n, value: this.value });
      this.name = ""; this.value = "";
    },
  },
  template: `
  <section>
    <h1>Environment variables</h1>
    <p class="muted">Settings that programs read from your terminal session. Secret values (keys, tokens) are always hidden here.</p>
    <table class="grid">
      <thead><tr><th>Name</th><th>Value</th><th></th></tr></thead>
      <tbody>
        <tr v-for="v in vars" :key="v.id" :class="{ struck: removed.has(v.name) }">
          <td><code>{{ v.name }}</code>
            <span v-if="v.is_secret" class="badge">secret</span>
            <span v-if="v.location === 'secrets'" class="badge">in secrets file</span></td>
          <td>
            <template v-if="v.value_masked">
              <code>{{ v.value }}</code>
              <input v-model="replacing[v.name]" placeholder="Type the full new value" aria-label="Replace value" autocomplete="off" @keyup.enter="replace(v)">
              <button @click="replace(v)">Replace</button>
            </template>
            <template v-else>
              <input :value="shown(v)" @input="edits[v.name] = $event.target.value" @keyup.enter="save(v)" aria-label="Variable value">
              <button v-if="v.name in edits && edits[v.name] !== v.value" class="primary" @click="save(v)">Update</button>
            </template>
            <span v-if="pendingSets[v.name]" class="badge pend">replacement pending</span>
            <span v-if="moving.has(v.name)" class="badge pend">moving to secrets file</span>
          </td>
          <td class="btns">
            <button v-if="v.is_secret && v.location === 'zshrc'" :disabled="moving.has(v.name)" @click="toSecrets(v)"
              title="Keeps the key out of .zshrc, in a private file instead">Move to secrets file</button>
            <button class="danger" :disabled="removed.has(v.name)" @click="remove(v)">Remove</button>
          </td>
        </tr>
        <tr v-for="n in newOnes" class="newrow"><td><code>{{ n }}</code></td><td><span class="badge pend">new variable pending</span></td><td></td></tr>
        <tr class="addrow">
          <td><input v-model="name" placeholder="NAME" aria-label="New variable name"></td>
          <td><input v-model="value" placeholder="value" aria-label="New variable value" autocomplete="off" @keyup.enter="add"></td>
          <td><button class="primary" @click="add">Add</button></td>
        </tr>
      </tbody>
    </table>
    <ul v-if="store.warnings.length" class="warnings"><li v-for="w in store.warnings">{{ w }}</li></ul>
  </section>`,
};
