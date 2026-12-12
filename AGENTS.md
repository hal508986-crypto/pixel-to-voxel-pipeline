# AGENTS.md — pixel-to-voxel-pipeline エージェント実行プレイブック

このファイルは、AI コーディングエージェントが **「4面ドット絵（または指示）を受け取り、ゲーム投入可能な検証済み 3D ボクセル GLB を作成し、C++ クォータービュー実機で検証完了する」** ための標準作業手順書です。

詳細な C++ 側契約・罠一覧は [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md)、各外部 OSS のライセンス制約は [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) を参照してください。

---

## 0. 前提環境の自動確認

作業開始前に以下が存在することを確認する（未整備なら `setup.ps1` を案内または実行）：
- Python venv: `.venv/Scripts/python.exe`
- Froxel CLI/MCP: `external/froxel-bin/v0.4.0/froxel-0.4.0-windows-x64/froxel.exe`（環境変数 `FROXEL_EXE` で上書き可）
- Khronos glTF-Validator: `external/gltf-validator/node_modules/gltf-validator`
- C++ 実機ビューワー: `viewer/build/quarter_viewer.exe`（`viewer/build.ps1` で再ビルド可）

---

## 1. 標準ワークフロー（4面ドット絵 → 検証済み GLB）

### Step 1: 4面ドット絵の準備・抽出・2D 外周輪郭ピーリング
- **ユーザーから 2×2 の 4面図 PNG を受け取った場合**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\phase8_extract_and_analyze.py --input <path\to\4panel.png>
  ```
  - 論理ピクセルピッチを検出し、`40×40` 透過 RGBA（全高 32px・接地 y=38）と外周 1px 黒縁ピーリング済み PNG を生成する。
- **サブエージェントへ 4面図生成を委譲する場合**:
  - [docs/agent-sprite-delegation-prompt.md](docs/agent-sprite-delegation-prompt.md) と [configs/four_view_sprite_schema.json](configs/four_view_sprite_schema.json) に準拠させ、14〜16 色のクリーンな Cel パレット＋`peeled_40px_*.png` を取得する。
- **外部 AI（Web 版 Gemini / Gemini Task 等）へ参考画像から GLB＋VFX 一式を直接委譲する場合**:
  - 固定ブリーフ集 [docs/agent-gemini-voxel-task-brief.md](docs/agent-gemini-voxel-task-brief.md)（人型 3 頭身 `70 vox/m` / モンスター・ボス `70・60・96 vox/m` / 静的プロップ `24 vox/m`）を使用する。
- **重要原則（上位ルール）**:
  1. **キャラクター素体と武器は必ず分離する**: 3D ボクセル化用の 4面図は **武器を外した素体（A-Pose、側面は直立1軸）** として作成し、武器・盾は **単体スプライト（垂直配置＋グリップ座標）** で別出力する。武装込みの 4面図は検品プレビュー用途のみとし、3D 化入力には使わない（武器と胴体・腕の癒着を構造的に防ぐ）。
  2. **2D 外周黒縁は 3D 化前にピーリングする**: 外周 1px の黒輪郭線（`#120A16`）を付けたまま 3D 投影すると側面（頬など）へ黒ノイズが焼き付くため、必ず外周黒縁のみ除去してから 3D 化する（目や内部アクセントは保持。黒髪・黒衣装には `#120A16` と別色のダークチャコールを使う）。

### Step 2: ボクセル化（用途・頭身に応じた方式選択）
- **静的プロップ・地形タイル**:
  - 6面または 4面の平行投影 PNG から Froxel で `.vox` を作成し、`--merge true --color-atlas true` でエクスポートする。
