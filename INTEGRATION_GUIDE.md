# pixel-to-voxel-pipeline アセット生成・C++ ゲーム組み込みガイド (`INTEGRATION_GUIDE.md`)

> **対象読者**: 本リポジトリ（`<REPO_ROOT>`）の成果物を将来の **C++ クォータービューゲーム** へ組み込む AI コーディングエージェントおよび開発者。
> **まずこれ 1 ファイルだけ読めば迷わず実装できる** ことを目的に、Phase 0〜7 の試行錯誤から「採用する 1 本道」「GLB 契約仕様」「C++ 側実装チェックリスト」「踏んではいけない罠」を集約したハンドオフ仕様書です。

---

## 1. 本番採用パイプライン（1 本道）

検証で比較した不採用案（Method A〜D1、CPU スキニング、Naive Cube、未校正 DAV2 ボックス投影など）は無視し、以下を採用します。

```text
[1] 多視点ドット絵入力 (64×64px, A-Pose, 武器分離)
      - キャラ推奨: Method E2（3Dベース平行投影 Canny ControlNet + 色アンカー → BEN3 背景抜 → pixel-Asset-converter コア）
      - 静的プロップ: 6面（front/back/left/right/top/bottom）平行投影ドット絵
        │
        ▼
[2] ボクセル再構成 (Froxel v0.4.0 CLI / MCP)
      - キャラ: 18パーツID分離再構成（腕/武器とスカートの癒着防止）＋任意で Phase 4 反復クリーンアップ
      - 静的プロップ: 6面シルエット＋色投影 (`froxel`)
        │
        ▼
[3] 共通リグ＆アニメーション適用（キャラのみ）
      - 共通骨格 JSON: configs/common_skeleton_humanoid.json（19ボーン・Rigid Binding weight=1.0）
      - 共通アニメ JSON: configs/common_animations_humanoid.json（Idle / Walk / Attack）
      - Weapon は Hand_R 子ボーン Weapon_Attach（rest = [48°, -8°, 10°]）へバインド
        │
        ▼
[4] ゲーム向け最適化 GLB エクスポート (froxel run export_mesh) + Khronos 検証
      - アニメ付きキャラ標準: greedy_single (--merge true --split-objects false)  ※1 DrawCall, 16k tris
      - 陰影リッチ版キャラ:   greedy_ao     (--merge true --ao-strength 0.55 --ao-radius 3 --split-objects false)
      - 遠景/群衆 LOD:       lod_32px      (32px 2×2×2 多数決ダウンサンプル + --merge true)
      - 静的プロップ/建物:   greedy_color_atlas (--merge true --color-atlas true) ※宝箱で 208 tris / 15KB
        │
        ▼
[5] C++ ゲームエンジン読込（GPU スキニング + ポイントフィルタ + 原点正規化）
      - 参照実装: viewer/src/main.cpp + viewer/shaders/voxel_{lit,instanced}.vs / voxel_lit.fs
```

---

## 2. 出力 GLB の契約仕様（C++ ゲーム側が前提にしてよいこと）

ゲームエンジン側のローダー・アニメーターを実装する際の **唯一の真実（Contract）** です。

