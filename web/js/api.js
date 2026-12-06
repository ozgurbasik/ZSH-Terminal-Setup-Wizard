// Thin client for the local wizard API. The token comes from the URL once,
// is kept in sessionStorage, and is then removed from the address bar.
const KEY = "wizard-token";

function loadToken() {
  const fromUrl = new URLSearchParams(location.search).get("token");
  if (fromUrl) {
    sessionStorage.setItem(KEY, fromUrl);
    history.replaceState(null, "", location.pathname + location.hash);
  }
  return sessionStorage.getItem(KEY) || "";
}
const token = loadToken();

export class ApiError extends Error {
  constructor(status, data) {
    super((data && data.detail) || `Request failed (${status})`);
    this.status = status;
    this.data = data || {};
  }
}

// Set by the store: called on 401 / 409 so every call behaves the same.
export const hooks = { onExpired() {}, onStale() {} };

async function call(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: { "X-Wizard-Token": token, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (res.status === 401) hooks.onExpired();
  if (res.status === 409) await hooks.onStale();
  if (!res.ok) throw new ApiError(res.status, data);
  return data;
}

export const getState = () => call("GET", "/api/state");
export const preview = (base_hash, changes) => call("POST", "/api/preview", { base_hash, changes });
export const apply = (base_hash, changes) => call("POST", "/api/apply", { base_hash, changes });
export const listBackups = () => call("GET", "/api/backups");
export const restoreBackup = (id) => call("POST", `/api/backups/${encodeURIComponent(id)}/restore`, {});
export const checkPath = (value) => call("POST", "/api/path/check", { value });

// --- plugins ---
const q = (params) => new URLSearchParams(params).toString();
export const plugins = () => call("GET", "/api/plugins");
export const pluginReadme = (name, repo) => call("GET", "/api/plugins/readme?" + q({ name: name || "", repo: repo || "" }));
export const communityPlugins = (refresh) => call("GET", "/api/plugins/community?" + q({ refresh: refresh ? 1 : 0 }));
export const githubStats = (repo) => call("GET", "/api/plugins/github?" + q({ repo }));
export const installPlugin = (name, repo, dryRun) => call("POST", "/api/plugins/install", { name, repo, dry_run: !!dryRun });
export const uninstallPlugin = (name) => call("POST", "/api/plugins/uninstall", { name });
export const myPlugin = (name, action) => call("POST", "/api/plugins/my", { name, action });
