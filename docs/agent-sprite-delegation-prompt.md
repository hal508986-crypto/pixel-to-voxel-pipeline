# 4面ドット絵スプライト生成・委譲プロンプトテンプレート (`agent-sprite-delegation-prompt.md`)

サブエージェント（GPT / Codex / 他エージェント）へ 3D ボクセル化用の **4面ドット絵（正面・左向き・右向き・背面）** の生成を委譲する際の標準テンプレートです。
出力メタデータ JSON の規約は [configs/four_view_sprite_schema.json](../configs/four_view_sprite_schema.json) に準拠します。

---

## 委譲プロンプト例（コピペ用）

```text
3D ボクセル化パイプライン向けの RPG ドット絵 4面図（Front / Side-Left / Side-Right / Back）を生成してください。

## 仕様規約（configs/four_view_sprite_schema.json / configs/proportion_profiles.json 準拠）
- 頭身プロファイル（いずれか選択）:
  - `2.0h`（2頭身ちび）: 全高 32px / 40×40 透過 RGBA / 足元接地 y=38
  - `2.5h`（2.5頭身デフォルメ）: 全高 40px / 48×48 透過 RGBA / 足元接地 y=46
  - `3.0h`（3頭身スタイリッシュ）: 全高 48px / 56×56 透過 RGBA / 足元接地 y=54
- 武器アーキタイプ（`configs/weapon_animations.json` 準拠）:
  - `sword_slash`（右手剣・斧） / `sword_shield`（右手武器＋左手盾） / `spear_thrust`（右手長槍・水平突き） / `bow_shoot`（左手弓＋背中矢筒・射撃） / `staff_cast`（右手杖・魔法詠唱）
- パレット: クラスごとに 14〜16 色のクリーンなフラット Cel パレット（グラデーション・ノイズ禁止）
- 輪郭線: 外周 1px は `#120A16` (`RGB(18, 10, 22)`)。プレビュー 4面シートの背景は `#CFD8FD` (`RGB(207, 216, 253)`)
- 4面整合性: 全 4 視点で頭頂・肩・腰・足元の Y 座標および武装の左右配置を厳密一致させること
  - `side_left`: 画面左向き / `side_right`: 画面右向き
  - 弓兵 (`bow_shoot`) の弓は左手（`Offhand_Attach`）に垂直配置、重装 (`sword_shield`) の盾も左手配置とすること
```

## 生成対象キャラクター（必要に応じて書き換え）
1. `<class_id>`（例: `heavy` 重装騎士 — 青鋼の羽根兜、左手の大盾、右手の戦鎚、金縁の青マント）
2. ...

## 必須出力（`assets/generated/units/<class_id>/` 配下）
- `<class_id>_4panel.png`: 2×2 配列（左上=front, 右上=side_left, 左下=side_right, 右下=back）を最近傍補間で拡大した検品用シート
- `native_40px_{front,side_left,side_right,back}.png`: 原寸 40×40 透過 RGBA
- `peeled_40px_{front,side_left,side_right,back}.png`: 外周 1px の `#120A16`（透過背景に 8 近傍接触する輪郭）のみを除去し、目や装甲継ぎ目など内部の黒線を保持した 40×40 透過 RGBA
- メタデータ JSON: `configs/four_view_sprite_schema.json` と同じスキーマで各クラスの `palette_rgb`・`views` バウンディングボックス・色数を出力

## 検品ゲート
- 全 PNG を拡大して目視確認し、全高 32px・接地 y=38・背景ハロー 0px・4面破綻なしを確認してから完了報告すること。
```

## なぜこの形式が 3D ボクセル化と相性が良いのか

1. **`peeled_40px_*.png`（外周黒縁ピーリング済み）** を分離しておくことで、3D 化時に正面の黒輪郭が側面（頬など）へ焼き付く汚れを完全に防げる。
2. **`palette_rgb` が厳密な 14〜16 色で JSON 出力される** ため、そのまま Froxel のパレットスロットへ 1:1 転写でき、色滲みや中間色ノイズが発生しない。
3. **全高 32px・接地 y=38 統一** により、複数兵種を量産しても共通 21 ボーン骨格（[configs/common_skeleton_humanoid.json](../configs/common_skeleton_humanoid.json)）と共通アニメーション（[configs/common_animations_humanoid.json](../configs/common_animations_humanoid.json)）がそのまま流用できる。
