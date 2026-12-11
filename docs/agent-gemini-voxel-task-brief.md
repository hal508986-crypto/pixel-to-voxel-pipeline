# Gemini Task 移譲用ブリーフ（コピペ用プロンプト集）

目的: コンテキストを持たない **Web 版 Gemini / Gemini Task（仮想環境・コード実行あり）** へ本リポジトリと参考画像を渡すだけで、既存アセットと **ミリ単位のスケール・ボクセル粒度・Khronos 0/0・軽量 Greedy Meshing・武器/骨格別モーション・8 バケット VFX** まで揃った正アセット級 GLB パックを安定量産するための固定ブリーフ集。

使い方:
1. 下記の該当テンプレート（A: 人型 3 頭身 / B: モンスター・大型ボス / C: 静的プロップ・地形）をコピーする。
2. `[キャラ名 / 役割 / 武装 / 特徴]` だけを埋めて、**本リポジトリの URL（または主要 `docs/`）と参考画像** を添えて Gemini Task へ渡す。
3. 納品された ZIP を展開し、`inspect_glb_deep`（Khronos 0/0）と `quarter_viewer.exe --lineup --preserve-scale` で既存正アセットと横並び検品する。

---

## テンプレート A：人型 3 頭身プレイアブル／NPC（`70 vox/m` 固定）

> 参考イラストが 4 頭身以上であっても、ゲーム内統一感（ミクセル防止）のため **`70 vox/m`・3 頭身基準** へ自動変換させるテンプレート。
>
> **注意（リファレンス素体の更新）**: 正式な 3 頭身リファレンスは `voxel_base3h_ref`（全高 `112 vox ≒ 1.600 m`・頭 `74..111`・16 ボーン＋ソケット `Ponytail` / `Cape` / `Weapon_R` / `Offhand_L`・クリップ `Idle` / `Walk` / `Dash` / `Jump`。[docs/voxel-base3h-ref.md](voxel-base3h-ref.md)）になった。下のテンプレート本文の高さ表記（`頭頂 99 vox`・`92〜110 vox` など）は既存キャラクター（レガシー素体 `humanoid_base3h`）向けの値のまま。新素体を土台にする依頼では、依頼文にこの注意と `voxel-base3h-ref.md` の参照を足すこと。新素体の身長帯（小柄〜大柄）は未定義。

> **正式採用済み基本モーション**: 新規キャラクターは正式configsのIdle/Walk/Dash/Jumpをそのまま基礎として使い、基本動作を無断で再設計しない。剣士・魔導士等の職種固有動作は別クリップとして追加する。骨格・ピボット・ソケットを維持し、骨格定義JSONとモーション定義JSONを各正本とする。GLBは再生成可能な成果物。モーション制作・改善は[A/B品質改善ガイド](research/base3h-animation-refinement/README.md)に従い、再生成コードと構造化データも納品する。

