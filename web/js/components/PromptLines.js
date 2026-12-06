import { approximate } from "../omp.js";

// The quick, in-browser prompt preview. Each segment is a clickable group of
// colored pieces; the selected one is outlined and a new one slides in.
function pieceStyle(p) {
  const fg = p.fg === "transparent" ? "var(--term-bg)" : p.fg;
  const bg = p.bg && p.bg !== "transparent" ? p.bg : null;
  return (fg ? `color:${fg};` : "") + (bg ? `background:${bg};` : "");
}

function groups(pieces) {
  const out = [];
  for (const p of pieces) {
    const last = out[out.length - 1];
    if (last && last.key === p.key) last.pieces.push(p);
    else out.push({ key: p.key, pieces: [p] });
  }
  return out;
}

export default {
  props: { theme: Object, catalog: Object, selected: String, fresh: String, interactive: Boolean, caret: Boolean },
  emits: ["pick"],
  computed: {
    lines() {
      if (!this.theme) return [];
      let lines;
      try { lines = approximate(this.theme, this.catalog || {}); } catch (e) { return []; }
      while (lines.length > 1 && !lines[0].left.length && !lines[0].right.length) lines.shift();
      return lines.map((l) => ({ left: groups(l.left), right: groups(l.right) }));
    },
  },
  methods: { pieceStyle },
  template: `
  <div class="plines">
    <div v-for="(l, li) in lines" :key="li" class="pline">
      <span v-for="g in l.left" :key="'l' + g.key" class="tseg" :class="{ sel: interactive && g.key === selected, fresh: g.key === fresh, pick: interactive }"
            @click="interactive && $emit('pick', g.key)"><span v-for="(p, pi) in g.pieces" :key="pi" :style="pieceStyle(p)">{{ p.text }}</span></span>
      <span v-if="caret && li === lines.length - 1" class="caret"></span>
      <span class="pfill"></span>
      <span v-for="g in l.right" :key="'r' + g.key" class="tseg" :class="{ sel: interactive && g.key === selected, fresh: g.key === fresh, pick: interactive }"
            @click="interactive && $emit('pick', g.key)"><span v-for="(p, pi) in g.pieces" :key="pi" :style="pieceStyle(p)">{{ p.text }}</span></span>
    </div>
  </div>`,
};
