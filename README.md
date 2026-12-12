# pixel-to-voxel-pipeline

3頭身の戦闘アニメーションは[武闘家v3・両手槍兵v2・片手剣士v2の生成元、採用版と研究資料](docs/research/voxel-combat/README.md)から参照できます。[制作Skill](docs/research/voxel-combat/knowledge/voxel-combat-animation-skill/SKILL.md)と採用版の再生成手順はGoogle Driveへの接続なしで利用できます。

**コード駆動プロシージャル造形や参考画像（4面図・イラスト）から、Khronos glTF 2.0 検証済み（`0 errors / 0 warnings`）の 3D ボクセル GLB（キャラクター・モンスター・大型ボス・SRPG 地形／建築）とリアルタイムボクセル VFX を生成し、C++ クォータービュー実機で検証するパイプライン＆ガイドライン集** です。

> **AI コーディングエージェント（ローカル／ブラウザ版）での運用を前提に設計** しています。本リポジトリと参考画像をエージェントへ渡すだけで、密度規約・Greedy Meshing・剛体リグ・緩急アニメ・Khronos 0/0 検証・VFX 設計まで一貫して再現できます（実行手順書: [AGENTS.md](AGENTS.md)）。

---

## 主な機能と特徴

1. **コード駆動プロシージャル GLB パイプライン**
   - `2-vox` 面取りブロック＋`1-vox` 細部造形＋**3D 局所 AO パレット焼込み**による立体的なボクセル表現
   - ボーン境界を厳守した **2D スライス Greedy Meshing**（非マージ比 1/5〜1/6 へ軽量化）と、ボーン別 `uint16` プリミティブ分割（65,535 頂点上限対策・共有 `WEIGHTS_0` `byteStride=16`）
   - **解析的 2 ボーン IK ＋ Froxel 前 FK 数値ゲート**（足沈み込み・武器床抜け・体幹貫通・クォータニオン反転 0 件）
   - `NEAREST + CLAMP_TO_EDGE` サンプラー焼込み・`extras.loop` 付与・**Khronos 公式 `gltf-validator` 0 errors / 0 warnings** を出荷ゲートとして標準化
2. **用途別ボクセル密度ティア（ミクセル防止）**
   - 画面上のドット粒度を統一するため `vox/m` をカテゴリ別に固定し、体格差・身長差は vox 数の増減で表現します（詳細: [docs/procedural-glb-and-vfx-playbook.md](docs/procedural-glb-and-vfx-playbook.md) §1.0）。
3. **モジュラー地形・30×30〜60×60 広大マップ生成**
   - 1 マス = `1.0 m`（`24 vox/tile`）基準で、モジュラー地形・川・橋・複数マス山岳・開閉アニメ付き宝箱・港町・魔王城・湖畔・60×60 壁なし洞窟ダンジョンを一括生成。
4. **C++17 + raylib 5.5 実機ビューワー（`quarter_viewer`）**
   - **品質無劣化 3.52× 高速化**: 永続 GPU VBO インスタンシング＋6 方向ボクセル面バケットカリング＋6 平面フラスタムカリング＋スキニング無し静的シェーダー
   - 2048px テクセルスナップ追従シャドウ、操作キャラ追従 DoF、3 視点切替（Quarter-View / TPS / FPS）、スクリーンスペース 3D インクアウトライン
   - **色バケット永続 GPU インスタンシング VFX（最大 8 Draw Calls 固定）**: 1×3〜9×9（最大 81 マス・同時 1,512 ボクセル）の広域スキルを内蔵 GPU でも 60fps 超で描画
   - 動的 `256×1` パレットスワップ＆ボーンピボット追従によるリアルタイム 3 頭身着せ替え、ヒットストップ／残像／カットイン秘奥義の手触り検証に対応
5. **Voxel-to-Pixel / HD-2D パイプライン（Phase 1–5）**
   - 同じ GLB から静止画・8 方向アトラス・再照明用マップを生成し、3D 地形との深度合成やカットイン時の 2D↔3D 切替に使えます。[制作・実装ガイドライン](docs/voxel-to-pixel-hd2d-guideline.md) · [最終検証レポート](docs/voxel-to-hd2d-final-report.md) · [混在描画の対話プレビュー起動スクリプト](scripts/launch_hd2d_preview.ps1)