```text
リポジトリ `pixel-to-voxel-pipeline`（https://github.com/hal508986-crypto/pixel-to-voxel-pipeline）の規約
（`README.md` / `AGENTS.md` / `docs/voxel-asset-guideline.md` / `docs/procedural-glb-and-vfx-playbook.md`）を必ず確認し完全準拠したうえで、
添付の参考画像をもとに **ゲーム投入可能な 3D ボクセル GLB＋VFX パック** を Python コード駆動で生成し、1 つの ZIP にまとめてください。

■ 対象キャラクター
- 名前・ID: [例: 009_ARIA / aria_cleric]
- 役割・武装: [例: 聖職者少女 / 右手にクロススタッフ（または剣・槍・弓など）]
- 造形・個性のポイント: [例: 参考画像の髪型・瞳色・衣装・小物・表情（ジト目/笑顔など）を忠実に再現]

■ 厳守すべき技術規約（1 つも漏らさないこと）
1. **密度と 3 頭身プロポーション（ミクセル防止・最重要）**:
   - `VOX_PER_METER = 70.0` を **厳守**（1 vox = 1.43 cm。`55` や `80` など別密度で拡大縮小しない）。
   - 参考画像が 4 頭身以上であっても、Playbook §1.0 の人型 3 頭身基準（キャンバス `96×96×114`、`足 0..10 / 脚 10..34 / 胴 34..66 / 頭 67..99`、頭頂 `99 vox ≒ 1.41 m`、耳・角・帽子込み最大 `~110 vox ≒ 1.57 m`）へ正確に落とし込む。
   - 小柄〜大柄の身長差を付ける場合も `70 vox/m` を維持し、vox 数のみ `92〜110 vox` で調整する。
2. **造形・陰影品質**:
   - 主シルエットは `2-vox` 面取りブロック、目・縁飾り・刃・小物のみ `1-vox` 細部。
   - 後頭部・側面も必ず多段面取りして箱感を消し、3D 局所 AO＋擬似法線（`compute_clean_shading` 相当）をパレットへ焼き込む。
   - パーツ間の重複ゼロ・単一連結・親ボーンとの面接触（`>= 5`）をコード側で事前検証する。
3. **リグ・モーション（24fps・緩急イージング）**:
   - 剛体バインド（`WEIGHTS_0 = [1, 0, 0, 0]`）、ボーン跨ぎ三角形 `0` 件。
   - `Idle`（loop）、`Walk`（loop）、武装に合った固有戦闘クリップ 2 種以上（計 4 クリップ以上、`extras.loop` 焼込み）。
   - 全フレーム FK 検証で「足沈み込みなし」「武器の床貫通なし（`min_z >= 0`）」「胴体貫通なし」「クォータニオン符号連続（180° フリップなし）」を確認する。
4. **glTF 2.0 バイナリ＆Khronos 0 errors / 0 warnings 必須規約**:
   - 座標系: Y-up、`+Z` 正面、`Y = 0.0` 厳密接地、XZ 中央揃え。
   - **ボーン境界厳守の 2D スライス Greedy Meshing** を必須適用（目安: `8,000〜30,000 tris / 0.8〜2.5 MB`）。
   - ボーン別 `uint16` プリミティブ分割（各プリミティブ `<= 65,535` 頂点）。
   - 共有 `WEIGHTS_0` `bufferView` に **`byteStride: 16`** を必ず設定し、スキニング付きメッシュノードは **`scenes[0].nodes` 直下のルートノード** に置く。
   - `256×1` パレットテクスチャへ `NEAREST (9728)` + `CLAMP_TO_EDGE (33071)` サンプラーを焼き込む。`acc.min / max` は `float32` 実測値を丸めずに格納し、全バッファを 4 バイトアラインメントする。
5. **VFX 一式（Playbook §2 準拠）**:
   - キャラの技に合う 3D ボクセル VFX GLB（`24 vox/m`、アニメ付き、Khronos 0/0）1〜2 種。
   - C++ `voxel_vfx.h` 向け 8 バケット（Unlit 5 色＋Lit 3 色）＆2 灯動的ポイントライト定義の `.h` と `.json`。

■ 納品物（1 つの ZIP に同梱）
- `<id>.glb`（本体＋武器）、任意で `<id>_body_only.glb` ＋ `<weapon>.glb`（`Weapon_Attach` ピボット原点）
- `vfx_*.glb`（1〜2 種）＋ `<id>_vfx_preset.h` ＋ `<id>_vfx.json`
- `README_<id>.md`（密度・実寸・三角形数・ボーン一覧・クリップ一覧・セルフ検証結果を記載）
```

---

## テンプレート B：モンスター・四足獣・大型ボス（`70 / 60 / 96 vox/m` ティア選択）

> ドラゴン・神獣狼・ゴーレム・中ボス〜大ボス向け。黒炎竜＆氷狼の検証から確立した **Greedy Meshing・多関節四肢・`Root` リアリング・口内造形** を最初から強制するテンプレート。

