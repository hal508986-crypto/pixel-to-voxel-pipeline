# voxel_base3h_ref 用 付け替え髪型

正式素体 `voxel_base3h_ref` の頭に載せる、付け替え用の髪型パーツ。汎用キャラクリの土台にする。

## 1. 構成

| ファイル | 役割 |
|---|---|
| `configs/hair_base3h_ref_presets.json` | 髪型プリセット（現在 22 種）。形はすべてここの数値で決まる |
| `scripts/build_hair_base3h_ref.py` | プリセットから髪の GLB とカタログを作る |
| `tests/test_hair_base3h_ref.py` | 重なり・顔の前・左右対称・後ろ髪の連続・GLB 構造・揺れボーン（剛体・境界）・揺れクリップの検査 |

```
python scripts/build_hair_base3h_ref.py                 # outputs/hair_base3h_ref/ に全部
python scripts/build_hair_base3h_ref.py --only hair_bob # 1 種だけ
python -m unittest tests.test_hair_base3h_ref
```

出力: `outputs/hair_base3h_ref/glb/<id>.glb` と `catalog.json`（id・表示名・タグ・ボクセル数・三角形数・bbox・揺れボーン名・クリップ名）。

## 2. 作り方の決まり

- **座標系は素体と同じ**（70 vox/m、2 vox ブロック）。髪は素体の頭ブロックを 18 近傍で膨らませた殻から切り出すので、頭の形に沿い、素体と重ならない（Z ファイティング 0）。
- 生え際は方位で決める（前 51 / 横 45 / 後ろ 38 ブロック高）。前髪・サイド・後ろ髪・頭の下まで垂れる後ろ髪、付け足し（ポニーテール、サイドテール、ツイン、縦ロール、お団子、三つ編み、おさげ、触覚、トゲ、毛束、アホ毛）を組み合わせる。
- **後ろ髪の下端が bz 38 より下の髪型（ボブ・流し前髪・ウルフ・ロング・姫カット・ミディアム・ハーフアップ）は「落ちる後ろ髪」**。頭の後ろでいちばん張った輪郭から下へまっすぐ落とし、首の後ろを埋め、頭より下では 5 ブロックかけて背中に沿わせる（`_add_back_fall`）。毛先は `back.jagged`（段）/ `back.tip: "blunt"`（ぱっつん）/ 既定の U 字。
- **1 髪型 = GLB 1 個**。原点は Head ボーンのピボット（vox (48,48,74)）。`nodes[0].extras.attach_bone = "Head"` を読み、Head ボーンの子として載せる。揺れ物の無い髪型はスキンなしの静的メッシュ。
- パレットは 256×1・NEAREST。**1〜4 番が髪色ランプ、5〜7 番がアクセント**（髪留め等）。色替えはこの番号の差し替えで行う（既定は栗色・金）。
- **外ハネ**: プリセットに `"flip": n` を付けると、横髪・後ろ髪の下 2 段を外へ n ブロック押し出す（`_add_flip`、外ハネボブ）。
- 左右非対称の髪型はプリセットに `"asymmetric": true` を付ける（テストが対称性を見ないようになる）。
- **揺れボーン**: 揺れる房（`ponytail` / `side_tail` / `twintails` / `drills` / `braid` / `twin_braids`）は、房ごとに中心線に沿って 3 本のボーン（`Hair_Tail_0..2`、ツインは `Hair_Tail_L_*` / `Hair_Tail_R_*`、縦ロールは `Hair_Drill_L_*` / `_R_*`、三つ編みは `Hair_Braid_*`、おさげは `Hair_Braid_L_*` / `_R_*`）に分け、`Hair_Root`（`nodes[0]`）の下に連ねた剛体スキン（`WEIGHTS_0 = [1,0,0,0]`、ボーンごとに別々に Greedy Meshing するので `cross_bone_merged_triangles == 0`）で出す。根元 15% と結び目は `Hair_Root` に固定。高いポニーテールの根元は素体の `Ponytail` ソケットとほぼ同じ位置。
- **揺れのクリップ**: 素体と同じ名前の `Idle` / `Walk` / `Dash` / `Jump` を GLB に焼き込む。素体ビルダーと同じ手順（キー補間 → 接地補正）で Head の動きを出し、バネ（根元 2.4 Hz → 毛先 1.7 Hz、減衰 0.32）で追従させるので、揺れのピークは体幹のピークより数フレーム遅れる（`docs/voxel-asset-guideline.md` §8）。1 関節 32° まで。ループクリップは端を一致させ、`Jump` は静止姿勢で始まり静止姿勢で終わる。実行時は素体のクリップと同名の髪クリップを同時に再生する。

## 3. 髪型を足すとき

付け足し（`extras`）の種類: `ponytail`（`hang` で襟足から下へ）、`side_tail`（`anchor` の x の符号の側に 1 本）、`twintails`、`drills`（縦ロール、`turns` で巻き数）、`braid`、`twin_braids`、`buns`、`side_locks`（顔の横に垂れる触覚、頭に固定）、`spikes`、`tufts`、`ahoge`。

1. `configs/hair_base3h_ref_presets.json` の `presets` に 1 件足す（既存のものをコピーして数値を変えるのが早い）。
2. ビルドしてテストを通す。
3. Khronos 検証 0/0 と、素体と合わせた見た目を確かめる。

## 4. 未確認・未整備

- Khronos `gltf-validator` と `quarter_viewer.exe` での目視は、この追加時点では未実施。
- C++ ビューワーで素体＋髪を合わせて見る仕組み（合成済みスキン GLB を出すか、キャラクリ画面を新素体へ広げるか）は未定。
- 顔パーツが決まったら、前髪の下端（眉の高さ）を合わせ直す。
- 長い後ろ髪は Head に固定なので、背骨が大きく曲がるクリップや腕を後ろへ振る姿勢では、背中・腕と少し重なることがある。目視で気になる場合は後ろ髪にも揺れボーン（または Spine 追従）を足す。
- 揺れで垂れた三つ編み・ローポニーが背中へ入り込まないかは、ビューワーで目視する。
