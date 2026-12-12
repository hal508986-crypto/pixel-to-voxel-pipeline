import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { PCG32 } from '/rng.js';
import { enableFlatSkinPalette } from './skin_flat_shader.mjs';

const CATEGORIES = [
  { id: 'hair', label: '髪型', slot: 'hair', icon: '髪' },
  { id: 'face', label: '顔', slot: 'face', icon: '顔' },
  { id: 'upper', label: '上衣', slot: 'upper', icon: '上' },
  { id: 'lower', label: '下衣', slot: 'lower', icon: '下' },
  { id: 'feet', label: '靴', slot: 'feet', icon: '靴' },
  { id: 'headwear', label: '頭装備', slot: 'headwear', icon: '頭' },
  { id: 'back', label: '背中', slot: 'back', icon: '背' },
];
const COLORS = [
  ['Skin', '肌色'], ['Hair', '髪色'], ['Eye', '瞳色'], ['PrimaryCloth', '衣装メイン'],
  ['SecondaryCloth', '衣装サブ'], ['Accent', 'アクセント'], ['Leather', '革'], ['Metal', '金属'],
];
const RATINGS = [
  ['silhouette', 'シルエット'], ['volume', '立体感'], ['visibility', '視認性'],
  ['identity', '個性'], ['harmony', '素材調和'], ['animation', '動作時'],
];
const LABELS = Object.fromEntries(CATEGORIES.map((item) => [item.slot, item.label]));
const $ = (id) => document.getElementById(id);
const state = {
  assets: [], byId: new Map(), catalogRevision: '', presets: [], currentCategory: 'hair',
  parts: {}, colors: {}, defaultColors: {}, lockedSlots: new Set(), colorsLocked: false,
  seed: 202600, jobId: 'villager', selectedAsset: null, mode: 'creator', includeStaged: false,
  activeClip: 'Idle', speed: 1, playing: true, modelItems: [], mixers: [], clipDuration: 0,
  geometryKey: '', npcs: [], reviews: {}, selectedPreset: null, comparison: false,
  paletteTexture: null, skeletonHelpers: [],
};

let scene;
let camera;
let renderer;
let controls;
let loader;
let animationFrame = 0;
let lastFrameTime = 0;
let activePaletteUrl = '';

function toast(message, duration = 2600) {
  const item = document.createElement('div');
  item.className = 'toast';
  item.textContent = message;
  $('toastStack').append(item);
  window.setTimeout(() => item.remove(), duration);
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.method && options.method !== 'GET') {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(path, {
    ...options, headers, credentials: options.credentials || 'same-origin', cache: options.cache || 'no-store',
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try { detail = (await response.json()).detail || detail; } catch { /* response may be plain text */ }
    throw new Error(detail);
  }
  return response;
}

async function jsonApi(path, method = 'GET', body) {
  const response = await api(path, { method, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
  return response.json();
}

function initScene() {
  const canvas = $('viewport');
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x18222c);
  camera = new THREE.PerspectiveCamera(32, 1, 0.01, 100);
  camera.position.set(3.1, 2.7, 3.6);
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: 'low-power' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;
  renderer.setClearColor(0x18222c, 1);
  controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.enablePan = true;
  controls.minDistance = 1.25;
  controls.maxDistance = 14;
  controls.target.set(0, 0.82, 0);
  controls.update();
  loader = new GLTFLoader();

  const hemi = new THREE.HemisphereLight(0xdbe8ee, 0x343b42, 2.2);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xffe7cf, 2.6);
  key.position.set(-3.4, 6.2, 4.3);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0x9ec9e3, 0.8);
  fill.position.set(4, 2.7, -3);
  scene.add(fill);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(40, 40), new THREE.MeshStandardMaterial({ color: 0x303b40, roughness: 1 }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.015;
  scene.add(floor);
  const grid = new THREE.GridHelper(20, 40, 0x62716f, 0x3c4a4d);
  grid.position.y = 0.001;
  scene.add(grid);

  const resize = () => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    renderer.setSize(rect.width, rect.height, false);
    camera.aspect = rect.width / rect.height;
    camera.updateProjectionMatrix();
  };
  new ResizeObserver(resize).observe(canvas.parentElement);
  window.addEventListener('resize', resize, { passive: true });
  document.addEventListener('visibilitychange', () => { lastFrameTime = 0; });
  canvas.addEventListener('webglcontextlost', (event) => {
    event.preventDefault();
    cancelAnimationFrame(animationFrame);
    $('viewportMessage').textContent = 'WebGLを復旧しています…';
    $('viewportMessage').classList.remove('hidden');
  });
  canvas.addEventListener('webglcontextrestored', async () => {
    toast('3D表示を復旧しました');
    initScene();
    await composeCurrent().catch((error) => toast(error.message));
  });
  resize();
  animate();
}

