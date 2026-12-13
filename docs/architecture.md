# Phase 0: システム構成と座標系・入出力仕様 (`architecture.md`)

作成日: 2026-12-04

## 1. 全体パイプライン構成（Phase 0〜7 見取り図）

```
[Phase 2: 入力生成・前処理 (GPU + Python)]
  ComfyUI (既存 API 127.0.0.1:8188 / 新規検証用ワークフロー)
    ├─ 多視点画像生成
    ├─ ComfyUI-BEN3 (ben3_fp16.safetensors) による背景透過
    └─ pixel-Asset-converter (pixel-tile) によるグリッド正規化・減色・パレット統一
          ↓
[Phase 1 / 3: ボクセル復元 (CPU / Froxel v0.4.0)]
  froxel run carve_from_views (+ 深度マップ depth)
    └─ froxel run paint_from_views / project_paint / optimize_to_views / fit_to_views
          ↓
[Phase 4: 反復評価・最適化ループ (CPU + VLM / Froxel MCP or CLI)]
  compare_silhouette + 数値評価 (Voxel IoU / 色誤差) + 斜め45°/クオータービュー検品
          ↓
[Phase 5 / 6: パーツ分割・リギング・メッシュ最適化 (Froxel)]
  split_parts -> add_bone / place_joints / bind_object (Rigid Binding) -> add_clip
  export_mesh (--merge true / --color-atlas / --split-objects) -> glTF 2.0 (.glb)
          ↓
[Phase 7: C++ クオータービュービューワー検証]
  raylib 等の軽量 C++ ライブラリで GLB 読み込み・正投影クオータービュー描画・大量配置 FPS 計測
```

Phase 1 では **画像生成 AI の不整合とボクセル復元アルゴリズム自体の性能を完全に切り分ける** ため、プログラムで生成した既知の正解ボクセルモデル（Ground Truth `.vox` / 3D 配列）から厳密な正投影画像と正解深度マップを生成し、Froxel で復元・GLB 出力・定量評価を行う。

---

## 2. 座標系・カメラ方向・単位系の厳密定義

Froxel `v0.4.0` のソースコード（`src/tools/silhouette.rs` および `src/export/mod.rs`）を正として、以下の規約を本プロジェクト全体で統一する。

### 2.1 ボクセル空間（Froxel 内部座標系 / MagicaVoxel 互換）
- **右手系 Z-up**:
  - `+X`: 正面から見た右方向（モデルの左側）
  - `+Y`: 奥行き方向（モデルの背面側）。**モデルは `-Y` 方向を向く**
  - `+Z`: 上方向（高さ）。接地位置は `z = 0`（底面が `z = 0` 層）
- ボクセル座標 `(x, y, z)` は整数グリッド `0 <= x < Sx`, `0 <= y < Sy`, `0 <= z < Sz`（各セルは `[x, x+1] × [y, y+1] × [z, z+1]`、セル中心は `(x+0.5, y+0.5, z+0.5)`）。
- 1 ボクセル = 1 セル（単位長 `1.0`）。ゲーム側のワールドメートル換算は C++ ローダー側またはエクスポート後スケールで一括管理する（基準 64 セル高モデルを 1.6m とみなす場合 `0.025 m/voxel`）。

### 2.2 6 方向正投影カメラ規約（`src/tools/silhouette.rs` 準拠）

| 視点名 (`view`) | カメラ位置（視線方向） | 画像右方向 (`+col`) | 画像下方向 (`+row`) | 投影・深度方向（カメラ側が `step=0`） | 左右反転の注意 |
|---|---|---|---|---|---|
| `front` | `-Y` から `+Y` 向き | `+X` (`col = x`) | `-Z` (`row = Sz - 1 - z`) | `Y` 軸 (`step = y`) | 正面から見たそのまま |
| `back` | `+Y` から `-Y` 向き | `-X` (`col = Sx - 1 - x`) | `-Z` (`row = Sz - 1 - z`) | `Y` 軸 (`step = Sy - 1 - y`) | `front` と水平反転対応 |
| `left` (`side`) | `+X` から `-X` 向き | `+Y` (`col = y`) | `-Z` (`row = Sz - 1 - z`) | `X` 軸 (`step = Sx - 1 - x`) | モデルの正面（`-Y`）が**画像左端** |
| `right` | `-X` から `+X` 向き | `-Y` (`col = Sy - 1 - y`) | `-Z` (`row = Sz - 1 - z`) | `X` 軸 (`step = x`) | モデルの正面（`-Y`）が**画像右端** |
| `top` | `+Z` から `-Z` 向き | `+X` (`col = x`) | `-Y` (`row = Sy - 1 - y`) | `Z` 軸 (`step = Sz - 1 - z`) | モデルの正面（`-Y`）が**画像下端**、背面（`+Y`）が上端 |
| `bottom` | `-Z` から `+Z` 向き | `-X` (`col = Sx - 1 - x`) | `-Y` (`row = Sy - 1 - y`) | `Z` 軸 (`step = z`) | モデルの正面（`-Y`）が**画像下端**、`X` は反転 |

