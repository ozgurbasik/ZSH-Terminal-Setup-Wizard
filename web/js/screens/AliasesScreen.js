import { store, queue } from "../store.js";

export default {
  data() { return { edits: {}, replacing: {}, name: "", value: "" }; },
  computed: {
    store: () => store,
    aliases() { return store.state.aliases; },
    removed() { return new Set(store.pending.filter((c) => c.op === "alias.remove").map((c) => c.name)); },
    pendingSets() {
      const m = {};
      store.pending.filter((c) => c.op === "alias.set").forEach((c) => { m[c.name] = c.value; });
      return m;
    },
    newOnes() {
      const have = new Set(this.aliases.map((a) => a.name));
      return Object.keys(this.pendingSets).filter((n) => !have.has(n));
    },
  },
  methods: {
    shown(a) { return a.name in this.edits ? this.edits[a.name] : a.value; },
    save(a) {
      const v = this.edits[a.name];
      if (v !== undefined && v !== a.value) queue({ op: "alias.set", name: a.name, value: v });
      delete this.edits[a.name];
    },
    replace(a) {
      const v = (this.replacing[a.name] || "").trim();
      if (!v) return;
      queue({ op: "alias.set", name: a.name, value: v });
      delete this.replacing[a.name];
    },
    remove(a) { queue({ op: "alias.remove", name: a.name }); },
    add() {
      const n = this.name.trim();
      if (!n || !this.value) return;
      queue({ op: "alias.set", name: n, value: this.value });
      this.name = ""; this.value = "";
    },
  },
  template: `
  <section>
    <h1>Aliases</h1>
    <p class="muted">An alias is a short nickname for a longer command, e.g. <code>gs</code> for <code>git status</code>.</p>
    <table class="grid">
      <thead><tr><th>Name</th><th>Command</th><th></th></tr></thead>
      <tbody>
        <tr v-for="a in aliases" :key="a.id" :class="{ struck: removed.has(a.name) }">
          <td><code>{{ a.name }}</code></td>
          <td>
            <template v-if="a.value_masked">
              <code>{{ a.value }}</code>
              <span class="muted"> hidden for safety</span>
              <input v-model="replacing[a.name]" placeholder="Type the full new command" aria-label="Replace value" @keyup.enter="replace(a)">
              <button @click="replace(a)">Replace</button>
            </template>
            <template v-else>
              <input :value="shown(a)" @input="edits[a.name] = $event.target.value" @keyup.enter="save(a)" aria-label="Alias command">
              <button v-if="a.name in edits && edits[a.name] !== a.value" class="primary" @click="save(a)">Update</button>
            </template>
            <span v-if="pendingSets[a.name] !== undefined && !a.value_masked" class="badge pend">pending: {{ pendingSets[a.name] }}</span>
            <span v-else-if="pendingSets[a.name] !== undefined" class="badge pend">replacement pending</span>
          </td>
          <td><button class="danger" :disabled="removed.has(a.name)" @click="remove(a)">Remove</button></td>
        </tr>
        <tr v-for="n in newOnes" class="newrow"><td><code>{{ n }}</code></td><td><span class="badge pend">new: {{ pendingSets[n] }}</span></td><td></td></tr>
        <tr class="addrow">
          <td><input v-model="name" placeholder="name" aria-label="New alias name"></td>
          <td><input v-model="value" placeholder="command" aria-label="New alias command" @keyup.enter="add"></td>
          <td><button class="primary" @click="add">Add</button></td>
        </tr>
      </tbody>
    </table>
    <ul v-if="store.warnings.length" class="warnings"><li v-for="w in store.warnings">{{ w }}</li></ul>
  </section>`,
};