- **高精細 3 頭身キャラクター（プレイアブル／主要人物・正式標準）**:
  - **正式リファレンス素体は `voxel_base3h_ref`**（無彩色・`70 vox/m`・全高 `1.600 m`・16 ボーン剛体スキン＋拡張ソケット `Ponytail` / `Cape` / `Weapon_R` / `Offhand_L`・改善済み `Idle` / `Walk` / `Dash` / `Jump`）。仕様・再ビルド・キャラクター制作の入口は [docs/voxel-base3h-ref.md](docs/voxel-base3h-ref.md)、ビルダーは `scripts/build_voxel_base3h_ref.py`、唯一のアニメーション定義は `configs/voxel_base3h_ref_animations.json`、正本 GLB は `outputs/voxel_base3h_ref/voxel_base3h_ref.glb`（gitignore 対象。検証生成は必ず `--out-dir` を指定）。新規の 3 頭身キャラクターはこの素体を基準にし、モーション改善は [A/B改善ガイド](docs/research/base3h-animation-refinement/README.md) を参照する。研究結果は全モーションへの有効性を保証しない。
  - **片手剣士 v1（次の武器種研究の固定基準）**: [研究・再生成ガイド](docs/research/base3h-swordsman-1h/README.md)。正式共通16ボーンと基本4モーションを保持し、Weapon_R＋武装9クリップを追加する。以後の武器種は最新 main と本研究の接続契約・生成/監査コード・A/B改善記録を参照し、既存基準を保持して個別の研究成果を追加する。全武器種の初期研究が揃うまで片手剣士 v1 のさらなる演技調整は保留。GLB はコードと定義JSONから再生成するビルド成果物。
  - **レガシー素体 `humanoid_base3h`（既存キャラクターの土台）**: 既存の 3 頭身キャラクターのビルダー（剣士・弓兵・魔導士など）は引き続きこちらを土台にしており、削除・移行しない。以下は旧素体の仕組み。
  - 2-vox 面取りブロック＋3D 局所 AO＋緩急イージングリグの **汎用 3 頭身素体**（`scripts/humanoid_base3h.py`, `scripts/humanoid_rig3h.py`, `configs/humanoid_base3h_{skeleton,animations}.json`）を土台に、髪・衣装・武装・固有スキルだけを差し替えて横展開する（仕様詳細: [docs/voxel-asset-guideline.md](docs/voxel-asset-guideline.md) §8、検証ビルド: `scripts/build_humanoid_base3h.py`、ジョブ実例: `scripts/build_swordswoman.py`）。
- **量産キャラクター（2.0頭身 / 2.5頭身 / 3.0頭身・旧 4 面図フロー）**:
  - 頭身プロファイル: [configs/proportion_profiles.json](configs/proportion_profiles.json)（`2.0h` / `2.5h` / `3.0h`）から解像度・部位比率・Pelvis バウンス係数を取得する。
  - 素朴な 4面 Visual Hull だけでは髪・マント・武器が癒着するため、**パーツ分離構造**（`Head`, `Hair`, `Ponytail`, `Torso`, `Cape`, `Pelvis`, `UpperArm/Forearm/Hand L/R`, `Thigh/Shin/Foot L/R`, `Weapon`, 任意で `Shield` / `Arrow` / `Quiver`）で Froxel MCP 経由構築する（共通ビルダー: `scripts/rig_builder.py`、マルチ頭身＆5武器デモ: `scripts/build_showcase_v2.py`）。

### Step 3: 共通骨格リグ自動フィット＆武器種別アニメーション適用
- 骨格定義: [configs/common_skeleton_humanoid.json](configs/common_skeleton_humanoid.json)（標準 20 ボーン＋`Ponytail` / `Cape` の最大 22 ボーン。左手武器・盾・弓用の `Offhand_Attach` と右手用の `Weapon_Attach` を分離、Rigid Binding weight = `1.0`）
- **自動ピボットフィット**: `scripts/rig_builder.py` の `export_rigged_humanoid()` を使用すれば、パーツボクセルの実測 BBox から各関節ピボットを自動算出し、`2.0h` / `2.5h` / `3.0h` どの頭身でも共通骨格が破綻なくフィットする。
- **武器種別モーション定義**: [configs/weapon_animations.json](configs/weapon_animations.json) から必ず武装に一致する `weapon_style` を選択する（弓持ちに剣振り下ろしを当てないこと）：
  - `sword_slash`（右手剣・斧の袈裟斬り）
  - `sword_shield`（左手盾ガード＋右手戦鎚/剣スマッシュ）
  - `spear_thrust`（右手長槍の前方水平突き）
  - `bow_shoot`（左手弓垂直構え＋半身＋右手弦引き絞り＆リリース）
  - `staff_cast`（右手杖掲げチャージ＋前方魔法詠唱）
- **関節回転符号に注意**: ボクセル空間で吊り下げ手足は `-Z` 向きのため、**膝曲げ=`+X`・肘曲げ=`-X`・腕振り上げ=`-X`**。

