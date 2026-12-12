# 3 頭身リファレンス素体 `voxel_base3h_ref`（正式リファレンス）

今後の 3 頭身キャラクター制作の正式リファレンス。4 面図リファレンスシート（正面・左側面・背面・右側面）を再現した、無彩色（ニュートラルクレイ）の素体で、VFX や衣装は含まない。正本は生成コードと骨格・アニメーション定義JSONであり、GLBは再生成可能なビルド成果物。旧リファレンス `humanoid_base3h` は削除せず「レガシー（既存キャラクターの土台）」として残す（後述）。

- ビルダー: `scripts/build_voxel_base3h_ref.py`（numpy / PIL / pygltflib のみの**単体スクリプト**。外部通信・subprocess なし）
- 骨格定義: `configs/voxel_base3h_ref_skeleton.json` / アニメーション定義: `configs/voxel_base3h_ref_animations.json`
- 正本 GLB: `outputs/voxel_base3h_ref/voxel_base3h_ref.glb`（`outputs/` と `*.glb` は gitignore。リポジトリには入れない）
- プレビュー画像: `outputs/voxel_base3h_ref/renders/`（`four_view_sheet.png` 4 面図 / `motion_strip.png` 4 モーション / `lineup_clip{0..3}.png` 旧素体との並び）
- テスト: `tests/test_voxel_base3h_ref.py`

### 現行正本の管理

- 生成コードは造形・生成処理の正本、骨格定義JSONは骨格・ピボット・ソケットの正本、アニメーション定義JSONはモーションの正本。
- GLBは上記ソースから再生成するビルド成果物。過去版GLBは比較検証用の歴史的資産として扱う。
- 基本4モーションは研究PR #6から正式採用した版。新規キャラクターはこの4クリップを利用し、職種固有モーションを別クリップとして追加する。改善作業では[A/B改善ガイド](research/base3h-animation-refinement/README.md)を参照する。
- 4クリップは24fps、Idle 48f loop、Walk 24f loop、Dash 16f loop、Jump 28f one-shot。キーはフレーム0から終端まで密に定義し、生成時に再イージングしない。`skip_ground_compensate: true` のクリップに接地補正を重ねない。
- 現行生成: `python scripts/build_voxel_base3h_ref.py --out-dir outputs/voxel_base3h_ref`。検証生成では別の`--out-dir`を指定する。
- 旧ハッシュ・監査値は当時の記録であり現行GLBの検証値ではない。ランタイム速度追従、Stride Warping、装備付きの全組み合わせは未検証。

## 1. 仕様サマリ

| 項目 | 値 |
| :--- | :--- |
| 受け入れ元 | ユーザー提供パック（作成時の参照コミット `fa7dc82e9843acf573e6255071f39cea0ad4b295` / 2026-12-08） |
| 密度ティア | `70.0 vox/m` 固定（人型標準ティア）。基本ブロック `2×2×2` vox、全高 56 ブロック = `112 vox` |
| グリッド | `96×96×114`（X, Y, Z。Z-up のボクセル空間）。中心 `X=48, Y=48`、接地 `Z=0` |
| GLB 座標系 | Y-up、`+Z` 正面、`Y = 0.0 m` 厳密接地、XZ 中央寄せ（左右完全対称） |
| 実寸 BBox | 幅 `1.006 m` × 高さ `1.600 m` × 奥行 `0.514 m`（`X: ±0.503`, `Z: ±0.257`） |
| 頭身 | 約 2.95（全高 112 vox / 頭部 38 vox） |
| メッシュ | 17,188 頂点 / 8,594 三角形、2D スライス Greedy Meshing、15 プリミティブ（ボーン別・最大 7,152 頂点・全て `uint16`） |
| マテリアル | `NeutralClayPalette`（`256×1` パレット、`NEAREST` + `CLAMP_TO_EDGE`、均質トップライト＋3D 局所 AO 焼込み） |
| スキニング | 16 ボーン剛体バインド（`WEIGHTS_0 = [1,0,0,0]`、共有 `bufferView` `byteStride: 16`、スキンメッシュノードは `scenes[0].nodes` 直下） |
| GLB サイズ | `849,160 bytes` |
| 腕 | A-pose 外開き `30.5°`（肘・手首シーム、C 字親指ノッチの手） |

> 顔・髪・衣装を持たない素体である。旧素体のような `feminine` / `athletic` の体格プロファイルや目（`6×6` 瞳）は無く、体格は 1 種（中立）のみ。

