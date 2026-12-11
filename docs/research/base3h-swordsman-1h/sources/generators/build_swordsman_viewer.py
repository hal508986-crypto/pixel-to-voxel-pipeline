#!/usr/bin/env python3
"""3頭身ボクセル片手剣士 比較検証用自己完結HTMLビューワー生成スクリプト。

主な機能:
- Baseline / Round 1 / Round 2 / Round 3 / Final Best の gzip+base64 埋め込み（外部CDN不要・完全オフライン動作）
- 2画面 / 4画面 同時比較＋「Baseline vs Final ワンクリック比較」ボタン
- 全13クリップ切替（剣士9クリップ＋正本基本4クリップ）
- 再生/一時停止/速度(0.25x〜2x)/フレーム送り(-1f/+1f)/シークバー/ループ切替（非ループクリップは自然停止を尊重）
- 位相一致同期 (Phase Sync) vs 実時間同期 (Real-Time Sync)
- 視点同期ドラッグ回転・ズーム・プリセット (Quarter / Front / Side-L / Side-R / Back / Top)
- 武器表示ON/OFF・ボーン骨格表示ON/OFF・剣先＆グリップ軌跡ON/OFF・グリッドON/OFF
- 攻撃フェーズ表示（構え/予備動作/本動作/フォロースルー/残心/復帰）
- リアルタイム剣先速度グラフ（比較2候補の重ね描き＋再生位置カーソル）
- 候補別 Agent B 評価スコア・技術監査バッジ・定量メトリクス実データ表示
- 任意 GLB ファイルのドラッグ＆ドロップ読み込み対応
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def _find_glb(folder: Path) -> Optional[Path]:
    for pat in ("swordsman_final.glb", "swordsman_round3.glb", "swordsman_round2.glb", "swordsman_round1.glb", "swordsman_baseline.glb"):
        p = folder / pat
        if p.exists():
            return p
    glbs = sorted(folder.glob("*.glb"))
    return glbs[0] if glbs else None


def load_candidate_bundle(cid: str, label: str, folder: Path, meta_desc: str) -> Optional[dict]:
    glb_path = _find_glb(folder)
    if glb_path is None:
        return None
    glb_gz = gzip.compress(glb_path.read_bytes(), compresslevel=9)
    glb_gz_b64 = base64.b64encode(glb_gz).decode("ascii")

    audit_path = folder / "audit.json"
    telem_path = folder / "telemetry.json"
    eval_path = folder / "evaluation.json"

    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
    telem = json.loads(telem_path.read_text(encoding="utf-8")) if telem_path.exists() else {}
    ev = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None

    traj = {}
    telem_clips = telem.get("clips", telem) if isinstance(telem, dict) else {}
    for cn, cd in telem_clips.items():
        if not isinstance(cd, dict):
            continue
        def r3(arr):
            return [[round(float(x), 4) for x in pt] for pt in arr]
        traj[cn] = {
            "blade_tip": r3(cd.get("blade_tip_xyz", cd.get("blade_tip_m", []))),
            "grip": r3(cd.get("grip_xyz", cd.get("grip_m", []))),
            "com": r3(cd.get("com_estimated_xyz", cd.get("com_m", []))),
            "speed": [round(float(v), 2) for v in cd.get("blade_tip_speed_m_s", [])],
            "foot_l_y": [round(float(v), 2) for v in cd.get("foot_l_y_vox", cd.get("foot_l_min_y_vox", []))],
            "foot_r_y": [round(float(v), 2) for v in cd.get("foot_r_y_vox", cd.get("foot_r_min_y_vox", []))],
        }

    compact_clips = {}
    for cn, cm in audit.get("per_clip_metrics", {}).items():
        compact_clips[cn] = {
            "frames": cm.get("frames"),
            "loop": cm.get("loop"),
            "peak_speed": cm.get("peak_blade_tip_speed_m_s"),
            "peak_frame": cm.get("peak_blade_tip_speed_frame"),
            "contrast": cm.get("blade_speed_contrast_ratio"),
            "min_wpn_y": cm.get("min_weapon_y_vox_subframe"),
            "wpn_overlap": cm.get("weapon_body_overlap_cells"),
            "low_foot": cm.get("lowest_foot_y_vox"),
            "grip_err": cm.get("max_grip_pos_err_vox"),
            "max_rot": cm.get("max_world_rot_deg_per_frame"),
            "com_range": cm.get("estimated_com_range_vox"),
            "virtual_belt": cm.get("virtual_belt"),
        }

    compact_eval = None
    if ev:
        ov = ev.get("overall_verdict", {})
        c_scores = {}
        for cn, cd in ev.get("clips", {}).items():
            c_scores[cn] = {
                "score": cd.get("scaled_score_100"),
                "pass": cd.get("pass"),
                "obs": cd.get("observations", ""),
            }
        compact_eval = {
            "status": ov.get("status"),
            "avg": ov.get("overall_average_score"),
            "min_clip": ov.get("per_clip_min_score_observed"),
            "critical_defects": ov.get("critical_defect_count"),
            "clips": c_scores,
        }

    return {
        "id": cid,
        "label": label,
        "desc": meta_desc,
        "glb_gz_b64": glb_gz_b64,
        "gates": audit.get("gates", {}),
        "repo_audit": {
            "errors": audit.get("repo_audit_summary", {}).get("errors"),
            "warnings": audit.get("repo_audit_summary", {}).get("warnings"),
            "pass": audit.get("repo_audit_summary", {}).get("pass"),
        },
        "khronos": audit.get("khronos_validator", {}),
        "clips_metrics": compact_clips,
        "eval": compact_eval,
        "traj": traj,
    }


def build_viewer(research_root: Path, out_html: Path) -> Path:
    candidates_spec = [
        ("baseline", "Baseline (初期ベース)", research_root / "baseline", "Stage 1 初期ベースライン（技術・視覚課題あり）"),
        ("round_01", "Round 1 (Style_X統合)", research_root / "round_01", "Stage 3 Round 1（全技術ゲート0e/0w達成）"),
        ("round_02", "Round 2 (移動継承・直線突き)", research_root / "round_02", "Stage 3 Round 2（正本Walk/Dash下半身継承・水平直線突き・48fコンボ）"),
        ("round_03", "Round 3 (最終仕上げ)", research_root / "round_03", "Stage 3 Round 3（最終ブラッシュアップ版）"),
        ("final_best", "Final Best (最終統合版)", research_root / "final_best", "Stage 4 Best-of-Round 最終採用版"),
    ]
    bundle = {}
    for cid, lbl, folder, desc in candidates_spec:
        if folder.exists():
            b = load_candidate_bundle(cid, lbl, folder, desc)
            if b is not None:
                bundle[cid] = b

    bundle_json = json.dumps(bundle, ensure_ascii=False)
    html = _HTML_TEMPLATE.replace("__BUNDLE_JSON__", bundle_json)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    print(f"Built Swordsman Comparison Viewer: {out_html} ({out_html.stat().st_size / 1024:.1f} KB, {len(bundle)} candidates)")
    return out_html


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>3頭身ボクセル片手剣士 比較検証ビューワー</title>
<style>
  :root {
    --bg: #0c1118; --panel: #141c27; --card: #0f1620; --border: #263345;
    --text: #e6edf3; --muted: #8b9bb0; --accent: #4ea1ff;
    --good: #3fb950; --warn: #d29922; --bad: #f85149; --purple: #a371f7;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Hiragino Kaku Gothic ProN", sans-serif; background: var(--bg); color: var(--text); display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
  header { background: var(--panel); border-bottom: 1px solid var(--border); padding: 7px 10px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  header h1 { font-size: 13px; margin: 0 6px 0 0; color: #fff; white-space: nowrap; }
  .grp { display: flex; align-items: center; gap: 4px; background: var(--card); padding: 3px 6px; border-radius: 6px; border: 1px solid var(--border); }
  label { font-size: 11px; color: var(--muted); white-space: nowrap; }
  select, button { background: #1d2736; color: var(--text); border: 1px solid var(--border); border-radius: 4px; padding: 3px 7px; font-size: 11px; cursor: pointer; }
  button:hover, select:hover { border-color: var(--accent); }
  button.active { background: var(--accent); color: #071019; border-color: var(--accent); font-weight: 700; }
  button.cta { background: linear-gradient(135deg, #2b6cb0, #4ea1ff); color: #fff; border-color: #63b3ed; font-weight: 700; }
  .main { display: flex; flex: 1; min-height: 0; }
  .viewports { flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 6px; padding: 6px; min-width: 0; }
  .viewports.grid4 { grid-template-columns: 1fr 1fr; grid-template-rows: 1fr 1fr; }
  .vp-card { background: var(--panel); border: 1px solid var(--border); border-radius: 7px; display: flex; flex-direction: column; overflow: hidden; position: relative; }
  .vp-head { padding: 4px 8px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; font-size: 11px; background: #111823; gap: 6px; }
  .vp-head select { max-width: 210px; }
  .vp-sub { padding: 3px 8px; font-size: 10px; color: var(--muted); background: #0e141d; border-bottom: 1px solid #1d2736; display: flex; justify-content: space-between; align-items: center; gap: 6px; font-variant-numeric: tabular-nums; }
  .pill { padding: 1px 6px; border-radius: 3px; font-weight: 700; font-size: 10px; }
  .pill.on { background: rgba(63,185,80,0.2); color: var(--good); }
  .pill.air { background: rgba(78,161,255,0.2); color: var(--accent); }
  .pill.atk { background: rgba(248,81,73,0.24); color: #ff7b72; }
  .pill.ant { background: rgba(210,153,34,0.24); color: #e3b341; }
  .pill.zan { background: rgba(163,113,247,0.24); color: #d2a8ff; }
  .vp-canvas { width: 100%; height: 100%; display: block; cursor: grab; background: #eaf0f7; flex: 1; min-height: 0; }
  .vp-canvas:active { cursor: grabbing; }
  .sidebar { width: 390px; background: var(--panel); border-left: 1px solid var(--border); padding: 8px; overflow-y: auto; font-size: 11px; display: flex; flex-direction: column; gap: 8px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 8px; }
  .card h3 { margin: 0 0 6px 0; font-size: 12px; color: var(--accent); display: flex; justify-content: space-between; align-items: center; }
  .badge { display: inline-block; padding: 1px 5px; border-radius: 3px; font-weight: 700; font-size: 10px; }
  .badge.pass { background: rgba(63,185,80,0.2); color: var(--good); }
  .badge.fail { background: rgba(248,81,73,0.2); color: var(--bad); }
  table { width: 100%; border-collapse: collapse; font-size: 10.5px; font-variant-numeric: tabular-nums; }
  th, td { padding: 3px 4px; border-bottom: 1px solid #1e2836; text-align: left; }
  th { color: var(--muted); font-weight: 600; }
  .timeline { background: var(--panel); border-top: 1px solid var(--border); padding: 6px 10px; display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
  input[type=range] { accent-color: var(--accent); }
  #scrubber { flex: 1; min-width: 150px; }
  #speedGraph { width: 100%; height: 115px; display: block; background: #0a0f16; border-radius: 4px; border: 1px solid #1f2b3c; }
  .drop-overlay { position: fixed; inset: 0; background: rgba(12,17,24,0.88); border: 3px dashed var(--accent); display: none; align-items: center; justify-content: center; font-size: 20px; font-weight: 700; color: var(--accent); z-index: 999; pointer-events: none; }
  .drop-overlay.show { display: flex; }
  .obs-box { font-size: 10.5px; color: #c9d5e2; line-height: 1.45; max-height: 110px; overflow-y: auto; }
</style>
</head>
<body>
<div class="drop-overlay" id="dropOverlay">GLB ファイルをドロップして比較候補へ追加</div>
<header>
  <h1>3頭身片手剣士 比較ビューワー</h1>
  <button class="cta" id="btnQuickCompare" title="左にBaseline、右にFinal Bestを即座に並べて比較">⚡ Baseline vs Final</button>
  <div class="grp">
    <label>画面:</label>
    <button class="lay-btn active" data-lay="2">2画面</button>
    <button class="lay-btn" data-lay="4">4画面</button>
  </div>
  <div class="grp">
    <label>クリップ:</label>
    <select id="selClip"></select>
  </div>
  <div class="grp">
    <label>同期:</label>
    <button class="sync-btn active" data-sync="phase">位相一致</button>
    <button class="sync-btn" data-sync="realtime">実時間</button>
  </div>
  <div class="grp">
    <label>視点:</label>
    <button class="cam-btn active" data-az="40" data-el="24">クォーター</button>
    <button class="cam-btn" data-az="0" data-el="6">正面</button>
    <button class="cam-btn" data-az="90" data-el="6">左側面</button>
    <button class="cam-btn" data-az="-90" data-el="6">右側面</button>
    <button class="cam-btn" data-az="180" data-el="8">背面</button>
    <button class="cam-btn" data-az="0" data-el="86">真上</button>
  </div>
  <div class="grp">
    <label><input type="checkbox" id="chkWeapon" checked> 武器</label>
    <label><input type="checkbox" id="chkBones"> 骨格</label>
    <label><input type="checkbox" id="chkTraj" checked> 剣先軌跡</label>
    <label><input type="checkbox" id="chkGrid" checked> グリッド</label>
  </div>
  <div class="grp">
    <label style="cursor:pointer;" for="fileInput">📂 GLB読込</label>
    <input type="file" id="fileInput" accept=".glb" multiple style="display:none;">
  </div>
</header>

<div class="main">
  <div class="viewports" id="vpContainer">
    <div class="vp-card" data-slot="0">
      <div class="vp-head"><select class="slot-sel" data-slot="0"></select><span class="slot-badge" data-slot="0"></span></div>
      <div class="vp-sub" data-slot="0"></div>
      <canvas class="vp-canvas" id="cv0"></canvas>
    </div>
    <div class="vp-card" data-slot="1">
      <div class="vp-head"><select class="slot-sel" data-slot="1"></select><span class="slot-badge" data-slot="1"></span></div>
      <div class="vp-sub" data-slot="1"></div>
      <canvas class="vp-canvas" id="cv1"></canvas>
    </div>
    <div class="vp-card" data-slot="2" style="display:none;">
      <div class="vp-head"><select class="slot-sel" data-slot="2"></select><span class="slot-badge" data-slot="2"></span></div>
      <div class="vp-sub" data-slot="2"></div>
      <canvas class="vp-canvas" id="cv2"></canvas>
    </div>
    <div class="vp-card" data-slot="3" style="display:none;">
      <div class="vp-head"><select class="slot-sel" data-slot="3"></select><span class="slot-badge" data-slot="3"></span></div>
      <div class="vp-sub" data-slot="3"></div>
      <canvas class="vp-canvas" id="cv3"></canvas>
    </div>
  </div>

  <aside class="sidebar">
    <div class="card">
      <h3>剣先速度グラフ (m/s) <span style="font-size:10px;color:var(--muted);">青:左 / 緑:右</span></h3>
      <canvas id="speedGraph" width="360" height="115"></canvas>
    </div>
    <div class="card">
      <h3>技術監査 &amp; 定量メトリクス</h3>
      <div id="auditBox"></div>
    </div>
    <div class="card">
      <h3>Agent B 独立評価スコア (100点満点)</h3>
      <div id="evalBox"></div>
    </div>
    <div class="card">
      <h3>選択クリップ所見 (右画面)</h3>
      <div class="obs-box" id="obsBox"></div>
    </div>
  </aside>
</div>

<div class="timeline">
  <button id="btnPlay">⏸ 一時停止</button>
  <button id="btnPrev">◀ -1f</button>
  <button id="btnNext">+1f ▶</button>
  <label><input type="checkbox" id="chkLoop"> ループ強制</label>
  <input type="range" id="scrubber" min="0" max="1" step="0.002" value="0">
  <span id="frameLabel" style="font-variant-numeric:tabular-nums;min-width:165px;text-align:right;">f 0.0 | 0.00s</span>
  <div class="grp">
    <label>速度:</label>
    <button class="spd-btn" data-spd="0.25">0.25x</button>
    <button class="spd-btn" data-spd="0.5">0.5x</button>
    <button class="spd-btn active" data-spd="1">1x</button>
    <button class="spd-btn" data-spd="2">2x</button>
  </div>
</div>

<script>
const DATA = __BUNDLE_JSON__;
const CLIP_ORDER = [
  "Sword_Idle", "Sword_Walk", "Sword_Dash",
  "Sword_Slash_01", "Sword_Slash_02", "Sword_Slash_03",
  "Sword_Combo", "Sword_Thrust", "Sword_Guard",
  "Idle", "Walk", "Dash", "Jump"
];
const BONE_EDGES = [
  ["Root","Pelvis"],["Pelvis","Spine"],["Spine","Head"],
  ["Spine","UpperArm_L"],["UpperArm_L","Forearm_L"],["Forearm_L","Hand_L"],
  ["Spine","UpperArm_R"],["UpperArm_R","Forearm_R"],["Forearm_R","Hand_R"],["Hand_R","Weapon_R"],
  ["Pelvis","Thigh_L"],["Thigh_L","Shin_L"],["Shin_L","Foot_L"],
  ["Pelvis","Thigh_R"],["Thigh_R","Shin_R"],["Shin_R","Foot_R"]
];

async function gunzipBytes(u8) {
  const ds = new DecompressionStream("gzip");
  const writer = ds.writable.getWriter();
  writer.write(u8);
  writer.close();
  return new Uint8Array(await new Response(ds.readable).arrayBuffer());
}
function b64ToU8(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function parseGLBBytes(bytes) {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const jsonLen = dv.getUint32(12, true);
  const gltf = JSON.parse(new TextDecoder().decode(bytes.subarray(20, 20 + jsonLen)));
  const binStart = 20 + jsonLen + 8;
  const blob = bytes.buffer.slice(bytes.byteOffset + binStart, bytes.byteOffset + bytes.byteLength);

  function getAcc(idx) {
    const acc = gltf.accessors[idx];
    const bv = gltf.bufferViews[acc.bufferView];
    const off = (bv.byteOffset || 0) + (acc.byteOffset || 0);
    const nComp = {SCALAR:1, VEC2:2, VEC3:3, VEC4:4, MAT4:16}[acc.type];
    const count = acc.count * nComp;
    if (acc.componentType === 5126) return new Float32Array(blob, off, count);
    if (acc.componentType === 5123) return new Uint16Array(blob, off, count);
    if (acc.componentType === 5121) return new Uint8Array(blob, off, count);
    return null;
  }

  let palette = [];
  if (gltf.images && gltf.images.length > 0) {
    const imgBv = gltf.bufferViews[gltf.images[0].bufferView];
    const imgBlob = new Blob([bytes.subarray(binStart + imgBv.byteOffset, binStart + imgBv.byteOffset + imgBv.byteLength)], {type: "image/png"});
    const bmp = await createImageBitmap(imgBlob);
    const pcv = document.createElement("canvas");
    pcv.width = bmp.width; pcv.height = bmp.height;
    const pctx = pcv.getContext("2d");
    pctx.drawImage(bmp, 0, 0);
    const palData = pctx.getImageData(0, 0, bmp.width, 1).data;
    for (let i = 0; i < bmp.width; i++) palette.push([palData[i*4], palData[i*4+1], palData[i*4+2]]);
  } else {
    for (let i = 0; i < 256; i++) palette.push([180, 185, 195]);
  }

  const prims = [];
  for (const p of gltf.meshes[0].primitives) {
    const pos = getAcc(p.attributes.POSITION);
    const uv = p.attributes.TEXCOORD_0 !== undefined ? getAcc(p.attributes.TEXCOORD_0) : null;
    const jnt = getAcc(p.attributes.JOINTS_0);
    const idx = getAcc(p.indices);
    const boneId = jnt[0];
    const triCols = new Uint8Array((idx.length / 3) * 3);
    for (let t = 0; t < idx.length / 3; t++) {
      const vi = idx[t * 3];
      const pi = uv ? Math.min(palette.length - 1, Math.max(0, Math.floor(uv[vi * 2] * palette.length))) : 0;
      const c = palette[pi];
      triCols[t*3] = c[0]; triCols[t*3+1] = c[1]; triCols[t*3+2] = c[2];
    }
    prims.push({pos, idx, boneId, triCols});
  }

  const skin = gltf.skins[0];
  const joints = skin.joints;
  const ibmFlat = getAcc(skin.inverseBindMatrices);
  const ibms = [];
  for (let j = 0; j < joints.length; j++) ibms.push(ibmFlat.subarray(j*16, (j+1)*16));

  const nameToJoint = {};
  joints.forEach((ni, ji) => { nameToJoint[gltf.nodes[ni].name] = ji; });

  const parentNode = new Array(gltf.nodes.length).fill(-1);
  gltf.nodes.forEach((n, i) => { (n.children || []).forEach(c => parentNode[c] = i); });

  const clips = {};
  for (const a of gltf.animations) {
    const chMap = {};
    let maxDur = 0.0;
    for (const c of a.channels) {
      const s = a.samplers[c.sampler];
      const times = getAcc(s.input);
      const vals = getAcc(s.output);
      if (times.length > 0) maxDur = Math.max(maxDur, times[times.length - 1]);
      if (!chMap[c.target.node]) chMap[c.target.node] = {};
      chMap[c.target.node][c.target.path] = {times, vals};
    }
    const dur = maxDur > 1e-6 ? maxDur : 1.0;
    const isLoop = a.extras?.loop !== undefined ? Boolean(a.extras.loop) : ["Idle","Walk","Dash","Sword_Idle","Sword_Walk","Sword_Dash"].includes(a.name);
    clips[a.name] = {channels: chMap, duration: dur, frames: Math.round(dur * 24), loop: isLoop};
  }
  return {gltf, prims, joints, ibms, parentNode, nameToJoint, clips};
}

function mat4FromTRS(t, q) {
  const [x,y,z,w] = q;
  const x2=x+x, y2=y+y, z2=z+z;
  const xx=x*x2, xy=x*y2, xz=x*z2, yy=y*y2, yz=y*z2, zz=z*z2;
  const wx=w*x2, wy=w*y2, wz=w*z2;
  return new Float32Array([
    1-(yy+zz), xy+wz, xz-wy, 0,
    xy-wz, 1-(xx+zz), yz+wx, 0,
    xz+wy, yz-wx, 1-(xx+yy), 0,
    t[0], t[1], t[2], 1
  ]);
}
function mat4Mul(a, b) {
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    const b0=b[c*4], b1=b[c*4+1], b2=b[c*4+2], b3=b[c*4+3];
    o[c*4]   = a[0]*b0 + a[4]*b1 + a[8]*b2  + a[12]*b3;
    o[c*4+1] = a[1]*b0 + a[5]*b1 + a[9]*b2  + a[13]*b3;
    o[c*4+2] = a[2]*b0 + a[6]*b1 + a[10]*b2 + a[14]*b3;
    o[c*4+3] = a[3]*b0 + a[7]*b1 + a[11]*b2 + a[15]*b3;
  }
  return o;
}
function sampleVec(track, t, dim, isQuat) {
  const {times, vals} = track;
  const n = times.length;
  if (t <= times[0]) return vals.subarray(0, dim);
  if (t >= times[n-1]) return vals.subarray((n-1)*dim, n*dim);
  let i = 0;
  while (i + 1 < n && times[i+1] < t) i++;
  const u = (t - times[i]) / Math.max(times[i+1] - times[i], 1e-8);
  const out = new Float32Array(dim);
  if (isQuat) {
    let dot = 0;
    for (let k=0; k<4; k++) dot += vals[i*4+k] * vals[(i+1)*4+k];
    const s = dot < 0 ? -1 : 1;
    let len2 = 0;
    for (let k=0; k<4; k++) { out[k] = vals[i*4+k] + (s*vals[(i+1)*4+k] - vals[i*4+k]) * u; len2 += out[k]*out[k]; }
    const il = 1 / Math.sqrt(Math.max(len2, 1e-12));
    for (let k=0; k<4; k++) out[k] *= il;
  } else {
    for (let k=0; k<dim; k++) out[k] = vals[i*dim+k] + (vals[(i+1)*dim+k] - vals[i*dim+k]) * u;
  }
  return out;
}
function evalSkin(rig, clipName, tSec) {
  const clip = rig.clips[clipName] || Object.values(rig.clips)[0];
  const t = Math.min(clip.duration, Math.max(0, tSec));
  const nodes = rig.gltf.nodes;
  const W = new Array(nodes.length);
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    const ch = clip.channels[i];
    const tr = ch?.translation ? sampleVec(ch.translation, t, 3, false) : (n.translation || [0,0,0]);
    const rot = ch?.rotation ? sampleVec(ch.rotation, t, 4, true) : (n.rotation || [0,0,0,1]);
    const L = mat4FromTRS(tr, rot);
    W[i] = rig.parentNode[i] >= 0 ? mat4Mul(W[rig.parentNode[i]], L) : L;
  }
  const SK = rig.joints.map((ni, ji) => mat4Mul(W[ni], rig.ibms[ji]));
  const jpos = rig.joints.map(ni => [W[ni][12], W[ni][13], W[ni][14]]);
  return {SK, jpos};
}
function camBasis(azDeg, elDeg) {
  const az = azDeg * Math.PI / 180, el = elDeg * Math.PI / 180;
  const camDir = [Math.sin(az)*Math.cos(el), Math.sin(el), Math.cos(az)*Math.cos(el)];
  const rx = camDir[2], rz = -camDir[0];
  const rn = Math.hypot(rx, rz) || 1;
  const right = [rx/rn, 0, rz/rn];
  const up = [
    camDir[1]*right[2] - camDir[2]*right[1],
    camDir[2]*right[0] - camDir[0]*right[2],
    camDir[0]*right[1] - camDir[1]*right[0]
  ];
  return {right, up, camDir};
}

function classifyPhase(clipName, fIdx, totalF, spdArr) {
  if (!clipName.startsWith("Sword_") || ["Sword_Idle","Sword_Walk","Sword_Dash"].includes(clipName)) {
    return {label: clipName.includes("Idle") ? "構え" : "移動", cls: "air"};
  }
  if (clipName === "Sword_Guard") {
    if (fIdx < 4) return {label: "防御展開", cls: "ant"};
    if (fIdx <= 16) return {label: "防御保持", cls: "zan"};
    return {label: "復帰", cls: "air"};
  }
  const spd = spdArr && spdArr[Math.min(spdArr.length-1, Math.max(0, Math.round(fIdx)))] || 0;
  const peak = spdArr ? Math.max(...spdArr, 1) : 20;
  const p = fIdx / Math.max(totalF, 1);
  if (spd >= peak * 0.55) return {label: "本動作 (Attack)", cls: "atk"};
  if (p < 0.35) return {label: "予備動作 (Antic)", cls: "ant"};
  if (p < 0.78) return {label: "残心/繋ぎ", cls: "zan"};
  return {label: "復帰 (Recovery)", cls: "air"};
}

function renderRig(cv, rig, traj, clipName, tSec, opts) {
  const rect = cv.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return;
  if (cv.width !== Math.floor(rect.width) || cv.height !== Math.floor(rect.height)) {
    cv.width = Math.max(100, Math.floor(rect.width));
    cv.height = Math.max(100, Math.floor(rect.height));
  }
  const ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.fillStyle = "#eaf0f7";
  ctx.fillRect(0, 0, W, H);

  const size = Math.min(W, H);
  const scaleM = 2.45 / opts.zoom;
  const {right, up, camDir} = camBasis(opts.az, opts.el);
  const proj = (x, y, z) => {
    const ry = y - 0.85;
    const px = x*right[0] + ry*right[1] + z*right[2];
    const py = x*up[0] + ry*up[1] + z*up[2];
    const pz = x*camDir[0] + ry*camDir[1] + z*camDir[2];
    return [W*0.5 + (px/scaleM)*size, H*0.5 - (py/scaleM)*size, pz];
  };

  if (opts.showGrid) {
    for (let g = -1.25; g <= 1.251; g += 0.25) {
      ctx.strokeStyle = Math.abs(g) < 0.01 ? "#8aa0bc" : "#cfd9e6";
      ctx.lineWidth = Math.abs(g) < 0.01 ? 1.5 : 1;
      const a0 = proj(g, 0, -1.25), a1 = proj(g, 0, 1.25);
      ctx.beginPath(); ctx.moveTo(a0[0], a0[1]); ctx.lineTo(a1[0], a1[1]); ctx.stroke();
      const b0 = proj(-1.25, 0, g), b1 = proj(1.25, 0, g);
      ctx.beginPath(); ctx.moveTo(b0[0], b0[1]); ctx.lineTo(b1[0], b1[1]); ctx.stroke();
    }
  }

  const {SK, jpos} = evalSkin(rig, clipName, tSec);
  const weaponJointIdx = rig.nameToJoint["Weapon_R"];
  const triList = [];
  const lk = [0.35, 0.80, 0.48], lkl = Math.hypot(...lk); lk[0]/=lkl; lk[1]/=lkl; lk[2]/=lkl;

  for (const pr of rig.prims) {
    if (!opts.showWeapon && pr.boneId === weaponJointIdx) continue;
    const m = SK[pr.boneId];
    const nVert = pr.pos.length / 3;
    const vx = new Float32Array(nVert), vy = new Float32Array(nVert), vz = new Float32Array(nVert);
    const sx = new Float32Array(nVert), sy = new Float32Array(nVert), sz = new Float32Array(nVert);
    for (let i = 0; i < nVert; i++) {
      const x = pr.pos[i*3], y = pr.pos[i*3+1], z = pr.pos[i*3+2];
      const wx = m[0]*x + m[4]*y + m[8]*z + m[12];
      const wy = m[1]*x + m[5]*y + m[9]*z + m[13];
      const wz = m[2]*x + m[6]*y + m[10]*z + m[14];
      vx[i]=wx; vy[i]=wy; vz[i]=wz;
      const p2 = proj(wx, wy, wz);
      sx[i]=p2[0]; sy[i]=p2[1]; sz[i]=p2[2];
    }
    const nTri = pr.idx.length / 3;
    for (let t = 0; t < nTri; t++) {
      const i0=pr.idx[t*3], i1=pr.idx[t*3+1], i2=pr.idx[t*3+2];
      const e1x=vx[i1]-vx[i0], e1y=vy[i1]-vy[i0], e1z=vz[i1]-vz[i0];
      const e2x=vx[i2]-vx[i0], e2y=vy[i2]-vy[i0], e2z=vz[i2]-vz[i0];
      let nx = e1y*e2z - e1z*e2y, ny = e1z*e2x - e1x*e2z, nz = e1x*e2y - e1y*e2x;
      const nl = Math.hypot(nx, ny, nz) || 1;
      nx/=nl; ny/=nl; nz/=nl;
      if (nx*camDir[0] + ny*camDir[1] + nz*camDir[2] <= 0) continue;
      const diff = Math.max(0, nx*lk[0] + ny*lk[1] + nz*lk[2]) * 0.48 + 0.54;
      const r = Math.min(255, Math.round(pr.triCols[t*3] * diff));
      const g = Math.min(255, Math.round(pr.triCols[t*3+1] * diff));
      const b = Math.min(255, Math.round(pr.triCols[t*3+2] * diff));
      const depth = (sz[i0] + sz[i1] + sz[i2]) / 3;
      triList.push({depth, x0:sx[i0], y0:sy[i0], x1:sx[i1], y1:sy[i1], x2:sx[i2], y2:sy[i2], col:`rgb(${r},${g},${b})`});
    }
  }
  triList.sort((a,b) => a.depth - b.depth);
  for (const tr of triList) {
    ctx.fillStyle = tr.col;
    ctx.beginPath(); ctx.moveTo(tr.x0, tr.y0); ctx.lineTo(tr.x1, tr.y1); ctx.lineTo(tr.x2, tr.y2); ctx.closePath(); ctx.fill();
  }

  if (opts.showTraj && traj && traj[clipName]) {
    const tr = traj[clipName];
    const drawCurve = (pts, col, lw) => {
      if (!pts || pts.length < 2) return;
      ctx.strokeStyle = col; ctx.lineWidth = lw;
      ctx.beginPath();
      pts.forEach((p, i) => { const s = proj(p[0], p[1], p[2]); if (i===0) ctx.moveTo(s[0],s[1]); else ctx.lineTo(s[0],s[1]); });
      ctx.stroke();
    };
    drawCurve(tr.blade_tip, "#ff5500", 2.4);
    drawCurve(tr.grip, "#16a34a", 1.6);
    drawCurve(tr.com, "#9333ea", 1.4);
  }

  if (opts.showBones) {
    ctx.strokeStyle = "#e03030"; ctx.lineWidth = 2;
    for (const [a, b] of BONE_EDGES) {
      const ia = rig.nameToJoint[a], ib = rig.nameToJoint[b];
      if (ia === undefined || ib === undefined) continue;
      const pa = proj(...jpos[ia]), pb = proj(...jpos[ib]);
      ctx.beginPath(); ctx.moveTo(pa[0], pa[1]); ctx.lineTo(pb[0], pb[1]); ctx.stroke();
    }
    ctx.fillStyle = "#ffdc28";
    for (const p of jpos) {
      const s = proj(...p);
      ctx.beginPath(); ctx.arc(s[0], s[1], 3, 0, Math.PI*2); ctx.fill();
    }
  }
}

const state = {
  layout: 2,
  slots: ["baseline", "final_best", "round_01", "round_02"],
  clip: "Sword_Slash_01",
  syncMode: "phase",
  phase: 0.0,
  elapsedSec: 0.0,
  playing: true,
  forceLoop: false,
  speed: 1.0,
  az: 40, el: 24, zoom: 1.0,
  showWeapon: true, showBones: false, showTraj: true, showGrid: true,
  rigs: {}
};

function populateClips() {
  const sel = document.getElementById("selClip");
  sel.innerHTML = "";
  for (const cn of CLIP_ORDER) {
    const opt = new Option(cn, cn);
    sel.add(opt);
  }
  sel.value = state.clip;
  sel.onchange = () => {
    state.clip = sel.value;
    state.phase = 0; state.elapsedSec = 0; state.playing = true;
    document.getElementById("btnPlay").textContent = "⏸ 一時停止";
    updatePanels();
  };
}

function populateSlots() {
  const keys = Object.keys(DATA);
  const defaults = [
    DATA["baseline"] ? "baseline" : keys[0],
    DATA["final_best"] ? "final_best" : keys[keys.length - 1],
    DATA["round_01"] ? "round_01" : keys[Math.min(1, keys.length - 1)],
    DATA["round_02"] ? "round_02" : keys[Math.min(2, keys.length - 1)]
  ];
  document.querySelectorAll(".slot-sel").forEach((sel, idx) => {
    const cur = sel.value;
    sel.innerHTML = "";
    for (const [id, obj] of Object.entries(DATA)) sel.add(new Option(obj.label, id));
    sel.value = DATA[cur] ? cur : defaults[idx];
    state.slots[idx] = sel.value;
    sel.onchange = () => { state.slots[idx] = sel.value; updatePanels(); };
  });
}

function drawSpeedGraph() {
  const cv = document.getElementById("speedGraph");
  const ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.fillStyle = "#0a0f16"; ctx.fillRect(0, 0, W, H);
  const c0 = DATA[state.slots[0]]?.traj?.[state.clip]?.speed || [];
  const c1 = DATA[state.slots[1]]?.traj?.[state.clip]?.speed || [];
  const maxV = Math.max(5, ...c0, ...c1) * 1.1;

  // Grid lines
  ctx.strokeStyle = "#1c2736"; ctx.lineWidth = 1;
  for (let i = 1; i <= 3; i++) {
    const y = H - (i / 4) * (H - 16) - 8;
    ctx.beginPath(); ctx.moveTo(28, y); ctx.lineTo(W - 6, y); ctx.stroke();
    ctx.fillStyle = "#6e7f96"; ctx.font = "9px monospace";
    ctx.fillText(((maxV * i) / 4).toFixed(0), 3, y + 3);
  }
  const plot = (arr, col) => {
    if (arr.length < 2) return;
    ctx.strokeStyle = col; ctx.lineWidth = 1.8;
    ctx.beginPath();
    arr.forEach((v, i) => {
      const x = 28 + (i / (arr.length - 1)) * (W - 36);
      const y = H - 8 - (v / maxV) * (H - 16);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };
  plot(c0, "#4ea1ff");
  plot(c1, "#3fb950");

  // Playhead
  const px = 28 + state.phase * (W - 36);
  ctx.strokeStyle = "#ff7b72"; ctx.lineWidth = 1.2;
  ctx.beginPath(); ctx.moveTo(px, 4); ctx.lineTo(px, H - 4); ctx.stroke();
}

function updatePanels() {
  const c0 = DATA[state.slots[0]], c1 = DATA[state.slots[1]];
  const m0 = c0?.clips_metrics?.[state.clip] || {};
  const m1 = c1?.clips_metrics?.[state.clip] || {};
  const badge = ok => ok === undefined ? "-" : (ok ? '<span class="badge pass">PASS</span>' : '<span class="badge fail">FAIL</span>');

  document.getElementById("auditBox").innerHTML = `
    <table>
      <tr><th>指標 (${state.clip})</th><th>${c0?.label?.split(" ")[0]||"左"}</th><th>${c1?.label?.split(" ")[0]||"右"}</th></tr>
      <tr><td>Khronos / Audit</td><td>${badge(c0?.gates?.khronos_pass)} ${c0?.repo_audit?.errors??"-"}e/${c0?.repo_audit?.warnings??"-"}w</td><td>${badge(c1?.gates?.khronos_pass)} ${c1?.repo_audit?.errors??"-"}e/${c1?.repo_audit?.warnings??"-"}w</td></tr>
      <tr><td>基本4クリップ不変</td><td>${badge(c0?.gates?.base4_invariance_pass)}</td><td>${badge(c1?.gates?.base4_invariance_pass)}</td></tr>
      <tr><td>剣先最大速度</td><td>${m0.peak_speed?.toFixed(2)??"-"} m/s</td><td>${m1.peak_speed?.toFixed(2)??"-"} m/s</td></tr>
      <tr><td>緩急コントラスト</td><td>${m0.contrast?.toFixed(2)??"-"}x</td><td>${m1.contrast?.toFixed(2)??"-"}x</td></tr>
      <tr><td>武器最下点 Y</td><td>${m0.min_wpn_y?.toFixed(2)??"-"} vox</td><td>${m1.min_wpn_y?.toFixed(2)??"-"} vox</td></tr>
      <tr><td>武器-体幹貫通</td><td>${m0.wpn_overlap??"-"} cells</td><td>${m1.wpn_overlap??"-"} cells</td></tr>
      <tr><td>足最下点 Y</td><td>${m0.low_foot?.toFixed(3)??"-"} vox</td><td>${m1.low_foot?.toFixed(3)??"-"} vox</td></tr>
      <tr><td>グリップ誤差</td><td>${m0.grip_err?.toFixed(4)??"-"} vox</td><td>${m1.grip_err?.toFixed(4)??"-"} vox</td></tr>
    </table>`;

  const e0 = c0?.eval, e1 = c1?.eval;
  const sc0 = e0?.clips?.[state.clip]?.score, sc1 = e1?.clips?.[state.clip]?.score;
  const diff = (sc0 != null && sc1 != null) ? ((sc1 - sc0 >= 0 ? "+" : "") + (sc1 - sc0).toFixed(2)) : "-";
  document.getElementById("evalBox").innerHTML = `
    <table>
      <tr><th>項目</th><th>左</th><th>右</th></tr>
      <tr><td>総合判定</td><td>${e0 ? `<span class="badge ${e0.status==='PASS'?'pass':'fail'}">${e0.status}</span>` : "-"}</td><td>${e1 ? `<span class="badge ${e1.status==='PASS'?'pass':'fail'}">${e1.status}</span>` : "-"}</td></tr>
      <tr><td>全体平均 (基準78)</td><td>${e0?.avg?.toFixed(2)??"-"}</td><td><b>${e1?.avg?.toFixed(2)??"-"}</b></td></tr>
      <tr><td>最低クリップ (基準72)</td><td>${e0?.min_clip?.toFixed(2)??"-"}</td><td>${e1?.min_clip?.toFixed(2)??"-"}</td></tr>
      <tr><td>${state.clip}</td><td>${sc0?.toFixed(2)??"-"}</td><td><b>${sc1?.toFixed(2)??"-"}</b> (${diff})</td></tr>
    </table>`;

  document.getElementById("obsBox").textContent = e1?.clips?.[state.clip]?.obs || c1?.desc || "（外部GLBまたは所見なし）";

  document.querySelectorAll(".slot-badge").forEach((el, idx) => {
    const obj = DATA[state.slots[idx]];
    const ev = obj?.eval;
    el.innerHTML = ev ? `<span class="badge ${ev.status==='PASS'?'pass':'fail'}">${ev.avg?.toFixed(1)}pt</span>` : "";
  });
}

async function ensureRig(cid) {
  if (state.rigs[cid]) return state.rigs[cid];
  const obj = DATA[cid];
  if (!obj) return null;
  if (obj.rawBytes) {
    state.rigs[cid] = await parseGLBBytes(obj.rawBytes);
  } else if (obj.glb_gz_b64) {
    const raw = await gunzipBytes(b64ToU8(obj.glb_gz_b64));
    state.rigs[cid] = await parseGLBBytes(raw);
  }
  return state.rigs[cid];
}

let lastTs = performance.now();
async function tick(now) {
  const dt = Math.min(0.05, (now - lastTs) / 1000);
  lastTs = now;

  const refRig = state.rigs[state.slots[1]] || state.rigs[state.slots[0]];
  const refClip = refRig?.clips?.[state.clip];
  const refDur = refClip?.duration || 1.0;
  const shouldLoop = state.forceLoop || (refClip ? refClip.loop : true);

  if (state.playing) {
    state.elapsedSec += dt * state.speed;
    if (shouldLoop) {
      state.elapsedSec = state.elapsedSec % refDur;
      state.phase = state.elapsedSec / refDur;
    } else if (state.elapsedSec >= refDur) {
      state.elapsedSec = refDur;
      state.phase = 1.0;
      state.playing = false;
      document.getElementById("btnPlay").textContent = "▶ 再生";
    } else {
      state.phase = state.elapsedSec / refDur;
    }
    document.getElementById("scrubber").value = state.phase.toFixed(4);
  }

  const refFrames = refClip?.frames || 24;
  document.getElementById("frameLabel").textContent = `f ${(state.phase * refFrames).toFixed(1)} / ${refFrames} | ${(state.phase * refDur).toFixed(2)}s`;

  for (let s = 0; s < state.layout; s++) {
    const cid = state.slots[s];
    const rig = await ensureRig(cid);
    if (!rig) continue;
    const clip = rig.clips[state.clip] || Object.values(rig.clips)[0];
    const tSec = state.syncMode === "phase"
      ? state.phase * clip.duration
      : (shouldLoop ? (state.elapsedSec % clip.duration) : Math.min(state.elapsedSec, clip.duration));
    const fIdx = tSec * 24;
    const tr = DATA[cid]?.traj?.[state.clip];
    const phInfo = classifyPhase(state.clip, fIdx, clip.frames, tr?.speed);
    const fi = Math.min((tr?.foot_l_y?.length || 1) - 1, Math.max(0, Math.round(fIdx)));
    const ly = tr?.foot_l_y?.[fi], ry = tr?.foot_r_y?.[fi];
    const stL = ly !== undefined ? (ly <= 0.6 ? '<span class="pill on">L接地</span>' : '<span class="pill air">L浮</span>') : "";
    const stR = ry !== undefined ? (ry <= 0.6 ? '<span class="pill on">R接地</span>' : '<span class="pill air">R浮</span>') : "";
    const spdNow = tr?.speed?.[fi];
    document.querySelector(`.vp-sub[data-slot="${s}"]`).innerHTML =
      `<span><span class="pill ${phInfo.cls}">${phInfo.label}</span> ${stL} ${stR}</span>` +
      `<span>f${fIdx.toFixed(1)}/${clip.frames} | 剣速 ${spdNow !== undefined ? spdNow.toFixed(1) : "-"} m/s</span>`;

    renderRig(document.getElementById("cv" + s), rig, DATA[cid]?.traj, state.clip, tSec, {
      az: state.az, el: state.el, zoom: state.zoom,
      showWeapon: state.showWeapon, showBones: state.showBones,
      showTraj: state.showTraj, showGrid: state.showGrid
    });
  }
  drawSpeedGraph();
  requestAnimationFrame(tick);
}

// Controls wiring
document.getElementById("btnQuickCompare").onclick = () => {
  const keys = Object.keys(DATA);
  state.slots[0] = DATA["baseline"] ? "baseline" : keys[0];
  state.slots[1] = DATA["final_best"] ? "final_best" : keys[keys.length - 1];
  document.querySelector('.slot-sel[data-slot="0"]').value = state.slots[0];
  document.querySelector('.slot-sel[data-slot="1"]').value = state.slots[1];
  updatePanels();
};
document.querySelectorAll(".lay-btn").forEach(b => b.onclick = () => {
  document.querySelectorAll(".lay-btn").forEach(x => x.classList.remove("active"));
  b.classList.add("active");
  state.layout = Number(b.dataset.lay);
  const c = document.getElementById("vpContainer");
  c.classList.toggle("grid4", state.layout === 4);
  document.querySelectorAll(".vp-card").forEach((el, i) => el.style.display = i < state.layout ? "flex" : "none");
});
document.querySelectorAll(".sync-btn").forEach(b => b.onclick = () => {
  document.querySelectorAll(".sync-btn").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); state.syncMode = b.dataset.sync;
});
document.querySelectorAll(".cam-btn").forEach(b => b.onclick = () => {
  document.querySelectorAll(".cam-btn").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); state.az = Number(b.dataset.az); state.el = Number(b.dataset.el);
});
document.querySelectorAll(".spd-btn").forEach(b => b.onclick = () => {
  document.querySelectorAll(".spd-btn").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); state.speed = Number(b.dataset.spd);
});
document.getElementById("chkWeapon").onchange = e => state.showWeapon = e.target.checked;
document.getElementById("chkBones").onchange = e => state.showBones = e.target.checked;
document.getElementById("chkTraj").onchange = e => state.showTraj = e.target.checked;
document.getElementById("chkGrid").onchange = e => state.showGrid = e.target.checked;
document.getElementById("chkLoop").onchange = e => state.forceLoop = e.target.checked;
document.getElementById("btnPlay").onclick = () => {
  if (!state.playing && state.phase >= 0.999) { state.phase = 0; state.elapsedSec = 0; }
  state.playing = !state.playing;
  document.getElementById("btnPlay").textContent = state.playing ? "⏸ 一時停止" : "▶ 再生";
};
const stepFrame = df => {
  state.playing = false; document.getElementById("btnPlay").textContent = "▶ 再生";
  const rig = state.rigs[state.slots[1]] || state.rigs[state.slots[0]];
  const clip = rig?.clips?.[state.clip];
  const f = clip?.frames || 24;
  state.phase = Math.max(0, Math.min(1, state.phase + df / f));
  state.elapsedSec = state.phase * (clip?.duration || 1.0);
  document.getElementById("scrubber").value = state.phase.toFixed(4);
};
document.getElementById("btnPrev").onclick = () => stepFrame(-1);
document.getElementById("btnNext").onclick = () => stepFrame(1);
document.getElementById("scrubber").oninput = e => {
  state.playing = false; document.getElementById("btnPlay").textContent = "▶ 再生";
  state.phase = Number(e.target.value);
  const rig = state.rigs[state.slots[1]] || state.rigs[state.slots[0]];
  const dur = rig?.clips?.[state.clip]?.duration || 1.0;
  state.elapsedSec = state.phase * dur;
};

// Orbit drag & wheel zoom
let drag = null;
document.querySelectorAll(".vp-canvas").forEach(cv => {
  cv.onmousedown = e => drag = {x: e.clientX, y: e.clientY, az: state.az, el: state.el};
  cv.onwheel = e => { e.preventDefault(); state.zoom = Math.max(0.5, Math.min(2.5, state.zoom * (e.deltaY > 0 ? 0.92 : 1.08))); };
});
window.onmousemove = e => {
  if (!drag) return;
  state.az = drag.az - (e.clientX - drag.x) * 0.5;
  state.el = Math.max(-20, Math.min(88, drag.el + (e.clientY - drag.y) * 0.4));
};
window.onmouseup = () => drag = null;

// Drag-and-drop & file input GLB loader
async function loadDroppedFiles(files) {
  for (const f of files) {
    if (!f.name.toLowerCase().endsWith(".glb")) continue;
    const rawBytes = new Uint8Array(await f.arrayBuffer());
    const id = "custom_" + Date.now() + "_" + f.name.replace(/[^a-zA-Z0-9]/g, "");
    DATA[id] = {id, label: "📂 " + f.name, desc: "ドラッグ＆ドロップ読込GLB", rawBytes, gates: {}, repo_audit: {}, clips_metrics: {}, eval: null, traj: {}};
    state.slots[1] = id;
  }
  populateSlots();
  updatePanels();
}
document.getElementById("fileInput").onchange = e => loadDroppedFiles(e.target.files);
window.ondragover = e => { e.preventDefault(); document.getElementById("dropOverlay").classList.add("show"); };
window.ondragleave = e => { if (e.target === document.body) document.getElementById("dropOverlay").classList.remove("show"); };
window.ondrop = e => { e.preventDefault(); document.getElementById("dropOverlay").classList.remove("show"); loadDroppedFiles(e.dataTransfer.files); };

populateClips();
populateSlots();
updatePanels();
requestAnimationFrame(tick);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--research", default=".")
    ap.add_argument("--out", default="viewer/comparison_viewer.html")
    args = ap.parse_args()
    build_viewer(Path(args.research), Path(args.out))
