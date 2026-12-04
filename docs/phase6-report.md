# Phase 6: ゲーム向けメッシュ最適化・glTF 2.0 妥当性検証レポート (`phase6-report.md`)

実行日: 2026-12-04  
検証ツール: **Khronos 公式 `gltf-validator` `2.0.0-dev.3.10`** ＋ 独自バイナリ検査器（[run_phase6_mesh_opt.py](../scripts/run_phase6_mesh_opt.py)：法線長・ボーン境界跨ぎ・Rigid 重み・色維持 MAE）

---

## 1. リグ＆アニメーション付きキャラクター（女性剣士 64px・14,668 Voxels・19 ボーン）最適化比較

| 方式 ID | 内容 | 三角形数 | Naive比 | Culling比 | 頂点数 | DrawCall | マテリアル | テクスチャ容量 | GLBサイズ | リグ互換 | ボーン跨ぎ面 | 色MAE | Khronos検証 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| `naive_cube` | Naive Cube（カリングなし） | 176,016 | 基準 | — | 352,032 | 1 | 1 | 0 B | 15,815 KB | 非対応 | 0 | 2.14 | 0 err / 0 warn |
| `culling_single` | Internal Face Culling (1 Mesh) | 21,736 | -87.7% | 基準 | 24,758 | **1** | 1 | 223 B (`256×1`) | 1,633 KB | **対応 (3 clip)** | **0** | 0.00 | **0 err / 0 warn** |
| `culling_split` | Internal Face Culling (18 Mesh) | 21,736 | -87.7% | 0.0% | 24,787 | 18 | 1 | 223 B (`256×1`) | 1,653 KB | **対応 (3 clip)** | **0** | 0.00 | **0 err / 0 warn** |
| **`greedy_single`** | **Greedy + Palette (1 Mesh・推奨)** | **16,084** | **-90.9%** | **-26.0%** | **21,130** | **1** | **1** | **223 B (`256×1`)** | **1,369 KB** | **対応 (3 clip)** | **0** | **0.14** | **0 err / 0 warn** |
| `greedy_split` | Greedy + Palette (18 Mesh・着脱用) | **15,224** | **-91.3%** | **-30.0%** | **20,675** | 18 | 1 | 223 B (`256×1`) | 1,351 KB | **対応 (3 clip)** | **0** | 0.14 | **0 err / 0 warn** |
| `greedy_vcolor` | Greedy + VertexColor (`COLOR_0`) | 16,084 | -90.9% | -26.0% | 21,130 | **1** | 1 | **0 B (テクスチャ不要)** | 1,533 KB | **対応 (3 clip)** | **0** | 0.14 | **0 err / 0 warn** |
| `greedy_ao` | Greedy + Baked Vertex AO (`0.55`) | 19,644 | -88.8% | -9.6% | 23,606 | **1** | 1 | 223 B (`256×1`) | 1,915 KB | **対応 (3 clip)** | **0** | 5.30 *(AO陰影)* | **0 err / 0 warn** |
| `color_atlas_static` | Cross-Palette Greedy + ColorAtlas | **7,904** | **-95.5%** | **-63.6%** | 13,594 | **1** | 1 | 6,582 B (`128×96`) | 528 KB | 非対応 *(静的専用)* | — | 0.78 | **0 err / 0 warn** |
| `lod_32px_static` | 32px 半解像度 LOD 簡略化 | **3,182** | **-98.2%** | **-85.4%** | 4,493 | **1** | 1 | 223 B (`256×1`) | 179 KB | 非対応 *(遠距離LOD)* | — | 20.33 | **0 err / 0 warn** |

---

## 2. 静的ゲームプロップ（宝箱 64px・59,928 Voxels）最適化比較

| 方式 ID | 内容 | 三角形数 | Naive比 | Culling比 | 頂点数 | テクスチャ容量 | GLBサイズ | 色MAE | Khronos検証 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `naive_cube` | Naive Cube（カリングなし） | 719,136 | 基準 | — | 1,438,272 | 0 B | 64,611 KB | 0.00 | 0 err / 0 warn |
| `culling_only` | Internal Face Culling のみ | 19,312 | -97.3% | 基準 | 13,366 | 133 B (`256×1`) | 645 KB | 0.00 | 0 err / 0 warn |
| `greedy_palette` | Greedy + Palette Texture | 1,620 | -99.8% | -91.6% | 2,262 | 133 B (`256×1`) | 91 KB | 0.00 | 0 err / 0 warn |
| `greedy_vcolor` | Greedy + Vertex Colors | 1,620 | -99.8% | -91.6% | 2,262 | **0 B** | 108 KB | 0.00 | 0 err / 0 warn |
| **`greedy_color_atlas`** | **Cross-Palette Greedy + ColorAtlas（静的推奨）** | **208** | **-99.97%** | **-98.9%** | **364** | **802 B** | **15 KB** | **0.00** | **0 err / 0 warn** |
| `greedy_atlas_baked` | ColorAtlas + レイトレ AO/太陽光ベイク (`KHR_materials_unlit`) | **208** | **-99.97%** | **-98.9%** | **364** | 2,151 B | 17 KB | 3.46 *(ベイク陰影)* | **0 err / 0 warn** |

