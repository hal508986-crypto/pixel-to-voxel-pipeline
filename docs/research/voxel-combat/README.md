# 3頭身ボクセル戦闘アニメーション

このディレクトリは正式共通素体から派生した3職種の研究入口。[正本の区別と監査](AUDIT.md)・[機械可読の索引](catalog.json)を最初に確認する。リポジトリのルートから実行できる。Driveを使えないクラウド環境でも、公開コードと定義から採用モデルを作れる。

|やりたいこと|入口|
|---|---|
|素体の生成、ピボットや基本モーションの変更|[素体仕様](../../voxel-base3h-ref.md)・[ビルダー](../../../scripts/build_voxel_base3h_ref.py)・[骨格](../../../configs/voxel_base3h_ref_skeleton.json)・[動作](../../../configs/voxel_base3h_ref_animations.json)|
|新しい演技の制作・評価|[Skill](knowledge/voxel-combat-animation-skill/SKILL.md)・[異種モデル2段パイプライン](cross-model-pipeline.md)・[共通モーションコア](../../../research/combat_motion_core/README.md)・[制作担当](knowledge/voxel-combat-animation-skill/templates/producer.md)・[独立評価](knowledge/voxel-combat-animation-skill/templates/reviewer.md)|
|戦闘VFX制作・広域魔法設計|[VFX制作プレイブック](vfx-authoring-playbook.md)・[戦闘VFX研究基盤](../../../research/combat_vfx/README.md)・[四境魔術録（ARCANA）知見蒸留](vfx-knowledge-arcana-astra.md)|
|採否と失敗の原因を調べる|[採用記録](knowledge/ADOPTION.md)・[レポート](knowledge/REPORT.md)・[判断の経緯](knowledge/DECISIONS.md)・[知見台帳](knowledge/data/evidence.csv)|
|比較を再解釈する|[測定条件](knowledge/METHODS.md)・[時間配分](knowledge/data/phases.csv)・[感度](knowledge/data/sensitivity.csv)・[移植試験計画](knowledge/TRANSFER.md)|
|過去の比較対照を参照する|[片手剣士v1](../base3h-swordsman-1h/README.md)を固定して別名のv2と比較する|

## 生成元と配布名

|識別子|実行元・原画|Driveの採用GLB|
|---|---|---|
|base|正式共通素体、人体16本と基本4クリップ|voxel_base3h_ref.glb|
|M [武闘家v3](studies/martial-v3/GITHUB.md)|[motion.py](studies/martial-v3/motion.py)・[原画](studies/martial-v3/poses.py)・[改訂](studies/martial-v3/revisions.py)|voxel_base3h_martial_artist_v3.glb|
|P [両手槍兵v2](studies/spear-v2/GITHUB.md)|[build.py](studies/spear-v2/build.py)・[原画](studies/spear-v2/poses.py)・[改訂](studies/spear-v2/revisions.py)|voxel_base3h_spearman_v2.glb|
|S [片手剣士v2](studies/sword-v2/GITHUB.md)|[animate.py](studies/sword-v2/animate.py)・[原画](studies/sword-v2/poses.py)・[改訂](studies/sword-v2/rounds.py)|voxel_base3h_swordsman_v2.glb|

各職種の採用版は原本の models/final.glb に対応する。最終ラウンド、固定版、互換版、装備差し替え版は別候補。人間による採用は研究資産としての評価であり、任意の実行環境での動作保証とは区別する。

## Gitだけで再生成

Python 3.12の仮想環境で実行する。依存を用意した後はDrive、ネット接続、描画用GPU、既存GLBを必要としない。出力先はまだ存在しないディレクトリにする。

```
python -m pip install -r docs/research/voxel-combat/knowledge/voxel-combat-animation-skill/requirements.txt
python docs/research/voxel-combat/test_catalog.py
python docs/research/voxel-combat/verify.py --build outputs/verify-combat-01
python -m unittest discover -s docs/research/voxel-combat/knowledge/voxel-combat-animation-skill/tests
python docs/research/voxel-combat/knowledge/research/check.py
```

[verify.py](verify.py)は一時的な入力を出力先内に作る。素体は base/voxel_base3h_ref.glb、各職種は martial-v3、spear-v2、sword-v2 の下の models/final.glb に出力する。入力が必要な剣士は収録済みv1の生成器と動作定義から起こす。基本クリップは名前、時刻、値を比較。ハッシュ差は保存版との差の調査を促すため非ゼロ終了とし、画質や演技の失敗と即断しない。

## Driveを使う場合

権限のあるDriveで **VoxelAssets / Base3H_Combat** を開き、最初に START_HERE.md または catalog.private.json を読む。公開版に個別URLや権限情報を含めていない。

- **01_Approved** に上表の配布物4本を保存。同じ名前で別物を配布せず、取得後は python docs/research/voxel-combat/verify.py --approved 取得先フォルダ でサイズとSHA-256を照合する。
- **02_Research** に職種別3フォルダと統合知見フォルダを保存。過去候補、比較ビュー、動画、評価画像、密キー、再現入力は各原本ZIPを使う。フォルダ名・ZIP名は catalog.json の research セクションを参照。ハッシュ確認後は各原本を別々の作業場所に展開する。原本のフォルダIDは移動前と同じ。
- 収録した studies は原本の抜粋。各 GITHUB.md と SOURCE_INDEX.json で含まれるものを確認する。研究当時のREADME・REPORT内のリンクや再生成手順は原本ZIP内の構成を前提にする。knowledge 内の図名は統合ZIP内の相対名。[当時の統合案](knowledge/INTEGRATION.md)の配置案と現行リポジトリが異なる場合はこのページを優先する。
- 新しい版を採用したら生成元、依存版、技術監査、目視判定を記録し、旧版を残して新しい配布名とハッシュを登録する。GLB単体の手修正で仕様を変更しない。
