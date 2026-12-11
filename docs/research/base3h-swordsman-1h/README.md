# 片手剣士 v1 — 次の武器種研究の固定基準

2026-12-11 の研究成果を固定する。基準リポジトリは `82ffd0172ab7419aa3ddf6d3fee243334e81767a`。利用者は最終版と初版の動作を比較し、改善を目視確認した。共通素体は正式採用済み、片手剣士 v1 は次の武器種研究の採用基準とする。全武器種の初期研究を揃えるまで本版の演技を再最適化しない。後続の武器種は最新 main の規約と生成コードを読み、この版と互換な共通骨格から分岐して研究する。共通素体や既存の旧素体系統を上書きしない。

## 再利用する契約

- `final_best/skeleton.json`：共通16ボーン（変形骨格）＋ Hand_R の子 Weapon_R（剣用剛体ジョイント、GLB skin は17 joints）。Grip/Blade_Base/Blade_Tip は計測ノードであり skin joint ではない。
- `final_best/weapon_definition.json`：70 vox/m、標準片手剣64 vox、刀身47 vox。Grip=[0,0,0]、Blade_Axis=[0,-1,0]、Edge_Direction=[0,0,-1]（vox Z-up、glTF Y-up/+Z forward）。実データの Blade_Tip=[0,-54,-0.5]、鍔幅14 vox を優先する（原報告の概数と差がある）。
- `final_best/animations.json`：共通 Idle/Walk/Dash/Jump ＋ Sword_Idle、Sword_Walk、Sword_Dash、Sword_Slash_01/02/03、Sword_Combo、Sword_Thrust、Sword_Guard。24fps、0..N の密キー、全13クリップで `skip_ground_compensate=true`。共通4クリップは非戦闘用として維持。剣装備時の非戦闘クリップの見栄えを保証するものではない。
- `sources/generators/swordsman_rig.py` と `weapon_sword_1h.py`：武器の分離生成、マウント、計測点、GLB出力。`motion_ik_core.py`：制作時のIK/補間/接地処理。これらは研究版の再利用可能な実装であって正式共通ビルダーを変更するものではない。
- `swordsman_audit.py`：武器床クリアランス、身体干渉、剣先軌跡、グリップ誤差、接地、基本4クリップ不変性の研究監査。後続武器には適切な対象ボーン・正常接触・武器寸法を定義し直す。

## A/B研究から引き継ぐ知見

| 段階 | Agent B総合点 | 判断と主な知見 |
|---|---:|---|
| Baseline | 64.31 | 初版、7 critical、武器干渉や足滑りなど |
| Blocking | — | 3案の匿名評価、Grounded系を軸に別案の長所を統合 |
| R1 | 77.94 | 技術ゲート通過、移動系は退行（Dash 24.24 vox滑り、逆走推奨速度） |
| R2 | 83.72 | 共通下半身7ボーンを継承、上半身を武装用に合成。Dash 0.97 voxまで改善 |
| R3 / Final | 86.04 | 全9クリップ80点以上。速度対比、突き軌道、頭部遮蔽、ループを改善 |

- Freeze→Blocking→Build→Measure→独立Review→Refine→Best-of-Round→採用。評価ルーブリックを先に固定。平均値だけで重大欠陥を相殺しない。初版・途中の退行・採用元を保存する。今回は全9クリップがR3採用。A/Bの有効性はこのケースに関する観測であり一般化・統計的因果証明ではない。
- 武装移動では、検証済みの共通下半身を先に継承する案を比較する。新規IKが必ず優れるわけではない。剣戟はBlockingで主要姿勢・攻撃方向・重量感・頭部遮蔽を確認し、予備動作→加速→余韻→復帰を制御する。一律平滑化はしない。腕挙上時の外転符号は回転順・座標系依存の知見であり他リグへ無条件に転用しない。
- 原監査で標準/短剣46/長剣80 voxの3種が全7技術ゲート通過。実際の許容範囲は監査に依存する。身体干渉は監査が定義した対象・正常接触の除外範囲に限る。剣先速度・仮想ベルト速度・推定CoMは比較指標であって実ゲーム設定ではない。VFXなしで評価。

