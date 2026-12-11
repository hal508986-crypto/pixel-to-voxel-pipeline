import * as THREE from "three";
import { OrbitControls } from "./vendor/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "./vendor/examples/jsm/loaders/GLTFLoader.js";
import { advanceTimeline, groundSnowSites, rippleStrengthAt, snowAccumulationAt, waterRippleSites, weatherAtTimeline } from "./weather-effects.mjs";

const $ = (id) => document.getElementById(id);
const status = $("status");
const stage = $("stage");
const errorBanner = $("error-banner");
const manager = new THREE.LoadingManager();
const loader = new GLTFLoader(manager);
let manifest;
let activeScene;
let sceneRoot;
let effectRoot;
let controls;
let camera;
let renderer;
let elapsed = 0;
let playing = true;
let speed = 1;
let qualityMode = "remote";
let effects = {};
let currentModels = [];
let currentMaterials = [];
let effectObjects = [];
let instancesByAsset = new Map();
let particleSystems = [];
let lastFrame = performance.now();
let fpsFrames = 0;
let fpsTime = lastFrame;
let ready = false;
let loadEpoch = 0;

const hemi = new THREE.HemisphereLight(0xdce8ed, 0x59626a, 1.65);
const sun = new THREE.DirectionalLight(0xfff4e2, 2.05);
sun.position.set(-8, 16, 11);
const windMatrix = new THREE.Matrix4();
const windPivotMatrix = new THREE.Matrix4();
const windRotationMatrix = new THREE.Matrix4();

function setStatus(message) { status.textContent = message; }
function showError(message) {
  errorBanner.textContent = message;
  errorBanner.hidden = false;
  setStatus("読み込みエラー");
}
function hideError() { errorBanner.hidden = true; }

function updateRendererSize() {
  if (!renderer || !camera) return;
  const width = Math.max(1, stage.clientWidth);
  const height = Math.max(1, stage.clientHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, qualityMode === "full" ? 1 : 0.72));
  renderer.setSize(width, height, false);
  const frustum = camera.userData.frustum || 12;
  const aspect = width / height;
  camera.left = -frustum * aspect;
  camera.right = frustum * aspect;
  camera.top = frustum;
  camera.bottom = -frustum;
  camera.updateProjectionMatrix();
}

function setupRenderer() {
  try {
    renderer = new THREE.WebGLRenderer({ antialias: false, alpha: false, powerPreference: "low-power" });
  } catch (error) {
    showError(`WebGLを開始できません。ブラウザーのWebGL設定を確認してください。${error?.message ? ` (${error.message})` : ""}`);
    return false;
  }
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.NoToneMapping;
  renderer.domElement.setAttribute("aria-label", "Three.jsで表示中の3Dシーン");
  stage.replaceChildren(renderer.domElement);
  const scene = new THREE.Scene();
  scene.add(hemi, sun);
  scene.userData.viewerScene = true;
  window.viewerScene = scene;
  camera = new THREE.OrthographicCamera(-12, 12, 12, -12, 0.05, 300);
  camera.userData.frustum = 12;
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.09;
  controls.minZoom = 0.45;
  controls.maxZoom = 5.5;
  controls.maxPolarAngle = Math.PI / 2.04;
  window.addEventListener("resize", updateRendererSize);
  renderer.domElement.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    showError("WebGLコンテキストが失われました。タブを再読み込みすると復帰できます。");
  });
  renderer.domElement.addEventListener("webglcontextrestored", () => hideError());
  updateRendererSize();
  return true;
}

function activeThreeScene() { return window.viewerScene; }

function clearScene() {
  const scene = activeThreeScene();
  if (sceneRoot) scene.remove(sceneRoot);
  if (effectRoot) scene.remove(effectRoot);
  const disposedGeometries = new Set();
  const disposedMaterials = new Set();
  const disposedTextures = new Set();
  for (const material of currentMaterials) material.dispose();
  for (const model of currentModels) model.traverse((object) => {
    if (object.geometry && !disposedGeometries.has(object.geometry)) {
      object.geometry.dispose(); disposedGeometries.add(object.geometry);
    }
    const materials = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
    for (const material of materials) {
      if (disposedMaterials.has(material)) continue;
      for (const value of Object.values(material)) if (value?.isTexture && !disposedTextures.has(value)) {
        value.dispose(); disposedTextures.add(value);
      }
      material.dispose(); disposedMaterials.add(material);
    }
  });
  for (const object of effectObjects) {
    object.geometry?.dispose?.();
    const materials = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
    for (const material of materials) material.dispose?.();
  }
  sceneRoot = null;
  effectRoot = null;
  currentModels = [];
  currentMaterials = [];
  effectObjects = [];
  particleSystems = [];
  instancesByAsset.clear();
}

function makeWorldMatrix(instance, tilt = 0) {
  const position = new THREE.Vector3(instance.x, instance.y, instance.z);
  const rotation = new THREE.Euler(tilt, THREE.MathUtils.degToRad(instance.yaw), 0, "YXZ");
  const quaternion = new THREE.Quaternion().setFromEuler(rotation);
  const scale = new THREE.Vector3(instance.scale, instance.scale, instance.scale);
  return new THREE.Matrix4().compose(position, quaternion, scale);
}

