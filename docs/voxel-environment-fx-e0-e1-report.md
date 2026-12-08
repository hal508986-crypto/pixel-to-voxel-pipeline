# 環境 FX E0/E1 実測レポート

対象ブランチ: `feat/envfx-e0-e1`（ローカルのみ。push はロードマップ完走後）。
ロードマップ: [voxel-environment-fx-roadmap.md](voxel-environment-fx-roadmap.md)。
根拠データ（ローカル生成物・コミット対象外）: `outputs/envfx/e1_bench/summary.md`、`outputs/envfx/fixtures/stats.json`、`outputs/envfx/e0_baseline/`。

## 1. E0: ベースライン監査・GPU 計測基盤

- 既存 HD-2D の cave / field を iGPU（Intel UHD 630）と dGPU（RTX 3070）で、3D proxy と sprite contact の 2 方式について採取した。JSON・ログ・PNG は `outputs/envfx/e0_baseline/` にある。
- ビューワーに計測基盤を追加した（`viewer/src/envfx_bench.h`）。
  - `--envfx-bench` / `--bench-mode persistent` / `--bench-vsync` / `--bench-warmup` / `--bench-frames` / `--bench-json` / `--bench-csv`
  - GPU タイマークエリ（遅延フレームを回収し、回収率を記録）と draw call 内訳（opaque / envfx / rigged）
- `quarter_viewer.exe`（iGPU）と `quarter_viewer_dgpu.exe`（`/DENVFX_REQUEST_DGPU`）を `viewer/build.ps1` で両方ビルドする。

## 2. E1: 発光鉱石・水晶パイプライン

- スキーマ `configs/envfx_schema_v1.json` と `scripts/envfx_schema.py` で素材クラス（Static / 発光系）を定義。ローダー `viewer/src/envfx_loader.h` が GLB メッシュ単位で surface を割り当てる。
- `voxel_lit.fs` は `#define ENVFX` を付けたときだけ発光分岐を含む。`--envfx 0` では既存シェーダーをそのまま使い、OFF 静止画は一致する（ゼロ回帰）。
- `scene_outline_mask.fs` / `outline_post.fs` で、発光素材にも輪郭を維持する。

### 3 資産の GLB 統計（`scripts/build_envfx_fixtures.py`）

| 資産 | tris | GLB bytes | draw call | Khronos E/W |
|---|---:|---:|---:|---|
| envfx_ore_cobalt | 1,418 | 101,612 | 2 | 0 / 0 |
| envfx_ore_amber | 1,436 | 102,856 | 2 | 0 / 0 |
| envfx_crystal_cyan | 1,112 | 80,176 | 2 | 0 / 0 |

法線は単位長、スキン・アニメーションなし。テクスチャは 40×1 のパレットのみ。

## 3. フルベンチ結果

条件: warmup 120 / 計測 600 フレーム × 3 回の中央値。`persistent` モード、VSync 0（一部 VSync 1）。ON/OFF は同一シーンの `--envfx 1/0`。

- **draw call は定数**: 1 / 100 / 900 / 3,600 体で FX draw call は 1 / 4 / 4 / 4。インスタンス数が増えても増えない。
- **実マップ `cave_60x60_envfx`（FX draw call 12）**: GPU p95 Δ は iGPU **+0.10 ms**、dGPU **+0.00 ms**。CPU p95 Δ は ±0.03 ms 以内。
- **dGPU**: 全シーンで GPU p95 Δ ≤ +0.06 ms。
- **iGPU**: 軽いシーン（ore 1 / 100、cave、field）では GPU p95 Δ ≤ +0.68 ms。
  - 900 体の極端な密集配置（VSync 0）では Frame p95 が 133.66 → 164.11 ms、GPU p95 Δ が +1.80 ms。シーンが iGPU の限界を超えており、FX 以前に描画自体が重い。ベンチ上の最悪ケースとして記録する。
  - 3,600 体は OFF/ON とも約 450 ms で FX の差は誤差内。

全表は `outputs/envfx/e1_bench/summary.md`。

## 4. 判定

Opus 5.5 最終判定: **`PASS`**。

## 5. E2 以降への申し送り

- 計測は `scripts/run_envfx_e0_e1_bench.py --bench --viewer both` で再現する。E2 以降も同じ表形式で OFF → ON の差分を取る。
- 発光分岐は `ENVFX` 定義時のみコンパイルされる。追加の素材クラスも同じ方針で、OFF 時のシェーダーを変えない。
- FX draw call はメッシュ（素材）単位でバッチする。クラスを増やすと draw call が増えるため、増やす前にシーン別の draw call 数を確認する。
- iGPU は密集シーンで GPU 時間が飽和する。E2 の画面全体エフェクトは iGPU の p95 を必ず併測する。
- 目視確認は `launch_envfx_e1_viewer.bat`。対話モードでは `X` キーで EnvFX の ON/OFF を切り替える（`E` はカメラ回転）。HUD は `--no-hud` と `--out` の静止画撮影に影響しない。
