#!/usr/bin/env python3
"""完全自己完結型ブラウザアニメーション比較ビューワー (`comparison_viewer.html`) 生成スクリプト。

外部CDN不要・オフライン動作保証（純粋JSによるGLBバイナリパース＋3D描画＋リアルタイムFK補間）。
実装機能:
- Baseline(左) と 改善候補(右) の横並び3D同期表示
- クリップ切替 (Idle / Walk / Dash / Jump)
- 候補切替 (Round1_CandA / Round2 / Round3 / Round4_Best / SingleAgentCtrl)
- 再生・一時停止、フレーム送り (Prev/Next)、タイムラインシーク
- 再生速度切替 (0.25x / 0.5x / 1.0x / 2.0x)
- 同期カメラ操作（ドラッグ回転・ホイールズーム）＋視点プリセット (Front / Side / Back / Quarter)
- ボーン表示切替、グリッド・接地面表示切替、手足・重心軌跡表示切替
- 評価スコア・重大欠陥・数値監査結果のリアルタイム比較パネル
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

EXP_ROOT = Path(__file__).resolve().parents[1]


def load_candidate_bundle(name: str, label: str, folder: Path) -> dict:
    glb_b64 = base64.b64encode((folder / "voxel_base3h_ref.glb").read_bytes()).decode("ascii")
    audit = json.loads((folder / "analysis" / "audit_full.json").read_text(encoding="utf-8"))
    telem = json.loads((folder / "analysis" / "telemetry.json").read_text(encoding="utf-8"))
    eval_path = folder / "eval_report.json"
    ev = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None

    # Compact telemetry for trajectories only
    traj = {}
    for cn, cd in telem["clips"].items():
        traj[cn] = {
            "foot_l": cd["foot_l_sole_pos_m"],
            "foot_r": cd["foot_r_sole_pos_m"],
            "hand_l": cd["hand_l_pos_m"],
            "hand_r": cd["hand_r_pos_m"],
            "com": cd["com_pos_m"],
            "stance_l": cd["foot_l_stance"],
            "stance_r": cd["foot_r_stance"],
        }

    return {
        "id": name,
        "label": label,
        "glb_b64": glb_b64,
        "audit": {
            "khronos": audit["khronos"],
            "structural_invariance": audit["structural_invariance"]["pass"],
            "audit_animation": {
                "errors": audit["audit_animation"]["errors"],
                "warnings": audit["audit_animation"]["warnings"],
                "infos": audit["audit_animation"]["infos"],
                "pass": audit["audit_animation"]["pass"],
            },
            "physics_summary": audit["physics_summary"],
        },
        "eval": ev,
        "traj": traj,
    }


def build_viewer(out_path: Path) -> None:
    candidates = [
        ("baseline", "Baseline (正本)", EXP_ROOT / "baseline"),
        ("round1", "Round 1 (Candidate A)", EXP_ROOT / "round1_candA"),
        ("round2", "Round 2 (A/B反復)", EXP_ROOT / "round2"),
        ("round3", "Round 3 (A/B反復)", EXP_ROOT / "round3"),
        ("round4", "Round 4 (最良統合版)", EXP_ROOT / "round4_best"),
        ("ctrl", "Control (単独3回反復)", EXP_ROOT / "single_agent_ctrl" / "final"),
    ]
    bundle = {cid: load_candidate_bundle(cid, lbl, p) for cid, lbl, p in candidates if (p / "voxel_base3h_ref.glb").exists()}
    bundle_json = json.dumps(bundle, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>voxel_base3h_ref アニメーション品質比較ビューワー</title>
<style>
  :root {{
    --bg: #0f141b; --panel: #18202c; --border: #2a3648; --text: #e6edf3;
    --muted: #8b9bb0; --accent: #4ea1ff; --good: #3fb950; --warn: #d29922; --bad: #f85149;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); display: flex; flex-direction: column; height: 100vh; overflow: hidden; }}
  header {{ background: var(--panel); border-bottom: 1px solid var(--border); padding: 10px 16px; display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }}
  header h1 {{ font-size: 15px; margin: 0 12px 0 0; color: #fff; }}
  .ctrl-group {{ display: flex; align-items: center; gap: 6px; background: #111720; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--border); }}
  label {{ font-size: 12px; color: var(--muted); }}
  select, button {{ background: #212b3a; color: var(--text); border: 1px solid var(--border); border-radius: 4px; padding: 4px 8px; font-size: 12px; cursor: pointer; }}
  button:hover, select:hover {{ border-color: var(--accent); }}
  button.active {{ background: var(--accent); color: #081018; border-color: var(--accent); font-weight: 600; }}
  .main {{ display: flex; flex: 1; min-height: 0; }}
  .viewports {{ flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding: 8px; min-width: 0; }}
  .vp-card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 8px; display: flex; flex-direction: column; overflow: hidden; position: relative; }}
  .vp-head {{ padding: 6px 10px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; font-size: 12px; background: #141b25; }}
  canvas {{ width: 100%; height: 100%; display: block; cursor: grab; background: #e9eef5; }}
  canvas:active {{ cursor: grabbing; }}
  .sidebar {{ width: 360px; background: var(--panel); border-left: 1px solid var(--border); padding: 12px; overflow-y: auto; font-size: 12px; display: flex; flex-direction: column; gap: 10px; }}
  .card {{ background: #111720; border: 1px solid var(--border); border-radius: 6px; padding: 10px; }}
  .card h3 {{ margin: 0 0 8px 0; font-size: 13px; color: var(--accent); }}
  .badge {{ display: inline-block; padding: 2px 6px; border-radius: 4px; font-weight: 600; font-size: 11px; }}
  .badge.pass {{ background: rgba(63,185,80,0.18); color: var(--good); }}
  .badge.fail {{ background: rgba(248,81,73,0.18); color: var(--bad); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11px; }}
  th, td {{ padding: 4px 6px; border-bottom: 1px solid #202a38; text-align: left; }}
  th {{ color: var(--muted); font-weight: 500; }}
  .timeline {{ background: var(--panel); border-top: 1px solid var(--border); padding: 8px 16px; display: flex; align-items: center; gap: 10px; }}
  input[type=range] {{ flex: 1; accent-color: var(--accent); }}
  .legend {{ display: flex; gap: 8px; flex-wrap: wrap; font-size: 11px; color: var(--muted); margin-top: 4px; }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 3px; }}
</style>
</head>
<body>
<header>
  <h1>voxel_base3h_ref アニメーション比較ビューワー</h1>
  <div class="ctrl-group">
    <label>左:</label>
    <select id="selLeft"></select>
    <label>右:</label>
    <select id="selRight"></select>
  </div>
  <div class="ctrl-group">
    <label>クリップ:</label>
    <button class="clip-btn active" data-clip="Idle">Idle</button>
    <button class="clip-btn" data-clip="Walk">Walk</button>
    <button class="clip-btn" data-clip="Dash">Dash</button>
    <button class="clip-btn" data-clip="Jump">Jump</button>
  </div>
  <div class="ctrl-group">
    <label>視点:</label>
    <button class="cam-btn" data-az="0" data-el="5">正面</button>
    <button class="cam-btn" data-az="90" data-el="5">側面</button>
    <button class="cam-btn" data-az="180" data-el="5">背面</button>
    <button class="cam-btn active" data-az="45" data-el="28">クォーター</button>
  </div>
  <div class="ctrl-group">
    <label><input type="checkbox" id="chkBones"> ボーン</label>
    <label><input type="checkbox" id="chkGrid" checked> グリッド</label>
    <label><input type="checkbox" id="chkTraj" checked> 軌跡</label>
  </div>
</header>

<div class="main">
  <div class="viewports">
    <div class="vp-card">
      <div class="vp-head"><strong id="lblLeft">Baseline</strong><span id="statLeft"></span></div>
      <canvas id="cvLeft"></canvas>
    </div>
    <div class="vp-card">
      <div class="vp-head"><strong id="lblRight">Round 4</strong><span id="statRight"></span></div>
      <canvas id="cvRight"></canvas>
    </div>
  </div>
  <aside class="sidebar">
    <div class="card">
      <h3>数値監査 &amp; 物理比較</h3>
      <div id="auditBox"></div>
    </div>
    <div class="card">
      <h3>独立評価スコア (Agent B ルーブリック)</h3>
      <div id="evalBox"></div>
    </div>
    <div class="card">
      <h3>軌跡凡例 &amp; 操作</h3>
      <div class="legend">
        <span><i class="dot" style="background:#dc2828"></i>Foot_L</span>
        <span><i class="dot" style="background:#2864dc"></i>Foot_R</span>
        <span><i class="dot" style="background:#e68c14"></i>Hand_L</span>
        <span><i class="dot" style="background:#1eaa5a"></i>Hand_R</span>
        <span><i class="dot" style="background:#9628c8"></i>CoM</span>
      </div>
      <p style="color:var(--muted);margin:6px 0 0 0;">ドラッグで両画面を同期回転、ホイールでズームできます。</p>
    </div>
  </aside>
</div>

<div class="timeline">
  <button id="btnPlay">⏸ 一時停止</button>
  <button id="btnPrev">◀ -1f</button>
  <button id="btnNext">+1f ▶</button>
  <input type="range" id="scrubber" min="0" max="48" step="0.1" value="0">
  <span id="frameLabel" style="font-variant-numeric:tabular-nums;min-width:110px;text-align:right;">f 0.0 / 48</span>
  <div class="ctrl-group">
    <label>速度:</label>
    <button class="spd-btn" data-spd="0.25">0.25x</button>
    <button class="spd-btn" data-spd="0.5">0.5x</button>
    <button class="spd-btn active" data-spd="1">1x</button>
    <button class="spd-btn" data-spd="2">2x</button>
  </div>
</div>

<script>
const DATA = {bundle_json};
const BONE_EDGES = [
  ["Root","Pelvis"],["Pelvis","Spine"],["Spine","Head"],
  ["Spine","UpperArm_L"],["UpperArm_L","Forearm_L"],["Forearm_L","Hand_L"],
  ["Spine","UpperArm_R"],["UpperArm_R","Forearm_R"],["Forearm_R","Hand_R"],
  ["Pelvis","Thigh_L"],["Thigh_L","Shin_L"],["Shin_L","Foot_L"],
  ["Pelvis","Thigh_R"],["Thigh_R","Shin_R"],["Shin_R","Foot_R"]
];

// Minimal self-contained GLB parser + FK + Painter's algorithm renderer
async function parseGLB(b64) {{
  const binStr = atob(b64);
  const bytes = new Uint8Array(binStr.length);
  for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
  const dv = new DataView(bytes.buffer);
  const jsonLen = dv.getUint32(12, true);
  const gltf = JSON.parse(new TextDecoder().decode(bytes.subarray(20, 20 + jsonLen)));
  const binStart = 20 + jsonLen + 8;
  const blob = bytes.buffer.slice(binStart);

  function getAcc(idx) {{
    const acc = gltf.accessors[idx];
    const bv = gltf.bufferViews[acc.bufferView];
    const off = (bv.byteOffset || 0) + (acc.byteOffset || 0);
    const nComp = {{SCALAR:1, VEC2:2, VEC3:3, VEC4:4, MAT4:16}}[acc.type];
    const count = acc.count * nComp;
    if (acc.componentType === 5126) return new Float32Array(blob, off, count);
    if (acc.componentType === 5123) return new Uint16Array(blob, off, count);
    if (acc.componentType === 5121) return new Uint8Array(blob, off, count);
    return null;
  }}

  // Decode palette PNG
  const imgBv = gltf.bufferViews[gltf.images[0].bufferView];
  const imgBlob = new Blob([bytes.subarray(binStart + imgBv.byteOffset, binStart + imgBv.byteOffset + imgBv.byteLength)], {{type: "image/png"}});
  const bmp = await createImageBitmap(imgBlob);
  const pcv = document.createElement("canvas");
  pcv.width = bmp.width; pcv.height = bmp.height;
  const pctx = pcv.getContext("2d");
  pctx.drawImage(bmp, 0, 0);
  const palData = pctx.getImageData(0, 0, bmp.width, 1).data;
  const palette = [];
  for (let i = 0; i < 256; i++) palette.push([palData[i*4], palData[i*4+1], palData[i*4+2]]);

  // Extract primitives
  const prims = [];
  for (const p of gltf.meshes[0].primitives) {{
    const pos = getAcc(p.attributes.POSITION);
    const nrm = getAcc(p.attributes.NORMAL);
    const uv = getAcc(p.attributes.TEXCOORD_0);
    const jnt = getAcc(p.attributes.JOINTS_0);
    const idx = getAcc(p.indices);
    const boneId = jnt[0];
    const triCols = new Uint8Array((idx.length / 3) * 3);
    for (let t = 0; t < idx.length / 3; t++) {{
      const vi = idx[t * 3];
      const pi = Math.min(255, Math.max(0, Math.floor(uv[vi * 2] * 256)));
      const c = palette[pi];
      triCols[t*3] = c[0]; triCols[t*3+1] = c[1]; triCols[t*3+2] = c[2];
    }}
    prims.push({{pos, nrm, idx, boneId, triCols}});
  }}

  const skin = gltf.skins[0];
  const joints = skin.joints;
  const ibmFlat = getAcc(skin.inverseBindMatrices);
  const ibms = [];
  for (let j = 0; j < joints.length; j++) ibms.push(ibmFlat.subarray(j*16, (j+1)*16));

  const nodeNames = gltf.nodes.map(n => n.name);
  const nameToJoint = {{}};
  joints.forEach((ni, ji) => {{ nameToJoint[gltf.nodes[ni].name] = ji; }});

  const parentNode = new Array(gltf.nodes.length).fill(-1);
  gltf.nodes.forEach((n, i) => {{ (n.children || []).forEach(c => parentNode[c] = i); }});

  const clips = {{}};
  for (const a of gltf.animations) {{
    const chMap = {{}};
    for (const c of a.channels) {{
      const s = a.samplers[c.sampler];
      const times = getAcc(s.input);
      const vals = getAcc(s.output);
      if (!chMap[c.target.node]) chMap[c.target.node] = {{}};
      chMap[c.target.node][c.target.path] = {{times, vals}};
    }}
    const dur = chMap[joints[0]]?.rotation?.times ? chMap[joints[0]].rotation.times[chMap[joints[0]].rotation.times.length - 1] : 1.0;
    clips[a.name] = {{channels: chMap, duration: dur, frames: Math.round(dur * 24), loop: Boolean(a.extras?.loop)}};
  }}

  return {{gltf, prims, joints, ibms, parentNode, nameToJoint, clips}};
}}

function mat4FromTRS(t, q) {{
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
}}

function mat4Mul(a, b) {{
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) {{
    const b0=b[c*4], b1=b[c*4+1], b2=b[c*4+2], b3=b[c*4+3];
    o[c*4]   = a[0]*b0 + a[4]*b1 + a[8]*b2  + a[12]*b3;
    o[c*4+1] = a[1]*b0 + a[5]*b1 + a[9]*b2  + a[13]*b3;
    o[c*4+2] = a[2]*b0 + a[6]*b1 + a[10]*b2 + a[14]*b3;
    o[c*4+3] = a[3]*b0 + a[7]*b1 + a[11]*b2 + a[15]*b3;
  }}
  return o;
}}

function sampleVec(track, t, dim, isQuat) {{
  const {{times, vals}} = track;
  const n = times.length;
  if (t <= times[0]) return vals.subarray(0, dim);
  if (t >= times[n-1]) return vals.subarray((n-1)*dim, n*dim);
  let i = 0;
  while (i + 1 < n && times[i+1] < t) i++;
  const u = (t - times[i]) / Math.max(times[i+1] - times[i], 1e-8);
  const out = new Float32Array(dim);
  if (isQuat) {{
    let dot = 0;
    for (let k=0; k<4; k++) dot += vals[i*4+k] * vals[(i+1)*4+k];
    const s = dot < 0 ? -1 : 1;
    let len2 = 0;
    for (let k=0; k<4; k++) {{
      out[k] = vals[i*4+k] + (s*vals[(i+1)*4+k] - vals[i*4+k]) * u;
      len2 += out[k]*out[k];
    }}
    const il = 1 / Math.sqrt(Math.max(len2, 1e-12));
    for (let k=0; k<4; k++) out[k] *= il;
  }} else {{
    for (let k=0; k<dim; k++) out[k] = vals[i*dim+k] + (vals[(i+1)*dim+k] - vals[i*dim+k]) * u;
  }}
  return out;
}}

function evalSkin(rig, clipName, frameFloat) {{
  const clip = rig.clips[clipName];
  const t = Math.min(clip.duration, Math.max(0, frameFloat / 24.0));
  const nodes = rig.gltf.nodes;
  const W = new Array(nodes.length);
  for (let i = 0; i < nodes.length; i++) {{
    const n = nodes[i];
    const ch = clip.channels[i];
    const tr = ch?.translation ? sampleVec(ch.translation, t, 3, false) : (n.translation || [0,0,0]);
    const rot = ch?.rotation ? sampleVec(ch.rotation, t, 4, true) : (n.rotation || [0,0,0,1]);
    const L = mat4FromTRS(tr, rot);
    W[i] = rig.parentNode[i] >= 0 ? mat4Mul(W[rig.parentNode[i]], L) : L;
  }}
  const SK = rig.joints.map((ni, ji) => mat4Mul(W[ni], rig.ibms[ji]));
  const jpos = rig.joints.map(ni => [W[ni][12], W[ni][13], W[ni][14]]);
  return {{SK, jpos}};
}}

function camBasis(azDeg, elDeg) {{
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
  return {{right, up, camDir}};
}}

function renderRig(cv, rig, traj, clipName, frameFloat, opts) {{
  const rect = cv.getBoundingClientRect();
  if (cv.width !== Math.floor(rect.width) || cv.height !== Math.floor(rect.height)) {{
    cv.width = Math.max(100, Math.floor(rect.width));
    cv.height = Math.max(100, Math.floor(rect.height));
  }}
  const ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.fillStyle = "#eaf0f7";
  ctx.fillRect(0, 0, W, H);

  const size = Math.min(W, H);
  const scaleM = 2.15 / opts.zoom;
  const {{right, up, camDir}} = camBasis(opts.az, opts.el);
  const proj = (x, y, z) => {{
    const ry = y - 0.85;
    const px = x*right[0] + ry*right[1] + z*right[2];
    const py = x*up[0] + ry*up[1] + z*up[2];
    const pz = x*camDir[0] + ry*camDir[1] + z*camDir[2];
    return [W*0.5 + (px/scaleM)*size, H*0.5 - (py/scaleM)*size, pz];
  }};

  // Ground grid
  if (opts.showGrid) {{
    for (let g = -0.8; g <= 0.801; g += 0.2) {{
      ctx.strokeStyle = Math.abs(g) < 0.01 ? "#99a9bd" : "#ccd6e2";
      ctx.lineWidth = 1;
      const a0 = proj(g, 0, -0.8), a1 = proj(g, 0, 0.8);
      ctx.beginPath(); ctx.moveTo(a0[0], a0[1]); ctx.lineTo(a1[0], a1[1]); ctx.stroke();
      const b0 = proj(-0.8, 0, g), b1 = proj(0.8, 0, g);
      ctx.beginPath(); ctx.moveTo(b0[0], b0[1]); ctx.lineTo(b1[0], b1[1]); ctx.stroke();
    }}
  }}

  const {{SK, jpos}} = evalSkin(rig, clipName, frameFloat);

  // Build visible triangles
  const triList = [];
  const lk = [0.35, 0.80, 0.48], lkl = Math.hypot(...lk); lk[0]/=lkl; lk[1]/=lkl; lk[2]/=lkl;
  for (const pr of rig.prims) {{
    const m = SK[pr.boneId];
    const nVert = pr.pos.length / 3;
    const vx = new Float32Array(nVert), vy = new Float32Array(nVert), vz = new Float32Array(nVert);
    const sx = new Float32Array(nVert), sy = new Float32Array(nVert), sz = new Float32Array(nVert);
    for (let i = 0; i < nVert; i++) {{
      const x = pr.pos[i*3], y = pr.pos[i*3+1], z = pr.pos[i*3+2];
      const wx = m[0]*x + m[4]*y + m[8]*z + m[12];
      const wy = m[1]*x + m[5]*y + m[9]*z + m[13];
      const wz = m[2]*x + m[6]*y + m[10]*z + m[14];
      vx[i]=wx; vy[i]=wy; vz[i]=wz;
      const p2 = proj(wx, wy, wz);
      sx[i]=p2[0]; sy[i]=p2[1]; sz[i]=p2[2];
    }}
    const nTri = pr.idx.length / 3;
    for (let t = 0; t < nTri; t++) {{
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
      triList.push({{depth, x0:sx[i0], y0:sy[i0], x1:sx[i1], y1:sy[i1], x2:sx[i2], y2:sy[i2], col:`rgb(${{r}},${{g}},${{b}})`}});
    }}
  }}
  triList.sort((a,b) => a.depth - b.depth);
  for (const tr of triList) {{
    ctx.fillStyle = tr.col;
    ctx.beginPath();
    ctx.moveTo(tr.x0, tr.y0); ctx.lineTo(tr.x1, tr.y1); ctx.lineTo(tr.x2, tr.y2);
    ctx.closePath(); ctx.fill();
  }}

  // Trajectories
  if (opts.showTraj && traj && traj[clipName]) {{
    const tr = traj[clipName];
    const items = [[tr.foot_l, "#dc2828"], [tr.foot_r, "#2864dc"], [tr.hand_l, "#e68c14"], [tr.hand_r, "#1eaa5a"], [tr.com, "#9628c8"]];
    for (const [pts, col] of items) {{
      ctx.strokeStyle = col; ctx.lineWidth = 2;
      ctx.beginPath();
      pts.forEach((p, i) => {{
        const s = proj(p[0], p[1], p[2]);
        if (i === 0) ctx.moveTo(s[0], s[1]); else ctx.lineTo(s[0], s[1]);
      }});
      ctx.stroke();
    }}
  }}

  // Bones
  if (opts.showBones) {{
    ctx.strokeStyle = "#e03030"; ctx.lineWidth = 2;
    for (const [a, b] of BONE_EDGES) {{
      const ia = rig.nameToJoint[a], ib = rig.nameToJoint[b];
      const pa = proj(...jpos[ia]), pb = proj(...jpos[ib]);
      ctx.beginPath(); ctx.moveTo(pa[0], pa[1]); ctx.lineTo(pb[0], pb[1]); ctx.stroke();
    }}
    ctx.fillStyle = "#ffdc28";
    for (const p of jpos) {{
      const s = proj(...p);
      ctx.beginPath(); ctx.arc(s[0], s[1], 3, 0, Math.PI*2); ctx.fill();
    }}
  }}
}}

// App State
const state = {{
  left: "baseline", right: "round4", clip: "Idle",
  frame: 0, playing: true, speed: 1.0,
  az: 45, el: 28, zoom: 1.0,
  showBones: false, showGrid: true, showTraj: true,
  rigs: {{}}
}};

async function init() {{
  const selL = document.getElementById("selLeft"), selR = document.getElementById("selRight");
  for (const [id, obj] of Object.entries(DATA)) {{
    selL.add(new Option(obj.label, id));
    selR.add(new Option(obj.label, id));
    state.rigs[id] = await parseGLB(obj.glb_b64);
  }}
  selL.value = state.left;
  selR.value = state.right;
  selL.onchange = () => {{ state.left = selL.value; updatePanels(); }};
  selR.onchange = () => {{ state.right = selR.value; updatePanels(); }};

  document.querySelectorAll(".clip-btn").forEach(b => b.onclick = () => {{
    document.querySelectorAll(".clip-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.clip = b.dataset.clip;
    state.frame = 0;
    updatePanels();
  }});
  document.querySelectorAll(".cam-btn").forEach(b => b.onclick = () => {{
    document.querySelectorAll(".cam-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.az = parseFloat(b.dataset.az);
    state.el = parseFloat(b.dataset.el);
  }});
  document.querySelectorAll(".spd-btn").forEach(b => b.onclick = () => {{
    document.querySelectorAll(".spd-btn").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.speed = parseFloat(b.dataset.spd);
  }});

  document.getElementById("chkBones").onchange = e => state.showBones = e.target.checked;
  document.getElementById("chkGrid").onchange = e => state.showGrid = e.target.checked;
  document.getElementById("chkTraj").onchange = e => state.showTraj = e.target.checked;

  const btnPlay = document.getElementById("btnPlay");
  btnPlay.onclick = () => {{
    state.playing = !state.playing;
    btnPlay.textContent = state.playing ? "⏸ 一時停止" : "▶ 再生";
  }};
  document.getElementById("btnPrev").onclick = () => {{ state.playing = false; btnPlay.textContent = "▶ 再生"; stepFrame(-1); }};
  document.getElementById("btnNext").onclick = () => {{ state.playing = false; btnPlay.textContent = "▶ 再生"; stepFrame(1); }};
  const scrub = document.getElementById("scrubber");
  scrub.oninput = () => {{ state.playing = false; btnPlay.textContent = "▶ 再生"; state.frame = parseFloat(scrub.value); }};

  // Synced orbit + zoom
  let dragging = false, lx = 0, ly = 0;
  for (const cvId of ["cvLeft", "cvRight"]) {{
    const cv = document.getElementById(cvId);
    cv.onmousedown = e => {{ dragging = true; lx = e.clientX; ly = e.clientY; }};
    cv.onwheel = e => {{ e.preventDefault(); state.zoom = Math.min(2.5, Math.max(0.5, state.zoom * (e.deltaY > 0 ? 0.92 : 1.08))); }};
  }}
  window.onmousemove = e => {{
    if (!dragging) return;
    state.az -= (e.clientX - lx) * 0.5;
    state.el = Math.min(80, Math.max(-20, state.el + (e.clientY - ly) * 0.4));
    lx = e.clientX; ly = e.clientY;
  }};
  window.onmouseup = () => dragging = false;

  updatePanels();
  requestAnimationFrame(loop);
}}

function stepFrame(d) {{
  const maxF = state.rigs[state.right].clips[state.clip].frames;
  state.frame = (state.frame + d + maxF + 1) % (maxF + 1);
}}

function updatePanels() {{
  const L = DATA[state.left], R = DATA[state.right];
  document.getElementById("lblLeft").textContent = L.label;
  document.getElementById("lblRight").textContent = R.label;
  const maxF = state.rigs[state.right].clips[state.clip].frames;
  document.getElementById("scrubber").max = maxF;

  const badge = pass => `<span class="badge ${{pass?'pass':'fail'}}">${{pass?'PASS':'FAIL'}}</span>`;
  document.getElementById("statLeft").innerHTML = badge(L.audit.audit_animation.pass);
  document.getElementById("statRight").innerHTML = badge(R.audit.audit_animation.pass);

  const pl = L.audit.physics_summary[state.clip], pr = R.audit.physics_summary[state.clip];
  const slipL = pl.belt_and_slip.max_cumulative_belt_slip_vox ?? pl.belt_and_slip.max_stationary_slip_vox ?? "-";
  const slipR = pr.belt_and_slip.max_cumulative_belt_slip_vox ?? pr.belt_and_slip.max_stationary_slip_vox ?? "-";
  document.getElementById("auditBox").innerHTML = `
    <table>
      <tr><th>指標 (${{state.clip}})</th><th>左</th><th>右</th></tr>
      <tr><td>Khronos / 構造</td><td>${{L.audit.khronos.errors}}/${{L.audit.khronos.warnings}}</td><td>${{R.audit.khronos.errors}}/${{R.audit.khronos.warnings}}</td></tr>
      <tr><td>audit_animation</td><td>${{L.audit.audit_animation.errors}}e/${{L.audit.audit_animation.warnings}}w</td><td>${{R.audit.audit_animation.errors}}e/${{R.audit.audit_animation.warnings}}w</td></tr>
      <tr><td>足滑り最大 (vox)</td><td>${{slipL}}</td><td>${{slipR}}</td></tr>
      <tr><td>最大角速度 (°/f)</td><td>${{pl.max_ang_vel_deg_f}}</td><td>${{pr.max_ang_vel_deg_f}}</td></tr>
      <tr><td>ベルト速度 (m/s)</td><td>${{pl.belt_and_slip.estimated_belt_speed_m_s ?? "-"}}</td><td>${{pr.belt_and_slip.estimated_belt_speed_m_s ?? "-"}}</td></tr>
      <tr><td>CoM上下幅 (vox)</td><td>${{pl.com_range_vox_xyz[1]}}</td><td>${{pr.com_range_vox_xyz[1]}}</td></tr>
    </table>`;

  const el = L.eval?.clips?.[state.clip], er = R.eval?.clips?.[state.clip];
  if (el || er) {{
    const keys = Object.keys((el || er).scores);
    const rows = keys.map(k => `<tr><td>${{k}}</td><td>${{el?.scores?.[k] ?? "-"}}</td><td>${{er?.scores?.[k] ?? "-"}}</td></tr>`).join("");
    document.getElementById("evalBox").innerHTML = `
      <table>
        <tr><th>項目</th><th>左 (${{el?.average ?? "-"}})</th><th>右 (${{er?.average ?? "-"}})</th></tr>
        ${{rows}}
        <tr><th>全体平均</th><th>${{L.eval?.overall_average ?? "-"}}</th><th>${{R.eval?.overall_average ?? "-"}}</th></tr>
      </table>`;
  }} else {{
    document.getElementById("evalBox").innerHTML = "<p>評価データなし</p>";
  }}
}}

let lastT = performance.now();
function loop(now) {{
  const dt = (now - lastT) / 1000.0;
  lastT = now;
  const maxF = state.rigs[state.right].clips[state.clip].frames;
  if (state.playing) {{
    state.frame += dt * 24.0 * state.speed;
    if (state.frame > maxF) state.frame = state.frame % maxF;
  }}
  document.getElementById("scrubber").value = state.frame;
  document.getElementById("frameLabel").textContent = `f ${{state.frame.toFixed(1)}} / ${{maxF}}`;

  const opts = {{az:state.az, el:state.el, zoom:state.zoom, showBones:state.showBones, showGrid:state.showGrid, showTraj:state.showTraj}};
  renderRig(document.getElementById("cvLeft"), state.rigs[state.left], DATA[state.left].traj, state.clip, state.frame, opts);
  renderRig(document.getElementById("cvRight"), state.rigs[state.right], DATA[state.right].traj, state.clip, state.frame, opts);
  requestAnimationFrame(loop);
}}

init();
</script>
</body>
</html>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    print(f"Built self-contained viewer: {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    build_viewer(EXP_ROOT / "viewer" / "comparison_viewer.html")
