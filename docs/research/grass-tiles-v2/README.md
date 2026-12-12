# 草原タイル v2（初期の草原タイルの作り直し）

2026-12-11。基準リビジョン `73bfb56`。初期の `tile_grass_plain` / `tile_grass_flowers` / `tile_meadow_h1`（`srpg_terrain_builder.py`, 2026-12-05）は残し、新 ID `*_v2` を追加した。生成は `scripts/procedural_grass_tiles.py`、ビルドは `scripts/build_srpg_grass_v2.py`、テストは `tests/test_procedural_grass_tiles.py`。

## 1. 先に固定した評価基準

座標契約は初期版と同じ（24×24 vox = 1.0 m、土台 12 vox = 0.5 m、歩行面 Y=0.0、`top_z_vox=12`）。機械判定はテスト、見た目は同じ描画条件で初期版と並べて判定する。

| # | 基準 | 判定方法 |
|---|---|---|
| R1 | 同じタイルを並べても継ぎ目・格子が見えない。外周に暗い縁取りを作らない | 模様は 24 周期ノイズのみ（周期性テスト）。外周 1 vox と内側の平均輝度差 < 8 % |
| R2 | 上面は 1 vox ごとの砂嵐ではなく、まとまった明暗パッチ。草色 4 階調以上 | 上面の同色の平均連続長 ≥ 2.0 vox |
| R3 | 歩行面の上に草の房があり、シルエットに凹凸がある。ただし中央の歩行帯（半径 5 vox）は 1 vox 以下で疎 | 飾りボクセル数・高さ・中央帯の上限 |
| R4 | 歩行面まで空洞なし、全ボクセルが接地・連結、飾りは 2 vox（8 cm）まで | 形状テスト |
| R5 | 側面に「長さ不揃いの草の垂れ → 根 → 土 3 層 → 小石の塊」 | 側面の色・垂れ長さテスト |
| R6 | 平地の変種と花タイルを混ぜても継ぎ目なし | 外周 2 vox と側面が完全一致 |
| R7 | EnvFX の風（grass sidecar）がそのまま効く | 草色だけを暗→明の順に 2〜6 色、全色がタイルに存在、花・土・石は含めない |
| R8 | 三角形数の予算 | 色をまたいで結合する Greedy Meshing の見積もりで 900 以下／タイル |

## 2. 作ったもの

| ID | 内容 | 置き換え候補 |
|---|---|---|
| `tile_grass_plain_v2` / `_v2b` / `_v2c` | 低地の草原。外周 2 vox と側面は共通、内側の明暗と房だけ違う 3 変種（並べたときの繰り返し対策） | `tile_grass_plain` |
| `tile_grass_flowers_v2` | plain と同じ土台に、種類ごとにまとまった花の群生（デイジー・黄・ピンク・青） | `tile_grass_flowers` |
| `tile_meadow_h1_v2` | 高地の草原。明るい黄緑、根元を 1 段暗くした低い房、枯れ草、クローバー、地面から覗く石 | `tile_meadow_h1` |

変種（2026-12-12 追加、8 種）。外周 2 vox と側面は平地 a と同じなので、どれを隣に置いても継ぎ目は変わらない。飾りは内側（x, y = 3〜20）だけ、歩く真ん中は空ける。

| ID | 内容（土台） | 三角形 |
|---|---|---:|
| `tile_grass_plain_v2d` / `_v2e` / `_v2f` | 平地の明暗違い（seed 4171 / 4141 / 4191） | 352 / 314 / 314 |
| `tile_grass_clover_v2` | クローバーの群れ 3 つと白い花（e） | 482 |
| `tile_grass_pebbles_v2` | 小石 5 個と影（f） | 322 |
| `tile_grass_bare_v2` | 小さな土の見え（天面の 1 割未満）とふちの房（b） | 346 |
| `tile_grass_dry_v2` | 枯れ草の房 6 つと倒れた葉（c） | 416 |
| `tile_grass_flowers_v2b` | 1 輪ずつ散った花（d） | 534 |

- 新しい色は足していない（花・土・石は既存の色）。天面の 9 割超が草の 5 色なので、grass sidecar の風はそのまま流れる。
- 高台の草原にも同じ 8 種の高台版 `tile_plateau_*` を足した（水辺タイル v2 は計 177）。
- 地図への並べ方は `water_autotile.pick_grass`（[遮蔽物 v2 の 2 章](../cover-props-v2/README.md)）。一覧は `--preview-only` の `grass_variants.png`。