### Step 4: ゲーム向け最適化 GLB エクスポート＆座標正規化
- `scripts/rig_builder.py` の `export_rigged_humanoid()` は Froxel `export_mesh --merge true` → 座標＆スケルトン一貫正規化（足元 `Y=0.0`, XZ 中央, `NEAREST` + `CLAMP_TO_EDGE` サンプラー焼き込み）→ Khronos 検証まで一括実行する。
- 単体 CLI で出力する場合:
  ```powershell
  froxel.exe run export_mesh --input <model.vox> --path <out.glb> --merge true --split-objects false
  ```
  - 頂点 AO 陰影を焼き込む場合は `--ao-strength 0.45 --ao-radius 2`（64px は `0.55 / 3`）を追加。
  - ⚠️ Froxel `v0.4.0` はスケルトン付きモデルへの `--color-atlas true` を拒否するため、キャラはパレット方式、静的プロップのみ `--color-atlas true` を使う。
  - **Accessor `min`/`max` 注意**: `round(float(v), 6)` で丸めると Khronos validator で `ACCESSOR_MIN_MISMATCH` になるため、必ず `float(v)` の厳密値（float32 そのまま）を格納すること。

### Step 5: 自動品質ゲート（出荷前必須）
すべての出力 GLB に対して以下を必ず合格させる（参照: `scripts/run_phase6_mesh_opt.py` の `inspect_glb_deep()`）：
1. **Khronos 公式 `gltf-validator`**: `khronos_errors == 0` かつ `khronos_warnings == 0`
2. **法線検証**: 単位長誤差 `< 1e-3`、NaN/Inf なし
3. **ボーン境界整合性（リグ付きモデル）**: `cross_bone_merged_triangles == 0`、`non_rigid_vertices == 0`

### Step 6: C++ クォータービュー実機目視検証
- 単体対話確認: `viewer/build/quarter_viewer.exe --model <out.glb>`
- **ラインナップ＆攻撃ピーク自動キャプチャ（推奨）**:
  ```powershell
  .\viewer\build\quarter_viewer.exe --lineup a.glb,b.glb,c.glb --clip 2 --anim-frac 0.50 --preserve-scale --out outputs\renders\check_attack.png
  ```
- 以下を必ず画像目視確認する：
  - パレット色の滲みなし（`TEXTURE_FILTER_POINT`）
  - Cel ライティング＋スクリーンスペース 3D インクアウトライン（`#120A16`）でのシルエット視認性
  - `Idle` / `Walk` / `Attack` 再生時の武器軸・左右保持・関節回転（例: 弓が垂直に正面を向くか、槍が水平に突けているか）

---

## 2. SRPG モジュラー地形・プロップ・複数マス山岳パイプライン

> **新規アセットは 24 vox/tile（1マス=1.0m）を既定**とし、建物・地形・小物・樹木は**数式で3Dを直接積む**。8 vox/tile の手打ち 4面図は旧版。解像度・方式の選び方・品質ルーブリック・実装規約・30×30 広大マップ／非尖鋭山岳設計・リアルタイム DoF／シャドウ設計は [docs/voxel-asset-guideline.md](docs/voxel-asset-guideline.md)（§1〜§10）を正とする（キャラクターは約 24 vox/m で既に同粒度）。根拠と再現テスト手順は [docs/voxel-quality-findings.md](docs/voxel-quality-findings.md)。

SRPG 戦場マップ用の静的タイル・遮蔽プロップ・モジュラー川/橋・複数マス山岳は以下の汎用スクリプトで一括生成＆Khronos 検証できる（仕様契約: [configs/srpg_tile_schema.json](configs/srpg_tile_schema.json)）：
- **モジュラー地形・遮蔽樹木・自動接続川・橋（20種, 24×12×24 vox/tile）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\srpg_terrain_builder.py --out outputs\srpg_terrain --tile-vox 24
  ```
- **草原タイル v2（初期の平地・花・高地草原の作り直し, 24×12×24 vox/tile）**: 24 周期ノイズで継ぎ目なし・草の房・接地陰・側面の草の垂れ、平地 6 変種＋花 2 種＋クローバー・小石・土・枯れ草＋高地（地図には `water_autotile.pick_grass` が同じ見た目を隣に置かないよう散らす）。EnvFX grass sidecar 付き。評価基準と比較は [docs/research/grass-tiles-v2/README.md](docs/research/grass-tiles-v2/README.md)（`--preview-only` は Froxel 不要で比較画像だけ出す）:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_grass_v2.py
  .\.venv\Scripts\python.exe scripts\capture_grass_v2_wind.py   # 風（明暗帯）の実機撮影。初期版と左右比較
  ```
