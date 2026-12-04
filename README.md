# pixel-to-voxel-pipeline

**4面ドット絵（ピクセルアート）から、リグ＆アニメーション付き・Khronos 検証済みのゲーム用 3D ボクセル GLB を生成し、C++ クォータービュー実機で検証するオープンソース・パイプライン＆検証ハーネス** です。

> **AI コーディングエージェントでの運用を前提に設計** しています。このリポジトリをエージェントに読み込ませ、4面ドット絵 PNG を渡すだけで「グリッド抽出 → 外周黒縁ピーリング → パーツ分離ボクセル化 → 共通骨格リグ＆モーション適用 → Khronos glTF 2.0 検証 → C++ 実機描画＆FPS 確認」まで一気通貫で完走できます（エージェント向け手順書: [AGENTS.md](AGENTS.md)）。

---

## 既存 OSS との位置づけ（なぜ車輪の再開発ではないのか）

本リポジトリは [Froxel](https://github.com/theromis/Froxel)（MIT）等の優れた OSS を車輪の再開発せず **土台として活用し、「既存ツール群がまだ繋いでいない実ゲーム投入までのミッシングリンク」を自動化・検証するワークフロー層** です。

| 既存ツール / 手法 | できること | 実ゲーム投入までのギャップ（本リポジトリが埋める領域） |
|---|---|---|
| `pixel-ortho` / `2d-to-3d-voxelizer` / `voxelify` / `pixvox` | 2D スプライト → 静的ボクセルメッシュ | リグ・骨格・アニメーション非対応。2D 輪郭線（黒縁）が側面に焼き付く。 |
| `sprite-stacking` ツール群 | 4面図 → 疑似 3D スライス積層 | 2D スライス描画前提で、標準 3D glTF スキニング・関節アニメ非対応。 |
| `Voxify3D` (CVPR) | 3D メッシュ → ボクセル化（逆方向） | **非商用ライセンス限定**。 |
| **Froxel** (`theromis/Froxel`, MIT) | ボクセル編集・MCP・リグ・glTF 出力（中核基盤） | 汎用プリミティブ提供。**2D 輪郭線ピーリング・18 パーツ分離・共通人型骨格 JSON 流用・Khronos 検証ゲート・C++ 3D アウトライン実機検証** は利用者側で組む必要がある。 |
| **pixel-to-voxel-pipeline（本リポジトリ）** | **Froxel + raylib + Khronos Validator 上の一貫パイプライン** | **4面ドット絵 → 輪郭ピーリング → パーツ分離 3D 化 → 共通 19/21 ボーン＆アニメ流用 → 1 DrawCall 最適化（Khronos 0 err）→ C++ Cel + 3D インクアウトライン実機検証** までを標準化。 |

---

## 動作要件

* **OS**: Windows 10 / 11 (x64)
* **GPU / VRAM**:
  * **最小推奨: VRAM 8 GB**（ローカル ComfyUI / 深度推定 / パストレーシング系検証を含む全機能利用時。検証実機: NVIDIA GeForce RTX 3070 8GB）
  * ※ 既存の 4面ドット絵 PNG からのボクセル化・リグ・GLB 出力・C++ ビューワー検証のみであれば、OpenGL 3.3 対応 GPU＋通常メモリで高速に動作します。
* **ツール**:
  * Python `3.12+`
  * Node.js / npm（公式 Khronos `gltf-validator` 用）
  * Visual Studio 2022（MSVC `cl.exe` x64 — C++ 検証ビューワーのビルド用）

---

## クイックスタート

```powershell
# 1. リポジトリ取得後、依存ツールを一括セットアップ
#    (.venv / Froxel v0.4.0 [MIT] / raylib 5.5 [zlib] / Khronos gltf-validator [Apache-2.0] / C++ビューワー)
powershell -ExecutionPolicy Bypass -File .\setup.ps1

# 2. (任意) ローカルの ComfyUI や pixel-Asset-converter と連携する場合のみ .env を作成
Copy-Item .env.example .env
# .env 内に COMFYUI_ROOT / PAC_ROOT を設定（.env は .gitignore 済み）

# 3. 付属のマルチ頭身 (2.0h / 2.5h / 3.0h) & 5武器種デモを一括生成・検証（外部アセット不要）
.\.venv\Scripts\python.exe scripts\build_showcase_v2.py

# 4. 任意の GLB を C++ クォータービュービューワーで実機確認
#    [1-3]: Idle/Walk/Attack | [O]: 3Dインク輪郭 ON/OFF | [T]: Cel切替 | [C]: 1/10/100/1000体 | [G]: GPU/CPU Skin切替
.\viewer\build\quarter_viewer.exe --model path\to\your_model.glb

# 5. 複数モデルのモーション比較キャプチャ（--lineup モード）
.\viewer\build\quarter_viewer.exe --lineup a.glb,b.glb,c.glb --clip 2 --anim-frac 0.50 --preserve-scale --out lineup.png
```

---

## 対応プロポーション & 武器アーキタイプ

| 種別 | 定義ファイル | 対応バリエーション |
|---|---|---|
| **頭身プロファイル** | [configs/proportion_profiles.json](configs/proportion_profiles.json) | `2.0h` (32px / 2頭身) ・ `2.5h` (40px / 2.5頭身) ・ `3.0h` (48px / 3頭身) — パーツ実測 BBox から関節ピボットとバウンス量を自動フィット |
| **武器モーション** | [configs/weapon_animations.json](configs/weapon_animations.json) | `sword_slash` (剣斬撃) ・ `sword_shield` (盾構え＋打撃) ・ `spear_thrust` (槍水平突き) ・ `bow_shoot` (左手弓構え＋半身＋右手引き絞り射撃) ・ `staff_cast` (杖詠唱) |

---

## エージェントに任せる使い方

1. まず **4面ドット絵（正面・左向き・右向き・背面）** を用意します。
   * サブエージェント（GPT 等）に 4面図を描かせる場合は [docs/agent-sprite-delegation-prompt.md](docs/agent-sprite-delegation-prompt.md) とスキーマ [configs/four_view_sprite_schema.json](configs/four_view_sprite_schema.json) をそのまま使えます。
2. コーディングエージェントに以下のように指示してください：
   > 「`AGENTS.md` と `INTEGRATION_GUIDE.md` を読んで、`<4面図PNG>` を 32px 2頭身ちびボクセル GLB（共通リグ・アニメ付き・Khronos 0 err）に変換し、`quarter_viewer.exe` で実機検証まで行ってください。」

---

## パイプライン実測パフォーマンス目安（RTX 3070 8GB / 1280×720 / MSAA 4x）

| アセット種別 | 最適化方式 | 三角形数（1体） | DrawCall | Khronos 検証 | C++ 実機 FPS（GPU Skin / Instanced） |
|---|---|---:|---:|---|---|
| **2頭身ちびキャラ (32px HQ)** | `greedy_single` (21ボーン・3クリップ) | 3,058〜6,134 | **1** | 0 err / 0 warn | 100体アニメ: **93.4〜105.8 FPS** |
| **デフォルメキャラ (64px)** | `greedy_single` (19ボーン・3クリップ) | 16,084 | **1** | 0 err / 0 warn | 100体アニメ: **69.7〜80.9 FPS** |
| **遠景群衆 LOD (32px Static)** | `lod_32px` | 3,182 | **1** | 0 err / 0 warn | 1,000体: **51.1 FPS** |
| **静的プロップ / 地形タイル** | `greedy_color_atlas` | 12〜208 | **1** | 0 err / 0 warn | 1,000個: **277.9 FPS** |

---

## ディレクトリ構成

* [AGENTS.md](AGENTS.md) — AI コーディングエージェント向けエンドツーエンド実行手順書
* [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) — ゲームエンジン（C++）組み込み向け 1 枚仕様書・罠一覧
* `configs/` — 共通人型骨格・頭身プロファイル・武器別アニメーション JSON・4面スプライトスキーマ JSON
  * [common_skeleton_humanoid.json](configs/common_skeleton_humanoid.json)
  * [proportion_profiles.json](configs/proportion_profiles.json)
  * [weapon_animations.json](configs/weapon_animations.json)
  * [common_animations_humanoid.json](configs/common_animations_humanoid.json)
  * [four_view_sprite_schema.json](configs/four_view_sprite_schema.json)
* `scripts/` — 共通リグ＆正規化ビルダー（`rig_builder.py`）、マルチ頭身＆5武器デモ（`build_showcase_v2.py`）、スプライト抽出・輪郭ピーリング・Froxel 再構成・Khronos 検証スクリプト群
* `viewer/` — C++17 + raylib 5.5 クォータービュー実機ビューワー＆マルチインスタンス FPS ベンチマーク（GLSL 330 GPU スキニング / Cel / スクリーンスペース 3D インクアウトライン）
* `workflows/` — （任意）ローカル ComfyUI 連携用 API ワークフロー JSON
* `docs/` — Phase 0〜8 の技術検証レポート・ライセンス監査・委譲プロンプトテンプレート

---

## ライセンス

* 本リポジトリのソースコード・設定・ドキュメント: **MIT License**（[LICENSE](LICENSE)）
* 各外部 OSS・任意連携モデルの個別ライセンスと商用利用条件: **[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)** を必ず参照してください。
  * 中核実行スタック（Froxel `MIT` / raylib `zlib` / Khronos glTF-Validator `Apache-2.0` / Python ライブラリ `MIT・BSD-3`）はすべて商用利用可能なパーミッシブ OSS で構成されています。
