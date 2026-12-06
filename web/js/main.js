import { createApp } from "../vendor/vue.esm-browser.prod.js";
import { store, reload, showToast } from "./store.js";
import ReviewDialog from "./components/ReviewDialog.js";
import PathScreen from "./screens/PathScreen.js";
import AliasesScreen from "./screens/AliasesScreen.js";
import EnvScreen from "./screens/EnvScreen.js";
import OtherScreen from "./screens/OtherScreen.js";
import BackupsScreen from "./screens/BackupsScreen.js";

const SCREENS = [
  { id: "path", label: "PATH", comp: PathScreen },
  { id: "aliases", label: "Aliases", comp: AliasesScreen },
  { id: "env", label: "Environment", comp: EnvScreen },
  { id: "other", label: "Other config", comp: OtherScreen },
  { id: "backups", label: "Backups", comp: BackupsScreen },
];

// An unknown #hash (typo, old bookmark) falls back to the PATH screen.
if (!SCREENS.some((s) => s.id === store.screen)) store.screen = SCREENS[0].id;

const App = {
  components: { ReviewDialog },
  data() { return { store, screens: SCREENS, reviewing: false, loadError: "" }; },
  computed: {
    current() { return (SCREENS.find((s) => s.id === store.screen) || SCREENS[0]).comp; },
    n() { return store.pending.length; },
  },
  async mounted() {
    try { await reload(); } catch (e) { if (!store.fatal) this.loadError = e.message; }
  },
  template: `
  <div v-if="store.fatal" class="fatal" role="alert">{{ store.fatal }}</div>
  <div v-else-if="loadError" class="fatal" role="alert">Could not load your .zshrc: {{ loadError }}</div>
  <div v-else-if="!store.state" class="fatal">Loading…</div>
  <div v-else class="layout">
    <nav class="sidebar" aria-label="Sections">
      <div class="brand">zsh wizard</div>
      <a v-for="s in screens" :key="s.id" href="#" :class="{ active: store.screen === s.id }"
         @click.prevent="store.screen = s.id">{{ s.label }}</a>
    </nav>
    <div class="main">
      <header>
        <div>Editing <code>{{ store.state.zshrc.path }}</code>
          <span v-if="!store.state.zshrc.exists" class="badge">file doesn't exist yet — it will be created on save</span></div>
        <div v-if="store.state.zshrc.is_symlink" class="muted">It's a symlink: edits go to <code>{{ store.state.zshrc.real_path }}</code></div>
      </header>
      <main><component :is="current" :key="store.screen + store.state.base_hash" /></main>
      <div v-if="n" class="stickybar">
        <span>{{ n }} pending change{{ n === 1 ? "" : "s" }}</span>
        <button @click="store.pending = []; store.warnings = []">Discard</button>
        <button class="primary" @click="reviewing = true">Review &amp; save</button>
      </div>
    </div>
    <ReviewDialog v-if="reviewing" @close="reviewing = false" />
    <div v-if="store.toast" :class="'toast ' + store.toast.kind" role="status">{{ store.toast.text }}</div>
  </div>`,
};

createApp(App).mount("#app");
