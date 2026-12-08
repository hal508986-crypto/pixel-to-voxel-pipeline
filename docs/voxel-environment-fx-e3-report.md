# EnvFX E3 マグマ 実測レポート

対象: E3（シームレス溶岩シェーダー＋焼き込みタイラブルノイズ）。ブランチ `feat/envfx-e0-e1`。
根拠: `outputs/envfx/e3_bench/summary.md`、`outputs/envfx/e3_visuals/metrics.json`（いずれもローカル生成物、コミット対象外）、Opus 5.5 第 1・2 回レビュー。

## 1. アーキテクチャ概要

| 項目 | 内容 |
|---|---|
| フィクスチャ | `envfx_magma_tile.glb`（2 プリミティブ・106 tris・Khronos 0 errors / 0 warnings）＋ `configs/envfx/envfx_magma_tile.envfx.json` |
| シェーダー分離 | `voxel_lit.fs` の `#ifdef ENVFX_MAGMA`（near）／`ENVFX_MAGMA_FAR`（far）専用経路。マグマ以外のシェーダー経路は不変（OFF の SHA-256 が baseline と一致） |
| ノイズ | 256 KiB の共有プロシージャル周期 Voronoi／Noise テクスチャ（`envfx_magma_noise.h`）。タイル間は 2×2 異回転でもシーム差分 0 画素 |
| 色 | 輝度保存の 4 段温度ランプ（crust / red / orange / yellow）。白飛び 0 画素 |
| 動き | 8 Hz 階段化＋セル固有位相の煮えたぎり脈動 |
| 遠景縮退 | `flatPixelSize * p1[2] >= 1.70` で far シェーダーへ切替。3 段うねりへ縮退 |

### 経路判定（ベンチ表の「経路」列）

`draw_calls` の実測値から判定する。`envfx_static > 0` かつ `magma_far_static == 0` → **near**、`magma_far_static > 0` → **far**、OFF は `—`。

## 2. 実機ベンチ（warmup 120 / 600 フレーム × 3 回中央値、VSync 0）

条件の定義（`scripts/run_envfx_e3_bench.py` の `CONDITION_SPECS`）:

| 条件 | カメラ | 経路 |
|---|---|---|
| `magma_100` | quarter, ortho 13 | near |
| `magma_100_full` | ortho 3（10×10 に寄り 100% 画面占有。near 最悪ケース） | near |
| `magma_900` / `magma_3600` | ortho 36 / 72 | far |
| `cave_60x60_magma` | 既定カメラ（洞窟遠景、`--mood cave`） | far |
| `cave_60x60_magma_close` | `bridge_close`（ortho 6・target 42,1,30、`--mood cave`、実プレイ寄り） | near |

### iGPU: Intel UHD Graphics 630

| 条件 | モード | 経路 | Frame avg (ms) | GPU p95 (ms) | GPU p95 Δ (ms) |
|---|---|:-:|---:|---:|---:|
| magma_1 | on_medium | near | 2.12 | 0.34 | +0.09 |
| magma_100 | off | — | 3.20 | 1.13 | — |
| magma_100 | on_low | near | 3.95 | 1.87 | +0.73 |
| magma_100 | on_medium | near | 4.25 | 1.95 | +0.81 |
| magma_100 | on_high | near | 4.35 | 2.83 | +1.70 |
| magma_100_full | off | — | 5.99 | 4.28 | — |
| magma_100_full | on_low | near | 7.96 | 6.37 | +2.09 |
| magma_100_full | on_medium | near | 8.32 | 7.13 | +2.85 |
| magma_100_full | on_high | near | 6.14 | 5.16 | +0.88 |
| magma_900 | off | — | 3.11 | 1.56 | — |
| magma_900 | on_low | far | 4.08 | 3.35 | +1.79 |
| magma_900 | on_medium | far | 4.51 | 3.24 | +1.69 |
| magma_900 | on_high | far | 3.66 | 3.33 | +1.77 |
| magma_3600 | on_medium | far | 5.55 | 4.33 | +0.47 |
| cave_60x60_magma | off | — | 8.34 | 6.07 | — |
| cave_60x60_magma | on_low | far | 9.27 | 6.89 | +0.82 |
| cave_60x60_magma | on_medium | far | 8.15 | 6.46 | +0.39 |
| cave_60x60_magma | on_high | far | 8.33 | 6.94 | +0.87 |
| cave_60x60_magma_close | off | — | 10.24 | 7.74 | — |
| cave_60x60_magma_close | on_low | near | 10.14 | 8.30 | +0.56 |
| cave_60x60_magma_close | on_medium | near | 9.62 | 8.74 | +1.00 |
| cave_60x60_magma_close | on_high | near | 9.15 | 7.66 | −0.07 |

