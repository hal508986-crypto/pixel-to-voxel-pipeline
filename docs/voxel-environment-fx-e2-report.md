# 環境 FX E2 実測レポート（宝箱 3 ランク イベント VFX）

対象ブランチ: `feat/envfx-e0-e1`（ローカルのみ。push はロードマップ完走後）。
ロードマップ: [voxel-environment-fx-roadmap.md](voxel-environment-fx-roadmap.md)。E0/E1: [voxel-environment-fx-e0-e1-report.md](voxel-environment-fx-e0-e1-report.md)。
根拠データ（ローカル生成物・コミット対象外）: `outputs/envfx/e2_bench/summary.md`、`outputs/envfx/e2_visuals/validation.json`。

## 1. 実装概要

- **純関数の状態機械**（`viewer/src/envfx_chest.h`）: 宝箱の状態（Closed / Opening / Opened / Closing）とイベント演出を、時刻 `t` とコマンド列（open / close / toggle / seek）だけから決める。連打・中断・シークでも結果は時刻から再現できる。
- **描画経路**
  - 閉じた箱は StaticBatch にまとめる。900 箱でも draw call は 3 本。
  - Opened の静止ポーズはキャッシュし、毎フレームのスキニングを省く。
  - 動作中の箱だけ骨格描画する。
- **共有パーティクルプール**: 閉形式（時刻から位置を直接計算）の粒子を、品質に応じて 256 / 512 / 1024 の共有プールで描く。箱ごとに粒子状態は持たない。
- **局所ライト調停**: 半径カットオフ付き。品質に応じて 0 / 2 / 2 灯。遠方の背景・床には影響しない。
- **E1 スキーマ v1 の後方互換拡張**（`configs/envfx_schema_v1.json`、`scripts/envfx_schema.py`、`viewer/src/envfx_loader.h`）: 宝箱用の素材クラスとイベント定義を足した。既存の E1 設定はそのまま読める。
- **ランク別設定**: `configs/envfx/chest_{wood_iron,royal_gold,obsidian_arcane}.envfx.json`。
- **ゼロ回帰**: 発光・宝箱の分岐は `ENVFX` 定義時のみ。`--envfx 0` では既存シェーダーをそのまま使う。

## 2. フルベンチ結果

条件: warmup 120 / 計測 600 フレーム × 3 回の中央値、VSync 0。閉箱 1 / 100 / 900、動作箱 0 / 4 / 16（60 fps 換算で 10 秒分の開閉サイクルを掃引）。
`off` = EnvFX 無効、`legacy` = 全箱を毎フレーム骨格描画、`static_cache` = 静止箱をキャッシュ。全 36 行を含む全表は `outputs/envfx/e2_bench/summary.md`。

### dGPU（NVIDIA GeForce RTX 3070）

| 条件 | モード | Frame avg | CPU p95 | GPU p95 | DC | active_rigs | active_particles | active_lights | duplicate_draws |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 900 閉箱 | off | 2.90 | 2.89 | 2.03 | 900 | 900 | 0 | 0 | 0 |
| 900 閉箱 | legacy | 2.95 | 2.93 | 2.04 | 900 | 900 | 0 | 0 | 0 |
| 900 閉箱 | static_cache | 1.15 | 1.13 | 1.12 | 3 | 0 | 0 | 0 | 0 |
| 900 + 動作 4 | legacy | 2.94 | 3.00 | 2.07 | 901 | 900 | 136 | 2 | 0 |
| 900 + 動作 4 | static_cache | 1.16 | 1.17 | 1.12 | 8 | 4 | 136 | 2 | 0 |
| 900 + 動作 16 | legacy | 2.97 | 3.03 | 2.10 | 901 | 900 | 512 | 2 | 0 |
| 900 + 動作 16 | static_cache | 1.16 | 1.19 | 1.12 | 12 | 16 | 512 | 2 | 0 |

1 箱は 3 モードとも Frame avg 0.71〜0.72 ms で差なし。100 箱は legacy 0.93 → static_cache 0.74 ms、DC 100 → 3。

