# 3 頭身戦闘アニメ：異種モデル 2 段制作・監査パイプライン

異なるエージェント／モデル間で戦闘アニメーションの品質差を抑えるための標準運用手順です。
**「制作モデルが自己採点して終える」構成をやめ、決定論ゲート（R06）＋共通ソルバ（`combat_motion_core`）＋別系統モデルによる厳密分離型ブラインド監査を組み合わせます。**

> 本ドキュメントの手順は、技術的成立・演技としての成立・独立観察の 3 つを独立した判定として維持することを前提とします。

---

## 全体フロー（3 ステージ）

```mermaid
flowchart LR
    S1["Stage 1: 制作担当\n(高速・下位モデル可)\n原画・ブロッキング・初回GLB"] --> S2["Stage 2: 機械ゲート & 共通コア\nR06 L3(貫通/弧角) +\n(両手武器時) combat_motion_core"]
    S2 --> P["audit-pack 生成\nblind/ (一次観察専用)\nevidence/ (数値・Reflexion)\nprivate/ (対応表)"]
    P --> S3A["Stage 3-A: 一次視覚観察\n(別系統モデル・blind/のみ閲覧)"]
    S3A --> S3B["Stage 3-B: 数値照合 & 単一変数改修\n(evidence/ 開封後)"]
    S3B --> V["最終検証\nKhronos 0/0 + R06 + 変位契約 + quarter_viewer目視"]
```

---

## Stage 1：制作担当（原画・ブロッキング・初回 GLB）

- **推奨役割**: 高速・低コストモデルでも可。
- **参照資料**:
  - [SKILL.md](knowledge/voxel-combat-animation-skill/SKILL.md) / [producer.md](knowledge/voxel-combat-animation-skill/templates/producer.md)
  - 事前に R06 Reflexion メモリから `character_combat` 向けの失敗知見（単一ベクトル `align()` 禁止、両手持ち胸貫通、コンボ平坦化、サブフレーム退行など）を確認しておく。
- **出力ルール**:
  - 必ず独立した作業ディレクトリ（例：`outputs/<job>/stage1/`）へ出力し、正本や過去候補を上書きしない。
  - **Stage 1 だけで完了宣言をしない**（自己レビューのみでの終了を禁止）。

---

## Stage 2：決定論ゲート ＋ 共通モーションコア（機械処理）

### 2-1. 初回 R06 機械監査

```powershell
# 片手武装
.\.venv\Scripts\python.exe -m research.r06_qa --glb outputs/<job>/stage1/candidate.glb --profile humanoid_combat_1h --out outputs/<job>/stage2/r06_before.json

# 両手武装（両手槍・大剣など）
.\.venv\Scripts\python.exe -m research.r06_qa --glb outputs/<job>/stage1/candidate.glb --profile humanoid_combat_2h --out outputs/<job>/stage2/r06_before.json
# 弓使い・射撃系
.\.venv\Scripts\python.exe -m research.r06_qa --glb outputs/<job>/stage1/candidate.glb --profile humanoid_combat_archer --out outputs/<job>/stage2/r06_before.json
```

> **注意**: 通常実行の終了コードは常に 0（Shadow Mode）です。最終ゲートで hard failure を非 0 終了で機械停止させる場合は `--enforce` を付与し、あわせて Shadow 所見・未検証項目（`audit_unverified`）を個別確認してください。

### 2-2. 共通コア適用 ＆ R11 QD モーション探索（適用対象を限定）

- **R11 QD モーション探索（`qd-explore`）**: 貫通ゼロの安全姿勢を優先して「正面気味・浅い引き絞り・控えめな振りかぶり」へ収束した（`L3_SHALLOW_ARCHER_STANCE` / `L3_SHALLOW_BOW_DRAW` / `L3_LOW_SWING_PEAK_SPEED` 等）場合、`qd-explore`（R11 MAP-Elites）で半身ひねり角×引き絞り距離（`--mode archer_draw`）、両手武器スイング弧角×解放速度（`--mode melee_windup`）、または片手武器向け自由左手カウンターバランス付き探索（`--mode melee_1h`）の 2D 空間を探索し、全評価履歴 `eval_log.jsonl` と代表 3 案（`cleanest` / `balanced` / `dynamic`）・HTML 比較カタログを自動生成します。過去 run から `research.motion_ledger` で蒸留した失敗領域事前分布 `priors.json` がある場合は `--prior` で warm-start できます。

```powershell
# 弓使い（射撃フォーム探索）
.\.venv\Scripts\python.exe -m research.combat_motion_core qd-explore outputs/<job>/stage1/candidate.glb --mode archer_draw --clip Archer_PowerShot --budget 80 --out-dir outputs/<job>/stage2/qd_archer --capture

# 片手武器（左手を自由なカウンターバランス腕に保つ強攻撃探索・任意で --prior 併用）
.\.venv\Scripts\python.exe -m research.combat_motion_core qd-explore outputs/<job>/stage1/candidate.glb --mode melee_1h --clip Axe_Heavy --budget 80 --out-dir outputs/<job>/stage2/qd_axe --capture
```

