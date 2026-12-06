import { reactive } from "../vendor/vue.esm-browser.prod.js";
import * as api from "./api.js";

// Shared UI state. `pending` holds change ops that are not saved yet.
export const store = reactive({
  state: null,
  pending: [],
  warnings: [],
  toast: null,
  fatal: null,
  screen: "plugins",
  setupPick: null,
});

let toastTimer = null;
let toastId = 0;
export function showToast(text, kind = "ok") {
  store.toast = { text, kind, id: ++toastId };
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { store.toast = null; }, 6000);
}

export async function reload() {
  store.state = await api.getState();
  store.pending = [];
  store.warnings = [];
}

api.hooks.onExpired = () => {
  store.fatal = "Session expired — restart the wizard from the terminal";
};
api.hooks.onStale = async () => {
  try { await reload(); } catch (e) { /* surfaced by the caller */ }
  showToast("Your .zshrc changed outside the wizard — reloaded", "warn");
};

let seq = 0;
export async function refreshWarnings() {
  const mine = ++seq;
  if (!store.pending.length) { store.warnings = []; return; }
  try {
    const r = await api.preview(store.state.base_hash, store.pending);
    if (mine === seq) store.warnings = r.warnings || [];
  } catch (e) { /* the review dialog reports real errors */ }
}

export function queue(op) {
  store.pending.push(op);
  refreshWarnings();
}
export function unqueue(index) {
  store.pending.splice(index, 1);
  refreshWarnings();
}

// Plugins: the list as it will be after saving (pending plugins.set wins).
export function currentPlugins() {
  for (let i = store.pending.length - 1; i >= 0; i--) {
    if (store.pending[i].op === "plugins.set") return store.pending[i].names.slice();
  }
  return (store.state.plugins || []).slice();
}

export function setPlugins(names) {
  const saved = store.state.plugins || [];
  store.pending = store.pending.filter((c) => c.op !== "plugins.set");
  const same = names.length === saved.length && names.every((n, i) => n === saved[i]);
  if (!same || store.state.plugins === null) {
    if (!(store.state.plugins === null && !names.length)) store.pending.push({ op: "plugins.set", names: names.slice() });
  }
  refreshWarnings();
}
