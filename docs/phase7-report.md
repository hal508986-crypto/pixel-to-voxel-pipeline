# Phase 7: C++ クォータービュー ビューワー実装・マルチインスタンス FPS ベンチマークレポート (`phase7-report.md`)

実行日: 2026-12-04  
実行環境: Windows 11 Home / Intel Core i7-10700 (8C/16T) / 32 GB RAM / **NVIDIA GeForce RTX 3070 8GB** (Driver `610.88`)  
ビルド環境: MSVC `cl.exe 19.44.35225` (x64, C++17, `/O2`) + **raylib `5.5`** (`zlib License`, SHA-256 `8D046084D12353183E701EF4C9D276C21FCD3243C2A368091FABFB2769B8507C`) / OpenGL 3.3

---

## 1. 実装した最小 C++ ビューワー (`viewer/`)

将来の C++ クォータービューゲームへの実組み込みを実証するため、最小構成の C++17 ビューワー [quarter_viewer.exe](../viewer/build/quarter_viewer.exe) を構築した。

* **ソースコード・ビルド一式**:
  * [viewer/src/main.cpp](../viewer/src/main.cpp) / [viewer/src/sysinfo.h](../viewer/src/sysinfo.h) / [viewer/src/sysinfo.cpp](../viewer/src/sysinfo.cpp)
  * カスタム GLSL 330 シェーダー（GPU スキニング + インスタンシング + クォータービュー向け指向性/半球ライティング + `COLOR_0` 頂点 AO 乗算）:
    [voxel_lit.vs](../viewer/shaders/voxel_lit.vs) / [voxel_instanced.vs](../viewer/shaders/voxel_instanced.vs) / [voxel_lit.fs](../viewer/shaders/voxel_lit.fs)
  * ビルドスクリプト: [viewer/build.ps1](../viewer/build.ps1) / [viewer/CMakeLists.txt](../viewer/CMakeLists.txt)
* **実装済み機能**:
  * **glTF 2.0 (`.glb`) ネイティブ読込＋パレット厳密保持**: `LoadModel` / `LoadModelAnimations` ＋ 全テクスチャに `TEXTURE_FILTER_POINT` / `TEXTURE_WRAP_CLAMP` を適用し、ピクセル色滲みを完全防止。
  * **平行投影クォータービューカメラ**: `CAMERA_ORTHOGRAPHIC`（方位角 `45°`・仰角 `35.264°`）、マウスホイールズーム・`Q`/`E` 軌道回転。
  * **モデル回転・アニメーション再生**: `A`/`D` 回転、`R` 自動回転、`1`/`2`/`3`（`Idle`/`Walk`/`Attack`）切替、`Space` 再生/停止、`G`（Static / CPU Skin / GPU Skin / GPU Instanced 4-Phase）切替、`C`（1 / 10 / 100 / 1,000 体）切替、`M` アセット切替、`L` ライティング切替。
  * **自動撮影＆ベンチマークモード (`--auto-phase7`)**: `RenderTexture2D (1280×720)` による DPI 独立キャプチャと、毎フレーム `glFinish()` 同期による実 CPU+GPU レイテンシ計測。

---

## 2. C++ ネイティブ glTF 描画・スキニング目視検証

`01_quarterview_showcase.png` 〜 `08_crowd_1000_lod32.png`（[phase7_cpp_viewer_sheet.png](../outputs/renders/phase7_cpp_viewer_sheet.png)）を目視確認した結果：

1. **色・テクスチャ・AO の完全再現**: `char_greedy_single.glb`（223 B パレット）、`char_greedy_ao.glb`（頂点 AO による首・スカート・髪の立体陰影）、`chest_greedy_color_atlas.glb`（208 三角形＋ColorAtlas）のいずれも色滲み・法線破綻なし。
2. **GPU スキニング & `Weapon_Attach` 剣保持の実証**: `UpdateModelAnimationBones()`＋`boneMatrices[64]` シェーダーにより、Phase 5 で設定した `Weapon_Attach`（`48°` 傾き）が C++ 上でそのまま適用され、**`Idle`・`Walk`・`Attack` の全クリップで右手（`Hand_R`）が剣をしっかり握って振る動作**が破綻なく再生された。
3. **共通骨格の異キャラ流用を C++ 側でも実証**: `phase5_emerald_ranger_rigged.glb`（別キャラ・エメラルドレンジャー）も同一コード・同一シェーダーで即座に読込・スキニング描画・剣保持に成功。

---

## 3. マルチインスタンス FPS ベンチマーク実測結果

計測条件: **解像度 `1280×720`** / **MSAA 4x** / **VSync OFF (`SetTargetFPS(0)`)** / **平行投影クォータービュー** / **毎フレーム `glFinish()` 同期**（ウォームアップ 30 フレーム後、最低 180 フレームまたは 1.8 秒以上計測）。詳細 JSON: [phase7_cpp_benchmark.json](../reports/phase7_cpp_benchmark.json)

