"""Runs the editor's prompt approximation (web/js/omp.js) under node, if node is installed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")

SCRIPT = r"""
import * as omp from %(omp)s;
import fs from "fs";
const cat = Object.fromEntries(JSON.parse(fs.readFileSync(%(cat)s)).segments.map((s) => [s.type, s]));
const d = { Code: 1, Path: "~/p", Working: { Changed: true, String: "~2" }, Env: {} };
const out = {
  tpl: [
    omp.evalTemplate("{{ if gt .Code 0 }}X{{ .Code }}{{ else }}OK{{ end }}", d),
    omp.evalTemplate(" {{ .Path }} ", d),
    omp.evalTemplate("{{ .Env.VIRTUAL_ENV | splitList \"/\" | last }}|", d),
    omp.evalTemplate("{{- if .Missing -}} a {{- else -}} b {{- end -}}!", d),
    omp.evalTemplate("{{ if and .Working.Changed (gt .Code 0) }}A{{ else }}B{{ end }}", d),
    omp.evalTemplate("{{ div (sub 10 4) 2 }}", d),
  ],
  tags: omp.splitTags("a<#ff0000,transparent>b</>c", "#fff", null, {}, {}).map((p) => [p.text, p.fg, p.bg]),
  themes: {},
};
for (const f of fs.readdirSync(%(themes)s).filter((n) => n.endsWith(".omp.json"))) {
  const t = JSON.parse(fs.readFileSync(%(themes)s + "/" + f));
  const lines = omp.approximate(t, cat);
  const layouts = {};
  for (const L of ["one", "two", "split"]) {
    const c = omp.clone(t); omp.setLayout(c, L);
    const n = (x) => x.blocks.reduce((a, b) => a + (b.segments || []).length, 0);
    layouts[L] = [omp.layoutOf(c), n(c) >= n(t)];
  }
  const s = omp.clone(t); omp.setSymbol(s, "λ");
  out.themes[f] = { text: lines.map((l) => l.left.map((p) => p.text).join("")).join("\n"), layouts, symbol: omp.currentSymbol(s) };
}
console.log(JSON.stringify(out));
"""


def test_omp_approximation():
    q = lambda p: json.dumps(str(p))
    script = SCRIPT % {"omp": json.dumps((REPO / "web/js/omp.js").as_uri()), "cat": q(REPO / "assets/catalog/omp-segments.json"),
                       "themes": q(REPO / "assets/themes")}
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["tpl"] == ["X1", " ~/p ", "|", "b!", "A", "3"]
    assert out["tags"] == [["a", "#fff", None], ["b", "#ff0000", "transparent"], ["c", "#fff", None]]
    assert "~/my-project" in out["themes"]["minimal.omp.json"]["text"]
    for name, t in out["themes"].items():
        assert t["symbol"] == "λ", name
        for layout, (got, kept) in t["layouts"].items():
            assert got == layout and kept, (name, layout)
