# Phase 0: 技術調査 (`research.md`)

調査日: 2026-12-04  
すべての機能・引数・制約は実際の公式リポジトリ（ソースコード・`docs/mcp.md`・`froxel.exe run <tool> --help`）から確認済みであり、未確認 API の推測は含まない。

---

## 1. 最優先候補: Froxel (`theromis/Froxel`)

- リポジトリ: `https://github.com/theromis/Froxel`
- 確認バージョン: Release `v0.4.0` (2026-11-26) / `main` @ `10ef3dcb93ee238e841b09c87da8618141d8d105` (2026-11-30)
- 実装言語: Rust（`eframe`/`egui` + `wgpu` + `rhai`、単一ネイティブバイナリ 27.3 MB）
- ライセンス: **MIT License**（商用利用・改変・再配布すべて可）

### 1.1 調査対象機能の実装状況（v0.4.0 実測）

| 機能 / ツール名 | 実装状況 | 主な引数・仕様（実測） | 制約・注意点 |
|---|---|---|---|
| `measure_sheet` | **実装済み** | `path`, `layout` (`[front,side,top,back]`), `background`, `gap`, `minShare`, `pitchRange`, `checkTolerance`, `parts` | 2×2 レイアウト時に自動命名と寸法整合チェック（`checks`）を実施。任意配置では無名領域のクロップ検出のみ。 |
| `pixelate_views` | **実装済み** | `views` or `path`, `size` (`[x,y,z]`, `null` 許容), `colors`, `features`, `thin`, `lines`, `outline`, `mergeLines`, `despeckle`, `fillHoles`, `png` | 内容適応型ダウンサンプリング（Oklab パレット + 特徴・細線保持）。20〜60 セルの小型モデル向け。ボクセル自体は変更しない。 |
| `carve_from_views` | **実装済み** | `views` (**2〜6 視点、深度付きなら 1 視点可**), `size`, `origin`, `cellsPerPixel`, `background`, `coverage`, `slots`/`palette`, `shell`, `smooth`, `mode` (`replace`/`empty`/`paint`/`intersect`), `depthPath`, `depthTolerance`, `downscale` | **6 軸正投影（`front`/`back`/`left`(`side`)/`right`/`top`/`bottom`）のみ対応**。斜め 45° 視点からの Visual Hull カービングは非対応。ボックス上限 4,000,000 セル、1 オブジェクト各軸上限 256 セル。 |
| `project_paint` | **実装済み** | `view` または **`yaw` + `pitch`**（斜め投影可）, `path`/`rows`, `origin`, `size`, `cellsPerPixel`, `slots`/`palette`, `depth`, `normalLimit`, `only`, `mirror` | 既存ボクセル表面のみ再着色（形状の追加・削除なし）。斜め視点からの色投影が可能。 |
| `paint_from_views` | **実装済み** | `views` or `path`, `blend` (`nearest`+`seam` / `soft`+`sharpness`), `fit` (`ink`/`crop`), `inset`, `reach`, `mirror`, `slots`/`newSlots` (+ accent guard), `only`, `objects`, `downscale` | 複数視点から法線重み付きで表面全体を一括着色（Oklab 混合・量子化）。形状は変更しない。 |
| `fit_to_views` | **実装済み** | `views` (1〜6 視点), `align` (`fit`/`height`/`width`/`{scale,offset}`), `reference`, `shape`, `recolor`, `iterations` (0..64), `maskWeight`, `depthWeight`, `colorWeight`, `smoothWeight`, `roundWeight`, `roundness`, `keep`, `slots` | Voxify3D 着想の独立 CPU 離散最適化器（ニューラルネット不要）。既存ブロックアウトをシルエット・深度・色へフィッティング。 |
| `compare_silhouette` | **実装済み** | `path` (オーバーレイ PNG 出力), `concept`, `view`/`yaw`/`pitch`/`preset`, `orthographic`, `align`, マスク編集 (`excludeColors`, `flood`, `mask`, `erase`, `keepLargest`, `fillHoles`) | `iou` / `missing` / `excess` を数値返却し、比較オーバーレイ PNG を出力。任意カメラ角度（斜め 45°・ゲーム視点含む）に対応。 |
| `optimize_to_views` | **実装済み** | `views` or `path`, `shape`, `recolor`, `colorCarve`, `iterations`, `band` (1..8), `connected`, `minFeature`, `smooth`, `sharpness`, `accents`, `depthWeight`, `semantic` (任意 CLIP) | 小型モデル（20〜60 セル推奨）向けの決定論的 CPU 形状＋色反復最適化。`colorCarve` によりエッジの視差矛盾を自動削り込み。 |
| ボクセル編集 | **実装済み** | `set_voxel`, `set_voxels` (20万セル/回), `get_voxels`, `fill_box`, `fill_ellipsoid`, `fill_rounded_box`, `fill_tube`, `carve`, `smooth`, `deform`, `blend_shapes`, `split_object`, `split_parts` 等 50 種以上 | すべて単一アンドゥ単位。`batch` で複数編集を一括適用可能。各軸最大 256 セル、座標範囲 `[-1024, 1024)`。 |
| 深度マップの利用 | **実装済み** | `carve_from_views` / `fit_to_views` / `optimize_to_views` の各 view に `depth`（グレースケール、白=手前・黒=奥）を指定可能 | `calibrate: "hull"` による自動線形キャリブレーション、`gamma: "auto"`（Depth Anything V2 等の非線形逆深度向け）、`regions: true`（部位別正規化補正）、`detail`（2 マップ合成）、`back: true`（背面補完）を搭載。 |
| CLI 操作 | **実装済み** | `froxel run <tool> [--input in.vox] [--out out.vox] [--args a.json] [--json '{...}'] [--flag val]` | ウィンドウ不要・ヘッドレス実行。MCP と同一スキーマで厳格バリデーション。JSON で結果を標準出力に返す。 |
| MCP 操作 | **実装済み** | `froxel mcp`（ヘッドレス STDIO JSON-RPC 2.0）および `froxel mcp --connect 127.0.0.1:7979 [--launch]`（GUI 連動） | プロトコル `2025-06-18`（他 3 リビジョン互換）。`froxel://guide` リソース提供。Windows では `reload` のみ非対応。 |
| ボーン・アニメーション | **実装済み** | `add_bone`, `set_bone`, `place_joints`, `bind_object` (**Rigid Binding: 1 ボーン重み 1.0**), `split_parts`, `set_pose`, `add_clip`, `set_clip_keys`, `list_clips` | `.vox` 内 `MVRG` / `MVAN` チャンクに保存し、`export_mesh` で glTF 2.0 `skins` + `animations` としてそのまま出力可能。Phase 5 要件と完全一致。 |
| GLB エクスポート | **実装済み** | `export_mesh`: `merge` (Greedy Meshing), `colorAtlas`, `vertexColors`, `splitObjects`, `aoStrength`/`aoRadius`/`aoTarget`, `bake`, `bevel`, `gameView` | 露出面のみ出力（Internal Face Culling 標準）、`merge: true` で同一パレット共面 Greedy Meshing + T-junction 分割（ボーン境界を跨がない `split_per_bone` 実装済み）。座標は glTF Y-up `(x, z, -y)` に自動変換。 |
| レンダリング | **実装済み** | `model_view`（無照明フラット正投影 PNG）, `preview`（高速 CPU ラスタライズ PNG、`.glb` 直接描画も可）, `render`（CPU/GPU wgpu パストレーサー） | Phase 1 の多視点・斜め 45°・ゲーム視点レンダリング、および GLB 読み込み描画確認にそのまま使用可能。 |