| シナリオ | アセット | 体数 | 描画方式 | DrawCall | 三角形数 / Frame | 平均 FPS | 1% Low FPS | 平均 ms | p95 ms | Process RAM (WS / Priv) |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---|
| `char1_static_1` | `char_greedy_single` | 1 | Static (Anim OFF) | 1 | 16,084 | **403.0** | 305.0 | 2.48 | 2.73 | 161.9 / 65.6 MB |
| `char1_cpu_skin_1` | `char_greedy_single` | 1 | CPU Skin (Walk) | 1 | 16,084 | **347.6** | 275.6 | 2.88 | 3.06 | 162.0 / 65.6 MB |
| **`char1_gpu_skin_1`** | `char_greedy_single` | **1** | **GPU Skin (Walk)** | **1** | **16,084** | **384.9** | **302.3** | **2.60** | **2.74** | 162.0 / 65.6 MB |
| `char1_static_10` | `char_greedy_single` | 10 | Static (Anim OFF) | 10 | 160,840 | **241.0** | 190.2 | 4.15 | 4.32 | 162.0 / 65.6 MB |
| `char1_cpu_skin_10` | `char_greedy_single` | 10 | CPU Skin (Walk) | 10 | 160,840 | **156.5** | 115.1 | 6.39 | 6.64 | 161.9 / 65.5 MB |
| **`char1_gpu_skin_10`** | `char_greedy_single` | **10** | **GPU Skin (Walk)** | **10** | **160,840** | **241.2** | **210.5** | **4.15** | **4.31** | 162.1 / 65.7 MB |
| `char1_instanced_anim4_10` | `char_greedy_single` | 10 | GPU Instanced (4位相) | 4 | 160,840 | **208.9** | 194.6 | 4.79 | 5.00 | 162.4 / 65.9 MB |
| `char1_static_100` | `char_greedy_single` | 100 | Static (Anim OFF) | 100 | 1,608,400 | **74.8** | 61.6 | 13.37 | 15.60 | 162.8 / 66.3 MB |
| `char1_cpu_skin_100` | `char_greedy_single` | 100 | CPU Skin (Walk) | 100 | 1,608,400 | **26.2** | 23.1 | 38.21 | 41.23 | 254.2 / 157.7 MB |
| **`char1_gpu_skin_100`** | `char_greedy_single` | **100** | **GPU Skin (100個体別位相)** | **100** | **1,608,400** | **69.7** | **65.9** | **14.36** | **14.70** | 254.2 / 157.8 MB |
| **`char1_instanced_anim4_100`** | `char_greedy_single` | **100** | **GPU Instanced (4位相)** | **4** | **1,608,400** | **80.9** | **54.4** | **12.37** | **12.88** | 254.1 / 157.7 MB |
| **`char1_ao_instanced_anim4_100`** | `char_greedy_ao` | **100** | **GPU Instanced (4位相+AO)** | **4** | **1,964,400** | **84.8** | **81.4** | **11.79** | **12.03** | 254.0 / 157.6 MB |
| `char1_gpu_skin_1000` | `char_greedy_single` | 1,000 | GPU Skin (64px 全詳細) | 1,000 | 16,084,000 | **15.5** | 15.1 | 64.62 | 65.51 | 162.3 / 65.8 MB |
| `char1_instanced_anim4_1000` | `char_greedy_single` | 1,000 | GPU Instanced (4位相) | 4 | 16,084,000 | **9.5** | 9.4 | 105.61 | 106.64 | 162.5 / 65.9 MB |
| `char1_instanced_static_1000` | `char_greedy_single` | 1,000 | GPU Instanced (Static) | 1 | 16,084,000 | **9.5** | 9.3 | 105.47 | 107.11 | 156.8 / 60.1 MB |
| **`char1_lod32_instanced_1000`** | **`char_lod_32px_static`** | **1,000** | **GPU Instanced (32px LOD)** | **1** | **3,182,000** | **51.1** | **49.5** | **19.56** | **19.93** | 157.0 / 60.4 MB |
| `chest_instanced_100` | `chest_greedy_color_atlas` | 100 | GPU Instanced (Static) | 1 | 20,800 | **489.9** | 384.3 | 2.04 | 2.22 | 157.5 / 60.9 MB |
| **`chest_instanced_1000`** | **`chest_greedy_color_atlas`** | **1,000** | **GPU Instanced (Static)** | **1** | **208,000** | **277.9** | **259.4** | **3.60** | **3.72** | 157.5 / 60.9 MB |

* GPU VRAM 使用量（`nvidia-smi` 確認）: 起動前後ともにシステム全体 `1,104 MiB / 8,192 MiB`（増加量数 MB レベルで極めて軽量）。

---

## 4. 実測から得た C++ ゲーム設計上の重要知見