- **水辺タイル v2（草原 v2 につながる湖・湖岸・川、高台・崖・高台の川・滝・河口、坂・2 段の崖・段違いの崖・橋・浅瀬, 177 タイル）**: 水域の形と高さは初期版・E4 シェーダーと同一、全タイルが yaw ごとの版（`_r0/_r90/_r180/_r270`）を持ち、置く yaw の版を選ぶと草原 v2・湖面模様と一致。辺の種類（陸・湖・湖岸半分・川・高台・崖半分・高台の川）が同じなら任意の組み合わせで継ぎ目なし。頂点（0 湖 / v>=1 は段 v-1、何段でも）と川の辺・坂のマスから、源流 → 段ごとの滝 → 河口・坂・高い崖・段違いの崖までを `water_autotile.resolve` が選ぶ（タイルは相対の高さだけを持ち、置く段 `base` × 0.5 m 持ち上げる）。配置からタイルを選ぶのは `scripts/water_autotile.py`。浜・石の段・葦・ガマ・睡蓮・川の岩と泡。EnvFX water sidecar 付き。評価基準と比較は [docs/research/water-tiles-v2/README.md](docs/research/water-tiles-v2/README.md):
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_water_v2.py                  # GLB・water 分割・sidecar（--preview-only で比較画像のみ）
  .\.venv\Scripts\python.exe scripts\water_motion_preview.py                 # 水面の動きの参照 GIF
  ```
  風の数値参照と簡易プレビューは `scripts/grass_wind_preview.py`（Froxel・ビューワー不要）。
- **草原の遮蔽物 v2（木・針葉樹・林・背の高い草・茂み・小岩・大岩, 19 種＝6 つの種類と変種）**: 1 マスの歩行面に載せる上物。外周 1 vox を空け、林・茂み・小岩はユニットが立つ真ん中を空ける。背の高い草は草原 v2 の 5 色と grass sidecar で風が流れる。遊びの値は `PROP_GAMEPLAY`、地形への配置は `procedural_cover_props.place_cover`（道を切らない、変種は 8 近傍で同じものを避ける）。種類を増やす前後の繰り返しの比較は `scripts/variety_compare.py`。正式素体を立たせた見え方・色の比較と評価基準は [docs/research/cover-props-v2/README.md](docs/research/cover-props-v2/README.md):
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_cover_v2.py                  # GLB（--preview-only で比較画像と数値のみ）
  ```
- **複数マス山岳スカルプト＆シームレスタイル自動スライス**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\mountain_slicer.py --config configs\mountain_range_example.json --out outputs\srpg_mountain
  ```
- **開閉アニメーション付き SRPG 宝箱（3ランク, 4ボーン, `Closed`/`Open`/`Opened`/`Close`）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_interactive_chests.py --out outputs\srpg_chests
  ```
- **魔王城の玉座の間（参考画像ベースの紫×緋×溶岩タイル21種, 24vox/tile）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_demon_castle.py
  ```
  - **v2（現行・数式 24vox）**: 床・壁・柱・燭台・水晶・旗・松明・欄干を `scripts/procedural_castle.py` で数式化。ガーゴイル・玉座・髑髏は `scripts/procedural_statues.py` で **48vox/tile**（GLB の実寸は 1.0m のまま）、絨毯階段のみ旧版。ブラウザ用ビューワーは `scripts/export_scene_viewer.py --scene-dir outputs/srpg_demon_castle_v2`（港町とは別データ）。`.\.venv\Scripts\python.exe scripts\build_srpg_demon_castle_v2.py`
  - 部分フットプリントのプロップ（旗・壁飾り等）は `scripts/glb_pivot.py` でタイル中心基準の位置へ戻してから Khronos 検証する（共有の `normalize_grid_glb_in_place` は bbox 中心へ寄せるため）。
- **港町 v3（現行・数式, 23×18マス, 24vox/tile）**: v2 と同じ配置で全アセットを数式から生成（地形 `procedural_terrain.py`・建物 `procedural_building.py`・小物 `procedural_props.py`・木 `procedural_tree.py`）。ブラウザ用ビューワー `viewer.html` は `scripts/export_scene_viewer.py --scene-dir outputs/srpg_harbor_town_v3`。
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_harbor_town_v3.py
  ```