### 1.2 導入における注意点（Phase 1 で検証すべき技術ポイント）
1. **単一視点（正面のみ）での `carve_from_views`**: `carve_from_views` は仕様上「深度なしでは 2〜6 視点、深度付きで 1 視点」を要求する。正面シルエット単体（構成 A）は深度なしでは拒否されるため、構成 A では代替挙動（単視点の厚み押し出し vs 正面 + 深度）の境界を明確に実測・記録する。
2. **斜め 45° 視点からの形状復元（構成 F）**: `carve_from_views` / `fit_to_views` / `optimize_to_views` は 6 軸正投影専用であり、斜め視点の直接カービングには非対応（`project_paint` と `compare_silhouette` のみ任意 `yaw`/`pitch` に対応）。
3. **色量子化とパレット**: `carve_from_views` はデフォルトパレット（1..255）に最も近いスロットへ RGB を量子化するため、入力画像の厳密色を維持するには事前に `set_palette` でパレット登録するか、`paint_from_views` (`newSlots`) / `optimize_to_views` を併用する必要がある。

---

## 2. 比較対象 OSS・ツール調査

| プロジェクト | 実装・状態 | ライセンス | 主な機能と制約 | 本プロジェクトでの位置づけ |
|---|---|---|---|---|
| **Pixel Ortho** (`IvRogoz/pixel-ortho`, commit `1ba6a11c`) | TypeScript / Bun / Electrobun / Three.js。リリースなし（プロトタイプ） | **未記載（All Rights Reserved 相当）** | 正投影 6 面シルエット交差（Visual Hull）＋ GLB 出力の GUI プロトタイプ。CLI / MCP / 深度 / リギング / 最適化なし。 | **採用不可**（ライセンス未設定かつ機能面で Froxel の完全下位互換）。座標系設計のみ参考。 |
| **sprite2model** (`Coldensjo/sprite2model`, `v0.1.0` / commit `b8bb34c8`) | Go (+ WASM ブラウザ動作)。Windows バイナリあり | **MIT License** | 単一斜視スプライト（oblique / isometric）・4 方向シート・武器アイコンからヒューリスティック（Box/Round/Wall/Item）で GLB 生成。 | **補助比較対象**。単一アイコン武器（剣など）の形状推定アイデアは有用だが、汎用 6 視点復元・深度・リギング・MCP 最適化の基盤としては Froxel が大幅に優位。 |
| **PixZels** (`pixel-salvaje.itch.io/pixzels`) | 商用 / クローズドソースのデスクトップアプリ & Blender アドオン | **プロプライエタリ（商用有料）** | 1〜3 正投影画像から 3D ピクセルモデルを作成し、スプライトや OBJ を出力。 | **不採用**（ローカル自動化パイプライン・CLI/MCP 連携不可、ソース非公開）。 |

