# E5b-O レポート — 輪郭線の再設計（案 A: 対象だけ・シーン深度の再利用）

状態: **実装・計測・目視確認まで完了。ゲートの判定は親が行う。** このレポートは観測した事実だけを書く。推測は「推測」と明記する。
関連: [E5b 計画](voxel-environment-fx-e5b-plan.md) / [E5b-P レポート](voxel-environment-fx-e5bp-report.md)
生データ: `outputs/envfx/e5bo/`（gitignore 対象）。`gates_run3/`（ゲート、有効な実行）、`gates_run1/` `gates_run2/`（汚染された実行を含む、§9）、`abba/`（clean な ABBA）、`abba_degraded/`（汚染期間の ABBA、参考）、`cpu/`、`pixels/`（回帰と目視）、`first/`（最初の 60×60 ortho 23 のベンチ）、`recheck/`（環境の切り分け）、ログは `*_run*.log`。
環境: iGPU（Intel UHD 630）、1280×720、swap interval 0、表示 29 Hz、dGPU 推論なし。測定は 1 本ずつ順に実行した（テストやビルドとは重ねていない）。コミット: ① `a93291e`（Step 0）② `b7dd682`（輪郭の実装）③ 本コミット（計測ランナー・レポート・bat・既存スクリプトの `--outline-mode legacy` 明示）。

## 0. 要約（親が最初に読む場所）

1. **採用: 案 A（対象だけをマスクに描き、シーンの深度テクスチャを共有する）。** 60×60 ortho 23 の輪郭の費用は、clean な ABBA で **GPU p95 +0.14〜+0.21 ms**（mask 0.099 + filter 0.070 ms）。legacy は 14.28 → 36.95 ms（+21.5〜+23.4 ms）だった。複合 ortho 16 は targets +0.59〜+0.73 ms、legacy 12.61 → 19.98 ms。
2. **9 シーン × 3 ゲートは、輪郭 ON（targets）で全て合格**（§5。有効な実行 `gates_run3`）。60×60 ortho 23 は GPU p95/p99 13.97/14.35 ms、周期 p95/p99 14.80/15.23 ms、60F 窓平均 p95 14.67 ms、製品 frame p99 17.10 ms・>33.33 ms は 0 フレーム。複合 ortho 16 は 12.78/13.09、13.54、17.07。
3. **注意（条件）**: ゲートのシーンでは outline フラグが付いたインスタンスが **ヒーロー 1 体だけ**（combo_close は 0）。対象が増えたときの費用は §7 のスケーリングで別に測った（rigged 16 体で mask 3.4 ms 前後）。
4. **目視・画素**: OFF の 4 条件と legacy 2 条件は基準 exe と **0 画素差**（§4）。targets は legacy と、ヒーロー単体・攻撃ピーク・VFX・TPS で **0 画素差**。木 93 本にフラグが付いたシーンでは legacy が 25,205 画素の輪郭を付け、targets は 558 画素（ヒーローだけ）。手前の木の裏にヒーローを置いても、隠れた部分に輪郭は出ない。
5. **風との関係**: 木は対象から外すので、木のマスクは存在せず、手前の木による隠れはシーン深度だけで決まる。木は主描画で風の VBO を使って描かれており、その深度が共有されるので、「輪郭パスも風の VBO を共有する」は自動的に満たされる（§3）。影（E5b-S）と風の VBO（E5b-1）には触れていない。
6. **環境の汚染**（§9）: 計測の途中で iGPU が遅くなる期間（輪郭コードの無い HEAD の exe でも 17 ms 前後）があり、その間の絶対値は使えない。有効な実行だけを表に載せた。汚染期間の ABBA は `abba_degraded/` に残した（相対差は同じ向き）。
7. テスト: `pytest -k envfx` **469 件合格**、C++ 単体は `tests/test_envfx_e5bo.py` 経由で全件合格（§10）。
8. 未検証: 60 Hz・VSync ありの実表示、実入力（キー・マウス）での操作、透視投影での隠れの実機目視（画像では確認）、`--out` 以外の経路の画像取得（GL 面は外部から取れない）など（§11）。

