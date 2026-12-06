// Converts text with ANSI color codes (SGR) to safe HTML for previews.
// Text is HTML-escaped; only <span style="color:…;font-weight:…"> is produced.
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const BASE = [[0, 0, 0], [205, 49, 49], [13, 188, 121], [229, 229, 16], [36, 114, 200], [188, 63, 188], [17, 168, 205], [229, 229, 229],
  [102, 102, 102], [241, 76, 76], [35, 209, 139], [245, 245, 67], [59, 142, 234], [214, 112, 214], [41, 184, 219], [255, 255, 255]];

function xterm(n) {
  if (n < 16) return BASE[n];
  if (n < 232) { n -= 16; const v = (x) => (x ? 55 + x * 40 : 0); return [v(Math.floor(n / 36)), v(Math.floor(n / 6) % 6), v(n % 6)]; }
  const g = 8 + (n - 232) * 10; return [g, g, g];
}

const rgb = (c) => `rgb(${c.join(",")})`;

export function ansiToHtml(text) {
  let fg = null, bg = null, bold = false, inv = false, out = "";
  const parts = (text || "").split(/\x1b\[([0-9;]*)m/);
  for (let i = 0; i < parts.length; i++) {
    if (i % 2 === 0) {
      const t = parts[i].replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "").replace(/\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g, "").replace(/\x1b/g, "");
      if (!t) continue;
      let f = fg ? rgb(fg) : null, b = bg ? rgb(bg) : null;
      if (inv) { const x = f; f = b || "var(--term-bg)"; b = x || "var(--term-text)"; }
      const style = (f ? `color:${f};` : "") + (b ? `background:${b};` : "") + (bold ? "font-weight:700;" : "");
      out += style ? `<span style="${style}">${esc(t)}</span>` : esc(t);
      continue;
    }
    const codes = parts[i] === "" ? [0] : parts[i].split(";").map((x) => parseInt(x, 10) || 0);
    for (let j = 0; j < codes.length; j++) {
      const c = codes[j];
      if (c === 0) { fg = null; bg = null; bold = false; inv = false; }
      else if (c === 1) bold = true;
      else if (c === 22) bold = false;
      else if (c === 7) inv = true;
      else if (c === 27) inv = false;
      else if (c === 39) fg = null;
      else if (c === 49) bg = null;
      else if (c >= 30 && c <= 37) fg = BASE[c - 30];
      else if (c >= 90 && c <= 97) fg = BASE[c - 82];
      else if (c >= 40 && c <= 47) bg = BASE[c - 40];
      else if (c >= 100 && c <= 107) bg = BASE[c - 92];
      else if ((c === 38 || c === 48) && codes[j + 1] === 5) {
        const v = xterm(Math.min(255, codes[j + 2] || 0));
        if (c === 38) fg = v; else bg = v;
        j += 2;
      } else if ((c === 38 || c === 48) && codes[j + 1] === 2) {
        const v = [codes[j + 2] || 0, codes[j + 3] || 0, codes[j + 4] || 0].map((x) => Math.min(255, x));
        if (c === 38) fg = v; else bg = v;
        j += 4;
      }
    }
  }
  return out;
}