```text
リポジトリ `pixel-to-voxel-pipeline`（https://github.com/hal508986-crypto/pixel-to-voxel-pipeline）の規約
（`README.md` / `AGENTS.md` / `docs/voxel-asset-guideline.md` / `docs/procedural-glb-and-vfx-playbook.md`）を必ず確認し完全準拠したうえで、
添付の参考画像をもとに **ゲーム投入可能な 3D ボクセルモンスター／ボス GLB＋VFX パック** を Python コード駆動で生成し、1 つの ZIP にまとめてください。

■ 対象モンスター／ボス
- 名前・ID: [例: storm_griffin / crimson_behemoth]
- 規模・密度ティア選択: [例: 2×2 接地・3×3 級看板ボス → `96 vox/m` ／ 塊感重視の巨兵 → `60 vox/m` ／ 通常〜中型敵 → `70 vox/m`]
- 生態・動きのタイプ: [例: 四足獣 / 常時空中浮遊（全クリップ 0.9〜1.1m 浮遊）/ 二足重量級]
- 特徴・必須アクション: [例: 咆哮・ブレス・前脚薙ぎ払い・飛びかかり・尻尾叩きつけ]

■ 厳守すべき技術規約（1 つも漏らさないこと）
1. **密度ティア＆サイズ**:
   - Playbook §1.0 のティア（`70` / `60` / `96 vox/m`）から指定値のみを使用（中途半端な密度は禁止）。
   - 接地 `Y = 0.0`、`+Z` 正面、XZ 中央揃え（常時浮遊生物のみ、レスト最下点 `z=0` のまま全クリップ・全キーの主胴ボーンへ常時浮遊 Z オフセットを焼き込み、FK 最下点 `>= 0.85 m` を保証）。
2. **造形・シルエット**:
   - 楕円体の丸塊にせず、`2-vox` 面取り・尖った毛束／鱗／甲殻・独立した多尾や角でシャープなシルエットを作る。
   - 翼膜・旗・薄板はモアレ防止のため極力 `2 vox` 厚み。
   - 独立 `Jaw`（下顎）を持つ場合は、**口内（赤・ピンク・発光色）と牙を必ず造形**し、咆哮時に白い断面が露出しないようにする。
   - 3D 局所 AO＋擬似法線をパレットへ焼き込む（必要なら `256×1` 自発光 `emissiveTexture` も併用可）。
3. **多関節リグ＆迫力ある全身連動モーション（24fps）**:
   - **攻撃に使う四肢は 1 ボーン棒にせず必ず 2〜3 関節（`UpperLeg → ForeLeg → Paw/Claw` 等）へ分割**する。
   - 近接攻撃クリップでは四肢だけ動かさず、**`Root` の後傾立ち上がり（リアリング）／沈み込み＋`Chest` 捻り＋翼・尻尾のカウンターバランス**を全身連動させ、`ease_out`（溜め）→ `snap`（一閃）→ 残心の緩急を付ける。
   - 4〜6 クリップ（例: `Idle`, `Walk/Fly`, 近接攻撃 1〜2 種, ブレス/遠距離, `Roar/Howl`、`extras.loop` 焼込み）。
4. **glTF 2.0 バイナリ＆軽量化（Khronos 0 errors / 0 warnings 必須）**:
   - **ボーン境界厳守の 2D スライス Greedy Meshing を必須適用**（3×3 大型ボスでも **`3〜8 万 tris / 2〜5 MB` 以内** を目標）。
   - ボーン別 `uint16` プリミティブ分割（各 `<= 65,535` 頂点）、剛体バインド（`WEIGHTS_0 = [1,0,0,0]`）、ボーン跨ぎ三角形 `0` 件。
   - 共有 `WEIGHTS_0` `bufferView` に **`byteStride: 16`** を設定し、スキニング付きメッシュノードは **`scenes[0].nodes` 直下のルートノード** に配置。
   - `NEAREST (9728)` + `CLAMP_TO_EDGE (33071)` サンプラー焼込み、4 バイトアラインメント、`acc.min / max` の厳密 `float32` 格納。
5. **VFX 一式（Playbook §2 準拠）**:
   - 技ごとの 3D ボクセル VFX GLB（`24 vox/m`、Khronos 0/0）または C++ 8 バケット（Unlit 5 色＋Lit 3 色）＆2 灯動的ライト定義（`.h` ＋ `.json`、`Head` / `Paw` ボーン基準ローカル原点付き）。

■ 納品物（1 つの ZIP に同梱）
- `<id>.glb`（本体）、`vfx/*.glb`（該当時）、`vfx/<id>_vfx_preset.h`、`vfx/<id>_vfx.json`
- `scripts/build_<id>.py`（再現・改変用ビルドスクリプト）、`README_<id>.md`
```

---

## テンプレート C：静的プロップ・地形・建築タイル（`24 vox/m` 基準）

```text
リポジトリ `pixel-to-voxel-pipeline`（https://github.com/hal508986-crypto/pixel-to-voxel-pipeline）の規約
（`docs/voxel-asset-guideline.md` / `docs/procedural-glb-and-vfx-playbook.md`）を必ず確認し完全準拠したうえで、
添付の参考画像をもとに **SRPG 戦場マップ用の静的ボクセル GLB セット** を Python コード駆動で生成し、1 つの ZIP にまとめてください。

■ 対象アセット
- テーマ・種類一覧: [例: 氷の神殿タイル 6 種（床・階段・柱・祭壇・氷晶・壊れた石壁）]
- フットプリント: [例: 基本 1×1 マス = 1.0m（24 vox）、祭壇のみ 2×2 マス = 2.0m（48 vox）]

■ 厳守すべき技術規約
1. 密度: **`24 vox/m`**（1 マス = 1.0 m。精密彫像のみ `48 vox/m` で実寸 1.0 m に正規化）。
2. 接地規約: プロップは最下点 `Y = 0.0`、歩行可能床タイルは **天面 `Y = 0.0`**（厚みは `-0.5..0.0`）。タイル中心を XZ 原点 `(0, 0)` とする。
3. 2D スライス Greedy Meshing 必須、3D 局所 AO パレット焼込み、`NEAREST + CLAMP_TO_EDGE` サンプラー、全プリミティブ `uint16`、**Khronos glTF-Validator 0 errors / 0 warnings**。
```

---

## 受領後のローカル検品ワンライナー（受け入れゲート）

ZIP を受け取ったら、以下の 2 ステップで正アセット昇格可否を 1 分以内に判定できる：

1. **Khronos 0/0・密度・剛体バインド一括検証**:
   ```powershell
   .\.venv\Scripts\python.exe -c "import sys, pathlib; sys.path.insert(0,'scripts'); from run_phase6_mesh_opt import inspect_glb_deep; print(inspect_glb_deep(pathlib.Path(r'<展開先\model.glb>').resolve()))"
   ```
2. **既存正アセットとの `--preserve-scale` 横並び C++ 実機撮影**:
   ```powershell
   .\viewer\build\quarter_viewer.exe --lineup "outputs\ibuki_v2\glb\ibuki_v2.glb,<展開先\model.glb>,outputs\hilde\glb\hilde.glb" --preserve-scale --clip 0 --anim-frac 0.0 --cam-yaw 25 --cam-pitch 20 --spacing 1.15 --out outputs\_experimental\ab_tests\check_new_asset.png
   ```
   - 確認項目: ① `khronos_errors == 0 && khronos_warnings == 0` ② ミクセル感（粒サイズズレ）がないか ③ 接地 `Y = 0.0` ④ 攻撃ピークで武器・四肢・口内が破綻していないか。
   - 動きだけ微調整したい場合は `tools\launch_anim_editor.bat`（ローカル日本語アニメエディタ）で即修正可能。