Step 0（E5b-P 持ち越し、コミット ①）: M1（ウォームアップ中は描画後に不透明のローディング画面で覆う。E5b-P レポートの「ローディング表示の裏」の記述を訂正）、C4-a（`run_validity` に「capped 実行で cpu_swap p50 が周期 × 1.15 超なら無効」を追加、テスト 1 件）、M2（bat とレポートに `--pacing legacy --warmup-frames 0` の注記）、M3（E5b-P §5 の結論を弱めた）。C5（hybrid spin）は採用していない。

## 1. 変更点

| 区分 | 内容 |
|---|---|
| `viewer/src/outline_targets.h`（新規） | 純粋ロジック: モード（off/targets/legacy）、対象の分類（フラグで決め、揺れる木は除外）、画面矩形の拡張・クリップ・結合（最大 4 個）、球の投影矩形 |
| `viewer/src/main.cpp` | `--outline-mode targets\|legacy\|off`（既定 targets）、`--bench-outline-ab A,B`、マスク FBO（`sceneRt` の深度を共有・LEQUAL・深度書き込みなし・polygon offset）、フィルタ（scissor ＋矩形ごとに 1 flush）、対話ループ（N キーで切替・切替経路のウォームアップ・HUD 行）、ベンチ、`--out`。旧方式は `legacy` として残した |
| `viewer/src/envfx_chest.h` / `envfx_bench.h` / `sysinfo.*` | 宝箱のフラグ付きだけの描画・外接球、draw call 内訳に `outline_mask` / `outline_filter`、polygon offset |
| `scripts/run_envfx_e5bo_bench.py` / `summarize_envfx_e5bo.py` / `check_envfx_e5bo_pixels.py` | 計測ランナー（gates / abba / scale / cpu）、表の生成、画素検査（回帰・目視） |
| `tests/test_envfx_e5bo.py` / `viewer/tests/outline_targets_test.cpp` | §10 |
| 既存のテスト・スクリプト 10 本 | `--scene-outline` の意味が既定の変更（旧方式 → targets）で変わるため、旧方式の前提で書かれた箇所に `--outline-mode legacy` を明示した（画素・計測値の意味を保つ。`pytest -k envfx` で確認） |
| `launch_envfx_e5bo_viewer.bat` | 目視用ランチャー（6 シーン・N キー） |

## 2. 方式の比較と採用

| 案 | 内容 | 結果 |
|---|---|---|
| (a) 対象だけのマスクをバッチ描画 | 対象（キャラ・宝箱・フラグ付きプロップ）だけをマスクに描く。静的プロップはバッチ（別キー `#outline`）、リグ付きは `riggedInsts` と同じポーズで個別 | **採用**（(b) と組み合わせ） |
| (b) シーン深度の再利用 | マスク FBO に主描画の深度テクスチャを共有し、深度テストだけ行う。地形・木の隠れが主描画の深度から自動的に決まる | **採用**。実測: 60×60 で mask 0.099 ms（legacy は同じ画で 14.8 ms） |
| (c) 通常描画の MRT で ID/マスクを出す | 主描画のシェーダーが全部 ID を書く | **実装しない**。理由: 地形・木・影・水・EnvFX など全シェーダーが MRT 出力を持つ必要があり、変更範囲が大きい。(b) で目的の費用に届いたので正当化できない |
| 次点（実測済み）= legacy | 全インスタンスを別 RT（独自の深度）に描き、外周リングを合成 | 60×60 ortho 23 で mask 14.8 ms + filter 2.5 ms（5,274 draw call）。対象数に依らず、全インスタンスの数に比例して重い |

深度を共有しない方式（コピー等）は実装していない。rlgl に深度ブリットが無く、生の GL で入れる必要があるため。legacy の費用が「全インスタンスを別深度で描き直す」ことに由来すると実測で示せたので、採用の根拠としてはこれで足りると判断した（この点は親の判断を仰ぎたい）。

### マスクを挿入する位置（穴あき対策）
マスクパスは「ユニット・宝箱の後、エフェクト・VFX・リングの前」に入れる。その後の描画は深度を書くので、後に回すとマスクに穴が開いて黒い点になる。VFX 付きの画（`hero_o5_vfx`）で 0 画素差、黒ドットなしを確認した。

