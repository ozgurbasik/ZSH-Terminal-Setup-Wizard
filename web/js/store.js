import { reactive } from "../vendor/vue.esm-browser.prod.js";
import * as api from "./api.js";

// Shared UI state. `pending` holds change ops that are not saved yet.
export const store = reactive({
  state: null,
  pending: [],
  warnings: [],
  toast: null,
  fatal: null,
  screen: "path",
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
async function refreshWarnings() {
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
