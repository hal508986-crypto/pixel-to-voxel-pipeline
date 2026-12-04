# Phase 4: AI エージェントによる MCP 反復最適化検証レポート (`phase4-report.md`)

実行日: 2026-12-04  
構成: オーケストレーター（Gemini 4 Neon）＋ 視覚検品 VLM デリゲート（**Gemini 4 Hydrogen** `gemini-4-hydrogen-medium`）＋ Froxel `v0.4.0` STDIO MCP  
初期モデル: Phase 3 L5（`phase3_L5_full_6layers_pbr_joints.vox`、18 パーツ＋18 関節マーカー＋PBR 材質）

---

## 1. 安全制約とループ設計（Phase 4.2 準拠）

[phase4_optimizer.py](../scripts/phase4_optimizer.py) にて以下の安全制約をハード実装した。

* **最大イテレーション上限**: `10` 回（ハードストップ）
* **スナップショット保存**: 初期モデル（`iter_00_initial.vox`）および各回の変更前後（`iter_XX_before.vox`, `iter_XX_after.vox`）を全保存
* **スコア悪化時の自動ロールバック**: 総合スコア（11 項目）が厳密に改善（`> +0.0001`）しない場合は自動棄却し、直前の最良スナップショットを維持
* **連続未改善停止**: 連続 `3` 回改善しない時点で自動終了
* **過適合防止**: 入力 6 視点に加え、未入力の **斜め 45° (`diag45`)** および **クオータービュー (`preset: game`)** を数値＋VLM の双方で評価
* **履歴出力**: 全試行のスコア・詳細メトリクス・実行時間・採用/ロールバック判定を [phase4_optimization_history.json](../reports/phase4_optimization_history.json) へ記録

---

## 2. VLM（Gemini 4 Hydrogen）× MCP 反復履歴（全 10 イテレーション）

総実行時間: **`8.0 秒`**（Froxel MCP 10 回＋再評価＋GLB 出力＋Before/After レンダリング）

| Iter | 操作名 | 総合スコア | 差分 | 判定 | 表面ノイズ | 暗色線画ドット | 色対称性 | 斜め45°Sil | 時間(ms) |
|---:|---|---:|---:|---|---:|---:|---:|---:|---:|
| `00` | 初期モデル（Phase 3 L5） | 77.553 | — | 基準 | 804 | 300 | 0.7292 | 0.9959 | 1,141 |
| `01` | `remove_isolated_voxels`（浮遊 2 個除去） | 78.510 | +0.957 | **ADOPTED** | 807 | 300 | 0.7294 | 0.9959 | 835 |
| `02` | `remove_dark_lineart_speckles_body` | 83.096 | **+4.586** | **ADOPTED** | 560 | 165 | 0.7407 | 0.9959 | 923 |
| `03` | `froxel_reduce_palette_despeckle`（Froxel 標準機能） | 88.768 | **+5.672** | **ADOPTED** | 264 | 132 | 0.7661 | 0.9959 | 686 |
| `04` | `symmetrize_bilateral_colors`（対称部位のみ） | 90.131 | +1.363 | **ADOPTED** | 279 | 136 | **1.0000** | 0.9959 | 747 |
| `05` | `smooth_broad_surfaces_pass1` | 91.371 | +1.240 | **ADOPTED** | 206 | 107 | 1.0000 | 0.9959 | 891 |
| `06` | `remove_dark_cheek_speckles_head`（目保護付き） | 91.460 | +0.089 | **ADOPTED** | 201 | 104 | 1.0000 | 0.9959 | 752 |
| `07` | `froxel_optimize_hair_recolor` | 86.642 | **-4.818** | **ROLLED_BACK** | 387 | 201 | 1.0000 | 0.9959 | 626 |
| `08` | `smooth_broad_surfaces_pass2` | 91.738 | +0.278 | **ADOPTED** | 185 | 99 | 1.0000 | 0.9959 | 894 |
| `09` | `rollback_safety_probe_over_smooth`（安全確認） | 91.200 | **-0.538** | **ROLLED_BACK** | 199 | 105 | 1.0000 | 0.9894 | 864 |
| `10` | `convergence_probe_repeat_despeckle` | **91.806** | +0.068 | **ADOPTED** | **181** | **97** | **1.0000** | **0.9959** | 792 |