## 3. 対象の定義・風との関係

- **対象の規則（1 つ）**: SceneInst の `outline` フラグが付いたものを対象にする。ただし**揺れる木（foliage）はフラグが付いていても除外**する（仕様「地形と木に輪郭を付けない」）。分類は `outline::ClassifyTarget(flag, rigged, swayingFoliage)` として単体テストした。
- 宝箱は `OutlinedSpheres` と `DrawOutline(onlyOutlined=true)` で個別描画。静的プロップはバッチ経由（マスク呼び出しは 64 個で 8 回）。
- **風**: 木は対象でないのでマスクに描かれない。主描画は風の VBO で木を描いており、その深度が共有される。よって「輪郭パスも風の VBO を共有する」は自動的に満たされる。確認: E5a 植生 FX ON（風で揺れる木）の画（`field30_o16_envfx`）で legacy と targets が 0 画素差。

## 4. 画素検査と目視（`scripts/check_envfx_e5bo_pixels.py`、`outputs/envfx/e5bo/pixels/`）

基準 exe = 輪郭の変更前（`a93291e` のソース）からビルドしたもの。

| 検査 | 結果 |
|---|---|
| OFF 4 条件（field30 ortho 16 / combo ortho 16 FX ON / field60 ortho 23 / 輪郭ファイルの field30 ortho 23・輪郭なし） | 全て 0 画素差 |
| `--scene-outline --outline-mode legacy` と 基準の `--scene-outline`（field30 ortho 23 輪郭ファイル・ヒーロー ortho 5） | 0 画素差 |
| `--outline-mode off --scene-outline` と輪郭なし | 0 画素差 |
| targets と legacy（ヒーロー ortho 5 の idle・攻撃ピーク・VFX、全景 ortho 23、E5a 植生 FX ON、TPS idle・攻撃ピーク、手前の木の裏 2 位置） | 0 画素差 |
| 複合 ortho 16 | 21 画素差（画面右端 x=1278〜1279、y=158〜169 に legacy だけが輪郭色を付ける）。ヒーローが画面左端にいて、同じ高さの行に出ている。**推測**: legacy のフィルタが画面端で反対側へ折り返して拾った（targets は出さない）。未確認 |
| 木 93 本にフラグが付いたシーン（`flagged_trees_o16`） | legacy の輪郭 25,205 画素 / targets 558 画素（ヒーローだけ） |

目視（自分で画像を見た）: `outputs/envfx/e5bo/pixels/visual/` の `*_compare.png`（左 legacy・中 targets・右 差分の赤）と `hero_behind_tree_o5_off_vs_targets.png`（左 輪郭なし・右 targets）。
- ヒーローに輪郭が付き、標識・木・地形には付かない。攻撃ピークでは剣先まで輪郭が付く。
- 手前の木の葉の裏に入ったヒーローでは、見えている部分だけに輪郭が付き、葉に隠れた部分には出ない。黒ドットなし。
- 目視していないもの: 実機の対話ループの見た目（`--out` 経路は同じ描画関数を使うが、対話ループの画面は外部から取れない）、攻撃ピークの TPS の隠れ。

## 5. 9 シーン × 3 ゲート（輪郭 ON = targets）

条件: ゲート 1・2 は VSync OFF・FPS 上限なし・in-flight 3（ベンチ 3,000 フレーム、`--bench-outline`）、ゲート 3 は製品設定（60fps・cap 2・3,000 フレーム、対話ループの既定 = targets）。有効な実行だけ（`gates_run3/`。測定日時 2026-12-10 00:16〜00:30）。ゲート 3 は E5b-P と違い、**輪郭 ON の値**である。