- **（旧版）港町 v1（GPT生成の参考画像 → Claude手打ち4面図 → ボクセル化, 8vox/tile）**:
  1. 参考画像: GPT サブエージェント（`delegate_task` → codex）に等角ボクセルアートを出させ `outputs/harbor_town/reference/` に保存。指示は [docs/agent-voxel-art-reference-prompt.md](docs/agent-voxel-art-reference-prompt.md) の共通ブロック（SRPG用途のため建物・小物は疎に、色数は不問）を使う。
  2. Claude が画像を読み、プロップごとに正面・側面・（必要なら）上面を `configs/harbor_town_pixel_art/*.txt` へ手打ち（行末の ` *N` で N 行繰り返し）。
  3. ビルド（4面図→PNG正本→Visual Hull→GLB→Khronos検証→実機撮影まで一括）:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_harbor_town.py
  ```
- **（旧版）港町 v2（疎な SRPG 向け構成, 8vox/tile）**: 参考画像 `outputs/harbor_town_v2/reference/`、v1 のプロップ＋新規5種（`cottage_l/s`・`chapel`・`warehouse_wide`・`well`）。
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_harbor_town_v2.py
  ```
- **C++ 実機ジオラマ撮影（`quarter_viewer.exe --scene`）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_diorama_demo.py
  ```

---

## 3. 厳守すべき安全・ライセンス・環境ルール

1. **既存ローカル資産の保護**: `.env` で参照する外部の ComfyUI や `pixel-Asset-converter` は読み取り専用とし、絶対に改変しない。
2. **非商用モデル混入禁止**: `Voxify3D`・`Pixel Ortho`・`Depth Anything V2 Base/Large`（CC-BY-NC）は導入・流用しない。商用用途では `THIRD_PARTY_LICENSES.md` の区分に従う。
3. **Windows 固有の既知の罠**:
   - PowerShell 5.1 の `Set-Content -Encoding UTF8` は BOM を付けて Froxel が失敗するため、JSON は Python `encoding="utf-8"` で書く。
   - 別 venv の Python を子プロセス起動するときは `PYTHONHOME` / `PYTHONPATH` / `VIRTUAL_ENV` を環境変数から削除する。
   - Froxel サブプロセスの `stdout`/`stderr` は `tempfile.TemporaryFile` へ逃がし、パイプ詰まりデッドロックを防ぐ。
   - Froxel `compare_silhouette` は `--background #ff00ff --antialias false --tolerance 10` を明示する。

## 4. Voxel → Pixel / HD-2D Hybrid パイプライン

検証済み GLB を正本として、静止画・8 方向アトラス・再照明用マップをベイクし、3D 地形との混在描画と実行時 2D↔3D 切替に使う。運用基準は [ガイドライン](docs/voxel-to-pixel-hd2d-guideline.md)、再生成手順と採用条件は [最終検証レポート](docs/voxel-to-hd2d-final-report.md) を参照。設計時の根拠は [先行調査](docs/voxel-to-hd2d-research.md) と [ロードマップ](docs/voxel-to-hd2d-roadmap.md) に残す。

プロジェクトルートで実行する。事前に対象 GLB、プレビュー用地形・シーン、回帰テスト用 baseline を用意する。

```powershell
.\viewer\build_sprite_baker.ps1
.\viewer\build_sprite_relight.ps1
.\viewer\build_hd2d_scene.ps1
.\viewer\build_hd2d_hybrid.ps1

$py = '.\.venv\Scripts\python.exe'
& $py scripts/export_sprites.py --model outputs/swordswoman/glb/swordswoman.glb --profile quarter64
& $py scripts/export_animated_sprites.py --assets swordswoman spearman slime
& $py scripts/export_relight_maps.py --assets swordswoman spearman slime
& $py -m pytest tests/test_sprite_baker_p1.py tests/test_sprite_baker_p2.py tests/test_sprite_baker_p3_maps.py tests/test_sprite_relight_p3.py tests/test_hd2d_mixed_p4_depth.py tests/test_hd2d_mixed_p4.py tests/test_hd2d_hybrid_p5_core.py tests/test_hd2d_hybrid_p5.py

powershell -ExecutionPolicy Bypass -File scripts\launch_hd2d_preview.ps1 -Scene field -Resolution mixed_res
.\viewer\build\hd2d_hybrid_viewer_dgpu.exe --hybrid-mode hybrid --units 10
```

- 正本 GLB は Khronos 0 errors / 0 warnings とベイク前後の SHA-256 一致を確認。スプライトは二値 alpha・余白切れなし・接地誤差 ≤ 1 px、武器可読性の対象は W ≥ 8 px / K ≥ 12 px。
- 法線誤差 ≤ 2°、深度誤差 ≤ 1 step、地形との深度順序の誤り 0。両解像度モードでカメラを 1 論理 px にスナップする。
- Hybrid は同じ投影・姿勢で接地差 ≤ 1 論理 px、100 回往復でイベント欠損・重複・二重描画 0。実機で Idle / Walk / Attack、カットインの前後、影・輪郭、未ベイク時の 3D フォールバックを確認する。