### 2.1 座標系・スケール・原点正規化（超重要）
* **Froxel ボクセル空間（`.vox` / 骨格 JSON）**: 右手系 Z-up（`+X`=モデル左、`-X`=モデル右、`-Y`=正面、`+Z`=上、`z=0` 接地）。
* **エクスポート後 glTF 2.0（`.glb`）**: 右手系 Y-up `(x, z, -y)`、**正面=`+Z`、上=`+Y`、接地=`y=0`**。
* **⚠️ 原点オフセット注意**: Froxel 出力 GLB の頂点座標はボクセルグリッド座標のまま出力される（例: 64px キャラで `min=[6, 0, -52], max=[53, 62, -21]`）。
  * **C++ ローダー側で必ず `BoundingBox` を計算し、底面中央を `(0, 0, 0)`・高さをワールド単位へ正規化すること**:
    ```cpp
    BoundingBox bb = GetModelBoundingBox(model);
    float cx = 0.5f * (bb.min.x + bb.max.x);
    float cz = 0.5f * (bb.min.z + bb.max.z);
    float minY = bb.min.y;
    float h = std::max(0.001f, bb.max.y - bb.min.y);
    float scale = targetWorldHeight / h; // 例: キャラ 1.85f, 宝箱 1.05f
    // 先に原点移動 → 後から均等スケール
    Matrix baseTransform = MatrixMultiply(MatrixTranslate(-cx, -minY, -cz), MatrixScale(scale, scale, scale));
    ```
  * これにより 64px キャラ・32px LOD・静的プロップのすべてが統一スケールかつ足元接地で配置され、その場 Y 回転でも軌道ズレしません。

### 2.2 メッシュ・マテリアル・テクスチャ契約
* **Khronos glTF 2.0 準拠**: 検証済み全 15 GLB が `gltf-validator` で **`0 errors / 0 warnings`**、法線長誤差 `0.000000`。
* **Draw Call**: `greedy_single` / `greedy_ao` / `greedy_color_atlas` はいずれも **1 Mesh / 1 Material / 1 Draw Call**。
* **テクスチャサンプリング（必須）**:
  * パレットテクスチャ（`256×1` PNG, ~223 B）および ColorAtlas（例: `128×96` PNG）は **必ず Nearest（Point）フィルタ ＋ Clamp-to-Edge** を強制すること。
  * 線形補間（Bilinear/Mipmap）のまま描画すると隣接パレット色が混ざり、ピクセルカラーが破綻します。
    ```cpp
    SetTextureFilter(tex, TEXTURE_FILTER_POINT);
    SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
    ```
* **頂点カラー（`COLOR_0`）**:
  * `greedy_ao` および `greedy_vcolor` は `COLOR_0` を持つ。フラグメントシェーダーで `texel * colDiffuse * fragColor` を乗算すれば、パレット版（デフォルト白 `(1,1,1,1)`）と AO 版の両方を単一シェーダーで正しく描画できます。

### 2.3 共通 19 ボーン骨格 & アニメーション契約
定義ファイル: [configs/common_skeleton_humanoid.json](configs/common_skeleton_humanoid.json) / [configs/common_animations_humanoid.json](configs/common_animations_humanoid.json)

* **バインディング方式**: **Rigid Binding（全頂点 weight = `1.0`、ボーン境界を跨ぐ面統合は `0` 件保証）**。
* **ボーン階層（全 19 ボーン）**:
  ```text
  Root
   └─ Pelvis
       ├─ Spine
       │   └─ Chest
       │       ├─ Neck ── Head            (バインド対象: Head, Hair, Accessory_Head)
       │       ├─ UpperArm_L ── Forearm_L ── Hand_L
       │       └─ UpperArm_R ── Forearm_R ── Hand_R
       │                                      └─ Weapon_Attach  (rest=[48°, -8°, 10°] / バインド対象: Weapon)
       ├─ Thigh_L ── Shin_L ── Foot_L
       └─ Thigh_R ── Shin_R ── Foot_R
  ```
* **標準クリップ名（3 クリップ、全キャラ共通）**:
  * `Idle`（`1.6s`, loop）
  * `Walk`（`1.0s`, loop）
  * `Attack`（`0.8s`, oneshot）
* **⚠️ `Weapon_Attach` の扱い**:
  * 剣のグリップ傾き（`48°`）は `Weapon_Attach` ジョイントのローカル回転に格納されています。
  * スキニング無効（バインドポーズ直描画）だと剣が直立するため、**待機状態であっても必ずスキニング（ジョイント行列）を適用して描画**してください。
  * 武器をゲーム内で動的着脱・持ち替えしたい場合は、ボディ 17 パーツを 1 メッシュで出力し、武器のみ別 GLB として `Weapon_Attach` のワールド行列へアタッチする構成を推奨します。