| シーン | ゲート 1（GPU p95/p99, 周期 p95/p99） | ゲート 2（60F 窓平均 p95） | ゲート 3（frame p99 / max / >33ms） | bench 総フレーム・時間 | product 総フレーム・時間 |
|---|---|---|---|---|---|
| field30 ortho 7 | 合格 6.52/6.65, 7.33/7.52 | 合格 7.25 | 合格 17.06 / 17.5 / 0 | 3000 F / 22 s | 3000 F / 50 s |
| field30 ortho 16 | 合格 8.50/8.68, 9.32/9.61 | 合格 9.17 | 合格 17.11 / 17.5 / 0 | 3000 F / 27 s | 3000 F / 50 s |
| field30 ortho 23 | 合格 7.90/8.15, 8.72/8.98 | 合格 8.59 | 合格 17.03 / 17.3 / 0 | 3000 F / 26 s | 3000 F / 50 s |
| field60 ortho 7 | 合格 9.52/9.69, 10.37/10.61 | 合格 10.23 | 合格 17.07 / 17.6 / 0 | 3000 F / 31 s | 3000 F / 50 s |
| field60 ortho 16 | 合格 11.72/11.91, 12.56/12.83 | 合格 12.42 | 合格 17.05 / 17.6 / 0 | 3000 F / 37 s | 3000 F / 50 s |
| **field60 ortho 23** | 合格 **13.97/14.35**, 14.80/15.23 | 合格 **14.67** | 合格 **17.10 / 18.3 / 0** | 3000 F / 44 s | 3000 F / 50 s |
| **combo ortho 16** | 合格 **12.78/13.09**, 13.64/14.06 | 合格 **13.54** | 合格 **17.07 / 17.7 / 0** | 3000 F / 40 s | 3000 F / 50 s |
| combo ortho 23 | 合格 12.84/13.09, 13.74/14.13 | 合格 13.59 | 合格 17.13 / 17.6 / 0 | 3000 F / 41 s | 3000 F / 50 s |
| combo_close ortho 7 | 合格 5.13/5.28, 5.94/6.16 | 合格 5.81 | 合格 16.95 / 17.2 / 0 | 3000 F / 17 s | 3000 F / 50 s |

- 14 ms の余裕ゲート（参考値。off の GPU p95）: 60×60 ortho 23 は off 13.81 ms（clean ABBA の A）・13.75 ms（`first/`）→ 14 ms 未満。targets は 13.97〜13.99 ms でほぼ同じ（14 ms の手前 0.01〜0.03 ms）。
- 注意: ゲートのシーンの対象はヒーロー 1 体（combo_close は 0）。combo の宝箱はフラグ 0。

## 6. 輪郭 off / targets / legacy の比較（ABBA。clean な状態）

A = off、B = 比較する方式。ブロック内で交互に測る（`--bench-outline-ab`。風は両条件で ON）。差は B−A の GPU p95 のブロック差に対する t 区間。mask・filter は B 条件の `PassOutlineMask` / `PassOutlineFilter` の平均。

| 比較 | シーン | A の GPU p95 | B の GPU p95 | 差の t 区間 | mask 平均 ms | filter 平均 ms | ブロック | 測定フレーム | 測定時間 |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|
| off, targets | field60 ortho 23 | 13.81 | 13.99 | [+0.14, +0.21] | 0.099 | 0.070 | 10 | 24000 | 346 s |
| off, legacy | field60 ortho 23 | 14.28 | 36.95 | [+21.46, +23.44] | 14.812 | 2.513 | 4 | 9600 | 298 s |
| off, targets | combo ortho 16 | 12.61 | 13.30 | [+0.59, +0.73] | 0.104 | 0.165 | 10 | 24000 | 319 s |
| off, legacy | combo ortho 16 | 12.61 | 19.98 | [+7.26, +7.49] | 5.376 | 1.782 | 4 | 9600 | 172 s |
| A/A（targets, targets） | field60 ortho 23 | 14.59 | 14.60 | [+0.00, +0.02] | 0.102 | 0.126 | 6 | 14400 | 211 s |

- 複合 ortho 16 の targets は mask + filter 0.27 ms に対し GPU p95 差が +0.59〜+0.73 ms。差の残りは**推測**: targets が必要なときにシーンを `sceneRt` 経由で描いてからプレーンに転送する経路（off は直描き）の分。未確認。
- 参考: 指示にあった legacy の値（60×60 ortho 23: 13.80 → 35.89、複合 ortho 16: 12.58 → 19.18）と同じ水準で再現した。
- 汚染期間の ABBA（`abba_degraded/`）は off の GPU p95 が 16.36〜24.19 ms まで上がっていたが、targets の差は +0.2 ms 前後で同じ向き。数値は使わない。