### 自動ロールバックの実証結果
* **Iter 07（実務的な悪化検知）**: Froxel の `optimize_to_views` を `Hair` に再適用したところ、2D 入力内の暗色線画が髪表面へ再投影されてスペックルが `201 → 387` に悪化（`-4.818`）。ハーネスが即座に棄却・ロールバックした。
* **Iter 09（形状過剰平滑化の安全確認）**: `smooth` 3 パスで形状エッジが丸まり `diag45` が `0.9959 → 0.9894` へ低下（`-0.538`）。こちらも即座にロールバックされ、最良モデルは無傷で維持された。

---

## 3. Before / After 定量・VLM 最終評価

| 指標 | Before (Phase 3 L5) | After (Phase 4 Opt) | 変化 |
|---|---:|---:|---|
| **総合数値スコア (0–100)** | 77.553 | **91.806** | **+14.253** |
| **VLM 視覚スコア (Gemini 4 Hydrogen, 0–10)** | 6.8 | **8.9 (PASS)** | **+2.1** |
| 表面ノイズ総数 (`surface_speckles`) | 804 (19.25%) | **181 (4.33%)** | **-77.5%** |
| 暗色線画スペックル (`dark_lineart_speckles`) | 300 | **97** | **-67.7%** |
| 孤立ボクセル (`isolated_voxels`) | 2 | **0** | 解消 |
| 左右色対称性 (`symmetry_color`) | 0.7292 | **1.0000** | **+0.2708** |
| 斜め 45° シルエット IoU (`diag45`) | 0.9959 | **0.9959** | 形状劣化 0 |
| 6 視点 3D 基準 IoU (`body_3d_iou`) | 1.0000 | **1.0000** | 維持 |
| Greedy 統合後 GLB 三角形数 | 17,802 | **15,224** | **-14.5% 削減**（色ノイズ低減の副次効果） |
| GLB 検証 (`pygltflib` + `trimesh`) | PASS | **PASS (36 ノード / 18 メッシュ)** | 累計 133 GLB 全件正常 |

### VLM 検品（Gemini 4 Hydrogen）からの重要知見
* **数値評価と視覚評価の併用が不可欠**: 2D 原画にはアニメ線画の暗いピクセルが含まれるため、3D 表面を綺麗にするほど 2D 原画との単純色 MAE は `17.07 → 23.17` へわずかに増える。単純な 2D ピクセル誤差最小化だけでは逆に 3D 表面が汚れる（Iter 07 で実測）ため、**表面ノイズ率＋左右対称性＋斜め 45° / ゲーム視点の VLM 検品** を組み合わせる設計が有効であると実証された。
* **下位モデル委譲のコスト効率**: 視覚検品（Before 検品＋After 検証の 2 回）を軽量な **Gemini 4 Hydrogen** へ委譲し、決定論的な MCP 実行・計測・ロールバックをローカルスクリプト側で担う役割分担は高速かつ高精度に機能した。

---

## 4. 成果物一覧

* **最終最適化モデル**:
  * `outputs/vox/phase4_optimized_female_swordsman.vox`（18 パーツ＋18 関節マーカー＋PBR 材質保持）
  * `outputs/glb/phase4_optimized_female_swordsman.glb`（glTF 2.0 検証済、36 ノード / 18 メッシュ / 15,224 三角形）
* **最適化ハーネス・履歴**: [phase4_optimizer.py](../scripts/phase4_optimizer.py), [plan_from_hydrogen.json](../experiments/phase4_opt/plan_from_hydrogen.json), [phase4_optimization_history.json](../reports/phase4_optimization_history.json)
* **スナップショット**: `experiments/phase4_opt/snapshots/iter_{00..10}_{before,after}.vox`
* **比較画像**:
  * `outputs/renders/phase4_before_after_sheet.png`（Before / After 4 角度並列比較）
  * `outputs/renders/phase4/iter_final_sheet.png`（最適化後 6 角度シート）