function animate(now = performance.now()) {
  animationFrame = requestAnimationFrame(animate);
  const delta = lastFrameTime ? Math.min((now - lastFrameTime) / 1000, 0.05) : 0;
  lastFrameTime = now;
  if (state.playing) {
    for (const mixer of state.mixers) mixer.update(delta * state.speed);
    if (state.mixers.length && state.clipDuration > 0) {
      const time = state.mixers[0].time % state.clipDuration;
      $('timeline').value = String(Math.round((time / state.clipDuration) * 1000));
    }
  }
  controls?.update();
  renderer?.render(scene, camera);
  const info = renderer?.info?.render;
  if (info) $('renderStats').textContent = `${info.triangles.toLocaleString()} tris · ${info.calls} draw`;
}

function setCamera(view) {
  const positions = {
    front: [0, 1.55, 4.7], side: [4.7, 1.55, 0], back: [0, 1.55, -4.7], quarter: [3.3, 2.7, 3.6],
  };
  camera.position.set(...positions[view]);
  controls.target.set(0, 0.82, 0);
  controls.update();
  document.querySelectorAll('[data-camera]').forEach((button) => button.classList.toggle('active', button.dataset.camera === view));
}

async function loadModels(models) {
  state.mixers.forEach((mixer) => mixer.stopAllAction());
  for (const item of state.modelItems) scene.remove(item.group);
  for (const helper of state.skeletonHelpers) scene.remove(helper);
  state.modelItems = [];
  state.mixers = [];
  state.skeletonHelpers = [];
  $('downloadGlb').classList.add('disabled');
  $('viewportMessage').textContent = '正式合成器でモデルを準備しています…';
  $('viewportMessage').classList.remove('hidden');

  const loaded = await Promise.all(models.map((spec) => new Promise((resolve, reject) => {
    loader.load(spec.url, (gltf) => resolve({ ...spec, gltf }), undefined, reject);
  })));
  let duration = 0;
  for (const item of loaded) {
    const group = new THREE.Group();
    group.add(item.gltf.scene);
    const bounds = new THREE.Box3().setFromObject(item.gltf.scene);
    const center = bounds.getCenter(new THREE.Vector3());
    const bottom = bounds.min.y;
    item.gltf.scene.position.x -= center.x;
    item.gltf.scene.position.z -= center.z;
    item.gltf.scene.position.y -= bottom;
    group.position.x = item.offsetX || 0;
    scene.add(group);
    const helper = new THREE.SkeletonHelper(item.gltf.scene);
    helper.visible = $('showBones').checked;
    helper.material.linewidth = 2;
    scene.add(helper);
    item.gltf.scene.traverse((node) => {
      if (!node.isMesh) return;
      for (const material of (Array.isArray(node.material) ? node.material : [node.material])) {
        enableFlatSkinPalette(material);
        material.wireframe = $('wireframeToggle').checked;
      }
    });
    state.skeletonHelpers.push(helper);
    const mixer = new THREE.AnimationMixer(item.gltf.scene);
    const clip = findClip(item.gltf.animations, state.activeClip) || item.gltf.animations[0];
    if (clip) {
      const action = mixer.clipAction(clip);
      if (state.activeClip === 'Jump') {
        action.setLoop(THREE.LoopOnce, 1);
        action.clampWhenFinished = true;
      } else {
        action.setLoop(THREE.LoopRepeat, Infinity);
      }
      action.timeScale = state.speed;
      action.play();
      mixer.addEventListener('finished', () => {
        if (state.activeClip === 'Jump') {
          state.playing = false;
          $('playAnimation').textContent = '▶';
        }
      });
      duration = clip.duration;
    }
    state.mixers.push(mixer);
    state.modelItems.push({ group, gltf: item.gltf, mixer, helper, cacheName: item.cacheName });
  }
  state.clipDuration = duration || 1;
  state.playing = true;
  $('playAnimation').textContent = 'Ⅱ';
  $('timeline').value = '0';
  $('viewportMessage').classList.add('hidden');
  if (loaded.length === 1 && loaded[0].cacheName) {
    $('downloadGlb').href = `/api/export/${loaded[0].cacheName}`;
    $('downloadGlb').classList.remove('disabled');
  }
  await updatePalette();
}

function findClip(clips, wanted) {
  return clips.find((clip) => clip.name.toLowerCase() === wanted.toLowerCase())
    || clips.find((clip) => clip.name.toLowerCase().includes(wanted.toLowerCase()));
}

async function loadCatalog() {
  const data = await jsonApi(`/api/catalog?include_staged=${state.includeStaged}`);
  state.assets = data.assets;
  state.byId = new Map(state.assets.map((asset) => [asset.asset_id, asset]));
  state.catalogRevision = data.catalog_revision;
  $('catalogRevision').textContent = `${state.catalogRevision} · ${state.assets.length}素材`;
  $('catalogRevision').title = state.catalogRevision;
  state.presets = await jsonApi('/api/presets');
  state.reviews = (await jsonApi('/api/reviews')).assets || {};
  renderPresets();
  renderJobs();
  renderCategories();
  renderSlotSummary();
  renderAssetGrid();
  renderComparisonOptions();
  renderSavedCharacters();
  if (!$('qualityPanel').querySelector('.asset-detail h2')) selectQualityAsset(state.assets[0]?.asset_id);
}