---

## ボクセル密度ティア（`vox/m` 基準）

| アセット種別 | 密度 (`vox/m`) | 1 vox 実寸 | 基準サイズ・用途 |
| :--- | :---: | :---: | :--- |
| **背景地形・建築・プロップ** | **`24`**（彫像のみ `48`） | `4.17 cm` | SRPG タイル（1 マス = 1.0 m）・樹木・宝箱・城塞 |
| **人型キャラ＆通常〜中型敵（既定）** | **`70`（固定）** | `1.43 cm` | 標準 3 頭身 `99 vox = 1.41 m`（身長差は `92〜110 vox` で表現）、スライム・人型敵・ワイバーン等 |
| **塊感重視の大型巨兵（選択制）** | **`60`** | `1.67 cm` | ストーンゴーレム等の 2×2 巨体（塊感とポリゴン抑制の両立） |
| **細密装飾の看板ボス（選択制）** | **`96`** | `1.04 cm` | 黒炎竜・氷狼の守護者など 2×2〜3×3 級ボス（Greedy Meshing 必須・`3〜8 万 tris / 2〜5 MB` 目安） |

---

## 動作要件

- **OS**: Windows 10 / 11 (x64)
- **GPU**: OpenGL 3.3 対応 GPU（Intel 内蔵 GPU でもフルエフェクト 60fps 超で動作確認済み。ローカル画像生成等を併用する場合のみ VRAM 8 GB 以上推奨）
- **ツール**:
  - Python `3.12+`
  - Node.js / npm（公式 Khronos `gltf-validator` 用）
  - Visual Studio 2022（MSVC `cl.exe` x64 — C++ ビューワービルド用）

---

## クイックスタート

```powershell
# 1. 依存ツール一括セットアップ
#    (.venv / Froxel v0.4.0 [MIT] / raylib 5.5 [zlib] / Khronos gltf-validator [Apache-2.0] / C++ ビューワー)
powershell -ExecutionPolicy Bypass -File .\setup.ps1

# 2. SRPG モジュラー地形（20種, 24 vox/tile）を生成＆Khronos 検証
.\.venv\Scripts\python.exe scripts\srpg_terrain_builder.py --out outputs\srpg_terrain --tile-vox 24

# 3. 開閉アニメーション付き宝箱（3ランク, 4ボーン）を生成＆Khronos 検証
.\.venv\Scripts\python.exe scripts\build_interactive_chests.py --out outputs\srpg_chests

# 4. C++ ビューワーで単体確認（対話モード）
.\viewer\build\quarter_viewer.exe --model path\to\model.glb

# 5. 複数モデルの原寸横並び＆攻撃ピーク自動キャプチャ（非対話モード）
.\viewer\build\quarter_viewer.exe --lineup a.glb,b.glb,c.glb --preserve-scale --clip 2 --anim-frac 0.50 --out lineup.png

# 6. シーン（.scene）をクォータービュー撮影
.\viewer\build\quarter_viewer.exe --scene path\to\map.scene --out scene.png
```

---

## 実測パフォーマンス目安（C++ `quarter_viewer` / 1280×720）

| シナリオ | 環境 | 平均 FPS（フレーム時間） | 備考 |
| :--- | :--- | :---: | :--- |
| **30×30 山岳バイオーム**（最適化前 → 後） | Intel 内蔵 GPU | `45.5 → 160.2 FPS`（**3.52×**） | 品質・vox 数 100% 無劣化 |
| **30×30 山岳フルエフェクト**（2048px 影 + DoF + Haze + VFX） | Intel 内蔵 GPU | **76.7 FPS** | iGPU 単体で 60fps 安定超え |
| **60×60 洞窟ダンジョン + 9×9 大規模 VFX**（81 マス / 1,512 vox） | Intel 内蔵 GPU | **81.4 FPS** (`12.29 ms`) | VFX は 8 Draw Calls 固定 |
| **60×60 洞窟ダンジョン + 9×9 大規模 VFX**（81 マス / 1,512 vox） | ポータブル dGPU | **380.9 FPS** (`2.63 ms`) | 1×3 → 9×9 の増加は `+0.01〜0.10 ms` |

