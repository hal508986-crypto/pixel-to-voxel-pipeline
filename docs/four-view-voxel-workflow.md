# 4面ドット絵 → 検証済み GLB ワークフロー（抽出・リグ・Froxel・実機検証）

4面ドット絵入力、旧量産キャラクター（`2.0h` / `2.5h` / `3.0h`）、単体 Froxel CLI エクスポート、および全 GLB 共通の品質ゲート・C++ 実機目視検証の手順書です。

> **使い分け**: 新規の高精細 3 頭身キャラクター制作はコード駆動＋正式素体 `voxel_base3h_ref` が標準です。先に [voxel-base3h-ref.md](voxel-base3h-ref.md) と [procedural-glb-and-vfx-playbook.md](procedural-glb-and-vfx-playbook.md) を参照してください。

---

## Step 1: 4面ドット絵の準備・抽出・2D 外周輪郭ピーリング

- **ユーザーから 2×2 の 4面図 PNG を受け取った場合**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\phase8_extract_and_analyze.py --input <path\to\4panel.png>
  ```
  - 論理ピクセルピッチを検出し、`40×40` 透過 RGBA（全高 32px・接地 y=38）と外周 1px 黒縁ピーリング済み PNG を生成します。
- **サブエージェントへ 4面図生成を委譲する場合**:
  - [agent-sprite-delegation-prompt.md](agent-sprite-delegation-prompt.md) と [four_view_sprite_schema.json](../configs/four_view_sprite_schema.json) に準拠させ、14〜16 色のクリーンな Cel パレット＋`peeled_40px_*.png` を取得します。
- **外部 AI（Web 版 Gemini / Gemini Task 等）へ参考画像から GLB＋VFX 一式を直接委譲する場合**:
  - 固定ブリーフ集 [agent-gemini-voxel-task-brief.md](agent-gemini-voxel-task-brief.md)（人型 3 頭身 `70 vox/m` / モンスター・ボス `70・60・96 vox/m` / 静的プロップ `24 vox/m`）を使用します。
- **上位原則（厳守）**:
  1. **キャラクター素体と武器は必ず分離する**: 3D ボクセル化用の 4面図は **武器を外した素体（A-Pose、側面は直立1軸）** として作成し、武器・盾は **単体スプライト（垂直配置＋グリップ座標）** で別出力する。武装込みの 4面図は検品プレビュー用途のみとし、3D 化入力には使わない（武器と胴体・腕の癒着を防ぐ）。
  2. **2D 外周黒縁は 3D 化前にピーリングする**: 外周 1px の黒輪郭線（`#120A16`）を付けたまま 3D 投影すると側面（頬など）へ黒ノイズが焼き付くため、必ず外周黒縁のみ除去してから 3D 化する（目や内部アクセントは保持。黒髪・黒衣装には `#120A16` と別色のダークチャコールを使う）。

---

## Step 2: ボクセル化（用途・頭身に応じた方式選択）

- **静的プロップ・地形タイル**:
  - 新規 SRPG 地形・建築・小物は [srpg-terrain-pipeline.md](srpg-terrain-pipeline.md) の `24 vox/tile` 数式生成を既定とします。
  - 6面または 4面の平行投影 PNG から Froxel で `.vox` を作成する場合は `--merge true --color-atlas true` でエクスポートします。
- **高精細 3 頭身キャラクター（プレイアブル／主要人物・正式標準）**:
  - **正式リファレンス素体 `voxel_base3h_ref`**: 無彩色・`70 vox/m`・全高 `1.600 m`・16 ボーン剛体スキン＋拡張ソケット（`Ponytail` / `Cape` / `Weapon_R` / `Offhand_L`）・改善済み `Idle` / `Walk` / `Dash` / `Jump`。仕様・再ビルドは [voxel-base3h-ref.md](voxel-base3h-ref.md)、ビルダーは `scripts/build_voxel_base3h_ref.py`、骨格・動作の正本は `configs/voxel_base3h_ref_{skeleton,animations}.json`、ローカルビルド出力は `outputs/voxel_base3h_ref/voxel_base3h_ref.glb`（検証生成は必ず別 `--out-dir`）。
  - **戦闘アニメーション研究**: 採用済み 3 職種（武闘家v3・両手槍兵v2・片手剣士v2）・制作 Skill・正本監査は [research/voxel-combat/README.md](research/voxel-combat/README.md) と [AUDIT.md](research/voxel-combat/AUDIT.md)。旧比較・接続基準の片手剣士 v1 は [research/base3h-swordsman-1h/README.md](research/base3h-swordsman-1h/README.md)、基本モーション A/B 改善は [research/base3h-animation-refinement/README.md](research/base3h-animation-refinement/README.md) を参照。
  - **レガシー素体 `humanoid_base3h`（既存キャラクターの土台）**: 既存キャラのビルダー（剣士・弓兵・魔導士など）は引き続きこちらを土台とし、削除・移行しない。`scripts/humanoid_base3h.py`, `scripts/humanoid_rig3h.py`, `configs/humanoid_base3h_{skeleton,animations}.json` を使用（仕様: [voxel-asset-guideline.md](voxel-asset-guideline.md) §8、検証ビルド: `scripts/build_humanoid_base3h.py`、実例: `scripts/build_swordswoman.py`）。