function renderPresets() {
  const select = $('presetSelect');
  const previous = select.value;
  select.replaceChildren(new Option('選択…', ''));
  for (const preset of state.presets) select.add(new Option(preset.display_name, preset.preset_id));
  if (previous) select.value = previous;
}

function renderJobs() {
  const jobs = [...new Set(state.presets.map((preset) => preset.preset_id.replace('preset_m1_', '')))];
  const label = { villager: '村人', farmer: '農民', merchant: '商人', artisan: '職人', traveler: '旅人', adventurer: '冒険者', guard: '衛兵', cleric: '僧職' };
  for (const id of ['jobSelect', 'npcJob']) {
    const select = $(id);
    const current = select.value;
    select.replaceChildren(new Option('おまかせ', ''));
    for (const job of jobs) select.add(new Option(label[job] || job, job));
    if (current) select.value = current;
  }
  const pack = $('randomPack');
  const previousPack = pack.value;
  pack.replaceChildren(new Option('全カタログ', ''));
  for (const packId of [...new Set(state.assets.map((item) => item.pack_id))].sort()) {
    const rows = state.assets.filter((item) => item.pack_id === packId);
    pack.add(new Option(`${packId}（${rows.length}素材）`, packId));
  }
  if (previousPack) pack.value = previousPack;
}

function renderCategories() {
  const host = $('categoryTabs');
  host.replaceChildren();
  for (const category of CATEGORIES) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = state.currentCategory === category.id ? 'active' : '';
    button.textContent = `${category.icon} ${category.label}`;
    button.addEventListener('click', () => {
      state.currentCategory = category.id;
      renderCategories();
      renderAssetGrid();
      renderComparisonOptions();
    });
    host.append(button);
  }
  $('categoryTitle').textContent = CATEGORIES.find((item) => item.id === state.currentCategory)?.label || '素材';
}

function conflictsWithSelected(asset) {
  const incompatible = new Set(asset.incompatible_with || []);
  for (const selected of Object.values(state.parts)) {
    if (!selected) continue;
    const other = state.byId.get(selected);
    if (incompatible.has(selected) || (other?.incompatible_with || []).includes(asset.asset_id)) return true;
  }
  return false;
}

function renderAssetGrid() {
  const host = $('assetGrid');
  host.replaceChildren();
  const category = CATEGORIES.find((item) => item.id === state.currentCategory);
  const query = $('assetSearch').value.trim().toLowerCase();
  const rows = state.assets.filter((asset) => asset.slot === category.slot && (!query || `${asset.asset_id} ${asset.display_name}`.toLowerCase().includes(query)));
  $('assetCount').textContent = `${rows.length}素材`;
  const remove = document.createElement('button');
  remove.className = `asset-card ${!state.parts[category.slot] ? 'selected' : ''}`;
  remove.innerHTML = '<span class="empty-thumbnail">−</span><strong>取り外す</strong><small>装備なし</small>';
  remove.addEventListener('click', () => {
    state.parts[category.slot] = null;
    renderSlotSummary(); renderAssetGrid(); composeAndRender();
  });
  host.append(remove);
  for (const asset of rows) {
    const button = document.createElement('button');
    const incompatible = conflictsWithSelected(asset);
    button.className = `asset-card ${state.parts[category.slot] === asset.asset_id ? 'selected' : ''} ${incompatible ? 'incompatible' : ''}`;
    button.title = incompatible ? '現在の装備と互換性がありません' : `${asset.display_name} · ${asset.asset_id}`;
    const badge = document.createElement('span');
    badge.className = `asset-badge ${asset.lifecycle_state === 'staged' ? 'staged' : ''}`;
    badge.textContent = asset.pack_id === 'masspack_m1' ? 'M1' : asset.lifecycle_state === 'staged' ? '確認待ち' : 'P2';
    const image = document.createElement('img');
    image.src = asset.thumbnail_url;
    image.loading = 'lazy';
    image.decoding = 'async';
    image.alt = '';
    const title = document.createElement('strong'); title.textContent = asset.display_name;
    const id = document.createElement('small'); id.textContent = asset.asset_id;
    button.append(badge, image, title, id);
    button.disabled = incompatible;
    button.addEventListener('click', () => {
      state.parts[category.slot] = asset.asset_id;
      state.selectedAsset = asset.asset_id;
      renderSlotSummary(); renderAssetGrid(); composeAndRender();
      if (state.mode === 'quality') selectQualityAsset(asset.asset_id);
    });
    host.append(button);
  }
}