function findFxEntry(sceneData, assetUrl) { return sceneData.envfx?.[assetUrl] || null; }

function semanticNames(gltf, sidecar) {
  const result = new Map();
  if (!sidecar) return result;
  const json = gltf.parser.json;
  for (const binding of sidecar.surface_bindings || []) {
    const primitive = json.meshes?.[binding.mesh]?.primitives?.[binding.primitive];
    const materialName = primitive ? json.materials?.[primitive.material]?.name : null;
    if (materialName) result.set(materialName.toLowerCase(), binding.semantic);
  }
  return result;
}

function prepareMaterial(material, semantic, sidecar) {
  const mat = material.clone();
  mat.name = material.name || semantic || "material";
  if (mat.map) {
    mat.map.magFilter = THREE.NearestFilter;
    mat.map.minFilter = THREE.NearestFilter;
    mat.map.generateMipmaps = false;
    mat.map.needsUpdate = true;
  }
  mat.roughness = Math.max(mat.roughness ?? 1, 0.4);
  mat.metalness = Math.min(mat.metalness ?? 0, 0.22);
  mat.userData.viewerBase = {
    color: mat.color?.clone?.() || new THREE.Color(0xffffff),
    emissive: mat.emissive?.clone?.() || new THREE.Color(0x000000),
    emissiveIntensity: mat.emissiveIntensity ?? 1,
    roughness: mat.roughness,
    metalness: mat.metalness,
    opacity: mat.opacity,
    transparent: mat.transparent,
  };
  mat.userData.semantic = semantic || mat.name.toLowerCase();
  mat.userData.sidecar = sidecar || null;
  currentMaterials.push(mat);
  return mat;
}

function buildInstancedScene(sceneData, loaded) {
  sceneRoot = new THREE.Group();
  sceneRoot.name = `${sceneData.id}-scene`;
  effectRoot = new THREE.Group();
  effectRoot.name = `${sceneData.id}-effects`;
  const byAsset = new Map();
  for (const instance of sceneData.instances) {
    if (!byAsset.has(instance.asset)) byAsset.set(instance.asset, []);
    byAsset.get(instance.asset).push(instance);
  }
  instancesByAsset = byAsset;
  for (const [url, instances] of byAsset) {
    const gltf = loaded.get(url);
    const sourceRoot = gltf.scene;
    sourceRoot.updateMatrixWorld(true);
    const sidecarEntry = findFxEntry(sceneData, url);
    const semantics = semanticNames(gltf, sidecarEntry?.data);
    sourceRoot.traverse((object) => {
      if (!object.isMesh) return;
      const bakedSkinnedGeometry = object.isSkinnedMesh ? bakeSkinnedGeometry(object) : null;
      const sourceGeometry = bakedSkinnedGeometry || object.geometry;
      if (bakedSkinnedGeometry) effectObjects.push({ geometry: bakedSkinnedGeometry });
      const meshIndex = gltf.parser.associations.get(object)?.meshes;
      const jsonMesh = Number.isInteger(meshIndex) ? gltf.parser.json.meshes?.[meshIndex] : null;
      const materialList = Array.isArray(object.material) ? object.material : [object.material];
      const fixedMaterials = materialList.map((material) => {
        const materialName = material.name?.toLowerCase() || "";
        const semantic = semantics.get(materialName) || materialName;
        return prepareMaterial(material, semantic, sidecarEntry?.data);
      });
      const fixedMaterial = Array.isArray(object.material) ? fixedMaterials : fixedMaterials[0];
      const mesh = new THREE.InstancedMesh(sourceGeometry, fixedMaterial, instances.length);
      mesh.name = `${object.name || "GLB mesh"} × ${instances.length}`;
      mesh.frustumCulled = true;
      mesh.castShadow = false;
      mesh.receiveShadow = false;
      mesh.userData.instances = instances;
      mesh.userData.baseMeshMatrix = object.isSkinnedMesh ? new THREE.Matrix4() : object.matrixWorld.clone();
      mesh.userData.semantic = semantics;
      mesh.userData.sidecar = sidecarEntry?.data || null;
      mesh.userData.materialList = fixedMaterials;
      mesh.userData.assetUrl = url;
      mesh.userData.windEffect = Object.entries(sceneData.effectAssets || {})
        .find(([, assets]) => assets.includes(url))?.[0] || null;
      for (let index = 0; index < instances.length; index += 1) {
        mesh.setMatrixAt(index, makeWorldMatrix(instances[index]).multiply(object.matrixWorld));
      }
      mesh.instanceMatrix.needsUpdate = true;
      sceneRoot.add(mesh);
      if (jsonMesh?.primitives?.length && fixedMaterials.length > 1) mesh.userData.multiPrimitive = true;
    });
  }
  const cameraCfg = sceneData.camera || {};
  setInitialCamera(sceneData);
  const background = new THREE.Color(cameraCfg.background || "#25313a");
  activeThreeScene().background = background;
  activeThreeScene().fog = null;
  activeThreeScene().add(sceneRoot, effectRoot);
  makeGroundOverlays(sceneData);
  makeSnowGroundOverlay(sceneData);
  makeWeatherParticles(sceneData);
  makeWaterRipples(sceneData);
  makeFootprints(sceneData);
  makeSceneEffects(sceneData);
  applyEffects();
}