- **量産キャラクター（`2.0h` / `2.5h` / `3.0h`・旧 4 面図フロー）**:
  - 頭身プロファイル: [proportion_profiles.json](../configs/proportion_profiles.json)（`2.0h` / `2.5h` / `3.0h`）から解像度・部位比率・Pelvis バウンス係数を取得します。
  - 素朴な 4面 Visual Hull だけでは髪・マント・武器が癒着するため、**パーツ分離構造**（`Head`, `Hair`, `Ponytail`, `Torso`, `Cape`, `Pelvis`, `UpperArm/Forearm/Hand L/R`, `Thigh/Shin/Foot L/R`, `Weapon`、任意で `Shield` / `Arrow` / `Quiver`）で Froxel MCP 経由構築します（共通ビルダー: `scripts/rig_builder.py`、デモ: `scripts/build_showcase_v2.py`）。

---

## Step 3: 共通骨格リグ自動フィット＆武器種別アニメーション適用（旧量産フロー）

- 骨格定義: [common_skeleton_humanoid.json](../configs/common_skeleton_humanoid.json)（標準 20 ボーン＋`Ponytail` / `Cape` の最大 22 ボーン。左手用 `Offhand_Attach` と右手用 `Weapon_Attach` を分離、Rigid Binding weight = `1.0`）。
  - ⚠️ `voxel_base3h_ref`（16 ボーン）とは別系統で互換を保証しません。
- **自動ピボットフィット**: `scripts/rig_builder.py` の `export_rigged_humanoid()` は、パーツボクセルの実測 BBox から各関節ピボットを自動算出し、`2.0h` / `2.5h` / `3.0h` のどの頭身にも共通骨格をフィットさせます。
- **武器種別モーション定義**: [weapon_animations.json](../configs/weapon_animations.json) から必ず武装に一致する `weapon_style` を選択します（弓持ちに剣振り下ろしを当てないこと）：
  - `sword_slash`（右手剣・斧の袈裟斬り）
  - `sword_shield`（左手盾ガード＋右手戦鎚/剣スマッシュ）
  - `spear_thrust`（右手長槍の前方水平突き）
  - `bow_shoot`（左手弓垂直構え＋半身＋右手弦引き絞り＆リリース）
  - `staff_cast`（右手杖掲げチャージ＋前方魔法詠唱）
- **関節回転符号**: ボクセル空間で吊り下げ手足は `-Z` 向きのため、**膝曲げ=`+X`・肘曲げ=`-X`・腕振り上げ=`-X`**。

---

## Step 4: ゲーム向け最適化 GLB エクスポート＆座標正規化

- `scripts/rig_builder.py` の `export_rigged_humanoid()` は Froxel `export_mesh --merge true` → 座標＆スケルトン一貫正規化（足元 `Y=0.0`, XZ 中央, `NEAREST` + `CLAMP_TO_EDGE` サンプラー焼き込み）→ Khronos 検証まで一括実行します。
- 単体 CLI で出力する場合:
  ```powershell
  froxel.exe run export_mesh --input <model.vox> --path <out.glb> --merge true --split-objects false
  ```
  - 頂点 AO 陰影を焼き込む場合は `--ao-strength 0.45 --ao-radius 2`（64px は `0.55 / 3`）を追加します。
  - ⚠️ Froxel `v0.4.0` はスケルトン付きモデルへの `--color-atlas true` を拒否するため、キャラはパレット方式、静的プロップのみ `--color-atlas true` を使います。
  - **Accessor `min`/`max` 注意**: `round(float(v), 6)` で丸めると Khronos validator で `ACCESSOR_MIN_MISMATCH` になるため、必ず `float(v)` の厳密値（float32 そのまま）を格納します。

---

## Step 5: 自動品質ゲート（出荷前必須）

すべての出力 GLB に対して以下を合格させます（参照: `scripts/run_phase6_mesh_opt.py` の `inspect_glb_deep()`）：
1. **Khronos 公式 `gltf-validator`**: `khronos_errors == 0` かつ `khronos_warnings == 0`
2. **法線検証**: 単位長誤差 `< 1e-3`、NaN/Inf なし
3. **ボーン境界整合性（リグ付きモデル）**: `cross_bone_merged_triangles == 0`、`non_rigid_vertices == 0`

3 頭身キャラクターでは `scripts/audit_animation.py` によるモーション監査（床貫通・ボーン長ドリフト等）も併用します。

---

## Step 6: C++ クォータービュー実機目視検証

- 単体対話確認:
  ```powershell
  .\viewer\build\quarter_viewer.exe --model <out.glb>
  ```
- **ラインナップ＆攻撃ピーク自動キャプチャ（推奨）**:
  ```powershell
  .\viewer\build\quarter_viewer.exe --lineup a.glb,b.glb,c.glb --clip 2 --anim-frac 0.50 --preserve-scale --out outputs\renders\check_attack.png
  ```
- 目視確認ポイント:
  - パレット色の滲みなし（`TEXTURE_FILTER_POINT`）
  - Cel ライティング＋スクリーンスペース 3D インクアウトライン（`#120A16`）でのシルエット視認性
  - `Idle` / `Walk` / `Attack`（または `Dash` / `Jump`）再生時の武器軸・左右保持・関節回転（例: 弓が垂直に正面を向くか、槍が水平に突けているか）