---

## 3. 妥当性・互換性・品質検証から得られた重要知見

1. **Khronos 公式 `gltf-validator` 全 15 GLB 完全合格（Errors: 0 / Warnings: 0）**:
   * 全モデルで法線ベクトル長誤差 `0.000000`、NaN/Inf なし、アクセサ境界・バッファ整列すべて glTF 2.0 仕様に完全準拠。
2. **ボーン境界の厳格保護を全三角形で実証**:
   * 全リグ付きモデル（`greedy_single`, `greedy_split`, `greedy_vcolor`, `greedy_ao`）のすべての三角形（計 67,036 三角形）について 3 頂点の `JOINTS_0` / `WEIGHTS_0` を全件検査した結果、**ボーン境界を跨いだ不正統合三角形は `0` 件、非 Rigid 頂点（重み ≠ 1.0）も `0` 件** であった。
3. **1 ドローコール統合（`splitObjects=false`）vs パーツ別（`splitObjects=true`）の使い分け**:
   * `greedy_single`（`splitObjects=false`）は **18 パーツ＋19 ボーンの Rigid Binding を維持したまま 1 Draw Call / 1 Material / 223 B パレットテクスチャ** で描画でき、100〜1,000 体配置時の CPU/GPU ドローコール負荷を最小化できる（Phase 7 の主力候補）。
   * 武器のみ動的に持ち替えたい場合は「ボディ 17 パーツを 1 メッシュ (`1 Draw Call`)＋武器のみ別 GLB として `Weapon_Attach` ボーンへアタッチ」する構成が実ゲームでは最も効率的。
4. **ColorAtlas (`--color-atlas true`) の仕様制約と静的プロップでの絶大な効果**:
   * 実測確認通り、Froxel `v0.4.0` はスケルトン付きモデルへの `colorAtlas` を明示拒否する（`The colour atlas needs one rigid mesh: no skeleton, splitObjects or vertexColors.`）。
   * 一方で、宝箱・建物・樹木・地形などの **静的ゲームアセット** では `greedy_color_atlas` が三角形数を **719,136 → 208（-99.97%）、ファイルサイズを 64.6 MB → 15 KB** まで圧縮し、色誤差も `0.00` で完全一致する。
5. **Phase 7（C++ ビューワー）向けの実装上の重要メモ**:
   * `Weapon_Attach` のグリップ傾き（`rest = [48°, -8°, 10°]`）は glTF スケルトンジョイントのローカル回転として格納されているため、C++ ビューワー側でスキニング（`UpdateModelAnimation` / ジョイント行列適用）を有効化して描画することで正しい剣保持姿勢・アニメーションが再現される。

---

## 4. Phase 7 へ推奨するゲーム用出力プロファイル

| 用途 | 推奨方式 | 三角形数 | Draw Call | テクスチャ |
|---|---|---:|---:|---|
| **通常キャラクター（アニメあり）** | `greedy_single` (`--merge true --split-objects false`) | 16,084 | **1** | 223 B (`256×1`) |
| **視覚リッチ版キャラクター（Unlit/簡易光源）** | `greedy_ao` (`--merge true --ao-strength 0.55`) | 19,644 | **1** | 223 B (`256×1`) |
| **遠距離・1,000 体群衆 LOD** | `lod_32px_static`（または 32px リグ版） | 3,182 | **1** | 223 B (`256×1`) |
| **静的プロップ・建物・地形** | `greedy_color_atlas` (+ 任意 `bake`) | 208 *(宝箱)* | **1** | ~0.8〜6.5 KB |

---

## 5. 成果物一覧

* **実行スクリプト・評価 JSON**: [run_phase6_mesh_opt.py](../scripts/run_phase6_mesh_opt.py) / [phase6_mesh_opt_results.json](../reports/phase6_mesh_opt_results.json)
* **検証済み最適化 GLB 一式（全 15 点、Khronos 0 err / 0 warn）**: `outputs/glb/phase6/`
* **視覚比較シート**: `outputs/renders/phase6_mesh_optimization_sheet.png`