function bakeSkinnedGeometry(skinnedMesh) {
  const geometry = skinnedMesh.geometry.clone();
  const positions = geometry.getAttribute("position");
  const normals = geometry.getAttribute("normal");
  const position = new THREE.Vector3();
  for (let index = 0; index < positions.count; index += 1) {
    skinnedMesh.getVertexPosition(index, position);
    position.applyMatrix4(skinnedMesh.matrixWorld);
    positions.setXYZ(index, position.x, position.y, position.z);
  }
  positions.needsUpdate = true;
  if (normals) {
    const normalMatrix = new THREE.Matrix3().getNormalMatrix(skinnedMesh.matrixWorld);
    const normal = new THREE.Vector3();
    for (let index = 0; index < normals.count; index += 1) {
      normal.fromBufferAttribute(normals, index).applyMatrix3(normalMatrix).normalize();
      normals.setXYZ(index, normal.x, normal.y, normal.z);
    }
    normals.needsUpdate = true;
  }
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  return geometry;
}

function setInitialCamera(sceneData) {
  const cameraCfg = sceneData.camera || {};
  camera.userData.frustum = Math.max(0.8, cameraCfg.frustum || 12);
  camera.zoom = 1;
  const target = new THREE.Vector3(cameraCfg.x || 0, cameraCfg.y || 0, cameraCfg.z || 0);
  const direction = new THREE.Vector3(1, 0.9, 1.3).normalize();
  camera.position.copy(target).addScaledVector(direction, Math.max(25, camera.userData.frustum * 3.5));
  controls.target.copy(target);
  controls.update();
  updateRendererSize();
}

function makeGroundOverlays(sceneData) {
  const weather = sceneData.weather;
  if (!weather?.grounds?.length) return;
  for (const ground of weather.grounds) {
    for (const type of ["ground_wetness", "ground_ice"]) {
      const area = type === "ground_ice" ? (weather.waters?.[0] || ground) : ground;
      const width = Math.max(0.1, area.max_x - area.min_x);
      const depth = Math.max(0.1, area.max_z - area.min_z);
      const color = type === "ground_wetness" ? 0x263342 : type === "ground_snow" ? 0xe4f0f2 : 0x8ed9eb;
      const material = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: type === "ground_wetness" ? 0.19 : 0.34, depthWrite: false, side: THREE.DoubleSide });
      const overlay = new THREE.Mesh(new THREE.PlaneGeometry(width, depth), material);
      overlay.rotation.x = -Math.PI / 2;
      overlay.position.set((area.min_x + area.max_x) / 2, (area.y || 0) + (type === "ground_ice" ? 0.012 : 0.008), (area.min_z + area.max_z) / 2);
      overlay.userData.effectId = type;
      overlay.userData.snowOverlay = type === "ground_snow";
      overlay.visible = false;
      effectRoot.add(overlay);
      effectObjects.push(overlay);
    }
  }
}

function makeSnowGroundOverlay(sceneData) {
  const grounds = sceneData.weather?.grounds || [];
  if (!sceneData.weather?.ground_snow || !grounds.length) return;
  const terrainMeshes = sceneRoot.children.filter((mesh) => /terrain_c\d+_r\d+\.glb$/i.test(mesh.userData.assetUrl || ""));
  if (!terrainMeshes.length) return;
  sceneRoot.updateMatrixWorld(true);
  const raycaster = new THREE.Raycaster();
  raycaster.ray.direction.set(0, -1, 0);
  const points = [];
  for (const site of groundSnowSites(grounds)) {
    raycaster.ray.origin.set(site.x, 40, site.z);
    const hit = raycaster.intersectObjects(terrainMeshes, false)[0];
    if (hit) points.push({ x: site.x, y: hit.point.y + 0.014, z: site.z });
  }
  if (!points.length) return;
  const mesh = new THREE.InstancedMesh(
    new THREE.PlaneGeometry(0.48, 0.48),
    new THREE.MeshBasicMaterial({ color: 0xe4f0f2, transparent: true, opacity: 0, depthWrite: false, side: THREE.DoubleSide }),
    points.length,
  );
  const rotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
  const scale = new THREE.Vector3(1, 1, 1);
  const matrix = new THREE.Matrix4();
  for (let index = 0; index < points.length; index += 1) {
    matrix.compose(new THREE.Vector3(points[index].x, points[index].y, points[index].z), rotation, scale);
    mesh.setMatrixAt(index, matrix);
  }
  mesh.name = "地形マスク上の積雪（Three.js近似）";
  mesh.frustumCulled = false;
  mesh.userData.effectId = "ground_snow";
  mesh.userData.snowOverlay = true;
  effectRoot.add(mesh);
  effectObjects.push(mesh);
}