function renderSlotSummary() {
  const host = $('slotSummary'); host.replaceChildren();
  for (const category of CATEGORIES) {
    const aid = state.parts[category.slot] || null;
    const entry = aid ? state.byId.get(aid) : null;
    const chip = document.createElement('div');
    chip.className = `slot-chip ${state.lockedSlots.has(category.slot) ? 'locked' : ''}`;
    const text = document.createElement('span'); text.textContent = `${category.label}: ${entry?.display_name || 'なし'}`;
    const pin = document.createElement('span'); pin.className = 'pin'; pin.title = '再抽選時に固定'; pin.textContent = state.lockedSlots.has(category.slot) ? '◆' : '◇';
    pin.addEventListener('click', () => {
      if (state.lockedSlots.has(category.slot)) state.lockedSlots.delete(category.slot); else state.lockedSlots.add(category.slot);
      renderSlotSummary();
    });
    chip.append(text, pin); host.append(chip);
  }
}

function buildColorControls() {
  const host = $('colorGrid'); host.replaceChildren();
  const defaults = {
    Skin: '#F2CEB4', Hair: '#5A3C39', Eye: '#6251A3', PrimaryCloth: '#547C75',
    SecondaryCloth: '#D0B98B', Accent: '#D6A640', Leather: '#70482E', Metal: '#A9B4BD',
  };
  state.defaultColors = { ...defaults };
  state.colors = { ...defaults };
  for (const [key, label] of COLORS) {
    const wrap = document.createElement('label'); wrap.className = 'color-item';
    const input = document.createElement('input'); input.type = 'color'; input.value = state.colors[key]; input.setAttribute('aria-label', label);
    const text = document.createElement('span'); text.textContent = label;
    input.addEventListener('input', () => {
      state.colors[key] = input.value.toUpperCase();
      updatePalette().catch((error) => toast(error.message));
    });
    wrap.append(input, text); host.append(wrap);
  }
}

async function applyPaletteTexture(url) {
  const image = await new Promise((resolve, reject) => new THREE.TextureLoader().load(url, resolve, undefined, reject));
  image.magFilter = THREE.NearestFilter;
  image.minFilter = THREE.NearestFilter;
  image.wrapS = THREE.ClampToEdgeWrapping;
  image.wrapT = THREE.ClampToEdgeWrapping;
  image.colorSpace = THREE.SRGBColorSpace;
  image.generateMipmaps = false;
  image.needsUpdate = true;
  if (state.paletteTexture) state.paletteTexture.dispose();
  state.paletteTexture = image;
  for (const item of state.modelItems) {
    item.gltf.scene.traverse((node) => {
      if (!node.isMesh) return;
      const materials = Array.isArray(node.material) ? node.material : [node.material];
      for (const material of materials) {
        if (!material.map) continue;
        const imageData = material.map.image;
        if (imageData && imageData.width === 256 && imageData.height === 1) {
          material.map = image;
          material.needsUpdate = true;
        }
      }
    });
  }
}

async function updatePalette() {
  const response = await api('/api/palette.png', { method: 'POST', body: JSON.stringify({ colors: state.colors }) });
  const blob = await response.blob();
  const nextUrl = URL.createObjectURL(blob);
  if (activePaletteUrl) URL.revokeObjectURL(activePaletteUrl);
  activePaletteUrl = nextUrl;
  if (state.modelItems.length) await applyPaletteTexture(nextUrl);
}

async function composeCurrent() {
  const response = await jsonApi('/api/compose', 'POST', { parts: state.parts, colors: {} });
  state.geometryKey = response.geometry_key;
  const fileName = response.glb_url.split('/').pop();
  await loadModels([{ url: response.glb_url, cacheName: fileName }]);
  return response;
}

async function composeAndRender() {
  try { await composeCurrent(); }
  catch (error) { toast(`合成できませんでした: ${error.message}`, 5000); }
}

function renderColorValues() {
  $('colorGrid').querySelectorAll('input[type=color]').forEach((input, index) => {
    input.value = state.colors[COLORS[index][0]] || state.defaultColors[COLORS[index][0]];
  });
}

function applyPreset(presetId, { compose = true } = {}) {
  const preset = state.presets.find((item) => item.preset_id === presetId);
  if (!preset) return;
  state.parts = Object.fromEntries(CATEGORIES.map((item) => [item.slot, preset.parts[item.slot] || null]));
  state.colors = { ...state.defaultColors, ...preset.colors };
  state.seed = 202600;
  state.lockedSlots.clear();
  $('seedInput').value = String(state.seed);
  $('jobSelect').value = presetId.replace('preset_m1_', '');
  renderColorValues(); renderSlotSummary(); renderAssetGrid();
  if (compose) composeAndRender();
}

async function randomize({ reroll = false, job = $('jobSelect').value } = {}) {
  const seed = Number($('seedInput').value || 0);
  state.seed = seed;
  const locked = {};
  if (reroll) for (const slot of state.lockedSlots) locked[slot] = state.parts[slot] || null;
  try {
    const result = await jsonApi('/api/random', 'POST', {
      seed, job_id: job || null, pack_id: $('randomPack').value || null,
      new_only: $('newOnly').checked, locked_parts: locked,
    });
    state.parts = Object.fromEntries(CATEGORIES.map((item) => [item.slot, result.parts[item.slot] || null]));
    if (!state.colorsLocked) state.colors = { ...state.defaultColors, ...result.colors };
    state.jobId = result.job_id;
    $('seedInput').value = String(result.seed);
    renderColorValues(); renderSlotSummary(); renderAssetGrid();
    await composeCurrent();
    toast(`シード ${result.seed} · ${result.job_display_name} · PCG32`);
  } catch (error) { toast(`生成に失敗しました: ${error.message}`, 5000); }
}

