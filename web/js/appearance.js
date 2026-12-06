import { reactive } from "../vendor/vue.esm-browser.prod.js";

const KEY = "wizard-appearance";
const root = document.documentElement;

// boot.js already set data-theme before paint; this mirrors it reactively.
export const appearance = reactive({ mode: root.getAttribute("data-theme") === "dark" ? "dark" : "light" });

function apply(mode) {
  appearance.mode = mode;
  root.setAttribute("data-theme", mode);
}

export function toggleAppearance() {
  const next = appearance.mode === "dark" ? "light" : "dark";
  apply(next);
  try { localStorage.setItem(KEY, next); } catch (e) { /* storage blocked: still switch for this tab */ }
}

// Follow OS changes only until the user picks a mode explicitly.
if (window.matchMedia) {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const onChange = (e) => {
    let stored = null;
    try { stored = localStorage.getItem(KEY); } catch (err) { /* ignore */ }
    if (!stored) apply(e.matches ? "dark" : "light");
  };
  if (mq.addEventListener) mq.addEventListener("change", onChange);
}