## 7. 対象数のスケーリングと draw call（`outputs/envfx/e5bo/abba/scale_*.json`）

> **注意**: この表は §9 の汚染期間に測った。off の GPU p95 が揃っていない（chest 16 の off 23.67 ms・chest 4 の off 16.76 ms など）ので、**GPU p95 の差は参考**（t 区間が広い）。per-pass の mask / filter 時間（GPU タイマー）と draw call 数は影響を受けにくいので、判断にはこちらを使う。clean な状態での再測定はしていない。

シーン: field60（rigged = ヒーローを n 体追加して全員 outline=1、static = 既存プロップ n 個に outline=1）、combo（chest = 既存の宝箱 n 個に outline=1）。各 6 ブロック × 400 フレーム。legacy は rigged の n=1 と n=64 だけ測った（費用が対象数にほぼ依らないため）。

| 種類 | 対象数 | 比較 | off の GPU p95 | 方式の GPU p95 | 差の t 区間 | mask ms | filter ms | mask 呼び出し | filter 呼び出し | 総 draw call |
|---|---:|---|---:|---:|---|---:|---:|---:|---:|---:|
| rigged | 1 | off,targets | 16.98 | 16.95 | [-0.45, +0.66] | 0.120 | 0.184 | 17 | 1 | 381 |
| rigged | 4 | off,targets | 21.36 | 22.20 | [+0.77, +0.95] | 0.540 | 0.355 | 68 | 1 | 534 |
| rigged | 16 | off,targets | 43.62 | 48.35 | [+4.33, +4.97] | 3.370 | 1.095 | 272 | 1 | 1146 |
| rigged | 64 | off,targets | 67.17 | 83.52 | [+12.52, +19.23] | 14.090 | 1.913 | 1088 | 1 | 3594 |
| rigged | 1 | off,legacy | 21.77 | 72.09 | [+50.13, +57.12] | 29.093 | 4.863 | 5274 | 1 | 5638 |
| rigged | 64 | off,legacy | 65.58 | 109.68 | [+39.16, +49.49] | 34.627 | 3.901 | 6345 | 1 | 8851 |
| static | 1 | off,targets | 16.95 | 17.12 | [-0.02, +0.81] | 0.012 | 0.117 | 1 | 1 | 335 |
| static | 4 | off,targets | 15.66 | 16.02 | [+0.02, +1.03] | 0.036 | 0.249 | 2 | 2 | 341 |
| static | 16 | off,targets | 15.73 | 16.48 | [+0.06, +1.58] | 0.110 | 0.482 | 7 | 2 | 372 |
| static | 64 | off,targets | 15.78 | 18.30 | [+1.84, +3.50] | 0.385 | 1.722 | 8 | 2 | 379 |
| chest | 1 | off,targets | 19.49 | 19.97 | [-0.89, +1.18] | 0.044 | 0.289 | 1 | 1 | 511 |
| chest | 4 | off,targets | 16.76 | 16.93 | [-0.86, +1.28] | 0.106 | 0.316 | 4 | 1 | 514 |
| chest | 16 | off,targets | 23.67 | 29.10 | [-1.50, +1.90] | 0.454 | 0.600 | 16 | 1 | 526 |
| chest | 64 | off,targets | 23.19 | 24.68 | [+1.86, +3.60] | 1.247 | 0.685 | 64 | 1 | 574 |

- **draw call と対象数**: マスクはリグ付き 1 体あたり 17 回（メッシュ数）、宝箱は 1 個 1 回、静的プロップはバッチ化されて 64 個で 8 回。フィルタは矩形（最大 4 個）ごとに 1 回で、対象が 64 個散らばっても 1〜2 回。legacy は対象数に関係なく約 5,300〜6,300 回（全インスタンス）。
- 費用は対象数にほぼ比例する（rigged: mask 0.12 → 0.54 → 3.37 → 14.09 ms = 1 体あたり約 0.2 ms）。ただし 64 体並べても mask は legacy（29〜35 ms）より小さい。SRPG の想定（数体〜十数体）では GPU 1 ms 未満〜数 ms。
- 静的プロップのフィルタは対象が画面に散らばるほど矩形の面積が増える（64 個で 1.7 ms）。

