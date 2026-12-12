const MAP_FRAGMENT = '#include <map_fragment>';
const OPAQUE_FRAGMENT = '#include <opaque_fragment>';
const PATCH_MARKER = 'voxelSkinPaletteFlatV1';

/**
 * パレットUVの肌領域だけ、Three.jsの面ごとの照明を通さないシェーダーへ変換する。
 * 16～19番のパレット列は、旧データと新データの双方で肌に予約されている。
 */
export function patchFlatSkinPaletteShader(shader) {
  const source = shader?.fragmentShader;
  if (typeof source !== 'string') throw new TypeError('fragmentShader がありません');
  if (source.includes(PATCH_MARKER)) return shader;

  const mapAt = source.indexOf(MAP_FRAGMENT);
  const opaqueAt = source.indexOf(OPAQUE_FRAGMENT);
  if (mapAt < 0 || opaqueAt < 0 || mapAt > opaqueAt) {
    throw new Error('Three.js シェーダーに map_fragment と opaque_fragment がありません');
  }

  const skinColorCapture = `${MAP_FRAGMENT}
#ifdef USE_MAP
  // パレット16～19の肌色は、合成色を保ちつつ後段の面ライティングを避ける。
  float voxelSkinMask = step(16.0 / 256.0, vMapUv.x) * (1.0 - step(20.0 / 256.0, vMapUv.x));
  vec3 voxelSkinAlbedo = diffuseColor.rgb;
#endif
// ${PATCH_MARKER}`;
  let patched = source.replace(MAP_FRAGMENT, skinColorCapture);
  const skinLightOverride = `#ifdef USE_MAP
  outgoingLight = mix(outgoingLight, voxelSkinAlbedo, voxelSkinMask);
#endif
${OPAQUE_FRAGMENT}`;
  patched = patched.replace(OPAQUE_FRAGMENT, skinLightOverride);
  shader.fragmentShader = patched;
  return shader;
}

const configuredMaterials = new WeakSet();

/** パレットテクスチャを持つGLTF材質に肌フラット表示を設定する。 */
export function enableFlatSkinPalette(material) {
  if (!material?.map) return false;
  if (configuredMaterials.has(material)) return true;

  const previousCompile = material.onBeforeCompile;
  material.onBeforeCompile = function onBeforeCompile(shader, renderer) {
    if (typeof previousCompile === 'function') previousCompile.call(this, shader, renderer);
    patchFlatSkinPaletteShader(shader);
  };
  material.customProgramCacheKey = () => 'voxel-skin-flat-palette-v1';
  configuredMaterials.add(material);
  return true;
}