## 2. ボーン階層（16 ボーン + 拡張ソケット）

```
Root
└ Pelvis
  ├ Spine
  │ ├ Head
  │ ├ UpperArm_L → Forearm_L → Hand_L
  │ └ UpperArm_R → Forearm_R → Hand_R
  ├ Thigh_L → Shin_L → Foot_L
  └ Thigh_R → Shin_R → Foot_R
```

`Root` を含めて 16 本（旧ガイドラインの「基本 15 ボーン」は `Root` を除く数え方で、構成は同じ）。ピボット（ボクセル座標 `x, y, z`）は `configs/voxel_base3h_ref_skeleton.json` を正とする。主な値: `Pelvis z=40`、`Spine z=46`、`Head z=74`、`UpperArm_L/R x=62/34, z=63.5`、`Thigh z=34`、`Shin z=22`、`Foot z=8`。

**拡張ソケット**（骨格 `optional_sockets`。GLB のボーンではなく、衣装・武装を載せるときの取り付け基準）:

| ソケット | 親ボーン | ピボット | 用途 |
| :--- | :--- | :--- | :--- |
| `Ponytail` | `Head` | `(48, 66, 96)` | 揺れ物（髪） |
| `Cape` | `Spine` | `(48, 56, 66)` | 揺れ物（マント） |
| `Weapon_R` | `Hand_R` | `(18.01, 47, 36.36)` | 右手の武器グリップ |
| `Offhand_L` | `Hand_L` | `(77.99, 47, 36.36)` | 左手の盾・弓・副武装 |

旧素体にあった `Scabbard` / `Hilt_Sheathed`（腰の鞘）ソケットは、新素体には無い。

### `common_skeleton_humanoid.json` との関係

`configs/common_skeleton_humanoid.json`（標準 20 ボーン＋最大 22。`rig_builder.export_rigged_humanoid()` が使う量産キャラ用）とは**別系統**で、互換を保証しない。

| 項目 | `common_skeleton_humanoid` | `voxel_base3h_ref`（本素体） |
| :--- | :--- | :--- |
| ボーン数 | 20（`Ponytail` / `Cape` で最大 22） | 16（ソケットはボーンに含めない） |
| 胴・首 | `Spine` → `Chest` → `Neck` → `Head` | `Spine` → `Head`（`Chest` / `Neck` なし） |
| 腕の親 | `Chest` | `Spine` |
| 右手の取り付け | ボーン `Weapon_Attach`（`Hand_R` 子） | ソケット `Weapon_R`（`Hand_R` 子） |
| 左手の取り付け | ボーン `Offhand_Attach`（`Hand_L` 子） | ソケット `Offhand_L`（`Hand_L` 子） |
| 共通のボーン名 | `Root` `Pelvis` `Spine` `Head` `UpperArm/Forearm/Hand_{L,R}` `Thigh/Shin/Foot_{L,R}` | 同左（名前は共通） |

量産キャラ（2.0h / 2.5h / 3.0h・旧 4 面図フロー）は引き続き `common_skeleton_humanoid.json` を使う。3 頭身の主要キャラクターは本素体（または旧素体）の 16 ボーン骨格を使う。

## 3. 部位の高さ（vox, `Z`）

ビルダーの実測値（`build_body_voxels()`）。`70 vox/m` で 1 vox = 14.29 mm。

| 部位 | Z 範囲 | 高さ |
| :--- | :---: | :---: |
| `Foot` | `0..7` | 8 |
| `Shin` | `8..23` | 16 |
| `Thigh` | `24..33` | 10 |
| `Pelvis` | `34..45` | 12 |
| `Spine`（胴・肩） | `46..73` | 28 |
| `Head` | `74..111` | 38 |
| 全高 | `0..111` | **112（1.600 m）** |

旧素体（レガシー）の値は `docs/procedural-glb-and-vfx-playbook.md` §1.0 B 表（頭頂 99 vox = 1.41 m、頭 `67..99`）。**新旧は全高・頭部比が異なり、並べると本素体が一回り大きい。** 本素体を土台にする場合の小柄〜大柄の身長帯は未定義（未解決事項。`70 vox/m` を変えずに vox 数で増減する原則は同じ）。

## 4. 収録アニメーション（4 クリップ / 24 fps）