function currentDefinition() {
  const partRevisions = {};
  for (const aid of Object.values(state.parts)) if (aid && state.byId.has(aid)) partRevisions[aid] = state.byId.get(aid).revision;
  return {
    schema_version: 'character_definition_v1', catalog_revision: state.catalogRevision,
    generator_version: 'npc_gen_p2.1.0_pcg32', seed: state.seed, job_id: state.jobId,
    parts: { ...state.parts }, part_revisions: partRevisions, colors: { ...state.colors },
  };
}

function downloadText(name, value, type = 'application/json') {
  const blob = new Blob([value], { type: `${type};charset=utf-8` });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob); link.download = name; link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1200);
}

function selectMode(mode) {
  state.mode = mode;
  document.querySelectorAll('.mode-tab').forEach((button) => button.classList.toggle('active', button.dataset.mode === mode));
  document.querySelectorAll('.panel-section').forEach((section) => section.classList.toggle('active', section.id === `${mode}Panel`));
  if (mode === 'quality' && !state.selectedAsset) selectQualityAsset(state.assets[0]?.asset_id);
}

function renderComparisonOptions() {
  const entries = state.assets.filter((entry) => entry.slot === CATEGORIES.find((item) => item.id === state.currentCategory)?.slot);
  for (const id of ['compareA', 'compareB', 'compareC']) {
    const select = $(id); const previous = select.value;
    select.replaceChildren();
    for (const entry of entries) select.add(new Option(`${entry.display_name} · ${entry.asset_id}`, entry.asset_id));
    if (previous && state.byId.has(previous)) select.value = previous;
  }
  if ($('compareA').options.length && !$('compareA').value) $('compareA').selectedIndex = 0;
  if ($('compareB').options.length > 1 && !$('compareB').value) $('compareB').selectedIndex = 1;
  if ($('compareC').options.length > 2 && !$('compareC').value) $('compareC').selectedIndex = 2;
}

function renderRatingInputs(values = {}) {
  const host = $('ratingGrid'); host.replaceChildren();
  for (const [key, label] of RATINGS) {
    const wrap = document.createElement('label');
    const title = document.createElement('span'); title.textContent = label;
    const select = document.createElement('select'); select.dataset.rating = key;
    select.add(new Option('未評価', '0'));
    for (let value = 1; value <= 5; value++) select.add(new Option(`${value} / 5`, String(value)));
    select.value = String(values[key] || 0);
    wrap.append(title, select); host.append(wrap);
  }
}

async function selectQualityAsset(assetId) {
  const asset = state.byId.get(assetId);
  if (!asset) return;
  state.selectedAsset = assetId;
  const detail = await jsonApi(`/api/assets/${encodeURIComponent(assetId)}`);
  const host = $('assetDetail'); host.replaceChildren();
  const image = document.createElement('img'); image.src = asset.thumbnail_url; image.alt = `${asset.display_name} silhouette`;
  const body = document.createElement('div');
  const title = document.createElement('h2'); title.textContent = asset.display_name;
  const code = document.createElement('code'); code.textContent = asset.asset_id;
  const p1 = document.createElement('p'); p1.textContent = `${asset.pack_id} · ${asset.slot} · ${asset.compose_mode} · priority ${asset.priority}`;
  const stats = document.createElement('p'); stats.textContent = `revision ${asset.revision} · ${asset.stats?.voxels ?? 0} voxel · ${asset.stats?.hide_mask_voxels ?? 0} hide`;
  const compatibility = document.createElement('p'); compatibility.textContent = `非互換: ${(asset.incompatible_with || []).join(', ') || 'なし'}`;
  body.append(title, code, p1, stats, compatibility);
  if (detail.spec?.params) {
    const params = document.createElement('p'); params.textContent = `生成パラメータ: ${JSON.stringify(detail.spec.params)}`; body.append(params);
  }
  host.append(image, body);
  const review = state.reviews[assetId] || {};
  $('reviewState').value = review.state || 'unreviewed';
  $('reviewComment').value = review.comment || '';
  const audit = document.createElement('p');
  audit.textContent = `動的監査: ${{ passed: '合格', warning: '警告あり', error: 'エラーあり', unknown: '未実施' }[asset.audit_status] || '未実施'}`;
  body.append(audit);
  renderRatingInputs(review.scores || {});
  $('qualityFilter').value = $('qualityFilter').value || 'all';
  renderComparisonOptions();
}

