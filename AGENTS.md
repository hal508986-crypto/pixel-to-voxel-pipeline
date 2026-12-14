# AGENTS.md — pixel-to-voxel-pipeline エージェント共通入口

このファイルは、どのタスクにも共通する **前提環境・フォルダ配置・用途別ドキュメント案内・不変ルール** だけをまとめた薄い入口です。各領域の具体的なコマンドや仕様は、下の「用途別ドキュメント案内」から該当ドキュメントだけを読んでください。
ローカル環境に `AGENTS.local.md`（`.gitignore` 対象・ひな形: [AGENTS.local.md.example](AGENTS.local.md.example)）がある場合は、Google Drive の保存先やマシン固有メモとして併読してください。

---

## 1. 前提環境の確認

作業開始前に以下が存在することを確認する（未整備なら `setup.ps1` を案内または実行）：
- Python venv: `.venv/Scripts/python.exe`
- Froxel CLI/MCP: `external/froxel-bin/v0.4.0/froxel-0.4.0-windows-x64/froxel.exe`（環境変数 `FROXEL_EXE` で上書き可）
- Khronos glTF-Validator: `external/gltf-validator/node_modules/gltf-validator`
- C++ 実機ビューワー: `viewer/build/quarter_viewer.exe`（`viewer/build.ps1` で再ビルド可）

---

## 2. リポジトリ構造と配置ルール

| パス | Git 追跡 | 役割 |
| :--- | :---: | :--- |
| `scripts/` | 追跡 | 本番ビルダー・造形・リグ・監査・検証スクリプト |
| `configs/` | 追跡 | 正式骨格・基本動作定義（`voxel_base3h_ref_*.json` 等）・各種スキーマ JSON |
| `viewer/` | 追跡 | 本家 C++17 + raylib 5.5 実機ビューワー（`viewer/build/` は除外） |
| `tools/` | 追跡 | ローカル運用ツール・Web UI・受入 CLI（`tools/character_creator/`, `tools/anim_editor.html`） |
| `research/` | 追跡 | 本家から隔離して独立ビルド・検証する研究実装（**`snake_case`**：`p3_crowd/`, `masspack_m1/`, `r06_qa/`, `r11_qd/`, `combat_motion_core/`, `motion_ledger/`, `combat_vfx/`） |
| `docs/`・`docs/research/` | 追跡 | 設計規約・手順書・研究レポート・採用記録・正本監査・Skill（`docs/research/` は **`kebab-case`**） |
| `tests/` | 追跡 | 自動回帰テスト（`pytest`） |
| `workflows/` | 追跡 | （任意）ローカル ComfyUI 連携ワークフロー JSON |
| `assets/`・`outputs/`・`experiments/`・`reports/` | 除外 | ローカルカタログ、生成 GLB・CMake ビルド出力・受領 ZIP・レビュー JSON・一時検証ログ |

- **新規研究の配置**: 本家 `scripts/`・`viewer/` を直接改変せず、実装・spec・テストは `research/<snake_case>/`、レポート・採用記録・引き継ぎは `docs/research/<kebab-case>/` に分離し、ビルドや一時出力は `outputs/<name>/` へ置く。
- **`.gitignore` の追跡例外**: `research/masspack_m1/reports/` の要約 JSON（`m1_1_motion_audit/{glb,per_case}/` は除外）と `docs/research/masspack-m1/screenshots/*.png` は証跡として追跡する。`*.glb`・`*.vox`・`*.zip`・巨大キャッシュはコミットしない。

---

## 3. 用途別ドキュメント案内（必要なものだけ読む）

| やりたいこと・担当領域 | 最初に読むドキュメント |
| :--- | :--- |
| **高精細 3 頭身キャラ制作**（正式素体 `voxel_base3h_ref`・コード駆動・VFX・外部 AI 移譲） | [docs/voxel-base3h-ref.md](docs/voxel-base3h-ref.md) · [docs/procedural-glb-and-vfx-playbook.md](docs/procedural-glb-and-vfx-playbook.md) · [docs/agent-gemini-voxel-task-brief.md](docs/agent-gemini-voxel-task-brief.md) |
| **3 頭身 戦闘アニメ制作・研究・Drive 配布物**（武闘家v3 / 両手槍兵v2 / 片手剣士v2 / 弓使いv1 / 片手斧使いv1・Skill・共通コア・履歴蒸留・2段監査・旧基準v1） | [docs/research/voxel-combat/README.md](docs/research/voxel-combat/README.md) · [cross-model-pipeline.md](docs/research/voxel-combat/cross-model-pipeline.md) · [combat_motion_core](research/combat_motion_core/README.md) · [motion_ledger](research/motion_ledger/README.md) · [AUDIT.md](docs/research/voxel-combat/AUDIT.md) · [基本動作A/B改善](docs/research/base3h-animation-refinement/README.md) · [片手剣士v1(比較基準)](docs/research/base3h-swordsman-1h/README.md) |
| **モジュラー素材パック受入・Web キャラクリ運用** | [docs/research/masspack-m1/handoff_m1_1.md](docs/research/masspack-m1/handoff_m1_1.md) · [asset_pack_spec.md](docs/research/masspack-m1/asset_pack_spec.md) · [intake_pipeline.md](docs/research/masspack-m1/intake_pipeline.md) · [web_viewer_operations.md](docs/research/masspack-m1/web_viewer_operations.md) |
| **モジュラー NPC 群衆研究**（C++/Python 独立ビルド・GPU ベンチ） | [research/p3_crowd/README.md](research/p3_crowd/README.md) · [docs/research/p3-crowd/agent_handoff.md](docs/research/p3-crowd/agent_handoff.md) |
| **品質ゲート（Shadow Mode）・Reflexion メモリ（R06）** | [docs/research/r06-quality-gate-reflexion/README.md](docs/research/r06-quality-gate-reflexion/README.md) · [S02-library.md](docs/research/r06-quality-gate-reflexion/S02-library.md) · [S03-S05-report.md](docs/research/r06-quality-gate-reflexion/S03-S05-report.md) |
| **Quality-Diversity アセット探索・比較カタログ（R11）** | [docs/research/r11-quality-diversity/README.md](docs/research/r11-quality-diversity/README.md) · [s05-catalog-and-boundaries.md](docs/research/r11-quality-diversity/s05-catalog-and-boundaries.md) |
| **SRPG モジュラー地形・建築・山岳・宝箱・ジオラマ** | [docs/srpg-terrain-pipeline.md](docs/srpg-terrain-pipeline.md) · [docs/voxel-asset-guideline.md](docs/voxel-asset-guideline.md) |
| **4 面ドット絵 → ボクセル化・旧量産リグ・Froxel CLI・品質ゲート／実機目視** | [docs/four-view-voxel-workflow.md](docs/four-view-voxel-workflow.md) |
| **Voxel → Pixel / HD-2D Hybrid パイプライン** | [docs/voxel-to-pixel-hd2d-guideline.md](docs/voxel-to-pixel-hd2d-guideline.md) · [docs/voxel-to-hd2d-final-report.md](docs/voxel-to-hd2d-final-report.md) |
| **環境 FX（EnvFX・ギャラリー配信）** | [docs/envfx-gallery-operations.md](docs/envfx-gallery-operations.md) · [docs/voxel-environment-fx-roadmap.md](docs/voxel-environment-fx-roadmap.md) |
| **C++ ゲーム組み込み契約・外部 OSS ライセンス** | [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) · [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) |

