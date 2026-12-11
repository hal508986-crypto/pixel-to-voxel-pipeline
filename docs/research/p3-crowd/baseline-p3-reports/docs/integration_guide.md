# 本家リポジトリ・Windows MSVC (raylib 5.5) 統合ガイド

## 1. 既存 `viewer/src/voxel_instancing.h` との接続
本家リポジトリの `PersistentInstanceBuffer` / `InstanceAttribBuffer`（`location 10..13` インスタンス行列、`location 14` per-instance `vec4`）と、`runtime/shaders/voxel_crowd_instanced.{vs,fs}` は属性レイアウトを完全整合させている。
- `location 0`: `aPos` (`vec3`, メートル単位 Y-up)
- `location 1`: `aNormal` (`vec3`)
- `location 2`: `aPalBone` (`vec2`, `x = palette_index (0..255)`, `y = bone_index (0..15)`)
- `location 10..13`: `aInstanceModel` (`mat4`)
- `location 14`: `aInstanceData` (`vec4`: `x = paletteRow`, `y = poseRowOffset`, `z = lodFade`, `w = flags`)

## 2. Windows MSVC ビルド手順（注：本 Linux VM 上では未実行）
本検証環境は Linux VM のため、Windows MSVC ビルドおよび実機 GPU FPS 計測は未実行である。Windows 環境では以下でビルド・統合する。
```powershell
cmake -B build -G "Visual Studio 17 2022" -A x64 -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
.\build\Release\test_p3_runtime.exe .
.\build\Release\crowd_benchmark.exe .
```
raylib 5.5 へ組み込む際は、`runtime/include/*.hpp` をヘッダオンリーでインクルードし、`CharacterMesh` の頂点・インデックス配列を `rlLoadVertexArray` / `rlLoadVertexBuffer` へ転送、`PaletteRuntime` の 2D アトラス（`256 × N`, `PIXELFORMAT_UNCOMPRESSED_R8G8B8A8`, `TEXTURE_FILTER_POINT`）を `uPaletteAtlas` にバインドする。