function makeWaterRipples(sceneData) {
  if (!sceneData.effects?.water_ripples) return;
  const waters = sceneData.weather?.waters || [];
  if (!waters.length) return;
  const sites = waterRippleSites(waters, sceneData.weather?.shelters || []);
  if (!sites.length) return;
  const mesh = new THREE.InstancedMesh(
    new THREE.RingGeometry(0.72, 1, 12),
    new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.82, depthWrite: false, side: THREE.DoubleSide }),
    sites.length,
  );
  mesh.name = "雨の水面波紋（Three.js近似）";
  mesh.frustumCulled = false;
  mesh.userData.rippleSites = sites;
  mesh.userData.ripplePhases = sites.map((_, index) => (index * 0.61803398875) % 1);
  effectRoot.add(mesh);
  effectObjects.push(mesh);
}

function makeFootprintGeometry() {
  const shape = new THREE.Shape();
  shape.moveTo(-0.34, -0.5);
  shape.lineTo(0.34, -0.5);
  shape.lineTo(0.42, -0.2);
  shape.lineTo(0.32, 0.2);
  shape.lineTo(0.24, 0.43);
  shape.lineTo(0, 0.5);
  shape.lineTo(-0.24, 0.43);
  shape.lineTo(-0.32, 0.2);
  shape.lineTo(-0.42, -0.2);
  shape.closePath();
  return new THREE.ShapeGeometry(shape);
}

function makeFootprints(sceneData) {
  const weather = sceneData.weather;
  if (!weather?.ground_footprints || !weather.footsteps?.length) return;
  const geometry = makeFootprintGeometry();
  effectObjects.push({ geometry });
  for (const [index, step] of weather.footsteps.entries()) {
    const material = new THREE.MeshBasicMaterial({
      color: 0xdcebf0, transparent: true, opacity: 0.34, depthWrite: false, side: THREE.DoubleSide,
    });
    const print = new THREE.Mesh(geometry, material);
    print.rotation.set(-Math.PI / 2, THREE.MathUtils.degToRad(Number(step.yaw) || 0), 0, "YXZ");
    print.position.set(Number(step.x), Number(step.y || 0) + 0.018, Number(step.z));
    print.scale.set(0.16, 0.25, 1);
    print.userData.effectId = "ground_footprints";
    print.userData.stepTime = Number(step.time) || 0;
    print.userData.phase = index;
    print.visible = false;
    effectRoot.add(print);
    effectObjects.push(print);
  }
}

function makeParticles(count, geometry, material, sizeRange = [1, 1]) {
  const mesh = new THREE.InstancedMesh(geometry, material, count);
  mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  mesh.frustumCulled = false;
  effectRoot.add(mesh);
  effectObjects.push(mesh);
  const particles = Array.from({ length: count }, (_, index) => ({
    phase: Math.random() * 9,
    x: Math.random(), z: Math.random(), y: Math.random(), size: sizeRange[0] + Math.random() * (sizeRange[1] - sizeRange[0]),
  }));
  const system = { mesh, particles };
  particleSystems.push(system);
  return system;
}

function sceneBounds(sceneData) {
  const xs = sceneData.instances.map((i) => i.x);
  const zs = sceneData.instances.map((i) => i.z);
  return { minX: Math.min(...xs) - 2, maxX: Math.max(...xs) + 2, minZ: Math.min(...zs) - 2, maxZ: Math.max(...zs) + 2, spanX: Math.max(...xs) - Math.min(...xs) + 4, spanZ: Math.max(...zs) - Math.min(...zs) + 4 };
}

function makeWeatherParticles(sceneData) {
  const bounds = sceneBounds(sceneData);
  effectRoot.userData.bounds = bounds;
  const rain = makeParticles(qualityMode === "full" ? 420 : 190, new THREE.BoxGeometry(0.009, 0.14, 0.009), new THREE.MeshBasicMaterial({ color: 0xb6d4e5, transparent: true, opacity: 0.72 }), [0.7, 1.3]);
  rain.kind = "rain";
  const snow = makeParticles(qualityMode === "full" ? 280 : 120, new THREE.BoxGeometry(0.035, 0.035, 0.035), new THREE.MeshBasicMaterial({ color: 0xf1f5f4, transparent: true, opacity: 0.95 }), [0.55, 1.4]);
  snow.kind = "snow";
}