1. **1〜100 体クラスの SRPG / アクション RPG なら 64px フル詳細アニメキャラが余裕で 60 FPS 超え**:
   * **10 体アニメあり（個体別位相）**: **`241.2 FPS` (`4.15 ms`)**
   * **100 体アニメあり（個体別位相 GPU Skin）**: **`69.7 FPS` (`1% low 65.9 FPS`, `14.36 ms`)**
   * **100 体アニメあり（4 位相 GPU Instanced）**: **`80.9〜84.8 FPS` (`11.8〜12.4 ms`)**
   * 一方で **CPU Skin (`UpdateModelAnimation`) は 100 体で `26.2 FPS` (`38.2 ms`) に失速**するため、実ゲームでは **GPU スキニング（`boneMatrices` シェーダー）が必須**であることが定量実証された。
2. **1,000 体規模の群衆では「32px LOD ＋ 永続 VBO/SSBO インスタンシング」が鍵**:
   * 64px フル詳細 × 1,000 体（画面内 **1,608 万三角形**）は MSAA 4x 込みで `15.5 FPS`（GPU 頂点・微細ピクセル三角形オーバードロー律速）。
   * 遠景を **32px LOD (`char_lod_32px_static`, 3,182 tris)** に落とすだけで **`51.1 FPS` (`1% low 49.5 FPS`, 3.3 倍高速化)** に到達。
   * なお raylib 5.5 の組み込み `DrawMeshInstanced` は毎フレーム一時インスタンス VBO を生成・破棄する仕様のため、本番エンジンで **永続 VBO / SSBO ＋ フラスタムカリング** を導入すれば 1,000 体でも 60 FPS 超が十分射程圏内。
3. **静的プロップ（`greedy_color_atlas`）は圧倒的余裕**:
   * 宝箱 208 三角形は **1,000 個同時描画でも `277.9 FPS` (`3.60 ms`, 1 Draw Call)**。マップ上の建物・樹木・小物を数百〜数千個配置しても描画負荷はほぼ無視できる。

---

## 5. 起動方法（手元でのインタラクティブ確認）

```powershell
# ビルド済みビューワーをインタラクティブ起動（1/2/3: アニメ切替, C: 1/10/100/1000体, G: スキニング切替, M: アセット切替, A/D: 回転, ホイール: ズーム）
<REPO_ROOT>\viewer\build\quarter_viewer.exe --root <REPO_ROOT>

# 任意の GLB を直接開く場合
<REPO_ROOT>\viewer\build\quarter_viewer.exe --root <REPO_ROOT> --model <REPO_ROOT>\outputs\glb\phase6\char_greedy_ao.glb
```

---

## 6. 全フェーズ（Phase 0〜7）エンドツーエンド総括

| Phase | 検証テーマ | 達成した核心成果 |
|---|---|---|
| **Phase 0** | 環境・OSS・ライセンス調査 | Froxel `v0.4.0` (MIT) 採用、商用可否マトリクス確定、隔離環境構築 |
| **Phase 1** | 最小 PoC・96 条件ベンチマーク | 6 アセット × 4 解像度 × 7 視点構成で 96/96 GLB 正常出力＋MCP 疎通 |
| **Phase 2** | ComfyUI + BEN3 + `pixel-Asset-converter` 統合 | **Method E2**（3D ベース Canny ControlNet + BEN3 + PAC コア）で 6 面 IoU `0.9395`・3D IoU `0.7773` を確立 |
| **Phase 3** | 深度・18 パーツ分割・6 層分離 | パーツ ID 分離再構成で `body_3d_iou = 1.0`、腕とスカートの干渉解消、18 関節 3D 三角測量誤差 `0.65` ボクセル |
| **Phase 4** | AI エージェント MCP 反復最適化 | **Gemini 4 Hydrogen** VLM 査読＋自動ロールバックで視覚スコア `6.8 → 8.9/10`、スペックル `-77.5%`、左右色対称性 `1.0` |
| **Phase 5** | 共通 19 ボーン骨格・アニメ流用 | 共通骨格＋`Weapon_Attach` 剣保持修正、`Idle`/`Walk`/`Attack` を異キャラ 2 体へコード変更ゼロで流用実証 |
| **Phase 6** | ゲーム向けメッシュ最適化・glTF 検証 | 全 15 GLB が **Khronos 公式 `gltf-validator` 0 err / 0 warn**、ボーン跨ぎ面 `0` 件、キャラ `-90.9%`（1 DC）・宝箱 `-99.97%`（208 tris） |
| **Phase 7** | C++ クォータービュー実機統合＆FPS 計測 | **C++17 + raylib 5.5** でネイティブ GPU スキニング＋剣保持アニメ実動作、**100 体アニメ `80.9〜84.8 FPS`・静的プロップ 1,000 個 `277.9 FPS`** を実測 |