攻撃系は後付け前提のため、素体の基本 4 クリップのみ。全クリップ `extras.loop` 焼込み済み。

| クリップ | フレーム数（尺） | `loop` | 接地 | 特徴 |
| :--- | :---: | :---: | :---: | :--- |
| `Idle` | 48 f（2.00 s） | true | 常時 `Y=0` | 呼吸・重心揺らぎ・微細な膝クッション |
| `Walk` | 24 f（1.00 s） | true | 常時 `Y=0` | 骨盤回旋＋体幹カウンターツイスト＋腕振り |
| `Dash` | 16 f（0.67 s） | true | 滞空期あり | 前傾スプリント（サブフレーム接地補正済み） |
| `Jump` | 28 f（1.17 s） | false | 滞空期あり | 予備屈み → 跳躍 → 着地吸収 → 立ち戻り |

旧素体は `Run`（`Dash` 相当）を持つ。クリップ名が違うので、旧クリップ定義をそのまま共用しない。C++ ビューワーの `--clip N` は GLB のアニメ順（`0=Idle, 1=Walk, 2=Dash, 3=Jump`）。HUD の表示ラベル（"Attack" / "Custom"）はビューワー側の固定表記で、クリップ名とは関係ない。

## 5. 検証結果（本リポジトリでの受け入れ時）

| 項目 | 結果 |
| :--- | :--- |
| Khronos `gltf-validator` | 0 errors / 0 warnings |
| `inspect_glb_deep()` | 法線の単位長誤差 `0.0`、NaN/Inf なし、`cross_bone_merged_triangles = 0`、`non_rigid_vertices = 0` |
| `audit_animation.py`（`--vox-per-meter 70.0 --airborne-clips Jump,Dash --fail-on warning`） | PASS（error 0 / warning 0 / info 1: Idle の `auto_hold` 6.05°）。整数フレームの床沈み込み 0.0 vox、ボーン長ドリフト 0.0 vox |
| 再生成との一致 | 下記 §6 |
| 実機（`quarter_viewer.exe`） | 旧素体と並べて Idle / Walk / Dash / Jump を撮影し目視確認（`outputs/voxel_base3h_ref/renders/lineup_clip*.png`） |

## 6. 再ビルドと正本の扱い

生成コードは造形・生成処理の正本、骨格定義JSONは骨格・ピボット・ソケットの正本、アニメーション定義JSONはモーションの正本とする。過去のGLBは比較検証用の歴史的資産であり、現行仕様の正本ではない。検証目的の再生成は必ず別ディレクトリを指定する。

```powershell
# 検証用の再生成（正本を上書きしない）
.\.venv\Scripts\python.exe scripts\build_voxel_base3h_ref.py --out-dir $env:TEMP\base3h_ref_check

# 旧素体と並べた実機確認
.\viewer\build\quarter_viewer.exe --root . --lineup outputs/voxel_base3h_ref/voxel_base3h_ref.glb,outputs/humanoid_base3h/glb/humanoid_base3h.glb --preserve-scale --clip 0 --anim-frac 0.5 --spacing 1.2 --out outputs\renders\check_base3h_ref.png

# テスト
.\.venv\Scripts\python.exe -m pytest tests\test_voxel_base3h_ref.py
```

旧版の再生成と当時の正本の関係（歴史的な受け入れ実測。現行版の監査値ではない）:
- PNG（パレットテクスチャ）の圧縮バイト以外の全 `bufferView` が**バイト一致**。パレット PNG は**デコード後のピクセルが一致**する。
- そのためファイル全体の `sha256` は一致しない。正本は `22ee8a808a6d466b2016df74df0a7a088ee2bb2ec74c1f9b928339a3893b4d42`、Pillow 13.0.0 / zlib 1.3.1 での再生成は `d976b12a67ceb35a404322464ddd3d0fc480c7a48ba17a9c78689af7f2570fb7`（PNG の zlib 出力が環境で変わるだけ）。`sha256` 一致を合否に使わない。
- `tests/test_voxel_base3h_ref.py::test_regenerated_glb_matches_canonical` が上記の判定（PNG 以外の全バイト＋PNG ピクセル）を行う。正本が無い環境では skip する。
- ビルダーは configs を `<out-dir>/configs/` へ書き出し、リポジトリの `configs/` は更新しない。**リポジトリの `configs/` が正本**で、テスト（`test_configs_match_builder_output`）が一致を確かめる。
- `configs/*.json` は LF 改行。Windows でビルダーを再実行すると `write_text` により出力側は CRLF になるが、内容（JSON）は同一。