function makeSceneEffects(sceneData) {
  const chestPlacements = [...instancesByAsset.entries()].filter(([url]) => url.includes("chest_")).flatMap(([, items]) => items);
  if (chestPlacements.length) {
    for (const chest of chestPlacements) {
      const light = new THREE.PointLight(0xffbd64, 0, 1.8, 1.6);
      light.position.set(chest.x + 0.02, chest.y + 0.47, chest.z + 0.14);
      effectRoot.add(light);
      effectObjects.push(light);
      const glow = new THREE.Mesh(new THREE.SphereGeometry(0.1, 8, 6), new THREE.MeshBasicMaterial({ color: 0xffb84e, transparent: true, opacity: 0, depthWrite: false }));
      glow.position.copy(light.position);
      effectRoot.add(glow);
      effectObjects.push(glow);
      effectObjects.push({ isEventEffect: true, light, glow, phase: Math.random() * Math.PI * 2, kind: "chest" });
    }
  }
  const falls = [...instancesByAsset.entries()].filter(([url]) => url.includes("waterfall")).flatMap(([, items]) => items);
  if (falls.length) {
    for (const fall of falls) {
      const mist = new THREE.PointLight(0x9fc9e3, 0, 2.0, 1.8);
      mist.position.set(fall.x, fall.y + 0.25, fall.z + 0.08);
      effectRoot.add(mist);
      effectObjects.push(mist);
      effectObjects.push({ isEventEffect: true, light: mist, phase: Math.random() * Math.PI * 2, kind: "spray" });
    }
  }
}

function weatherAt(time) { return weatherAtTimeline(time, activeScene?.weather); }

function setCheckboxEffects(sceneData) {
  const holder = $("effects-list");
  holder.replaceChildren();
  effects = Object.fromEntries(Object.keys(sceneData.effects || {}).map((id) => [id, true]));
  for (const [id, label] of Object.entries(sceneData.effects || {})) {
    const row = document.createElement("label");
    row.className = "effect-row";
    const name = document.createElement("span");
    name.textContent = label;
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = true;
    input.setAttribute("aria-label", `${label}を表示`);
    input.dataset.effectId = id;
    input.addEventListener("change", () => { effects[id] = input.checked; applyEffects(); });
    row.append(name, input);
    holder.append(row);
  }
  if (!Object.keys(effects).length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "この場面に切替可能な効果はありません。";
    holder.append(empty);
  }
  $("effects-off").disabled = !Object.keys(effects).length;
}

function applyEffects() {
  const anyEffect = (id) => Boolean(effects[id]);
  const materialsEnabled = anyEffect("emissive_crystal") || anyEffect("magma") || anyEffect("water") || anyEffect("foliage") || anyEffect("chest") || anyEffect("grass_wind") || anyEffect("wheat_wind") || anyEffect("flag_wind");
  for (const material of currentMaterials) {
    const base = material.userData.viewerBase;
    const semantic = String(material.userData.semantic || material.name).toLowerCase();
    material.color.copy(base.color);
    material.emissive?.copy(base.emissive);
    material.emissiveIntensity = base.emissiveIntensity;
    material.roughness = base.roughness;
    material.metalness = base.metalness;
    const sidecar = material.userData.sidecar;
    const params = sidecar?.parameters || {};
    const emissive = semantic.includes("emissive") || semantic.includes("ore") || semantic.includes("crystal");
    const magma = semantic.includes("magma");
    const water = semantic.includes("water") || semantic.includes("river");
    const foliage = semantic.includes("foliage") || semantic.includes("grass");
    if (emissive && anyEffect("emissive_crystal")) {
      material.emissive?.set(semantic.includes("amber") ? 0xff9838 : 0x4ccfff);
      material.emissiveIntensity = (params.emissive_intensity ?? 0.75) * (0.62 + 0.38 * (0.5 + 0.5 * Math.sin(elapsed * 2 * Math.PI * (params.pulse_speed_hz || 0.6))));
    } else if (magma && anyEffect("magma")) {
      material.emissive?.set(0xff5722);
      material.emissiveIntensity = 0.55 + 0.28 * Math.sin(elapsed * 2.3 + material.id);
    } else if (water && anyEffect("water")) {
      material.emissive?.set(0x17627c);
      material.emissiveIntensity = 0.13 + 0.10 * (0.5 + 0.5 * Math.sin(elapsed * 1.8));
      material.roughness = 0.42;
    } else if (foliage && anyEffect("foliage")) {
      material.emissive?.set(0x24452d);
      material.emissiveIntensity = 0.025;
    }
    if (anyEffect("ground_wetness") && activeScene?.weather?.ground_wetness) material.roughness = Math.min(material.roughness, 0.48);
    if (anyEffect("ground_ice") && activeScene?.weather?.ground_ice) material.roughness = Math.min(material.roughness, 0.24);
    if (!materialsEnabled && !anyEffect("ground_wetness") && !anyEffect("ground_ice")) material.emissiveIntensity = base.emissiveIntensity;
  }
  for (const object of effectObjects) {
    if (object.userData?.effectId) {
      if (object.userData.snowOverlay) {
        const accumulation = snowAccumulationAt(elapsed, activeScene?.weather);
        object.visible = anyEffect("ground_snow") && accumulation > 0.01;
        object.material.opacity = 0.58 * accumulation;
      } else {
        object.visible = anyEffect(object.userData.effectId) && Boolean(activeScene?.weather?.[object.userData.effectId]);
      }
    }
    if (object.kind === "chest") object.light.intensity = anyEffect("chest") ? 0.42 : 0;
    if (object.kind === "spray") object.light.intensity = anyEffect("spray") ? 0.22 : 0;
  }
  updateTimeDisplay();
}