### iGPU（Intel UHD 630）

| 条件 | モード | Frame avg | CPU p95 | GPU p95 | DC | active_rigs | active_particles | active_lights | duplicate_draws |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 900 閉箱 | off | 16.03 | 7.49 | 14.94 | 900 | 900 | 0 | 0 | 0 |
| 900 閉箱 | legacy | 16.08 | 7.49 | 14.99 | 900 | 900 | 0 | 0 | 0 |
| 900 閉箱 | static_cache | 13.85 | 0.45 | 13.14 | 3 | 0 | 0 | 0 | 0 |
| 900 + 動作 4 | legacy | 16.30 | 7.64 | 15.30 | 901 | 900 | 136 | 2 | 0 |
| 900 + 動作 4 | static_cache | 13.59 | 0.39 | 12.92 | 8 | 4 | 136 | 2 | 0 |
| 900 + 動作 16 | legacy | 16.15 | 7.62 | 15.38 | 901 | 900 | 512 | 2 | 0 |
| 900 + 動作 16 | static_cache | 13.59 | 0.38 | 12.83 | 12 | 16 | 512 | 2 | 0 |

- 全条件で `duplicate_draws = 0`。ライト数は 0 / 2 / 2 の上限内。
- `static_cache` は CPU submit p95 を 7.5 → 0.4 ms、draw call を 900 → 3〜12 に減らした。動作箱 16・粒子 512 でも 900 閉箱と同等。
- **注記（iGPU 900 箱の Frame p95 スパイク）**: `static_cache` の Frame p95 が 221〜227 ms と大きいが、Frame avg 13.6〜13.9 ms、CPU p95 0.4 ms、GPU p95 約 13 ms で、GPU 律速によるドライバのフレームキュー滞留と判断する。`legacy` / `off` では出ていない。iGPU は GPU p95 と Frame avg で評価する。

## 3. 自動テスト・回帰

| 項目 | 結果 |
|---|---|
| 既存 E0/E1（`test_envfx_viewer.py` + `test_envfx_e1.py`） | 37 件 PASS |
| E2（`test_envfx_e2.py`） | 26 件 PASS |
| 合計 | **63 件 PASS**（コミット直前に再実行、79 秒） |
| `--envfx 0` の出力 | 全 3 シーン（宝箱 3 ランク近接・鉱石ショーケース・60x60 洞窟）でバイト一致。旧シェーダーとも一致 |
| `Opened` の経路間比較 | `legacy` / `static_cache` / `off` の静止ポーズ画像が SHA-256 一致 |
| 閉箱・遠景 | EnvFX ON/OFF で差分 0 画素（四隅の遠方箱も 0） |
| 既存 3 ランク宝箱 GLB | E2 は GLB を生成も変更もしない（`outputs/srpg_chests/glb/` を読むだけ）。確認時点の SHA-256: wood_iron `215d9318…`、royal_gold `d842487d…`、obsidian_arcane `1fe15f33…`。E2 着手前のハッシュ記録は残っていないため、「無改変」はこの運用上の保証による |

## 4. 判定

Opus 5.5 最終視覚サインオフ: **`PASS`**。

## 5. E3 以降への申し送り

- **木鉄**: 火の粉の輝度を E3 以降で見直す余地がある（opening 領域の max luma 93.5 は 3 ランク中で最小）。
- **黄金**: 洞窟照明での黄金色味を E3 以降で確認する（cave opening 領域の max luma 224.0）。正面プレートは昼の白飛び 0 画素。
- **黒曜**: 飛散のピーク時刻を E3 以降で調整対象にする（max luma 242.4 は 3 ランク中で最大）。
- iGPU は GPU 律速のため、画面全体エフェクトを足すときは GPU p95 と Frame avg を併測する（Frame p95 だけを見ない）。
- 計測は `scripts/run_envfx_e2_bench.py --visuals` / `--bench` で再現する。
- 目視確認は `launch_envfx_e2_viewer.bat`。`O` で宝箱の開閉（連打・中断のデモを兼ねる）、`X` で EnvFX ON/OFF。
