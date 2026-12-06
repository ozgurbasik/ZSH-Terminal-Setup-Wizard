import { store } from "../store.js";

export default {
  computed: {
    omp() { return store.state.omp; },
    theme() { return store.state.theme; },
    ompName() { return this.omp ? this.omp.config_path.split("/").pop() : ""; },
  },
  template: `
  <section>
    <div class="screen-head">
      <h1>Prompt theme</h1>
      <p class="muted">The prompt is the line you type commands on. A theme decides its colors, shapes and the info it shows.</p>
    </div>
    <div class="term" aria-label="Prompt preview">
      <div class="bar"><i></i><i></i><i></i></div>
      <div class="body">
        <div class="line"><span class="seg s1"></span><span class="seg s2">~/code/project</span><span class="seg s3">⎇ main</span></div>
        <div class="line"><span class="prompt-sym">❯</span><span class="caret"></span></div>
      </div>
    </div>
    <p class="muted" style="font-size:12px;margin-top:8px">Sample preview. The live preview of your own theme comes with the editor.</p>

    <h2>Detected in your .zshrc</h2>
    <ul class="rows">
      <li>
        <span class="grow"><b>oh-my-posh</b><br>
          <span v-if="omp"><code>{{ omp.config_path }}</code></span>
          <span v-else class="muted">Not set up.</span></span>
        <span v-if="omp && omp.commented" class="badge">commented out</span>
        <span v-else-if="omp" class="badge ok">active · {{ ompName }}</span>
      </li>
      <li>
        <span class="grow"><b>oh-my-zsh theme</b> <span class="muted">(ZSH_THEME)</span><br>
          <span v-if="theme"><code>{{ theme.name || '""' }}</code></span>
          <span v-else class="muted">Not set.</span></span>
        <span v-if="theme && theme.commented" class="badge">commented out</span>
        <span v-else-if="theme" class="badge ok">active</span>
      </li>
    </ul>
    <div class="notice info" style="margin-top:16px"><span aria-hidden="true">✦</span><div><b>The visual theme editor is coming soon.</b>
      You'll be able to import your oh-my-posh theme, change colors and shapes, add segments such as git, time or Python, and see a live preview.</div></div>
  </section>`,
};
