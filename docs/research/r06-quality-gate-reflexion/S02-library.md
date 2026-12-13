# R06-S02 評価ライブラリ（`research/r06_qa/`）

## 使い方
```powershell
.\.venv\Scripts\python.exe -m research.r06_qa --glb <x.glb> --profile humanoid_3h [--no-khronos] [--out report.json] [--enforce]
```
Khronos 検証器が既定位置に無い環境では `R06_GLTF_VALIDATOR_DIR` で指定する。既定の終了コードは 0（Shadow Mode）。

## 設計
| 項目 | 内容 |
| --- | --- |
| tier | `hard`（既存の必須ゲートのみ）/ `warn` / `shadow`（未検証の新規指標。合否に影響しない）/ `advisory` |
| 合否 | hard が 1 件でもあれば `False`。必須層（L0）が skipped なら `None`（不明。PASS と扱わない）。他層の高得点で相殺しない |
| 昇格 | プロファイルの `promoted_codes` に入れた shadow 指標だけが hard になる。全プロファイル初期値は空（テストで固定） |
| L0 | 既存 `inspect_glb_deep` に委譲（Khronos 0/0・法線・骨境界・rigid weight）。検証器が無ければ skipped |
| L1 | 回転不変ミクセル、**ネイティブ格子**での連結成分（粗格子による細身武器の偽陽性を構造的に回避）、接地。全て shadow |
| L2 / L4 | 未実装・未実施として skipped に明示（色彩は S03 で advisory 検討、VLM は任意のオフライン） |
| L3 | 既存 `audit_animation` の error→hard / warning→warn、`unverified` は metrics に保持。運動強度による静止バイアスは shadow。**Idle は対象外**、校正帯が無い種族には適用しない |
| L5 | 三角形予算（warn） |
| 依存 | numpy・pygltflib のみ（scipy・imageio は使わない） |

## 実アセットでの初期観測（同一環境・n は少数。S03 で体系的に再測定）
- 正式素体: Khronos 込み約 2.1 秒、hard/shadow ともに 0、ミクセル 0%。
- 履歴 7 アセット（exp_v2）: いずれも新規指標では検出なし。**「棒立ち Dash」baseline0 は MI_ω=2.73 で静止バイアス帯（<1.40）の下限を大きく上回る**ため、現行の帯では捉えられない。
