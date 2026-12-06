// oh-my-posh theme helpers for the editor: a quick in-browser approximation of
// the prompt (sample values, no shell) and the theme-wide layout operations.
// The exact preview comes from oh-my-posh itself (see /api/theme/render).

export const PL = ""; // powerline arrow
export const DIAMOND_L = "";
export const DIAMOND_R = "";
export const SPECIAL_COLORS = ["transparent", "parentBackground", "parentForeground", "background", "foreground"];
const NAMED = {
  black: "#000000", red: "#cd3131", green: "#0dbc79", yellow: "#e5e510", blue: "#2472c8", magenta: "#bc3fbc",
  cyan: "#11a8cd", white: "#e5e5e5", darkGray: "#666666", lightRed: "#f14c4c", lightGreen: "#23d18b",
  lightYellow: "#f5f543", lightBlue: "#3b8eea", lightMagenta: "#d670d6", lightCyan: "#29b8db", lightWhite: "#ffffff",
};
const GLOBAL = { PhysicalTotalMemory: 17179869184, PhysicalAvailableMemory: 9663676416, UserName: "you", HostName: "macbook", Shell: "zsh", Code: 0, Root: false, PWD: "~/my-project",
  Folder: "my-project", OS: "darwin", Env: {} };

export const clone = (o) => JSON.parse(JSON.stringify(o));

// --- template approximation -------------------------------------------------------

function lookup(path, data) {
  if (path === "." || path === "") return "";
  let cur = data;
  for (const k of path.replace(/^\./, "").split(".")) {
    if (cur == null || typeof cur !== "object" || !(k in cur)) return undefined;
    cur = cur[k];
  }
  return cur;
}

function tokens(expr) {
  return expr.match(/"(?:[^"\\]|\\.)*"|`[^`]*`|\(|\)|[^\s()]+/g) || [];
}

