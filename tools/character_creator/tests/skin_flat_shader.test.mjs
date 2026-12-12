import test from 'node:test';
import assert from 'node:assert/strict';
import { patchFlatSkinPaletteShader, enableFlatSkinPalette } from '../web/skin_flat_shader.mjs';

test('肌パレットだけを最終ライティングから外し、既存の合成色を保つ', () => {
  const shader = {
    fragmentShader: [
      'void main() {',
      '  vec4 diffuseColor = vec4(1.0);',
      '  #include <map_fragment>',
      '  vec3 outgoingLight = vec3(0.0);',
      '  #include <opaque_fragment>',
      '}',
    ].join('\n'),
  };

  patchFlatSkinPaletteShader(shader);

  assert.match(shader.fragmentShader, /vMapUv\.x/);
  assert.match(shader.fragmentShader, /step\(16\.0 \/ 256\.0, vMapUv\.x\)/);
  assert.match(shader.fragmentShader, /step\(20\.0 \/ 256\.0, vMapUv\.x\)/);
  assert.match(shader.fragmentShader, /diffuseColor\.rgb/);
  assert.match(shader.fragmentShader, /outgoingLight = mix\(outgoingLight, voxelSkinAlbedo, voxelSkinMask\)/);
  assert.ok(shader.fragmentShader.indexOf('voxelSkinAlbedo') < shader.fragmentShader.indexOf('outgoingLight = mix'));
  assert.equal((shader.fragmentShader.match(/voxelSkinMask/g) || []).length, 2);
});

test('肌用材質だけへシェーダーを設定し、マテリアルキャッシュキーを分離する', () => {
  const material = { map: {}, onBeforeCompile: null, customProgramCacheKey: null };
  assert.equal(enableFlatSkinPalette(material), true);
  assert.equal(material.customProgramCacheKey(), 'voxel-skin-flat-palette-v1');

  const shader = { fragmentShader: '#include <map_fragment>\n#include <opaque_fragment>' };
  material.onBeforeCompile(shader);
  assert.match(shader.fragmentShader, /voxelSkinMask/);

  assert.equal(enableFlatSkinPalette({ map: null }), false);
});

test('想定外のThree.jsシェーダー構造を黙って通さない', () => {
  assert.throws(
    () => patchFlatSkinPaletteShader({ fragmentShader: 'void main() {}' }),
    /map_fragment.*opaque_fragment/,
  );
});