## 7. この素体の上にキャラクターを作るとき

現状の本素体は**単体のビルダースクリプト**であり、旧素体の `humanoid_base3h.py` のような「素体の上にパーツを重ねる公開 API（`BlockCanvas` / `build_humanoid_base_parts` 相当）」は**無い**。次を前提にする。

- **土台にするもの**: 骨格 `configs/voxel_base3h_ref_skeleton.json`（ピボット・ボーン名・ソケット）、アニメーション `configs/voxel_base3h_ref_animations.json`（4 クリップ）、ビルダーの `BONES` / `OPTIONAL_SOCKETS` / `build_body_voxels()`（体幹・頭・脚のボクセル）/ `build_arm_local_voxels(side)`（腕）/ `export_glb()`（スキン付き GLB 出力）。いずれも `scripts/build_voxel_base3h_ref.py` から import できる。
- **付けるもの**: 髪・衣装・マント・武装は素体パーツと同じ座標系（グリッド `96×96×114`、`70 vox/m`）で別ボクセルとして作り、親ボーンを決めて同じ剛体スキニング（`WEIGHTS_0 = [1,0,0,0]`）で載せる。取り付け基準は上記ソケット（髪 `Ponytail`、マント `Cape`、右手武器 `Weapon_R`、左手盾・弓 `Offhand_L`）。
- **武器 7 種（剣・槍・斧・弓と矢・杖・魔導書・短剣）と追加の剣 4 本（日本刀・ショーテル・レイピア・七支刀）**: `scripts/build_weapons_base3h_ref.py` が上記ソケットを原点にした GLB を作る。取り付けの向きと目印は [weapons-base3h-ref.md](weapons-base3h-ref.md)。
- **武器・盾は素体から分離する**（AGENTS.md Step 1 の上位ルール）。3D 化用の 4 面図は武器を外した素体とし、武器・盾は単体のスプライト／ボクセルで別に作ってソケットへ付ける。素体の腕・手と武器を癒着させない。
- **守る契約**: 全高は `70 vox/m` を変えない。ボーン境界をまたぐ三角形を作らない（`cross_bone_merged_triangles == 0`）。剛体のみ（`non_rigid_vertices == 0`）。揺れ物（`Ponytail` / `Cape`）は体幹ピークより数フレーム遅らせる（`docs/voxel-asset-guideline.md` §8）。最後に Khronos 0/0・`audit_animation.py`・`quarter_viewer.exe` の目視（AGENTS.md Step 5〜6）を通す。
- **未整備（約束しない）**: 素体へ衣装レイヤーを合成する共通 API、攻撃系クリップ、複数体格プロファイル、本素体用の C++ ビューワー専用設定。必要になった時点で別タスクとして設計する。

## 8. 旧素体 `humanoid_base3h` との位置づけ

| 項目 | 旧 `humanoid_base3h`（レガシー） | 新 `voxel_base3h_ref`（正式リファレンス） |
| :--- | :--- | :--- |
| 位置づけ | 既存キャラクターの土台（剣士・弓兵・魔導士など。`scripts/` の 28 本が `humanoid_base3h` / `humanoid_rig3h` を参照） | 今後の 3 頭身キャラクターの基準 |
| ボーン | 16（`Root` 含む） | 16（`Root` 含む）。名前は共通、ピボット位置は異なる |
| ソケット | `Ponytail` `Cape` `Scabbard` `Hilt_Sheathed` `Weapon_R` `Offhand_L` | `Ponytail` `Cape` `Weapon_R` `Offhand_L` |
| 体格 | `feminine` / `athletic` の 2 種 | 中立 1 種（無彩色の素体） |
| 全高 | 約 100〜106 vox（約 1.41〜1.50 m） | 112 vox（1.600 m） |
| 腕の開き | 約 20° | 30.5° |
| クリップ | `Idle` `Walk` `Run` `Jump` | `Idle` `Walk` `Dash` `Jump` |
| 実装形態 | `humanoid_base3h.py` + `humanoid_rig3h.py`（パーツ API あり） | 単体ビルダー（パーツ API なし） |
| グリッド | `96×96×114` | `96×96×114`（同じ） |

既存キャラクターを新素体へ移行する作業は行っていない。旧素体のコードは当面そのまま使う。