---

## 3. 先行研究調査

### 3.1 TU Delft 論文: *How Can We Convert 2D Pixel Art into a 3D Voxel Representation*
- URL: `https://repository.tudelft.nl/record/uuid:c617a480-53fe-4e27-bfda-008cc718cee1`
- 知見: 2D ピクセルアートから 3D ボクセルへの変換手法（単視点押し出し、深度推定併用、多視点シルエット交差 / Visual Hull、色投影）の課題整理。単なるシルエット交差では凹部（椅子の座面下・脚間など）や曲面の斜め角（球体の 45° 稜線）が残存する幾何学的限界があり、深度情報や事後最適化が不可欠であることが整理されている。

### 3.2 Voxify3D (*Voxify3D: Pixel Art Meets Volumetric Rendering*, CVPR 2026)
- 論文: `https://arxiv.org/abs/2512.07834` (CC BY 4.0)
- 公式実装: `https://github.com/yichuanH/Voxify3D_official` (`7467aa57`, 2026-05-21)
- ライセンス: **非商用科学研究・教育目的限定（商用利用一切禁止）**。さらに内包する事前学習済み PixelArt モデルも別途非商用限定。
- **取り扱い方針**: **コード・モデル重みは一切流用・導入しない**。研究上の知見（正投影ボリューム最適化、パレット制約、深度・パッチ類似度による形状/色整合）のみ参考とする。なお、Froxel の `fit_to_views` および `optimize_to_views` は Voxify3D の着想を**MIT ライセンスの純粋 CPU 離散ソルバーとして独立再実装**しており、商用利用上のリスクなく同等思想をローカル CPU で活用できる。

---

## 4. 技術選定結論

**Froxel `v0.4.0`（Windows ネイティブ公式バイナリ + MIT ライセンス）をメインのボクセル復元・最適化・リギング・GLB 出力エンジンとして採用する。**

選定理由:
1. Phase 0〜6 で要求される主要機能（多視点 Visual Hull、深度カービング、色投影、離散最適化、シルエット比較、パーツ分割、Rigid Binding ボーン・アニメーション、Greedy Meshing GLB 出力、CLI/MCP 自動化）が **v0.4.0 単体バイナリに既に実装済み**。
2. MIT ライセンスであり、商用ゲームアセット制作パイプラインへの組み込みに法的障壁がない。
3. RTX 3070 (8GB VRAM) の GPU リソースを ComfyUI 画像生成・BEN3 透過・Depth Anything V2 に専念させつつ、ボクセル復元・最適化・GLB 生成を高速な Rust 製 CPU 処理で完結できる。
4. 既存ローカル資産（`ComfyUI` + `ComfyUI-BEN3` + `pixel-Asset-converter`）と明確に責務分離でき、独自の大規模エディタや独自 3D 生成 AI を作る必要がない。