### dGPU: NVIDIA RTX 3070

全条件（near / far とも low・medium・high）で GPU p95 Δ は 0.00〜±0.02 ms、Frame avg は OFF 比 ±0.05 ms 以内。`cave_60x60_magma_close` は OFF 1.58 → ON 1.57〜1.59 ms。FX draw calls は常に 1。完全な表は `outputs/envfx/e3_bench/summary.md` を参照。

### 計測上の注意（iGPU のばらつき）

- iGPU の OFF 側ベースライン自体が実行ごとに大きく動く。`magma_900` の OFF GPU p95 は初回実行 3.92 ms、今回 1.56 ms。初回の ON 側 Δ は −0.43〜+0.40、今回は +1.7〜+1.8 だった。
- このため **iGPU の Δ は ±1 ms 程度の不確かさを含む**。`on_high` が `on_low` より速く見える等の逆転は、品質差ではなく計測ばらつきとして扱う。
- 一方、`magma_100_full`（near 全面）の +2〜3 ms は OFF 比で再現性のある増分とみなす（ON の Frame avg が OFF より 2 ms 前後長い）。

## 3. iGPU 運用・予算方針

ロードマップ §3「数値は実測環境で調整」に基づき、実測を踏まえて次のとおり定める。

1. **far 経路**（900 / 3600 マス・洞窟遠景）: 目標は +0.50 ms 以内。実測は 3600 が +0.47、洞窟遠景が +0.39〜+0.87、900 が実行により −0.43〜+1.79。**iGPU では +0.50 ms を保証値とせず「目標値」** とし、超過しうる最大値を +1.8 ms（900 マス、60 fps 予算 16.7 ms の約 11%）と記録する。dGPU は 0.02 ms 以内で問題なし。
2. **実プレイ寄り near**（`cave_60x60_magma_close`）: iGPU の増分は +0.56（low）／+1.00（medium）／−0.07（high、ばらつき）。ON 時の Frame avg は 9.2〜10.1 ms で 60 fps 予算内。**既定は `medium` で運用可**。
3. **100% 全面占有 near**（`magma_100_full`、実プレイでは溶岩だけが画面を埋める状況）: iGPU で +2.09（low）〜+2.85（medium）、Frame avg 7.96〜8.32 ms。60 fps 予算内だが増分が最大のため、**iGPU では `low` を推奨**し、品質選択の自動降格を行う場合はこの条件を基準にする。
4. **E4 以降のルール**: 新しい EnvFX は **far と near の両経路を併測** する（`経路` 列で明示）。遠景のみ、または既定カメラのみの計測で合格としない。iGPU の Δ は OFF/ON の交互実行 × 3 回中央値に加え、2 回以上の独立実行で再現を確認する。

## 4. 検証結果

- テスト: `test_envfx_viewer.py` ＋ `test_envfx_e1.py`（E0/E1 37 件）＋ `test_envfx_e2.py`（26 件）＋ `test_envfx_e3.py`（36 件）、計 **99 件すべて PASS**。
- 2×2 異回転シーム（上面、low / medium / high）の差分: **0 画素**。
- 輪郭 `#120A16`: **3,158 画素一致**（OFF／ON とも）。
- 白飛び（near）: **0 画素**。パレット最大誤差 0.86 / 255。
- OFF の出力は E3 前の baseline と SHA-256 一致（30×30 フィールド、洞窟 60×60、showcase_close）。
- 5 秒連番 40 フレームはすべて固有（脈動が動いている）。
- Opus 5.5 第 2 回レビュー: 見た目・シームレス・輪郭・色ランプ・遠景・煮えたぎりのすべて合格。残った条件確認（near 経路の未計測条件）は本レポートの §2・§3 で解消。

## 5. E4 への申し送り

- 遠景切替（1.70 px）の境界をなだらかにする（Opus 5.5 の申し送り。切替前後の画面差は実測 0 画素だが、よりなだらかな縮退を検討する）。
- 溶岩の亀裂が交差する箇所の表現を見直す。
- near / far 併測ルール（§3-4）を新規 EnvFX のベンチ雛形に組み込む。