function updateTimeDisplay() {
  const timeRange = $("time-range");
  const weather = weatherAt(elapsed);
  const labels = [];
  if (weather.rain > 0.05 && effects.rain) labels.push(`雨 ${Math.round(weather.rain * 100)}%`);
  if (weather.snow > 0.05 && effects.snow) labels.push(`雪 ${Math.round(weather.snow * 100)}%`);
  if (activeScene?.weather?.ground_snow && effects.ground_snow) {
    labels.push(`積雪 ${Math.round(snowAccumulationAt(elapsed, activeScene.weather) * 100)}%`);
  }
  if (weather.fog > 0.05 && effects.fog) labels.push(`霧 ${Math.round(weather.fog * 100)}%`);
  $("time-label").textContent = `${elapsed.toFixed(1)}秒`;
  $("weather-label").textContent = labels.length ? labels.join(" / ") : "天候: 静穏";
  timeRange.value = String(elapsed);
}

function updateWeatherAndAnimation(delta) {
  if (!activeScene || !effectRoot) return;
  const weather = weatherAt(elapsed);
  const rainIntensity = effects.rain ? (weather.rain || 0) : 0;
  const snowIntensity = effects.snow ? (weather.snow || 0) : 0;
  const fogIntensity = effects.fog ? (weather.fog || 0) : 0;
  const bounds = effectRoot.userData.bounds;
  for (const system of particleSystems) {
    const strength = system.kind === "rain" ? rainIntensity : snowIntensity;
    system.mesh.visible = strength > 0.015;
    if (!system.mesh.visible) continue;
    const speedY = system.kind === "rain" ? 8 + strength * 7 : 0.55 + strength;
    for (let index = 0; index < system.particles.length; index += 1) {
      const p = system.particles[index];
      const y = (p.y * 12 - (elapsed * speedY + p.phase) % 12) + 6;
      const x = bounds.minX + p.x * bounds.spanX + (weather.wind_speed || 0) * elapsed * 0.11;
      const z = bounds.minZ + p.z * bounds.spanZ;
      const sheltered = system.kind === "rain" && (weather.shelters || []).some((shelter) => {
        const [minX, minY, minZ] = shelter.min || [];
        const [maxX, maxY, maxZ] = shelter.max || [];
        return x >= minX && x <= maxX && z >= minZ && z <= maxZ && y >= minY && y <= maxY;
      });
      const size = p.size * (system.kind === "rain" ? 1 : 0.85);
      const scale = sheltered ? 0 : size;
      const matrix = new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion(), new THREE.Vector3(scale, scale, scale));
      system.mesh.setMatrixAt(index, matrix);
    }
    system.mesh.instanceMatrix.needsUpdate = true;
  }
  const rainForRipples = rippleStrengthAt(elapsed, activeScene.weather, effects.water_ripples);
  for (const object of effectObjects) {
    const sites = object.userData?.rippleSites;
    if (!sites) continue;
    const visible = rainForRipples > 0.015;
    object.visible = visible;
    if (!visible) continue;
    const phases = object.userData.ripplePhases;
    const rotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
    const position = new THREE.Vector3();
    const scale = new THREE.Vector3();
    const matrix = new THREE.Matrix4();
    const tint = new THREE.Color(0x72c8d8);
    const color = new THREE.Color();
    for (let index = 0; index < sites.length; index += 1) {
      const life = (elapsed / 2.2 + phases[index]) % 1;
      const fade = (1 - life) * rainForRipples;
      const radius = (0.035 + life * 0.16) * Math.sqrt(rainForRipples);
      position.set(sites[index].x, sites[index].y + 0.018, sites[index].z);
      scale.set(radius * Math.max(0.03, fade), radius * Math.max(0.03, fade), 1);
      matrix.compose(position, rotation, scale);
      object.setMatrixAt(index, matrix);
      object.setColorAt(index, color.copy(tint).multiplyScalar(fade));
    }
    object.instanceMatrix.needsUpdate = true;
    if (object.instanceColor) object.instanceColor.needsUpdate = true;
  }
  const snowAccumulation = snowAccumulationAt(elapsed, activeScene.weather);
  for (const object of effectObjects) {
    if (!object.userData?.snowOverlay) continue;
    object.visible = Boolean(effects.ground_snow) && snowAccumulation > 0.01;
    object.material.opacity = 0.58 * snowAccumulation;
  }
  if (fogIntensity > 0.01) activeThreeScene().fog = new THREE.FogExp2(0x9aabb5, 0.006 + fogIntensity * 0.014);
  else activeThreeScene().fog = null;
  for (const object of effectObjects) {
    if (object.userData?.effectId !== "ground_footprints") continue;
    const age = elapsed - object.userData.stepTime;
    const visible = Boolean(effects.ground_footprints) && snowIntensity > 0.05 && age >= 0 && age < 7;
    object.visible = visible;
    if (visible) object.material.opacity = 0.34 * (1 - age / 7);
  }
  for (const object of effectObjects) {
    if (object.kind === "chest") {
      const pulse = 0.5 + 0.5 * Math.sin(elapsed * 2.7 + object.phase);
      object.light.intensity = effects.chest ? 0.18 + pulse * 0.48 : 0;
      object.glow.material.opacity = effects.chest ? 0.18 + pulse * 0.28 : 0;
      object.glow.scale.setScalar(0.62 + pulse * 0.35);
    } else if (object.kind === "spray") {
      const pulse = 0.5 + 0.5 * Math.sin(elapsed * 7 + object.phase);
      object.light.intensity = effects.spray ? pulse * 0.5 : 0;
    }
  }
  for (const mesh of sceneRoot?.children || []) {
    const mats = mesh.userData.materialList || [];
    const effectId = mesh.userData.windEffect || (mats.some((m) => /foliage|grass/i.test(m.userData.semantic || "")) ? "foliage" : null);
    if (!mesh.userData.instances || !effectId) continue;
    const on = Boolean(effects[effectId]);
    const foliage = mesh.userData.sidecar?.parameters?.foliage || {};
    const pivot = foliage.crown_pivot || [0, 0, 0];
    const maxAngle = Number(foliage.max_angle_deg) || (effectId === "grass_wind" ? 1.1 : 0.7);
    mesh.userData.instances.forEach((instance, index) => {
      const sway = on ? THREE.MathUtils.degToRad(Math.sin(elapsed * 1.65 + index * 0.7) * maxAngle) : 0;
      windMatrix.copy(makeWorldMatrix(instance));
      windPivotMatrix.makeTranslation(pivot[0], pivot[1], pivot[2]);
      windMatrix.multiply(windPivotMatrix);
      windRotationMatrix.makeRotationX(sway);
      windMatrix.multiply(windRotationMatrix);
      windPivotMatrix.makeTranslation(-pivot[0], -pivot[1], -pivot[2]);
      windMatrix.multiply(windPivotMatrix).multiply(mesh.userData.baseMeshMatrix);
      mesh.setMatrixAt(index, windMatrix);
    });
    mesh.instanceMatrix.needsUpdate = true;
  }
  applyMaterialAnimation();
}

