# 動的ボクセル環境 — 外部コードのライセンス調査

2026-12-08時点の上流公開ライセンス確認。これは候補の棚卸しであり、依存追加やコード取り込みの承認ではない。現行MITリポジトリと商用ゲームを想定し、研究文献・視覚的先例とは分離する。

## A. 商用利用・改変・再配布の許諾が確認できた候補（条件付き）

| 候補 | ライセンス根拠 | 利用範囲と採否 |
|---|---|---|
| [stegu/psrdnoise](https://github.com/stegu/psrdnoise) | [README LICENSE節](https://github.com/stegu/psrdnoise#license): GLSL MIT、2021 Stefan Gustavson / Ian McEwan。docsの一般内容はpublic domain、GLSLはMIT | 第一候補。2D GLSLの必要関数だけを採用検討。GLSL330でコンパイル・速度比較。非GLSLポートを同じ条件と決めつけない |
| [stegu/webgl-noise](https://github.com/stegu/webgl-noise) | [LICENSE](https://github.com/stegu/webgl-noise/blob/master/LICENSE) / [README](https://github.com/stegu/webgl-noise) : MIT | Cellular/Simplexなどの比較候補。各ファイルの著作権表示保持。psrdnoiseと機能重複するため両方を無条件導入しない |
| [daniel-ilett/shaders-stylised-lava](https://github.com/daniel-ilett/shaders-stylised-lava) | [LICENSE](https://github.com/daniel-ilett/shaders-stylised-lava/blob/main/LICENSE): MIT、2023 Daniel Ilett | Voronoi境界処理の参考/必要箇所の移植候補。Unity/URPプロジェクトを持ち込まない。Unityパッケージや第三者素材は別確認 |
| [Zylann/godot_voxel](https://github.com/Zylann/godot_voxel) | [LICENSE.md](https://github.com/Zylann/godot_voxel/blob/master/LICENSE.md): MIT | 流向と水位のデータ設計に参考。Godot依存が大きく、直接組み込み非推奨。個別ファイル・依存を確認 |
| [effekseer/Effekseer](https://github.com/effekseer/Effekseer) | [LICENSE](https://github.com/effekseer/Effekseer/blob/master/LICENSE): MIT / [ランタイムの説明](https://effekseer.github.io/Help_Tool/en/overview.html) | 既存VFXで不足した場合の比較候補。ランタイムのみ導入を検討、同梱サンプル素材・依存の条件は別。OpenGL3.3/ビルド/負荷は要検証 |
| [raylib 5.5](https://github.com/raysan5/raylib/tree/5.5) | [5.5 LICENSE](https://github.com/raysan5/raylib/blob/5.5/LICENSE): zlib/libpng | 現行依存。追加エンジン不要。公式examplesの対象ファイルと第三者コードを個別確認 |

MITは著作権表示と許諾文の保持が条件。zlibは出所の虚偽表示禁止・改変版の明示・通知の保持等を遵守。商用利用可能であってもすべての同梱物が同条件とは限らない。上記はライセンス本文・READMEを確認した候補であり、採用ファイルの固定コミットと全依存の監査は実装PRのゲートとする。

## B. 研究/観察のみ（コード利用不可または許諾未確認）

| 資料 | 扱い |
|---|---|
| [ComplementaryReimagined License.txt](https://github.com/ComplementaryDevelopment/ComplementaryReimagined/blob/main/License.txt) | 独自 Complementary License Agreement 1.8。改変パックに同ライセンスを要求、明示許諾外を原則留保、AI学習用途制限あり。今回のMITゲームにコード・素材・部分移植を行わない。エージェントへのコード投入も行わず、一般技法と効果の分類に限る。例外ファイルを採用する場合は別監査 |
| GPU Gems 1/3、SIGGRAPH 2010 Valve講演、JCGT論文 | 公開閲覧と自由なコード再配布は別。手法を理解し独自実装するための資料。本文・図・サンプルコードを無断転載しない。psrdnoiseのGLSLは上記MITを根拠に別扱い |
| Khronos glTF仕様・拡張仕様 | 互換性の参照。仕様テキスト、サンプルコード、モデルをそのまま再配布しない。既存validatorのライセンス記録は維持 |
| ShaderToy等の個人シェーダー、ライセンス表示が不明な素材 | 今回は採用候補外。公開されているだけでは再配布可能とは判断しない |

## C. 実装PRで必要なサプライチェーン手順

1. 原則は自前GLSL＋既存raylib。採用理由をA/Bで説明できない外部依存は追加しない。
2. 取り込む上流の固定commit SHA、相対ファイルパス、原文ライセンス、作者、変更点を一覧にする。上流更新を暗黙追従しない。
3. 許諾文/著作権表示を保持し、同梱物・依存・アセット・生成物の配布条件を個別確認。必要なNOTICEを配布物にも含める。
4. 実際に採用するときのみ [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md) を更新する。本調査PRでは依存・コード・ライセンス台帳は変更しない。
5. 禁止区分はエージェントへ実装素材として渡さない。研究URLを参照したこととコードを移植することを分け、出所をレビュー可能にする。
