# voxel_base3h_ref 用 付け替え髪型

正式素体 `voxel_base3h_ref` の頭に載せる、付け替え用の髪型パーツ。汎用キャラクリの土台にする。

## 1. 構成

| ファイル | 役割 |
|---|---|
| `configs/hair_base3h_ref_presets.json` | 髪型プリセット（現在 14 種）。形はすべてここの数値で決まる |
| `scripts/build_hair_base3h_ref.py` | プリセットから髪の GLB とカタログを作る |
| `tests/test_hair_base3h_ref.py` | 重なり・顔の前・左右対称・GLB 構造の検査 |

```
python scripts/build_hair_base3h_ref.py                 # outputs/hair_base3h_ref/ に全部
python scripts/build_hair_base3h_ref.py --only hair_bob # 1 種だけ
python -m unittest tests.test_hair_base3h_ref
```

出力: `outputs/hair_base3h_ref/glb/<id>.glb` と `catalog.json`（id・表示名・タグ・ボクセル数・三角形数・bbox）。

## 2. 作り方の決まり

- **座標系は素体と同じ**（70 vox/m、2 vox ブロック）。髪は素体の頭ブロックを 18 近傍で膨らませた殻から切り出すので、頭の形に沿い、素体と重ならない（Z ファイティング 0）。
- 生え際は方位で決める（前 51 / 横 45 / 後ろ 38 ブロック高）。前髪・サイド・後ろ髪・頭の下まで垂れる後ろ髪、付け足し（ポニーテール、ツイン、お団子、三つ編み、トゲ、毛束、アホ毛）を組み合わせる。
- **1 髪型 = スキンなしの静的 GLB 1 個**。原点は Head ボーンのピボット（vox (48,48,74)）。`node.extras.attach_bone = "Head"` を読み、Head ボーンの子として載せる。
- パレットは 256×1・NEAREST。**1〜4 番が髪色ランプ、5〜7 番がアクセント**（髪留め等）。色替えはこの番号の差し替えで行う（既定は栗色・金）。
- 左右非対称の髪型はプリセットに `"asymmetric": true` を付ける（テストが対称性を見ないようになる）。
- 揺れる部分（タグ `sway`）も今は Head に固定。揺れボーン（`Ponytail` ソケット）への分離は未対応。

## 3. 髪型を足すとき

1. `configs/hair_base3h_ref_presets.json` の `presets` に 1 件足す（既存のものをコピーして数値を変えるのが早い）。
2. ビルドしてテストを通す。
3. Khronos 検証 0/0 と、素体と合わせた見た目を確かめる。

## 4. 未確認・未整備

- Khronos `gltf-validator` と `quarter_viewer.exe` での目視は、この追加時点では未実施。
- C++ ビューワーで素体＋髪を合わせて見る仕組み（合成済みスキン GLB を出すか、キャラクリ画面を新素体へ広げるか）は未定。
- 顔パーツが決まったら、前髪の下端（眉の高さ）を合わせ直す。
