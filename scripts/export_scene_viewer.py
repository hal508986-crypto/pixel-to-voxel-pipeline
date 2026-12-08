"""layout.json + GLB から、ブラウザでぐりぐり動かせる単体 HTML（three.js）を作る。

使い方: python scripts/export_scene_viewer.py --scene-dir outputs/srpg_harbor_town_v2 --title "Harbor Town v2"
出力   : <scene-dir>/viewer.html（GLB を base64 で埋め込み。three.js だけ CDN から読むのでネット接続が要る。layout.json の units があればキャラもアニメ付きで入る）
操作   : 左ドラッグ=回転 / 右ドラッグ=移動 / ホイール=拡大縮小 / 画面右上のボタン
座標は layout.json の placements（x,y,z メートル, yaw 度）。GLB の原点はタイル中心の底面、前面は +Z。

units[].vfx を指定すると、ボーン追従型の案Bボクセルパーティクル（自由回転ボクセル炎 Unlit + 煙 Lit + 着弾延焼 + 動的 PointLight + 加算グロー）を自動連動する。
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
  .viewer-shell {
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .toolbar {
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
  .tb-group {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px;
    padding-right: 8px;
    border-right: 1px solid var(--border, #333c57);
  }
  .tb-group:last-child { border-right: none; padding-right: 0; }
  .tb-label {
    color: var(--muted-foreground, #9aa5c4);
    font-weight: 600;
    margin-right: 2px;
    user-select: none;
  }
  .toolbar button {
    appearance: none;
    background: var(--secondary, #2a324a);
    color: var(--secondary-foreground, #e8ecf5);
    border: 1px solid var(--border, #455175);
    border-radius: 6px;
    padding: 4px 9px;
    cursor: pointer;
    font-size: 12px;
    line-height: 1.3;
  }
  .toolbar button:hover { background: #384364; }
  .toolbar button.active {
    background: var(--primary, #d96b27);
    color: var(--primary-foreground, #ffffff);
    border-color: transparent;
    font-weight: 600;
  }
  #stage {
    position: relative;
    width: 100%;
    height: __STAGE_HEIGHT__px;
    border-radius: var(--radius, 8px);
    overflow: hidden;
    background: __BG_HEX__;
    border: 1px solid var(--border, #333c57);
  }
  #stage canvas { display: block; width: 100%; height: 100%; }
  #title {
    position: absolute; top: 10px; left: 10px;
    color: #eef2ff; font-size: 13px; font-weight: 600;
    background: rgba(18, 22, 36, 0.80);
    border: 1px solid rgba(255, 255, 255, 0.14);
    padding: 5px 10px; border-radius: 6px; pointer-events: none;
  }
  #help {
    position: absolute; bottom: 8px; left: 10px; right: 10px;
    display: flex; justify-content: space-between; gap: 8px;
    pointer-events: none; font-size: 11px; color: #c2cbe2;
  }
  .pill {
    background: rgba(18, 22, 36, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.12);
    padding: 4px 8px; border-radius: 6px;
  }
  #minimap-wrap {
    position: absolute; top: 10px; right: 10px;
    display: none; flex-direction: column; align-items: center; gap: 4px;
    background: rgba(16, 20, 32, 0.84);
    border: 1px solid rgba(255, 255, 255, 0.16);
    padding: 6px; border-radius: 8px;
    user-select: none;
  }
  #minimap {
    display: block; width: 120px; height: 120px;
    border-radius: 4px; cursor: pointer;
    image-rendering: pixelated;
    border: 1px solid rgba(255, 255, 255, 0.14);
  }
  #coord-readout {
    font-size: 10px; font-family: var(--font-mono, monospace);
    color: #dfe6ff; letter-spacing: 0.02em;
  }
</style>
</head>
<body>
<div class="viewer-shell">
  <div class="toolbar">
    <div class="tb-group" id="clips-group" style="display:none;">
      <span class="tb-label">クリップ</span>
      <span id="clips" style="display:inline-flex;flex-wrap:wrap;gap:4px;"></span>
    </div>
    <div class="tb-group" id="vfx-group" style="display:none;">
      <span class="tb-label">VFX</span>
      <button id="vfx-toggle" class="active">VFX ON</button>
      <button id="vfx-fire" class="active">炎</button>
      <button id="vfx-ice">氷</button>
      <button id="vfx-poison">毒</button>
      <button id="vfx-dark">闇</button>
    </div>
    <div class="tb-group" id="spell-group" style="display:none;">
      <span class="tb-label">魔術</span>
      <button id="spell-fireball" class="active">火球</button>
      <button id="spell-ice_lance">氷槍</button>
      <button id="spell-lightning">雷撃</button>
      <button id="spell-wind_blade">風刃</button>
    </div>
    <div class="tb-group" id="holy-group" style="display:none;">
      <span class="tb-label">神聖魔法</span>
      <button id="holy-heal" class="active">ヒール</button>
      <button id="holy-blessing">聖なる加護</button>
      <button id="holy-holy_light">聖光</button>
    </div>
    <div class="tb-group" id="oni-group" style="display:none;">
      <span class="tb-label">鬼技</span>
      <button id="oni-benitsuki_slash" class="active">紅月斬</button>
      <button id="oni-oni_burst">鬼焔衝</button>
    </div>
    <div class="tb-group" id="hero-group" style="display:none;">
      <span class="tb-label">剣技</span>
      <button id="hero-blade_cleave" class="active">蒼銀一閃</button>
      <button id="hero-azure_cross">蒼十字閃</button>
    </div>
    <div class="tb-group" id="play-group" style="display:none;">
      <span class="tb-label">操作</span>
      <button id="play-follow" class="active">追従カメラ</button>
      <button id="play-overview">全体俯瞰</button>
      <button id="play-dash">疾走斬 [J]</button>
      <button id="play-slash">紅月斬 [K]</button>
      <button id="play-burst">鬼焔衝 [L]</button>
    </div>
    <div class="tb-group" id="fx-group" style="display:none;">
      <span class="tb-label">被写界深度</span>
      <button id="dof-off">OFF</button>
      <button id="dof-low">弱</button>
      <button id="dof-mid" class="active">中</button>
      <button id="dof-high">強</button>
      <button id="fx-haze" class="active">空気遠近</button>
      <button id="fx-shadow" class="active">影</button>
    </div>
    <div class="tb-group">
      <span class="tb-label">カメラ</span>
      <button id="rotL">⟲ 45°</button>
      <button id="rotR">⟳ 45°</button>
      <button id="auto">自動回転</button>
      <button id="top">真上</button>
      <button id="reset">リセット</button>
    </div>
  </div>
  <div id="stage">
    <div id="title">__TITLE__</div>
    <div id="minimap-wrap">
      <canvas id="minimap" width="120" height="120" title="クリックで目的地へ自動移動"></canvas>
      <div id="coord-readout">X:14 Z:14 H:0.0m</div>
    </div>
    <div id="help">
      <span class="pill" id="status-pill">左ドラッグ: 回転 / 右ドラッグ: 移動 / ホイール: ズーム</span>
      <span class="pill" id="vfx-pill" style="display:none;">案B: 自由回転ボクセル + 動的ライト + 加算グロー</span>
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
const PLACEMENTS = __PLACEMENTS__;
const MAP = __MAP__;
const UNITS = __UNITS__;
const VIEW = __VIEW__;
const PLAYABLE = __PLAYABLE__;

const stage = document.getElementById("stage");
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(stage.clientWidth, stage.clientHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
const enableFx = Boolean(PLAYABLE || VIEW.fx);
if (enableFx) {
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
}
stage.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(VIEW.bg);
scene.add(new THREE.HemisphereLight(VIEW.hemiSky, VIEW.hemiGround, VIEW.hemiIntensity));
const sun = new THREE.DirectionalLight(0xfff6ea, VIEW.sunIntensity);
sun.position.set(-10, 22, 14);
scene.add(sun);
scene.add(sun.target);
if (enableFx) {
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.camera.left = -18; sun.shadow.camera.right = 18;
  sun.shadow.camera.top = 18; sun.shadow.camera.bottom = -18;
  sun.shadow.camera.near = 1; sun.shadow.camera.far = 75;
  sun.shadow.bias = -0.0006;
  sun.shadow.normalBias = 0.032;
}
if (VIEW.rimIntensity > 0) {
  const rim = new THREE.DirectionalLight(0x7c8cc4, VIEW.rimIntensity);
  rim.position.set(7, 5, -9);
  scene.add(rim);
}

const target = new THREE.Vector3(VIEW.tx, VIEW.ty, VIEW.tz);
let frustum = VIEW.frustum;
const aspect = stage.clientWidth / Math.max(1, stage.clientHeight);
const camera = new THREE.OrthographicCamera(-frustum * aspect, frustum * aspect, frustum, -frustum, -200, 200);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.maxPolarAngle = Math.PI / 2.05;
controls.minZoom = 0.4; controls.maxZoom = 8;

function setView(yawDeg, pitchDeg, zoom = VIEW.zoom) {
  const yaw = THREE.MathUtils.degToRad(yawDeg), pitch = THREE.MathUtils.degToRad(pitchDeg);
  const d = 40;
  camera.position.set(
    target.x + d * Math.cos(pitch) * Math.sin(yaw),
    target.y + d * Math.sin(pitch),
    target.z + d * Math.cos(pitch) * Math.cos(yaw));
  controls.target.copy(target);
  camera.zoom = zoom; camera.updateProjectionMatrix(); controls.update();
}
setView(VIEW.yaw, VIEW.pitch, VIEW.zoom);

function fix(obj) {
  obj.traverse(o => {
    if (!o.isMesh) return;
    o.frustumCulled = false;
    if (enableFx) { o.castShadow = true; o.receiveShadow = true; }
    const m = o.material;
    m.roughness = 1; m.metalness = 0;
    if (m.map) { m.map.magFilter = THREE.NearestFilter; m.map.minFilter = THREE.NearestFilter; m.map.generateMipmaps = false; m.map.needsUpdate = true; }
  });
}

// 案Bボクセルパーティクル用プリセット（炎・氷・毒・闇で他モンスターへも流用可能）
const VFX_PRESETS = {
  fire: {
    fire: [0xfff7c2, 0xffd43b, 0xff8c1a, 0xe8451e, 0xa61f1f],
    smoke: [0x63556b, 0x4b4054, 0x362e3d],
    mouthLight: 0xff8e2b,
    groundLight: 0xff521b,
    coreColor: 0xffe49c,
    groundGlowColor: 0xff6d24,
  },
  ice: {
    fire: [0xf2ffff, 0xa8f0ff, 0x4fd2ff, 0x2688eb, 0x1a489e],
    smoke: [0xb9d7ea, 0x89aec9, 0x5c7c99],
    mouthLight: 0x70e4ff,
    groundLight: 0x389bff,
    coreColor: 0xd8fbff,
    groundGlowColor: 0x4fc8ff,
  },
  poison: {
    fire: [0xeaffb0, 0xa6f249, 0x52cc3d, 0x2a8f3a, 0x4b246b],
    smoke: [0x4c2d5e, 0x362245, 0x24172e],
    mouthLight: 0x8aff47,
    groundLight: 0x52c738,
    coreColor: 0xd4ff85,
    groundGlowColor: 0x62d93b,
  },
  dark: {
    fire: [0xf5d6ff, 0xd175ff, 0x9938e6, 0x5d1ca6, 0x2a0f4d],
    smoke: [0x2f213b, 0x1e1629, 0x120d1a],
    mouthLight: 0xc261ff,
    groundLight: 0x8a2be2,
    coreColor: 0xebbdff,
    groundGlowColor: 0xa445f5,
  },
};

function makeRng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6D2B79F5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function makeGlowTex(a, b, c) {
  const cv = document.createElement("canvas");
  cv.width = 128; cv.height = 128;
  const ctx = cv.getContext("2d");
  const g = ctx.createRadialGradient(64, 64, 2, 64, 64, 62);
  g.addColorStop(0.0, a); g.addColorStop(0.28, b); g.addColorStop(0.65, c); g.addColorStop(1.0, "rgba(0,0,0,0)");
  ctx.fillStyle = g; ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}
const glowFireTex = makeGlowTex("rgba(255,255,255,0.95)", "rgba(255,255,255,0.58)", "rgba(255,255,255,0.16)");
const glowCoreTex = makeGlowTex("rgba(255,255,255,1.0)", "rgba(255,255,255,0.86)", "rgba(255,255,255,0.26)");
const glowGroundTex = makeGlowTex("rgba(255,255,255,0.85)", "rgba(255,255,255,0.45)", "rgba(255,255,255,0.0)");

class BreathVfxB {
  constructor(unitRoot, cfg) {
    this.unitRoot = unitRoot;
    this.cfg = cfg;
    this.enabled = true;
    this.rng = makeRng(cfg.seed || 202604);
    this.floorY = cfg.floor_y ?? 0.0;
    this.chargeEnd = cfg.charge_end ?? 0.85;
    this.sprayEnd = cfg.spray_end ?? 2.75;
    this.clipName = cfg.clip || "Breath";
    this.presetName = cfg.preset || "fire";

    const host = unitRoot.getObjectByName(cfg.bone || "Head") || unitRoot;
    this.muzzle = new THREE.Object3D();
    this.muzzle.position.fromArray(cfg.origin || [-0.01, -0.22, 0.28]);
    host.add(this.muzzle);

    this.muzzleAim = new THREE.Object3D();
    this.muzzleAim.position.fromArray(cfg.aim || [-0.01, -0.44, 1.06]);
    host.add(this.muzzleAim);

    this.group = new THREE.Group();
    scene.add(this.group);

    const cubeGeo = new THREE.BoxGeometry(1, 1, 1);
    this.MAX_FIRE = 680;
    this.fireMesh = new THREE.InstancedMesh(cubeGeo, new THREE.MeshBasicMaterial({ color: 0xffffff }), this.MAX_FIRE);
    this.fireMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.fireMesh.frustumCulled = false;
    this.group.add(this.fireMesh);

    this.MAX_SMOKE = 260;
    this.smokeMesh = new THREE.InstancedMesh(cubeGeo, new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 1, metalness: 0 }), this.MAX_SMOKE);
    this.smokeMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.smokeMesh.frustumCulled = false;
    this.group.add(this.smokeMesh);

    this.mouthLight = new THREE.PointLight(0xff8e2b, 0, 5.8, 1.6);
    this.groundLight = new THREE.PointLight(0xff521b, 0, 6.8, 1.5);
    this.group.add(this.mouthLight, this.groundLight);

    this.coreSprite = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowCoreTex, color: 0xffe49c, blending: THREE.AdditiveBlending, transparent: true, opacity: 0, depthWrite: false,
    }));
    this.groundGlow = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowGroundTex, color: 0xff6d24, blending: THREE.AdditiveBlending, transparent: true, opacity: 0, depthWrite: false,
    }));
    this.group.add(this.coreSprite, this.groundGlow);

    this.MAX_HALO = 96;
    this.halos = [];
    for (let i = 0; i < this.MAX_HALO; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({
        map: glowFireTex, color: 0xff8a2b, blending: THREE.AdditiveBlending, transparent: true, opacity: 0, depthWrite: false,
      }));
      sp.visible = false;
      this.group.add(sp);
      this.halos.push(sp);
    }

    // kind: 0=stream, 1=charge, 2=ember, 3=ground-linger(延焼残り火)
    this.fires = Array.from({ length: this.MAX_FIRE }, () => ({
      alive: false, kind: 0,
      x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0,
      rx: 0, ry: 0, rz: 0, avx: 0, avy: 0, avz: 0,
      age: 0, life: 1, baseSize: 0.08, groundHit: false,
    }));
    this.smokes = Array.from({ length: this.MAX_SMOKE }, () => ({
      alive: false,
      x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0,
      rx: 0, ry: 0, rz: 0, avx: 0, avy: 0, avz: 0,
      age: 0, life: 1, baseSize: 0.10, colorIdx: 0,
    }));
    this.fireCur = 0; this.smokeCur = 0;
    this.accCharge = 0; this.accSpray = 0; this.accEmber = 0; this.accSmoke = 0;
    this.setPreset(this.presetName);

    this._o = new THREE.Vector3(); this._a = new THREE.Vector3();
    this._dir = new THREE.Vector3(); this._r = new THREE.Vector3(); this._u = new THREE.Vector3();
    this._mat = new THREE.Matrix4(); this._pos = new THREE.Vector3();
    this._quat = new THREE.Quaternion(); this._eul = new THREE.Euler();
    this._sc = new THREE.Vector3(); this._imp = new THREE.Vector3();
  }

  setPreset(name) {
    const p = VFX_PRESETS[name] || VFX_PRESETS.fire;
    this.presetName = name;
    this.fireCols = p.fire.map(c => new THREE.Color(c));
    this.smokeCols = p.smoke.map(c => new THREE.Color(c));
    this.mouthLight.color.setHex(p.mouthLight);
    this.groundLight.color.setHex(p.groundLight);
    this.coreSprite.material.color.setHex(p.coreColor);
    this.groundGlow.material.color.setHex(p.groundGlowColor);
  }

  fireCol(t) {
    if (t < 0.14) return this.fireCols[0];
    if (t < 0.30) return this.fireCols[1];
    if (t < 0.52) return this.fireCols[2];
    if (t < 0.74) return this.fireCols[3];
    return this.fireCols[4];
  }

  allocFire() { const p = this.fires[this.fireCur]; this.fireCur = (this.fireCur + 1) % this.MAX_FIRE; return p; }
  allocSmoke() { const s = this.smokes[this.smokeCur]; this.smokeCur = (this.smokeCur + 1) % this.MAX_SMOKE; return s; }

  spawnCharge(o) {
    const r = this.rng, p = this.allocFire();
    const th = r() * Math.PI * 2, ph = (r() - 0.5) * Math.PI * 0.85, dist = 0.28 + r() * 0.48;
    p.alive = true; p.kind = 1;
    p.x = o.x + Math.cos(th) * Math.cos(ph) * dist;
    p.y = o.y + Math.sin(ph) * dist;
    p.z = o.z + Math.sin(th) * Math.cos(ph) * dist;
    p.life = 0.24 + r() * 0.16; p.age = 0;
    p.vx = (o.x - p.x) / p.life; p.vy = (o.y - p.y) / p.life; p.vz = (o.z - p.z) / p.life;
    p.baseSize = 0.035 + r() * 0.032;
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 10; p.avy = (r() - 0.5) * 10; p.avz = (r() - 0.5) * 10;
    p.groundHit = false;
  }

  spawnStream(o, d, ri, up) {
    const r = this.rng, p = this.allocFire();
    const ox = (r() - 0.5) * 0.23, oy = (r() - 0.5) * 0.23, sp = 5.4 + r() * 2.6;
    p.alive = true; p.kind = 0;
    p.x = o.x + (r() - 0.5) * 0.07; p.y = o.y + (r() - 0.5) * 0.07; p.z = o.z + (r() - 0.5) * 0.07;
    p.vx = (d.x + ri.x * ox + up.x * oy) * sp;
    p.vy = (d.y + ri.y * ox + up.y * oy) * sp;
    p.vz = (d.z + ri.z * ox + up.z * oy) * sp;
    p.life = 0.54 + r() * 0.36; p.age = 0;
    p.baseSize = r() < 0.34 ? (0.12 + r() * 0.055) : (0.062 + r() * 0.050);
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 11; p.avy = (r() - 0.5) * 11; p.avz = (r() - 0.5) * 11;
    p.groundHit = false;
  }

  spawnEmber(o, d, ri, up) {
    const r = this.rng, p = this.allocFire();
    const ox = (r() - 0.5) * 0.6, oy = (r() - 0.3) * 0.48, sp = 4.2 + r() * 3.8;
    p.alive = true; p.kind = 2;
    p.x = o.x; p.y = o.y; p.z = o.z;
    p.vx = (d.x + ri.x * ox + up.x * oy) * sp;
    p.vy = (d.y + ri.y * ox + up.y * oy) * sp + 0.85;
    p.vz = (d.z + ri.z * ox + up.z * oy) * sp;
    p.life = 0.55 + r() * 0.55; p.age = 0;
    p.baseSize = 0.028 + r() * 0.022;
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 14; p.avy = (r() - 0.5) * 14; p.avz = (r() - 0.5) * 14;
    p.groundHit = false;
  }

  spawnLinger(x, z) {
    const r = this.rng, p = this.allocFire();
    p.alive = true; p.kind = 3;
    p.x = x + (r() - 0.5) * 0.16; p.y = this.floorY + 0.03; p.z = z + (r() - 0.5) * 0.16;
    p.vx = (r() - 0.5) * 0.15; p.vy = 0.08 + r() * 0.16; p.vz = (r() - 0.5) * 0.15;
    p.life = 0.70 + r() * 0.65; p.age = 0;
    p.baseSize = 0.065 + r() * 0.055;
    p.rx = r() * 6.28; p.ry = r() * 6.28; p.rz = r() * 6.28;
    p.avx = (r() - 0.5) * 6; p.avy = (r() - 0.5) * 6; p.avz = (r() - 0.5) * 6;
    p.groundHit = true;
  }

  spawnSmoke(x, y, z, vx, vy, vz, sc) {
    const r = this.rng, s = this.allocSmoke();
    s.alive = true;
    s.x = x + (r() - 0.5) * 0.14; s.y = y + r() * 0.08; s.z = z + (r() - 0.5) * 0.14;
    s.vx = vx + (r() - 0.5) * 0.65; s.vy = vy + 0.85 + r() * 0.85; s.vz = vz + (r() - 0.5) * 0.65;
    s.life = 0.60 + r() * 0.52; s.age = 0;
    s.baseSize = sc * (0.68 + r() * 0.38);
    s.colorIdx = r() < 0.45 ? 0 : (r() < 0.78 ? 1 : 2);
    s.rx = r() * 6.28; s.ry = r() * 6.28; s.rz = r() * 6.28;
    s.avx = (r() - 0.5) * 3.5; s.avy = (r() - 0.5) * 3.5; s.avz = (r() - 0.5) * 3.5;
  }

  step(dt, activeClip, clipTime, clipDur) {
    this.unitRoot.updateMatrixWorld(true);
    this.muzzle.getWorldPosition(this._o);
    this.muzzleAim.getWorldPosition(this._a);
    this._dir.copy(this._a).sub(this._o).normalize();
    this._r.set(0, 1, 0).cross(this._dir).normalize();
    this._u.copy(this._dir).cross(this._r).normalize();

    const isBreath = this.enabled && activeClip === this.clipName;
    const isRoar = this.enabled && activeClip === "Roar";
    const inCharge = isBreath && clipTime < this.chargeEnd;
    const inSpray = isBreath && clipTime >= this.chargeEnd && clipTime < this.sprayEnd;

    if (inCharge) {
      const f = clipTime / Math.max(0.01, this.chargeEnd);
      this.accCharge += dt * (32 + 78 * f);
      while (this.accCharge >= 1) { this.accCharge -= 1; this.spawnCharge(this._o); }
    } else if (inSpray) {
      this.accSpray += dt * 320;
      while (this.accSpray >= 1) { this.accSpray -= 1; this.spawnStream(this._o, this._dir, this._r, this._u); }
      this.accEmber += dt * 62;
      while (this.accEmber >= 1) { this.accEmber -= 1; this.spawnEmber(this._o, this._dir, this._r, this._u); }
    } else if (isBreath) {
      const cool = (clipTime - this.sprayEnd) / Math.max(0.01, clipDur - this.sprayEnd);
      this.accSmoke += dt * Math.max(0, 15 * (1 - cool));
      while (this.accSmoke >= 1) {
        this.accSmoke -= 1;
        this.spawnSmoke(this._o.x, this._o.y + 0.04, this._o.z, this._dir.x * 0.25, 0.28, this._dir.z * 0.25, 0.075);
      }
      this.accEmber += dt * Math.max(0, 10 * (1 - cool));
      while (this.accEmber >= 1) { this.accEmber -= 1; this.spawnEmber(this._o, this._dir, this._r, this._u); }
    }

    let impactCount = 0;
    this._imp.set(0, 0, 0);
    const halos = [];

    for (let i = 0; i < this.MAX_FIRE; i++) {
      const p = this.fires[i];
      if (!p.alive) { this._mat.makeScale(0, 0, 0); this.fireMesh.setMatrixAt(i, this._mat); continue; }
      p.age += dt;
      if (p.age >= p.life) { p.alive = false; this._mat.makeScale(0, 0, 0); this.fireMesh.setMatrixAt(i, this._mat); continue; }
      const t = p.age / p.life;

      if (p.kind === 1) {
        p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
      } else if (p.kind === 0) {
        const drag = Math.exp(-1.55 * dt);
        p.vx *= drag; p.vz *= drag; p.vy = p.vy * drag + 0.95 * dt;
        p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
        const fy = this.floorY + p.baseSize * 0.5;
        if (p.y < fy) {
          p.y = fy;
          if (!p.groundHit) {
            p.groundHit = true;
            p.vy = 0.25 + this.rng() * 0.65;
            p.vx += (this.rng() - 0.5) * 2.3;
            p.vz += (this.rng() - 0.2) * 1.4;
            if (this.rng() < 0.16) this.spawnSmoke(p.x, fy + 0.06, p.z, p.vx * 0.22, 0.35, p.vz * 0.22, 0.11);
            if (this.rng() < 0.20) this.spawnLinger(p.x, p.z);
          } else {
            p.vy = Math.abs(p.vy) * 0.2; p.vx *= 0.88; p.vz *= 0.88;
          }
        }
        if (p.groundHit) { this._imp.x += p.x; this._imp.y += p.y; this._imp.z += p.z; impactCount++; }
        if (t > 0.66 && t - dt / p.life <= 0.66 && this.rng() < 0.14) {
          this.spawnSmoke(p.x, p.y + 0.06, p.z, p.vx * 0.2, 0.45, p.vz * 0.2, 0.095);
        }
      } else if (p.kind === 2) {
        p.vy -= 4.2 * dt;
        p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
        if (p.y < this.floorY + 0.02) { p.y = this.floorY + 0.02; p.vy = Math.abs(p.vy) * 0.42; p.vx *= 0.72; p.vz *= 0.72; }
      } else {
        // kind === 3: 地面延焼の残り火（チカチカ揺れながら少しだけ昇って消える）
        p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
        p.vx *= 0.94; p.vz *= 0.94;
        if (t > 0.5 && t - dt / p.life <= 0.5 && this.rng() < 0.35) {
          this.spawnSmoke(p.x, p.y + 0.04, p.z, 0, 0.35, 0, 0.08);
        }
        this._imp.x += p.x; this._imp.y += p.y; this._imp.z += p.z; impactCount++;
      }

      p.rx += p.avx * dt; p.ry += p.avy * dt; p.rz += p.avz * dt;

      let s, col;
      if (p.kind === 1) {
        s = p.baseSize * (1 - t * 0.62);
        col = t < 0.45 ? this.fireCols[1] : this.fireCols[0];
      } else if (p.kind === 2) {
        s = p.baseSize * (1 - t * 0.7);
        col = t < 0.4 ? this.fireCols[0] : (t < 0.75 ? this.fireCols[2] : this.fireCols[3]);
      } else if (p.kind === 3) {
        s = Math.max(0.001, p.baseSize * (1 - t * 0.85) * (0.85 + 0.25 * Math.sin(p.age * 28)));
        col = t < 0.35 ? this.fireCols[2] : (t < 0.7 ? this.fireCols[3] : this.fireCols[4]);
        if (t < 0.65 && (i % 4 === 0)) halos.push({ x: p.x, y: p.y, z: p.z, s: s * 1.1, t: t + 0.2, col });
      } else {
        const grow = t < 0.22 ? (0.55 + (t / 0.22) * 0.65) : (1.2 * (1 - (t - 0.22) / 0.78));
        s = Math.max(0.001, p.baseSize * grow);
        col = this.fireCol(t);
        if (t < 0.78 && (i % 3 === 0)) halos.push({ x: p.x, y: p.y, z: p.z, s, t, col });
      }

      this._pos.set(p.x, p.y, p.z);
      this._eul.set(p.rx, p.ry, p.rz);
      this._quat.setFromEuler(this._eul);
      this._sc.set(s, s, s);
      this._mat.compose(this._pos, this._quat, this._sc);
      this.fireMesh.setMatrixAt(i, this._mat);
      this.fireMesh.setColorAt(i, col);
    }
    this.fireMesh.instanceMatrix.needsUpdate = true;
    if (this.fireMesh.instanceColor) this.fireMesh.instanceColor.needsUpdate = true;

    for (let i = 0; i < this.MAX_SMOKE; i++) {
      const s = this.smokes[i];
      if (!s.alive) { this._mat.makeScale(0, 0, 0); this.smokeMesh.setMatrixAt(i, this._mat); continue; }
      s.age += dt;
      if (s.age >= s.life) { s.alive = false; this._mat.makeScale(0, 0, 0); this.smokeMesh.setMatrixAt(i, this._mat); continue; }
      const t = s.age / s.life;
      s.vx *= Math.exp(-1.8 * dt); s.vz *= Math.exp(-1.8 * dt);
      s.x += s.vx * dt; s.y += s.vy * dt; s.z += s.vz * dt;
      s.rx += s.avx * dt; s.ry += s.avy * dt; s.rz += s.avz * dt;
      const sz = s.baseSize * (t < 0.3 ? (0.5 + (t / 0.3) * 0.7) : (1.2 * (1 - (t - 0.3) / 0.7)));
      this._pos.set(s.x, s.y, s.z);
      this._eul.set(s.rx, s.ry, s.rz);
      this._quat.setFromEuler(this._eul);
      this._sc.set(sz, sz, sz);
      this._mat.compose(this._pos, this._quat, this._sc);
      this.smokeMesh.setMatrixAt(i, this._mat);
      this.smokeMesh.setColorAt(i, this.smokeCols[s.colorIdx]);
    }
    this.smokeMesh.instanceMatrix.needsUpdate = true;
    if (this.smokeMesh.instanceColor) this.smokeMesh.instanceColor.needsUpdate = true;

    const flicker = 0.88 + 0.24 * Math.sin(clipTime * 37.0);
    let mouthPow = 0;
    if (inCharge) mouthPow = 6.2 * Math.pow(clipTime / Math.max(0.01, this.chargeEnd), 1.3) * flicker;
    else if (inSpray) mouthPow = 10.5 * flicker;
    else if (isBreath) mouthPow = Math.max(0, 2.8 * (1 - (clipTime - this.sprayEnd) / 0.45));
    else if (isRoar) mouthPow = 3.5 * Math.sin(Math.min(1, clipTime / Math.max(0.01, clipDur)) * Math.PI);
    this.mouthLight.position.copy(this._o).addScaledVector(this._dir, 0.14);
    this.mouthLight.intensity = this.enabled ? mouthPow : 0;

    if (impactCount > 0 && this.enabled) {
      this._imp.multiplyScalar(1 / impactCount);
      this.groundLight.position.set(this._imp.x, this.floorY + 0.42, this._imp.z);
      this.groundLight.intensity = Math.min(12.0, impactCount * 0.14) * flicker;
    } else {
      this.groundLight.intensity = 0;
    }

    const coreSc = inCharge ? (0.48 + 0.78 * (clipTime / Math.max(0.01, this.chargeEnd))) : (inSpray ? 1.38 * flicker : (isRoar ? 0.55 : 0.01));
    const coreOp = inCharge ? (0.48 + 0.52 * (clipTime / Math.max(0.01, this.chargeEnd))) : (inSpray ? 0.96 : (isRoar ? 0.38 : 0.0));
    this.coreSprite.position.copy(this._o).addScaledVector(this._dir, 0.12);
    this.coreSprite.scale.set(coreSc, coreSc, 1);
    this.coreSprite.material.opacity = this.enabled ? coreOp : 0;
    this.coreSprite.visible = this.enabled && coreOp > 0.02;

    if (impactCount > 2 && this.enabled) {
      const gs = Math.min(3.3, 1.4 + impactCount * 0.024) * flicker;
      this.groundGlow.position.set(this._imp.x, this.floorY + 0.26, this._imp.z);
      this.groundGlow.scale.set(gs, gs * 0.76, 1);
      this.groundGlow.material.opacity = Math.min(0.86, 0.22 + impactCount * 0.013);
      this.groundGlow.visible = true;
    } else {
      this.groundGlow.visible = false;
    }

    for (let i = 0; i < this.MAX_HALO; i++) {
      const sp = this.halos[i];
      if (this.enabled && i < halos.length) {
        const h = halos[i], hs = h.s * 5.2;
        sp.position.set(h.x, h.y, h.z);
        sp.scale.set(hs, hs, 1);
        sp.material.color.copy(h.col);
        sp.material.opacity = 0.40 * (1 - Math.min(1, h.t) * 0.78);
        sp.visible = true;
      } else {
        sp.visible = false;
      }
    }
  }
}

class MagicSpellVfx {
  constructor(unitRoot, cfg) {
    this.unitRoot = unitRoot;
    this.cfg = cfg;
    this.enabled = true;
    this.rng = makeRng(cfg.seed || 202699);
    this.floorY = cfg.floor_y ?? 0.0;
    this.chargeEnd = cfg.charge_end ?? 0.85;
    this.sprayEnd = cfg.spray_end ?? 2.45;
    this.targetDist = cfg.target_dist ?? 2.8;
    this.clipName = cfg.clip || "MagicBlast";
    this.spellName = cfg.preset || "fireball";
    this.lockSpell = Boolean(cfg.lock_preset);

    this.MAX_UNLIT = 340;
    this.MAX_LIT = 96;
    this.unlitGeo = new THREE.BoxGeometry(1, 1, 1);
    this.unlitMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    this.unlitMesh = new THREE.InstancedMesh(this.unlitGeo, this.unlitMat, this.MAX_UNLIT);
    this.unlitMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.unlitMesh.frustumCulled = false;
    scene.add(this.unlitMesh);

    this.litGeo = new THREE.BoxGeometry(1, 1, 1);
    this.litMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.92, metalness: 0.0 });
    this.litMesh = new THREE.InstancedMesh(this.litGeo, this.litMat, this.MAX_LIT);
    this.litMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.litMesh.frustumCulled = false;
    scene.add(this.litMesh);

    this.castLight = new THREE.PointLight(0xff8822, 0, 4.5, 1.5);
    this.impactLight = new THREE.PointLight(0xff5511, 0, 6.5, 1.3);
    scene.add(this.castLight, this.impactLight);

    this.castGlow = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowCoreTex, color: 0xffdd77, transparent: true, opacity: 0,
      blending: THREE.AdditiveBlending, depthWrite: false,
    }));
    this.impactGlow = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowGroundTex, color: 0xff7722, transparent: true, opacity: 0,
      blending: THREE.AdditiveBlending, depthWrite: false,
    }));
    scene.add(this.castGlow, this.impactGlow);

    this.particles = [];
    this.prevTime = -1;
    this.firedImpact = false;
    this.firedShatter = false;
    this.bladeWave = 0;
    this.boltSeed = 0;
    this._dummy = new THREE.Object3D();
    this._col = new THREE.Color();
    this._fwd = new THREE.Vector3();
    this._right = new THREE.Vector3();
    this._castPos = new THREE.Vector3();
    this._tgtPos = new THREE.Vector3();
    this.setSpell(this.spellName);
  }

  setSpell(name) {
    if (this.lockSpell) return;
    this.spellName = name;
    this.reset();
  }

  setPreset(name) {
    const map = { fire: "fireball", ice: "ice_lance", poison: "wind_blade", dark: "lightning" };
    if (map[name]) this.setSpell(map[name]);
  }

  reset() {
    this.particles = [];
    this.firedImpact = false;
    this.firedShatter = false;
    this.bladeWave = 0;
    this.rng = makeRng((this.cfg.seed || 202699) + this.spellName.length * 97);
  }

  _spawn(lit, x, y, z, vx, vy, vz, s0, s1, life, colors, grav = 0, spin = 6) {
    this.particles.push({
      lit, x, y, z, vx, vy, vz, s0, s1, life, age: 0, colors, grav,
      rx: this.rng() * 6.28, ry: this.rng() * 6.28, rz: this.rng() * 6.28,
      vrx: (this.rng() - 0.5) * spin, vry: (this.rng() - 0.5) * spin, vrz: (this.rng() - 0.5) * spin,
    });
  }

  step(dt, clipName, clipTime) {
    const active = this.enabled && clipName === this.clipName;
    if (!active || clipTime < this.prevTime - 0.15) this.reset();
    this.prevTime = clipTime;

    this.unitRoot.updateMatrixWorld(true);
    this._fwd.set(0, 0, 1).applyQuaternion(this.unitRoot.quaternion).normalize();
    this._right.set(1, 0, 0).applyQuaternion(this.unitRoot.quaternion).normalize();
    this._castPos.copy(this.unitRoot.position).addScaledVector(this._fwd, 0.72);
    this._castPos.y += 1.02;
    this._tgtPos.copy(this.unitRoot.position).addScaledVector(this._fwd, this.targetDist);
    this._tgtPos.y = this.floorY;

    const uList = [];
    const lList = [];
    const pushCube = (lit, x, y, z, sx, sy, sz, rx, ry, rz, hex) => {
      (lit ? lList : uList).push({ x, y, z, sx, sy, sz, rx, ry, rz, hex });
    };

    let cPow = 0, iPow = 0, cCol = 0xff8822, iCol = 0xff5511;
    let cGlowOp = 0, cGlowSc = 0.8, iGlowOp = 0, iGlowSc = 1.6;
    const cGlowPos = this._castPos.clone();
    const iGlowPos = this._tgtPos.clone().add(new THREE.Vector3(0, 0.25, 0));

    if (active) {
      const t = clipTime;
      const ce = this.chargeEnd;
      const se = this.sprayEnd;
      const sp = this.spellName;

      if (sp === "fireball") {
        // 火球: 詠唱で火球形成 → 前方へ飛翔 → 着弾爆発
        const fireCols = [0xfff8c4, 0xffd23f, 0xff8218, 0xe83b12, 0x6b1209];
        const smokeCols = [0x4c4048, 0x352c33, 0x221c21];
        const impactT = ce + 0.52;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 7.5 * p; cCol = 0xff9922; cGlowOp = 0.85 * p; cGlowSc = 0.55 + 0.85 * p;
          for (let k = 0; k < 10; k++) {
            const ang = t * 5.5 + k * 0.63;
            const rad = 0.08 + 0.24 * (1 - p) + 0.06 * Math.sin(ang * 2);
            const ox = this._castPos.x + Math.cos(ang) * rad;
            const oy = this._castPos.y + Math.sin(ang * 1.3) * rad;
            const oz = this._castPos.z + Math.sin(ang) * rad;
            const s = (0.06 + 0.07 * p) * (k < 3 ? 1.25 : 0.85);
            pushCube(false, ox, oy, oz, s, s, s, ang, ang * 0.7, 0, fireCols[k % 4]);
          }
        } else if (t < impactT) {
          const f = (t - ce) / (impactT - ce);
          const pos = new THREE.Vector3().lerpVectors(this._castPos, this._tgtPos.clone().add(new THREE.Vector3(0, 0.35, 0)), f);
          pos.y += Math.sin(f * Math.PI) * 0.42;
          cGlowPos.copy(pos); cPow = 12.0; cCol = 0xff7718; cGlowOp = 0.95; cGlowSc = 1.55;
          // 火球コア（回転する多面ボクセル火の玉）
          for (let k = 0; k < 14; k++) {
            const a = t * 14 + k * 0.9, b = t * 9 + k * 1.3;
            const r = k < 4 ? 0.07 : 0.17;
            const s = k < 4 ? 0.17 : 0.11;
            pushCube(false, pos.x + Math.cos(a) * r, pos.y + Math.sin(b) * r, pos.z + Math.sin(a) * r, s, s, s, a, b, a * 0.5, fireCols[k % 4]);
          }
          // 軌跡パーティクル
          for (let i = 0; i < 3; i++) {
            this._spawn(false, pos.x + (this.rng() - 0.5) * 0.18, pos.y + (this.rng() - 0.5) * 0.18, pos.z + (this.rng() - 0.5) * 0.18,
              -this._fwd.x * 1.2 + (this.rng() - 0.5) * 0.7, 0.4 + this.rng() * 0.6, -this._fwd.z * 1.2 + (this.rng() - 0.5) * 0.7,
              0.11, 0.03, 0.36, fireCols, -0.4, 9);
          }
          if (this.rng() < 0.55) {
            this._spawn(true, pos.x, pos.y + 0.08, pos.z, (this.rng() - 0.5) * 0.5, 0.8, (this.rng() - 0.5) * 0.5, 0.12, 0.22, 0.65, smokeCols, 0.1, 3);
          }
        } else if (t < se) {
          if (!this.firedImpact) {
            this.firedImpact = true;
            for (let i = 0; i < 64; i++) {
              const a = this.rng() * 6.28, spd = 1.0 + this.rng() * 2.8, up = 1.0 + this.rng() * 3.0;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.18, this._tgtPos.z,
                Math.cos(a) * spd, up, Math.sin(a) * spd, 0.16, 0.03, 0.55 + this.rng() * 0.45, fireCols, -5.2, 11);
            }
            for (let i = 0; i < 24; i++) {
              const a = this.rng() * 6.28, spd = 0.4 + this.rng() * 1.4;
              this._spawn(true, this._tgtPos.x + Math.cos(a) * 0.2, this.floorY + 0.22, this._tgtPos.z + Math.sin(a) * 0.2,
                Math.cos(a) * spd, 1.2 + this.rng() * 1.6, Math.sin(a) * spd, 0.16, 0.34, 0.95 + this.rng() * 0.4, smokeCols, 0.2, 3);
            }
          }
          const e = (t - impactT) / Math.max(0.1, se - impactT);
          iPow = 15.0 * Math.pow(1 - Math.min(1, e), 1.6); iCol = 0xff6614;
          iGlowOp = 0.92 * Math.pow(1 - Math.min(1, e), 1.3); iGlowSc = 1.8 + 1.4 * Math.sin(Math.min(1, e * 3) * Math.PI * 0.5);
        }
      } else if (sp === "ice_lance") {
        // 氷槍: 敵足元の床に氷紋 → 足元から巨大な氷柱が突き上げる → 砕け散る！
        const iceCols = [0xf2feff, 0xa8f0ff, 0x45c8ff, 0x1e86e6, 0x16468c];
        const mistCols = [0xd8f3ff, 0xa3d4f0, 0x729ec4];
        cCol = 0x55d8ff; iCol = 0x44ccff;
        const shatterT = se - 0.38;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 4.5 * p; cGlowOp = 0.65 * p; cGlowSc = 0.75;
          iPow = 6.0 * p; iGlowOp = 0.75 * p; iGlowSc = 1.1 + 0.9 * p;
          // 敵足元の回転氷魔法陣（床リング）
          for (let k = 0; k < 16; k++) {
            const ang = t * 3.5 + k * (Math.PI * 2 / 16);
            const r = 0.68 * (0.4 + 0.6 * p);
            pushCube(false, this._tgtPos.x + Math.cos(ang) * r, this.floorY + 0.04, this._tgtPos.z + Math.sin(ang) * r,
              0.08, 0.04, 0.08, 0, ang, 0, iceCols[k % 3]);
          }
          if (this.rng() < 0.65) {
            const a = this.rng() * 6.28, r = this.rng() * 0.65;
            this._spawn(true, this._tgtPos.x + Math.cos(a) * r, this.floorY + 0.08, this._tgtPos.z + Math.sin(a) * r,
              0, 0.7 + this.rng() * 0.5, 0, 0.08, 0.16, 0.45, mistCols, 0.1, 3);
          }
        } else if (t < shatterT) {
          const g = Math.min(1, (t - ce) / 0.20);
          const ease = 1 - Math.pow(1 - g, 4);
          iPow = 12.5 * (0.65 + 0.35 * (1 - g)); iGlowOp = 0.85; iGlowSc = 2.1;
          if (!this.firedImpact) {
            this.firedImpact = true;
            for (let i = 0; i < 28; i++) {
              const a = this.rng() * 6.28, spd = 1.0 + this.rng() * 1.8;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.12, this._tgtPos.z,
                Math.cos(a) * spd, 1.8 + this.rng() * 2.4, Math.sin(a) * spd, 0.10, 0.03, 0.55, iceCols, -5.0, 10);
            }
          }
          // 7本の鋭い氷槍（中央巨大氷槍＋周囲6本の斜め氷柱）が地面から突き上がる！
          const spikes = [
            [0, 0, 1.85, 0.24, 0, 0],
            [0.34, 0.18, 1.25, 0.18, 0.24, -0.18],
            [-0.36, 0.14, 1.18, 0.18, -0.26, -0.14],
            [0.12, -0.36, 1.12, 0.17, 0.12, 0.28],
            [-0.18, -0.32, 1.05, 0.16, -0.16, 0.26],
            [0.24, 0.34, 0.96, 0.15, 0.22, -0.28],
            [-0.28, 0.30, 0.92, 0.15, -0.22, -0.24],
          ];
          for (const [ox, oz, maxH, baseW, tx, tz] of spikes) {
            const h = maxH * ease;
            const segs = 6;
            for (let s = 0; s < segs; s++) {
              const f = s / (segs - 1);
              const w = baseW * (1 - 0.78 * f);
              const segH = (h / segs) * 1.22;
              const y = this.floorY + h * (f + 0.08);
              const px = this._tgtPos.x + ox + tx * y;
              const pz = this._tgtPos.z + oz + tz * y;
              pushCube(false, px, y, pz, w, segH, w, tz * 0.7, 0.4 + s * 0.3, -tx * 0.7, iceCols[Math.min(3, Math.floor((1 - f) * 3.5))]);
            }
          }
        } else if (t < se + 0.35) {
          if (!this.firedShatter) {
            this.firedShatter = true;
            for (let i = 0; i < 54; i++) {
              const a = this.rng() * 6.28, spd = 1.2 + this.rng() * 2.4;
              this._spawn(false, this._tgtPos.x + (this.rng() - 0.5) * 0.55, this.floorY + 0.3 + this.rng() * 1.3, this._tgtPos.z + (this.rng() - 0.5) * 0.55,
                Math.cos(a) * spd, 0.8 + this.rng() * 2.2, Math.sin(a) * spd, 0.12, 0.02, 0.55 + this.rng() * 0.35, iceCols, -6.5, 14);
            }
          }
          iPow = 5.0 * Math.max(0, 1 - (t - shatterT) / 0.4);
        }
      } else if (sp === "lightning") {
        // 雷撃: 上空に雷雲チャージ → 天から鋭いジグザグ雷柱が直撃！
        const boltCols = [0xffffff, 0xfff8a0, 0xffe042, 0x7be8ff, 0x3b8cff];
        const cloudCols = [0x3d3654, 0x2b253d, 0x1e192c];
        cCol = 0xffe455; iCol = 0xfff088;
        const strikeEnd = ce + 0.82;
        // 上空の雷雲（t < strikeEnd + 0.35）
        if (t < strikeEnd + 0.35) {
          const cf = t < ce ? (t / Math.max(0.01, ce)) : Math.max(0, 1 - (t - strikeEnd) / 0.35);
          for (let k = 0; k < 14; k++) {
            const ang = k * 0.9 + t * 0.7;
            const r = (k % 3) * 0.32;
            const cs = (0.28 + (k % 3) * 0.09) * cf;
            pushCube(true, this._tgtPos.x + Math.cos(ang) * r, this.floorY + 3.25 + (k % 2) * 0.18, this._tgtPos.z + Math.sin(ang) * r,
              cs, cs * 0.65, cs, 0, ang, 0, cloudCols[k % 3]);
          }
        }
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 5.0 * p; cGlowOp = 0.7 * p; cGlowSc = 0.9;
          iPow = 4.0 * p; iGlowOp = 0.5 * p; iGlowSc = 1.2;
          if (this.rng() < 0.7) {
            const a = this.rng() * 6.28, r = this.rng() * 0.6;
            this._spawn(false, this._tgtPos.x + Math.cos(a) * r, this.floorY + 0.1, this._tgtPos.z + Math.sin(a) * r,
              0, 1.4 + this.rng() * 1.4, 0, 0.06, 0.02, 0.28, boltCols, 0, 12);
          }
        } else if (t < strikeEnd) {
          const st = (t - ce) / (strikeEnd - ce);
          const flash = (st < 0.28 || (st > 0.42 && st < 0.65) || (st > 0.76 && st < 0.90)) ? 1.0 : 0.25;
          iPow = 18.0 * flash; iGlowOp = 0.95 * flash; iGlowSc = 2.6 * flash;
          cGlowPos.set(this._tgtPos.x, this.floorY + 3.1, this._tgtPos.z);
          cPow = 12.0 * flash; cGlowOp = 0.85 * flash; cGlowSc = 2.0 * flash;
          // 50ms ごとにジグザグ更新される主雷柱＋2本の分岐稲妻
          const tick = Math.floor(t * 20);
          const brng = makeRng(99173 + tick * 7919);
          for (let b = 0; b < 3; b++) {
            const segs = b === 0 ? 18 : 11;
            const startY = b === 0 ? 3.25 : (2.6 - b * 0.35);
            let x = this._tgtPos.x + (b === 0 ? 0 : (brng() - 0.5) * 0.35);
            let z = this._tgtPos.z + (b === 0 ? 0 : (brng() - 0.5) * 0.35);
            for (let s = 0; s < segs; s++) {
              const f = s / (segs - 1);
              const y = this.floorY + startY * (1 - f);
              const jitter = (b === 0 ? 0.24 : 0.38) * (1 - Math.abs(f - 0.5) * 1.2);
              const nx = (b === 0 && s === segs - 1) ? this._tgtPos.x : x + (brng() - 0.5) * jitter;
              const nz = (b === 0 && s === segs - 1) ? this._tgtPos.z : z + (brng() - 0.5) * jitter;
              const w = (b === 0 ? 0.14 : 0.08) * (0.6 + 0.5 * flash);
              pushCube(false, (x + nx) * 0.5, y, (z + nz) * 0.5, w, 0.24, w, (brng() - 0.5) * 0.6, brng() * 3, (brng() - 0.5) * 0.6, boltCols[b === 0 ? (s % 2) : (1 + s % 3)]);
              x = nx; z = nz;
            }
          }
          if (!this.firedImpact || Math.floor(t * 14) !== this.boltSeed) {
            this.firedImpact = true;
            this.boltSeed = Math.floor(t * 14);
            for (let i = 0; i < 14; i++) {
              const a = this.rng() * 6.28, spd = 1.6 + this.rng() * 3.0;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.15, this._tgtPos.z,
                Math.cos(a) * spd, 1.2 + this.rng() * 2.6, Math.sin(a) * spd, 0.09, 0.02, 0.35, boltCols, -6.5, 16);
            }
            this._spawn(true, this._tgtPos.x + (this.rng() - 0.5) * 0.3, this.floorY + 0.2, this._tgtPos.z + (this.rng() - 0.5) * 0.3,
              (this.rng() - 0.5) * 0.8, 1.1, (this.rng() - 0.5) * 0.8, 0.14, 0.28, 0.8, cloudCols, 0.2, 3);
          }
        }
      } else if (sp === "wind_blade") {
        // 風刃: 詠唱渦 → 3連の三日月型エメラルド風刃が鋭く前方へ飛ぶ！
        const windCols = [0xf2fff8, 0xa8ffdc, 0x4ae8aa, 0x1fb882, 0x166e54];
        const dustCols = [0xdaf5e8, 0xa6cbb9, 0x6f9684];
        cCol = 0x55ffbb; iCol = 0x44eea8;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 5.5 * p; cGlowOp = 0.72 * p; cGlowSc = 0.65 + 0.65 * p;
          for (let k = 0; k < 12; k++) {
            const ang = t * 9.0 + k * 0.52;
            const r = 0.22 + 0.32 * (1 - p);
            pushCube(false, this._castPos.x + Math.cos(ang) * r, this._castPos.y + Math.sin(ang * 1.5) * 0.25, this._castPos.z + Math.sin(ang) * r,
              0.09, 0.04, 0.09, 0, ang, 0.4, windCols[k % 4]);
          }
        } else if (t < se) {
          // 3連の三日月風刃（0.0s, 0.28s, 0.56s 遅れで連続飛翔！）
          const waves = [
            { dt0: 0.00, tilt: -0.42, yOff: 0.02 },
            { dt0: 0.28, tilt:  0.46, yOff: 0.14 },
            { dt0: 0.56, tilt:  0.00, yOff: -0.04 },
          ];
          for (const w of waves) {
            const wt = (t - ce - w.dt0) / 0.56;
            if (wt < 0 || wt > 1.0) continue;
            const dist = 0.45 + (this.targetDist + 0.65) * wt;
            const pos = this.unitRoot.position.clone().addScaledVector(this._fwd, dist);
            pos.y += 0.92 + w.yOff - wt * 0.18;
            cGlowPos.copy(pos); cPow = 9.5 * (1 - wt * 0.4); cGlowOp = 0.85 * (1 - wt * 0.3); cGlowSc = 1.35;
            // 三日月アーチ（11個のボクセル刃片で鋭いC字ブレード！）
            for (let k = -5; k <= 5; k++) {
              const u = k / 5.0;
              const arcFwd = (1 - u * u) * 0.38;
              const arcSide = u * 0.64;
              const rx = arcSide * Math.cos(w.tilt);
              const ry = arcSide * Math.sin(w.tilt);
              const bp = pos.clone().addScaledVector(this._fwd, arcFwd).addScaledVector(this._right, rx);
              bp.y += ry;
              const thick = (1 - Math.abs(u) * 0.68) * 0.13;
              pushCube(false, bp.x, bp.y, bp.z, thick * 1.4, thick * 0.55, thick * 2.1, w.tilt, Math.atan2(this._fwd.x, this._fwd.z), w.tilt, windCols[Math.abs(k) < 2 ? 0 : (Math.abs(k) < 4 ? 1 : 2)]);
            }
            if (this.rng() < 0.75) {
              this._spawn(false, pos.x + (this.rng() - 0.5) * 0.5, pos.y + (this.rng() - 0.5) * 0.3, pos.z + (this.rng() - 0.5) * 0.5,
                -this._fwd.x * 1.6 + (this.rng() - 0.5) * 1.2, (this.rng() - 0.5) * 0.8, -this._fwd.z * 1.6 + (this.rng() - 0.5) * 1.2,
                0.09, 0.02, 0.32, windCols, 0, 12);
            }
            if (wt > 0.72 && this.rng() < 0.65) {
              const a = this.rng() * 6.28;
              this._spawn(true, this._tgtPos.x + Math.cos(a) * 0.3, this.floorY + 0.25, this._tgtPos.z + Math.sin(a) * 0.3,
                Math.cos(a) * 1.4, 0.9 + this.rng() * 0.8, Math.sin(a) * 1.4, 0.12, 0.22, 0.55, dustCols, 0.1, 4);
              iPow = 8.5; iGlowOp = 0.72; iGlowSc = 1.7;
            }
          }
        }
      } else if (sp === "heal") {
        // ヒール（回復）: 味方足元に聖紋展開 → エメラルド＆金色の螺旋光と浮遊十字(+)が上昇！
        const healCols = [0xffffff, 0xc8ffdf, 0x5ef2a0, 0x26c478, 0xffe680];
        const goldCols = [0xffffff, 0xfff3b0, 0xffd24c, 0x62f5a8];
        cCol = 0x7effbe; iCol = 0x4ef09c;
        cGlowPos.copy(this.unitRoot.position).addScaledVector(this._fwd, 0.36);
        cGlowPos.y += 1.56;
        // 補助関数: 立体ボクセル十字(+)
        const pushCross = (cx, cy, cz, arm, thick, yaw, hex) => {
          pushCube(false, cx, cy, cz, thick, arm * 2.1, thick, 0, yaw, 0, hex);
          pushCube(false, cx, cy, cz, arm * 1.75, thick, thick, 0, yaw, 0, hex);
        };
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 6.5 * p; cGlowOp = 0.85 * p; cGlowSc = 0.55 + 0.75 * p;
          iPow = 5.5 * p; iGlowOp = 0.72 * p; iGlowSc = 1.1 + 0.95 * p;
          // 味方足元の回転回復魔法陣（リング＋十字紋）
          for (let k = 0; k < 20; k++) {
            const ang = t * 2.4 + k * (Math.PI * 2 / 20);
            const r = 0.78 * (0.35 + 0.65 * p);
            pushCube(false, this._tgtPos.x + Math.cos(ang) * r, this.floorY + 0.04, this._tgtPos.z + Math.sin(ang) * r,
              0.09, 0.04, 0.09, 0, ang, 0, k % 4 === 0 ? 0xffe680 : healCols[1 + (k % 3)]);
          }
          // 地面の十字紋
          const gArm = 0.55 * p;
          pushCube(false, this._tgtPos.x, this.floorY + 0.035, this._tgtPos.z, gArm * 2, 0.03, 0.08, 0, t * 0.9, 0, 0xc8ffdf);
          pushCube(false, this._tgtPos.x, this.floorY + 0.035, this._tgtPos.z, 0.08, 0.03, gArm * 2, 0, t * 0.9, 0, 0xc8ffdf);
          // 杖先周りの祈り粒子
          for (let k = 0; k < 6; k++) {
            const ang = t * 5.2 + k * 1.05;
            const r = 0.14 + 0.16 * (1 - p);
            pushCube(false, cGlowPos.x + Math.cos(ang) * r, cGlowPos.y + Math.sin(ang * 1.4) * 0.12, cGlowPos.z + Math.sin(ang) * r,
              0.06, 0.06, 0.06, ang, ang, 0, goldCols[k % 4]);
          }
        } else if (t < se) {
          const e = (t - ce) / Math.max(0.1, se - ce);
          const env = Math.sin(Math.min(1, e) * Math.PI);
          cPow = 5.5 * (1 - e * 0.5); cGlowOp = 0.75 * (1 - e * 0.4); cGlowSc = 0.95;
          iPow = 13.5 * (0.45 + 0.55 * env); iGlowOp = 0.88 * (0.35 + 0.65 * env); iGlowSc = 2.0 + 0.7 * env;
          iGlowPos.set(this._tgtPos.x, this.floorY + 0.65 + e * 0.55, this._tgtPos.z);
          // 足元の持続聖紋リング
          for (let k = 0; k < 18; k++) {
            const ang = t * 2.2 + k * (Math.PI * 2 / 18);
            const r = 0.80 * (0.95 + 0.08 * Math.sin(t * 6 + k));
            pushCube(false, this._tgtPos.x + Math.cos(ang) * r, this.floorY + 0.04, this._tgtPos.z + Math.sin(ang) * r,
              0.08, 0.04, 0.08, 0, ang, 0, k % 3 === 0 ? 0xffe680 : 0x5ef2a0);
          }
          // 上昇する2重光輪（Halo Ring）
          for (let ring = 0; ring < 2; ring++) {
            const rf = (e * 1.45 + ring * 0.48) % 1.0;
            const ry = this.floorY + 0.08 + rf * 2.15;
            const rr = 0.72 + Math.sin(rf * Math.PI) * 0.14;
            const rScale = Math.sin(rf * Math.PI);
            for (let k = 0; k < 14; k++) {
              const ang = t * (ring === 0 ? 3.2 : -2.8) + k * (Math.PI * 2 / 14);
              const s = 0.075 * (0.45 + 0.65 * rScale);
              pushCube(false, this._tgtPos.x + Math.cos(ang) * rr, ry, this._tgtPos.z + Math.sin(ang) * rr,
                s, s * 0.6, s, 0, ang, 0, ring === 0 ? healCols[k % 3] : 0xffe680);
            }
          }
          // 2重螺旋のエメラルド＆ゴールド上昇光帯
          for (let strand = 0; strand < 2; strand++) {
            for (let k = 0; k < 18; k++) {
              const frac = ((k / 18) + e * 1.15) % 1.0;
              const y = this.floorY + 0.10 + frac * 2.25;
              const ang = frac * Math.PI * 4.5 + strand * Math.PI + t * 2.6;
              const rad = 0.66 - frac * 0.14;
              const sz = 0.09 * Math.sin(frac * Math.PI);
              if (sz > 0.02) {
                pushCube(false, this._tgtPos.x + Math.cos(ang) * rad, y, this._tgtPos.z + Math.sin(ang) * rad,
                  sz, sz * 1.25, sz, ang, ang * 0.5, 0, strand === 0 ? healCols[k % 4] : goldCols[k % 4]);
              }
            }
          }
          // 浮遊ボクセル十字(+)モート（10個がふわりと上昇！）
          for (let k = 0; k < 10; k++) {
            const cf = (e * 1.25 + k * 0.11) % 1.0;
            const ang = k * 1.65 + t * 1.3;
            const rad = 0.44 + (k % 3) * 0.22;
            const cy = this.floorY + 0.25 + cf * 2.15;
            const sc = Math.sin(cf * Math.PI);
            if (sc > 0.16) {
              pushCross(this._tgtPos.x + Math.cos(ang) * rad, cy, this._tgtPos.z + Math.sin(ang) * rad,
                0.118 * sc, 0.046 * sc, ang, k % 2 === 0 ? 0xffffff : 0xffe680);
            }
          }
          // 煌めく回復パーティクル
          if (this.rng() < 0.85) {
            const a = this.rng() * 6.28, r = 0.18 + this.rng() * 0.68;
            this._spawn(false, this._tgtPos.x + Math.cos(a) * r, this.floorY + 0.15 + this.rng() * 0.5, this._tgtPos.z + Math.sin(a) * r,
              Math.cos(a) * 0.12, 1.15 + this.rng() * 1.05, Math.sin(a) * 0.12, 0.08, 0.02, 0.72, healCols, 0.18, 5);
          }
        }
      } else if (sp === "blessing") {
        // 聖なる加護: 蒼銀と黄金の聖結界ドーム＋頭上の光輪が味方を包み込む！
        const holyCols = [0xffffff, 0xb8ecff, 0x5cc4ff, 0xffe985, 0xf2b830];
        cCol = 0x7ad6ff; iCol = 0x6ecbff;
        cGlowPos.copy(this.unitRoot.position).addScaledVector(this._fwd, 0.36);
        cGlowPos.y += 1.56;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 6.0 * p; cGlowOp = 0.82 * p; cGlowSc = 0.65 + 0.65 * p;
          iPow = 5.5 * p; iGlowOp = 0.70 * p; iGlowSc = 1.2 + 0.8 * p;
          for (let ring = 0; ring < 2; ring++) {
            const n = 16;
            const r = (ring === 0 ? 0.86 : 0.56) * (0.4 + 0.6 * p);
            for (let k = 0; k < n; k++) {
              const ang = t * (ring === 0 ? 2.6 : -3.4) + k * (Math.PI * 2 / n);
              pushCube(false, this._tgtPos.x + Math.cos(ang) * r, this.floorY + 0.04, this._tgtPos.z + Math.sin(ang) * r,
                0.08, 0.04, 0.08, 0, ang, 0, ring === 0 ? 0x5cc4ff : 0xffe985);
            }
          }
        } else if (t < se) {
          const e = (t - ce) / Math.max(0.1, se - ce);
          const open = Math.min(1, e / 0.18);
          const fade = e > 0.78 ? Math.max(0, 1 - (e - 0.78) / 0.22) : 1.0;
          const ease = (1 - Math.pow(1 - open, 3)) * fade;
          const pulse = 1.0 + 0.05 * Math.sin(t * 7.5);
          cPow = 4.5 * fade; cGlowOp = 0.65 * fade; cGlowSc = 0.9;
          iPow = 12.5 * ease; iGlowOp = 0.82 * ease; iGlowSc = 2.2 * pulse;
          iGlowPos.set(this._tgtPos.x, this.floorY + 0.95, this._tgtPos.z);
          // ジオデシック聖結界ドーム（3層緯度リングに並ぶ蒼＆金の六角盾プレート）
          const domeR = 0.86 * (0.55 + 0.45 * open) * pulse + (1 - fade) * 0.28;
          const tiers = [
            { y: 0.34, r: domeR * 0.94, n: 12, spd:  1.4 },
            { y: 0.90, r: domeR * 1.00, n: 14, spd: -1.1 },
            { y: 1.44, r: domeR * 0.76, n: 10, spd:  1.8 },
          ];
          for (let ti = 0; ti < tiers.length; ti++) {
            const tr = tiers[ti];
            for (let k = 0; k < tr.n; k++) {
              const ang = t * tr.spd + k * (Math.PI * 2 / tr.n);
              const px = this._tgtPos.x + Math.cos(ang) * tr.r;
              const pz = this._tgtPos.z + Math.sin(ang) * tr.r;
              const s = 0.11 * ease;
              const hex = (k + ti) % 3 === 0 ? 0xffe985 : holyCols[1 + ((k + ti) % 2)];
              pushCube(false, px, this.floorY + tr.y, pz, s * 1.35, s * 1.35, s * 0.32, 0.35, -ang + Math.PI * 0.5, 0.785, hex);
            }
          }
          // 頭上の神聖光輪（Halo Crown）
          for (let k = 0; k < 14; k++) {
            const ang = t * 2.8 + k * (Math.PI * 2 / 14);
            const r = 0.38 * open;
            const s = 0.065 * ease;
            pushCube(false, this._tgtPos.x + Math.cos(ang) * r, this.floorY + 1.88, this._tgtPos.z + Math.sin(ang) * r,
              s, s * 0.65, s, 0, ang, 0, k % 2 === 0 ? 0xffe985 : 0xffffff);
          }
          // 4方位の周回十字紋
          for (let k = 0; k < 4; k++) {
            const ang = t * 1.6 + k * (Math.PI * 0.5);
            const r = domeR + 0.14;
            const cx = this._tgtPos.x + Math.cos(ang) * r;
            const cz = this._tgtPos.z + Math.sin(ang) * r;
            const cy = this.floorY + 0.96 + Math.sin(t * 4 + k) * 0.12;
            const arm = 0.10 * ease, th = 0.038 * ease;
            pushCube(false, cx, cy, cz, th, arm * 2.2, th, 0, -ang, 0, 0xffe985);
            pushCube(false, cx, cy, cz, arm * 1.8, th, th, 0, -ang + Math.PI * 0.5, 0, 0xffe985);
          }
          if (this.rng() < 0.75) {
            const a = this.rng() * 6.28, r = domeR * (0.7 + this.rng() * 0.35);
            this._spawn(false, this._tgtPos.x + Math.cos(a) * r, this.floorY + 0.25 + this.rng() * 1.3, this._tgtPos.z + Math.sin(a) * r,
              Math.cos(a) * 0.18, 0.85 + this.rng() * 0.8, Math.sin(a) * 0.18, 0.07, 0.02, 0.62, holyCols, 0.1, 6);
          }
        }
      } else if (sp === "holy_light") {
        // 聖光（ホーリー）: 天上に金色聖輪＆十字が開く → 白金の聖光柱が天から降り注ぐ！
        const lightCols = [0xffffff, 0xfff8cc, 0xffe066, 0xffb833, 0xb8e6ff];
        cCol = 0xffe880; iCol = 0xfff2a8;
        const beamEnd = se - 0.12;
        const skyY = this.floorY + 3.25;
        // 天上の聖輪＆十字紋
        if (t < se + 0.25) {
          const sf = t < ce ? (t / Math.max(0.01, ce)) : Math.max(0, 1 - Math.max(0, t - beamEnd) / 0.35);
          for (let k = 0; k < 20; k++) {
            const ang = t * 2.2 + k * (Math.PI * 2 / 20);
            const r = 0.92 * (0.4 + 0.6 * sf);
            pushCube(false, this._tgtPos.x + Math.cos(ang) * r, skyY, this._tgtPos.z + Math.sin(ang) * r,
              0.10 * sf, 0.05 * sf, 0.10 * sf, 0, ang, 0, k % 2 === 0 ? 0xffe066 : 0xffffff);
          }
          // 天上の大十字紋
          const cArm = 0.72 * sf;
          pushCube(false, this._tgtPos.x, skyY + 0.02, this._tgtPos.z, cArm * 2, 0.04, 0.09, 0, -t * 1.2, 0, 0xffffff);
          pushCube(false, this._tgtPos.x, skyY + 0.02, this._tgtPos.z, 0.09, 0.04, cArm * 2, 0, -t * 1.2, 0, 0xffffff);
        }
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cGlowPos.set(this._tgtPos.x, skyY - 0.15, this._tgtPos.z);
          cPow = 7.5 * p; cGlowOp = 0.85 * p; cGlowSc = 1.4 * p;
          iPow = 5.0 * p; iGlowOp = 0.65 * p; iGlowSc = 1.3 * p;
          if (this.rng() < 0.75) {
            const a = this.rng() * 6.28, r = this.rng() * 0.65;
            this._spawn(false, this._tgtPos.x + Math.cos(a) * r, skyY - 0.1, this._tgtPos.z + Math.sin(a) * r,
              0, -2.2 - this.rng() * 1.2, 0, 0.07, 0.02, 0.65, lightCols, 0, 8);
          }
        } else if (t < beamEnd) {
          const e = (t - ce) / Math.max(0.1, beamEnd - ce);
          const open = Math.min(1, e / 0.12);
          const taper = e > 0.78 ? Math.max(0, 1 - (e - 0.78) / 0.22) : 1.0;
          const beamW = open * taper;
          cGlowPos.set(this._tgtPos.x, skyY - 0.2, this._tgtPos.z);
          cPow = 13.0 * beamW; cGlowOp = 0.92 * beamW; cGlowSc = 2.2 * beamW;
          iPow = 17.0 * beamW; iGlowOp = 0.96 * beamW; iGlowSc = 2.7 * beamW;
          // 天から降り注ぐ白金の主光柱（中央コア＋外周螺旋光条）
          const segs = 14;
          for (let s = 0; s < segs; s++) {
            const f = s / (segs - 1);
            const y = this.floorY + 0.16 + f * (skyY - this.floorY - 0.25);
            const w = (0.34 + 0.08 * Math.sin(t * 14 + s)) * beamW;
            pushCube(false, this._tgtPos.x, y, this._tgtPos.z, w, 0.28, w, 0, t * 2.5 + s * 0.3, 0, s % 2 === 0 ? 0xffffff : 0xfff8cc);
            // 外周の2条黄金螺旋光リボン
            for (let rib = 0; rib < 2; rib++) {
              const ang = f * Math.PI * 5.0 + rib * Math.PI - t * 6.5;
              const rad = 0.56 * beamW;
              const rw = 0.11 * beamW;
              pushCube(false, this._tgtPos.x + Math.cos(ang) * rad, y, this._tgtPos.z + Math.sin(ang) * rad,
                rw, 0.22, rw, 0, ang, 0, rib === 0 ? 0xffe066 : 0xb8e6ff);
            }
          }
          // 地上から天へ昇る2重黄金リング
          for (let ring = 0; ring < 2; ring++) {
            const rf = (e * 1.6 + ring * 0.5) % 1.0;
            const ry = this.floorY + 0.1 + rf * 2.85;
            const rr = (0.68 + rf * 0.28) * beamW;
            for (let k = 0; k < 12; k++) {
              const ang = t * (ring === 0 ? 4.0 : -3.5) + k * (Math.PI * 2 / 12);
              pushCube(false, this._tgtPos.x + Math.cos(ang) * rr, ry, this._tgtPos.z + Math.sin(ang) * rr,
                0.08 * beamW, 0.05 * beamW, 0.08 * beamW, 0, ang, 0, 0xffe066);
            }
          }
          // 着弾放射スターバースト火花
          if (!this.firedImpact) {
            this.firedImpact = true;
            for (let i = 0; i < 36; i++) {
              const a = this.rng() * 6.28, spd = 1.2 + this.rng() * 2.2;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.16, this._tgtPos.z,
                Math.cos(a) * spd, 1.2 + this.rng() * 2.0, Math.sin(a) * spd, 0.11, 0.02, 0.72, lightCols, -3.2, 10);
            }
          }
          if (this.rng() < 0.85) {
            const a = this.rng() * 6.28, spd = 0.8 + this.rng() * 1.6;
            this._spawn(false, this._tgtPos.x + Math.cos(a) * 0.25, this.floorY + 0.12, this._tgtPos.z + Math.sin(a) * 0.25,
              Math.cos(a) * spd, 1.4 + this.rng() * 1.5, Math.sin(a) * spd, 0.09, 0.02, 0.55, lightCols, -1.5, 9);
          }
        }
      } else if (sp === "benitsuki_slash") {
        // 紅月斬（イブキ専用）: 紅黒の鬼気雷チャージ → 巨大な紅黒の三日月斬撃波「紅月」が疾走＆着弾炸裂！
        const oniCols = [0xffccd5, 0xff4d6d, 0xd91638, 0x8a0c24, 0x1a0a14];
        const darkCols = [0x2b1220, 0x1a0a14, 0x0f060c];
        cCol = 0xff2e4c; iCol = 0xe61c3d;
        cGlowPos.copy(this.unitRoot.position).addScaledVector(this._fwd, 0.42);
        cGlowPos.y += 1.38;
        const flyEnd = ce + 0.62;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 9.0 * p; cGlowOp = 0.88 * p; cGlowSc = 0.65 + 0.85 * p;
          // 振りかぶった紅月の周囲に紅黒の鬼気稲妻が走る！
          for (let k = 0; k < 14; k++) {
            const ang = t * 11.0 + k * 0.85;
            const r = 0.18 + 0.36 * (1 - p);
            pushCube(false, cGlowPos.x + Math.cos(ang) * r, cGlowPos.y + Math.sin(ang * 1.6) * 0.28, cGlowPos.z + Math.sin(ang) * r,
              0.09, 0.05, 0.12, ang, ang * 0.7, 0.5, k % 3 === 0 ? 0x1a0a14 : oniCols[k % 4]);
          }
          // 足元の紅黒オーラ輪
          for (let k = 0; k < 14; k++) {
            const ang = -t * 4.5 + k * (Math.PI * 2 / 14);
            const r = 0.58 * (0.4 + 0.6 * p);
            pushCube(false, this.unitRoot.position.x + Math.cos(ang) * r, this.floorY + 0.04, this.unitRoot.position.z + Math.sin(ang) * r,
              0.08, 0.04, 0.08, 0, ang, 0, k % 2 === 0 ? 0xd91638 : 0x1a0a14);
          }
        } else if (t < flyEnd) {
          const wt = (t - ce) / (flyEnd - ce);
          const dist = 0.45 + (this.targetDist + 0.35) * wt;
          const pos = this.unitRoot.position.clone().addScaledVector(this._fwd, dist);
          pos.y += 0.92 - wt * 0.14;
          cGlowPos.copy(pos); cPow = 14.0; cGlowOp = 0.96; cGlowSc = 1.75;
          const yaw = Math.atan2(this._fwd.x, this._fwd.z);
          const tilt = -0.32;
          // 巨大な紅黒の三日月斬撃波「紅月」（15セグメント・外刃真紅＋内コア漆黒＋金火花！）
          for (let k = -7; k <= 7; k++) {
            const u = k / 7.0;
            const arcFwd = (1 - u * u) * 0.62;
            const arcSide = u * 0.98;
            const rx = arcSide * Math.cos(tilt);
            const ry = arcSide * Math.sin(tilt);
            const bp = pos.clone().addScaledVector(this._fwd, arcFwd).addScaledVector(this._right, rx);
            bp.y += ry;
            const w = (1 - Math.abs(u) * 0.58) * 0.18;
            // 外縁（真紅の鋭い斬刃）
            pushCube(false, bp.x, bp.y, bp.z, w * 1.4, w * 0.65, w * 2.5, tilt, yaw, tilt, Math.abs(k) < 3 ? 0xff92a5 : 0xff2448);
            // 内層（漆黒の鬼気コア）
            const coreP = bp.clone().addScaledVector(this._fwd, -0.18);
            pushCube(false, coreP.x, coreP.y, coreP.z, w * 1.1, w * 0.52, w * 1.8, tilt, yaw, tilt, 0x1a0a14);
          }
          // 疾走トレイルの紅黒稲妻パーティクル
          for (let i = 0; i < 3; i++) {
            this._spawn(false, pos.x + (this.rng() - 0.5) * 0.85, pos.y + (this.rng() - 0.5) * 0.45, pos.z + (this.rng() - 0.5) * 0.85,
              -this._fwd.x * 1.8 + (this.rng() - 0.5) * 1.1, 0.35 + this.rng() * 0.9, -this._fwd.z * 1.8 + (this.rng() - 0.5) * 1.1,
              0.11, 0.02, 0.38, oniCols, -0.8, 12);
          }
          if (this.rng() < 0.6) {
            this._spawn(true, pos.x, this.floorY + 0.16, pos.z, (this.rng() - 0.5) * 0.9, 0.9 + this.rng() * 0.7, (this.rng() - 0.5) * 0.9,
              0.14, 0.24, 0.65, darkCols, 0.1, 4);
          }
        } else if (t < se) {
          if (!this.firedImpact) {
            this.firedImpact = true;
            for (let i = 0; i < 62; i++) {
              const a = this.rng() * 6.28, spd = 1.2 + this.rng() * 3.0, up = 1.2 + this.rng() * 3.2;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.18, this._tgtPos.z,
                Math.cos(a) * spd, up, Math.sin(a) * spd, 0.15, 0.02, 0.55 + this.rng() * 0.42, oniCols, -5.2, 13);
            }
            for (let i = 0; i < 24; i++) {
              const a = this.rng() * 6.28, spd = 0.6 + this.rng() * 1.6;
              this._spawn(true, this._tgtPos.x + Math.cos(a) * 0.22, this.floorY + 0.20, this._tgtPos.z + Math.sin(a) * 0.22,
                Math.cos(a) * spd, 1.3 + this.rng() * 1.5, Math.sin(a) * spd, 0.16, 0.32, 0.85, darkCols, 0.2, 4);
            }
          }
          const e = (t - flyEnd) / Math.max(0.1, se - flyEnd);
          iPow = 16.0 * Math.pow(1 - Math.min(1, e), 1.5);
          iGlowOp = 0.94 * Math.pow(1 - Math.min(1, e), 1.3);
          iGlowSc = 1.9 + 1.5 * Math.sin(Math.min(1, e * 3) * Math.PI * 0.5);
        }
      } else if (sp === "oni_burst") {
        // 鬼焔衝: 地面を裂く3連の紅黒鬼焔柱が前線へ連鎖噴出！
        const oniCols = [0xffd6de, 0xff3b5c, 0xc71230, 0x6e081b, 0x1a0a14];
        const darkCols = [0x2b1220, 0x1a0a14, 0x0f060c];
        cCol = 0xff284b; iCol = 0xe61438;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 8.0 * p; cGlowOp = 0.82 * p; cGlowSc = 0.8 + 0.7 * p;
          for (let k = 0; k < 16; k++) {
            const ang = t * 4.2 + k * (Math.PI * 2 / 16);
            const r = 0.72 * (0.35 + 0.65 * p);
            pushCube(false, this.unitRoot.position.x + Math.cos(ang) * r, this.floorY + 0.04, this.unitRoot.position.z + Math.sin(ang) * r,
              0.09, 0.04, 0.09, 0, ang, 0, k % 3 === 0 ? 0xffd266 : oniCols[1 + (k % 3)]);
          }
        } else if (t < se) {
          const pillars = [
            { dt0: 0.00, dist: 1.05, maxH: 1.95 },
            { dt0: 0.22, dist: 1.95, maxH: 2.35 },
            { dt0: 0.44, dist: 2.85, maxH: 2.85 },
          ];
          for (const pl of pillars) {
            const pt = (t - ce - pl.dt0) / 0.85;
            if (pt < 0 || pt > 1.0) continue;
            const env = Math.sin(pt * Math.PI);
            const base = this.unitRoot.position.clone().addScaledVector(this._fwd, pl.dist);
            const h = pl.maxH * Math.min(1, pt / 0.22) * (pt > 0.72 ? (1 - (pt - 0.72) / 0.28) : 1.0);
            iGlowPos.set(base.x, this.floorY + 0.4, base.z);
            iPow = Math.max(iPow, 15.0 * env); iGlowOp = Math.max(iGlowOp, 0.92 * env); iGlowSc = 2.2 * env;
            for (let s = 0; s < 10; s++) {
              const f = s / 9.0;
              const y = this.floorY + 0.14 + f * h;
              const w = (0.32 - f * 0.14) * (0.5 + 0.5 * env);
              pushCube(false, base.x, y, base.z, w, 0.28, w, 0, t * 5 + s * 0.5, 0, s % 3 === 0 ? 0x1a0a14 : oniCols[s % 4]);
              const ang = f * Math.PI * 4.0 + t * 8.0;
              const r = 0.34 * (1 - f * 0.35);
              pushCube(false, base.x + Math.cos(ang) * r, y, base.z + Math.sin(ang) * r,
                0.11 * env, 0.18 * env, 0.11 * env, ang, ang, 0, oniCols[1 + (s % 3)]);
            }
            if (pt < 0.45 && this.rng() < 0.75) {
              const a = this.rng() * 6.28, spd = 1.0 + this.rng() * 2.0;
              this._spawn(false, base.x, this.floorY + 0.2, base.z, Math.cos(a) * spd, 1.8 + this.rng() * 2.4, Math.sin(a) * spd,
                0.11, 0.02, 0.55, oniCols, -4.5, 12);
            }
            if (pt < 0.5 && this.rng() < 0.35) {
              this._spawn(true, base.x, this.floorY + 0.3, base.z, (this.rng() - 0.5) * 1.1, 1.4, (this.rng() - 0.5) * 1.1,
                0.16, 0.30, 0.75, darkCols, 0.2, 4);
            }
          }
        }
      } else if (sp === "blade_cleave") {
        // 蒼銀一閃（ヒルデ専用: CUT-IN BLADE CLEAVE B 準拠の白銀＆蒼光の横薙ぎ斬撃波！）
        const heroCols = [0xffffff, 0xc8f6ff, 0x48d8ff, 0x1aa4e6, 0x165a96];
        const mistCols = [0xd8f0ff, 0x9ec8e6, 0x628eb0];
        cCol = 0x5ce2ff; iCol = 0x38ccff;
        cGlowPos.copy(this.unitRoot.position).addScaledVector(this._fwd, 0.45);
        cGlowPos.y += 0.92;
        const flyEnd = ce + 0.58;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 7.5 * p; cGlowOp = 0.85 * p; cGlowSc = 0.60 + 0.75 * p;
          for (let k = 0; k < 12; k++) {
            const ang = t * 10.0 + k * 0.52;
            const r = 0.22 + 0.34 * (1 - p);
            pushCube(false, cGlowPos.x + Math.cos(ang) * r, cGlowPos.y + Math.sin(ang * 1.4) * 0.20, cGlowPos.z + Math.sin(ang) * r,
              0.08, 0.04, 0.11, 0, ang, 0.3, heroCols[k % 4]);
          }
        } else if (t < flyEnd) {
          const wt = (t - ce) / (flyEnd - ce);
          const dist = 0.40 + (this.targetDist + 0.40) * wt;
          const pos = this.unitRoot.position.clone().addScaledVector(this._fwd, dist);
          pos.y += 0.88 - wt * 0.08;
          cGlowPos.copy(pos); cPow = 13.5; cGlowOp = 0.96; cGlowSc = 1.75;
          const yaw = Math.atan2(this._fwd.x, this._fwd.z);
          const tilt = 0.14;
          // ワイドな純白エッジ＋蒼銀グラデーション三日月波（17セグメント！）
          for (let k = -8; k <= 8; k++) {
            const u = k / 8.0;
            const arcFwd = (1 - u * u) * 0.68;
            const arcSide = u * 1.12;
            const rx = arcSide * Math.cos(tilt);
            const ry = arcSide * Math.sin(tilt);
            const bp = pos.clone().addScaledVector(this._fwd, arcFwd).addScaledVector(this._right, rx);
            bp.y += ry;
            const w = (1 - Math.abs(u) * 0.55) * 0.16;
            pushCube(false, bp.x, bp.y, bp.z, w * 1.35, w * 0.52, w * 2.4, tilt, yaw, tilt, Math.abs(k) < 4 ? 0xffffff : 0xc8f6ff);
            const trailP = bp.clone().addScaledVector(this._fwd, -0.20);
            pushCube(false, trailP.x, trailP.y, trailP.z, w * 1.2, w * 0.46, w * 2.1, tilt, yaw, tilt, Math.abs(k) < 5 ? 0x48d8ff : 0x1aa4e6);
          }
          for (let i = 0; i < 3; i++) {
            this._spawn(false, pos.x + (this.rng() - 0.5) * 0.95, pos.y + (this.rng() - 0.5) * 0.35, pos.z + (this.rng() - 0.5) * 0.95,
              -this._fwd.x * 1.8 + (this.rng() - 0.5) * 1.0, 0.3 + this.rng() * 0.8, -this._fwd.z * 1.8 + (this.rng() - 0.5) * 1.0,
              0.09, 0.02, 0.38, heroCols, -0.3, 12);
          }
          if (this.rng() < 0.55) {
            this._spawn(true, pos.x, this.floorY + 0.16, pos.z, (this.rng() - 0.5) * 0.9, 0.7 + this.rng() * 0.5, (this.rng() - 0.5) * 0.9,
              0.12, 0.22, 0.55, mistCols, 0.1, 4);
          }
        } else if (t < se) {
          if (!this.firedImpact) {
            this.firedImpact = true;
            for (let i = 0; i < 56; i++) {
              const a = this.rng() * 6.28, spd = 1.2 + this.rng() * 2.8, up = 0.9 + this.rng() * 2.8;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.24, this._tgtPos.z,
                Math.cos(a) * spd, up, Math.sin(a) * spd, 0.12, 0.02, 0.52 + this.rng() * 0.38, heroCols, -4.2, 13);
            }
          }
          const e = (t - flyEnd) / Math.max(0.1, se - flyEnd);
          iPow = 14.5 * Math.pow(1 - Math.min(1, e), 1.5);
          iGlowOp = 0.92 * Math.pow(1 - Math.min(1, e), 1.3);
          iGlowSc = 1.8 + 1.3 * Math.sin(Math.min(1, e * 3) * Math.PI * 0.5);
        }
      } else if (sp === "azure_cross") {
        // 蒼十字閃: 斜め2連の蒼銀斬撃波が前線へ交差飛翔してX字炸裂！
        const heroCols = [0xffffff, 0xc8f6ff, 0x48d8ff, 0x1aa4e6, 0x165a96];
        cCol = 0x5ce2ff; iCol = 0x48d8ff;
        if (t < ce) {
          const p = t / Math.max(0.01, ce);
          cPow = 7.0 * p; cGlowOp = 0.80 * p; cGlowSc = 0.65 + 0.65 * p;
          for (let k = 0; k < 10; k++) {
            const ang = t * 9.5 + k * 0.63;
            const r = 0.20 + 0.32 * (1 - p);
            pushCube(false, this._castPos.x + Math.cos(ang) * r, this._castPos.y + Math.sin(ang * 1.5) * 0.22, this._castPos.z + Math.sin(ang) * r,
              0.08, 0.04, 0.08, 0, ang, 0.4, heroCols[k % 4]);
          }
        } else if (t < se) {
          const yaw = Math.atan2(this._fwd.x, this._fwd.z);
          for (const w of [{ dt0: 0.00, tilt: 0.62 }, { dt0: 0.22, tilt: -0.62 }]) {
            const wt = (t - ce - w.dt0) / 0.54;
            if (wt < 0 || wt > 1.0) continue;
            const dist = 0.42 + (this.targetDist + 0.45) * wt;
            const pos = this.unitRoot.position.clone().addScaledVector(this._fwd, dist);
            pos.y += 0.94 - wt * 0.10;
            cGlowPos.copy(pos); cPow = 12.0 * (1 - wt * 0.3); cGlowOp = 0.90; cGlowSc = 1.55;
            for (let k = -6; k <= 6; k++) {
              const u = k / 6.0;
              const arcFwd = (1 - u * u) * 0.46;
              const arcSide = u * 0.88;
              const bp = pos.clone().addScaledVector(this._fwd, arcFwd).addScaledVector(this._right, arcSide * Math.cos(w.tilt));
              bp.y += arcSide * Math.sin(w.tilt);
              const s = (1 - Math.abs(u) * 0.55) * 0.14;
              pushCube(false, bp.x, bp.y, bp.z, s * 1.3, s * 0.55, s * 2.2, w.tilt, yaw, w.tilt, Math.abs(k) < 3 ? 0xffffff : 0x48d8ff);
            }
            if (wt > 0.72 && this.rng() < 0.75) {
              const a = this.rng() * 6.28;
              this._spawn(false, this._tgtPos.x, this.floorY + 0.45, this._tgtPos.z,
                Math.cos(a) * 2.0, 1.0 + this.rng() * 1.8, Math.sin(a) * 2.0, 0.10, 0.02, 0.48, heroCols, -3.5, 13);
              iPow = 11.0; iGlowOp = 0.82; iGlowSc = 1.9;
            }
          }
        }
      }
    }

    // 自由飛行パーティクル更新
    const alive = [];
    for (const p of this.particles) {
      p.age += dt;
      if (p.age >= p.life) continue;
      p.vy += p.grav * dt;
      p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
      if (p.y < this.floorY + 0.03 && p.vy < 0) {
        p.y = this.floorY + 0.03; p.vy *= -0.35; p.vx *= 0.65; p.vz *= 0.65;
      }
      p.rx += p.vrx * dt; p.ry += p.vry * dt; p.rz += p.vrz * dt;
      const u = p.age / p.life;
      const s = p.s0 + (p.s1 - p.s0) * u;
      const hex = p.colors[Math.min(p.colors.length - 1, Math.floor(u * p.colors.length))];
      pushCube(p.lit, p.x, p.y, p.z, s, s, s, p.rx, p.ry, p.rz, hex);
      alive.push(p);
    }
    this.particles = alive;

    const writeMesh = (mesh, list, maxN) => {
      const count = Math.min(maxN, list.length);
      for (let i = 0; i < count; i++) {
        const c = list[i];
        this._dummy.position.set(c.x, c.y, c.z);
        this._dummy.rotation.set(c.rx, c.ry, c.rz);
        this._dummy.scale.set(c.sx, c.sy, c.sz);
        this._dummy.updateMatrix();
        mesh.setMatrixAt(i, this._dummy.matrix);
        this._col.setHex(c.hex);
        mesh.setColorAt(i, this._col);
      }
      mesh.count = count;
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    };
    writeMesh(this.unlitMesh, uList, this.MAX_UNLIT);
    writeMesh(this.litMesh, lList, this.MAX_LIT);

    this.castLight.color.setHex(cCol);
    this.castLight.position.copy(cGlowPos);
    this.castLight.intensity = active ? cPow : 0;
    this.impactLight.color.setHex(iCol);
    this.impactLight.position.copy(iGlowPos);
    this.impactLight.intensity = active ? iPow : 0;

    this.castGlow.material.color.setHex(cCol);
    this.castGlow.position.copy(cGlowPos);
    this.castGlow.scale.set(cGlowSc, cGlowSc, 1);
    this.castGlow.material.opacity = active ? cGlowOp : 0;
    this.castGlow.visible = active && cGlowOp > 0.02;

    this.impactGlow.material.color.setHex(iCol);
    this.impactGlow.position.copy(iGlowPos);
    this.impactGlow.scale.set(iGlowSc, iGlowSc * 0.78, 1);
    this.impactGlow.material.opacity = active ? iGlowOp : 0;
    this.impactGlow.visible = active && iGlowOp > 0.02;
  }
}

const loader = new GLTFLoader();
const decode = b64 => Uint8Array.from(atob(b64), c => c.charCodeAt(0)).buffer;
const prototypes = {};
await Promise.all(Object.entries(ASSETS).map(([id, b64]) =>
  new Promise((res, rej) => loader.parse(decode(b64), "", g => { fix(g.scene); prototypes[id] = g.scene; res(); }, rej))));
{
  // 静的タイル・プロップを asset ごとに InstancedMesh へ自動バッチ化（30×30 でも 30〜40 draw calls で 60fps！）
  const byAsset = new Map();
  for (const p of PLACEMENTS) {
    if (!byAsset.has(p.asset)) byAsset.set(p.asset, []);
    byAsset.get(p.asset).push(p);
  }
  const parentMat = new THREE.Matrix4();
  const instMat = new THREE.Matrix4();
  const posV = new THREE.Vector3();
  const quatQ = new THREE.Quaternion();
  const sclV = new THREE.Vector3(1, 1, 1);
  const upAxis = new THREE.Vector3(0, 1, 0);
  for (const [assetId, list] of byAsset.entries()) {
    const proto = prototypes[assetId];
    if (!proto) continue;
    proto.updateMatrixWorld(true);
    const meshes = [];
    proto.traverse(c => { if (c.isMesh) meshes.push(c); });
    for (const m of meshes) {
      const im = new THREE.InstancedMesh(m.geometry, m.material, list.length);
      im.frustumCulled = false;
      if (enableFx) { im.castShadow = true; im.receiveShadow = true; }
      for (let i = 0; i < list.length; i++) {
        const p = list[i];
        posV.set(p.x, p.y, p.z);
        quatQ.setFromAxisAngle(upAxis, THREE.MathUtils.degToRad(p.yaw || 0));
        parentMat.compose(posV, quatQ, sclV);
        instMat.multiplyMatrices(parentMat, m.matrixWorld);
        im.setMatrixAt(i, instMat);
      }
      im.instanceMatrix.needsUpdate = true;
      scene.add(im);
    }
  }
}

const runners = [];
const breathVfxList = [];
const spellVfxList = [];
const holyVfxList = [];
const oniVfxList = [];
const heroVfxList = [];
const vfxList = [];
const clipButtons = new Map();
const parsedUnits = await Promise.all(UNITS.map(u => new Promise((res, rej) => loader.parse(decode(u.b64), "", g => res([u, g]), rej))));
for (const [u, gltf] of parsedUnits) {
  const o = gltf.scene;
  fix(o);
  o.position.set(u.x, u.y, u.z);
  o.rotation.y = THREE.MathUtils.degToRad(u.yaw || 0);
  o.scale.setScalar(u.scale || 1);
  scene.add(o);

  const mixer = new THREE.AnimationMixer(o);
  const actions = {};
  const durations = {};
  gltf.animations.forEach(a => { actions[a.name] = mixer.clipAction(a); durations[a.name] = a.duration || 1.0; });
  const runner = { id: u.id || "", obj: o, mixer, actions, durations, activeName: "", clipTime: 0, vfx: null, play: null };
  if (u.vfx) {
    if (u.vfx.type === "magic_spell") {
      runner.vfx = new MagicSpellVfx(o, u.vfx);
      if (!u.vfx.lock_preset) {
        if (u.vfx.spell_group === "holy") holyVfxList.push({ vfx: runner.vfx, runner, clip: runner.vfx.clipName });
        else if (u.vfx.spell_group === "oni") oniVfxList.push({ vfx: runner.vfx, runner, clip: runner.vfx.clipName });
        else if (u.vfx.spell_group === "hero") heroVfxList.push({ vfx: runner.vfx, runner, clip: runner.vfx.clipName });
        else spellVfxList.push({ vfx: runner.vfx, runner, clip: runner.vfx.clipName });
      }
    } else {
      runner.vfx = new BreathVfxB(o, u.vfx);
      breathVfxList.push(runner.vfx);
    }
    vfxList.push(runner.vfx);
  }
  const clipNames = u.clips || Object.keys(actions);
  const play = name => {
    Object.values(actions).forEach(a => a.stop());
    if (actions[name]) { actions[name].reset().play(); runner.activeName = name; runner.clipTime = 0; }
  };
  runner.play = play;
  if (clipNames.length > 0) {
    document.getElementById("clips-group").style.display = "inline-flex";
    for (const name of clipNames) {
      if (!clipButtons.has(name)) {
        const b = document.createElement("button");
        b.textContent = name; b.dataset.clip = name;
        const handlers = [];
        b.onclick = () => {
          handlers.forEach(fn => fn(name));
          [...document.querySelectorAll("#clips button")].forEach(btn => btn.classList.toggle("active", btn.dataset.clip === name));
        };
        document.getElementById("clips").appendChild(b);
        clipButtons.set(name, handlers);
      }
      clipButtons.get(name).push(play);
    }
    play(clipNames[0]);
  }
  runners.push(runner);
}
if (clipButtons.size > 0) {
  const firstClip = clipButtons.keys().next().value;
  [...document.querySelectorAll("#clips button")].forEach(btn => btn.classList.toggle("active", btn.dataset.clip === firstClip));
}

if (breathVfxList.length > 0) {
  document.getElementById("vfx-group").style.display = "inline-flex";
  document.getElementById("vfx-pill").style.display = "inline-block";
  const vfxToggle = document.getElementById("vfx-toggle");
  vfxToggle.onclick = () => {
    const next = !vfxList[0].enabled;
    vfxList.forEach(v => { v.enabled = next; });
    vfxToggle.classList.toggle("active", next);
    vfxToggle.textContent = next ? "VFX ON" : "VFX OFF";
  };
  const presetBtns = [["vfx-fire", "fire"], ["vfx-ice", "ice"], ["vfx-poison", "poison"], ["vfx-dark", "dark"]];
  for (const [id, key] of presetBtns) {
    document.getElementById(id).onclick = () => {
      breathVfxList.forEach(v => v.setPreset(key));
      for (const [bid] of presetBtns) document.getElementById(bid).classList.toggle("active", bid === id);
    };
  }
}
if (spellVfxList.length > 0) {
  document.getElementById("spell-group").style.display = "inline-flex";
  document.getElementById("vfx-pill").style.display = "inline-block";
  const spellBtns = [
    ["spell-fireball", "fireball"],
    ["spell-ice_lance", "ice_lance"],
    ["spell-lightning", "lightning"],
    ["spell-wind_blade", "wind_blade"],
  ];
  for (const [id, key] of spellBtns) {
    document.getElementById(id).onclick = () => {
      spellVfxList.forEach(s => {
        s.vfx.setSpell(key);
        const h = clipButtons.get(s.clip);
        if (h) {
          h.forEach(fn => fn(s.clip));
          [...document.querySelectorAll("#clips button")].forEach(btn => btn.classList.toggle("active", btn.dataset.clip === s.clip));
        }
      });
      for (const [bid] of spellBtns) document.getElementById(bid).classList.toggle("active", bid === id);
    };
  }
}
if (holyVfxList.length > 0) {
  document.getElementById("holy-group").style.display = "inline-flex";
  document.getElementById("vfx-pill").style.display = "inline-block";
  const holyBtns = [
    ["holy-heal", "heal"],
    ["holy-blessing", "blessing"],
    ["holy-holy_light", "holy_light"],
  ];
  const initHoly = holyVfxList[0].vfx.spellName;
  for (const [bid, key] of holyBtns) document.getElementById(bid).classList.toggle("active", key === initHoly);
  for (const [id, key] of holyBtns) {
    document.getElementById(id).onclick = () => {
      holyVfxList.forEach(s => {
        s.vfx.setSpell(key);
        const h = clipButtons.get(s.clip);
        if (h) {
          h.forEach(fn => fn(s.clip));
          [...document.querySelectorAll("#clips button")].forEach(btn => btn.classList.toggle("active", btn.dataset.clip === s.clip));
        }
      });
      for (const [bid] of holyBtns) document.getElementById(bid).classList.toggle("active", bid === id);
    };
  }
}
if (oniVfxList.length > 0) {
  document.getElementById("oni-group").style.display = "inline-flex";
  document.getElementById("vfx-pill").style.display = "inline-block";
  const oniBtns = [
    ["oni-benitsuki_slash", "benitsuki_slash"],
    ["oni-oni_burst", "oni_burst"],
  ];
  const initOni = oniVfxList[0].vfx.spellName;
  for (const [bid, key] of oniBtns) document.getElementById(bid).classList.toggle("active", key === initOni);
  for (const [id, key] of oniBtns) {
    document.getElementById(id).onclick = () => {
      oniVfxList.forEach(s => {
        s.vfx.setSpell(key);
        const h = clipButtons.get(s.clip);
        if (h) {
          h.forEach(fn => fn(s.clip));
          [...document.querySelectorAll("#clips button")].forEach(btn => btn.classList.toggle("active", btn.dataset.clip === s.clip));
        }
      });
      for (const [bid] of oniBtns) document.getElementById(bid).classList.toggle("active", bid === id);
    };
  }
}
if (heroVfxList.length > 0) {
  document.getElementById("hero-group").style.display = "inline-flex";
  document.getElementById("vfx-pill").style.display = "inline-block";
  const heroBtns = [
    ["hero-blade_cleave", "blade_cleave"],
    ["hero-azure_cross", "azure_cross"],
  ];
  const initHero = heroVfxList[0].vfx.spellName;
  for (const [bid, key] of heroBtns) document.getElementById(bid).classList.toggle("active", key === initHero);
  for (const [id, key] of heroBtns) {
    document.getElementById(id).onclick = () => {
      heroVfxList.forEach(s => {
        s.vfx.setSpell(key);
        const h = clipButtons.get(s.clip);
        if (h) {
          h.forEach(fn => fn(s.clip));
          [...document.querySelectorAll("#clips button")].forEach(btn => btn.classList.toggle("active", btn.dataset.clip === s.clip));
        }
      });
      for (const [bid] of heroBtns) document.getElementById(bid).classList.toggle("active", bid === id);
    };
  }
}

// 初期ウォームアップ（Breath 開始時に炎が出た瞬間から見せる）
if (VIEW.warmup > 0) {
  const stepDt = 0.025;
  const steps = Math.round(VIEW.warmup / stepDt);
  for (let i = 0; i < steps; i++) {
    for (const r of runners) {
      const dur = r.durations[r.activeName] || 1.0;
      r.clipTime = (r.clipTime + stepDt) % dur;
      r.mixer.setTime(r.clipTime);
      if (r.vfx) r.vfx.step(stepDt, r.activeName, r.clipTime, dur);
    }
  }
}

let auto = false;
const orbit = deg => {
  const off = camera.position.clone().sub(controls.target);
  off.applyAxisAngle(new THREE.Vector3(0, 1, 0), THREE.MathUtils.degToRad(deg));
  camera.position.copy(controls.target).add(off); controls.update();
};
document.getElementById("rotL").onclick = () => orbit(-45);
document.getElementById("rotR").onclick = () => orbit(45);
document.getElementById("auto").onclick = e => { auto = !auto; e.target.classList.toggle("active", auto); };
document.getElementById("top").onclick = () => setView(0, 88, VIEW.zoom);
document.getElementById("reset").onclick = () => setView(VIEW.yaw, VIEW.pitch, VIEW.zoom);
addEventListener("resize", () => {
  const a = stage.clientWidth / Math.max(1, stage.clientHeight);
  camera.left = -frustum * a; camera.right = frustum * a; camera.updateProjectionMatrix();
  renderer.setSize(stage.clientWidth, stage.clientHeight);
});

// プレイアブルコントローラー（30×30 広大マップ用: WASD/矢印移動 + クリック経路探索 + 階段昇降 + 追従カメラ + ミニマップ）
let playerStep = null;
if (PLAYABLE) {
  const pRunner = runners.find(r => r.id === PLAYABLE.unit_id) || runners[0];
  if (pRunner) {
    document.getElementById("play-group").style.display = "inline-flex";
    document.getElementById("clips-group").style.display = "none";
    document.getElementById("oni-group").style.display = "none";
    document.getElementById("vfx-pill").style.display = "none";
    document.getElementById("status-pill").textContent = "WASD/矢印: 移動 (Shift: 疾走) / クリック: 自動移動 / J: 疾走斬 / K: 紅月斬 / L: 鬼焔衝";

    const nav = PLAYABLE.nav;
    const NW = nav.width, ND = nav.depth;
    const rampMap = new Map();
    for (const r of (nav.ramps || [])) rampMap.set(`${r.gx},${r.gz}`, r);

    const tileIdx = (gx, gz) => gz * NW + gx;
    const inBounds = (gx, gz) => gx >= 0 && gx < NW && gz >= 0 && gz < ND;
    const sampleHeight = (x, z) => {
      const gx = Math.round(x), gz = Math.round(z);
      if (!inBounds(gx, gz)) return 0.0;
      const r = rampMap.get(`${gx},${gz}`);
      if (r) {
        const lx = x - gx, lz = z - gz; // [-0.5, +0.5]
        const u = Math.max(0, Math.min(1, 0.5 + lx * r.dx + lz * r.dz));
        return r.low_y + (r.high_y - r.low_y) * u;
      }
      return nav.heights[tileIdx(gx, gz)] || 0.0;
    };
    const canStand = (x, z, curY) => {
      const rad = 0.24;
      for (const [ox, oz] of [[-rad, -rad], [rad, -rad], [-rad, rad], [rad, rad], [0, 0]]) {
        const gx = Math.round(x + ox), gz = Math.round(z + oz);
        if (!inBounds(gx, gz)) return false;
        const idx = tileIdx(gx, gz);
        if (!nav.walkable[idx]) return false;
        const th = sampleHeight(x + ox, z + oz);
        if (Math.abs(th - curY) > 0.42) return false;
      }
      return true;
    };
    const bfsPath = (sx, sz, tx, tz) => {
      if (!inBounds(tx, tz) || !nav.walkable[tileIdx(tx, tz)]) return [];
      const startKey = tileIdx(sx, sz), goalKey = tileIdx(tx, tz);
      if (startKey === goalKey) return [];
      const prev = new Int32Array(NW * ND).fill(-1);
      prev[startKey] = startKey;
      const q = [startKey];
      let head = 0;
      while (head < q.length) {
        const cur = q[head++];
        if (cur === goalKey) break;
        const cx = cur % NW, cz = (cur - cx) / NW;
        const ch = nav.heights[cur];
        for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const nx = cx + dx, nz = cz + dz;
          if (!inBounds(nx, nz)) continue;
          const ni = tileIdx(nx, nz);
          if (prev[ni] !== -1 || !nav.walkable[ni]) continue;
          if (Math.abs(nav.heights[ni] - ch) > 0.35) continue;
          prev[ni] = cur;
          q.push(ni);
        }
      }
      if (prev[goalKey] === -1) return [];
      const path = [];
      for (let cur = goalKey; cur !== startKey; cur = prev[cur]) {
        const cx = cur % NW, cz = (cur - cx) / NW;
        path.push({ x: cx, z: cz });
      }
      path.reverse();
      return path;
    };

    // クリック目的地カーソル（光る紅金ボクセルタイル枠）
    const markerGrp = new THREE.Group();
    const mkMat = new THREE.MeshBasicMaterial({ color: 0xff4d6d, transparent: true, opacity: 0.9 });
    const barGeo = new THREE.BoxGeometry(0.92, 0.05, 0.08);
    for (let k = 0; k < 4; k++) {
      const m = new THREE.Mesh(barGeo, mkMat);
      if (k === 0) m.position.set(0, 0.05, -0.44);
      if (k === 1) m.position.set(0, 0.05,  0.44);
      if (k === 2) { m.position.set(-0.44, 0.05, 0); m.rotation.y = Math.PI * 0.5; }
      if (k === 3) { m.position.set( 0.44, 0.05, 0); m.rotation.y = Math.PI * 0.5; }
      markerGrp.add(m);
    }
    markerGrp.visible = false;
    scene.add(markerGrp);

    // ミニマップ描画セットアップ
    const mmWrap = document.getElementById("minimap-wrap");
    const mmCanvas = document.getElementById("minimap");
    const mmCtx = mmCanvas.getContext("2d");
    const coordEl = document.getElementById("coord-readout");
    mmWrap.style.display = "flex";
    const mmScale = mmCanvas.width / NW;
    const MM_COLS = {
      g: "#4c8a56", r: "#b9afa0", w: "#2a7ec2", b: "#a87042",
      s: "#9c3040", p: "#c4b692", f: "#dfba52", h: "#6c9e5c", t: "#264734",
      "0": "#3b6e4c", "1": "#58825a", "2": "#7b8c6e", "3": "#999a8e",
      "4": "#b8bcc4", "5": "#e6eef8", c: "#5a606e", n: "#eef4fc",
    };
    const mmBase = document.createElement("canvas");
    mmBase.width = mmCanvas.width; mmBase.height = mmCanvas.height;
    const mbCtx = mmBase.getContext("2d");
    for (let gz = 0; gz < ND; gz++) {
      for (let gx = 0; gx < NW; gx++) {
        mbCtx.fillStyle = MM_COLS[nav.minimap[tileIdx(gx, gz)]] || "#4c8a56";
        mbCtx.fillRect(gx * mmScale, gz * mmScale, mmScale + 0.5, mmScale + 0.5);
      }
    }

    const keys = new Set();
    let followCam = true;
    let pathQueue = [];
    let actionLock = 0;
    let actionDash = false;
    const pObj = pRunner.obj;
    pObj.position.y = sampleHeight(pObj.position.x, pObj.position.z);

    const switchClip = name => {
      if (pRunner.activeName !== name && pRunner.actions[name]) pRunner.play(name);
    };
    const triggerAction = (clipName, spellPreset = null, isDash = false) => {
      pathQueue = [];
      markerGrp.visible = false;
      if (spellPreset && pRunner.vfx) {
        pRunner.vfx.floorY = pObj.position.y;
        pRunner.vfx.setSpell(spellPreset);
      }
      if (pRunner.actions[clipName]) {
        pRunner.play(clipName);
        actionLock = pRunner.durations[clipName] || 1.2;
        actionDash = isDash;
      }
    };

    const followBtn = document.getElementById("play-follow");
    const overviewBtn = document.getElementById("play-overview");
    followBtn.onclick = () => {
      followCam = !followCam;
      followBtn.classList.toggle("active", followCam);
      if (followCam) {
        target.set(pObj.position.x, pObj.position.y + 0.9, pObj.position.z);
        setView(VIEW.yaw, VIEW.pitch, 1.0);
      }
    };
    overviewBtn.onclick = () => {
      followCam = false;
      followBtn.classList.remove("active");
      target.set(MAP.cx, 0.6, MAP.cz);
      setView(36, 36, 0.42);
    };
    document.getElementById("play-dash").onclick = () => triggerAction(PLAYABLE.dash_clip || "DashCleave", null, true);
    document.getElementById("play-slash").onclick = () => triggerAction(PLAYABLE.skill_clip || "BenitsukiSlash", "benitsuki_slash", false);
    document.getElementById("play-burst").onclick = () => triggerAction(PLAYABLE.skill_clip || "BenitsukiSlash", "oni_burst", false);

    addEventListener("keydown", e => {
      const code = e.code;
      if (["KeyW", "KeyA", "KeyS", "KeyD", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space"].includes(code)) {
        e.preventDefault();
      }
      keys.add(code);
      if (code === "KeyJ" || code === "Space") triggerAction(PLAYABLE.dash_clip || "DashCleave", null, true);
      if (code === "KeyK") triggerAction(PLAYABLE.skill_clip || "BenitsukiSlash", "benitsuki_slash", false);
      if (code === "KeyL") triggerAction(PLAYABLE.skill_clip || "BenitsukiSlash", "oni_burst", false);
    });
    addEventListener("keyup", e => keys.delete(e.code));
    addEventListener("blur", () => keys.clear());

    const setClickGoal = (tx, tz) => {
      const sx = Math.round(pObj.position.x), sz = Math.round(pObj.position.z);
      const path = bfsPath(sx, sz, tx, tz);
      if (path.length > 0) {
        pathQueue = path;
        actionLock = 0;
        const last = path[path.length - 1];
        markerGrp.position.set(last.x, sampleHeight(last.x, last.z), last.z);
        markerGrp.visible = true;
      }
    };

    // 3D画面クリックで目的地へ自動移動（ドラッグ回転と区別）
    const raycaster = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const hitPt = new THREE.Vector3();
    let downX = 0, downY = 0;
    renderer.domElement.addEventListener("pointerdown", e => { downX = e.clientX; downY = e.clientY; });
    renderer.domElement.addEventListener("pointerup", e => {
      if (e.button !== 0) return;
      if (Math.hypot(e.clientX - downX, e.clientY - downY) > 5) return;
      const rect = renderer.domElement.getBoundingClientRect();
      ndc.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(ndc, camera);
      // 標高 3.0 -> 0.0 の順でヒット判定（多段高台・山頂・高所橋も正確にクリック！）
      for (const hTest of [3.0, 2.5, 2.0, 1.5, 1.0, 0.5, 0.0]) {
        const pl = new THREE.Plane(new THREE.Vector3(0, 1, 0), -hTest);
        if (raycaster.ray.intersectPlane(pl, hitPt)) {
          const gx = Math.round(hitPt.x), gz = Math.round(hitPt.z);
          if (inBounds(gx, gz) && nav.walkable[tileIdx(gx, gz)] && Math.abs(nav.heights[tileIdx(gx, gz)] - hTest) <= 0.35) {
            setClickGoal(gx, gz);
            break;
          }
        }
      }
    });

    // ミニマップクリックでも直接移動！
    mmCanvas.addEventListener("click", e => {
      const rect = mmCanvas.getBoundingClientRect();
      const gx = Math.floor(((e.clientX - rect.left) / rect.width) * NW);
      const gz = Math.floor(((e.clientY - rect.top) / rect.height) * ND);
      setClickGoal(gx, gz);
    });

    const camFwd = new THREE.Vector3();
    const camRight = new THREE.Vector3();
    const moveDir = new THREE.Vector3();
    const camDelta = new THREE.Vector3();
    let pulseT = 0;

    playerStep = dt => {
      pulseT += dt;
      let ix = 0, iz = 0;
      if (keys.has("KeyW") || keys.has("ArrowUp")) iz += 1;
      if (keys.has("KeyS") || keys.has("ArrowDown")) iz -= 1;
      if (keys.has("KeyD") || keys.has("ArrowRight")) ix += 1;
      if (keys.has("KeyA") || keys.has("ArrowLeft")) ix -= 1;

      const hasKeyInput = (ix !== 0 || iz !== 0);
      if (hasKeyInput) {
        pathQueue = [];
        markerGrp.visible = false;
        if (actionLock > 0 && actionLock < (pRunner.durations[pRunner.activeName] || 1) * 0.65) actionLock = 0;
      }

      const prevX = pObj.position.x, prevY = pObj.position.y, prevZ = pObj.position.z;
      let moving = false;

      if (actionLock > 0) {
        actionLock -= dt;
        // DashCleave 中の短い前方踏み込み！
        if (actionDash && pRunner.clipTime > 0.38 && pRunner.clipTime < 0.78) {
          const fx = Math.sin(pObj.rotation.y), fz = Math.cos(pObj.rotation.y);
          const nx = pObj.position.x + fx * 3.8 * dt, nz = pObj.position.z + fz * 3.8 * dt;
          if (canStand(nx, nz, pObj.position.y)) { pObj.position.x = nx; pObj.position.z = nz; }
        }
        if (actionLock <= 0) {
          actionLock = 0;
          actionDash = false;
          switchClip(PLAYABLE.idle_clip || "Idle");
        }
      } else {
        const sprint = (keys.has("ShiftLeft") || keys.has("ShiftRight")) ? (PLAYABLE.sprint_mult || 1.55) : 1.0;
        const speed = (PLAYABLE.speed || 4.2) * sprint;
        moveDir.set(0, 0, 0);

        if (hasKeyInput) {
          camera.getWorldDirection(camFwd);
          camFwd.y = 0;
          if (camFwd.lengthSq() < 1e-4) camFwd.set(0, 0, -1);
          camFwd.normalize();
          camRight.set(-camFwd.z, 0, camFwd.x);
          moveDir.addScaledVector(camFwd, iz).addScaledVector(camRight, ix).normalize();
          moving = true;
        } else if (pathQueue.length > 0) {
          const wp = pathQueue[0];
          const dx = wp.x - pObj.position.x, dz = wp.z - pObj.position.z;
          const dist = Math.hypot(dx, dz);
          if (dist < 0.14) {
            pathQueue.shift();
            if (pathQueue.length === 0) markerGrp.visible = false;
          } else {
            moveDir.set(dx / dist, 0, dz / dist);
            moving = true;
          }
        }

        if (moving) {
          const stepX = pObj.position.x + moveDir.x * speed * dt;
          const stepZ = pObj.position.z + moveDir.z * speed * dt;
          if (canStand(stepX, stepZ, pObj.position.y)) {
            pObj.position.x = stepX; pObj.position.z = stepZ;
          } else {
            if (canStand(stepX, pObj.position.z, pObj.position.y)) pObj.position.x = stepX;
            if (canStand(pObj.position.x, stepZ, pObj.position.y)) pObj.position.z = stepZ;
          }
          const wantYaw = Math.atan2(moveDir.x, moveDir.z);
          let diff = wantYaw - pObj.rotation.y;
          while (diff > Math.PI) diff -= Math.PI * 2;
          while (diff < -Math.PI) diff += Math.PI * 2;
          pObj.rotation.y += diff * Math.min(1, dt * 14);
          switchClip(PLAYABLE.walk_clip || "Walk");
        } else {
          switchClip(PLAYABLE.idle_clip || "Idle");
        }
      }

      // 滑らかな標高追従＆VFX床面同期
      const targetY = sampleHeight(pObj.position.x, pObj.position.z);
      pObj.position.y += (targetY - pObj.position.y) * Math.min(1, dt * 18);
      if (pRunner.vfx) pRunner.vfx.floorY = pObj.position.y;

      // 目的地カーソル脈動
      if (markerGrp.visible) {
        const s = 0.94 + 0.08 * Math.sin(pulseT * 6.5);
        markerGrp.scale.set(s, 1, s);
      }

      // 追従カメラ（ユーザーの手動回転・ズームを壊さず滑らかに追う！）
      if (followCam) {
        const desiredX = pObj.position.x, desiredY = pObj.position.y + 0.9, desiredZ = pObj.position.z;
        const lerpF = Math.min(1, dt * 8.5);
        camDelta.set(
          (desiredX - controls.target.x) * lerpF,
          (desiredY - controls.target.y) * lerpF,
          (desiredZ - controls.target.z) * lerpF
        );
        controls.target.add(camDelta);
        camera.position.add(camDelta);
      }

      // ミニマップ＆座標HUD更新
      mmCtx.drawImage(mmBase, 0, 0);
      if (pathQueue.length > 0) {
        mmCtx.strokeStyle = "#ffd66b";
        mmCtx.lineWidth = 1.5;
        mmCtx.beginPath();
        mmCtx.moveTo((pObj.position.x + 0.5) * mmScale, (pObj.position.z + 0.5) * mmScale);
        for (const wp of pathQueue) mmCtx.lineTo((wp.x + 0.5) * mmScale, (wp.z + 0.5) * mmScale);
        mmCtx.stroke();
      }
      const px = (pObj.position.x + 0.5) * mmScale, pz = (pObj.position.z + 0.5) * mmScale;
      mmCtx.fillStyle = "#ff2e4c";
      mmCtx.beginPath(); mmCtx.arc(px, pz, 3.6, 0, Math.PI * 2); mmCtx.fill();
      mmCtx.strokeStyle = "#ffffff"; mmCtx.lineWidth = 1.2; mmCtx.stroke();
      mmCtx.beginPath();
      mmCtx.moveTo(px, pz);
      mmCtx.lineTo(px + Math.sin(pObj.rotation.y) * 6.5, pz + Math.cos(pObj.rotation.y) * 6.5);
      mmCtx.stroke();
      coordEl.textContent = `X:${Math.round(pObj.position.x)} Z:${Math.round(pObj.position.z)} H:${pObj.position.y.toFixed(1)}m`;
    };
  }
}

// ユニット起点リアルタイム被写界深度 (Tilt-Shift DoF) + 空気遠近ポストプロセス
let fxRender = null;
let fxFocusObj = null;
if (enableFx) {
  document.getElementById("fx-group").style.display = "inline-flex";
  if (PLAYABLE) {
    const pr = runners.find(r => r.id === PLAYABLE.unit_id) || runners[0];
    if (pr) fxFocusObj = pr.obj;
  } else if (runners.length > 0) {
    fxFocusObj = runners[0].obj;
  }

  const drawSize = new THREE.Vector2();
  renderer.getDrawingBufferSize(drawSize);
  const rtW = Math.max(2, Math.floor(drawSize.x));
  const rtH = Math.max(2, Math.floor(drawSize.y));
  const depthTex = new THREE.DepthTexture(rtW, rtH, THREE.UnsignedIntType);
  depthTex.minFilter = THREE.NearestFilter;
  depthTex.magFilter = THREE.NearestFilter;
  const sceneRT = new THREE.WebGLRenderTarget(rtW, rtH, {
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    type: THREE.HalfFloatType,
    depthBuffer: true,
    depthTexture: depthTex,
  });

  const postScene = new THREE.Scene();
  const postCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const dofUniforms = {
    tColor: { value: sceneRT.texture },
    tDepth: { value: depthTex },
    uTexel: { value: new THREE.Vector2(1 / rtW, 1 / rtH) },
    uDepthSpan: { value: camera.far - camera.near },
    uFocusDepth: { value: 0.5 },
    uFocusBand: { value: 2.6 },
    uNearRange: { value: 9.5 },
    uFarRange: { value: 14.5 },
    uMaxBlurPx: { value: 4.2 },
    uHazeStrength: { value: 0.16 },
    uHazeColor: { value: new THREE.Color(0x88a8d8) },
  };
  const dofMat = new THREE.ShaderMaterial({
    uniforms: dofUniforms,
    depthTest: false,
    depthWrite: false,
    vertexShader: `
      varying vec2 vUv;
      void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }
    `,
    fragmentShader: `
      precision highp float;
      uniform sampler2D tColor;
      uniform sampler2D tDepth;
      uniform vec2 uTexel;
      uniform float uDepthSpan;
      uniform float uFocusDepth;
      uniform float uFocusBand;
      uniform float uNearRange;
      uniform float uFarRange;
      uniform float uMaxBlurPx;
      uniform float uHazeStrength;
      uniform vec3 uHazeColor;
      varying vec2 vUv;

      float signedMeters(float d) {
        return (d - uFocusDepth) * uDepthSpan;
      }

      float calcCoC(float d) {
        if (d >= 0.9999) return 0.75;
        float dist = signedMeters(d);
        if (dist < -uFocusBand) {
          return clamp((-dist - uFocusBand) / max(0.5, uNearRange), 0.0, 1.0) * 0.92;
        } else if (dist > uFocusBand) {
          return clamp((dist - uFocusBand) / max(0.5, uFarRange), 0.0, 1.0);
        }
        return 0.0;
      }

      void main() {
        vec4 c0 = texture2D(tColor, vUv);
        float d0 = texture2D(tDepth, vUv).r;
        float coc0 = calcCoC(d0);
        vec3 col = c0.rgb;

        if (uMaxBlurPx > 0.05) {
          // 16タップ2重ゴールデンアングルリング（輪郭にじみ防止のDepth-aware重み付き）
          vec2 taps[16];
          taps[0]  = vec2( 0.45,  0.00); taps[1]  = vec2( 0.22,  0.39);
          taps[2]  = vec2(-0.22,  0.39); taps[3]  = vec2(-0.45,  0.00);
          taps[4]  = vec2(-0.22, -0.39); taps[5]  = vec2( 0.22, -0.39);
          taps[6]  = vec2( 1.00,  0.00); taps[7]  = vec2( 0.81,  0.59);
          taps[8]  = vec2( 0.31,  0.95); taps[9]  = vec2(-0.31,  0.95);
          taps[10] = vec2(-0.81,  0.59); taps[11] = vec2(-1.00,  0.00);
          taps[12] = vec2(-0.81, -0.59); taps[13] = vec2(-0.31, -0.95);
          taps[14] = vec2( 0.31, -0.95); taps[15] = vec2( 0.81, -0.59);

          float radius = max(coc0, 0.28) * uMaxBlurPx;
          vec3 acc = col * (1.25 - 0.65 * coc0);
          float wSum = (1.25 - 0.65 * coc0);
          for (int i = 0; i < 16; i++) {
            vec2 suv = clamp(vUv + taps[i] * radius * uTexel, vec2(0.001), vec2(0.999));
            float sd = texture2D(tDepth, suv).r;
            float scoc = calcCoC(sd);
            // 手前ボケは境界へふんわり滲ませ、奥ボケはピント内のイブキ輪郭へ滲ませない！
            float isForeground = step(sd, d0 - 0.0006);
            float bleed = mix(min(coc0, scoc), max(coc0, scoc * 0.85), isForeground);
            float w = smoothstep(0.02, 0.22, bleed) * (i < 6 ? 1.0 : 0.72);
            if (sd >= 0.9999 && d0 < 0.999) w *= 0.25;
            acc += texture2D(tColor, suv).rgb * w;
            wSum += w;
          }
          col = acc / max(0.0001, wSum);
        }

        // 極薄の空気遠近（遠景に青みをわずかに乗せてジオラマ奥行きを強調）
        if (uHazeStrength > 0.001 && d0 < 0.9995) {
          float farDist = max(0.0, signedMeters(d0) - uFocusBand * 1.1);
          float haze = clamp(farDist / 20.0, 0.0, 1.0) * uHazeStrength;
          col = mix(col, uHazeColor, haze);
        }

        gl_FragColor = vec4(col, 1.0);
        #include <colorspace_fragment>
      }
    `,
  });
  const postQuad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), dofMat);
  postQuad.frustumCulled = false;
  postScene.add(postQuad);

  let shadowOn = true;
  const dofBtns = [
    ["dof-off",  0.0],
    ["dof-low",  2.4],
    ["dof-mid",  4.2],
    ["dof-high", 7.6],
  ];
  let dofBasePx = 4.2;
  for (const [id, px] of dofBtns) {
    document.getElementById(id).onclick = () => {
      dofBasePx = px;
      for (const [bid] of dofBtns) document.getElementById(bid).classList.toggle("active", bid === id);
    };
  }
  const hazeBtn = document.getElementById("fx-haze");
  hazeBtn.onclick = () => {
    const next = dofUniforms.uHazeStrength.value <= 0.001;
    dofUniforms.uHazeStrength.value = next ? 0.16 : 0.0;
    hazeBtn.classList.toggle("active", next);
  };
  const shadowBtn = document.getElementById("fx-shadow");
  shadowBtn.onclick = () => {
    shadowOn = !shadowOn;
    renderer.shadowMap.enabled = shadowOn;
    sun.castShadow = shadowOn;
    shadowBtn.classList.toggle("active", shadowOn);
  };

  const focusVec = new THREE.Vector3();
  const resizeRT = () => {
    renderer.getDrawingBufferSize(drawSize);
    const nw = Math.max(2, Math.floor(drawSize.x));
    const nh = Math.max(2, Math.floor(drawSize.y));
    if (sceneRT.width !== nw || sceneRT.height !== nh) {
      sceneRT.setSize(nw, nh);
      dofUniforms.uTexel.value.set(1 / nw, 1 / nh);
    }
  };
  addEventListener("resize", resizeRT);

  fxRender = () => {
    resizeRT();
    // ピント基準点：操作ユニット（イブキ）の胸元へリアルタイム追従！
    if (fxFocusObj) {
      focusVec.set(fxFocusObj.position.x, fxFocusObj.position.y + 0.9, fxFocusObj.position.z);
    } else {
      focusVec.copy(controls.target);
    }
    // リアルタイム太陽シャドウ領域も注目地点へ追従（30×30全域で高精細な影を維持！）
    if (shadowOn) {
      const sx = fxFocusObj ? fxFocusObj.position.x : controls.target.x;
      const sy = fxFocusObj ? fxFocusObj.position.y : 0;
      const sz = fxFocusObj ? fxFocusObj.position.z : controls.target.z;
      sun.target.position.set(sx, sy, sz);
      sun.position.set(sx - 10, sy + 22, sz + 14);
      sun.target.updateMatrixWorld();
    }
    // 全体俯瞰（zoom < 0.65）時はピント帯を広げて見やすく自動調整
    const zoomFactor = Math.max(0.45, Math.min(1.25, camera.zoom));
    dofUniforms.uMaxBlurPx.value = dofBasePx * (camera.zoom < 0.6 ? 0.55 : 1.0);
    dofUniforms.uFocusBand.value = 2.6 / zoomFactor;
    focusVec.project(camera);
    dofUniforms.uFocusDepth.value = focusVec.z * 0.5 + 0.5;

    const needPost = dofUniforms.uMaxBlurPx.value > 0.05 || dofUniforms.uHazeStrength.value > 0.001;
    if (needPost) {
      renderer.setRenderTarget(sceneRT);
      renderer.render(scene, camera);
      renderer.setRenderTarget(null);
      renderer.render(postScene, postCam);
    } else {
      renderer.setRenderTarget(null);
      renderer.render(scene, camera);
    }
  };
}

let lastNow = performance.now();
renderer.setAnimationLoop(now => {
  const dt = Math.min(0.05, Math.max(0.0, (now - lastNow) / 1000));
  lastNow = now;
  if (playerStep) playerStep(dt);
  for (const r of runners) {
    const dur = r.durations[r.activeName] || 1.0;
    r.clipTime = (r.clipTime + dt) % dur;
    r.mixer.setTime(r.clipTime);
    if (r.vfx) r.vfx.step(dt, r.activeName, r.clipTime, dur);
  }
  if (auto) orbit(0.25);
  controls.update();
  if (fxRender) fxRender();
  else renderer.render(scene, camera);
});
</script>
</body>
</html>
"""