function nextUnreviewed(direction = 1) {
  const filter = $('qualityFilter').value;
  let entries = state.assets;
  if (filter === 'masspack_m1' || filter === 'p2_baseline') entries = entries.filter((item) => item.pack_id === filter);
  if (filter === 'unreviewed') entries = entries.filter((item) => !(state.reviews[item.asset_id]?.checked));
  if (filter === 'errors') entries = entries.filter((item) => ['error', 'warning'].includes(item.audit_status));
  const index = entries.findIndex((item) => item.asset_id === state.selectedAsset);
  const next = entries[(index + direction + entries.length) % entries.length];
  if (next) selectQualityAsset(next.asset_id);
}

async function saveReview() {
  if (!state.selectedAsset) return;
  const scores = {};
  document.querySelectorAll('[data-rating]').forEach((select) => { if (Number(select.value)) scores[select.dataset.rating] = Number(select.value); });
  try {
    const review = await jsonApi(`/api/reviews/${encodeURIComponent(state.selectedAsset)}`, 'PUT', {
      state: $('reviewState').value, comment: $('reviewComment').value, scores, checked: true,
    });
    state.reviews[state.selectedAsset] = review;
    toast('レビューを保存しました');
    renderAssetGrid();
  } catch (error) { toast(error.message); }
}

function partsForComparison(assetId) {
  const asset = state.byId.get(assetId);
  const parts = { ...state.parts };
  for (const category of CATEGORIES) if (category.slot === asset.slot) parts[category.slot] = assetId;
  return parts;
}

async function compareAssets() {
  try {
    const ids = [...new Set([$('compareA').value, $('compareB').value, $('compareC').value].filter(Boolean))];
    if (ids.length < 2) throw new Error('比較する素材を2つ以上選んでください');
    const results = await Promise.all(ids.map((assetId) => jsonApi('/api/compose', 'POST', { parts: partsForComparison(assetId), colors: {} })));
    const files = results.map((result) => result.glb_url.split('/').pop());
    state.comparison = true;
    const offsets = ids.length === 2 ? [-0.78, 0.78] : [-1.4, 0, 1.4];
    await loadModels(results.map((result, index) => ({ url: result.glb_url, cacheName: files[index], offsetX: offsets[index] })));
    $('downloadGlb').classList.add('disabled');
    toast(`${ids.length}素材を同期表示しています`);
  } catch (error) { toast(error.message, 4500); }
}

function captureScaleSheet() {
  if (!renderer?.domElement) return;
  const source = renderer.domElement;
  const sizes = [64, 96, 128];
  const aspect = source.width / Math.max(1, source.height);
  const heights = sizes.map((width) => Math.max(1, Math.round(width / aspect)));
  const gap = 12; const labelHeight = 22;
  const canvas = document.createElement('canvas');
  canvas.width = sizes.reduce((sum, width) => sum + width, 0) + gap * (sizes.length - 1);
  canvas.height = Math.max(...heights) + labelHeight;
  const context = canvas.getContext('2d');
  context.fillStyle = '#10161d'; context.fillRect(0, 0, canvas.width, canvas.height);
  context.font = '12px sans-serif'; context.fillStyle = '#eef2f4'; context.textBaseline = 'top';
  let x = 0;
  sizes.forEach((width, index) => {
    context.fillText(`${width}px`, x, 2);
    context.imageSmoothingEnabled = false;
    context.drawImage(source, x, labelHeight, width, heights[index]);
    x += width + gap;
  });
  const link = document.createElement('a');
  link.download = `character_compare_64_96_128_${Date.now()}.png`;
  link.href = canvas.toDataURL('image/png'); link.click();
}

async function renderSavedCharacters() {
  try {
    const data = await jsonApi('/api/characters');
    const select = $('savedCharacters'); select.replaceChildren(new Option('保存済キャラクター', ''));
    for (const character of data) select.add(new Option(character.name, character.name));
    select._characters = data;
  } catch { /* read-only mode still permits local JSON import */ }
}

