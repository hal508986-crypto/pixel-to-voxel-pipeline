# `research/motion_ledger/` — 不変 Run Ledger・失敗領域蒸留・計測値機械接地（PoC-1）

`imozuru` の設計思想（「不変生ログ層と可変蒸留層の分離」「失敗を一級市民として記録」「自己申告ではなく検証台帳から状態を導出」）を、本リポジトリのボクセル戦闘モーション研究へ最小構成で適用した隔離研究モジュールです。

> 生ログ（`outputs/motion_ledger/`）は `.gitignore` 対象とし、本家 `scripts/`・`viewer/`・正式素体契約には一切触れません。

---

## モジュール構成

| ファイル | 役割 |
| :--- | :--- |
| `ledger.py` | `qd-explore` の全評価（合格・不合格とも）を `runs/<job>/attempt_XXXX/` へ追記専用・`meta.json` 最後書き込みで不変確定（絶対パス非保存・SHA-256 記録） |
| `distill.py` | 確定済み台帳から 6 次元パラメータのビン別失敗率マップ `priors.json` と新規 gotcha 候補（自動昇格なし）を決定論蒸留（LLM 不使用） |
| `ground.py` | `gotchas.jsonl` の `evidence.runs` を台帳実測値と機械照合し、接地ステータス（`unverified` / `candidate` / `verified`）を導出 |

---

## CLI 使い方

```powershell
# 1. QD 探索結果を不変台帳へ記録
.\.venv\Scripts\python.exe -m research.motion_ledger record --ledger outputs/motion_ledger --job archer_shot --qd-dir outputs/qd_shot --input-glb outputs/bench_archer_r1/voxel_base3h_archer_r1.glb

# 2. 台帳から失敗領域 priors.json を決定論蒸留
.\.venv\Scripts\python.exe -m research.motion_ledger distill --ledger outputs/motion_ledger --mode archer_draw --out outputs/motion_ledger/priors_archer.json

# 3. 蒸留済み prior で QD warm start 探索を実行
.\.venv\Scripts\python.exe -m research.combat_motion_core qd-explore in.glb --mode archer_draw --clip Archer_Shot --budget 80 --prior outputs/motion_ledger/priors_archer.json --out-dir outputs/qd_warm

# 4. Reflexion メモリの機械接地監査
.\.venv\Scripts\python.exe -m research.motion_ledger ground --ledger outputs/motion_ledger
```

---

## テスト実行

```powershell
.\.venv\Scripts\python.exe -m pytest research/motion_ledger/tests -q
```
