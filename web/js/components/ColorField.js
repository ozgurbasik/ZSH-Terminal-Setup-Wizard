import { SPECIAL_COLORS } from "../omp.js";

// Special oh-my-posh values that make sense for each kind of color.
const SPECIAL_FOR = { bg: ["transparent", "parentBackground", "foreground"], fg: ["transparent", "parentForeground", "background"] };

// Theme colors are data, not UI chrome, so they live here rather than in the CSS tokens.
const SWATCHES = ["#e5e7eb", "#a7f3d0", "#bae6fd", "#c4b5fd", "#fbcfe8", "#fde68a", "#fecaca", "#86efac",
  "#fbbf24", "#f97316", "#db2777", "#7c3aed", "#2563eb", "#059669", "#111827", "#ffffff"];
const SPECIAL_LABEL = { transparent: "none", parentBackground: "like previous", parentForeground: "like previous",
  background: "same as background", foreground: "same as text" };

export default {
  props: { label: String, value: String, palette: Object, allowNone: Boolean, kind: { type: String, default: "bg" } },
  emits: ["update"],
  data() { return { swatches: SWATCHES, specialLabel: SPECIAL_LABEL }; },
  computed: {
    special() { return SPECIAL_FOR[this.kind] || SPECIAL_COLORS; },
    hex() { return /^#[0-9a-fA-F]{6}$/.test(this.value || "") ? this.value : "#000000"; },
    paletteEntries() { return Object.entries(this.palette || {}).filter(([, v]) => typeof v === "string").slice(0, 12); },
  },
  methods: {
    norm(v) { return (v || "").toLowerCase(); },
    typed(e) {
      const v = e.target.value.trim();
      if (v === "" && this.allowNone) this.$emit("update", undefined);
      else if (/^#[0-9a-fA-F]{3,8}$/.test(v) || SPECIAL_COLORS.includes(v) || /^p:[\w-]+$/.test(v)) this.$emit("update", v);
    },
  },
  template: `
  <div class="field">
    <div class="flabel">{{ label }}</div>
    <div class="swatches">
      <button v-for="c in swatches" :key="c" type="button" class="swatch" :class="{ on: norm(c) === norm(value) }"
              :style="{ background: c }" :aria-label="label + ' ' + c" :title="c" @click="$emit('update', c)"></button>
      <button v-for="[n, c] in paletteEntries" :key="'p' + n" type="button" class="swatch pal" :class="{ on: value === 'p:' + n }"
              :style="{ background: c }" :title="'palette: ' + n" :aria-label="label + ' palette ' + n" @click="$emit('update', 'p:' + n)"></button>
      <label class="swatch custom" :title="'Pick any color'"><input type="color" :value="hex" @input="$emit('update', $event.target.value)" :aria-label="label + ' custom color'"></label>
    </div>
    <div class="colorrow">
      <input class="hexin" :value="value || ''" @change="typed" spellcheck="false" :aria-label="label + ' value'" placeholder="#rrggbb">
      <button v-for="s in special" :key="s" type="button" class="mini" :class="{ act: value === s }" @click="$emit('update', s)" :title="s">{{ specialLabel[s] }}</button>
    </div>
  </div>`,
};