---

## 3. C++ ゲームエンジン組み込みチェックリスト & 実測パフォーマンス目安

参照実装: [viewer/src/main.cpp](viewer/src/main.cpp), [viewer/shaders/voxel_lit.vs](viewer/shaders/voxel_lit.vs), [viewer/shaders/voxel_instanced.vs](viewer/shaders/voxel_instanced.vs), [viewer/shaders/voxel_lit.fs](viewer/shaders/voxel_lit.fs)

### 3.1 C++ 側で必須の実装項目
1. **GPU スキニング必須（CPU スキニングは使わない）**
   * raylib なら `UpdateModelAnimationBones()` + GLSL `boneMatrices[64]` を使用。
   * 実測で CPU スキニング（`UpdateModelAnimation`）は 100 体で `26.2 FPS` まで失速するが、GPU スキニングなら同条件で **`69.7〜84.8 FPS`** を維持。
2. **クォータービュー平行投影カメラ**
   * `CAMERA_ORTHOGRAPHIC`、方位角 `45°`、仰角 `35.264°`（等角）または `30°〜32°`。
3. **簡易ライティングシェーダー**
   * Unlit のままだとボクセル面の境界が潰れやすいため、`voxel_lit.fs` のように「指向性キーライト＋半球アンビエント＋弱い背面フィル」を入れるとピクセル色相を保ったまま立体視認性が上がる（または `greedy_ao` を採用）。
4. **群衆描画の設計**
   * **〜100 体**: 個体別 GPU スキニング（100 DC, `69.7 FPS`）または 4 位相バケット GPU インスタンシング（4 DC, `80.9〜84.8 FPS`）。
   * **数百〜1,000 体**: 遠距離キャラを **32px LOD**（3,182 tris）へ切替＋**永続 Instance VBO/SSBO ＋ フラスタムカリング**（注意: raylib 5.5 組み込みの `DrawMeshInstanced` は毎フレーム一時 VBO を生成・破棄するため、大規模群衆では自前の永続バッファ推奨）。
   * **静的プロップ**: `greedy_color_atlas`（宝箱 208 tris）を GPU インスタンシング（1,000 個でも `277.9 FPS` / `3.60 ms`）。

### 3.2 実測性能リファレンス（RTX 3070 / 1280×720 / MSAA 4x / `glFinish` 同期）
| 用途・体数 | アセット方式 | DrawCall | 三角形/Frame | 平均 FPS | 1% Low FPS |
|---|---|---:|---:|---:|---:|
| 主人公・少数 (1 体) | `char_greedy_single` GPU Skin | 1 | 16,084 | **384.9** | 302.3 |
| 小隊 (10 体・個別位相) | `char_greedy_single` GPU Skin | 10 | 160,840 | **241.2** | 210.5 |
| 大規模戦場 (100 体・個別位相) | `char_greedy_single` GPU Skin | 100 | 1,608,400 | **69.7** | 65.9 |
| 大規模戦場 (100 体・4位相+AO) | `char_greedy_ao` GPU Instanced | 4 | 1,964,400 | **84.8** | 81.4 |
| 群衆遠景 (1,000 体) | `char_lod_32px_static` Instanced | 1 | 3,182,000 | **51.1** | 49.5 |
| 静的プロップ (1,000 個) | `chest_greedy_color_atlas` Instanced | 1 | 208,000 | **277.9** | 259.4 |

### 3.3 C++ ビューワーのビルド＆起動確認コマンド
```powershell
# ビルド（MSVC 2022 x64 + external/raylib/raylib-5.5_win64_msvc16）
powershell -ExecutionPolicy Bypass -File "<REPO_ROOT>\viewer\build.ps1"

# インタラクティブ確認（1-3: Idle/Walk/Attack, C: 1/10/100/1000体, G: Skin切替, M: モデル切替）
<REPO_ROOT>\viewer\build\quarter_viewer.exe --root <REPO_ROOT>

# 新規エクスポートした任意 GLB の実機確認
<REPO_ROOT>\viewer\build\quarter_viewer.exe --root <REPO_ROOT> --model <path\to\asset.glb>
```

