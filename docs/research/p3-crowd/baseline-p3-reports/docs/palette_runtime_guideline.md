# パレットランタイム設計ガイド（Strategy A/B/C/D）

## 1. 色変更とメッシュ構築の完全分離
ボクセル頂点は RGB 色ではなく **パレット番号（`0..255`）** のみを保持する。そのため、髪色・肌色・衣装色・装備色をランタイムで変更しても、ボクセル合成・Greedy Meshing・骨格バインドの再計算は一切不要である。

## 2. 4 方式の比較（1,000 NPC 時実測・試算）
| 方式 | 1,000 体 VRAM | インスタンシング維持 | 行間ブリード | 推奨用途 |
|---|---:|---|---|---|
| **A: 個別 256×1 テクスチャ** | 5,000 KB | **不可（分断）** | なし | 非推奨（単体プレビューのみ） |
| **B: 2D アトラス (`256×N`) + `texelFetch`** | **1,004 KB** | **可** | **なし（`texelFetch` 厳守）** | **OpenGL 3.3 / raylib 5.5 第一推奨** |
| **C: Texture Array (`GL_TEXTURE_2D_ARRAY`)** | 1,004 KB | 可 | なし | レイヤ上限 2,048 以内の OpenGL 3.3+ |
| **D: SSBO / UBO バッファテーブル** | 1,004 KB | 可 | なし | OpenGL 4.3+ / Vulkan / DX12 |

## 3. シェーダ実装上の必須注意点
Strategy B で通常の `texture()` + `GL_LINEAR` を使うと、隣接 NPC のパレット行と色が滲む（行間ブリード）。必ず `GL_NEAREST` かつ整数座標サンプリング `texelFetch(uPaletteAtlas, ivec2(palIdx, paletteRow), 0)` を使用すること（`runtime/shaders/voxel_crowd_instanced.fs` に実装済み）。
