r"""ドラゴン炎ブレスのパーティクル表現 A/B 比較ビューワー（単体 HTML / three.js）を生成する。

案A: 純ボクセル（不透明パレット遷移：炎Unlit / 煙Lit）＋ 動的オレンジ PointLight
案B: 案A ＋ 半透明の加算発光グロー（口元チャージ光・炎流ハロー・着弾輻射光）

使い方:
  .\.venv\Scripts\python.exe scripts\export_breath_ab_viewer.py
出力:
  outputs/dragon_breath_ab/viewer.html
"""

import argparse
import base64
import json
from pathlib import Path

THREE_VERSION = "0.160.0"

TEMPLATE = r"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 0;
    font-family: var(--font-sans, system-ui, -apple-system, sans-serif);
    color: var(--foreground, #e8ecf5);
  }
  .wrap {
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .bar {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
    padding: 8px 10px;
    border-radius: var(--radius, 8px);
    background: var(--card, #1d2233);
    border: 1px solid var(--border, #333c57);
    font-size: 12px;
  }
  .group {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding-right: 8px;
    border-right: 1px solid var(--border, #333c57);
  }
  .group:last-child { border-right: none; padding-right: 0; }
  .label {
    color: var(--muted-foreground, #9aa5c4);
    font-weight: 600;
    margin-right: 2px;
    user-select: none;
  }
  button {
    appearance: none;
    background: var(--secondary, #2a324a);
    color: var(--secondary-foreground, #e8ecf5);
    border: 1px solid var(--border, #455175);
    border-radius: 6px;
    padding: 4px 9px;
    font-size: 12px;
    cursor: pointer;
    line-height: 1.3;
    transition: background 0.12s, border-color 0.12s;
  }
  button:hover { background: #384364; }
  button.active {
    background: var(--primary, #d96b27);
    color: var(--primary-foreground, #ffffff);
    border-color: transparent;
    font-weight: 600;
  }
  #stage {
    position: relative;
    width: 100%;
    height: 500px;
    border-radius: var(--radius, 8px);
    overflow: hidden;
    background: #131622;
    border: 1px solid var(--border, #333c57);
  }
  #stage canvas {
    display: block;
    width: 100%;
    height: 100%;
  }
  .hud-badges {
    position: absolute;
    top: 10px;
    left: 10px;
    right: 10px;
    display: flex;
    justify-content: space-between;
    pointer-events: none;
    gap: 8px;
  }
  .badge {
    background: rgba(18, 22, 36, 0.84);
    border: 1px solid rgba(255, 255, 255, 0.14);
    color: #f3f6ff;
    padding: 5px 10px;
    border-radius: 6px;
    font-size: 12px;
    line-height: 1.35;
    backdrop-filter: blur(4px);
  }
  .badge strong { color: #ffd43b; }
  .badge.b strong { color: #ff944d; }
  .badge small { display: block; color: #b7c2df; font-size: 11px; }
  .hud-bottom {
    position: absolute;
    bottom: 8px;
    left: 10px;
    right: 10px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    pointer-events: none;
    font-size: 11px;
    color: #c2cbe2;
  }
  .pill {
    background: rgba(18, 22, 36, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.12);
    padding: 4px 8px;
    border-radius: 6px;
  }
  #phase-bar {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #ff8c1a;
    display: inline-block;
  }
</style>
</head>
<body>
<div class="wrap">
  <div class="bar">
    <div class="group">
      <span class="label">表示</span>
      <button id="mode-ab" class="active">A | B 並べて比較</button>
      <button id="mode-a">A のみ</button>
      <button id="mode-b">B のみ</button>
    </div>
    <div class="group">
      <span class="label">粒の回転</span>
      <button id="rot-free" class="active">自由回転</button>
      <button id="rot-axis">軸揃え</button>
    </div>
    <div class="group">
      <span class="label">演出</span>
      <button id="tog-light" class="active">動的ライト ON</button>
      <button id="tog-sweep" class="active">薙ぎ払い</button>
    </div>
    <div class="group">
      <span class="label">再生</span>
      <button id="spd-1" class="active">1x</button>
      <button id="spd-slow">0.25x</button>
      <button id="spd-pause">一時停止</button>
    </div>
    <div class="group">
      <span class="label">視点</span>
      <button id="cam-iso" class="active">クォーター</button>
      <button id="cam-mouth">口元アップ</button>
      <button id="cam-side">真横</button>
      <button id="cam-top">真上</button>
    </div>
  </div>

  <div id="stage">
    <div class="hud-badges" id="badges">
      <div class="badge a" id="badge-a">
        <strong>A: 純ボクセル + 動的ライト</strong>
        <small>不透明パレット遷移（炎Unlit / 煙Lit）・グローなし</small>
      </div>
      <div class="badge b" id="badge-b">
        <strong>B: ボクセル + 加算グロー</strong>
        <small>案A ＋ 口元コア光・熱気ハロー・着弾輻射光</small>
      </div>
    </div>
    <div class="hud-bottom">
      <div class="pill" id="phase-bar"><span class="dot" id="phase-dot"></span><span id="phase-text">放射中</span></div>
      <div class="pill">左ドラッグ: 回転 / 右ドラッグ: 移動 / ホイール: ズーム</div>
    </div>
  </div>
</div>

<script type="importmap">
{ "imports": {
  "three": "https://cdn.jsdelivr.net/npm/three@__V__/build/three.module.js",
  "three/addons/": "https://cdn.jsdelivr.net/npm/three@__V__/examples/jsm/"
} }
</script>
<script type="module">
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const ASSETS = __ASSETS__;

const stage = document.getElementById("stage");
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(stage.clientWidth, stage.clientHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
stage.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x131622);

// 魔王城向けのやや落ち着いたベース光（炎の動的PointLight照り返しが映えるバランス）
const hemi = new THREE.HemisphereLight(0xd9e2ff, 0x3b3650, 0.92);
scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff5e8, 1.15);
sun.position.set(-6, 13, 8);
scene.add(sun);
const rim = new THREE.DirectionalLight(0x7c8cc4, 0.35);
rim.position.set(7, 5, -9);
scene.add(rim);

let frustum = 4.4;
const aspect = stage.clientWidth / stage.clientHeight;
const camera = new THREE.OrthographicCamera(-frustum * aspect, frustum * aspect, frustum, -frustum, -100, 100);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.maxPolarAngle = Math.PI / 2.02;
controls.minZoom = 0.45;
controls.maxZoom = 7.0;

function updateProjection() {
  const a = stage.clientWidth / Math.max(1, stage.clientHeight);
  camera.left = -frustum * a;
  camera.right = frustum * a;
  camera.top = frustum;
  camera.bottom = -frustum;
  camera.updateProjectionMatrix();
}

function setView(yawDeg, pitchDeg, tx, ty, tz, newFrustum, zoom = 1.0) {
  frustum = newFrustum;
  updateProjection();
  const yaw = THREE.MathUtils.degToRad(yawDeg);
  const pitch = THREE.MathUtils.degToRad(pitchDeg);
  const d = 32;
  controls.target.set(tx, ty, tz);
  camera.position.set(
    tx + d * Math.cos(pitch) * Math.sin(yaw),
    ty + d * Math.sin(pitch),
    tz + d * Math.cos(pitch) * Math.cos(yaw)
  );
  camera.zoom = zoom;
  camera.updateProjectionMatrix();
  controls.update();
}

function fixVoxelMaterials(obj) {
  obj.traverse(o => {
    if (!o.isMesh) return;
    o.frustumCulled = false;
    const m = o.material;
    m.roughness = 1.0;
    m.metalness = 0.0;
    if (m.map) {
      m.map.magFilter = THREE.NearestFilter;
      m.map.minFilter = THREE.NearestFilter;
      m.map.generateMipmaps = false;
      m.map.needsUpdate = true;
    }
  });
}

// 決定的な擬似乱数（AとBで全く同じ軌道のパーティクルを出すため）
function makeRng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6D2B79F5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// 案B用: 柔らかい放射グラデの加算グロー用テクスチャ
function makeGlowTexture(innerHex, midHex, outerHex) {
  const c = document.createElement("canvas");
  c.width = 128; c.height = 128;
  const ctx = c.getContext("2d");
  const g = ctx.createRadialGradient(64, 64, 2, 64, 64, 62);
  g.addColorStop(0.0, innerHex);
  g.addColorStop(0.28, midHex);
  g.addColorStop(0.65, outerHex);
  g.addColorStop(1.0, "rgba(0,0,0,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

const glowFireTex = makeGlowTexture("rgba(255,248,195,0.95)", "rgba(255,140,30,0.62)", "rgba(225,45,10,0.18)");
const glowCoreTex = makeGlowTexture("rgba(255,255,240,1.0)", "rgba(255,205,80,0.88)", "rgba(255,100,20,0.28)");
const glowGroundTex = makeGlowTexture("rgba(255,185,75,0.88)", "rgba(245,85,22,0.48)", "rgba(180,25,8,0.0)");

// 専用ブレスアニメーションクリップを合成（3.8秒サイクル）
const CYCLE = 3.8;
const T_CHARGE_END = 0.85;
const T_SPRAY_END = 2.75;

function makeBreathClip(sweepEnabled) {
  const tracks = [];
  const deg = THREE.MathUtils.degToRad;
  const q = new THREE.Quaternion();
  const e = new THREE.Euler(0, 0, 0, "XYZ");

  function addBone(name, keys) {
    const times = [];
    const vals = [];
    for (const [t, rx, ry, rz] of keys) {
      times.push(t);
      e.set(deg(rx), deg(ry), deg(rz), "XYZ");
      q.setFromEuler(e);
      vals.push(q.x, q.y, q.z, q.w);
    }
    tracks.push(new THREE.QuaternionKeyframeTrack(`${name}.quaternion`, times, vals));
  }

  const sw = sweepEnabled ? 1.0 : 0.0;

  // 胴: チャージで反り、放射でぐっと前へ踏ん張る
  addBone("Spine", [
    [0.00, 0, 0, 0],
    [0.55, -7, 0, 0],
    [0.85, -9, 0, 0],
    [1.05, 5, -4 * sw, 0],
    [1.45, 6, -8 * sw, 0],
    [2.15, 6, 8 * sw, 0],
    [2.65, 4, 2 * sw, 0],
    [3.35, -1, 0, 0],
    [CYCLE, 0, 0, 0],
  ]);

  // 首3節: チャージで後ろ上へ引き、放射で前下へ突き出しつつ左右に薙ぎ払う
  addBone("Neck_1", [
    [0.00, 0, 0, 0],
    [0.60, -11, 0, 0],
    [0.85, -13, 0, 0],
    [1.05, 7, -8 * sw, 0],
    [1.45, 9, -14 * sw, 0],
    [2.15, 9, 14 * sw, 0],
    [2.65, 5, 4 * sw, 0],
    [3.35, -1, 0, 0],
    [CYCLE, 0, 0, 0],
  ]);
  addBone("Neck_2", [
    [0.00, 0, 0, 0],
    [0.62, -9, 0, 0],
    [0.85, -10, 0, 0],
    [1.05, 5, -7 * sw, 0],
    [1.48, 6, -12 * sw, 0],
    [2.18, 6, 12 * sw, 0],
    [2.68, 3, 3 * sw, 0],
    [3.40, 0, 0, 0],
    [CYCLE, 0, 0, 0],
  ]);
  addBone("Neck_3", [
    [0.00, 0, 0, 0],
    [0.64, -7, 0, 0],
    [0.85, -8, 0, 0],
    [1.06, 4, -5 * sw, 0],
    [1.50, 5, -9 * sw, 0],
    [2.20, 5, 9 * sw, 0],
    [2.70, 2, 2 * sw, 0],
    [3.45, 0, 0, 0],
    [CYCLE, 0, 0, 0],
  ]);

  // 頭: チャージで上向き、放射で地面を狙いながら首振り
  addBone("Head", [
    [0.00, 0, 0, 0],
    [0.65, -8, 0, 0],
    [0.85, -10, 0, 0],
    [1.05, 6, -4 * sw, 0],
    [1.50, 7, -7 * sw, 0],
    [2.22, 7, 7 * sw, 0],
    [2.72, 2, 2 * sw, 0],
    [3.45, 0, 0, 0],
    [CYCLE, 0, 0, 0],
  ]);

  // 顎: チャージでやや開き、噴射中は最大開口＋微振動
  addBone("Jaw", [
    [0.00, 0, 0, 0],
    [0.45, 10, 0, 0],
    [0.80, 16, 0, 0],
    [0.98, 35, 0, 0],
    [1.30, 31, 0, 0],
    [1.65, 36, 0, 0],
    [2.00, 32, 0, 0],
    [2.40, 35, 0, 0],
    [2.75, 24, 0, 0],
    [3.15, 4, 0, 0],
    [CYCLE, 0, 0, 0],
  ]);

  // 翼: チャージで威嚇展開、噴射中にバランスを取る
  for (const [side, s] of [["L", 1], ["R", -1]]) {
    addBone(`WingArm_${side}`, [
      [0.00, 0, 0, 0],
      [0.60, -4, 12 * s, 9 * s],
      [0.85, -5, 15 * s, 12 * s],
      [1.15, 2, 6 * s, 5 * s],
      [2.50, 1, 8 * s, 6 * s],
      [3.35, 0, 0, 0],
      [CYCLE, 0, 0, 0],
    ]);
    addBone(`WingForearm_${side}`, [
      [0.00, 0, 0, 0],
      [0.70, -5, 4 * s, 3 * s],
      [1.20, 0, 2 * s, 1 * s],
      [2.60, -2, 3 * s, 2 * s],
      [3.40, 0, 0, 0],
      [CYCLE, 0, 0, 0],
    ]);
    addBone(`WingFingers_${side}`, [
      [0.00, 0, 0, 0],
      [0.75, -3, 3 * s, 4 * s],
      [1.25, 0, 1 * s, 1 * s],
      [2.65, -2, 2 * s, 2 * s],
      [3.45, 0, 0, 0],
      [CYCLE, 0, 0, 0],
    ]);
  }

  // 尾: 踏ん張りながら逆方向へうねる
  for (let i = 1; i <= 4; i++) {
    const a = 3.5 + i * 1.4;
    addBone(`Tail_${i}`, [
      [0.00, 0, 0, 0],
      [0.75, 0, 0, a * 0.5],
      [1.50, 0, 0, a * sw],
      [2.25, 0, 0, -a * sw],
      [3.20, 0, 0, 0],
      [CYCLE, 0, 0, 0],
    ]);
  }

  return new THREE.AnimationClip(sweepEnabled ? "BreathSweep" : "BreathStraight", CYCLE, tracks);
}

// 離散パレット（炎6段 + 煙3段）
const FIRE_PALETTE = [
  new THREE.Color(0xfff7c2), // 白熱コア
  new THREE.Color(0xffd43b), // 鮮黄
  new THREE.Color(0xff8c1a), // 明橙
  new THREE.Color(0xe8451e), // 朱赤
  new THREE.Color(0xa61f1f), // 暗赤・残り火
];
const SMOKE_PALETTE = [
  new THREE.Color(0x63556b), // 明るい紫灰煙（魔王城トーンに調和）
  new THREE.Color(0x4b4054), // 中間灰
  new THREE.Color(0x362e3d), // 煤煙
];

function fireColorForT(t) {
  if (t < 0.14) return FIRE_PALETTE[0];
  if (t < 0.30) return FIRE_PALETTE[1];
  if (t < 0.52) return FIRE_PALETTE[2];
  if (t < 0.74) return FIRE_PALETTE[3];
  return FIRE_PALETTE[4];
}

// 1体分のブレスパーティクルシステム（案A / 案B 共通物理、案Bのみ加算グロー有効）
class BreathEmitter {
  constructor(dragonRoot, { withGlow, seed }) {
    this.dragonRoot = dragonRoot;
    this.withGlow = withGlow;
    this.baseSeed = seed;
    this.rng = makeRng(seed);
    this.group = new THREE.Group();
    scene.add(this.group);

    // Headボーンに口内エミッター＆照準をアタッチ
    const head = dragonRoot.getObjectByName("Head");
    this.muzzle = new THREE.Object3D();
    this.muzzle.position.set(-0.01, -0.22, 0.28);
    head.add(this.muzzle);

    this.muzzleAim = new THREE.Object3D();
    this.muzzleAim.position.set(-0.01, -0.42, 1.06);
    head.add(this.muzzleAim);

    // 1. 炎・火の粉・チャージ粒（Unlit ボクセル InstancedMesh）
    this.MAX_FIRE = 560;
    const cubeGeo = new THREE.BoxGeometry(1, 1, 1);
    const fireMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    this.fireMesh = new THREE.InstancedMesh(cubeGeo, fireMat, this.MAX_FIRE);
    this.fireMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.fireMesh.frustumCulled = false;
    this.group.add(this.fireMesh);

    // 2. 煙（Lit ボクセル InstancedMesh：陰影ありで熱塊との対比を作る）
    this.MAX_SMOKE = 260;
    const smokeMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 1.0,
      metalness: 0.0,
    });
    this.smokeMesh = new THREE.InstancedMesh(cubeGeo, smokeMat, this.MAX_SMOKE);
    this.smokeMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.smokeMesh.frustumCulled = false;
    this.group.add(this.smokeMesh);

    // 3. 動的ライト（口元＋着弾点）
    this.mouthLight = new THREE.PointLight(0xff8e2b, 0, 5.2, 1.7);
    this.groundLight = new THREE.PointLight(0xff521b, 0, 6.0, 1.6);
    this.group.add(this.mouthLight);
    this.group.add(this.groundLight);

    // 4. 案B専用: 加算グロー（口元コア＋炎流ハロー＋地面輻射）
    this.glowGroup = new THREE.Group();
    this.glowGroup.visible = withGlow;
    this.group.add(this.glowGroup);

    this.coreSprite = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowCoreTex,
      color: 0xffe49c,
      blending: THREE.AdditiveBlending,
      transparent: true,
      opacity: 0,
      depthWrite: false,
    }));
    this.glowGroup.add(this.coreSprite);

    this.groundGlow = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowGroundTex,
      color: 0xff6d24,
      blending: THREE.AdditiveBlending,
      transparent: true,
      opacity: 0,
      depthWrite: false,
    }));
    this.glowGroup.add(this.groundGlow);

    this.MAX_HALO = 96;
    this.halos = [];
    for (let i = 0; i < this.MAX_HALO; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({
        map: glowFireTex,
        color: 0xff8a2b,
        blending: THREE.AdditiveBlending,
        transparent: true,
        opacity: 0,
        depthWrite: false,
      }));
      sp.visible = false;
      this.glowGroup.add(sp);
      this.halos.push(sp);
    }

    // プール初期化
    this.fires = Array.from({ length: this.MAX_FIRE }, () => ({
      alive: false, kind: 0, // 0=stream, 1=charge, 2=ember
      x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0,
      rx: 0, ry: 0, rz: 0, avx: 0, avy: 0, avz: 0,
      age: 0, life: 1, baseSize: 0.08, groundHit: false,
    }));
    this.smokes = Array.from({ length: this.MAX_SMOKE }, () => ({
      alive: false,
      x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0,
      rx: 0, ry: 0, rz: 0, avx: 0, avy: 0, avz: 0,
      age: 0, life: 1, baseSize: 0.12, colorIdx: 0,
    }));

    this.fireCursor = 0;
    this.smokeCursor = 0;
    this.accCharge = 0;
    this.accSpray = 0;
    this.accEmber = 0;
    this.accSmoke = 0;

    this._origin = new THREE.Vector3();
    this._aim = new THREE.Vector3();
    this._dir = new THREE.Vector3();
    this._right = new THREE.Vector3();
    this._up = new THREE.Vector3();
    this._mat = new THREE.Matrix4();
    this._pos = new THREE.Vector3();
    this._quat = new THREE.Quaternion();
    this._euler = new THREE.Euler();
    this._scale = new THREE.Vector3();
    this._impactSum = new THREE.Vector3();
  }

  reset() {
    this.rng = makeRng(this.baseSeed);
    for (const p of this.fires) p.alive = false;
    for (const s of this.smokes) s.alive = false;
    this.accCharge = 0;
    this.accSpray = 0;
    this.accEmber = 0;
    this.accSmoke = 0;
  }

  setVisible(v) {
    this.group.visible = v;
  }

  allocFire() {
    const p = this.fires[this.fireCursor];
    this.fireCursor = (this.fireCursor + 1) % this.MAX_FIRE;
    return p;
  }

  allocSmoke() {
    const s = this.smokes[this.smokeCursor];
    this.smokeCursor = (this.smokeCursor + 1) % this.MAX_SMOKE;
    return s;
  }

  spawnCharge(origin) {
    const r = this.rng;
    const p = this.allocFire();
    const theta = r() * Math.PI * 2;
    const phi = (r() - 0.5) * Math.PI * 0.85;
    const dist = 0.28 + r() * 0.42;
    p.alive = true;
    p.kind = 1;
    p.x = origin.x + Math.cos(theta) * Math.cos(phi) * dist;
    p.y = origin.y + Math.sin(phi) * dist;
    p.z = origin.z + Math.sin(theta) * Math.cos(phi) * dist;
    p.life = 0.26 + r() * 0.16;
    p.age = 0;
    p.vx = (origin.x - p.x) / p.life;
    p.vy = (origin.y - p.y) / p.life;
    p.vz = (origin.z - p.z) / p.life;
    p.baseSize = 0.032 + r() * 0.030;
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 9; p.avy = (r() - 0.5) * 9; p.avz = (r() - 0.5) * 9;
    p.groundHit = false;
  }

  spawnStream(origin, dir, right, up) {
    const r = this.rng;
    const p = this.allocFire();
    const spread = 0.22;
    const ox = (r() - 0.5) * spread;
    const oy = (r() - 0.5) * spread;
    const speed = 5.4 + r() * 2.5;
    p.alive = true;
    p.kind = 0;
    p.x = origin.x + (r() - 0.5) * 0.07;
    p.y = origin.y + (r() - 0.5) * 0.07;
    p.z = origin.z + (r() - 0.5) * 0.07;
    p.vx = (dir.x + right.x * ox + up.x * oy) * speed;
    p.vy = (dir.y + right.y * ox + up.y * oy) * speed;
    p.vz = (dir.z + right.z * ox + up.z * oy) * speed;
    p.life = 0.54 + r() * 0.36;
    p.age = 0;
    // 24 vox/tile 基準（0.042m〜0.14m の大小混在）
    p.baseSize = r() < 0.34 ? (0.12 + r() * 0.055) : (0.062 + r() * 0.050);
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 10; p.avy = (r() - 0.5) * 10; p.avz = (r() - 0.5) * 10;
    p.groundHit = false;
  }

  spawnEmber(origin, dir, right, up) {
    const r = this.rng;
    const p = this.allocFire();
    const ox = (r() - 0.5) * 0.55;
    const oy = (r() - 0.3) * 0.45;
    const speed = 4.0 + r() * 3.8;
    p.alive = true;
    p.kind = 2;
    p.x = origin.x; p.y = origin.y; p.z = origin.z;
    p.vx = (dir.x + right.x * ox + up.x * oy) * speed;
    p.vy = (dir.y + right.y * ox + up.y * oy) * speed + 0.8;
    p.vz = (dir.z + right.z * ox + up.z * oy) * speed;
    p.life = 0.55 + r() * 0.55;
    p.age = 0;
    p.baseSize = 0.028 + r() * 0.020;
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 14; p.avy = (r() - 0.5) * 14; p.avz = (r() - 0.5) * 14;
    p.groundHit = false;
  }

  spawnSmoke(x, y, z, vx, vy, vz, scale) {
    const r = this.rng;
    const s = this.allocSmoke();
    s.alive = true;
    s.x = x + (r() - 0.5) * 0.14;
    s.y = y + r() * 0.08;
    s.z = z + (r() - 0.5) * 0.14;
    s.vx = vx + (r() - 0.5) * 0.65;
    s.vy = vy + 0.85 + r() * 0.85;
    s.vz = vz + (r() - 0.5) * 0.65;
    s.life = 0.60 + r() * 0.50;
    s.age = 0;
    s.baseSize = scale * (0.68 + r() * 0.38);
    s.colorIdx = r() < 0.45 ? 0 : (r() < 0.78 ? 1 : 2);
    s.rx = r() * 6.28; s.ry = r() * 6.28; s.rz = r() * 6.28;
    s.avx = (r() - 0.5) * 3.5; s.avy = (r() - 0.5) * 3.5; s.avz = (r() - 0.5) * 3.5;
  }

  step(dt, cycleTime, opts) {
    this.dragonRoot.updateMatrixWorld(true);
    this.muzzle.getWorldPosition(this._origin);
    this.muzzleAim.getWorldPosition(this._aim);
    this._dir.copy(this._aim).sub(this._origin).normalize();
    this._right.set(0, 1, 0).cross(this._dir).normalize();
    this._up.copy(this._dir).cross(this._right).normalize();

    const inCharge = cycleTime < T_CHARGE_END;
    const inSpray = cycleTime >= T_CHARGE_END && cycleTime < T_SPRAY_END;

    // 発生
    if (inCharge) {
      const chargeFrac = cycleTime / T_CHARGE_END;
      this.accCharge += dt * (25 + 65 * chargeFrac);
      while (this.accCharge >= 1) {
        this.accCharge -= 1;
        this.spawnCharge(this._origin);
      }
    } else if (inSpray) {
      this.accSpray += dt * 310;
      while (this.accSpray >= 1) {
        this.accSpray -= 1;
        this.spawnStream(this._origin, this._dir, this._right, this._up);
      }
      this.accEmber += dt * 55;
      while (this.accEmber >= 1) {
        this.accEmber -= 1;
        this.spawnEmber(this._origin, this._dir, this._right, this._up);
      }
    } else {
      // 余韻: 口元から細い煙とわずかな火の粉
      const coolFrac = (cycleTime - T_SPRAY_END) / (CYCLE - T_SPRAY_END);
      this.accSmoke += dt * Math.max(0, 14 * (1 - coolFrac));
      while (this.accSmoke >= 1) {
        this.accSmoke -= 1;
        this.spawnSmoke(this._origin.x, this._origin.y + 0.04, this._origin.z,
          this._dir.x * 0.25, 0.25, this._dir.z * 0.25, 0.075);
      }
      this.accEmber += dt * Math.max(0, 8 * (1 - coolFrac));
      while (this.accEmber >= 1) {
        this.accEmber -= 1;
        this.spawnEmber(this._origin, this._dir, this._right, this._up);
      }
    }

    // 炎パーティクル更新
    let impactCount = 0;
    this._impactSum.set(0, 0, 0);
    let activeFireCount = 0;
    const haloCandidates = [];

    for (let i = 0; i < this.MAX_FIRE; i++) {
      const p = this.fires[i];
      if (!p.alive) {
        this._mat.makeScale(0, 0, 0);
        this.fireMesh.setMatrixAt(i, this._mat);
        continue;
      }
      p.age += dt;
      if (p.age >= p.life) {
        p.alive = false;
        this._mat.makeScale(0, 0, 0);
        this.fireMesh.setMatrixAt(i, this._mat);
        continue;
      }

      const t = p.age / p.life;
      if (p.kind === 1) {
        // チャージ粒: 口元へ向かって加速
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;
      } else if (p.kind === 0) {
        // 炎ストリーム: 空気抵抗＋上昇熱対流＋地面着弾バウンド＆延焼
        const drag = Math.exp(-1.55 * dt);
        p.vx *= drag;
        p.vz *= drag;
        p.vy = p.vy * drag + 0.95 * dt;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;

        const floorY = p.baseSize * 0.5;
        if (p.y < floorY) {
          p.y = floorY;
          if (!p.groundHit) {
            p.groundHit = true;
            // 着弾で横へ弾け飛ぶ＋黒煙を少し生む
            p.vy = 0.25 + this.rng() * 0.65;
            p.vx += (this.rng() - 0.5) * 2.2;
            p.vz += (this.rng() - 0.2) * 1.4;
            if (this.rng() < 0.16) {
              this.spawnSmoke(p.x, floorY + 0.06, p.z, p.vx * 0.22, 0.35, p.vz * 0.22, 0.11);
            }
          } else {
            p.vy = Math.abs(p.vy) * 0.2;
            p.vx *= 0.88;
            p.vz *= 0.88;
          }
        }
        if (p.groundHit) {
          this._impactSum.x += p.x;
          this._impactSum.y += p.y;
          this._impactSum.z += p.z;
          impactCount++;
        }
        // 寿命後半で外周の煙を少し発生
        if (t > 0.66 && t - dt / p.life <= 0.66 && this.rng() < 0.14) {
          this.spawnSmoke(p.x, p.y + 0.06, p.z, p.vx * 0.20, 0.45, p.vz * 0.20, 0.095);
        }
      } else {
        // 火の粉: 重力と弾み
        p.vy -= 4.2 * dt;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;
        if (p.y < 0.02) {
          p.y = 0.02;
          p.vy = Math.abs(p.vy) * 0.42;
          p.vx *= 0.72;
          p.vz *= 0.72;
        }
      }

      p.rx += p.avx * dt;
      p.ry += p.avy * dt;
      p.rz += p.avz * dt;

      let s;
      let col;
      if (p.kind === 1) {
        s = p.baseSize * (1.0 - t * 0.65);
        col = t < 0.5 ? FIRE_PALETTE[1] : FIRE_PALETTE[0];
      } else if (p.kind === 2) {
        s = p.baseSize * (1.0 - t * 0.7);
        col = t < 0.4 ? FIRE_PALETTE[0] : (t < 0.75 ? FIRE_PALETTE[2] : FIRE_PALETTE[3]);
      } else {
        // 膨張 → 縮小して消滅
        const grow = t < 0.22 ? (0.55 + (t / 0.22) * 0.65) : (1.20 * (1.0 - (t - 0.22) / 0.78));
        s = Math.max(0.001, p.baseSize * grow);
        col = fireColorForT(t);
        if (this.withGlow && t < 0.78 && (i % 3 === 0)) {
          haloCandidates.push({ x: p.x, y: p.y, z: p.z, s, t, col });
        }
      }

      this._pos.set(p.x, p.y, p.z);
      if (opts.freeRotate) {
        this._euler.set(p.rx, p.ry, p.rz);
        this._quat.setFromEuler(this._euler);
      } else {
        this._quat.identity();
      }
      this._scale.set(s, s, s);
      this._mat.compose(this._pos, this._quat, this._scale);
      this.fireMesh.setMatrixAt(i, this._mat);
      this.fireMesh.setColorAt(i, col);
      activeFireCount++;
    }
    this.fireMesh.instanceMatrix.needsUpdate = true;
    if (this.fireMesh.instanceColor) this.fireMesh.instanceColor.needsUpdate = true;

    // 煙パーティクル更新（Lit ボクセル）
    for (let i = 0; i < this.MAX_SMOKE; i++) {
      const s = this.smokes[i];
      if (!s.alive) {
        this._mat.makeScale(0, 0, 0);
        this.smokeMesh.setMatrixAt(i, this._mat);
        continue;
      }
      s.age += dt;
      if (s.age >= s.life) {
        s.alive = false;
        this._mat.makeScale(0, 0, 0);
        this.smokeMesh.setMatrixAt(i, this._mat);
        continue;
      }
      const t = s.age / s.life;
      s.vx *= Math.exp(-1.8 * dt);
      s.vz *= Math.exp(-1.8 * dt);
      s.x += s.vx * dt;
      s.y += s.vy * dt;
      s.z += s.vz * dt;
      s.rx += s.avx * dt;
      s.ry += s.avy * dt;
      s.rz += s.avz * dt;

      const sz = s.baseSize * (t < 0.3 ? (0.5 + (t / 0.3) * 0.7) : (1.2 * (1 - (t - 0.3) / 0.7)));
      this._pos.set(s.x, s.y, s.z);
      if (opts.freeRotate) {
        this._euler.set(s.rx, s.ry, s.rz);
        this._quat.setFromEuler(this._euler);
      } else {
        this._quat.identity();
      }
      this._scale.set(sz, sz, sz);
      this._mat.compose(this._pos, this._quat, this._scale);
      this.smokeMesh.setMatrixAt(i, this._mat);
      this.smokeMesh.setColorAt(i, SMOKE_PALETTE[s.colorIdx]);
    }
    this.smokeMesh.instanceMatrix.needsUpdate = true;
    if (this.smokeMesh.instanceColor) this.smokeMesh.instanceColor.needsUpdate = true;

    // 動的ライト更新（口元＆着弾点）
    const flicker = 0.88 + 0.24 * Math.sin(cycleTime * 37.0);
    let mouthPower = 0;
    if (inCharge) {
      mouthPower = 5.5 * Math.pow(cycleTime / T_CHARGE_END, 1.4) * flicker;
    } else if (inSpray) {
      mouthPower = 9.5 * flicker;
    } else {
      mouthPower = Math.max(0, 2.5 * (1 - (cycleTime - T_SPRAY_END) / 0.45));
    }
    this.mouthLight.position.copy(this._origin).addScaledVector(this._dir, 0.14);
    this.mouthLight.intensity = opts.dynamicLight ? mouthPower : 0;

    let groundPower = 0;
    if (impactCount > 0) {
      this._impactSum.multiplyScalar(1 / impactCount);
      this.groundLight.position.set(this._impactSum.x, 0.38, this._impactSum.z);
      groundPower = Math.min(11.0, impactCount * 0.14) * flicker;
    }
    this.groundLight.intensity = opts.dynamicLight ? groundPower : 0;

    // 案B 加算グロー更新
    if (this.withGlow) {
      this.glowGroup.visible = true;
      // 口元チャージ＆噴射コア光
      const coreScale = inCharge ? (0.45 + 0.75 * (cycleTime / T_CHARGE_END)) : (inSpray ? 1.35 * flicker : 0.01);
      const coreOp = inCharge ? (0.45 + 0.55 * (cycleTime / T_CHARGE_END)) : (inSpray ? 0.96 : 0.0);
      this.coreSprite.position.copy(this._origin).addScaledVector(this._dir, 0.12);
      this.coreSprite.scale.set(coreScale, coreScale, 1);
      this.coreSprite.material.opacity = coreOp;
      this.coreSprite.visible = coreOp > 0.02;

      // 着弾点の輻射グロー
      if (impactCount > 2) {
        const gs = Math.min(3.1, 1.35 + impactCount * 0.025) * flicker;
        this.groundGlow.position.set(this._impactSum.x, 0.26, this._impactSum.z);
        this.groundGlow.scale.set(gs, gs * 0.75, 1);
        this.groundGlow.material.opacity = Math.min(0.85, 0.22 + impactCount * 0.014);
        this.groundGlow.visible = true;
      } else {
        this.groundGlow.visible = false;
      }

      // 炎ストリームに沿う加算ハロー
      for (let i = 0; i < this.MAX_HALO; i++) {
        const sp = this.halos[i];
        if (i < haloCandidates.length) {
          const h = haloCandidates[i];
          const hs = h.s * 5.4;
          sp.position.set(h.x, h.y, h.z);
          sp.scale.set(hs, hs, 1);
          sp.material.color.copy(h.col);
          sp.material.opacity = 0.42 * (1.0 - h.t * 0.78);
          sp.visible = true;
        } else {
          sp.visible = false;
        }
      }
    }
  }
}

// アセット読み込み
const loader = new GLTFLoader();
const decode = b64 => Uint8Array.from(atob(b64), c => c.charCodeAt(0)).buffer;
const loadGltf = b64 => new Promise((res, rej) => loader.parse(decode(b64), "", res, rej));

const [floorA, floorB, dragonGltfA, dragonGltfB] = await Promise.all([
  loadGltf(ASSETS.floorA),
  loadGltf(ASSETS.floorB),
  loadGltf(ASSETS.dragon),
  loadGltf(ASSETS.dragon),
]);

fixVoxelMaterials(floorA.scene);
fixVoxelMaterials(floorB.scene);

// 魔王城の石床ステージ（幅 11 × 奥行 8：A/B 2体並びにも単体拡大にも対応）
const floorGroup = new THREE.Group();
const floorRng = makeRng(42);
for (let gx = -5; gx <= 5; gx++) {
  for (let gz = -3; gz <= 4; gz++) {
    const tile = (floorRng() < 0.65 ? floorA.scene : floorB.scene).clone(true);
    tile.position.set(gx, 0, gz);
    tile.rotation.y = Math.floor(floorRng() * 4) * (Math.PI / 2);
    floorGroup.add(tile);
  }
}
scene.add(floorGroup);

// 中央のさりげない仕切りライン（A|B比較モードのみ表示）
const dividerMat = new THREE.MeshBasicMaterial({ color: 0x5c688c, transparent: true, opacity: 0.45 });
const divider = new THREE.Mesh(new THREE.BoxGeometry(0.035, 0.015, 7.8), dividerMat);
divider.position.set(0, 0.008, 0.5);
scene.add(divider);

// ドラゴン2体（案A / 案B）をセットアップ
function setupDragon(gltf, withGlow) {
  const root = gltf.scene;
  fixVoxelMaterials(root);
  scene.add(root);
  const mixer = new THREE.AnimationMixer(root);
  const clipSweep = makeBreathClip(true);
  const clipStraight = makeBreathClip(false);
  const actions = {
    sweep: mixer.clipAction(clipSweep),
    straight: mixer.clipAction(clipStraight),
  };
  actions.sweep.play();
  const emitter = new BreathEmitter(root, { withGlow, seed: 202604 });
  return { root, mixer, actions, emitter };
}

const unitA = setupDragon(dragonGltfA, false);
const unitB = setupDragon(dragonGltfB, true);

// 状態と UI
const state = {
  mode: "ab",          // "ab" | "a" | "b"
  freeRotate: true,
  dynamicLight: true,
  sweep: true,
  speed: 1.0,
  paused: false,
  camPreset: "iso",
};

function applyLayout() {
  const badgeA = document.getElementById("badge-a");
  const badgeB = document.getElementById("badge-b");
  if (state.mode === "ab") {
    unitA.root.visible = true; unitA.emitter.setVisible(true);
    unitB.root.visible = true; unitB.emitter.setVisible(true);
    unitA.root.position.set(-1.95, 0, -1.15);
    unitB.root.position.set(1.95, 0, -1.15);
    divider.visible = true;
    badgeA.style.display = "block";
    badgeB.style.display = "block";
  } else if (state.mode === "a") {
    unitA.root.visible = true; unitA.emitter.setVisible(true);
    unitB.root.visible = false; unitB.emitter.setVisible(false);
    unitA.root.position.set(0, 0, -1.15);
    divider.visible = false;
    badgeA.style.display = "block";
    badgeB.style.display = "none";
  } else {
    unitA.root.visible = false; unitA.emitter.setVisible(false);
    unitB.root.visible = true; unitB.emitter.setVisible(true);
    unitB.root.position.set(0, 0, -1.15);
    divider.visible = false;
    badgeA.style.display = "none";
    badgeB.style.display = "block";
  }
  applyCamera(state.camPreset);
}

function applyCamera(preset) {
  state.camPreset = preset;
  const isPair = state.mode === "ab";
  if (preset === "iso") {
    setView(24, 33, -0.15, 0.72, 0.35, isPair ? 3.25 : 2.35, 1.0);
  } else if (preset === "mouth") {
    setView(30, 22, -0.15, 0.88, 0.05, isPair ? 2.25 : 1.35, 1.0);
  } else if (preset === "side") {
    setView(88, 16, 0, 0.75, 0.65, isPair ? 3.2 : 2.3, 1.0);
  } else if (preset === "top") {
    setView(0, 86, 0, 0.0, 0.45, isPair ? 3.9 : 2.8, 1.0);
  }
}

function setActive(ids, activeId) {
  for (const id of ids) document.getElementById(id).classList.toggle("active", id === activeId);
}

document.getElementById("mode-ab").onclick = () => { state.mode = "ab"; setActive(["mode-ab", "mode-a", "mode-b"], "mode-ab"); applyLayout(); };
document.getElementById("mode-a").onclick = () => { state.mode = "a"; setActive(["mode-ab", "mode-a", "mode-b"], "mode-a"); applyLayout(); };
document.getElementById("mode-b").onclick = () => { state.mode = "b"; setActive(["mode-ab", "mode-a", "mode-b"], "mode-b"); applyLayout(); };

document.getElementById("rot-free").onclick = () => { state.freeRotate = true; setActive(["rot-free", "rot-axis"], "rot-free"); };
document.getElementById("rot-axis").onclick = () => { state.freeRotate = false; setActive(["rot-free", "rot-axis"], "rot-axis"); };

document.getElementById("tog-light").onclick = e => {
  state.dynamicLight = !state.dynamicLight;
  e.target.classList.toggle("active", state.dynamicLight);
  e.target.textContent = state.dynamicLight ? "動的ライト ON" : "動的ライト OFF";
};
document.getElementById("tog-sweep").onclick = e => {
  state.sweep = !state.sweep;
  e.target.classList.toggle("active", state.sweep);
  e.target.textContent = state.sweep ? "薙ぎ払い" : "直進";
  for (const u of [unitA, unitB]) {
    u.actions.sweep.stop();
    u.actions.straight.stop();
    const act = state.sweep ? u.actions.sweep : u.actions.straight;
    act.reset().play();
    u.mixer.setTime(simTime % CYCLE);
  }
};

document.getElementById("spd-1").onclick = () => { state.paused = false; state.speed = 1.0; setActive(["spd-1", "spd-slow", "spd-pause"], "spd-1"); };
document.getElementById("spd-slow").onclick = () => { state.paused = false; state.speed = 0.25; setActive(["spd-1", "spd-slow", "spd-pause"], "spd-slow"); };
document.getElementById("spd-pause").onclick = () => { state.paused = true; setActive(["spd-1", "spd-slow", "spd-pause"], "spd-pause"); };

for (const [id, key] of [["cam-iso", "iso"], ["cam-mouth", "mouth"], ["cam-side", "side"], ["cam-top", "top"]]) {
  document.getElementById(id).onclick = () => {
    setActive(["cam-iso", "cam-mouth", "cam-side", "cam-top"], id);
    applyCamera(key);
  };
}

// 初期レイアウト＆ブレス最盛期（1.55s）まで事前シミュレーションして即座に炎を見せる
applyLayout();

let simTime = 0;
function advanceStep(dt) {
  const prevCycle = Math.floor(simTime / CYCLE);
  simTime += dt;
  const curCycle = Math.floor(simTime / CYCLE);
  const t = simTime % CYCLE;
  if (curCycle !== prevCycle) {
    // ループごとにシード同期をリセットし、AとBの完全一致を永続維持
    unitA.emitter.rng = makeRng(unitA.emitter.baseSeed + curCycle * 97);
    unitB.emitter.rng = makeRng(unitB.emitter.baseSeed + curCycle * 97);
  }
  unitA.mixer.setTime(t);
  unitB.mixer.setTime(t);
  unitA.emitter.step(dt, t, state);
  unitB.emitter.step(dt, t, state);
}

// 起動フレームから炎ブレス＆地面着弾がしっかり見えるように 1.65s 分ウォームアップ
for (let i = 0; i < 66; i++) {
  advanceStep(0.025);
}

const phaseText = document.getElementById("phase-text");
const phaseDot = document.getElementById("phase-dot");
function updatePhaseHud(t) {
  if (t < T_CHARGE_END) {
    phaseText.textContent = `1. チャージ中 (${t.toFixed(2)}s)`;
    phaseDot.style.background = "#fff3a6";
  } else if (t < T_SPRAY_END) {
    phaseText.textContent = `2. ブレス放射・延焼中 (${t.toFixed(2)}s)`;
    phaseDot.style.background = "#ff6a1a";
  } else {
    phaseText.textContent = `3. 余韻・残り煙 (${t.toFixed(2)}s)`;
    phaseDot.style.background = "#8b8399";
  }
}

addEventListener("resize", () => {
  renderer.setSize(stage.clientWidth, stage.clientHeight);
  updateProjection();
});

let lastNow = performance.now();
renderer.setAnimationLoop(now => {
  const rawDt = Math.min(0.05, Math.max(0.0, (now - lastNow) / 1000));
  lastNow = now;
  if (!state.paused && rawDt > 0) {
    advanceStep(rawDt * state.speed);
  }
  updatePhaseHud(simTime % CYCLE);
  controls.update();
  renderer.render(scene, camera);
});
</script>
</body>
</html>
"""


def build_breath_ab_viewer(
    dragon_glb: Path,
    floor_a_glb: Path,
    floor_b_glb: Path,
    title: str,
) -> str:
    assets = {}
    for key, path in (("dragon", dragon_glb), ("floorA", floor_a_glb), ("floorB", floor_b_glb)):
        assets[key] = base64.b64encode(path.read_bytes()).decode("ascii")
    html = TEMPLATE
    html = html.replace("__ASSETS__", json.dumps(assets))
    html = html.replace("__TITLE__", title)
    html = html.replace("__V__", THREE_VERSION)
    return html


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dragon", type=Path, default=Path("outputs/dragon_rigged96/glb/dragon_rigged96.glb"))
    parser.add_argument("--floor-a", type=Path, default=Path("outputs/srpg_demon_castle_v2/glb/demon_floor.glb"))
    parser.add_argument("--floor-b", type=Path, default=Path("outputs/srpg_demon_castle_v2/glb/demon_floor_alt.glb"))
    parser.add_argument("--out", type=Path, default=Path("outputs/dragon_breath_ab/viewer.html"))
    parser.add_argument("--title", default="Dragon Fire Breath — A/B Particle Comparison")
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    html = build_breath_ab_viewer(args.dragon, args.floor_a, args.floor_b, args.title)
    args.out.write_text(html, encoding="utf-8")
    print(f"wrote {args.out} ({args.out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