async function generateCrowd() {
  const count = Number($('npcCount').value);
  const baseSeed = Number($('npcSeed').value || 0);
  const limit = Number($('archetypeLimit').value);
  const job = $('npcJob').value;
  const host = $('crowdGrid'); host.replaceChildren();
  $('crowdSummary').textContent = '決定論的なNPCを生成しています…';
  const button = $('generateCrowd'); button.disabled = true;
  const rows = [];
  const signatures = new Map();
  try {
    for (let index = 0; index < count; index++) {
      const npc = await jsonApi('/api/random', 'POST', {
        seed: baseSeed + index, job_id: job || null, pack_id: $('randomPack').value || null,
        new_only: $('crowdNewOnly').checked, locked_parts: {},
      });
      const signature = CATEGORIES.map((category) => npc.parts[category.slot] || '').join('|');
      if (!signatures.has(signature) && (!limit || signatures.size < limit)) signatures.set(signature, npc);
      if (limit && !signatures.has(signature) && signatures.size >= limit) {
        const rng = new PCG32(baseSeed + index);
        const shapes = [...signatures.values()].slice(0, limit);
        const chosen = shapes[rng.nextBounded(shapes.length)];
        npc.parts = { ...chosen.parts };
        npc.shape_reused = true;
      }
      rows.push(npc);
    }
    state.npcs = rows;
    const unique = new Set(rows.map((npc) => CATEGORIES.map((category) => npc.parts[category.slot] || '').join('|'))).size;
    $('crowdSummary').textContent = `${rows.length}人 · 形状組み合わせ ${unique}種 · シード ${baseSeed}〜${baseSeed + count - 1}`;
    for (const npc of rows) {
      const card = document.createElement('button'); card.className = 'npc-card';
      const title = document.createElement('strong'); title.textContent = `${npc.job_display_name} · ${npc.npc_id}`;
      const seed = document.createElement('small'); seed.textContent = `seed ${npc.seed}${npc.shape_reused ? ' · 形状再利用' : ''}`;
      const parts = document.createElement('div'); parts.className = 'npc-parts';
      parts.textContent = `顔 ${npc.parts.face || '—'} · 髪 ${npc.parts.hair || '—'} · 上衣 ${npc.parts.upper || '—'} · 頭 ${npc.parts.headwear || '—'}`;
      const thumbs = document.createElement('div'); thumbs.className = 'npc-thumb-row';
      for (const aid of [npc.parts.hair, npc.parts.upper, npc.parts.headwear]) {
        const asset = aid && state.byId.get(aid);
        if (asset) {
          const image = document.createElement('img'); image.src = asset.thumbnail_url; image.loading = 'lazy'; image.alt = '';
          thumbs.append(image);
        }
      }
      card.append(title, seed, thumbs, parts);
      card.addEventListener('click', async () => {
        state.parts = { ...npc.parts }; state.colors = { ...state.defaultColors, ...npc.colors };
        state.seed = npc.seed; state.jobId = npc.job_id; $('seedInput').value = String(npc.seed);
        renderColorValues(); renderSlotSummary(); renderAssetGrid();
        selectMode('creator'); await composeCurrent();
      });
      host.append(card);
    }
  } catch (error) {
    $('crowdSummary').textContent = `生成を中断しました: ${error.message}`;
  } finally { button.disabled = false; }
}

function wireEvents() {
  $('reloadCatalog').addEventListener('click', () => loadCatalog().then(() => toast('カタログを再読み込みしました')).catch((error) => toast(error.message)));
  $('includeStaged').addEventListener('change', async (event) => {
    state.includeStaged = event.target.checked;
    try { await loadCatalog(); } catch (error) { toast(error.message); }
  });
  document.querySelectorAll('.mode-tab').forEach((button) => button.addEventListener('click', () => selectMode(button.dataset.mode)));
  document.querySelectorAll('[data-camera]').forEach((button) => button.addEventListener('click', () => setCamera(button.dataset.camera)));
  $('resetCamera').addEventListener('click', () => setCamera('quarter'));
  $('assetSearch').addEventListener('input', renderAssetGrid);
  $('applyPreset').addEventListener('click', () => applyPreset($('presetSelect').value));
  $('presetSelect').addEventListener('change', (event) => { if (event.target.value) applyPreset(event.target.value); });
  $('randomize').addEventListener('click', () => randomize());
  $('rerollUnlocked').addEventListener('click', () => randomize({ reroll: true }));
  $('resetCharacter').addEventListener('click', () => applyPreset('preset_m1_villager'));
  $('lockColors').addEventListener('change', (event) => { state.colorsLocked = event.target.checked; });
  $('resetColors').addEventListener('click', () => { state.colors = { ...state.defaultColors }; renderColorValues(); updatePalette().catch((error) => toast(error.message)); });
  $('randomColors').addEventListener('click', async () => {
    try {
      const result = await jsonApi('/api/random', 'POST', { seed: state.seed + 1, job_id: state.jobId, locked_parts: state.parts });
      state.colors = { ...state.defaultColors, ...result.colors }; renderColorValues(); await updatePalette();
    } catch (error) { toast(error.message); }
  });
  $('saveDefinition').addEventListener('click', async () => {
    const name = window.prompt('キャラクター名を入力してください'); if (!name) return;
    try { await jsonApi('/api/characters', 'POST', { name, definition: currentDefinition() }); await renderSavedCharacters(); toast('キャラクター定義を保存しました'); }
    catch (error) { toast(error.message); }
  });
  $('downloadDefinition').addEventListener('click', () => downloadText(`character_${state.seed}.json`, JSON.stringify(currentDefinition(), null, 2)));
  $('loadDefinition').addEventListener('change', async (event) => {
    const file = event.target.files?.[0]; if (!file) return;
    try { const data = JSON.parse(await file.text()); applyDefinition(data); toast('キャラクター定義を読み込みました'); }
    catch (error) { toast(`JSONを読み込めません: ${error.message}`); }
    event.target.value = '';
  });
  $('loadSavedCharacter').addEventListener('click', () => {
    const row = $('savedCharacters')._characters?.find((item) => item.name === $('savedCharacters').value);
    if (row) { applyDefinition(row.definition); toast(`${row.name}を読み込みました`); }
  });
  $('saveReview').addEventListener('click', saveReview);
  $('prevAsset').addEventListener('click', () => nextUnreviewed(-1));
  $('nextAsset').addEventListener('click', () => nextUnreviewed(1));
  $('qualityFilter').addEventListener('change', () => nextUnreviewed(1));
  $('compareAssets').addEventListener('click', compareAssets);
  $('captureCompare').addEventListener('click', captureScaleSheet);
  $('wireframeToggle').addEventListener('change', (event) => {
    for (const item of state.modelItems) item.gltf.scene.traverse((node) => {
      if (!node.isMesh) return;
      for (const material of (Array.isArray(node.material) ? node.material : [node.material])) {
        material.wireframe = event.target.checked;
      }
    });
  });
  $('downloadReviews').addEventListener('click', async () => {
    const data = await jsonApi('/api/reviews');
    downloadText('character_creator_reviews.json', JSON.stringify(data, null, 2));
  });
  $('generateCrowd').addEventListener('click', generateCrowd);
  $('playAnimation').addEventListener('click', () => {
    state.playing = !state.playing; $('playAnimation').textContent = state.playing ? 'Ⅱ' : '▶';
  });
  $('animationSpeed').addEventListener('change', (event) => {
    state.speed = Number(event.target.value);
    for (const mixer of state.mixers) for (const action of mixer._actions) action.timeScale = state.speed;
  });
  $('timeline').addEventListener('input', () => {
    for (const mixer of state.mixers) mixer.setTime((Number($('timeline').value) / 1000) * state.clipDuration);
  });
  $('prevFrame').addEventListener('click', () => seekFrame(-1));
  $('nextFrame').addEventListener('click', () => seekFrame(1));
  $('showBones').addEventListener('change', (event) => state.skeletonHelpers.forEach((helper) => { helper.visible = event.target.checked; }));
}