function applyMaterialAnimation() {
  for (const material of currentMaterials) {
    const semantic = String(material.userData.semantic || material.name).toLowerCase();
    const base = material.userData.viewerBase;
    if (semantic.includes("emissive") || semantic.includes("ore") || semantic.includes("crystal")) {
      if (effects.emissive_crystal) material.emissiveIntensity = (material.userData.sidecar?.parameters?.emissive_intensity ?? 0.75) * (0.62 + 0.38 * (0.5 + 0.5 * Math.sin(elapsed * 3.8)));
      else material.emissiveIntensity = base.emissiveIntensity;
    }
    if (semantic.includes("magma")) material.emissiveIntensity = effects.magma ? 0.55 + 0.28 * Math.sin(elapsed * 2.3) : base.emissiveIntensity;
    if (semantic.includes("water") || semantic.includes("river")) material.emissiveIntensity = effects.water ? 0.13 + 0.10 * Math.sin(elapsed * 1.8) : base.emissiveIntensity;
  }
}

async function selectScene(id) {
  const sceneData = manifest.scenes.find((item) => item.id === id);
  if (!sceneData) return;
  const epoch = ++loadEpoch;
  activeScene = sceneData;
  elapsed = 0;
  hideError();
  clearScene();
  setCheckboxEffects(sceneData);
  $("scene-title").textContent = sceneData.title;
  $("scene-summary").textContent = `${sceneData.instances.length.toLocaleString("ja-JP")}配置 · ${sceneData.assets.length}種類のGLB`;
  const transitions = sceneData.weather?.transitions || [];
  const lastTransition = transitions.reduce((end, transition) => Math.max(end, (transition.time || 0) + (transition.duration || 0)), 0);
  const snowInspectionEnd = sceneData.weather?.ground_snow ? 72 : 0;
  $("time-range").max = String(Math.max(10, Math.ceil(lastTransition + 2), snowInspectionEnd));
  $("time-range").value = "0";
  setStatus(`GLB読込中 0 / ${sceneData.assets.length}`);
  $("asset-status").textContent = `${sceneData.assets.length}種類のGLBを取得中`;
  const loaded = new Map();
  let done = 0;
  try {
    const promises = sceneData.assets.map((url) => loader.loadAsync(url).then((gltf) => {
      loaded.set(url, gltf);
      done += 1;
      if (epoch === loadEpoch) {
        setStatus(`GLB読込中 ${done} / ${sceneData.assets.length}`);
        $("asset-status").textContent = `${done} / ${sceneData.assets.length} GLB取得済み`;
      }
    }));
    await Promise.all(promises);
    if (epoch !== loadEpoch) {
      disposeLoaded(loaded);
      return;
    }
    currentModels = [...loaded.values()].map((gltf) => gltf.scene);
    buildInstancedScene(sceneData, loaded);
    ready = true;
    setStatus("ライブ表示中");
    $("asset-status").textContent = `${sceneData.instances.length.toLocaleString("ja-JP")}配置を描画中`;
    const caps = [...sceneData.instances.reduce((set, instance) => set.add(instance.asset), new Set())];
    const totalBytes = 0;
    void caps; void totalBytes;
  } catch (error) {
    if (epoch !== loadEpoch) return;
    disposeLoaded(loaded);
    clearScene();
    ready = false;
    showError(`シーンまたはGLBを取得できませんでした: ${error?.message || error}`);
    $("asset-status").textContent = "取得に失敗";
  }
}

