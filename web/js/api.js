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

// --- startup art ---
async function raw(method, url, body, headers) {
  const res = await fetch(url, { method, body, headers: { "X-Wizard-Token": token, ...(headers || {}) } });
  if (res.status === 401) hooks.onExpired();
  if (!res.ok) {
    let data = null;
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    throw new ApiError(res.status, data);
  }
  return res;
}
const blobCache = new Map();
export const art = () => call("GET", "/api/art");
export async function artBlobUrl(kind, name, mtime) {
  const k = `${kind}/${name}/${mtime || ""}`;
  if (!blobCache.has(k)) {
    const p = raw("GET", "/api/art/file?" + q({ kind, name })).then((r) => r.blob()).then((b) => URL.createObjectURL(b));
    blobCache.set(k, p);
    p.catch(() => blobCache.delete(k));
  }
  return blobCache.get(k);
}
export const artText = (name) => raw("GET", "/api/art/file?" + q({ kind: "text", name })).then((r) => r.text());
export const uploadArt = (file, kind) =>
  raw("POST", "/api/art/upload?" + q({ kind: kind || "", name: file.name }), file, { "Content-Type": "application/octet-stream" }).then((r) => r.json());
export const downloadArt = (url) => call("POST", "/api/art/download", { url });
export const importArt = (index) => call("POST", "/api/art/import", { index });
export const deleteArt = (kind, name) => call("POST", "/api/art/delete", { kind, name });
export const saveArtSettings = (s) => call("POST", "/api/art/settings", s);
export const textArt = (body) => call("POST", "/api/art/text", body);
export const giphyKey = (key) => call("POST", "/api/art/giphy/key", { key });
export const giphySearch = (query, offset) => call("GET", "/api/art/giphy/search?" + q({ q: query, offset: offset || 0 }));

// --- prompt theme ---
export const theme = () => call("GET", "/api/theme");
export const loadTheme = (id) => call("GET", "/api/theme/load?" + q({ id }));
export const renderTheme = (body, width) => call("POST", "/api/theme/render", { theme: body, width });
export const saveTheme = (body) => call("POST", "/api/theme/save", body);
export const deleteTheme = (id) => call("POST", "/api/theme/delete", { id });

// Setup checklist
export const setup = () => call("GET", "/api/setup");
export const setupPlan = (ids) => call("POST", "/api/setup/plan", { ids });
export const setupInstall = (body) => call("POST", "/api/setup/install", body);
export const setupJob = (id, since) => call("GET", `/api/setup/job/${encodeURIComponent(id)}?` + q({ since: since || 0 }));

// Claude Code
export const claude = () => call("GET", "/api/claude");
export const claudeConnection = (method, values) => call("POST", "/api/claude/connection", { method, values });
export const claudeSettingsPreview = (changes) => call("POST", "/api/claude/settings/preview", { changes });
export const claudeSettingsSave = (changes, base_hash) => call("POST", "/api/claude/settings/save", { changes, base_hash });

// Export
export const exportSummary = () => call("GET", "/api/export");
export const exportScript = () => raw("POST", "/api/export/setup.sh");

// Setup packages (.zwpkg)
export const packageExport = () => raw("POST", "/api/package/export");
export const packageImport = (file) =>
  raw("POST", "/api/package/import", file, { "Content-Type": "application/octet-stream" }).then((r) => r.json());
export const packagePlan = (body) => call("POST", "/api/package/plan", body);
export const packageApply = (body) => call("POST", "/api/package/apply", body);
