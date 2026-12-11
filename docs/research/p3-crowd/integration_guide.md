# 本家C++ビューアーへの統合ガイド

## 現状

P3.1/P3.2 は既存ビューアーに大規模変更を入れる前段として、`research/p3_crowd/apps/crowd_viewer/` に独立raylib 5.5 / OpenGL 3.3アプリを追加しました。`viewer/src/voxel_instancing.h` の `PersistentInstanceBuffer`、`InstanceAttribBuffer`、`CameraFrustum` を読み、既存のGPUインスタンス管理パターンと契約を照合しています。本家 `viewer/` のソース・箱庭・CMake構成は変更していません。

## 頂点・インスタンス属性

`vx::Vertex` は `float3 position, float3 normal, float2 texCoord, uint8 jointId, uint8 paletteIndex, uint8 padding[2]`、stride 36 bytes です。

| location | 値 | 型・offset | divisor |
|---:|---|---|---:|
| 0 | Position | float3 / 0 | 0 |
| 1 | Normal | float3 / 12 | 0 |
| 2 | TexCoord | float2 / 24 | 0 |
| 3 | Joint ID | uint8 / 32、`glVertexAttribIPointer` | 0 |
| 4 | Palette index | uint8 / 33、`glVertexAttribIPointer` | 0 |
| 10–13 | InstanceTransform の4列 | float4、`InstanceData` 内 offset 0/16/32/48 | 1 |
| 14 | palette row / pose row | float4、offset 64、stride 80 | 1 |

`GL_TEXTURE_BUFFER` と `samplerBuffer` は OpenGL 3.1 以降の機能で、GLSL 3.30 / 本実機OpenGL 3.3で利用可能です。ボーン行列を `GL_RGBA32F` texel buffer に転送し、1行列あたり4 texel、NPCごとに16行列を `texelFetch` で読みます。raylibのコンテキスト作成後にWGLから関数ポインタを取得します。

256×Nの `GL_RGBA8` パレットアトラスを使用します。`texelFetch(ivec2(paletteIndex, paletteRow), 0)` のためフィルタやUV補間による色滲みがありません。ベンチ用に個体別256×1テクスチャも同時保持し、R0/R1とR2/R3/R4を切り替えます。従ってベンチCSVのテクスチャ割当列は両方式分を含みます。

## 描画方式

- **R0**: NPCごとにGPUメッシュを複製し、ボーンプリミティブごとに描画。
- **R1**: メッシュ共有し、ボーンプリミティブごとに描画。
- **R2**: プリミティブを1メッシュにまとめ、NPCごとに1回描画。
- **R3**: 同一メッシュを持つNPCをインスタンスバッチ化。
- **R4**: R3に距離LOD・フラスタムカリング・PoseCacheまたは更新頻度制御を適用。

CPUキャッシュはメッシュ生成物を共有し、GPUハンドルはアプリケーション側 `gpu_meshes` が所有します。キャッシュ除外・シーン再生成時はGPUリソースを明示解放し、CPUの `shared_ptr` 生存数とGPUバッファ割当量は別集計です。

## 統合時の境界

`viewer/src/voxel_instancing.h` のバッファ寿命・インスタンス属性バインド・フラスタム判定を再利用できます。P3検証アプリはraylibの通常メッシュシェーダー経路に依存しないカスタムVAO/VBO/IBOと独自GLSLを使うため、本家統合時は `rlgl` の状態キャッシュと生OpenGL状態を同期するアダプター層を設け、GL状態の混在を回帰確認してください。

正式素体、16ボーン骨格、4モーション、24素材、256×1パレット、`vxbin_v1.0`、PCG32、revision契約は変更していません。新しい再生方針（ループ属性）は `configs/animation_playback.json` のサイドカーで保持します。