## 研究記録と限界

[原研究報告](research_report.md)、[参考資料の分析](reference_analysis/reference_analysis.md)、[凍結評価基準](rubric/swordsman_rubric_v1.json)、`baseline/`、`blocking/`、`round_01/`〜`round_03/`、`final_best/` を参照。各ラウンドの評価・監査、Blockingのキー定義、生成コードを保存した。原報告は実験担当の記述であり、PRによる独立追試を意味しない。

- 原報告の「ビット単位で一致」は監査JSONに照らすと不正確。基本4の回転誤差0°、平行移動最大2e-6 vox、判定PASS。正式な定義JSONの一致を `--check-only` で検証する。
- 原最終監査: Khronos 0 errors/0 warnings/3 infos、アニメーション監査0 errors/0 warnings/3 infos。技術ゲート7項目はPASS。Dashの低位キャリー、大頭による局所遮蔽、Thrustの足裏 -0.187 vox 等は既知の改善余地。将来の一括品質改善に回す。
- 補助変形骨格の追加案は実GLB比較で優位性を実証したわけではない。原報告の推測値を確定値として扱わない。CoMは監査コードの骨格質量比による近似（厳密な体積積分ではない）。
- 独立エージェント評価・原実験の実行条件は原記録に従う。新しい武器での独立評価は改めて実施すること。

## 再生成（正本はコード＋JSON）

原実験の版を厳密に指定して追試する場合の例（リポジトリルートから PowerShell）。新規武器研究では最新mainを参照し、以下の歴史的worktreeに固定しない。

```powershell
$archive = 'docs/research/base3h-swordsman-1h'
$py = '.\.venv\Scripts\python.exe'
git worktree add --detach ../swordsman-1h-base 82ffd0172ab7419aa3ddf6d3fee243334e81767a
& $py -m pip install -r "$archive/sources/requirements.txt"
npm install --prefix ../tools_node gltf-validator
& $py "$archive/sources/rebuild.py" --repo ../swordsman-1h-base --check-only
& $py "$archive/sources/rebuild.py" --repo ../swordsman-1h-base --verify-final --out-dir outputs/swordsman_1h_final_rebuild --no-render
& $py "$archive/sources/rebuild.py" --repo ../swordsman-1h-base --all --out-dir outputs/swordsman_1h_all_rebuild
```

`--check-only` は依存ライブラリ不要の契約確認、`--verify-final` は凍結JSONから直接最終GLB＋短/長剣と監査を生成、`--all` は初版・Blocking・R1〜R3・最終選抜・ビューワーまで再生成（Baseline/Blockingは `--no-render` でも描画する）。すべて出力先は新規/空のディレクトリとし、アーカイブを上書きしない。過去の評価は入力として保存され、新たな視覚評価は実施されない。`--all` の比較ビューワーは出力先の `viewer/comparison_viewer.html` をブラウザで開く。原納品の再生成スクリプトは `sources/rebuild_original.py` として参照用に保存（CLI不整合と元出力先上書きがあるので実行は新wrapperを使う）。

GLB/PNG/ZIP/GLB埋込HTMLはGitに入れない。元GLBと元ビューワーは外部納品資産。初版・R1〜R3の密キーJSONと未丸めテレメトリはソースZIPに含まれなかったため、生成スクリプトから再構築する。`*/viewer_trajectory_recorded.json` は元HTMLに格納された丸め済み軌跡のみを抜き出した記録。元の完全なテレメトリとは区別する。`manifest.json` は元納品物の履歴、`source_archive_index.json` は移植時のソースファイル対応とパス正規化の記録。元の環境固有パスを相対化し、JSONをコンパクト化した（数値・ポーズ・採点は変更しない）。ハッシュは来歴の確認用であり、生成GLBの全バイト一致を採用ゲートにしない。

外部資料は原研究の参照分析のみ。GPLコード・第三者GLB等は取り込まない。外部コードの利用を追加する際は各ライセンスを確認する。
