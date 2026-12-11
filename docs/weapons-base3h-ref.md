# 素体 `voxel_base3h_ref` 用の武器 7 種

3 頭身の正式素体 `voxel_base3h_ref` の手に付ける武器パーツ。剣・槍・斧・弓（＋矢）・杖・魔導書・短剣を、
素体と同じ `70 vox/m` のボクセルで数式的に組み、1 本ずつ GLB にする。
このあと素体に攻撃・構えなどのモーションを足すための「持たせる側の正本」として、取り付け位置と目印（マーカー）を固定するのが目的。

## 1. 生成と出力

```bash
python scripts/build_weapons_base3h_ref.py --out-dir outputs/weapons_base3h_ref
python -m unittest tests.test_weapons_base3h_ref
```

- 設定: `configs/weapons_base3h_ref.json`（寸法は vox 単位。長さ・幅・ガードなどはここで変える）
- 出力: `<out-dir>/glb/<id>.glb`（8 本）と `<out-dir>/catalog.json`（寸法・ボクセル数・三角形数・目印の一覧）

| id | 名前 | 付ける所 | 持ち方 | 想定 `weapon_style` | 長さ |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `weapon_sword` | 片手剣 | 右手 `Weapon_R` | 片手 | `sword_slash` | 0.74 m |
| `weapon_spear` | 槍 | 右手 `Weapon_R` | 両手（左手は `Grip_Sub`） | `spear_thrust` | 1.63 m |
| `weapon_axe` | 斧 | 右手 `Weapon_R` | 片手 | `sword_slash` | 0.94 m |
| `weapon_bow` | 弓 | 左手 `Offhand_L` | 弓 | `bow_shoot` | 1.09 m |
| `weapon_arrow` | 矢（弓の相方） | 右手 `Weapon_R` | 片手 | `bow_shoot` | 0.67 m |
| `weapon_staff` | 杖 | 右手 `Weapon_R` | 片手（両手時は `Grip_Sub`） | `staff_cast` | 1.59 m |
| `weapon_tome` | 魔導書 | 左手 `Offhand_L` | 片手 | `staff_cast` | 0.26 m |
| `weapon_dagger` | 短剣 | 右手 `Weapon_R` | 片手 | `sword_slash` | 0.40 m |

**弓矢は弓を左手、矢を右手に持つ**。弓は `Offhand_L`（`Hand_L`）、矢は `Weapon_R`（`Hand_R`）の別 GLB で、矢の原点は矢筈（`Nock`）。
矢を弓に番えた 1 つの部品にはしない。射るときは右手を動かして、矢の原点を弓の `String_Nock` に合わせる。
確認用の構え（素体のボーンのローカル回転 XYZ、ラジアン。体幹は回さない）を参考に置く。骨格から数値で合わせたもので、矢筈と弦の差は約 2 cm、矢は弓の正面へほぼ水平。

| ボーン | X | Y | Z |
| :--- | ---: | ---: | ---: |
| `UpperArm_L` | -0.981 | 0.107 | -1.513 |
| `Forearm_L` | 0.064 | -0.599 | 1.435 |
| `UpperArm_R` | -0.773 | -0.804 | 1.347 |
| `Forearm_R` | 0.810 | -0.610 | 0.672 |

斧・短剣・魔導書に専用の `weapon_style` はまだ無いので、近いものを仮に当てている（`configs/weapon_animations.json` は変更していない）。

## 2. 取り付けの契約

- **原点 = ソケットのピボット**。GLB を手のボーン（`Hand_R` / `Hand_L`）の子にし、平行移動 `extras.socket_offset_m`（ソケット − 手のピボット）だけ与える。**回転は不要**（素体のボーンはレストで回転を持たないため）。
- **向き**: 武器の長軸 = glTF `+Z`（切っ先・穂先・杖頭が `+Z`）、`+Y` = 上（弓の弦側）、刃・斧の刃・本の背は `-Y`。持ち手は素体の手の握り穴（手のローカル前後方向、2×2 vox）を通る。レストでは武器が前を向き、腕を前へ上げると立ち上がる。
- **メッシュ**: スキン無しの静的メッシュ、Greedy Meshing、256×1 パレット（NEAREST）。1 本の GLB にまとめるときは、頂点を手のボーンへ `WEIGHTS_0 = [1,0,0,0]` で載せれば同じ結果になる（剛体のみ・ボーン境界またぎ無しの契約を守る）。
- **パレット**: 25 色を名前付きで共有（`extras.palette_slots`）。金属は 1〜4 番なので、そこを差し替えれば鋼・黒鉄・ミスリル・赤銅などに色替えできる。
- **目印（マーカー）**: GLB の子ノードと `extras.markers` の両方に入る。モーション側はこれを使う。

| 目印 | 武器 | 用途 |
| :--- | :--- | :--- |
| `Tip` | 剣・短剣・槍・斧・杖・矢 | 先端（切っ先・穂先・斧頭の上端）。斬撃・突きの軌跡、当たり判定 |
| `Edge` | 斧 | 斧刃の中心 |
| `Grip_Sub` | 槍・斧・杖 | 両手持ちのときの左手の位置（IK の目標） |
| `Cast_Point` | 杖・魔導書 | 魔法エフェクトの発生点 |
| `String_Nock` / `Arrow_Rest` / `Limb_Top` / `Limb_Bottom` | 弓 | 弦を引く位置・矢を置く位置・弓の両端（弦を引く変形用） |
| `Nock` | 矢 | 矢筈（原点と同じ）。番えるときに `String_Nock` へ合わせる |

## 3. テスト（`tests/test_weapons_base3h_ref.py`）

11 件。全種そろっているか、GLB の構造と extras、`socket_offset_m` が骨格 JSON と一致するか、目印がジオメトリの上にあるか、
持ち手が手の握り穴（2×2）に収まり手の箱を突き抜けないか、レストポーズで体と床にめり込まないか、左右対称、弓の弦が `+Y` 側か、弓が左手で矢が右手か、パレット番号が定義済みか、を見る。

## 4. 未確認・これから

- Khronos glTF Validator と `quarter_viewer.exe` での目視は未実施（AGENTS.md Step 5〜6 は持ち越し）。
- 攻撃・構えのクリップは無い。弦を引く変形（弓のボーン化）も未定。
- 斧・短剣・魔導書用の `weapon_style` を足すかは、モーション設計のときに決める。