---

## エージェントでの使い方

コーディングエージェント（または本リポジトリを参照できる Web 版 Gemini / Gemini Task）へ依頼する際は、検証済みのコピペ用プロンプト集 **[docs/agent-gemini-voxel-task-brief.md](docs/agent-gemini-voxel-task-brief.md)**（人型 3 頭身 / モンスター・大型ボス / 静的プロップの 3 テンプレート）をそのまま使えます。

---

## Geo-to-Voxel（広域GISワールド生成）

郵便番号または対象領域から、実寸の地形・建築物・道路をチャンク単位で手続き的に生成する外部エージェント向け設計ガイドです。標準は **180m四方・水平256vox（1vox = 0.703125m）**、LODは256/128/64/32。既存のゲーム用アセット密度ティアとは独立したプロファイルです。必須の品質検証に加え、追加の景観改善ループは任意です。

- [生成ガイド・品質契約](docs/geo-to-voxel-guideline.md)
- [匿名化した実験記録・既知の課題](docs/geo-to-voxel-findings.md)
- [外部エージェント用コピペブリーフ](docs/agent-geo-to-voxel-task-brief.md)

現時点では実験に基づく設計資料であり、汎用CLIの実装や全国の町域連結が完了したことを意味しません。

---

## ドキュメント案内

| ファイル | 内容 |
| :--- | :--- |
| [AGENTS.md](AGENTS.md) | AI コーディングエージェント向け標準実行プレイブック |
| [docs/agent-gemini-voxel-task-brief.md](docs/agent-gemini-voxel-task-brief.md) | **Gemini Task / 外部 AI 移譲用の固定ブリーフ集（コピペ用 3 テンプレート＋受領後検品手順）** |
| [docs/voxel-asset-guideline.md](docs/voxel-asset-guideline.md) | 解像度・造形方式・3 頭身素体・広大マップ・DoF・リグ品質の正式規約 |
| [docs/procedural-glb-and-vfx-playbook.md](docs/procedural-glb-and-vfx-playbook.md) | **コード駆動 GLB 生成（密度ティア・Greedy Meshing・バイナリ正規化・IK/FK ゲート・アニメ編集）＆ 永続 GPU インスタンス VFX の実装レシピ集** |
| [docs/realtime-engine-and-action-findings.md](docs/realtime-engine-and-action-findings.md) | C++ 描画最適化・9×9 VFX ベンチマーク・モジュラーキャラクリ・アクション手触り・マルチエージェント＆外部 AI 再現性検証レポート |
| [docs/voxel-quality-findings.md](docs/voxel-quality-findings.md) | 過去フェーズからの品質比較・ルック開発の検証ログ |
| [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) | C++ ゲームエンジン組み込み向け契約・座標／シェーダーの注意点 |
| [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) | 使用 OSS・任意連携モデルのライセンス一覧と商用利用区分 |

---

## ディレクトリ構成

- `configs/` — 共通人型骨格・頭身プロファイル・武器別アニメーション・SRPG タイル／宝箱／山岳スキーマ JSON
- `scripts/` — ボクセル造形・リグ構築・座標正規化・地形／山岳／宝箱ビルダー・Khronos 検証スクリプト群
- `viewer/` — C++17 + raylib 5.5 実機ビューワー（永続 GPU インスタンシング / 6 方向面カリング / 影・DoF / ボクセル VFX / Cel + 3D インクアウトライン）
- `docs/` — 設計ガイドライン・実装プレイブック・検証レポート・委譲プロンプトテンプレート
- `workflows/` — （任意）ローカル ComfyUI 連携用ワークフロー JSON

---

## ライセンス

- 本リポジトリのソースコード・設定・ドキュメント: **MIT License**（[LICENSE](LICENSE)）
- 外部 OSS（Froxel `MIT` / raylib `zlib` / Khronos glTF-Validator `Apache-2.0` 等）および任意連携モデルの利用条件は [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) を参照してください。