def build_viewer_html(scene_dir: Path, title: str, stage_height: int = 520) -> str:
    scene_dir = Path(scene_dir)
    layout = json.loads((scene_dir / "layout.json").read_text(encoding="utf-8"))
    used = {p["asset"] for p in layout["placements"]}
    assets = {}
    for asset in layout["assets"]:
        if asset["id"] not in used:
            continue
        data = (scene_dir / asset["glb"]).read_bytes()  # 無ければ FileNotFoundError
        assets[asset["id"]] = base64.b64encode(data).decode("ascii")
    units = []
    for u in layout.get("units", []):
        data = (scene_dir / u["glb"]).read_bytes()
        units.append({**u, "b64": base64.b64encode(data).decode("ascii")})
    width, depth = layout["width"], layout["depth"]
    map_info = {"width": width, "depth": depth, "cx": (width - 1) / 2, "cz": (depth - 1) / 2}
    placements = [{k: p.get(k, 0) for k in ("asset", "x", "y", "z", "yaw")} for p in layout["placements"]]

    has_vfx = any("vfx" in u for u in units)
    vc = layout.get("viewer", {})
    view_cfg = {
        "bg": vc.get("bg", 0x141724 if has_vfx else 0x1e2432),
        "hemiSky": vc.get("hemi_sky", 0xdce4ff if has_vfx else 0xffffff),
        "hemiGround": vc.get("hemi_ground", 0x3b3550 if has_vfx else 0x8a8fa8),
        "hemiIntensity": vc.get("hemi_intensity", 0.92 if has_vfx else 1.1),
        "sunIntensity": vc.get("sun_intensity", 1.15 if has_vfx else 1.6),
        "rimIntensity": vc.get("rim_intensity", 0.35 if has_vfx else 0.0),
        "tx": vc.get("tx", map_info["cx"]),
        "ty": vc.get("ty", 0.6),
        "tz": vc.get("tz", map_info["cz"]),
        "yaw": vc.get("yaw", 28),
        "pitch": vc.get("pitch", 38),
        "frustum": vc.get("frustum", max(width, depth) * 0.75),
        "zoom": vc.get("zoom", 1.0),
        "warmup": vc.get("warmup", 1.65 if has_vfx else 0.0),
    }
    bg_hex = f"#{view_cfg['bg']:06x}"

    playable_cfg = layout.get("playable", None)
    html = TEMPLATE
    for key, value in (("__ASSETS__", json.dumps(assets)),
                       ("__PLACEMENTS__", json.dumps(placements, ensure_ascii=False)),
                       ("__MAP__", json.dumps(map_info)),
                       ("__UNITS__", json.dumps(units, ensure_ascii=False)),
                       ("__VIEW__", json.dumps(view_cfg)),
                       ("__PLAYABLE__", json.dumps(playable_cfg, ensure_ascii=False)),
                       ("__STAGE_HEIGHT__", str(stage_height)),
                       ("__BG_HEX__", bg_hex),
                       ("__TITLE__", title), ("__V__", THREE_VERSION)):
        html = html.replace(key, value)
    return html


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene-dir", type=Path, default=Path("outputs/srpg_harbor_town_v2"))
    parser.add_argument("--title", default="Harbor Town v2")
    parser.add_argument("--height", type=int, default=520)
    args = parser.parse_args()
    out = args.scene_dir / "viewer.html"
    out.write_text(build_viewer_html(args.scene_dir, args.title, stage_height=args.height), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
