import { store } from "../store.js";

export default {
  computed: { other() { return store.state.other; } },
  template: `
  <section>
    <h1>Other config</h1>
    <h2>Left as is — the wizard doesn't change these lines</h2>
    <p v-if="!other.length" class="muted">Nothing here.</p>
    <div v-for="o in other" :key="o.start" class="otherblock">
      <div class="muted">Lines {{ o.start + 1 }}–{{ o.end + 1 }}</div>
      <pre>{{ o.text }}</pre>
    </div>
  </section>`,
};
