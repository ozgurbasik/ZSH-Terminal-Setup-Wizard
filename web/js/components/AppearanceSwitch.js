import { appearance, toggleAppearance } from "../appearance.js";

export default {
  computed: {
    dark() { return appearance.mode === "dark"; },
  },
  methods: { toggle: toggleAppearance },
  template: `
  <button type="button" class="appearance" :aria-pressed="dark ? 'true' : 'false'"
          :aria-label="dark ? 'Switch to light mode' : 'Switch to dark mode'"
          :title="dark ? 'Switch to light mode' : 'Switch to dark mode'" @click="toggle">
    <span class="label">{{ dark ? "Dark mode" : "Light mode" }}</span>
    <span class="sw" aria-hidden="true">
      <span class="star" style="top:6px;left:9px"></span>
      <span class="star" style="top:17px;left:15px"></span>
      <span class="star" style="top:9px;left:21px"></span>
      <span class="knob"></span>
    </span>
  </button>`,
};