---

## 4. 新規アセット量産レシピ（1 体追加するときの最短手順）

### A. 静的プロップ（宝箱・家具・建物・木など）
1. 6 面の平行投影ドット絵（64×64px 推奨・背景透過 PNG、`front/back/left/right/top/bottom`）を用意。
   * 生成 AI 出力を使う場合は、必ず **BEN3 背景抜き → `pixel-Asset-converter` コア（`region` + `pre_aligned` + 共通パレット）** を通してピクセルパーフェクト化する（参照: [scripts/run_ben3.py](scripts/run_ben3.py), [scripts/run_pac_core.py](scripts/run_pac_core.py)）。
2. Froxel で `.vox` 再構成（参照: [scripts/run_phase1.py](scripts/run_phase1.py) / [scripts/run_phase2_reconstruct.py](scripts/run_phase2_reconstruct.py)）。
3. **ColorAtlas 付き最適化 GLB 出力**:
   ```powershell
   <REPO_ROOT>\external\froxel-bin\v0.4.0\froxel-0.4.0-windows-x64\froxel.exe run export_mesh `
     --input <prop.vox> --path <prop_opt.glb> --merge true --color-atlas true
   ```
   * Unlit 太陽光ベイクまで焼き込みたい場合は `--bake true` を追加。

### B. アニメーション付き人型キャラクター
1. 6 面の平行投影 64×64px ドット絵（A-Pose、武器は別分離、左右対称基準）を作成（参照: Method E2 [scripts/run_phase2_generate.py](scripts/run_phase2_generate.py) + [workflows/phase2_e2_controlnet_anchored.json](workflows/phase2_e2_controlnet_anchored.json)）。
2. 18 パーツ ID 分離で `.vox` 化（参照: [scripts/run_phase3_parts_layers.py](scripts/run_phase3_parts_layers.py)）。
3. 必要に応じて暗色線画スペックル除去・左右色対称化（参照: [scripts/phase4_optimizer.py](scripts/phase4_optimizer.py)）。
4. 共通 19 ボーン骨格＋3 アニメクリップを自動適用（参照: [scripts/run_phase5_rig_anim.py](scripts/run_phase5_rig_anim.py) — 2 体目の別キャラでもコード変更ゼロで流用実証済み）。
5. **ゲーム向け最適化 GLB 出力（1 Draw Call）**:
   ```powershell
   # 標準（16k tris, 223 B パレット）
   froxel.exe run export_mesh --input <char_rigged.vox> --path <char_greedy_single.glb> --merge true --split-objects false

   # 頂点 AO 陰影付き（19.6k tris, 立体感重視）
   froxel.exe run export_mesh --input <char_rigged.vox> --path <char_greedy_ao.glb> --merge true --ao-strength 0.55 --ao-radius 3 --split-objects false
   ```
6. **Khronos 公式 glTF 2.0 検証（出荷前必須ゲート）**:
   * [scripts/run_phase6_mesh_opt.py](scripts/run_phase6_mesh_opt.py) の `inspect_glb_deep()` / `external/gltf-validator` で **`khronos_errors == 0` かつ `cross_bone_merged_triangles == 0`** を確認。

---

## 5. 過去に踏んで解決済みの罠一覧（Gotchas — 必読）

以下の 9 項目はすべて本検証で実際に発生・解決済みです。再実装時に同じ罠を踏まないでください。

| # | 現象 / 罠 | 原因 | 正解の対処 |
|---|---|---|---|
| 1 | **Froxel が `colorAtlas` でエラー終了する** | Froxel `v0.4.0` はスケルトン・`splitObjects`・`vertexColors` と `colorAtlas` の併用を明示拒否する | **リグ付きキャラ=`--merge true --split-objects false`**、**静的プロップのみ=`--color-atlas true`** と使い分ける |
| 2 | **PowerShell で書いた JSON を Froxel が拒否する** | Windows PowerShell 5.1 の `Set-Content -Encoding UTF8` は BOM 付き UTF-8 を書き、`serde_json` が失敗する | JSON 生成は Python (`encoding="utf-8"`) または BOM なし書込を使う |
| 3 | **別 venv 呼び出しで `AssertionError: SRE module mismatch`** | `.venv` から `pixel-Asset-converter` や ComfyUI `python_embeded` を子プロセス起動すると `PYTHONHOME`/`PYTHONPATH` が継承される | 子プロセス環境から `PYTHONHOME`, `PYTHONPATH`, `VIRTUAL_ENV` を必ず削除して起動する |
| 4 | **`froxel optimize_to_views` 等でサブプロセスがハングする** | Windows で `stdout=PIPE` に対し `proc.poll()` ループすると 4KB バッファ満杯でデッドロックする | `stdout`/`stderr` は `tempfile.TemporaryFile` へリダイレクトして `proc.wait()` する |
| 5 | **膝が逆（前）に曲がる・肘が後ろに曲がる** | ボクセル空間で吊り下げ手足は `-Z` 方向のため、X 軸回転の符号が直感と逆になる | **膝曲げ=`+X`、肘曲げ=`-X`、腕振り上げ=`-X`**（`common_animations_humanoid.json` 準拠） |
| 6 | **Froxel `pixelate_views` を使うと 3D パーツの縮尺が壊れる** | 視点ごとの不透明領域をタイトクロップしてからリサイズするため、側面・正面で身長や頭身がズレる | 前処理ダウンサンプルは必ず **`pixel-Asset-converter` の `region` + `pre_aligned`** を使う |
| 7 | **`compare_silhouette` が暗い鎧を背景扱いして IoU が激減する** | `preview` デフォルト背景 `#1c1d21` と暗色パーツを `background: auto` が誤分離する | 参照画像生成も比較も **`--background #ff00ff --antialias false --tolerance 10`** で統一する |
| 8 | **C++ でパレット色が滲む／黒枠が出る** | 既定の Bilinear フィルタで 256×1 パレットの隣色を補間する／Windows 150% DPI 環境で `TakeScreenshot` に黒余白が出る | 全テクスチャに `TEXTURE_FILTER_POINT` + `TEXTURE_WRAP_CLAMP`。撮影は `RenderTexture2D` 経由で `ExportImage` する |
| 9 | **C++ ビューワーで剣が直立してしまう** | `Weapon_Attach` の `48°` 傾きは glTF ジョイント回転にあり、未スキニング描画では無視される | 静止表示でも `UpdateModelAnimationBones(model, anims[0], 0)` 等でスキニング行列を有効化する |

