"""オフライン比較ビューワー/カタログ（単一HTML）。

- 方式（Random / Quality-Max / MAP-Elites）を同一 seed・同一 Archive 設定で並べて比較（ヒートマップ・Elite 一覧）
- 複数 seed の平均±標準偏差の表、不合格（ハードゲート違反・生成失敗）の実例、形状重複率
- 候補の選択 → `selection.json` を書き出し → `qd export --selection` で再出力できる
サムネイルは簡易等角（render.py）で、実機撮影や審美評価の代替ではない。
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List

from .export import regenerate
from .interfaces import GeneratorAdapter
from .render import png_data_uri, render_iso


def _load_archives(run_dir: Path, seed: int) -> Dict[str, Dict[str, Any]]:
    out = {}
    for p in sorted(run_dir.glob(f"archive_*_s{seed}.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        out[d["algorithm"]] = d
    return out


def _failure_examples(run_dir: Path, gen: GeneratorAdapter, algo: str, seed: int, k: int = 8) -> List[Dict[str, Any]]:
    path = run_dir / f"evals_{algo}_s{seed}.jsonl"
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["status"] == "generation_error" or not r.get("passed", True):
            rows.append(r)
    out = []
    step = max(1, len(rows) // k)
    for r in rows[::step][:k]:
        item = {"reason": r.get("error") or ",".join(r.get("failures", [])) or "gate", "eval": r["eval"], "thumb": None}
        if r["status"] == "ok":
            try:
                item["thumb"] = png_data_uri(render_iso(gen.generate(r["genotype"], r["seed"]), 110))
            except Exception:
                pass
        out.append(item)
    return out


def build_catalog(category: str, run_dir: Path, gen: GeneratorAdapter, out_html: Path, seed: int = 42,
                  thumb: int = 120) -> Path:
    run_dir = Path(run_dir)
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    archives = _load_archives(run_dir, seed)
    algos: Dict[str, Any] = {}
    for algo, a in archives.items():
        cells = []
        for e in a["elites"]:
            asset = regenerate(gen, e["recipe"], e["content_hash"])
            cells.append({"cell": e["cell"], "fitness": round(e["fitness"], 4), "bd": [round(x, 3) for x in e["bd"]],
                          "id": e["asset_id"], "geom": e["geometry_hash"], "recipe": e["recipe"],
                          "thumb": png_data_uri(render_iso(asset, thumb))})
        algos[algo] = {"grid": a["grid_dims"], "cells": cells, "metrics": a["metrics"], "counters": a["archive_counters"],
                       "failures": _failure_examples(run_dir, gen, algo, seed)}
    data = {"category": category, "seed": seed, "meta": summary["meta"], "summary": summary["summary"],
            "algorithms": algos}
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
                        .replace("__TITLE__", html.escape(f"R11 QD catalog — {category}")), encoding="utf-8")
    return out_html


_TEMPLATE = r"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#0f1220;--panel:#181c30;--ink:#e6e9f5;--mut:#98a0bd;--acc:#7cc4ff;--ok:#6fd58a;--bad:#ff7a7a}
@media (prefers-color-scheme:light){:root{--bg:#f4f5fa;--panel:#fff;--ink:#1d2033;--mut:#5b627d;--acc:#1b6fd1;--ok:#1f8f45;--bad:#c43b3b}}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,"Yu Gothic UI",sans-serif}
header,section{max-width:1280px;margin:0 auto;padding:12px 16px}
h1{font-size:20px;margin:8px 0}h2{font-size:16px;margin:18px 0 8px;color:var(--acc)}
.note{color:var(--mut);font-size:12px}table{border-collapse:collapse;width:100%;background:var(--panel)}
td,th{border-bottom:1px solid #8884;padding:4px 8px;text-align:right;font-variant-numeric:tabular-nums}th:first-child,td:first-child{text-align:left}
.tabs button{background:var(--panel);color:var(--ink);border:1px solid #8886;padding:6px 12px;cursor:pointer;margin-right:4px}
.tabs button.on{border-color:var(--acc);color:var(--acc)}
.compare{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px}
.card{background:var(--panel);padding:8px;border-radius:6px}
.heat{display:grid;gap:1px;margin:6px 0}.heat div{aspect-ratio:1;font-size:0}
.gal{display:flex;flex-wrap:wrap;gap:6px}.item{position:relative;width:__W__px}
.item img{width:100%;display:block;border-radius:4px;image-rendering:pixelated}
.item label{position:absolute;top:2px;left:2px;background:#000a;color:#fff;font-size:11px;padding:0 4px;border-radius:3px}
.item .f{font-size:11px;color:var(--mut)}.item.sel img{outline:3px solid var(--acc)}
.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}
button.act{background:var(--acc);color:#fff;border:0;padding:6px 12px;border-radius:4px;cursor:pointer}
select,input{background:var(--panel);color:var(--ink);border:1px solid #8886;padding:3px}
.bad{color:var(--bad)}.fail{width:110px;font-size:11px;color:var(--mut)}
</style></head><body>
<header><h1>__TITLE__</h1>
<div class="note">サムネイルは簡易等角表示（実機撮影・審美評価の代替ではない）。Coverage は埋まったセル/総セル、独立指標はElite間3視点シルエット距離（探索が最適化していない指標）。Random が強い結果もそのまま表示する。</div></header>
<section><h2>方式比較（複数 seed の平均±標準偏差）</h2><div id="sum"></div></section>
<section><h2>同一 seed の Archive 比較</h2><div class="tabs" id="tabs"></div><div class="compare" id="cmp"></div></section>
<section><h2>Elite 一覧・選定</h2>
<div class="bar"><label>方式 <select id="algo"></select></label><label>並び <select id="sort"><option value="fit">Fitness 降順</option><option value="cell">セル順</option><option value="bd0">BD1 昇順</option></select></label>
<span id="count"></span><button class="act" id="dl">選定を selection.json に保存</button></div>
<div class="gal" id="gal"></div>
<div class="note" id="recipe"></div></section>
<section><h2>不合格・生成失敗の実例</h2><div class="note">Archive には登録されない候補。理由はハードゲートの記録。</div><div class="gal" id="fails"></div></section>
<script>
const D=__DATA__;const sel=new Set();const A=D.algorithms;
const fmt=(m,k,d=3)=>m[k].mean.toFixed(d)+" ± "+m[k].std.toFixed(d);
(function(){let h="<table><tr><th>方式</th><th>Coverage</th><th>QD Score</th><th>Mean Elite Fitness</th><th>Elite間シルエット距離</th><th>形状重複率</th><th>有効率</th><th>ms/eval</th></tr>";
for(const [a,m] of Object.entries(D.summary))h+=`<tr><td>${a} (n=${m.runs})</td><td>${fmt(m,'coverage')}</td><td>${fmt(m,'qd_score',1)}</td><td>${fmt(m,'mean_elite_fitness')}</td><td>${fmt(m,'elite_mean_silhouette_distance')}</td><td>${fmt(m,'duplicate_geometry_rate')}</td><td>${fmt(m,'valid_rate')}</td><td>${m.ms_per_eval.mean.toFixed(1)}</td></tr>`;
document.getElementById('sum').innerHTML=h+"</table><div class='note'>予算 "+D.meta.budget+" ・ seeds "+D.meta.seeds.join(",")+" ・ BD "+D.meta.bd.join(" × ")+"</div>"})();
(function(){const c=document.getElementById('cmp');for(const [a,v] of Object.entries(A)){const [gx,gy]=v.grid;const cells={};v.cells.forEach(e=>cells[e.cell.join(',')]=e);
let h=`<div class="card"><b>${a}</b> <span class="note">seed ${D.seed} ・ elites ${v.cells.length}/${gx*gy} ・ qd ${v.metrics.qd_score.toFixed(1)} ・ out_of_range ${v.counters.out_of_range}</span><div class="heat" style="grid-template-columns:repeat(${gy},1fr)">`;
for(let i=0;i<gx;i++)for(let j=0;j<gy;j++){const e=cells[i+','+j];const f=e?e.fitness:null;h+=`<div title="${e?e.id+' f='+f:'empty'}" style="background:${f===null?'#8883':`hsl(${200-Math.round(f*120)} 70% ${35+Math.round(f*25)}%)`}"></div>`}
c.innerHTML+=h+"</div><div class='note'>BDセルの色=Fitness（灰=空。空セルは到達不能の意味ではない）</div></div>"}})();
const algoSel=document.getElementById('algo'),sortSel=document.getElementById('sort');
Object.keys(A).forEach(a=>algoSel.add(new Option(a,a)));algoSel.value=A.map_elites?'map_elites':Object.keys(A)[0];
function draw(){const v=A[algoSel.value];let L=v.cells.slice();const s=sortSel.value;
if(s==='fit')L.sort((x,y)=>y.fitness-x.fitness);else if(s==='cell')L.sort((x,y)=>x.cell[0]-y.cell[0]||x.cell[1]-y.cell[1]);else L.sort((x,y)=>x.bd[0]-y.bd[0]);
document.getElementById('gal').innerHTML=L.map(e=>`<div class="item ${sel.has(e.id)?'sel':''}" data-id="${e.id}"><label><input type="checkbox" ${sel.has(e.id)?'checked':''}> ${e.cell.join(',')}</label><img src="${e.thumb}"><div class="f">f=${e.fitness} bd=${e.bd.join(' / ')}</div></div>`).join('');
document.getElementById('count').textContent=`選定 ${sel.size} 件`;
document.querySelectorAll('.item').forEach(n=>n.onclick=()=>{const id=n.dataset.id;sel.has(id)?sel.delete(id):sel.add(id);const e=v.cells.find(x=>x.id===id);document.getElementById('recipe').textContent=JSON.stringify(e.recipe);draw()})}
algoSel.onchange=sortSel.onchange=draw;draw();
document.getElementById('dl').onclick=()=>{const out=[];for(const v of Object.values(A))for(const e of v.cells)if(sel.has(e.id))out.push({asset_id:e.id,recipe:e.recipe,fitness:e.fitness});
const b=new Blob([JSON.stringify({category:D.category,selected:out},null,1)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='selection.json';a.click()};
document.getElementById('fails').innerHTML=Object.entries(A).flatMap(([a,v])=>v.failures.map(f=>`<div class="fail">${f.thumb?`<img src="${f.thumb}" width="110">`:'<div style="height:60px"></div>'}<div class="bad">${a}</div>${f.reason}</div>`)).join('')||'<span class="note">なし</span>';
</script></body></html>""".replace("__W__", "120")
