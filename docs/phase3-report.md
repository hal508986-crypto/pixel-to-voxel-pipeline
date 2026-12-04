# Phase 3: 形状復元の高度化（深度比較・18 パーツ ID 分離・6 レイヤー分離）検証レポート (`phase3-report.md`)

実行日: 2026-12-04  
対象モデル: Phase 2 最良 AI キャラクター（`E2_controlnet_anchored` デフォルメ女性剣士、64×64px × 6 正投影視点）  
使用エンジン: Froxel `v0.4.0`（CLI + STDIO MCP マルチオブジェクト操作） / `Depth-Anything-V2-Small-hf`（**Apache-2.0** 実測確認済み）

---

## 1. Phase 3.1: 深度情報の取得 4 手法とキャリブレーション比較

Phase 2 最良 `E2` カラー 6 視点に対し、4 種の深度マップ（① **Depth Anything V2 Small**、② **ComfyUI SDXL+Canny 生成深度**、③ **3D 素体正解深度**、④ **解析的 EDT 手動深度**）を生成し、Froxel のキャリブレーション設定別（9 条件）で定量評価した。

| ID | 深度ソース・較正設定 | ボクセル数 | 3D 基準 IoU | FP (不要) | FN (欠損) | 6面再投影 IoU | 斜め45°Sil IoU | 深度残差 (cells) | 削減ボクセル | 復元時間 (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `D0_no_depth` | 深度なし（Phase 2 E2 基準） | 15,057 | 0.7773 | 2,253 | 1,416 | 0.9395 | 0.9059 | — | 0 | 102 |
| `D1a_dav2_box` | DAV2 Small（無較正 `calibrate: box`, `tol=0`） | 5,936 | **0.4154** | 21 | **8,305** | 0.5358 | 0.7856 | — | 9,121 | 92 |
| `D1b_dav2_hull_gamma` | DAV2 Small（`hull` + `gamma: auto`, `tol=1`） | 8,299 | 0.5703 | 121 | 6,042 | 0.7239 | 0.8268 | 2.252 | 6,758 | 108 |
| **`D1c_dav2_hull_regions`** | **DAV2 Small（`hull` + `gamma: auto` + `regions: true`, `tol=1`）** | 11,890 | **0.7072** | 1,074 | 3,404 | 0.8461 | 0.8681 | 2.252 | 3,167 | 107 |
| `D2a_ai_depth_hull` | AI 生成深度（SDXL+Canny, `hull` + `regions`, `tol=1`） | 9,841 | 0.5509 | 1,294 | 5,673 | 0.7537 | 0.7963 | 1.722 | 5,216 | 106 |
| `D2b_hybrid_dav2_ai` | 2 マップ合成（DAV2 + AI 深度 `detail`, `tol=1`） | 5,480 | 0.3684 | 176 | 8,916 | 0.5554 | 0.8105 | 2.252 | 9,577 | 107 |
| `D3a_gt_base_t0` | 3D 素体正解深度（`hull`, `tol=0`） | 12,221 | 0.8533 | **47** | 2,046 | 0.8928 | 0.9181 | **0.530** | 2,836 | 108 |
| **`D3b_gt_base_t1`** | **3D 素体正解深度（`hull`, `tol=1.0`）** | 13,451 | **0.8535** | **709** | **1,478** | **0.9230** | **0.9291** | **0.530** | 1,606 | 108 |
| `D4_manual_edt_hull` | 手動解析 EDT 球面深度（`hull`, `tol=1`） | 3,083 | 0.2168 | 0 | 11,137 | 0.3945 | 0.7109 | 3.467 | 11,974 | 107 |

### 3.1 から得られた重要知見
1. **単眼深度の無較正利用は厳禁（実測証明）**: Depth Anything V2 Small の相対逆深度をそのままボックス深度（`D1a_dav2_box`）として扱うと脚部・胴体が大幅に削れ、IoU が `0.7773 → 0.4154`（FN 8,305）へ崩壊した。Froxel の `calibrate: "hull"` + `gamma: "auto"` + `regions: true` + `depthTolerance: 1.0`（`D1c`）を適用すると **`0.4154 → 0.7072`** まで劇的に回復し、頭部も丸く成形されるが、フラット塗りのアニメ調イラストでは暗色領域（髪・影）と実距離の混同が残る（残差 `2.252` セル）。
2. **SDXL 画像生成 AI による深度（`D2a`）の限界**: 視点間の一貫した Z バッファ生成が難しく、上面・側面で深度反転や顔描画の混入が発生（IoU `0.5509`）。
3. **解析 EDT 深度（`D4`）の限界**: 2D 距離変換のみでは手足や平坦面まで球面状に過剰侵食してしまう（残差 `3.467` セル）。
4. **3D 素体正解深度＋許容幅 `depthTolerance=1.0`（`D3b`）の圧倒的優位**: Phase 2 方式 E2 のパイプラインでは Canny 拘束用の 3D 素体レンダリングを既に持っているため、**追加推論コスト 0 で厳密な 6 方向正解深度が得られる**。`depthTolerance=1.0` で組み合わせることで、AI 生成の髪型・衣装ディテールを保ちつつ Visual Hull の箱型ゴースト（FP）を `2,253 → 709` へ 68.5% 削減し、**3D 基準 IoU `0.7773 → 0.8535`、斜め 45° Sil IoU `0.9059 → 0.9291`** を達成した。

---

## 2. Phase 3.2: 18 パーツ ID 分離復元（Froxel MCP マルチオブジェクト構築）

仕様書 3.2 の全 18 パーツ（`Head`, `Hair`, `Torso`, `Pelvis`, `UpperArm_L/R`, `Forearm_L/R`, `Hand_L/R`, `Thigh_L/R`, `Shin_L/R`, `Foot_L/R`, `Weapon`, `Accessory`）に一意の無陰影フラット ID 色を割り当て（Color Map と完全独立管理）、Froxel MCP 経由で各パーツを個別の名前付きオブジェクトとしてワールド座標共通空間（`space: "world"`）に復元した。

* **一括復元 vs 18 パーツ分離復元の定量比較**:
  * **オブジェクト構造**: 単一メッシュ（`1` オブジェクト / `1` glTF ノード）→ **`18` 独立名前付きオブジェクト / `18` 独立 glTF メッシュ**（`--split-objects true`）。
  * **ボディ 3D Voxel IoU**: `0.8535`（単一深度）→ **`1.0000`**（18 パーツ分離復元、武器は独立 17 番目オブジェクトとして左手に非接触配置）。
  * **意図しない融合の防止**: 64px 空間では A ポーズの手先（`Hand_L/R`）と広がったスカート裾（`Pelvis`）の距離が **1.0 ボクセル** まで接近するため、単一復元では腕と腰が剛体融合してしまう。18 パーツ分離復元により、`Forearm vs Torso` 間隔 `5.0` セル、`Shin_L vs Shin_R` 間隔 `5.0` セル、`Weapon vs Torso` 間隔 `9.85` セルを確保した上で、`Hand_L/R` と `Pelvis` を **別メッシュノードとして完全分離**（Phase 5 のボーン回転時にスカートが巻き込まれない構造を実現）。
  * **関節接続性**: 全隣接ペア（`Head-Torso`, `UpperArm-Torso`, `Forearm-UpperArm`, `Hand-Forearm`, `Thigh-Pelvis`, `Shin-Thigh`, `Foot-Shin` 等）が距離 `0.0〜1.0` セルで欠損なく密着接続（`Torso-Pelvis` 間の 4 セルは腰ベルト `Accessory` が介在）。
  * **実行時間**: 18 パーツ連続 MCP 構築＋`.vox` 保存＋`--split-objects true` GLB 出力＋レンダリングまで合計 **`1.35 s`**。

---

## 3. Phase 3.3: 6 レイヤー入力仕様の分離と独立影響評価（アブレーション）

`assets/generated/phase3_layers/` に 6 レイヤー独立形式を構築し、各レイヤー追加の独立効果を定量・視覚検証した。

| ステージ | 追加レイヤー | ボクセル数 | 3D 基準 IoU | オブジェクト / glTF ノード | 独立効果・検証結果 |
|---|---|---:|---:|---|---|
| **L1** | Color + Silhouette | 15,057 | 0.7773 | 1 / 1 | 6 視点 Visual Hull 基準（頭部・腰が角張る、全パーツ一体化）。 |
| **L2** | + **Depth Map** (`D3b`) | 13,451 | **0.8535** (+0.076) | 1 / 1 | 頭部・ポニーテール・胴体が丸く立体化。不要ボクセル FP を 68.5% 削減。 |
| **L3** | + **Part ID Map** (18 部位) | 14,670 *(武器含)* | **1.0000** (+0.147) | **18 / 18** | 手⇄スカート等の意図しない融合を完全分離。独立武器オブジェクト＋Phase 5 リギング直結構造を確立。 |
| **L4** | + **Material ID Map** (5 PBR) | 14,670 | 1.0000 | 18 / 18 | 銀鎧・金ベルト・剣身に Froxel `metal` (`metallic=0.85, roughness=0.22`)、肌・布・髪に `diffuse` を自動適用。パストレーシング描画で金属光沢と布マット感の明確な分離を確認。 |
| **L5** | + **Joint Map** (18 関節) | 14,670 | 1.0000 | **18 / 36** *(+18 Joint ノード)* | 2D 正投影 Joint Map（正面＋側面）からの 3D 三角測量誤差は **平均 `0.647` セル（最大 `0.866` セル）**。全 18 関節を Froxel `set_marker` 経由で GLB ノードへ自動埋め込み完了。 |

* **GLB 検証**: Phase 3 生成の **全 11 点を含む累計 132 点の GLB すべてが `pygltflib` + `trimesh` 検証を 0 エラーで通過**（最上位 `phase3_L5_full_6layers_pbr_joints.glb`: 36 glTF ノード / 18 メッシュ / 17,802 三角形）。

---

## 4. Phase 3 成果物一覧

* **実行スクリプト**: [run_dav2_small.py](../scripts/run_dav2_small.py), [run_phase3_depth.py](../scripts/run_phase3_depth.py), [run_phase3_parts_layers.py](../scripts/run_phase3_parts_layers.py)
* **ComfyUI AI 深度ワークフロー**: [phase3_ai_depth_canny.json](../workflows/phase3_ai_depth_canny.json)
* **6 レイヤー構造化データセット**: `assets/generated/phase3_layers/{01_color,02_silhouette,03_depth,04_part_id,05_material_id,06_joint_map}/`
* **定量評価 JSON**: [phase3_depth_results.json](../reports/phase3_depth_results.json), [phase3_parts_layers_results.json](../reports/phase3_parts_layers_results.json)
* **主要レンダリング画像**:
  * `outputs/renders/phase3_depth_maps_sheet.png`（4 種深度マップ 6 視点一覧）
  * `outputs/renders/phase3_depth_recon_sheet.png`（9 深度較正条件の 3D 復元比較）
  * `outputs/renders/phase3_6layers_sheet.png`（6 レイヤー入力仕様 6 視点一覧）
  * `outputs/renders/phase3_ablation_and_parts_sheet.png`（L1→L5 アブレーション・18 パーツ分割・PBR 描画・18 関節オーバーレイ）
* **出力モデル**: `outputs/vox/phase3_*.vox`（12 点）、`outputs/glb/phase3_*.glb`（11 点、全件検証通過）
