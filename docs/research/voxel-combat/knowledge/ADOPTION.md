# 片手剣士v2 正式採用記録

2026年12月12日。依頼者が片手剣士v2を目視評価し、「非常に良好な演技品質」を確認したとして正式採用を決定した。判定対象は研究成果全体。候補間のブラインド選好、数値の閾値、個々の補間関数の有効性まで評定した記録はない。保存時点のREPORTにある人間評価前という記述は当時の履歴として保持する。

正式な研究基準は正式共通素体 voxel_base3h_ref と、採用済みの M 武闘家v3、P 両手槍兵v2、S 片手剣士v2。採用は研究基準に限る。リポジトリへの統合は別途判断する。

|記号|原本フォルダ|保存済み納品ZIPのSHA-256|
|---|---|---|
|M|voxel_base3h_martial_artist_astra_independent|af7f83ec890d3f6139aa0608213d23bff3adf56b237fef32ab1478cbac4ccc00|
|P|voxel_base3h_spearman_v2_astra_independent|312382c9222d3ad31fe111c1cb8c91f810c614e9bfb75a7dcabe7f71c9782222|
|S|voxel_base3h_swordsman_v2_astra_independent|e6309497b72fa3a376728ca05be0f1c782fe7ea090bdd77952f9d3b47930985a|

S の採用ファイルは models/final.glb。原本には生成コード、研究レポート、PRINCIPLES、v1、R1〜R4、同条件と個別比較、無補正交換、監査・失敗記録が含まれる。各原本の既存ZIPのCRCと内部SHA256SUMSを検査し、展開済みの保存ファイル M 552、P 380、S 593件を既存マニフェストと照合。Drive上は原本の参照先を確認し、ハッシュ照合対象はローカルの納品ZIPと展開済みファイル。大容量ZIPを重複収録しない。

最終GLB・基準素体のダイジェストは sources/manifest.json、個別ファイルは同階層の M.json・P.json・S.json に記録した。公開版では非公開URLを省略した。[取得手順と版の照合](../README.md)を参照。