function disposeLoaded(loaded) {
  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();
  for (const gltf of loaded.values()) gltf.scene.traverse((object) => {
    if (object.geometry && !geometries.has(object.geometry)) { object.geometry.dispose(); geometries.add(object.geometry); }
    const list = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
    for (const material of list) if (!materials.has(material)) {
      for (const value of Object.values(material)) if (value?.isTexture && !textures.has(value)) { value.dispose(); textures.add(value); }
      material.dispose(); materials.add(material);
    }
  });
}

function draw(now) {
  requestAnimationFrame(draw);
  const delta = Math.min(0.05, Math.max(0, (now - lastFrame) / 1000));
  lastFrame = now;
  if (playing && ready) {
    const advanced = advanceTimeline(elapsed, delta, speed, Number($("time-range").max));
    elapsed = advanced.time;
    if (advanced.ended) {
      setPlaying(false);
      updateTimeDisplay();
    }
  }
  if (ready) updateWeatherAndAnimation(delta);
  controls?.update();
  if (renderer && activeThreeScene() && camera) renderer.render(activeThreeScene(), camera);
  fpsFrames += 1;
  if (now - fpsTime >= 1000) {
    $("fps").textContent = `${Math.round((fpsFrames * 1000) / (now - fpsTime))} FPS`;
    fpsFrames = 0; fpsTime = now;
  }
  if (ready && Math.floor(elapsed * 10) !== Math.floor((elapsed - delta * speed) * 10)) updateTimeDisplay();
}

function setPlaying(value) {
  playing = value;
  const button = $("play-toggle");
  button.textContent = playing ? "Ⅱ 停止" : "▶ 再開";
  button.setAttribute("aria-pressed", String(playing));
}

function wireControls() {
  $("scene-select").addEventListener("change", (event) => selectScene(event.target.value));
  $("quality-select").addEventListener("change", (event) => {
    qualityMode = event.target.value === "full" ? "full" : "remote";
    updateRendererSize();
    if (activeScene) selectScene(activeScene.id);
  });
  $("effects-off").addEventListener("click", () => {
    for (const input of $("effects-list").querySelectorAll("input[type=checkbox]")) {
      input.checked = false;
      effects[input.dataset.effectId] = false;
    }
    applyEffects();
  });
  $("play-toggle").addEventListener("click", () => setPlaying(!playing));
  $("time-range").addEventListener("input", (event) => { elapsed = Number(event.target.value); updateWeatherAndAnimation(0); updateTimeDisplay(); });
  $("speed-select").addEventListener("change", (event) => { speed = Number(event.target.value) || 1; });
  for (const button of document.querySelectorAll("[data-seek]")) button.addEventListener("click", () => {
    elapsed = THREE.MathUtils.clamp(elapsed + Number(button.dataset.seek), 0, Number($("time-range").max));
    updateWeatherAndAnimation(0); updateTimeDisplay();
  });
  $("reset-camera").addEventListener("click", () => activeScene && setInitialCamera(activeScene));
  $("rotate-left").addEventListener("click", () => controls?.rotateLeft(Math.PI / 4));
  $("rotate-right").addEventListener("click", () => controls?.rotateLeft(-Math.PI / 4));
  $("zoom-in").addEventListener("click", () => { camera.zoom = Math.min(controls.maxZoom, camera.zoom * 1.2); camera.updateProjectionMatrix(); });
  $("zoom-out").addEventListener("click", () => { camera.zoom = Math.max(controls.minZoom, camera.zoom / 1.2); camera.updateProjectionMatrix(); });
}

async function boot() {
  if (!setupRenderer()) return;
  wireControls();
  try {
    const response = await fetch("./manifest.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`manifest HTTP ${response.status}`);
    manifest = await response.json();
    if (!manifest.scenes?.length) throw new Error("シーン一覧が空です");
    const select = $("scene-select");
    select.replaceChildren();
    for (const item of manifest.scenes) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.title;
      select.append(option);
    }
    await selectScene("foliage-close");
  } catch (error) {
    showError(`ライブデータを読み込めませんでした: ${error?.message || error}`);
  }
  requestAnimationFrame(draw);
}

boot();