### 2.3 深度マップ規約（構成 G）
- 8-bit グレースケール PNG（RGB 同値、背景は透過またはカラーマスク側で非インク）。
- **白 (`255`) = 手前（カメラに近い `step = 0`）、黒 (`0`) = 奥（カメラから遠い `step = Nd`）**。
- 正解深度の生成式: 視点から最初にヒットしたボクセルの距離 `step ∈ [0, Nd-1]` に対し、`luma = round(255 * (1.0 - step / Nd))`。
- Froxel の `carve_from_views` では `depth` のサーフェス深度 `s = near + (far - near) * (1 - n)` に対し、セル中心 `step + 0.5 >= s` が保持されるため、`near = 0, far = Nd`（または `calibrate: "hull"` 自動較正）でボクセル前面と整合する。

### 2.4 glTF 2.0 (`.glb`) 出力座標系（`src/export/mod.rs` 準拠）
- Froxel の `export_mesh` は右手系 Y-up の glTF 標準座標へ自動変換する:
  `(x_gltf, y_gltf, z_gltf) = (x_vox, z_vox, -y_vox)`
- したがって、ボクセル空間で `-Y` を向いていたモデルの正面は、glTF 空間では **`+Z` 向き**、上方向は **`+Y` 向き**、接地面は `y_gltf = 0` となる（glTF 2.0 仕様の標準正面 `+Z`・上 `+Y` に完全準拠）。
- 出力モード:
  - 露出面カリング（Internal Face Culling）は常時有効。
  - `--merge true`: 同一パレットスロットの共面を Greedy Meshing で統合し、T-junction を自動分割。ボーン間は統合しない（`split_per_bone`）。
  - デフォルトマテリアルは 256×1 パレットテクスチャ + `TEXCOORD_0`（Nearest サンプリング向け）。`--vertex-colors true` で `COLOR_0`、`--color-atlas true` でパレット跨ぎ統合＋アトラス出力も選択可能。

---

## 3. ディレクトリ構成と実験追跡ルール

> **注記**: 下図は Phase 0 時点の初期構成です。現行の全体マップ（`research/`・`docs/research/`・`tools/` や `.gitignore` 例外を含む配置ルール）は [AGENTS.md](../AGENTS.md) §2 および [README.md](../README.md) を参照してください。

```
<REPO_ROOT>\
├── docs/               # Phase 0 設計・調査・ライセンス・Phase 1 実験レポート
├── external/
│   ├── Froxel/         # 公式ソースリポジトリ (参照専用・未改変)
│   └── froxel-bin/     # 検証済み Windows バイナリ (v0.4.0)
├── scripts/            # 正解モデル生成・正投影レンダリング・Froxel 実行・評価スクリプト
├── configs/            # 実験設定 JSON (解像度・視点構成・固定シード)
├── assets/
│   ├── ground_truth/   # 正解ボクセルモデル (.vox / .npz) と生成した正投影画像・深度マップ
│   ├── generated/      # Phase 2 以降の生成画像
│   └── references/     # 参照資料
├── experiments/        # 各試行の引数 JSON・中間ログ
├── outputs/
│   ├── vox/            # Froxel 復元ボクセル (.vox)
│   ├── glb/            # エクスポート済み GLB (.glb)
│   └── renders/        # 正面・側面・背面・上面・斜め45°レンダリング PNG
├── reports/            # 定量評価 JSON / CSV / サマリレポート
├── tests/              # GLB 検証・再現性テスト
├── workflows/          # Phase 2 以降の ComfyUI API ワークフロー JSON
└── viewer/             # Phase 7 C++ ビューワー
```

- すべての実験は `scripts/` 配下の決定論的スクリプトと `configs/` で再現可能にし、実行コマンド・入力・出力・実行時間・リソース使用量・評価指標を `reports/` に JSON として保存する。