EnvFX sidecar は `configs/envfx/<ID>.envfx.json`（grass、暗→明の 5 階調）。共通の色名（`grass_dk` など）は `SRPG_PALETTE` と同じ RGB にし、既存の木・道タイルと色を揃えた。

## 3. 使った知見

- 24 vox/tile・数式で 3D を直接積む・面ごとに 3 階調以上・平らな面を作らない（`voxel-asset-guideline.md` §1〜§4）
- 周期境界で隣と繋がる模様（`voxel-quality-findings.md` §4 の溶岩の Voronoi と同じ考え方を値ノイズに適用）
- 局所 AO の焼き込み（§8-5）を房の周りの接地陰として簡略化
- EnvFX grass の仕組み（`voxel_lit.fs` の `grassColor`）: パレット順に 1 段ずらすので、草色を輝度順に並べる
- 評価基準を先に固定 → 作る → 測る → 並べて見る（`docs/research/base3h-animation-refinement` の A/B ループ）

## 4. 結果（`build_srpg_grass_v2.py --preview-only` の `metrics.json`）

| 指標 | 初期 plain | v2 plain a/b/c | 初期 flowers | v2 flowers | 初期 meadow | v2 meadow |
|---|---:|---:|---:|---:|---:|---:|
| 上面の色数 | 3 | 5 | 6 | 5 | 3 | 6 |
| 上面の平均連続長 (vox) | 1.83 | 2.65 / 2.42 / 2.38 | 1.79 | 2.53 | 1.95 | 2.40 |
| 外周 1 vox の輝度差 | −19.4 % | +1.7 / +4.2 / −3.0 % | −20.2 % | +2.4 % | −15.9 % | +7.0 % |
| 歩行面より上のボクセル | 0 | 33 | 3 | 68 | 0 | 53 |
| 三角形見積もり（色ごとに結合） | 1,998 | 1,182〜1,240 | 2,040 | 1,486 | 1,932 | 1,304 |
| 三角形見積もり（色をまたいで結合） | 12 | 314 | 58 | 542 | 12 | 438 |

三角形数は自前の Greedy Meshing による見積もりで、Froxel の実数ではない。Froxel の ColorAtlas が色をまたいで面を結合するなら初期版は 1 タイル 12 三角形で、v2 は 26〜45 倍に増える（30×30 の全マスが v2 なら約 30〜50 万三角形増）。色ごとに結合するなら逆に減る。実数は Windows で `build_srpg_grass_v2.py` を実行し、マニフェストの `triangles` で確認すること。

比較画像（`outputs/srpg_grass_v2/previews/`）: `compare_tiles.png`（1 枚と 3×3）、`compare_field_4x4.png`（混ぜて並べた 4×4）、各タイルの拡大。描画は `scripts/voxel_iso_preview.py` の簡易クォータービュー（面ごとの固定明度＋外周輪郭）で、実機の Cel ライティング・輪郭・EnvFX の風は再現していない。

## 5. 未確認・残課題

- **Froxel 書き出し・Khronos 検証・`quarter_viewer.exe` の実機撮影は未実施**（作業環境が Linux で、Froxel・gltf-validator・C++ ビューワーが無かった）。GLB はこのスクリプトで Windows から生成する。
- EnvFX の風は §6 の数値参照による簡易プレビューのみ。実機（`capture_grass_v2_wind.py`）では未撮影。sidecar はスキーマ検証のみ。
- 三角形数の実測と、field60 の性能測定（E5b-2 と同じ条件）は未実施。房を減らす場合は `density` / `tall` を下げる。
- meadow は変種が 1 種のみで、3×3 では枯れ草・クローバーの繰り返しが見える。
- 独立レビュー（別エージェント・人間の目視）は未実施。
- 既存マップ（`build_srpg_field_30x30.py` など）はまだ初期版を参照している。差し替えは採用判断の後に別の変更で行う。

## 6. 風（E5b-2 の草の風を v2 に適用）

