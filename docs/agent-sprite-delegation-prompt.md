# 4面ドット絵スプライト生成・委譲プロンプトテンプレート (`agent-sprite-delegation-prompt.md`)

サブエージェント（GPT / Codex / 他エージェント）へ 3D ボクセル化用の **4面ドット絵（正面・左向き・右向き・背面）** の生成を委譲する際の標準テンプレートです。
出力メタデータ JSON の規約は [configs/four_view_sprite_schema.json](../configs/four_view_sprite_schema.json) に準拠します。

---

## 委譲プロンプト例（コピペ用）

```text
3D ボクセル化パイプライン向けの RPG ドット絵 4面図（Front / Side-Left / Side-Right / Back）を生成してください。

## 仕様規約（configs/four_view_sprite_schema.json v3 / configs/proportion_profiles.json 準拠）
- **最上位ルール（必須）— キャラ素体と武器の分離**:
  - 3D ボクセル化用の 4面図（`body_views`: `body_peeled_*`）は **必ず武器を外した素体（軽い A-Pose、両腕・両脚に 1〜2px 以上の明確な隙間）** で作成すること。
  - 武器・盾は **必ず単体スプライト（`weapon`: `weapon_peeled_front.png`、垂直縦置き＋グリップ座標 `grip_xy`）** として別出力すること。
  - 武装込み 4面図（`views` / `*_4panel.png`）は見た目確認の検品プレビュー用とし、3D 化には直接使わない。
  - 側面図（`side_left` / `side_right`）は **直立 1 軸**（脚を前後に開かず、腕を背中側へ突き出さない）で描くこと。
- 頭身プロファイル＆推奨キャンバス（いずれか選択）:
  - `2.0h`（2頭身ちび・量産モブ向け）: 40×40 透過 RGBA / 身長 32px / 足元接地 y=38
  - `2.5h`（2.5頭身デフォルメ・主力キャラ推奨）: **64×64 透過 RGBA** / 本体 ~46〜48px（角・兜余白込み） / 足元接地 y=60（※軽量版は 48×48 も可）
  - `3.0h`（3頭身スタイリッシュ）: **64×64 透過 RGBA**（高精細検証用は最大 128×128） / 本体 ~54px / 足元接地 y=60
- 武器アーキタイプ（`configs/weapon_animations.json` 準拠）:
  - `sword_slash`（右手剣・斧） / `sword_shield`（右手武器＋左手盾） / `spear_thrust`（右手長槍・水平突き） / `bow_shoot`（左手弓＋背中矢筒・射撃） / `staff_cast`（右手杖・魔法詠唱）
- パレット: クラスごとに 14〜16 色のクリーンなフラット Cel パレット（グラデーション・ノイズ禁止）
- 輪郭線: 外周 1px は `#120A16` (`RGB(18, 10, 22)`)。黒髪・黒衣装には `#120A16` と明確に別色のダークチャコール（例 `[34, 30, 42]`）を使い、ピーリング時に欠けないようにすること。プレビュー背景は `#CFD8FD` (`RGB(207, 216, 253)`)
- 4面整合性: 全 4 視点で頭頂・肩・腰・足元の Y 座標および武装の左右配置を厳密一致させること
  - `side_left`: 画面左向き（キャラ左半身が見える） / `side_right`: 画面右向き（キャラ右半身が見える）
  - 弓兵 (`bow_shoot`) の弓は左手（`Offhand_Attach`）に垂直配置、重装 (`sword_shield`) の盾も左手配置とすること
```

## 生成対象キャラクター（必要に応じて書き換え）
1. `<class_id>`（例: `heavy` 重装騎士 — 青鋼の羽根兜、左手の大盾、右手の戦鎚、金縁の青マント）
2. ...

## 必須出力（`assets/generated/units/<class_id>/` 配下）
- **素体 4面図（3D ボクセル化入力・必須）**:
  - `body_native_<size>px_{front,side_left,side_right,back}.png`: 原寸透過 RGBA（外周 1px `#120A16` あり）
  - `body_peeled_<size>px_{front,side_left,side_right,back}.png`: 外周 1px の `#120A16` のみ除去（目・内部線は保持）
  - `<class_id>_body_4panel.png`: 素体 4面の 2×2 最近傍拡大プレビュー
- **単体武器スプライト（3D ボクセル化入力・必須）**:
  - `weapon_native_<size>px_front.png` & `weapon_peeled_<size>px_front.png`: 垂直縦置きの武器単体透過 RGBA
  - `weapon_preview.png`: native / peeled 横並び拡大プレビュー
- **武装込み 4面図（検品プレビュー用・任意）**:
  - `<class_id>_4panel.png` / `native_<size>px_*.png` / `peeled_<size>px_*.png`
- **メタデータ JSON**: `configs/four_view_sprite_schema.json` v3 準拠（`palette_rgb`, `body_views`, `weapon`（`grip_xy` 含む）, `landmarks_y` を出力）

## 3D ボクセル化コマンド（出力メタデータから自動変換）
```powershell
.\.venv\Scripts\python.exe scripts\voxelizer_4view.py `
  --meta assets\generated\units\<class_id>\<class_id>_metadata.json `
  --vox-out outputs\<class_id>\<class_id>.vox `
  --glb-out outputs\<class_id>\<class_id>.glb
```

## 検品ゲート
- 全 PNG を拡大して目視確認し、2値アルファ・16色以内・外周ピーリング後の黒髪欠損なし・4面 Y 座標一致・素体の腕/脚分離・側面直立1軸を確認してから完了報告すること。
```

## なぜこの形式が 3D ボクセル化と相性が良いのか

1. **`peeled_40px_*.png`（外周黒縁ピーリング済み）** を分離しておくことで、3D 化時に正面の黒輪郭が側面（頬など）へ焼き付く汚れを完全に防げる。
2. **`palette_rgb` が厳密な 14〜16 色で JSON 出力される** ため、そのまま Froxel のパレットスロットへ 1:1 転写でき、色滲みや中間色ノイズが発生しない。
3. **全高 32px・接地 y=38 統一** により、複数兵種を量産しても共通 21 ボーン骨格（[configs/common_skeleton_humanoid.json](../configs/common_skeleton_humanoid.json)）と共通アニメーション（[configs/common_animations_humanoid.json](../configs/common_animations_humanoid.json)）がそのまま流用できる。
