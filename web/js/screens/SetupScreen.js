import { store, currentPlugins, setPlugins, showToast, reload } from "../store.js";
import * as api from "../api.js";

const STATUS = { waiting: "waiting", running: "installing…", ok: "done", failed: "failed" };
// Survives the screen re-mounting after a save.
const remembered = { job: null };

export default {
  data() {
    return {
      STATUS, ov: null, error: "", picked: [], confirming: null, password: "", chshOk: false,
      busy: false, dialogError: "", needPassword: false, job: null, jobId: remembered.job, lines: [], timer: null,
    };
  },
  async mounted() {
    await this.load();
    if (store.setupPick && this.ov) {
      // Sent here from another screen (an imported package) with programs to install.
      this.picked = store.setupPick.filter((i) => this.byId[i] && this.byId[i].available && !this.byId[i].installed);
      store.setupPick = null;
    }
    const id = this.jobId || (this.ov && this.ov.job);
    if (id) this.follow(id);
  },
  beforeUnmount() { clearTimeout(this.timer); },
  computed: {
    groups() {
      if (!this.ov) return [];
      return this.ov.groups.map((g) => ({ ...g, items: this.ov.items.filter((i) => i.group === g.id) }))
        .filter((g) => g.items.length);
    },
    byId() { const m = {}; for (const i of (this.ov ? this.ov.items : [])) m[i.id] = i; return m; },
    missingCount() { return this.ov ? this.ov.items.filter((i) => !i.installed).length : 0; },
    running() { return !!(this.job && !this.job.done); },
    needsChsh() { return !!(this.confirming && this.confirming.items.some((i) => this.byId[i] && this.byId[i].confirm)); },
    installedPlugins() {
      if (!this.job || !this.job.done) return [];
      const on = new Set(currentPlugins());
      return Object.entries(this.job.status)
        .filter(([id, s]) => s === "ok" && this.byId[id] && this.byId[id].group === "plugins" && !on.has(id)).map(([id]) => id);
    },
  },
  methods: {
    async load() {
      try { this.ov = await api.setup(); this.error = ""; }
      catch (e) { this.error = e.message; }
      if (this.ov) this.picked = this.picked.filter((id) => this.byId[id] && this.byId[id].available && !this.byId[id].installed);
    },
    isPicked(id) { return this.picked.includes(id); },
    toggle(it) {
      if (this.isPicked(it.id)) { this.picked = this.picked.filter((x) => x !== it.id); return; }
      // Picking something also picks what it needs that is missing.
      const add = [it.id];
      for (const r of it.requires || []) {
        const req = this.byId[r];
        if (req && !req.installed && req.available && !this.isPicked(r)) add.push(r);
      }
      this.picked = [...this.picked, ...add];
    },
    pickAll() {
      this.picked = this.ov.items.filter((i) => i.available && !i.installed && !i.confirm).map((i) => i.id);
    },
    copy(text) {
      navigator.clipboard.writeText(text).then(() => showToast("Copied. Paste it into your terminal."), () => showToast("Couldn't copy.", "err"));
    },
    async review() {
      this.dialogError = ""; this.password = ""; this.chshOk = false; this.needPassword = false;
      try { this.confirming = await api.setupPlan(this.picked); }
      catch (e) { this.error = e.message; }
    },
    async start() {
      this.busy = true; this.dialogError = "";
      try {
        const body = { ids: this.picked, confirm: this.chshOk };
        if (this.password) body.password = this.password;
        const r = await api.setupInstall(body);
        this.password = "";
        this.confirming = null;
        this.lines = [];
        this.follow(r.job);
      } catch (e) {
        this.dialogError = e.message;
        if (e.data.need_password) { this.needPassword = true; this.$nextTick(() => this.$refs.pw && this.$refs.pw.focus()); }
      } finally { this.busy = false; }
    },
    async follow(id) {
      this.jobId = remembered.job = id;
      clearTimeout(this.timer);
      try {
        const snap = await api.setupJob(id, this.lines.length);
        this.lines.push(...snap.lines);
        this.job = snap;
        this.$nextTick(() => { const el = this.$refs.log; if (el) el.scrollTop = el.scrollHeight; });
        if (!snap.done) { this.timer = setTimeout(() => this.follow(id), 700); return; }
        this.picked = [];
        await this.load();
        const failed = Object.values(snap.status).filter((s) => s === "failed").length;
        showToast(failed ? `${failed} item${failed === 1 ? "" : "s"} failed. See the log.` : "All done.", failed ? "err" : "ok");
        if (snap.status["oh-my-zsh"] === "ok") await reload();
      } catch (e) {
        if (e.status === 404) { this.jobId = remembered.job = null; this.job = null; return; }
        this.timer = setTimeout(() => this.follow(id), 2000);
      }
    },
    dismiss() { this.job = null; this.lines = []; this.jobId = remembered.job = null; },
    turnOnPlugins() {
      setPlugins([...currentPlugins(), ...this.installedPlugins]);
      showToast("Turned on. Review & save to update your .zshrc.");
    },
    rowStatus(it) {
      if (this.job && this.job.status[it.id]) return this.job.status[it.id];
      return null;
    },
  },
  template: `
  <section class="setup">
    <div class="screen-head">
      <h1>Setup</h1>
      <p class="muted">Everything a nice terminal needs, in one list. Tick what you want; you'll see every command before it runs.</p>
    </div>
    <div v-if="error" class="error" role="alert">{{ error }}</div>
    <div v-if="!ov && !error" class="rows"><div v-for="i in 6" class="sk" style="height:46px"></div></div>

    <template v-else-if="ov">
      <div class="subbar">
        <span class="badge">{{ ov.platform.pretty }}</span>
        <span class="muted small">{{ missingCount ? missingCount + " not installed yet" : "Everything is installed." }}</span>
        <span class="grow"></span>
        <button class="small-btn" :disabled="running" @click="load">↻ Check again</button>
        <button class="small-btn" :disabled="running" @click="pickAll">Select all missing</button>
      </div>
      <p v-if="!ov.platform.supported" class="notice warn">
        This system isn't supported for automatic installs yet (macOS with Homebrew, or Debian/Ubuntu/WSL with apt).
        You can still see what's installed.
      </p>

      <div v-for="g in groups" :key="g.id" class="sgroup">
        <h2>{{ g.label }}</h2>
        <ul class="rows srows">
          <li v-for="it in g.items" :key="it.id" :class="{ done: it.installed, picked: isPicked(it.id) }">
            <label class="spick">
              <input type="checkbox" :checked="it.installed || isPicked(it.id)" :disabled="it.installed || !it.available || running"
                     :aria-label="'Install ' + it.name" @change="toggle(it)">
            </label>
            <div class="sinfo">
              <div class="sname">{{ it.name }}
                <span v-if="it.installed" class="badge ok">✓ installed</span>
                <span v-else-if="rowStatus(it)" class="badge" :class="{ ok: rowStatus(it) === 'ok', warn: rowStatus(it) === 'failed', pend: rowStatus(it) === 'running' }">
                  <span v-if="rowStatus(it) === 'running'" class="spinner"></span> {{ STATUS[rowStatus(it)] || rowStatus(it) }}</span>
                <span v-else-if="it.sudo" class="badge" title="Needs your password (sudo)">sudo</span>
              </div>
              <div class="muted small">{{ it.desc }}</div>
              <div v-if="it.installed && it.detail" class="muted small sdetail"><code>{{ it.detail }}</code></div>
              <div v-if="!it.installed && it.note" class="muted small">{{ it.note }}</div>
              <div v-if="!it.installed && it.blocked" class="small swarn">{{ it.blocked }}</div>
              <div v-if="!it.installed && it.manual" class="smanual">
                <p class="small">{{ it.manual }}</p>
                <div v-if="it.manual_cmd" class="cmdline"><code class="cmd">{{ it.manual_cmd }}</code>
                  <button class="mini" @click="copy(it.manual_cmd)">Copy</button></div>
              </div>
            </div>
          </li>
        </ul>
      </div>

      <div v-if="job" class="sjob" aria-live="polite">
        <div class="sjob-head">
          <h2>{{ job.done ? "Install finished" : "Installing…" }}</h2>
          <span v-if="!job.done" class="spinner"></span>
          <span class="grow"></span>
          <button v-if="job.done" class="small-btn" @click="dismiss">Hide log</button>
        </div>
        <pre ref="log" class="slog"><span v-for="(l, i) in lines" :key="i" :class="'sl sl-' + l.kind">{{ l.text }}
</span></pre>
        <div v-if="job.done && installedPlugins.length" class="notice info">
          <span>Installed {{ installedPlugins.join(", ") }}. Turn {{ installedPlugins.length === 1 ? "it" : "them" }} on in your .zshrc?</span>
          <button class="primary mini" @click="turnOnPlugins">Turn on</button>
        </div>
        <p v-if="job.done" class="muted small">Open a new terminal window to use what was installed.</p>
      </div>

      <Transition name="fade-swap">
        <div v-if="picked.length && !running" class="sbar">
          <span><span class="count" :key="picked.length">{{ picked.length }}</span>selected to install</span>
          <button @click="picked = []">Clear</button>
          <button class="primary" @click="review">Review &amp; install</button>
        </div>
      </Transition>
    </template>

    <div v-if="confirming" class="overlay" @keydown.esc="confirming = null">
      <div class="dialog" role="dialog" aria-modal="true" aria-label="Review install">
        <h2>Review install</h2>
        <p class="muted">These commands run on your computer, in this order:</p>
        <ol class="splan">
          <li v-for="(s, i) in confirming.steps" :key="i"><code class="cmd">{{ s.label }}</code></li>
        </ol>
        <label v-if="needsChsh" class="check-row">
          <input type="checkbox" v-model="chshOk">
          <span>Yes, make zsh my default shell (new terminal windows will open zsh).</span>
        </label>
        <div v-if="confirming.needs_sudo" class="field spw">
          <label for="sudo-pw">Your computer password <span class="muted small">(for sudo; used for this install only and never saved)</span></label>
          <input id="sudo-pw" ref="pw" v-model="password" type="password" autocomplete="current-password"
                 :placeholder="needPassword ? 'Password needed' : 'Leave empty if sudo doesn’t ask'" @keydown.enter="start">
        </div>
        <div v-if="dialogError" class="error" role="alert">{{ dialogError }}</div>
        <div class="actions">
          <button @click="confirming = null">Cancel</button>
          <button class="primary" :disabled="busy || (needsChsh && !chshOk)" @click="start">
            <span v-if="busy" class="spinner"></span> Install</button>
        </div>
      </div>
    </div>
  </section>`,
};