リポジトリの草の風は、E5b-2 で承認された「既存パレット内で明暗帯を動かす」方式（`voxel_lit.fs` の `grassColor`、`material_class: grass`）。v2 は §2 の sidecar でこの方式にそのまま乗る。viewer は GLB の隣、なければ `configs/envfx/<GLB の stem>.envfx.json` を読むので、v2 の GLB を置けば追加設定なしで風が効く。

- `scripts/grass_wind_preview.py`: `grassColor()` と `envfx_wind.h` の `WindFrame::Set()` の数値参照（`wind_motion` / `grass_wind_shift` / `apply_wind`）と、初期版と v2 を同じ風で並べた簡易 GIF（`outputs/srpg_grass_v2/previews/wind/`）。面の中心 1 点で判定し、`fwidth` による遠景の打ち切りは近景として省略。
- `scripts/capture_grass_v2_wind.py`: E5b-2 の草の撮影（`capture_envfx_grass_e5b2.py`）と同じカメラ・風速で、初期版と v2 を `quarter_viewer.exe` で撮る（Windows 専用、未実行）。
- `tests/test_grass_wind_preview.py`: 参照式がシェーダーの式・しきい値と一致、端のクランプ、花・枯れ草・土・石が動かないこと、v2 全タイルで風が見える量あること。

簡易プレビューの指標（風速 8、36 フレーム、1 タイル）:

| 指標 | 初期 plain / flowers / meadow | v2 plain a/b/c / flowers / meadow |
|---|---:|---:|
| 天面のうち風で色が変わる割合 | 69 / 68 / 70 % | 75 / 74 / 76 / 72 / 78 % |
| 1 段ずれたときの輝度差（平均） | 32.4 / 32.4 / 34.2 | 28.9 / 28.6 / 29.4 / 28.8 / 31.4 |

5 階調にしたぶん 1 段の輝度差は初期版より約 1 割小さく、風の帯は少し穏やかに見える。帯の波長は約 2.6 m で、初期版では帯がタイル全体を一色に塗り替えるのに対し、v2 では明暗パッチと房の形が帯の中でも残る。花・枯れ草・土・石はパレット外なので動かない。

房や花を形ごと揺らす案（麦と同じ `foliage` の頂点変位）は採らなかった。sidecar は 1 つの `material_class` しか持てないので明暗帯の風が消えること、房は高さ 1〜2 vox（4〜8 cm）で麦の設定（根元から 0.29 m で効き始める）ではほぼ動かないこと、草は全マスに敷くため頂点変位の負荷がそのまま増えること（E5b-2 で草＋麦が既に +0.5 ms 予算を超過）が理由。

### 6-1. 風向き（8 方向）

風向きは viewer 全体で 1 つの yaw で決まり、草の明暗帯はその向きへ流れる（`grassWind.xy = (cos yaw, sin yaw)`）。指定は `quarter_viewer.exe --wind-dir <度>`（-360〜360）か、シーンの天候設定の `wind_yaw`（時間で補間される）。CLI の指定が天候より優先。既定は 25°。世界は +X = 東、+Z = 南なので、yaw 0 = 東へ、90 = 南へ、180 = 西へ、270 = 北へ吹く。8 方向は 45° 刻みで、角度は任意の値も使える。

| 吹いていく向き | E | SE | S | SW | W | NW | N | NE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| yaw（度） | 0 | 45 | 90 | 135 | 180 | 225 | 270 | 315 |

気象の「〇風」は吹いてくる向きなので逆になる（東へ吹く = 西風）。

- 簡易プレビュー: `python scripts/grass_wind_preview.py --directions` で 8 方向それぞれの GIF と、時計回りに並べた一覧 `wind_v2_8_directions.gif`（右上の矢印が吹いていく向き）。
- 実機撮影: `capture_grass_v2_wind.py --eight`（v2 を 8 方向で撮る）、`--wind-dir <度>`（初期版との比較を指定方向で）。未実行。
- 負荷: 向きはシェーダーに渡す uniform の値だけなので、どの方向でも描画コストは同じ。
- 制約: 1 シーンに風向きは 1 つ。マスごと・タイルごとに別の向きにはできない（そうするには viewer 側でタイルごとに風を渡す改修が要る）。草の明暗帯はタイルの向きに依存しないので、8 方向どれでもタイルを作り直す必要はない。
