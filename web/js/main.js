import { createApp } from "../vendor/vue.esm-browser.prod.js";
import { store, reload } from "./store.js";
import "./appearance.js";
import ReviewDialog from "./components/ReviewDialog.js";
import AppearanceSwitch from "./components/AppearanceSwitch.js";
import SetupScreen from "./screens/SetupScreen.js";
import ClaudeScreen from "./screens/ClaudeScreen.js";
import ExportScreen from "./screens/ExportScreen.js";
import PackageScreen from "./screens/PackageScreen.js";
import PluginsScreen from "./screens/PluginsScreen.js";
import ArtScreen from "./screens/ArtScreen.js";
import ThemeScreen from "./screens/ThemeScreen.js";
import PathScreen from "./screens/PathScreen.js";
import AliasesScreen from "./screens/AliasesScreen.js";
import EnvScreen from "./screens/EnvScreen.js";
import OtherScreen from "./screens/OtherScreen.js";
import BackupsScreen from "./screens/BackupsScreen.js";

const SECTIONS = [
  { title: "Get started", screens: [
    { id: "setup", label: "Setup", ico: "✓", comp: SetupScreen },
    { id: "claude", label: "Claude Code", ico: "✳", comp: ClaudeScreen },
  ] },
  { title: "Look & feel", screens: [
    { id: "plugins", label: "Plugins", ico: "⧉", comp: PluginsScreen },
    { id: "art", label: "Startup art", ico: "✦", comp: ArtScreen },
    { id: "theme", label: "Prompt theme", ico: "❯", comp: ThemeScreen },
  ] },
  { title: "Shell config", screens: [
    { id: "path", label: "PATH", ico: "⇢", comp: PathScreen },
    { id: "aliases", label: "Aliases", ico: "≡", comp: AliasesScreen },
    { id: "env", label: "Environment", ico: "$", comp: EnvScreen },
    { id: "other", label: "Other config", ico: "⋯", comp: OtherScreen },
    { id: "backups", label: "Backups", ico: "↺", comp: BackupsScreen },
  ] },
  { title: "Share", screens: [
    { id: "package", label: "Setup package", ico: "▣", comp: PackageScreen },
    { id: "export", label: "Export setup.sh", ico: "⇩", comp: ExportScreen },
  ] },
];
const SCREENS = SECTIONS.flatMap((s) => s.screens);
const DEFAULT = "setup";

function fromHash() {
  const h = location.hash.slice(1);
  return SCREENS.some((s) => s.id === h) ? h : DEFAULT;
}
// An unknown #hash (typo, old bookmark) falls back to the default screen.
store.screen = fromHash();
window.addEventListener("hashchange", () => { store.screen = fromHash(); });

const App = {
  components: { ReviewDialog, AppearanceSwitch },
  data() { return { store, sections: SECTIONS, reviewing: false, loadError: "" }; },
  computed: {
    current() { return (SCREENS.find((s) => s.id === store.screen) || SCREENS[0]).comp; },
    n() { return store.pending.length; },
  },
  async mounted() {
    try { await reload(); } catch (e) { if (!store.fatal) this.loadError = e.message; }
  },
  methods: {
    go(id) {
      store.screen = id;
      if (location.hash.slice(1) !== id) history.pushState(null, "", "#" + id);
    },
  },
  template: `
  <div v-if="store.fatal" class="fatal" role="alert">{{ store.fatal }}</div>
  <div v-else-if="loadError" class="fatal" role="alert">Could not load your .zshrc: {{ loadError }}</div>
  <div v-else-if="!store.state" class="skeleton" aria-busy="true" aria-label="Loading">
    <div class="sk-side"><div class="sk" style="height:30px;width:70%;margin-bottom:24px"></div>
      <div v-for="i in 8" class="sk" style="height:30px"></div></div>
    <div class="sk-main"><div class="sk" style="height:28px;width:30%"></div><div class="sk" style="height:16px;width:55%;margin-bottom:28px"></div>
      <div v-for="i in 5" class="sk" style="height:46px"></div></div>
  </div>
  <div v-else class="layout">
    <nav class="sidebar" aria-label="Sections">
      <div class="brand"><img src="/static/icon.svg" alt=""><span>zsh wizard</span></div>
      <template v-for="sec in sections" :key="sec.title">
        <div class="navsection">{{ sec.title }}</div>
        <a v-for="s in sec.screens" :key="s.id" class="nav" :href="'#' + s.id" :class="{ active: store.screen === s.id }"
           :aria-current="store.screen === s.id ? 'page' : null" @click.prevent="go(s.id)">
          <span class="ico" aria-hidden="true">{{ s.ico }}</span><span class="label">{{ s.label }}</span>
          <span v-if="s.soon" class="soon">preview</span>
        </a>
      </template>
      <div class="spacer"></div>
      <AppearanceSwitch />
    </nav>
    <div class="main">
      <header>
        <span class="filechip"><span class="dot" aria-hidden="true"></span>Editing <code>{{ store.state.zshrc.path }}</code></span>
        <span v-if="!store.state.zshrc.exists" class="badge">file doesn't exist yet — it will be created on save</span>
        <span v-if="store.state.zshrc.is_symlink" class="muted">It's a symlink: edits go to <code>{{ store.state.zshrc.real_path }}</code></span>
      </header>
      <main>
        <Transition name="screen" mode="out-in">
          <component :is="current" :key="store.screen + store.state.base_hash" />
        </Transition>
      </main>
      <Transition name="bar">
        <div v-if="n" class="stickybar">
          <span><span class="count" :key="n">{{ n }}</span>pending change{{ n === 1 ? "" : "s" }}</span>
          <button @click="store.pending = []; store.warnings = []">Discard</button>
          <button class="primary" @click="reviewing = true">Review &amp; save</button>
        </div>
      </Transition>
    </div>
    <ReviewDialog v-if="reviewing" @close="reviewing = false" />
    <Transition name="toast">
      <div v-if="store.toast" :key="store.toast.id" :class="'toast ' + store.toast.kind" role="status">
        <span class="ti" aria-hidden="true">{{ store.toast.kind === "ok" ? "✓" : "!" }}</span>{{ store.toast.text }}
      </div>
    </Transition>
  </div>`,
};

createApp(App).mount("#app");
