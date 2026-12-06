// A tiny, safe Markdown-to-HTML renderer for plugin READMEs.
// Everything is HTML-escaped first; only a fixed set of tags is produced, and
// links are only emitted for http(s) URLs (opened in a new tab, no referrer).

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const SAFE_URL = /^https?:\/\/[^\s"'<>]+$/i;

function inline(text) {
  const codes = [];
  let s = text.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = esc(s);
  s = s.replace(/\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)/g, ""); // linked badges
  s = s.replace(/!\[[^\]]*\]\([^)]*\)/g, ""); // images are not loaded
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)[^)]*\)/g, (m, label, url) => {
    const u = url.replace(/&amp;/g, "&");
    return SAFE_URL.test(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${label}</a>` : label;
  });
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
  s = s.replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  s = s.replace(/<[^>]*$/, (m) => esc(m));
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${esc(codes[+i])}</code>`);
}

export function renderMarkdown(md) {
  const lines = (md || "").replace(/\u0000/g, "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let para = [], list = null, code = null;
  const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } };
  let table = null;
  const flushTable = () => {
    if (!table) return;
    const cells = (r) => r.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((c) => inline(c.trim()));
    const rows = table.filter((r) => !/^\s*\|?\s*:?-{2,}/.test(r));
    const [head, ...body] = rows;
    out.push(`<table><thead><tr>${cells(head).map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>` +
      body.map((r) => `<tr>${cells(r).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("") + "</tbody></table>");
    table = null;
  };
  const flushList = () => { if (list) { out.push(`<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`); list = null; } };
  for (const raw of lines) {
    if (code !== null) {
      if (/^\s*```/.test(raw)) { out.push(`<pre><code>${esc(code.join("\n"))}</code></pre>`); code = null; }
      else code.push(raw);
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(raw)) { flushPara(); flushList(); (table = table || []).push(raw); continue; }
    flushTable();
    if (/^\s*```/.test(raw)) { flushPara(); flushList(); code = []; continue; }
    if (/^\s*<!--.*-->\s*$/.test(raw) || /^\s*<\/?[a-zA-Z][^>]*>\s*$/.test(raw)) continue; // raw HTML lines are skipped
    const h = raw.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/);
    if (h) { flushPara(); flushList(); const n = Math.min(h[1].length + 2, 6); out.push(`<h${n}>${inline(h[2])}</h${n}>`); continue; }
    const li = raw.match(/^\s*([-*+]|\d+[.)])\s+(.*)$/);
    if (li) {
      flushPara();
      const tag = /\d/.test(li[1]) ? "ol" : "ul";
      if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
      list.items.push(li[2]);
      continue;
    }
    if (!raw.trim()) { flushPara(); flushList(); continue; }
    if (/^\s*(---+|\*\*\*+|===+)\s*$/.test(raw)) { flushPara(); flushList(); continue; }
    if (list && /^\s{2,}\S/.test(raw)) { list.items[list.items.length - 1] += " " + raw.trim(); continue; }
    flushList();
    para.push(raw.trim().replace(/^>\s?/, ""));
  }
  if (code !== null) out.push(`<pre><code>${esc(code.join("\n"))}</code></pre>`);
  flushTable(); flushPara(); flushList();
  return out.join("\n");
}
