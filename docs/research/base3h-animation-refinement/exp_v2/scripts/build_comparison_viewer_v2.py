#!/usr/bin/env python3
"""v2 Dash研究用 発展型自己完結ブラウザ比較ビューワー (`voxel_base3h_dash_comparison_viewer_v2.html`) 生成スクリプト。

v1 からの主な進化点:
1. 1秒固定バグ修正: 全アニメーションチャンネルの最大時刻から正確な clip.duration / frames を算出
2. 2画面 / 4画面 同時比較モード切替
3. 位相一致 (Phase Sync) vs 実時間同期 (Real-Time Sync) 切替
4. In-Place vs World-Move (実移動・スクロールグリッド・速度スライダー・0.8x/1.0x/1.2x/共通速度) 切替
5. 頭部 (Head) を含む手足・CoM軌跡、接地フェーズ (L/R Stance/Airborne) リアルタイム表示
6. gzip+base64 埋め込み (ブラウザ標準 DecompressionStream('gzip') で展開) による軽量化
7. ZIP / GLB ドラッグ＆ドロップ読み込み対応 (Store + DeflateRaw via DecompressionStream)
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
from pathlib import Path
from typing import List, Tuple

V2_ROOT = Path(__file__).resolve().parents[1]


def load_v2_candidate_bundle(cid: str, label: str, folder: Path) -> dict | None:
    glb_path = folder / "voxel_base3h_ref.glb"
    if not glb_path.exists():
        return None
    glb_gz = gzip.compress(glb_path.read_bytes(), compresslevel=9)
    glb_gz_b64 = base64.b64encode(glb_gz).decode("ascii")

    audit_path = folder / "analysis_v2" / "audit_full.json"
    telem_path = folder / "analysis_v2" / "telemetry.json"
    eval_path = folder / "dash_eval.json"

    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
    telem = json.loads(telem_path.read_text(encoding="utf-8")) if telem_path.exists() else {}
    ev = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None

    traj = {}
    for cn, cd in telem.get("clips", {}).items():
        traj[cn] = {
            "foot_l": cd["foot_l_sole_pos_m"],
            "foot_r": cd["foot_r_sole_pos_m"],
            "hand_l": cd["hand_l_pos_m"],
            "hand_r": cd["hand_r_pos_m"],
            "head": cd["head_pos_m"],
            "com": cd["com_pos_m"],
            "stance_l": cd["foot_l_stance"],
            "stance_r": cd["foot_r_stance"],
            "foot_l_y": cd["foot_l_min_y_vox"],
            "foot_r_y": cd["foot_r_min_y_vox"],
        }

    return {
        "id": cid,
        "label": label,
        "glb_gz_b64": glb_gz_b64,
        "audit": {
            "khronos": audit.get("khronos", {}),
            "structural_invariance": audit.get("structural_invariance", {}).get("pass"),
            "non_dash_regression": audit.get("non_dash_regression", {}).get("pass"),
            "audit_animation": {
                k: audit.get("audit_animation", {}).get(k)
                for k in ("errors", "warnings", "infos", "pass")
            },
            "physics_summary": audit.get("physics_summary", {}),
            "head_and_spine_dash": {
                k: audit.get("head_and_spine_dash", {}).get(k)
                for k in (
                    "head_y_range_vox",
                    "head_pitch_mean_deg",
                    "head_pitch_range_deg",
                    "head_yaw_range_deg",
                    "spine_pitch_mean_deg",
                    "pelvis_pitch_mean_deg",
                )
            },
            "world_speed_analysis": audit.get("world_speed_analysis", {}),
        },
        "eval": ev,
        "traj": traj,
    }


def discover_candidates() -> List[Tuple[str, str, Path]]:
    candidates: List[Tuple[str, str, Path]] = [
        ("baseline0", "Baseline 0 (初期正本)", V2_ROOT / "baseline0"),
        ("baseline1", "Baseline 1 (前回Round4最良)", V2_ROOT / "baseline1"),
        ("r1_candA", "R1 Cand A (Natural Run)", V2_ROOT / "round1_candA"),
        ("r1_candB", "R1 Cand B (Dynamic Sprint)", V2_ROOT / "round1_candB"),
        ("r1_candC", "R1 Cand C (Stylized RPG)", V2_ROOT / "round1_candC"),
        ("round2", "Round 2 (A/B改善)", V2_ROOT / "round2"),
        ("round3", "Round 3 (A/B改善)", V2_ROOT / "round3"),
        ("round4", "Round 4 (A/B改善)", V2_ROOT / "round4"),
        ("final_best", "Final Best (最終統合版)", V2_ROOT / "final_best"),
    ]
    return [(cid, lbl, p) for cid, lbl, p in candidates if (p / "voxel_base3h_ref.glb").exists()]


def build_viewer_v2(out_path: Path) -> Path:
    found = discover_candidates()
    bundle = {}
    for cid, lbl, p in found:
        b = load_v2_candidate_bundle(cid, lbl, p)
        if b is not None:
            bundle[cid] = b

    bundle_json = json.dumps(bundle, ensure_ascii=False)
    html = _HTML_TEMPLATE.replace("__BUNDLE_JSON__", bundle_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    print(f"Built v2 viewer: {out_path} ({out_path.stat().st_size} bytes, {len(bundle)} candidates)")
    return out_path


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>voxel_base3h_ref Dash 品質比較ビューワー v2</title>
<style>
  :root {
    --bg: #0d1219; --panel: #151d28; --border: #283548; --text: #e6edf3;
    --muted: #8b9bb0; --accent: #4ea1ff; --good: #3fb950; --warn: #d29922; --bad: #f85149;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
  header { background: var(--panel); border-bottom: 1px solid var(--border); padding: 8px 12px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  header h1 { font-size: 14px; margin: 0 8px 0 0; color: #fff; white-space: nowrap; }
  .ctrl-group { display: flex; align-items: center; gap: 5px; background: #0f151e; padding: 3px 7px; border-radius: 6px; border: 1px solid var(--border); }
  label { font-size: 11px; color: var(--muted); white-space: nowrap; }
  select, button, input[type=number] { background: #1e2836; color: var(--text); border: 1px solid var(--border); border-radius: 4px; padding: 3px 7px; font-size: 11px; cursor: pointer; }
  button:hover, select:hover { border-color: var(--accent); }
  button.active { background: var(--accent); color: #081018; border-color: var(--accent); font-weight: 600; }
  .main { display: flex; flex: 1; min-height: 0; position: relative; }
  .viewports { flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 6px; padding: 6px; min-width: 0; }
  .viewports.grid4 { grid-template-columns: 1fr 1fr; grid-template-rows: 1fr 1fr; }
  .vp-card { background: var(--panel); border: 1px solid var(--border); border-radius: 7px; display: flex; flex-direction: column; overflow: hidden; position: relative; }
  .vp-head { padding: 4px 8px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; font-size: 11px; background: #121822; gap: 6px; }
  .vp-head select { font-size: 11px; padding: 2px 5px; max-width: 190px; }
  .vp-sub { padding: 3px 8px; font-size: 10px; color: var(--muted); background: #101620; border-bottom: 1px solid #1e2836; display: flex; justify-content: space-between; gap: 8px; font-variant-numeric: tabular-nums; }
  .stance-pill { padding: 1px 5px; border-radius: 3px; font-weight: 600; }
  .stance-on { background: rgba(63,185,80,0.22); color: var(--good); }
  .stance-air { background: rgba(78,161,255,0.18); color: var(--accent); }
  canvas { width: 100%; height: 100%; display: block; cursor: grab; background: #eaf0f7; flex: 1; min-height: 0; }
  canvas:active { cursor: grabbing; }
  .sidebar { width: 370px; background: var(--panel); border-left: 1px solid var(--border); padding: 10px; overflow-y: auto; font-size: 11px; display: flex; flex-direction: column; gap: 8px; }
  .card { background: #101620; border: 1px solid var(--border); border-radius: 6px; padding: 8px; }
  .card h3 { margin: 0 0 6px 0; font-size: 12px; color: var(--accent); }
  .badge { display: inline-block; padding: 1px 5px; border-radius: 3px; font-weight: 600; font-size: 10px; }
  .badge.pass { background: rgba(63,185,80,0.18); color: var(--good); }
  .badge.fail { background: rgba(248,81,73,0.18); color: var(--bad); }
  table { width: 100%; border-collapse: collapse; font-size: 11px; }
  th, td { padding: 3px 5px; border-bottom: 1px solid #1f2937; text-align: left; }
  th { color: var(--muted); font-weight: 500; }
  .timeline { background: var(--panel); border-top: 1px solid var(--border); padding: 7px 12px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  input[type=range] { accent-color: var(--accent); }
  #scrubber { flex: 1; min-width: 140px; }
  .legend { display: flex; gap: 7px; flex-wrap: wrap; font-size: 10px; color: var(--muted); }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 3px; }
  .drop-overlay { position: fixed; inset: 0; background: rgba(13,18,25,0.88); border: 3px dashed var(--accent); display: none; align-items: center; justify-content: center; font-size: 20px; font-weight: 700; color: var(--accent); z-index: 999; pointer-events: none; }
  .drop-overlay.show { display: flex; }
</style>
</head>
<body>
<div class="drop-overlay" id="dropOverlay">ZIP または GLB ファイルをドロップして読み込み</div>
<header>
  <h1>voxel_base3h_ref Dash v2</h1>
  <div class="ctrl-group">
    <label>レイアウト:</label>
    <button class="lay-btn active" data-lay="2">2画面</button>
    <button class="lay-btn" data-lay="4">4画面</button>
  </div>
  <div class="ctrl-group">
    <label>クリップ:</label>
    <button class="clip-btn" data-clip="Idle">Idle</button>
    <button class="clip-btn" data-clip="Walk">Walk</button>
    <button class="clip-btn active" data-clip="Dash">Dash</button>
    <button class="clip-btn" data-clip="Jump">Jump</button>
  </div>
  <div class="ctrl-group">
    <label>同期:</label>
    <button class="sync-btn active" data-sync="phase" title="周期位相を0..1で揃える">位相一致</button>
    <button class="sync-btn" data-sync="realtime" title="実時間(秒)で再生">実時間</button>
  </div>
  <div class="ctrl-group">
    <label>移動:</label>
    <button class="move-btn" data-move="inplace">In-Place</button>
    <button class="move-btn active" data-move="world">実移動</button>
    <select id="selMovePreset" title="実移動速度プリセット">
      <option value="rec">推奨 1.0x</option>
      <option value="0.8">0.8x</option>
      <option value="1.2">1.2x</option>
      <option value="common">共通 1.54m/s</option>
      <option value="custom">手動スライダー</option>
    </select>
    <input type="range" id="rngWorldSpeed" min="0.5" max="3.0" step="0.05" value="1.54" style="width:76px;display:none;">
    <span id="lblWorldSpeed" style="font-size:11px;min-width:48px;">推奨</span>
  </div>
  <div class="ctrl-group">
    <label>視点:</label>
    <button class="cam-btn" data-az="0" data-el="5">正面</button>
    <button class="cam-btn" data-az="90" data-el="5">側面</button>
    <button class="cam-btn" data-az="180" data-el="5">背面</button>
    <button class="cam-btn" data-az="35" data-el="15">斜め前</button>
    <button class="cam-btn active" data-az="45" data-el="28">クォーター</button>
  </div>
  <div class="ctrl-group">
    <label><input type="checkbox" id="chkBones"> ボーン</label>
    <label><input type="checkbox" id="chkGrid" checked> グリッド</label>
    <label><input type="checkbox" id="chkTraj" checked> 軌跡</label>
    <label><input type="checkbox" id="chkStance" checked> 接地表示</label>
  </div>
  <div class="ctrl-group">
    <label style="cursor:pointer;" for="fileInput">📂 ZIP/GLB読込</label>
    <input type="file" id="fileInput" accept=".zip,.glb" multiple style="display:none;">
  </div>
</header>

<div class="main">
  <div class="viewports" id="vpContainer">
    <div class="vp-card" data-slot="0">
      <div class="vp-head"><select class="slot-sel" data-slot="0"></select><span class="slot-badge" data-slot="0"></span></div>
      <div class="vp-sub" data-slot="0"></div>
      <canvas id="cv0"></canvas>
    </div>
    <div class="vp-card" data-slot="1">
      <div class="vp-head"><select class="slot-sel" data-slot="1"></select><span class="slot-badge" data-slot="1"></span></div>
      <div class="vp-sub" data-slot="1"></div>
      <canvas id="cv1"></canvas>
    </div>
    <div class="vp-card" data-slot="2" style="display:none;">
      <div class="vp-head"><select class="slot-sel" data-slot="2"></select><span class="slot-badge" data-slot="2"></span></div>
      <div class="vp-sub" data-slot="2"></div>
      <canvas id="cv2"></canvas>
    </div>
    <div class="vp-card" data-slot="3" style="display:none;">
      <div class="vp-head"><select class="slot-sel" data-slot="3"></select><span class="slot-badge" data-slot="3"></span></div>
      <div class="vp-sub" data-slot="3"></div>
      <canvas id="cv3"></canvas>
    </div>
  </div>

  <aside class="sidebar">
    <div class="card">
      <h3>数値監査 &amp; 頭部安定性・移動整合</h3>
      <div id="auditBox"></div>
    </div>
    <div class="card">
      <h3>Dash 12項目評価 (Agent B)</h3>
      <div id="evalBox"></div>
    </div>
    <div class="card">
      <h3>軌跡凡例 &amp; ZIPドロップ</h3>
      <div class="legend">
        <span><i class="dot" style="background:#dc2828"></i>Foot_L</span>
        <span><i class="dot" style="background:#2864dc"></i>Foot_R</span>
        <span><i class="dot" style="background:#e68c14"></i>Hand_L</span>
        <span><i class="dot" style="background:#1eaa5a"></i>Hand_R</span>
        <span><i class="dot" style="background:#00a8b5"></i>Head</span>
        <span><i class="dot" style="background:#9628c8"></i>CoM</span>
      </div>
      <p style="color:var(--muted);margin:6px 0 0 0;">ドラッグで全画面同期回転、ホイールでズーム。実験ZIP一式を画面にドロップすると動的に追加比較できます。</p>
    </div>
  </aside>
</div>

<div class="timeline">
  <button id="btnPlay">⏸ 一時停止</button>
  <button id="btnPrev">◀ -1f</button>
  <button id="btnNext">+1f ▶</button>
  <input type="range" id="scrubber" min="0" max="1" step="0.005" value="0">
  <span id="frameLabel" style="font-variant-numeric:tabular-nums;min-width:155px;text-align:right;">p 0.00 | 0.00s</span>
  <div class="ctrl-group">
    <label>再生速度:</label>
    <button class="spd-btn" data-spd="0.25">0.25x</button>
    <button class="spd-btn" data-spd="0.5">0.5x</button>
    <button class="spd-btn active" data-spd="1">1x</button>
    <button class="spd-btn" data-spd="2">2x</button>
  </div>
</div>

<script>
const DATA = __BUNDLE_JSON__;
const BONE_EDGES = [
  ["Root","Pelvis"],["Pelvis","Spine"],["Spine","Head"],
  ["Spine","UpperArm_L"],["UpperArm_L","Forearm_L"],["Forearm_L","Hand_L"],
  ["Spine","UpperArm_R"],["UpperArm_R","Forearm_R"],["Forearm_R","Hand_R"],
  ["Pelvis","Thigh_L"],["Thigh_L","Shin_L"],["Shin_L","Foot_L"],
  ["Pelvis","Thigh_R"],["Thigh_R","Shin_R"],["Shin_R","Foot_R"]
];

async function gunzipBytes(u8) {
  const ds = new DecompressionStream("gzip");
  const writer = ds.writable.getWriter();
  writer.write(u8);
  writer.close();
  const ab = await new Response(ds.readable).arrayBuffer();
  return new Uint8Array(ab);
}

async function inflateRawBytes(u8) {
  const ds = new DecompressionStream("deflate-raw");
  const writer = ds.writable.getWriter();
  writer.write(u8);
  writer.close();
  const ab = await new Response(ds.readable).arrayBuffer();
  return new Uint8Array(ab);
}

function b64ToU8(b64) {
  const binStr = atob(b64);
  const bytes = new Uint8Array(binStr.length);
  for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
  return bytes;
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

  const imgBv = gltf.bufferViews[gltf.images[0].bufferView];
  const imgBlob = new Blob([bytes.subarray(binStart + imgBv.byteOffset, binStart + imgBv.byteOffset + imgBv.byteLength)], {type: "image/png"});
  const bmp = await createImageBitmap(imgBlob);
  const pcv = document.createElement("canvas");
  pcv.width = bmp.width; pcv.height = bmp.height;
  const pctx = pcv.getContext("2d");
  pctx.drawImage(bmp, 0, 0);
  const palData = pctx.getImageData(0, 0, bmp.width, 1).data;
  const palette = [];
  for (let i = 0; i < 256; i++) palette.push([palData[i*4], palData[i*4+1], palData[i*4+2]]);

  const prims = [];
  for (const p of gltf.meshes[0].primitives) {
    const pos = getAcc(p.attributes.POSITION);
    const nrm = getAcc(p.attributes.NORMAL);
    const uv = getAcc(p.attributes.TEXCOORD_0);
    const jnt = getAcc(p.attributes.JOINTS_0);
    const idx = getAcc(p.indices);
    const boneId = jnt[0];
    const triCols = new Uint8Array((idx.length / 3) * 3);
    for (let t = 0; t < idx.length / 3; t++) {
      const vi = idx[t * 3];
      const pi = Math.min(255, Math.max(0, Math.floor(uv[vi * 2] * 256)));
      const c = palette[pi];
      triCols[t*3] = c[0]; triCols[t*3+1] = c[1]; triCols[t*3+2] = c[2];
    }
    prims.push({pos, nrm, idx, boneId, triCols});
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
    clips[a.name] = {channels: chMap, duration: dur, frames: Math.round(dur * 24), loop: Boolean(a.extras?.loop)};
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
    for (let k=0; k<4; k++) {
      out[k] = vals[i*4+k] + (s*vals[(i+1)*4+k] - vals[i*4+k]) * u;
      len2 += out[k]*out[k];
    }
    const il = 1 / Math.sqrt(Math.max(len2, 1e-12));
    for (let k=0; k<4; k++) out[k] *= il;
  } else {
    for (let k=0; k<dim; k++) out[k] = vals[i*dim+k] + (vals[(i+1)*dim+k] - vals[i*dim+k]) * u;
  }
  return out;
}

function evalSkin(rig, clipName, tSec) {
  const clip = rig.clips[clipName];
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

function renderRig(cv, rig, traj, clipName, tSec, worldZOffset, opts) {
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
  const scaleM = 2.15 / opts.zoom;
  const {right, up, camDir} = camBasis(opts.az, opts.el);
  const proj = (x, y, z) => {
    const ry = y - 0.85;
    const px = x*right[0] + ry*right[1] + z*right[2];
    const py = x*up[0] + ry*up[1] + z*up[2];
    const pz = x*camDir[0] + ry*camDir[1] + z*camDir[2];
    return [W*0.5 + (px/scaleM)*size, H*0.5 - (py/scaleM)*size, pz];
  };

  // Ground grid (scrolls in -Z when worldZOffset > 0)
  if (opts.showGrid) {
    const step = 0.25;
    const zShift = worldZOffset % step;
    for (let g = -1.0; g <= 1.001; g += 0.25) {
      ctx.strokeStyle = Math.abs(g) < 0.01 ? "#94a6bd" : "#ccd6e2";
      ctx.lineWidth = 1;
      const a0 = proj(g, 0, -1.0), a1 = proj(g, 0, 1.0);
      ctx.beginPath(); ctx.moveTo(a0[0], a0[1]); ctx.lineTo(a1[0], a1[1]); ctx.stroke();
    }
    for (let k = -4; k <= 5; k++) {
      const gz = k * step - zShift;
      if (gz < -1.02 || gz > 1.02) continue;
      const wIdx = Math.round((worldZOffset + gz) / step);
      const isMajor = (wIdx % 4 === 0);
      ctx.strokeStyle = isMajor ? "#6d92be" : "#ccd6e2";
      ctx.lineWidth = isMajor ? 2 : 1;
      const b0 = proj(-1.0, 0, gz), b1 = proj(1.0, 0, gz);
      ctx.beginPath(); ctx.moveTo(b0[0], b0[1]); ctx.lineTo(b1[0], b1[1]); ctx.stroke();
    }
  }

  const {SK, jpos} = evalSkin(rig, clipName, tSec);

  const triList = [];
  const lk = [0.35, 0.80, 0.48], lkl = Math.hypot(...lk); lk[0]/=lkl; lk[1]/=lkl; lk[2]/=lkl;
  for (const pr of rig.prims) {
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
    ctx.beginPath();
    ctx.moveTo(tr.x0, tr.y0); ctx.lineTo(tr.x1, tr.y1); ctx.lineTo(tr.x2, tr.y2);
    ctx.closePath(); ctx.fill();
  }

  if (opts.showTraj && traj && traj[clipName]) {
    const tr = traj[clipName];
    const items = [[tr.foot_l, "#dc2828"], [tr.foot_r, "#2864dc"], [tr.hand_l, "#e68c14"], [tr.hand_r, "#1eaa5a"], [tr.head, "#00a8b5"], [tr.com, "#9628c8"]];
    for (const [pts, col] of items) {
      if (!pts) continue;
      ctx.strokeStyle = col; ctx.lineWidth = 2;
      ctx.beginPath();
      pts.forEach((p, i) => {
        const s = proj(p[0], p[1], p[2]);
        if (i === 0) ctx.moveTo(s[0], s[1]); else ctx.lineTo(s[0], s[1]);
      });
      ctx.stroke();
    }
  }

  if (opts.showBones) {
    ctx.strokeStyle = "#e03030"; ctx.lineWidth = 2;
    for (const [a, b] of BONE_EDGES) {
      const ia = rig.nameToJoint[a], ib = rig.nameToJoint[b];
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
  slots: ["baseline1", "final_best", "baseline0", "r1_candB"],
  clip: "Dash",
  syncMode: "phase", // "phase" or "realtime"
  moveMode: "world", // "inplace" or "world"
  movePreset: "rec",
  manualSpeed: 1.54,
  phase: 0.0,
  elapsedSec: 0.0,
  playing: true,
  speed: 1.0,
  az: 45, el: 28, zoom: 1.0,
  showBones: false, showGrid: true, showTraj: true, showStance: true,
  rigs: {}
};

function getModelWorldSpeed(cid) {
  if (state.moveMode === "inplace" || (state.clip !== "Dash" && state.clip !== "Walk")) return 0.0;
  const obj = DATA[cid];
  const bs = obj?.audit?.physics_summary?.[state.clip]?.belt_and_slip || {};
  const rec = bs.estimated_belt_speed_m_s ?? 1.54;
  if (state.movePreset === "rec") return rec;
  if (state.movePreset === "0.8") return rec * 0.8;
  if (state.movePreset === "1.2") return rec * 1.2;
  if (state.movePreset === "common") return 1.54;
  return state.manualSpeed;
}

function populateSlotSelects() {
  const keys = Object.keys(DATA);
  // Pick sensible defaults if target ids don't exist
  const fallbacks = [keys[0], keys[keys.length - 1], keys[Math.min(1, keys.length-1)], keys[Math.min(2, keys.length-1)]];
  document.querySelectorAll(".slot-sel").forEach((sel, idx) => {
    const prev = sel.value || state.slots[idx];
    sel.innerHTML = "";
    for (const [id, obj] of Object.entries(DATA)) sel.add(new Option(obj.label, id));
    sel.value = DATA[prev] ? prev : (DATA[fallbacks[idx]] ? fallbacks[idx] : keys[0]);
    state.slots[idx] = sel.value;
    sel.onchange = () => { state.slots[idx] = sel.value; updatePanels(); };
  });
}

async function init() {
  for (const [id, obj] of Object.entries(DATA)) {
    const bytes = await gunzipBytes(b64ToU8(obj.glb_gz_b64));
    state.rigs[id] = await parseGLBBytes(bytes);
  }
  populateSlotSelects();

  document.querySelectorAll(".lay-btn").forEach(b => b.onclick = () => {
    document.querySelectorAll(".lay-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.layout = parseInt(b.dataset.lay, 10);
    const cont = document.getElementById("vpContainer");
    cont.classList.toggle("grid4", state.layout === 4);
    document.querySelectorAll(".vp-card").forEach((c, i) => {
      c.style.display = i < state.layout ? "flex" : "none";
    });
  });

  document.querySelectorAll(".clip-btn").forEach(b => b.onclick = () => {
    document.querySelectorAll(".clip-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.clip = b.dataset.clip;
    state.phase = 0.0; state.elapsedSec = 0.0;
    updatePanels();
  });

  document.querySelectorAll(".sync-btn").forEach(b => b.onclick = () => {
    document.querySelectorAll(".sync-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.syncMode = b.dataset.sync;
  });

  document.querySelectorAll(".move-btn").forEach(b => b.onclick = () => {
    document.querySelectorAll(".move-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.moveMode = b.dataset.move;
    updatePanels();
  });

  const selMove = document.getElementById("selMovePreset");
  const rngSpd = document.getElementById("rngWorldSpeed");
  selMove.onchange = () => {
    state.movePreset = selMove.value;
    rngSpd.style.display = state.movePreset === "custom" ? "inline-block" : "none";
    updatePanels();
  };
  rngSpd.oninput = () => {
    state.manualSpeed = parseFloat(rngSpd.value);
    updatePanels();
  };

  document.querySelectorAll(".cam-btn").forEach(b => b.onclick = () => {
    document.querySelectorAll(".cam-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.az = parseFloat(b.dataset.az);
    state.el = parseFloat(b.dataset.el);
  });
  document.querySelectorAll(".spd-btn").forEach(b => b.onclick = () => {
    document.querySelectorAll(".spd-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.speed = parseFloat(b.dataset.spd);
  });

  document.getElementById("chkBones").onchange = e => state.showBones = e.target.checked;
  document.getElementById("chkGrid").onchange = e => state.showGrid = e.target.checked;
  document.getElementById("chkTraj").onchange = e => state.showTraj = e.target.checked;
  document.getElementById("chkStance").onchange = e => state.showStance = e.target.checked;

  const btnPlay = document.getElementById("btnPlay");
  btnPlay.onclick = () => {
    state.playing = !state.playing;
    btnPlay.textContent = state.playing ? "⏸ 一時停止" : "▶ 再生";
  };
  document.getElementById("btnPrev").onclick = () => {
    state.playing = false; btnPlay.textContent = "▶ 再生";
    const refDur = state.rigs[state.slots[1]]?.clips[state.clip]?.duration || 0.667;
    state.phase = (state.phase - (1/24)/refDur + 1) % 1.0;
    state.elapsedSec = state.phase * refDur;
  };
  document.getElementById("btnNext").onclick = () => {
    state.playing = false; btnPlay.textContent = "▶ 再生";
    const refDur = state.rigs[state.slots[1]]?.clips[state.clip]?.duration || 0.667;
    state.phase = (state.phase + (1/24)/refDur) % 1.0;
    state.elapsedSec = state.phase * refDur;
  };
  const scrub = document.getElementById("scrubber");
  scrub.oninput = () => {
    state.playing = false; btnPlay.textContent = "▶ 再生";
    state.phase = parseFloat(scrub.value);
    const refDur = state.rigs[state.slots[1]]?.clips[state.clip]?.duration || 0.667;
    state.elapsedSec = state.phase * refDur;
  };

  let dragging = false, lx = 0, ly = 0;
  for (let i = 0; i < 4; i++) {
    const cv = document.getElementById("cv" + i);
    cv.onmousedown = e => { dragging = true; lx = e.clientX; ly = e.clientY; };
    cv.onwheel = e => { e.preventDefault(); state.zoom = Math.min(2.5, Math.max(0.5, state.zoom * (e.deltaY > 0 ? 0.92 : 1.08))); };
  }
  window.onmousemove = e => {
    if (!dragging) return;
    state.az -= (e.clientX - lx) * 0.5;
    state.el = Math.min(80, Math.max(-20, state.el + (e.clientY - ly) * 0.4));
    lx = e.clientX; ly = e.clientY;
  };
  window.onmouseup = () => dragging = false;

  setupDragAndDrop();
  updatePanels();
  requestAnimationFrame(loop);
}

function setupDragAndDrop() {
  const overlay = document.getElementById("dropOverlay");
  window.addEventListener("dragover", e => { e.preventDefault(); overlay.classList.add("show"); });
  window.addEventListener("dragleave", e => { if (e.target === document.documentElement) overlay.classList.remove("show"); });
  window.addEventListener("drop", async e => {
    e.preventDefault(); overlay.classList.remove("show");
    if (e.dataTransfer?.files?.length) await handleFiles(e.dataTransfer.files);
  });
  document.getElementById("fileInput").onchange = async e => {
    if (e.target.files?.length) await handleFiles(e.target.files);
  };
}

async function handleFiles(fileList) {
  for (const file of fileList) {
    const buf = new Uint8Array(await file.arrayBuffer());
    if (file.name.toLowerCase().endsWith(".glb")) {
      const id = "drop_" + file.name.replace(/[^a-zA-Z0-9_]/g, "_");
      state.rigs[id] = await parseGLBBytes(buf);
      DATA[id] = {id, label: "Drop: " + file.name, audit: {}, eval: null, traj: {}};
    } else if (file.name.toLowerCase().endsWith(".zip")) {
      await loadZipArchive(buf);
    }
  }
  populateSlotSelects();
  updatePanels();
}

async function loadZipArchive(u8) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  let eocd = -1;
  for (let i = u8.length - 22; i >= Math.max(0, u8.length - 65558); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) return;
  const cdOff = dv.getUint32(eocd + 16, true);
  const total = dv.getUint16(eocd + 10, true);
  const dec = new TextDecoder();
  const files = {};
  let ptr = cdOff;
  for (let k = 0; k < total; k++) {
    if (dv.getUint32(ptr, true) !== 0x02014b50) break;
    const method = dv.getUint16(ptr + 10, true);
    const compSize = dv.getUint32(ptr + 20, true);
    const nameLen = dv.getUint16(ptr + 28, true);
    const extraLen = dv.getUint16(ptr + 30, true);
    const commLen = dv.getUint16(ptr + 32, true);
    const lfhOff = dv.getUint32(ptr + 42, true);
    const name = dec.decode(u8.subarray(ptr + 46, ptr + 46 + nameLen));
    ptr += 46 + nameLen + extraLen + commLen;
    if (name.endsWith("/")) continue;
    const lNameLen = dv.getUint16(lfhOff + 26, true);
    const lExtraLen = dv.getUint16(lfhOff + 28, true);
    const dataOff = lfhOff + 30 + lNameLen + lExtraLen;
    const raw = u8.subarray(dataOff, dataOff + compSize);
    if (method === 0) files[name] = raw;
    else if (method === 8) files[name] = await inflateRawBytes(raw);
  }
  for (const path of Object.keys(files)) {
    if (path.endsWith("voxel_base3h_ref.glb")) {
      const folder = path.slice(0, -"voxel_base3h_ref.glb".length);
      const id = "zip_" + folder.replace(/[^a-zA-Z0-9_]/g, "_");
      state.rigs[id] = await parseGLBBytes(files[path]);
      const auditBytes = files[folder + "analysis_v2/audit_full.json"];
      const evalBytes = files[folder + "dash_eval.json"];
      const audit = auditBytes ? JSON.parse(dec.decode(auditBytes)) : {};
      const ev = evalBytes ? JSON.parse(dec.decode(evalBytes)) : null;
      DATA[id] = {id, label: "ZIP: " + folder.replace(/\/$/, ""), audit, eval: ev, traj: {}};
    }
  }
}

function updatePanels() {
  const L = DATA[state.slots[0]], R = DATA[state.slots[1]];
  const spdDisp = state.moveMode === "inplace" ? "0.00 m/s" : (state.movePreset === "rec" ? "推奨" : state.movePreset === "custom" ? state.manualSpeed.toFixed(2)+"m/s" : state.movePreset);
  document.getElementById("lblWorldSpeed").textContent = spdDisp;

  document.querySelectorAll(".slot-badge").forEach((el, idx) => {
    if (idx >= state.layout) return;
    const obj = DATA[state.slots[idx]];
    const pass = obj?.audit?.audit_animation?.pass;
    el.innerHTML = pass === undefined ? "" : `<span class="badge ${pass?'pass':'fail'}">${pass?'PASS':'FAIL'}</span>`;
  });

  const pl = L?.audit?.physics_summary?.[state.clip] || {}, pr = R?.audit?.physics_summary?.[state.clip] || {};
  const hl = L?.audit?.head_and_spine_dash || {}, hr = R?.audit?.head_and_spine_dash || {};
  const slipL = pl.belt_and_slip?.max_cumulative_belt_slip_vox ?? "-";
  const slipR = pr.belt_and_slip?.max_cumulative_belt_slip_vox ?? "-";
  document.getElementById("auditBox").innerHTML = `
    <table>
      <tr><th>指標 (${state.clip})</th><th>Slot 1</th><th>Slot 2</th></tr>
      <tr><td>Khronos / 回帰</td><td>${L?.audit?.khronos?.errors ?? "-"}/${L?.audit?.non_dash_regression ? "OK" : "-"}</td><td>${R?.audit?.khronos?.errors ?? "-"}/${R?.audit?.non_dash_regression ? "OK" : "-"}</td></tr>
      <tr><td>推奨移動速度 (m/s)</td><td>${pl.belt_and_slip?.estimated_belt_speed_m_s ?? "-"}</td><td>${pr.belt_and_slip?.estimated_belt_speed_m_s ?? "-"}</td></tr>
      <tr><td>ストライド長 (m)</td><td>${pl.belt_and_slip?.stride_length_m ?? "-"}</td><td>${pr.belt_and_slip?.stride_length_m ?? "-"}</td></tr>
      <tr><td>足滑り最大 (vox)</td><td>${slipL}</td><td>${slipR}</td></tr>
      <tr><td>Head上下移動 (vox)</td><td>${hl.head_y_range_vox ?? "-"}</td><td>${hr.head_y_range_vox ?? "-"}</td></tr>
      <tr><td>Head Pitch平均/幅</td><td>${hl.head_pitch_mean_deg ?? "-"}° / ${hl.head_pitch_range_deg ?? "-"}°</td><td>${hr.head_pitch_mean_deg ?? "-"}° / ${hr.head_pitch_range_deg ?? "-"}°</td></tr>
      <tr><td>Spine Pitch平均</td><td>${hl.spine_pitch_mean_deg ?? "-"}°</td><td>${hr.spine_pitch_mean_deg ?? "-"}°</td></tr>
    </table>`;

  const el = L?.eval?.scores, er = R?.eval?.scores;
  if (el || er) {
    const keys = Object.keys(el || er);
    const rows = keys.map(k => `<tr><td>${k}</td><td>${el?.[k] ?? "-"}</td><td>${er?.[k] ?? "-"}</td></tr>`).join("");
    document.getElementById("evalBox").innerHTML = `
      <table>
        <tr><th>項目</th><th>Slot 1 (${L?.eval?.overall_score ?? "-"})</th><th>Slot 2 (${R?.eval?.overall_score ?? "-"})</th></tr>
        ${rows}
      </table>`;
  } else {
    document.getElementById("evalBox").innerHTML = "<p>Dash評価データなし</p>";
  }
}

let lastT = performance.now();
function loop(now) {
  const dt = Math.min(0.1, (now - lastT) / 1000.0);
  lastT = now;
  const refDur = state.rigs[state.slots[1]]?.clips[state.clip]?.duration || 0.667;
  if (state.playing) {
    state.elapsedSec += dt * state.speed;
    state.phase = (state.phase + (dt * state.speed) / refDur) % 1.0;
  }
  document.getElementById("scrubber").value = state.phase;
  document.getElementById("frameLabel").textContent = `p ${state.phase.toFixed(2)} | ${(state.phase*refDur).toFixed(2)}s`;

  const opts = {az:state.az, el:state.el, zoom:state.zoom, showBones:state.showBones, showGrid:state.showGrid, showTraj:state.showTraj};
  const subEls = document.querySelectorAll(".vp-sub");
  for (let i = 0; i < state.layout; i++) {
    const cid = state.slots[i];
    const rig = state.rigs[cid];
    if (!rig || !rig.clips[state.clip]) continue;
    const clip = rig.clips[state.clip];
    const tSec = state.syncMode === "phase" ? state.phase * clip.duration : (state.elapsedSec % clip.duration);
    const spd = getModelWorldSpeed(cid);
    const wz = spd * state.elapsedSec;
    renderRig(document.getElementById("cv" + i), rig, DATA[cid].traj, state.clip, tSec, wz, opts);

    if (state.showStance && subEls[i]) {
      const fIdx = Math.min(clip.frames, Math.round(tSec * 24));
      const tr = DATA[cid]?.traj?.[state.clip];
      const stL = tr?.stance_l?.[fIdx], stR = tr?.stance_r?.[fIdx];
      const stText = (stL !== undefined) ? `L:<span class="stance-pill ${stL?'stance-on':'stance-air'}">${stL?'接地':'空中'}</span> R:<span class="stance-pill ${stR?'stance-on':'stance-air'}">${stR?'接地':'空中'}</span>` : "";
      subEls[i].innerHTML = `<span>周期 ${clip.duration.toFixed(3)}s (${clip.frames}f) | 速度 ${spd.toFixed(2)}m/s</span><span>${stText}</span>`;
    }
  }
  requestAnimationFrame(loop);
}

init();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=V2_ROOT / "viewer" / "voxel_base3h_dash_comparison_viewer_v2.html")
    args = parser.parse_args()
    build_viewer_v2(args.out)
