# Phase 5: 共通骨格・Rigid Binding・武器保持修正・アニメーション再利用検証レポート (`phase5-report.md`)

実行日: 2026-12-04  
使用エンジン: Froxel `v0.4.0` STDIO MCP（`add_bone` / `bind_object` / `place_joints` / `add_clip` / `set_clip_keys` / `export_mesh`）

---

## 1. 共通骨格と武器グリップ修正（Phase 5.1）

仕様書 5.1 の標準 18 ボーン階層に加え、武器を独立メッシュのまま右手（`Hand_R`）に正しく保持させる専用アタッチメントボーン `Weapon_Attach` を設けた **計 19 ボーン共通骨格**（[common_skeleton_humanoid.json](../configs/common_skeleton_humanoid.json)）を定義した。

```
Root
 └─ Pelvis
     ├─ Spine
     │   └─ Chest
     │       ├─ Neck ─ Head
     │       ├─ UpperArm_L ─ Forearm_L ─ Hand_L
     │       └─ UpperArm_R ─ Forearm_R ─ Hand_R ─ Weapon_Attach (rest=[48°, -8°, 10°])
     ├─ Thigh_L ─ Shin_L ─ Foot_L
     └─ Thigh_R ─ Shin_R ─ Foot_R
```

### 品質向上のための重要対応
1. **武器（`Weapon`）の把持位置・角度の完全修正**:
   * `Hand_R` の手のひら外側重心（`palm_pivot`）を自動計測し、`Weapon` オブジェクトの革柄中心（下端から 20% 高）を手のひら中央へ自動再配置。
   * `Weapon_Attach` ボーンに `rest_euler_xyz_deg = [48°, -8°, 10°]` を付与して独立メッシュのまま Rigid Binding（重み `1.0`）することで、ボクセル格子を壊さず自然に前方やや上向きへ構えた保持姿勢を実現した。
2. **装飾品（`Accessory`）の高さ別分離**:
   * 頭頂リボン（`z >= 45` → `Head`）、赤いネックマフラー（`z ∈ [31, 44]` → `Chest`）、金ベルト（`z <= 30` → `Pelvis`）を `split_object` で自動分離し、動作中に装飾が浮遊・取り残される現象を完全に防止した。
3. **自動関節ピボット調整 (`place_joints`)**:
   * 18 パーツを Rigid Binding した後に `place_joints (snap="half", band=1.0)` を適用し、各関節の接触面・中点へピボットを自動整列した。

---

## 2. アニメーション実装と GLB 検証（Phase 5.2）

再利用可能な相対オイラー角・骨盤上下ボブ定義（[common_animations_humanoid.json](../configs/common_animations_humanoid.json)）から、以下 3 クリップを Froxel MCP で登録し glTF 2.0 (`.glb`) へエクスポートした。

* **`Idle`** (`1.6s` ループ): 呼吸による骨盤上下・胸部・頭部の微細な揺らぎと、剣を構えた自然な待機姿勢。
* **`Walk`** (`1.0s` ループ): 左右脚の交互スイング、解剖学的に後方へ曲がる膝（`Shin +X`）、前方へ曲がる肘（`Forearm -X`）、骨盤の上下 2 倍周期ボブ＋腰・胸の逆位相ひねり。
* **`Attack`** (`0.8s` 斬撃、検証用追加クリップ): 大振りな振り上げ（`UpperArm_R -120°`）→ 前方袈裟斬り → 構え戻しにより、激しい回転でも `Weapon_Attach` の把持が外れないことを確認。

### 独立 glTF 2.0 検証結果（`pygltflib` + `trimesh`）

| キャラクター | ボーン数 | Rigid Binding 数 | 収録クリップ | `skins` | `JOINTS_0` / `WEIGHTS_0` | 三角形数 (Greedy) | GLB サイズ | 処理時間 | 検証 |
|---|---:|---:|---|---:|---|---:|---:|---:|---|
| **Char 1: Female Swordsman**（Phase 4 最適化済） | 19 | 18 オブジェクト | `Idle`, `Walk`, `Attack` | 1 (19 joints) | あり / あり | 15,224 | 1,351 KB | **231.6 ms** | **PASS** |
| **Char 2: Emerald Ranger**（別外見・再利用検証） | 19 | 18 オブジェクト | `Idle`, `Walk`, `Attack` | 1 (19 joints) | あり / あり | 11,714 | 1,033 KB | **229.8 ms** | **PASS** |

* Phase 1〜5 累計 **135 点の GLB すべてが 0 エラーで検証通過**。

---

## 3. 別外見キャラクターへの共通骨格・同一アニメーション再利用検証

異なる外見・シルエット・カラーパレット・武器を持つ第 2 キャラクター **Emerald Ranger**（銀髪・尖り耳・緑の尖がり帽子・森林マント・茶レザー・水色クリスタル大剣）を 18 パーツ構造で生成し、Char 1 と **完全に同一の `apply_common_rig_and_animations()` および同一の骨格 JSON・アニメーション JSON** を一切のキャラ個別調整なしで適用した。

* 処理時間 **`229.8 ms`** で 19 ボーン・Rigid Binding・3 クリップ（`Idle` / `Walk` / `Attack`）すべてが正常に適用・GLB 出力された。
* レンダリング検品（`phase5_animations_and_reuse_sheet.png`）において、両キャラクターとも同一モーションで関節破綻・武器脱落ゼロで動作することを確認した。

---

## 4. Phase 5 成果物一覧

* **共通設定 JSON**: [common_skeleton_humanoid.json](../configs/common_skeleton_humanoid.json) / [common_animations_humanoid.json](../configs/common_animations_humanoid.json)
* **実行スクリプト・評価 JSON**: [run_phase5_rig_anim.py](../scripts/run_phase5_rig_anim.py) / [phase5_rig_anim_results.json](../reports/phase5_rig_anim_results.json)
* **リグ＆アニメーション済みモデル**:
  * Char 1: `outputs/vox/phase5_female_swordsman_rigged.vox` / `outputs/glb/phase5_female_swordsman_rigged.glb`
  * Char 2: `outputs/vox/phase5_emerald_ranger_rigged.vox` / `outputs/glb/phase5_emerald_ranger_rigged.glb`
* **視覚検証シート**:
  * `outputs/renders/phase5_weapon_grip_check.png`（右手武器把持 4 角度確認）
  * `outputs/renders/phase5_c1_idle_strip.png`（女性剣士 `Idle` モーション）
  * `outputs/renders/phase5_animations_and_reuse_sheet.png`（Char 1 & Char 2 `Walk` / `Attack` 並列再利用比較）