---

## 6. ライセンス & 環境隔離ガードレール

詳細は [docs/license-review.md](docs/license-review.md) を参照。

* **商用ゲームへの組み込み・再配布が安全なもの**:
  * **Froxel `v0.4.0`** (MIT)、**`pixel-Asset-converter`** (MIT)、**raylib `5.5`** (zlib)、**Khronos `gltf-validator`** (Apache-2.0)、**Depth Anything V2 Small** (Apache-2.0、ただし `external/hf_cache/` 限定)。
  * **出力アセット（`.vox` / `.glb`）**: Froxel バイナリおよび ComfyUI (GPL-3.0) を別プロセスツールとして利用する限り、出力 GLB へのコピーレフト伝播なし。
* **絶対に商用パイプラインへ混ぜてはいけないもの**:
  * **Voxify3D**（非商用限定 — コード・重み流用禁止）
  * **Pixel Ortho**（LICENSE なし — コード流用禁止）
  * **Depth Anything V2 Base / Large**（CC-BY-NC-4.0 — 導入禁止、Small のみ可）
  * **RD Flow 64 重み**（重み自体の商用組み込み禁止。生成画像は規約上可だが商用量産では要確認）
  * **BEN3 重み**（DINOv3 License — ローカル前処理専用とし、ゲーム本体へ同梱しないこと）