---

## 4. 全タスク共通の不変ルール

- **正本の区別**: 造形はコード、骨格・基本 4 動作は `configs/voxel_base3h_ref_{skeleton,animations}.json`、モジュラー素材は `.spec.json`＋許可済みローカル生成器が正本。GLB は再生成可能なビルド成果物であり、GLB 単体の手修正で仕様を変えない（詳細: [AUDIT.md](docs/research/voxel-combat/AUDIT.md)）。検証再生成は必ず別 `--out-dir` を使い、ローカル正本出力を上書きしない。
- **既存基準・レガシーの保持**: 旧素体 `humanoid_base3h`、旧量産骨格 `common_skeleton_humanoid`、比較基準の片手剣士 v1、P2 既存素材は合意なく削除・置換しない。
- **造形の上位原則**: キャラ素体と武器・盾は必ず分離する（癒着防止）。2D 入力の外周 1px 黒縁（`#120A16`）は 3D 化前にピーリングする。
- **出荷品質ゲート（必須）**: すべての出力 GLB で Khronos `gltf-validator` **`0 errors / 0 warnings`**、法線単位長誤差 `< 1e-3`（NaN/Inf なし）、リグ付きは `cross_bone_merged_triangles == 0` かつ `non_rigid_vertices == 0` を満たし、`quarter_viewer.exe` で実機目視確認する（詳細: [docs/four-view-voxel-workflow.md](docs/four-view-voxel-workflow.md) Step 5〜6）。
- **研究モジュールの隔離**: `research/*` は独立ビルド・独立テストとし、正式素体・16 ボーン・基本 4 動作・256×1 パレット・`vxbin_v1.0`・PCG32 契約および本家 `viewer/` を無断変更しない。

---

## 5. 安全・公開リポ境界・ライセンス・Windows 固有の罠

- **公開リポの秘匿境界**: 本リポジトリは公開前提です。Google Drive の個別 URL／フォルダ ID、ローカル絶対パス、Tailscale の実 MagicDNS 名、認証情報・個人情報は Git 追跡ファイルへ書かず、`.env` または `AGENTS.local.md`（`.gitignore` 対象）に限定する。
- **既存ローカル資産の保護**: `.env` で参照する外部の ComfyUI や `pixel-Asset-converter` は読み取り専用とし、絶対に改変しない。
- **非商用モデル混入禁止**: `Voxify3D`・`Pixel Ortho`・`Depth Anything V2 Base/Large`（CC-BY-NC）は導入・流用しない。商用区分は [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) に従う。
- **受入・Web 運用の安全境界**: 受領 ZIP 内の Python や実行ファイルは自動実行しない（ローカル許可済み生成器のみ監査後に実行）。ユーザーの人手レビューと明示指示なしに `cli approve`（正式採用）や Git push を行わない。Tailscale Serve は tailnet 限定とし Funnel・ルーター開放は使わない。
- **Windows 固有の罠**:
  - PowerShell 5.1 の `Set-Content -Encoding UTF8` は BOM を付けて Froxel が失敗するため、JSON は Python `encoding="utf-8"` で書く。
  - 別 venv の Python を子プロセス起動するときは `PYTHONHOME` / `PYTHONPATH` / `VIRTUAL_ENV` を環境変数から削除する。
  - Froxel サブプロセスの `stdout` / `stderr` は `tempfile.TemporaryFile` へ逃がし、パイプ詰まりデッドロックを防ぐ。
  - Froxel `compare_silhouette` は `--background #ff00ff --antialias false --tolerance 10` を明示する。
  - **worktree の junction 削除事故に注意**: 本家の `.venv` / `external` / `assets` / `viewer/build` へ junction を張った worktree に `git worktree remove`（特に `--force`）や `Remove-Item -Recurse` を実行すると本家実体まで消える。極力 junction は張らず引数・環境変数で参照し、張った場合は worktree 削除前に必ず `cmd /c rmdir "<junction>"` で junction のみ解除する。
