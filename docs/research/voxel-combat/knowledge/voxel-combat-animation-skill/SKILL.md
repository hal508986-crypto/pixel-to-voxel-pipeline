---
name: voxel-combat-animation-skill
description: 3頭身の剛体ボクセルキャラクターのゲーム演技を原画から設計・比較・修正し、実GLBの動き、シルエット、接地、再生互換を評価する。既存モーションの改良、初見の小道具、新規演技の制作、独立映像レビューに使う。
---

# 画面上で読み分けられる演技を作る

作業対象はゲーム用の架空キャラクター。依頼の正本、出力先、保持すべき名前と再生系を確認する。元データを保護し、候補は別の作業場所に出力する。制作と採点の役割を決め、独立評価者には初めから制作意図や採用候補名を渡さない。

1. [制作手順](references/production_workflow.md)で入力と比較条件をそろえる。まず「どの画面で、何を見分けてほしいか」を一文で決める。
2. [原画](references/pose_design.md)を作り、構え・準備・打点・直後を同一倍率で並べる。主要な読み違いを直すまで密キーを増やさない。[職種別の選択](references/combat_style_profiles.md)で保持型・通過型・複合型を選ぶ。
3. [時間設計](references/timing_design.md)を決める。速度を変える前に[補間の選択](references/easing_functions.md)で始端・終端を確認する。届かない場合だけ[知覚的リーチ](references/perceptual_reach.md)、剛体小道具がある場合は[接続と計測](references/weapon_control.md)へ進む。
4. 依頼された形式にベイクし、出力を別に読み直す。[視覚評価](references/visual_evaluation.md)を等速から始め、[技術監査](references/technical_audit.md)と別々に記録する。主視点に加えて反対側、前後1f、終端とループ境界を見る。リポジトリ統合環境では R06 L3（腕/武器→胴体・頭部の厳密ボクセル貫通量およびスイング弧角）も併用する。
5. [症状別の診断](references/troubleshooting.md)で原因を一つずつ切り分け、[判断表](templates/decision.csv)に反証条件と退行を残す。リポジトリ統合環境では両手持ちの胸貫通回避や準備区間限定の振りかぶり強化に隔離研究モジュール `research/combat_motion_core/` を併用できる（Skill 単体 ZIP には含まれない）。クリップ・区間ごとに選び直し、合成後をもう一度監査する。[旧研究の事例](references/case_studies.md)は参照許可があるときだけ使う。
6. 出力・再生成手順・比較画像・失敗記録と[未確認範囲](references/limitations.md)を渡す。人間の選好、独立AIの観察、数値を混同しない。

## 手元で試す

このフォルダで Python 3.12 と requirements.txt の依存を使う。Pythonが使えない場合も上記判断順は使える。実GLBの読み書きはこの素体の格納形式に限定する。[適用範囲と実行方法](references/technical_audit.md)を先に確認する。

```
python examples/example.py
python -m unittest discover -s tests
python scripts/inspect_pose.py candidate.glb ClipName Hand_R 7 --out sample.png
python scripts/compare.py A.glb B.glb ClipName pair.png 5 6 7 8
```

撮影の既定は両方とも立位64px、水平−52°、俯角20°。反対側は両方に同じ --height 96 --yaw 52 --pitch 20 を渡す。比較図は上がA、下がB。全コマの共通範囲で余白だけを切る。遮蔽率が低くても頭の幅に収まる場合があるので、外形も見る。

[制作用](templates/producer.md)と[評価用](templates/reviewer.md)の指示を分け、制御点は[例](examples/cue.json)と[スキーマ](schemas/timesheet.schema.json)、許容する変形は[契約のひな形](templates/contract.json)を使う。サンプルのフレーム数を目標値にしない。