* **環境隔離ルール**:
  * 既存の `<COMFYUI_ROOT>` および `<PAC_ROOT>` のモデル・設定・コードは**読み取り専用**とし、絶対に改変しない。

---

## 7. 主要ファイル索引（必要なときだけ深掘り参照）

| 知りたい内容 | 参照ファイル |
|---|---|
| **v2 ちびドット絵品質向上（32px＋Cel＋3Dインク輪郭）** | [docs/phase8-report.md](docs/phase8-report.md), [viewer/shaders/outline_post.fs](viewer/shaders/outline_post.fs), [scripts/phase8_build_chibi_v2.py](scripts/phase8_build_chibi_v2.py) |
| 共通骨格・モーション定義（コピペ元） | [configs/common_skeleton_humanoid.json](configs/common_skeleton_humanoid.json), [configs/common_animations_humanoid.json](configs/common_animations_humanoid.json) |
| C++ 組み込み参照実装・シェーダー | [viewer/src/main.cpp](viewer/src/main.cpp), [viewer/shaders/voxel_lit.vs](viewer/shaders/voxel_lit.vs), [viewer/shaders/voxel_instanced.vs](viewer/shaders/voxel_instanced.vs), [viewer/shaders/voxel_lit.fs](viewer/shaders/voxel_lit.fs), [viewer/shaders/outline_post.fs](viewer/shaders/outline_post.fs) |
| 検証済みサンプル GLB 一式 | `outputs/glb/phase8/chibi_v2_greedy_single.glb`, `chibi_v2_greedy_ao.glb`, `outputs/glb/phase6/char_greedy_single.glb`, `char_greedy_ao.glb`, `char_lod_32px_static.glb`, `chest_greedy_color_atlas.glb` |
| 詳細な検証レポート（Phase 0〜8） | [docs/architecture.md](docs/architecture.md), [docs/license-review.md](docs/license-review.md), [docs/phase2-report.md](docs/phase2-report.md) 〜 [docs/phase8-report.md](docs/phase8-report.md) |

---

## 8. v2 品質向上オプション（2頭身ドット絵スタイルを 3D で再現する標準構成）

Phase 8 で実証した「2D 輪郭付きドット絵の雰囲気をそのまま 3D クォータービュー化する」ための追加ルールです：

1. **解像度は 32px（2頭身）基準が最適**: 64px より三角形が **-62%（6,134 tris）** になり、見た目もドット絵の塊感に一致しつつ **100 体アニメで `105.8 FPS`（`1% low 97.9 FPS`）** へ大幅高速化。
2. **2D 外周黒縁は 3D 化前にピーリング**: 目・襟など内部アクセントだけ残して外周 1px の黒縁を除去し、C++ 描画側で **透過キャラパス＋スクリーンスペース・アウトライン（[outline_post.fs](viewer/shaders/outline_post.fs), 色 `#120A16`, 近距離 2px / 群衆 1px）** を掛ける（Inverted Hull と違いボクセルの 90° 角が割れない）。
3. **Cel シェーディング（[voxel_lit.fs](viewer/shaders/voxel_lit.fs), `celShading=1`）**: 3 段階の明暗帯＋寒色寄り影で金髪や白チュニックの彩度を濁らせない。
4. **揺れ物ボーン拡張**: 標準 19 ボーンに加えて `Ponytail`（`Head` 子）・`Cape`（`Chest` 子）を任意追加でき、歩行・攻撃時の躍動感が劇的に上がる。
5. **武器の斜め配置**: 待機ポーズで剣を斜め前方・外側に見せたい場合は、武器メッシュ自体を `Hand_R` 基準の斜め角度で配置しておくと、未キーフレームボーンのバインド初期化挙動に左右されず全エンジンで一致する。

