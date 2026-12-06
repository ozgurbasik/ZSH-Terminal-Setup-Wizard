import { store, queue, unqueue } from "../store.js";
import * as api from "../api.js";

export default {
  data() { return { value: "", position: "append", warn: "" }; },
  computed: {
    store: () => store,
    // The server's up/down swaps with the neighbouring entry in FILE order, so list in file order.
    entries() { return store.state.path_entries; },
    resolved() {
      const byId = new Map(store.state.path_entries.map((e) => [e.id, e.value]));
      return store.state.effective_order.map((id) => byId.get(id) || id);
    },
    removed() { return new Set(store.pending.filter((c) => c.op === "path.remove").map((c) => c.id)); },
    pendingOps() {
      return store.pending.map((c, i) => ({ c, i })).filter((x) => x.c.op.startsWith("path."));
    },
    st() { return store.state; },
  },
  methods: {
    describe(c) {
      if (c.op === "path.add") return `Add ${c.value} (${c.position})`;
      const e = this.entries.find((x) => x.id === c.id);
      const name = e ? e.value : "an entry";
      return c.op === "path.remove" ? `Remove ${name}` : `Move ${name} ${c.direction}`;
    },
    move(id, direction) { queue({ op: "path.move", id, direction }); },
    remove(id) { queue({ op: "path.remove", id }); },
    undo(i) { unqueue(i); },
    async add() {
      const v = this.value.trim();
      if (!v) return;
      this.warn = "";
      try {
        const r = await api.checkPath(v);
        if (r.exists === false) this.warn = `"${v}" doesn't exist on this computer. It was still added to your list — fix the spelling if that's not what you meant.`;
      } catch (e) { /* non-fatal */ }
      queue({ op: "path.add", value: v, position: this.position });
      this.value = "";
    },
  },
  template: `
  <section>
    <h1>PATH</h1>
    <p class="muted">PATH is the list of folders your terminal searches when you type a command. Earlier entries win.</p>
    <h2>Entries in your .zshrc</h2>
    <p class="muted">Listed in file order; the arrows swap an entry with its neighbour in this list (a swap can also flip prepend/append, as the badge shows).</p>
    <p v-if="!entries.length" class="muted">No PATH entries found.</p>
    <ul class="rows">
      <li v-for="(e, i) in entries" :key="e.id" :class="{ struck: removed.has(e.id) }">
        <code class="grow">{{ e.value }}</code>
        <span class="badge">{{ e.position }}</span>
        <span v-if="e.exists === false" class="badge warn">missing folder</span>
        <span v-else-if="e.exists === null" class="badge">uses a variable — can't check</span>
        <button :disabled="i === 0" @click="move(e.id, 'up')" title="Move up" aria-label="Move up">↑</button>
        <button :disabled="i === entries.length - 1" @click="move(e.id, 'down')" title="Move down" aria-label="Move down">↓</button>
        <button class="danger" :disabled="removed.has(e.id)" @click="remove(e.id)">Remove</button>
      </li>
    </ul>
    <form class="addform" @submit.prevent="add">
      <input v-model="value" placeholder="/path/to/folder" aria-label="Folder to add" required>
      <select v-model="position" aria-label="Where to add it">
        <option value="append">append (end)</option><option value="prepend">prepend (start)</option>
      </select>
      <button class="primary">Add</button>
    </form>
    <p v-if="warn" class="notice warn">{{ warn }}</p>

    <div v-if="pendingOps.length" class="pendinglist">
      <h3>Pending on this screen</h3>
      <ul><li v-for="x in pendingOps">{{ describe(x.c) }} <button class="link" @click="undo(x.i)">undo</button></li></ul>
    </div>
    <ul v-if="store.warnings.length" class="warnings"><li v-for="w in store.warnings">{{ w }}</li></ul>

    <h2>Resulting order</h2>
    <p class="muted">Read-only. The order your terminal will search, based on the saved file.</p>
    <ol class="order"><li v-for="p in resolved"><code>{{ p }}</code></li></ol>

    <h2>Set in login files</h2>
    <p class="muted">Read-only. These come from other files such as .zprofile; the wizard doesn't change them.</p>
    <p v-if="!st.login_path_entries.length" class="muted">None.</p>
    <ul class="rows">
      <li v-for="l in st.login_path_entries">
        <code class="grow">{{ l.value }}</code>
        <span class="badge">{{ l.position }}</span>
        <span v-if="l.exists === false" class="badge warn">missing folder</span>
        <span v-else-if="l.exists === null" class="badge">uses a variable — can't check</span>
        <span class="muted">{{ l.file.split('/').pop() }}</span>
      </li>
    </ul>
  </section>`,
};