function atom(tok, data) {
  if (tok == null) return undefined;
  if (/^["`]/.test(tok)) return tok.slice(1, -1);
  if (/^-?\d+(\.\d+)?$/.test(tok)) return parseFloat(tok);
  if (tok === "true" || tok === "false") return tok === "true";
  if (tok.startsWith(".")) return lookup(tok, data);
  return undefined;
}

const truthy = (v) => !(v === undefined || v === null || v === false || v === 0 || v === "" ||
  (typeof v === "object" && Object.keys(v).length === 0));

function command(toks, data, piped, isPipe) {
  const args = toks.slice(1).map((t) => atom(t, data));
  if (isPipe) args.push(piped);
  const [a, b] = args;
  switch (toks[0]) {
    case "gt": return a > b; case "lt": return a < b; case "ge": return a >= b; case "le": return a <= b;
    case "eq": return args.slice(1).some((x) => x === a); case "ne": return a !== b;
    case "not": return !truthy(a);
    case "and": return args.every(truthy) ? args[args.length - 1] : args.find((x) => !truthy(x));
    case "or": return args.find(truthy) ?? args[args.length - 1];
    case "upper": return String(args[args.length - 1] ?? "").toUpperCase();
    case "lower": return String(args[args.length - 1] ?? "").toLowerCase();
    case "len": return (args[0] ?? "").length || 0;
    case "add": return args.reduce((x, y) => (+x || 0) + (+y || 0), 0);
    case "sub": return (+a || 0) - (+b || 0);
    case "mul": return args.reduce((x, y) => (+x || 0) * (+y || 0), 1);
    case "div": return +b ? (+a || 0) / +b : 0;
    case "round": { const n = +args[isPipe ? args.length - 1 : 0] || 0, d = isPipe ? +a || 0 : +b || 0; return +n.toFixed(Math.max(0, Math.min(6, d))); }
    case "float64": case "int": return +(args[args.length - 1]) || 0;
    case "printf": return String(a ?? "").replace(/%[-+ #0-9.]*[a-zA-Z]/g, () => String(args.shift() ?? ""));
    default: {
      if (toks[0].startsWith(".") || /^["`\d]/.test(toks[0])) return atom(toks[0], data);
      // Unknown function (round, date, trunc, …): show its value argument.
      if (isPipe) return piped;
      return args.find((x) => x !== undefined && typeof x !== "object");
    }
  }
}

function evalExpr(expr, data) {
  let inner = expr, prev = null;
  while (inner !== prev && /\(/.test(inner)) {
    prev = inner;
    inner = inner.replace(/\(([^()]*)\)/g, (_m, e) => {
      const v = evalExpr(e, data);
      return typeof v === "number" ? String(v) : typeof v === "boolean" ? String(v) : JSON.stringify(v === undefined ? "" : String(v));
    });
  }
  let val;
  inner.split("|").forEach((part, i) => {
    const t = tokens(part.trim());
    if (t.length) val = command(t, data, val, i > 0);
  });
  return val;
}

// Go-template-ish rendering with sample values. Branches are evaluated, unknown
// functions pass their value through; good enough to show what a template shows.
export function evalTemplate(tpl, data) {
  const parts = String(tpl ?? "").split(/(\{\{-?[\s\S]*?-?\}\})/);
  const stack = [{ on: true, done: false }];
  let out = "";
  for (let i = 0; i < parts.length; i++) {
    let p = parts[i];
    if (i % 2 === 0) {
      if (stack.every((s) => s.on)) out += p;
      continue;
    }
    if (/^\{\{-/.test(p)) out = out.replace(/\s+$/, "");
    const trimNext = /-\}\}$/.test(p);
    p = p.replace(/^\{\{-?\s*/, "").replace(/\s*-?\}\}$/, "");
    const parent = stack.every((s) => s.on);
    const m = p.match(/^(if|with|range|else if|else|end)\b\s*(.*)$/);
    if (m && (m[1] === "if" || m[1] === "with")) {
      const ok = parent && truthy(evalExpr(m[2], data));
      stack.push({ on: ok, done: ok });
    } else if (m && m[1] === "range") {
      stack.push({ on: false, done: true });
    } else if (m && m[1] === "else if") {
      const top = stack[stack.length - 1];
      const ok = !top.done && truthy(evalExpr(m[2], data));
      top.on = ok; top.done = top.done || ok;
    } else if (m && m[1] === "else") {
      const top = stack[stack.length - 1];
      top.on = !top.done; top.done = true;
    } else if (m && m[1] === "end") {
      if (stack.length > 1) stack.pop();
    } else if (parent && !p.startsWith("/*")) {
      const v = evalExpr(p, data);
      if (v !== undefined && v !== null && typeof v !== "object") out += String(v);
    }
    if (trimNext && i + 1 < parts.length) parts[i + 1] = parts[i + 1].replace(/^\s+/, "");
  }
  return out;
}

// --- colors -----------------------------------------------------------------------

export function resolveColor(c, theme, ctx) {
  if (!c || typeof c !== "string") return null;
  if (c.startsWith("p:")) return resolveColor((theme.palette || {})[c.slice(2)], theme, ctx);
  if (c === "transparent") return "transparent";
  if (c === "parentBackground") return ctx.prevBg || null;
  if (c === "parentForeground") return ctx.prevFg || null;
  if (c === "background") return ctx.bg || null;
  if (c === "foreground") return ctx.fg || null;
  if (/^#[0-9a-fA-F]{3,8}$/.test(c)) return c;
  return NAMED[c] || null;
}

function firstTemplate(list, data) {
  for (const t of Array.isArray(list) ? list : []) {
    const v = evalTemplate(t, data).trim();
    if (v) return v;
  }
  return null;
}

// Split "<fg,bg>text</>" color tags into styled pieces.
export function splitTags(text, fg, bg, theme, ctx) {
  const out = [];
  const re = /<([^<>,]*)(?:,([^<>]*))?>([\s\S]*?)<\/>/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push({ text: text.slice(last, m.index), fg, bg });
    const c = { ...ctx, fg, bg };
    out.push({ text: m[3], fg: m[1] ? resolveColor(m[1], theme, c) : fg, bg: m[2] !== undefined && m[2] !== "" ? resolveColor(m[2], theme, c) : bg });
    last = re.lastIndex;
  }
  if (last < text.length) out.push({ text: text.slice(last), fg, bg });
  return out.filter((p) => p.text);
}

// --- approximation ------------------------------------------------------------------

export function sampleFor(type, catalog) {
  const c = catalog[type];
  return { ...GLOBAL, ...(c ? c.sample : {}), Text: "" };
}

function segText(seg, catalog) {
  const tpl = seg.template ?? (catalog[seg.type] ? catalog[seg.type].segment.template : ` ${seg.type} `);
  return evalTemplate(tpl, sampleFor(seg.type, catalog));
}

/** Lines of styled pieces: [{left: [piece], right: [piece]}]; piece = {text, fg, bg, key}. */
export function approximate(theme, catalog) {
  const lines = [{ left: [], right: [] }];
  (theme.blocks || []).forEach((block, bi) => {
    if (block.newline && (bi > 0 || lines[0].left.length)) lines.push({ left: [], right: [] });
    const line = lines[lines.length - 1];
    const side = block.type === "rprompt" || block.alignment === "right" ? line.right : line.left;
    const segs = (block.segments || []).map((s, si) => ({ s, si, text: segText(s, catalog) }))
      .filter((x) => x.text !== "");
    let prevBg = null, prevFg = null;
    segs.forEach((x, k) => {
      const s = x.s, data = sampleFor(s.type, catalog);
      const ctx = { prevBg, prevFg };
      const bg = resolveColor(firstTemplate(s.background_templates, data) || s.background, theme, ctx);
      const fg = resolveColor(firstTemplate(s.foreground_templates, data) || s.foreground, theme, { ...ctx, bg });
      const key = `${bi}:${x.si}`;
      const style = s.style || "plain";
      const push = (pieces) => pieces.forEach((p) => side.push({ ...p, key }));
      const c = { prevBg, prevFg, bg, fg };
      if (style === "diamond" && s.leading_diamond) push(splitTags(s.leading_diamond, bg, null, theme, c));
      push(splitTags(x.text, fg, style === "plain" ? (bg && bg !== "transparent" ? bg : null) : bg, theme, c));
      if (style === "diamond" && s.trailing_diamond) push(splitTags(s.trailing_diamond, bg, null, theme, c));
      if (style === "powerline" || style === "accordion") {
        const next = segs[k + 1];
        const nb = next && ["powerline", "accordion"].includes(next.s.style || "plain")
          ? resolveColor(next.s.background, theme, { prevBg: bg }) : null;
        push(splitTags(s.powerline_symbol || PL, bg, nb, theme, c));
      }
      prevBg = bg; prevFg = fg;
    });
  });
  return lines;
}

// --- structure helpers ---------------------------------------------------------------

export function segLabel(seg, catalog) {
  const c = catalog[seg.type];
  return c ? c.label : seg.type.charAt(0).toUpperCase() + seg.type.slice(1);
}

export function segIcon(seg, catalog) {
  return (catalog[seg.type] && catalog[seg.type].icon) || "•";
}

/** Blocks grouped by line: [{line: 1, blocks: [bi…]}] for the segment list headers. */
export function blockName(theme, bi) {
  let line = 1;
  (theme.blocks || []).forEach((b, i) => { if (i > 0 && i <= bi && b.newline) line++; });
  const b = theme.blocks[bi];
  const side = b.type === "rprompt" ? "right prompt" : b.alignment === "right" ? "right side" : "left";
  return `Line ${line} · ${side}`;
}

const SYMBOLS = ["❯", "$", "λ", "➜", "%", "›", "#", ">", "", ""];
export const PROMPT_SYMBOLS = ["❯", "$", "λ", "➜", "›", "%"];

/** The segment holding the prompt symbol: last segment of the last left block, if it is short text. */
export function symbolSegment(theme) {
  const blocks = theme.blocks || [];
  for (let bi = blocks.length - 1; bi >= 0; bi--) {
    const b = blocks[bi];
    if (b.alignment === "right" || b.type === "rprompt") continue;
    const segs = b.segments || [];
    if (!segs.length) continue;
    const si = segs.length - 1, s = segs[si];
    const t = String(s.template ?? "").replace(/\{\{[\s\S]*?\}\}/g, "").trim();
    if (["text", "status", "root", "exit"].includes(s.type) && t.length <= 4) return { bi, si, seg: s, symbol: t };
    return null;
  }
  return null;
}

export function currentSymbol(theme) {
  const x = symbolSegment(theme);
  if (!x) return null;
  return SYMBOLS.find((s) => x.symbol.endsWith(s)) || null;
}

export function setSymbol(theme, sym) {
  const x = symbolSegment(theme);
  if (x) {
    const old = currentSymbol(theme);
    const tpl = String(x.seg.template ?? "");
    // Keep decorations such as "╰─": replace only the symbol, or add one after them.
    x.seg.template = old && tpl.includes(old) ? tpl.split(old).join(sym) : tpl.replace(/\s*$/, "") + sym + " ";
    return;
  }
  theme.blocks.push({ type: "prompt", alignment: "left", newline: true,
    segments: [{ type: "text", style: "plain", foreground: "#34d399", template: sym + " " }] });
}

/** "one" | "two" | "split" (left + right on the first line). */
export function layoutOf(theme) {
  const blocks = theme.blocks || [];
  if (blocks.some((b) => b.alignment === "right" && b.type !== "rprompt" && (b.segments || []).length)) return "split";
  return blocks.some((b, i) => i > 0 && b.newline) ? "two" : "one";
}

export function setLayout(theme, layout) {
  const blocks = theme.blocks || [];
  const sym = symbolSegment(theme);
  const symSeg = sym ? sym.seg : null;
  const info = [], right = [];
  blocks.forEach((b) => (b.segments || []).forEach((s) => {
    if (s === symSeg) return;
    (b.alignment === "right" && b.type !== "rprompt" ? right : info).push(s);
  }));
  const rprompts = blocks.filter((b) => b.type === "rprompt");
  const base = blocks.find((b) => b.alignment !== "right" && b.type !== "rprompt") || { type: "prompt", alignment: "left" };
  const firstLeft = { ...base, newline: blocks[0] && blocks[0].newline ? true : undefined, segments: [] };
  if (firstLeft.newline === undefined) delete firstLeft.newline;
  const out = [firstLeft];
  if (layout === "one") {
    firstLeft.segments = [...info, ...right, ...(symSeg ? [symSeg] : [])];
  } else {
    firstLeft.segments = layout === "split" ? info : [...info, ...right];
    if (layout === "split") {
      const r = right.length ? right : (firstLeft.segments.length > 1 ? [firstLeft.segments.pop()] : []);
      out.push({ type: "prompt", alignment: "right", segments: r });
    }
    out.push({ type: "prompt", alignment: "left", newline: true,
      segments: symSeg ? [symSeg] : [{ type: "text", style: "plain", foreground: "#34d399", template: "❯ " }] });
  }
  theme.blocks = [...out, ...rprompts];
}

export function newSegment(entry) {
  return clone(entry.segment);
}

export function applyStyle(seg, style) {
  seg.style = style;
  if (style === "diamond") {
    if (!seg.leading_diamond) seg.leading_diamond = DIAMOND_L;
    if (!seg.trailing_diamond) seg.trailing_diamond = DIAMOND_R;
  }
  if ((style === "powerline" || style === "accordion") && !seg.powerline_symbol) seg.powerline_symbol = PL;
  if (style !== "plain" && (!seg.background || seg.background === "transparent")) seg.background = "#e5e7eb";
  if (style !== "plain" && (!seg.foreground)) seg.foreground = "#111827";
}
