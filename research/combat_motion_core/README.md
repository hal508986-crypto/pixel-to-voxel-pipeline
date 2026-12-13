# `research/combat_motion_core/` — 3 頭身戦闘モーション共通コア（隔離研究モジュール）

エージェント／モデル間で戦闘アニメーションの品質差が生じる要因（「毎回ソルバをゼロから書く」「3 頭身両手持ちの胸貫通」「強攻撃の浅い振りかぶり」「24fps 原画のみの検査漏れ」）を再現・比較・改善するための隔離研究モジュールです。

> 本家 `scripts/`・`viewer/`・正式素体契約（16 ボーン・基本 4 動作・256×1 パレット）は変更せず、独立モジュール・独立テストとして運用します。Skill 単体 ZIP には含まれず、リポジトリ統合環境で追加利用します。

---

## モジュール構成

| ファイル | 役割 |
| :--- | :--- |
| `glb_rig.py` | 3 頭身リグ GLB ローダ（TRS スケール・`byteStride`・`extras.loop` 対応）、R06 同一正本の厳密ボクセル体積占有、Khronos 0/0 準拠の非破壊 GLB 書き戻し（共有 sampler 非破壊分離＋未使用オブジェクト自動 GC） |
| `ik.py` | 到達上下限判定・特異点通過時の連続法線継承・手首ワールド回転保持・FK 実測残差付きの解析 2-bone IK（180° 肘反転を排除） |
| `brushup.py` | 両手武装（`humanoid_combat_2h`）向け胸貫通回避ブラッシュアップ（`--contract` 変位契約照合、ループ始終端厳密復元、最終姿勢貫通スコア再計測） |
| `windup.py` | 強攻撃振りかぶり強化エンベロープ（既定 `mode="prepare_only"` で接触・ヒットストップ・回収の保護区間を厳密不変保持；打点変更は `mode="prepare_and_impact"` で明示指定） |
| `verify.py` | 固定格子（96Hz）∪ 全関連キー ∪ キー間中点によるサブフレーム回帰検証（両手把持差分・回転差・実メッシュ頂点の武器最低 Y・体積貫通・スイング弧角） |
| `audit_pack.py` | 異種モデル監査用の 3 層分離（`blind/`・`evidence/`・`private/`）監査パッケージ自動生成（実戦闘クリップの左右匿名化撮影・所見コード連動 Reflexion 抽出） |
| `qd_search.py` | R11 `GridArchive`（MAP-Elites）連携によるモーション多様性探索（`archer_draw` / `melee_windup` / `melee_1h`、全評価ログ `eval_log.jsonl`、失敗領域事前分布 `--prior` による warm-start、HTML 比較カタログ＋代表 3 案 GLB＋横並び撮影） |

---

## CLI 使い方

```powershell
# 1. 両手持ち胸貫通回避ブラッシュアップ（入力 GLB は不変・別パスへ出力・変位契約を併用）
.\.venv\Scripts\python.exe -m research.combat_motion_core brushup in.glb out_brushup.glb --preset two_hand_clear --contract contract.json --report brushup_report.json

# 2. 強攻撃クリップの振りかぶり強化（既定 prepare_only で接触以降を完全保持）
.\.venv\Scripts\python.exe -m research.combat_motion_core windup out_brushup.glb out_final.glb --clip Greatsword_Heavy --mode prepare_only --cock 55 --lift 25 --lean 10 --report heavy_report.json

# 3. R11 QD モーション探索（安全だが地味な局所最適を突破する多様性カタログ＋代表3案生成）
#    片手武器は --mode melee_1h（左手を自由なカウンターバランス腕に保持）、履歴蒸留 priors.json は --prior で投入可
.\.venv\Scripts\python.exe -m research.combat_motion_core qd-explore in.glb --mode archer_draw --clip Archer_PowerShot --budget 80 --out-dir outputs/qd_archer --capture
.\.venv\Scripts\python.exe -m research.combat_motion_core qd-explore in.glb --mode melee_1h --clip Axe_Heavy --budget 80 --prior outputs/ledger/priors.json --out-dir outputs/qd_axe --capture

# 4. 真のキー間中点込みサブフレーム検証（前後比較；片手武装は --no-two-hand）
.\.venv\Scripts\python.exe -m research.combat_motion_core verify out_final.glb --orig in.glb --hz 96 --pen-fps 24 --out verify_diff.json

# 5. 3 層分離ブラインド監査パッケージ生成（blind/・evidence/・private/）
.\.venv\Scripts\python.exe -m research.combat_motion_core audit-pack out_final.glb --orig in.glb --profile humanoid_combat_2h --out-dir outputs/review_pack --capture
```

---

## テスト実行

```powershell
.\.venv\Scripts\python.exe -m pytest research/combat_motion_core/tests -q
```