function seekFrame(direction) {
  if (!state.clipDuration) return;
  const fps = 24;
  const current = (Number($('timeline').value) / 1000) * state.clipDuration;
  const next = Math.max(0, Math.min(state.clipDuration, current + direction / fps));
  for (const mixer of state.mixers) mixer.setTime(next);
  $('timeline').value = String(Math.round((next / state.clipDuration) * 1000));
  state.playing = false; $('playAnimation').textContent = '▶';
}

function applyDefinition(input) {
  const definition = input.definition || input;
  if (!definition.parts || typeof definition.parts !== 'object') throw new Error('parts slot map is missing');
  for (const [slot, aid] of Object.entries(definition.parts)) {
    if (aid && (!state.byId.has(aid) || state.byId.get(aid).slot !== slot)) throw new Error(`素材IDまたはslotが不正です: ${aid}`);
  }
  state.parts = Object.fromEntries(CATEGORIES.map((item) => [item.slot, definition.parts[item.slot] || null]));
  state.colors = { ...state.defaultColors, ...(definition.colors || {}) };
  state.seed = Number(definition.seed || 0); state.jobId = definition.job_id || 'villager';
  $('seedInput').value = String(state.seed); $('jobSelect').value = state.jobId;
  renderColorValues(); renderSlotSummary(); renderAssetGrid(); composeAndRender();
}

function renderAnimationButtons() {
  const host = $('animationButtons'); host.replaceChildren();
  for (const clip of ['Idle', 'Walk', 'Dash', 'Jump']) {
    const button = document.createElement('button');
    button.className = clip === state.activeClip ? 'active' : '';
    button.textContent = clip;
    button.addEventListener('click', () => {
      state.activeClip = clip; renderAnimationButtons();
      if (state.modelItems.length) {
        for (const item of state.modelItems) {
          item.mixer.stopAllAction();
          const actionClip = findClip(item.gltf.animations, clip);
          if (!actionClip) { toast(`${clip}クリップが見つかりません`); continue; }
          const action = item.mixer.clipAction(actionClip);
          action.setLoop(clip === 'Jump' ? THREE.LoopOnce : THREE.LoopRepeat, clip === 'Jump' ? 1 : Infinity);
          action.clampWhenFinished = clip === 'Jump'; action.timeScale = state.speed; action.play();
          state.clipDuration = actionClip.duration;
        }
        state.playing = true; $('playAnimation').textContent = 'Ⅱ'; $('timeline').value = '0';
      }
    });
    host.append(button);
  }
}

async function main() {
  initScene();
  buildColorControls();
  renderAnimationButtons();
  wireEvents();
  try {
    await loadCatalog();
    state.selectedPreset = 'preset_m1_villager';
    applyPreset(state.selectedPreset, { compose: false });
    setCamera('quarter');
    await composeAndRender();
  } catch (error) {
    $('catalogRevision').textContent = 'カタログ未準備';
    $('viewportMessage').textContent = `サービス準備が必要です: ${error.message}`;
  }
  window.setInterval(async () => {
    try {
      const health = await jsonApi('/api/health');
      if (health.catalog_revision && health.catalog_revision !== state.catalogRevision) {
        await loadCatalog(); toast('新しいカタログを読み込みました');
      }
    } catch { /* service may be sleeping in a mobile browser */ }
  }, 30_000);
}

main();
