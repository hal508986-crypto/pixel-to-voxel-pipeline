from analyze import *
# 分類と出典を一行ずつ固定。複数分類は + で併記する。
text="""HUM|人間+三職|MPS|final|全体|全編|3職種とも人間が採用。部位別の嗜好は不明|3件|ADOPTION.md|依頼者の明示
X01|三職+計測|MPS|final|全体|全編|人体16本を保持。小道具用追加はP・Sのみ|16/17/17|M:models/final.glb;P:models/final.glb;S:models/final.glb|構造の事実
X02|三職+計測|MPS|final|Dash|0–2,7–10,15–16|共通走行の支持窓を同じ外部速度で再測定|最大0.20787 vox|data/clips.csv|1.5 m/sの条件付
X03|複数+計測|PS|final|Spear_Sweep/Sword_Slash_01|15/10|後方の一部で頭部による遮蔽が発生|83px/76px|data/views.csv|方位−128/+128、部位マスク
X04|三職+計測|MPS|final|Punch/Thrust/Slash_01|7/9/11|先に何を読ませるかで保持位置が違う|保持開始7/9/14|data/events.csv|原画の事実。効果の因果は未確認
X05|三職+計測|MPS|R1→final|Combo|全区間|連撃が短くなった|39→34/49→41/46→43f|data/clips.csv|各版で他の変更もある
X06|三職+計測|MPS|R1,final|共通含む全16本|0–終端|共有曲線とGLB処理へ差替え再生|2963画像差0|data/replay.json|既存原画・既存ソルバーあり
X07|三職|MPS|final|複数|複数|採用区間を組み替えた|M高蹴り/P連撃/S連撃|M:REPORT.md;P:reviews/evaluation.json;S:reviews/selection.json|当時の記録
X08|複数|MS|final|Punch/Slash_01|7/11|自由な逆腕で輪郭を分ける判断|逆腕単独効果未測定|M:REPORT.md;S:poses.py|Sの効果は仮説
M01|単職+失敗|M|R1→R2|Martial_Punch|8→7|残り腕と打点が似る。前方投影が改善|約2→6.9px|M:REPORT.md|当時の評価、仰角21°
M02|単職+失敗|M|single/split/extreme|Martial_Punch|8|単独、分散、過大変位とも側面分離|24/56/91px|M:reviews/projection.csv;M:REPORT.md|旧64px真横、3px以上の成分
M03|失敗+計測|M|R3→R4|Martial_Combo|0–34|左支持足の上下誤差を修正|4.57256→0.01349vox|M:reviews/R3.json;M:reviews/R4.json|右足窓と区別
M04|複数+失敗|MP|final/runtime,same_C|Punch/Thrust|7/9|C++で拡大ありの接続に差。原因未確定|標準と互換を別照合|M:plates/cpp_scale_check.png;P:plates/cpp_scale.png|当時の実機比較
M05|単職+失敗|M|step|複数|回収含む|段階状の保持を戻しにも使い監査で退行|床・角速度|M:reviews/step.json;M:REPORT.md|当時の記録
M06|単職|M|R2/R3/final|Martial_HighKick|11–14|足面が読みやすいR2を再採用|1.25倍|M:REPORT.md;M:data/final_poses.json|独立評価の要約
M07|単職+計測|M|final|Martial_AerialCombo|12/18/26|空中三段に異なる末端を指定|着地35f|M:data/final_poses.json|地上と別の支持条件
P01|単職+失敗|P|R1→final|全体|全編|両手保持は原画以外も要検査|最大47.84→0.055vox|P:reviews/study.json;P:motion.py|複数同時修正
P02|単職+計測|P|R1→final|Spear_Sweep|全編|投影長が実長換算35%未満のコマが減少|7→3f|data/clips.csv|方位−52°、仰角20°
P03|単職+失敗|P|R4→final|Spear_Combo|10/32.25|10fに橋渡し原画を追加。最悪時刻も変わった|最大19.03→8.58%|P:reviews/R4.json;P:reviews/final.json;P:revisions.py|右前腕とSpine
P04|単職+失敗|P|same_C/final|Spear_Thrust|9|拡大ありに小表示の利得が乏しく、C++互換を優先|最大1.22→1.00|P:REPORT.md;P:plates/cpp_scale.png|当時の評価
P05|単職+計測|P|long|Spear_JumpAttack/Land|31/0付近|無補正の最低Yと再ベイク後|−13.45→2.77vox|P:reviews/study.json|全専用クリップ最小
P06|単職|P|final|Spear_JumpAttack|18–22/31/34|滞空、打点、足の接地を分離|156vox|P:data/final_root.json;P:data/transitions.json|原画記録
S01|単職+計測|S|v1→final|Sword_Slash_01|11|速度集中率低下と作品採用は両立|97.14→79.67%|data/events.csv;S:REPORT.md|v1は推定打点
S02|単職+計測|S|R3→final|Sword_Slash_01|10|中間の短縮が緩和|10.54→20.06px|S:reviews/study.json|遮蔽を含まない投影長
S03|単職+失敗|S|R4→final|Sword_Combo|15付近|監査合格後も二段目が脚と重なりR3配分を再採用|R4不適合0|S:reviews/selection.json;S:reviews/R4.json|独立評価要約
S04|単職+計測|S|final|Sword_Slash_01|7–11|体幹ピークが小道具より先|9.50→10.125f|S:reviews/study.json;data/events.csv|窓内の最大回転変化
S05|単職+失敗|S|v1/final|32px直接描画|全編|静止画の輪郭が途切れる。4倍縮小では検出なし|v1 94/2192、v2 173/2848|S:reviews/final_32.json;S:reviews/v1_32.json;S:coverage.py|本数が異なる
S06|単職+計測|S|raw_short→short|全体|全編|短い小道具でも重なり率が増える|8.62→7.85%|S:reviews/study.json|小さい側の体積が分母
S07|単職+計測|S|v1→final|Sword_Dash|0–15|平均投影長の増加|21.37→26.61px|data/clips.csv|遮蔽とは別
S08|単職+計測|S|final|Sword_Slash_01/02/03|11/9/11直前4f|通過中の符号付き方向余弦|.97/.87/1.00|S:reviews/final.json;S:audit.py|戻し・軸方向動作を除く
M08|単職+計測|M|R1→final|Martial_Punch|8→7|右拳と頭の前端差。逆側では差が縮む|主3→10px、反対17→18px|data/edges.csv;figures/pair.png;figures/reverse.png|今回の独立観察と再計測。96px
S09|単職+計測|S|v1→final|Sword_Slash_01|10|打点を1f早めて集計すると集中率の大小が逆転|85.96→99.93%|data/sensitivity.csv|宣言時刻を書き換えず集計窓だけを変更
X09|三職|MPS|final|代表例|7/9/11|近位が大きい変位予算を採った例|M focus 73%、P D 84%、S D 81%|M:REPORT.md;P:REPORT.md;S:REPORT.md|配分先や曲線が異なる。全技共通ではない
X10|三職+計測|MPS|final|Punch/Thrust/Slash_01|0–終端|今回の局所変位・倍率の許可窓と負対照|窓あり0/0/0、無許可4/4/2|data/contracts.json;research/contracts.py|既知の採用例から作った回帰用。演技評価には使わない
X11|三職|MPS|複数|原画・密キー|全編|先に原画を比較し、その後で時間と物体接続を見直す|24fps基準|S:PRINCIPLES.md;M:REPORT.md;P:REPORT.md|当時の制作手順の要約
X12|三職+計測|MPS|R1→final|Punch/Thrust/Slash_01|各打点|直前2fとの輪郭差|.335→.471、.299→.517、.463→.471|data/events.csv|Root移動込みの全体マスク
X13|複数+計測|MS|final|HighKick/Slash_02|11/9|同じ職種でも固定か誇張かの選び方が異なる|HighKick 1.25倍、Slash_02変位なし|M:REPORT.md;S:REPORT.md;data/clips.csv|職種ごとの対照と併読
X14|三職|MPS|複数|時間曲線|区間ごと|同じ式でも部位と対象区間が異なる|15式|M:motion.py;P:build.py;S:animate.py;voxel-combat-animation-skill/references/easing_functions.md|対照用を含む。全式が最終版に残ったわけではない
M09|単職+計測|M|R1→final|Martial_Punch|8→7|速度集中と前方突出が同時に上がった|69.73→90.64%、18.21→23.56vox|data/events.csv|別の時刻を基準にする感度はdata/sensitivity.csv
P07|単職+計測|P|R1→final|Spear_Thrust|10→9|速度集中と前方突出が同時に上がった|48.34→92.63%、106.50→113.60vox|data/events.csv|見栄えとの因果不明
S10|単職+計測|S|final|Sword_Thrust/Sword_Slash_01|11|同じ打点でも保持開始は別|11f/14f|data/phases.csv;S:data/final_poses.json|原画名による区分
H01|仮説|MPS|未検証|任意|未指定|頭の追従や腰の周期を抑えると踊りにくくなる可能性|未測定|voxel-combat-animation-skill/references/troubleshooting.md|単独介入が必要
H02|仮説|MPS|未検証|未知の題材|未指定|保持型・通過型を分けると初見で読みやすくなる可能性|未測定|TRANSFER.md|人間の盲検比較が必要"""
columns='id 区分 対象 候補 クリップ 時刻f 知見 値 根拠 制約'.split()
rows=[]
for line in text.splitlines():
    fields=line.split('|');assert len(fields)==len(columns)
    rows.append(dict(zip(columns,fields)))
table('evidence',rows)