- **両手持ち胸貫通回避（`brushup`）**: **`humanoid_combat_2h`（両手武装）で `L3_ARM_TORSO_PENETRATION` / `L3_WEAPON_TORSO_PENETRATION` が出た場合のみ**適用します（片手武装や非単位スケールトラックを含む素手クリップには適用しません）。肩・肘・手首に有意なオフセットが入るため、**必ず専用の変位契約 JSON（`--contract`）と側面 64px 目視確認を併用**してください。
- **強攻撃振りかぶり強化（`windup`）**: 既定 `mode="prepare_only"` では準備区間のみを変更し、打点以降・回収・保護区間を厳密不変に保持します。打点時の前傾・押し込みまで変える場合のみ `--mode prepare_and_impact` を明示指定します。

```powershell
# 両手持ち胸貫通回避（入力は非破壊・別パスへ出力）
.\.venv\Scripts\python.exe -m research.combat_motion_core brushup outputs/<job>/stage1/candidate.glb outputs/<job>/stage2/brushup.glb --preset two_hand_clear --contract outputs/<job>/contract.json --report outputs/<job>/stage2/brushup_report.json

# 強攻撃の振りかぶり強化（準備区間限定が既定）
.\.venv\Scripts\python.exe -m research.combat_motion_core windup outputs/<job>/stage2/brushup.glb outputs/<job>/stage2/candidate_v2.glb --clip <HeavyClipName> --mode prepare_only --cock 55 --lift 25 --lean 10 --report outputs/<job>/stage2/windup_report.json
```

### 2-3. 3 層分離型 監査パッケージ自動生成（Stage 3 への引き渡し物）

```powershell
.\.venv\Scripts\python.exe -m research.combat_motion_core audit-pack outputs/<job>/stage2/candidate_v2.glb --orig outputs/<job>/stage1/candidate.glb --profile humanoid_combat_2h --out-dir outputs/<job>/review_pack --capture
```

生成物は **情報汚染を防ぐため 3 フォルダに分離** されます：
- `blind/` — **一次視覚観察専用**（`instructions.md`, `observation_template.json`, 実戦闘クリップの左右匿名化画像 `clip_01_main.png` / `clip_01_reverse.png` 等）。数値・合否・元パス・制作意図は一切含みません。必要に応じて Skill の `scripts/compare.py` で生成した 64px 比較ストリップ／等速動画もここへ同梱します。
- `evidence/` — **一次観察の確定後に開封**（匿名化済み `r06_report.json`, キー間中点込み `verify_subframes.json`, 所見コード連動 `reflexion_hints.md`, `reviewer_brief.md`）。
- `private/` — **ローカル管理専用**（`pair_mapping.json`, `generation_manifest.json`）。監査者へは渡しません。

---

## Stage 3：独立監査・仕上げ担当（別系統モデル）

- **鉄則**: Stage 1 を組んだモデルとは **別系統のモデル**（例：Gemini 系で制作 → Claude / Astra 系で監査、またはその逆）に委譲する。
- **2 段階ブラインド手順（[reviewer.md](knowledge/voxel-combat-animation-skill/templates/reviewer.md) 準拠）**:
  1. **一次視覚観察**: 監査者にはまず `blind/` のみを渡し、`observation_template.json` へ第一印象・動作方向・重なり・反対視点の異常・左右比較の判定を事実ベースで確定させる。
  2. **数値照合と単一変数改修**: 一次観察の確定後に `evidence/` を開示し、観察結果と `r06_report.json`・`verify_subframes.json`（キー間中点の把持差分・実頂点床高）を突き合わせ、1 変数だけ変更する反証実験またはパラメータ調整案を出す。
- **出荷・採用前の完了確認項目**（3 軸を独立して記録する）：
  1. **技術的成立**: Khronos `gltf-validator` **`0 errors / 0 warnings`**、法線単位長誤差 `< 1e-3`、`cross_bone_merged_triangles == 0`、`non_rigid_vertices == 0`、R06 `--enforce` の `overall_pass` および既存 `audit_animation` の hard 所見（基本 4 動作由来の既知問題と戦闘クリップ由来の新規退行を区別して記録）、変位契約照合（`contract_status == "verified"` かつ違反 0、または例外理由明記）、真のキー間中点を含む両手把持差分 `<= 0.05 vox`（両手武装時）・実頂点武器床高退行なし、未検証項目（`audit_unverified`）の明示。
  2. **演技としての成立**: R06 L3 Shadow 所見（厳密占有による貫通体積・スイング弧角）0 件、および準備・解放・打点・回収・シルエットの 64px 判読性。
  3. **独立観察と最終採否**: 別系統モデルによる一次ブラインド観察記録と `quarter_viewer.exe` 実機目視確認。正式採用・Drive 格納・Git push は必ず人間の判断で行う。
  4. **正本再現性の記録（[AUDIT.md](AUDIT.md) 準拠）**: 後処理 GLB 単体で完結させず、入力識別子・設定 JSON・対象クリップ・変位契約・再生成コマンドをセットで残す。