## 8. CPU（`outputs/envfx/e5bo/cpu/summary.json`。各 1,800 フレーム）

純 CPU = FPS 上限 0 ＋ スピン待ち（スリープがどこにも無い条件）。製品 = 60fps ＋ cap 2。値は cpu_active（ms）。

| シーン | 条件 | 輪郭 | cpu_active p50 | cpu_active p99 | frame p50/p99 | 有効 |
|---|---|---|---:|---:|---|---|
| combo ortho 16 | 純 CPU | off | 3.42 | 3.98 | 11.83/13.04 | 有効 |
| combo ortho 16 | 純 CPU | targets | 3.61 | 4.25 | 12.11/12.78 | 有効 |
| combo ortho 16 | 純 CPU | legacy | 18.67 | 19.52 | 22.28/23.30 | 無効（GPU 律速） |
| combo ortho 16 | 製品 | off | 2.88 | 12.95 | 16.67/17.07 | 有効 |
| combo ortho 16 | 製品 | targets | 3.03 | 14.01 | 16.67/17.12 | 有効 |
| combo ortho 16 | 製品 | legacy | 18.97 | 19.98 | 22.58/23.83 | 有効 |
| field60 ortho 23 | 純 CPU | off | 1.95 | 2.49 | 11.94/12.70 | 有効 |
| field60 ortho 23 | 純 CPU | targets | 2.12 | 2.59 | 12.13/12.77 | 有効 |
| field60 ortho 23 | 純 CPU | legacy | 39.28 | 40.46 | 46.72/48.27 | 無効（GPU 律速） |
| field60 ortho 23 | 製品 | off | 1.93 | 7.40 | 16.67/17.07 | 有効 |
| field60 ortho 23 | 製品 | targets | 1.98 | 8.07 | 16.67/17.05 | 有効 |
| field60 ortho 23 | 製品 | legacy | 39.31 | 41.57 | 46.89/49.19 | 無効（GPU 律速） |

- targets の CPU 追加は p50 で +0.05〜+0.19 ms。legacy の cpu_active は GPU 律速のフレームが伸びるため純粋な CPU 費用ではない（「無効」は GPU 律速の判定）。legacy の draw call 5,000 回超の投入が CPU 側の大半と考えられるが、その内訳は未計測。

## 9. 計測環境の汚染（記録）

- 2026-12-09〜10 の計測の途中から、iGPU が遅い状態になった。**輪郭コードの無い基準 exe（HEAD）**で 60×60 ortho 23 を測っても GPU p95 が 17.0〜17.3 ms（clean な状態では 13.8 ms）。frame p50 も GPU 時間を大きく超え、cpu_swap が 15〜25 ms（E5b-P §7 の汚染と同じ症状）。120 s・240 s・10 分のクールダウンでは戻らず（`recheck/`、`probe.log`）、熱ではない別の要因と考えられるが、原因は未特定。約 1 時間半後（00:16 頃）に自然に clean へ戻った。
- 影響: `gates_run1/` と `gates_run2/` の一部と、§7 のスケーリング、`abba_degraded/` は汚染期間のもの。ゲートの表（§5）は clean に戻ってからの `gates_run3/` で、全 9 シーンが有効判定（`run_validity`）を通った。
- 最初に測った 60×60 ortho 23 の製品設定（frame p99 17.08 ms・停止 0・GPU p50 11.99）の生データは、後片付けで消してしまい残っていない。`first/` のベンチ（GPU p95 13.93 ms・targets、13.75 ms・off）は残っている。§5 の値は測り直したもの。

## 10. テスト（TDD の経緯）

- 純粋ロジック（`outline_targets.h`）は C++ 単体テストを先に書いた（ビルド失敗の Red → 実装で Green）。`viewer/tests/outline_targets_test.cpp` を `tests/test_envfx_e5bo.py` が実行し、全件合格。必須の網羅項目（モード解析・既定・揺れる木の除外・矩形の個数上限・全入力の被覆・カメラ背後の投影）も検査する。
- Step 0 の C4-a は先に Red のテストを書いた。
- 計測ランナーのシーン生成（`make_scale_scene`）は後追いのテスト（対象数・種類・木を含まない・元のヒーローのフラグを外す）。計測スクリプトのため先行しなかった（エスケープ宣言）。
- `pytest -k envfx`: 469 件合格（`outputs/envfx/e5bo/pytest_envfx.log`）。途中で `test_envfx_e5a.py::test_foliage_static_rgb` が失敗した。原因は `--scene-outline` の意味が既定の変更で変わったこと（木のフラグ付きシーンで legacy 経路と e5a 経路の輪郭が食い違う）。旧方式の前提のテスト・スクリプトに `--outline-mode legacy` を明示して解消した。
- 注: コミット ② の `tests/test_envfx_e5bo.py` は ③ の `run_envfx_e5bo_bench.py` に依存するテストを含む。② だけを取り出すとそのテストは失敗する（③ とあわせて使う）。

## 11. 未検証・既知の制限

- 60 Hz・VSync ありの実表示、実入力（WASD・攻撃・宝箱・U / N キー）での操作と HUD の目視。対話ループの画面は外部から取れない。
- 画面端の折り返し（複合 ortho 16 の 21 画素）の原因は未確認（§4）。
- 複合 ortho 16 の targets の差のうち mask + filter で説明できない約 0.3〜0.5 ms の内訳は未確認（§6）。
- §7 の GPU p95 差は汚染期間のもの。per-pass と draw call の値で判断した。
- 深度コピー方式（runner-up の別案）と MRT は実装していない（§2）。
- 動く対象の矩形マージン（12 px）が足りなくなる極端なカメラ・速度は未検証（攻撃ピークと TPS は画像で確認）。
- ゲートのシーンはヒーロー 1 体のみが対象。実運用の対象数での 60 fps は §7 で mask 費用を見るに留まる。
- 影（E5b-S）と風の VBO（E5b-1）には触れていない。気づきとして残すもの: なし（影との相互作用は今回の画素検査（`--shadow` 付き）で 0 画素差だった範囲のみ確認）。

## 12. 再現手順

```powershell
.\viewer\build.ps1
.\.venv\Scripts\python.exe scripts\run_envfx_e5bo_bench.py scenes
.\.venv\Scripts\python.exe scripts\run_envfx_e5bo_bench.py gates --dir gates_run3              # 9 シーン × 3 ゲート
.\.venv\Scripts\python.exe scripts\run_envfx_e5bo_bench.py abba --case field60 --ortho 23 --pair off,targets --blocks 10 --tag main
.\.venv\Scripts\python.exe scripts\run_envfx_e5bo_bench.py abba --case field60 --ortho 23 --pair off,legacy --blocks 4 --tag main
.\.venv\Scripts\python.exe scripts\run_envfx_e5bo_bench.py scale --kinds rigged --ns 4 16 64 --legacy-at rigged:64
.\.venv\Scripts\python.exe scripts\run_envfx_e5bo_bench.py cpu
.\.venv\Scripts\python.exe scripts\check_envfx_e5bo_pixels.py regression   # 基準 exe は outputs/envfx/e5bo/head（git archive a93291e の viewer をビルド）
.\.venv\Scripts\python.exe scripts\check_envfx_e5bo_pixels.py visual
.\.venv\Scripts\python.exe scripts\summarize_envfx_e5bo.py abba|scale|gates
.\launch_envfx_e5bo_viewer.bat
```

## 13. advisor

- 地点 1（計画確定後）: 呼んだ。助言（ポーズの一致・VFX による穴・深度の polygon offset・サンプル不可の経路・対象定義の固定・スケーリング・矩形のマージン・次点の実測・OFF 経路の画素 0）は全て採用した。
- 地点 3（完了前）: コミット ③ の後に呼ぶ（最終報告に結果を書く）。
